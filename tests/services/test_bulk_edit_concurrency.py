"""BulkEditService の同時編集検出(楽観的排他)と検証の抜けのテスト。"""

from __future__ import annotations

from dataclasses import replace
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.exceptions import ApplicationError
from app.models.account import Account
from app.models.enums import TransactionStatus, TransactionType
from app.models.master import AccountType, Owner
from app.models.transaction import Transaction
from app.schemas.bulk_edit import (
    FIELD_ROW,
    FIELD_TRANSFER_ACCOUNT,
    BulkRowDraft,
    BulkRowOriginal,
    BulkRowState,
)
from app.schemas.transaction import TransactionCreate, TransferCreate
from app.services.bulk_edit_service import BulkEditService
from app.services.transaction_service import TransactionService
from app.services.transfer_service import TransferService
from tests.services._bulk_helpers import original_of

D = date(2026, 4, 1)
CHANGED_MSG = "他の操作で変更されています。再読込してください。"
DELETED_MSG = "他の操作で削除されています。再読込してください。"


@pytest.fixture
def ids(session_factory: sessionmaker[Session]) -> dict[str, int]:
    with session_factory() as session:
        account_type = AccountType(name="普通預金", display_order=1)
        owner = Owner(name="本人", display_order=1)
        session.add_all([account_type, owner])
        session.flush()
        result: dict[str, int] = {}
        for key, name, active in [("a", "A", True), ("b", "B", True), ("c", "C", True)]:
            account = Account(
                name=name,
                account_type_id=account_type.id,
                owner_id=owner.id,
                current_balance=Decimal("5000"),
                display_order=1,
                is_active=active,
            )
            session.add(account)
            session.flush()
            result[key] = account.id
        session.commit()
        return result


@pytest.fixture
def service(session_factory: sessionmaker[Session]) -> BulkEditService:
    return BulkEditService(session_factory)


def _expense(session_factory: sessionmaker[Session], ids: dict[str, int], memo: str = "m") -> int:
    return (
        TransactionService(session_factory)
        .create(
            TransactionCreate(ids["a"], D, TransactionType.EXPENSE, Decimal("-100"), None, memo)
        )
        .id
    )


def _pair(session_factory: sessionmaker[Session], ids: dict[str, int]) -> tuple[int, int]:
    result = TransferService(session_factory).create(
        TransferCreate(Decimal("300"), ids["a"], ids["b"], D, "t")
    )
    return result.outgoing.id, result.incoming.id


def _changed(
    session_factory: sessionmaker[Session], tx_id: int, **overrides: object
) -> BulkRowDraft:
    """読込直後の行(original は現在のDB値)に編集を加えた CHANGED 行。"""
    original = original_of(session_factory, tx_id)
    values: dict[str, object] = {
        "row_no": 1,
        "state": BulkRowState.CHANGED,
        "transaction_id": tx_id,
        "transaction_date": original.transaction_date,
        "type": original.type,
        "amount": original.amount,
        "category_id": original.category_id,
        "memo": original.memo,
        "status": original.status,
        "transfer_account_id": original.transfer_account_id,
        "original": original,
    }
    values.update(overrides)
    return BulkRowDraft(**values)  # type: ignore[arg-type]


def _deleted(session_factory: sessionmaker[Session], tx_id: int) -> BulkRowDraft:
    return BulkRowDraft(
        row_no=1,
        state=BulkRowState.DELETED,
        transaction_id=tx_id,
        original=original_of(session_factory, tx_id),
    )


def _new(row_no: int = 1, **overrides: object) -> BulkRowDraft:
    values: dict[str, object] = {
        "row_no": row_no,
        "state": BulkRowState.NEW,
        "transaction_date": D,
        "type": TransactionType.EXPENSE,
        "amount": Decimal("-50"),
        "memo": "new",
    }
    values.update(overrides)
    return BulkRowDraft(**values)  # type: ignore[arg-type]


def _snapshot(session_factory: sessionmaker[Session]) -> list[tuple[object, ...]]:
    with session_factory() as session:
        return [
            (t.id, t.account_id, t.transaction_date, t.type, t.amount, t.memo, t.status)
            for t in session.scalars(select(Transaction).order_by(Transaction.id))
        ]


def _other_update(session_factory: sessionmaker[Session], tx_id: int, **values: object) -> None:
    with session_factory() as session:
        entity = session.get(Transaction, tx_id)
        assert entity is not None
        for key, value in values.items():
            setattr(entity, key, value)
        session.commit()


# --- 楽観的排他 ---


def test_unchanged_rows_pass(
    session_factory: sessionmaker[Session], ids: dict[str, int], service: BulkEditService
) -> None:
    tx_id = _expense(session_factory, ids)
    out_id, _ = _pair(session_factory, ids)
    rows = [
        _changed(session_factory, tx_id, memo="edit"),
        replace(_changed(session_factory, out_id, memo="t2"), row_no=2),
    ]
    assert service.validate(ids["a"], rows).can_save
    result = service.save(ids["a"], rows)
    assert result.saved


