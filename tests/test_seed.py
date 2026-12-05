"""初期seed処理のテスト。"""

from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from app.models import AccountType, Category, Owner
from app.seed import (
    INITIAL_ACCOUNT_TYPES,
    run_seed,
    seed_account_types,
)


def test_seed_account_types_registers_designated_values(
    session: Session,
) -> None:
    """設計書で指定された5種類の口座種が登録される。"""
    result = seed_account_types(session)
    session.flush()

    stored = session.scalars(select(AccountType).order_by(AccountType.display_order)).all()

    assert result.inserted_count == 5
    assert result.updated_count == 0
    assert result.unchanged_count == 0
    assert [item.name for item in stored] == list(INITIAL_ACCOUNT_TYPES)
    assert all(item.is_active for item in stored)
    assert [item.display_order for item in stored] == [1, 2, 3, 4, 5]


def test_seed_registers_only_account_types(
    session: Session,
) -> None:
    """seedは名義やカテゴリの仮データを登録しない。"""
    seed_account_types(session)
    session.flush()

    owner_count = session.scalar(select(func.count(Owner.id)))
    category_count = session.scalar(select(func.count(Category.id)))

    assert owner_count == 0
    assert category_count == 0


def test_seed_account_types_is_idempotent_in_same_session(
    session: Session,
) -> None:
    """同一Sessionで複数回実行しても重複登録されない。"""
    first_result = seed_account_types(session)
    session.flush()

    second_result = seed_account_types(session)
    session.flush()

    stored = session.scalars(select(AccountType)).all()

    assert first_result.inserted_count == 5
    assert first_result.updated_count == 0
    assert first_result.unchanged_count == 0

    assert second_result.inserted_count == 0
    assert second_result.updated_count == 0
    assert second_result.unchanged_count == 5
    assert len(stored) == 5


def test_seed_reactivates_existing_account_type(
    session: Session,
) -> None:
    """同名の無効な口座種は新規追加せず再有効化される。"""
    inactive = AccountType(
        name="銀行口座",
        display_order=999,
        is_active=False,
    )
    session.add(inactive)
    session.flush()

    inactive_id = inactive.id

    result = seed_account_types(session)
    session.flush()

    stored = session.scalars(select(AccountType).order_by(AccountType.display_order)).all()

    assert result.inserted_count == 4
    assert result.updated_count == 1
    assert result.unchanged_count == 0
    assert len(stored) == 5

    bank_account_type = next(item for item in stored if item.name == "銀行口座")

    assert bank_account_type.id == inactive_id
    assert bank_account_type.display_order == 1
    assert bank_account_type.is_active is True


def test_seed_repairs_existing_display_order(
    session: Session,
) -> None:
    """既存口座種の表示順が設計書の初期順序へ修復される。"""
    existing = AccountType(
        name="証券口座",
        display_order=100,
        is_active=True,
    )
    session.add(existing)
    session.flush()

    existing_id = existing.id

    result = seed_account_types(session)
    session.flush()

    refreshed = session.get(
        AccountType,
        existing_id,
    )

    assert refreshed is not None
    assert refreshed.display_order == 2
    assert result.inserted_count == 4
    assert result.updated_count == 1
    assert result.unchanged_count == 0


def test_run_seed_commits_results(
    raw_session_factory: sessionmaker[Session],
) -> None:
    """run_seedは一時DBの独立トランザクションをcommitする。"""
    result = run_seed(raw_session_factory)

    with raw_session_factory() as verification_session:
        stored = verification_session.scalars(
            select(AccountType).order_by(AccountType.display_order)
        ).all()

    assert result.inserted_count == 5
    assert result.updated_count == 0
    assert result.unchanged_count == 0
    assert [item.name for item in stored] == list(INITIAL_ACCOUNT_TYPES)


def test_run_seed_is_idempotent_across_transactions(
    raw_session_factory: sessionmaker[Session],
) -> None:
    """独立トランザクション間で再実行しても重複しない。"""
    first_result = run_seed(raw_session_factory)
    second_result = run_seed(raw_session_factory)

    with raw_session_factory() as verification_session:
        stored = verification_session.scalars(select(AccountType)).all()

    assert first_result.inserted_count == 5
    assert first_result.updated_count == 0
    assert first_result.unchanged_count == 0

    assert second_result.inserted_count == 0
    assert second_result.updated_count == 0
    assert second_result.unchanged_count == 5
    assert len(stored) == 5
