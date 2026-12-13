"""振替(2明細のペア)のApplication Service。"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from app.csv.transformer import normalize_memo
from app.database import session_scope
from app.exceptions import EntityNotFoundError, TransferConsistencyError, ValidationError
from app.logger import get_logger
from app.models.enums import TransactionStatus, TransactionType
from app.models.transaction import Transaction
from app.repositories.transaction_repository import TransactionRepository
from app.schemas.transaction import (
    TransactionCreate,
    TransactionRead,
    TransferCreate,
    TransferRead,
    TransferUpdate,
)
from app.services._audit import audited
from app.services._errors import translate_integrity_error
from app.services._money import normalize_money
from app.services._transaction_rules import require_account, require_no_duplicate
from app.services.transaction_service import TransactionService

_PAIR_BROKEN = "振替の明細の整合性が取れていません。データを確認してください。"


class TransferService:
    """振替ペアの作成・更新・削除を、常に2明細同時に行う。"""

    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self._session_factory = session_factory

    @audited("services.transfer", "振替作成", log_success=False)
    def create(self, data: TransferCreate) -> TransferRead:
        """振替を登録する(出金側は負、入金側は正の2明細を同一トランザクションで作成)。

        amount は正の絶対額。振替元と振替先は異なる有効な口座。どちらかの重複キーが
        既存明細と衝突した場合は2件とも作成しない。口座残高は更新しない。
        """
        amount, memo = self._validate(
            data.amount, data.from_account_id, data.to_account_id, data.memo
        )
        try:
            with session_scope(self._session_factory) as session:
                repository = TransactionRepository(session)
                outgoing, incoming = self._create_in_session(
                    session, repository, data, amount, memo
                )
                result = self._reload(session, repository, outgoing.id, incoming.id)
        except IntegrityError as error:
            raise translate_integrity_error(error) from error
        get_logger("services.transfer").info(
            "振替を登録しました: outgoing_id=%s incoming_id=%s from_account_id=%s to_account_id=%s",
            result.outgoing.id,
            result.incoming.id,
            result.outgoing.account_id,
            result.incoming.account_id,
        )
        return result

    @audited("services.transfer", "振替更新", id_param="transaction_id", log_success=False)
    def update(self, transaction_id: int, data: TransferUpdate) -> TransferRead:
        """振替ペアを更新する。transaction_id はペアのどちら側のIDでもよい。

        口座が現在値のままなら無効でも保存できる(変更する場合は有効な口座のみ)。
        重複判定ではペアの2明細を除外する。ペアに不整合があれば TransferConsistencyError。
        """
        amount, memo = self._validate(
            data.amount, data.from_account_id, data.to_account_id, data.memo
        )
        try:
            with session_scope(self._session_factory) as session:
                repository = TransactionRepository(session)
                outgoing, incoming = self._load_pair(repository, transaction_id)
                require_account(
                    session, data.from_account_id, current_account_id=outgoing.account_id
                )
                require_account(session, data.to_account_id, current_account_id=incoming.account_id)
                self._require_no_duplicates(
                    repository,
                    data.from_account_id,
                    data.to_account_id,
                    data.transaction_date,
                    amount,
                    memo,
                    (outgoing.id, incoming.id),
                )
                outgoing.account_id = data.from_account_id
                incoming.account_id = data.to_account_id
                outgoing.amount = -amount
                incoming.amount = amount
                for entity in (outgoing, incoming):
                    entity.transaction_date = data.transaction_date
                    entity.memo = memo
                    entity.status = data.status.value
                repository.flush()
                outgoing_id, incoming_id = outgoing.id, incoming.id
                session.expire_all()
                result = self._reload(session, repository, outgoing_id, incoming_id)
        except IntegrityError as error:
            raise translate_integrity_error(error) from error
        get_logger("services.transfer").info(
            "振替を更新しました: outgoing_id=%s incoming_id=%s from_account_id=%s to_account_id=%s",
            result.outgoing.id,
            result.incoming.id,
            result.outgoing.account_id,
            result.incoming.account_id,
        )
        return result

    @audited("services.transfer", "振替削除", id_param="transaction_id", log_success=False)
    def delete(self, transaction_id: int) -> None:
        """振替ペアを2件同時に削除する。口座残高は補正しない。"""
        try:
            with session_scope(self._session_factory) as session:
                repository = TransactionRepository(session)
                outgoing, incoming = self._load_pair(repository, transaction_id)
                outgoing_id, incoming_id = outgoing.id, incoming.id
                # 相互参照のFK(RESTRICT)を避けるため、先にリンクを外す。
                outgoing.linked_transaction_id = None
                incoming.linked_transaction_id = None
                repository.flush()
                repository.delete(outgoing)
                repository.delete(incoming)
                repository.flush()
        except IntegrityError as error:
            raise translate_integrity_error(error) from error
        get_logger("services.transfer").info(
            "振替を削除しました: outgoing_id=%s incoming_id=%s", outgoing_id, incoming_id
        )

    @audited("services.transfer", "振替へ区分変換", id_param="transaction_id", log_success=False)
    def convert_to_transfer(self, transaction_id: int, data: TransferCreate) -> TransferRead:
        """通常明細を振替へ変換する(元の明細を削除し、振替ペアを新規作成)。

        同一トランザクション内で行い、失敗時は元の明細も含め全てrollbackする。
        重複判定では削除する元の明細を除外する。口座残高は補正しない。
        """
        amount, memo = self._validate(
            data.amount, data.from_account_id, data.to_account_id, data.memo
        )
        try:
            with session_scope(self._session_factory) as session:
                repository = TransactionRepository(session)
                original = TransactionService._get_normal(repository, transaction_id)
                original_id = original.id
                repository.delete(original)
                repository.flush()
                outgoing, incoming = self._create_in_session(
                    session, repository, data, amount, memo, (original_id,)
                )
                result = self._reload(session, repository, outgoing.id, incoming.id)
        except IntegrityError as error:
            raise translate_integrity_error(error) from error
        get_logger("services.transfer").info(
            "通常明細を振替へ変換しました: original_id=%s outgoing_id=%s incoming_id=%s",
            original_id,
            result.outgoing.id,
            result.incoming.id,
        )
        return result

    @audited("services.transfer", "通常明細へ変換", id_param="transaction_id", log_success=False)
    def convert_to_normal(self, transaction_id: int, data: TransactionCreate) -> TransactionRead:
        """振替を通常明細へ変換する(ペア2件を削除し、通常明細を1件新規作成)。

        transaction_id はペアのどちら側でもよい。残す明細の口座・金額・区分等は data で
        指定する(TransactionService.create と同じ検証)。失敗時はペア2件とも残る。
        重複判定では削除するペアの2件を除外する。口座残高は補正しない。
        """
        amount, memo = TransactionService._validate_common(data.type, data.amount, data.memo)
        try:
            with session_scope(self._session_factory) as session:
                repository = TransactionRepository(session)
                outgoing, incoming = self._load_pair(repository, transaction_id)
                outgoing_id, incoming_id = outgoing.id, incoming.id
                outgoing.linked_transaction_id = None
                incoming.linked_transaction_id = None
                repository.flush()
                repository.delete(outgoing)
                repository.delete(incoming)
                repository.flush()
                entity = TransactionService._create_in_session(
                    session, repository, data, amount, memo, (outgoing_id, incoming_id)
                )
                result = TransactionService(self._session_factory)._reload(
                    session, repository, entity.id
                )
        except IntegrityError as error:
            raise translate_integrity_error(error) from error
        get_logger("services.transfer").info(
            "振替を通常明細へ変換しました: outgoing_id=%s incoming_id=%s new_id=%s",
            outgoing_id,
            incoming_id,
            result.id,
        )
        return result

    @classmethod
    def _create_in_session(
        cls,
        session: Session,
        repository: TransactionRepository,
        data: TransferCreate,
        amount: Decimal,
        memo: str,
        exclude_ids: tuple[int, ...] = (),
    ) -> tuple[Transaction, Transaction]:
        """検証済みの金額・memoで振替ペアを作成する(トランザクションは呼出し側)。"""
        require_account(session, data.from_account_id, current_account_id=None)
        require_account(session, data.to_account_id, current_account_id=None)
        cls._require_no_duplicates(
            repository,
            data.from_account_id,
            data.to_account_id,
            data.transaction_date,
            amount,
            memo,
            exclude_ids,
        )
        outgoing = cls._new_entity(
            data.from_account_id, data.transaction_date, -amount, memo, data.status
        )
        incoming = cls._new_entity(
            data.to_account_id, data.transaction_date, amount, memo, data.status
        )
        repository.add_all([outgoing, incoming])
        repository.flush()
        outgoing.linked_transaction_id = incoming.id
        incoming.linked_transaction_id = outgoing.id
        repository.flush()
        return outgoing, incoming

    @staticmethod
    def _validate(
        amount: Decimal, from_account_id: int, to_account_id: int, memo: str | None
    ) -> tuple[Decimal, str]:
        normalized = normalize_money(amount, "金額")
        if normalized <= 0:
            raise ValidationError("振替の金額は0より大きい値で指定してください。")
        if from_account_id == to_account_id:
            raise ValidationError("振替元と振替先に同じ口座は指定できません。")
        return normalized, normalize_memo(memo)

    @staticmethod
    def _new_entity(
        account_id: int,
        transaction_date: date,
        amount: Decimal,
        memo: str,
        status: TransactionStatus,
    ) -> Transaction:
        return Transaction(
            account_id=account_id,
            transaction_date=transaction_date,
            type=TransactionType.TRANSFER.value,
            amount=amount,
            category_id=None,
            memo=memo,
            status=status.value,
        )

    @staticmethod
    def _require_no_duplicates(
        repository: TransactionRepository,
        from_account_id: int,
        to_account_id: int,
        transaction_date: date,
        amount: Decimal,
        memo: str,
        exclude_ids: tuple[int, ...],
    ) -> None:
        require_no_duplicate(
            repository, from_account_id, transaction_date, -amount, memo, exclude_ids
        )
        require_no_duplicate(repository, to_account_id, transaction_date, amount, memo, exclude_ids)

    @staticmethod
    def _load_pair(
        repository: TransactionRepository, transaction_id: int
    ) -> tuple[Transaction, Transaction]:
        """ペアを取得して整合性を検証し、(出金側, 入金側) を返す。"""
        entity = repository.get_by_id(transaction_id)
        if entity is None:
            raise EntityNotFoundError("明細が見つかりません。")
        if entity.type != TransactionType.TRANSFER.value and entity.linked_transaction_id is None:
            raise TransferConsistencyError("この明細は振替ではありません。")
        if entity.linked_transaction_id is None:
            raise TransferConsistencyError(_PAIR_BROKEN)
        partner = repository.get_by_id(entity.linked_transaction_id)
        if partner is None or partner.linked_transaction_id != entity.id:
            raise TransferConsistencyError(_PAIR_BROKEN)
        for side in (entity, partner):
            if side.type != TransactionType.TRANSFER.value or side.category_id is not None:
                raise TransferConsistencyError(_PAIR_BROKEN)
        if (
            entity.amount == 0
            or entity.amount != -partner.amount
            or entity.account_id == partner.account_id
            or entity.transaction_date != partner.transaction_date
            or entity.status != partner.status
            or entity.memo != partner.memo
        ):
            raise TransferConsistencyError(_PAIR_BROKEN)
        if entity.amount < 0:
            return entity, partner
        return partner, entity

    @staticmethod
    def _reload(
        session: Session,
        repository: TransactionRepository,
        outgoing_id: int,
        incoming_id: int,
    ) -> TransferRead:
        reads = []
        for entity_id in (outgoing_id, incoming_id):
            entity = repository.get_with_relations(entity_id)
            if entity is None:  # pragma: no cover - flush直後のため通常到達しない
                raise EntityNotFoundError("明細が見つかりません。")
            session.refresh(entity)
            reads.append(TransactionService._to_read(entity))
        return TransferRead(outgoing=reads[0], incoming=reads[1])
