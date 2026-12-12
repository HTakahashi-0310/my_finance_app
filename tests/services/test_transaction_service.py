"""TransactionService(検索)のテスト。"""

from __future__ import annotations

import logging
from collections.abc import Iterator
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import Engine, event
from sqlalchemy.orm import Session, sessionmaker

from app.exceptions import (
    DuplicateTransactionError,
    EntityNotFoundError,
    TransferConsistencyError,
    ValidationError,
)
from app.logger import ROOT_LOGGER_NAME, setup_logging, shutdown_logging
from app.models.account import Account
from app.models.enums import TransactionStatus, TransactionType
from app.models.master import AccountType, Category, Owner
from app.models.transaction import Transaction
from app.repositories.transaction_repository import TransactionRepository
from app.schemas.transaction import (
    MAX_PAGE_SIZE,
    TransactionCreate,
    TransactionSearchCriteria,
    TransactionUpdate,
)
from app.services.transaction_service import TransactionService


@pytest.fixture
def ids(session_factory: sessionmaker[Session]) -> dict[str, int]:
    with session_factory() as session:
        account_type = AccountType(name="普通預金", display_order=1)
        owner = Owner(name="本人", display_order=1)
        session.add_all([account_type, owner])
        session.flush()

        def make_account(name: str, *, active: bool = True) -> Account:
            account = Account(
                name=name,
                account_type_id=account_type.id,
                owner_id=owner.id,
                current_balance=Decimal("0"),
                display_order=1,
                is_active=active,
            )
            session.add(account)
            return account

        a = make_account("口座A")
        b = make_account("口座B")
        dead = make_account("廃止口座", active=False)
        parent = Category(name="食費", type="EXPENSE", display_order=1)
        session.add(parent)
        session.flush()
        child = Category(name="外食", type="EXPENSE", parent_id=parent.id, display_order=1)
        salary = Category(name="給与", type="INCOME", display_order=2)
        session.add_all([child, salary])
        session.commit()
        return {
            "a": a.id,
            "b": b.id,
            "dead": dead.id,
            "parent": parent.id,
            "child": child.id,
            "salary": salary.id,
        }


def _add(
    session_factory: sessionmaker[Session],
    account_id: int,
    day: date,
    amount: str,
    *,
    type_: str | None = None,
    category_id: int | None = None,
    memo: str = "",
) -> int:
    value = Decimal(amount)
    with session_factory() as session:
        tx = Transaction(
            account_id=account_id,
            transaction_date=day,
            type=type_ or ("INCOME" if value > 0 else "EXPENSE"),
            amount=value,
            category_id=category_id,
            memo=memo,
        )
        session.add(tx)
        session.commit()
        return tx.id


def _search(
    session_factory: sessionmaker[Session],
    **kwargs: object,
) -> list[int]:
    page = TransactionService(session_factory).search(TransactionSearchCriteria(**kwargs))  # type: ignore[arg-type]
    return [item.id for item in page.items]


def test_empty(session_factory: sessionmaker[Session]) -> None:
    page = TransactionService(session_factory).search(TransactionSearchCriteria())
    assert page.items == ()
    assert page.total_count == 0
    assert page.total_pages == 0


def test_single_filters_and_combination(
    session_factory: sessionmaker[Session], ids: dict[str, int]
) -> None:
    t1 = _add(session_factory, ids["a"], date(2026, 12, 1), "1000", category_id=ids["salary"])
    t2 = _add(session_factory, ids["a"], date(2026, 12, 2), "-500", category_id=ids["child"])
    t3 = _add(session_factory, ids["b"], date(2026, 12, 3), "-300", category_id=ids["parent"])

    assert set(_search(session_factory, account_id=ids["a"])) == {t1, t2}
    assert set(_search(session_factory, type=TransactionType.EXPENSE)) == {t2, t3}
    assert _search(session_factory, category_id=ids["salary"]) == [t1]
    # 子カテゴリは含めない(完全一致)
    assert _search(session_factory, category_id=ids["parent"]) == [t3]
    assert _search(session_factory, account_id=ids["a"], type=TransactionType.EXPENSE) == [t2]
    assert (
        _search(
            session_factory,
            account_id=ids["b"],
            type=TransactionType.EXPENSE,
            category_id=ids["child"],
        )
        == []
    )


