"""Alembic初期マイグレーションのテスト。"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from sqlalchemy import create_engine, inspect, text

PROJECT_ROOT = Path(__file__).resolve().parent.parent

BUSINESS_TABLES = {
    "account_types",
    "accounts",
    "categories",
    "csv_format_columns",
    "csv_formats",
    "csv_import_histories",
    "owners",
    "transactions",
}

EXPECTED_TABLES = BUSINESS_TABLES | {"alembic_version"}
HEAD_REVISION = "0002_csv_format_v3_settings"


def run_alembic(
    *,
    database_path: Path,
    command: str,
    revision: str,
) -> subprocess.CompletedProcess[str]:
    """一時DBを対象にAlembicコマンドを実行する。"""
    environment = os.environ.copy()
    environment["FINANCE_DB_PATH"] = str(database_path)

    return subprocess.run(
        [
            sys.executable,
            "-m",
            "alembic",
            command,
            revision,
        ],
        cwd=PROJECT_ROOT,
        env=environment,
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )


def assert_alembic_success(
    result: subprocess.CompletedProcess[str],
) -> None:
    """Alembic subprocessの成功を検証する。"""
    assert result.returncode == 0, f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"


def create_database_url(database_path: Path) -> str:
    """テスト用SQLite URLを生成する。"""
    return f"sqlite+pysqlite:///{database_path.resolve().as_posix()}"


def test_upgrade_head_creates_all_application_tables(
    tmp_path: Path,
) -> None:
    """空DBへのupgrade headで全業務テーブルと最新revisionが作成される。"""
    database_path = tmp_path / "migration_test.db"

    result = run_alembic(
        database_path=database_path,
        command="upgrade",
        revision="head",
    )

    assert_alembic_success(result)
    assert database_path.exists()

    test_engine = create_engine(create_database_url(database_path))

    try:
        inspector = inspect(test_engine)
        table_names = set(inspector.get_table_names())

        assert EXPECTED_TABLES <= table_names

        with test_engine.connect() as connection:
            current_revision = connection.scalar(text("SELECT version_num FROM alembic_version"))

        assert current_revision == HEAD_REVISION
    finally:
        test_engine.dispose()


def test_initial_migration_creates_transaction_constraints(
    tmp_path: Path,
) -> None:
    """transactionsの主要制約が作成される。"""
    database_path = tmp_path / "constraint_test.db"

    result = run_alembic(
        database_path=database_path,
        command="upgrade",
        revision="head",
    )
    assert_alembic_success(result)

    test_engine = create_engine(create_database_url(database_path))

    try:
        inspector = inspect(test_engine)

        unique_constraint_names = {
            constraint["name"] for constraint in inspector.get_unique_constraints("transactions")
        }
        check_constraint_names = {
            constraint["name"] for constraint in inspector.get_check_constraints("transactions")
        }
        foreign_keys = inspector.get_foreign_keys("transactions")
        foreign_key_names = {foreign_key["name"] for foreign_key in foreign_keys}

        assert "uq_transaction_duplicate" in (unique_constraint_names)
        assert "uq_transaction_linked_transaction" in (unique_constraint_names)
        assert "ck_transactions_transaction_amount_nonzero" in check_constraint_names
        assert "ck_transactions_transaction_type" in check_constraint_names
        assert "ck_transactions_transaction_status" in check_constraint_names
        assert "fk_transactions_account_id_accounts" in foreign_key_names
        assert "fk_transactions_category_id_categories" in foreign_key_names
        assert "fk_transactions_linked_transaction_id_transactions" in foreign_key_names
    finally:
        test_engine.dispose()


def test_initial_migration_uses_transaction_date_column(
    tmp_path: Path,
) -> None:
    """取引日列がtransaction_dateに統一されている。"""
    database_path = tmp_path / "column_name_test.db"

    result = run_alembic(
        database_path=database_path,
        command="upgrade",
        revision="head",
    )
    assert_alembic_success(result)

    test_engine = create_engine(create_database_url(database_path))

    try:
        inspector = inspect(test_engine)
        column_names = {column["name"] for column in inspector.get_columns("transactions")}

        assert "transaction_date" in column_names
        assert "date" not in column_names
    finally:
        test_engine.dispose()


def test_downgrade_base_removes_business_tables(
    tmp_path: Path,
) -> None:
    """一時DBのdowngrade baseで業務テーブルが削除される。"""
    database_path = tmp_path / "downgrade_test.db"

    upgrade_result = run_alembic(
        database_path=database_path,
        command="upgrade",
        revision="head",
    )
    assert_alembic_success(upgrade_result)

    downgrade_result = run_alembic(
        database_path=database_path,
        command="downgrade",
        revision="base",
    )
    assert_alembic_success(downgrade_result)

    test_engine = create_engine(create_database_url(database_path))

    try:
        remaining_tables = set(inspect(test_engine).get_table_names())

        assert BUSINESS_TABLES.isdisjoint(remaining_tables)
    finally:
        test_engine.dispose()
