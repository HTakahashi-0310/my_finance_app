"""マスタモデル向けRepository。"""

from __future__ import annotations

from collections.abc import Sequence

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.models.master import AccountType, Category, Owner
from app.repositories.base import BaseRepository


class AccountTypeRepository(BaseRepository[AccountType]):
    """口座種マスタのRepository。"""

    def __init__(self, session: Session) -> None:
        super().__init__(session, AccountType)

    def list_ordered(
        self,
        *,
        include_inactive: bool = False,
    ) -> Sequence[AccountType]:
        """表示順、名称、IDの順で口座種を取得する。"""
        statement = select(AccountType)

        if not include_inactive:
            statement = statement.where(AccountType.is_active.is_(True))

        statement = statement.order_by(
            AccountType.display_order,
            AccountType.name,
            AccountType.id,
        )
        return self.session.scalars(statement).all()

    def get_by_name(
        self,
        name: str,
    ) -> AccountType | None:
        """名称が完全一致する口座種を取得する。"""
        statement = select(AccountType).where(AccountType.name == name)
        return self.session.scalar(statement)

    def deactivate(
        self,
        entity: AccountType,
    ) -> AccountType:
        """口座種を論理的に無効化する。"""
        entity.is_active = False
        return entity

    def activate(
        self,
        entity: AccountType,
    ) -> AccountType:
        """口座種を再度有効化する。"""
        entity.is_active = True
        return entity


class OwnerRepository(BaseRepository[Owner]):
    """名義マスタのRepository。"""

    def __init__(self, session: Session) -> None:
        super().__init__(session, Owner)

    def list_ordered(
        self,
        *,
        include_inactive: bool = False,
    ) -> Sequence[Owner]:
        """表示順、名称、IDの順で名義を取得する。"""
        statement = select(Owner)

        if not include_inactive:
            statement = statement.where(Owner.is_active.is_(True))

        statement = statement.order_by(
            Owner.display_order,
            Owner.name,
            Owner.id,
        )
        return self.session.scalars(statement).all()

    def get_by_name(
        self,
        name: str,
    ) -> Owner | None:
        """名称が完全一致する名義を取得する。"""
        statement = select(Owner).where(Owner.name == name)
        return self.session.scalar(statement)

    def deactivate(
        self,
        entity: Owner,
    ) -> Owner:
        """名義を論理的に無効化する。"""
        entity.is_active = False
        return entity

    def activate(
        self,
        entity: Owner,
    ) -> Owner:
        """名義を再度有効化する。"""
        entity.is_active = True
        return entity