def test_date_range_is_inclusive(
    session_factory: sessionmaker[Session], ids: dict[str, int]
) -> None:
    before = _add(session_factory, ids["a"], date(2026, 11, 30), "1")
    start = _add(session_factory, ids["a"], date(2026, 12, 1), "2")
    end = _add(session_factory, ids["a"], date(2026, 12, 31), "3")
    after = _add(session_factory, ids["a"], date(2027, 1, 1), "4")

    result = _search(session_factory, start_date=date(2026, 12, 1), end_date=date(2026, 12, 31))
    assert result == [end, start]
    assert _search(session_factory, start_date=date(2026, 12, 31)) == [after, end]
    assert _search(session_factory, end_date=date(2026, 11, 30)) == [before]


def test_invalid_date_range(session_factory: sessionmaker[Session]) -> None:
    with pytest.raises(ValidationError):
        _search(session_factory, start_date=date(2026, 12, 2), end_date=date(2026, 12, 1))


def test_keyword_partial_match_and_escape(
    session_factory: sessionmaker[Session], ids: dict[str, int]
) -> None:
    lunch = _add(session_factory, ids["a"], date(2026, 12, 1), "-1", memo="ランチ定食")
    pct = _add(session_factory, ids["a"], date(2026, 12, 2), "-2", memo="割引100%")
    under = _add(session_factory, ids["a"], date(2026, 12, 3), "-3", memo="a_b")
    plain = _add(session_factory, ids["a"], date(2026, 12, 4), "-4", memo="axb")
    back = _add(session_factory, ids["a"], date(2026, 12, 5), "-5", memo="c\\d")

    assert _search(session_factory, keyword="定食") == [lunch]
    assert _search(session_factory, keyword="100%") == [pct]
    assert _search(session_factory, keyword="%") == [pct]
    assert _search(session_factory, keyword="a_b") == [under]
    assert _search(session_factory, keyword="_") == [under]
    assert _search(session_factory, keyword="\\") == [back]
    assert plain not in _search(session_factory, keyword="a_b")
    assert len(_search(session_factory, keyword="   ")) == 5


def test_paging_and_order(session_factory: sessionmaker[Session], ids: dict[str, int]) -> None:
    created = [_add(session_factory, ids["a"], date(2026, 12, 1), str(i + 1)) for i in range(2)]
    later = _add(session_factory, ids["a"], date(2026, 12, 2), "9")
    more = [_add(session_factory, ids["a"], date(2026, 11, 1), str(i + 20)) for i in range(2)]
    service = TransactionService(session_factory)

    expected = [later, created[1], created[0], more[1], more[0]]
    p1 = service.search(TransactionSearchCriteria(page=1, page_size=2))
    p2 = service.search(TransactionSearchCriteria(page=2, page_size=2))
    p3 = service.search(TransactionSearchCriteria(page=3, page_size=2))
    p4 = service.search(TransactionSearchCriteria(page=4, page_size=2))
    assert [i.id for i in p1.items] == expected[:2]
    assert [i.id for i in p2.items] == expected[2:4]
    assert [i.id for i in p3.items] == expected[4:]
    assert (p1.total_count, p1.total_pages, p3.total_pages) == (5, 3, 3)
    assert (p2.page, p2.page_size) == (2, 2)
    assert p4.items == ()
    assert p4.total_count == 5


def test_page_limits(session_factory: sessionmaker[Session]) -> None:
    service = TransactionService(session_factory)
    assert service.search(TransactionSearchCriteria(page_size=MAX_PAGE_SIZE)).page_size == 200
    for kwargs in ({"page": 0}, {"page_size": 0}, {"page_size": MAX_PAGE_SIZE + 1}):
        with pytest.raises(ValidationError):
            service.search(TransactionSearchCriteria(**kwargs))  # type: ignore[arg-type]


