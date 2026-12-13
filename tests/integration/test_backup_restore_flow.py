"""DBバックアップと復元の結合テスト(設計書 12.3, P8-06)。

実際の alembic upgrade head で作った一時DBと、実の BackupService を使う。
"""

from __future__ import annotations

import os
import sqlite3
import subprocess
import sys
from collections.abc import Iterator
from contextlib import closing
from datetime import datetime
from pathlib import Path

import pytest
from sqlalchemy import Engine
from sqlalchemy.orm import Session, sessionmaker

from app.config import PROJECT_ROOT
from app.database import create_session_factory, create_sqlite_engine
from app.exceptions import BackupRestoreError
from app.schemas.master import OwnerCreate
from app.services.backup_service import BackupService
from app.services.owner_service import OwnerService


def _migrate(database_path: Path) -> None:
    environment = os.environ.copy()
    environment["FINANCE_DB_PATH"] = str(database_path)
    result = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=PROJECT_ROOT,
        env=environment,
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    assert result.returncode == 0, result.stderr


def _owner_names(path: Path) -> set[str]:
    """DBファイルを別接続で直接開いて名義名を返す(再オープンの確認用)。"""
    with closing(sqlite3.connect(path)) as conn:
        return {row[0] for row in conn.execute("SELECT name FROM owners")}


class _Env:
    def __init__(self, tmp_path: Path) -> None:
        self.db_path = tmp_path / "live.db"
        self.backup_dir = tmp_path / "backups"
        _migrate(self.db_path)
        self.engine: Engine = create_sqlite_engine(self.db_path)
        self.factory: sessionmaker[Session] = create_session_factory(self.engine)
        self.owners = OwnerService(self.factory)
        self.clock_value = datetime(2026, 12, 13, 10, 0, 0)
        self.backup = BackupService(
            self.db_path,
            self.backup_dir,
            engine=self.engine,
            clock=lambda: self.clock_value,
        )

    def reopen_owner_names(self) -> set[str]:
        """復元後にEngineを作り直し、アプリ経由で名義一覧を取得する。"""
        engine = create_sqlite_engine(self.db_path)
        try:
            service = OwnerService(create_session_factory(engine))
            return {owner.name for owner in service.list_owners(include_inactive=True)}
        finally:
            engine.dispose()


@pytest.fixture
def env(tmp_path: Path) -> Iterator[_Env]:
    environment = _Env(tmp_path)
    try:
        yield environment
    finally:
        environment.engine.dispose()


def test_backup_change_restore_reopen_returns_original_data(env: _Env) -> None:
    env.owners.create_owner(OwnerCreate("バックアップ時点"))
    created = env.backup.create_backup()

    env.owners.create_owner(OwnerCreate("バックアップ後に追加"))
    assert "バックアップ後に追加" in _owner_names(env.db_path)

    env.clock_value = datetime(2026, 12, 13, 10, 5, 0)
    result = env.backup.restore_backup(created.filename)

    assert result.restart_required
    assert not result.schema_upgrade_required
    names = env.reopen_owner_names()
    assert "バックアップ時点" in names
    assert "バックアップ後に追加" not in names


def test_restore_keeps_post_backup_data_in_automatic_safety_copy(env: _Env) -> None:
    env.owners.create_owner(OwnerCreate("退避前の名義"))
    created = env.backup.create_backup()
    env.owners.create_owner(OwnerCreate("変更後の名義"))

    env.clock_value = datetime(2026, 12, 13, 11, 0, 0)
    result = env.backup.restore_backup(created.filename)

    safety_path = env.backup_dir / result.safety_backup_filename
    assert safety_path.is_file()
    assert result.safety_backup_filename.startswith("finance_before_restore_")
    safety_names = _owner_names(safety_path)
    assert {"退避前の名義", "変更後の名義"} <= safety_names
    # 復元元のバックアップは上書きされず、変更後のデータを含まない。
    assert "変更後の名義" not in _owner_names(env.backup_dir / created.filename)


def test_restored_database_passes_integrity_and_foreign_key_checks(env: _Env) -> None:
    env.owners.create_owner(OwnerCreate("整合性確認"))
    created = env.backup.create_backup()
    env.backup.restore_backup(created.filename)

    with closing(sqlite3.connect(env.db_path)) as conn:
        assert conn.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
        assert conn.execute("SELECT count(*) FROM alembic_version").fetchone() == (1,)


def test_non_sqlite_file_is_rejected_and_database_is_unchanged(env: _Env) -> None:
    env.owners.create_owner(OwnerCreate("現在のデータ"))
    env.backup_dir.mkdir(parents=True, exist_ok=True)
    broken = env.backup_dir / "finance_backup_20261213_090000.db"
    broken.write_bytes(b"this is not a sqlite database" * 100)

    with pytest.raises(BackupRestoreError):
        env.backup.restore_backup(broken.name)

    assert "現在のデータ" in _owner_names(env.db_path)
    assert not any(p.name.startswith("finance_before_restore_") for p in env.backup_dir.iterdir())
