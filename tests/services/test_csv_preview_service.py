"""CsvPreviewServiceのテスト。"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal

import pytest

from app.exceptions import CsvFormatError
from app.models.enums import (
    CsvAmountMode,
    CsvFieldName,
    CsvNegativeFormat,
    CsvQuotingMode,
)
from app.schemas.csv_format import CsvFormatColumnRead, CsvFormatRead
from app.services.csv_preview_service import CsvPreviewService


def column(
    column_id: int,
    csv_name: str,
    field: CsvFieldName,
    *,
    rule: dict[str, object] | None = None,
) -> CsvFormatColumnRead:
    return CsvFormatColumnRead(
        id=column_id,
        csv_format_id=1,
        csv_column_name=csv_name,
        field_name=field,
        transform_rule=rule,
        is_required=True,
        sort_order=column_id,
    )


def csv_format(
    *,
    amount_mode: CsvAmountMode = CsvAmountMode.SIGNED_SINGLE,
    columns: tuple[CsvFormatColumnRead, ...],
    delimiter: str = ",",
    thousands_separator: str | None = ",",
    decimal_separator: str = ".",
    negative_format: CsvNegativeFormat = CsvNegativeFormat.LEADING_MINUS,
) -> CsvFormatRead:
    now = datetime.now()
    return CsvFormatRead(
        id=1,
        name="テスト形式",
        description=None,
        header_row_no=0,
        delimiter=delimiter,
        encoding="UTF-8",
        is_active=True,
        created_at=now,
        updated_at=now,
        columns=columns,
        quote_char='"',
        quoting_mode=CsvQuotingMode.MINIMAL,
        amount_mode=amount_mode,
        thousands_separator=thousands_separator,
        decimal_separator=decimal_separator,
        currency_symbols=("¥",),
        negative_format=negative_format,
    )


def test_signed_single_preview_normalizes_values() -> None:
    target = csv_format(
        columns=(
            column(
                1,
                "日付",
                CsvFieldName.TRANSACTION_DATE,
                rule={"type": "date_format", "format": "%Y/%m/%d"},
            ),
            column(2, "金額", CsvFieldName.AMOUNT),
            column(3, "摘要", CsvFieldName.MEMO),
        )
    )
    content = '日付,金額,摘要\n2026/12/01,"-¥1,234.50",昼食\n'.encode()
    result = CsvPreviewService().preview(file_name="sample.csv", content=content, csv_format=target)
    row = result.rows[0]
    assert result.headers == ("日付", "金額", "摘要")
    assert row.transaction_date == "2026-12-01"
    assert row.amount == Decimal("-1234.50")
    assert row.transaction_type == "EXPENSE"
    assert row.memo == "昼食"
    assert row.errors == ()


def test_debit_credit_preview_normalizes_each_side() -> None:
    target = csv_format(
        amount_mode=CsvAmountMode.DEBIT_CREDIT,
        columns=(
            column(1, "日付", CsvFieldName.TRANSACTION_DATE),
            column(2, "支出", CsvFieldName.DEBIT_AMOUNT),
            column(3, "収入", CsvFieldName.CREDIT_AMOUNT),
        ),
    )
    content = "日付,支出,収入\n2026-12-01,1000,\n2026-12-02,,2500\n".encode()
    rows = (
        CsvPreviewService().preview(file_name="sample.csv", content=content, csv_format=target).rows
    )
    assert rows[0].amount == Decimal("-1000")
    assert rows[0].transaction_type == "EXPENSE"
    assert rows[1].amount == Decimal("2500")
    assert rows[1].transaction_type == "INCOME"


@pytest.mark.parametrize(
    ("row", "message"),
    [
        ("2026-12-01,100,200", "両方に値"),
        ("2026-12-01,,", "両方が空"),
        ("2026-12-01,0,", "金額0"),
    ],
)
def test_debit_credit_row_errors(row: str, message: str) -> None:
    target = csv_format(
        amount_mode=CsvAmountMode.DEBIT_CREDIT,
        columns=(
            column(1, "日付", CsvFieldName.TRANSACTION_DATE),
            column(2, "支出", CsvFieldName.DEBIT_AMOUNT),
            column(3, "収入", CsvFieldName.CREDIT_AMOUNT),
        ),
    )
    content = f"日付,支出,収入\n{row}\n".encode()
    preview = CsvPreviewService().preview(
        file_name="sample.csv", content=content, csv_format=target
    )
    assert any(message in error for error in preview.rows[0].errors)


def test_missing_required_header_is_rejected() -> None:
    target = csv_format(
        columns=(
            column(1, "日付", CsvFieldName.TRANSACTION_DATE),
            column(2, "金額", CsvFieldName.AMOUNT),
        )
    )
    with pytest.raises(CsvFormatError, match="金額"):
        CsvPreviewService().preview(
            file_name="sample.csv",
            content="日付,摘要\n2026-12-01,昼食\n".encode(),
            csv_format=target,
        )


def test_preview_and_preparation_share_memo_and_duplicate_key() -> None:
    from app.services.csv_import_preparation_service import CsvImportPreparationService

    target = csv_format(
        columns=(
            column(1, "日付", CsvFieldName.TRANSACTION_DATE),
            column(2, "金額", CsvFieldName.AMOUNT),
            column(3, "摘要", CsvFieldName.MEMO),
        )
    )
    content = '日付,金額,摘要\n2026-12-01,-500,"  昼食\u3000\u3000 弁当\t"\n'.encode()
    preview = CsvPreviewService().preview(file_name="s.csv", content=content, csv_format=target)
    assert preview.rows[0].memo == "昼食 弁当"
    result = CsvImportPreparationService().prepare(account_id=1, preview=preview)
    candidate = result.candidates[0]
    assert candidate.memo == preview.rows[0].memo
    assert candidate.duplicate_key is not None
    assert candidate.duplicate_key.memo == candidate.memo


def test_preview_shows_transfer_as_candidate_not_error() -> None:
    target = csv_format(
        columns=(
            column(1, "日付", CsvFieldName.TRANSACTION_DATE),
            column(2, "金額", CsvFieldName.AMOUNT),
            column(
                3,
                "区分",
                CsvFieldName.TRANSACTION_TYPE,
                rule={"type": "value_map", "mapping": {"振替": "TRANSFER", "収入": "INCOME"}},
            ),
        )
    )
    content = (
        "日付,金額,区分\n2026-12-01,-500,振替\n2026-12-02,300,振替\n2026-12-03,-1,収入\n".encode()
    )
    rows = CsvPreviewService().preview(file_name="s.csv", content=content, csv_format=target).rows
    assert [row.transaction_type for row in rows[:2]] == ["TRANSFER", "TRANSFER"]
    assert rows[0].errors == () and rows[1].errors == ()
    assert any("一致しません" in error for error in rows[2].errors)
