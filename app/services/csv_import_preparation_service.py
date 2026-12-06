"""CSV解析結果をDB保存前の明細候補へ変換するService。"""

from __future__ import annotations

from collections.abc import Set
from datetime import date
from decimal import Decimal

from app.schemas.csv_import import (
    CsvImportCandidate,
    CsvImportPreparationResult,
    CsvImportRowStatus,
    TransactionDuplicateKey,
)
from app.schemas.csv_preview import CsvPreviewResult, CsvPreviewRow


class CsvImportPreparationService:
    """プレビュー結果を検証し、取込可能な明細候補を生成する。"""

    def prepare(
        self,
        *,
        account_id: int,
        preview: CsvPreviewResult,
        existing_keys: Set[TransactionDuplicateKey] = frozenset(),
    ) -> CsvImportPreparationResult:
        if account_id <= 0:
            raise ValueError("account_idは1以上で指定してください。")
        seen: set[TransactionDuplicateKey] = set()
        candidates = tuple(
            self._candidate_from_row(
                row=row,
                account_id=account_id,
                existing_keys=existing_keys,
                seen=seen,
            )
            for row in preview.rows
        )
        return CsvImportPreparationResult(
            file_name=preview.file_name,
            candidates=candidates,
        )

    def _candidate_from_row(
        self,
        *,
        row: CsvPreviewRow,
        account_id: int,
        existing_keys: Set[TransactionDuplicateKey],
        seen: set[TransactionDuplicateKey],
    ) -> CsvImportCandidate:
        errors = list(row.errors)
        transaction_date = self._parse_date(row.transaction_date, errors)
        transaction_type = self._validate_transaction_type(row.transaction_type, row.amount, errors)
        amount = self._validate_amount(row.amount, errors)
        duplicate_key: TransactionDuplicateKey | None = None
        if not errors and transaction_date is not None and amount is not None:
            duplicate_key = TransactionDuplicateKey(
                account_id=account_id,
                transaction_date=transaction_date,
                amount=amount,
                memo=self._normalize_memo(row.memo),
            )
        status = CsvImportRowStatus.ERROR
        if duplicate_key is not None:
            if duplicate_key in existing_keys:
                status = CsvImportRowStatus.DUPLICATE_EXISTING
            elif duplicate_key in seen:
                status = CsvImportRowStatus.DUPLICATE_IN_FILE
            else:
                status = CsvImportRowStatus.READY
                seen.add(duplicate_key)
        return CsvImportCandidate(
            row_no=row.row_no,
            account_id=account_id,
            transaction_date=transaction_date,
            transaction_type=transaction_type,
            amount=amount,
            memo=self._normalize_memo(row.memo),
            status=status,
            errors=tuple(errors),
            duplicate_key=duplicate_key,
        )

    @staticmethod
    def _parse_date(value: str | None, errors: list[str]) -> date | None:
        if value is None:
            if not errors:
                errors.append("取引日を取得できません。")
            return None
        try:
            return date.fromisoformat(value)
        except ValueError:
            errors.append(f"取引日「{value}」はISO日付ではありません。")
            return None

    @staticmethod
    def _validate_amount(
        value: Decimal | None,
        errors: list[str],
    ) -> Decimal | None:
        if value is None:
            if not errors:
                errors.append("金額を取得できません。")
            return None
        if value == 0:
            errors.append("金額0は取り込めません。")
            return value
        return value

    @staticmethod
    def _validate_transaction_type(
        value: str | None,
        amount: Decimal | None,
        errors: list[str],
    ) -> str | None:
        if value not in {"INCOME", "EXPENSE"}:
            errors.append("取引区分はINCOMEまたはEXPENSEである必要があります。")
            return value
        if amount is not None:
            expected = "INCOME" if amount > 0 else "EXPENSE"
            if value != expected:
                errors.append("取引区分と金額の符号が一致しません。")
        return value

    @staticmethod
    def _normalize_memo(value: str) -> str:
        return " ".join(value.split())
