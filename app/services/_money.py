"""金額検証の共通ヘルパ。NUMERIC(15,2) に収まるDecimalだけを受け付ける。"""

from __future__ import annotations

from decimal import Decimal

from app.exceptions import ValidationError

MAX_MONEY = Decimal("9999999999999.99")
MIN_MONEY = -MAX_MONEY
_CENT = Decimal("0.01")


def normalize_money(value: Decimal, label: str) -> Decimal:
    """金額を検証し、小数2桁のDecimalへ正規化して返す。

    float・bool・非有限値・小数3桁以上・NUMERIC(15,2)範囲外は ValidationError。
    label はエラー文言に使う項目名(例: 残高、金額)。
    """
    if not isinstance(value, Decimal):
        raise ValidationError(f"{label}は数値(Decimal)で指定してください。")
    if not value.is_finite():
        raise ValidationError(f"{label}に有効な数値を入力してください。")
    quantized = value.quantize(_CENT)
    if quantized != value:
        raise ValidationError(f"{label}は小数第2位までで入力してください。")
    if not MIN_MONEY <= quantized <= MAX_MONEY:
        raise ValidationError(f"{label}が扱える範囲を超えています。")
    return quantized
