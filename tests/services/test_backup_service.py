"""BackupServiceのテスト。tmp_path配下の一時DB・一時フォルダのみ使う。"""

from __future__ import annotations

import importlib
import sqlite3
from datetime import datetime
from pathlib import Path

import pytest

from app.exceptions import BackupRestoreError
from app.models import Base
from app.schemas.backup import BackupKind
from app.services.backup_service import BackupService

REV = "rev_head"
FIXED = datetime(2026, 12, 13, 10, 0, 0)


def _loader() -> tuple[frozenset[str], str]:
    return frozenset({"rev_old", REV}), REV


def _make_db(path: Path, marker: str, revision: str = REV, drop: str | None = None) -> None:
    with sqlite3.connect(path) as conn:
        for name in [*Base.metadata.tables, "alembic_version"]:
            if name == drop:
                continue
            if name == "alembic_version":
                conn.execute("CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL)")
                conn.execute("INSERT INTO alembic_version VALUES (?)", (revision,))
            else:
                conn.execute(f'CREATE TABLE "{name}" (id INTEGER, marker TEXT)')
                conn.execute(f'INSERT INTO "{name}" VALUES (1, ?)', (marker,))
    conn = sqlite3.connect(path)
    conn.close()


def _marker(path: Path) -> str:
    with sqlite3.connect(path) as conn:
        value = conn.execute("SELECT marker FROM owners").fetchone()[0]
    conn2 = sqlite3.connect(path)
    conn2.close()
    return str(value)


@pytest.fixture
def db(tmp_path: Path) -> Path:
    path = tmp_path / "live.db"
    _make_db(path, "current")
    return path


def _service(db: Path, tmp_path: Path, clock: datetime = FIXED) -> BackupService:
    return BackupService(
        db, tmp_path / "bk" / "nested", clock=lambda: clock, revision_loader=_loader
    )


def test_create_makes_folder_and_named_file(db: Path, tmp_path: Path) -> None:
    service = _service(db, tmp_path)
    result = service.create_backup()
    assert result.filename == "finance_backup_20261213_100000.db"
    assert Path(result.path).is_file()
    assert _marker(Path(result.path)) == "current"
    assert result.backup_count == 1
    assert not result.count_warning


def test_create_collision_does_not_overwrite(db: Path, tmp_path: Path) -> None:
    service = _service(db, tmp_path)
    first = service.create_backup()
    second = service.create_backup()
    assert second.filename == "finance_backup_20261213_100000_2.db"
    assert first.filename != second.filename
    assert len(service.list_backups()) == 2


def test_count_warning_threshold(db: Path, tmp_path: Path) -> None:
    service = _service(db, tmp_path)
    results = [service.create_backup() for _ in range(4)]
    assert [r.count_warning for r in results] == [False, False, False, True]
    assert results[-1].backup_count == 4


def test_create_failure_when_db_missing(tmp_path: Path) -> None:
    service = BackupService(tmp_path / "none.db", tmp_path / "bk", revision_loader=_loader)
    with pytest.raises(BackupRestoreError):
        service.create_backup()
    assert not (tmp_path / "none.db").exists()


def test_list_filters_and_orders(db: Path, tmp_path: Path) -> None:
    service = _service(db, tmp_path)
    service.create_backup()
    folder = service.backup_dir
    (folder / "notes.txt").write_text("x")
    (folder / "finance_backup_bad.db").write_text("x")
    (folder / "finance_backup_20261213_100000.db.partial").write_text("x")
    (folder / "finance_before_restore_20271231_000000.db").write_bytes(b"x")
    (folder / "finance_backup_20250101_000000.db").write_bytes(b"x")
    infos = service.list_backups()
    assert [i.filename for i in infos] == [
        "finance_before_restore_20271231_000000.db",
        "finance_backup_20261213_100000.db",
        "finance_backup_20250101_000000.db",
    ]
    assert infos[0].kind is BackupKind.BEFORE_RESTORE
    assert infos[1].kind is BackupKind.MANUAL
    assert infos[1].size_bytes > 0


