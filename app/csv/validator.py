"""CSVの取込前検証(DBに触れない純粋関数)。

検証の流れ(本取込):
1. validate_file_size: 読込前にバイト長だけで過大ファイルを拒否する。
2. validate_amount_mapping: 金額方式と列マッピングの組合せ(設計書 9.4)を検証する。
3. reader で行へ分割した後、extract_headers でヘッダー行を取り出す。
4. validate_import_headers: 重複・必須列・参照列の欠落を検証する。
5. validate_row_count: データ行数の上限を検証する。

上限値は app.config の CSV_IMPORT_MAX_BYTES / CSV_IMPORT_MAX_ROWS(本取込用、5MB・5000行)。
サンプル用プレビュー(CsvPreviewService、1MB・20行)は別の上限を持ち、
フォーマット設定の確認専用である。プレビューは validate_headers(行単位のエラーとして
参照列の欠落を扱う)だけを使い、参照列欠落をファイル全体のエラーにしない。
フォーマット保存時の同種検証(CsvFormatService)は保存対象のORMに対する検証であり、
ここでは保存済みの CsvFormatRead に対して取込直前に再確認する(保存後に列が
変更・削除された場合の安全網)。
"""

from __future__ import annotations

from collections.abc import Sequence

from app.config import CSV_IMPORT_MAX_BYTES, CSV_IMPORT_MAX_ROWS
from app.csv.mapper import (
    field_mappings,
    find_duplicate_headers,
    required_fields,
    resolve_columns,
)
from app.exceptions import CsvFormatError
from app.models.enums import CsvAmountMode, CsvFieldName
from app.schemas.csv_format import CsvFormatRead

_AMOUNT_FIELDS = frozenset(
    {CsvFieldName.AMOUNT, CsvFieldName.DEBIT_AMOUNT, CsvFieldName.CREDIT_AMOUNT}
)


def _format_megabytes(size: int) -> str:
    megabytes = size / (1024 * 1024)
    return f"{megabytes:g}MB"


def validate_file_size(content: bytes, max_bytes: int = CSV_IMPORT_MAX_BYTES) -> None:
    """ファイルが空、または上限(バイト)を超える場合は拒否する。ちょうど上限は許可。"""
    if not content:
        raise CsvFormatError("CSVファイルが空です。")
    if len(content) > max_bytes:
        raise CsvFormatError(
            f"CSVファイルが大きすぎます。{_format_megabytes(max_bytes)}以内にしてください。"
        )


def validate_row_count(
    rows: Sequence[Sequence[str]],
    header_row_no: int,
    max_rows: int = CSV_IMPORT_MAX_ROWS,
) -> int:
    """ヘッダー行より後の空行でないデータ行数を数え、上限超過なら拒否する。

    ちょうど上限は許可。データ行数を返す。
    """
    count = sum(1 for values in rows[header_row_no + 1 :] if any(value.strip() for value in values))
    if count > max_rows:
        raise CsvFormatError(
            f"CSVの行数が多すぎます。{max_rows}行以内にしてください(現在{count}行)。"
        )
    return count


def extract_headers(rows: Sequence[Sequence[str]], header_row_no: int) -> tuple[str, ...]:
    """ヘッダー行を取り出す。行が存在しない、または空の場合は CsvFormatError。"""
    if header_row_no >= len(rows):
        raise CsvFormatError("指定されたヘッダー行がCSV内に存在しません。")
    headers = tuple(value.strip() for value in rows[header_row_no])
    if not any(headers):
        raise CsvFormatError("ヘッダー行が空です。")
    return headers


def validate_amount_mapping(csv_format: CsvFormatRead) -> None:
    """金額方式と列マッピングの組合せ(設計書 9.4)を検証する。

    SIGNED_SINGLE は amount が必要で、debit_amount / credit_amount は使えない。
    DEBIT_CREDIT は debit_amount と credit_amount が必要で、amount は定義できない。
    """
    mapped = set(field_mappings(csv_format))
    mode = csv_format.amount_mode
    missing = required_fields(mode) - mapped
    if missing:
        names = ", ".join(sorted(field.value for field in missing))
        raise CsvFormatError(f"金額列方式に必要な項目がマッピングされていません: {names}")
    if mode is CsvAmountMode.DEBIT_CREDIT:
        allowed = {CsvFieldName.DEBIT_AMOUNT, CsvFieldName.CREDIT_AMOUNT}
        label = "支出・収入2列方式"
    else:
        allowed = {CsvFieldName.AMOUNT}
        label = "単一金額列方式"
    incompatible = (mapped & _AMOUNT_FIELDS) - allowed
    if incompatible:
        names = ", ".join(sorted(field.value for field in incompatible))
        raise CsvFormatError(f"{label}では次の項目をマッピングできません: {names}")


def validate_headers(headers: tuple[str, ...], csv_format: CsvFormatRead) -> None:
    """ヘッダーの存在、重複、金額方式のマッピング、必須CSV列を検証する。"""
    if not headers or not any(header.strip() for header in headers):
        raise CsvFormatError("ヘッダー行が空です。")
    duplicates = find_duplicate_headers(headers)
    if duplicates:
        raise CsvFormatError("CSVヘッダーに重複があります: " + ", ".join(duplicates))
    validate_amount_mapping(csv_format)
    missing = resolve_columns(headers, csv_format).missing_required
    if missing:
        raise CsvFormatError("必須CSV列が不足しています: " + ", ".join(missing))


def validate_import_headers(headers: tuple[str, ...], csv_format: CsvFormatRead) -> None:
    """本取込用のヘッダー検証。validate_headers に加え、参照列の欠落を拒否する。"""
    validate_headers(headers, csv_format)
    missing_refs = resolve_columns(headers, csv_format).missing_references
    if missing_refs:
        raise CsvFormatError(
            "変換ルールが参照するCSV列が見つかりません: " + ", ".join(missing_refs)
        )
