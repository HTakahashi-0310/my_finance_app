"""変換ルールフォームとルールの相互変換のテスト。"""

from __future__ import annotations

from typing import Any

import pytest

from app.csv.transform_rules import (
    TransformRuleForm,
    allowed_transform_types,
    form_to_rule,
    parse_rule_json,
    rule_to_form,
    validate_transform_rule,
)
from app.exceptions import CsvFormatError
from app.models.enums import CsvAmountMode, CsvFieldName, CsvTransformType

SIGNED = CsvAmountMode.SIGNED_SINGLE
DEBIT_CREDIT = CsvAmountMode.DEBIT_CREDIT

ROUND_TRIP_RULES: list[dict[str, Any]] = [
    {"type": "date_format", "format": "%Y/%m/%d"},
    {"type": "remove_chars", "chars": "円 "},
    {
        "type": "sign_by_column",
        "column": "入出金区分",
        "mapping": {"入金": "INCOME", "出金": "EXPENSE"},
        "unknown_value": "error",
    },
    {"type": "combine_columns", "columns": ["摘要2", "摘要3"], "separator": "/"},
    {
        "type": "value_map",
        "mapping": {"入": "INCOME", "出": "EXPENSE", "振": "TRANSFER"},
        "unknown_value": "error",
    },
]


@pytest.mark.parametrize("rule", ROUND_TRIP_RULES)
def test_rule_form_round_trip(rule: dict[str, Any]) -> None:
    form = rule_to_form(rule)
    assert form is not None
    assert form_to_rule(form) == rule


def test_none_rule_is_no_transform_form() -> None:
    form = rule_to_form(None)
    assert form == TransformRuleForm()
    assert form_to_rule(form) is None


def test_form_to_rule_ignores_blank_rows_and_columns() -> None:
    form = TransformRuleForm(
        transform_type=CsvTransformType.SIGN_BY_COLUMN,
        sign_column=" 区分 ",
        mapping=(("", ""), ("入", "INCOME")),
    )
    rule = form_to_rule(form)
    assert rule is not None
    assert rule["column"] == "区分"
    assert rule["mapping"] == {"入": "INCOME"}
    combine = form_to_rule(
        TransformRuleForm(
            transform_type=CsvTransformType.COMBINE_COLUMNS,
            combine_columns=("A", "  ", "B"),
        )
    )
    assert combine == {"type": "combine_columns", "columns": ["A", "B"], "separator": " "}


@pytest.mark.parametrize(
    "mapping",
    [(("", "INCOME"),), (("入", ""),), (("入", "INCOME"), ("入", "EXPENSE"))],
)
def test_form_to_rule_rejects_bad_mapping_rows(mapping: tuple[tuple[str, str], ...]) -> None:
    form = TransformRuleForm(transform_type=CsvTransformType.VALUE_MAP, mapping=mapping)
    with pytest.raises(CsvFormatError):
        form_to_rule(form)


def test_generated_rules_pass_validation() -> None:
    for rule, field in zip(
        ROUND_TRIP_RULES,
        [
            CsvFieldName.TRANSACTION_DATE,
            CsvFieldName.MEMO,
            CsvFieldName.AMOUNT,
            CsvFieldName.MEMO,
            CsvFieldName.TRANSACTION_TYPE,
        ],
        strict=True,
    ):
        form = rule_to_form(rule)
        assert form is not None
        generated = form_to_rule(form)
        assert generated is not None
        validate_transform_rule(
            generated, field_name=field, amount_mode=SIGNED, csv_column_name="列"
        )


@pytest.mark.parametrize(
    "rule",
    [
        {"type": "eval", "code": "1"},
        {"type": "date_format", "format": "%Y", "extra": 1},
        {"type": "remove_chars", "chars": 1},
        {"type": "value_map", "mapping": {"a": 1}},
        {"type": "value_map", "mapping": ["a"]},
        {"type": "combine_columns", "columns": "A"},
        {"type": "sign_by_column", "mapping": {"a": "INCOME"}},
        {"type": "value_map", "mapping": {"a": "b"}, "unknown_value": 1},
        {"format": "%Y"},
    ],
)
def test_unrestorable_rule_returns_none(rule: dict[str, Any]) -> None:
    assert rule_to_form(rule) is None


def test_parse_rule_json() -> None:
    assert parse_rule_json("  ") is None
    assert parse_rule_json('{"type": "remove_chars", "chars": "x"}') == {
        "type": "remove_chars",
        "chars": "x",
    }
    with pytest.raises(CsvFormatError):
        parse_rule_json("{bad")
    with pytest.raises(CsvFormatError):
        parse_rule_json("[1]")


