"""BulkEditService.validate(一括編集の行検証)のテスト。"""

from __future__ import annotations

import logging
from collections.abc import Iterator
from dataclasses import replace
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy.orm import Session, sessionmaker

from app.exceptions import EntityNotFoundError
from app.logger import ROOT_LOGGER_NAME
from app.models.account import Account
from app.models.enums import TransactionType
from app.models.master import AccountType, Category, Owner
from app.models.transaction import Transaction
from app.schemas.bulk_edit import (
    FIELD_AMOUNT,
    FIELD_CATEGORY,
    FIELD_DATE,
    FIELD_ID,
    FIELD_ROW,
    FIELD_TRANSFER_ACCOUNT,
    FIELD_TYPE,
    BulkRowDraft,
    BulkRowState,
    BulkValidationResult,
)
from app.schemas.transaction import TransferCreate
from app.services.bulk_edit_service import BulkEditService
from app.services.transfer_service import TransferService
from tests.services._bulk_helpers import AutoOriginalBulkService

D = date(2026, 4, 1)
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
        for key, name, active in [
            ("a", "口座A", True),
            ("b", "口座B", True),
            ("dead", "廃止口座", False),
        ]:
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
        for key, name, type_, active in [
            ("food", "食費", "EXPENSE", True),
            ("salary", "給与", "INCOME", True),
            ("old_food", "旧食費", "EXPENSE", False),
        ]:
            category = Category(name=name, type=type_, display_order=1, is_active=active)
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
        "memo": "メモ",
    }
    values.update(overrides)
    return BulkRowDraft(**values)  # type: ignore[arg-type]


def _insert(
    session_factory: sessionmaker[Session],
    account_id: int,
    amount: str = "-100",
    memo: str = "メモ",
    type_: str = "EXPENSE",
    category_id: int | None = None,
) -> int:
    with session_factory() as session:
        entity = Transaction(
            account_id=account_id,
            transaction_date=D,
            type=type_,
            amount=Decimal(amount),
            memo=memo,
            category_id=category_id,
        )
        session.add(entity)
        session.commit()
        return entity.id


def _count(session_factory: sessionmaker[Session]) -> int:
    with session_factory() as session:
        return session.query(Transaction).count()


def _fields(result: BulkValidationResult) -> list[tuple[int, str]]:
    return [(error.row_no, error.field) for error in result.errors]


def test_all_valid_can_save(service: BulkEditService, ids: dict[str, int]) -> None:
    rows = [
        _row(1, category_id=ids["food"]),
        _row(2, type=TransactionType.INCOME, amount=Decimal("500"), category_id=ids["salary"]),
        _row(3, amount=Decimal("-200"), category_id=None),
    ]
    result = service.validate(ids["a"], rows)
    assert result.errors == ()
    assert result.can_save
    assert (result.new_count, result.changed_count, result.deleted_count) == (3, 0, 0)


def test_empty_rows_cannot_save(service: BulkEditService, ids: dict[str, int]) -> None:
    result = service.validate(ids["a"], [])
    assert result.errors == ()
    assert not result.can_save


def test_unknown_target_account(service: BulkEditService) -> None:
    with pytest.raises(EntityNotFoundError):
        service.validate(9999, [_row()])


def test_required_fields_missing(service: BulkEditService, ids: dict[str, int]) -> None:
    result = service.validate(ids["a"], [_row(1, transaction_date=None, type=None, amount=None)])
    assert sorted(_fields(result)) == sorted([(1, FIELD_DATE), (1, FIELD_TYPE), (1, FIELD_AMOUNT)])
    assert not result.can_save


def test_errors_collected_across_rows_sorted(service: BulkEditService, ids: dict[str, int]) -> None:
    result = service.validate(
        ids["a"], [_row(3, amount=None), _row(1, amount=Decimal("0")), _row(2)]
    )
    assert _fields(result) == [(1, FIELD_AMOUNT), (3, FIELD_AMOUNT)]


@pytest.mark.parametrize(
    ("type_", "amount"),
    [
        (TransactionType.INCOME, Decimal("-1")),
        (TransactionType.EXPENSE, Decimal("1")),
    ],
)
def test_sign_mismatch_is_error_not_corrected(
    service: BulkEditService, ids: dict[str, int], type_: TransactionType, amount: Decimal
) -> None:
    result = service.validate(ids["a"], [_row(type=type_, amount=amount)])
    assert _fields(result) == [(1, FIELD_AMOUNT)]


def test_zero_amount(service: BulkEditService, ids: dict[str, int]) -> None:
    result = service.validate(ids["a"], [_row(amount=Decimal("0"))])
    assert _fields(result) == [(1, FIELD_AMOUNT)]