def test_transfer_pair_info_and_category_names(
    session_factory: sessionmaker[Session], ids: dict[str, int]
) -> None:
    with session_factory() as session:
        out = Transaction(
            account_id=ids["a"],
            transaction_date=date(2026, 12, 5),
            type="TRANSFER",
            amount=Decimal("-1000"),
            memo="移動",
        )
        inn = Transaction(
            account_id=ids["b"],
            transaction_date=date(2026, 12, 5),
            type="TRANSFER",
            amount=Decimal("1000"),
            memo="移動",
        )
        session.add_all([out, inn])
        session.flush()
        out.linked_transaction_id = inn.id
        inn.linked_transaction_id = out.id
        session.commit()
        out_id, in_id = out.id, inn.id
    child_id = _add(session_factory, ids["a"], date(2026, 12, 1), "-50", category_id=ids["child"])
    top_id = _add(session_factory, ids["a"], date(2026, 12, 1), "-60", category_id=ids["parent"])

    items = {
        i.id: i
        for i in TransactionService(session_factory)
        .search(TransactionSearchCriteria(type=None))
        .items
    }
    assert items[out_id].linked_transaction_id == in_id
    assert items[out_id].linked_account_id == ids["b"]
    assert items[out_id].linked_account_name == "口座B"
    assert items[in_id].linked_account_name == "口座A"
    assert items[out_id].type is TransactionType.TRANSFER
    assert items[out_id].status is TransactionStatus.CONFIRMED
    assert items[out_id].category_name is None
    assert items[child_id].category_name == "外食"
    assert items[child_id].parent_category_name == "食費"
    assert items[top_id].parent_category_name is None
    assert items[child_id].linked_account_name is None
    assert items[child_id].amount == Decimal("-50.00")


def test_inactive_account_and_category_are_listed(
    session_factory: sessionmaker[Session], ids: dict[str, int]
) -> None:
    tx = _add(session_factory, ids["dead"], date(2026, 12, 1), "10")
    assert _search(session_factory, account_id=ids["dead"]) == [tx]
    with session_factory() as session:
        category = session.get(Category, ids["child"])
        assert category is not None
        category.is_active = False
        session.commit()
    tx2 = _add(session_factory, ids["a"], date(2026, 12, 2), "-5", category_id=ids["child"])
    assert tx2 in _search(session_factory, category_id=ids["child"])


def test_no_n_plus_one(
    session_factory: sessionmaker[Session], engine: Engine, ids: dict[str, int]
) -> None:
    for i in range(10):
        _add(session_factory, ids["a"], date(2026, 12, 1 + i), "-1", category_id=ids["child"])
    with session_factory() as session:
        for i in range(5):
            out = Transaction(
                account_id=ids["a"],
                transaction_date=date(2026, 12, 20),
                type="TRANSFER",
                amount=Decimal(f"-{i + 100}"),
            )
            inn = Transaction(
                account_id=ids["b"],
                transaction_date=date(2026, 12, 20),
                type="TRANSFER",
                amount=Decimal(f"{i + 100}"),
            )
            session.add_all([out, inn])
            session.flush()
            out.linked_transaction_id = inn.id
            inn.linked_transaction_id = out.id
        session.commit()

    statements: list[str] = []

    def _count(conn: object, cursor: object, statement: str, *args: object) -> None:
        statements.append(statement)

    event.listen(engine, "before_cursor_execute", _count)
    try:
        page = TransactionService(session_factory).search(TransactionSearchCriteria())
    finally:
        event.remove(engine, "before_cursor_execute", _count)
    assert page.total_count == 20
    # 件数クエリ1 + 明細クエリ1 のみ(SAVEPOINT等は含めない)
    selects = [s for s in statements if s.lstrip().upper().startswith("SELECT")]
    assert len(selects) == 2


# ---- P4-03 / P4-04: 登録・更新・削除 ----

D = date(2026, 4, 1)


