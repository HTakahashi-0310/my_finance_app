"""SQLiteバックアップの作成・一覧・復元。

取得と書き戻しは sqlite3 の Connection.backup を使い、書込み中のファイル単純コピーを避ける。
ログにはファイル名と件数のみを出し、金額・memoは出さない(設計書 11.1)。
"""

from __future__ import annotations

import re
import sqlite3
from collections.abc import Callable
from contextlib import closing
from datetime import datetime
from pathlib import Path

from sqlalchemy import Engine

from app.config import PROJECT_ROOT
from app.exceptions import BackupRestoreError
from app.logger import get_logger
from app.models import Base
from app.schemas.backup import (
    BackupCreateResult,
    BackupInfo,
    BackupKind,
    RestoreResult,
)

logger = get_logger("app.services.backup")

MANUAL_PREFIX = "finance_backup_"
BEFORE_RESTORE_PREFIX = "finance_before_restore_"
BACKUP_COUNT_WARNING_THRESHOLD = 4
_FILENAME_PATTERN = re.compile(
    r"^(?P<prefix>finance_backup|finance_before_restore)_"
    r"(?P<stamp>\d{8}_\d{6})(?:_(?P<seq>\d+))?\.db$"
)
_REQUIRED_TABLES = frozenset(Base.metadata.tables) | {"alembic_version"}
_SQLITE_TIMEOUT_SECONDS = 10.0
_ALEMBIC_INI = PROJECT_ROOT / "alembic.ini"


def load_alembic_revisions() -> tuple[frozenset[str], str]:
    """アプリ同梱のAlembicスクリプトから (全リビジョン, head) を返す。"""
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    script = ScriptDirectory.from_config(Config(str(_ALEMBIC_INI)))
    revisions = frozenset(r.revision for r in script.walk_revisions())
    return revisions, script.get_current_head() or ""


