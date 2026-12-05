"""SQLAlchemyモデルとDB制約のテスト。"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import (
    Account,
    AccountType,
    Category,
    CsvFormat,
    CsvFormatColumn,
    CsvImportHistory,
    Owner,
    Transaction,
)


def unique_name(prefix: str) -> str:
    """テスト内で重複しない名称を生成する。"""
    return f"{prefix}-{uuid4().hex}"


def create_account_dependencies(
    session: Session,
    *,
    account_type_name: str | None = None,
    owner_name: str | None = None,
) -> tuple[AccountType, Owner]:
    """口座作成に必要な口座種と名義を登録する。"""
    account_type = AccountType(
        name=account_type_name or unique_name("口座種"),
        display_order=1,
        is_active=True,
    )
    owner = Owner(
        name=owner_name or unique_name("名義"),
        display_order=1,
        is_active=True,
    )
    session.add_all([account_type, owner])
    session.flush()
    return account_type, owner


def create_account(
    session: Session,
    *,
    name: str | None = None,
    balance: Decimal = Decimal("1000.25"),
) -> Account:
    """一意なマスタを持つテスト用口座を登録する。"""
    account_type, owner = create_account_dependencies(session)
    account = Account(
        name=name or unique_name("口座"),
        account_type_id=account_type.id,
        owner_id=owner.id,
        current_balance=balance,
        display_order=1,
        is_active=True,
    )
    session.add(account)
    session.flush()
    return account


def test_account_balance_is_loaded_as_decimal(session: Session) -> None:
    """口座残高はfloatではなくDecimalとして読み込まれる。"""
    account = create_account(session, balance=Decimal("1000.25"))
    account_id = account.id
    session.expire_all()

    loaded = session.get(Account, account_id)

    assert loaded is not None
    assert isinstance(loaded.current_balance, Decimal)
    assert loaded.current_balance == Decimal("1000.25")


def test_account_default_balance_is_decimal_zero(session: Session) -> None:
    """残高未指定時はDecimalの0.00として保存される。"""
    account_type, owner = create_account_dependencies(session)
    account = Account(
        name=unique_name("既定残高口座"),
        account_type_id=account_type.id,
        owner_id=owner.id,
    )
    session.add(account)
    session.flush()
    account_id = account.id
    session.expire_all()

    loaded = session.get(Account, account_id)

    assert loaded is not None
    assert isinstance(loaded.current_balance, Decimal)
    assert loaded.current_balance == Decimal("0.00")


def test_account_type_name_must_be_unique(session: Session) -> None:
    """口座種名の重複は一意制約で拒否される。"""
    duplicated_name = unique_name("重複口座種")
    session.add_all([AccountType(name=duplicated_name), AccountType(name=duplicated_name)])

    with pytest.raises(IntegrityError):
        session.flush()
    session.rollback()


def test_owner_name_must_be_unique(session: Session) -> None:
    """名義名の重複は一意制約で拒否される。"""
    duplicated_name = unique_name("重複名義")
    session.add_all([Owner(name=duplicated_name), Owner(name=duplicated_name)])

    with pytest.raises(IntegrityError):
        session.flush()
    session.rollback()


@pytest.mark.parametrize("invalid_type", ["TRANSFER", "UNKNOWN", ""])
def test_category_type_check_constraint_rejects_invalid_values(
    session: Session,
    invalid_type: str,
) -> None:
    """カテゴリ区分はINCOMEまたはEXPENSEに限定される。"""
    session.add(Category(name=unique_name("不正カテゴリ"), type=invalid_type))

    with pytest.raises(IntegrityError):
        session.flush()
    session.rollback()


def test_category_cannot_set_itself_as_parent(session: Session) -> None:
    """カテゴリ自身を直接の親には設定できない。"""
    category = Category(name=unique_name("自己参照カテゴリ"), type="EXPENSE")
    session.add(category)
    session.flush()
    category.parent_id = category.id

    with pytest.raises(IntegrityError):
        session.flush()
    session.rollback()


def test_category_parent_foreign_key_is_enforced(session: Session) -> None:
    """存在しない親カテゴリは指定できない。"""
    session.add(
        Category(
            name=unique_name("親なしカテゴリ"),
            type="EXPENSE",
            parent_id=999_999,
        )
    )

    with pytest.raises(IntegrityError):
        session.flush()
    session.rollback()


def test_account_foreign_keys_are_enforced(session: Session) -> None:
    """存在しない口座種または名義を参照できない。"""
    session.add(
        Account(
            name=unique_name("不正参照口座"),
            account_type_id=999_998,
            owner_id=999_999,
            current_balance=Decimal("0.00"),
        )
    )

    with pytest.raises(IntegrityError):
        session.flush()
    session.rollback()


@pytest.mark.parametrize(
    ("transaction_type", "amount"),
    [("UNKNOWN", Decimal("100.00")), ("INCOME", Decimal("0.00"))],
)
def test_transaction_check_constraints_reject_invalid_values(
    session: Session,
    transaction_type: str,
    amount: Decimal,
) -> None:
    """不正な取引区分または金額0は拒否される。"""
    account = create_account(session)
    session.add(
        Transaction(
            account_id=account.id,
            transaction_date=date(2026, 12, 1),
            type=transaction_type,
            amount=amount,
            memo=unique_name("制約確認"),
            status="CONFIRMED",
        )
    )

    with pytest.raises(IntegrityError):
        session.flush()
    session.rollback()


def test_transaction_status_check_constraint(session: Session) -> None:
    """取引状態はCONFIRMEDまたはPENDINGに限定される。"""
    account = create_account(session)
    session.add(
        Transaction(
            account_id=account.id,
            transaction_date=date(2026, 12, 1),
            type="INCOME",
            amount=Decimal("100.00"),
            memo=unique_name("状態確認"),
            status="INVALID",
        )
    )

    with pytest.raises(IntegrityError):
        session.flush()
    session.rollback()


def test_transaction_amount_is_loaded_as_decimal(session: Session) -> None:
    """取引金額はfloatではなくDecimalとして読み込まれる。"""
    account = create_account(session)
    transaction = Transaction(
        account_id=account.id,
        transaction_date=date(2026, 12, 1),
        type="EXPENSE",
        amount=Decimal("-1234.56"),
        memo=unique_name("Decimal確認"),
    )
    session.add(transaction)
    session.flush()
    transaction_id = transaction.id
    session.expire_all()

    loaded = session.get(Transaction, transaction_id)

    assert loaded is not None
    assert isinstance(loaded.amount, Decimal)
    assert loaded.amount == Decimal("-1234.56")


def test_transaction_defaults(session: Session) -> None:
    """摘要と状態の既定値が設定される。"""
    account = create_account(session)
    transaction = Transaction(
        account_id=account.id,
        transaction_date=date(2026, 12, 1),
        type="INCOME",
        amount=Decimal("100.00"),
    )
    session.add(transaction)
    session.flush()
    transaction_id = transaction.id
    session.expire_all()

    loaded = session.get(Transaction, transaction_id)

    assert loaded is not None
    assert loaded.memo == ""
    assert loaded.status == "CONFIRMED"


def test_transaction_duplicate_constraint(session: Session) -> None:
    """設計書指定の4項目が同一の明細は拒否される。"""
    account = create_account(session)
    memo = unique_name("重複明細")
    session.add_all(
        [
            Transaction(
                account_id=account.id,
                transaction_date=date(2026, 12, 1),
                type="EXPENSE",
                amount=Decimal("-500.00"),
                memo=memo,
            ),
            Transaction(
                account_id=account.id,
                transaction_date=date(2026, 12, 1),
                type="EXPENSE",
                amount=Decimal("-500.00"),
                memo=memo,
            ),
        ]
    )

    with pytest.raises(IntegrityError):
        session.flush()
    session.rollback()


def test_transaction_duplicate_key_allows_different_memo(session: Session) -> None:
    """摘要が異なれば同日・同口座・同額でも保存できる。"""
    account = create_account(session)
    session.add_all(
        [
            Transaction(
                account_id=account.id,
                transaction_date=date(2026, 12, 1),
                type="EXPENSE",
                amount=Decimal("-500.00"),
                memo="昼食A",
            ),
            Transaction(
                account_id=account.id,
                transaction_date=date(2026, 12, 1),
                type="EXPENSE",
                amount=Decimal("-500.00"),
                memo="昼食B",
            ),
        ]
    )
    session.flush()


def test_transaction_self_link_is_rejected(session: Session) -> None:
    """明細自身を振替相手としてリンクできない。"""
    account = create_account(session)
    transaction = Transaction(
        account_id=account.id,
        transaction_date=date(2026, 12, 1),
        type="TRANSFER",
        amount=Decimal("-1000.00"),
        memo=unique_name("自己リンク確認"),
    )
    session.add(transaction)
    session.flush()
    transaction.linked_transaction_id = transaction.id

    with pytest.raises(IntegrityError):
        session.flush()
    session.rollback()


def test_transfer_pair_can_be_mutually_linked_after_flush(session: Session) -> None:
    """2明細をflush後にIDを使って相互リンクできる。"""
    outgoing_account = create_account(session, name=unique_name("振替元"))
    incoming_account = create_account(session, name=unique_name("振替先"))
    transfer_date = date(2026, 12, 2)
    outgoing = Transaction(
        account_id=outgoing_account.id,
        transaction_date=transfer_date,
        type="TRANSFER",
        amount=Decimal("-1000.00"),
        memo="口座振替",
    )
    incoming = Transaction(
        account_id=incoming_account.id,
        transaction_date=transfer_date,
        type="TRANSFER",
        amount=Decimal("1000.00"),
        memo="口座振替",
    )
    session.add_all([outgoing, incoming])
    session.flush()
    outgoing_id = outgoing.id
    incoming_id = incoming.id
    outgoing.linked_transaction_id = incoming_id
    incoming.linked_transaction_id = outgoing_id
    session.flush()
    session.expire_all()

    loaded_outgoing = session.get(Transaction, outgoing_id)
    loaded_incoming = session.get(Transaction, incoming_id)

    assert loaded_outgoing is not None
    assert loaded_incoming is not None
    assert loaded_outgoing.linked_transaction_id == incoming_id
    assert loaded_incoming.linked_transaction_id == outgoing_id
    assert loaded_outgoing.linked_transaction is not None
    assert loaded_incoming.linked_transaction is not None


def test_linked_transaction_has_unique_reverse_reference(session: Session) -> None:
    """同じ明細を複数明細から振替相手として参照できない。"""
    account = create_account(session)
    first = Transaction(
        account_id=account.id,
        transaction_date=date(2026, 12, 3),
        type="TRANSFER",
        amount=Decimal("-100.00"),
        memo="振替1",
    )
    second = Transaction(
        account_id=account.id,
        transaction_date=date(2026, 12, 3),
        type="TRANSFER",
        amount=Decimal("100.00"),
        memo="振替2",
    )
    third = Transaction(
        account_id=account.id,
        transaction_date=date(2026, 12, 3),
        type="TRANSFER",
        amount=Decimal("-200.00"),
        memo="振替3",
    )
    session.add_all([first, second, third])
    session.flush()
    first.linked_transaction_id = second.id
    third.linked_transaction_id = second.id

    with pytest.raises(IntegrityError):
        session.flush()
    session.rollback()


def test_transaction_account_foreign_key_is_enforced(session: Session) -> None:
    """存在しない口座を参照する明細は保存できない。"""
    session.add(
        Transaction(
            account_id=999_999,
            transaction_date=date(2026, 12, 1),
            type="INCOME",
            amount=Decimal("100.00"),
            memo=unique_name("不正口座"),
        )
    )

    with pytest.raises(IntegrityError):
        session.flush()
    session.rollback()


def test_csv_header_row_must_be_nonnegative(session: Session) -> None:
    """CSVヘッダー行番号は0以上に限定される。"""
    session.add(
        CsvFormat(
            name=unique_name("不正フォーマット"),
            header_row_no=-1,
            delimiter=",",
            encoding="CP932",
        )
    )

    with pytest.raises(IntegrityError):
        session.flush()
    session.rollback()


@pytest.mark.parametrize(
    ("delimiter", "encoding"),
    [("", "UTF-8"), (",", "")],
)
def test_csv_format_rejects_empty_delimiter_or_encoding(
    session: Session,
    delimiter: str,
    encoding: str,
) -> None:
    """区切り文字と文字コードは空文字にできない。"""
    session.add(
        CsvFormat(
            name=unique_name("空文字確認"),
            header_row_no=0,
            delimiter=delimiter,
            encoding=encoding,
        )
    )

    with pytest.raises(IntegrityError):
        session.flush()
    session.rollback()


def test_csv_field_name_is_restricted(session: Session) -> None:
    """CSV内部項目名は許可された固定値に限定される。"""
    csv_format = CsvFormat(
        name=unique_name("CSV形式"),
        header_row_no=0,
        delimiter=",",
        encoding="UTF-8",
    )
    session.add(csv_format)
    session.flush()
    session.add(
        CsvFormatColumn(
            csv_format_id=csv_format.id,
            csv_column_name="不正列",
            field_name="python_expression",
            transform_rule='{"type":"value_map"}',
        )
    )

    with pytest.raises(IntegrityError):
        session.flush()
    session.rollback()


def test_csv_mapping_unique_constraint(session: Session) -> None:
    """同一フォーマット内の同一列・内部項目は重複できない。"""
    csv_format = CsvFormat(
        name=unique_name("重複確認形式"),
        header_row_no=0,
        delimiter=",",
        encoding="UTF-8",
    )
    session.add(csv_format)
    session.flush()
    session.add_all(
        [
            CsvFormatColumn(
                csv_format_id=csv_format.id,
                csv_column_name="取引日",
                field_name="transaction_date",
            ),
            CsvFormatColumn(
                csv_format_id=csv_format.id,
                csv_column_name="取引日",
                field_name="transaction_date",
            ),
        ]
    )

    with pytest.raises(IntegrityError):
        session.flush()
    session.rollback()


def test_deleting_csv_format_cascades_to_columns(session: Session) -> None:
    """CSVフォーマットの物理削除時は列定義も削除される。"""
    csv_format = CsvFormat(
        name=unique_name("削除確認形式"),
        header_row_no=0,
        delimiter=",",
        encoding="UTF-8",
        columns=[
            CsvFormatColumn(
                csv_column_name="日付",
                field_name="transaction_date",
                is_required=True,
                sort_order=1,
            ),
            CsvFormatColumn(
                csv_column_name="金額",
                field_name="amount",
                is_required=True,
                sort_order=2,
            ),
        ],
    )
    session.add(csv_format)
    session.flush()
    column_ids = [column.id for column in csv_format.columns]
    session.delete(csv_format)
    session.flush()

    for column_id in column_ids:
        assert session.get(CsvFormatColumn, column_id) is None


@pytest.mark.parametrize(
    ("field_name", "is_required"),
    [
        ("transaction_date", True),
        ("amount", True),
        ("memo", False),
        ("transaction_type", False),
        ("balance", False),
        ("currency", False),
    ],
)
def test_allowed_csv_field_names(
    session: Session,
    field_name: str,
    is_required: bool,
) -> None:
    """設計書で許可された内部項目名は保存できる。"""
    csv_format = CsvFormat(
        name=unique_name(f"許可項目-{field_name}"),
        header_row_no=0,
        delimiter=",",
        encoding="UTF-8",
    )
    session.add(csv_format)
    session.flush()
    column = CsvFormatColumn(
        csv_format_id=csv_format.id,
        csv_column_name=unique_name("CSV列"),
        field_name=field_name,
        is_required=is_required,
    )
    session.add(column)
    session.flush()

    assert column.id is not None


@pytest.mark.parametrize(
    ("import_count", "skip_count", "error_count"),
    [(-1, 0, 0), (0, -1, 0), (0, 0, -1)],
)
def test_csv_import_history_counts_must_be_nonnegative(
    session: Session,
    import_count: int,
    skip_count: int,
    error_count: int,
) -> None:
    """CSV取込履歴の各件数は0以上に限定される。"""
    account = create_account(session)
    csv_format = CsvFormat(
        name=unique_name("履歴形式"),
        header_row_no=0,
        delimiter=",",
        encoding="UTF-8",
    )
    session.add(csv_format)
    session.flush()
    session.add(
        CsvImportHistory(
            account_id=account.id,
            csv_format_id=csv_format.id,
            file_name="history.csv",
            import_count=import_count,
            skip_count=skip_count,
            error_count=error_count,
        )
    )

    with pytest.raises(IntegrityError):
        session.flush()
    session.rollback()
