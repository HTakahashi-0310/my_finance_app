"""確認ダイアログ。確定処理中は確定ボタンを無効化して二重実行を防ぐ。"""

from __future__ import annotations

import inspect
from collections.abc import Awaitable, Callable

from nicegui import ui

from app.components.notification import notify_exception
from app.exceptions import ApplicationError

ConfirmCallback = Callable[[], Awaitable[None] | None]


def open_confirm_dialog(
    title: str,
    message: str,
    on_confirm: ConfirmCallback,
    *,
    confirm_label: str = "実行",
    cancel_label: str = "キャンセル",
    danger: bool = False,
) -> ui.dialog:
    """確認ダイアログを開く。on_confirm は同期・非同期の両方を受け付ける。"""
    dialog = ui.dialog()
    with dialog, ui.card().classes("w-[420px] max-w-[92vw] p-6 gap-4"):
        ui.label(title).classes("text-lg font-bold")
        ui.label(message).classes("text-sm text-slate-600 whitespace-pre-line")
        with ui.row().classes("w-full justify-end gap-3"):
            cancel_button = ui.button(cancel_label, on_click=dialog.close).props("flat")
            confirm_button = ui.button(confirm_label).props("color=negative" if danger else "")

    async def handle_confirm() -> None:
        if not confirm_button.enabled:
            return
        confirm_button.disable()
        cancel_button.disable()
        try:
            result = on_confirm()
            if inspect.isawaitable(result):
                await result
        except ApplicationError as exc:
            notify_exception(exc)
        else:
            dialog.close()
        finally:
            confirm_button.enable()
            cancel_button.enable()

    confirm_button.on_click(handle_confirm)
    dialog.open()
    return dialog
