"""口座管理で使用するDTO。"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal


@dataclass(frozen=True, slots=True)
class AccountCreate:
    """口座を新規登録するための入力DTO。

    initial_balance は登録時の現在残高(スナップショット)として保存する。
    """

    name: str
    account_type_id: int
    owner_id: int
    initial_balance: Decimal = field(default_factory=lambda: Decimal("0"))
    display_order: int = 0


@dataclass(frozen=True, slots=True)
class AccountUpdate:
    """口座を更新するための入力DTO。残高は含めない(残高更新は別ユースケース)。"""

    name: str
    account_type_id: int
    owner_id: int
    display_order: int


@dataclass(frozen=True, slots=True)
class AccountRead:
    """口座を画面へ返すための読取DTO。"""

    id: int
    name: str
    account_type_id: int
    account_type_name: str
    owner_id: int
    owner_name: str
    current_balance: Decimal
    display_order: int
    is_active: bool
    transaction_count: int
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class AccountBalanceUpdate:
    """残高を手動更新するための入力DTO。"""

    account_id: int
    new_balance: Decimal


@dataclass(frozen=True, slots=True)
class AccountBalanceUpdateResult:
    """残高手動更新の結果(更新前後の値)を返すDTO。"""

    account_id: int
    account_name: str
    previous_balance: Decimal
    new_balance: Decimal
    account: AccountRead
