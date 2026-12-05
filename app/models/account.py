"""口座モデル。"""

from __future__ import annotations

from decimal import Decimal
from typing import TYPE_CHECKING

from sqlalchemy import (
    Boolean,
    ForeignKey,
    Integer,
    Numeric,
    String,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin

if TYPE_CHECKING:
    from app.models.csv_format import CsvImportHistory
    from app.models.master import AccountType, Owner
    from app.models.transaction import Transaction


class Account(TimestampMixin, Base):
    """金融口座、証券口座、現金などの管理単位。"""

    __tablename__ = "accounts"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(
        String(200),
        nullable=False,
    )
    account_type_id: Mapped[int] = mapped_column(
        ForeignKey(
            "account_types.id",
            ondelete="RESTRICT",
        ),
        nullable=False,
    )
    owner_id: Mapped[int] = mapped_column(
        ForeignKey(
            "owners.id",
            ondelete="RESTRICT",
        ),
        nullable=False,
    )
    current_balance: Mapped[Decimal] = mapped_column(
        Numeric(15, 2),
        default=lambda: Decimal("0.00"),
        server_default=text("0.00"),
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

    account_type: Mapped[AccountType] = relationship(
        back_populates="accounts",
    )
    owner: Mapped[Owner] = relationship(
        back_populates="accounts",
    )
    transactions: Mapped[list[Transaction]] = relationship(
        back_populates="account",
    )
    import_histories: Mapped[list[CsvImportHistory]] = relationship(
        back_populates="account",
    )
