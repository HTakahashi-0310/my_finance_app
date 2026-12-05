"""Alembic実行環境。"""

from __future__ import annotations

from logging.config import fileConfig
from typing import cast

from sqlalchemy import Connection

from alembic import context
from app.config import settings
from app.database import create_sqlite_engine
from app.models import Base

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def get_database_url() -> str:
    """環境変数を反映したSQLite URLを返す。"""
    return settings.database_url


def configure_migration_context(
    connection: Connection,
) -> None:
    """オンライン実行用MigrationContextを構成する。"""
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        compare_type=True,
        compare_server_default=True,
        render_as_batch=True,
    )


def run_migrations_offline() -> None:
    """DBへ接続せず、SQLとしてマイグレーションを生成する。"""
    context.configure(
        url=get_database_url(),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
        compare_server_default=True,
        render_as_batch=True,
    )

    with context.begin_transaction():
        context.run_migrations()


def run_migrations_with_connection(
    connection: Connection,
) -> None:
    """既存Connection上でマイグレーションを実行する。"""
    configure_migration_context(connection)

    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """SQLiteへ接続してマイグレーションを実行する。"""
    supplied_connection = config.attributes.get("connection")

    if supplied_connection is not None:
        run_migrations_with_connection(cast(Connection, supplied_connection))
        return

    migration_engine = create_sqlite_engine(settings.database_path)

    try:
        with migration_engine.connect() as connection:
            run_migrations_with_connection(connection)
    finally:
        migration_engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
