"""口座種、名義、カテゴリのマスタモデル。"""

from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    ForeignKey,
    Integer,
    String,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin

if TYPE_CHECKING:
    from app.models.account import Account
    from app.models.transaction import Transaction


class AccountType(TimestampMixin, Base):
    """口座種マスタ。"""

    __tablename__ = "account_types"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(
        String(100),
        unique=True,
        nullable=False,
    )
    display_order: Mapped[int] = mapped_column(
        Integer,
        default=0,
        server_default=text("0"),
        nullable=False,
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean,
        default=True,
        server_default=text("1"),
        nullable=False,
    )

    accounts: Mapped[list[Account]] = relationship(
        back_populates="account_type",
    )


class Owner(TimestampMixin, Base):
    """名義マスタ。"""

    __tablename__ = "owners"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(
        String(100),
        unique=True,
        nullable=False,
    )
    display_order: Mapped[int] = mapped_column(
        Integer,
        default=0,
        server_default=text("0"),
        nullable=False,
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean,
        default=True,
        server_default=text("1"),
        nullable=False,
    )

    accounts: Mapped[list[Account]] = relationship(
        back_populates="owner",
    )


class Category(TimestampMixin, Base):
    """収入・支出カテゴリ。"""

    __tablename__ = "categories"
    __table_args__ = (
        CheckConstraint(
            "type IN ('INCOME', 'EXPENSE')",
            name="category_type",
        ),
        CheckConstraint(
            "parent_id IS NULL OR parent_id <> id",
            name="category_parent_not_self",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
    )
    type: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
    )
    parent_id: Mapped[int | None] = mapped_column(
        ForeignKey(
            "categories.id",
            ondelete="RESTRICT",
        ),
        nullable=True,
    )
    display_order: Mapped[int] = mapped_column(
        Integer,
        default=0,
        server_default=text("0"),
        nullable=False,
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean,
        default=True,
        server_default=text("1"),
        nullable=False,
    )

    parent: Mapped[Category | None] = relationship(
        back_populates="children",
        remote_side=lambda: Category.id,
        foreign_keys=lambda: Category.parent_id,
    )
    children: Mapped[list[Category]] = relationship(
        back_populates="parent",
        foreign_keys=lambda: Category.parent_id,
        order_by=lambda: (
            Category.display_order,
            Category.name,
            Category.id,
        ),
    )
    transactions: Mapped[list[Transaction]] = relationship(
        back_populates="category",
    )
