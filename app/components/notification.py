"""通知コンポーネント。スタックトレースやDB詳細は画面に出さない。"""

from __future__ import annotations

from nicegui import ui

from app.exceptions import ApplicationError

GENERIC_ERROR_MESSAGE = "予期しないエラーが発生しました。時間をおいて再度お試しください。"
_EMPTY_APPLICATION_ERROR_MESSAGE = "処理を完了できませんでした。入力内容を確認してください。"


def error_message(exc: Exception) -> str:
    """例外を利用者向け文言に変換する。"""
    if isinstance(exc, ApplicationError):
        return str(exc).strip() or _EMPTY_APPLICATION_ERROR_MESSAGE
    return GENERIC_ERROR_MESSAGE


def notify_success(message: str) -> None:
    ui.notify(message, type="positive")


def notify_warning(message: str) -> None:
    ui.notify(message, type="warning")


def notify_error(message: str) -> None:
    ui.notify(message, type="negative")


def notify_exception(exc: Exception) -> None:
    """例外を利用者向け文言でエラー通知する。"""
    notify_error(error_message(exc))
