"""CategoryServiceのテスト。"""

from __future__ import annotations

from collections.abc import Callable

import pytest
from sqlalchemy.orm import Session, sessionmaker

from app.exceptions import DuplicateMasterError, EntityNotFoundError, ValidationError
from app.models.enums import CategoryType
from app.schemas.master import CategoryCreate, CategoryUpdate
from app.services.category_service import CategoryService


def test_create_root_and_child_categories(session_factory: sessionmaker[Session]) -> None:
    service = CategoryService(session_factory)
    root = service.create_category(
        CategoryCreate(name="生活費", type=CategoryType.EXPENSE, display_order=1)
    )
    child = service.create_category(
        CategoryCreate(
            name="食費",
            type=CategoryType.EXPENSE,
            parent_id=root.id,
            display_order=2,
        )
    )

    assert root.parent_id is None
    assert child.parent_id == root.id
    assert child.type is CategoryType.EXPENSE


def test_list_categories_filters_type_and_inactive(
    session_factory: sessionmaker[Session],
) -> None:
    service = CategoryService(session_factory)
    expense = service.create_category(CategoryCreate(name="食費", type=CategoryType.EXPENSE))
    service.create_category(CategoryCreate(name="給与", type=CategoryType.INCOME))
    service.deactivate_category(expense.id)

    assert service.list_categories(CategoryType.EXPENSE) == ()
    assert [
        item.name for item in service.list_categories(CategoryType.EXPENSE, include_inactive=True)
    ] == ["食費"]
    assert [item.name for item in service.list_categories(CategoryType.INCOME)] == ["給与"]


@pytest.mark.parametrize("name", ["", "   ", "x" * 101])
def test_create_rejects_invalid_name(
    session_factory: sessionmaker[Session],
    name: str,
) -> None:
    service = CategoryService(session_factory)
    with pytest.raises(ValidationError):
        service.create_category(CategoryCreate(name=name, type=CategoryType.EXPENSE))


def test_rejects_parent_with_different_type(
    session_factory: sessionmaker[Session],
) -> None:
    service = CategoryService(session_factory)
    parent = service.create_category(CategoryCreate(name="収入", type=CategoryType.INCOME))

    with pytest.raises(ValidationError):
        service.create_category(
            CategoryCreate(
                name="食費",
                type=CategoryType.EXPENSE,
                parent_id=parent.id,
            )
        )


def test_rejects_duplicate_at_same_type_and_level(
    session_factory: sessionmaker[Session],
) -> None:
    service = CategoryService(session_factory)
    service.create_category(CategoryCreate(name="食費", type=CategoryType.EXPENSE))

    with pytest.raises(DuplicateMasterError):
        service.create_category(CategoryCreate(name=" 食費 ", type=CategoryType.EXPENSE))


def test_allows_same_name_at_different_level_or_type(
    session_factory: sessionmaker[Session],
) -> None:
    service = CategoryService(session_factory)
    parent = service.create_category(CategoryCreate(name="生活費", type=CategoryType.EXPENSE))
    service.create_category(
        CategoryCreate(name="食費", type=CategoryType.EXPENSE, parent_id=parent.id)
    )
    service.create_category(CategoryCreate(name="食費", type=CategoryType.EXPENSE))
    service.create_category(CategoryCreate(name="食費", type=CategoryType.INCOME))

    assert len(service.list_categories(CategoryType.EXPENSE)) == 3
    assert len(service.list_categories(CategoryType.INCOME)) == 1


def test_update_category(session_factory: sessionmaker[Session]) -> None:
    service = CategoryService(session_factory)
    category = service.create_category(CategoryCreate(name="食事", type=CategoryType.EXPENSE))

    updated = service.update_category(
        category.id,
        CategoryUpdate(
            name="食費",
            type=CategoryType.EXPENSE,
            parent_id=None,
            display_order=3,
        ),
    )

    assert updated.name == "食費"
    assert updated.display_order == 3


def test_rejects_self_reference(session_factory: sessionmaker[Session]) -> None:
    service = CategoryService(session_factory)
    category = service.create_category(CategoryCreate(name="食費", type=CategoryType.EXPENSE))

    with pytest.raises(ValidationError):
        service.update_category(
            category.id,
            CategoryUpdate(
                name="食費",
                type=CategoryType.EXPENSE,
                parent_id=category.id,
                display_order=0,
            ),
        )


def test_rejects_cycle(session_factory: sessionmaker[Session]) -> None:
    service = CategoryService(session_factory)
    root = service.create_category(CategoryCreate(name="生活費", type=CategoryType.EXPENSE))
    child = service.create_category(
        CategoryCreate(name="食費", type=CategoryType.EXPENSE, parent_id=root.id)
    )

    with pytest.raises(ValidationError):
        service.update_category(
            root.id,
            CategoryUpdate(
                name="生活費",
                type=CategoryType.EXPENSE,
                parent_id=child.id,
                display_order=0,
            ),
        )


def test_deactivate_and_activate_category(
    session_factory: sessionmaker[Session],
) -> None:
    service = CategoryService(session_factory)
    category = service.create_category(CategoryCreate(name="食費", type=CategoryType.EXPENSE))

    assert service.deactivate_category(category.id).is_active is False
    assert service.activate_category(category.id).is_active is True


def test_missing_category_is_rejected(
    session_factory: sessionmaker[Session],
) -> None:
    service = CategoryService(session_factory)
    operations: tuple[Callable[[], object], ...] = (
        lambda: service.update_category(
            999,
            CategoryUpdate(
                name="食費",
                type=CategoryType.EXPENSE,
                parent_id=None,
                display_order=0,
            ),
        ),
        lambda: service.deactivate_category(999),
        lambda: service.activate_category(999),
    )

    for operation in operations:
        with pytest.raises(EntityNotFoundError):
            operation()
