"""名義マスタのApplication Service。"""

from __future__ import annotations

from collections.abc import Sequence

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from app.database import session_scope
from app.exceptions import DuplicateMasterError, EntityNotFoundError, ValidationError
from app.models.master import Owner
from app.repositories.master_repository import OwnerRepository
from app.schemas.master import OwnerCreate, OwnerRead, OwnerUpdate
from app.services._audit import audited


class OwnerService:
    """名義マスタのユースケースを提供する。"""

    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self._session_factory = session_factory

    def list_owners(
        self,
        *,
        include_inactive: bool = False,
    ) -> Sequence[OwnerRead]:
        """名義を表示順で取得する。"""
        with session_scope(self._session_factory) as session:
            repository = OwnerRepository(session)
            entities = repository.list_ordered(include_inactive=include_inactive)
            return tuple(self._to_read(entity) for entity in entities)

    @audited("services.owner", "名義作成")
    def create_owner(self, data: OwnerCreate) -> OwnerRead:
        """名義を新規登録する。"""
        name = self._normalize_name(data.name)
        display_order = self._validate_display_order(data.display_order)
        try:
            with session_scope(self._session_factory) as session:
                repository = OwnerRepository(session)
                self._ensure_name_is_available(repository, name)
                entity = repository.add(
                    Owner(
                        name=name,
                        display_order=display_order,
                        is_active=True,
                    )
                )
                repository.flush()
                return self._to_read(entity)
        except IntegrityError as error:
            raise DuplicateMasterError("同じ名前の名義が既に登録されています。") from error

    @audited("services.owner", "名義更新", id_param="owner_id")
    def update_owner(self, owner_id: int, data: OwnerUpdate) -> OwnerRead:
        """既存の名義を更新する。"""
        name = self._normalize_name(data.name)
        display_order = self._validate_display_order(data.display_order)
        try:
            with session_scope(self._session_factory) as session:
                repository = OwnerRepository(session)
                entity = self._get_required(repository, owner_id)
                duplicate = repository.get_by_name(name)
                if duplicate is not None and duplicate.id != entity.id:
                    raise DuplicateMasterError("同じ名前の名義が既に登録されています。")
                entity.name = name
                entity.display_order = display_order
                repository.flush()
                return self._to_read(entity)
        except IntegrityError as error:
            raise DuplicateMasterError("同じ名前の名義が既に登録されています。") from error

    @audited("services.owner", "名義無効化", id_param="owner_id")
    def deactivate_owner(self, owner_id: int) -> OwnerRead:
        """名義を無効化する。"""
        with session_scope(self._session_factory) as session:
            repository = OwnerRepository(session)
            entity = self._get_required(repository, owner_id)
            repository.deactivate(entity)
            repository.flush()
            return self._to_read(entity)

    @audited("services.owner", "名義再有効化", id_param="owner_id")
    def activate_owner(self, owner_id: int) -> OwnerRead:
        """名義を再有効化する。"""
        with session_scope(self._session_factory) as session:
            repository = OwnerRepository(session)
            entity = self._get_required(repository, owner_id)
            repository.activate(entity)
            repository.flush()
            return self._to_read(entity)

    @staticmethod
    def _normalize_name(name: str) -> str:
        if not isinstance(name, str):
            raise ValidationError("名義名は文字列で入力してください。")
        normalized = name.strip()
        if not normalized:
            raise ValidationError("名義名を入力してください。")
        if len(normalized) > 100:
            raise ValidationError("名義名は100文字以内で入力してください。")
        return normalized

    @staticmethod
    def _validate_display_order(display_order: int) -> int:
        if isinstance(display_order, bool) or not isinstance(display_order, int):
            raise ValidationError("表示順は整数で入力してください。")
        return display_order

    @staticmethod
    def _ensure_name_is_available(repository: OwnerRepository, name: str) -> None:
        if repository.get_by_name(name) is not None:
            raise DuplicateMasterError("同じ名前の名義が既に登録されています。")

    @staticmethod
    def _get_required(repository: OwnerRepository, owner_id: int) -> Owner:
        entity = repository.get_by_id(owner_id)
        if entity is None:
            raise EntityNotFoundError("指定された名義が見つかりません。")
        return entity

    @staticmethod
    def _to_read(entity: Owner) -> OwnerRead:
        return OwnerRead(
            id=entity.id,
            name=entity.name,
            display_order=entity.display_order,
            is_active=entity.is_active,
            created_at=entity.created_at,
            updated_at=entity.updated_at,
        )
