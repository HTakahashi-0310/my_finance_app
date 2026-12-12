"""ページ見出し。"""

from __future__ import annotations

from nicegui import ui


def page_header(title: str, description: str | None = None) -> None:
    """タイトルと任意の説明を表示する。"""
    with ui.column().classes("gap-1"):
        ui.label(title).classes("text-2xl font-bold")
        if description:
            ui.label(description).classes("text-sm text-slate-500")
