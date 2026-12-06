"""NiceGUI画面で共有するアプリケーションレイアウト。"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

from nicegui import ui

from app import __version__

_MAIN_MENU = (
    ("ダッシュボード", "/", "dashboard"),
    ("明細一覧", "/transactions", "receipt_long"),
    ("明細一括編集", "/bulk-edit", "edit_note"),
    ("口座管理", "/accounts", "account_balance_wallet"),
    ("CSVインポート", "/import", "upload_file"),
    ("設定", "/settings", "settings"),
)

_SETTINGS_MENU = (
    ("設定トップ", "/settings"),
    ("カテゴリ管理", "/settings/categories"),
    ("名義管理", "/settings/owners"),
    ("口座種管理", "/settings/account-types"),
    ("CSVフォーマット", "/settings/csv-formats"),
)


@contextmanager
def app_layout(*, active_path: str) -> Iterator[None]:
    """ヘッダー、サイドメニュー、本文領域を構築する。"""
    ui.add_css(
        """
        body { background: #f8fafc; color: #0f172a; }
        .q-page { min-height: 100vh; }
        .app-header { background: #0f172a; color: white; }
        .app-drawer { background: #f8fafc; border-right: 1px solid #cbd5e1; }
        .menu-button { justify-content: flex-start; width: 100%; color: #334155; }
        .menu-button-active { background: #2563eb !important; color: white !important; }
        .settings-card { border: 1px solid #cbd5e1; box-shadow: none; }
        """
    )

    with ui.header().classes("app-header h-[60px] items-center px-6"):
        ui.label("口座管理アプリ").classes("text-xl font-bold")
        ui.space()
        ui.label(f"ローカル / SQLite  v{__version__}").classes("text-xs text-slate-300")

    with ui.left_drawer(value=True, fixed=True).classes("app-drawer p-3").props("width=220"):
        ui.label("MENU").classes("px-2 pt-2 pb-1 text-xs font-bold text-slate-500")
        for label, path, icon in _MAIN_MENU:
            classes = "menu-button rounded-lg px-3"
            if active_path == path or (path == "/settings" and active_path.startswith("/settings")):
                classes += " menu-button-active"
            ui.button(
                label,
                icon=icon,
                on_click=lambda target=path: ui.navigate.to(target),
            ).props("flat no-caps").classes(classes)

        if active_path.startswith("/settings"):
            ui.separator().classes("my-3")
            for label, path in _SETTINGS_MENU:
                text_classes = "w-full px-4 py-1 text-left text-xs text-slate-500 cursor-pointer"
                if active_path == path:
                    text_classes += " font-bold text-blue-700"
                ui.label(f"・{label}").classes(text_classes).on(
                    "click",
                    lambda target=path: ui.navigate.to(target),
                )

    with ui.column().classes("w-full max-w-[1180px] mx-auto p-6 md:p-8 gap-5"):
        yield
