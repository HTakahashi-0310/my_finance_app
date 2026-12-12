"""CSVインポート画面(/import)。

フォーマットと取込先口座を選び、CSVを解析してプレビューと残高更新の選択までを行う。
保存は行わず、「一括編集で確認して保存」で下書きを一括編集画面へ渡す(設計書 9.7)。
CSV本体はディスクに保存せず、解析結果の行の値だけを画面のメモリに持つ。
"""

from __future__ import annotations

from dataclasses import replace
from typing import Any

from nicegui import events, ui

from app.components.account_selector import AccountSelector
from app.components.confirm_dialog import open_confirm_dialog
from app.components.notification import notify_error, notify_warning, report_exception
from app.components.page_header import page_header
from app.config import CSV_IMPORT_MAX_BYTES
from app.database import SessionLocal
from app.layout import app_layout
from app.logger import get_logger
from app.schemas.csv_format import CsvFormatRead
from app.schemas.csv_import import CsvImportAnalysis
from app.services.account_service import AccountService
from app.services.csv_format_service import CsvFormatService
from app.services.csv_import_service import CsvImportService
from app.services.import_session_store import get_import_session_store
from app.views.csv_import_model import (
    DISCARD_MESSAGE,
    FILTER_ALL,
    FILTER_OPTIONS,
    LEAVE_MESSAGE,
    PREVIEW_COLUMNS,
    UPLOAD_EMPTY_NAME,
    UPLOAD_TOO_LARGE_MESSAGE,
    balance_lines,
    build_summary,
    can_proceed,
    control_state,
    resolve_update_balance,
    summary_items,
    table_rows,
    validate_selection,
)

PAGE_SIZE = 50
_logger = get_logger("views.csv_import")

_ENABLE_LEAVE_GUARD_JS = (
    "window.onbeforeunload = (e) => { e.preventDefault(); e.returnValue = ''; return ''; };"
)
_DISABLE_LEAVE_GUARD_JS = "window.onbeforeunload = null;"

_BADGE_SLOT = (
    '<q-td :props="props"><q-badge :color="props.row.badge" :label="props.value" /></q-td>'
)


def _format_options(formats: list[CsvFormatRead]) -> dict[int, str]:
    return {f.id: f.name for f in formats if f.is_active}


