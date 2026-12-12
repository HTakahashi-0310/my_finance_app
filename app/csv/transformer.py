"""CSVプレビュー用の日付・金額・摘要変換。"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from app.csv.transform_rules import DEFAULT_SEPARATOR, UNKNOWN_VALUE_ERROR
from app.exceptions import CsvFormatError
from app.models.enums import CsvNegativeFormat
from app.schemas.csv_format import CsvFormatColumnRead, CsvFormatRead


def normalize_memo(value: str | None) -> str:
    """摘要を保存・重複判定共通の形へ正規化する。

    Noneは空文字、連続する空白(全角スペース・タブ・改行を含む)は半角スペース1つ、
    前後の空白は除去する。それ以外の文字変換はしない。
    """
    if value is None:
        return ""
    return " ".join(value.split())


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
    if negative and normalized.strip().startswith(("-", "+")):
        raise CsvFormatError(f"金額「{value}」の符号が重複しています。")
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
        try:
            return date.fromisoformat(normalized).isoformat()
        except ValueError as error:
            raise CsvFormatError(
                f"取引日「{value}」はISO形式(YYYY-MM-DD)ではありません。"
                "日付形式の変換ルールを設定してください。"
            ) from error
    date_format = rule.get("format")
    if not isinstance(date_format, str) or not date_format:
        raise CsvFormatError("日付形式の変換ルールが不正です。")
    try:
        return datetime.strptime(normalized, date_format).date().isoformat()
    except ValueError as error:
        raise CsvFormatError(
            f"取引日「{value}」を日付形式「{date_format}」で変換できません。"
        ) from error


def apply_sign_by_column(
    source: Mapping[str, str],
    column: CsvFormatColumnRead,
    csv_format: CsvFormatRead,
) -> tuple[Decimal, str]:
    """sign_by_columnルールで区分と符号付き金額を決定する。

    参照列の値(前後空白除去)をmappingと完全一致で照合し、金額は絶対額として扱う。
    INCOMEは正、EXPENSEは負にする。金額0はそのまま返し、呼び出し側で0禁止を判定する。
    """
    rule = column.transform_rule or {}
    ref_column = rule.get("column")
    mapping: Any = rule.get("mapping")
    if not isinstance(ref_column, str) or not isinstance(mapping, dict):
        raise CsvFormatError("区分列による符号決定のルールが不正です。")
    ref_name = ref_column.strip()
    if ref_name not in source:
        raise CsvFormatError(f"区分列「{ref_name}」がCSVに存在しません。")
    # unknown_valueはerrorのみ許可。省略時もerrorとして扱う。
    if rule.get("unknown_value", UNKNOWN_VALUE_ERROR) != UNKNOWN_VALUE_ERROR:
        raise CsvFormatError("区分列のunknown_valueが不正です。")
    ref_value = source[ref_name].strip()
    transaction_type = mapping.get(ref_value)
    if transaction_type not in {"INCOME", "EXPENSE"}:
        raise CsvFormatError(
            f"区分列「{ref_name}」の値「{ref_value}」に対応する取引区分がありません。"
        )
    amount = normalize_amount(source.get(column.csv_column_name, ""), csv_format)
    if transaction_type == "INCOME":
        if amount < 0:
            raise CsvFormatError("金額に負号がありますが、区分列は収入を示しています。")
        return amount, "INCOME"
    return -abs(amount), "EXPENSE"


def combine_memo(source: Mapping[str, str], column: CsvFormatColumnRead) -> str:
    """combine_columnsルールで摘要を結合する。空値は飛ばし、結合後に正規化する。"""
    rule = column.transform_rule
    if not rule or rule.get("type") != "combine_columns":
        return normalize_memo(transform_text(source.get(column.csv_column_name, ""), column))
    columns: Any = rule.get("columns")
    separator = rule.get("separator", DEFAULT_SEPARATOR)
    if not isinstance(columns, list) or not isinstance(separator, str):
        raise CsvFormatError("列結合のルールが不正です。")
    parts = [source.get(column.csv_column_name, "")]
    for name in columns:
        key = str(name).strip()
        if key not in source:
            raise CsvFormatError(f"結合する列「{key}」がCSVに存在しません。")
        parts.append(source[key])
    return normalize_memo(separator.join(part for part in parts if part.strip()))


def normalize_balance(value: str, csv_format: CsvFormatRead) -> Decimal | None:
    """残高列を金額共通設定でDecimalへ変換する。空欄はNone。"""
    if not value.strip():
        return None
    return normalize_amount(value, csv_format)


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
