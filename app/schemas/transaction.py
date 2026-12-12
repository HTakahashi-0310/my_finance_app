"""取引明細で使用するDTO。"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal

from app.models.enums import TransactionStatus, TransactionType

DEFAULT_PAGE_SIZE = 50
MAX_PAGE_SIZE = 200


@dataclass(frozen=True, slots=True)
class TransactionCreate:
    """通常明細(INCOME / EXPENSE)を登録するための入力DTO。

    amount は符号付き(INCOME は正、EXPENSE は負)か絶対額かをServiceが検証する。
    """

    account_id: int
    transaction_date: date
    type: TransactionType
    amount: Decimal
    category_id: int | None
    memo: str = ""
    status: TransactionStatus = TransactionStatus.CONFIRMED


@dataclass(frozen=True, slots=True)
class TransactionUpdate:
    """通常明細(INCOME / EXPENSE)を更新するための入力DTO。"""

    account_id: int
    transaction_date: date
    type: TransactionType
    amount: Decimal
    category_id: int | None
    memo: str = ""
    status: TransactionStatus = TransactionStatus.CONFIRMED


@dataclass(frozen=True, slots=True)
class TransferCreate:
    """振替(2明細)を登録するための入力DTO。amount は絶対額(正数)。"""

    amount: Decimal
    from_account_id: int
    to_account_id: int
    transaction_date: date
    memo: str = ""
    status: TransactionStatus = TransactionStatus.CONFIRMED


@dataclass(frozen=True, slots=True)
class TransferUpdate:
    """振替ペアを更新するための入力DTO。amount は絶対額(正数)。"""

    amount: Decimal
    from_account_id: int
    to_account_id: int
    transaction_date: date
    memo: str = ""
    status: TransactionStatus = TransactionStatus.CONFIRMED


@dataclass(frozen=True, slots=True)
class TransactionRead:
    """明細を画面へ返すための読取DTO。振替の場合は相手明細の情報を含む。"""

    id: int
    account_id: int
    account_name: str
    transaction_date: date
    type: TransactionType
    amount: Decimal
    category_id: int | None
    category_name: str | None
    parent_category_name: str | None
    memo: str
    status: TransactionStatus
    linked_transaction_id: int | None
    linked_account_id: int | None
    linked_account_name: str | None
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class TransferRead:
    """振替ペアを画面へ返すための読取DTO。outgoing は出金側(負)、incoming は入金側(正)。"""

    outgoing: TransactionRead
    incoming: TransactionRead


@dataclass(frozen=True, slots=True)
class TransactionSearchCriteria:
    """明細検索条件。指定した条件はすべてANDで結合する。

    カテゴリは指定IDと完全一致のみ(子カテゴリは含めない)。
    page は1始まり。
    """

    account_id: int | None = None
    start_date: date | None = None
    end_date: date | None = None
    type: TransactionType | None = None
    category_id: int | None = None
    keyword: str | None = None
    page: int = 1
    page_size: int = DEFAULT_PAGE_SIZE


@dataclass(frozen=True, slots=True)
class TransactionPage:
    """明細検索結果の1ページ分。"""

    items: Sequence[TransactionRead]
    total_count: int
    page: int
    page_size: int
    total_pages: int
