"""口座Repositoryのテスト。"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import inspect
from sqlalchemy.orm import Session

from app.models import (
    Account,
    AccountType,
    Owner,
    Transaction,
)
from app.repositories.account_repository import (
    AccountRepository,
)


def unique_name(prefix: str) -> str:
    """テスト内で重複しない名称を生成する。"""
    return f"{prefix}-{uuid4().hex}"


def create_master_data(
    session: Session,
) -> tuple[AccountType, Owner]:
    """一意な口座種と名義を登録する。"""
    account_type = AccountType(
        name=unique_name("口座種"),
        display_order=1,
        is_active=True,
    )
    owner = Owner(
        name=unique_name("名義"),
        display_order=1,
        is_active=True,
    )
    session.add_all([account_type, owner])
    session.flush()
    return account_type, owner


def create_account(
    session: Session,
    *,
    name: str,
    display_order: int,
    is_active: bool = True,
) -> Account:
    """テスト用口座を登録する。"""
    account_type, owner = create_master_data(session)
    account = Account(
        name=name,
        account_type_id=account_type.id,
        owner_id=owner.id,
        current_balance=Decimal("1000.00"),
        display_order=display_order,
        is_active=is_active,
    )
    session.add(account)
    session.flush()
    return account


def test_account_repository_loads_master_data_eagerly(
    session: Session,
) -> None:
    """口座種と名義をeager loadして取得できる。"""
    account = create_account(
        session,
        name="給与口座",
        display_order=1,
    )
    account_id = account.id
    session.expire_all()

    repository = AccountRepository(session)
    loaded = repository.get_with_master_data(account_id)

    assert loaded is not None
    assert "account_type" not in inspect(loaded).unloaded
    assert "owner" not in inspect(loaded).unloaded
    assert loaded.account_type_id == loaded.account_type.id
    assert loaded.owner_id == loaded.owner.id


def test_account_repository_lists_only_active_accounts(
    session: Session,
) -> None:
    """既定では有効口座だけを表示順で返す。"""
    account_type, owner = create_master_data(session)

    active_b = Account(
        name="口座B",
        account_type_id=account_type.id,
        owner_id=owner.id,
        current_balance=Decimal("200.00"),
        display_order=2,
        is_active=True,
    )
    active_a = Account(
        name="口座A",
        account_type_id=account_type.id,
        owner_id=owner.id,
        current_balance=Decimal("100.00"),
        display_order=1,
        is_active=True,
    )
    inactive = Account(
        name="無効口座",
        account_type_id=account_type.id,
        owner_id=owner.id,
        current_balance=Decimal("0.00"),
        display_order=0,
        is_active=False,
    )
    session.add_all([active_b, active_a, inactive])
    session.flush()

    repository = AccountRepository(session)
    active_items = list(repository.list_ordered())
    all_items = list(repository.list_ordered(include_inactive=True))

    assert active_items == [active_a, active_b]
    assert all_items == [inactive, active_a, active_b]


def test_account_repository_filters_by_owner(
    session: Session,
) -> None:
    """指定した名義の口座だけを取得する。"""
    account_type = AccountType(
        name=unique_name("口座種"),
    )
    first_owner = Owner(name=unique_name("名義A"))
    second_owner = Owner(name=unique_name("名義B"))
    session.add_all([account_type, first_owner, second_owner])
    session.flush()

    first_account = Account(
        name="対象口座",
        account_type_id=account_type.id,
        owner_id=first_owner.id,
        current_balance=Decimal("1.00"),
    )
    second_account = Account(
        name="対象外口座",
        account_type_id=account_type.id,
        owner_id=second_owner.id,
        current_balance=Decimal("2.00"),
    )
    session.add_all([first_account, second_account])
    session.flush()

    repository = AccountRepository(session)
    found = list(repository.list_by_owner(first_owner.id))

    assert found == [first_account]


def test_account_repository_filters_by_account_type(
    session: Session,
) -> None:
    """指定した口座種の口座だけを取得する。"""
    first_type = AccountType(
        name=unique_name("銀行口座"),
    )
    second_type = AccountType(
        name=unique_name("証券口座"),
    )
    owner = Owner(name=unique_name("名義"))
    session.add_all([first_type, second_type, owner])
    session.flush()

    first_account = Account(
        name="銀行",
        account_type_id=first_type.id,
        owner_id=owner.id,
    )
    second_account = Account(
        name="証券",
        account_type_id=second_type.id,
        owner_id=owner.id,
    )
    session.add_all([first_account, second_account])
    session.flush()

    repository = AccountRepository(session)
    found = list(repository.list_by_account_type(first_type.id))

    assert found == [first_account]


def test_account_repository_updates_balance_with_decimal(
    session: Session,
) -> None:
    """Decimalによって口座残高を更新できる。"""
    account = create_account(
        session,
        name="残高更新口座",
        display_order=1,
    )
    repository = AccountRepository(session)

    repository.update_balance(
        account,
        Decimal("987654.32"),
    )
    repository.flush()

    account_id = account.id
    session.expire_all()
    loaded = session.get(Account, account_id)

    assert loaded is not None
    assert isinstance(loaded.current_balance, Decimal)
    assert loaded.current_balance == Decimal("987654.32")


def test_account_repository_rejects_float_balance(
    session: Session,
) -> None:
    """floatによる残高更新を拒否する。"""
    account = create_account(
        session,
        name="型検証口座",
        display_order=1,
    )
    repository = AccountRepository(session)

    with pytest.raises(
        TypeError,
        match="new_balance must be a Decimal",
    ):
        repository.update_balance(
            account,
            100.25,  # type: ignore[arg-type]
        )


def test_account_repository_deactivates_account(
    session: Session,
) -> None:
    """口座を物理削除せず無効化できる。"""
    account = create_account(
        session,
        name="無効化口座",
        display_order=1,
    )
    repository = AccountRepository(session)

    repository.deactivate(account)
    repository.flush()

    assert account.is_active is False
    assert list(repository.list_ordered()) == []
    assert list(repository.list_ordered(include_inactive=True)) == [account]


def test_account_repository_counts_transactions(
    session: Session,
) -> None:
    """指定口座に属する明細件数を取得できる。"""
    account = create_account(
        session,
        name="明細件数口座",
        display_order=1,
    )
    session.add_all(
        [
            Transaction(
                account_id=account.id,
                transaction_date=date(2026, 12, 1),
                type="INCOME",
                amount=Decimal("1000.00"),
                memo="給与",
            ),
            Transaction(
                account_id=account.id,
                transaction_date=date(2026, 12, 2),
                type="EXPENSE",
                amount=Decimal("-200.00"),
                memo="食費",
            ),
        ]
    )
    session.flush()

    repository = AccountRepository(session)

    assert repository.count_transactions(account.id) == 2
    assert repository.count_transactions(999_999) == 0


def test_repository_does_not_commit_balance_update(
    session: Session,
) -> None:
    """Repositoryは残高更新時にcommitを実行しない。"""
    account = create_account(
        session,
        name="未コミット確認口座",
        display_order=1,
    )
    repository = AccountRepository(session)

    repository.update_balance(
        account,
        Decimal("500.00"),
    )
    repository.flush()

    assert session.in_transaction() is True
