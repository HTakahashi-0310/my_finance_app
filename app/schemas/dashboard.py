"""ダッシュボード集計で使用するDTO。"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from enum import StrEnum


class PeriodPreset(StrEnum):
    """期間フィルターの選択肢。"""

    LAST_3_MONTHS = "LAST_3_MONTHS"
    LAST_6_MONTHS = "LAST_6_MONTHS"
    LAST_12_MONTHS = "LAST_12_MONTHS"
    THIS_YEAR = "THIS_YEAR"
    LAST_YEAR = "LAST_YEAR"
    ALL = "ALL"


DEFAULT_PERIOD_PRESET = PeriodPreset.LAST_12_MONTHS

ASSET_TREND_NOTE = (
    "登録明細からの推計です。現在の口座残高から、各月末より後の明細を差し引いて算出しています。"
    "残高を手動更新した場合や、無効口座との振替がある場合は、実際の資産額との差が出ることがあります。"
)


@dataclass(frozen=True, slots=True)
class MonthRange:
    """月単位の期間。start・end はいずれもその月の1日で、両端を含む。"""

    start: date
    end: date


@dataclass(frozen=True, slots=True)
class AccountBalanceItem:
    """口座別の現在残高。"""

    account_id: int
    name: str
    account_type_name: str
    owner_name: str
    balance: Decimal


@dataclass(frozen=True, slots=True)
class DashboardSummary:
    """KPIと口座別残高。当月は today の属する月。"""

    month: date
    total_assets: Decimal
    month_income: Decimal
    month_expense: Decimal
    month_balance: Decimal
    account_balances: tuple[AccountBalanceItem, ...]


@dataclass(frozen=True, slots=True)
class MonthlyTotal:
    """月次の収支。expense は絶対額、balance は income - expense。"""

    month: date
    income: Decimal
    expense: Decimal
    balance: Decimal


@dataclass(frozen=True, slots=True)
class CategoryExpenseItem:
    """最上位カテゴリ単位の支出合計(絶対額)。category_id が None は未分類。"""

    category_id: int | None
    name: str
    amount: Decimal


@dataclass(frozen=True, slots=True)
class AssetTrendPoint:
    """月末時点の推計総資産。"""

    month: date
    month_end: date
    estimated_assets: Decimal


@dataclass(frozen=True, slots=True)
class AssetTrend:
    """推計資産推移。履歴は保持せず登録明細から逆算した推計であることを示す。"""

    points: tuple[AssetTrendPoint, ...]
    is_estimate: bool
    note: str
