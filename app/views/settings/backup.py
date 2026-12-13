"""バックアップ画面。"""

from __future__ import annotations

from nicegui import ui

from app.components.confirm_dialog import open_confirm_dialog
from app.components.notification import error_message, report_exception
from app.config import settings
from app.database import engine
from app.exceptions import BackupRestoreError
from app.layout import app_layout
from app.schemas.backup import BackupInfo, BackupKind, RestoreResult
from app.services.backup_service import BACKUP_COUNT_WARNING_THRESHOLD, BackupService

_KIND_LABELS = {
    BackupKind.MANUAL: "手動",
    BackupKind.BEFORE_RESTORE: "復元前の自動退避",
}


def format_size(size_bytes: int) -> str:
    """バイト数を表示用文字列にする。"""
    if size_bytes < 1024:
        return f"{size_bytes} B"
    if size_bytes < 1024 * 1024:
        return f"{size_bytes / 1024:.1f} KB"
    return f"{size_bytes / (1024 * 1024):.1f} MB"


def count_warning_message(count: int) -> str:
    """バックアップ件数が多いときの通知文言。"""
    return f"バックアップが {count} 件あります。不要なものはエクスプローラーで削除してください。"


def restore_result_message(result: RestoreResult) -> str:
    """復元完了時の案内文言。"""
    lines = [
        f"{result.restored_filename} から復元しました。",
        f"復元前のデータは {result.safety_backup_filename} に自動退避しました。",
        "アプリを再起動してください。",
    ]
    if result.schema_upgrade_required:
        lines.append("古いスキーマのため、再起動時(run.bat)のマイグレーションで更新されます。")
    return "\n".join(lines)


def register_backup_page() -> None:
    """バックアップ画面のページルートを登録する。"""

    @ui.page("/settings/backup", title="バックアップ | 口座管理アプリ", language="ja")
    def backup_page() -> None:
        service = BackupService(settings.database_path, settings.backup_dir, engine=engine)

        def create_backup() -> None:
            create_button.disable()
            try:
                result = service.create_backup()
            except Exception as exc:
                report_exception(exc, "バックアップ作成", position="top")
                return
            finally:
                create_button.enable()
            ui.notify(f"バックアップを作成しました: {result.filename}", type="positive")
            if result.count_warning:
                ui.notify(count_warning_message(result.backup_count), type="warning", timeout=8000)
            backup_list.refresh()

        def restore(filename: str) -> None:
            try:
                result = service.restore_backup(filename)
            except BackupRestoreError as error:
                message = error_message(error)
                result_box.clear()
                with result_box, ui.card().classes("w-full border border-red-300 bg-red-50 p-4"):
                    ui.label("復元に失敗しました").classes("text-lg font-bold text-red-700")
                    ui.label(message).classes("text-sm whitespace-pre-line")
                backup_list.refresh()
                return
            result_box.clear()
            with result_box, ui.card().classes("w-full border-2 border-amber-500 bg-amber-50 p-4"):
                ui.label("復元が完了しました。アプリを再起動してください。").classes(
                    "text-lg font-bold text-amber-800"
                )
                ui.label(restore_result_message(result)).classes("text-sm whitespace-pre-line")
            backup_list.refresh()

        def confirm_restore(info: BackupInfo) -> None:
            open_confirm_dialog(
                "バックアップから復元",
                f"{info.filename} から復元します。現在のデータは置き換わり、元に戻せません。\n"
                "復元前に現在のデータを自動退避します。復元後はアプリの再起動が必要です。",
                lambda: restore(info.filename),
                confirm_label="復元する",
                danger=True,
            )

        @ui.refreshable
        def backup_list() -> None:
            try:
                items = service.list_backups()
            except Exception as exc:
                report_exception(exc, "バックアップ一覧")
                ui.label("バックアップ一覧を取得できませんでした。").classes("text-red-700")
                return
            if len(items) >= BACKUP_COUNT_WARNING_THRESHOLD:
                ui.label(count_warning_message(len(items))).classes("text-sm text-amber-700")
            if not items:
                ui.label("バックアップはまだありません。").classes("text-slate-500")
                return
            with ui.column().classes(
                "w-full gap-0 overflow-hidden rounded-xl border border-slate-300 bg-white"
            ):
                with ui.grid(columns="1fr 180px 190px 100px 110px").classes(
                    "w-full items-center gap-3 bg-slate-100 px-5 py-3 text-sm font-bold"
                ):
                    for head in ("ファイル名", "種別", "作成日時", "サイズ", "操作"):
                        ui.label(head)
                for info in items:
                    with ui.grid(columns="1fr 180px 190px 100px 110px").classes(
                        "w-full items-center gap-3 px-5 py-2"
                    ):
                        ui.label(info.filename).classes("text-sm")
                        ui.label(_KIND_LABELS[info.kind])
                        ui.label(info.created_at.strftime("%Y-%m-%d %H:%M:%S"))
                        ui.label(format_size(info.size_bytes))
                        ui.button(
                            "復元",
                            icon="restore",
                            on_click=lambda selected=info: confirm_restore(selected),
                        ).props("flat dense no-caps").classes("text-amber-700")

        with app_layout(active_path="/settings"):
            ui.label("バックアップ").classes("text-2xl font-bold")
            ui.label("SQLiteデータベースの保存と復元を行います。").classes("text-sm text-slate-500")
            ui.label(f"保存先: {settings.backup_dir}").classes("text-sm font-mono")
            ui.label(
                "世代の自動削除は行いません。不要なバックアップはエクスプローラーで削除してください。"
            ).classes("text-xs text-slate-500")
            create_button = ui.button("バックアップを作成", icon="backup", on_click=create_backup)
            create_button.props("no-caps")
            result_box = ui.column().classes("w-full")
            backup_list()
