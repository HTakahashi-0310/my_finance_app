"""明細一覧画面(/transactions)。フィルター付きのサーバー側ページング一覧と、
登録・編集・削除ダイアログを提供する。

どの Service を呼ぶかは `decide_save_action`(純粋関数)で決める。通常明細と振替の
相互変更は専用の変換処理(既存削除+新規作成)で行い、変換後のIDは新規採番される。
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import replace
from datetime import date
from decimal import Decimal
from enum import StrEnum
from typing import Any

from nicegui import ui

from app.components.category_selector import HIERARCHY_SEPARATOR, INACTIVE_SUFFIX
from app.components.confirm_dialog import open_confirm_dialog
from app.components.data_table import DataTable, RowAction, TableColumn
from app.components.money_input import format_money
from app.components.notification import notify_exception, notify_success, report_exception
from app.components.page_header import page_header
from app.components.transaction_form import (
    STATUS_LABELS,
    TYPE_LABELS,
    TransactionForm,
    TransactionFormValues,
    to_transaction_create,
    to_transaction_update,
    to_transfer_create,
    to_transfer_update,
    values_from_transaction,
)
from app.database import SessionLocal
from app.exceptions import ApplicationError, ValidationError
from app.layout import app_layout
from app.models.enums import CategoryType, TransactionType
from app.schemas.account import AccountRead
from app.schemas.master import CategoryRead
from app.schemas.transaction import (
    DEFAULT_PAGE_SIZE,
    TransactionPage,
    TransactionRead,
    TransactionSearchCriteria,
)
from app.services.account_service import AccountService
from app.services.category_service import CategoryService
from app.services.transaction_service import TransactionService
from app.services.transfer_service import TransferService

ALL_TYPES = ""
_ALL_TYPE_OPTIONS: dict[str, str] = {
    ALL_TYPES: "すべて",
    **{t.value: label for t, label in TYPE_LABELS.items()},
}
_CATEGORY_TYPE_LABELS: dict[CategoryType, str] = {
    CategoryType.INCOME: "収入",
    CategoryType.EXPENSE: "支出",
}

_COLUMNS = (
    TableColumn("date", "取引日"),
    TableColumn("type", "区分"),
    TableColumn("account", "口座"),
    TableColumn("category", "カテゴリ"),
    TableColumn("amount", "金額", align="right"),
    TableColumn("memo", "メモ"),
    TableColumn("status", "状態"),
)


# --- 純粋関数(NiceGUI 非依存) ---------------------------------------------


def parse_date_text(text: str | None, label: str) -> date | None:
    """YYYY-MM-DD 形式の文字列を日付にする。空は None、不正は ValidationError。"""
    value = (text or "").strip()
    if not value:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise ValidationError(f"{label}は YYYY-MM-DD 形式の日付で入力してください。") from None


def parse_type_value(value: str | None) -> TransactionType | None:
    """区分セレクタの値を TransactionType にする。空(すべて)は None。"""
    if not value:
        return None
    try:
        return TransactionType(value)
    except ValueError:
        raise ValidationError("区分が正しくありません。") from None


def build_search_criteria(
    *,
    account_id: int | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
    type_value: str | None = None,
    category_id: int | None = None,
    keyword: str | None = None,
    page: int = 1,
    page_size: int = DEFAULT_PAGE_SIZE,
) -> TransactionSearchCriteria:
    """フィルター入力値から検索条件を作る。空欄は条件なしとして扱う。

    TRANSFER にはカテゴリがないため、区分が振替のときは category_id を無視する。
    """
    transaction_type = parse_type_value(type_value)
    word = (keyword or "").strip()
    return TransactionSearchCriteria(
        account_id=account_id,
        start_date=parse_date_text(start_date, "開始日"),
        end_date=parse_date_text(end_date, "終了日"),
        type=transaction_type,
        category_id=None if transaction_type is TransactionType.TRANSFER else category_id,
        keyword=word or None,
        page=page,
        page_size=page_size,
    )


def format_category(parent_name: str | None, name: str | None) -> str:
    """カテゴリを「親 > 子」で表す。未分類(振替含む)は空文字。"""
    if not name:
        return ""
    if parent_name:
        return f"{parent_name}{HIERARCHY_SEPARATOR}{name}"
    return name


def format_signed_amount(amount: Decimal) -> str:
    """符号付き金額を表示する。正は「+」、負は「-」を付ける。"""
    text = format_money(amount)
    return f"+{text}" if amount > 0 else text


def format_account_cell(item: TransactionRead) -> str:
    """口座列の表示。振替は相手口座を矢印付きで併記する(出金側は→、入金側は←)。"""
    if item.type is not TransactionType.TRANSFER or not item.linked_account_name:
        return item.account_name
    arrow = "→" if item.amount < 0 else "←"
    return f"{item.account_name} ({arrow} {item.linked_account_name})"


def format_type_cell(item: TransactionRead) -> str:
    """区分列の表示。振替は出金・入金の別を併記する。"""
    label = TYPE_LABELS[item.type]
    if item.type is TransactionType.TRANSFER:
        return f"{label}(出金)" if item.amount < 0 else f"{label}(入金)"
    return label


def to_table_row(item: TransactionRead) -> dict[str, Any]:
    """明細DTOを DataTable の行(文字列中心の辞書)へ変換する。"""
    return {
        "id": item.id,
        "date": item.transaction_date.isoformat(),
        "type": format_type_cell(item),
        "account": format_account_cell(item),
        "category": format_category(item.parent_category_name, item.category_name),
        "amount": format_signed_amount(item.amount),
        "memo": item.memo,
        "status": STATUS_LABELS[item.status],
    }


def build_account_filter_options(accounts: Iterable[AccountRead]) -> dict[int, str]:
    """口座フィルターの選択肢。無効な口座の明細も検索できるよう無効口座も含める。"""
    return {a.id: a.name if a.is_active else f"{a.name}{INACTIVE_SUFFIX}" for a in accounts}


def build_category_filter_options(
    categories: Iterable[CategoryRead], type_value: str | None
) -> dict[int, str]:
    """カテゴリフィルターの選択肢(無効カテゴリも含む)。

    - 収入 / 支出: 該当区分のカテゴリを「親 > 子」で返す。
    - すべて: 両区分を「[収入] 親 > 子」のように区分付きで返す。
    - 振替: カテゴリがないため空。
    """
    transaction_type = parse_type_value(type_value)
    if transaction_type is TransactionType.TRANSFER:
        return {}
    all_categories = list(categories)
    by_id = {c.id: c for c in all_categories}
    entries: list[tuple[tuple[str, tuple[int, ...], str], int, str]] = []
    for category in all_categories:
        if transaction_type is not None and category.type.value != transaction_type.value:
            continue
        chain = [category]
        seen = {category.id}
        while chain[0].parent_id is not None and len(chain) < 10:
            parent = by_id.get(chain[0].parent_id)
            if parent is None or parent.id in seen:
                break
            chain.insert(0, parent)
            seen.add(parent.id)
        label = HIERARCHY_SEPARATOR.join(c.name for c in chain)
        if transaction_type is None:
            label = f"[{_CATEGORY_TYPE_LABELS[category.type]}] {label}"
        if not category.is_active:
            label += INACTIVE_SUFFIX
        sort_key = (
            category.type.value,
            tuple(c.display_order for c in chain),
            label,
        )
        entries.append((sort_key, category.id, label))
    entries.sort(key=lambda entry: entry[0])
    return {category_id: label for _, category_id, label in entries}


class SaveAction(StrEnum):
    """保存ボタンで呼び出すユースケース。"""

    CREATE_NORMAL = "create_normal"
    CREATE_TRANSFER = "create_transfer"
    UPDATE_NORMAL = "update_normal"
    UPDATE_TRANSFER = "update_transfer"
    CONVERT_TO_TRANSFER = "convert_to_transfer"
    CONVERT_TO_NORMAL = "convert_to_normal"


_CONVERSION_ACTIONS = frozenset({SaveAction.CONVERT_TO_TRANSFER, SaveAction.CONVERT_TO_NORMAL})
BALANCE_NOTE = "口座残高は自動では更新されません。必要な場合は口座画面で残高を更新してください。"
TRANSFER_EDIT_NOTE = "振替の編集は、出金側・入金側のペアの両方に反映されます。"
TRANSFER_DELETE_NOTE = "振替のペア(出金側と入金側の2件)をまとめて削除します。"
CONVERSION_CONFIRM_MESSAGE = (
    "区分を{src}から{dst}へ変更するため、既存の明細を削除して新しく作り直します。"
    "元に戻すことはできません。\n続行しますか。"
)


def decide_save_action(
    original: TransactionRead | None, values: TransactionFormValues
) -> SaveAction:
    """新規/編集と区分の変更有無から、呼び出す Service 処理を決める。

    通常明細(INCOME/EXPENSE)と振替(TRANSFER)の相互変更は単純 update ではなく変換にする。
    INCOME と EXPENSE の間の変更は通常の update(Service が対応済み)。
    """
    target_is_transfer = values.type is TransactionType.TRANSFER
    if original is None:
        return SaveAction.CREATE_TRANSFER if target_is_transfer else SaveAction.CREATE_NORMAL
    original_is_transfer = original.type is TransactionType.TRANSFER
    if original_is_transfer and target_is_transfer:
        return SaveAction.UPDATE_TRANSFER
    if not original_is_transfer and not target_is_transfer:
        return SaveAction.UPDATE_NORMAL
    return SaveAction.CONVERT_TO_TRANSFER if target_is_transfer else SaveAction.CONVERT_TO_NORMAL


def requires_conversion_confirm(action: SaveAction) -> bool:
    """既存明細の削除と新規作成を伴う変換は、確認ダイアログを必須にする。"""
    return action in _CONVERSION_ACTIONS


def values_on_type_change(
    original: TransactionRead | None,
    current: TransactionFormValues,
    new_type: TransactionType,
) -> TransactionFormValues | None:
    """編集中に区分を切り替えたときの、フォームの置き換え値。変更不要なら None。

    振替から通常明細へ変える場合は、編集を開いた側の明細の口座を初期値にする
    (出金側から開けば出金口座、入金側から開けば入金口座)。金額は絶対額のまま、
    符号は保存時に区分から付く。振替へ戻す場合は元のペアの口座を復元する。
    """
    if original is None or original.type is not TransactionType.TRANSFER:
        return None
    if new_type is TransactionType.TRANSFER:
        restored = values_from_transaction(original)
        return replace(
            current,
            type=new_type,
            account_id=restored.account_id,
            to_account_id=restored.to_account_id,
            category_id=None,
        )
    return replace(
        current,
        type=new_type,
        account_id=original.account_id,
        to_account_id=None,
        category_id=None,
    )


def summarize_page(page: TransactionPage) -> str:
    """総件数と表示範囲の文言を作る。"""
    if page.total_count == 0:
        return "該当する明細はありません。"
    first = (page.page - 1) * page.page_size + 1
    last = first + len(page.items) - 1
    return (
        f"全 {page.total_count} 件中 {first}〜{last} 件を表示 "
        f"({page.page} / {page.total_pages} ページ)"
    )


# --- 画面 -----------------------------------------------------------------


def register_transaction_page() -> None:
    """明細一覧のページルートを登録する。"""

    @ui.page("/transactions", title="明細 | 口座管理アプリ", language="ja")
    def transaction_page() -> None:
        service = TransactionService(SessionLocal)
        account_service = AccountService(SessionLocal)
        category_service = CategoryService(SessionLocal)
        transfer_service = TransferService(SessionLocal)

        categories: list[CategoryRead] = []
        accounts: list[AccountRead] = []
        # 表示中ページの明細(編集ダイアログの初期値用)と現在のページ番号
        items_by_id: dict[int, TransactionRead] = {}
        current_page = {"number": 1}
        # 「検索」押下時点の条件。ページ移動はこの条件を使う(入力途中の値は反映しない)。
        applied: dict[str, Any] = {}
        syncing = {"pagination": False}

        def load_masters() -> None:
            loaded = account_service.list_accounts(include_inactive=True)
            accounts.clear()
            accounts.extend(loaded)
            categories.clear()
            for category_type in (CategoryType.INCOME, CategoryType.EXPENSE):
                categories.extend(
                    category_service.list_categories(category_type, include_inactive=True)
                )
            account_select.set_options(build_account_filter_options(loaded), value=None)

        def refresh_category_options() -> None:
            options = build_category_filter_options(categories, type_select.value)
            current = category_select.value
            category_select.set_options(options, value=current if current in options else None)
            category_select.set_enabled(type_select.value != TransactionType.TRANSFER.value)

        def fetch(page_number: int) -> None:
            search_button.disable()
            table.set_loading(True)
            try:
                criteria = build_search_criteria(**applied, page=page_number)
                result = service.search(criteria)
                if result.total_count > 0 and not result.items and page_number > 1:
                    # 最終ページ超過(削除後など)は最終ページへ寄せる
                    result = service.search(
                        build_search_criteria(**applied, page=result.total_pages)
                    )
            except ApplicationError as error:
                table.set_error(error)
                summary.set_text("")
                notify_exception(error)
                return
            except Exception as exc:
                table.set_error(exc)
                report_exception(exc, "明細一覧の取得")
                return
            finally:
                search_button.enable()
            current_page["number"] = result.page
            items_by_id.clear()
            items_by_id.update({item.id: item for item in result.items})
            table.set_rows([to_table_row(item) for item in result.items])
            summary.set_text(summarize_page(result))
            syncing["pagination"] = True
            try:
                pagination.max = max(1, result.total_pages)
                pagination.value = result.page
                pagination.update()
            finally:
                syncing["pagination"] = False
            pagination.set_visibility(result.total_pages > 1)

        def search() -> None:
            if not search_button.enabled:
                return
            try:
                # 入力値の検証だけ先に行い、不正ならテーブルを変更せず通知する
                values = {
                    "account_id": account_select.value,
                    "start_date": start_input.value,
                    "end_date": end_input.value,
                    "type_value": type_select.value,
                    "category_id": category_select.value,
                    "keyword": keyword_input.value,
                }
                build_search_criteria(**values)
            except ApplicationError as error:
                notify_exception(error)
                return
            applied.clear()
            applied.update(values)
            fetch(1)

        def clear_filters() -> None:
            account_select.value = None
            start_input.value = ""
            end_input.value = ""
            type_select.value = ALL_TYPES
            category_select.value = None
            keyword_input.value = ""
            applied.clear()
            fetch(1)

        def on_page_change(event: Any) -> None:
            if syncing["pagination"] or event.value is None:
                return
            fetch(int(event.value))

        def row_context(row: Mapping[str, Any]) -> int:
            """行から明細IDを返す(P4-11 の編集・削除で利用する)。"""
            return int(row["id"])

        def build_save_call(
            action: SaveAction, original: TransactionRead | None, values: TransactionFormValues
        ) -> Callable[[], str]:
            """入力値を検証してDTOを作り、Service 呼出しと成功メッセージを返す関数を作る。"""
            original_id = original.id if original is not None else 0
            if action is SaveAction.CREATE_NORMAL:
                create_data = to_transaction_create(values)
                return lambda: (service.create(create_data), "明細を登録しました。")[1]
            if action is SaveAction.CREATE_TRANSFER:
                transfer_data = to_transfer_create(values)
                return lambda: (transfer_service.create(transfer_data), "振替を登録しました。")[1]
            if action is SaveAction.UPDATE_NORMAL:
                update_data = to_transaction_update(values)
                return lambda: (
                    service.update(original_id, update_data),
                    "明細を更新しました。",
                )[1]
            if action is SaveAction.UPDATE_TRANSFER:
                transfer_update = to_transfer_update(values)
                return lambda: (
                    transfer_service.update(original_id, transfer_update),
                    "振替を更新しました(ペアの両方に反映)。",
                )[1]
            if action is SaveAction.CONVERT_TO_TRANSFER:
                convert_transfer = to_transfer_create(values)
                return lambda: (
                    transfer_service.convert_to_transfer(original_id, convert_transfer),
                    "振替に変更しました(ペアを新規作成)。",
                )[1]
            convert_normal = to_transaction_create(values)
            return lambda: (
                transfer_service.convert_to_normal(original_id, convert_normal),
                "通常明細に変更しました(振替ペアを削除して新規作成)。",
            )[1]

        def run_operation(operation: Callable[[], str], context: str) -> bool:
            """Service 操作を実行し、成否を返す。成功時は通知して一覧を再読み込みする。"""
            try:
                message = operation()
            except ApplicationError as error:
                notify_exception(error)
                return False
            except Exception as exc:
                report_exception(exc, context)
                return False
            notify_success(message)
            fetch(current_page["number"])
            return True

        def open_transaction_dialog(original: TransactionRead | None) -> None:
            """新規登録(original=None)または編集のダイアログを開く。"""
            is_edit = original is not None
            is_transfer_edit = original is not None and original.type is TransactionType.TRANSFER
            initial = values_from_transaction(original) if original is not None else None
            dialog = ui.dialog()
            busy = {"value": False}
            with dialog, ui.card().classes("w-[460px] max-w-[92vw] p-6 gap-3"):
                ui.label("明細の編集" if is_edit else "明細の新規登録").classes("text-lg font-bold")
                hint = ui.label(TRANSFER_EDIT_NOTE).classes("text-xs text-slate-600")
                hint.set_visibility(is_transfer_edit)
                guard = {"syncing": False}

                def on_type_change(new_type: TransactionType) -> None:
                    hint.set_visibility(
                        original is not None
                        and original.type is TransactionType.TRANSFER
                        and new_type is TransactionType.TRANSFER
                    )
                    if guard["syncing"]:
                        return
                    replacement = values_on_type_change(original, form.get_draft_values(), new_type)
                    if replacement is None:
                        return
                    guard["syncing"] = True
                    try:
                        form.set_values(replacement, keep_free_text=True)
                    finally:
                        guard["syncing"] = False

                form = TransactionForm(accounts, categories, initial, on_type_change=on_type_change)
                ui.label(BALANCE_NOTE).classes("text-xs text-slate-500")
                with ui.row().classes("w-full justify-end gap-3"):
                    cancel_button = ui.button("キャンセル", on_click=dialog.close).props("flat")
                    save_button = ui.button("保存", icon="save").props("no-caps")

            def set_busy(value: bool) -> None:
                busy["value"] = value
                form.set_enabled(not value)
                save_button.set_enabled(not value)
                cancel_button.set_enabled(not value)

            def execute(operation: Callable[[], str]) -> None:
                set_busy(True)
                try:
                    success = run_operation(operation, "明細の保存")
                finally:
                    set_busy(False)
                if success:
                    dialog.close()

            def on_save() -> None:
                if busy["value"]:
                    return
                try:
                    values = form.get_values()
                    action = decide_save_action(original, values)
                    operation = build_save_call(action, original, values)
                except ApplicationError as error:
                    notify_exception(error)
                    return
                if requires_conversion_confirm(action):
                    source = original.type if original is not None else values.type
                    open_confirm_dialog(
                        "区分変更の確認",
                        CONVERSION_CONFIRM_MESSAGE.format(
                            src=TYPE_LABELS[source], dst=TYPE_LABELS[values.type]
                        ),
                        lambda: execute(operation),
                        confirm_label="変更する",
                        danger=True,
                    )
                    return
                execute(operation)

            save_button.on_click(on_save)
            dialog.open()

        def open_edit(row: Mapping[str, Any]) -> None:
            item = items_by_id.get(row_context(row))
            if item is None:
                notify_exception(
                    ValidationError("対象の明細が見つかりません。再検索してください。")
                )
                return
            open_transaction_dialog(item)

        def open_delete(row: Mapping[str, Any]) -> None:
            item = items_by_id.get(row_context(row))
            if item is None:
                notify_exception(
                    ValidationError("対象の明細が見つかりません。再検索してください。")
                )
                return
            is_transfer = item.type is TransactionType.TRANSFER
            summary_text = (
                f"{item.transaction_date.isoformat()} / {item.account_name} / "
                f"{format_signed_amount(item.amount)}"
            )
            message = f"{summary_text}\n"
            message += TRANSFER_DELETE_NOTE if is_transfer else "この明細を削除します。"
            message += f"\n元に戻せません。{BALANCE_NOTE}"

            def do_delete() -> None:
                def operation() -> str:
                    if is_transfer:
                        transfer_service.delete(item.id)
                        return "振替ペアを削除しました。"
                    service.delete(item.id)
                    return "明細を削除しました。"

                run_operation(operation, "明細の削除")

            open_confirm_dialog(
                "明細の削除",
                message,
                do_delete,
                confirm_label="削除",
                danger=True,
            )

        row_actions = (
            RowAction("edit", "編集", open_edit, icon="edit"),
            RowAction("delete", "削除", open_delete, icon="delete", danger=True),
        )

        with app_layout(active_path="/transactions"):
            with ui.row().classes("w-full items-start justify-between gap-4"):
                page_header("明細", "収入・支出・振替の明細を検索・確認します。")
                ui.button(
                    "新規登録", icon="add", on_click=lambda: open_transaction_dialog(None)
                ).props("no-caps")

            with ui.card().classes("w-full p-4 gap-3"):
                with ui.row().classes("w-full items-end gap-3"):
                    account_select = (
                        ui.select({}, label="口座", with_input=True, clearable=True)
                        .props("outlined dense")
                        .classes("w-56")
                    )
                    start_input = (
                        ui.input("開始日").props("outlined dense type=date").classes("w-40")
                    )
                    end_input = ui.input("終了日").props("outlined dense type=date").classes("w-40")
                    type_select = (
                        ui.select(_ALL_TYPE_OPTIONS, label="区分", value=ALL_TYPES)
                        .props("outlined dense")
                        .classes("w-32")
                    )
                    category_select = (
                        ui.select({}, label="カテゴリ", with_input=True, clearable=True)
                        .props("outlined dense")
                        .classes("w-64")
                    )
                    keyword_input = (
                        ui.input("キーワード(メモ)")
                        .props("outlined dense clearable")
                        .classes("w-56")
                    )
                with ui.row().classes("gap-3"):
                    search_button = ui.button("検索", icon="search", on_click=search).props(
                        "no-caps"
                    )
                    ui.button("条件クリア", icon="filter_alt_off", on_click=clear_filters).props(
                        "flat no-caps"
                    )
                type_select.on_value_change(lambda _: refresh_category_options())

            summary = ui.label("").classes("text-sm text-slate-600")
            table = DataTable(
                _COLUMNS,
                actions=row_actions,
                page_size=None,
                empty_message="条件に一致する明細がありません。",
            )
            pagination = ui.pagination(1, 1, direction_links=True, on_change=on_page_change)
            pagination.props("boundary-links")
            pagination.set_visibility(False)

            try:
                load_masters()
            except ApplicationError as error:
                table.set_error(error)
            else:
                refresh_category_options()
                fetch(1)