class CategoryRepository(BaseRepository[Category]):
    """カテゴリマスタのRepository。"""

    def __init__(self, session: Session) -> None:
        super().__init__(session, Category)

    def get_with_children(
        self,
        category_id: int,
    ) -> Category | None:
        """子カテゴリをeager loadしてカテゴリを取得する。"""
        statement = (
            select(Category)
            .where(Category.id == category_id)
            .options(selectinload(Category.children))
        )
        return self.session.scalar(statement)

    def list_by_type(
        self,
        category_type: str,
        *,
        include_inactive: bool = False,
    ) -> Sequence[Category]:
        """指定された収支区分のカテゴリを取得する。"""
        statement = select(Category).where(Category.type == category_type)

        if not include_inactive:
            statement = statement.where(Category.is_active.is_(True))

        statement = statement.order_by(
            Category.display_order,
            Category.name,
            Category.id,
        )
        return self.session.scalars(statement).all()

    def list_roots(
        self,
        *,
        category_type: str | None = None,
        include_inactive: bool = False,
    ) -> Sequence[Category]:
        """親を持たないルートカテゴリを子カテゴリ付きで取得する。"""
        statement = (
            select(Category)
            .where(Category.parent_id.is_(None))
            .options(selectinload(Category.children))
        )

        if category_type is not None:
            statement = statement.where(Category.type == category_type)

        if not include_inactive:
            statement = statement.where(Category.is_active.is_(True))

        statement = statement.order_by(
            Category.display_order,
            Category.name,
            Category.id,
        )
        return self.session.scalars(statement).all()

    def list_children(
        self,
        parent_id: int,
        *,
        include_inactive: bool = False,
    ) -> Sequence[Category]:
        """指定カテゴリの直接の子を取得する。"""
        statement = select(Category).where(Category.parent_id == parent_id)

        if not include_inactive:
            statement = statement.where(Category.is_active.is_(True))

        statement = statement.order_by(
            Category.display_order,
            Category.name,
            Category.id,
        )
        return self.session.scalars(statement).all()

    def list_active_descendants(self, category_id: int) -> Sequence[Category]:
        """有効な子孫カテゴリを浅い階層から順に取得する。

        無効な中間カテゴリの下にある有効な子孫も辿る。循環があっても
        訪問済みIDを記録して無限ループを避ける。
        """
        result: list[Category] = []
        visited_ids: set[int] = {category_id}
        frontier = [category_id]
        while frontier:
            statement = (
                select(Category)
                .where(Category.parent_id.in_(frontier))
                .order_by(Category.display_order, Category.name, Category.id)
            )
            frontier = []
            for child in self.session.scalars(statement).all():
                if child.id in visited_ids:
                    continue
                visited_ids.add(child.id)
                frontier.append(child.id)
                if child.is_active:
                    result.append(child)
        return result

    def has_children(self, category_id: int) -> bool:
        """有効無効を問わず直接の子を持つかを返す。"""
        statement = select(Category.id).where(Category.parent_id == category_id).limit(1)
        return self.session.scalar(statement) is not None

    def find_same_level_name(
        self,
        *,
        category_type: str,
        parent_id: int | None,
        name: str,
        exclude_id: int | None = None,
    ) -> Category | None:
        """同一区分、同一階層、同一名称のカテゴリを検索する。

        SQLiteではNULLを含む一般的な複合一意制約だけでは
        ルートカテゴリの重複を完全に防げないため、Serviceの
        事前検証でこのメソッドを使用する。
        """
        statement = select(Category).where(
            Category.type == category_type,
            Category.name == name,
        )

        if parent_id is None:
            statement = statement.where(Category.parent_id.is_(None))
        else:
            statement = statement.where(Category.parent_id == parent_id)

        if exclude_id is not None:
            statement = statement.where(Category.id != exclude_id)

        return self.session.scalar(statement)

    def list_ancestor_chain(
        self,
        category: Category,
    ) -> Sequence[Category]:
        """カテゴリの親をルートまで順番に取得する。

        戻り値は直近の親、祖父母、ルートの順となる。

        既存データに循環がある場合はValueErrorを送出する。
        Serviceは登録前の循環検証にもこのメソッドを利用できる。
        """
        ancestors: list[Category] = []
        current_parent_id = category.parent_id
        visited_ids: set[int] = set()

        if category.id is not None:
            visited_ids.add(category.id)

        while current_parent_id is not None:
            if current_parent_id in visited_ids:
                raise ValueError("Category hierarchy contains a cycle")

            visited_ids.add(current_parent_id)
            parent = self.get_by_id(current_parent_id)

            if parent is None:
                raise ValueError("Category hierarchy references a missing parent")

            ancestors.append(parent)
            current_parent_id = parent.parent_id

        return ancestors

    def deactivate(
        self,
        entity: Category,
    ) -> Category:
        """カテゴリを論理的に無効化する。"""
        entity.is_active = False
        return entity

    def activate(
        self,
        entity: Category,
    ) -> Category:
        """カテゴリを再度有効化する。"""
        entity.is_active = True
        return entity

    def list_hierarchy(self) -> list[tuple[int, str, int | None]]:
        """全カテゴリ(無効含む)の (id, name, parent_id) をエンティティ化せず取得する。"""
        statement = select(Category.id, Category.name, Category.parent_id)
        return [
            (int(i), str(n), None if p is None else int(p))
            for i, n, p in self.session.execute(statement)
        ]
