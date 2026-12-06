"""v3 CSV設定マイグレーションの結合テスト。"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from sqlalchemy import create_engine, inspect, text

PROJECT_ROOT = Path(__file__).resolve().parents[2]
_REVISION_V1 = "0001_initial_schema"
_REVISION_V2 = "0002_csv_format_v3_settings"


def run_alembic(
    *,
    database_path: Path,
    command: str,
    revision: str,
) -> subprocess.CompletedProcess[str]:
    """一時DBを対象にAlembicコマンドを実行する。"""
    environment = os.environ.copy()
    environment["FINANCE_DB_PATH"] = str(database_path)
    environment["PYTHONUTF8"] = "1"
    environment["PYTHONIOENCODING"] = "utf-8"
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
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
    )


def assert_alembic_success(result: subprocess.CompletedProcess[str]) -> None:
    """Alembic subprocessの成功を検証する。"""
    assert result.returncode == 0, f"output:\n{result.stdout}"


def create_database_url(database_path: Path) -> str:
    """テスト用SQLite URLを生成する。"""
    return f"sqlite+pysqlite:///{database_path.resolve().as_posix()}"


def test_upgrade_preserves_existing_data_and_adds_defaults(
    tmp_path: Path,
) -> None:
    """0001の既存データを維持してv3既定値を補完する。"""
    database_path = tmp_path / "migration.db"

    upgrade_v1 = run_alembic(
        database_path=database_path,
        command="upgrade",
        revision=_REVISION_V1,
    )
    assert_alembic_success(upgrade_v1)

    engine = create_engine(create_database_url(database_path))
    try:
        with engine.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO csv_formats "
                    "(name, description, header_row_no, delimiter, encoding, is_active, "
                    "created_at, updated_at) "
                    "VALUES ('既存形式', '維持確認', 1, :delimiter, 'CP932', 1, "
                    "CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
                ),
                {"delimiter": "\t"},
            )
            format_id = connection.execute(
                text("SELECT id FROM csv_formats WHERE name = '既存形式'")
            ).scalar_one()
            connection.execute(
                text(
                    "INSERT INTO csv_format_columns "
                    "(csv_format_id, csv_column_name, field_name, "
                    "is_required, sort_order) "
                    "VALUES (:format_id, '日付', 'transaction_date', 1, 1)"
                ),
                {"format_id": format_id},
            )
    finally:
        engine.dispose()

    upgrade_v2 = run_alembic(
        database_path=database_path,
        command="upgrade",
        revision=_REVISION_V2,
    )
    assert_alembic_success(upgrade_v2)

    engine = create_engine(create_database_url(database_path))
    try:
        with engine.connect() as connection:
            row = (
                connection.execute(text("SELECT * FROM csv_formats WHERE name = '既存形式'"))
                .mappings()
                .one()
            )
            assert row["delimiter"] == "\t"
            assert row["quote_char"] == '"'
            assert row["quoting_mode"] == "MINIMAL"
            assert row["escape_char"] is None
            assert row["skip_initial_space"] == 0
            assert row["amount_mode"] == "SIGNED_SINGLE"
            assert row["thousands_separator"] == ","
            assert row["decimal_separator"] == "."
            assert row["currency_symbols"] == "[]"
            assert row["negative_format"] == "LEADING_MINUS"

            mapping_count = connection.execute(
                text(
                    "SELECT COUNT(*) FROM csv_format_columns WHERE field_name = 'transaction_date'"
                )
            ).scalar_one()
            assert mapping_count == 1
    finally:
        engine.dispose()


def test_downgrade_succeeds_without_v3_amount_mappings(
    tmp_path: Path,
) -> None:
    """新内部項目がなければ0001へ安全に戻せる。"""
    database_path = tmp_path / "downgrade.db"

    upgrade_result = run_alembic(
        database_path=database_path,
        command="upgrade",
        revision=_REVISION_V2,
    )
    assert_alembic_success(upgrade_result)

    downgrade_result = run_alembic(
        database_path=database_path,
        command="downgrade",
        revision=_REVISION_V1,
    )
    assert_alembic_success(downgrade_result)

    engine = create_engine(create_database_url(database_path))
    try:
        columns = {column["name"] for column in inspect(engine).get_columns("csv_formats")}
        assert "quote_char" not in columns
        assert "amount_mode" not in columns
    finally:
        engine.dispose()


def test_downgrade_stops_when_v3_amount_mapping_exists(
    tmp_path: Path,
) -> None:
    """新内部項目を黙って失わず、downgradeを明示的に停止する。"""
    database_path = tmp_path / "unsafe_downgrade.db"

    upgrade_result = run_alembic(
        database_path=database_path,
        command="upgrade",
        revision=_REVISION_V2,
    )
    assert_alembic_success(upgrade_result)

    engine = create_engine(create_database_url(database_path))
    try:
        with engine.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO csv_formats "
                    "(name, header_row_no, delimiter, encoding, is_active, "
                    "created_at, updated_at) "
                    "VALUES ('2列形式', 0, ',', 'UTF-8', 1, "
                    "CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
                )
            )
            format_id = connection.execute(
                text("SELECT id FROM csv_formats WHERE name = '2列形式'")
            ).scalar_one()
            connection.execute(
                text(
                    "INSERT INTO csv_format_columns "
                    "(csv_format_id, csv_column_name, field_name, "
                    "is_required, sort_order) "
                    "VALUES (:format_id, '支払金額', 'debit_amount', 1, 1)"
                ),
                {"format_id": format_id},
            )
    finally:
        engine.dispose()

    downgrade_result = run_alembic(
        database_path=database_path,
        command="downgrade",
        revision=_REVISION_V1,
    )
    assert downgrade_result.returncode != 0
    assert "downgradeできません" in downgrade_result.stdout
