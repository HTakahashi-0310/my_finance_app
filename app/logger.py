"""アプリケーションログの初期化と取得。

出力先は ``logs/app.log``(環境変数 ``FINANCE_LOG_PATH`` で変更可)。
``RotatingFileHandler`` で 1MB x 5世代 までローテーションする。

機密情報の取り扱い方針(設計書 11.1):
- 口座番号・パスワード・認証情報はログへ出力しない。
- CSVの全行・行内容はログへ出力しない(件数・行番号・失敗理由のみ)。
- 金額や個人を特定できる値は、必要最小限(口座ID・件数など)に留める。
"""

from __future__ import annotations

import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path

from app.config import settings

ROOT_LOGGER_NAME = "app"
MAX_BYTES = 1_000_000
BACKUP_COUNT = 5
LOG_FORMAT = "%(asctime)s %(levelname)s [%(name)s] %(message)s"
_HANDLER_MARK = "_finance_app_handler"


def setup_logging(log_path: Path | None = None, level: int = logging.INFO) -> Path:
    """アプリ用ロガーへファイルハンドラを設定する。何度呼んでも重複登録しない。

    出力先が変わった場合は既存ハンドラを閉じて差し替える。
    """
    target = (log_path or settings.log_path).resolve()
    root = logging.getLogger(ROOT_LOGGER_NAME)
    root.setLevel(level)
    root.propagate = False

    for handler in list(root.handlers):
        if getattr(handler, _HANDLER_MARK, False):
            if Path(getattr(handler, "baseFilename", "")) == target:
                handler.setLevel(level)
                return target
            root.removeHandler(handler)
            handler.close()

    target.parent.mkdir(parents=True, exist_ok=True)
    file_handler = RotatingFileHandler(
        target, maxBytes=MAX_BYTES, backupCount=BACKUP_COUNT, encoding="utf-8"
    )
    file_handler.setLevel(level)
    file_handler.setFormatter(logging.Formatter(LOG_FORMAT))
    setattr(file_handler, _HANDLER_MARK, True)
    root.addHandler(file_handler)
    return target


def shutdown_logging() -> None:
    """アプリ用ハンドラを閉じて取り外す。"""
    root = logging.getLogger(ROOT_LOGGER_NAME)
    for handler in list(root.handlers):
        if getattr(handler, _HANDLER_MARK, False):
            root.removeHandler(handler)
            handler.close()


def get_logger(name: str) -> logging.Logger:
    """``app`` 配下のロガーを返す。初回呼出し時にハンドラを初期化する。"""
    root = logging.getLogger(ROOT_LOGGER_NAME)
    if not any(getattr(h, _HANDLER_MARK, False) for h in root.handlers):
        setup_logging()
    if name == ROOT_LOGGER_NAME or name.startswith(f"{ROOT_LOGGER_NAME}."):
        return logging.getLogger(name)
    return logging.getLogger(f"{ROOT_LOGGER_NAME}.{name}")
