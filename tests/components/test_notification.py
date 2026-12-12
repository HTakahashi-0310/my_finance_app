"""error_message の単体テスト。"""

from __future__ import annotations

import pytest
from sqlalchemy.exc import IntegrityError

from app import exceptions
from app.components.notification import GENERIC_ERROR_MESSAGE, error_message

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


def test_unexpected_errors_are_generic() -> None:
    exc = IntegrityError("INSERT secret_table", {}, Exception("UNIQUE failed"))
    assert error_message(exc) == GENERIC_ERROR_MESSAGE
    assert error_message(RuntimeError("traceback detail")) == GENERIC_ERROR_MESSAGE
