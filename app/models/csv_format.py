"""CSVフォーマット、列マッピング、取込履歴モデル。"""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin
from app.models.enums import CsvAmountMode, CsvNegativeFormat, CsvQuotingMode

if TYPE_CHECKING:
    from app.models.account import Account


class CsvFormat(TimestampMixin, Base):
    """利用者が定義するCSVフォーマット。"""

    __tablename__ = "csv_formats"
    __table_args__ = (
        CheckConstraint(
            "header_row_no >= 0",
            name="csv_format_header_row_nonnegative",
        ),
        CheckConstraint(
            "length(delimiter) > 0",
            name="csv_format_delimiter_not_empty",
        ),
        CheckConstraint(
            "length(encoding) > 0",
            name="csv_format_encoding_not_empty",
        ),
        CheckConstraint(
            "quote_char IS NULL OR length(quote_char) = 1",
            name="csv_format_quote_char_length",
        ),
        CheckConstraint(
            "escape_char IS NULL OR length(escape_char) = 1",
            name="csv_format_escape_char_length",
        ),
        CheckConstraint(
            "thousands_separator IS NULL OR length(thousands_separator) = 1",
            name="csv_format_thousands_separator_length",
        ),
        CheckConstraint(
            "length(decimal_separator) = 1",
            name="csv_format_decimal_separator_length",
        ),
        CheckConstraint(
            "quoting_mode IN ('MINIMAL', 'ALL', 'NONE')",
            name="csv_format_quoting_mode",
        ),
        CheckConstraint(
            "amount_mode IN ('SIGNED_SINGLE', 'DEBIT_CREDIT')",
            name="csv_format_amount_mode",
        ),
        CheckConstraint(
            "negative_format IN ('LEADING_MINUS', 'TRAILING_MINUS', 'PARENTHESES')",
            name="csv_format_negative_format",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(150), unique=True, nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    header_row_no: Mapped[int] = mapped_column(
        Integer,
        default=0,
        server_default=text("0"),
        nullable=False,
    )
    delimiter: Mapped[str] = mapped_column(
        String(10),
        default=",",
        server_default=text("','"),
        nullable=False,
    )
    encoding: Mapped[str] = mapped_column(String(50), nullable=False)
    quote_char: Mapped[str | None] = mapped_column(
        String(1).evaluates_none(),
        default='"',
        server_default=text("'\"'"),
        nullable=True,
    )
    quoting_mode: Mapped[str] = mapped_column(
        String(20),
        default=CsvQuotingMode.MINIMAL.value,
        server_default=text("'MINIMAL'"),
        nullable=False,
    )
    escape_char: Mapped[str | None] = mapped_column(String(1), nullable=True)
    skip_initial_space: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
        server_default=text("0"),
        nullable=False,
    )
    amount_mode: Mapped[str] = mapped_column(
        String(20),
        default=CsvAmountMode.SIGNED_SINGLE.value,
        server_default=text("'SIGNED_SINGLE'"),
        nullable=False,
    )
    thousands_separator: Mapped[str | None] = mapped_column(
        String(1),
        default=",",
        server_default=text("','"),
        nullable=True,
    )
    decimal_separator: Mapped[str] = mapped_column(
        String(1),
        default=".",
        server_default=text("'.'"),
        nullable=False,
    )
    currency_symbols: Mapped[str] = mapped_column(
        Text,
        default="[]",
        server_default=text("'[]'"),
        nullable=False,
    )
    negative_format: Mapped[str] = mapped_column(
        String(20),
        default=CsvNegativeFormat.LEADING_MINUS.value,
        server_default=text("'LEADING_MINUS'"),
        nullable=False,
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean,
        default=True,
        server_default=text("1"),
        nullable=False,
    )
    columns: Mapped[list[CsvFormatColumn]] = relationship(
        back_populates="csv_format",
        cascade="all, delete-orphan",
        order_by=lambda: CsvFormatColumn.sort_order,
    )
    import_histories: Mapped[list[CsvImportHistory]] = relationship(
        back_populates="csv_format",
    )


class CsvFormatColumn(Base):
    """CSV列と内部項目のマッピング定義。"""

    __tablename__ = "csv_format_columns"
    __table_args__ = (
        UniqueConstraint(
            "csv_format_id",
            "csv_column_name",
            "field_name",
            name="uq_csv_mapping",
        ),
        CheckConstraint(
            "field_name IN ("
            "'transaction_date', "
            "'amount', "
            "'debit_amount', "
            "'credit_amount', "
            "'memo', "
            "'transaction_type', "
            "'balance', "
            "'currency'"
            ")",
            name="csv_format_column_field_name",
        ),
        CheckConstraint(
            "length(csv_column_name) > 0",
            name="csv_format_column_name_not_empty",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    csv_format_id: Mapped[int] = mapped_column(
        ForeignKey("csv_formats.id", ondelete="CASCADE"),
        nullable=False,
    )
    csv_column_name: Mapped[str] = mapped_column(String(200), nullable=False)
    field_name: Mapped[str] = mapped_column(String(50), nullable=False)
    transform_rule: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_required: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
        server_default=text("0"),
        nullable=False,
    )
    sort_order: Mapped[int] = mapped_column(
        Integer,
        default=0,
        server_default=text("0"),
        nullable=False,
    )
    csv_format: Mapped[CsvFormat] = relationship(back_populates="columns")


class CsvImportHistory(Base):
    """成功したCSV取込の実行履歴。"""

    __tablename__ = "csv_import_histories"
    __table_args__ = (
        CheckConstraint(
            "import_count >= 0",
            name="csv_import_history_import_count_nonnegative",
        ),
        CheckConstraint(
            "skip_count >= 0",
            name="csv_import_history_skip_count_nonnegative",
        ),
        CheckConstraint(
            "error_count >= 0",
            name="csv_import_history_error_count_nonnegative",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    account_id: Mapped[int] = mapped_column(
        ForeignKey("accounts.id", ondelete="RESTRICT"),
        nullable=False,
    )
    csv_format_id: Mapped[int] = mapped_column(
        ForeignKey("csv_formats.id", ondelete="RESTRICT"),
        nullable=False,
    )
    file_name: Mapped[str] = mapped_column(String(255), nullable=False)
    import_count: Mapped[int] = mapped_column(
        Integer,
        default=0,
        server_default=text("0"),
        nullable=False,
    )
    skip_count: Mapped[int] = mapped_column(
        Integer,
        default=0,
        server_default=text("0"),
        nullable=False,
    )
    error_count: Mapped[int] = mapped_column(
        Integer,
        default=0,
        server_default=text("0"),
        nullable=False,
    )
    imported_at: Mapped[datetime] = mapped_column(
        DateTime,
        default=datetime.now,
        nullable=False,
    )
    account: Mapped[Account] = relationship(back_populates="import_histories")
    csv_format: Mapped[CsvFormat] = relationship(back_populates="import_histories")
