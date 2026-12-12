"""明細一括編集画面(/bulk-edit)。

実装方式: ui.aggrid ではなく、行ごとの NiceGUI 入力要素(ui.input / ui.select)で
グリッドを組む。理由は次のとおり。
- セル単位のエラー表示(Quasar の error / error-message)を Python 側から確実に制御できる。
- 区分に応じたカテゴリ選択肢の切替、振替時の入力欄の有効・無効を Python だけで書ける。
- 既存の category_selector / account_selector / money_input の純粋関数を再利用できる。
表示性能は、画面に描画する行を GRID_PAGE_SIZE 行ずつのページに分けて抑える。
行の全体は BulkGrid(app.views.bulk_edit_model)が保持するため、数百行でも編集・検証・保存は
全行を対象に動作する。
"""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import date, timedelta
from typing import Any, Protocol

from nicegui import ui

from app.components.account_selector import build_account_options
from app.components.category_selector import build_category_options
from app.components.confirm_dialog import open_confirm_dialog
from app.components.notification import (
    error_message,
    notify_exception,
    notify_success,
    notify_warning,
    report_exception,
)
from app.components.page_header import page_header
from app.components.transaction_form import STATUS_LABELS, TYPE_LABELS
from app.database import SessionLocal
from app.exceptions import ApplicationError, ValidationError
from app.layout import app_layout
from app.models.enums import CategoryType, TransactionStatus, TransactionType
from app.schemas.account import AccountRead
from app.schemas.bulk_edit import (
    FIELD_AMOUNT,
    FIELD_CATEGORY,
    FIELD_DATE,
    FIELD_MEMO,
    FIELD_STATUS,
    FIELD_TRANSFER_ACCOUNT,
    FIELD_TYPE,
    BulkRowError,
    BulkRowState,
)
from app.schemas.csv_import import ImportDraft
from app.schemas.master import CategoryRead
from app.schemas.transaction import MAX_PAGE_SIZE, TransactionPage, TransactionSearchCriteria
from app.services.account_service import AccountService
from app.services.bulk_edit_service import BulkEditService
from app.services.category_service import CategoryService
from app.services.import_session_store import get_import_session_store
from app.services.transaction_service import TransactionService
from app.views.bulk_edit_model import (
    BALANCE_MISSING_TEXT,
    HISTORY_NOTE,
    IMPORT_BACK_PATH,
    TRANSFER_SIGN_NOTE,
    BulkGrid,
    GridRow,
    GridSummary,
    RowErrors,
    apply_type_change,
    can_save,
    category_enabled,
    count_error_rows,
    distribute_errors,
    effective_update_balance,
    format_balance_choice,
    format_import_confirm_message,
    format_import_meta,
    is_balance_mismatch_error,
    row_from_draft,
    row_from_transaction,
    row_state,
    transfer_account_enabled,
)
from app.views.transactions import BALANCE_NOTE, parse_date_text

GRID_PAGE_SIZE = 50
MAX_LOAD_ROWS = 1000
DRAFT_EXPIRED_MESSAGE = "取込データの有効期限が切れました。再取込してください。"
SAVE_BLOCKED_MESSAGE = "1件でもエラーがあるため保存していません。"
SAVE_FAILED_MESSAGE = "保存に失敗しました。全体が失敗したため、1件も保存されていません。"
RELOAD_HINT = "「再読込」で最新の状態を読み込み直してください(編集中の内容は破棄されます)。"
LEAVE_MESSAGE = "保存されていない変更があります。破棄して移動しますか。"
NO_CHANGES_MESSAGE = "保存する変更がありません。"
NO_OPTION_LABEL = "（選択不可）"

_ENABLE_LEAVE_GUARD_JS = (
    "window.onbeforeunload = (e) => { e.preventDefault(); e.returnValue = ''; return ''; };"
)
_DISABLE_LEAVE_GUARD_JS = "window.onbeforeunload = null;"

_STATE_BADGES: dict[BulkRowState | None, tuple[str, str]] = {
    BulkRowState.NEW: ("新規", "bg-green-600 text-white"),
    BulkRowState.CHANGED: ("変更", "bg-amber-500 text-white"),
    BulkRowState.DELETED: ("削除予定", "bg-red-600 text-white"),
    None: ("", "bg-transparent text-transparent"),
}
_ROW_CLASSES: dict[BulkRowState | None, str] = {
    BulkRowState.NEW: "bg-green-50 border-green-200",
    BulkRowState.CHANGED: "bg-amber-50 border-amber-200",
    BulkRowState.DELETED: "bg-red-50 border-red-200 opacity-70",
    None: "bg-white border-slate-200",
}
_BADGE_BASE_CLASSES = "text-xs px-2 py-0.5 rounded w-full self-center text-center"
_ROW_BASE_CLASSES = "w-full border rounded px-2 py-1"

