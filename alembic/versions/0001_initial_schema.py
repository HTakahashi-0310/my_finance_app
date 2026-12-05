"""Phase 1 initial database schema.

Revision ID: 0001_initial_schema
Revises:
Create Date: 2026-12-05
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0001_initial_schema"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Phase 1の全テーブルと制約を作成する。"""
    op.create_table(
        "account_types",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column("display_order", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("1"), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_account_types"),
        sa.UniqueConstraint("name", name="uq_account_types_name"),
    )
    op.create_table(
        "owners",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column("display_order", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("1"), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_owners"),
        sa.UniqueConstraint("name", name="uq_owners_name"),
    )
    op.create_table(
        "categories",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column("type", sa.String(length=20), nullable=False),
        sa.Column("parent_id", sa.Integer(), nullable=True),
        sa.Column("display_order", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("1"), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.CheckConstraint("type IN ('INCOME', 'EXPENSE')", name="category_type"),
        sa.CheckConstraint("parent_id IS NULL OR parent_id <> id", name="category_parent_not_self"),
        sa.ForeignKeyConstraint(
            ["parent_id"],
            ["categories.id"],
            name="fk_categories_parent_id_categories",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_categories"),
    )
    op.create_table(
        "csv_formats",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=150), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("header_row_no", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("delimiter", sa.String(length=10), server_default=sa.text("','"), nullable=False),
        sa.Column("encoding", sa.String(length=50), nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("1"), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.CheckConstraint("header_row_no >= 0", name="csv_format_header_row_nonnegative"),
        sa.CheckConstraint("length(delimiter) > 0", name="csv_format_delimiter_not_empty"),
        sa.CheckConstraint("length(encoding) > 0", name="csv_format_encoding_not_empty"),
        sa.PrimaryKeyConstraint("id", name="pk_csv_formats"),
        sa.UniqueConstraint("name", name="uq_csv_formats_name"),
    )
    op.create_table(
        "accounts",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("account_type_id", sa.Integer(), nullable=False),
        sa.Column("owner_id", sa.Integer(), nullable=False),
        sa.Column(
            "current_balance", sa.Numeric(15, 2), server_default=sa.text("0.00"), nullable=False
        ),
        sa.Column("display_order", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("1"), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["account_type_id"],
            ["account_types.id"],
            name="fk_accounts_account_type_id_account_types",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["owner_id"], ["owners.id"], name="fk_accounts_owner_id_owners", ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id", name="pk_accounts"),
    )
    op.create_table(
        "csv_format_columns",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("csv_format_id", sa.Integer(), nullable=False),
        sa.Column("csv_column_name", sa.String(length=200), nullable=False),
        sa.Column("field_name", sa.String(length=50), nullable=False),
        sa.Column("transform_rule", sa.Text(), nullable=True),
        sa.Column("is_required", sa.Boolean(), server_default=sa.text("0"), nullable=False),
        sa.Column("sort_order", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.CheckConstraint(
            "field_name IN ("
            "'transaction_date', "
            "'amount', "
            "'memo', "
            "'transaction_type', "
            "'balance', "
            "'currency')",
            name="csv_format_column_field_name",
        ),
        sa.CheckConstraint("length(csv_column_name) > 0", name="csv_format_column_name_not_empty"),
        sa.ForeignKeyConstraint(
            ["csv_format_id"],
            ["csv_formats.id"],
            name="fk_csv_format_columns_csv_format_id_csv_formats",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_csv_format_columns"),
        sa.UniqueConstraint(
            "csv_format_id", "csv_column_name", "field_name", name="uq_csv_mapping"
        ),
    )
    op.create_table(
        "transactions",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("account_id", sa.Integer(), nullable=False),
        sa.Column("linked_transaction_id", sa.Integer(), nullable=True),
        sa.Column("transaction_date", sa.Date(), nullable=False),
        sa.Column("type", sa.String(length=20), nullable=False),
        sa.Column("amount", sa.Numeric(15, 2), nullable=False),
        sa.Column("category_id", sa.Integer(), nullable=True),
        sa.Column("memo", sa.Text(), server_default=sa.text("''"), nullable=False),
        sa.Column(
            "status", sa.String(length=20), server_default=sa.text("'CONFIRMED'"), nullable=False
        ),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.CheckConstraint("amount <> 0", name="transaction_amount_nonzero"),
        sa.CheckConstraint("type IN ('INCOME', 'EXPENSE', 'TRANSFER')", name="transaction_type"),
        sa.CheckConstraint("status IN ('CONFIRMED', 'PENDING')", name="transaction_status"),
        sa.CheckConstraint(
            "linked_transaction_id IS NULL OR linked_transaction_id <> id",
            name="transaction_link_not_self",
        ),
        sa.ForeignKeyConstraint(
            ["account_id"],
            ["accounts.id"],
            name="fk_transactions_account_id_accounts",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["category_id"],
            ["categories.id"],
            name="fk_transactions_category_id_categories",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["linked_transaction_id"],
            ["transactions.id"],
            name="fk_transactions_linked_transaction_id_transactions",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_transactions"),
        sa.UniqueConstraint(
            "account_id", "transaction_date", "amount", "memo", name="uq_transaction_duplicate"
        ),
        sa.UniqueConstraint("linked_transaction_id", name="uq_transaction_linked_transaction"),
    )
    op.create_table(
        "csv_import_histories",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("account_id", sa.Integer(), nullable=False),
        sa.Column("csv_format_id", sa.Integer(), nullable=False),
        sa.Column("file_name", sa.String(length=255), nullable=False),
        sa.Column("import_count", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("skip_count", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("error_count", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("imported_at", sa.DateTime(), nullable=False),
        sa.CheckConstraint("import_count >= 0", name="csv_import_history_import_count_nonnegative"),
        sa.CheckConstraint("skip_count >= 0", name="csv_import_history_skip_count_nonnegative"),
        sa.CheckConstraint("error_count >= 0", name="csv_import_history_error_count_nonnegative"),
        sa.ForeignKeyConstraint(
            ["account_id"],
            ["accounts.id"],
            name="fk_csv_import_histories_account_id_accounts",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["csv_format_id"],
            ["csv_formats.id"],
            name="fk_csv_import_histories_csv_format_id_csv_formats",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_csv_import_histories"),
    )


def downgrade() -> None:
    """Phase 1の全テーブルを依存関係と逆順で削除する。"""
    op.drop_table("csv_import_histories")
    op.drop_table("transactions")
    op.drop_table("csv_format_columns")
    op.drop_table("accounts")
    op.drop_table("csv_formats")
    op.drop_table("categories")
    op.drop_table("owners")
    op.drop_table("account_types")
