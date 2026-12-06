"""CSVプレビュー用の日付・金額・摘要変換。"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from app.exceptions import CsvFormatError
from app.models.enums import CsvNegativeFormat
from app.schemas.csv_format import CsvFormatColumnRead, CsvFormatRead


def normalize_amount(value: str, csv_format: CsvFormatRead) -> Decimal:
    """フォーマット設定に従ってCSV金額文字列をDecimalへ変換する。"""
    normalized = value.strip()
    if not normalized:
        raise CsvFormatError("金額が空です。")
    for symbol in csv_format.currency_symbols:
        normalized = normalized.replace(symbol, "")
    normalized = normalized.strip()
    negative = False
    if csv_format.negative_format is CsvNegativeFormat.LEADING_MINUS:
        negative = normalized.startswith("-")
        if negative:
            normalized = normalized[1:]
    elif csv_format.negative_format is CsvNegativeFormat.TRAILING_MINUS:
        negative = normalized.endswith("-")
        if negative:
            normalized = normalized[:-1]
    elif csv_format.negative_format is CsvNegativeFormat.PARENTHESES:
        negative = normalized.startswith("(") and normalized.endswith(")")
        if negative:
            normalized = normalized[1:-1]
    if csv_format.thousands_separator:
        normalized = normalized.replace(csv_format.thousands_separator, "")
    if csv_format.decimal_separator != ".":
        normalized = normalized.replace(csv_format.decimal_separator, ".")
    normalized = normalized.strip()
    try:
        amount = Decimal(normalized)
    except InvalidOperation as error:
        raise CsvFormatError(f"金額「{value}」を数値へ変換できません。") from error
    return -abs(amount) if negative else amount


def normalize_date(value: str, column: CsvFormatColumnRead) -> str:
    """日付変換ルールがあればISO日付へ正規化する。"""
    normalized = value.strip()
    if not normalized:
        raise CsvFormatError("取引日が空です。")
    rule = column.transform_rule
    if not rule or rule.get("type") != "date_format":
        return normalized
    date_format = rule.get("format")
    if not isinstance(date_format, str) or not date_format:
        raise CsvFormatError("日付形式の変換ルールが不正です。")
    try:
        return datetime.strptime(normalized, date_format).date().isoformat()
    except ValueError as error:
        raise CsvFormatError(
            f"取引日「{value}」を日付形式「{date_format}」で変換できません。"
        ) from error


def transform_text(value: str, column: CsvFormatColumnRead) -> str:
    """プレビューで必要な安全な文字列変換だけを適用する。"""
    rule = column.transform_rule
    if not rule:
        return value.strip()
    transform_type = rule.get("type")
    if transform_type == "remove_chars":
        chars = rule.get("chars", "")
        if not isinstance(chars, str):
            raise CsvFormatError("文字除去ルールのcharsが不正です。")
        result = value
        for char in chars:
            result = result.replace(char, "")
        return result.strip()
    if transform_type == "value_map":
        mapping: Any = rule.get("mapping")
        if not isinstance(mapping, dict):
            raise CsvFormatError("値マッピングのmappingが不正です。")
        mapped = mapping.get(value.strip())
        if not isinstance(mapped, str):
            raise CsvFormatError(f"値「{value}」に対応するマッピングがありません。")
        return mapped
    return value.strip()
