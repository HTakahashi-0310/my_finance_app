"""マスタRepositoryのテスト。"""

from __future__ import annotations

from uuid import uuid4

from sqlalchemy import inspect
from sqlalchemy.orm import Session

from app.models import AccountType, Category, Owner
from app.repositories.master_repository import (
    AccountTypeRepository,
    CategoryRepository,
    OwnerRepository,
)


def unique_name(prefix: str) -> str:
    """テスト内で重複しない名称を生成する。"""
    return f"{prefix}-{uuid4().hex}"


def test_account_type_repository_lists_active_items_in_order(
    session: Session,
) -> None:
    """既定では有効な口座種だけを表示順で返す。"""
    repository = AccountTypeRepository(session)
    repository.add_all(
        [
            AccountType(
                name="証券口座",
                display_order=2,
                is_active=True,
            ),
            AccountType(
                name="銀行口座",
                display_order=1,
                is_active=True,
            ),
            AccountType(
                name="無効口座種",
                display_order=0,
                is_active=False,
            ),
        ]
    )
    repository.flush()

    active_items = list(repository.list_ordered())
    all_items = list(repository.list_ordered(include_inactive=True))

    assert [item.name for item in active_items] == [
        "銀行口座",
        "証券口座",
    ]
    assert [item.name for item in all_items] == [
        "無効口座種",
        "銀行口座",
        "証券口座",
    ]


def test_account_type_repository_gets_by_name(
    session: Session,
) -> None:
    """名称が完全一致する口座種を取得できる。"""
    repository = AccountTypeRepository(session)
    account_type = repository.add(
        AccountType(
            name="現金・財布",
            display_order=1,
            is_active=True,
        )
    )
    repository.flush()

    found = repository.get_by_name("現金・財布")
    missing = repository.get_by_name("存在しない口座種")

    assert found is account_type
    assert missing is None


def test_account_type_repository_deactivates_without_commit(
    session: Session,
) -> None:
    """口座種の無効化はSession上の変更にとどまる。"""
    repository = AccountTypeRepository(session)
    account_type = repository.add(
        AccountType(
            name="電子マネー",
            display_order=1,
            is_active=True,
        )
    )
    repository.flush()

    repository.deactivate(account_type)

    assert account_type.is_active is False
    assert session.in_transaction() is True


def test_owner_repository_filters_inactive_items(
    session: Session,
) -> None:
    """名義一覧は既定で無効データを除外する。"""
    repository = OwnerRepository(session)
    active_owner = repository.add(
        Owner(
            name="名義A",
            display_order=2,
            is_active=True,
        )
    )
    inactive_owner = repository.add(
        Owner(
            name="名義B",
            display_order=1,
            is_active=False,
        )
    )
    repository.flush()

    active_items = list(repository.list_ordered())
    all_items = list(repository.list_ordered(include_inactive=True))

    assert active_items == [active_owner]
    assert all_items == [inactive_owner, active_owner]


def test_owner_repository_can_reactivate_owner(
    session: Session,
) -> None:
    """無効な名義を再度有効化できる。"""
    repository = OwnerRepository(session)
    owner = repository.add(
        Owner(
            name="再有効化対象",
            display_order=1,
            is_active=False,
        )
    )
    repository.flush()

    repository.activate(owner)
    repository.flush()

    assert owner.is_active is True
    assert list(repository.list_ordered()) == [owner]


def test_category_repository_lists_roots_with_children_loaded(
    session: Session,
) -> None:
    """ルートカテゴリ取得時に直接の子がeager loadされる。"""
    repository = CategoryRepository(session)

    root = repository.add(
        Category(
            name="食費",
            type="EXPENSE",
            display_order=1,
            is_active=True,
        )
    )
    repository.flush()

    repository.add_all(
        [
            Category(
                name="外食",
                type="EXPENSE",
                parent_id=root.id,
                display_order=2,
                is_active=True,
            ),
            Category(
                name="食料品",
                type="EXPENSE",
                parent_id=root.id,
                display_order=1,
                is_active=True,
            ),
        ]
    )
    repository.flush()
    session.expire_all()

    roots = list(repository.list_roots(category_type="EXPENSE"))

    assert len(roots) == 1
    loaded_root = roots[0]
    assert loaded_root.name == "食費"
    assert "children" not in inspect(loaded_root).unloaded
    assert [child.name for child in loaded_root.children] == [
        "食料品",
        "外食",
    ]