def test_changed_row_modified_by_others_is_error(
    session_factory: sessionmaker[Session], ids: dict[str, int], service: BulkEditService
) -> None:
    tx_id = _expense(session_factory, ids)
    row = _changed(session_factory, tx_id, memo="mine")
    _other_update(session_factory, tx_id, amount=Decimal("-999"))
    before = _snapshot(session_factory)

    result = service.validate(ids["a"], [row])
    assert [(e.row_no, e.field, e.message) for e in result.errors] == [(1, FIELD_ROW, CHANGED_MSG)]
    saved = service.save(ids["a"], [row, _new(2)])
    assert not saved.saved
    assert saved.errors[0].message == CHANGED_MSG
    assert _snapshot(session_factory) == before


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("transaction_date", date(2026, 5, 1)),
        ("memo", "other"),
        ("status", TransactionStatus.PENDING),
        ("amount", Decimal("-101")),
    ],
)
def test_each_field_difference_detected(
    session_factory: sessionmaker[Session],
    ids: dict[str, int],
    service: BulkEditService,
    field: str,
    value: object,
) -> None:
    tx_id = _expense(session_factory, ids)
    row = _changed(session_factory, tx_id)
    stored = value.value if isinstance(value, TransactionStatus) else value
    _other_update(session_factory, tx_id, **{field: stored})
    result = service.validate(ids["a"], [row])
    assert [e.message for e in result.errors] == [CHANGED_MSG]


def test_deleted_row_modified_by_others_is_error(
    session_factory: sessionmaker[Session], ids: dict[str, int], service: BulkEditService
) -> None:
    tx_id = _expense(session_factory, ids)
    row = _deleted(session_factory, tx_id)
    _other_update(session_factory, tx_id, memo="other")
    before = _snapshot(session_factory)
    saved = service.save(ids["a"], [row])
    assert not saved.saved
    assert [e.message for e in saved.errors] == [CHANGED_MSG]
    assert _snapshot(session_factory) == before


@pytest.mark.parametrize("deleted", [False, True])
def test_row_removed_by_others_is_error(
    session_factory: sessionmaker[Session],
    ids: dict[str, int],
    service: BulkEditService,
    deleted: bool,
) -> None:
    tx_id = _expense(session_factory, ids)
    keep = _expense(session_factory, ids, "keep")
    row = _deleted(session_factory, tx_id) if deleted else _changed(session_factory, tx_id)
    TransactionService(session_factory).delete(tx_id)
    result = service.save(ids["a"], [row])
    assert not result.saved
    assert [(e.field, e.message) for e in result.errors] == [(FIELD_ROW, DELETED_MSG)]
    assert [item[0] for item in _snapshot(session_factory)] == [keep]


@pytest.mark.parametrize(
    "change",
    [
        {"amount": Decimal("301")},
        {"transaction_date": date(2026, 6, 1)},
        {"status": TransactionStatus.PENDING.value},
        {"memo": "x"},
    ],
)
def test_transfer_partner_side_change_detected(
    session_factory: sessionmaker[Session],
    ids: dict[str, int],
    service: BulkEditService,
    change: dict[str, object],
) -> None:
    out_id, in_id = _pair(session_factory, ids)
    row = _changed(session_factory, out_id)
    _other_update(session_factory, in_id, **change)
    before = _snapshot(session_factory)
    result = service.save(ids["a"], [row])
    assert not result.saved
    assert [e.message for e in result.errors] == [CHANGED_MSG]
    assert _snapshot(session_factory) == before


def test_transfer_partner_account_change_detected(
    session_factory: sessionmaker[Session], ids: dict[str, int], service: BulkEditService
) -> None:
    out_id, in_id = _pair(session_factory, ids)
    row = _deleted(session_factory, out_id)
    _other_update(session_factory, in_id, account_id=ids["c"])
    result = service.save(ids["a"], [row])
    assert not result.saved
    assert [e.message for e in result.errors] == [CHANGED_MSG]


def test_transfer_partner_removed_detected(
    session_factory: sessionmaker[Session], ids: dict[str, int], service: BulkEditService
) -> None:
    out_id, _ = _pair(session_factory, ids)
    row = _changed(session_factory, out_id)
    TransferService(session_factory).delete(out_id)
    result = service.validate(ids["a"], [row])
    assert [e.message for e in result.errors] == [DELETED_MSG]


def test_missing_original_raises_value_error(
    session_factory: sessionmaker[Session], ids: dict[str, int], service: BulkEditService
) -> None:
    tx_id = _expense(session_factory, ids)
    row = BulkRowDraft(row_no=1, state=BulkRowState.DELETED, transaction_id=tx_id)
    with pytest.raises(ValueError):
        service.validate(ids["a"], [row])
    with pytest.raises(ValueError):
        service.save(ids["a"], [row])
    assert len(_snapshot(session_factory)) == 1


def test_original_from_transaction_read(
    session_factory: sessionmaker[Session], ids: dict[str, int]
) -> None:
    out_id, in_id = _pair(session_factory, ids)
    outgoing = original_of(session_factory, out_id)
    incoming = original_of(session_factory, in_id)
    assert outgoing == BulkRowOriginal(
        D,
        TransactionType.TRANSFER,
        Decimal("-300"),
        None,
        "t",
        TransactionStatus.CONFIRMED,
        ids["b"],
    )
    assert incoming.transfer_account_id == ids["a"]
    assert incoming.amount == Decimal("300")


