"""transform_rule 検証関数のテスト。"""

from __future__ import annotations

from typing import Any

import pytest

from app.csv.transform_rules import validate_transform_rule
from app.exceptions import CsvFormatError
from app.models.enums import CsvAmountMode, CsvFieldName

SIGNED = CsvAmountMode.SIGNED_SINGLE
DEBIT_CREDIT = CsvAmountMode.DEBIT_CREDIT


def check(
    rule: Any,
    field: CsvFieldName,
    mode: CsvAmountMode = SIGNED,
    column: str = "列A",
    **kwargs: Any,
) -> Any:
    return validate_transform_rule(
        rule, field_name=field, amount_mode=mode, csv_column_name=column, **kwargs
    )


@pytest.mark.parametrize(
    ("rule", "field"),
    [
        (
            {"type": "value_map", "mapping": {"入": "INCOME", "出": "EXPENSE", "振": "TRANSFER"}},
            CsvFieldName.TRANSACTION_TYPE,
        ),
        (
            {"type": "value_map", "mapping": {"a": "b"}, "unknown_value": "error"},
            CsvFieldName.MEMO,
        ),
        ({"type": "date_format", "format": "%Y/%m/%d"}, CsvFieldName.TRANSACTION_DATE),
        ({"type": "date_format", "format": "%d.%m.%y"}, CsvFieldName.TRANSACTION_DATE),
        ({"type": "remove_chars", "chars": "円"}, CsvFieldName.AMOUNT),
        (
            {
                "type": "sign_by_column",
                "column": "入出金区分",
                "mapping": {"入金": "INCOME", "出金": "EXPENSE"},
                "unknown_value": "error",
            },
            CsvFieldName.AMOUNT,
        ),
        (
            {"type": "combine_columns", "columns": ["備考"], "separator": " "},
            CsvFieldName.MEMO,
        ),
        ({"type": "combine_columns", "columns": ["a", "b", "c", "d"]}, CsvFieldName.MEMO),
    ],
)
def test_valid_rules(rule: dict[str, Any], field: CsvFieldName) -> None:
    assert check(rule, field).rule == rule