@pytest.mark.parametrize("amount", [Decimal("1.234"), Decimal("NaN"), 100.5, Decimal("1e20")])
def test_bad_amount_type_or_scale(
    service: BulkEditService, ids: dict[str, int], amount: object
) -> None:
    result = service.validate(ids["a"], [_row(amount=amount)])
    assert _fields(result) == [(1, FIELD_AMOUNT)]


def test_category_type_mismatch(service: BulkEditService, ids: dict[str, int]) -> None:
    result = service.validate(ids["a"], [_row(category_id=ids["salary"])])
    assert _fields(result) == [(1, FIELD_CATEGORY)]


def test_category_missing_and_inactive_new(service: BulkEditService, ids: dict[str, int]) -> None:
    result = service.validate(
        ids["a"], [_row(1, category_id=99999), _row(2, category_id=ids["old_food"], memo="x")]
    )
    assert _fields(result) == [(1, FIELD_CATEGORY), (2, FIELD_CATEGORY)]


def test_inactive_category_kept_on_changed_row(
    service: BulkEditService, session_factory: sessionmaker[Session], ids: dict[str, int]
) -> None:
    tx_id = _insert(session_factory, ids["a"], category_id=ids["old_food"])
    keep = _row(1, state=CHANGED, transaction_id=tx_id, category_id=ids["old_food"], memo="y")
    assert service.validate(ids["a"], [keep]).can_save
    other = _insert(session_factory, ids["a"], memo="z")
    switch = _row(1, state=CHANGED, transaction_id=other, category_id=ids["old_food"], memo="z2")
    assert _fields(service.validate(ids["a"], [switch])) == [(1, FIELD_CATEGORY)]


def test_new_row_on_inactive_account_rejected(
    service: BulkEditService, ids: dict[str, int]
) -> None:
    result = service.validate(ids["dead"], [_row()])
    assert _fields(result) == [(1, FIELD_ROW)]


def test_changed_row_on_inactive_account_allowed(
    service: BulkEditService, session_factory: sessionmaker[Session], ids: dict[str, int]
) -> None:
    tx_id = _insert(session_factory, ids["dead"])
    row = _row(1, state=CHANGED, transaction_id=tx_id, memo="更新")
    assert service.validate(ids["dead"], [row]).can_save


def test_in_screen_duplicate(service: BulkEditService, ids: dict[str, int]) -> None:
    rows = [_row(1), _row(2, memo="  メモ "), _row(3, memo="別")]
    result = service.validate(ids["a"], rows)
    assert _fields(result) == [(2, FIELD_ROW)]
    assert "1行目" in result.errors[0].message


def test_duplicate_with_existing_db_row(
    service: BulkEditService, session_factory: sessionmaker[Session], ids: dict[str, int]
) -> None:
    _insert(session_factory, ids["a"])
    result = service.validate(ids["a"], [_row(1)])
    assert _fields(result) == [(1, FIELD_ROW)]
    # 口座が違えば重複しない
    assert service.validate(ids["b"], [_row(1)]).can_save


def test_changed_row_not_duplicate_of_itself(
    service: BulkEditService, session_factory: sessionmaker[Session], ids: dict[str, int]
) -> None:
    tx_id = _insert(session_factory, ids["a"])
    row = _row(1, state=CHANGED, transaction_id=tx_id, category_id=ids["food"])
    assert service.validate(ids["a"], [row]).can_save


def test_changed_row_duplicate_with_other_existing(
    service: BulkEditService, session_factory: sessionmaker[Session], ids: dict[str, int]
) -> None:
    _insert(session_factory, ids["a"], memo="既存")
    tx_id = _insert(session_factory, ids["a"], memo="自分")
    row = _row(1, state=CHANGED, transaction_id=tx_id, memo="既存")
    assert _fields(service.validate(ids["a"], [row])) == [(1, FIELD_ROW)]


def test_new_row_may_reuse_key_of_deleted_row(
    service: BulkEditService, session_factory: sessionmaker[Session], ids: dict[str, int]
) -> None:
    tx_id = _insert(session_factory, ids["a"])
    rows = [BulkRowDraft(row_no=1, state=DELETED, transaction_id=tx_id), _row(2)]
    assert service.validate(ids["a"], rows).can_save


def test_new_row_may_reuse_old_key_of_changed_row(
    service: BulkEditService, session_factory: sessionmaker[Session], ids: dict[str, int]
) -> None:
    tx_id = _insert(session_factory, ids["a"])
    rows = [_row(1, state=CHANGED, transaction_id=tx_id, memo="変更後"), _row(2)]
    assert service.validate(ids["a"], rows).can_save


