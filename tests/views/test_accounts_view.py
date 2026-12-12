"""口座管理画面のsmokeテスト(importとルート登録関数の存在のみ確認)。"""

from app.views import accounts


def test_register_account_page_is_callable() -> None:
    assert callable(accounts.register_account_page)
