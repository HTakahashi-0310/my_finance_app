"""マスタ管理で使用するDTO。"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from app.models.enums import CategoryType


@dataclass(frozen=True, slots=True)
class AccountTypeCreate:
    """口座種を新規登録するための入力DTO。"""

    name: str
    display_order: int = 0


@dataclass(frozen=True, slots=True)
class AccountTypeUpdate:
    """口座種を更新するための入力DTO。"""

    name: str
    display_order: int


@dataclass(frozen=True, slots=True)
class AccountTypeRead:
    """口座種を画面へ返すための読取DTO。"""

    id: int
    name: str
    display_order: int
    is_active: bool
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class OwnerCreate:
    """名義を新規登録するための入力DTO。"""

    name: str
    display_order: int = 0


@dataclass(frozen=True, slots=True)
class OwnerUpdate:
    """名義を更新するための入力DTO。"""

    name: str
    display_order: int


@dataclass(frozen=True, slots=True)
class OwnerRead:
    """名義を画面へ返すための読取DTO。"""

    id: int
    name: str
    display_order: int
    is_active: bool
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class CategoryCreate:
    """カテゴリを新規登録するための入力DTO。"""

    name: str
    type: CategoryType
    parent_id: int | None = None
    display_order: int = 0


@dataclass(frozen=True, slots=True)
class CategoryUpdate:
    """カテゴリを更新するための入力DTO。"""

    name: str
    type: CategoryType
    parent_id: int | None
    display_order: int


@dataclass(frozen=True, slots=True)
class CategoryRead:
    """カテゴリを画面へ返すための読取DTO。"""

    id: int
    name: str
    type: CategoryType
    parent_id: int | None
    display_order: int
    is_active: bool
    created_at: datetime
    updated_at: datetime
