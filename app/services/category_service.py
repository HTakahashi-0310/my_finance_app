"""カテゴリマスタのApplication Service。"""

from __future__ import annotations

from collections.abc import Sequence

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from app.database import session_scope
from app.exceptions import (
    DuplicateMasterError,
    EntityNotFoundError,
    ReferencedMasterError,
    ValidationError,
)
from app.models.enums import CategoryType
from app.models.master import Category
from app.repositories.master_repository import CategoryRepository
from app.repositories.transaction_repository import TransactionRepository
from app.schemas.master import (
    CategoryCreate,
    CategoryDeactivationResult,
    CategoryRead,
    CategoryUpdate,
)
from app.services._audit import audited


class CategoryService:
    """カテゴリマスタのユースケースを提供する。"""

    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self._session_factory = session_factory

    def list_categories(
        self,
        category_type: CategoryType,
        *,
        include_inactive: bool = False,
    ) -> Sequence[CategoryRead]:
        """指定区分のカテゴリを表示順で取得する。"""
        validated_type = self._validate_type(category_type)
        with session_scope(self._session_factory) as session:
            repository = CategoryRepository(session)
            entities = repository.list_by_type(
                validated_type.value,
                include_inactive=include_inactive,
            )
            return tuple(self._to_read(entity) for entity in entities)

    @audited("services.category", "カテゴリ作成")
    def create_category(self, data: CategoryCreate) -> CategoryRead:
        """カテゴリを新規登録する。"""
        name = self._normalize_name(data.name)
        category_type = self._validate_type(data.type)
        parent_id = self._validate_parent_id(data.parent_id)
        display_order = self._validate_display_order(data.display_order)
        try:
            with session_scope(self._session_factory) as session:
                repository = CategoryRepository(session)
                self._validate_parent(repository, parent_id, category_type)
                self._ensure_name_is_available(
                    repository,
                    name=name,
                    category_type=category_type,
                    parent_id=parent_id,
                )
                entity = repository.add(
                    Category(
                        name=name,
                        type=category_type.value,
                        parent_id=parent_id,
                        display_order=display_order,
                        is_active=True,
                    )
                )
                repository.flush()
                return self._to_read(entity)
        except IntegrityError as error:
            raise ValidationError(
                "カテゴリを保存できませんでした。入力内容を確認してください。"
            ) from error

    @audited("services.category", "カテゴリ更新", id_param="category_id")
    def update_category(self, category_id: int, data: CategoryUpdate) -> CategoryRead:
        """既存のカテゴリを更新する。"""
        name = self._normalize_name(data.name)
        category_type = self._validate_type(data.type)
        parent_id = self._validate_parent_id(data.parent_id)
        display_order = self._validate_display_order(data.display_order)
        try:
            with session_scope(self._session_factory) as session:
                repository = CategoryRepository(session)
                entity = self._get_required(repository, category_id)
                if parent_id == entity.id:
                    raise ValidationError("カテゴリ自身を親に設定できません。")
                if entity.type != category_type.value:
                    self._validate_type_change_allowed(session, repository, entity)
                self._validate_parent(repository, parent_id, category_type)
                self._validate_no_cycle(repository, entity.id, parent_id)
                self._ensure_name_is_available(
                    repository,
                    name=name,
                    category_type=category_type,
                    parent_id=parent_id,
                    exclude_id=entity.id,
                )
                entity.name = name
                entity.type = category_type.value
                entity.parent_id = parent_id
                entity.display_order = display_order
                repository.flush()
                return self._to_read(entity)
        except IntegrityError as error:
            raise ValidationError(
                "カテゴリを保存できませんでした。入力内容を確認してください。"
            ) from error

    @audited("services.category", "カテゴリ無効化", id_param="category_id")
    def deactivate_category(
        self,
        category_id: int,
        *,
        cascade: bool = False,
    ) -> CategoryDeactivationResult:
        """カテゴリを無効化する。

        有効な子孫がある場合、cascade=False では何も変更せず警告情報
        (deactivated=False と有効な子孫の一覧)を返す。cascade=True では
        子孫も含めて同一トランザクションで無効化する。
        """
        with session_scope(self._session_factory) as session:
            repository = CategoryRepository(session)
            entity = self._get_required(repository, category_id)
            descendants = list(repository.list_active_descendants(entity.id))
            if descendants and not cascade:
                return CategoryDeactivationResult(
                    deactivated=False,
                    category=self._to_read(entity),
                    active_descendants=tuple(self._to_read(item) for item in descendants),
                )
            targets = [entity, *descendants] if entity.is_active else descendants
            for target in targets:
                repository.deactivate(target)
            repository.flush()
            return CategoryDeactivationResult(
                deactivated=True,
                category=self._to_read(entity),
                deactivated_ids=tuple(target.id for target in targets),
            )

    @audited("services.category", "カテゴリ再有効化", id_param="category_id")
    def activate_category(self, category_id: int) -> CategoryRead:
        """カテゴリを再有効化する。"""
        with session_scope(self._session_factory) as session:
            repository = CategoryRepository(session)
            entity = self._get_required(repository, category_id)
            repository.activate(entity)
            repository.flush()
            return self._to_read(entity)

    @staticmethod
    def _validate_type_change_allowed(
        session: Session,
        repository: CategoryRepository,
        entity: Category,
    ) -> None:
        if repository.has_children(entity.id):
            raise ValidationError("子カテゴリを持つカテゴリの区分は変更できません。")
        if TransactionRepository(session).count_by_category(entity.id) > 0:
            raise ReferencedMasterError("明細で使用されているカテゴリの区分は変更できません。")

    @staticmethod
    def _normalize_name(name: str) -> str:
        if not isinstance(name, str):
            raise ValidationError("カテゴリ名は文字列で入力してください。")
        normalized = name.strip()
        if not normalized:
            raise ValidationError("カテゴリ名を入力してください。")
        if len(normalized) > 100:
            raise ValidationError("カテゴリ名は100文字以内で入力してください。")
        return normalized

    @staticmethod
    def _validate_type(category_type: CategoryType) -> CategoryType:
        if not isinstance(category_type, CategoryType):
            raise ValidationError("カテゴリ区分が不正です。")
        return category_type

    @staticmethod
    def _validate_parent_id(parent_id: int | None) -> int | None:
        if parent_id is not None and (
            isinstance(parent_id, bool) or not isinstance(parent_id, int)
        ):
            raise ValidationError("親カテゴリIDが不正です。")
        return parent_id

    @staticmethod
    def _validate_display_order(display_order: int) -> int:
        if isinstance(display_order, bool) or not isinstance(display_order, int):
            raise ValidationError("表示順は整数で入力してください。")
        return display_order

    @staticmethod
    def _validate_parent(
        repository: CategoryRepository,
        parent_id: int | None,
        category_type: CategoryType,
    ) -> None:
        if parent_id is None:
            return
        parent = repository.get_by_id(parent_id)
        if parent is None:
            raise EntityNotFoundError("指定された親カテゴリが見つかりません。")
        if parent.type != category_type.value:
            raise ValidationError("親カテゴリと子カテゴリの区分は同じにしてください。")

    @staticmethod
    def _validate_no_cycle(
        repository: CategoryRepository,
        category_id: int,
        parent_id: int | None,
    ) -> None:
        current_id = parent_id
        visited_ids: set[int] = set()
        while current_id is not None:
            if current_id == category_id:
                raise ValidationError("カテゴリを循環参照させることはできません。")
            if current_id in visited_ids:
                raise ValidationError("既存のカテゴリ階層に循環参照があります。")
            visited_ids.add(current_id)
            current = repository.get_by_id(current_id)
            if current is None:
                raise EntityNotFoundError("カテゴリ階層の参照先が見つかりません。")
            current_id = current.parent_id

    @staticmethod
    def _ensure_name_is_available(
        repository: CategoryRepository,
        *,
        name: str,
        category_type: CategoryType,
        parent_id: int | None,
        exclude_id: int | None = None,
    ) -> None:
        duplicate = repository.find_same_level_name(
            category_type=category_type.value,
            parent_id=parent_id,
            name=name,
            exclude_id=exclude_id,
        )
        if duplicate is not None:
            raise DuplicateMasterError(
                "同一区分、同一階層に同じ名前のカテゴリが既に登録されています。"
            )

    @staticmethod
    def _get_required(repository: CategoryRepository, category_id: int) -> Category:
        entity = repository.get_by_id(category_id)
        if entity is None:
            raise EntityNotFoundError("指定されたカテゴリが見つかりません。")
        return entity

    @staticmethod
    def _to_read(entity: Category) -> CategoryRead:
        return CategoryRead(
            id=entity.id,
            name=entity.name,
            type=CategoryType(entity.type),
            parent_id=entity.parent_id,
            display_order=entity.display_order,
            is_active=entity.is_active,
            created_at=entity.created_at,
            updated_at=entity.updated_at,
        )