class BackupService:
    """バックアップ作成・一覧・復元のユースケース。

    database_path / backup_dir / engine は注入する。engine を渡すと、復元の書き戻し前後に
    dispose して接続プールの古い接続を破棄する。
    """

    def __init__(
        self,
        database_path: Path,
        backup_dir: Path,
        *,
        engine: Engine | None = None,
        clock: Callable[[], datetime] = datetime.now,
        revision_loader: Callable[[], tuple[frozenset[str], str]] = load_alembic_revisions,
    ) -> None:
        self._database_path = database_path
        self._backup_dir = backup_dir
        self._engine = engine
        self._clock = clock
        self._revision_loader = revision_loader

    @property
    def backup_dir(self) -> Path:
        return self._backup_dir

    # ---- 作成 ----

    def create_backup(self) -> BackupCreateResult:
        """手動バックアップを作成する。"""
        logger.info("バックアップ作成を開始します")
        try:
            path = self._write_backup(MANUAL_PREFIX)
        except BackupRestoreError as exc:
            logger.error("バックアップ作成に失敗しました: %s", exc)
            raise
        count = len(self.list_backups())
        warning = count >= BACKUP_COUNT_WARNING_THRESHOLD
        logger.info("バックアップを作成しました: %s (保存件数=%d)", path.name, count)
        return BackupCreateResult(
            filename=path.name,
            path=str(path),
            size_bytes=path.stat().st_size,
            backup_count=count,
            count_warning=warning,
        )

    def _next_path(self, prefix: str) -> Path:
        stamp = self._clock().strftime("%Y%m%d_%H%M%S")
        candidate = self._backup_dir / f"{prefix}{stamp}.db"
        seq = 1
        while candidate.exists() or candidate.with_name(candidate.name + ".partial").exists():
            seq += 1
            candidate = self._backup_dir / f"{prefix}{stamp}_{seq}.db"
        return candidate

    def _write_backup(self, prefix: str) -> Path:
        if not self._database_path.is_file():
            raise BackupRestoreError("現在のデータベースファイルが見つかりません。")
        try:
            self._backup_dir.mkdir(parents=True, exist_ok=True)
            final_path = self._next_path(prefix)
        except OSError as exc:
            raise BackupRestoreError("バックアップ保存先フォルダを作成できません。") from exc
        partial = final_path.with_name(final_path.name + ".partial")
        try:
            with (
                closing(
                    sqlite3.connect(self._database_path, timeout=_SQLITE_TIMEOUT_SECONDS)
                ) as src,
                closing(sqlite3.connect(partial)) as dest,
            ):
                src.backup(dest)
            partial.replace(final_path)
        except (sqlite3.Error, OSError) as exc:
            partial.unlink(missing_ok=True)
            raise BackupRestoreError("バックアップファイルを作成できませんでした。") from exc
        return final_path

    # ---- 一覧 ----

    def list_backups(self) -> list[BackupInfo]:
        """保存先直下の命名規則に合うバックアップを新しい順で返す。"""
        if not self._backup_dir.is_dir():
            return []
        entries: list[tuple[datetime, int, BackupInfo]] = []
        for path in self._backup_dir.iterdir():
            match = _FILENAME_PATTERN.match(path.name)
            if match is None or not path.is_file():
                continue
            created = datetime.strptime(match["stamp"], "%Y%m%d_%H%M%S")
            kind = (
                BackupKind.MANUAL
                if match["prefix"] == "finance_backup"
                else BackupKind.BEFORE_RESTORE
            )
            info = BackupInfo(
                filename=path.name,
                kind=kind,
                created_at=created,
                size_bytes=path.stat().st_size,
            )
            entries.append((created, int(match["seq"] or 1), info))
        entries.sort(key=lambda e: (e[0], e[1], e[2].filename), reverse=True)
        return [e[2] for e in entries]

    # ---- 復元 ----

    def restore_backup(self, filename: str) -> RestoreResult:
        """保存先のバックアップから復元する。事前に現在DBを自動退避する。"""
        logger.info("復元を開始します: %s", filename)
        try:
            return self._restore(filename)
        except BackupRestoreError as exc:
            logger.error(
                "復元に失敗しました: %s (退避=%s) %s",
                filename,
                exc.safety_backup_filename,
                exc,
            )
            raise

    def _resolve_target(self, filename: str) -> Path:
        if (
            not isinstance(filename, str)
            or Path(filename).name != filename
            or "\\" in filename
            or "/" in filename
            or _FILENAME_PATTERN.match(filename) is None
        ):
            raise BackupRestoreError("復元できないファイル名です。")
        path = self._backup_dir / filename
        if path.is_symlink() or not path.is_file():
            raise BackupRestoreError("指定のバックアップファイルが見つかりません。")
        return path

    def _validate_backup_file(self, path: Path) -> bool:
        """復元対象を検証する。戻り値はスキーマ更新(alembic upgrade)が必要か。"""
        try:
            with closing(sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True)) as conn:
                result = conn.execute("PRAGMA integrity_check").fetchone()
                if result is None or result[0] != "ok":
                    raise BackupRestoreError("バックアップファイルの整合性検査に失敗しました。")
                tables = {
                    row[0]
                    for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
                }
                missing = _REQUIRED_TABLES - tables
                if missing:
                    raise BackupRestoreError(
                        "バックアップファイルに必要なテーブルがありません。"
                        "このアプリのバックアップではない可能性があります。"
                    )
                rows = conn.execute("SELECT version_num FROM alembic_version").fetchall()
        except sqlite3.Error as exc:
            raise BackupRestoreError(
                "SQLiteデータベースとして開けないため、復元できません。"
            ) from exc
        known, head = self._revision_loader()
        if len(rows) != 1 or rows[0][0] not in known:
            raise BackupRestoreError(
                "バックアップのスキーマ版がこのアプリで未対応です。"
                "新しい版のアプリで作成されたバックアップの可能性があります。"
            )
        return bool(rows[0][0] != head)

    def _restore(self, filename: str) -> RestoreResult:
        target = self._resolve_target(filename)
        upgrade_required = self._validate_backup_file(target)

        try:
            safety_path = self._write_backup(BEFORE_RESTORE_PREFIX)
        except BackupRestoreError as exc:
            raise BackupRestoreError(
                "復元前の自動退避に失敗したため、復元を中止しました。現在のデータは変更されていません。"
            ) from exc
        logger.info("復元前の自動退避を作成しました: %s", safety_path.name)

        if self._engine is not None:
            self._engine.dispose()
        try:
            with (
                closing(sqlite3.connect(f"{target.as_uri()}?mode=ro", uri=True)) as src,
                closing(
                    sqlite3.connect(self._database_path, timeout=_SQLITE_TIMEOUT_SECONDS)
                ) as dest,
            ):
                src.backup(dest)
        except (sqlite3.Error, OSError) as exc:
            raise BackupRestoreError(
                "復元の書き戻しに失敗しました。復元前のデータは自動退避ファイル "
                f"{safety_path.name} から復元できます。",
                safety_backup_filename=safety_path.name,
            ) from exc
        finally:
            if self._engine is not None:
                self._engine.dispose()

        logger.info("復元が完了しました: %s (退避=%s)", filename, safety_path.name)
        return RestoreResult(
            restored_filename=filename,
            safety_backup_filename=safety_path.name,
            restart_required=True,
            schema_upgrade_required=upgrade_required,
        )