# 見出しと各行で共有する列定義(キー, 見出し, 幅)。幅は固定値で、メモだけ範囲を持つ。
GRID_COLUMNS: tuple[tuple[str, str, str], ...] = (
    ("no", "#", "2rem"),
    ("badge", "状態", "4.5rem"),
    (FIELD_DATE, "取引日", "9rem"),
    (FIELD_TYPE, "区分", "6.5rem"),
    (FIELD_AMOUNT, "金額(符号付き)", "8rem"),
    (FIELD_CATEGORY, "カテゴリ", "13rem"),
    (FIELD_MEMO, "メモ", "minmax(12rem, 20rem)"),
    (FIELD_STATUS, "状態(確定/保留)", "6.5rem"),
    (FIELD_TRANSFER_ACCOUNT, "振替先口座", "11rem"),
    ("ops", "操作", "7rem"),
)


def grid_template_columns() -> str:
    """見出しと行で共有する grid-template-columns の値。"""
    return " ".join(width for _, _, width in GRID_COLUMNS)


def row_grid_style() -> str:
    return f"display: grid; grid-template-columns: {grid_template_columns()}; column-gap: 0.5rem;"


# --- 純粋関数(NiceGUI 非依存) ---------------------------------------------


class _Searcher(Protocol):
    def search(self, criteria: TransactionSearchCriteria) -> TransactionPage: ...


def fetch_existing_rows(
    service: _Searcher,
    account_id: int,
    start_date: date | None,
    end_date: date | None,
    next_key: Callable[[], int],
    *,
    max_rows: int = MAX_LOAD_ROWS,
) -> list[GridRow]:
    """対象口座・期間の既存明細を全ページ読み込み、未変更の行にする。

    件数が max_rows を超える場合は ValidationError(期間を絞るよう促す)。
    """
    rows: list[GridRow] = []
    page = 1
    while True:
        result = service.search(
            TransactionSearchCriteria(
                account_id=account_id,
                start_date=start_date,
                end_date=end_date,
                page=page,
                page_size=MAX_PAGE_SIZE,
            )
        )
        if result.total_count > max_rows:
            raise ValidationError(
                f"対象が {max_rows} 件を超えています({result.total_count} 件)。"
                "期間を絞って読み込んでください。"
            )
        rows.extend(row_from_transaction(item, next_key()) for item in result.items)
        if page >= result.total_pages or not result.items:
            return rows
        page += 1


def ensure_option(options: dict[int, str], value: int | None) -> dict[int, str]:
    """選択値が選択肢にない場合(区分不一致など)も ui.select が壊れないよう補う。"""
    if value is None or value in options:
        return options
    return {**options, value: NO_OPTION_LABEL}


def total_pages_for(row_count: int, page_size: int = GRID_PAGE_SIZE) -> int:
    return max(1, math.ceil(row_count / page_size))


def page_slice(
    rows: Sequence[GridRow], page: int, page_size: int = GRID_PAGE_SIZE
) -> list[GridRow]:
    """1始まりのページ番号に対応する行を返す。範囲外は最終ページへ寄せる。"""
    page = max(1, min(page, total_pages_for(len(rows), page_size)))
    return list(rows[(page - 1) * page_size : page * page_size])


def page_of_index(index: int, page_size: int = GRID_PAGE_SIZE) -> int:
    return index // page_size + 1


def format_summary(summary: GridSummary, row_count: int) -> str:
    return (
        f"追加 {summary.new_count} 件 / 変更 {summary.changed_count} 件 / "
        f"削除 {summary.deleted_count} 件(全 {row_count} 行)"
    )


def format_confirm_message(summary: GridSummary) -> str:
    return (
        f"次の内容で保存します。\n追加 {summary.new_count} 件 / "
        f"変更 {summary.changed_count} 件 / 削除 {summary.deleted_count} 件\n"
        f"振替は出金側・入金側のペアで反映されます。1件でも失敗した場合は全体を取り消します。\n"
        f"{BALANCE_NOTE}"
    )


