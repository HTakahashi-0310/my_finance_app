"""CSVフォーマット設定を使ったサンプルプレビューService。"""

from __future__ import annotations

from collections.abc import Mapping

from app.csv.mapper import build_row_source, field_mappings
from app.csv.reader import read_csv_rows
from app.csv.row_parser import parse_row
from app.csv.validator import validate_headers
from app.exceptions import CsvFormatError
from app.models.enums import CsvFieldName
from app.schemas.csv_format import CsvFormatColumnRead, CsvFormatRead
from app.schemas.csv_preview import CsvPreviewResult, CsvPreviewRow

_MAX_FILE_SIZE = 1_000_000
_DEFAULT_ROW_LIMIT = 20


class CsvPreviewService:
    """サンプルCSVをDB保存せずプレビューへ変換する。"""

    def preview(
        self,
        *,
        file_name: str,
        content: bytes,
        csv_format: CsvFormatRead,
        row_limit: int = _DEFAULT_ROW_LIMIT,
    ) -> CsvPreviewResult:
        if not content:
            raise CsvFormatError("CSVファイルが空です。")
        if len(content) > _MAX_FILE_SIZE:
            raise CsvFormatError("サンプルCSVは1MB以内にしてください。")
        if row_limit <= 0:
            raise CsvFormatError("プレビュー行数は1以上で指定してください。")
        rows = read_csv_rows(content, csv_format)
        if csv_format.header_row_no >= len(rows):
            raise CsvFormatError("指定されたヘッダー行がCSV内に存在しません。")
        headers = tuple(value.strip() for value in rows[csv_format.header_row_no])
        validate_headers(headers, csv_format)
        mappings = field_mappings(csv_format)
        source_rows = rows[csv_format.header_row_no + 1 :]
        preview_rows = tuple(
            self._preview_row(
                row_no=csv_format.header_row_no + index + 2,
                values=values,
                headers=headers,
                mappings=mappings,
                csv_format=csv_format,
            )
            for index, values in enumerate(source_rows[:row_limit])
            if any(value.strip() for value in values)
        )
        return CsvPreviewResult(
            file_name=file_name,
            headers=headers,
            rows=preview_rows,
            truncated=len(source_rows) > row_limit,
        )

    def _preview_row(
        self,
        *,
        row_no: int,
        values: list[str],
        headers: tuple[str, ...],
        mappings: Mapping[CsvFieldName, CsvFormatColumnRead],
        csv_format: CsvFormatRead,
    ) -> CsvPreviewRow:
        parsed = parse_row(build_row_source(headers, values), mappings, csv_format)
        return CsvPreviewRow(
            row_no=row_no,
            source_values=tuple(values),
            transaction_date=parsed.transaction_date,
            amount=parsed.amount,
            transaction_type=parsed.transaction_type,
            memo=parsed.memo,
            errors=parsed.errors,
            balance=parsed.balance,
            currency=parsed.currency,
        )
