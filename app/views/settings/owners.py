"""名義管理画面。"""

from __future__ import annotations

from collections.abc import Callable

from nicegui import ui

from app.database import SessionLocal
from app.exceptions import ApplicationError
from app.layout import app_layout
from app.schemas.master import OwnerCreate, OwnerRead, OwnerUpdate
from app.services.owner_service import OwnerService


def register_owner_page() -> None:
    """名義管理のページルートを登録する。"""

    @ui.page(
        "/settings/owners",
        title="名義管理 | 口座管理アプリ",
        language="ja",
    )
    def owner_page() -> None:
        service = OwnerService(SessionLocal)
        include_inactive = {"value": False}

        def notify_error(error: ApplicationError) -> None:
            ui.notify(str(error), type="negative", position="top")

        def display_order_value(value: float | int | None) -> int:
            if value is None:
                return 0
            return int(value)

        def open_form(entity: OwnerRead | None = None) -> None:
            dialog = ui.dialog()
            with dialog, ui.card().classes("w-[500px] max-w-[90vw] p-6 gap-5"):
                ui.label("名義の編集" if entity else "名義の新規登録").classes("text-xl font-bold")
                name_input = (
                    ui.input(
                        "名称",
                        value=entity.name if entity else "",
                        placeholder="例: 本人、共通・家計",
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
                ui.label("数値が小さい名義から一覧に表示されます。").classes(
                    "text-xs text-slate-500"
                )

                def save() -> None:
                    try:
                        if entity is None:
                            service.create_owner(
                                OwnerCreate(
                                    name=name_input.value or "",
                                    display_order=display_order_value(order_input.value),
                                )
                            )
                            message = "名義を登録しました。"
                        else:
                            service.update_owner(
                                entity.id,
                                OwnerUpdate(
                                    name=name_input.value or "",
                                    display_order=display_order_value(order_input.value),
                                ),
                            )
                            message = "名義を更新しました。"
                    except ApplicationError as error:
                        notify_error(error)
                        return
                    dialog.close()
                    ui.notify(message, type="positive", position="top")
                    owner_list.refresh()

                with ui.row().classes("w-full justify-end gap-3"):
                    ui.button("キャンセル", on_click=dialog.close).props("flat no-caps")
                    ui.button("保存", icon="save", on_click=save).props("no-caps")
            dialog.open()

        def open_status_confirmation(entity: OwnerRead) -> None:
            activating = not entity.is_active
            action_label = "再有効化" if activating else "無効化"
            dialog = ui.dialog()
            with dialog, ui.card().classes("w-[460px] max-w-[90vw] p-6 gap-4"):
                ui.label(f"名義を{action_label}").classes("text-xl font-bold")
                ui.label(f"「{entity.name}」を{action_label}しますか?")
                if not activating:
                    ui.label(
                        "無効化後は通常の選択肢に表示されません。既存データの参照は維持されます。"
                    ).classes("text-sm text-amber-700")

                def change_status() -> None:
                    try:
                        operation: Callable[[int], OwnerRead]
                        operation = (
                            service.activate_owner if activating else service.deactivate_owner
                        )
                        operation(entity.id)
                    except ApplicationError as error:
                        notify_error(error)
                        return
                    dialog.close()
                    ui.notify(
                        f"名義を{action_label}しました。",
                        type="positive",
                        position="top",
                    )
                    owner_list.refresh()

                with ui.row().classes("w-full justify-end gap-3"):
                    ui.button("キャンセル", on_click=dialog.close).props("flat no-caps")
                    button = ui.button(action_label, on_click=change_status).props("no-caps")
                    button.classes("bg-green-600" if activating else "bg-amber-600")
            dialog.open()

        @ui.refreshable
        def owner_list() -> None:
            try:
                items = service.list_owners(include_inactive=include_inactive["value"])
            except ApplicationError as error:
                notify_error(error)
                ui.label("名義を取得できませんでした。").classes("text-sm text-red-700")
                return

            if not items:
                with ui.card().classes(
                    "w-full items-center rounded-xl border border-slate-300 p-10 shadow-none"
                ):
                    ui.icon("badge").classes("text-5xl text-slate-300")
                    ui.label("表示できる名義がありません。").classes("text-slate-500")
                return

            with ui.column().classes(
                "w-full gap-0 overflow-hidden rounded-xl border border-slate-300 bg-white"
            ):
                with ui.grid(columns="1fr 120px 120px 230px").classes(
                    "w-full items-center gap-3 bg-slate-100 px-5 py-3 text-sm font-bold"
                ):
                    ui.label("名義")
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

        with app_layout(active_path="/settings/owners"):
            with ui.row().classes("w-full items-start justify-between gap-4"):
                with ui.column().classes("gap-1"):
                    ui.label("名義管理").classes("text-2xl font-bold")
                    ui.label("本人・家計など、口座に設定する名義を管理します。").classes(
                        "text-sm text-slate-500"
                    )
                ui.button(
                    "新規追加",
                    icon="add",
                    on_click=lambda: open_form(),
                ).props("no-caps").classes("bg-green-600")

            with ui.row().classes("w-full items-center justify-between"):
                ui.label(
                    "無効な名義を再利用する場合は、一覧へ表示して再有効化してください。"
                ).classes("text-xs text-slate-500")

                def toggle_inactive(event: object) -> None:
                    value = getattr(event, "value", False)
                    include_inactive["value"] = bool(value)
                    owner_list.refresh()

                ui.checkbox(
                    "無効な名義も表示",
                    value=False,
                    on_change=toggle_inactive,
                )

            owner_list()
