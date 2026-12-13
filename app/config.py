"""アプリケーション設定。

設定値の読み込みだけを担当し、DB接続やテーブル作成は行わない。
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DATA_DIR = PROJECT_ROOT / "data"
DEFAULT_DATABASE_PATH = DEFAULT_DATA_DIR / "finance.db"
DEFAULT_LOG_PATH = PROJECT_ROOT / "logs" / "app.log"
DEFAULT_BACKUP_DIR = DEFAULT_DATA_DIR / "backups"
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8080
LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})

# 本取込(CSV取込画面)の上限。TASKS.md Q7 の決定値。
# サンプル用プレビュー(CsvPreviewService: 1MB・先頭20行)とは別の上限で、
# 本取込のほうが大きい。プレビュー側の上限はフォーマット設定確認専用のため変更しない。
CSV_IMPORT_MAX_BYTES = 5 * 1024 * 1024
CSV_IMPORT_MAX_ROWS = 5000  # ヘッダー行を除く、空行でないデータ行数


def sqlite_url_from_path(database_path: Path) -> str:
    """SQLiteファイルの絶対パスからSQLAlchemy URLを生成する。"""
    absolute_path = database_path.expanduser().resolve()
    encoded_path = quote(
        absolute_path.as_posix(),
        safe="/:",
    )
    return f"sqlite+pysqlite:///{encoded_path}"


@dataclass(frozen=True, slots=True)
class Settings:
    """アプリケーションの実行時設定。"""

    database_path: Path
    log_path: Path = DEFAULT_LOG_PATH
    backup_dir: Path = DEFAULT_BACKUP_DIR
    host: str = DEFAULT_HOST
    port: int = DEFAULT_PORT

    @property
    def database_url(self) -> str:
        """SQLAlchemyへ渡すSQLite接続URLを返す。"""
        return sqlite_url_from_path(self.database_path)


def load_settings() -> Settings:
    """環境変数から設定を読み込む。"""
    configured_path = os.getenv("FINANCE_DB_PATH")

    if configured_path:
        database_path = Path(configured_path).expanduser()
    else:
        database_path = DEFAULT_DATABASE_PATH

    configured_log_path = os.getenv("FINANCE_LOG_PATH")
    log_path = Path(configured_log_path).expanduser() if configured_log_path else DEFAULT_LOG_PATH

    configured_backup_dir = os.getenv("FINANCE_BACKUP_DIR")
    backup_dir = (
        Path(configured_backup_dir).expanduser() if configured_backup_dir else DEFAULT_BACKUP_DIR
    )

    host = (os.getenv("FINANCE_HOST") or "").strip() or DEFAULT_HOST
    port = _parse_port(os.getenv("FINANCE_PORT"))

    return Settings(
        database_path=database_path.resolve(),
        log_path=log_path.resolve(),
        backup_dir=backup_dir.resolve(),
        host=host,
        port=port,
    )


def _parse_port(raw: str | None) -> int:
    """FINANCE_PORT を解析する。未設定・空白のみは既定値、不正値は ValueError。"""
    text = (raw or "").strip()
    if not text:
        return DEFAULT_PORT
    try:
        port = int(text)
    except ValueError:
        raise ValueError(f"FINANCE_PORT must be an integer between 1 and 65535: {text!r}") from None
    if not 1 <= port <= 65535:
        raise ValueError(f"FINANCE_PORT must be between 1 and 65535: {port}")
    return port


def is_loopback_host(host: str) -> bool:
    """待受ホストが自端末専用(loopback)かを返す。"""
    return host.strip().lower() in LOOPBACK_HOSTS


settings = load_settings()
