"""tests/csv 共通のDTO組立て補助。"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from app.models.enums import CsvAmountMode, CsvFieldName, CsvNegativeFormat, CsvQuotingMode
from app.schemas.csv_format import CsvFormatColumnRead, CsvFormatRead


def col(
    name: str,
    field: CsvFieldName,
    *,
    required: bool = True,
    rule: dict[str, Any] | None = None,
    column_id: int = 1,
) -> CsvFormatColumnRead:
    return CsvFormatColumnRead(
        id=column_id,
        csv_format_id=1,
        csv_column_name=name,
        field_name=field,
        transform_rule=rule,
        is_required=required,
        sort_order=column_id,
    )


def fmt(
    columns: tuple[CsvFormatColumnRead, ...] = (),
    *,
    amount_mode: CsvAmountMode = CsvAmountMode.SIGNED_SINGLE,
    delimiter: str = ",",
    encoding: str = "UTF-8",
    quote_char: str | None = '"',
    quoting_mode: CsvQuotingMode = CsvQuotingMode.MINIMAL,
    escape_char: str | None = None,
    skip_initial_space: bool = False,
    header_row_no: int = 0,
    thousands_separator: str | None = ",",
    decimal_separator: str = ".",
    currency_symbols: tuple[str, ...] = ("\u00a5",),
    negative_format: CsvNegativeFormat = CsvNegativeFormat.LEADING_MINUS,
) -> CsvFormatRead:
    now = datetime.now()
    return CsvFormatRead(
        id=1,
        name="t",
        description=None,
        header_row_no=header_row_no,
        delimiter=delimiter,
        encoding=encoding,
        is_active=True,
        created_at=now,
        updated_at=now,
        columns=columns,
        quote_char=quote_char,
        quoting_mode=quoting_mode,
        escape_char=escape_char,
        skip_initial_space=skip_initial_space,
        amount_mode=amount_mode,
        thousands_separator=thousands_separator,
        decimal_separator=decimal_separator,
        currency_symbols=currency_symbols,
        negative_format=negative_format,
    )


def single_format(**kwargs: Any) -> CsvFormatRead:
    return fmt(
        (
            col("date", CsvFieldName.TRANSACTION_DATE, column_id=1),
            col("amt", CsvFieldName.AMOUNT, column_id=2),
        ),
        **kwargs,
    )


def debit_credit_format(**kwargs: Any) -> CsvFormatRead:
    return fmt(
        (
            col("date", CsvFieldName.TRANSACTION_DATE, column_id=1),
            col("out", CsvFieldName.DEBIT_AMOUNT, column_id=2),
            col("in", CsvFieldName.CREDIT_AMOUNT, column_id=3),
        ),
        amount_mode=CsvAmountMode.DEBIT_CREDIT,
        **kwargs,
    )
