"""IntegrityErrorを業務例外へ変換する共通ヘルパ。

SQLiteのメッセージ形式 (実測):

- CHECK: ``CHECK constraint failed: <実制約名>`` (命名規約適用後の名前)
- UNIQUE: ``UNIQUE constraint failed: <table>.<col>, ...`` (制約名ではなく列名)
- FOREIGN KEY: ``FOREIGN KEY constraint failed`` (制約名・列名なし)

そのため CHECK は制約名、UNIQUE は列名集合で判定する。外部キー違反は原因
 (存在しない参照先への挿入か、参照中データの削除か)を区別できないため、
一律 ``ReferencedMasterError`` とする。

判定できなかったIntegrityError (NOT NULL違反など想定外のもの)は、内部情報を
利用者へ出さない汎用の ``ApplicationError`` に変換する。呼び出し側は
``raise translate_integrity_error(error) from error`` の形で使う。
本関数は変換のみを行い、rollbackやRepository呼出しは行わない。
"""

from __future__ import annotations

from sqlalchemy.exc import IntegrityError

from app.exceptions import (
    ApplicationError,
    DuplicateTransactionError,
    ReferencedMasterError,
    TransferConsistencyError,
    ValidationError,
)

# 実DBの制約名 (app/models/base.py の命名規約適用後)。
CK_TRANSACTION_AMOUNT_NONZERO = "ck_transactions_transaction_amount_nonzero"
CK_TRANSACTION_TYPE = "ck_transactions_transaction_type"
CK_TRANSACTION_STATUS = "ck_transactions_transaction_status"
CK_TRANSACTION_LINK_NOT_SELF = "ck_transactions_transaction_link_not_self"
# UNIQUE違反は列名で報告されるため、制約 uq_transaction_duplicate の列集合で判定する。
UQ_TRANSACTION_DUPLICATE_COLUMNS = frozenset(
    {
        "transactions.account_id",
        "transactions.transaction_date",
        "transactions.amount",
        "transactions.memo",
    }
)
# uq_transaction_linked_transaction の列集合。
UQ_TRANSACTION_LINKED_COLUMNS = frozenset({"transactions.linked_transaction_id"})

_UNIQUE_PREFIX = "UNIQUE constraint failed:"
_CHECK_PREFIX = "CHECK constraint failed:"
_FOREIGN_KEY_MESSAGE = "FOREIGN KEY constraint failed"


def translate_integrity_error(error: IntegrityError) -> ApplicationError:
    """IntegrityErrorを対応する業務例外のインスタンスへ変換する。"""
    message = str(error.orig)

    if message.startswith(_UNIQUE_PREFIX):
        columns = frozenset(
            column.strip() for column in message.removeprefix(_UNIQUE_PREFIX).split(",")
        )
        if columns == UQ_TRANSACTION_DUPLICATE_COLUMNS:
            return DuplicateTransactionError("同じ明細が既に登録されています。")
        if columns == UQ_TRANSACTION_LINKED_COLUMNS:
            return TransferConsistencyError("振替の相手明細が既に別の明細と紐づいています。")

    elif message.startswith(_CHECK_PREFIX):
        name = message.removeprefix(_CHECK_PREFIX).strip()
        if name == CK_TRANSACTION_AMOUNT_NONZERO:
            return ValidationError("金額に0は指定できません。")
        if name in (CK_TRANSACTION_TYPE, CK_TRANSACTION_STATUS):
            return ValidationError("取引区分または状態が不正です。")
        if name == CK_TRANSACTION_LINK_NOT_SELF:
            return TransferConsistencyError("振替の相手明細に自分自身は指定できません。")

    elif message == _FOREIGN_KEY_MESSAGE:
        return ReferencedMasterError("参照関係が不正なため、操作できません。")

    return ApplicationError("データの整合性エラーが発生しました。")