def failure_text(message: str) -> tuple[str, bool]:
    """保存失敗の画面文言と、再読込の案内が必要か(他の操作で変更・削除された場合)を返す。"""
    needs_reload = "再読込" in message
    text = f"{SAVE_FAILED_MESSAGE}\n{message}"
    if needs_reload:
        text += f"\n{RELOAD_HINT}"
    return text, needs_reload


def first_error_index(grid: BulkGrid, errors: Mapping[int, RowErrors]) -> int | None:
    """エラーのある最初の行の位置(0始まり)。"""
    for index, row in enumerate(grid.rows):
        entry = errors.get(row.key)
        if entry is not None and not entry.is_empty():
            return index
    return None


def draft_period(rows: Sequence[GridRow]) -> tuple[date, date] | None:
    """取込行の取引日の範囲(保存後の再読込期間に使う)。日付なしなら None。"""
    dates: list[date] = []
    for row in rows:
        try:
            dates.append(date.fromisoformat(row.date_text.strip()))
        except ValueError:
            continue
    return (min(dates), max(dates)) if dates else None


def month_range(today: date) -> tuple[date, date]:
    first = today.replace(day=1)
    next_first = (first + timedelta(days=32)).replace(day=1)
    return first, next_first - timedelta(days=1)


@dataclass(slots=True)
class _Widgets:
    """描画中の1行分の要素。"""

    container: ui.element
    badge: ui.label
    cells: dict[str, Any] = field(default_factory=dict)
    row_error: ui.label | None = None
    row_no: ui.label | None = None


# --- 画面 -----------------------------------------------------------------


def _icon_button(icon: str, tooltip: str, on_click: Callable[[], None]) -> None:
    ui.button(icon=icon, on_click=on_click).props("flat dense round size=sm").tooltip(tooltip)


