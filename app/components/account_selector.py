"""口座セレクタコンポーネント。

選択肢の生成は NiceGUI に依存しない純粋関数 `build_account_options` が担う。
有効な口座だけを選択肢とし、編集中の既存データが参照する無効口座のみ
`current_account_id` で追加できる。振替で相手口座を除く場合は
`exclude_account_id` を使う。
"""

from __future__ import annotations

from collections.abc import Callable, Iterable

from nicegui import ui

from app.schemas.account import AccountRead

INACTIVE_SUFFIX = "（無効）"


def format_account_label(account: AccountRead) -> str:
    """口座名に名義と口座種を併記したラベルを返す。無効口座には無効表示を付ける。"""
    label = f"{account.name}（{account.owner_name} / {account.account_type_name}）"
    if not account.is_active:
        label += INACTIVE_SUFFIX
    return label


def build_account_options(
    accounts: Iterable[AccountRead],
    *,
    current_account_id: int | None = None,
    exclude_account_id: int | None = None,
) -> dict[int, str]:
    """口座IDからラベルへの選択肢を、display_order、名前、IDの順で返す。

    有効な口座のみを含める。`current_account_id` に一致する口座は無効でも含める。
    `exclude_account_id` に一致する口座は常に除く。
    """
    selected = [
        account
        for account in accounts
        if account.id != exclude_account_id
        and (account.is_active or account.id == current_account_id)
    ]
    selected.sort(key=lambda a: (a.display_order, a.name, a.id))
    return {account.id: format_account_label(account) for account in selected}


class AccountSelector:
    """有効な口座を選ぶセレクタ(ui.select のラッパ)。"""

    def __init__(
        self,
        accounts: Iterable[AccountRead],
        label: str = "口座",
        *,
        value: int | None = None,
        current_account_id: int | None = None,
        exclude_account_id: int | None = None,
        on_change: Callable[[int | None], None] | None = None,
    ) -> None:
        self._accounts = list(accounts)
        self._current_account_id = current_account_id
        self._exclude_account_id = exclude_account_id
        options = build_account_options(
            self._accounts,
            current_account_id=current_account_id,
            exclude_account_id=exclude_account_id,
        )
        self.select = ui.select(
            options,
            label=label,
            value=value if value in options else None,
            with_input=True,
        )
        if on_change is not None:
            self.select.on_value_change(lambda event: on_change(event.value))

    def get_value(self) -> int | None:
        """選択中の口座IDを返す。未選択は None。"""
        value = self.select.value
        return int(value) if value is not None else None

    def set_value(self, value: int | None) -> None:
        self.select.value = value

    def set_accounts(
        self,
        accounts: Iterable[AccountRead],
        *,
        current_account_id: int | None = None,
        exclude_account_id: int | None = None,
    ) -> None:
        """選択肢を差し替える。選択中の値が選択肢から外れた場合は未選択に戻す。"""
        self._accounts = list(accounts)
        self._current_account_id = current_account_id
        self._exclude_account_id = exclude_account_id
        options = build_account_options(
            self._accounts,
            current_account_id=current_account_id,
            exclude_account_id=exclude_account_id,
        )
        self.select.set_options(
            options, value=self.select.value if self.select.value in options else None
        )

    def set_enabled(self, enabled: bool) -> None:
        self.select.set_enabled(enabled)
