"""CSVフォーマットと列マッピングのApplication Service。"""

from __future__ import annotations

import csv
import dataclasses
import json
from collections.abc import Mapping, Sequence
from io import StringIO
from typing import Any, Literal, NamedTuple

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from app.csv.transform_rules import validate_transform_rule
from app.database import session_scope
from app.exceptions import CsvFormatError, DuplicateMasterError, EntityNotFoundError
from app.models.csv_format import CsvFormat, CsvFormatColumn
from app.models.enums import (
    CsvAmountMode,
    CsvFieldName,
    CsvNegativeFormat,
    CsvQuotingMode,
)
from app.repositories.csv_format_repository import (
    CsvFormatColumnRepository,
    CsvFormatRepository,
)
from app.schemas.csv_format import (
    CsvFormatColumnCreate,
    CsvFormatColumnRead,
    CsvFormatColumnUpdate,
    CsvFormatCreate,
    CsvFormatRead,
    CsvFormatUpdate,
)
from app.services._audit import audited


class _FormatValues(NamedTuple):
    name: str
    description: str | None
    header_row_no: int
    delimiter: str
    encoding: str
    quote_char: str | None
    quoting_mode: CsvQuotingMode
    escape_char: str | None
    skip_initial_space: bool
    amount_mode: CsvAmountMode
    thousands_separator: str | None
    decimal_separator: str
    currency_symbols_json: str
    negative_format: CsvNegativeFormat


_REQUIRED_FIELDS_BY_AMOUNT_MODE: dict[CsvAmountMode, frozenset[CsvFieldName]] = {
    CsvAmountMode.SIGNED_SINGLE: frozenset({CsvFieldName.TRANSACTION_DATE, CsvFieldName.AMOUNT}),
    CsvAmountMode.DEBIT_CREDIT: frozenset(
        {
            CsvFieldName.TRANSACTION_DATE,
            CsvFieldName.DEBIT_AMOUNT,
            CsvFieldName.CREDIT_AMOUNT,
        }
    ),
}

_ALLOWED_AMOUNT_FIELDS_BY_MODE: dict[CsvAmountMode, frozenset[CsvFieldName]] = {
    CsvAmountMode.SIGNED_SINGLE: frozenset({CsvFieldName.AMOUNT}),
    CsvAmountMode.DEBIT_CREDIT: frozenset({CsvFieldName.DEBIT_AMOUNT, CsvFieldName.CREDIT_AMOUNT}),
}

_CSV_QUOTING_VALUES: dict[
    CsvQuotingMode,
    Literal[0, 1, 3],
] = {
    CsvQuotingMode.MINIMAL: 0,
    CsvQuotingMode.ALL: 1,
    CsvQuotingMode.NONE: 3,
}


