"""ダッシュボードのグラフ用figure(辞書形式)を組み立てる純粋関数。

NiceGUIにもplotlyパッケージにも依存しない。Decimal から float への変換は
ここ(描画データの組み立て時)だけで行う。
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date
from typing import Any

from app.components.money_input import format_money
from app.schemas.dashboard import (
    AssetTrend,
    CategoryExpenseItem,
    DashboardSummary,
    MonthlyTotal,
    PeriodPreset,
)

Figure = dict[str, Any]

PERIOD_LABELS: dict[PeriodPreset, str] = {
    PeriodPreset.LAST_3_MONTHS: "直近3か月",
    PeriodPreset.LAST_6_MONTHS: "直近6か月",
    PeriodPreset.LAST_12_MONTHS: "直近12か月",
    PeriodPreset.THIS_YEAR: "今年",
    PeriodPreset.LAST_YEAR: "昨年",
    PeriodPreset.ALL: "全期間",
}

CATEGORY_TOP_N = 10
OTHER_CATEGORY_NAME = "その他"

_INCOME_COLOR = "#16a34a"
_EXPENSE_COLOR = "#dc2626"
_BALANCE_COLOR = "#2563eb"
_ASSET_COLOR = "#0f766e"
_CONFIG: dict[str, Any] = {"displaylogo": False, "responsive": True}


def format_month(value: date) -> str:
    """月ラベル(YYYY-MM)を返す。"""
    return f"{value.year:04d}-{value.month:02d}"


def format_month_jp(value: date) -> str:
    """KPI用の月表示(YYYY年M月)を返す。"""
    return f"{value.year}年{value.month}月"


def _layout(**extra: Any) -> dict[str, Any]:
    layout: dict[str, Any] = {
        "margin": {"l": 70, "r": 20, "t": 20, "b": 50},
        "legend": {"orientation": "h", "y": -0.2},
        "yaxis": {"tickformat": ",", "ticksuffix": " 円"},
        "paper_bgcolor": "rgba(0,0,0,0)",
        "plot_bgcolor": "rgba(0,0,0,0)",
    }
    layout.update(extra)
    return layout


def has_monthly_data(trend: Sequence[MonthlyTotal]) -> bool:
    """収入か支出が1件でもある月が存在するか。"""
    return any(m.income != 0 or m.expense != 0 for m in trend)


def build_monthly_figure(trend: Sequence[MonthlyTotal]) -> Figure | None:
    """月次収支推移(収入・支出の棒と収支の折れ線)。データがなければ None。"""
    if not has_monthly_data(trend):
        return None
    months = [format_month(m.month) for m in trend]
    data: list[dict[str, Any]] = [
        {
            "type": "bar",
            "name": "収入",
            "x": months,
            "y": [float(m.income) for m in trend],
            "marker": {"color": _INCOME_COLOR},
        },
        {
            "type": "bar",
            "name": "支出",
            "x": months,
            "y": [float(m.expense) for m in trend],
            "marker": {"color": _EXPENSE_COLOR},
        },
        {
            "type": "scatter",
            "mode": "lines+markers",
            "name": "収支",
            "x": months,
            "y": [float(m.balance) for m in trend],
            "line": {"color": _BALANCE_COLOR},
        },
    ]
    return {
        "data": data,
        "layout": _layout(barmode="group", xaxis={"type": "category"}),
        "config": dict(_CONFIG),
    }


def limit_category_items(
    items: Sequence[CategoryExpenseItem], top_n: int = CATEGORY_TOP_N
) -> list[tuple[str, float]]:
    """金額の降順で上位 top_n 件を残し、残りは「その他」へまとめる。"""
    ordered = sorted(items, key=lambda i: i.amount, reverse=True)
    head = ordered[:top_n]
    result = [(i.name, float(i.amount)) for i in head]
    rest = ordered[top_n:]
    if rest:
        result.append((OTHER_CATEGORY_NAME, float(sum(i.amount for i in rest))))
    return result


def build_category_figure(items: Sequence[CategoryExpenseItem]) -> Figure | None:
    """カテゴリ別支出の横棒グラフ。件数が多い場合は上位のみ表示する。データがなければ None。"""
    if not items:
        return None
    pairs = limit_category_items(items)
    # 横棒は下から描画されるため、大きい順に上から並ぶよう反転する
    names = [n for n, _ in reversed(pairs)]
    values = [v for _, v in reversed(pairs)]
    return {
        "data": [
            {
                "type": "bar",
                "orientation": "h",
                "x": values,
                "y": names,
                "marker": {"color": _EXPENSE_COLOR},
                "hovertemplate": "%{y}: %{x:,.0f} 円<extra></extra>",
            }
        ],
        "layout": {
            "margin": {"l": 130, "r": 20, "t": 20, "b": 40},
            "height": max(260, 40 * len(pairs) + 80),
            "xaxis": {"tickformat": ",", "ticksuffix": " 円"},
            "yaxis": {"type": "category", "automargin": True},
            "paper_bgcolor": "rgba(0,0,0,0)",
            "plot_bgcolor": "rgba(0,0,0,0)",
        },
        "config": dict(_CONFIG),
    }


def build_asset_figure(trend: AssetTrend) -> Figure | None:
    """月末推計資産の折れ線。点がない、または全て0なら None。"""
    if not trend.points or all(p.estimated_assets == 0 for p in trend.points):
        return None
    return {
        "data": [
            {
                "type": "scatter",
                "mode": "lines+markers",
                "name": "推計総資産(月末)",
                "x": [format_month(p.month) for p in trend.points],
                "y": [float(p.estimated_assets) for p in trend.points],
                "line": {"color": _ASSET_COLOR},
            }
        ],
        "layout": _layout(xaxis={"type": "category"}, showlegend=False),
        "config": dict(_CONFIG),
    }


def kpi_cards(summary: DashboardSummary) -> list[tuple[str, str, str]]:
    """KPIカード(ラベル, 金額文字列, 補足)を返す。当月項目には月表示を添える。"""
    month = format_month_jp(summary.month)
    return [
        ("総資産", format_money(summary.total_assets), "有効口座の現在残高の合計"),
        ("当月収入", format_money(summary.month_income), month),
        ("当月支出", format_money(summary.month_expense), month),
        ("当月収支", format_money(summary.month_balance), month),
    ]
