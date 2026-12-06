"""口座種管理画面。"""

from __future__ import annotations

from collections.abc import Callable

from nicegui import ui

from app.database import SessionLocal
from app.exceptions import ApplicationError
from app.layout import app_layout
from app.schemas.master import AccountTypeCreate, AccountTypeRead, AccountTypeUpdate
from app.services.account_type_service import AccountTypeService


def register_account_type_page() -> None:
    """口座種管理のページルートを登録する。"""

    @ui.page(
        "/settings/account-types",
        title="口座種管理 | 口座管理アプリ",
        language="ja",
    )
    def account_type_page() -> None:
        service = AccountTypeService(SessionLocal)
        include_inactive = {"value": False}

        def notify_error(error: ApplicationError) -> None:
            ui.notify(str(error), type="negative", position="top")

        def display_order_value(value: float | int | None) -> int:
            if value is None:
                return 0
            return int(value)

        def open_form(entity: AccountTypeRead | None = None) -> None:
            dialog = ui.dialog()
            with dialog, ui.card().classes("w-[500px] max-w-[90vw] p-6 gap-5"):
                ui.label("口座種の編集" if entity else "口座種の新規登録").classes(
                    "text-xl font-bold"
                )
                name_input = (
                    ui.input(
                        "名称",
                        value=entity.name if entity else "",
                        placeholder="例: 銀行口座",
                    )
                    .props("outlined autofocus maxlength=100")
                    .classes("w-full")
                )
                order_input = (
                    ui.number(
                        "表示順",
                        value=entity.display_order if entity else 0,
                        step=1,
                    )
                    .props("outlined")
                    .classes("w-full")
                )
                ui.label("数値が小さい口座種から一覧に表示されます。").classes(
                    "text-xs text-slate-500"
                )

                def save() -> None:
                    try:
                        if entity is None:
                            service.create_account_type(
                                AccountTypeCreate(
                                    name=name_input.value or "",
                                    display_order=display_order_value(order_input.value),
                                )
                            )
                            message = "口座種を登録しました。"
                        else:
                            service.update_account_type(
                                entity.id,
                                AccountTypeUpdate(
                                    name=name_input.value or "",
                                    display_order=display_order_value(order_input.value),
                                ),
                            )
                            message = "口座種を更新しました。"
                    except ApplicationError as error:
                        notify_error(error)
                        return
                    dialog.close()
                    ui.notify(message, type="positive", position="top")
                    account_type_list.refresh()

                with ui.row().classes("w-full justify-end gap-3"):
                    ui.button("キャンセル", on_click=dialog.close).props("flat no-caps")
                    ui.button("保存", icon="save", on_click=save).props("no-caps")
            dialog.open()

        def open_status_confirmation(entity: AccountTypeRead) -> None:
            activating = not entity.is_active
            action_label = "再有効化" if activating else "無効化"
            dialog = ui.dialog()
            with dialog, ui.card().classes("w-[460px] max-w-[90vw] p-6 gap-4"):
                ui.label(f"口座種を{action_label}").classes("text-xl font-bold")
                ui.label(f"「{entity.name}」を{action_label}しますか?")
                if not activating:
                    ui.label(
                        "無効化後は通常の選択肢に表示されません。既存データの参照は維持されます。"
                    ).classes("text-sm text-amber-700")

                def change_status() -> None:
                    try:
                        operation: Callable[[int], AccountTypeRead]
                        operation = (
                            service.activate_account_type
                            if activating
                            else service.deactivate_account_type
                        )
                        operation(entity.id)
                    except ApplicationError as error:
                        notify_error(error)
                        return
                    dialog.close()
                    ui.notify(
                        f"口座種を{action_label}しました。",
                        type="positive",
                        position="top",
                    )
                    account_type_list.refresh()

                with ui.row().classes("w-full justify-end gap-3"):
                    ui.button("キャンセル", on_click=dialog.close).props("flat no-caps")
                    button = ui.button(action_label, on_click=change_status).props("no-caps")
                    button.classes("bg-green-600" if activating else "bg-amber-600")
            dialog.open()

        @ui.refreshable
        def account_type_list() -> None:
            try:
                items = service.list_account_types(include_inactive=include_inactive["value"])
            except ApplicationError as error:
                notify_error(error)
                ui.label("口座種を取得できませんでした。").classes("text-sm text-red-700")
                return

            if not items:
                with ui.card().classes(
                    "w-full items-center rounded-xl border border-slate-300 p-10 shadow-none"
                ):
                    ui.icon("account_balance").classes("text-5xl text-slate-300")
                    ui.label("表示できる口座種がありません。").classes("text-slate-500")
                return

            with ui.column().classes(
                "w-full gap-0 overflow-hidden rounded-xl border border-slate-300 bg-white"
            ):
                with ui.grid(columns="1fr 120px 120px 230px").classes(
                    "w-full items-center gap-3 bg-slate-100 px-5 py-3 text-sm font-bold"
                ):
                    ui.label("口座種")
                    ui.label("表示順")
                    ui.label("状態")
                    ui.label("操作")

                for index, item in enumerate(items):
                    row_classes = "w-full items-center gap-3 px-5 py-3"
                    if index % 2:
                        row_classes += " bg-slate-50"
                    with ui.grid(columns="1fr 120px 120px 230px").classes(row_classes):
                        ui.label(item.name).classes(
                            "font-medium" if item.is_active else "text-slate-400"
                        )
                        ui.label(str(item.display_order))
                        ui.badge(
                            "有効" if item.is_active else "無効",
                            color="positive" if item.is_active else "grey",
                        )
                        with ui.row().classes("gap-1"):
                            ui.button(
                                "編集",
                                icon="edit",
                                on_click=lambda selected=item: open_form(selected),
                            ).props("flat dense no-caps")
                            ui.button(
                                "再有効化" if not item.is_active else "無効化",
                                icon="restore" if not item.is_active else "block",
                                on_click=lambda selected=item: open_status_confirmation(selected),
                            ).props("flat dense no-caps").classes(
                                "text-green-700" if not item.is_active else "text-amber-700"
                            )

        with app_layout(active_path="/settings/account-types"):
            with ui.row().classes("w-full items-start justify-between gap-4"):
                with ui.column().classes("gap-1"):
                    ui.label("口座種管理").classes("text-2xl font-bold")
                    ui.label("銀行・証券・現金などの口座分類を管理します。").classes(
                        "text-sm text-slate-500"
                    )
                ui.button(
                    "新規追加",
                    icon="add",
                    on_click=lambda: open_form(),
                ).props("no-caps").classes("bg-green-600")

            with ui.row().classes("w-full items-center justify-between"):
                ui.label(
                    "無効な口座種を再利用する場合は、一覧へ表示して再有効化してください。"
                ).classes("text-xs text-slate-500")

                def toggle_inactive(event: object) -> None:
                    value = getattr(event, "value", False)
                    include_inactive["value"] = bool(value)
                    account_type_list.refresh()

                ui.checkbox(
                    "無効な口座種も表示",
                    value=False,
                    on_change=toggle_inactive,
                )

            account_type_list()
