"""口座のApplication Service。"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from decimal import Decimal

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from app.database import session_scope
from app.exceptions import EntityNotFoundError, ValidationError
from app.logger import get_logger
from app.models.account import Account
from app.models.master import AccountType, Owner
from app.repositories.account_repository import AccountRepository
from app.repositories.master_repository import AccountTypeRepository, OwnerRepository
from app.schemas.account import (
    AccountBalanceUpdate,
    AccountBalanceUpdateResult,
    AccountCreate,
    AccountRead,
    AccountUpdate,
)
from app.services._errors import translate_integrity_error

# NUMERIC(15,2): 整数部13桁・小数部2桁。
_MAX_BALANCE = Decimal("9999999999999.99")
_MIN_BALANCE = -_MAX_BALANCE
_CENT = Decimal("0.01")


class AccountService:
    """口座のユースケースを提供する。物理削除は提供せず無効化のみ行う。"""

    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self._session_factory = session_factory

    def list_accounts(self, *, include_inactive: bool = False) -> Sequence[AccountRead]:
        """口座を表示順で取得する。明細件数は1クエリでまとめて取得する。"""
        with session_scope(self._session_factory) as session:
            repository = AccountRepository(session)
            entities = repository.list_ordered(include_inactive=include_inactive)
            counts = repository.count_transactions_by_account()
            return tuple(self._to_read(entity, counts.get(entity.id, 0)) for entity in entities)

    def get_account(self, account_id: int) -> AccountRead:
        """口座を1件取得する。"""
        with session_scope(self._session_factory) as session:
            repository = AccountRepository(session)
            entity = self._get_required(repository, account_id)
            return self._to_read(entity, repository.count_transactions(entity.id))

    def get_transaction_counts(self) -> Mapping[int, int]:
        """口座IDごとの明細件数を返す(明細0件の口座は含まない)。"""
        with session_scope(self._session_factory) as session:
            return AccountRepository(session).count_transactions_by_account()

    def create_account(self, data: AccountCreate) -> AccountRead:
        """口座を新規登録する。口座種・名義は有効なものだけ許可する。"""
        name = self._normalize_name(data.name)
        display_order = self._validate_display_order(data.display_order)
        balance = self.validate_balance(data.initial_balance)
        try:
            with session_scope(self._session_factory) as session:
                self._require_master(session, data.account_type_id, data.owner_id)
                repository = AccountRepository(session)
                entity = repository.add(
                    Account(
                        name=name,
                        account_type_id=data.account_type_id,
                        owner_id=data.owner_id,
                        current_balance=balance,
                        display_order=display_order,
                        is_active=True,
                    )
                )
                repository.flush()
                session.refresh(entity)
                result = self._to_read(entity, 0)
        except IntegrityError as error:
            raise translate_integrity_error(error) from error
        get_logger("services.account").info("口座を作成しました: account_id=%s", result.id)
        return result

    def update_account(self, account_id: int, data: AccountUpdate) -> AccountRead:
        """口座を更新する。無効な口座でも編集できる。

        口座種・名義を変更しない場合は、現在の値が無効でも保存できる。
        """
        name = self._normalize_name(data.name)
        display_order = self._validate_display_order(data.display_order)
        try:
            with session_scope(self._session_factory) as session:
                repository = AccountRepository(session)
                entity = self._get_required(repository, account_id)
                self._require_master(
                    session,
                    data.account_type_id,
                    data.owner_id,
                    current_account_type_id=entity.account_type_id,
                    current_owner_id=entity.owner_id,
                )
                entity.name = name
                entity.account_type_id = data.account_type_id
                entity.owner_id = data.owner_id
                entity.display_order = display_order
                repository.flush()
                session.refresh(entity)
                result = self._to_read(entity, repository.count_transactions(entity.id))
        except IntegrityError as error:
            raise translate_integrity_error(error) from error
        get_logger("services.account").info("口座を更新しました: account_id=%s", result.id)
        return result

    def deactivate_account(self, account_id: int) -> AccountRead:
        """口座を無効化する。"""
        return self._set_active(account_id, active=False)

    def activate_account(self, account_id: int) -> AccountRead:
        """口座を再有効化する。"""
        return self._set_active(account_id, active=True)

    def _set_active(self, account_id: int, *, active: bool) -> AccountRead:
        with session_scope(self._session_factory) as session:
            repository = AccountRepository(session)
            entity = self._get_required(repository, account_id)
            if active:
                repository.activate(entity)
            else:
                repository.deactivate(entity)
            repository.flush()
            session.refresh(entity)
            result = self._to_read(entity, repository.count_transactions(entity.id))
        get_logger("services.account").info(
            "口座を%sしました: account_id=%s",
            "再有効化" if active else "無効化",
            result.id,
        )
        return result

    def update_balance(self, data: AccountBalanceUpdate) -> AccountBalanceUpdateResult:
        """残高を手動で更新する。無効な口座は ValidationError で拒否する。

        明細履歴からの自動補正や残高履歴の保存は行わない。更新前後の値を返し、
        口座IDと更新前後の残高をアプリログへ記録する(口座名は記録しない)。
        """
        new_balance = self.validate_balance(data.new_balance)
        with session_scope(self._session_factory) as session:
            repository = AccountRepository(session)
            entity = self._get_required(repository, data.account_id)
            if not entity.is_active:
                raise ValidationError("無効な口座の残高は更新できません。再有効化してください。")
            previous_balance = entity.current_balance
            repository.update_balance(entity, new_balance)
            repository.flush()
            session.refresh(entity)
            account = self._to_read(entity, repository.count_transactions(entity.id))
        get_logger("services.account").info(
            "残高を更新しました: account_id=%s previous_balance=%s new_balance=%s",
            account.id,
            previous_balance,
            account.current_balance,
        )
        return AccountBalanceUpdateResult(
            account_id=account.id,
            account_name=account.name,
            previous_balance=previous_balance,
            new_balance=account.current_balance,
            account=account,
        )

    @staticmethod
    def validate_balance(value: Decimal) -> Decimal:
        """残高を検証し、小数2桁のDecimalへ正規化して返す。

        float・bool・非有限値・小数3桁以上・NUMERIC(15,2)範囲外は ValidationError。
        """
        if not isinstance(value, Decimal):
            raise ValidationError("残高は数値(Decimal)で指定してください。")
        if not value.is_finite():
            raise ValidationError("残高に有効な数値を入力してください。")
        quantized = value.quantize(_CENT)
        if quantized != value:
            raise ValidationError("残高は小数第2位までで入力してください。")
        if not _MIN_BALANCE <= quantized <= _MAX_BALANCE:
            raise ValidationError("残高が扱える範囲を超えています。")
        return quantized

    @staticmethod
    def _require_master(
        session: Session,
        account_type_id: int,
        owner_id: int,
        *,
        current_account_type_id: int | None = None,
        current_owner_id: int | None = None,
    ) -> None:
        account_type = AccountTypeRepository(session).get_by_id(account_type_id)
        if account_type is None:
            raise EntityNotFoundError("指定された口座種が見つかりません。")
        if not account_type.is_active and account_type_id != current_account_type_id:
            raise ValidationError("無効な口座種は選択できません。")
        owner = OwnerRepository(session).get_by_id(owner_id)
        if owner is None:
            raise EntityNotFoundError("指定された名義が見つかりません。")
        if not owner.is_active and owner_id != current_owner_id:
            raise ValidationError("無効な名義は選択できません。")

    @staticmethod
    def _normalize_name(name: str) -> str:
        if not isinstance(name, str):
            raise ValidationError("口座名は文字列で入力してください。")
        normalized = name.strip()
        if not normalized:
            raise ValidationError("口座名を入力してください。")
        if len(normalized) > 200:
            raise ValidationError("口座名は200文字以内で入力してください。")
        return normalized

    @staticmethod
    def _validate_display_order(display_order: int) -> int:
        if isinstance(display_order, bool) or not isinstance(display_order, int):
            raise ValidationError("表示順は整数で入力してください。")
        return display_order

    @staticmethod
    def _get_required(repository: AccountRepository, account_id: int) -> Account:
        entity = repository.get_with_master_data(account_id)
        if entity is None:
            raise EntityNotFoundError("指定された口座が見つかりません。")
        return entity

    @staticmethod
    def _to_read(entity: Account, transaction_count: int) -> AccountRead:
        account_type: AccountType = entity.account_type
        owner: Owner = entity.owner
        return AccountRead(
            id=entity.id,
            name=entity.name,
            account_type_id=entity.account_type_id,
            account_type_name=account_type.name,
            owner_id=entity.owner_id,
            owner_name=owner.name,
            current_balance=entity.current_balance,
            display_order=entity.display_order,
            is_active=entity.is_active,
            transaction_count=transaction_count,
            created_at=entity.created_at,
            updated_at=entity.updated_at,
        )
