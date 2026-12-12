"""明細一括編集で使用するDTO。

一括編集画面は1口座単位で動作する。行は常に対象口座の明細を表し、行自体は
account_id を持たない(検証時に対象口座IDを別引数で渡す)。

金額は符号付きで保持する(INCOME は正、EXPENSE は負)。TRANSFER は対象口座側から見た
符号で、負なら対象口座から振替先口座への出金、正なら振替先口座から対象口座への入金を
表す。振替は対象口座側の1行でペアを表現し、相手側は transfer_account_id で指定する。
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from enum import StrEnum

from app.models.enums import TransactionStatus, TransactionType
from app.schemas.transaction import TransactionRead


class BulkRowState(StrEnum):
    """一括編集の行状態。未変更の既存行は検証対象に含めない(DB側で重複判定される)。"""

    NEW = "NEW"
    CHANGED = "CHANGED"
    DELETED = "DELETED"


# BulkRowError.field に使う項目名(画面のセルに対応する)。
FIELD_ROW = "row"
FIELD_ID = "id"
FIELD_TYPE = "type"
FIELD_DATE = "transaction_date"
FIELD_AMOUNT = "amount"
FIELD_CATEGORY = "category_id"
FIELD_MEMO = "memo"
FIELD_STATUS = "status"
FIELD_TRANSFER_ACCOUNT = "transfer_account_id"


@dataclass(frozen=True, slots=True)
class BulkRowOriginal:
    """読込時点の既存明細の値(楽観的排他用)。保存時にDBの現在値と比較する。

    amount は符号付き(対象口座側から見た値)。振替の場合は transfer_account_id に
    相手口座IDを持ち、相手側明細の変更(金額・日付・状態・口座)も検出対象になる。
    memo は DB に保存されている値そのもの(正規化済み)を保持する。
    """

    transaction_date: date
    type: TransactionType
    amount: Decimal
    category_id: int | None
    memo: str
    status: TransactionStatus
    transfer_account_id: int | None = None

    @classmethod
    def from_transaction_read(cls, read: TransactionRead) -> BulkRowOriginal:
        """TransactionRead(対象口座側の明細)から元の値を作る。

        振替の相手口座は read.linked_account_id から取得する。
        """
        return cls(
            transaction_date=read.transaction_date,
            type=read.type,
            amount=read.amount,
            category_id=read.category_id,
            memo=read.memo,
            status=read.status,
            transfer_account_id=read.linked_account_id,
        )


@dataclass(frozen=True, slots=True)
class BulkRowDraft:
    """一括編集の1行分の入力DTO。

    row_no は画面上の行番号(1始まり、エラー表示用)。
    NEW は transaction_id=None、CHANGED / DELETED は既存明細IDが必須。
    既存の振替ペアはどちら側のIDでも、対象口座側の明細のIDを指定する。
    DELETED 行は内容を検証しない(ID の存在、対象口座への帰属、元の値との一致のみ)。
    未入力は None で表す(必須欠落として検証される)。

    original は CHANGED / DELETED 行の読込時の値で、同時編集の検出に使う。
    CHANGED / DELETED で明細IDがあるのに original が None の行は、呼出し側の
    プログラム誤りとして BulkEditService が ValueError を送出する。NEW は None。
    """

    row_no: int
    state: BulkRowState
    transaction_id: int | None = None
    transaction_date: date | None = None
    type: TransactionType | None = None
    amount: Decimal | None = None
    category_id: int | None = None
    memo: str | None = ""
    status: TransactionStatus = TransactionStatus.CONFIRMED
    transfer_account_id: int | None = None
    original: BulkRowOriginal | None = None


@dataclass(frozen=True, slots=True)
class BulkRowError:
    """セル単位の検証エラー。field は FIELD_* のいずれか(行全体は FIELD_ROW)。"""

    row_no: int
    field: str
    message: str


@dataclass(frozen=True, slots=True)
class BulkValidationResult:
    """一括編集の検証結果。DBへは何も書き込まれていない。"""

    errors: Sequence[BulkRowError]
    new_count: int
    changed_count: int
    deleted_count: int

    @property
    def can_save(self) -> bool:
        """エラーがなく、保存すべき行が1件以上ある場合のみ True。"""
        return not self.errors and (self.new_count + self.changed_count + self.deleted_count) > 0


@dataclass(frozen=True, slots=True)
class BulkSaveResult:
    """一括保存の結果。errors があるか保存対象がなければ saved=False でDBは無変更。

    件数は行単位(振替ペアは1行)。saved=False の場合の件数は入力行の集計。
    """

    errors: Sequence[BulkRowError]
    saved: bool
    new_count: int
    changed_count: int
    deleted_count: int
