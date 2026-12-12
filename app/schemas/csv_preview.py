"""CSVサンプルプレビューで使用するDTO。"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal


@dataclass(frozen=True, slots=True)
class CsvPreviewRow:
    """CSVサンプル1行の解析結果。"""

    row_no: int
    source_values: tuple[str, ...]
    transaction_date: str | None
    amount: Decimal | None
    transaction_type: str | None
    memo: str
    errors: tuple[str, ...]
    balance: Decimal | None = None
    currency: str = ""

    @property
    def is_valid(self) -> bool:
        return not self.errors


@dataclass(frozen=True, slots=True)
class CsvPreviewResult:
    """CSVサンプル全体のプレビュー結果。"""

    file_name: str
    headers: tuple[str, ...]
    rows: tuple[CsvPreviewRow, ...]
    truncated: bool