@pytest.fixture
def app_log(caplog: pytest.LogCaptureFixture) -> Iterator[pytest.LogCaptureFixture]:
    root = logging.getLogger(ROOT_LOGGER_NAME)
    root.addHandler(caplog.handler)
    caplog.set_level(logging.INFO, logger=ROOT_LOGGER_NAME)
    yield caplog
    root.removeHandler(caplog.handler)


def _create(
    ids: dict[str, int],
    **overrides: object,
) -> TransactionCreate:
    values: dict[str, object] = {
        "account_id": ids["a"],
        "transaction_date": D,
        "type": TransactionType.EXPENSE,
        "amount": Decimal("-1000"),
        "category_id": ids["child"],
        "memo": "ランチ",
    }
    values.update(overrides)
    return TransactionCreate(**values)  # type: ignore[arg-type]


def _update(ids: dict[str, int], **overrides: object) -> TransactionUpdate:
    values: dict[str, object] = {
        "account_id": ids["a"],
        "transaction_date": D,
        "type": TransactionType.EXPENSE,
        "amount": Decimal("-1000"),
        "category_id": ids["child"],
        "memo": "ランチ",
    }
    values.update(overrides)
    return TransactionUpdate(**values)  # type: ignore[arg-type]


def _inactive_category(session_factory: sessionmaker[Session], type_: str = "EXPENSE") -> int:
    with session_factory() as session:
        category = Category(name="廃止", type=type_, display_order=9, is_active=False)
        session.add(category)
        session.commit()
        return category.id


def _balance(session_factory: sessionmaker[Session], account_id: int) -> Decimal:
    with session_factory() as session:
        account = session.get(Account, account_id)
        assert account is not None
        return account.current_balance


def test_create_expense_and_income_and_uncategorized(
    session_factory: sessionmaker[Session], ids: dict[str, int]
) -> None:
    service = TransactionService(session_factory)
    expense = service.create(_create(ids))
    assert expense.amount == Decimal("-1000.00")
    assert expense.category_name == "外食"
    assert expense.parent_category_name == "食費"
    assert expense.account_name == "口座A"
    assert expense.linked_transaction_id is None

    income = service.create(
        _create(
            ids,
            type=TransactionType.INCOME,
            amount=Decimal("5000"),
            category_id=ids["salary"],
            memo="給与",
        )
    )
    assert income.amount == Decimal("5000.00")

    none = service.create(_create(ids, category_id=None, memo="未分類"))
    assert none.category_id is None and none.category_name is None
    assert _balance(session_factory, ids["a"]) == Decimal("0")


@pytest.mark.parametrize(
    ("type_", "amount"),
    [
        (TransactionType.INCOME, Decimal("-1")),
        (TransactionType.EXPENSE, Decimal("1")),
        (TransactionType.EXPENSE, Decimal("0")),
        (TransactionType.INCOME, Decimal("0")),
        (TransactionType.INCOME, Decimal("10000000000000.00")),
        (TransactionType.EXPENSE, Decimal("-1.001")),
        (TransactionType.EXPENSE, Decimal("NaN")),
        (TransactionType.EXPENSE, 100.0),
    ],
)
def test_create_rejects_bad_amount(
    session_factory: sessionmaker[Session],
    ids: dict[str, int],
    type_: TransactionType,
    amount: object,
) -> None:
    with pytest.raises(ValidationError):
        TransactionService(session_factory).create(
            _create(ids, type=type_, amount=amount, category_id=None)
        )


def test_create_rejects_transfer(
    session_factory: sessionmaker[Session], ids: dict[str, int]
) -> None:
    with pytest.raises(ValidationError, match="振替"):
        TransactionService(session_factory).create(
            _create(ids, type=TransactionType.TRANSFER, category_id=None)
        )


