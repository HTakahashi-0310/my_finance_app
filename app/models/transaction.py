"""取引明細モデル。"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import TYPE_CHECKING

from sqlalchemy import (
    CheckConstraint,
    Date,
    ForeignKey,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin
from app.models.enums import TransactionStatus

if TYPE_CHECKING:
    from app.models.account import Account
    from app.models.master import Category


class Transaction(TimestampMixin, Base):
    """収入、支出、振替を表す取引明細。"""

    __tablename__ = "transactions"
    __table_args__ = (
        UniqueConstraint(
            "account_id",
            "transaction_date",
            "amount",
            "memo",
            name="uq_transaction_duplicate",
        ),
        UniqueConstraint(
            "linked_transaction_id",
            name="uq_transaction_linked_transaction",
        ),
        CheckConstraint(
            "amount <> 0",
            name="transaction_amount_nonzero",
        ),
        CheckConstraint(
            "type IN ('INCOME', 'EXPENSE', 'TRANSFER')",
            name="transaction_type",
        ),
        CheckConstraint(
            "status IN ('CONFIRMED', 'PENDING')",
            name="transaction_status",
        ),
        CheckConstraint(
            "linked_transaction_id IS NULL OR linked_transaction_id <> id",
            name="transaction_link_not_self",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    account_id: Mapped[int] = mapped_column(
        ForeignKey(
            "accounts.id",
            ondelete="RESTRICT",
        ),
        nullable=False,
    )
    linked_transaction_id: Mapped[int | None] = mapped_column(
        ForeignKey(
            "transactions.id",
            ondelete="RESTRICT",
        ),
        nullable=True,
    )
    transaction_date: Mapped[date] = mapped_column(
        Date,
        nullable=False,
    )
    type: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
    )
    amount: Mapped[Decimal] = mapped_column(
        Numeric(15, 2),
        nullable=False,
    )
    category_id: Mapped[int | None] = mapped_column(
        ForeignKey(
            "categories.id",
            ondelete="RESTRICT",
        ),
        nullable=True,
    )
    memo: Mapped[str] = mapped_column(
        Text,
        default="",
        server_default=text("''"),
        nullable=False,
    )
    status: Mapped[str] = mapped_column(
        String(20),
        default=TransactionStatus.CONFIRMED.value,
        server_default=text("'CONFIRMED'"),
        nullable=False,
    )

    account: Mapped[Account] = relationship(
        back_populates="transactions",
    )
    category: Mapped[Category | None] = relationship(
        back_populates="transactions",
    )
    linked_transaction: Mapped[Transaction | None] = relationship(
        "Transaction",
        foreign_keys=[linked_transaction_id],
        remote_side=lambda: Transaction.id,
        uselist=False,
        post_update=True,
    )
