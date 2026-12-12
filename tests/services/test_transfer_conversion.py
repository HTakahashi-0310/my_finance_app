"""通常明細と振替の区分変換(P4-07)のテスト。"""

from __future__ import annotations

import logging
from collections.abc import Iterator
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.exceptions import (
    DuplicateTransactionError,
    TransferConsistencyError,
    ValidationError,
)
from app.logger import ROOT_LOGGER_NAME
from app.models.account import Account
from app.models.enums import TransactionType
from app.models.master import AccountType, Category, Owner
from app.models.transaction import Transaction
from app.schemas.transaction import TransactionCreate, TransferCreate
from app.services.transaction_service import TransactionService
from app.services.transfer_service import TransferService

D = date(2026, 4, 1)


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
        expense = Category(name="食費", type="EXPENSE", display_order=1)
        income = Category(name="給与", type="INCOME", display_order=2)
        session.add_all([expense, income])
        session.flush()
        result["expense_cat"] = expense.id
        result["income_cat"] = income.id
        session.commit()
        return result


@pytest.fixture
def app_log(caplog: pytest.LogCaptureFixture) -> Iterator[pytest.LogCaptureFixture]:
    root = logging.getLogger(ROOT_LOGGER_NAME)
    root.addHandler(caplog.handler)
    caplog.set_level(logging.INFO, logger=ROOT_LOGGER_NAME)
    yield caplog
    root.removeHandler(caplog.handler)


def _normal(
    ids: dict[str, int], amount: str = "-1000", account: str = "a", memo: str = "メモ"
) -> TransactionCreate:
    value = Decimal(amount)
    return TransactionCreate(
        account_id=ids[account],
        transaction_date=D,
        type=TransactionType.EXPENSE if value < 0 else TransactionType.INCOME,
        amount=value,
        category_id=ids["expense_cat"] if value < 0 else ids["income_cat"],
        memo=memo,
    )


def _transfer(ids: dict[str, int], **overrides: object) -> TransferCreate:
    values: dict[str, object] = {
        "amount": Decimal("1000"),
        "from_account_id": ids["a"],
        "to_account_id": ids["b"],
        "transaction_date": D,
        "memo": "メモ",
    }
    values.update(overrides)
    return TransferCreate(**values)  # type: ignore[arg-type]


def _rows(session_factory: sessionmaker[Session]) -> list[tuple[object, ...]]:
    with session_factory() as session:
        return [
            (t.id, t.account_id, t.type, t.amount, t.category_id, t.linked_transaction_id)
            for t in session.scalars(select(Transaction).order_by(Transaction.id))
        ]


def _balances(session_factory: sessionmaker[Session]) -> list[Decimal]:
    with session_factory() as session:
        return [a.current_balance for a in session.scalars(select(Account).order_by(Account.id))]


# ---- 通常明細 -> 振替 ----


def test_to_transfer_success(session_factory: sessionmaker[Session], ids: dict[str, int]) -> None:
    created = TransactionService(session_factory).create(_normal(ids))
    balances = _balances(session_factory)
    result = TransferService(session_factory).convert_to_transfer(created.id, _transfer(ids))

    out, inc = result.outgoing, result.incoming
    assert out.amount == Decimal("-1000") and inc.amount == Decimal("1000")
    assert out.linked_transaction_id == inc.id and inc.linked_transaction_id == out.id
    assert out.type == inc.type == TransactionType.TRANSFER
    rows = _rows(session_factory)
    assert len(rows) == 2
    assert {row[2] for row in rows} == {TransactionType.TRANSFER.value}
    assert _balances(session_factory) == balances


def test_to_transfer_same_key_not_self_duplicate(
    session_factory: sessionmaker[Session], ids: dict[str, int]
) -> None:
    created = TransactionService(session_factory).create(_normal(ids, memo="同一"))
    result = TransferService(session_factory).convert_to_transfer(
        created.id, _transfer(ids, memo="同一")
    )
    assert result.outgoing.account_id == ids["a"]
    assert result.outgoing.memo == "同一"


def test_to_transfer_logs_ids_only(
    session_factory: sessionmaker[Session], ids: dict[str, int], app_log: pytest.LogCaptureFixture
) -> None:
    created = TransactionService(session_factory).create(_normal(ids, memo="秘密メモ"))
    TransferService(session_factory).convert_to_transfer(
        created.id, _transfer(ids, memo="秘密メモ")
    )
    text = "\n".join(r.getMessage() for r in app_log.records)
    assert f"original_id={created.id}" in text
    assert "秘密メモ" not in text and "1000" not in text


