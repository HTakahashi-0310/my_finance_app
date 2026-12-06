"""OwnerServiceのテスト。"""

from __future__ import annotations

from collections.abc import Callable

import pytest
from sqlalchemy.orm import Session, sessionmaker

from app.exceptions import DuplicateMasterError, EntityNotFoundError, ValidationError
from app.models.master import Owner
from app.schemas.master import OwnerCreate, OwnerUpdate
from app.services.owner_service import OwnerService


def test_create_and_list_owners(session_factory: sessionmaker[Session]) -> None:
    service = OwnerService(session_factory)

    created = service.create_owner(OwnerCreate(name=" 本人 ", display_order=2))
    listed = service.list_owners()

    assert created.id > 0
    assert created.name == "本人"
    assert created.display_order == 2
    assert created.is_active is True
    assert [item.name for item in listed] == ["本人"]


def test_list_orders_by_display_order_name_and_id(
    session_factory: sessionmaker[Session],
) -> None:
    service = OwnerService(session_factory)
    service.create_owner(OwnerCreate(name="家族B", display_order=2))
    service.create_owner(OwnerCreate(name="本人", display_order=1))
    service.create_owner(OwnerCreate(name="家族A", display_order=2))

    result = service.list_owners()

    assert [item.name for item in result] == ["本人", "家族A", "家族B"]


@pytest.mark.parametrize("name", ["", "   ", "x" * 101])
def test_create_rejects_invalid_name(
    session_factory: sessionmaker[Session],
    name: str,
) -> None:
    service = OwnerService(session_factory)

    with pytest.raises(ValidationError):
        service.create_owner(OwnerCreate(name=name))


def test_create_rejects_non_integer_display_order(
    session_factory: sessionmaker[Session],
) -> None:
    service = OwnerService(session_factory)

    with pytest.raises(ValidationError):
        service.create_owner(OwnerCreate(name="本人", display_order=True))


def test_create_rejects_duplicate_name(
    session_factory: sessionmaker[Session],
) -> None:
    service = OwnerService(session_factory)
    service.create_owner(OwnerCreate(name="本人"))

    with pytest.raises(DuplicateMasterError):
        service.create_owner(OwnerCreate(name=" 本人 "))


def test_update_owner(session_factory: sessionmaker[Session]) -> None:
    service = OwnerService(session_factory)
    created = service.create_owner(OwnerCreate(name="自分", display_order=1))

    updated = service.update_owner(
        created.id,
        OwnerUpdate(name="本人", display_order=3),
    )

    assert updated.name == "本人"
    assert updated.display_order == 3


def test_update_rejects_duplicate_name(
    session_factory: sessionmaker[Session],
) -> None:
    service = OwnerService(session_factory)
    first = service.create_owner(OwnerCreate(name="本人"))
    service.create_owner(OwnerCreate(name="家族"))

    with pytest.raises(DuplicateMasterError):
        service.update_owner(
            first.id,
            OwnerUpdate(name="家族", display_order=0),
        )


def test_deactivate_and_activate_owner(
    session_factory: sessionmaker[Session],
) -> None:
    service = OwnerService(session_factory)
    created = service.create_owner(OwnerCreate(name="本人"))

    deactivated = service.deactivate_owner(created.id)
    active_only = service.list_owners()
    all_items = service.list_owners(include_inactive=True)
    activated = service.activate_owner(created.id)

    assert deactivated.is_active is False
    assert active_only == ()
    assert [item.is_active for item in all_items] == [False]
    assert activated.is_active is True


def test_missing_owner_is_rejected(
    session_factory: sessionmaker[Session],
) -> None:
    service = OwnerService(session_factory)
    operations: tuple[Callable[[], object], ...] = (
        lambda: service.update_owner(
            999,
            OwnerUpdate(name="本人", display_order=0),
        ),
        lambda: service.deactivate_owner(999),
        lambda: service.activate_owner(999),
    )

    for operation in operations:
        with pytest.raises(EntityNotFoundError):
            operation()


def test_duplicate_error_leaves_only_original_owner(
    session_factory: sessionmaker[Session],
) -> None:
    service = OwnerService(session_factory)
    service.create_owner(OwnerCreate(name="本人"))

    with pytest.raises(DuplicateMasterError):
        service.create_owner(OwnerCreate(name="本人"))

    with session_factory() as session:
        entities = session.query(Owner).all()
    assert [entity.name for entity in entities] == ["本人"]
