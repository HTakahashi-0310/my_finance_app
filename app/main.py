"""口座管理アプリのNiceGUI起動エントリーポイント。"""

from __future__ import annotations

from nicegui import app, ui

from app import __version__
from app.logger import get_logger, setup_logging, shutdown_logging
from app.views.accounts import register_account_page
from app.views.bulk_edit import register_bulk_edit_page
from app.views.csv_import import register_csv_import_page
from app.views.settings import register_settings_pages
from app.views.transactions import register_transaction_page


@ui.page("/", title="口座管理アプリ", language="ja")
def phase_status_page() -> None:
    """未実装機能を含む現在の開発状態を表示する。"""
    with ui.column().classes("w-full max-w-3xl mx-auto p-8 gap-4"):
        ui.label("口座管理アプリ").classes("text-3xl font-bold")
        ui.label(f"バージョン {__version__}").classes("text-sm text-gray-500")
        ui.separator()
        ui.label("Phase 2 設定・マスタ管理").classes("text-xl font-medium")
        ui.label(
            "口座種、名義、カテゴリ、CSVフォーマットのService実装が完了し、"
            "設定画面を段階的に実装しています。"
        )
        ui.button(
            "設定を開く",
            icon="settings",
            on_click=lambda: ui.navigate.to("/settings"),
        ).props("no-caps")


register_account_page()
register_transaction_page()
register_bulk_edit_page()
register_csv_import_page()
register_settings_pages()

setup_logging()
logger = get_logger("app.main")


def _on_startup() -> None:
    logger.info("アプリを起動しました (version=%s)", __version__)


def _on_shutdown() -> None:
    logger.info("アプリを終了します")
    shutdown_logging()


def _on_exception(exception: BaseException) -> None:
    logger.error("未処理例外", exc_info=exception)


app.on_startup(_on_startup)
app.on_shutdown(_on_shutdown)
app.on_exception(_on_exception)


def run() -> None:
    """ローカルNiceGUIサーバーを起動する。"""
    ui.run(
        title="口座管理アプリ",
        host="127.0.0.1",
        port=8080,
        reload=False,
        show=True,
        language="ja",
    )


if __name__ in {"__main__", "__mp_main__"}:
    run()
