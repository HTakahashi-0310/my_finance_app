"""CSVプレビュー用のヘッダー・列値検証。"""

from __future__ import annotations

from collections import Counter

from app.exceptions import CsvFormatError
from app.schemas.csv_format import CsvFormatRead


def validate_headers(headers: tuple[str, ...], csv_format: CsvFormatRead) -> None:
    """ヘッダーの存在、重複、必須CSV列を検証する。"""
    if not headers or not any(header.strip() for header in headers):
        raise CsvFormatError("ヘッダー行が空です。")
    duplicates = sorted(name for name, count in Counter(headers).items() if name and count > 1)
    if duplicates:
        raise CsvFormatError("CSVヘッダーに重複があります: " + ", ".join(duplicates))
    missing = sorted(
        column.csv_column_name
        for column in csv_format.columns
        if column.is_required and column.csv_column_name not in headers
    )
    if missing:
        raise CsvFormatError("必須CSV列が不足しています: " + ", ".join(missing))