def test_list_empty_when_folder_missing(db: Path, tmp_path: Path) -> None:
    assert _service(db, tmp_path).list_backups() == []


def test_restore_replaces_data_and_creates_safety(db: Path, tmp_path: Path) -> None:
    service = _service(db, tmp_path)
    backup = service.create_backup()
    with sqlite3.connect(db) as conn:
        conn.execute("UPDATE owners SET marker='changed'")
    conn = sqlite3.connect(db)
    conn.close()

    result = service.restore_backup(backup.filename)

    assert _marker(db) == "current"
    assert result.restart_required
    assert not result.schema_upgrade_required
    assert result.safety_backup_filename.startswith("finance_before_restore_")
    assert _marker(service.backup_dir / result.safety_backup_filename) == "changed"


def test_restore_old_revision_flags_upgrade(db: Path, tmp_path: Path) -> None:
    service = _service(db, tmp_path)
    service.backup_dir.mkdir(parents=True)
    old = service.backup_dir / "finance_backup_20200101_000000.db"
    _make_db(old, "old", revision="rev_old")
    result = service.restore_backup(old.name)
    assert result.schema_upgrade_required
    assert _marker(db) == "old"


@pytest.mark.parametrize("kind", ["not_sqlite", "missing_table", "unknown_revision"])
def test_restore_rejects_invalid_and_keeps_db(db: Path, tmp_path: Path, kind: str) -> None:
    service = _service(db, tmp_path)
    service.backup_dir.mkdir(parents=True)
    bad = service.backup_dir / "finance_backup_20200101_000000.db"
    if kind == "not_sqlite":
        bad.write_bytes(b"this is not sqlite" * 100)
    elif kind == "missing_table":
        _make_db(bad, "x", drop="transactions")
    else:
        _make_db(bad, "x", revision="rev_future")
    before = db.read_bytes()
    with pytest.raises(BackupRestoreError):
        service.restore_backup(bad.name)
    assert db.read_bytes() == before
    assert [i.kind for i in service.list_backups()] == [BackupKind.MANUAL]


def test_restore_aborts_when_safety_backup_fails(
    db: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    service = _service(db, tmp_path)
    backup = service.create_backup()
    before = db.read_bytes()

    def boom(prefix: str) -> Path:
        raise BackupRestoreError("fail")

    monkeypatch.setattr(service, "_write_backup", boom)
    with pytest.raises(BackupRestoreError):
        service.restore_backup(backup.filename)
    assert db.read_bytes() == before


@pytest.mark.parametrize(
    "name",
    [
        "../live.db",
        "..\\live.db",
        "sub/finance_backup_20200101_000000.db",
        "other.db",
        "finance_backup_20200101_000000.db",  # pattern ok but missing
        "",
    ],
)
def test_restore_rejects_bad_names(db: Path, tmp_path: Path, name: str) -> None:
    service = _service(db, tmp_path)
    service.backup_dir.mkdir(parents=True)
    with pytest.raises(BackupRestoreError):
        service.restore_backup(name)


def test_config_backup_dir_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    from app import config

    monkeypatch.setenv("FINANCE_BACKUP_DIR", str(tmp_path / "custom"))
    assert config.load_settings().backup_dir == (tmp_path / "custom").resolve()
    monkeypatch.delenv("FINANCE_BACKUP_DIR")
    assert config.load_settings().backup_dir == config.DEFAULT_BACKUP_DIR


def test_real_alembic_revisions_loadable() -> None:
    from app.services.backup_service import load_alembic_revisions

    revisions, head = load_alembic_revisions()
    assert head in revisions


def test_view_module_importable() -> None:
    module = importlib.import_module("app.views.settings.backup")
    assert callable(module.register_backup_page)
    assert "100.0 KB" == module.format_size(102400)
