"""バックアップ機能のDTO。"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum


class BackupKind(StrEnum):
    """バックアップファイルの種別。"""

    MANUAL = "MANUAL"
    BEFORE_RESTORE = "BEFORE_RESTORE"


@dataclass(frozen=True, slots=True)
class BackupInfo:
    """保存先フォルダ内のバックアップファイル1件。"""

    filename: str
    kind: BackupKind
    created_at: datetime
    size_bytes: int


@dataclass(frozen=True, slots=True)
class BackupCreateResult:
    """バックアップ作成結果。"""

    filename: str
    path: str
    size_bytes: int
    backup_count: int
    count_warning: bool


@dataclass(frozen=True, slots=True)
class RestoreResult:
    """復元結果。復元後はアプリの再起動が必要。"""

    restored_filename: str
    safety_backup_filename: str
    restart_required: bool
    schema_upgrade_required: bool
