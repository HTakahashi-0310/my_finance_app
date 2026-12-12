"""ダッシュボード画面の純粋ロジック(figure組み立て)とimportのテスト。"""

from __future__ import annotations

import json
from datetime import date
from decimal import Decimal

from app.schemas.dashboard import (
    ASSET_TREND_NOTE,
    AssetTrend,
    AssetTrendPoint,
    CategoryExpenseItem,
    DashboardSummary,
    MonthlyTotal,
    PeriodPreset,
)
from app.views import dashboard
from app.views.dashboard_model import (
    CATEGORY_TOP_N,
    OTHER_CATEGORY_NAME,
    PERIOD_LABELS,
    build_asset_figure,
    build_category_figure,
    build_monthly_figure,
    format_month,
    kpi_cards,
    limit_category_items,
)


def _month(m: int, income: str, expense: str) -> MonthlyTotal:
    i, e = Decimal(income), Decimal(expense)
    return MonthlyTotal(month=date(2026, m, 1), income=i, expense=e, balance=i - e)


def test_register_dashboard_page_is_callable() -> None:
    assert callable(dashboard.register_dashboard_page)


def test_period_labels_cover_all_presets() -> None:
    assert set(PERIOD_LABELS) == set(PeriodPreset)


def test_monthly_figure_converts_decimal_to_float_and_is_json_serializable() -> None:
    fig = build_monthly_figure([_month(1, "1000.50", "300"), _month(2, "0", "0")])
    assert fig is not None
    assert fig["data"][0]["y"] == [1000.5, 0.0]
    assert fig["data"][1]["y"] == [300.0, 0.0]
    assert fig["data"][2]["y"] == [700.5, 0.0]
    assert fig["data"][0]["x"] == ["2026-01", "2026-02"]
    assert all(isinstance(v, float) for v in fig["data"][0]["y"])
    json.dumps(fig)


def test_monthly_figure_empty_returns_none() -> None:
    assert build_monthly_figure([]) is None
    assert build_monthly_figure([_month(1, "0", "0")]) is None


def test_category_figure_empty_returns_none() -> None:
    assert build_category_figure([]) is None


def test_category_items_are_limited_with_other() -> None:
    items = [
        CategoryExpenseItem(category_id=i, name=f"c{i}", amount=Decimal(i)) for i in range(1, 15)
    ]
    pairs = limit_category_items(items)
    assert len(pairs) == CATEGORY_TOP_N + 1
    assert pairs[0] == ("c14", 14.0)
    assert pairs[-1] == (OTHER_CATEGORY_NAME, float(sum(range(1, 5))))


def test_category_figure_orders_largest_on_top() -> None:
    fig = build_category_figure(
        [
            CategoryExpenseItem(1, "小", Decimal("10")),
            CategoryExpenseItem(None, "未分類", Decimal("99.5")),
        ]
    )
    assert fig is not None
    assert fig["data"][0]["y"] == ["小", "未分類"]
    assert fig["data"][0]["x"] == [10.0, 99.5]
    json.dumps(fig)


def test_asset_figure_empty_and_zero_return_none() -> None:
    assert build_asset_figure(AssetTrend((), True, ASSET_TREND_NOTE)) is None
    zero = AssetTrendPoint(date(2026, 1, 1), date(2026, 1, 31), Decimal("0"))
    assert build_asset_figure(AssetTrend((zero,), True, ASSET_TREND_NOTE)) is None


def test_asset_figure_points() -> None:
    points = (
        AssetTrendPoint(date(2026, 1, 1), date(2026, 1, 31), Decimal("100.25")),
        AssetTrendPoint(date(2026, 2, 1), date(2026, 2, 28), Decimal("200")),
    )
    fig = build_asset_figure(AssetTrend(points, True, ASSET_TREND_NOTE))
    assert fig is not None
    assert fig["data"][0]["y"] == [100.25, 200.0]
    assert fig["data"][0]["x"] == ["2026-01", "2026-02"]
    json.dumps(fig)


def test_asset_trend_note_mentions_estimate() -> None:
    assert "登録明細からの推計" in ASSET_TREND_NOTE


def test_kpi_cards_show_month_and_formatted_amounts() -> None:
    summary = DashboardSummary(
        month=date(2026, 12, 1),
        total_assets=Decimal("15000"),
        month_income=Decimal("3000"),
        month_expense=Decimal("500"),
        month_balance=Decimal("2500"),
        account_balances=(),
    )
    cards = kpi_cards(summary)
    assert [c[0] for c in cards] == ["総資産", "当月収入", "当月支出", "当月収支"]
    assert cards[0][1] == "15,000.00"
    assert cards[1][2] == "2026年12月"
    assert format_month(date(2026, 3, 1)) == "2026-03"
