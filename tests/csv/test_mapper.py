"""app.csv.mapper の単体テスト。"""

from __future__ import annotations

from datetime import datetime
from typing import Any

import pytest

from app.csv.mapper import (
    build_row_source,
    extract_raw_fields,
    field_mappings,
    find_duplicate_headers,
    referenced_columns,
    required_fields,
    resolve_columns,
)
from app.exceptions import CsvFormatError
from app.models.enums import CsvAmountMode, CsvFieldName
from app.schemas.csv_format import CsvFormatColumnRead, CsvFormatRead

F = CsvFieldName


def _col(
    name: str,
    field: CsvFieldName,
    *,
    required: bool = False,
    rule: dict[str, Any] | None = None,
    column_id: int = 1,
) -> CsvFormatColumnRead:
    return CsvFormatColumnRead(
        id=column_id,
        csv_format_id=1,
        csv_column_name=name,
        field_name=field,
        transform_rule=rule,
        is_required=required,
        sort_order=column_id,
    )


def _format(
    columns: tuple[CsvFormatColumnRead, ...],
    amount_mode: CsvAmountMode = CsvAmountMode.SIGNED_SINGLE,
) -> CsvFormatRead:
    now = datetime.now()
    return CsvFormatRead(
        id=1,
        name="t",
        description=None,
        header_row_no=0,
        delimiter=",",
        encoding="UTF-8",
        is_active=True,
        created_at=now,
        updated_at=now,
        columns=columns,
        amount_mode=amount_mode,
    )


def test_exact_match_has_nothing_missing_or_unmapped() -> None:
    fmt = _format((_col("日付", F.TRANSACTION_DATE, required=True), _col("金額", F.AMOUNT)))
    result = resolve_columns(("日付", "金額"), fmt)
    assert result.missing_required == ()
    assert result.missing_optional == ()
    assert result.unmapped_headers == ()
    assert result.missing_references == ()


def test_missing_required_and_optional_are_distinguished() -> None:
    fmt = _format(
        (
            _col("日付", F.TRANSACTION_DATE, required=True),
            _col("金額", F.AMOUNT, required=True),
            _col("摘要", F.MEMO),
        )
    )
    result = resolve_columns(("日付",), fmt)
    assert result.missing_required == ("金額",)
    assert result.missing_optional == ("摘要",)


def test_extra_columns_are_reported_as_unmapped_in_csv_order() -> None:
    fmt = _format((_col("日付", F.TRANSACTION_DATE), _col("金額", F.AMOUNT)))
    result = resolve_columns(("備考2", "日付", "金額", "備考1", ""), fmt)
    assert result.unmapped_headers == ("備考2", "備考1")


def test_same_csv_column_may_map_to_multiple_fields() -> None:
    fmt = _format((_col("摘要", F.MEMO), _col("摘要", F.TRANSACTION_TYPE, column_id=2)))
    assert resolve_columns(("摘要",), fmt).unmapped_headers == ()
    raw = extract_raw_fields({"摘要": "x"}, field_mappings(fmt))
    assert raw == {F.MEMO: "x", F.TRANSACTION_TYPE: "x"}


def test_debit_credit_does_not_define_amount() -> None:
    assert required_fields(CsvAmountMode.DEBIT_CREDIT) == {
        F.TRANSACTION_DATE,
        F.DEBIT_AMOUNT,
        F.CREDIT_AMOUNT,
    }
    assert F.AMOUNT not in required_fields(CsvAmountMode.DEBIT_CREDIT)
    assert required_fields(CsvAmountMode.SIGNED_SINGLE) == {F.TRANSACTION_DATE, F.AMOUNT}


def test_extract_raw_fields_returns_unconverted_values_and_blank_for_missing() -> None:
    fmt = _format(
        (_col("日付", F.TRANSACTION_DATE), _col("金額", F.AMOUNT), _col("残高", F.BALANCE))
    )
    source = build_row_source(("日付", "金額"), ["2026/01/01", "-1,000"])
    raw = extract_raw_fields(source, field_mappings(fmt))
    assert raw == {F.TRANSACTION_DATE: "2026/01/01", F.AMOUNT: "-1,000", F.BALANCE: ""}


def test_duplicate_headers_are_detected_and_rejected() -> None:
    assert find_duplicate_headers(("a", "b", "a", "", "")) == ("a",)
    with pytest.raises(CsvFormatError, match="重複"):
        build_row_source(("a", "b", "a"), ["1", "2", "3"])


def test_build_row_source_pads_short_rows_and_drops_extra_values() -> None:
    assert build_row_source(("a", "b", "c"), ["1"]) == {"a": "1", "b": "", "c": ""}
    assert build_row_source(("a",), ["1", "2"]) == {"a": "1"}


def test_build_row_source_skips_unnamed_columns() -> None:
    assert build_row_source(("a", "", ""), ["1", "2", "3"]) == {"a": "1"}


def test_referenced_columns_for_sign_by_column_and_combine_columns() -> None:
    sign = _col(
        "金額",
        F.AMOUNT,
        rule={"type": "sign_by_column", "column": " 区分 ", "mapping": {"入": "INCOME"}},
    )
    combine = _col("摘要1", F.MEMO, rule={"type": "combine_columns", "columns": ["摘要2", "摘要3"]})
    assert referenced_columns(sign) == ("区分",)
    assert referenced_columns(combine) == ("摘要2", "摘要3")
    assert referenced_columns(_col("日付", F.TRANSACTION_DATE)) == ()
    assert referenced_columns(_col("摘要", F.MEMO, rule={"type": "remove_chars"})) == ()


def test_missing_references_are_detected() -> None:
    fmt = _format(
        (
            _col(
                "金額",
                F.AMOUNT,
                rule={"type": "sign_by_column", "column": "区分", "mapping": {}},
            ),
            _col("摘要1", F.MEMO, rule={"type": "combine_columns", "columns": ["摘要2"]}),
        )
    )
    result = resolve_columns(("金額", "摘要1"), fmt)
    assert result.missing_references == ("区分", "摘要2")
    # 参照されるだけの列は未マップ列として扱う(マッピング定義に無いため)。
    ok = resolve_columns(("金額", "摘要1", "区分", "摘要2"), fmt)
    assert ok.missing_references == ()
    assert ok.unmapped_headers == ("区分", "摘要2")


def test_referenced_columns_are_available_in_row_source() -> None:
    headers = ("金額", "区分", "摘要1", "摘要2")
    source = build_row_source(headers, ["100", "入", "a", "b"])
    assert source["区分"] == "入"
    assert source["摘要2"] == "b"