def register_bulk_edit_page() -> None:
    """一括編集のページルートを登録する。"""

    @ui.page("/bulk-edit", title="明細一括編集 | 口座管理アプリ", language="ja")
    def bulk_edit_page(draft: str | None = None) -> None:
        transaction_service = TransactionService(SessionLocal)
        account_service = AccountService(SessionLocal)
        category_service = CategoryService(SessionLocal)
        bulk_service = BulkEditService(SessionLocal)

        client = ui.context.client  # ハンドラ内で要素が消えても使えるよう、構築時に保持する
        grid = BulkGrid()
        accounts: list[AccountRead] = []
        categories: list[CategoryRead] = []
        errors: dict[int, RowErrors] = {}
        widgets: dict[int, _Widgets] = {}
        state: dict[str, Any] = {
            "account_id": None,
            "draft_token": None,
            "draft_file": "",
            "draft": None,
            "page": 1,
            "guard": False,
            "busy": False,
            "syncing": False,
        }

        # --- 離脱警告 ---

        def sync_guard(*, force: bool = False) -> None:
            if not client.has_socket_connection:
                return  # 接続前は実行できない。接続後のタイマーで改めて同期する
            dirty = grid.is_dirty()
            if dirty == state["guard"] and not force:
                return
            state["guard"] = dirty
            client.run_javascript(_ENABLE_LEAVE_GUARD_JS if dirty else _DISABLE_LEAVE_GUARD_JS)

        def leave(path: str) -> None:
            client.run_javascript(_DISABLE_LEAVE_GUARD_JS)
            with client:
                ui.navigate.to(path)

        def navigate(path: str) -> None:
            if grid.is_dirty():
                open_confirm_dialog(
                    "未保存の変更",
                    LEAVE_MESSAGE,
                    lambda: leave(path),
                    confirm_label="破棄して移動",
                    danger=True,
                )
                return
            ui.navigate.to(path)

        def confirm_discard(action: Callable[[], None]) -> None:
            """未保存の変更があれば破棄の確認を挟んで action を実行する。"""
            if not grid.is_dirty():
                action()
                return
            open_confirm_dialog(
                "未保存の変更",
                "保存されていない変更は破棄されます。続行しますか。",
                action,
                confirm_label="破棄して続行",
                danger=True,
            )

        # --- 状態表示 ---

        def refresh_summary() -> None:
            summary_label.set_text(format_summary(grid.summary(), len(grid.rows)))

        def set_banner(text: str, kind: str = "error") -> None:
            colors = {
                "error": "bg-red-50 text-red-800 border-red-300",
                "success": "bg-green-50 text-green-800 border-green-300",
                "info": "bg-blue-50 text-blue-800 border-blue-300",
            }
            banner.classes(replace=f"w-full p-3 border rounded whitespace-pre-line {colors[kind]}")
            banner.set_text(text)
            banner.set_visibility(bool(text))

        def clear_banner() -> None:
            banner.set_visibility(False)
            reload_button.set_visibility(False)
            back_to_import_button.set_visibility(False)

        def draft_update_balance() -> bool:
            draft: ImportDraft | None = state["draft"]
            return draft is not None and effective_update_balance(
                draft.update_balance, draft.balance_adoption
            )

        def refresh_draft_panel() -> None:
            draft: ImportDraft | None = state["draft"]
            draft_panel.set_visibility(draft is not None)
            if draft is None:
                return
            draft_meta_label.set_text(
                format_import_meta(draft.source_file_name, draft.skip_count, draft.error_count)
            )
            adoption = draft.balance_adoption
            balance_checkbox.set_enabled(adoption is not None and not state["busy"])
            balance_label.set_text(
                format_balance_choice(draft.update_balance, adoption)
                if adoption is not None
                else BALANCE_MISSING_TEXT
            )

        def on_balance_toggle(event: Any) -> None:
            draft: ImportDraft | None = state["draft"]
            if draft is None or state["syncing"]:
                return
            state["draft"] = replace(draft, update_balance=bool(event.value))
            refresh_draft_panel()

        # --- 行の描画 ---

        def category_options_for(row: GridRow) -> dict[int, str]:
            options = build_category_options(
                categories, row.type, current_category_id=row.category_id
            )
            return ensure_option(options, row.category_id)

        def transfer_options_for(row: GridRow) -> dict[int, str]:
            options = build_account_options(
                accounts,
                current_account_id=row.transfer_account_id,
                exclude_account_id=state["account_id"],
            )
            return ensure_option(options, row.transfer_account_id)

        def apply_row_state(row: GridRow) -> None:
            view = widgets.get(row.key)
            if view is None:
                return
            row_st = row_state(row)
            text, badge_classes = _STATE_BADGES[row_st]
            view.badge.set_text(text)
            view.badge.classes(replace=f"{_BADGE_BASE_CLASSES} {badge_classes}")
            view.container.classes(replace=f"{_ROW_BASE_CLASSES} {_ROW_CLASSES[row_st]}")
            active = not row.deleted
            for name, element in view.cells.items():
                if name == FIELD_CATEGORY:
                    element.set_enabled(active and category_enabled(row.type))
                elif name == FIELD_TRANSFER_ACCOUNT:
                    element.set_enabled(active and transfer_account_enabled(row.type))
                else:
                    element.set_enabled(active)
            apply_row_errors(row)

        def apply_row_errors(row: GridRow) -> None:
            view = widgets.get(row.key)
            if view is None:
                return
            entry = errors.get(row.key) or RowErrors()
            for name, element in view.cells.items():
                message = entry.cells.get(name)
                element.props.set_bool("error", message is not None)
                element.props.set_optional("error-message", message)
            if view.row_error is not None:
                view.row_error.set_text(" / ".join(entry.row))
                view.row_error.set_visibility(bool(entry.row))

        def on_cell_changed(row: GridRow, name: str) -> None:
            entry = errors.get(row.key)
            if entry is not None:
                entry.cells.pop(name, None)
            apply_row_state(row)
            refresh_summary()
            sync_guard()

        def on_type_changed(row: GridRow, value: Any) -> None:
            if state["syncing"]:
                return
            view = widgets[row.key]
            apply_type_change(row, TransactionType(value) if value else None)
            state["syncing"] = True
            try:
                view.cells[FIELD_CATEGORY].set_options(category_options_for(row), value=None)
                view.cells[FIELD_TRANSFER_ACCOUNT].set_options(
                    transfer_options_for(row), value=None
                )
            finally:
                state["syncing"] = False
            on_cell_changed(row, FIELD_TYPE)

        def bind(
            row: GridRow, name: str, attr: str, convert: Callable[[Any], Any]
        ) -> Callable[[Any], None]:
            def handler(event: Any) -> None:
                if state["syncing"]:
                    return
                setattr(row, attr, convert(event.value))
                on_cell_changed(row, name)

            return handler

        def in_client(action: Callable[[], None]) -> Callable[[], None]:
            """行ボタン用。ハンドラ内で押された要素ごと行が消えても、client の文脈で実行する。"""

            def wrapped() -> None:
                with client:
                    action()

            return wrapped

        def build_row(row: GridRow, number: int) -> None:
            with ui.element("div").classes("w-full gap-0"):
                with ui.element("div").classes(_ROW_BASE_CLASSES).style(row_grid_style()) as box:
                    row_no = ui.label(str(number)).classes(
                        "w-full text-right text-xs text-slate-500 pt-2"
                    )
                    badge = ui.label("")
                    view = _Widgets(box, badge, row_no=row_no)
                    widgets[row.key] = view
                    cells = view.cells
                    cell_props = "dense outlined hide-bottom-space"
                    cells[FIELD_DATE] = (
                        ui.input(
                            value=row.date_text, on_change=bind(row, FIELD_DATE, "date_text", str)
                        )
                        .props(f"{cell_props} type=date debounce=300")
                        .classes("w-full")
                    )
                    cells[FIELD_TYPE] = (
                        ui.select(
                            dict(TYPE_LABELS),
                            value=row.type,
                            on_change=lambda e, r=row: on_type_changed(r, e.value),
                        )
                        .props(f"{cell_props} options-dense")
                        .classes("w-full")
                    )
                    cells[FIELD_AMOUNT] = (
                        ui.input(
                            value=row.amount_text,
                            placeholder="例 -1,000",
                            on_change=bind(row, FIELD_AMOUNT, "amount_text", str),
                        )
                        .props(f"{cell_props} input-class=text-right debounce=300")
                        .classes("w-full")
                    )
                    cells[FIELD_CATEGORY] = (
                        ui.select(
                            category_options_for(row),
                            value=row.category_id,
                            with_input=True,
                            clearable=True,
                            on_change=bind(row, FIELD_CATEGORY, "category_id", lambda v: v),
                        )
                        .props(f"{cell_props} options-dense")
                        .classes("w-full")
                    )
                    cells[FIELD_MEMO] = (
                        ui.input(value=row.memo, on_change=bind(row, FIELD_MEMO, "memo", str))
                        .props(f"{cell_props} debounce=300")
                        .classes("w-full")
                    )
                    cells[FIELD_STATUS] = (
                        ui.select(
                            dict(STATUS_LABELS),
                            value=row.status,
                            on_change=bind(row, FIELD_STATUS, "status", TransactionStatus),
                        )
                        .props(f"{cell_props} options-dense")
                        .classes("w-full")
                    )
                    cells[FIELD_TRANSFER_ACCOUNT] = (
                        ui.select(
                            transfer_options_for(row),
                            value=row.transfer_account_id,
                            with_input=True,
                            clearable=True,
                            on_change=bind(
                                row, FIELD_TRANSFER_ACCOUNT, "transfer_account_id", lambda v: v
                            ),
                        )
                        .props(f"{cell_props} options-dense")
                        .classes("w-full")
                    )
                    with ui.row().classes("gap-0 no-wrap items-center"):
                        _icon_button(
                            "vertical_align_top",
                            "上に行を挿入",
                            in_client(lambda: insert(row, True)),
                        )
                        _icon_button(
                            "vertical_align_bottom",
                            "下に行を挿入",
                            in_client(lambda: insert(row, False)),
                        )
                        if row.deleted:
                            _icon_button("undo", "削除予定の解除", in_client(lambda: restore(row)))
                        elif row.is_existing:
                            _icon_button("delete", "削除予定にする", in_client(lambda: remove(row)))
                        else:
                            _icon_button(
                                "close", "この新規行を取り消す", in_client(lambda: remove(row))
                            )
                row_error = ui.label("").classes("w-full text-xs text-red-700 px-2")
                row_error.set_visibility(False)
                view.row_error = row_error
            apply_row_state(row)

        def render_rows() -> None:
            """現在のページの行を描画し直す。"""
            pages = total_pages_for(len(grid.rows))
            state["page"] = max(1, min(state["page"], pages))
            with rows_container:
                rows_container.clear()
                widgets.clear()
                if not grid.rows:
                    ui.label("明細がありません。読込するか、行を追加してください。").classes(
                        "text-sm text-slate-500 p-4"
                    )
                header_classes = "w-full px-2 py-1 border border-transparent text-xs font-bold"
                with ui.element("div").classes(header_classes).style(row_grid_style()):
                    for key, text, _ in GRID_COLUMNS:
                        align = "text-right" if key == "no" else ""
                        ui.label(text).classes(f"text-slate-600 {align}")
                first = (state["page"] - 1) * GRID_PAGE_SIZE
                for offset, row in enumerate(page_slice(grid.rows, state["page"])):
                    build_row(row, first + offset + 1)
            pagination.max = pages
            state["syncing"] = True
            try:
                pagination.value = state["page"]
            finally:
                state["syncing"] = False
            pagination.set_visibility(pages > 1)
            refresh_summary()
            sync_guard()

        def on_page_change(event: Any) -> None:
            if state["syncing"] or event.value is None:
                return
            state["page"] = int(event.value)
            render_rows()

        # --- 行操作 ---

        def require_account() -> int | None:
            account_id: int | None = state["account_id"]
            if account_id is None:
                notify_warning("先に対象口座を選択して読込してください。")
            return account_id

        def add_blank(at_top: bool) -> None:
            if require_account() is None:
                return
            row = grid.prepend_blank() if at_top else grid.append_blank()
            state["page"] = page_of_index(grid.index_of(row.key))
            errors.clear()
            render_rows()

        def insert(row: GridRow, before: bool) -> None:
            new_row = grid.insert_before(row.key) if before else grid.insert_after(row.key)
            state["page"] = page_of_index(grid.index_of(new_row.key))
            errors.clear()  # 行番号がずれるため、前回の検証結果は破棄する
            render_rows()

        def remove(row: GridRow) -> None:
            grid.remove_or_mark(row.key)
            errors.clear()
            render_rows()

        def restore(row: GridRow) -> None:
            grid.restore(row.key)
            render_rows()

        # --- 読込 ---

        def load_masters() -> None:
            accounts.clear()
            accounts.extend(account_service.list_accounts(include_inactive=True))
            categories.clear()
            for category_type in (CategoryType.INCOME, CategoryType.EXPENSE):
                categories.extend(
                    category_service.list_categories(category_type, include_inactive=True)
                )
            # Q4: 無効口座は選択肢にしない(無効口座の明細は参照のみで、一括編集の対象外)
            account_select.set_options(build_account_options(accounts), value=None)

        def reset_grid(rows: list[GridRow]) -> None:
            grid.rows[:] = rows
            errors.clear()
            state["page"] = 1
            clear_banner()
            render_rows()

        def load_existing() -> None:
            account_id = account_select.value
            if account_id is None:
                notify_warning("対象口座を選択してください。")
                return
            try:
                start = parse_date_text(start_input.value, "開始日")
                end = parse_date_text(end_input.value, "終了日")
                rows = fetch_existing_rows(
                    transaction_service, account_id, start, end, grid.new_key
                )
            except ApplicationError as error:
                notify_exception(error)
                return
            except Exception as exc:
                report_exception(exc, "明細の読込")
                return
            state["account_id"] = account_id
            reset_grid(rows)

        def on_load_click() -> None:
            confirm_discard(load_existing)

        def init_from_draft(token: str) -> None:
            stored = get_import_session_store().get(token)
            if stored is None:
                set_banner(DRAFT_EXPIRED_MESSAGE)
                return
            active_ids = {a.id for a in accounts if a.is_active}
            if stored.account_id not in active_ids:
                set_banner("取込先の口座が無効になっているため、読み込めません。")
                return
            state["account_id"] = stored.account_id
            state["draft_token"] = token
            state["draft_file"] = stored.source_file_name
            state["draft"] = stored
            account_select.set_value(stored.account_id)
            account_select.set_enabled(False)
            start_input.set_enabled(False)
            end_input.set_enabled(False)
            load_button.set_visibility(False)
            rows = [row_from_draft(d, grid.new_key()) for d in stored.rows]
            reset_grid(rows)
            state["syncing"] = True
            try:
                balance_checkbox.set_value(stored.update_balance)
            finally:
                state["syncing"] = False
            refresh_draft_panel()
            set_banner(
                f"CSV取込データ({stored.source_file_name or 'ファイル名なし'})の {len(rows)} 行を"
                "新規行として読み込みました。保存するまでDBには登録されません。"
                "この画面を離れると未保存の取込データは失われます。",
                "info",
            )

        # --- 検証・保存 ---

        def show_errors(
            raw: Sequence[BulkRowError],
            local: Sequence[BulkRowError],
            key_map: dict[int, int],
        ) -> None:
            errors.clear()
            errors.update(distribute_errors(raw, local, key_map))
            index = first_error_index(grid, errors)
            if index is not None:
                state["page"] = page_of_index(index)
            render_rows()

        def run_validation() -> bool:
            """検証して結果を画面に反映する。保存可能なら True。"""
            account_id = require_account()
            if account_id is None:
                return False
            build = grid.build_drafts()
            try:
                result = bulk_service.validate(account_id, build.drafts)
            except ApplicationError as error:
                notify_exception(error)
                return False
            except Exception as exc:
                report_exception(exc, "明細の検証")
                return False
            show_errors(result.errors, build.local_errors, build.key_by_row_no)
            has_errors = bool(result.errors) or bool(build.local_errors)
            if has_errors:
                set_banner(
                    f"{count_error_rows(errors)} 行にエラーがあります。"
                    "該当のセルと行を確認してください。",
                )
                return False
            return True

        def set_busy(value: bool) -> None:
            state["busy"] = value
            balance_checkbox.set_enabled(not value and state["draft"] is not None)
            for button in (
                validate_button,
                save_button,
                load_button,
                add_top_button,
                add_end_button,
            ):
                button.set_enabled(not value)

        def on_validate() -> None:
            if state["busy"]:
                return
            if not grid.is_dirty():
                notify_warning(NO_CHANGES_MESSAGE)
                return
            set_busy(True)
            try:
                ok = run_validation()
            finally:
                set_busy(False)
            if ok:
                set_banner("エラーはありません。保存できます。", "success")

        def on_save_click() -> None:
            if state["busy"]:
                return
            if not can_save(
                dirty=grid.is_dirty(),
                import_mode=state["draft"] is not None,
                update_balance=draft_update_balance(),
            ):
                notify_warning(NO_CHANGES_MESSAGE)
                return
            set_busy(True)
            try:
                ok = run_validation()
            finally:
                set_busy(False)
            if not ok:
                if errors:
                    set_banner(f"{SAVE_BLOCKED_MESSAGE}\n{banner.text}")
                return
            draft: ImportDraft | None = state["draft"]
            message = (
                format_import_confirm_message(
                    grid.summary(), draft.update_balance, draft.balance_adoption
                )
                if draft is not None
                else format_confirm_message(grid.summary())
            )
            open_confirm_dialog(
                "保存の確認",
                message,
                do_save,
                confirm_label="保存する",
            )

        def do_save() -> None:
            account_id = require_account()
            if account_id is None or state["busy"]:
                return
            build = grid.build_drafts()
            draft: ImportDraft | None = state["draft"]
            import_context = None
            if draft is not None:
                chosen = replace(draft, update_balance=draft_update_balance())
                import_context = chosen.to_context()
            set_busy(True)
            try:
                result = bulk_service.save(account_id, build.drafts, import_context)
            except ApplicationError as error:
                message = error_message(error)
                text, needs_reload = failure_text(message)
                set_banner(text)
                reload_button.set_visibility(needs_reload and draft is None)
                back_to_import_button.set_visibility(
                    draft is not None and is_balance_mismatch_error(error)
                )
                notify_exception(error)
                return
            except Exception as exc:
                set_banner(SAVE_FAILED_MESSAGE)
                report_exception(exc, "明細の一括保存")
                return
            finally:
                set_busy(False)
            if not result.saved:
                show_errors(result.errors, build.local_errors, build.key_by_row_no)
                set_banner(
                    f"{SAVE_BLOCKED_MESSAGE}\n{count_error_rows(errors)} 行にエラーがあります。"
                )
                return
            after_saved(result.new_count, result.changed_count, result.deleted_count)

        def after_saved(new_count: int, changed_count: int, deleted_count: int) -> None:
            period = draft_period(grid.rows) if state["draft_token"] else None
            token = state["draft_token"]
            if token:
                get_import_session_store().discard(token)
                state["draft_token"] = None
                state["draft"] = None
                refresh_draft_panel()
                account_select.set_enabled(True)
                start_input.set_enabled(True)
                end_input.set_enabled(True)
                load_button.set_visibility(True)
                if period is not None:
                    start_input.set_value(period[0].isoformat())
                    end_input.set_value(period[1].isoformat())
            notify_success(
                f"保存しました(追加 {new_count} 件、変更 {changed_count} 件、"
                f"削除 {deleted_count} 件)。"
            )
            grid.rows.clear()  # 保存済みのため離脱警告の対象外にしてから再読込する
            load_existing()
            if not grid.rows:
                render_rows()
            set_banner(
                f"保存しました(追加 {new_count} 件、変更 {changed_count} 件、"
                f"削除 {deleted_count} 件)。最新の状態を再読込しました。",
                "success",
            )
            sync_guard()

        # --- レイアウト ---

        first_day, last_day = month_range(date.today())
        with app_layout(active_path="/bulk-edit", navigate=navigate, full_width=True):
            page_header("明細一括編集", "1口座の明細をまとめて追加・変更・削除します。")

            with ui.card().classes("w-full p-4 gap-3"):
                with ui.row().classes("w-full items-end gap-3"):
                    account_select = (
                        ui.select({}, label="対象口座", with_input=True)
                        .props("outlined dense")
                        .classes("w-72")
                    )
                    start_input = (
                        ui.input("開始日", value=first_day.isoformat())
                        .props("outlined dense type=date")
                        .classes("w-40")
                    )
                    end_input = (
                        ui.input("終了日", value=last_day.isoformat())
                        .props("outlined dense type=date")
                        .classes("w-40")
                    )
                    load_button = ui.button("読込", icon="download", on_click=on_load_click).props(
                        "no-caps"
                    )
                    reload_button = ui.button(
                        "再読込", icon="refresh", on_click=on_load_click
                    ).props("no-caps color=warning")
                    reload_button.set_visibility(False)
                    back_to_import_button = ui.button(
                        "CSV取込画面へ戻る",
                        icon="upload_file",
                        on_click=lambda: navigate(IMPORT_BACK_PATH),
                    ).props("no-caps color=warning")
                    back_to_import_button.set_visibility(False)
                ui.label(
                    "対象は有効な口座のみです。無効な口座の明細は、口座を再有効化してから編集してください。"
                ).classes("text-xs text-slate-500")

            banner = ui.label("").classes("w-full")
            banner.set_visibility(False)

            with ui.card().classes("w-full p-3 gap-1") as draft_panel:
                draft_meta_label = ui.label("").classes("text-sm text-slate-700")
                balance_checkbox = ui.checkbox(
                    "口座残高をCSVの残高で更新する", on_change=on_balance_toggle
                )
                balance_label = ui.label("").classes("text-sm text-slate-700")
                ui.label(HISTORY_NOTE + "(保存時)。").classes("text-xs text-slate-500")
                ui.label(TRANSFER_SIGN_NOTE).classes("text-xs text-slate-500")
            draft_panel.set_visibility(False)

            with ui.row().classes("w-full items-center gap-3"):
                add_top_button = ui.button(
                    "先頭に行を追加", icon="vertical_align_top", on_click=lambda: add_blank(True)
                ).props("no-caps outline")
                add_end_button = ui.button(
                    "末尾に行を追加", icon="add", on_click=lambda: add_blank(False)
                ).props("no-caps outline")
                ui.space()
                validate_button = ui.button("検証", icon="rule", on_click=on_validate).props(
                    "no-caps outline"
                )
                save_button = ui.button("保存", icon="save", on_click=on_save_click).props(
                    "no-caps"
                )
            summary_label = ui.label("").classes("text-sm text-slate-700")
            ui.label(BALANCE_NOTE).classes("text-xs text-slate-500")
            ui.label(
                "金額は符号付きで入力します(収入は正、支出は負)。振替は対象口座から見て、"
                "負が出金・正が入金です。"
            ).classes("text-xs text-slate-500")

            with (
                ui.element("div")
                .classes("w-full border rounded bg-white")
                .style("overflow: auto; max-height: 640px;")
            ):
                rows_container = (
                    ui.element("div")
                    .classes("p-2 flex flex-col gap-1")
                    .style("min-width: max-content;")
                )
            pagination = ui.pagination(1, 1, direction_links=True, on_change=on_page_change)
            pagination.props("boundary-links")
            pagination.set_visibility(False)

            try:
                load_masters()
            except ApplicationError as error:
                set_banner(error_message(error))
            else:
                if draft:
                    init_from_draft(draft)
                else:
                    render_rows()
            ui.timer(0.3, lambda: sync_guard(force=True), once=True)