@pytest.mark.parametrize(
    ("rule", "field", "mode"),
    [
        (None, CsvFieldName.MEMO, SIGNED),
        ({}, CsvFieldName.MEMO, SIGNED),
        ({"type": 1}, CsvFieldName.MEMO, SIGNED),
        ({"type": "python_eval", "code": "__import__('os')"}, CsvFieldName.MEMO, SIGNED),
        ({"type": "eval", "expr": "1+1"}, CsvFieldName.MEMO, SIGNED),
        # 未知キー
        ({"type": "remove_chars", "chars": "x", "func": "os.system"}, CsvFieldName.MEMO, SIGNED),
        ({"type": "value_map", "mapping": {"a": "b"}, "default": "x"}, CsvFieldName.MEMO, SIGNED),
        # value_map
        ({"type": "value_map"}, CsvFieldName.MEMO, SIGNED),
        ({"type": "value_map", "mapping": {}}, CsvFieldName.MEMO, SIGNED),
        ({"type": "value_map", "mapping": ["a"]}, CsvFieldName.MEMO, SIGNED),
        ({"type": "value_map", "mapping": {"a": 1}}, CsvFieldName.MEMO, SIGNED),
        (
            {"type": "value_map", "mapping": {"a": "TRANSFERX"}},
            CsvFieldName.TRANSACTION_TYPE,
            SIGNED,
        ),
        (
            {"type": "value_map", "mapping": {"a": "income"}},
            CsvFieldName.TRANSACTION_TYPE,
            SIGNED,
        ),
        (
            {"type": "value_map", "mapping": {"a": "b"}, "unknown_value": "INCOME"},
            CsvFieldName.MEMO,
            SIGNED,
        ),
        (
            {"type": "value_map", "mapping": {"a": "b"}, "unknown_value": None},
            CsvFieldName.MEMO,
            SIGNED,
        ),
        # date_format
        ({"type": "date_format"}, CsvFieldName.TRANSACTION_DATE, SIGNED),
        ({"type": "date_format", "format": ""}, CsvFieldName.TRANSACTION_DATE, SIGNED),
        ({"type": "date_format", "format": 1}, CsvFieldName.TRANSACTION_DATE, SIGNED),
        ({"type": "date_format", "format": "%Y/%m"}, CsvFieldName.TRANSACTION_DATE, SIGNED),
        ({"type": "date_format", "format": "yyyy"}, CsvFieldName.TRANSACTION_DATE, SIGNED),
        ({"type": "date_format", "format": "%Y/%m/%d"}, CsvFieldName.MEMO, SIGNED),
        # remove_chars
        ({"type": "remove_chars"}, CsvFieldName.MEMO, SIGNED),
        ({"type": "remove_chars", "chars": ""}, CsvFieldName.MEMO, SIGNED),
        ({"type": "remove_chars", "chars": ["a"]}, CsvFieldName.MEMO, SIGNED),
        # sign_by_column
        (
            {"type": "sign_by_column", "column": "区分", "mapping": {"a": "INCOME"}},
            CsvFieldName.MEMO,
            SIGNED,
        ),
        (
            {"type": "sign_by_column", "column": "区分", "mapping": {"a": "INCOME"}},
            CsvFieldName.DEBIT_AMOUNT,
            DEBIT_CREDIT,
        ),
        (
            {"type": "sign_by_column", "column": "区分", "mapping": {"a": "INCOME"}},
            CsvFieldName.AMOUNT,
            DEBIT_CREDIT,
        ),
        (
            {"type": "sign_by_column", "column": "区分", "mapping": {"a": "TRANSFER"}},
            CsvFieldName.AMOUNT,
            SIGNED,
        ),
        ({"type": "sign_by_column", "mapping": {"a": "INCOME"}}, CsvFieldName.AMOUNT, SIGNED),
        (
            {"type": "sign_by_column", "column": " ", "mapping": {"a": "INCOME"}},
            CsvFieldName.AMOUNT,
            SIGNED,
        ),
        (
            {"type": "sign_by_column", "column": "列A", "mapping": {"a": "INCOME"}},
            CsvFieldName.AMOUNT,
            SIGNED,
        ),
        ({"type": "sign_by_column", "column": "区分", "mapping": {}}, CsvFieldName.AMOUNT, SIGNED),
        (
            {
                "type": "sign_by_column",
                "column": "区分",
                "mapping": {"a": "INCOME"},
                "unknown_value": "skip",
            },
            CsvFieldName.AMOUNT,
            SIGNED,
        ),
        # combine_columns
        ({"type": "combine_columns", "columns": ["b"]}, CsvFieldName.AMOUNT, SIGNED),
        ({"type": "combine_columns", "columns": ["b"]}, CsvFieldName.TRANSACTION_DATE, SIGNED),
        ({"type": "combine_columns"}, CsvFieldName.MEMO, SIGNED),
        ({"type": "combine_columns", "columns": []}, CsvFieldName.MEMO, SIGNED),
        ({"type": "combine_columns", "columns": "b"}, CsvFieldName.MEMO, SIGNED),
        ({"type": "combine_columns", "columns": ["b", 1]}, CsvFieldName.MEMO, SIGNED),
        ({"type": "combine_columns", "columns": ["b", "b"]}, CsvFieldName.MEMO, SIGNED),
        ({"type": "combine_columns", "columns": list("abcde")}, CsvFieldName.MEMO, SIGNED),
        ({"type": "combine_columns", "columns": ["列A"]}, CsvFieldName.MEMO, SIGNED),
        (
            {"type": "combine_columns", "columns": ["b"], "separator": "123456"},
            CsvFieldName.MEMO,
            SIGNED,
        ),
        ({"type": "combine_columns", "columns": ["b"], "separator": 1}, CsvFieldName.MEMO, SIGNED),
    ],
)
def test_invalid_rules(rule: Any, field: CsvFieldName, mode: CsvAmountMode) -> None:
    with pytest.raises(CsvFormatError):
        check(rule, field, mode)


def test_remove_chars_overlapping_amount_settings_warns_without_rejecting() -> None:
    result = check(
        {"type": "remove_chars", "chars": ",円"},
        CsvFieldName.AMOUNT,
        thousands_separator=",",
        currency_symbols=("円",),
    )
    assert result.rule == {"type": "remove_chars", "chars": ",円"}
    assert len(result.warnings) == 1


def test_remove_chars_without_overlap_has_no_warning() -> None:
    result = check(
        {"type": "remove_chars", "chars": "*"},
        CsvFieldName.AMOUNT,
        thousands_separator=",",
        currency_symbols=("円",),
    )
    assert result.warnings == ()
    memo = check({"type": "remove_chars", "chars": ","}, CsvFieldName.MEMO, thousands_separator=",")
    assert memo.warnings == ()
