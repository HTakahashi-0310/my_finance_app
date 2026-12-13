"""口座管理画面(/accounts)。一覧・登録・編集・無効化・残高手動更新を提供する。"""

from __future__ import annotations

from collections.abc import Mapping
from decimal import Decimal
from typing import Any

from nicegui import ui

from app.components.confirm_dialog import open_confirm_dialog
from app.components.data_table import DataTable, RowAction, TableColumn
from app.components.master_options import build_master_options
from app.components.money_input import MoneyInput, MoneySign, format_money, parse_money
from app.components.notification import (
    notify_error,
    notify_success,
    notify_warning,
    report_exception,
)
from app.components.page_header import page_header
from app.database import SessionLocal
from app.exceptions import ApplicationError
from app.layout import app_layout
from app.schemas.account import (
    AccountBalanceUpdate,
    AccountCreate,
    AccountRead,
    AccountUpdate,
)
from app.services.account_service import AccountService
from app.services.account_type_service import AccountTypeService
from app.services.owner_service import OwnerService

_COLUMNS = (
    TableColumn("name", "口座名"),
    TableColumn("owner_name", "名義"),
    TableColumn("account_type_name", "口座種"),
    TableColumn("balance", "残高", align="right"),
    TableColumn("transaction_count", "登録明細数", align="right"),
    TableColumn("status", "状態"),
)