def test_category_repository_lists_direct_children(
    session: Session,
) -> None:
    """指定カテゴリの直接の子だけを取得する。"""
    repository = CategoryRepository(session)

    root = repository.add(
        Category(
            name=unique_name("ルート"),
            type="EXPENSE",
        )
    )
    repository.flush()

    active_child = repository.add(
        Category(
            name=unique_name("有効な子"),
            type="EXPENSE",
            parent_id=root.id,
            display_order=2,
            is_active=True,
        )
    )
    inactive_child = repository.add(
        Category(
            name=unique_name("無効な子"),
            type="EXPENSE",
            parent_id=root.id,
            display_order=1,
            is_active=False,
        )
    )
    repository.flush()

    active_items = list(repository.list_children(root.id))
    all_items = list(
        repository.list_children(
            root.id,
            include_inactive=True,
        )
    )

    assert active_items == [active_child]
    assert all_items == [inactive_child, active_child]


def test_category_repository_finds_same_level_name(
    session: Session,
) -> None:
    """同一区分、同一階層、同一名称を検索できる。"""
    repository = CategoryRepository(session)

    root = repository.add(
        Category(
            name="生活費",
            type="EXPENSE",
        )
    )
    repository.flush()

    child = repository.add(
        Category(
            name="日用品",
            type="EXPENSE",
            parent_id=root.id,
        )
    )
    repository.flush()

    duplicate = repository.find_same_level_name(
        category_type="EXPENSE",
        parent_id=root.id,
        name="日用品",
    )
    excluded = repository.find_same_level_name(
        category_type="EXPENSE",
        parent_id=root.id,
        name="日用品",
        exclude_id=child.id,
    )
    different_level = repository.find_same_level_name(
        category_type="EXPENSE",
        parent_id=None,
        name="日用品",
    )
    different_type = repository.find_same_level_name(
        category_type="INCOME",
        parent_id=root.id,
        name="日用品",
    )

    assert duplicate is child
    assert excluded is None
    assert different_level is None
    assert different_type is None


def test_category_repository_returns_ancestor_chain(
    session: Session,
) -> None:
    """直近の親からルートまでを順番に取得する。"""
    repository = CategoryRepository(session)

    root = repository.add(
        Category(
            name=unique_name("ルート"),
            type="EXPENSE",
        )
    )
    repository.flush()

    middle = repository.add(
        Category(
            name=unique_name("中間"),
            type="EXPENSE",
            parent_id=root.id,
        )
    )
    repository.flush()

    leaf = repository.add(
        Category(
            name=unique_name("末端"),
            type="EXPENSE",
            parent_id=middle.id,
        )
    )
    repository.flush()

    ancestors = list(repository.list_ancestor_chain(leaf))

    assert [item.id for item in ancestors] == [
        middle.id,
        root.id,
    ]


def test_category_repository_deactivates_category(
    session: Session,
) -> None:
    """カテゴリを物理削除せず無効化できる。"""
    repository = CategoryRepository(session)
    category = repository.add(
        Category(
            name=unique_name("無効化対象"),
            type="EXPENSE",
            is_active=True,
        )
    )
    repository.flush()

    repository.deactivate(category)
    repository.flush()

    assert category.is_active is False
    assert list(repository.list_by_type("EXPENSE")) == []
    assert list(
        repository.list_by_type(
            "EXPENSE",
            include_inactive=True,
        )
    ) == [category]
