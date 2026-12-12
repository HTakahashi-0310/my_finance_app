"""normalize_memoのテスト。"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal

import pytest

from app.csv.transformer import normalize_memo
from app.models.enums import CsvAmountMode, CsvFieldName, CsvNegativeFormat, CsvQuotingMode
from app.schemas.csv_format import CsvFormatColumnRead, CsvFormatRead
from app.schemas.csv_preview import CsvPreviewRow
from app.services.csv_preview_service import CsvPreviewService


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (None, ""),
        ("", ""),
        ("   ", ""),
        ("  abc  ", "abc"),
        ("a    b", "a b"),
        ("a\u3000\u3000b", "a b"),
        ("a\tb", "a b"),
        ("a\r\nb\nc", "a b c"),
        ("\u3000 a \t\n b \u3000", "a b"),
        ("\uff21\uff22\uff11\uff12", "\uff21\uff22\uff11\uff12"),
    ],
)
def test_normalize_memo(value: str | None, expected: str) -> None:
    assert normalize_memo(value) == expected


def _col(
    column_id: int,
    name: str,
    field: CsvFieldName,
    rule: dict[str, object] | None = None,
) -> CsvFormatColumnRead:
    return CsvFormatColumnRead(
        id=column_id,
        csv_format_id=1,
        csv_column_name=name,
        field_name=field,
        transform_rule=rule,
        is_required=False,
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
        quote_char='"',
        quoting_mode=CsvQuotingMode.MINIMAL,
        amount_mode=amount_mode,
        thousands_separator=",",
        decimal_separator=".",
        currency_symbols=("¥",),
        negative_format=CsvNegativeFormat.LEADING_MINUS,
    )


def _preview(target: CsvFormatRead, body: str, header: str) -> CsvPreviewRow:
    content = f"{header}\n{body}\n".encode()
    return (
        CsvPreviewService().preview(file_name="s.csv", content=content, csv_format=target).rows[0]
    )


_SIGN_RULE: dict[str, object] = {
    "type": "sign_by_column",
    "column": "kind",
    "mapping": {"in": "INCOME", "out": "EXPENSE"},
}


def _sign_format(*, with_type: bool = False) -> CsvFormatRead:
    columns = [
        _col(1, "date", CsvFieldName.TRANSACTION_DATE),
        _col(2, "amt", CsvFieldName.AMOUNT, _SIGN_RULE),
    ]
    if with_type:
        columns.append(
            _col(
                3,
                "kind",
                CsvFieldName.TRANSACTION_TYPE,
                {"type": "value_map", "mapping": {"in": "INCOME", "out": "EXPENSE"}},
            )
        )
    return _format(tuple(columns))


@pytest.mark.parametrize(
    ("body", "amount", "kind"),
    [
        ("2026-12-01,1000,in", Decimal("1000"), "INCOME"),
        ("2026-12-01,1000,out", Decimal("-1000"), "EXPENSE"),
        ("2026-12-01,-1000,out", Decimal("-1000"), "EXPENSE"),
        ("2026-12-01,1000,  in  ", Decimal("1000"), "INCOME"),
    ],
)
def test_sign_by_column_ok(body: str, amount: Decimal, kind: str) -> None:
    row = _preview(_sign_format(), body, "date,amt,kind")
    assert row.errors == ()
    assert row.amount == amount
    assert row.transaction_type == kind


@pytest.mark.parametrize(
    ("body", "message"),
    [
        ("2026-12-01,1000,other", "対応する取引区分"),
        ("2026-12-01,-1000,in", "負号"),
    ],
)
def test_sign_by_column_errors(body: str, message: str) -> None:
    row = _preview(_sign_format(), body, "date,amt,kind")
    assert any(message in error for error in row.errors)


def test_sign_by_column_missing_reference_column() -> None:
    row = _preview(_sign_format(), "2026-12-01,1000", "date,amt")
    assert any("kind" in error for error in row.errors)


def test_sign_by_column_conflicts_with_transaction_type_column() -> None:
    target = _format(
        (
            _col(1, "date", CsvFieldName.TRANSACTION_DATE),
            _col(2, "amt", CsvFieldName.AMOUNT, _SIGN_RULE),
            _col(
                3,
                "kind2",
                CsvFieldName.TRANSACTION_TYPE,
                {"type": "value_map", "mapping": {"x": "INCOME"}},
            ),
        )
    )
    row = _preview(target, "2026-12-01,1000,out,x", "date,amt,kind,kind2")
    assert row.errors
    assert (
        _preview(_sign_format(with_type=True), "2026-12-01,1000,out", "date,amt,kind").errors == ()
    )


def _memo_format(rule: dict[str, object] | None) -> CsvFormatRead:
    return _format(
        (
            _col(1, "date", CsvFieldName.TRANSACTION_DATE),
            _col(2, "amt", CsvFieldName.AMOUNT),
            _col(3, "m1", CsvFieldName.MEMO, rule),
        )
    )


def test_combine_columns_skips_empty_and_normalizes() -> None:
    target = _memo_format({"type": "combine_columns", "columns": ["m2", "m3"], "separator": "|"})
    row = _preview(target, "2026-12-01,100,a  b,,c", "date,amt,m1,m2,m3")
    assert row.errors == ()
    assert row.memo == "a b|c"


def test_combine_columns_default_separator_is_space() -> None:
    target = _memo_format({"type": "combine_columns", "columns": ["m2"]})
    assert _preview(target, "2026-12-01,100,a,b", "date,amt,m1,m2").memo == "a b"


def test_combine_columns_missing_column_is_row_error() -> None:
    target = _memo_format({"type": "combine_columns", "columns": ["nope"]})
    row = _preview(target, "2026-12-01,100,a", "date,amt,m1")
    assert any("nope" in error for error in row.errors)


def test_date_without_rule_requires_iso() -> None:
    target = _memo_format(None)
    assert _preview(target, "2026-12-01,100,a", "date,amt,m1").transaction_date == "2026-12-01"
    row = _preview(target, "2026/12/01,100,a", "date,amt,m1")
    assert row.transaction_date is None
    assert any("ISO" in error for error in row.errors)


def test_balance_and_currency_are_shown() -> None:
    target = _format(
        (
            _col(1, "date", CsvFieldName.TRANSACTION_DATE),
            _col(2, "amt", CsvFieldName.AMOUNT),
            _col(3, "bal", CsvFieldName.BALANCE),
            _col(4, "cur", CsvFieldName.CURRENCY),
        )
    )
    row = _preview(target, '2026-12-01,100,"¥1,234.5",USD', "date,amt,bal,cur")
    assert row.balance == Decimal("1234.5")
    assert row.currency == "USD"
    bad = _preview(target, "2026-12-01,100,abc,JPY", "date,amt,bal,cur")
    assert any("残高" in error for error in bad.errors)
    empty = _preview(target, "2026-12-01,100,,", "date,amt,bal,cur")
    assert empty.balance is None
    assert empty.errors == ()


@pytest.mark.parametrize(
    ("body", "amount", "kind", "message"),
    [
        ("2026-12-01,100,", Decimal("-100"), "EXPENSE", None),
        ("2026-12-01,,100", Decimal("100"), "INCOME", None),
        ("2026-12-01,100,200", None, None, "両方に値"),
        ("2026-12-01,,", None, None, "両方が空"),
        ("2026-12-01,0,", None, None, "金額0"),
    ],
)
def test_debit_credit_patterns(
    body: str, amount: Decimal | None, kind: str | None, message: str | None
) -> None:
    target = _format(
        (
            _col(1, "date", CsvFieldName.TRANSACTION_DATE),
            _col(2, "out", CsvFieldName.DEBIT_AMOUNT),
            _col(3, "in", CsvFieldName.CREDIT_AMOUNT),
        ),
        CsvAmountMode.DEBIT_CREDIT,
    )
    row = _preview(target, body, "date,out,in")
    if message is None:
        assert row.errors == ()
        assert row.amount == amount
        assert row.transaction_type == kind
    else:
        assert any(message in error for error in row.errors)
