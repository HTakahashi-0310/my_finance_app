"""初期マスタデータの登録処理。"""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy.orm import Session, sessionmaker

from app.database import SessionLocal
from app.models.master import AccountType
from app.repositories.master_repository import AccountTypeRepository

INITIAL_ACCOUNT_TYPES: tuple[str, ...] = (
    "銀行口座",
    "証券口座",
    "現金・財布",
    "クレジットカード",
    "電子マネー",
)


@dataclass(frozen=True, slots=True)
class SeedResult:
    """seed実行結果。"""

    inserted_count: int
    updated_count: int
    unchanged_count: int


def seed_account_types(session: Session) -> SeedResult:
    """設計書で指定された初期口座種を冪等に登録する。

    この関数はflushおよびcommitを行わない。
    呼び出し側がトランザクション境界を管理する。
    """
    repository = AccountTypeRepository(session)

    inserted_count = 0
    updated_count = 0
    unchanged_count = 0

    for display_order, name in enumerate(INITIAL_ACCOUNT_TYPES, start=1):
        existing = repository.get_by_name(name)

        if existing is None:
            repository.add(
                AccountType(
                    name=name,
                    display_order=display_order,
                    is_active=True,
                )
            )
            inserted_count += 1
            continue

        changed = False

        if existing.display_order != display_order:
            existing.display_order = display_order
            changed = True

        if not existing.is_active:
            existing.is_active = True
            changed = True

        if changed:
            updated_count += 1
        else:
            unchanged_count += 1

    return SeedResult(
        inserted_count=inserted_count,
        updated_count=updated_count,
        unchanged_count=unchanged_count,
    )


def run_seed(
    session_factory: sessionmaker[Session] = SessionLocal,
) -> SeedResult:
    """独立したトランザクションでseedを実行する。"""
    session = session_factory()

    try:
        result = seed_account_types(session)
        session.commit()
        return result
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def main() -> None:
    """コマンドラインからseedを実行する。"""
    result = run_seed()
    print(
        "seed completed: "
        f"inserted={result.inserted_count}, "
        f"updated={result.updated_count}, "
        f"unchanged={result.unchanged_count}"
    )


if __name__ == "__main__":
    main()
