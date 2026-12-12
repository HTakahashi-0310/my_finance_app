"""明細入力フォームコンポーネント。

フォーム値(`TransactionFormValues`)とDTOの相互変換は NiceGUI に依存しない純粋関数が担う。
利用者は金額を絶対額(正)で入力し、符号は取引区分から決める
(INCOME は正、EXPENSE は負)。TRANSFER は絶対額のまま `TransferCreate` へ渡す。
memo の正規化は Service の責務のため、ここでは None を空文字にするだけで加工しない。
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from nicegui import ui

from app.components.account_selector import AccountSelector
from app.components.category_selector import CategorySelector
from app.components.money_input import MoneyInput, MoneySign
from app.exceptions import ValidationError
from app.models.enums import TransactionStatus, TransactionType
from app.schemas.account import AccountRead
from app.schemas.master import CategoryRead
from app.schemas.transaction import (
    TransactionCreate,
    TransactionRead,
    TransactionUpdate,
    TransferCreate,
    TransferUpdate,
)

TYPE_LABELS: dict[TransactionType, str] = {
    TransactionType.INCOME: "収入",
    TransactionType.EXPENSE: "支出",
    TransactionType.TRANSFER: "振替",
}
STATUS_LABELS: dict[TransactionStatus, str] = {
    TransactionStatus.CONFIRMED: "確定",
    TransactionStatus.PENDING: "保留",
}


@dataclass(frozen=True, slots=True)
class TransactionFormValues:
    """フォームの入力値。amount は絶対額(正)。

    INCOME / EXPENSE は account_id が口座、TRANSFER は account_id が振替元、
    to_account_id が振替先。category_id は TRANSFER では常に None。
    """

    type: TransactionType
    account_id: int | None = None
    to_account_id: int | None = None
    transaction_date: date | None = None
    amount: Decimal | None = None
    category_id: int | None = None
    memo: str | None = None
    status: TransactionStatus = TransactionStatus.CONFIRMED


def _require_common(values: TransactionFormValues) -> tuple[date, Decimal]:
    if values.transaction_date is None:
        raise ValidationError("取引日を入力してください。")
    if values.amount is None:
        raise ValidationError("金額を入力してください。")
    if values.amount <= 0:
        raise ValidationError("金額は0より大きい絶対額で入力してください。")
    return values.transaction_date, values.amount


def _signed_amount(transaction_type: TransactionType, amount: Decimal) -> Decimal:
    return amount if transaction_type is TransactionType.INCOME else -amount


def _normal_fields(
    values: TransactionFormValues,
) -> tuple[int, date, Decimal]:
    if values.type not in (TransactionType.INCOME, TransactionType.EXPENSE):
        raise ValidationError("通常明細の区分は収入または支出を指定してください。")
    if values.account_id is None:
        raise ValidationError("口座を選択してください。")
    transaction_date, amount = _require_common(values)
    return values.account_id, transaction_date, _signed_amount(values.type, amount)


def _transfer_fields(values: TransactionFormValues) -> tuple[int, int, date, Decimal]:
    if values.type is not TransactionType.TRANSFER:
        raise ValidationError("振替の区分を指定してください。")
    if values.account_id is None:
        raise ValidationError("振替元の口座を選択してください。")
    if values.to_account_id is None:
        raise ValidationError("振替先の口座を選択してください。")
    if values.account_id == values.to_account_id:
        raise ValidationError("振替元と振替先に同じ口座は指定できません。")
    transaction_date, amount = _require_common(values)
    return values.account_id, values.to_account_id, transaction_date, amount


def to_transaction_create(values: TransactionFormValues) -> TransactionCreate:
    """INCOME / EXPENSE のフォーム値を登録DTOへ変換する(符号は区分から決定)。"""
    account_id, transaction_date, amount = _normal_fields(values)
    return TransactionCreate(
        account_id=account_id,
        transaction_date=transaction_date,
        type=values.type,
        amount=amount,
        category_id=values.category_id,
        memo=values.memo or "",
        status=values.status,
    )


def to_transaction_update(values: TransactionFormValues) -> TransactionUpdate:
    """INCOME / EXPENSE のフォーム値を更新DTOへ変換する。"""
    account_id, transaction_date, amount = _normal_fields(values)
    return TransactionUpdate(
        account_id=account_id,
        transaction_date=transaction_date,
        type=values.type,
        amount=amount,
        category_id=values.category_id,
        memo=values.memo or "",
        status=values.status,
    )


def to_transfer_create(values: TransactionFormValues) -> TransferCreate:
    """TRANSFER のフォーム値を振替登録DTOへ変換する(amount は絶対額のまま)。"""
    from_id, to_id, transaction_date, amount = _transfer_fields(values)
    return TransferCreate(
        amount=amount,
        from_account_id=from_id,
        to_account_id=to_id,
        transaction_date=transaction_date,
        memo=values.memo or "",
        status=values.status,
    )


def to_transfer_update(values: TransactionFormValues) -> TransferUpdate:
    """TRANSFER のフォーム値を振替更新DTOへ変換する。"""
    from_id, to_id, transaction_date, amount = _transfer_fields(values)
    return TransferUpdate(
        amount=amount,
        from_account_id=from_id,
        to_account_id=to_id,
        transaction_date=transaction_date,
        memo=values.memo or "",
        status=values.status,
    )


def values_from_transaction(transaction: TransactionRead) -> TransactionFormValues:
    """既存明細から編集用のフォーム値を作る。

    振替は出金側(負)を振替元、入金側(正)を振替先として、どちらの明細からでも復元する。
    相手明細の口座が不明(linked_account_id が None)な場合、振替先は None になる。
    """
    if transaction.type is TransactionType.TRANSFER:
        from_id: int | None
        to_id: int | None
        if transaction.amount < 0:
            from_id, to_id = transaction.account_id, transaction.linked_account_id
        else:
            from_id, to_id = transaction.linked_account_id, transaction.account_id
        return TransactionFormValues(
            type=transaction.type,
            account_id=from_id,
            to_account_id=to_id,
            transaction_date=transaction.transaction_date,
            amount=abs(transaction.amount),
            category_id=None,
            memo=transaction.memo,
            status=transaction.status,
        )
    return TransactionFormValues(
        type=transaction.type,
        account_id=transaction.account_id,
        transaction_date=transaction.transaction_date,
        amount=abs(transaction.amount),
        category_id=transaction.category_id,
        memo=transaction.memo,
        status=transaction.status,
    )


def _parse_date(text: str | None) -> date | None:
    if not text or not text.strip():
        return None
    try:
        return date.fromisoformat(text.strip().replace("/", "-"))
    except ValueError as exc:
        raise ValidationError("取引日は YYYY-MM-DD 形式で入力してください。") from exc


class TransactionForm:
    """取引区分で項目が切り替わる明細入力フォーム。

    Service・Repository は参照せず、口座とカテゴリは DTO の列で受け取る。
    保存処理は呼び出し側が `get_values()` の結果を `to_*` 関数で変換して行う。
    編集時は `type_locked=True` で区分変更を無効にできる(通常明細と振替の間の
    変換は専用処理で行うため)。
    """

    def __init__(
        self,
        accounts: Iterable[AccountRead],
        categories: Iterable[CategoryRead],
        values: TransactionFormValues | None = None,
        *,
        type_locked: bool = False,
        on_type_change: Callable[[TransactionType], None] | None = None,
    ) -> None:
        self._accounts = list(accounts)
        self._categories = list(categories)
        initial = values or TransactionFormValues(type=TransactionType.EXPENSE)
        self._type = initial.type
        self._type_locked = type_locked
        self._enabled = True
        self._on_type_change = on_type_change

        self.type_toggle = ui.toggle(dict(TYPE_LABELS), value=initial.type)
        self.type_toggle.set_enabled(not type_locked)
        self.type_toggle.on_value_change(lambda event: self._on_type_changed(event.value))

        self.account = AccountSelector(
            self._accounts,
            self._account_label(initial.type),
            value=initial.account_id,
            current_account_id=initial.account_id,
            on_change=self._on_from_account_changed,
        )
        self.to_account = AccountSelector(
            self._accounts,
            "振替先",
            value=initial.to_account_id,
            current_account_id=initial.to_account_id,
            exclude_account_id=initial.account_id,
        )
        self.date_input = ui.input(
            label="取引日",
            value=initial.transaction_date.isoformat() if initial.transaction_date else "",
        )
        self.date_input.props("type=date")
        self.amount = MoneyInput(
            "金額", value=initial.amount, sign=MoneySign.POSITIVE, allow_zero=False
        )
        self.category = CategorySelector(
            self._categories,
            initial.type,
            value=initial.category_id,
            current_category_id=initial.category_id,
        )
        self.memo = ui.input(label="メモ", value=initial.memo or "")
        self.status = ui.select(dict(STATUS_LABELS), label="状態", value=initial.status)
        self._apply_type_visibility()

    @staticmethod
    def _account_label(transaction_type: TransactionType) -> str:
        return "振替元" if transaction_type is TransactionType.TRANSFER else "口座"

    @property
    def transaction_type(self) -> TransactionType:
        return self._type

    def _apply_type_visibility(self) -> None:
        is_transfer = self._type is TransactionType.TRANSFER
        self.to_account.select.set_visibility(is_transfer)
        self.category.select.set_visibility(not is_transfer)
        self.account.select.props(f'label="{self._account_label(self._type)}"')

    def _on_type_changed(self, value: TransactionType) -> None:
        self._type = TransactionType(value)
        self.category.set_transaction_type(self._type)
        self._apply_type_visibility()
        self._rebuild_to_account()
        if self._on_type_change is not None:
            self._on_type_change(self._type)

    def _on_from_account_changed(self, _value: int | None) -> None:
        self._rebuild_to_account()

    def _rebuild_to_account(self) -> None:
        """振替先の選択肢から振替元を除いて作り直す。"""
        from_id = self.account.get_value()
        to_id = self.to_account.get_value()
        self.to_account.set_accounts(
            self._accounts,
            current_account_id=to_id,
            exclude_account_id=from_id,
        )

    def get_values(self) -> TransactionFormValues:
        """入力値を返す。金額・日付の形式が不正なら ValidationError を送出する。"""
        is_transfer = self._type is TransactionType.TRANSFER
        return TransactionFormValues(
            type=self._type,
            account_id=self.account.get_value(),
            to_account_id=self.to_account.get_value() if is_transfer else None,
            transaction_date=_parse_date(self.date_input.value),
            amount=self.amount.get_value(),
            category_id=None if is_transfer else self.category.get_value(),
            memo=self.memo.value,
            status=TransactionStatus(self.status.value),
        )

    def get_draft_values(self) -> TransactionFormValues:
        """検証なしで入力途中の値を返す(区分変更など保存以外の経路用)。

        金額・日付が空または不正なら None とし、例外は送出しない。
        """
        is_transfer = self._type is TransactionType.TRANSFER
        try:
            amount = self.amount.get_value()
        except ValidationError:
            amount = None
        try:
            transaction_date = _parse_date(self.date_input.value)
        except ValidationError:
            transaction_date = None
        return TransactionFormValues(
            type=self._type,
            account_id=self.account.get_value(),
            to_account_id=self.to_account.get_value() if is_transfer else None,
            transaction_date=transaction_date,
            amount=amount,
            category_id=None if is_transfer else self.category.get_value(),
            memo=self.memo.value,
            status=TransactionStatus(self.status.value),
        )

    def set_values(self, values: TransactionFormValues, *, keep_free_text: bool = False) -> None:
        """フォームへ値を設定する(区分・選択肢も更新する)。

        keep_free_text が真のときは、金額と取引日の入力文字列を上書きしない
        (区分変更で入力途中の不正値を失わないため)。
        """
        self._type = values.type
        self.type_toggle.value = values.type
        self._accounts_refresh(values)
        if not keep_free_text:
            self.date_input.value = (
                values.transaction_date.isoformat() if values.transaction_date else ""
            )
            self.amount.set_value(values.amount)
        self.category.set_transaction_type(values.type, current_category_id=values.category_id)
        self.category.set_value(values.category_id)
        self.memo.value = values.memo or ""
        self.status.value = values.status
        self._apply_type_visibility()

    def _accounts_refresh(self, values: TransactionFormValues) -> None:
        self.account.set_accounts(self._accounts, current_account_id=values.account_id)
        self.account.set_value(values.account_id)
        self.to_account.set_accounts(
            self._accounts,
            current_account_id=values.to_account_id,
            exclude_account_id=values.account_id,
        )
        self.to_account.set_value(values.to_account_id)

    def set_enabled(self, enabled: bool) -> None:
        """全入力欄の入力可否を設定する(保存処理中の二重送信防止用)。"""
        self._enabled = enabled
        self.type_toggle.set_enabled(enabled and not self._type_locked)
        self.account.set_enabled(enabled)
        self.to_account.set_enabled(enabled)
        self.date_input.set_enabled(enabled)
        self.amount.set_enabled(enabled)
        self.category.set_enabled(enabled)
        self.memo.set_enabled(enabled)
        self.status.set_enabled(enabled)
