"""CSV取込前検証と明細候補で使用するDTO。"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum

from app.schemas.bulk_edit import BulkRowDraft


class CsvImportRowStatus(StrEnum):
    """CSV取込候補行の状態。"""

    READY = "READY"
    ERROR = "ERROR"
    DUPLICATE_IN_FILE = "DUPLICATE_IN_FILE"
    DUPLICATE_EXISTING = "DUPLICATE_EXISTING"


@dataclass(frozen=True, slots=True)
class TransactionDuplicateKey:
    """重複判定に使用する最小キー。"""

    account_id: int
    transaction_date: date
    amount: Decimal
    memo: str


@dataclass(frozen=True, slots=True)
class CsvImportCandidate:
    """CSVから生成された未保存の明細候補。"""

    row_no: int
    account_id: int
    transaction_date: date | None
    transaction_type: str | None
    amount: Decimal | None
    memo: str
    status: CsvImportRowStatus
    errors: tuple[str, ...]
    duplicate_key: TransactionDuplicateKey | None

    @property
    def can_import(self) -> bool:
        return self.status is CsvImportRowStatus.READY


@dataclass(frozen=True, slots=True)
class CsvImportPreparationResult:
    """CSV取込前検証の集計結果。"""

    file_name: str
    candidates: tuple[CsvImportCandidate, ...]

    @property
    def ready_count(self) -> int:
        return sum(candidate.can_import for candidate in self.candidates)

    @property
    def error_count(self) -> int:
        return sum(candidate.status is CsvImportRowStatus.ERROR for candidate in self.candidates)

    @property
    def duplicate_count(self) -> int:
        return sum(
            candidate.status
            in {
                CsvImportRowStatus.DUPLICATE_IN_FILE,
                CsvImportRowStatus.DUPLICATE_EXISTING,
            }
            for candidate in self.candidates
        )


@dataclass(frozen=True, slots=True)
class ImportDraft:
    """CSV取込から一括編集画面へ渡す、DB保存前の下書き。

    行DTOのみを持ち、CSV本体全文は保持しない。
    """

    account_id: int
    csv_format_id: int
    source_file_name: str
    rows: tuple[BulkRowDraft, ...]
    created_at: datetime
