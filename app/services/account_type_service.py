"""口座種マスタのApplication Service。"""

from __future__ import annotations

from collections.abc import Sequence

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from app.database import session_scope
from app.exceptions import DuplicateMasterError, EntityNotFoundError, ValidationError
from app.models.master import AccountType
from app.repositories.master_repository import AccountTypeRepository
from app.schemas.master import AccountTypeCreate, AccountTypeRead, AccountTypeUpdate
from app.services._audit import audited


class AccountTypeService:
    """口座種マスタのユースケースを提供する。"""

    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self._session_factory = session_factory

    def list_account_types(
        self,
        *,
        include_inactive: bool = False,
    ) -> Sequence[AccountTypeRead]:
        """口座種を表示順で取得する。"""
        with session_scope(self._session_factory) as session:
            repository = AccountTypeRepository(session)
            entities = repository.list_ordered(include_inactive=include_inactive)
            return tuple(self._to_read(entity) for entity in entities)

    @audited("services.account_type", "口座種作成")
    def create_account_type(self, data: AccountTypeCreate) -> AccountTypeRead:
        """口座種を新規登録する。"""
        name = self._normalize_name(data.name)
        display_order = self._validate_display_order(data.display_order)
        try:
            with session_scope(self._session_factory) as session:
                repository = AccountTypeRepository(session)
                self._ensure_name_is_available(repository, name)
                entity = repository.add(
                    AccountType(
                        name=name,
                        display_order=display_order,
                        is_active=True,
                    )
                )
                repository.flush()
                return self._to_read(entity)
        except IntegrityError as error:
            raise DuplicateMasterError("同じ名前の口座種が既に登録されています。") from error

    @audited("services.account_type", "口座種更新", id_param="account_type_id")
    def update_account_type(
        self,
        account_type_id: int,
        data: AccountTypeUpdate,
    ) -> AccountTypeRead:
        """既存の口座種を更新する。"""
        name = self._normalize_name(data.name)
        display_order = self._validate_display_order(data.display_order)
        try:
            with session_scope(self._session_factory) as session:
                repository = AccountTypeRepository(session)
                entity = self._get_required(repository, account_type_id)
                duplicate = repository.get_by_name(name)
                if duplicate is not None and duplicate.id != entity.id:
                    raise DuplicateMasterError("同じ名前の口座種が既に登録されています。")
                entity.name = name
                entity.display_order = display_order
                repository.flush()
                return self._to_read(entity)
        except IntegrityError as error:
            raise DuplicateMasterError("同じ名前の口座種が既に登録されています。") from error

    @audited("services.account_type", "口座種無効化", id_param="account_type_id")
    def deactivate_account_type(self, account_type_id: int) -> AccountTypeRead:
        """口座種を無効化する。"""
        with session_scope(self._session_factory) as session:
            repository = AccountTypeRepository(session)
            entity = self._get_required(repository, account_type_id)
            repository.deactivate(entity)
            repository.flush()
            return self._to_read(entity)

    @audited("services.account_type", "口座種再有効化", id_param="account_type_id")
    def activate_account_type(self, account_type_id: int) -> AccountTypeRead:
        """口座種を再有効化する。"""
        with session_scope(self._session_factory) as session:
            repository = AccountTypeRepository(session)
            entity = self._get_required(repository, account_type_id)
            repository.activate(entity)
            repository.flush()
            return self._to_read(entity)

    @staticmethod
    def _normalize_name(name: str) -> str:
        if not isinstance(name, str):
            raise ValidationError("口座種名は文字列で入力してください。")
        normalized = name.strip()
        if not normalized:
            raise ValidationError("口座種名を入力してください。")
        if len(normalized) > 100:
            raise ValidationError("口座種名は100文字以内で入力してください。")
        return normalized

    @staticmethod
    def _validate_display_order(display_order: int) -> int:
        if isinstance(display_order, bool) or not isinstance(display_order, int):
            raise ValidationError("表示順は整数で入力してください。")
        return display_order

    @staticmethod
    def _ensure_name_is_available(
        repository: AccountTypeRepository,
        name: str,
    ) -> None:
        if repository.get_by_name(name) is not None:
            raise DuplicateMasterError("同じ名前の口座種が既に登録されています。")

    @staticmethod
    def _get_required(
        repository: AccountTypeRepository,
        account_type_id: int,
    ) -> AccountType:
        entity = repository.get_by_id(account_type_id)
        if entity is None:
            raise EntityNotFoundError("指定された口座種が見つかりません。")
        return entity

    @staticmethod
    def _to_read(entity: AccountType) -> AccountTypeRead:
        return AccountTypeRead(
            id=entity.id,
            name=entity.name,
            display_order=entity.display_order,
            is_active=entity.is_active,
            created_at=entity.created_at,
            updated_at=entity.updated_at,
        )