def register_account_page() -> None:
    """口座管理のページルートを登録する。"""

    @ui.page("/accounts", title="口座管理 | 口座管理アプリ", language="ja")
    def account_page() -> None:
        service = AccountService(SessionLocal)
        account_type_service = AccountTypeService(SessionLocal)
        owner_service = OwnerService(SessionLocal)
        state = {"include_inactive": False}
        accounts_by_id: dict[int, AccountRead] = {}

        def display_order_value(value: float | int | None) -> int:
            return 0 if value is None else int(value)

        def reload() -> None:
            try:
                accounts = service.list_accounts(include_inactive=state["include_inactive"])
            except ApplicationError as error:
                table.set_error(error)
                return
            accounts_by_id.clear()
            accounts_by_id.update({a.id: a for a in accounts})
            table.set_rows(
                [
                    {
                        "id": a.id,
                        "name": a.name,
                        "owner_name": a.owner_name,
                        "account_type_name": a.account_type_name,
                        "balance": format_money(a.current_balance),
                        "transaction_count": a.transaction_count,
                        "status": "有効" if a.is_active else "無効",
                    }
                    for a in accounts
                ]
            )

        def find_account(row: Mapping[str, Any]) -> AccountRead | None:
            account = accounts_by_id.get(int(row["id"]))
            if account is None:
                notify_warning("口座が見つかりません。一覧を更新してください。")
            return account

        def open_form(entity: AccountRead | None = None) -> None:
            try:
                # 現在値が無効でも選択肢へ含めるため、無効分も取得して関数側で絞る
                account_types = tuple(
                    account_type_service.list_account_types(include_inactive=True)
                )
                owners = tuple(owner_service.list_owners(include_inactive=True))
            except Exception as error:
                report_exception(error, "口座フォームの選択肢取得")
                return
            type_options = build_master_options(
                account_types, current_id=entity.account_type_id if entity else None
            )
            owner_options = build_master_options(
                owners, current_id=entity.owner_id if entity else None
            )
            if not type_options or not owner_options:
                notify_warning("先に設定画面で口座種と名義を登録してください。")
                return

            dialog = ui.dialog()
            with dialog, ui.card().classes("w-[520px] max-w-[92vw] p-6 gap-4"):
                ui.label("口座の編集" if entity else "口座の新規登録").classes("text-xl font-bold")
                name_input = (
                    ui.input("口座名", value=entity.name if entity else "")
                    .props("outlined autofocus maxlength=100")
                    .classes("w-full")
                )
                type_select = (
                    ui.select(
                        options=type_options,
                        value=entity.account_type_id if entity else next(iter(type_options)),
                        label="口座種",
                    )
                    .props("outlined")
                    .classes("w-full")
                )
                owner_select = (
                    ui.select(
                        options=owner_options,
                        value=entity.owner_id if entity else next(iter(owner_options)),
                        label="名義",
                    )
                    .props("outlined")
                    .classes("w-full")
                )
                order_input = (
                    ui.number("表示順", value=entity.display_order if entity else 0, step=1)
                    .props("outlined")
                    .classes("w-full")
                )
                balance_input: MoneyInput | None = None
                if entity is None:
                    balance_input = MoneyInput("初期残高", value=Decimal("0"), allow_zero=True)
                    balance_input.input.props("outlined").classes("w-full")
                else:
                    ui.label("残高の変更は一覧の「残高更新」から行います。").classes(
                        "text-xs text-slate-500"
                    )

                def save() -> None:
                    if not save_button.enabled:
                        return
                    save_button.disable()
                    try:
                        account_type_id = int(str(type_select.value))
                        owner_id = int(str(owner_select.value))
                        order = display_order_value(order_input.value)
                        if entity is None:
                            assert balance_input is not None
                            initial = balance_input.get_value()
                            service.create_account(
                                AccountCreate(
                                    name=name_input.value or "",
                                    account_type_id=account_type_id,
                                    owner_id=owner_id,
                                    initial_balance=initial if initial is not None else Decimal(0),
                                    display_order=order,
                                )
                            )
                            message = "口座を登録しました。"
                        else:
                            service.update_account(
                                entity.id,
                                AccountUpdate(
                                    name=name_input.value or "",
                                    account_type_id=account_type_id,
                                    owner_id=owner_id,
                                    display_order=order,
                                ),
                            )
                            message = "口座を更新しました。"
                    except ValueError:
                        notify_error("入力内容が正しくありません。")
                        save_button.enable()
                        return
                    except Exception as error:
                        report_exception(error, "口座の保存")
                        save_button.enable()
                        return
                    dialog.close()
                    notify_success(message)
                    reload()

                with ui.row().classes("w-full justify-end gap-3"):
                    ui.button("キャンセル", on_click=dialog.close).props("flat no-caps")
                    save_button = ui.button("保存", icon="save", on_click=save).props("no-caps")
            dialog.open()

        def open_edit_form(row: Mapping[str, Any]) -> None:
            account = find_account(row)
            if account is not None:
                open_form(account)

        def confirm_status_change(row: Mapping[str, Any]) -> None:
            account = find_account(row)
            if account is None:
                return
            activating = not account.is_active
            action_label = "再有効化" if activating else "無効化"

            def change_status() -> None:
                if activating:
                    service.activate_account(account.id)
                else:
                    service.deactivate_account(account.id)
                notify_success(f"「{account.name}」を{action_label}しました。")
                reload()

            message = f"「{account.name}」を{action_label}しますか?"
            if not activating:
                message += (
                    "\n無効化すると新規明細の登録や残高更新の対象外になります(データは残ります)。"
                )
            open_confirm_dialog(
                f"口座を{action_label}",
                message,
                change_status,
                confirm_label=action_label,
                danger=not activating,
            )

        def open_balance_dialog(row: Mapping[str, Any]) -> None:
            account = find_account(row)
            if account is None:
                return
            if not account.is_active:
                notify_warning("無効な口座の残高は更新できません。再有効化してください。")
                return

            dialog = ui.dialog()
            with dialog, ui.card().classes("w-[460px] max-w-[92vw] p-6 gap-4"):
                ui.label("残高の更新").classes("text-xl font-bold")
                ui.label(f"{account.name}の現在残高: {format_money(account.current_balance)}")
                balance_input = MoneyInput(
                    "新しい残高",
                    value=account.current_balance,
                    allow_zero=True,
                    sign=MoneySign.ANY,
                )
                balance_input.input.props("outlined autofocus").classes("w-full")

                def proceed() -> None:
                    try:
                        new_balance = parse_money(
                            balance_input.input.value,
                            allow_zero=True,
                            sign=MoneySign.ANY,
                            label="新しい残高",
                        )
                        assert new_balance is not None
                        new_balance = service.validate_balance(new_balance)
                    except Exception as error:
                        report_exception(error, "残高の検証")
                        return
                    if new_balance == account.current_balance:
                        notify_warning("残高が変更されていません。")
                        return
                    dialog.close()
                    confirm_balance_update(account, new_balance)

                with ui.row().classes("w-full justify-end gap-3"):
                    ui.button("キャンセル", on_click=dialog.close).props("flat no-caps")
                    ui.button("確認へ", icon="arrow_forward", on_click=proceed).props("no-caps")
            dialog.open()

        def confirm_balance_update(account: AccountRead, new_balance: Decimal) -> None:
            def update() -> None:
                result = service.update_balance(
                    AccountBalanceUpdate(account_id=account.id, new_balance=new_balance)
                )
                notify_success(
                    f"「{result.account_name}」の残高を更新しました。"
                    f"({format_money(result.previous_balance)} → "
                    f"{format_money(result.new_balance)})"
                )
                reload()

            open_confirm_dialog(
                "残高更新の確認",
                f"口座: {account.name}\n"
                f"更新前: {format_money(account.current_balance)}\n"
                f"更新後: {format_money(new_balance)}\n"
                "残高を更新しますか?",
                update,
                confirm_label="更新する",
            )

        with app_layout(active_path="/accounts"):
            with ui.row().classes("w-full items-start justify-between gap-4"):
                page_header("口座管理", "口座の登録・編集・無効化と、残高の手動更新を行います。")
                ui.button("新規追加", icon="add", on_click=lambda: open_form()).props(
                    "no-caps"
                ).classes("bg-green-600")

            def toggle_inactive(event: object) -> None:
                state["include_inactive"] = bool(getattr(event, "value", False))
                reload()

            ui.checkbox("無効な口座も表示", value=False, on_change=toggle_inactive)

            table = DataTable(
                _COLUMNS,
                actions=[
                    RowAction(
                        "edit",
                        "編集",
                        open_edit_form,
                        icon="edit",
                    ),
                    RowAction("balance", "残高更新", open_balance_dialog, icon="paid"),
                    RowAction("status", "無効化/再有効化", confirm_status_change, icon="block"),
                ],
                empty_message="表示できる口座がありません。",
            )
            reload()
