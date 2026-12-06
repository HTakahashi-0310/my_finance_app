"""設定トップ画面。"""

from __future__ import annotations

from nicegui import ui

from app.layout import app_layout

_SETTINGS_CARDS = (
    (
        "カテゴリ管理",
        "収入・支出カテゴリと階層を管理",
        "category",
        "/settings/categories",
        True,
    ),
    ("名義管理", "本人・家計などの名義を管理", "badge", "/settings/owners", True),
    (
        "口座種管理",
        "銀行・証券・現金などの口座分類を管理",
        "account_balance",
        "/settings/account-types",
        True,
    ),
    (
        "CSVフォーマット管理",
        "列マッピングと許可済み変換ルールを管理",
        "table_view",
        "/settings/csv-formats",
        True,
    ),
    (
        "バックアップ",
        "SQLiteデータベースの保存と復元",
        "backup",
        "/settings/backup",
        False,
    ),
)


def register_settings_pages() -> None:
    """設定トップのページルートを登録する。"""

    @ui.page("/settings", title="設定 | 口座管理アプリ", language="ja")
    def settings_index_page() -> None:
        with app_layout(active_path="/settings"):
            ui.label("設定").classes("text-2xl font-bold")
            ui.label("管理対象ごとに独立した設定画面へ移動します。").classes(
                "text-sm text-slate-500"
            )

            with ui.grid(columns=2).classes("w-full gap-5 max-lg:grid-cols-1"):
                for title, description, icon, path, enabled in _SETTINGS_CARDS:
                    with ui.card().classes("settings-card w-full rounded-xl p-5 gap-3"):
                        with ui.row().classes("w-full items-start gap-4"):
                            ui.icon(icon).classes("text-3xl text-blue-600")
                            with ui.column().classes("gap-1 flex-grow"):
                                ui.label(title).classes("text-lg font-bold")
                                ui.label(description).classes("text-sm text-slate-500")
                        ui.separator()
                        if enabled:
                            ui.button(
                                "開く",
                                icon="arrow_forward",
                                on_click=lambda target=path: ui.navigate.to(target),
                            ).props("flat no-caps").classes("self-end text-blue-700")
                        else:
                            ui.label("後続Phaseで実装").classes(
                                "self-end text-xs font-bold text-slate-400"
                            )
