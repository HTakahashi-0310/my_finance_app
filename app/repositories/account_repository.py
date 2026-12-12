"""口座モデル向けRepository。"""

from __future__ import annotations

from collections.abc import Sequence
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload

from app.models.account import Account
from app.models.transaction import Transaction
from app.repositories.base import BaseRepository


class AccountRepository(BaseRepository[Account]):
    """口座のRepository。"""

    def __init__(self, session: Session) -> None:
        super().__init__(session, Account)

    def get_with_master_data(
        self,
        account_id: int,
    ) -> Account | None:
        """口座種と名義をeager loadして口座を取得する。"""
        statement = (
            select(Account)
            .where(Account.id == account_id)
            .options(
                joinedload(Account.account_type),
                joinedload(Account.owner),
            )
        )
        return self.session.scalar(statement)

    def list_ordered(
        self,
        *,
        include_inactive: bool = False,
    ) -> Sequence[Account]:
        """口座種と名義を含め、表示順で口座を取得する。"""
        statement = select(Account).options(
            joinedload(Account.account_type),
            joinedload(Account.owner),
        )

        if not include_inactive:
            statement = statement.where(Account.is_active.is_(True))

        statement = statement.order_by(
            Account.display_order,
            Account.name,
            Account.id,
        )
        return self.session.scalars(statement).all()

    def list_by_owner(
        self,
        owner_id: int,
        *,
        include_inactive: bool = False,
    ) -> Sequence[Account]:
        """指定された名義の口座を取得する。"""
        statement = (
            select(Account)
            .where(Account.owner_id == owner_id)
            .options(
                joinedload(Account.account_type),
                joinedload(Account.owner),
            )
        )

        if not include_inactive:
            statement = statement.where(Account.is_active.is_(True))

        statement = statement.order_by(
            Account.display_order,
            Account.name,
            Account.id,
        )
        return self.session.scalars(statement).all()

    def list_by_account_type(
        self,
        account_type_id: int,
        *,
        include_inactive: bool = False,
    ) -> Sequence[Account]:
        """指定された口座種の口座を取得する。"""
        statement = (
            select(Account)
            .where(Account.account_type_id == account_type_id)
            .options(
                joinedload(Account.account_type),
                joinedload(Account.owner),
            )
        )

        if not include_inactive:
            statement = statement.where(Account.is_active.is_(True))

        statement = statement.order_by(
            Account.display_order,
            Account.name,
            Account.id,
        )
        return self.session.scalars(statement).all()

    def count_transactions(
        self,
        account_id: int,
    ) -> int:
        """指定口座に登録された明細件数を返す。"""
        statement = (
            select(func.count(Transaction.id))
            .select_from(Transaction)
            .where(Transaction.account_id == account_id)
        )
        return int(self.session.scalar(statement) or 0)

    def count_transactions_by_account(self) -> dict[int, int]:
        """口座ごとの明細件数を1クエリでまとめて返す(明細0件の口座は含まない)。"""
        statement = select(Transaction.account_id, func.count(Transaction.id)).group_by(
            Transaction.account_id
        )
        return {
            int(account_id): int(count) for account_id, count in self.session.execute(statement)
        }

    def update_balance(
        self,
        account: Account,
        new_balance: Decimal,
    ) -> Account:
        """口座残高を更新する。

        値の妥当性確認、更新前後のログ、トランザクション確定は
        Application Serviceが担当する。
        """
        if not isinstance(new_balance, Decimal):
            raise TypeError("new_balance must be a Decimal")

        account.current_balance = new_balance
        return account

    def deactivate(
        self,
        account: Account,
    ) -> Account:
        """口座を論理的に無効化する。"""
        account.is_active = False
        return account

    def activate(
        self,
        account: Account,
    ) -> Account:
        """口座を再度有効化する。"""
        account.is_active = True
        return account

    def sum_active_balance(self) -> Decimal:
        """有効口座のcurrent_balance合計を返す。口座が無ければ0。"""
        statement = select(func.sum(Account.current_balance)).where(Account.is_active.is_(True))
        value = self.session.scalar(statement)
        if value is None:
            return Decimal("0.00")
        return Decimal(str(value)).quantize(Decimal("0.01"))
