"""業務例外とIntegrityError変換のテスト。"""

from __future__ import annotations

from collections.abc import Callable
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import delete
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from app.exceptions import (
    ApplicationError,
    BackupRestoreError,
    CsvFormatError,
    CsvRowError,
    DuplicateMasterError,
    DuplicateTransactionError,
    EntityNotFoundError,
    ReferencedMasterError,
    TransferConsistencyError,
    ValidationError,
)
from app.models import Account, AccountType, Owner, Transaction
from app.services._errors import translate_integrity_error


@pytest.mark.parametrize(
    "error_class",
    [
        ValidationError,
        EntityNotFoundError,
        DuplicateMasterError,
        CsvFormatError,
        DuplicateTransactionError,
        ReferencedMasterError,
        TransferConsistencyError,
        CsvRowError,
        BackupRestoreError,
    ],
)
def test_business_errors_inherit_application_error(error_class: type[Exception]) -> None:
    assert issubclass(error_class, ApplicationError)


def _make_transaction(**overrides: object) -> Transaction:
    values: dict[str, object] = {
        "account_id": 1,
        "transaction_date": date(2026, 1, 1),
        "type": "INCOME",
        "amount": Decimal("100.00"),
        "memo": "memo",
    }
    values.update(overrides)
    return Transaction(**values)


def _flush_error(
    session_factory: sessionmaker[Session],
    action: Callable[[Session], None],
) -> IntegrityError:
    with session_factory() as session:
        session.add_all([AccountType(id=1, name="type"), Owner(id=1, name="owner")])
        session.flush()
        session.add(Account(id=1, name="account", account_type_id=1, owner_id=1))
        session.add(_make_transaction())
        session.flush()
        with pytest.raises(IntegrityError) as caught:
            action(session)
            session.flush()
        session.rollback()
    return caught.value


def test_duplicate_key_becomes_duplicate_transaction_error(
    raw_session_factory: sessionmaker[Session],
) -> None:
    error = _flush_error(raw_session_factory, lambda s: s.add(_make_transaction()))
    assert isinstance(translate_integrity_error(error), DuplicateTransactionError)


def test_zero_amount_becomes_validation_error(
    raw_session_factory: sessionmaker[Session],
) -> None:
    error = _flush_error(
        raw_session_factory,
        lambda s: s.add(_make_transaction(amount=Decimal("0"), memo="zero")),
    )
    assert isinstance(translate_integrity_error(error), ValidationError)


def test_foreign_key_violation_becomes_referenced_master_error(
    raw_session_factory: sessionmaker[Session],
) -> None:
    error = _flush_error(
        raw_session_factory,
        lambda s: s.add(_make_transaction(account_id=999, memo="fk")),
    )
    assert isinstance(translate_integrity_error(error), ReferencedMasterError)


def test_deleting_referenced_account_becomes_referenced_master_error(
    raw_session_factory: sessionmaker[Session],
) -> None:
    def delete_account(session: Session) -> None:
        session.execute(delete(Account).where(Account.id == 1))

    error = _flush_error(raw_session_factory, delete_account)
    assert isinstance(translate_integrity_error(error), ReferencedMasterError)


def test_unclassified_integrity_error_becomes_generic_application_error(
    raw_session_factory: sessionmaker[Session],
) -> None:
    error = _flush_error(
        raw_session_factory,
        lambda s: s.add(_make_transaction(account_id=None, memo="null")),
    )
    result = translate_integrity_error(error)
    assert type(result) is ApplicationError