@pytest.mark.parametrize("failure", ["same", "dead", "duplicate"])
def test_to_transfer_failure_keeps_original(
    session_factory: sessionmaker[Session], ids: dict[str, int], failure: str
) -> None:
    created = TransactionService(session_factory).create(_normal(ids))
    data = _transfer(ids)
    expected: type[Exception] = ValidationError
    if failure == "same":
        data = _transfer(ids, to_account_id=ids["a"])
    elif failure == "dead":
        data = _transfer(ids, to_account_id=ids["dead"])
    else:
        TransactionService(session_factory).create(_normal(ids, amount="1000", account="b"))
        expected = DuplicateTransactionError
    before = _rows(session_factory)
    with pytest.raises(expected):
        TransferService(session_factory).convert_to_transfer(created.id, data)
    assert _rows(session_factory) == before


def test_to_transfer_rejects_transfer_side(
    session_factory: sessionmaker[Session], ids: dict[str, int]
) -> None:
    service = TransferService(session_factory)
    pair = service.create(_transfer(ids))
    before = _rows(session_factory)
    for side in (pair.outgoing, pair.incoming):
        with pytest.raises(TransferConsistencyError):
            service.convert_to_transfer(side.id, _transfer(ids, memo="別"))
    assert _rows(session_factory) == before


# ---- 振替 -> 通常明細 ----


@pytest.mark.parametrize("side", ["outgoing", "incoming"])
def test_to_normal_success_from_either_side(
    session_factory: sessionmaker[Session], ids: dict[str, int], side: str
) -> None:
    service = TransferService(session_factory)
    pair = service.create(_transfer(ids))
    balances = _balances(session_factory)
    source = getattr(pair, side)
    result = service.convert_to_normal(source.id, _normal(ids))

    assert result.type == TransactionType.EXPENSE
    assert result.amount == Decimal("-1000")
    assert result.linked_transaction_id is None
    rows = _rows(session_factory)
    assert [row[0] for row in rows] == [result.id]
    assert _balances(session_factory) == balances


def test_to_normal_same_key_not_self_duplicate(
    session_factory: sessionmaker[Session], ids: dict[str, int]
) -> None:
    service = TransferService(session_factory)
    pair = service.create(_transfer(ids))
    result = service.convert_to_normal(pair.incoming.id, _normal(ids, "1000", "b"))
    assert result.type == TransactionType.INCOME
    assert result.account_id == ids["b"]


def test_to_normal_logs_ids_only(
    session_factory: sessionmaker[Session], ids: dict[str, int], app_log: pytest.LogCaptureFixture
) -> None:
    service = TransferService(session_factory)
    pair = service.create(_transfer(ids, memo="秘密メモ"))
    result = service.convert_to_normal(pair.outgoing.id, _normal(ids, memo="秘密メモ"))
    text = "\n".join(r.getMessage() for r in app_log.records)
    assert f"new_id={result.id}" in text
    assert "秘密メモ" not in text


@pytest.mark.parametrize("failure", ["category", "inactive", "duplicate", "sign"])
def test_to_normal_failure_keeps_pair(
    session_factory: sessionmaker[Session], ids: dict[str, int], failure: str
) -> None:
    service = TransferService(session_factory)
    pair = service.create(_transfer(ids))
    data = _normal(ids)
    expected: type[Exception] = ValidationError
    if failure == "category":
        data = TransactionCreate(
            account_id=ids["a"],
            transaction_date=D,
            type=TransactionType.EXPENSE,
            amount=Decimal("-1000"),
            category_id=ids["income_cat"],
        )
    elif failure == "inactive":
        data = _normal(ids, account="dead")
    elif failure == "sign":
        data = _normal(ids)
        data = TransactionCreate(
            account_id=data.account_id,
            transaction_date=D,
            type=TransactionType.EXPENSE,
            amount=Decimal("1000"),
            category_id=None,
        )
    else:
        TransactionService(session_factory).create(_normal(ids, amount="-1000", memo="他"))
        data = _normal(ids, memo="他")
        expected = DuplicateTransactionError
    before = _rows(session_factory)
    with pytest.raises(expected):
        service.convert_to_normal(pair.outgoing.id, data)
    assert _rows(session_factory) == before
    assert {row[0] for row in before} >= {pair.outgoing.id, pair.incoming.id}


def test_to_normal_rejects_normal_transaction(
    session_factory: sessionmaker[Session], ids: dict[str, int]
) -> None:
    created = TransactionService(session_factory).create(_normal(ids))
    before = _rows(session_factory)
    with pytest.raises(TransferConsistencyError):
        TransferService(session_factory).convert_to_normal(created.id, _normal(ids, memo="別"))
    assert _rows(session_factory) == before


def test_to_normal_rejects_transfer_type(
    session_factory: sessionmaker[Session], ids: dict[str, int]
) -> None:
    service = TransferService(session_factory)
    pair = service.create(_transfer(ids))
    data = TransactionCreate(
        account_id=ids["a"],
        transaction_date=D,
        type=TransactionType.TRANSFER,
        amount=Decimal("-1000"),
        category_id=None,
    )
    with pytest.raises(ValidationError):
        service.convert_to_normal(pair.outgoing.id, data)
    assert len(_rows(session_factory)) == 2
