"""設定画面パッケージ。"""

from app.views.settings.account_types import register_account_type_page
from app.views.settings.backup import register_backup_page
from app.views.settings.categories import register_category_page
from app.views.settings.csv_formats import register_csv_format_page
from app.views.settings.index import register_settings_pages as register_settings_index_page
from app.views.settings.owners import register_owner_page


def register_settings_pages() -> None:
    """Phase 2の設定ページルートを登録する。"""
    register_settings_index_page()
    register_account_type_page()
    register_owner_page()
    register_category_page()
    register_csv_format_page()
    register_backup_page()


__all__ = ["register_settings_pages"]
