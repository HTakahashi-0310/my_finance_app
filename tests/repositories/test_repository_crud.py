"""全Repositoryの基本CRUD(追加・取得・更新・削除)を確認するテスト(設計書 12.2, P8-06)。"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from sqlalchemy.orm import Session

from app.models import Account, AccountType, Category, CsvFormat, Owner, Transaction
from app.repositories.account_repository import AccountRepository
from app.repositories.csv_format_repository import CsvFormatRepository
from app.repositories.master_repository import (
    AccountTypeRepository,
    CategoryRepository,
    OwnerRepository,
)
from app.repositories.transaction_repository import TransactionRepository


def test_account_type_and_owner_crud(session: Session) -> None:
    types = AccountTypeRepository(session)
    owners = OwnerRepository(session)
    account_type = types.add(AccountType(name="CRUD口座種", display_order=1))
    owner = owners.add(Owner(name="CRUD名義", display_order=1))
    types.flush()

    assert types.get_by_id(account_type.id) is account_type
    assert owners.get_by_id(owner.id) is owner

    account_type.name = "CRUD口座種(更新)"
    owner.name = "CRUD名義(更新)"
    types.flush()
    session.expire_all()
    assert types.get_by_name("CRUD口座種(更新)") is not None
    assert owners.get_by_name("CRUD名義(更新)") is not None

    types.delete(account_type)
    owners.delete(owner)
    types.flush()
    assert types.get_by_id(account_type.id) is None
    assert owners.get_by_id(owner.id) is None


def test_category_crud(session: Session) -> None:
    repository = CategoryRepository(session)
    category = repository.add(Category(name="CRUD分類", type="EXPENSE", display_order=1))
    repository.flush()
    assert repository.get_by_id(category.id) is category

    category.name = "CRUD分類(更新)"
    repository.flush()
    session.expire_all()
    reloaded = repository.get_by_id(category.id)
    assert reloaded is not None and reloaded.name == "CRUD分類(更新)"

    repository.delete(reloaded)
    repository.flush()
    assert repository.get_by_id(category.id) is None


def test_account_and_transaction_crud_keep_decimal_amounts(session: Session) -> None:
    account_type = AccountType(name="CRUD口座種2", display_order=1)
    owner = Owner(name="CRUD名義2", display_order=1)
    session.add_all([account_type, owner])
    session.flush()

    accounts = AccountRepository(session)
    transactions = TransactionRepository(session)
    account = accounts.add(
        Account(
            name="CRUD口座",
            account_type_id=account_type.id,
            owner_id=owner.id,
            current_balance=Decimal("100.00"),
            display_order=1,
        )
    )
    accounts.flush()
    transaction = transactions.add(
        Transaction(
            account_id=account.id,
            transaction_date=date(2026, 12, 1),
            type="EXPENSE",
            amount=Decimal("-123.45"),
            memo="CRUD明細",
            status="CONFIRMED",
        )
    )
    transactions.flush()

    session.expire_all()
    stored = transactions.get_by_id(transaction.id)
    assert stored is not None
    assert stored.amount == Decimal("-123.45")

    stored.amount = Decimal("-200.00")
    transactions.flush()
    session.expire_all()
    updated = transactions.get_by_id(transaction.id)
    assert updated is not None and updated.amount == Decimal("-200.00")

    transactions.delete(updated)
    transactions.flush()
    assert transactions.get_by_id(transaction.id) is None
    # 明細を削除しても口座の現在残高は自動補正されない。
    assert accounts.get_by_id(account.id) is not None
    assert accounts.get_by_id(account.id).current_balance == Decimal("100.00")  # type: ignore[union-attr]


def test_csv_format_crud(session: Session) -> None:
    repository = CsvFormatRepository(session)
    csv_format = repository.add(
        CsvFormat(name="CRUD形式", header_row_no=0, delimiter=",", encoding="UTF-8")
    )
    repository.flush()
    assert repository.get_by_id(csv_format.id) is csv_format

    csv_format.description = "更新後"
    repository.flush()
    session.expire_all()
    reloaded = repository.get_by_name("CRUD形式")
    assert reloaded is not None and reloaded.description == "更新後"

    repository.delete(reloaded)
    repository.flush()
    assert repository.get_by_name("CRUD形式") is None
