"""CSV関連Repositoryのテスト。"""

from __future__ import annotations

from datetime import datetime, timedelta
from decimal import Decimal
from uuid import uuid4

from sqlalchemy import inspect
from sqlalchemy.orm import Session

from app.models import (
    Account,
    AccountType,
    CsvFormat,
    CsvFormatColumn,
    CsvImportHistory,
    Owner,
)
from app.repositories.csv_format_repository import (
    CsvFormatColumnRepository,
    CsvFormatRepository,
    CsvImportHistoryRepository,
)


def unique_name(prefix: str) -> str:
    """テスト内で重複しない名称を生成する。"""
    return f"{prefix}-{uuid4().hex}"


def create_csv_format(
    session: Session,
    *,
    name: str | None = None,
    is_active: bool = True,
) -> CsvFormat:
    """列定義付きCSVフォーマットを作成する。"""
    csv_format = CsvFormat(
        name=name or unique_name("銀行CSV"),
        description="テスト用",
        header_row_no=0,
        delimiter=",",
        encoding="CP932",
        is_active=is_active,
        columns=[
            CsvFormatColumn(
                csv_column_name="日付",
                field_name="transaction_date",
                is_required=True,
                sort_order=1,
            ),
            CsvFormatColumn(
                csv_column_name="摘要",
                field_name="memo",
                is_required=False,
                sort_order=3,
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
    return csv_format


def create_account(session: Session) -> Account:
    """取込履歴テスト用口座を作成する。"""
    account_type = AccountType(
        name=unique_name("口座種"),
    )
    owner = Owner(name=unique_name("名義"))
    session.add_all([account_type, owner])
    session.flush()

    account = Account(
        name=unique_name("取込先口座"),
        account_type_id=account_type.id,
        owner_id=owner.id,
        current_balance=Decimal("1000.00"),
    )
    session.add(account)
    session.flush()
    return account


def test_csv_format_repository_loads_columns_in_order(
    session: Session,
) -> None:
    """列定義をsort_order順でeager loadする。"""
    csv_format = create_csv_format(
        session,
        name="並び順確認",
    )
    csv_format_id = csv_format.id
    session.expire_all()

    repository = CsvFormatRepository(session)
    loaded = repository.get_with_columns(csv_format_id)

    assert loaded is not None
    assert "columns" not in inspect(loaded).unloaded
    assert [column.field_name for column in loaded.columns] == [
        "transaction_date",
        "amount",
        "memo",
    ]


def test_csv_format_repository_gets_by_name(
    session: Session,
) -> None:
    """名称が完全一致するフォーマットを取得する。"""
    csv_format = create_csv_format(
        session,
        name="名称検索形式",
    )
    repository = CsvFormatRepository(session)

    found = repository.get_by_name("名称検索形式")
    missing = repository.get_by_name("存在しない形式")

    assert found is csv_format
    assert missing is None


def test_csv_format_repository_filters_inactive_formats(
    session: Session,
) -> None:
    """既定では無効なフォーマットを除外する。"""
    active = create_csv_format(
        session,
        name="有効形式",
        is_active=True,
    )
    inactive = create_csv_format(
        session,
        name="無効形式",
        is_active=False,
    )

    repository = CsvFormatRepository(session)

    active_items = list(repository.list_ordered())
    all_items = list(repository.list_ordered(include_inactive=True))

    assert active_items == [active]
    assert {item.id for item in all_items} == {
        active.id,
        inactive.id,
    }


def test_csv_format_repository_deactivates_without_commit(
    session: Session,
) -> None:
    """CSVフォーマットの無効化でcommitしない。"""
    csv_format = create_csv_format(session)
    repository = CsvFormatRepository(session)

    repository.deactivate(csv_format)

    assert csv_format.is_active is False
    assert session.in_transaction() is True


def test_column_repository_lists_by_format(
    session: Session,
) -> None:
    """指定フォーマットの列定義を表示順で取得する。"""
    csv_format = create_csv_format(session)
    repository = CsvFormatColumnRepository(session)

    columns = list(repository.list_by_format(csv_format.id))

    assert [column.sort_order for column in columns] == [
        1,
        2,
        3,
    ]
    assert [column.field_name for column in columns] == [
        "transaction_date",
        "amount",
        "memo",
    ]


def test_column_repository_finds_mapping(
    session: Session,
) -> None:
    """CSV列名と内部項目名の組合せを検索する。"""
    csv_format = create_csv_format(session)
    repository = CsvFormatColumnRepository(session)

    found = repository.find_mapping(
        csv_format_id=csv_format.id,
        csv_column_name="日付",
        field_name="transaction_date",
    )
    excluded = repository.find_mapping(
        csv_format_id=csv_format.id,
        csv_column_name="日付",
        field_name="transaction_date",
        exclude_id=csv_format.columns[0].id,
    )
    missing = repository.find_mapping(
        csv_format_id=csv_format.id,
        csv_column_name="日付",
        field_name="amount",
    )

    assert found is not None
    assert found.field_name == "transaction_date"
    assert excluded is None
    assert missing is None


def test_transform_rule_is_stored_as_plain_text(
    session: Session,
) -> None:
    """変換ルールは実行せず文字列として保存する。"""
    transform_rule = '{"type":"value_map","mapping":{"入金":"INCOME","出金":"EXPENSE"}}'
    csv_format = CsvFormat(
        name=unique_name("変換ルール確認"),
        header_row_no=0,
        delimiter=",",
        encoding="UTF-8",
    )
    column = CsvFormatColumn(
        csv_column_name="入出金区分",
        field_name="transaction_type",
        transform_rule=transform_rule,
        sort_order=1,
    )
    csv_format.columns.append(column)
    session.add(csv_format)
    session.flush()

    column_id = column.id
    session.expire_all()
    stored = session.get(CsvFormatColumn, column_id)

    assert stored is not None
    assert stored.transform_rule == transform_rule


def test_history_repository_lists_recent_with_relations(
    session: Session,
) -> None:
    """取込履歴を新しい順で関連情報付き取得する。"""
    account = create_account(session)
    csv_format = create_csv_format(session)
    now = datetime.now()

    old_history = CsvImportHistory(
        account_id=account.id,
        csv_format_id=csv_format.id,
        file_name="old.csv",
        import_count=10,
        skip_count=1,
        error_count=0,
        imported_at=now - timedelta(days=1),
    )
    new_history = CsvImportHistory(
        account_id=account.id,
        csv_format_id=csv_format.id,
        file_name="new.csv",
        import_count=20,
        skip_count=2,
        error_count=0,
        imported_at=now,
    )
    session.add_all([old_history, new_history])
    session.flush()
    session.expire_all()

    repository = CsvImportHistoryRepository(session)
    histories = list(repository.list_recent(limit=1))

    assert len(histories) == 1
    assert histories[0].file_name == "new.csv"
    assert "account" not in inspect(histories[0]).unloaded
    assert "csv_format" not in inspect(histories[0]).unloaded


def test_history_repository_lists_by_account(
    session: Session,
) -> None:
    """指定口座の取込履歴だけを返す。"""
    first_account = create_account(session)
    second_account = create_account(session)
    csv_format = create_csv_format(session)

    target = CsvImportHistory(
        account_id=first_account.id,
        csv_format_id=csv_format.id,
        file_name="target.csv",
        import_count=1,
        skip_count=0,
        error_count=0,
    )
    other = CsvImportHistory(
        account_id=second_account.id,
        csv_format_id=csv_format.id,
        file_name="other.csv",
        import_count=1,
        skip_count=0,
        error_count=0,
    )
    session.add_all([target, other])
    session.flush()

    repository = CsvImportHistoryRepository(session)
    histories = list(repository.list_by_account(first_account.id))

    assert histories == [target]


def test_repository_round_trips_v3_csv_settings(session: Session) -> None:
    """Repository経由の取得でもv3設定と列のeager loadingを維持する。"""
    csv_format = CsvFormat(
        name=unique_name("v3Repository"),
        encoding="UTF-8",
        delimiter="\t",
        quote_char=None,
        quoting_mode="NONE",
        amount_mode="DEBIT_CREDIT",
        currency_symbols='["¥", "￥"]',
        columns=[
            CsvFormatColumn(
                csv_column_name="支払金額",
                field_name="debit_amount",
                is_required=True,
                sort_order=1,
            ),
            CsvFormatColumn(
                csv_column_name="預り金額",
                field_name="credit_amount",
                is_required=True,
                sort_order=2,
            ),
        ],
    )
    session.add(csv_format)
    session.flush()
    csv_format_id = csv_format.id
    session.expire_all()

    loaded = CsvFormatRepository(session).get_with_columns(csv_format_id)
    assert loaded is not None
    assert loaded.delimiter == "\t"
    assert loaded.quote_char is None
    assert loaded.quoting_mode == "NONE"
    assert loaded.amount_mode == "DEBIT_CREDIT"
    assert loaded.currency_symbols == '["¥", "￥"]'
    assert [column.field_name for column in loaded.columns] == [
        "debit_amount",
        "credit_amount",
    ]
