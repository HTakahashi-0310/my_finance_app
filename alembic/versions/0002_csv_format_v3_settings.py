"""Add CSV syntax and amount normalization settings.

Revision ID: 0002_csv_format_v3_settings
Revises: 0001_initial_schema
Create Date: 2026-12-05
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0002_csv_format_v3_settings"
down_revision: str | None = "0001_initial_schema"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_NEW_FIELD_NAME_CONSTRAINT = (
    "field_name IN ("
    "'transaction_date', "
    "'amount', "
    "'debit_amount', "
    "'credit_amount', "
    "'memo', "
    "'transaction_type', "
    "'balance', "
    "'currency')"
)

_OLD_FIELD_NAME_CONSTRAINT = (
    "field_name IN ("
    "'transaction_date', "
    "'amount', "
    "'memo', "
    "'transaction_type', "
    "'balance', "
    "'currency')"
)


def upgrade() -> None:
    """既存データを維持してv3のCSV設定を追加する。"""

    # csv_formatsは子テーブルからON DELETE CASCADEで参照されている。
    # SQLiteのbatch operationで親テーブルを再作成すると、既存の列マッピングが
    # 削除される可能性があるため、ここではADD COLUMNを直接実行する。
    op.add_column(
        "csv_formats",
        sa.Column(
            "quote_char",
            sa.String(length=1),
            sa.CheckConstraint(
                "quote_char IS NULL OR length(quote_char) = 1",
                name="csv_format_quote_char_length",
            ),
            server_default=sa.text("'\"'"),
            nullable=True,
        ),
    )
    op.add_column(
        "csv_formats",
        sa.Column(
            "quoting_mode",
            sa.String(length=20),
            sa.CheckConstraint(
                "quoting_mode IN ('MINIMAL', 'ALL', 'NONE')",
                name="csv_format_quoting_mode",
            ),
            server_default=sa.text("'MINIMAL'"),
            nullable=False,
        ),
    )
    op.add_column(
        "csv_formats",
        sa.Column(
            "escape_char",
            sa.String(length=1),
            sa.CheckConstraint(
                "escape_char IS NULL OR length(escape_char) = 1",
                name="csv_format_escape_char_length",
            ),
            nullable=True,
        ),
    )
    op.add_column(
        "csv_formats",
        sa.Column(
            "skip_initial_space",
            sa.Boolean(),
            server_default=sa.text("0"),
            nullable=False,
        ),
    )
    op.add_column(
        "csv_formats",
        sa.Column(
            "amount_mode",
            sa.String(length=20),
            sa.CheckConstraint(
                "amount_mode IN ('SIGNED_SINGLE', 'DEBIT_CREDIT')",
                name="csv_format_amount_mode",
            ),
            server_default=sa.text("'SIGNED_SINGLE'"),
            nullable=False,
        ),
    )
    op.add_column(
        "csv_formats",
        sa.Column(
            "thousands_separator",
            sa.String(length=1),
            sa.CheckConstraint(
                "thousands_separator IS NULL OR length(thousands_separator) = 1",
                name="csv_format_thousands_separator_length",
            ),
            server_default=sa.text("','"),
            nullable=True,
        ),
    )
    op.add_column(
        "csv_formats",
        sa.Column(
            "decimal_separator",
            sa.String(length=1),
            sa.CheckConstraint(
                "length(decimal_separator) = 1",
                name="csv_format_decimal_separator_length",
            ),
            server_default=sa.text("'.'"),
            nullable=False,
        ),
    )
    op.add_column(
        "csv_formats",
        sa.Column(
            "currency_symbols",
            sa.Text(),
            server_default=sa.text("'[]'"),
            nullable=False,
        ),
    )
    op.add_column(
        "csv_formats",
        sa.Column(
            "negative_format",
            sa.String(length=20),
            sa.CheckConstraint(
                "negative_format IN ('LEADING_MINUS', 'TRAILING_MINUS', 'PARENTHESES')",
                name="csv_format_negative_format",
            ),
            server_default=sa.text("'LEADING_MINUS'"),
            nullable=False,
        ),
    )

    # field_nameのCHECK制約変更にはSQLiteのテーブル再作成が必要だが、
    # このテーブルは子側なので親csv_formatsの既存行に影響しない。
    with op.batch_alter_table("csv_format_columns") as batch_op:
        batch_op.drop_constraint(
            "csv_format_column_field_name",
            type_="check",
        )
        batch_op.create_check_constraint(
            "csv_format_column_field_name",
            _NEW_FIELD_NAME_CONSTRAINT,
        )


def downgrade() -> None:
    """v3設定を削除する。新内部項目が使われている場合は安全のため停止する。"""

    connection = op.get_bind()
    v3_mapping_count = connection.execute(
        sa.text(
            "SELECT COUNT(*) FROM csv_format_columns "
            "WHERE field_name IN ('debit_amount', 'credit_amount')"
        )
    ).scalar_one()
    if v3_mapping_count:
        raise RuntimeError(
            "debit_amountまたはcredit_amountの列マッピングが存在するため、"
            "0001_initial_schemaへdowngradeできません。"
        )

    with op.batch_alter_table("csv_format_columns") as batch_op:
        batch_op.drop_constraint(
            "csv_format_column_field_name",
            type_="check",
        )
        batch_op.create_check_constraint(
            "csv_format_column_field_name",
            _OLD_FIELD_NAME_CONSTRAINT,
        )

    # upgradeと同様に親テーブルのbatch再作成を避ける。
    # SQLite 3.35以降のDROP COLUMNをAlembic経由で実行する。
    op.drop_column("csv_formats", "negative_format")
    op.drop_column("csv_formats", "currency_symbols")
    op.drop_column("csv_formats", "decimal_separator")
    op.drop_column("csv_formats", "thousands_separator")
    op.drop_column("csv_formats", "amount_mode")
    op.drop_column("csv_formats", "skip_initial_space")
    op.drop_column("csv_formats", "escape_char")
    op.drop_column("csv_formats", "quoting_mode")
    op.drop_column("csv_formats", "quote_char")
