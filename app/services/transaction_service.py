"""取引明細のApplication Service。"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from app.csv.transformer import normalize_memo
from app.database import session_scope
from app.exceptions import (
    EntityNotFoundError,
    TransferConsistencyError,
    ValidationError,
)
from app.logger import get_logger
from app.models.enums import TransactionStatus, TransactionType
from app.models.master import Category
from app.models.transaction import Transaction
from app.repositories.transaction_repository import TransactionRepository
from app.schemas.transaction import (
    MAX_PAGE_SIZE,
    TransactionCreate,
    TransactionPage,
    TransactionRead,
    TransactionSearchCriteria,
    TransactionUpdate,
)
from app.services._audit import audited
from app.services._errors import translate_integrity_error
from app.services._money import normalize_money
from app.services._transaction_rules import require_account, require_no_duplicate


class TransactionService:
    """明細のユースケースを提供する。"""

    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self._session_factory = session_factory

    def search(self, criteria: TransactionSearchCriteria) -> TransactionPage:
        """条件に一致する明細をページング付きで取得する。

        page は1始まり。最終ページを超える page は空のページを返す(総件数は返す)。
        page < 1、page_size が1〜200の範囲外、開始日 > 終了日は ValidationError。
        無効な口座・カテゴリの明細も含める。
        """
        if criteria.page < 1:
            raise ValidationError("ページ番号は1以上を指定してください。")
        if not 1 <= criteria.page_size <= MAX_PAGE_SIZE:
            raise ValidationError(f"表示件数は1〜{MAX_PAGE_SIZE}の範囲で指定してください。")
        if (
            criteria.start_date is not None
            and criteria.end_date is not None
            and criteria.start_date > criteria.end_date
        ):
            raise ValidationError("開始日は終了日以前の日付を指定してください。")

        keyword = criteria.keyword.strip() if criteria.keyword else None
        with session_scope(self._session_factory) as session:
            entities, total = TransactionRepository(session).search(
                account_id=criteria.account_id,
                start_date=criteria.start_date,
                end_date=criteria.end_date,
                transaction_type=criteria.type.value if criteria.type else None,
                category_id=criteria.category_id,
                keyword=keyword or None,
                offset=(criteria.page - 1) * criteria.page_size,
                limit=criteria.page_size,
            )
            items = tuple(self._to_read(entity) for entity in entities)

        total_pages = -(-total // criteria.page_size)
        return TransactionPage(
            items=items,
            total_count=total,
            page=criteria.page,
            page_size=criteria.page_size,
            total_pages=total_pages,
        )

    @audited("services.transaction", "明細登録", log_success=False)
    def create(self, data: TransactionCreate) -> TransactionRead:
        """通常明細(INCOME / EXPENSE)を1件登録する。

        金額は符号付きで受け取り、INCOME は正、EXPENSE は負でなければ ValidationError
        (自動補正しない)。口座は有効なもののみ、カテゴリは区分が一致する有効なもの
        (または未分類)のみ。memo は正規化して保存する。口座残高は更新しない。
        """
        amount, memo = self._validate_common(data.type, data.amount, data.memo)
        try:
            with session_scope(self._session_factory) as session:
                repository = TransactionRepository(session)
                entity = self._create_in_session(session, repository, data, amount, memo)
                result = self._reload(session, repository, entity.id)
        except IntegrityError as error:
            raise translate_integrity_error(error) from error
        get_logger("services.transaction").info(
            "明細を登録しました: transaction_id=%s account_id=%s", result.id, result.account_id
        )
        return result

    @audited("services.transaction", "明細更新", id_param="transaction_id", log_success=False)
    def update(self, transaction_id: int, data: TransactionUpdate) -> TransactionRead:
        """通常明細を更新する。振替明細の単独更新・TRANSFERへの変更は拒否する。

        口座・カテゴリが現在値のままなら無効でも保存できる。重複判定は自分自身を除く。
        """
        amount, memo = self._validate_common(data.type, data.amount, data.memo)
        try:
            with session_scope(self._session_factory) as session:
                repository = TransactionRepository(session)
                entity = self._get_normal(repository, transaction_id)
                self._require_account(
                    session, data.account_id, current_account_id=entity.account_id
                )
                self._require_category(session, data.category_id, data.type, entity.category_id)
                self._require_no_duplicate(
                    repository,
                    data.account_id,
                    data.transaction_date,
                    amount,
                    memo,
                    entity.id,
                )
                entity.account_id = data.account_id
                entity.transaction_date = data.transaction_date
                entity.type = data.type.value
                entity.amount = amount
                entity.category_id = data.category_id
                entity.memo = memo
                entity.status = data.status.value
                repository.flush()
                session.expire(entity)
                result = self._reload(session, repository, entity.id)
        except IntegrityError as error:
            raise translate_integrity_error(error) from error
        get_logger("services.transaction").info(
            "明細を更新しました: transaction_id=%s account_id=%s", result.id, result.account_id
        )
        return result

    @audited("services.transaction", "明細削除", id_param="transaction_id", log_success=False)
    def delete(self, transaction_id: int) -> None:
        """通常明細を削除する。振替明細は拒否する。口座残高は補正しない。"""
        try:
            with session_scope(self._session_factory) as session:
                repository = TransactionRepository(session)
                entity = self._get_normal(repository, transaction_id)
                account_id = entity.account_id
                repository.delete(entity)
                repository.flush()
        except IntegrityError as error:
            raise translate_integrity_error(error) from error
        get_logger("services.transaction").info(
            "明細を削除しました: transaction_id=%s account_id=%s", transaction_id, account_id
        )

    @classmethod
    def _create_in_session(
        cls,
        session: Session,
        repository: TransactionRepository,
        data: TransactionCreate,
        amount: Decimal,
        memo: str,
        exclude_ids: tuple[int, ...] = (),
    ) -> Transaction:
        """検証済みの金額・memoで通常明細を作成してflushする(トランザクションは呼出し側)。"""
        require_account(session, data.account_id, current_account_id=None)
        cls._require_category(session, data.category_id, data.type, None)
        require_no_duplicate(
            repository, data.account_id, data.transaction_date, amount, memo, exclude_ids
        )
        entity = Transaction(
            account_id=data.account_id,
            transaction_date=data.transaction_date,
            type=data.type.value,
            amount=amount,
            category_id=data.category_id,
            memo=memo,
            status=data.status.value,
        )
        repository.add(entity)
        repository.flush()
        return entity

    @staticmethod
    def _validate_common(
        type_: TransactionType, amount: Decimal, memo: str | None
    ) -> tuple[Decimal, str]:
        if type_ == TransactionType.TRANSFER:
            raise ValidationError("振替は振替の登録・編集操作から行ってください。")
        if type_ not in (TransactionType.INCOME, TransactionType.EXPENSE):
            raise ValidationError("取引区分が不正です。")
        normalized = normalize_money(amount, "金額")
        if normalized == 0:
            raise ValidationError("金額に0は指定できません。")
        if type_ == TransactionType.INCOME and normalized < 0:
            raise ValidationError("収入の金額は正の値で指定してください。")
        if type_ == TransactionType.EXPENSE and normalized > 0:
            raise ValidationError("支出の金額は負の値で指定してください。")
        return normalized, normalize_memo(memo)

    @staticmethod
    def _get_normal(repository: TransactionRepository, transaction_id: int) -> Transaction:
        entity = repository.get_by_id(transaction_id)
        if entity is None:
            raise EntityNotFoundError("明細が見つかりません。")
        if entity.type == TransactionType.TRANSFER.value or entity.linked_transaction_id:
            raise TransferConsistencyError(
                "振替の明細は片側だけ操作できません。振替の編集・削除から操作してください。"
            )
        return entity

    @staticmethod
    def _require_account(
        session: Session, account_id: int, *, current_account_id: int | None
    ) -> None:
        require_account(session, account_id, current_account_id=current_account_id)

    @staticmethod
    def _require_category(
        session: Session,
        category_id: int | None,
        type_: TransactionType,
        current_category_id: int | None,
    ) -> None:
        if category_id is None:
            return
        category = session.get(Category, category_id)
        if category is None:
            raise EntityNotFoundError("カテゴリが見つかりません。")
        if category.type != type_.value:
            raise ValidationError("取引区分とカテゴリの区分が一致しません。")
        if not category.is_active and category_id != current_category_id:
            raise ValidationError("無効なカテゴリは選択できません。")

    @staticmethod
    def _require_no_duplicate(
        repository: TransactionRepository,
        account_id: int,
        transaction_date: date,
        amount: Decimal,
        memo: str,
        exclude_id: int | None,
    ) -> None:
        require_no_duplicate(
            repository,
            account_id,
            transaction_date,
            amount,
            memo,
            () if exclude_id is None else (exclude_id,),
        )

    def _reload(
        self, session: Session, repository: TransactionRepository, transaction_id: int
    ) -> TransactionRead:
        entity = repository.get_with_relations(transaction_id)
        if entity is None:  # pragma: no cover - flush直後のため通常到達しない
            raise EntityNotFoundError("明細が見つかりません。")
        session.refresh(entity)
        category = entity.category
        if category is not None:
            _ = category.parent
        return self._to_read(entity)

    @staticmethod
    def _to_read(entity: Transaction) -> TransactionRead:
        category = entity.category
        parent = category.parent if category is not None else None
        linked = entity.linked_transaction
        return TransactionRead(
            id=entity.id,
            account_id=entity.account_id,
            account_name=entity.account.name,
            transaction_date=entity.transaction_date,
            type=TransactionType(entity.type),
            amount=entity.amount,
            category_id=entity.category_id,
            category_name=category.name if category is not None else None,
            parent_category_name=parent.name if parent is not None else None,
            memo=entity.memo,
            status=TransactionStatus(entity.status),
            linked_transaction_id=entity.linked_transaction_id,
            linked_account_id=linked.account_id if linked is not None else None,
            linked_account_name=linked.account.name if linked is not None else None,
            created_at=entity.created_at,
            updated_at=entity.updated_at,
        )
