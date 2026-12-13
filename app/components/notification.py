"""通知コンポーネント。スタックトレースやDB詳細は画面に出さない。"""

from __future__ import annotations

from nicegui import ui

from app.exceptions import (
    ApplicationError,
    BackupRestoreError,
    CsvFormatError,
    CsvRowError,
    DuplicateMasterError,
    DuplicateTransactionError,
    EntityNotFoundError,
    ImportBalanceConflictError,
    ReferencedMasterError,
    TransferConsistencyError,
    ValidationError,
)
from app.logger import get_logger

_logger = get_logger("components.notification")
GENERIC_ERROR_MESSAGE = "予期しないエラーが発生しました。時間をおいて再度お試しください。"
_EMPTY_APPLICATION_ERROR_MESSAGE = "処理を完了できませんでした。入力内容を確認してください。"

# 業務例外ごとの既定の利用者向け文言(全サブクラス分を必ず定義する。網羅はテストで検証)。
APPLICATION_ERROR_DEFAULT_MESSAGES: dict[type[ApplicationError], str] = {
    ApplicationError: _EMPTY_APPLICATION_ERROR_MESSAGE,
    ValidationError: "入力内容に誤りがあります。内容を確認してください。",
    ImportBalanceConflictError: (
        "取込の解析後に口座の残高が変更されました。CSVを取り込み直してください。"
    ),
    EntityNotFoundError: "対象のデータが見つかりません。画面を更新して再度お試しください。",
    DuplicateMasterError: "同じ名称のデータが既に登録されています。",
    CsvFormatError: "CSVフォーマットまたは列の設定に不備があります。設定を確認してください。",
    DuplicateTransactionError: "同じ内容の明細が既に登録されています。",
    ReferencedMasterError: "他のデータから参照されているため、この操作は実行できません。",
    TransferConsistencyError: "振替の2明細の整合性が取れないため、操作を完了できませんでした。",
    CsvRowError: "CSVの行を変換できませんでした。内容を確認してください。",
    BackupRestoreError: "バックアップまたは復元に失敗しました。",
}


def default_error_message(exc: ApplicationError) -> str:
    """業務例外クラスの既定文言を返す(継承元をたどる)。"""
    for cls in type(exc).__mro__:
        message = APPLICATION_ERROR_DEFAULT_MESSAGES.get(cls)
        if message is not None:
            return message
    return _EMPTY_APPLICATION_ERROR_MESSAGE


def error_message(exc: Exception) -> str:
    """例外を利用者向け文言に変換する。

    規則: ApplicationError は、例外自身が持つ利用者向けメッセージ(行番号・項目名など
    Service が組み立てたもの)があればそれを優先し、空の場合のみクラスごとの既定文言を使う。
    ApplicationError 以外(想定外の例外)は内容を出さず汎用文言にする。
    """
    if isinstance(exc, ApplicationError):
        return str(exc).strip() or default_error_message(exc)
    return GENERIC_ERROR_MESSAGE


def notify_success(message: str) -> None:
    ui.notify(message, type="positive")


def notify_warning(message: str) -> None:
    ui.notify(message, type="warning")


def notify_error(message: str, *, position: str | None = None) -> None:
    if position is None:
        ui.notify(message, type="negative")
    else:
        ui.notify(message, type="negative", position=position)  # type: ignore[arg-type]


def notify_exception(exc: Exception, *, position: str | None = None) -> None:
    """例外を利用者向け文言でエラー通知する。"""
    message = error_message(exc)
    if position is None:
        notify_error(message)
    else:
        notify_error(message, position=position)


def report_exception(exc: Exception, context: str, *, position: str | None = None) -> None:
    """UI操作中に捕まえた例外を通知する。想定外の例外はスタックトレース付きでログに残す。

    ApplicationError は想定内の業務エラーなので通知のみ。それ以外は画面に詳細を出さず
    汎用文言で通知し、ログへ記録する。呼び出し側は例外を再送出しないこと(二重記録防止)。
    """
    if not isinstance(exc, ApplicationError):
        _logger.error("想定外の例外が発生しました: %s", context, exc_info=exc)
    notify_exception(exc, position=position)
