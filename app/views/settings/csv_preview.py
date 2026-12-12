"""CSVフォーマット管理画面のサンプルCSVプレビューダイアログ。"""

from __future__ import annotations

from collections.abc import Callable

from nicegui import events, ui

from app.exceptions import ApplicationError
from app.schemas.csv_format import CsvFormatRead
from app.schemas.csv_preview import CsvPreviewResult
from app.services.csv_preview_service import CsvPreviewService


def open_csv_preview_dialog(
    csv_format: CsvFormatRead,
    *,
    notify_error: Callable[[ApplicationError], None],
) -> None:
    """保存済みCSVフォーマットでサンプルCSVをプレビューする。"""
    preview_service = CsvPreviewService()
    dialog = ui.dialog()
    with dialog, ui.card().classes("w-[1180px] max-w-[98vw] p-6 gap-5"):
        with ui.row().classes("w-full items-start justify-between gap-4"):
            with ui.column().classes("gap-1"):
                ui.label(f"CSVプレビュー: {csv_format.name}").classes("text-xl font-bold")
                ui.label("保存済みの構文・金額・列マッピング設定で先頭20行を解析します。").classes(
                    "text-xs text-slate-500"
                )
            ui.button("閉じる", on_click=dialog.close).props("flat no-caps")

        result_area = ui.column().classes("w-full gap-3")

        def render_result(result: CsvPreviewResult) -> None:
            result_area.clear()
            valid_count = sum(row.is_valid for row in result.rows)
            error_count = len(result.rows) - valid_count
            with result_area:
                with ui.row().classes("w-full gap-3"):
                    ui.badge(f"正常 {valid_count}行", color="positive")
                    ui.badge(
                        f"エラー {error_count}行",
                        color="negative" if error_count else "grey",
                    )
                    if result.truncated:
                        ui.badge("先頭20行のみ表示", color="warning")
                if not result.rows:
                    ui.label("表示できるデータ行がありません。").classes(
                        "rounded-lg bg-slate-50 p-6 text-slate-500"
                    )
                    return
                columns = [
                    {"name": "row_no", "label": "行", "field": "row_no"},
                    {"name": "date", "label": "取引日", "field": "date"},
                    {"name": "amount", "label": "金額", "field": "amount"},
                    {"name": "type", "label": "区分", "field": "type"},
                    {"name": "memo", "label": "摘要", "field": "memo"},
                    {"name": "balance", "label": "残高", "field": "balance"},
                    {"name": "currency", "label": "通貨", "field": "currency"},
                    {"name": "status", "label": "結果", "field": "status"},
                ]
                rows = [
                    {
                        "row_no": row.row_no,
                        "date": row.transaction_date or "-",
                        "amount": str(row.amount) if row.amount is not None else "-",
                        "type": row.transaction_type or "-",
                        "memo": row.memo or "-",
                        "balance": str(row.balance) if row.balance is not None else "-",
                        "currency": row.currency or "-",
                        "status": "正常" if row.is_valid else " / ".join(row.errors),
                    }
                    for row in result.rows
                ]
                ui.table(columns=columns, rows=rows, row_key="row_no").props(
                    "flat bordered wrap-cells"
                ).classes("w-full")

        async def handle_upload(event: events.UploadEventArguments) -> None:
            try:
                result = preview_service.preview(
                    file_name=event.file.name,
                    content=await event.file.read(),
                    csv_format=csv_format,
                )
            except ApplicationError as error:
                notify_error(error)
                return
            render_result(result)

        ui.upload(
            label="サンプルCSVを選択",
            on_upload=handle_upload,
            on_rejected=lambda: ui.notify(
                "CSVファイルは1MB以内で選択してください。",
                type="negative",
                position="top",
            ),
            auto_upload=True,
            max_file_size=1_000_000,
        ).props("accept=.csv").classes("w-full")
        ui.label("サンプル内容はプレビューにのみ使用し、DBへ保存しません。").classes(
            "text-xs text-amber-700"
        )
    dialog.open()
