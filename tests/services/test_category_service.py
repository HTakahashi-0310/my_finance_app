"""CategoryServiceのテスト。"""

from __future__ import annotations

from collections.abc import Callable
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy.orm import Session, sessionmaker

from app.exceptions import (
    DuplicateMasterError,
    EntityNotFoundError,
    ReferencedMasterError,
    ValidationError,
)
from app.models import Account, AccountType, Owner, Transaction
from app.models.enums import CategoryType
from app.models.master import Category
from app.repositories.master_repository import CategoryRepository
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

    result = service.deactivate_category(category.id)
    assert result.deactivated is True
    assert result.category.is_active is False
    assert result.deactivated_ids == (category.id,)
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


def _make_tree(service: CategoryService) -> tuple[int, int, int]:
    root = service.create_category(CategoryCreate(name="生活費", type=CategoryType.EXPENSE))
    child = service.create_category(
        CategoryCreate(name="食費", type=CategoryType.EXPENSE, parent_id=root.id)
    )
    grandchild = service.create_category(
        CategoryCreate(name="外食", type=CategoryType.EXPENSE, parent_id=child.id)
    )
    return root.id, child.id, grandchild.id


def _active_flags(service: CategoryService) -> dict[str, bool]:
    return {
        item.name: item.is_active
        for item in service.list_categories(CategoryType.EXPENSE, include_inactive=True)
    }


def _add_transaction(session_factory: sessionmaker[Session], category_id: int) -> None:
    with session_factory() as session:
        account_type = AccountType(name="種別", display_order=1, is_active=True)
        owner = Owner(name="名義", display_order=1, is_active=True)
        session.add_all([account_type, owner])
        session.flush()
        account = Account(
            name="口座",
            account_type_id=account_type.id,
            owner_id=owner.id,
            current_balance=Decimal("0.00"),
            display_order=1,
            is_active=True,
        )
        session.add(account)
        session.flush()
        session.add(
            Transaction(
                account_id=account.id,
                transaction_date=date(2026, 1, 1),
                type="EXPENSE",
                amount=Decimal("-100.00"),
                category_id=category_id,
                memo="",
            )
        )
        session.commit()


def test_deactivate_with_active_children_returns_warning_without_change(
    session_factory: sessionmaker[Session],
) -> None:
    service = CategoryService(session_factory)
    root_id, _, _ = _make_tree(service)

    result = service.deactivate_category(root_id)

    assert result.deactivated is False
    assert result.category.is_active is True
    assert [item.name for item in result.active_descendants] == ["食費", "外食"]
    assert result.deactivated_ids == ()
    assert _active_flags(service) == {"生活費": True, "食費": True, "外食": True}


def test_deactivate_ignores_inactive_children(
    session_factory: sessionmaker[Session],
) -> None:
    service = CategoryService(session_factory)
    root_id, child_id, grandchild_id = _make_tree(service)
    service.deactivate_category(grandchild_id)
    service.deactivate_category(child_id)

    result = service.deactivate_category(root_id)

    assert result.deactivated is True
    assert result.deactivated_ids == (root_id,)


def test_deactivate_cascade_deactivates_descendants(
    session_factory: sessionmaker[Session],
) -> None:
    service = CategoryService(session_factory)
    root_id, child_id, grandchild_id = _make_tree(service)

    result = service.deactivate_category(root_id, cascade=True)

    assert result.deactivated is True
    assert set(result.deactivated_ids) == {root_id, child_id, grandchild_id}
    assert _active_flags(service) == {"生活費": False, "食費": False, "外食": False}


def test_deactivate_cascade_rolls_back_on_failure(
    session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service = CategoryService(session_factory)
    root_id, _, _ = _make_tree(service)
    original = CategoryRepository.deactivate
    calls = {"count": 0}

    def failing_deactivate(self: CategoryRepository, entity: Category) -> Category:
        calls["count"] += 1
        if calls["count"] == 2:
            raise RuntimeError("boom")
        return original(self, entity)

    monkeypatch.setattr(CategoryRepository, "deactivate", failing_deactivate)

    with pytest.raises(RuntimeError):
        service.deactivate_category(root_id, cascade=True)

    monkeypatch.undo()
    assert calls["count"] == 2
    assert _active_flags(service) == {"生活費": True, "食費": True, "外食": True}


def test_type_change_is_rejected_for_referenced_category(
    session_factory: sessionmaker[Session],
) -> None:
    service = CategoryService(session_factory)
    category = service.create_category(CategoryCreate(name="食費", type=CategoryType.EXPENSE))
    _add_transaction(session_factory, category.id)

    with pytest.raises(ReferencedMasterError):
        service.update_category(
            category.id,
            CategoryUpdate(name="食費", type=CategoryType.INCOME, parent_id=None, display_order=0),
        )
    assert service.list_categories(CategoryType.EXPENSE)[0].type is CategoryType.EXPENSE


def test_type_change_is_rejected_for_category_with_children(
    session_factory: sessionmaker[Session],
) -> None:
    service = CategoryService(session_factory)
    root_id, _, _ = _make_tree(service)

    with pytest.raises(ValidationError):
        service.update_category(
            root_id,
            CategoryUpdate(
                name="生活費", type=CategoryType.INCOME, parent_id=None, display_order=0
            ),
        )


def test_type_change_is_allowed_for_unused_leaf_and_rename_keeps_working(
    session_factory: sessionmaker[Session],
) -> None:
    service = CategoryService(session_factory)
    category = service.create_category(CategoryCreate(name="食費", type=CategoryType.EXPENSE))
    _add_transaction(session_factory, category.id)

    renamed = service.update_category(
        category.id,
        CategoryUpdate(name="食料", type=CategoryType.EXPENSE, parent_id=None, display_order=0),
    )
    assert renamed.name == "食料"

    other = service.create_category(CategoryCreate(name="臨時", type=CategoryType.EXPENSE))
    changed = service.update_category(
        other.id,
        CategoryUpdate(name="臨時", type=CategoryType.INCOME, parent_id=None, display_order=0),
    )
    assert changed.type is CategoryType.INCOME