# --- 2a / 2b: 検証の抜け ---


def test_transfer_recreate_to_inactive_counterpart_is_row_error(
    session_factory: sessionmaker[Session], ids: dict[str, int], service: BulkEditService
) -> None:
    out_id, _ = _pair(session_factory, ids)
    with session_factory() as session:
        c = session.get(Account, ids["c"])
        assert c is not None
        c.is_active = False
        session.commit()
    # 相手口座を無効な口座Cへ変更すると削除 + 新規作成になるため validate で弾く。
    row = _changed(session_factory, out_id, transfer_account_id=ids["c"])
    result = service.validate(ids["a"], [row])
    assert [(e.field) for e in result.errors] == [FIELD_TRANSFER_ACCOUNT]
    before = _snapshot(session_factory)
    saved = service.save(ids["a"], [row])
    assert not saved.saved
    assert _snapshot(session_factory) == before


def test_transfer_direction_change_with_inactive_account_is_row_error(
    session_factory: sessionmaker[Session], ids: dict[str, int], service: BulkEditService
) -> None:
    out_id, _ = _pair(session_factory, ids)
    with session_factory() as session:
        for key in ("a", "b"):
            account = session.get(Account, ids[key])
            assert account is not None
            account.is_active = False
        session.commit()
    # 同じ方向・相手のままなら現在値として許可される。
    same = _changed(session_factory, out_id, memo="t")
    assert service.validate(ids["a"], [same]).can_save
    # 方向を変える(入金側へ)と新規作成になり、無効な口座は行エラー。
    flipped = _changed(session_factory, out_id, amount=Decimal("300"))
    result = service.validate(ids["a"], [flipped])
    assert result.errors
    assert {e.field for e in result.errors} <= {FIELD_ROW, FIELD_TRANSFER_ACCOUNT}


def test_deleted_broken_pair_is_row_error_in_validate(
    session_factory: sessionmaker[Session], ids: dict[str, int], service: BulkEditService
) -> None:
    out_id, in_id = _pair(session_factory, ids)
    # 相手側の区分だけを壊す(金額・日付等は元の値と一致するので同時編集としては検出されない)。
    with session_factory() as session:
        partner = session.get(Transaction, in_id)
        assert partner is not None
        partner.type = TransactionType.INCOME.value
        session.commit()
    row = _deleted(session_factory, out_id)
    result = service.validate(ids["a"], [row])
    assert [e.field for e in result.errors] == [FIELD_ROW]
    assert result.errors[0].message != CHANGED_MSG
    before = _snapshot(session_factory)
    saved = service.save(ids["a"], [row])
    assert not saved.saved
    assert _snapshot(session_factory) == before


# --- 3: 同時保存の重複 ---


def test_concurrent_saves_of_same_new_row_do_not_duplicate(
    session_factory: sessionmaker[Session], ids: dict[str, int]
) -> None:
    first = BulkEditService(session_factory)
    second = BulkEditService(session_factory)
    row = _new()
    assert first.save(ids["a"], [row]).saved
    # 2人目は同じ内容を読込時点(未登録)の画面から保存する。
    result = second.save(ids["a"], [row])
    assert not result.saved
    assert [e.field for e in result.errors] == [FIELD_ROW]
    assert len(_snapshot(session_factory)) == 1


def test_unique_constraint_blocks_duplicate_when_validation_bypassed(
    session_factory: sessionmaker[Session], ids: dict[str, int]
) -> None:
    """検証をすり抜けても、DB一意制約で重複明細は作れない。"""

    class _NoCheck(BulkEditService):
        def _validate_in_session(  # type: ignore[override]
            self, session: Session, account_id: int, rows: object
        ) -> list[object]:
            return []

    assert BulkEditService(session_factory).save(ids["a"], [_new()]).saved
    with pytest.raises(ApplicationError):
        _NoCheck(session_factory).save(ids["a"], [_new()])
    assert len(_snapshot(session_factory)) == 1


def test_save_with_write_lock_on_file_database(
    raw_session_factory: sessionmaker[Session],
) -> None:
    """ファイルDBでは BEGIN IMMEDIATE で保存でき、2回目の同一保存は拒否される。"""
    with raw_session_factory() as session:
        account_type = AccountType(name="普通預金", display_order=1)
        owner = Owner(name="本人", display_order=1)
        session.add_all([account_type, owner])
        session.flush()
        account = Account(
            name="A",
            account_type_id=account_type.id,
            owner_id=owner.id,
            current_balance=Decimal("0"),
            display_order=1,
        )
        session.add(account)
        session.commit()
        account_id = account.id
    first = BulkEditService(raw_session_factory)
    second = BulkEditService(raw_session_factory)
    assert first.save(account_id, [_new()]).saved
    assert not second.save(account_id, [_new()]).saved
    assert len(_snapshot(raw_session_factory)) == 1
