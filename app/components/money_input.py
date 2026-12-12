"""金額入力コンポーネント。

文字列からDecimalへの変換は NiceGUI に依存しない純粋関数 `parse_money` が担い、
float は一切経由しない。符号は利用者が絶対額を入力し、Service側で区分から決める
使い方を主に想定する(その場合は `MoneySign.POSITIVE`)。
"""

from __future__ import annotations

import re
import unicodedata
from decimal import Decimal, InvalidOperation
from enum import StrEnum

from nicegui import ui

from app.exceptions import ValidationError

MAX_INTEGER_DIGITS = 13
MAX_FRACTION_DIGITS = 2
_QUANT = Decimal("0.01")
_MINUS_CHARS = "\u2212\u2010\u2011\u2012\u2013\u2014\u2015\u30fc"
_MINUS_TABLE = {ord(ch): "-" for ch in _MINUS_CHARS}
_STRIP_TABLE = {ord(ch): None for ch in " \t\u3000\u00a5円"}
_NUMBER_RE = re.compile(r"^([+-]?)([0-9]+)(?:\.([0-9]+))?$")


class MoneySign(StrEnum):
    """入力値に許可する符号。0の可否は `allow_zero` で別に制御する。"""

    ANY = "any"
    POSITIVE = "positive"  # 0以上(絶対額入力)。マイナス記号は不可。
    NEGATIVE = "negative"  # 0以下。0以外はマイナス記号が必須。


def _normalize_text(text: str) -> str:
    # NFKCで全角数字・全角カンマ・全角ピリオド・全角プラスを半角化する。
    normalized = unicodedata.normalize("NFKC", text).translate(_MINUS_TABLE)
    return normalized.translate(_STRIP_TABLE)


def parse_money(
    text: str | None,
    *,
    allow_zero: bool = False,
    sign: MoneySign = MoneySign.ANY,
    required: bool = True,
    label: str = "金額",
) -> Decimal | None:
    """入力文字列をDecimal(NUMERIC(15,2)範囲)へ変換する。

    小数第3位以下がある入力は丸めずにエラーとする。空入力は `required` が
    真ならエラー、偽なら None を返す。
    """
    normalized = _normalize_text(text or "")
    if not normalized:
        if required:
            raise ValidationError(f"{label}を入力してください。")
        return None

    integer_part, dot, fraction_part = normalized.partition(".")
    if "," in fraction_part:
        raise ValidationError(f"{label}の形式が正しくありません。")
    match = _NUMBER_RE.fullmatch(integer_part.replace(",", "") + dot + fraction_part)
    if match is None:
        raise ValidationError(f"{label}は数値で入力してください。")
    sign_char, int_digits, frac_digits = match.groups()
    frac_digits = frac_digits or ""

    if len(frac_digits.rstrip("0")) > MAX_FRACTION_DIGITS:
        raise ValidationError(f"{label}の小数部は{MAX_FRACTION_DIGITS}桁までです。")
    if len(int_digits.lstrip("0")) > MAX_INTEGER_DIGITS:
        raise ValidationError(f"{label}の整数部は{MAX_INTEGER_DIGITS}桁までです。")

    try:
        value = Decimal(f"{int_digits}.{frac_digits or '0'}").quantize(_QUANT)
    except InvalidOperation as exc:  # pragma: no cover - 正規表現で防止済み
        raise ValidationError(f"{label}は数値で入力してください。") from exc
    if sign_char == "-" and value != 0:
        value = -value

    if value == 0:
        if not allow_zero:
            raise ValidationError(f"{label}は0以外を入力してください。")
        return value
    if sign is MoneySign.POSITIVE and value < 0:
        raise ValidationError(f"{label}は正の数で入力してください。")
    if sign is MoneySign.NEGATIVE and value > 0:
        raise ValidationError(f"{label}は負の数で入力してください。")
    return value


def format_money(value: Decimal | None) -> str:
    """Decimalを桁区切り付き(小数2桁固定)の文字列にする。Noneは空文字。"""
    if value is None:
        return ""
    return f"{value.quantize(_QUANT):,.2f}"


class MoneyInput:
    """フォーカスが外れたときに検証・整形する金額入力欄(ui.input のラッパ)。"""

    def __init__(
        self,
        label: str = "金額",
        *,
        value: Decimal | None = None,
        allow_zero: bool = False,
        sign: MoneySign = MoneySign.ANY,
        required: bool = True,
    ) -> None:
        self._label = label
        self._allow_zero = allow_zero
        self._sign = sign
        self._required = required
        self.input = ui.input(label=label, value=format_money(value))
        self.input.props("inputmode=decimal")
        self.input.on("blur", self._on_blur)

    def _parse(self) -> Decimal | None:
        return parse_money(
            self.input.value,
            allow_zero=self._allow_zero,
            sign=self._sign,
            required=self._required,
            label=self._label,
        )

    def _on_blur(self, _event: object = None) -> None:
        self.validate()

    def validate(self) -> bool:
        """検証してエラー表示を更新する。正常なら桁区切りに整形する。"""
        try:
            parsed = self._parse()
        except ValidationError as exc:
            self.input.props(f'error error-message="{exc}"')
            return False
        self.input.props(remove="error error-message")
        self.input.value = format_money(parsed)
        return True

    def get_value(self) -> Decimal | None:
        """Decimal値を返す。不正なら ValidationError を送出する。"""
        return self._parse()

    def set_value(self, value: Decimal | None) -> None:
        self.input.value = format_money(value)
        self.input.props(remove="error error-message")

    def set_enabled(self, enabled: bool) -> None:
        self.input.set_enabled(enabled)
