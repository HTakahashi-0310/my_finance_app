"""SQLAlchemyのEngineおよびSession管理。"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.engine import Connection
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.config import settings, sqlite_url_from_path


def _enable_sqlite_foreign_keys(
    dbapi_connection: Any,
    connection_record: Any,
) -> None:
    """SQLite接続単位で外部キー制約を有効化する。"""
    del connection_record

    if not isinstance(dbapi_connection, sqlite3.Connection):
        return

    cursor = dbapi_connection.cursor()
    try:
        cursor.execute("PRAGMA foreign_keys=ON")
    finally:
        cursor.close()


def create_sqlite_engine(
    database_path: Path,
    *,
    echo: bool = False,
) -> Engine:
    """ファイルSQLite用Engineを生成する。

    親ディレクトリは必要に応じて作成するが、テーブルの作成や
    マイグレーションは行わない。
    """
    resolved_path = database_path.expanduser().resolve()
    resolved_path.parent.mkdir(parents=True, exist_ok=True)

    created_engine = create_engine(
        sqlite_url_from_path(resolved_path),
        echo=echo,
        connect_args={"check_same_thread": False},
    )
    event.listen(
        created_engine,
        "connect",
        _enable_sqlite_foreign_keys,
    )
    return created_engine


def create_in_memory_sqlite_engine(
    *,
    echo: bool = False,
) -> Engine:
    """同一接続を共有するインメモリSQLite Engineを生成する。

    主に小規模な単体テスト向け。利用者DBのEngineとしては使用しない。
    """
    created_engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        echo=echo,
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    event.listen(
        created_engine,
        "connect",
        _enable_sqlite_foreign_keys,
    )
    return created_engine


def create_session_factory(
    engine: Engine,
) -> sessionmaker[Session]:
    """指定Engineに紐づくSession factoryを生成する。"""
    return sessionmaker(
        bind=engine,
        class_=Session,
        autoflush=False,
        expire_on_commit=False,
    )


engine: Engine = create_sqlite_engine(settings.database_path)
SessionLocal: sessionmaker[Session] = create_session_factory(engine)


@contextmanager
def session_scope(
    session_factory: sessionmaker[Session] = SessionLocal,
) -> Iterator[Session]:
    """Sessionのライフサイクルとトランザクション境界を管理する。

    Repositoryはcommitしない。Phase 2以降のServiceは、この関数または
    同等の明示的なSession管理を使用してトランザクションを確定する。
    """
    session = session_factory()

    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def foreign_keys_enabled(connection: Connection) -> bool:
    """指定ConnectionでSQLite外部キー制約が有効か確認する。"""
    value = connection.exec_driver_sql("PRAGMA foreign_keys").scalar_one()
    return bool(value)
