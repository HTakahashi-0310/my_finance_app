"""CSV1行の解析(DBに触れない純粋関数)。

サンプルプレビュー(CsvPreviewService)と本取込(CsvImportService)で共通に使う。
reader が分割した1行を「ヘッダー名 -> 値」にした辞書から、日付・区分・符号付き金額・
摘要・残高・通貨を取り出す。行内のエラーは例外にせず errors に集める。

取引区分列の扱い:
- 区分列の値(value_map 等の変換後)は INCOME / EXPENSE / TRANSFER のいずれかでなければ
  行エラー(未知の区分値)。
- INCOME / EXPENSE は金額の符号から決めた区分と一致しなければ行エラー(符号の矛盾)。
- TRANSFER は行エラーにせず区分 TRANSFER として返す。方向は金額の符号で決まり
  (負は取込先口座からの出金、正は入金)、振替先の指定は保存前の別工程が担う。
  CSV由来の振替の自動判定はしない。
- CSVに存在しない任意列(区分・摘要・残高・通貨)は対象外として読み飛ばす。
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal

from app.csv.transformer import (
    apply_sign_by_column,
    combine_memo,
    normalize_amount,
    normalize_balance,
    normalize_date,
    transform_text,
)
from app.exceptions import CsvFormatError
from app.models.enums import CsvAmountMode, CsvFieldName, TransactionType
from app.schemas.csv_format import CsvFormatColumnRead, CsvFormatRead

_VALID_TYPES = frozenset(member.value for member in TransactionType)


@dataclass(frozen=True, slots=True)
class ParsedRow:
    """1行の解析結果。errors が空でも、取込可否は呼出し側が重複等を加えて判断する。"""

    transaction_date: str | None
    amount: Decimal | None
    transaction_type: str | None
    memo: str
    balance: Decimal | None
    currency: str
    errors: tuple[str, ...]


def parse_row(
    source: Mapping[str, str],
    mappings: Mapping[CsvFieldName, CsvFormatColumnRead],
    csv_format: CsvFormatRead,
) -> ParsedRow:
    """1行を解析する。"""
    errors: list[str] = []
    transaction_date: str | None = None
    amount: Decimal | None = None
    transaction_type: str | None = None
    memo = ""
    try:
        date_column = mappings[CsvFieldName.TRANSACTION_DATE]
        transaction_date = normalize_date(source.get(date_column.csv_column_name, ""), date_column)
    except (KeyError, CsvFormatError) as error:
        errors.append(str(error) or "取引日列が設定されていません。")
    try:
        amount, transaction_type = _normalize_row_amount(source, mappings, csv_format)
        if amount == 0:
            raise CsvFormatError("金額0は登録できません。")
    except (KeyError, CsvFormatError) as error:
        errors.append(str(error) or "金額列が設定されていません。")
    memo_column = mappings.get(CsvFieldName.MEMO)
    if memo_column is not None:
        try:
            memo = combine_memo(source, memo_column)
        except CsvFormatError as error:
            errors.append(str(error))
    balance: Decimal | None = None
    balance_column = mappings.get(CsvFieldName.BALANCE)
    if balance_column is not None and balance_column.csv_column_name in source:
        try:
            balance = normalize_balance(source[balance_column.csv_column_name], csv_format)
        except CsvFormatError as error:
            errors.append(f"残高: {error}")
    currency = ""
    currency_column = mappings.get(CsvFieldName.CURRENCY)
    if currency_column is not None:
        currency = source.get(currency_column.csv_column_name, "").strip()
    type_column = mappings.get(CsvFieldName.TRANSACTION_TYPE)
    if type_column is not None and type_column.csv_column_name in source:
        try:
            mapped_type = transform_text(source[type_column.csv_column_name], type_column)
            transaction_type = _merge_type(transaction_type, mapped_type)
        except CsvFormatError as error:
            errors.append(str(error))
    return ParsedRow(
        transaction_date=transaction_date,
        amount=amount,
        transaction_type=transaction_type,
        memo=memo,
        balance=balance,
        currency=currency,
        errors=tuple(errors),
    )


def _merge_type(derived: str | None, mapped: str) -> str | None:
    """金額から決めた区分と区分列の値を突き合わせる。空の区分列値は金額由来を採用する。"""
    if not mapped:
        return derived
    if mapped not in _VALID_TYPES:
        raise CsvFormatError(f"取引区分の値「{mapped}」は未知の区分です。")
    if mapped == TransactionType.TRANSFER.value:
        return mapped
    if derived and mapped != derived:
        raise CsvFormatError("金額から判定した取引区分とCSVの取引区分が一致しません。")
    return mapped


def _normalize_row_amount(
    source: Mapping[str, str],
    mappings: Mapping[CsvFieldName, CsvFormatColumnRead],
    csv_format: CsvFormatRead,
) -> tuple[Decimal, str]:
    if csv_format.amount_mode is CsvAmountMode.SIGNED_SINGLE:
        column = mappings[CsvFieldName.AMOUNT]
        rule = column.transform_rule
        if rule and rule.get("type") == "sign_by_column":
            return apply_sign_by_column(source, column, csv_format)
        amount = normalize_amount(source.get(column.csv_column_name, ""), csv_format)
        return amount, "INCOME" if amount > 0 else "EXPENSE"
    debit_column = mappings[CsvFieldName.DEBIT_AMOUNT]
    credit_column = mappings[CsvFieldName.CREDIT_AMOUNT]
    debit_text = source.get(debit_column.csv_column_name, "").strip()
    credit_text = source.get(credit_column.csv_column_name, "").strip()
    if debit_text and credit_text:
        raise CsvFormatError("支出金額と収入金額の両方に値があります。")
    if not debit_text and not credit_text:
        raise CsvFormatError("支出金額と収入金額の両方が空です。")
    if debit_text:
        return -abs(normalize_amount(debit_text, csv_format)), "EXPENSE"
    return abs(normalize_amount(credit_text, csv_format)), "INCOME"
