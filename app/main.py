"""口座管理アプリのNiceGUI起動エントリーポイント。"""

from __future__ import annotations

from nicegui import app, ui

from app import __version__
from app.config import is_loopback_host, settings
from app.database import engine
from app.logger import get_logger, setup_logging, shutdown_logging
from app.migration_status import get_migration_status
from app.views.accounts import register_account_page
from app.views.bulk_edit import register_bulk_edit_page
from app.views.csv_import import register_csv_import_page
from app.views.dashboard import register_dashboard_page
from app.views.settings import register_settings_pages
from app.views.transactions import register_transaction_page

register_dashboard_page()
register_account_page()
register_transaction_page()
register_bulk_edit_page()
register_csv_import_page()
register_settings_pages()

setup_logging()
logger = get_logger("app.main")


def _on_startup() -> None:
    logger.info("アプリを起動しました (version=%s)", __version__)
    logger.info("待受先: %s:%s", settings.host, settings.port)
    if not is_loopback_host(settings.host):
        logger.warning(
            "loopback 以外で待ち受けています。認証がないため、同じネットワークの誰でも"
            "アクセスできます (host=%s)。信頼できる家庭内LANでのみ使用してください",
            settings.host,
        )
    _log_migration_status()


def _log_migration_status() -> None:
    """DBの適用済みリビジョンを記録する。run.bat の alembic upgrade が未実行なら警告する。"""
    try:
        status = get_migration_status(engine)
    except Exception as error:
        logger.error("DBのマイグレーション状態を確認できません: reason=%s", type(error).__name__)
        return
    if status.is_up_to_date:
        logger.info(
            "DBマイグレーション: 最新です db_file=%s revision=%s",
            settings.database_path.name,
            status.current,
        )
    else:
        logger.warning(
            "DBマイグレーション: 最新ではありません db_file=%s current=%s head=%s",
            settings.database_path.name,
            status.current,
            status.head,
        )


def _on_shutdown() -> None:
    logger.info("アプリを終了します")
    shutdown_logging()


def _on_exception(exception: BaseException) -> None:
    logger.error("未処理例外", exc_info=exception)


app.on_startup(_on_startup)
app.on_shutdown(_on_shutdown)
app.on_exception(_on_exception)


def run() -> None:
    """ローカルNiceGUIサーバーを起動する。

    Ctrl+C による停止は正常終了として扱い、トレースバックを出さない。
    終了処理 (_on_shutdown) はサーバー停止時に実行済みのため、ここではログを使わない。
    """
    try:
        ui.run(
            title="口座管理アプリ",
            host=settings.host,
            port=settings.port,
            reload=False,
            show=is_loopback_host(settings.host),
            language="ja",
        )
    except KeyboardInterrupt:
        print("[INFO] アプリを停止しました。")


if __name__ in {"__main__", "__mp_main__"}:
    run()
