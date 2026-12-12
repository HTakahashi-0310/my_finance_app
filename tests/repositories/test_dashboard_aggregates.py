"""ダッシュボード向け集計メソッドのRepositoryテスト。"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from sqlalchemy.orm import Session

from app.models import Account, AccountType, Owner, Transaction
from app.repositories.account_repository import AccountRepository
from app.repositories.master_repository import CategoryRepository
from app.repositories.transaction_repository import TransactionRepository


def _accounts(session: Session) -> tuple[Account, Account]:
    at = AccountType(name="種", display_order=1)
    ow = Owner(name="名", display_order=1)
    session.add_all([at, ow])
    session.flush()
    a = Account(name="A", account_type_id=at.id, owner_id=ow.id, current_balance=Decimal("10.10"))
    b = Account(
        name="B",
        account_type_id=at.id,
        owner_id=ow.id,
        current_balance=Decimal("5.20"),
        is_active=False,
    )
    session.add_all([a, b])
    session.flush()
    return a, b


def test_sum_active_balance_and_empty(session: Session) -> None:
    assert AccountRepository(session).sum_active_balance() == Decimal("0.00")
    _accounts(session)
    value = AccountRepository(session).sum_active_balance()
    assert value == Decimal("10.10")
    assert isinstance(value, Decimal)


def test_transaction_aggregates(session: Session) -> None:
    a, b = _accounts(session)
    session.add_all(
        [
            Transaction(
                account_id=a.id,
                transaction_date=date(2026, 1, 31),
                type="INCOME",
                amount=Decimal("0.10"),
            ),
            Transaction(
                account_id=a.id,
                transaction_date=date(2026, 1, 1),
                type="INCOME",
                amount=Decimal("0.20"),
            ),
            Transaction(
                account_id=a.id,
                transaction_date=date(2026, 2, 1),
                type="EXPENSE",
                amount=Decimal("-3"),
            ),
            Transaction(
                account_id=b.id,
                transaction_date=date(2026, 2, 2),
                type="TRANSFER",
                amount=Decimal("-9"),
            ),
        ]
    )
    session.flush()
    repo = TransactionRepository(session)
    rows = repo.sum_by_month_and_type(start_date=date(2026, 1, 1), end_date=date(2026, 2, 28))
    assert sorted(rows) == [
        ("2026-01", "INCOME", Decimal("0.30")),
        ("2026-02", "EXPENSE", Decimal("-3.00")),
    ]
    assert repo.sum_expense_by_category(
        start_date=date(2026, 1, 1), end_date=date(2026, 12, 31)
    ) == [(None, Decimal("-3.00"))]
    # active only: account B transfer excluded
    assert sorted(repo.sum_active_accounts_after_by_month(after_date=date(2026, 1, 31))) == [
        ("2026-02", Decimal("-3.00"))
    ]
    assert repo.min_transaction_date() == date(2026, 1, 1)


def test_list_hierarchy(session: Session) -> None:
    from app.models import Category

    parent = Category(name="親", type="EXPENSE")
    session.add(parent)
    session.flush()
    session.add(Category(name="子", type="EXPENSE", parent_id=parent.id, is_active=False))
    session.flush()
    rows = CategoryRepository(session).list_hierarchy()
    assert sorted((n, p) for _, n, p in rows) == [("子", parent.id), ("親", None)]
