"""app.csv.validator の単体テスト。"""

from __future__ import annotations

import pytest

from app.config import CSV_IMPORT_MAX_BYTES, CSV_IMPORT_MAX_ROWS
from app.csv.validator import (
    extract_headers,
    validate_amount_mapping,
    validate_file_size,
    validate_headers,
    validate_import_headers,
    validate_row_count,
)
from app.exceptions import CsvFormatError
from app.models.enums import CsvAmountMode, CsvFieldName
from app.schemas.csv_format import CsvFormatRead
from tests.csv._builders import col, debit_credit_format, fmt, single_format

F = CsvFieldName


def test_import_limits_follow_decision_q7() -> None:
    assert CSV_IMPORT_MAX_BYTES == 5 * 1024 * 1024
    assert CSV_IMPORT_MAX_ROWS == 5000


def test_file_size_boundary() -> None:
    validate_file_size(b"x" * CSV_IMPORT_MAX_BYTES)
    with pytest.raises(CsvFormatError, match="5MB"):
        validate_file_size(b"x" * (CSV_IMPORT_MAX_BYTES + 1))


def test_file_size_custom_limit_message_and_empty() -> None:
    validate_file_size(b"abc", max_bytes=3)
    with pytest.raises(CsvFormatError, match="1MB"):
        validate_file_size(b"a" * (1024 * 1024 + 1), max_bytes=1024 * 1024)
    with pytest.raises(CsvFormatError, match="空"):
        validate_file_size(b"")


def test_file_size_uses_byte_length_not_characters() -> None:
    # 全角1文字は3バイト。文字数ではなくバイト長で判定する。
    content = "\u3042".encode()
    validate_file_size(content, max_bytes=3)
    with pytest.raises(CsvFormatError):
        validate_file_size(content, max_bytes=2)


def _rows(count: int, header_row_no: int = 0) -> list[list[str]]:
    return [["pre"]] * header_row_no + [["date", "amt"]] + [["2026-12-01", "1"]] * count


def test_row_count_boundary() -> None:
    assert validate_row_count(_rows(CSV_IMPORT_MAX_ROWS), 0) == CSV_IMPORT_MAX_ROWS
    with pytest.raises(CsvFormatError, match="5000行"):
        validate_row_count(_rows(CSV_IMPORT_MAX_ROWS + 1), 0)


def test_row_count_ignores_header_blank_rows_and_preamble() -> None:
    rows = [*_rows(3, header_row_no=2), [""], ["", " "], []]
    assert validate_row_count(rows, 2, max_rows=3) == 3
    with pytest.raises(CsvFormatError):
        validate_row_count(rows, 2, max_rows=2)


def test_extract_headers_ok_and_strips() -> None:
    assert extract_headers([[" date ", "amt"]], 0) == ("date", "amt")
    assert extract_headers([["junk"], ["date", "amt"]], 1) == ("date", "amt")


def test_extract_headers_missing_or_blank() -> None:
    with pytest.raises(CsvFormatError, match="ヘッダー行"):
        extract_headers([], 0)
    with pytest.raises(CsvFormatError, match="ヘッダー行"):
        extract_headers([["a"]], 1)
    with pytest.raises(CsvFormatError, match="ヘッダー行が空"):
        extract_headers([["", " "]], 0)


def test_valid_mappings_pass() -> None:
    validate_amount_mapping(single_format())
    validate_amount_mapping(debit_credit_format())


def test_signed_single_without_amount() -> None:
    target = fmt((col("date", F.TRANSACTION_DATE),))
    with pytest.raises(CsvFormatError, match="amount"):
        validate_amount_mapping(target)


def test_signed_single_rejects_debit_credit_fields() -> None:
    target = fmt(
        (
            col("date", F.TRANSACTION_DATE, column_id=1),
            col("amt", F.AMOUNT, column_id=2),
            col("out", F.DEBIT_AMOUNT, column_id=3),
        )
    )
    with pytest.raises(CsvFormatError, match="debit_amount"):
        validate_amount_mapping(target)


@pytest.mark.parametrize("missing", [F.DEBIT_AMOUNT, F.CREDIT_AMOUNT])
def test_debit_credit_missing_one_side(missing: F) -> None:
    kept = {F.DEBIT_AMOUNT, F.CREDIT_AMOUNT} - {missing}
    columns = [col("date", F.TRANSACTION_DATE, column_id=1)]
    columns += [col(f.value, f, column_id=2 + i) for i, f in enumerate(sorted(kept))]
    target = fmt(tuple(columns), amount_mode=CsvAmountMode.DEBIT_CREDIT)
    with pytest.raises(CsvFormatError, match=missing.value):
        validate_amount_mapping(target)


def test_debit_credit_with_amount_defined() -> None:
    base = debit_credit_format()
    target = fmt(
        (*base.columns, col("amt", F.AMOUNT, column_id=9)),
        amount_mode=CsvAmountMode.DEBIT_CREDIT,
    )
    with pytest.raises(CsvFormatError, match="amount"):
        validate_amount_mapping(target)


def test_missing_date_mapping() -> None:
    target = fmt((col("amt", F.AMOUNT),))
    with pytest.raises(CsvFormatError, match="transaction_date"):
        validate_amount_mapping(target)


def test_validate_headers_checks_amount_mapping() -> None:
    target = fmt((col("date", F.TRANSACTION_DATE),))
    with pytest.raises(CsvFormatError, match="amount"):
        validate_headers(("date",), target)


def test_validate_headers_empty_and_duplicate() -> None:
    with pytest.raises(CsvFormatError, match="空"):
        validate_headers((), single_format())
    with pytest.raises(CsvFormatError, match="空"):
        validate_headers(("", " "), single_format())
    with pytest.raises(CsvFormatError, match=r"重複.*amt"):
        validate_headers(("date", "amt", "amt"), single_format())


def test_required_columns_missing() -> None:
    with pytest.raises(CsvFormatError, match=r"必須CSV列が不足.*amt"):
        validate_headers(("date", "memo"), single_format())
    validate_headers(("date", "amt", "extra"), single_format())


def test_optional_missing_column_is_allowed() -> None:
    target = fmt(
        (
            col("date", F.TRANSACTION_DATE, column_id=1),
            col("amt", F.AMOUNT, column_id=2),
            col("memo", F.MEMO, required=False, column_id=3),
        )
    )
    validate_headers(("date", "amt"), target)


def _sign_format() -> CsvFormatRead:
    rule = {"type": "sign_by_column", "column": "kind", "mapping": {"a": "INCOME"}}
    return fmt(
        (
            col("date", F.TRANSACTION_DATE, column_id=1),
            col("amt", F.AMOUNT, rule=rule, column_id=2),
        )
    )


def test_import_headers_reject_missing_sign_reference() -> None:
    target = _sign_format()
    with pytest.raises(CsvFormatError, match=r"参照.*kind"):
        validate_import_headers(("date", "amt"), target)
    validate_import_headers(("date", "amt", "kind"), target)


def test_import_headers_reject_missing_combine_reference() -> None:
    rule = {"type": "combine_columns", "columns": ["m2", "m3"]}
    target = fmt(
        (
            col("date", F.TRANSACTION_DATE, column_id=1),
            col("amt", F.AMOUNT, column_id=2),
            col("m1", F.MEMO, required=False, rule=rule, column_id=3),
        )
    )
    with pytest.raises(CsvFormatError, match="m2, m3"):
        validate_import_headers(("date", "amt", "m1"), target)
    validate_import_headers(("date", "amt", "m1", "m2", "m3"), target)