def test_deleted_row_only_checks_id(
    service: BulkEditService, session_factory: sessionmaker[Session], ids: dict[str, int]
) -> None:
    tx_id = _insert(session_factory, ids["a"])
    ok = BulkRowDraft(row_no=1, state=DELETED, transaction_id=tx_id, amount=Decimal("0"))
    assert service.validate(ids["a"], [ok]).can_save
    missing = BulkRowDraft(row_no=1, state=DELETED, transaction_id=99999)
    no_id = BulkRowDraft(row_no=2, state=DELETED)
    result = service.validate(ids["a"], [missing, no_id])
    assert _fields(result) == [(1, FIELD_ROW), (2, FIELD_ID)]
    other_account = BulkRowDraft(row_no=1, state=DELETED, transaction_id=tx_id)
    assert _fields(service.validate(ids["b"], [other_account])) == [(1, FIELD_ID)]


def test_id_rules(
    service: BulkEditService, session_factory: sessionmaker[Session], ids: dict[str, int]
) -> None:
    tx_id = _insert(session_factory, ids["a"])
    rows = [
        _row(1, transaction_id=tx_id),  # NEW with id
        _row(2, state=CHANGED, transaction_id=None),
        _row(3, state=CHANGED, transaction_id=tx_id, memo="a"),
        _row(4, state=CHANGED, transaction_id=tx_id, memo="b"),  # same id twice
    ]
    assert _fields(service.validate(ids["a"], rows)) == [
        (1, FIELD_ID),
        (2, FIELD_ID),
        (4, FIELD_ID),
    ]


def _transfer_row(ids: dict[str, int], row_no: int = 1, **overrides: object) -> BulkRowDraft:
    values: dict[str, object] = {
        "type": TransactionType.TRANSFER,
        "amount": Decimal("-1000"),
        "transfer_account_id": ids["b"],
        "memo": "",
    }
    values.update(overrides)
    return _row(row_no, **values)


def _make_pair(session_factory: sessionmaker[Session], ids: dict[str, int]) -> tuple[int, int]:
    result = TransferService(session_factory).create(
        TransferCreate(
            amount=Decimal("1000"),
            from_account_id=ids["a"],
            to_account_id=ids["b"],
            transaction_date=D,
            memo="",
        )
    )
    return result.outgoing.id, result.incoming.id


def test_new_transfer_valid_both_directions(service: BulkEditService, ids: dict[str, int]) -> None:
    rows = [_transfer_row(ids, 1), _transfer_row(ids, 2, amount=Decimal("300"))]
    assert service.validate(ids["a"], rows).can_save


def test_transfer_errors(service: BulkEditService, ids: dict[str, int]) -> None:
    rows = [
        _transfer_row(ids, 1, transfer_account_id=None),
        _transfer_row(ids, 2, transfer_account_id=ids["a"]),
        _transfer_row(ids, 3, transfer_account_id=ids["dead"]),
        _transfer_row(ids, 4, transfer_account_id=99999),
        _transfer_row(ids, 5, category_id=ids["food"]),
        _transfer_row(ids, 6, amount=Decimal("0")),
    ]
    assert _fields(service.validate(ids["a"], rows)) == [
        (1, FIELD_TRANSFER_ACCOUNT),
        (2, FIELD_TRANSFER_ACCOUNT),
        (3, FIELD_TRANSFER_ACCOUNT),
        (4, FIELD_TRANSFER_ACCOUNT),
        (5, FIELD_CATEGORY),
        (6, FIELD_AMOUNT),
    ]


def test_normal_row_rejects_transfer_account(service: BulkEditService, ids: dict[str, int]) -> None:
    result = service.validate(ids["a"], [_row(transfer_account_id=ids["b"])])
    assert _fields(result) == [(1, FIELD_TRANSFER_ACCOUNT)]


def test_new_transfer_duplicates_existing_counterpart_side(
    service: BulkEditService, session_factory: sessionmaker[Session], ids: dict[str, int]
) -> None:
    # 口座B側に同キーの明細が既にある場合、振替行は重複として拒否される。
    _insert(session_factory, ids["b"], amount="1000", memo="", type_="INCOME")
    result = service.validate(ids["a"], [_transfer_row(ids)])
    assert _fields(result) == [(1, FIELD_ROW)]


def test_existing_pair_changed_is_not_duplicate_of_itself(
    service: BulkEditService, session_factory: sessionmaker[Session], ids: dict[str, int]
) -> None:
    outgoing_id, _ = _make_pair(session_factory, ids)
    unchanged = _transfer_row(ids, 1, state=CHANGED, transaction_id=outgoing_id)
    assert service.validate(ids["a"], [unchanged]).can_save
    edited = replace(unchanged, memo="更新")
    assert service.validate(ids["a"], [edited]).can_save


