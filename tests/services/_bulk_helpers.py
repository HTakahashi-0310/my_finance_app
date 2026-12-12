"""一括編集テスト用の共通ヘルパー。"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace

from sqlalchemy.orm import Session, sessionmaker

from app.models.transaction import Transaction
from app.schemas.bulk_edit import (
    BulkRowDraft,
    BulkRowOriginal,
    BulkRowState,
    BulkSaveResult,
    BulkValidationResult,
)
from app.schemas.csv_import import ImportContext
from app.services.bulk_edit_service import BulkEditService
from app.services.transaction_service import TransactionService


def original_of(session_factory: sessionmaker[Session], transaction_id: int) -> BulkRowOriginal:
    """DBの現在値から元の値を作る(画面の読込時に相当)。"""
    with session_factory() as session:
        entity = session.get(Transaction, transaction_id)
        assert entity is not None
        return BulkRowOriginal.from_transaction_read(TransactionService._to_read(entity))


class AutoOriginalBulkService(BulkEditService):
    """original 未指定の CHANGED / DELETED 行へ、呼出し時点のDB値を元の値として補う。

    既存テストは「読込直後に編集して保存する」状況を表すため、この補完で足りる。
    実在しないIDの行はそのまま渡す。
    """

    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        super().__init__(session_factory)
        self._factory = session_factory

    def _fill(self, rows: Sequence[BulkRowDraft]) -> list[BulkRowDraft]:
        filled: list[BulkRowDraft] = []
        for row in rows:
            if row.state != BulkRowState.NEW and row.original is None and row.transaction_id:
                with self._factory() as session:
                    exists = session.get(Transaction, row.transaction_id) is not None
                if exists:
                    row = replace(row, original=original_of(self._factory, row.transaction_id))
            filled.append(row)
        return filled

    def validate(self, account_id: int, rows: Sequence[BulkRowDraft]) -> BulkValidationResult:
        return super().validate(account_id, self._fill(rows))

    def save(
        self,
        account_id: int,
        rows: Sequence[BulkRowDraft],
        import_context: ImportContext | None = None,
    ) -> BulkSaveResult:
        return super().save(account_id, self._fill(rows), import_context)