def test_allowed_transform_types() -> None:
    date_types = allowed_transform_types(CsvFieldName.TRANSACTION_DATE, SIGNED)
    assert CsvTransformType.DATE_FORMAT in date_types
    assert CsvTransformType.SIGN_BY_COLUMN not in date_types
    amount_types = allowed_transform_types(CsvFieldName.AMOUNT, SIGNED)
    assert CsvTransformType.SIGN_BY_COLUMN in amount_types
    assert CsvTransformType.DATE_FORMAT not in amount_types
    debit_types = allowed_transform_types(CsvFieldName.DEBIT_AMOUNT, DEBIT_CREDIT)
    assert CsvTransformType.SIGN_BY_COLUMN not in debit_types
    assert CsvTransformType.REMOVE_CHARS in debit_types
    memo_types = allowed_transform_types(CsvFieldName.MEMO, SIGNED)
    assert CsvTransformType.COMBINE_COLUMNS in memo_types
    assert CsvTransformType.COMBINE_COLUMNS not in date_types
    # 選択肢に出る種別は、検証でも種別と項目の組み合わせとして拒否されない。
    assert CsvTransformType.VALUE_MAP in date_types


# -- 詳細設定JSONとフォームの同期 ----------------------------------------------


def _sync_imports() -> Any:
    from app.csv import transform_rules

    return transform_rules


def test_value_map_transfer_round_trip_via_json_text() -> None:
    tr = _sync_imports()
    form = TransformRuleForm(
        transform_type=CsvTransformType.VALUE_MAP,
        mapping=(("入金", "INCOME"), ("出金", "EXPENSE"), ("振替", "TRANSFER")),
    )
    preview = tr.form_to_json_text(form)
    assert preview.error is None
    result = tr.sync_form_from_json(
        preview.text,
        field_name=CsvFieldName.TRANSACTION_TYPE,
        amount_mode=SIGNED,
    )
    assert result.form == form
    assert result.error is None and result.warning is None


def test_value_map_on_non_type_column_round_trip() -> None:
    tr = _sync_imports()
    form = TransformRuleForm(
        transform_type=CsvTransformType.VALUE_MAP, mapping=(("A", "あ"), ("B", "い"))
    )
    result = tr.sync_form_from_json(
        tr.form_to_json_text(form).text, field_name=CsvFieldName.MEMO, amount_mode=SIGNED
    )
    assert result.form == form


def test_form_to_json_text_is_lenient_for_incomplete_rows() -> None:
    tr = _sync_imports()
    form = TransformRuleForm(
        transform_type=CsvTransformType.VALUE_MAP,
        mapping=(("入金", "INCOME"), ("", ""), ("出金", ""), ("入金", "EXPENSE")),
    )
    preview = tr.form_to_json_text(form)
    assert preview.error is not None
    assert parse_rule_json(preview.text) == {
        "type": "value_map",
        "mapping": {"入金": "INCOME"},
        "unknown_value": "error",
    }


def test_form_to_json_text_no_transform_is_empty() -> None:
    tr = _sync_imports()
    preview = tr.form_to_json_text(TransformRuleForm())
    assert preview.text == "" and preview.error is None
    result = tr.sync_form_from_json("  ")
    assert result.form == TransformRuleForm() and result.rule is None


def test_sync_form_from_invalid_json_reports_error() -> None:
    tr = _sync_imports()
    for text in ("{broken", "[1, 2]"):
        result = tr.sync_form_from_json(text)
        assert result.error and result.form is None


def test_sync_form_from_unrepresentable_json_warns() -> None:
    tr = _sync_imports()
    result = tr.sync_form_from_json('{"type": "value_map", "mapping": {"a": 1}}')
    assert result.form is None and result.warning and result.error is None
    result = tr.sync_form_from_json('{"type": "eval", "code": "x"}')
    assert result.form is None and result.warning


def test_sync_form_from_json_rejects_type_not_allowed_for_column() -> None:
    tr = _sync_imports()
    text = '{"type": "date_format", "format": "%Y/%m/%d"}'
    assert tr.sync_form_from_json(text).form is not None
    result = tr.sync_form_from_json(text, field_name=CsvFieldName.MEMO, amount_mode=SIGNED)
    assert result.form is None and result.warning


def test_unknown_value_options_only_error() -> None:
    tr = _sync_imports()
    assert list(tr.UNKNOWN_VALUE_OPTIONS) == ["error"]
    assert set(tr.TRANSACTION_TYPE_LABELS) == {"INCOME", "EXPENSE", "TRANSFER"}
