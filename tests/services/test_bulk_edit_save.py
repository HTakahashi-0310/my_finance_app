"""BulkEditService.save(一括保存)のテスト。"""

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
from app.models.master import AccountType, Category, Owner
from app.models.transaction import Transaction
from app.schemas.bulk_edit import BulkRowDraft, BulkRowState
from app.schemas.transaction import TransactionCreate, TransferCreate
from app.services.bulk_edit_service import BulkEditService
from app.services.transaction_service import TransactionService
from app.services.transfer_service import TransferService
from tests.services._bulk_helpers import AutoOriginalBulkService

D = date(2026, 4, 1)
D2 = date(2026, 4, 2)
NEW = BulkRowState.NEW
CHANGED = BulkRowState.CHANGED
DELETED = BulkRowState.DELETED


@pytest.fixture
def ids(session_factory: sessionmaker[Session]) -> dict[str, int]:
    with session_factory() as session:
        account_type = AccountType(name="普通預金", display_order=1)
        owner = Owner(name="本人", display_order=1)
        session.add_all([account_type, owner])
        session.flush()
        result: dict[str, int] = {}
        for key, name in [("a", "口座A"), ("b", "口座B"), ("c", "口座C")]:
            account = Account(
                name=name,
                account_type_id=account_type.id,
                owner_id=owner.id,
                current_balance=Decimal("5000"),
                display_order=1,
            )
            session.add(account)
            session.flush()
            result[key] = account.id
        for key, name, type_ in [("food", "食費", "EXPENSE"), ("salary", "給与", "INCOME")]:
            category = Category(name=name, type=type_, display_order=1)
            session.add(category)
            session.flush()
            result[key] = category.id
        session.commit()
        return result


@pytest.fixture
def service(session_factory: sessionmaker[Session]) -> BulkEditService:
    return AutoOriginalBulkService(session_factory)


def _row(row_no: int = 1, **overrides: object) -> BulkRowDraft:
    values: dict[str, object] = {
        "row_no": row_no,
        "state": NEW,
        "transaction_date": D,
        "type": TransactionType.EXPENSE,
        "amount": Decimal("-100"),
        "memo": "m",
    }
    values.update(overrides)
    return BulkRowDraft(**values)  # type: ignore[arg-type]


def _expense(
    session_factory: sessionmaker[Session], ids: dict[str, int], memo: str, amount: str = "-100"
) -> int:
    return (
        TransactionService(session_factory)
        .create(
            TransactionCreate(ids["a"], D, TransactionType.EXPENSE, Decimal(amount), None, memo)
        )
        .id
    )


def _transfer(
    session_factory: sessionmaker[Session],
    from_id: int,
    to_id: int,
    memo: str = "t",
    amount: str = "300",
) -> tuple[int, int]:
    result = TransferService(session_factory).create(
        TransferCreate(Decimal(amount), from_id, to_id, D, memo)
    )
    return result.outgoing.id, result.incoming.id


def _snapshot(session_factory: sessionmaker[Session]) -> list[tuple[object, ...]]:
    with session_factory() as session:
        rows = session.scalars(select(Transaction).order_by(Transaction.id)).all()
        return [
            (
                t.id,
                t.account_id,
                t.transaction_date,
                t.type,
                t.amount,
                t.category_id,
                t.memo,
                t.status,
                t.linked_transaction_id,
            )
            for t in rows
        ]


def _all(session_factory: sessionmaker[Session]) -> list[Transaction]:
    with session_factory() as session:
        rows = list(session.scalars(select(Transaction).order_by(Transaction.id)).all())
        session.expunge_all()
        return rows


def _assert_pairs_consistent(session_factory: sessionmaker[Session]) -> None:
    rows = {t.id: t for t in _all(session_factory)}
    for t in rows.values():
        if t.type == "TRANSFER":
            assert t.linked_transaction_id in rows
            partner = rows[t.linked_transaction_id]
            assert partner.linked_transaction_id == t.id
            assert partner.amount == -t.amount
            assert partner.account_id != t.account_id
            assert partner.transaction_date == t.transaction_date
            assert partner.status == t.status
        else:
            assert t.linked_transaction_id is None


def _balances(session_factory: sessionmaker[Session]) -> list[Decimal]:
    with session_factory() as session:
        return [a.current_balance for a in session.scalars(select(Account).order_by(Account.id))]


