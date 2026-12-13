"""error_message の単体テスト。"""

from __future__ import annotations

import pytest
from sqlalchemy.exc import IntegrityError

from app import exceptions
from app.components import notification
from app.components.notification import (
    APPLICATION_ERROR_DEFAULT_MESSAGES,
    GENERIC_ERROR_MESSAGE,
    default_error_message,
    error_message,
)

APPLICATION_ERRORS = [
    exceptions.ApplicationError,
    exceptions.ValidationError,
    exceptions.EntityNotFoundError,
    exceptions.DuplicateMasterError,
    exceptions.CsvFormatError,
    exceptions.DuplicateTransactionError,
    exceptions.ReferencedMasterError,
    exceptions.TransferConsistencyError,
    exceptions.CsvRowError,
    exceptions.BackupRestoreError,
]


@pytest.mark.parametrize("cls", APPLICATION_ERRORS)
def test_application_error_uses_own_message(cls: type[exceptions.ApplicationError]) -> None:
    assert error_message(cls("入力が不正です")) == "入力が不正です"


def test_empty_application_error_gets_fallback() -> None:
    message = error_message(exceptions.ValidationError(""))
    assert message
    assert message != GENERIC_ERROR_MESSAGE


def test_report_exception_unexpected_notifies_generic_and_logs(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    sent: list[str] = []
    monkeypatch.setattr(notification, "notify_error", sent.append)
    with caplog.at_level("ERROR"):
        notification.report_exception(ValueError("secret detail"), "テスト")
    assert sent == [GENERIC_ERROR_MESSAGE]
    assert len([r for r in caplog.records if r.exc_info]) == 1


def test_report_exception_application_error_notifies_without_log(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    sent: list[str] = []
    monkeypatch.setattr(notification, "notify_error", sent.append)
    with caplog.at_level("ERROR"):
        notification.report_exception(exceptions.ValidationError("入力不正"), "テスト")
    assert sent == ["入力不正"]
    assert not caplog.records


def test_unexpected_errors_are_generic() -> None:
    exc = IntegrityError("INSERT secret_table", {}, Exception("UNIQUE failed"))
    assert error_message(exc) == GENERIC_ERROR_MESSAGE
    assert error_message(RuntimeError("traceback detail")) == GENERIC_ERROR_MESSAGE


def _all_application_error_classes() -> list[type[exceptions.ApplicationError]]:
    found: list[type[exceptions.ApplicationError]] = []
    stack = [exceptions.ApplicationError]
    while stack:
        cls = stack.pop()
        found.append(cls)
        stack.extend(cls.__subclasses__())
    return found


@pytest.mark.parametrize("cls", _all_application_error_classes(), ids=lambda c: c.__name__)
def test_every_application_error_has_default_message(
    cls: type[exceptions.ApplicationError],
) -> None:
    """新しい業務例外を追加して文言を忘れると失敗する。"""
    assert cls in APPLICATION_ERROR_DEFAULT_MESSAGES
    assert APPLICATION_ERROR_DEFAULT_MESSAGES[cls].strip()
    assert error_message(cls("")) == APPLICATION_ERROR_DEFAULT_MESSAGES[cls]


def test_default_message_map_has_no_unknown_classes() -> None:
    assert set(APPLICATION_ERROR_DEFAULT_MESSAGES) == set(_all_application_error_classes())


def test_own_message_takes_precedence_over_default() -> None:
    exc = exceptions.CsvRowError("3行目: 日付を解析できません")
    assert error_message(exc) == "3行目: 日付を解析できません"
    assert default_error_message(exc) != "3行目: 日付を解析できません"


def test_default_message_falls_back_to_parent_class() -> None:
    class _Custom(exceptions.ValidationError):
        pass

    assert (
        default_error_message(_Custom())
        == APPLICATION_ERROR_DEFAULT_MESSAGES[exceptions.ValidationError]
    )


def test_report_exception_passes_position(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[str, str | None]] = []

    def fake(message: str, *, position: str | None = None) -> None:
        calls.append((message, position))

    monkeypatch.setattr(notification, "notify_error", fake)
    notification.report_exception(exceptions.ValidationError("x"), "ctx", position="top")
    assert calls == [("x", "top")]


def test_report_exception_log_has_context_but_not_exception_text_in_ui(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    sent: list[str] = []
    monkeypatch.setattr(notification, "notify_error", sent.append)
    with caplog.at_level("ERROR"):
        notification.report_exception(RuntimeError("memo=secret"), "保存")
    assert "memo=secret" not in sent[0]
    assert any("保存" in r.getMessage() for r in caplog.records)