def register_csv_import_page() -> None:
    """CSV取込画面のページルートを登録する。"""

    @ui.page("/import", title="CSVインポート | 口座管理アプリ", language="ja")
    def csv_import_page() -> None:
        import_service = CsvImportService(SessionLocal)
        client = ui.context.client  # ハンドラ内で要素が消えても使えるよう、構築時に保持する
        state: dict[str, Any] = {
            "analysis": None,
            "update_balance": False,
            "filter": FILTER_ALL,
            "busy": False,
            "guard": False,
        }

        nonlocal_table: dict[str, Any] = {}

        def analysis() -> CsvImportAnalysis | None:
            value = state["analysis"]
            return value if isinstance(value, CsvImportAnalysis) else None

        # --- 離脱警告 ---

        def sync_guard() -> None:
            dirty = control_state(analysis() is not None).leave_guard
            if dirty == state["guard"] or not client.has_socket_connection:
                return
            state["guard"] = dirty
            client.run_javascript(_ENABLE_LEAVE_GUARD_JS if dirty else _DISABLE_LEAVE_GUARD_JS)

        def leave(path: str) -> None:
            client.run_javascript(_DISABLE_LEAVE_GUARD_JS)
            with client:
                ui.navigate.to(path)

        def navigate(path: str) -> None:
            if analysis() is not None:
                open_confirm_dialog(
                    "未保存の解析結果",
                    LEAVE_MESSAGE,
                    lambda: leave(path),
                    confirm_label="破棄して移動",
                    danger=True,
                )
                return
            ui.navigate.to(path)

        # --- 表示の更新 ---

        def render_result() -> None:
            # 注意: with ブロック内で return すると後続の部品復元が飛ぶため、分岐で書く
            current = analysis()
            with client:
                result_container.clear()
                if current is not None:
                    with result_container:
                        build_result(current)
                sync_controls()
                sync_guard()

        def sync_controls() -> None:
            controls = control_state(analysis() is not None)
            format_select.set_enabled(controls.selectors_enabled)
            account_selector.set_enabled(controls.selectors_enabled)
            upload.set_visibility(controls.upload_visible)
            upload.set_enabled(controls.upload_visible)
            discard_button.set_visibility(controls.discard_visible)
            if controls.upload_visible:
                upload.reset()  # 前回のファイルを残さず、すぐ再アップロードできるようにする

        def build_result(current: CsvImportAnalysis) -> None:
            summary = build_summary(current)
            with ui.card().classes("w-full p-4 gap-3"):
                ui.label(f"解析結果: {current.file_name}").classes("text-base font-bold")
                with ui.row().classes("gap-3"):
                    for title, count in summary_items(summary):
                        with ui.card().classes("px-4 py-2 items-center settings-card"):
                            ui.label(title).classes("text-xs text-slate-500")
                            ui.label(f"{count}件").classes("text-lg font-bold")
                ui.label(
                    "重複・エラーの行は取込対象外です。振替候補は一括編集で振替先を指定します。"
                ).classes("text-xs text-slate-500")

            with ui.card().classes("w-full p-4 gap-2"):
                ui.label("残高の更新").classes("text-base font-bold")
                for line in balance_lines(current.balance_adoption):
                    ui.label(line).classes("text-sm")
                if current.balance_adoption is not None:
                    ui.checkbox(
                        "取込保存時に口座残高を更新する",
                        value=bool(state["update_balance"]),
                        on_change=lambda e: on_balance_toggle(bool(e.value)),
                    )

            with ui.card().classes("w-full p-4 gap-2"):
                with ui.row().classes("w-full items-center gap-3"):
                    ui.label("行別プレビュー").classes("text-base font-bold")
                    ui.toggle(
                        FILTER_OPTIONS,
                        value=state["filter"],
                        on_change=lambda e: on_filter_change(str(e.value)),
                    ).props("dense no-caps")
                columns: list[dict[str, Any]] = [
                    {"name": key, "label": label, "field": key, "align": "left"}
                    for key, label in PREVIEW_COLUMNS
                ]
                nonlocal_table["table"] = ui.table(
                    columns=columns,
                    rows=table_rows(current, state["filter"]),
                    row_key="row_no",
                    pagination={"rowsPerPage": PAGE_SIZE},
                ).classes("w-full")
                nonlocal_table["table"].props("wrap-cells flat bordered dense")
                nonlocal_table["table"].add_slot("body-cell-status_label", _BADGE_SLOT)

            with ui.row().classes("w-full items-center gap-3"):
                proceed_button = ui.button(
                    "一括編集で確認して保存",
                    icon="edit_note",
                    on_click=on_proceed,
                ).props("no-caps color=primary")
                nonlocal_table["proceed"] = proceed_button
                nonlocal_table["proceed_hint"] = ui.label("").classes("text-sm text-red-600")
            sync_proceed()

        def sync_proceed() -> None:
            current = analysis()
            ok, reason = can_proceed(current, bool(state["update_balance"]))
            button = nonlocal_table.get("proceed")
            hint = nonlocal_table.get("proceed_hint")
            if button is not None:
                button.set_enabled(ok and not state["busy"])
            if hint is not None:
                hint.set_text(reason)

        # --- ハンドラ ---

        def on_balance_toggle(value: bool) -> None:
            state["update_balance"] = value
            sync_proceed()

        def on_filter_change(key: str) -> None:
            state["filter"] = key
            current = analysis()
            table = nonlocal_table.get("table")
            if current is None or table is None:
                return
            table.rows = table_rows(current, key)
            table.update()

        def reset_analysis() -> None:
            state["analysis"] = None
            state["update_balance"] = False
            state["filter"] = FILTER_ALL
            nonlocal_table.clear()
            render_result()

        def on_discard() -> None:
            open_confirm_dialog(
                "解析結果を破棄",
                DISCARD_MESSAGE,
                reset_analysis,
                confirm_label="破棄する",
                danger=True,
            )

        async def on_upload(event: events.UploadEventArguments) -> None:
            if state["busy"]:
                return
            error = validate_selection(account_selector.get_value(), format_select.value)
            if error is not None:
                notify_warning(error)
                upload.reset()
                return
            account_id = account_selector.get_value()
            format_id = format_select.value
            if account_id is None or format_id is None:
                return
            state["busy"] = True
            try:
                content = await event.file.read()
                file_name = event.file.name or UPLOAD_EMPTY_NAME
                result = import_service.analyze(account_id, int(format_id), file_name, content)
            except Exception as exc:
                report_exception(exc, "CSV解析")
                return
            finally:
                state["busy"] = False
                upload.reset()
            _logger.info(
                "CSV解析を表示 account_id=%s format_id=%s rows=%s importable=%s error=%s",
                account_id,
                format_id,
                result.total_count,
                result.importable_count,
                result.error_count,
            )
            state["analysis"] = result
            state["update_balance"] = False
            state["filter"] = FILTER_ALL
            render_result()

        def on_rejected() -> None:
            notify_error(UPLOAD_TOO_LARGE_MESSAGE)

        def on_proceed() -> None:
            current = analysis()
            if current is None or state["busy"]:
                return
            update = resolve_update_balance(current, bool(state["update_balance"]))
            ok, reason = can_proceed(current, update)
            if not ok:
                notify_warning(reason)
                return
            state["busy"] = True
            sync_proceed()
            try:
                draft = CsvImportService.to_import_draft(current)
                draft = replace(draft, update_balance=update)
                token = get_import_session_store().put(draft)
            except Exception as exc:
                state["busy"] = False
                sync_proceed()
                report_exception(exc, "一括編集への遷移")
                return
            _logger.info(
                "一括編集へ遷移 account_id=%s format_id=%s rows=%s update_balance=%s",
                current.account_id,
                current.csv_format_id,
                len(draft.rows),
                update,
            )
            client.run_javascript(_DISABLE_LEAVE_GUARD_JS)
            with client:
                ui.navigate.to(f"/bulk-edit?draft={token}")

        # --- データ取得 ---

        try:
            formats = _format_options(list(CsvFormatService(SessionLocal).list_formats()))
            accounts = list(AccountService(SessionLocal).list_accounts())
        except Exception as exc:
            report_exception(exc, "CSV取込画面の初期化")
            formats = {}
            accounts = []

        # --- レイアウト ---

        with app_layout(active_path="/import", navigate=navigate):
            page_header(
                "CSVインポート",
                "CSVを解析してプレビューを確認し、一括編集画面で保存します。",
            )
            with ui.card().classes("w-full p-4 gap-3"):
                with ui.row().classes("w-full items-end gap-3"):
                    format_select = (
                        ui.select(formats, label="CSVフォーマット", with_input=True)
                        .props("outlined dense")
                        .classes("w-72")
                    )
                    account_selector = AccountSelector(accounts, label="取込先口座")
                    account_selector.select.props("outlined dense").classes("w-72")
                    discard_button = ui.button(
                        "解析結果を破棄してやり直す", icon="restart_alt", on_click=on_discard
                    ).props("no-caps flat color=negative")
                if not formats:
                    ui.label(
                        "有効なCSVフォーマットがありません。設定からCSVフォーマットを登録してください。"
                    ).classes("text-sm text-red-600")
                ui.label(
                    "取込先口座とフォーマットを選んでから、CSVファイルを選択してアップロードします。"
                    "CSVファイルは保存されません。"
                ).classes("text-xs text-slate-500")
                upload = (
                    ui.upload(
                        label="CSVファイルを選択(上限5MB)",
                        auto_upload=True,
                        max_file_size=CSV_IMPORT_MAX_BYTES,
                        max_files=1,
                        on_upload=on_upload,
                        on_rejected=on_rejected,
                    )
                    .props('accept=".csv,.txt,text/csv"')
                    .classes("w-full max-w-xl")
                )
            result_container = ui.column().classes("w-full gap-4")
        discard_button.set_visibility(False)
