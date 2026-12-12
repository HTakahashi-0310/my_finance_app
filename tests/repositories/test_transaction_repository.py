"""取引明細Repositoryのテスト。"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from uuid import uuid4

from sqlalchemy import inspect
from sqlalchemy.orm import Session

from app.models import (
    Account,
    AccountType,
    Category,
    Owner,
    Transaction,
)
from app.repositories.transaction_repository import (
    TransactionRepository,
)


def unique_name(prefix: str) -> str:
    """テスト内で重複しない名称を生成する。"""
    return f"{prefix}-{uuid4().hex}"


def create_accounts(
    session: Session,
) -> tuple[Account, Account]:
    """振替テスト用の2口座を作成する。"""
    account_type = AccountType(
        name=unique_name("口座種"),
        display_order=1,
    )
    owner = Owner(
        name=unique_name("名義"),
        display_order=1,
    )
    session.add_all([account_type, owner])
    session.flush()

    first = Account(
        name="口座A",
        account_type_id=account_type.id,
        owner_id=owner.id,
        current_balance=Decimal("1000.00"),
        display_order=1,
    )
    second = Account(
        name="口座B",
        account_type_id=account_type.id,
        owner_id=owner.id,
        current_balance=Decimal("2000.00"),
        display_order=2,
    )
    session.add_all([first, second])
    session.flush()
    return first, second


def test_transaction_repository_finds_duplicate(
    session: Session,
) -> None:
    """設計書指定の重複キーで既存明細を検索できる。"""
    account, _ = create_accounts(session)
    transaction = Transaction(
        account_id=account.id,
        transaction_date=date(2026, 12, 1),
        type="EXPENSE",
        amount=Decimal("-500.00"),
        memo="昼食",
        status="CONFIRMED",
    )
    session.add(transaction)
    session.flush()

    repository = TransactionRepository(session)

    duplicate = repository.find_duplicate(
        account_id=account.id,
        transaction_date=date(2026, 12, 1),
        amount=Decimal("-500.00"),
        memo="昼食",
    )
    excluded = repository.find_duplicate(
        account_id=account.id,
        transaction_date=date(2026, 12, 1),
        amount=Decimal("-500.00"),
        memo="昼食",
        exclude_id=transaction.id,
    )
    missing = repository.find_duplicate(
        account_id=account.id,
        transaction_date=date(2026, 12, 1),
        amount=Decimal("-501.00"),
        memo="昼食",
    )

    assert duplicate is transaction
    assert excluded is None
    assert missing is None


def test_transaction_repository_lists_by_account(
    session: Session,
) -> None:
    """口座別明細を取引日とIDの降順で取得する。"""
    account, other_account = create_accounts(session)
    session.add_all(
        [
            Transaction(
                account_id=account.id,
                transaction_date=date(2026, 12, 1),
                type="INCOME",
                amount=Decimal("100.00"),
                memo="古い明細",
            ),
            Transaction(
                account_id=account.id,
                transaction_date=date(2026, 12, 3),
                type="EXPENSE",
                amount=Decimal("-50.00"),
                memo="新しい明細",
            ),
            Transaction(
                account_id=other_account.id,
                transaction_date=date(2026, 12, 4),
                type="INCOME",
                amount=Decimal("999.00"),
                memo="別口座",
            ),
        ]
    )
    session.flush()

    repository = TransactionRepository(session)
    transactions = list(repository.list_by_account(account.id))

    assert [item.memo for item in transactions] == [
        "新しい明細",
        "古い明細",
    ]


def test_transaction_repository_lists_date_range(
    session: Session,
) -> None:
    """開始日と終了日を含む期間で検索できる。"""
    first_account, second_account = create_accounts(session)
    session.add_all(
        [
            Transaction(
                account_id=first_account.id,
                transaction_date=date(2026, 11, 30),
                type="INCOME",
                amount=Decimal("10.00"),
                memo="期間外前",
            ),
            Transaction(
                account_id=first_account.id,
                transaction_date=date(2026, 12, 1),
                type="INCOME",
                amount=Decimal("20.00"),
                memo="開始日",
            ),
            Transaction(
                account_id=first_account.id,
                transaction_date=date(2026, 12, 31),
                type="EXPENSE",
                amount=Decimal("-30.00"),
                memo="終了日",
            ),
            Transaction(
                account_id=second_account.id,
                transaction_date=date(2026, 12, 10),
                type="INCOME",
                amount=Decimal("40.00"),
                memo="別口座期間内",
            ),
        ]
    )
    session.flush()

    repository = TransactionRepository(session)

    all_accounts = list(
        repository.list_by_date_range(
            start_date=date(2026, 12, 1),
            end_date=date(2026, 12, 31),
        )
    )
    first_only = list(
        repository.list_by_date_range(
            start_date=date(2026, 12, 1),
            end_date=date(2026, 12, 31),
            account_id=first_account.id,
        )
    )

    assert {item.memo for item in all_accounts} == {
        "開始日",
        "終了日",
        "別口座期間内",
    }
    assert {item.memo for item in first_only} == {
        "開始日",
        "終了日",
    }


def test_transaction_repository_eager_loads_relations(
    session: Session,
) -> None:
    """口座、カテゴリ、振替相手をeager loadする。"""
    account, other_account = create_accounts(session)
    category = Category(
        name=unique_name("給与"),
        type="INCOME",
    )
    session.add(category)
    session.flush()

    incoming = Transaction(
        account_id=other_account.id,
        transaction_date=date(2026, 12, 1),
        type="TRANSFER",
        amount=Decimal("100.00"),
        memo="関連読込",
    )
    session.add(incoming)
    session.flush()

    transaction = Transaction(
        account_id=account.id,
        transaction_date=date(2026, 12, 1),
        type="INCOME",
        amount=Decimal("300000.00"),
        category_id=category.id,
        linked_transaction_id=incoming.id,
        memo="給与",
    )
    session.add(transaction)
    session.flush()

    transaction_id = transaction.id
    session.expire_all()

    repository = TransactionRepository(session)
    loaded = repository.get_with_relations(transaction_id)

    assert loaded is not None
    unloaded = inspect(loaded).unloaded
    assert "account" not in unloaded
    assert "category" not in unloaded
    assert "linked_transaction" not in unloaded
    assert loaded.category is not None
    assert loaded.linked_transaction is not None


def test_transaction_repository_finds_transfer_pair(
    session: Session,
) -> None:
    """相互参照された振替ペアを取得できる。"""
    first_account, second_account = create_accounts(session)

    outgoing = Transaction(
        account_id=first_account.id,
        transaction_date=date(2026, 12, 5),
        type="TRANSFER",
        amount=Decimal("-1000.00"),
        memo="振替",
    )
    incoming = Transaction(
        account_id=second_account.id,
        transaction_date=date(2026, 12, 5),
        type="TRANSFER",
        amount=Decimal("1000.00"),
        memo="振替",
    )
    session.add_all([outgoing, incoming])
    session.flush()

    outgoing.linked_transaction_id = incoming.id
    incoming.linked_transaction_id = outgoing.id
    session.flush()

    repository = TransactionRepository(session)
    pair = repository.find_transfer_pair(outgoing.id)

    assert pair is not None
    first, second = pair
    assert first.id == outgoing.id
    assert second.id == incoming.id
    assert first.linked_transaction_id == second.id
    assert second.linked_transaction_id == first.id


def test_transaction_repository_returns_none_for_one_way_link(
    session: Session,
) -> None:
    """片方向リンクは整合したペアとして返さない。"""
    first_account, second_account = create_accounts(session)

    outgoing = Transaction(
        account_id=first_account.id,
        transaction_date=date(2026, 12, 6),
        type="TRANSFER",
        amount=Decimal("-500.00"),
        memo="片方向",
    )
    incoming = Transaction(
        account_id=second_account.id,
        transaction_date=date(2026, 12, 6),
        type="TRANSFER",
        amount=Decimal("500.00"),
        memo="片方向",
    )
    session.add_all([outgoing, incoming])
    session.flush()

    outgoing.linked_transaction_id = incoming.id
    session.flush()

    repository = TransactionRepository(session)

    assert repository.find_transfer_pair(outgoing.id) is None


def test_transaction_repository_lists_pair_candidates(
    session: Session,
) -> None:
    """指定された2つのIDに対応する明細を取得する。"""
    first_account, second_account = create_accounts(session)

    first = Transaction(
        account_id=first_account.id,
        transaction_date=date(2026, 12, 7),
        type="TRANSFER",
        amount=Decimal("-250.00"),
        memo="候補A",
    )
    second = Transaction(
        account_id=second_account.id,
        transaction_date=date(2026, 12, 7),
        type="TRANSFER",
        amount=Decimal("250.00"),
        memo="候補B",
    )
    session.add_all([first, second])
    session.flush()

    repository = TransactionRepository(session)
    candidates = list(
        repository.list_transfer_pair_candidates(
            second.id,
            first.id,
        )
    )

    assert [item.id for item in candidates] == sorted([first.id, second.id])


def test_transaction_repository_lists_duplicate_candidates(
    session: Session,
) -> None:
    """重複キーに一致する既存明細を一覧取得できる。"""
    account, _ = create_accounts(session)
    transaction = Transaction(
        account_id=account.id,
        transaction_date=date(2026, 12, 8),
        type="EXPENSE",
        amount=Decimal("-700.00"),
        memo="重複候補",
    )
    session.add(transaction)
    session.flush()

    repository = TransactionRepository(session)
    candidates = list(
        repository.list_duplicate_candidates(
            account_id=account.id,
            transaction_date=date(2026, 12, 8),
            amount=Decimal("-700.00"),
            memo="重複候補",
        )
    )

    assert candidates == [transaction]


def test_transaction_repository_lists_duplicate_keys_by_account_and_range(
    session: Session,
) -> None:
    """口座と取引日範囲(両端を含む)で重複キーを一括取得できる。"""
    account, other = create_accounts(session)
    rows = [
        (account.id, date(2026, 12, 1), "-500.00", "範囲内"),
        (account.id, date(2026, 12, 10), "-600.00", ""),
        (account.id, date(2026, 11, 30), "-1.00", "範囲外"),
        (account.id, date(2026, 12, 11), "-2.00", "範囲外"),
        (other.id, date(2026, 12, 5), "-3.00", "別口座"),
    ]
    for account_id, day, amount, memo in rows:
        session.add(
            Transaction(
                account_id=account_id,
                transaction_date=day,
                type="EXPENSE",
                amount=Decimal(amount),
                memo=memo,
            )
        )
    session.flush()

    keys = TransactionRepository(session).list_duplicate_keys(
        account_id=account.id,
        start_date=date(2026, 12, 1),
        end_date=date(2026, 12, 10),
    )

    assert keys == {
        (date(2026, 12, 1), Decimal("-500"), "範囲内"),
        (date(2026, 12, 10), Decimal("-600"), ""),
    }
