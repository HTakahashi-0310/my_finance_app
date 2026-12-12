"""カテゴリ管理画面。"""

from __future__ import annotations

from typing import TypedDict

from nicegui import ui

from app.components.confirm_dialog import open_confirm_dialog
from app.components.notification import notify_exception
from app.database import SessionLocal
from app.exceptions import ApplicationError
from app.layout import app_layout
from app.models.enums import CategoryType
from app.schemas.master import CategoryCreate, CategoryRead, CategoryUpdate
from app.services.category_service import CategoryService


class CategoryPageState(TypedDict):
    """カテゴリ管理画面の表示状態。"""

    category_type: CategoryType
    include_inactive: bool


_TYPE_LABELS = {
    CategoryType.INCOME: "収入",
    CategoryType.EXPENSE: "支出",
}


def register_category_page() -> None:
    """カテゴリ管理のページルートを登録する。"""

    @ui.page(
        "/settings/categories",
        title="カテゴリ管理 | 口座管理アプリ",
        language="ja",
    )
    def category_page() -> None:
        service = CategoryService(SessionLocal)
        state: CategoryPageState = {
            "category_type": CategoryType.EXPENSE,
            "include_inactive": False,
        }

        def notify_error(error: ApplicationError) -> None:
            notify_exception(error)

        def display_order_value(value: float | int | None) -> int:
            if value is None:
                return 0
            return int(value)

        def list_all_categories(*, include_inactive: bool) -> tuple[CategoryRead, ...]:
            income = service.list_categories(
                CategoryType.INCOME,
                include_inactive=include_inactive,
            )
            expense = service.list_categories(
                CategoryType.EXPENSE,
                include_inactive=include_inactive,
            )
            return (*income, *expense)

        def parent_options(
            category_type: CategoryType,
            *,
            exclude_id: int | None = None,
        ) -> dict[int | None, str]:
            options: dict[int | None, str] = {None: "親カテゴリなし"}
            for item in service.list_categories(category_type):
                if item.id != exclude_id:
                    options[item.id] = item.name
            return options

        def open_form(entity: CategoryRead | None = None) -> None:
            selected_type = entity.type if entity else state["category_type"]
            dialog = ui.dialog()
            with dialog, ui.card().classes("w-[560px] max-w-[92vw] p-6 gap-5"):
                ui.label("カテゴリの編集" if entity else "カテゴリの新規登録").classes(
                    "text-xl font-bold"
                )
                name_input = (
                    ui.input(
                        "名称",
                        value=entity.name if entity else "",
                        placeholder="例: 食費、給与",
                    )
                    .props("outlined autofocus maxlength=100")
                    .classes("w-full")
                )
                type_select = (
                    ui.select(
                        options={
                            CategoryType.EXPENSE.value: "支出",
                            CategoryType.INCOME.value: "収入",
                        },
                        value=selected_type.value,
                        label="区分",
                    )
                    .props("outlined")
                    .classes("w-full")
                )
                parent_select = (
                    ui.select(
                        options=parent_options(
                            selected_type,
                            exclude_id=entity.id if entity else None,
                        ),
                        value=entity.parent_id if entity else None,
                        label="親カテゴリ",
                    )
                    .props("outlined clearable")
                    .classes("w-full")
                )
                ui.label("親カテゴリには保存時の区分と同じカテゴリだけを指定できます。").classes(
                    "text-xs text-slate-500"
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

                def save() -> None:
                    if not save_button.enabled:
                        return
                    save_button.disable()
                    try:
                        category_type = CategoryType(str(type_select.value))
                        parent_id = (
                            int(parent_select.value) if parent_select.value is not None else None
                        )
                        if entity is None:
                            service.create_category(
                                CategoryCreate(
                                    name=name_input.value or "",
                                    type=category_type,
                                    parent_id=parent_id,
                                    display_order=display_order_value(order_input.value),
                                )
                            )
                            message = "カテゴリを登録しました。"
                        else:
                            service.update_category(
                                entity.id,
                                CategoryUpdate(
                                    name=name_input.value or "",
                                    type=category_type,
                                    parent_id=parent_id,
                                    display_order=display_order_value(order_input.value),
                                ),
                            )
                            message = "カテゴリを更新しました。"
                    except (ApplicationError, ValueError) as error:
                        if isinstance(error, ApplicationError):
                            notify_error(error)
                        else:
                            ui.notify(
                                "カテゴリ区分または親カテゴリが不正です。",
                                type="negative",
                                position="top",
                            )
                        save_button.enable()
                        return
                    dialog.close()
                    ui.notify(message, type="positive", position="top")
                    category_list.refresh()

                with ui.row().classes("w-full justify-end gap-3"):
                    ui.button("キャンセル", on_click=dialog.close).props("flat no-caps")
                    save_button = ui.button("保存", icon="save", on_click=save).props("no-caps")
            dialog.open()

        def descendant_lines(descendants: tuple[CategoryRead, ...]) -> str:
            parents = {item.id: item.parent_id for item in descendants}

            def depth(item: CategoryRead) -> int:
                level = 1
                parent_id = item.parent_id
                while parent_id in parents:
                    level += 1
                    parent_id = parents[parent_id]
                return level

            return "\n".join(f"{'　' * (depth(item) - 1)}└ {item.name}" for item in descendants)

        def open_cascade_confirmation(
            entity: CategoryRead,
            descendants: tuple[CategoryRead, ...],
        ) -> None:
            def deactivate_all() -> None:
                service.deactivate_category(entity.id, cascade=True)
                ui.notify(
                    f"「{entity.name}」と子カテゴリを無効化しました。",
                    type="positive",
                    position="top",
                )
                category_list.refresh()

            open_confirm_dialog(
                "子カテゴリもまとめて無効化",
                f"「{entity.name}」には有効な子カテゴリがあります。\n"
                f"{descendant_lines(descendants)}\n"
                "これらもまとめて無効化しますか?",
                deactivate_all,
                confirm_label="子カテゴリもまとめて無効化",
                danger=True,
            )

        def open_status_confirmation(entity: CategoryRead) -> None:
            activating = not entity.is_active
            action_label = "再有効化" if activating else "無効化"
            dialog = ui.dialog()
            with dialog, ui.card().classes("w-[480px] max-w-[90vw] p-6 gap-4"):
                ui.label(f"カテゴリを{action_label}").classes("text-xl font-bold")
                ui.label(f"「{entity.name}」を{action_label}しますか?")
                if not activating:
                    ui.label(
                        "有効な子カテゴリがある場合は、次の画面で一括無効化するか選択できます。"
                    ).classes("text-sm text-amber-700")

                def change_status() -> None:
                    if not status_button.enabled:
                        return
                    status_button.disable()
                    try:
                        if activating:
                            service.activate_category(entity.id)
                        else:
                            result = service.deactivate_category(entity.id)
                            if not result.deactivated:
                                dialog.close()
                                open_cascade_confirmation(entity, result.active_descendants)
                                return
                    except ApplicationError as error:
                        notify_error(error)
                        status_button.enable()
                        return
                    dialog.close()
                    ui.notify(
                        f"カテゴリを{action_label}しました。",
                        type="positive",
                        position="top",
                    )
                    category_list.refresh()

                with ui.row().classes("w-full justify-end gap-3"):
                    ui.button("キャンセル", on_click=dialog.close).props("flat no-caps")
                    status_button = ui.button(action_label, on_click=change_status).props("no-caps")
                    status_button.classes("bg-green-600" if activating else "bg-amber-600")
            dialog.open()

        @ui.refreshable
        def category_list() -> None:
            try:
                items = service.list_categories(
                    state["category_type"],
                    include_inactive=state["include_inactive"],
                )
                all_items = list_all_categories(include_inactive=True)
            except ApplicationError as error:
                notify_error(error)
                ui.label("カテゴリを取得できませんでした。").classes("text-sm text-red-700")
                return

            names_by_id = {item.id: item.name for item in all_items}
            if not items:
                with ui.card().classes(
                    "w-full items-center rounded-xl border border-slate-300 p-10 shadow-none"
                ):
                    ui.icon("category").classes("text-5xl text-slate-300")
                    ui.label("表示できるカテゴリがありません。").classes("text-slate-500")
                return

            with ui.column().classes(
                "w-full gap-0 overflow-hidden rounded-xl border border-slate-300 bg-white"
            ):
                with ui.grid(columns="100px 1fr 1fr 100px 100px 230px").classes(
                    "w-full items-center gap-3 bg-slate-100 px-5 py-3 text-sm font-bold"
                ):
                    ui.label("区分")
                    ui.label("カテゴリ")
                    ui.label("親カテゴリ")
                    ui.label("表示順")
                    ui.label("状態")
                    ui.label("操作")

                for index, item in enumerate(items):
                    row_classes = "w-full items-center gap-3 px-5 py-3"
                    if index % 2:
                        row_classes += " bg-slate-50"
                    with ui.grid(columns="100px 1fr 1fr 100px 100px 230px").classes(row_classes):
                        ui.label(_TYPE_LABELS[item.type])
                        ui.label(item.name).classes(
                            "font-medium" if item.is_active else "text-slate-400"
                        )
                        ui.label(
                            names_by_id.get(item.parent_id, "-")
                            if item.parent_id is not None
                            else "-"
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

        with app_layout(active_path="/settings/categories"):
            with ui.row().classes("w-full items-start justify-between gap-4"):
                with ui.column().classes("gap-1"):
                    ui.label("カテゴリ管理").classes("text-2xl font-bold")
                    ui.label("収入・支出カテゴリを親子階層で管理します。").classes(
                        "text-sm text-slate-500"
                    )
                ui.button(
                    "新規追加",
                    icon="add",
                    on_click=lambda: open_form(),
                ).props("no-caps").classes("bg-green-600")

            with ui.row().classes("w-full items-center justify-between gap-4"):

                def change_type(event: object) -> None:
                    try:
                        state["category_type"] = CategoryType(
                            str(getattr(event, "value", CategoryType.EXPENSE.value))
                        )
                    except ValueError:
                        state["category_type"] = CategoryType.EXPENSE
                    category_list.refresh()

                ui.toggle(
                    options={
                        CategoryType.EXPENSE.value: "支出",
                        CategoryType.INCOME.value: "収入",
                    },
                    value=CategoryType.EXPENSE.value,
                    on_change=change_type,
                )

                def toggle_inactive(event: object) -> None:
                    state["include_inactive"] = bool(getattr(event, "value", False))
                    category_list.refresh()

                ui.checkbox(
                    "無効なカテゴリも表示",
                    value=False,
                    on_change=toggle_inactive,
                )

            ui.label(
                "同一区分・同一階層の重複、親子の区分不一致、自己参照、循環参照は保存時に拒否されます。"
            ).classes("text-xs text-slate-500")
            category_list()
