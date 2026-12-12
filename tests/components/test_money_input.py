from decimal import Decimal

import pytest

from app.components.money_input import MoneySign, format_money, parse_money
from app.exceptions import ValidationError


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("1,234.50", "1234.50"),
        ("1234", "1234.00"),
        ("\uff11\uff0c\uff12\uff13\uff14\uff0e\uff15\uff10", "1234.50"),
        ("\u30001,000円 ", "1000.00"),
        ("\uffe51,000", "1000.00"),
        ("1.500", "1.50"),
        ("-\uff11\uff0c\uff10\uff10\uff10", "-1000.00"),
        ("\u22125", "-5.00"),
        ("+7", "7.00"),
        ("9999999999999.99", "9999999999999.99"),
        ("0001", "1.00"),
    ],
)
def test_parse_ok(text: str, expected: str) -> None:
    result = parse_money(text)
    assert result == Decimal(expected)
    assert isinstance(result, Decimal)


def test_no_float_precision_loss() -> None:
    assert parse_money("0.10") + parse_money("0.20") == Decimal("0.30")  # type: ignore[operator]


@pytest.mark.parametrize("text", [None, "", "  ", "\u3000"])
def test_empty(text: str | None) -> None:
    with pytest.raises(ValidationError):
        parse_money(text)
    assert parse_money(text, required=False) is None


@pytest.mark.parametrize(
    "text",
    [
        "10000000000000",
        "-10000000000000",
        "\uff11\uff10\uff10\uff10\uff10\uff10\uff10\uff10\uff10\uff10\uff10\uff10\uff10\uff10",
    ],
)
def test_integer_overflow(text: str) -> None:
    with pytest.raises(ValidationError, match="整数部"):
        parse_money(text)


@pytest.mark.parametrize("text", ["1.001", "0.005", "1.234"])
def test_fraction_overflow_not_rounded(text: str) -> None:
    with pytest.raises(ValidationError, match="小数部"):
        parse_money(text)


@pytest.mark.parametrize(
    "text", ["abc", "1,2,x", "1.2.3", ".5", "5.", "--1", "1-", "1e3", "1.0,0", "NaN", "-"]
)
def test_invalid(text: str) -> None:
    with pytest.raises(ValidationError):
        parse_money(text)


def test_zero_policy() -> None:
    for text in ("0", "0.00", "-0", "\uff10"):
        with pytest.raises(ValidationError, match="0以外"):
            parse_money(text)
        assert parse_money(text, allow_zero=True) == Decimal("0.00")
    assert str(parse_money("-0", allow_zero=True)) == "0.00"


def test_sign_control() -> None:
    assert parse_money("5", sign=MoneySign.POSITIVE) == Decimal("5.00")
    with pytest.raises(ValidationError, match="正"):
        parse_money("-5", sign=MoneySign.POSITIVE)
    assert parse_money("-5", sign=MoneySign.NEGATIVE) == Decimal("-5.00")
    with pytest.raises(ValidationError, match="負"):
        parse_money("5", sign=MoneySign.NEGATIVE)
    assert parse_money("-5", sign=MoneySign.ANY) == Decimal("-5.00")
    assert parse_money("0", allow_zero=True, sign=MoneySign.POSITIVE) == 0
    assert parse_money("0", allow_zero=True, sign=MoneySign.NEGATIVE) == 0


def test_label_in_message() -> None:
    with pytest.raises(ValidationError, match="残高"):
        parse_money("", label="残高")


def test_format_money() -> None:
    assert format_money(Decimal("1234.5")) == "1,234.50"
    assert format_money(Decimal("-1234567")) == "-1,234,567.00"
    assert format_money(Decimal("0")) == "0.00"
    assert format_money(None) == ""


@pytest.mark.parametrize("text", ["0.01", "-1,234.50", "9,999,999,999,999.99", "0.00"])
def test_roundtrip(text: str) -> None:
    value = parse_money(text, allow_zero=True)
    assert value is not None
    assert format_money(value) == (text if text != "0.00" else "0.00")
    assert parse_money(format_money(value), allow_zero=True) == value
