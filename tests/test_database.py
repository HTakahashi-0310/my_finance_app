"""DB接続基盤のテスト。"""

from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy import Engine, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.database import (
    create_session_factory,
    create_sqlite_engine,
    foreign_keys_enabled,
    session_scope,
)
from app.models import Account, AccountType, Base, Owner


def test_sqlite_foreign_keys_are_enabled(
    engine: Engine,
) -> None:
    """SQLite接続時に外部キー制約が有効になる。"""
    with engine.connect() as test_connection:
        assert foreign_keys_enabled(test_connection) is True


def test_invalid_foreign_key_is_rejected(
    session: Session,
) -> None:
    """存在しないマスタを参照する口座は保存できない。"""
    account = Account(
        name="存在しないマスタを参照する口座",
        account_type_id=999_999,
        owner_id=999_999,
    )
    session.add(account)

    with pytest.raises(IntegrityError):
        session.flush()

    session.rollback()


def test_session_scope_commits_successful_changes(
    tmp_path: Path,
) -> None:
    """session_scopeは正常終了時に変更をcommitする。"""
    database_path = tmp_path / "commit_test.db"
    test_engine = create_sqlite_engine(database_path)
    Base.metadata.create_all(test_engine)
    test_session_factory = create_session_factory(test_engine)

    try:
        with session_scope(test_session_factory) as scoped_session:
            scoped_session.add(
                AccountType(
                    name="コミット確認",
                    display_order=1,
                    is_active=True,
                )
            )

        with test_session_factory() as verification_session:
            stored = verification_session.scalar(
                select(AccountType).where(AccountType.name == "コミット確認")
            )

            assert stored is not None
            assert stored.name == "コミット確認"
    finally:
        Base.metadata.drop_all(test_engine)
        test_engine.dispose()


def test_session_scope_rolls_back_failed_changes(
    tmp_path: Path,
) -> None:
    """session_scopeは例外発生時に変更をrollbackする。"""
    database_path = tmp_path / "rollback_test.db"
    test_engine = create_sqlite_engine(database_path)
    Base.metadata.create_all(test_engine)
    test_session_factory = create_session_factory(test_engine)

    try:
        with pytest.raises(
            RuntimeError,
            match="forced failure",
        ):
            with session_scope(test_session_factory) as scoped_session:
                scoped_session.add(
                    Owner(
                        name="ロールバック対象",
                        display_order=1,
                        is_active=True,
                    )
                )
                scoped_session.flush()
                raise RuntimeError("forced failure")

        with test_session_factory() as verification_session:
            owner_count = verification_session.scalar(select(func.count(Owner.id)))

            assert owner_count == 0
    finally:
        Base.metadata.drop_all(test_engine)
        test_engine.dispose()


def test_create_session_factory_uses_supplied_engine(
    tmp_path: Path,
) -> None:
    """Session factoryが指定された一時DBへ接続する。"""
    database_path = tmp_path / "factory_test.db"
    test_engine = create_sqlite_engine(database_path)
    Base.metadata.create_all(test_engine)
    test_session_factory = create_session_factory(test_engine)

    try:
        with test_session_factory() as test_session:
            bind = test_session.get_bind()

            assert bind is test_engine
            assert foreign_keys_enabled(test_session.connection())
    finally:
        Base.metadata.drop_all(test_engine)
        test_engine.dispose()
