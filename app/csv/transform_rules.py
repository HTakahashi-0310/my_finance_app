"""列マッピングの transform_rule を検証する純粋関数。

DBに触れず、許可された5種類のキー・型・値だけを受け付ける。
変換処理そのものは transformer の責務であり、ここでは検証だけを行う。
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from app.exceptions import CsvFormatError
from app.models.enums import CsvAmountMode, CsvFieldName, CsvTransformType, TransactionType

UNKNOWN_VALUE_ERROR = "error"
MAX_COMBINE_COLUMNS = 4
MAX_SEPARATOR_LENGTH = 5
DEFAULT_SEPARATOR = " "
_MAX_DATE_FORMAT_LENGTH = 50
_MAX_REMOVE_CHARS_LENGTH = 20

_ALLOWED_KEYS: dict[CsvTransformType, frozenset[str]] = {
    CsvTransformType.VALUE_MAP: frozenset({"type", "mapping", "unknown_value"}),
    CsvTransformType.DATE_FORMAT: frozenset({"type", "format"}),
    CsvTransformType.REMOVE_CHARS: frozenset({"type", "chars"}),
    CsvTransformType.SIGN_BY_COLUMN: frozenset({"type", "column", "mapping", "unknown_value"}),
    CsvTransformType.COMBINE_COLUMNS: frozenset({"type", "columns", "separator"}),
}
_TRANSACTION_TYPE_VALUES = frozenset(item.value for item in TransactionType)
_SIGN_OUTPUT_VALUES = frozenset({TransactionType.INCOME.value, TransactionType.EXPENSE.value})
_AMOUNT_FIELDS = frozenset(
    {CsvFieldName.AMOUNT, CsvFieldName.DEBIT_AMOUNT, CsvFieldName.CREDIT_AMOUNT}
)
_COMBINE_TARGET_FIELDS = frozenset({CsvFieldName.MEMO})
_DATE_TARGET_FIELDS = frozenset({CsvFieldName.TRANSACTION_DATE})
_SIGN_TARGET_FIELDS = frozenset({CsvFieldName.AMOUNT})

# 変換種別ごとの設定可能な内部項目。None は全項目に設定できることを表す。画面と検証で共有する。
_TARGET_FIELDS: dict[CsvTransformType, frozenset[CsvFieldName] | None] = {
    CsvTransformType.VALUE_MAP: None,
    CsvTransformType.DATE_FORMAT: _DATE_TARGET_FIELDS,
    CsvTransformType.REMOVE_CHARS: None,
    CsvTransformType.SIGN_BY_COLUMN: _SIGN_TARGET_FIELDS,
    CsvTransformType.COMBINE_COLUMNS: _COMBINE_TARGET_FIELDS,
}


def allowed_transform_types(
    field_name: CsvFieldName, amount_mode: CsvAmountMode
) -> tuple[CsvTransformType, ...]:
    """内部項目と金額方式に対して設定できる変換種別を返す。"""
    allowed: list[CsvTransformType] = []
    for transform_type, targets in _TARGET_FIELDS.items():
        if targets is not None and field_name not in targets:
            continue
        if (
            transform_type is CsvTransformType.SIGN_BY_COLUMN
            and amount_mode is not CsvAmountMode.SIGNED_SINGLE
        ):
            continue
        allowed.append(transform_type)
    return tuple(allowed)


@dataclass(frozen=True, slots=True)
class TransformRuleValidation:
    """検証結果。warnings は保存を妨げない注意事項。"""

    rule: dict[str, Any]
    warnings: tuple[str, ...] = ()


def validate_transform_rule(
    rule: Mapping[str, Any],
    *,
    field_name: CsvFieldName,
    amount_mode: CsvAmountMode,
    csv_column_name: str,
    thousands_separator: str | None = None,
    currency_symbols: Sequence[str] = (),
) -> TransformRuleValidation:
    """変換ルールを検証し、正規化済みコピーと警告を返す。

    不正な場合は CsvFormatError を送出する。
    """
    if not isinstance(rule, Mapping):
        raise CsvFormatError("変換ルールはJSONオブジェクトで指定してください。")
    raw_type = rule.get("type")
    if not isinstance(raw_type, str):
        raise CsvFormatError("変換ルールのtypeを指定してください。")
    try:
        transform_type = CsvTransformType(raw_type)
    except ValueError as error:
        raise CsvFormatError("許可されていない変換種別です。") from error
    unknown_keys = sorted(str(key) for key in rule if key not in _ALLOWED_KEYS[transform_type])
    if unknown_keys:
        raise CsvFormatError(
            f"変換ルール({raw_type})に指定できないキーがあります: {', '.join(unknown_keys)}"
        )

    warnings: tuple[str, ...] = ()
    if transform_type is CsvTransformType.VALUE_MAP:
        _validate_value_map(rule, field_name)
    elif transform_type is CsvTransformType.DATE_FORMAT:
        _validate_date_format(rule, field_name)
    elif transform_type is CsvTransformType.REMOVE_CHARS:
        warnings = _validate_remove_chars(
            rule, field_name, thousands_separator, tuple(currency_symbols)
        )
    elif transform_type is CsvTransformType.SIGN_BY_COLUMN:
        _validate_sign_by_column(rule, field_name, amount_mode, csv_column_name)
    else:
        _validate_combine_columns(rule, field_name, csv_column_name)
    return TransformRuleValidation(rule=dict(rule), warnings=warnings)


def _validate_mapping(
    rule: Mapping[str, Any], allowed_outputs: frozenset[str] | None, label: str
) -> None:
    mapping = rule.get("mapping")
    if not isinstance(mapping, dict) or not mapping:
        raise CsvFormatError(f"{label}のmappingは1件以上の対応表で指定してください。")
    for key, value in mapping.items():
        if not isinstance(key, str) or not isinstance(value, str):
            raise CsvFormatError(f"{label}のmappingは文字列から文字列への対応で指定してください。")
        if allowed_outputs is not None and value not in allowed_outputs:
            allowed = " / ".join(sorted(allowed_outputs))
            raise CsvFormatError(
                f"{label}の出力値「{value}」は指定できません。使用できる値: {allowed}"
            )
    if "unknown_value" in rule and rule["unknown_value"] != UNKNOWN_VALUE_ERROR:
        raise CsvFormatError(f'{label}のunknown_valueは"{UNKNOWN_VALUE_ERROR}"のみ指定できます。')


def _validate_value_map(rule: Mapping[str, Any], field_name: CsvFieldName) -> None:
    outputs = _TRANSACTION_TYPE_VALUES if field_name is CsvFieldName.TRANSACTION_TYPE else None
    _validate_mapping(rule, outputs, "値マッピング")


def _validate_date_format(rule: Mapping[str, Any], field_name: CsvFieldName) -> None:
    if field_name not in _DATE_TARGET_FIELDS:
        raise CsvFormatError("日付形式の変換は取引日(transaction_date)にだけ設定できます。")
    date_format = rule.get("format")
    if not isinstance(date_format, str) or not date_format.strip():
        raise CsvFormatError("日付形式のformatを文字列で指定してください。")
    if len(date_format) > _MAX_DATE_FORMAT_LENGTH:
        raise CsvFormatError("日付形式のformatが長すぎます。")
    try:
        sample = datetime(2024, 1, 2)
        parsed = datetime.strptime(sample.strftime(date_format), date_format)
    except ValueError as error:
        raise CsvFormatError("日付形式のformatが不正です。") from error
    if parsed.date() != sample.date():
        raise CsvFormatError("日付形式には年(%Y)・月(%m)・日(%d)を含めてください。")


def _validate_remove_chars(
    rule: Mapping[str, Any],
    field_name: CsvFieldName,
    thousands_separator: str | None,
    currency_symbols: tuple[str, ...],
) -> tuple[str, ...]:
    chars = rule.get("chars")
    if not isinstance(chars, str) or chars == "":
        raise CsvFormatError("文字除去のcharsは空でない文字列で指定してください。")
    if len(chars) > _MAX_REMOVE_CHARS_LENGTH:
        raise CsvFormatError("文字除去のcharsが長すぎます。")
    if field_name not in _AMOUNT_FIELDS:
        return ()
    # TODO(Q17): 重複登録を保存拒否にするか未決定のため、警告として返すだけにする。
    overlap = {char for char in chars if thousands_separator and char == thousands_separator}
    overlap |= {
        char for char in chars if any(char in symbol for symbol in currency_symbols if symbol)
    }
    if not overlap:
        return ()
    shown = " ".join(sorted(overlap))
    return (
        f"金額の桁区切り・通貨記号の設定と重複する文字が含まれています({shown})。"
        "フォーマットの金額共通設定が優先されます。",
    )


def _validate_sign_by_column(
    rule: Mapping[str, Any],
    field_name: CsvFieldName,
    amount_mode: CsvAmountMode,
    csv_column_name: str,
) -> None:
    if field_name not in _SIGN_TARGET_FIELDS:
        raise CsvFormatError("区分列による符号決定は金額(amount)列にだけ設定できます。")
    if amount_mode is not CsvAmountMode.SIGNED_SINGLE:
        raise CsvFormatError("区分列による符号決定は単一符号付き列方式でだけ使用できます。")
    column = rule.get("column")
    if not isinstance(column, str) or not column.strip():
        raise CsvFormatError("区分列のcolumnを空でない文字列で指定してください。")
    if column.strip() == csv_column_name.strip():
        raise CsvFormatError("区分列のcolumnに金額列自身は指定できません。")
    _validate_mapping(rule, _SIGN_OUTPUT_VALUES, "区分列の対応表")


def _validate_combine_columns(
    rule: Mapping[str, Any], field_name: CsvFieldName, csv_column_name: str
) -> None:
    if field_name not in _COMBINE_TARGET_FIELDS:
        raise CsvFormatError("列の結合は摘要(memo)にだけ設定できます。")
    columns = rule.get("columns")
    if not isinstance(columns, list) or not 1 <= len(columns) <= MAX_COMBINE_COLUMNS:
        raise CsvFormatError(
            f"結合するcolumnsは1〜{MAX_COMBINE_COLUMNS}列の一覧で指定してください。"
        )
    names: list[str] = []
    for item in columns:
        if not isinstance(item, str) or not item.strip():
            raise CsvFormatError("結合するcolumnsには空でない文字列を指定してください。")
        names.append(item.strip())
    if len(set(names)) != len(names):
        raise CsvFormatError("結合するcolumnsに重複があります。")
    if csv_column_name.strip() in names:
        raise CsvFormatError("結合するcolumnsに元の列自身は指定できません。")
    separator = rule.get("separator", DEFAULT_SEPARATOR)
    if not isinstance(separator, str) or len(separator) > MAX_SEPARATOR_LENGTH:
        raise CsvFormatError(
            f"separatorは{MAX_SEPARATOR_LENGTH}文字以内の文字列で指定してください。"
        )


# ---------------------------------------------------------------------------
# 画面フォームとルールの相互変換。NiceGUIに依存しない純粋関数。
# ---------------------------------------------------------------------------

COMMON_DATE_FORMATS: tuple[str, ...] = (
    "%Y/%m/%d",
    "%Y-%m-%d",
    "%Y%m%d",
    "%Y年%m月%d日",
    "%Y.%m.%d",
)


@dataclass(frozen=True, slots=True)
class TransformRuleForm:
    """変換ルール入力フォームの値。transform_type が None の場合は変換なし。

    mapping は value_map と sign_by_column の対応表(CSV値, 出力値)の並び。
    """

    transform_type: CsvTransformType | None = None
    date_format: str = ""
    remove_chars: str = ""
    sign_column: str = ""
    mapping: tuple[tuple[str, str], ...] = ()
    combine_columns: tuple[str, ...] = ()
    separator: str = DEFAULT_SEPARATOR
    unknown_value: str = UNKNOWN_VALUE_ERROR


def form_to_rule(form: TransformRuleForm) -> dict[str, Any] | None:
    """フォーム値からtransform_ruleを生成する。内容の検証は validate_transform_rule が行う。"""
    transform_type = form.transform_type
    if transform_type is None:
        return None
    rule: dict[str, Any] = {"type": transform_type.value}
    if transform_type is CsvTransformType.DATE_FORMAT:
        rule["format"] = form.date_format.strip()
    elif transform_type is CsvTransformType.REMOVE_CHARS:
        rule["chars"] = form.remove_chars
    elif transform_type is CsvTransformType.VALUE_MAP:
        rule["mapping"] = _rows_to_mapping(form.mapping)
        rule["unknown_value"] = form.unknown_value
    elif transform_type is CsvTransformType.SIGN_BY_COLUMN:
        rule["column"] = form.sign_column.strip()
        rule["mapping"] = _rows_to_mapping(form.mapping)
        rule["unknown_value"] = form.unknown_value
    else:
        rule["columns"] = [item.strip() for item in form.combine_columns if item.strip()]
        rule["separator"] = form.separator
    return rule


def _rows_to_mapping(rows: Sequence[tuple[str, str]]) -> dict[str, str]:
    mapping: dict[str, str] = {}
    for key, value in rows:
        if key == "" and value == "":
            continue  # 未入力の行は無視する
        if key.strip() == "":
            raise CsvFormatError("対応表のCSVの値が空の行があります。")
        if value.strip() == "":
            raise CsvFormatError(f"対応表の「{key}」に対応する値を選択してください。")
        if key in mapping:
            raise CsvFormatError(f"対応表にCSVの値「{key}」が重複しています。")
        mapping[key] = value
    return mapping


def rule_to_form(rule: Mapping[str, Any] | None) -> TransformRuleForm | None:
    """保存済みルールをフォーム値へ復元する。

    ルールが None の場合は変換なしのフォームを返す。
    形式を復元できないルール(未知の種別・キー・型)は None を返す。
    呼び出し側は生JSON編集へ切り替える。
    """
    if rule is None:
        return TransformRuleForm()
    raw_type = rule.get("type")
    if not isinstance(raw_type, str):
        return None
    try:
        transform_type = CsvTransformType(raw_type)
    except ValueError:
        return None
    if any(key not in _ALLOWED_KEYS[transform_type] for key in rule):
        return None
    unknown_value = rule.get("unknown_value", UNKNOWN_VALUE_ERROR)
    if not isinstance(unknown_value, str):
        return None

    if transform_type is CsvTransformType.DATE_FORMAT:
        date_format = rule.get("format")
        if not isinstance(date_format, str):
            return None
        return TransformRuleForm(transform_type=transform_type, date_format=date_format)
    if transform_type is CsvTransformType.REMOVE_CHARS:
        chars = rule.get("chars")
        if not isinstance(chars, str):
            return None
        return TransformRuleForm(transform_type=transform_type, remove_chars=chars)
    if transform_type is CsvTransformType.COMBINE_COLUMNS:
        columns = rule.get("columns")
        separator = rule.get("separator", DEFAULT_SEPARATOR)
        if (
            not isinstance(columns, list)
            or not all(isinstance(item, str) for item in columns)
            or not isinstance(separator, str)
        ):
            return None
        return TransformRuleForm(
            transform_type=transform_type,
            combine_columns=tuple(columns),
            separator=separator,
        )

    mapping = rule.get("mapping")
    if not isinstance(mapping, dict) or not all(
        isinstance(key, str) and isinstance(value, str) for key, value in mapping.items()
    ):
        return None
    rows = tuple((key, value) for key, value in mapping.items())
    if transform_type is CsvTransformType.VALUE_MAP:
        return TransformRuleForm(
            transform_type=transform_type, mapping=rows, unknown_value=unknown_value
        )
    column = rule.get("column")
    if not isinstance(column, str):
        return None
    return TransformRuleForm(
        transform_type=transform_type,
        sign_column=column,
        mapping=rows,
        unknown_value=unknown_value,
    )


# 未登録の値の扱い。現在は error のみ。選択肢を増やすときはここと検証を揃えて変更する。
UNKNOWN_VALUE_OPTIONS: dict[str, str] = {UNKNOWN_VALUE_ERROR: "エラーにする"}

TRANSACTION_TYPE_LABELS: dict[str, str] = {
    TransactionType.INCOME.value: "INCOME (収入)",
    TransactionType.EXPENSE.value: "EXPENSE (支出)",
    TransactionType.TRANSFER.value: "TRANSFER (振替)",
}


def format_rule_json(rule: Mapping[str, Any] | None) -> str:
    """ルールを詳細設定に表示するJSON文字列へ整形する。None は空文字。"""
    if rule is None:
        return ""
    return json.dumps(rule, ensure_ascii=False, indent=2, sort_keys=True)


@dataclass(frozen=True, slots=True)
class FormJsonPreview:
    """フォームから生成した詳細設定用JSON。error は入力途中で完全なルールにならない理由。"""

    text: str
    error: str | None = None


def form_to_json_text(form: TransformRuleForm) -> FormJsonPreview:
    """フォーム値を詳細設定のJSON文字列へ変換する。

    入力途中(空の対応表行・重複など)でも例外にせず、有効な行だけで生成して error を添える。
    """
    try:
        return FormJsonPreview(format_rule_json(form_to_rule(form)))
    except CsvFormatError as error:
        seen: set[str] = set()
        rows: list[tuple[str, str]] = []
        for key, value in form.mapping:
            if key.strip() and value.strip() and key not in seen:
                seen.add(key)
                rows.append((key, value))
        lenient = TransformRuleForm(
            transform_type=form.transform_type,
            date_format=form.date_format,
            remove_chars=form.remove_chars,
            sign_column=form.sign_column,
            mapping=tuple(rows),
            combine_columns=form.combine_columns,
            separator=form.separator,
            unknown_value=form.unknown_value,
        )
        return FormJsonPreview(format_rule_json(form_to_rule(lenient)), str(error))


@dataclass(frozen=True, slots=True)
class JsonSyncResult:
    """詳細設定JSONの適用結果。

    form があればフォームへ反映できる。error は不正なJSON、warning はフォームで表せないJSON。
    どちらかがある場合 form は None で、呼び出し側は既存のフォームを変更しない。
    """

    form: TransformRuleForm | None = None
    rule: dict[str, Any] | None = None
    error: str | None = None
    warning: str | None = None


def sync_form_from_json(
    text: str,
    *,
    field_name: CsvFieldName | None = None,
    amount_mode: CsvAmountMode | None = None,
) -> JsonSyncResult:
    """詳細設定のJSON文字列をフォーム値へ反映できるか判定する。

    field_name と amount_mode を渡すと、その列に設定できない変換種別も表せないものとして扱う。
    """
    try:
        rule = parse_rule_json(text)
    except CsvFormatError as error:
        return JsonSyncResult(error=str(error))
    form = rule_to_form(rule)
    if form is None:
        return JsonSyncResult(
            rule=rule,
            warning="この変換ルールは専用フォームで表せない形式です。JSONのまま保存されます。",
        )
    if (
        form.transform_type is not None
        and field_name is not None
        and amount_mode is not None
        and form.transform_type not in allowed_transform_types(field_name, amount_mode)
    ):
        return JsonSyncResult(
            rule=rule,
            warning="この列では選べない変換種別のため、フォームには反映できません。"
            "JSONのまま保存すると検証でエラーになります。",
        )
    return JsonSyncResult(form=form, rule=rule)


def parse_rule_json(text: str) -> dict[str, Any] | None:
    """詳細設定のJSON文字列をルールへ変換する。空文字は変換なし(None)。"""
    stripped = text.strip()
    if not stripped:
        return None
    try:
        parsed = json.loads(stripped)
    except json.JSONDecodeError as error:
        raise CsvFormatError("変換ルールJSONの形式が不正です。") from error
    if not isinstance(parsed, dict):
        raise CsvFormatError("変換ルールはJSONオブジェクトで入力してください。")
    return parsed
