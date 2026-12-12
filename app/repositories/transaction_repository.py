"""取引明細向けRepository。"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload

from app.models.account import Account
from app.models.master import Category
from app.models.transaction import Transaction
from app.repositories.base import BaseRepository


class TransactionRepository(BaseRepository[Transaction]):
    """取引明細のRepository。"""

    def __init__(self, session: Session) -> None:
        super().__init__(session, Transaction)

    def get_with_relations(self, transaction_id: int) -> Transaction | None:
        """口座、カテゴリ、振替相手をeager loadして取得する。"""
        statement = (
            select(Transaction)
            .where(Transaction.id == transaction_id)
            .options(
                joinedload(Transaction.account),
                joinedload(Transaction.category),
                joinedload(Transaction.linked_transaction),
            )
        )
        return self.session.scalar(statement)

    def count_by_category(self, category_id: int) -> int:
        """指定カテゴリを参照している明細の件数を返す。"""
        statement = (
            select(func.count())
            .select_from(Transaction)
            .where(Transaction.category_id == category_id)
        )
        return int(self.session.scalar(statement) or 0)

    def list_by_account(self, account_id: int) -> Sequence[Transaction]:
        """指定口座の明細を取引日降順で取得する。"""
        statement = (
            select(Transaction)
            .where(Transaction.account_id == account_id)
            .options(
                joinedload(Transaction.category),
                joinedload(Transaction.linked_transaction),
            )
            .order_by(Transaction.transaction_date.desc(), Transaction.id.desc())
        )
        return self.session.scalars(statement).all()

    def list_by_date_range(
        self,
        *,
        start_date: date,
        end_date: date,
        account_id: int | None = None,
    ) -> Sequence[Transaction]:
        """開始日と終了日を含む指定期間内の明細を取得する。"""
        statement = (
            select(Transaction)
            .where(
                Transaction.transaction_date >= start_date,
                Transaction.transaction_date <= end_date,
            )
            .options(
                joinedload(Transaction.account),
                joinedload(Transaction.category),
                joinedload(Transaction.linked_transaction),
            )
        )
        if account_id is not None:
            statement = statement.where(Transaction.account_id == account_id)

        statement = statement.order_by(
            Transaction.transaction_date.desc(),
            Transaction.id.desc(),
        )
        return self.session.scalars(statement).all()

    def search(
        self,
        *,
        account_id: int | None = None,
        start_date: date | None = None,
        end_date: date | None = None,
        transaction_type: str | None = None,
        category_id: int | None = None,
        keyword: str | None = None,
        offset: int = 0,
        limit: int = 50,
    ) -> tuple[Sequence[Transaction], int]:
        """条件(AND)で明細を検索し、(該当ページの明細, 総件数)を返す。

        取引日降順、ID降順。口座・カテゴリ・振替相手はeager loadする。
        keywordはmemoの部分一致で、LIKEの特殊文字はエスケープする。
        """
        conditions = []
        if account_id is not None:
            conditions.append(Transaction.account_id == account_id)
        if start_date is not None:
            conditions.append(Transaction.transaction_date >= start_date)
        if end_date is not None:
            conditions.append(Transaction.transaction_date <= end_date)
        if transaction_type is not None:
            conditions.append(Transaction.type == transaction_type)
        if category_id is not None:
            conditions.append(Transaction.category_id == category_id)
        if keyword:
            escaped = keyword.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            conditions.append(Transaction.memo.like(f"%{escaped}%", escape="\\"))

        total = int(
            self.session.scalar(
                select(func.count()).select_from(Transaction).where(*conditions),
            )
            or 0
        )
        statement = (
            select(Transaction)
            .where(*conditions)
            .options(
                joinedload(Transaction.account),
                joinedload(Transaction.category).joinedload(Category.parent),
                joinedload(Transaction.linked_transaction).joinedload(Transaction.account),
            )
            .order_by(Transaction.transaction_date.desc(), Transaction.id.desc())
            .offset(offset)
            .limit(limit)
        )
        return self.session.scalars(statement).all(), total

    def find_duplicate(
        self,
        *,
        account_id: int,
        transaction_date: date,
        amount: Decimal,
        memo: str,
        exclude_id: int | None = None,
    ) -> Transaction | None:
        """設計書で定義された4項目による重複候補を取得する。"""
        statement = select(Transaction).where(
            Transaction.account_id == account_id,
            Transaction.transaction_date == transaction_date,
            Transaction.amount == amount,
            Transaction.memo == memo,
        )
        if exclude_id is not None:
            statement = statement.where(Transaction.id != exclude_id)

        return self.session.scalar(statement)

    def find_transfer_pair(
        self,
        transaction_id: int,
    ) -> tuple[Transaction, Transaction] | None:
        """相互リンクされた振替ペアを取得する。

        対象明細、リンク先、または相互参照が存在しない場合はNoneを返す。
        振替の業務整合性確認は、Phase 4のTransferServiceが担当する。
        """
        transaction = self.get_by_id(transaction_id)
        if transaction is None or transaction.linked_transaction_id is None:
            return None

        linked = self.get_by_id(transaction.linked_transaction_id)
        if linked is None or linked.linked_transaction_id != transaction.id:
            return None

        return transaction, linked

    def list_transfer_pair_candidates(
        self,
        first_id: int,
        second_id: int,
    ) -> Sequence[Transaction]:
        """2つのIDに対応する明細をID順で取得する。"""
        statement = (
            select(Transaction)
            .where(Transaction.id.in_([first_id, second_id]))
            .order_by(Transaction.id)
        )
        return self.session.scalars(statement).all()

    def list_duplicate_candidates(
        self,
        *,
        account_id: int,
        transaction_date: date,
        amount: Decimal,
        memo: str,
    ) -> Sequence[Transaction]:
        """重複キーに一致する既存明細をすべて取得する。"""
        statement = (
            select(Transaction)
            .where(
                Transaction.account_id == account_id,
                Transaction.transaction_date == transaction_date,
                Transaction.amount == amount,
                Transaction.memo == memo,
            )
            .order_by(Transaction.id)
        )
        return self.session.scalars(statement).all()

    def list_duplicate_keys(
        self,
        *,
        account_id: int,
        start_date: date,
        end_date: date,
    ) -> set[tuple[date, Decimal, str]]:
        """口座と取引日範囲(両端を含む)で、重複キーの (取引日, 金額, memo) を一括取得する。

        CSV取込の重複検知用。エンティティを作らず3列だけを読み、件数ぶんのクエリを避ける。
        """
        statement = select(
            Transaction.transaction_date,
            Transaction.amount,
            Transaction.memo,
        ).where(
            Transaction.account_id == account_id,
            Transaction.transaction_date >= start_date,
            Transaction.transaction_date <= end_date,
        )
        return {(row[0], row[1], row[2]) for row in self.session.execute(statement)}

    def sum_by_month_and_type(
        self,
        *,
        start_date: date,
        end_date: date,
    ) -> list[tuple[str, str, Decimal]]:
        """期間内のINCOME/EXPENSEを (YYYY-MM, 区分, 合計) で1クエリ集計する。TRANSFERは除外。"""
        month_key = func.strftime("%Y-%m", Transaction.transaction_date)
        statement = (
            select(month_key, Transaction.type, func.sum(Transaction.amount))
            .where(
                Transaction.transaction_date >= start_date,
                Transaction.transaction_date <= end_date,
                Transaction.type.in_(["INCOME", "EXPENSE"]),
            )
            .group_by(month_key, Transaction.type)
        )
        return [
            (str(m), str(t), _to_decimal(total)) for m, t, total in self.session.execute(statement)
        ]

    def sum_expense_by_category(
        self,
        *,
        start_date: date,
        end_date: date,
    ) -> list[tuple[int | None, Decimal]]:
        """期間内のEXPENSEをカテゴリID別(未分類はNone)に1クエリ集計する。負数のまま返す。"""
        statement = (
            select(Transaction.category_id, func.sum(Transaction.amount))
            .where(
                Transaction.transaction_date >= start_date,
                Transaction.transaction_date <= end_date,
                Transaction.type == "EXPENSE",
            )
            .group_by(Transaction.category_id)
        )
        return [
            (None if cid is None else int(cid), _to_decimal(total))
            for cid, total in self.session.execute(statement)
        ]

    def sum_active_accounts_after_by_month(self, *, after_date: date) -> list[tuple[str, Decimal]]:
        """有効口座の取引日が after_date より後の全区分の明細を (YYYY-MM, 合計) で集計する。"""
        month_key = func.strftime("%Y-%m", Transaction.transaction_date)
        statement = (
            select(month_key, func.sum(Transaction.amount))
            .join(Account, Account.id == Transaction.account_id)
            .where(
                Account.is_active.is_(True),
                Transaction.transaction_date > after_date,
            )
            .group_by(month_key)
        )
        return [(str(m), _to_decimal(total)) for m, total in self.session.execute(statement)]

    def min_transaction_date(self) -> date | None:
        """最古の取引日を返す。明細が無ければNone。"""
        return self.session.scalar(select(func.min(Transaction.transaction_date)))


def _to_decimal(value: object) -> Decimal:
    """SQLiteのSUM結果(float混入の可能性あり)を小数2桁のDecimalへ正規化する。"""
    if value is None:
        return Decimal("0.00")
    return Decimal(str(value)).quantize(Decimal("0.01"))
