"""通知コンポーネント。スタックトレースやDB詳細は画面に出さない。"""

from __future__ import annotations

from nicegui import ui

from app.exceptions import ApplicationError
from app.logger import get_logger

_logger = get_logger("components.notification")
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


def report_exception(exc: Exception, context: str) -> None:
    """UI操作中に捕まえた例外を通知する。想定外の例外はスタックトレース付きでログに残す。

    ApplicationError は想定内の業務エラーなので通知のみ。それ以外は画面に詳細を出さず
    汎用文言で通知し、ログへ記録する。呼び出し側は例外を再送出しないこと(二重記録防止)。
    """
    if not isinstance(exc, ApplicationError):
        _logger.error("想定外の例外が発生しました: %s", context, exc_info=exc)
    notify_exception(exc)
