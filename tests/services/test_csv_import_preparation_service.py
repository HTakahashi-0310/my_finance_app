"""CsvImportPreparationServiceのテスト。"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from app.schemas.csv_import import CsvImportRowStatus, TransactionDuplicateKey
from app.schemas.csv_preview import CsvPreviewResult, CsvPreviewRow
from app.services.csv_import_preparation_service import CsvImportPreparationService


def row(
    row_no: int,
    *,
    transaction_date: str | None = "2026-12-01",
    amount: Decimal | None = Decimal("1000"),
    transaction_type: str | None = "INCOME",
    memo: str = "給与",
    errors: tuple[str, ...] = (),
) -> CsvPreviewRow:
    return CsvPreviewRow(
        row_no=row_no,
        source_values=(),
        transaction_date=transaction_date,
        amount=amount,
        transaction_type=transaction_type,
        memo=memo,
        errors=errors,
    )


def preview(*rows: CsvPreviewRow) -> CsvPreviewResult:
    return CsvPreviewResult(
        file_name="sample.csv",
        headers=(),
        rows=rows,
        truncated=False,
    )


def test_prepare_creates_ready_candidate() -> None:
    result = CsvImportPreparationService().prepare(
        account_id=10,
        preview=preview(row(2)),
    )
    candidate = result.candidates[0]
    assert candidate.status is CsvImportRowStatus.READY
    assert candidate.can_import is True
    assert candidate.transaction_date == date(2026, 12, 1)
    assert candidate.amount == Decimal("1000")
    assert result.ready_count == 1


def test_preview_error_becomes_error_candidate() -> None:
    result = CsvImportPreparationService().prepare(
        account_id=10,
        preview=preview(
            row(
                2,
                transaction_date=None,
                amount=None,
                transaction_type=None,
                errors=("日付変換エラー",),
            )
        ),
    )
    candidate = result.candidates[0]
    assert candidate.status is CsvImportRowStatus.ERROR
    assert candidate.can_import is False
    assert "日付変換エラー" in candidate.errors
    assert result.error_count == 1


def test_duplicate_in_file_is_detected() -> None:
    result = CsvImportPreparationService().prepare(
        account_id=10,
        preview=preview(row(2), row(3)),
    )
    assert result.candidates[0].status is CsvImportRowStatus.READY
    assert result.candidates[1].status is CsvImportRowStatus.DUPLICATE_IN_FILE
    assert result.duplicate_count == 1


def test_existing_duplicate_is_detected() -> None:
    existing = {
        TransactionDuplicateKey(
            account_id=10,
            transaction_date=date(2026, 12, 1),
            amount=Decimal("1000"),
            memo="給与",
        )
    }
    result = CsvImportPreparationService().prepare(
        account_id=10,
        preview=preview(row(2)),
        existing_keys=existing,
    )
    assert result.candidates[0].status is CsvImportRowStatus.DUPLICATE_EXISTING
    assert result.ready_count == 0


def test_memo_is_normalized_for_duplicate_key() -> None:
    result = CsvImportPreparationService().prepare(
        account_id=10,
        preview=preview(row(2, memo="  給与   振込  ")),
    )
    candidate = result.candidates[0]
    assert candidate.memo == "給与 振込"
    assert candidate.duplicate_key is not None
    assert candidate.duplicate_key.memo == "給与 振込"


def test_type_and_amount_sign_mismatch_is_error() -> None:
    result = CsvImportPreparationService().prepare(
        account_id=10,
        preview=preview(row(2, amount=Decimal("-1000"), transaction_type="INCOME")),
    )
    candidate = result.candidates[0]
    assert candidate.status is CsvImportRowStatus.ERROR
    assert any("符号" in error for error in candidate.errors)
