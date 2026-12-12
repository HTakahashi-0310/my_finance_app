"""CSVフォーマット管理で使用するDTO。"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from app.models.enums import (
    CsvAmountMode,
    CsvFieldName,
    CsvNegativeFormat,
    CsvQuotingMode,
)


@dataclass(frozen=True, slots=True)
class CsvFormatCreate:
    """CSVフォーマットを新規登録するための入力DTO。"""

    name: str
    encoding: str
    description: str | None = None
    header_row_no: int = 0
    delimiter: str = ","
    quote_char: str | None = '"'
    quoting_mode: CsvQuotingMode = CsvQuotingMode.MINIMAL
    escape_char: str | None = None
    skip_initial_space: bool = False
    amount_mode: CsvAmountMode = CsvAmountMode.SIGNED_SINGLE
    thousands_separator: str | None = ","
    decimal_separator: str = "."
    currency_symbols: tuple[str, ...] = ()
    negative_format: CsvNegativeFormat = CsvNegativeFormat.LEADING_MINUS


@dataclass(frozen=True, slots=True)
class CsvFormatUpdate:
    """CSVフォーマットを更新するための入力DTO。

    v3追加項目には互換用の既定値を持たせ、既存ServiceとViewからの生成を維持する。
    """

    name: str
    encoding: str
    description: str | None
    header_row_no: int
    delimiter: str
    quote_char: str | None = '"'
    quoting_mode: CsvQuotingMode = CsvQuotingMode.MINIMAL
    escape_char: str | None = None
    skip_initial_space: bool = False
    amount_mode: CsvAmountMode = CsvAmountMode.SIGNED_SINGLE
    thousands_separator: str | None = ","
    decimal_separator: str = "."
    currency_symbols: tuple[str, ...] = ()
    negative_format: CsvNegativeFormat = CsvNegativeFormat.LEADING_MINUS


@dataclass(frozen=True, slots=True)
class CsvFormatColumnCreate:
    """CSV列マッピングを新規登録するための入力DTO。"""

    csv_column_name: str
    field_name: CsvFieldName
    transform_rule: dict[str, Any] | None = None
    is_required: bool = False
    sort_order: int = 0


@dataclass(frozen=True, slots=True)
class CsvFormatColumnUpdate:
    """CSV列マッピングを更新するための入力DTO。"""

    csv_column_name: str
    field_name: CsvFieldName
    transform_rule: dict[str, Any] | None
    is_required: bool
    sort_order: int


@dataclass(frozen=True, slots=True)
class CsvFormatColumnRead:
    """CSV列マッピングを画面へ返すための読取DTO。"""

    id: int
    csv_format_id: int
    csv_column_name: str
    field_name: CsvFieldName
    transform_rule: dict[str, Any] | None
    is_required: bool
    sort_order: int
    warnings: tuple[str, ...] = ()  # 保存時の注意事項。保存は拒否されない。


@dataclass(frozen=True, slots=True)
class CsvFormatRead:
    """CSVフォーマットを画面へ返すための読取DTO。

    v3追加項目は既存Serviceが段階的に対応できるよう既定値を持つ。
    """

    id: int
    name: str
    description: str | None
    header_row_no: int
    delimiter: str
    encoding: str
    is_active: bool
    created_at: datetime
    updated_at: datetime
    columns: tuple[CsvFormatColumnRead, ...]
    quote_char: str | None = '"'
    quoting_mode: CsvQuotingMode = CsvQuotingMode.MINIMAL
    escape_char: str | None = None
    skip_initial_space: bool = False
    amount_mode: CsvAmountMode = CsvAmountMode.SIGNED_SINGLE
    thousands_separator: str | None = ","
    decimal_separator: str = "."
    currency_symbols: tuple[str, ...] = ()
    negative_format: CsvNegativeFormat = CsvNegativeFormat.LEADING_MINUS