class CsvFormatService:
    """CSVフォーマットと列マッピングのユースケースを提供する。"""

    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self._session_factory = session_factory

    def list_formats(self, *, include_inactive: bool = False) -> Sequence[CsvFormatRead]:
        """CSVフォーマットを名称順で取得する。"""
        with session_scope(self._session_factory) as session:
            entities = CsvFormatRepository(session).list_ordered(include_inactive=include_inactive)
            return tuple(self._format_to_read(entity) for entity in entities)

    def get_format(self, csv_format_id: int) -> CsvFormatRead:
        """列マッピングを含むCSVフォーマットを取得する。"""
        with session_scope(self._session_factory) as session:
            entity = self._get_format_required(CsvFormatRepository(session), csv_format_id)
            return self._format_to_read(entity)

    @audited("services.csv_format", "CSVフォーマット作成")
    def create_format(self, data: CsvFormatCreate) -> CsvFormatRead:
        """CSVフォーマットを新規登録する。"""
        values = self._validate_format_values(data)
        try:
            with session_scope(self._session_factory) as session:
                repository = CsvFormatRepository(session)
                self._ensure_format_name_available(repository, values.name)
                entity = repository.add(
                    CsvFormat(
                        name=values.name,
                        description=values.description,
                        header_row_no=values.header_row_no,
                        delimiter=values.delimiter,
                        encoding=values.encoding,
                        quote_char=values.quote_char,
                        quoting_mode=values.quoting_mode.value,
                        escape_char=values.escape_char,
                        skip_initial_space=values.skip_initial_space,
                        amount_mode=values.amount_mode.value,
                        thousands_separator=values.thousands_separator,
                        decimal_separator=values.decimal_separator,
                        currency_symbols=values.currency_symbols_json,
                        negative_format=values.negative_format.value,
                        is_active=True,
                    )
                )
                repository.flush()
                return self._format_to_read(entity)
        except IntegrityError as error:
            raise DuplicateMasterError(
                "同じ名前のCSVフォーマットが既に登録されています。"
            ) from error

    @audited("services.csv_format", "CSVフォーマット更新", id_param="csv_format_id")
    def update_format(self, csv_format_id: int, data: CsvFormatUpdate) -> CsvFormatRead:
        """CSVフォーマットを更新する。"""
        values = self._validate_format_values(data)
        try:
            with session_scope(self._session_factory) as session:
                repository = CsvFormatRepository(session)
                entity = self._get_format_required(repository, csv_format_id)
                duplicate = repository.get_by_name(values.name)
                if duplicate is not None and duplicate.id != entity.id:
                    raise DuplicateMasterError("同じ名前のCSVフォーマットが既に登録されています。")
                self._validate_existing_columns_for_amount_mode(entity.columns, values.amount_mode)
                entity.name = values.name
                entity.description = values.description
                entity.header_row_no = values.header_row_no
                entity.delimiter = values.delimiter
                entity.encoding = values.encoding
                entity.quote_char = values.quote_char
                entity.quoting_mode = values.quoting_mode.value
                entity.escape_char = values.escape_char
                entity.skip_initial_space = values.skip_initial_space
                entity.amount_mode = values.amount_mode.value
                entity.thousands_separator = values.thousands_separator
                entity.decimal_separator = values.decimal_separator
                entity.currency_symbols = values.currency_symbols_json
                entity.negative_format = values.negative_format.value
                repository.flush()
                return self._format_to_read(entity)
        except IntegrityError as error:
            raise DuplicateMasterError(
                "同じ名前のCSVフォーマットが既に登録されています。"
            ) from error

    @audited("services.csv_format", "CSVフォーマット無効化", id_param="csv_format_id")
    def deactivate_format(self, csv_format_id: int) -> CsvFormatRead:
        """CSVフォーマットを無効化する。"""
        with session_scope(self._session_factory) as session:
            repository = CsvFormatRepository(session)
            entity = self._get_format_required(repository, csv_format_id)
            repository.deactivate(entity)
            repository.flush()
            return self._format_to_read(entity)

    @audited("services.csv_format", "CSVフォーマット再有効化", id_param="csv_format_id")
    def activate_format(self, csv_format_id: int) -> CsvFormatRead:
        """CSVフォーマットを再有効化する。"""
        with session_scope(self._session_factory) as session:
            repository = CsvFormatRepository(session)
            entity = self._get_format_required(repository, csv_format_id)
            repository.activate(entity)
            repository.flush()
            return self._format_to_read(entity)

    @audited("services.csv_format", "CSV列マッピング追加", id_param="csv_format_id")
    def add_column(
        self,
        csv_format_id: int,
        data: CsvFormatColumnCreate,
    ) -> CsvFormatColumnRead:
        """CSV列マッピングを追加する。"""
        values = self._validate_column_values(data)
        try:
            with session_scope(self._session_factory) as session:
                format_repository = CsvFormatRepository(session)
                column_repository = CsvFormatColumnRepository(session)
                csv_format = self._get_format_required(format_repository, csv_format_id)
                self._validate_field_for_amount_mode(
                    values[1], CsvAmountMode(csv_format.amount_mode)
                )
                self._ensure_mapping_available(
                    column_repository,
                    csv_format_id=csv_format_id,
                    csv_column_name=values[0],
                    field_name=values[1],
                )
                serialized, warnings = self._serialize_transform_rule(
                    values[2],
                    field_name=values[1],
                    csv_column_name=values[0],
                    csv_format=csv_format,
                )
                entity = column_repository.add(
                    CsvFormatColumn(
                        csv_format_id=csv_format_id,
                        csv_column_name=values[0],
                        field_name=values[1].value,
                        transform_rule=serialized,
                        is_required=values[3],
                        sort_order=values[4],
                    )
                )
                column_repository.flush()
                return dataclasses.replace(self._column_to_read(entity), warnings=warnings)
        except IntegrityError as error:
            raise CsvFormatError("CSV列マッピングを保存できませんでした。") from error

    @audited("services.csv_format", "CSV列マッピング更新", id_param="column_id")
    def update_column(
        self,
        column_id: int,
        data: CsvFormatColumnUpdate,
    ) -> CsvFormatColumnRead:
        """CSV列マッピングを更新する。"""
        values = self._validate_column_values(data)
        try:
            with session_scope(self._session_factory) as session:
                format_repository = CsvFormatRepository(session)
                repository = CsvFormatColumnRepository(session)
                entity = self._get_column_required(repository, column_id)
                csv_format = self._get_format_required(format_repository, entity.csv_format_id)
                self._validate_field_for_amount_mode(
                    values[1], CsvAmountMode(csv_format.amount_mode)
                )
                self._ensure_mapping_available(
                    repository,
                    csv_format_id=entity.csv_format_id,
                    csv_column_name=values[0],
                    field_name=values[1],
                    exclude_id=entity.id,
                )
                entity.csv_column_name = values[0]
                entity.field_name = values[1].value
                entity.transform_rule, warnings = self._serialize_transform_rule(
                    values[2],
                    field_name=values[1],
                    csv_column_name=values[0],
                    csv_format=csv_format,
                )
                entity.is_required = values[3]
                entity.sort_order = values[4]
                repository.flush()
                return dataclasses.replace(self._column_to_read(entity), warnings=warnings)
        except IntegrityError as error:
            raise CsvFormatError("CSV列マッピングを保存できませんでした。") from error

    @audited("services.csv_format", "CSV列マッピング削除", id_param="column_id")
    def delete_column(self, column_id: int) -> None:
        """CSV列マッピングを物理削除する。"""
        with session_scope(self._session_factory) as session:
            repository = CsvFormatColumnRepository(session)
            entity = self._get_column_required(repository, column_id)
            repository.delete(entity)
            repository.flush()

    def validate_required_fields(self, csv_format_id: int) -> None:
        """金額方式に応じた必須マッピングと排他条件を検証する。"""
        with session_scope(self._session_factory) as session:
            format_repository = CsvFormatRepository(session)
            column_repository = CsvFormatColumnRepository(session)
            csv_format = self._get_format_required(format_repository, csv_format_id)
            amount_mode = CsvAmountMode(csv_format.amount_mode)
            columns = column_repository.list_by_format(csv_format_id)
            mapped_fields = {CsvFieldName(column.field_name) for column in columns}
            self._validate_mapped_fields(mapped_fields, amount_mode)

    @staticmethod
    def _validate_format_values(
        data: CsvFormatCreate | CsvFormatUpdate,
    ) -> _FormatValues:
        name = CsvFormatService._required_text(data.name, "フォーマット名", 150)
        encoding = CsvFormatService._required_text(data.encoding, "文字コード", 50)
        delimiter = CsvFormatService._validate_delimiter(data.delimiter)
        if isinstance(data.header_row_no, bool) or not isinstance(data.header_row_no, int):
            raise CsvFormatError("ヘッダー行番号は整数で入力してください。")
        if data.header_row_no < 0:
            raise CsvFormatError("ヘッダー行番号は0以上で入力してください。")
        description = data.description.strip() if data.description is not None else None
        if description == "":
            description = None
        quote_char = CsvFormatService._optional_single_character(data.quote_char, "囲み文字")
        escape_char = CsvFormatService._optional_single_character(
            data.escape_char, "エスケープ文字"
        )
        thousands_separator = CsvFormatService._optional_single_character(
            data.thousands_separator, "桁区切り文字"
        )
        decimal_separator = CsvFormatService._required_single_character(
            data.decimal_separator, "小数点記号"
        )
        quoting_mode = CsvFormatService._require_enum(data.quoting_mode, CsvQuotingMode, "囲み方法")
        amount_mode = CsvFormatService._require_enum(data.amount_mode, CsvAmountMode, "金額列方式")
        negative_format = CsvFormatService._require_enum(
            data.negative_format, CsvNegativeFormat, "負数表現"
        )
        if not isinstance(data.skip_initial_space, bool):
            raise CsvFormatError("区切り後空白の設定が不正です。")
        if quoting_mode is CsvQuotingMode.NONE and quote_char is not None:
            raise CsvFormatError("囲みなしの場合、囲み文字は指定できません。")
        if quoting_mode is not CsvQuotingMode.NONE and quote_char is None:
            raise CsvFormatError("囲み方法を使用する場合は囲み文字を指定してください。")
        if delimiter == quote_char or delimiter == escape_char:
            raise CsvFormatError(
                "区切り文字、囲み文字、エスケープ文字には異なる文字を指定してください。"
            )
        if thousands_separator == decimal_separator:
            raise CsvFormatError("桁区切り文字と小数点記号は異なる文字を指定してください。")
        currency_symbols_json = CsvFormatService._serialize_currency_symbols(data.currency_symbols)
        CsvFormatService._validate_csv_dialect(
            delimiter=delimiter,
            quote_char=quote_char,
            quoting_mode=quoting_mode,
            escape_char=escape_char,
            skip_initial_space=data.skip_initial_space,
        )
        return _FormatValues(
            name,
            description,
            data.header_row_no,
            delimiter,
            encoding,
            quote_char,
            quoting_mode,
            escape_char,
            data.skip_initial_space,
            amount_mode,
            thousands_separator,
            decimal_separator,
            currency_symbols_json,
            negative_format,
        )

    @staticmethod
    def _validate_csv_dialect(
        *,
        delimiter: str,
        quote_char: str | None,
        quoting_mode: CsvQuotingMode,
        escape_char: str | None,
        skip_initial_space: bool,
    ) -> None:
        try:
            list(
                csv.reader(
                    StringIO("a,b\n"),
                    delimiter=delimiter,
                    quotechar=quote_char,
                    quoting=_CSV_QUOTING_VALUES[quoting_mode],
                    escapechar=escape_char,
                    skipinitialspace=skip_initial_space,
                )
            )
        except (TypeError, ValueError, csv.Error) as error:
            raise CsvFormatError("CSV構文設定の組合せが不正です。") from error

    @staticmethod
    def _serialize_currency_symbols(symbols: tuple[str, ...]) -> str:
        if not isinstance(symbols, tuple):
            raise CsvFormatError("通貨記号は文字列の一覧で指定してください。")
        normalized: list[str] = []
        for symbol in symbols:
            if not isinstance(symbol, str):
                raise CsvFormatError("通貨記号は文字列で指定してください。")
            value = symbol.strip()
            if not value:
                raise CsvFormatError("空の通貨記号は登録できません。")
            if value not in normalized:
                normalized.append(value)
        return json.dumps(normalized, ensure_ascii=False)

    @staticmethod
    def _deserialize_currency_symbols(value: str) -> tuple[str, ...]:
        try:
            parsed = json.loads(value)
        except (TypeError, json.JSONDecodeError) as error:
            raise CsvFormatError("保存されている通貨記号設定が不正です。") from error
        if not isinstance(parsed, list) or not all(isinstance(item, str) for item in parsed):
            raise CsvFormatError("保存されている通貨記号設定が不正です。")
        return tuple(parsed)

    @staticmethod
    def _validate_mapped_fields(
        mapped_fields: set[CsvFieldName], amount_mode: CsvAmountMode
    ) -> None:
        required = _REQUIRED_FIELDS_BY_AMOUNT_MODE[amount_mode]
        missing = required - mapped_fields
        if missing:
            labels = ", ".join(sorted(field.value for field in missing))
            raise CsvFormatError(f"必須内部項目が不足しています: {labels}")
        amount_fields = {
            CsvFieldName.AMOUNT,
            CsvFieldName.DEBIT_AMOUNT,
            CsvFieldName.CREDIT_AMOUNT,
        }
        incompatible = (mapped_fields & amount_fields) - _ALLOWED_AMOUNT_FIELDS_BY_MODE[amount_mode]
        if incompatible:
            labels = ", ".join(sorted(field.value for field in incompatible))
            raise CsvFormatError(f"金額列方式と互換性のない内部項目があります: {labels}")

    @staticmethod
    def _validate_existing_columns_for_amount_mode(
        columns: Sequence[CsvFormatColumn], amount_mode: CsvAmountMode
    ) -> None:
        mapped_fields = {CsvFieldName(column.field_name) for column in columns}
        amount_fields = {
            CsvFieldName.AMOUNT,
            CsvFieldName.DEBIT_AMOUNT,
            CsvFieldName.CREDIT_AMOUNT,
        }
        incompatible = (mapped_fields & amount_fields) - _ALLOWED_AMOUNT_FIELDS_BY_MODE[amount_mode]
        if incompatible:
            labels = ", ".join(sorted(field.value for field in incompatible))
            raise CsvFormatError(
                f"金額列方式を変更する前に互換性のない列マッピングを削除してください: {labels}"
            )

    @staticmethod
    def _validate_field_for_amount_mode(
        field_name: CsvFieldName, amount_mode: CsvAmountMode
    ) -> None:
        amount_fields = {
            CsvFieldName.AMOUNT,
            CsvFieldName.DEBIT_AMOUNT,
            CsvFieldName.CREDIT_AMOUNT,
        }
        if (
            field_name in amount_fields
            and field_name not in _ALLOWED_AMOUNT_FIELDS_BY_MODE[amount_mode]
        ):
            raise CsvFormatError(f"{amount_mode.value}では{field_name.value}を設定できません。")

    @staticmethod
    def _validate_column_values(
        data: CsvFormatColumnCreate | CsvFormatColumnUpdate,
    ) -> tuple[str, CsvFieldName, Mapping[str, Any] | None, bool, int]:
        csv_column_name = CsvFormatService._required_text(data.csv_column_name, "CSV列名", 200)
        if not isinstance(data.field_name, CsvFieldName):
            raise CsvFormatError("内部項目名が不正です。")
        if not isinstance(data.is_required, bool):
            raise CsvFormatError("必須フラグが不正です。")
        if isinstance(data.sort_order, bool) or not isinstance(data.sort_order, int):
            raise CsvFormatError("表示順は整数で入力してください。")
        return (
            csv_column_name,
            data.field_name,
            data.transform_rule,
            data.is_required,
            data.sort_order,
        )

    @staticmethod
    def _serialize_transform_rule(
        rule: Mapping[str, Any] | None,
        *,
        field_name: CsvFieldName,
        csv_column_name: str,
        csv_format: CsvFormat,
    ) -> tuple[str | None, tuple[str, ...]]:
        """変換ルールをスキーマ検証してJSON文字列と警告にする。警告は保存を妨げない。"""
        if rule is None:
            return None, ()
        validation = validate_transform_rule(
            rule,
            field_name=field_name,
            amount_mode=CsvAmountMode(csv_format.amount_mode),
            csv_column_name=csv_column_name,
            thousands_separator=csv_format.thousands_separator,
            currency_symbols=CsvFormatService._deserialize_currency_symbols(
                csv_format.currency_symbols
            ),
        )
        try:
            serialized = json.dumps(validation.rule, ensure_ascii=False, sort_keys=True)
        except (TypeError, ValueError) as error:
            raise CsvFormatError("変換ルールをJSONへ変換できません。") from error
        return serialized, validation.warnings

    @staticmethod
    def _required_text(value: str, label: str, max_length: int) -> str:
        if not isinstance(value, str):
            raise CsvFormatError(f"{label}は文字列で入力してください。")
        normalized = value.strip()
        if not normalized:
            raise CsvFormatError(f"{label}を入力してください。")
        if len(normalized) > max_length:
            raise CsvFormatError(f"{label}は{max_length}文字以内で入力してください。")
        return normalized

    @staticmethod
    def _validate_delimiter(delimiter: str) -> str:
        if not isinstance(delimiter, str):
            raise CsvFormatError("区切り文字は文字列で入力してください。")
        if delimiter == "":
            raise CsvFormatError("区切り文字を入力してください。")
        if len(delimiter) != 1:
            raise CsvFormatError("区切り文字は1文字で入力してください。")
        return delimiter

    @staticmethod
    def _optional_single_character(value: str | None, label: str) -> str | None:
        if value is None or value == "":
            return None
        if not isinstance(value, str) or len(value) != 1:
            raise CsvFormatError(f"{label}は1文字で入力してください。")
        return value

    @staticmethod
    def _required_single_character(value: str, label: str) -> str:
        if not isinstance(value, str) or len(value) != 1:
            raise CsvFormatError(f"{label}は1文字で入力してください。")
        return value

    @staticmethod
    def _require_enum(value: Any, enum_type: type[Any], label: str) -> Any:
        if not isinstance(value, enum_type):
            raise CsvFormatError(f"{label}が不正です。")
        return value

    @staticmethod
    def _ensure_format_name_available(repository: CsvFormatRepository, name: str) -> None:
        if repository.get_by_name(name) is not None:
            raise DuplicateMasterError("同じ名前のCSVフォーマットが既に登録されています。")

    @staticmethod
    def _ensure_mapping_available(
        repository: CsvFormatColumnRepository,
        *,
        csv_format_id: int,
        csv_column_name: str,
        field_name: CsvFieldName,
        exclude_id: int | None = None,
    ) -> None:
        if (
            repository.find_mapping(
                csv_format_id=csv_format_id,
                csv_column_name=csv_column_name,
                field_name=field_name.value,
                exclude_id=exclude_id,
            )
            is not None
        ):
            raise DuplicateMasterError("同じCSV列マッピングが既に登録されています。")

    @staticmethod
    def _get_format_required(repository: CsvFormatRepository, csv_format_id: int) -> CsvFormat:
        entity = repository.get_with_columns(csv_format_id)
        if entity is None:
            raise EntityNotFoundError("指定されたCSVフォーマットが見つかりません。")
        return entity

    @staticmethod
    def _get_column_required(
        repository: CsvFormatColumnRepository, column_id: int
    ) -> CsvFormatColumn:
        entity = repository.get_by_id(column_id)
        if entity is None:
            raise EntityNotFoundError("指定されたCSV列マッピングが見つかりません。")
        return entity

    @staticmethod
    def _format_to_read(entity: CsvFormat) -> CsvFormatRead:
        try:
            quoting_mode = CsvQuotingMode(entity.quoting_mode)
            amount_mode = CsvAmountMode(entity.amount_mode)
            negative_format = CsvNegativeFormat(entity.negative_format)
        except ValueError as error:
            raise CsvFormatError("保存されているCSVフォーマット設定が不正です。") from error
        return CsvFormatRead(
            id=entity.id,
            name=entity.name,
            description=entity.description,
            header_row_no=entity.header_row_no,
            delimiter=entity.delimiter,
            encoding=entity.encoding,
            is_active=entity.is_active,
            created_at=entity.created_at,
            updated_at=entity.updated_at,
            columns=tuple(CsvFormatService._column_to_read(column) for column in entity.columns),
            quote_char=entity.quote_char,
            quoting_mode=quoting_mode,
            escape_char=entity.escape_char,
            skip_initial_space=entity.skip_initial_space,
            amount_mode=amount_mode,
            thousands_separator=entity.thousands_separator,
            decimal_separator=entity.decimal_separator,
            currency_symbols=CsvFormatService._deserialize_currency_symbols(
                entity.currency_symbols
            ),
            negative_format=negative_format,
        )

    @staticmethod
    def _column_to_read(entity: CsvFormatColumn) -> CsvFormatColumnRead:
        try:
            rule = json.loads(entity.transform_rule) if entity.transform_rule is not None else None
        except json.JSONDecodeError as error:
            raise CsvFormatError("保存されている変換ルールが不正です。") from error
        return CsvFormatColumnRead(
            id=entity.id,
            csv_format_id=entity.csv_format_id,
            csv_column_name=entity.csv_column_name,
            field_name=CsvFieldName(entity.field_name),
            transform_rule=rule,
            is_required=entity.is_required,
            sort_order=entity.sort_order,
        )
