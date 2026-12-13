"""pytest共通fixture。"""

from __future__ import annotations

import atexit
import os
import shutil
import tempfile
from collections.abc import Iterator
from pathlib import Path

# app.config は import 時に settings を確定し、app.database は import 時に engine を作る。
# 利用者の data/finance.db・data/backups・logs/app.log に触れないよう、
# app モジュールを import する前に、環境変数をセッション専用の一時ディレクトリへ向ける。
_SESSION_DIR = Path(tempfile.mkdtemp(prefix="finance_pytest_"))
os.environ["FINANCE_DB_PATH"] = str(_SESSION_DIR / "session_finance.db")
os.environ["FINANCE_LOG_PATH"] = str(_SESSION_DIR / "logs" / "app.log")
os.environ["FINANCE_BACKUP_DIR"] = str(_SESSION_DIR / "backups")
atexit.register(shutil.rmtree, _SESSION_DIR, ignore_errors=True)

import pytest  # noqa: E402
from sqlalchemy import Connection, Engine  # noqa: E402
from sqlalchemy.orm import Session, sessionmaker  # noqa: E402

from app.database import create_session_factory, create_sqlite_engine  # noqa: E402
from app.models import Base  # noqa: E402


@pytest.fixture
def database_path(tmp_path: Path) -> Path:
    """テスト専用の一時SQLite DBパスを返す。"""
    return tmp_path / "test_finance.db"


@pytest.fixture(autouse=True)
def set_test_database_environment(
    monkeypatch: pytest.MonkeyPatch,
    database_path: Path,
) -> None:
    """環境変数のDBパスをテスト専用ファイルへ固定する。"""
    monkeypatch.setenv("FINANCE_DB_PATH", str(database_path))


@pytest.fixture
def engine(database_path: Path) -> Iterator[Engine]:
    """テスト専用SQLite Engineを作成する。"""
    test_engine = create_sqlite_engine(database_path)
    Base.metadata.create_all(test_engine)
    try:
        yield test_engine
    finally:
        with test_engine.connect() as cleanup_connection:
            cleanup_connection.exec_driver_sql("PRAGMA foreign_keys=OFF")
            Base.metadata.drop_all(cleanup_connection)
            cleanup_connection.commit()
        test_engine.dispose()


@pytest.fixture
def connection(engine: Engine) -> Iterator[Connection]:
    """テスト単位の外側トランザクションを保持する。"""
    test_connection = engine.connect()
    outer_transaction = test_connection.begin()
    try:
        yield test_connection
    finally:
        if outer_transaction.is_active:
            outer_transaction.rollback()
        test_connection.close()


@pytest.fixture
def session(connection: Connection) -> Iterator[Session]:
    """テストごとに分離されたSessionを返す。"""
    test_session = Session(
        bind=connection,
        autoflush=False,
        expire_on_commit=False,
        join_transaction_mode="create_savepoint",
    )
    try:
        yield test_session
    finally:
        test_session.close()


@pytest.fixture
def session_factory(connection: Connection) -> sessionmaker[Session]:
    """同じテストConnectionに紐づくSession factoryを返す。"""
    return sessionmaker(
        bind=connection,
        class_=Session,
        autoflush=False,
        expire_on_commit=False,
        join_transaction_mode="create_savepoint",
    )


@pytest.fixture
def raw_session_factory(engine: Engine) -> sessionmaker[Session]:
    """一時DBのEngineへ直接紐づくSession factoryを返す。"""
    return create_session_factory(engine)