def test_create_category_rules(session_factory: sessionmaker[Session], ids: dict[str, int]) -> None:
    service = TransactionService(session_factory)
    with pytest.raises(ValidationError):  # EXPENSE に INCOME カテゴリ
        service.create(_create(ids, category_id=ids["salary"]))
    with pytest.raises(ValidationError):  # INCOME に EXPENSE カテゴリ
        service.create(
            _create(ids, type=TransactionType.INCOME, amount=Decimal("1"), category_id=ids["child"])
        )
    with pytest.raises(ValidationError):  # 無効カテゴリ
        service.create(_create(ids, category_id=_inactive_category(session_factory)))
    with pytest.raises(EntityNotFoundError):
        service.create(_create(ids, category_id=99999))


def test_create_account_rules(session_factory: sessionmaker[Session], ids: dict[str, int]) -> None:
    service = TransactionService(session_factory)
    with pytest.raises(ValidationError):
        service.create(_create(ids, account_id=ids["dead"]))
    with pytest.raises(EntityNotFoundError):
        service.create(_create(ids, account_id=99999))


def test_create_duplicate_precheck(
    session_factory: sessionmaker[Session], ids: dict[str, int]
) -> None:
    service = TransactionService(session_factory)
    service.create(_create(ids))
    with pytest.raises(DuplicateTransactionError):
        service.create(_create(ids, category_id=None))  # カテゴリ違いでも重複
    # 金額が違えば登録できる
    service.create(_create(ids, amount=Decimal("-1001")))


