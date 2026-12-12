"""CSVフォーマット設定を使ったサンプルプレビューService。"""

from __future__ import annotations

from collections.abc import Mapping
from decimal import Decimal

from app.csv.reader import read_csv_rows
from app.csv.transformer import (
    apply_sign_by_column,
    combine_memo,
    normalize_amount,
    normalize_balance,
    normalize_date,
    transform_text,
)
from app.csv.validator import validate_headers
from app.exceptions import CsvFormatError
from app.models.enums import CsvAmountMode, CsvFieldName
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
        mappings = {column.field_name: column for column in csv_format.columns}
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
        source = {
            header: values[index] if index < len(values) else ""
            for index, header in enumerate(headers)
        }
        errors: list[str] = []
        transaction_date: str | None = None
        amount: Decimal | None = None
        transaction_type: str | None = None
        memo = ""
        try:
            date_column = mappings[CsvFieldName.TRANSACTION_DATE]
            transaction_date = normalize_date(
                source.get(date_column.csv_column_name, ""), date_column
            )
        except (KeyError, CsvFormatError) as error:
            errors.append(str(error) or "取引日列が設定されていません。")
        try:
            amount, transaction_type = self._normalize_row_amount(source, mappings, csv_format)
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
        if balance_column is not None:
            try:
                balance = normalize_balance(
                    source.get(balance_column.csv_column_name, ""), csv_format
                )
            except CsvFormatError as error:
                errors.append(f"残高: {error}")
        currency = ""
        currency_column = mappings.get(CsvFieldName.CURRENCY)
        if currency_column is not None:
            currency = source.get(currency_column.csv_column_name, "").strip()
        type_column = mappings.get(CsvFieldName.TRANSACTION_TYPE)
        if type_column is not None:
            try:
                mapped_type = transform_text(
                    source.get(type_column.csv_column_name, ""), type_column
                )
                if transaction_type and mapped_type and mapped_type != transaction_type:
                    raise CsvFormatError("金額から判定した取引区分とCSVの取引区分が一致しません。")
                if mapped_type:
                    transaction_type = mapped_type
            except CsvFormatError as error:
                errors.append(str(error))
        return CsvPreviewRow(
            row_no=row_no,
            source_values=tuple(values),
            transaction_date=transaction_date,
            amount=amount,
            transaction_type=transaction_type,
            memo=memo,
            errors=tuple(errors),
            balance=balance,
            currency=currency,
        )

    @staticmethod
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
