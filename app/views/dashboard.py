"""ダッシュボード画面(/)。KPI・口座別残高・期間別グラフを表示する。"""

from __future__ import annotations

from nicegui import ui

from app.components.money_input import format_money
from app.components.notification import error_message, report_exception
from app.components.page_header import page_header
from app.database import SessionLocal
from app.exceptions import ApplicationError
from app.layout import app_layout
from app.schemas.dashboard import DEFAULT_PERIOD_PRESET, DashboardSummary, PeriodPreset
from app.services.dashboard_service import DashboardService
from app.views.dashboard_model import (
    PERIOD_LABELS,
    build_asset_figure,
    build_category_figure,
    build_monthly_figure,
    format_month_jp,
    kpi_cards,
)

_CARD_CLASSES = "settings-card w-full p-4 gap-2"
_EMPTY_CLASSES = "text-sm text-slate-500 py-6"


def _render_summary(summary: DashboardSummary) -> None:
    with ui.row().classes("w-full gap-4 no-wrap"):
        for label, amount, note in kpi_cards(summary):
            with ui.card().classes("settings-card flex-1 p-4 gap-1"):
                ui.label(label).classes("text-xs font-bold text-slate-500")
                ui.label(amount).classes("text-2xl font-bold")
                ui.label(note).classes("text-xs text-slate-400")

    with ui.card().classes(_CARD_CLASSES):
        ui.label("口座別残高(現在値)").classes("text-lg font-bold")
        if not summary.account_balances:
            ui.label("有効な口座がありません。口座管理から登録してください。").classes(
                _EMPTY_CLASSES
            )
            return
        rows = [
            {
                "name": a.name,
                "owner": a.owner_name,
                "type": a.account_type_name,
                "balance": format_money(a.balance),
            }
            for a in summary.account_balances
        ]
        columns = [
            {"name": "name", "label": "口座名", "field": "name", "align": "left"},
            {"name": "owner", "label": "名義", "field": "owner", "align": "left"},
            {"name": "type", "label": "口座種", "field": "type", "align": "left"},
            {"name": "balance", "label": "残高", "field": "balance", "align": "right"},
        ]
        ui.table(columns=columns, rows=rows, row_key="name").props("flat dense").classes("w-full")


def _render_charts(service: DashboardService, preset: PeriodPreset) -> None:
    period = service.resolve_period(preset)
    monthly = build_monthly_figure(service.get_monthly_trend(period))
    category = build_category_figure(service.get_category_expenses(period))
    asset_trend = service.get_asset_trend(period)
    asset = build_asset_figure(asset_trend)

    with ui.card().classes(_CARD_CLASSES):
        ui.label("月次収支推移").classes("text-lg font-bold")
        if monthly is None:
            ui.label("この期間に収入・支出の明細がありません。").classes(_EMPTY_CLASSES)
        else:
            ui.plotly(monthly).classes("w-full h-80")

    with ui.card().classes(_CARD_CLASSES):
        ui.label("カテゴリ別支出").classes("text-lg font-bold")
        ui.label("最上位カテゴリ単位の合計です。振替は含みません。").classes(
            "text-xs text-slate-500"
        )
        if category is None:
            ui.label("この期間に支出の明細がありません。").classes(_EMPTY_CLASSES)
        else:
            ui.plotly(category).classes("w-full")

    with ui.card().classes(_CARD_CLASSES):
        ui.label("推計資産推移(月末)").classes("text-lg font-bold")
        if asset_trend.is_estimate:
            ui.label(asset_trend.note).classes("text-xs text-amber-700")
        if asset is None:
            ui.label("推計できる資産データがありません。").classes(_EMPTY_CLASSES)
        else:
            ui.plotly(asset).classes("w-full h-80")


def register_dashboard_page() -> None:
    """ダッシュボードのページルートを登録する。"""

    @ui.page("/", title="ダッシュボード | 口座管理アプリ", language="ja")
    def dashboard_page() -> None:
        service = DashboardService(SessionLocal)

        with app_layout(active_path="/"):
            page_header("ダッシュボード", "現在の残高と期間ごとの収支・資産推移を確認します。")
            summary_container = ui.column().classes("w-full gap-4")
            with ui.row().classes("w-full items-center gap-3"):
                ui.label("グラフの期間").classes("text-sm font-bold")
                period_select = ui.select(
                    options={p.value: PERIOD_LABELS[p] for p in PeriodPreset},
                    value=DEFAULT_PERIOD_PRESET.value,
                ).props("outlined dense")
                ui.label("KPIと口座別残高は期間の影響を受けません。").classes(
                    "text-xs text-slate-500"
                )
            chart_container = ui.column().classes("w-full gap-4")

        def load_summary() -> None:
            summary_container.clear()
            with summary_container:
                try:
                    summary = service.get_summary()
                    ui.label(f"当月: {format_month_jp(summary.month)}").classes(
                        "text-xs text-slate-500"
                    )
                    _render_summary(summary)
                except Exception as error:
                    report_exception(error, "ダッシュボードの集計取得")
                    _render_error(error)

        def load_charts() -> None:
            chart_container.clear()
            with chart_container:
                try:
                    _render_charts(service, PeriodPreset(period_select.value))
                except Exception as error:
                    report_exception(error, "ダッシュボードのグラフ取得")
                    _render_error(error)

        period_select.on_value_change(lambda _event: load_charts())
        load_summary()
        load_charts()


def _render_error(error: Exception) -> None:
    ui.label(error_message(error)).classes("text-sm text-red-600 py-4")
    if not isinstance(error, ApplicationError):
        ui.label("画面を再読み込みしてください。").classes("text-xs text-slate-500")