def test_deleted_pair_key_reusable_by_new_rows(
    service: BulkEditService, session_factory: sessionmaker[Session], ids: dict[str, int]
) -> None:
    outgoing_id, _ = _make_pair(session_factory, ids)
    rows = [
        BulkRowDraft(row_no=1, state=DELETED, transaction_id=outgoing_id),
        _transfer_row(ids, 2),
    ]
    assert service.validate(ids["a"], rows).can_save


def test_existing_pair_without_deleting_is_duplicate(
    service: BulkEditService, session_factory: sessionmaker[Session], ids: dict[str, int]
) -> None:
    _make_pair(session_factory, ids)
    assert _fields(service.validate(ids["a"], [_transfer_row(ids)])) == [(1, FIELD_ROW)]


def test_changed_incoming_side_pair(
    service: BulkEditService, session_factory: sessionmaker[Session], ids: dict[str, int]
) -> None:
    _, incoming_id = _make_pair(session_factory, ids)
    # 口座B(入金側)を対象口座として、相手側は口座A。
    row = _transfer_row(
        ids,
        1,
        state=CHANGED,
        transaction_id=incoming_id,
        amount=Decimal("1000"),
        transfer_account_id=ids["a"],
    )
    assert service.validate(ids["b"], [row]).can_save


def test_broken_pair_reported(
    service: BulkEditService, session_factory: sessionmaker[Session], ids: dict[str, int]
) -> None:
    tx_id = _insert(session_factory, ids["a"], amount="-1000", memo="", type_="TRANSFER")
    row = _transfer_row(ids, 1, state=CHANGED, transaction_id=tx_id)
    assert _fields(service.validate(ids["a"], [row])) == [(1, FIELD_ROW)]


def test_changed_transfer_counterpart_inactive_kept_only_if_unchanged(
    service: BulkEditService, session_factory: sessionmaker[Session], ids: dict[str, int]
) -> None:
    with session_factory() as session:
        session.get(Account, ids["b"]).is_active = False  # type: ignore[union-attr]
        session.commit()
    outgoing_id, _ = _make_pair_raw(session_factory, ids)
    keep = _transfer_row(ids, 1, state=CHANGED, transaction_id=outgoing_id)
    assert service.validate(ids["a"], [keep]).can_save


def _make_pair_raw(session_factory: sessionmaker[Session], ids: dict[str, int]) -> tuple[int, int]:
    with session_factory() as session:
        first = Transaction(
            account_id=ids["a"],
            transaction_date=D,
            type="TRANSFER",
            amount=Decimal("-1000"),
            memo="",
        )
        second = Transaction(
            account_id=ids["b"],
            transaction_date=D,
            type="TRANSFER",
            amount=Decimal("1000"),
            memo="",
        )
        session.add_all([first, second])
        session.flush()
        first.linked_transaction_id = second.id
        second.linked_transaction_id = first.id
        session.commit()
        return first.id, second.id


def test_convert_normal_to_transfer_and_back(
    service: BulkEditService, session_factory: sessionmaker[Session], ids: dict[str, int]
) -> None:
    tx_id = _insert(session_factory, ids["a"], amount="-1000", memo="元")
    to_transfer = _transfer_row(ids, 1, state=CHANGED, transaction_id=tx_id)
    assert service.validate(ids["a"], [to_transfer]).can_save
    outgoing_id, _ = _make_pair(session_factory, ids)
    to_normal = _row(1, state=CHANGED, transaction_id=outgoing_id, amount=Decimal("-1000"), memo="")
    assert service.validate(ids["a"], [to_normal]).can_save


def test_validate_does_not_write(
    service: BulkEditService, session_factory: sessionmaker[Session], ids: dict[str, int]
) -> None:
    tx_id = _insert(session_factory, ids["a"])
    before = _count(session_factory)
    rows = [
        _row(1, memo="新規"),
        _transfer_row(ids, 2, memo="振替"),
        BulkRowDraft(row_no=3, state=DELETED, transaction_id=tx_id),
    ]
    assert service.validate(ids["a"], rows).can_save
    assert _count(session_factory) == before
    with session_factory() as session:
        assert session.get(Transaction, tx_id) is not None


@pytest.fixture
def app_log(caplog: pytest.LogCaptureFixture) -> Iterator[pytest.LogCaptureFixture]:
    root = logging.getLogger(ROOT_LOGGER_NAME)
    root.addHandler(caplog.handler)
    caplog.set_level(logging.INFO, logger=ROOT_LOGGER_NAME)
    yield caplog
    root.removeHandler(caplog.handler)


def test_log_has_no_amount_or_memo(
    service: BulkEditService, ids: dict[str, int], app_log: pytest.LogCaptureFixture
) -> None:
    service.validate(ids["a"], [_row(amount=Decimal("-98765"), memo="秘密のメモ")])
    assert app_log.records
    text = app_log.text
    assert "98765" not in text
    assert "秘密のメモ" not in text
