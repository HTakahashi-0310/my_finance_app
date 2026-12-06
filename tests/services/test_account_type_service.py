"""AccountTypeServiceのテスト。"""

from __future__ import annotations

from collections.abc import Callable

from sqlalchemy.orm import Session, sessionmaker

from app.exceptions import DuplicateMasterError, EntityNotFoundError, ValidationError
from app.models.master import AccountType
from app.schemas.master import AccountTypeCreate, AccountTypeUpdate
from app.services.account_type_service import AccountTypeService


def test_create_and_list_account_types(
    session_factory: sessionmaker[Session],
) -> None:
    service = AccountTypeService(session_factory)

    created = service.create_account_type(AccountTypeCreate(name=" 銀行口座 ", display_order=2))
    listed = service.list_account_types()

    assert created.id > 0
    assert created.name == "銀行口座"
    assert created.display_order == 2
    assert created.is_active is True
    assert [item.name for item in listed] == ["銀行口座"]


def test_list_orders_by_display_order_name_and_id(
    session_factory: sessionmaker[Session],
) -> None:
    service = AccountTypeService(session_factory)
    service.create_account_type(AccountTypeCreate(name="証券口座", display_order=2))
    service.create_account_type(AccountTypeCreate(name="銀行口座", display_order=1))
    service.create_account_type(AccountTypeCreate(name="現金", display_order=2))

    result = service.list_account_types()

    assert [item.name for item in result] == ["銀行口座", "現金", "証券口座"]


def test_create_rejects_invalid_name(
    session_factory: sessionmaker[Session],
) -> None:
    service = AccountTypeService(session_factory)

    for name in ("", "   ", "x" * 101):
        try:
            service.create_account_type(AccountTypeCreate(name=name))
        except ValidationError:
            pass
        else:
            raise AssertionError("ValidationError was not raised")


def test_create_rejects_duplicate_name(
    session_factory: sessionmaker[Session],
) -> None:
    service = AccountTypeService(session_factory)
    service.create_account_type(AccountTypeCreate(name="銀行口座"))

    try:
        service.create_account_type(AccountTypeCreate(name=" 銀行口座 "))
    except DuplicateMasterError:
        pass
    else:
        raise AssertionError("DuplicateMasterError was not raised")


def test_update_account_type(session_factory: sessionmaker[Session]) -> None:
    service = AccountTypeService(session_factory)
    created = service.create_account_type(AccountTypeCreate(name="銀行", display_order=1))

    updated = service.update_account_type(
        created.id,
        AccountTypeUpdate(name="銀行口座", display_order=3),
    )

    assert updated.name == "銀行口座"
    assert updated.display_order == 3


def test_update_rejects_duplicate_name(
    session_factory: sessionmaker[Session],
) -> None:
    service = AccountTypeService(session_factory)
    first = service.create_account_type(AccountTypeCreate(name="銀行口座"))
    service.create_account_type(AccountTypeCreate(name="証券口座"))

    try:
        service.update_account_type(
            first.id,
            AccountTypeUpdate(name="証券口座", display_order=0),
        )
    except DuplicateMasterError:
        pass
    else:
        raise AssertionError("DuplicateMasterError was not raised")


def test_deactivate_and_activate_account_type(
    session_factory: sessionmaker[Session],
) -> None:
    service = AccountTypeService(session_factory)
    created = service.create_account_type(AccountTypeCreate(name="銀行口座"))

    deactivated = service.deactivate_account_type(created.id)
    active_only = service.list_account_types()
    all_items = service.list_account_types(include_inactive=True)
    activated = service.activate_account_type(created.id)

    assert deactivated.is_active is False
    assert active_only == ()
    assert [item.is_active for item in all_items] == [False]
    assert activated.is_active is True


def test_missing_account_type_is_rejected(
    session_factory: sessionmaker[Session],
) -> None:
    service = AccountTypeService(session_factory)

    operations: tuple[Callable[[], object], ...] = (
        lambda: service.update_account_type(
            999,
            AccountTypeUpdate(name="銀行口座", display_order=0),
        ),
        lambda: service.deactivate_account_type(999),
        lambda: service.activate_account_type(999),
    )
    for operation in operations:
        try:
            operation()
        except EntityNotFoundError:
            pass
        else:
            raise AssertionError("EntityNotFoundError was not raised")


def test_validation_error_rolls_back(
    session_factory: sessionmaker[Session],
) -> None:
    service = AccountTypeService(session_factory)
    service.create_account_type(AccountTypeCreate(name="銀行口座"))

    try:
        service.create_account_type(AccountTypeCreate(name="銀行口座"))
    except DuplicateMasterError:
        pass

    with session_factory() as session:
        entities = session.query(AccountType).all()
    assert [entity.name for entity in entities] == ["銀行口座"]