def test_create_duplicate_translated_from_db_constraint(
    session_factory: sessionmaker[Session],
    ids: dict[str, int],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service = TransactionService(session_factory)
    service.create(_create(ids))
    monkeypatch.setattr(TransactionRepository, "list_duplicate_candidates", lambda self, **kw: [])
    with pytest.raises(DuplicateTransactionError):
        service.create(_create(ids))
    with session_factory() as session:
        assert session.query(Transaction).count() == 1


def test_create_normalizes_memo_and_uses_it_for_duplicates(
    session_factory: sessionmaker[Session], ids: dict[str, int]
) -> None:
    service = TransactionService(session_factory)
    created = service.create(_create(ids, memo="  ABC   DEF\u3000G  "))
    assert created.memo == "ABC DEF G"
    with pytest.raises(DuplicateTransactionError):
        service.create(_create(ids, memo="ABC DEF G"))
    with pytest.raises(DuplicateTransactionError):
        service.create(_create(ids, memo="ABC  DEF   G "))


def test_update_changes_fields(session_factory: sessionmaker[Session], ids: dict[str, int]) -> None:
    service = TransactionService(session_factory)
    created = service.create(_create(ids))
    updated = service.update(
        created.id,
        _update(
            ids,
            account_id=ids["b"],
            type=TransactionType.INCOME,
            amount=Decimal("300"),
            category_id=ids["salary"],
            memo="  変更   後 ",
            transaction_date=date(2026, 4, 2),
            status=TransactionStatus.PENDING,
        ),
    )
    assert updated.id == created.id
    assert updated.account_name == "口座B"
    assert updated.type == TransactionType.INCOME
    assert updated.amount == Decimal("300.00")
    assert updated.memo == "変更 後"
    assert updated.status == TransactionStatus.PENDING
    assert updated.category_name == "給与"


def test_update_same_values_is_not_duplicate_of_itself(
    session_factory: sessionmaker[Session], ids: dict[str, int]
) -> None:
    service = TransactionService(session_factory)
    created = service.create(_create(ids))
    again = service.update(created.id, _update(ids))
    assert again.id == created.id


def test_update_duplicate_conflict_with_other(
    session_factory: sessionmaker[Session], ids: dict[str, int]
) -> None:
    service = TransactionService(session_factory)
    service.create(_create(ids))
    other = service.create(_create(ids, amount=Decimal("-2000")))
    with pytest.raises(DuplicateTransactionError):
        service.update(other.id, _update(ids))


def test_update_validation_and_not_found(
    session_factory: sessionmaker[Session], ids: dict[str, int]
) -> None:
    service = TransactionService(session_factory)
    created = service.create(_create(ids))
    with pytest.raises(EntityNotFoundError):
        service.update(99999, _update(ids))
    with pytest.raises(ValidationError):
        service.update(created.id, _update(ids, amount=Decimal("1000")))
    with pytest.raises(ValidationError):
        service.update(created.id, _update(ids, amount=Decimal("0")))
    with pytest.raises(ValidationError):  # 区分変更でカテゴリ不整合
        service.update(
            created.id, _update(ids, type=TransactionType.INCOME, amount=Decimal("1000"))
        )
    with pytest.raises(ValidationError):  # 別の無効口座へは変更不可
        service.update(created.id, _update(ids, account_id=ids["dead"]))
    with pytest.raises(ValidationError):
        service.update(created.id, _update(ids, category_id=_inactive_category(session_factory)))


def test_update_keeps_inactive_current_account_and_category(
    session_factory: sessionmaker[Session], ids: dict[str, int]
) -> None:
    dead_category = _inactive_category(session_factory)
    tx_id = _add(
        session_factory,
        ids["dead"],
        D,
        "-500",
        type_="EXPENSE",
        category_id=dead_category,
        memo="旧",
    )
    updated = TransactionService(session_factory).update(
        tx_id,
        _update(
            ids,
            account_id=ids["dead"],
            category_id=dead_category,
            amount=Decimal("-600"),
            memo="旧",
        ),
    )
    assert updated.amount == Decimal("-600.00")


def test_update_and_delete_reject_transfer_side(
    session_factory: sessionmaker[Session], ids: dict[str, int]
) -> None:
    with session_factory() as session:
        out = Transaction(
            account_id=ids["a"], transaction_date=D, type="TRANSFER", amount=Decimal("-100")
        )
        into = Transaction(
            account_id=ids["b"], transaction_date=D, type="TRANSFER", amount=Decimal("100")
        )
        session.add_all([out, into])
        session.flush()
        out.linked_transaction_id = into.id
        into.linked_transaction_id = out.id
        session.commit()
        out_id, into_id = out.id, into.id
    service = TransactionService(session_factory)
    with pytest.raises(TransferConsistencyError):
        service.update(out_id, _update(ids))
    with pytest.raises(TransferConsistencyError):
        service.delete(into_id)
    with session_factory() as session:
        assert session.query(Transaction).count() == 2


def test_update_to_transfer_rejected(
    session_factory: sessionmaker[Session], ids: dict[str, int]
) -> None:
    service = TransactionService(session_factory)
    created = service.create(_create(ids))
    with pytest.raises(ValidationError):
        service.update(created.id, _update(ids, type=TransactionType.TRANSFER, category_id=None))


def test_delete_does_not_change_balance(
    session_factory: sessionmaker[Session], ids: dict[str, int]
) -> None:
    with session_factory() as session:
        account = session.get(Account, ids["a"])
        assert account is not None
        account.current_balance = Decimal("12345.00")
        session.commit()
    service = TransactionService(session_factory)
    created = service.create(_create(ids))
    service.delete(created.id)
    assert _balance(session_factory, ids["a"]) == Decimal("12345.00")
    with session_factory() as session:
        assert session.query(Transaction).count() == 0
    with pytest.raises(EntityNotFoundError):
        service.delete(created.id)


def test_logs_without_memo_or_amount(
    session_factory: sessionmaker[Session],
    ids: dict[str, int],
    app_log: pytest.LogCaptureFixture,
    tmp_path: Path,
) -> None:
    shutdown_logging()
    setup_logging(tmp_path / "logs" / "app.log")
    service = TransactionService(session_factory)
    created = service.create(_create(ids, memo="秘密メモ", amount=Decimal("-7777")))
    service.update(created.id, _update(ids, memo="秘密メモ", amount=Decimal("-7778")))
    service.delete(created.id)
    text = app_log.text
    assert f"transaction_id={created.id}" in text
    assert "登録" in text and "更新" in text and "削除" in text
    assert "秘密メモ" not in text
    assert "7777" not in text and "7778" not in text
    shutdown_logging()