def test_save_all_kinds_counts_and_balance(
    session_factory: sessionmaker[Session], ids: dict[str, int], service: BulkEditService
) -> None:
    changed_id = _expense(session_factory, ids, "old")
    deleted_id = _expense(session_factory, ids, "gone", "-50")
    before = _balances(session_factory)
    rows = [
        _row(1, memo="new1", category_id=ids["food"]),
        _row(
            2,
            state=CHANGED,
            transaction_id=changed_id,
            amount=Decimal("-250"),
            memo="edited",
            status=TransactionStatus.PENDING,
        ),
        _row(3, state=DELETED, transaction_id=deleted_id),
    ]
    result = service.save(ids["a"], rows)
    assert result.saved and not result.errors
    assert (result.new_count, result.changed_count, result.deleted_count) == (1, 1, 1)
    data = {t.memo: t for t in _all(session_factory)}
    assert set(data) == {"new1", "edited"}
    assert data["edited"].id == changed_id
    assert data["edited"].amount == Decimal("-250")
    assert data["edited"].status == TransactionStatus.PENDING.value
    assert data["new1"].category_id == ids["food"]
    assert _balances(session_factory) == before


def test_validation_error_writes_nothing(
    session_factory: sessionmaker[Session], ids: dict[str, int], service: BulkEditService
) -> None:
    existing = _expense(session_factory, ids, "keep")
    before = _snapshot(session_factory)
    rows = [
        _row(1, memo="ok"),
        _row(2, state=DELETED, transaction_id=existing),
        _row(3, amount=Decimal("100")),  # EXPENSE が正: エラー
    ]
    result = service.save(ids["a"], rows)
    assert not result.saved
    assert [e.row_no for e in result.errors] == [3]
    assert _snapshot(session_factory) == before


def test_empty_rows_not_saved(ids: dict[str, int], service: BulkEditService) -> None:
    result = service.save(ids["a"], [])
    assert not result.saved and not result.errors


def test_apply_failure_rolls_back_everything(
    session_factory: sessionmaker[Session],
    ids: dict[str, int],
    service: BulkEditService,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    existing = _expense(session_factory, ids, "keep")
    before = _snapshot(session_factory)

    original = TransactionService._create_in_session
    calls: list[int] = []

    def failing(*args: object, **kwargs: object) -> Transaction:
        calls.append(1)
        if len(calls) == 2:
            raise ApplicationError("injected")
        return original(*args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(TransactionService, "_create_in_session", staticmethod(failing))
    rows = [
        _row(1, state=DELETED, transaction_id=existing),
        _row(2, memo="n1"),
        _row(3, memo="n2"),
    ]
    with pytest.raises(ApplicationError, match="injected"):
        service.save(ids["a"], rows)
    assert len(calls) == 2
    assert _snapshot(session_factory) == before


def test_key_reuse_new_row_takes_deleted_key(
    session_factory: sessionmaker[Session], ids: dict[str, int], service: BulkEditService
) -> None:
    old = _expense(session_factory, ids, "same")
    rows = [_row(1, memo="same"), _row(2, state=DELETED, transaction_id=old)]
    result = service.save(ids["a"], rows)
    assert result.saved
    data = _all(session_factory)
    assert len(data) == 1 and data[0].memo == "same"


def test_key_reuse_new_row_takes_changed_old_key(
    session_factory: sessionmaker[Session], ids: dict[str, int], service: BulkEditService
) -> None:
    old = _expense(session_factory, ids, "same")
    rows = [
        _row(1, memo="same"),
        _row(2, state=CHANGED, transaction_id=old, memo="renamed"),
    ]
    assert service.save(ids["a"], rows).saved
    assert sorted(t.memo for t in _all(session_factory)) == ["renamed", "same"]


def test_changed_rows_swap_keys(
    session_factory: sessionmaker[Session], ids: dict[str, int], service: BulkEditService
) -> None:
    first = _expense(session_factory, ids, "x")
    second = _expense(session_factory, ids, "y")
    rows = [
        _row(1, state=CHANGED, transaction_id=first, memo="y"),
        _row(2, state=CHANGED, transaction_id=second, memo="x"),
    ]
    assert service.save(ids["a"], rows).saved
    data = {t.id: t.memo for t in _all(session_factory)}
    assert data == {first: "y", second: "x"}


def test_new_transfer_outgoing_and_incoming(
    session_factory: sessionmaker[Session], ids: dict[str, int], service: BulkEditService
) -> None:
    rows = [
        _row(
            1,
            type=TransactionType.TRANSFER,
            amount=Decimal("-300"),
            transfer_account_id=ids["b"],
            memo="out",
        ),
        _row(
            2,
            type=TransactionType.TRANSFER,
            amount=Decimal("200"),
            transfer_account_id=ids["c"],
            memo="in",
        ),
    ]
    result = service.save(ids["a"], rows)
    assert result.saved and result.new_count == 2
    data = _all(session_factory)
    assert len(data) == 4
    _assert_pairs_consistent(session_factory)
    by_memo = {(t.memo, t.account_id): t.amount for t in data}
    assert by_memo[("out", ids["a"])] == Decimal("-300")
    assert by_memo[("out", ids["b"])] == Decimal("300")
    assert by_memo[("in", ids["a"])] == Decimal("200")
    assert by_memo[("in", ids["c"])] == Decimal("-200")


def test_update_transfer_in_place_keeps_ids(
    session_factory: sessionmaker[Session], ids: dict[str, int], service: BulkEditService
) -> None:
    out_id, in_id = _transfer(session_factory, ids["a"], ids["b"])
    row = _row(
        1,
        state=CHANGED,
        transaction_id=out_id,
        type=TransactionType.TRANSFER,
        transaction_date=D2,
        amount=Decimal("-450"),
        transfer_account_id=ids["b"],
        memo="upd",
        status=TransactionStatus.PENDING,
    )
    assert service.save(ids["a"], [row]).saved
    data = {t.id: t for t in _all(session_factory)}
    assert set(data) == {out_id, in_id}
    assert data[out_id].amount == Decimal("-450") and data[in_id].amount == Decimal("450")
    for t in data.values():
        assert t.memo == "upd" and t.transaction_date == D2
        assert t.status == TransactionStatus.PENDING.value
    _assert_pairs_consistent(session_factory)


def test_transfer_direction_change_recreates_pair(
    session_factory: sessionmaker[Session], ids: dict[str, int], service: BulkEditService
) -> None:
    out_id, _ = _transfer(session_factory, ids["a"], ids["b"])
    row = _row(
        1,
        state=CHANGED,
        transaction_id=out_id,
        type=TransactionType.TRANSFER,
        amount=Decimal("300"),  # 出金 -> 入金
        transfer_account_id=ids["b"],
        memo="t",
    )
    result = service.save(ids["a"], [row])
    assert result.saved and result.changed_count == 1
    data = _all(session_factory)
    assert len(data) == 2
    mine = next(t for t in data if t.account_id == ids["a"])
    assert mine.amount == Decimal("300")
    _assert_pairs_consistent(session_factory)


def test_transfer_counterpart_change_recreates_pair(
    session_factory: sessionmaker[Session], ids: dict[str, int], service: BulkEditService
) -> None:
    out_id, _ = _transfer(session_factory, ids["a"], ids["b"])
    row = _row(
        1,
        state=CHANGED,
        transaction_id=out_id,
        type=TransactionType.TRANSFER,
        amount=Decimal("-300"),
        transfer_account_id=ids["c"],
        memo="t",
    )
    assert service.save(ids["a"], [row]).saved
    data = _all(session_factory)
    assert sorted(t.account_id for t in data) == sorted([ids["a"], ids["c"]])
    _assert_pairs_consistent(session_factory)


def test_delete_transfer_removes_both_sides(
    session_factory: sessionmaker[Session], ids: dict[str, int], service: BulkEditService
) -> None:
    out_id, _ = _transfer(session_factory, ids["a"], ids["b"])
    result = service.save(ids["a"], [_row(1, state=DELETED, transaction_id=out_id)])
    assert result.saved and result.deleted_count == 1
    assert _all(session_factory) == []


def test_convert_normal_to_transfer_and_back(
    session_factory: sessionmaker[Session], ids: dict[str, int], service: BulkEditService
) -> None:
    normal_id = _expense(session_factory, ids, "conv")
    to_transfer = _row(
        1,
        state=CHANGED,
        transaction_id=normal_id,
        type=TransactionType.TRANSFER,
        amount=Decimal("-100"),
        transfer_account_id=ids["b"],
        memo="conv",
    )
    assert service.save(ids["a"], [to_transfer]).saved
    data = _all(session_factory)
    assert len(data) == 2 and all(t.type == "TRANSFER" for t in data)
    _assert_pairs_consistent(session_factory)

    mine = next(t for t in data if t.account_id == ids["a"])
    to_normal = _row(
        1,
        state=CHANGED,
        transaction_id=mine.id,
        type=TransactionType.INCOME,
        amount=Decimal("100"),
        category_id=ids["salary"],
        memo="conv",
    )
    assert service.save(ids["a"], [to_normal]).saved
    data = _all(session_factory)
    assert len(data) == 1
    assert data[0].type == "INCOME" and data[0].linked_transaction_id is None
    assert data[0].category_id == ids["salary"]


def test_balance_unchanged_with_transfers(
    session_factory: sessionmaker[Session], ids: dict[str, int], service: BulkEditService
) -> None:
    out_id, _ = _transfer(session_factory, ids["a"], ids["b"])
    before = _balances(session_factory)
    rows = [
        replace(
            _row(1, type=TransactionType.TRANSFER, amount=Decimal("-10"), memo="n"),
            transfer_account_id=ids["c"],
        ),
        _row(2, state=DELETED, transaction_id=out_id),
    ]
    assert service.save(ids["a"], rows).saved
    assert _balances(session_factory) == before
