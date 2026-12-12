"""振替ペアのrollbackと全区分操作の結合テスト(P4-12)。

実Serviceを一時ファイルのSQLite(外部キー有効)に対して組み合わせる。
モックは強制失敗(TransactionRepository.flush の差し替え)にだけ使う。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session, sessionmaker

from app.exceptions import (
    DuplicateTransactionError,
    TransferConsistencyError,
    ValidationError,
)
from app.models.enums import CategoryType, TransactionType
from app.repositories.transaction_repository import TransactionRepository
from app.schemas.account import AccountBalanceUpdate, AccountCreate
from app.schemas.master import AccountTypeCreate, CategoryCreate, OwnerCreate
from app.schemas.transaction import (
    TransactionCreate,
    TransactionSearchCriteria,
    TransactionUpdate,
    TransferCreate,
    TransferUpdate,
)
from app.services.account_service import AccountService
from app.services.account_type_service import AccountTypeService
from app.services.category_service import CategoryService
from app.services.owner_service import OwnerService
from app.services.transaction_service import TransactionService
from app.services.transfer_service import TransferService

D = date(2026, 4, 1)


class ForcedFailure(Exception):
    """強制失敗用の例外。"""


@dataclass
class Env:
    engine: Engine
    accounts: AccountService
    categories: CategoryService
    transactions: TransactionService
    transfers: TransferService
    a: int
    b: int
    c: int
    income_cat: int
    expense_cat: int


@pytest.fixture
def env(engine: Engine, raw_session_factory: sessionmaker[Session]) -> Env:
    factory = raw_session_factory
    account_type = AccountTypeService(factory).create_account_type(AccountTypeCreate("普通預金", 1))
    owner = OwnerService(factory).create_owner(OwnerCreate("本人", 1))
    accounts = AccountService(factory)
    ids = [
        accounts.create_account(
            AccountCreate(
                name=name,
                account_type_id=account_type.id,
                owner_id=owner.id,
                initial_balance=Decimal("10000"),
                display_order=i,
            )
        ).id
        for i, name in enumerate(["口座A", "口座B", "口座C"], start=1)
    ]
    categories = CategoryService(factory)
    income_cat = categories.create_category(CategoryCreate("給与", CategoryType.INCOME)).id
    expense_cat = categories.create_category(CategoryCreate("食費", CategoryType.EXPENSE)).id
    return Env(
        engine=engine,
        accounts=accounts,
        categories=categories,
        transactions=TransactionService(factory),
        transfers=TransferService(factory),
        a=ids[0],
        b=ids[1],
        c=ids[2],
        income_cat=income_cat,
        expense_cat=expense_cat,
    )


def _rows(env: Env) -> list[tuple[int, int, str, str, int | None]]:
    with env.engine.connect() as conn:
        result = conn.execute(
            text(
                "SELECT id, account_id, type, CAST(amount AS TEXT), linked_transaction_id "
                "FROM transactions ORDER BY id"
            )
        )
        return [(r[0], r[1], r[2], r[3], r[4]) for r in result]


def _count(env: Env) -> int:
    with env.engine.connect() as conn:
        return int(conn.execute(text("SELECT COUNT(*) FROM transactions")).scalar_one())


def _orphan_links(env: Env) -> list[int]:
    """リンク先が存在しない、または相互リンクになっていない明細IDを返す。"""
    with env.engine.connect() as conn:
        result = conn.execute(
            text(
                "SELECT t.id FROM transactions t "
                "LEFT JOIN transactions p ON p.id = t.linked_transaction_id "
                "WHERE t.linked_transaction_id IS NOT NULL "
                "AND (p.id IS NULL OR p.linked_transaction_id != t.id)"
            )
        )
        return [r[0] for r in result]


def _balances(env: Env) -> dict[int, Decimal]:
    return {a.id: a.current_balance for a in env.accounts.list_accounts(include_inactive=True)}


def _income(env: Env, **kw: object) -> TransactionCreate:
    values: dict[str, object] = {
        "account_id": env.a,
        "transaction_date": D,
        "type": TransactionType.INCOME,
        "amount": Decimal("3000"),
        "category_id": env.income_cat,
        "memo": "給与",
    }
    values.update(kw)
    return TransactionCreate(**values)  # type: ignore[arg-type]


def _expense(env: Env, **kw: object) -> TransactionCreate:
    values: dict[str, object] = {
        "account_id": env.a,
        "transaction_date": D,
        "type": TransactionType.EXPENSE,
        "amount": Decimal("-500"),
        "category_id": env.expense_cat,
        "memo": "昼食",
    }
    values.update(kw)
    return TransactionCreate(**values)  # type: ignore[arg-type]


def _transfer(env: Env, **kw: object) -> TransferCreate:
    values: dict[str, object] = {
        "amount": Decimal("1000"),
        "from_account_id": env.a,
        "to_account_id": env.b,
        "transaction_date": D,
        "memo": "移動",
    }
    values.update(kw)
    return TransferCreate(**values)  # type: ignore[arg-type]


def _fail_on_flush(monkeypatch: pytest.MonkeyPatch, nth: int) -> None:
    """TransactionRepository.flush の nth 回目(1始まり)で例外を出す。"""
    original = TransactionRepository.flush
    calls = {"n": 0}

    def flaky(self: TransactionRepository) -> None:
        calls["n"] += 1
        if calls["n"] == nth:
            raise ForcedFailure
        original(self)

    monkeypatch.setattr(TransactionRepository, "flush", flaky)


# --- a. 一通りの操作 ---------------------------------------------------------


def test_full_crud_flow(env: Env) -> None:
    inc = env.transactions.create(_income(env))
    exp = env.transactions.create(_expense(env))
    pair = env.transfers.create(_transfer(env))
    assert pair.outgoing.amount == Decimal("-1000")
    assert pair.incoming.amount == Decimal("1000")
    assert pair.outgoing.linked_account_name == "口座B"
    assert pair.incoming.linked_account_name == "口座A"

    page = env.transactions.search(TransactionSearchCriteria())
    assert page.total_count == 4
    by_id = {t.id: t for t in page.items}
    assert by_id[inc.id].category_name == "給与"
    assert by_id[exp.id].linked_account_name is None
    assert by_id[pair.outgoing.id].linked_transaction_id == pair.incoming.id
    assert (
        env.transactions.search(
            TransactionSearchCriteria(type=TransactionType.TRANSFER)
        ).total_count
        == 2
    )
    assert env.transactions.search(TransactionSearchCriteria(account_id=env.b)).total_count == 1

    updated = env.transactions.update(
        exp.id,
        TransactionUpdate(
            account_id=env.a,
            transaction_date=D,
            type=TransactionType.EXPENSE,
            amount=Decimal("-800"),
            category_id=env.expense_cat,
            memo="夕食",
        ),
    )
    assert updated.amount == Decimal("-800")
    moved = env.transfers.update(
        pair.incoming.id,
        TransferUpdate(
            amount=Decimal("2000"),
            from_account_id=env.a,
            to_account_id=env.c,
            transaction_date=D,
            memo="移動2",
        ),
    )
    assert moved.outgoing.amount == Decimal("-2000")
    assert moved.incoming.account_id == env.c
    assert moved.incoming.linked_account_name == "口座A"

    env.transactions.delete(inc.id)
    env.transfers.delete(pair.outgoing.id)
    env.transactions.delete(exp.id)
    assert _count(env) == 0
    assert env.transactions.search(TransactionSearchCriteria()).total_count == 0


def test_single_side_operations_are_rejected(env: Env) -> None:
    pair = env.transfers.create(_transfer(env))
    with pytest.raises(TransferConsistencyError):
        env.transactions.delete(pair.outgoing.id)
    with pytest.raises(TransferConsistencyError):
        env.transactions.update(
            pair.incoming.id,
            TransactionUpdate(
                account_id=env.b,
                transaction_date=D,
                type=TransactionType.INCOME,
                amount=Decimal("5"),
                category_id=None,
            ),
        )
    with pytest.raises(TransferConsistencyError):
        env.transfers.delete(env.transactions.create(_income(env)).id)
    assert _count(env) == 3


# --- b. 作成途中の失敗 --------------------------------------------------------


@pytest.mark.parametrize("nth", [1, 2])
def test_transfer_create_failure_leaves_no_pair(
    env: Env, monkeypatch: pytest.MonkeyPatch, nth: int
) -> None:
    _fail_on_flush(monkeypatch, nth)
    with pytest.raises(ForcedFailure):
        env.transfers.create(_transfer(env))
    monkeypatch.undo()
    assert _count(env) == 0
    # 失敗後も同じ内容で登録できる(重複として残っていない)。
    env.transfers.create(_transfer(env))
    assert _count(env) == 2


# --- c. 更新・削除途中の失敗 --------------------------------------------------


def test_transfer_update_failure_keeps_original(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    pair = env.transfers.create(_transfer(env))
    before = _rows(env)
    _fail_on_flush(monkeypatch, 1)
    with pytest.raises(ForcedFailure):
        env.transfers.update(
            pair.outgoing.id,
            TransferUpdate(
                amount=Decimal("9999"),
                from_account_id=env.b,
                to_account_id=env.c,
                transaction_date=date(2026, 5, 1),
                memo="変更",
            ),
        )
    monkeypatch.undo()
    assert _rows(env) == before
    assert _orphan_links(env) == []


@pytest.mark.parametrize("nth", [1, 2])
def test_transfer_delete_failure_keeps_pair(
    env: Env, monkeypatch: pytest.MonkeyPatch, nth: int
) -> None:
    pair = env.transfers.create(_transfer(env))
    before = _rows(env)
    _fail_on_flush(monkeypatch, nth)
    with pytest.raises(ForcedFailure):
        env.transfers.delete(pair.incoming.id)
    monkeypatch.undo()
    assert _rows(env) == before
    assert _orphan_links(env) == []
    # ペアとして正常に扱える。
    env.transfers.delete(pair.incoming.id)
    assert _count(env) == 0


@pytest.mark.parametrize("nth", [1, 2, 3])
def test_convert_to_transfer_failure_keeps_original(
    env: Env, monkeypatch: pytest.MonkeyPatch, nth: int
) -> None:
    original = env.transactions.create(_expense(env, memo="元"))
    before = _rows(env)
    _fail_on_flush(monkeypatch, nth)
    with pytest.raises(ForcedFailure):
        env.transfers.convert_to_transfer(original.id, _transfer(env, memo="元"))
    monkeypatch.undo()
    assert _rows(env) == before


@pytest.mark.parametrize("nth", [1, 2, 3])
def test_convert_to_normal_failure_keeps_pair(
    env: Env, monkeypatch: pytest.MonkeyPatch, nth: int
) -> None:
    pair = env.transfers.create(_transfer(env))
    before = _rows(env)
    _fail_on_flush(monkeypatch, nth)
    with pytest.raises(ForcedFailure):
        env.transfers.convert_to_normal(pair.outgoing.id, _expense(env, amount=Decimal("-1000")))
    monkeypatch.undo()
    assert _rows(env) == before
    assert _orphan_links(env) == []


# --- d. 孤立リンク -----------------------------------------------------------


def test_no_orphan_links_after_operations(env: Env) -> None:
    pairs = [
        env.transfers.create(_transfer(env, memo=f"m{i}", amount=Decimal(100 * (i + 1))))
        for i in range(3)
    ]
    assert _orphan_links(env) == []
    env.transfers.delete(pairs[0].outgoing.id)
    env.transfers.delete(pairs[1].incoming.id)
    assert _orphan_links(env) == []
    env.transfers.convert_to_normal(pairs[2].outgoing.id, _expense(env, memo="戻し"))
    assert _orphan_links(env) == []
    assert all(row[4] is None for row in _rows(env))
    assert _count(env) == 1


# --- e. 重複制約が全経路で効く -------------------------------------------------


def test_duplicate_on_normal_create_and_update(env: Env) -> None:
    env.transactions.create(_expense(env, memo="昼食"))
    # 空白の違いは正規化で同じになる。
    with pytest.raises(DuplicateTransactionError):
        env.transactions.create(_expense(env, memo="  昼食  "))
    other = env.transactions.create(_expense(env, memo="夕  食"))
    with pytest.raises(DuplicateTransactionError):
        env.transactions.update(
            other.id,
            TransactionUpdate(
                account_id=env.a,
                transaction_date=D,
                type=TransactionType.EXPENSE,
                amount=Decimal("-500"),
                category_id=env.expense_cat,
                memo=" 昼食",
            ),
        )
    # 自分自身との重複は除外される(memoの空白だけ変更)。
    env.transactions.update(
        other.id,
        TransactionUpdate(
            account_id=env.a,
            transaction_date=D,
            type=TransactionType.EXPENSE,
            amount=Decimal("-500"),
            category_id=env.expense_cat,
            memo="夕 食",
        ),
    )
    assert _count(env) == 2


def test_duplicate_on_transfer_create_and_update(env: Env) -> None:
    env.transactions.create(_expense(env, amount=Decimal("-1000"), memo="移動"))
    # 出金側が既存の通常明細と衝突する。
    with pytest.raises(DuplicateTransactionError):
        env.transfers.create(_transfer(env, memo=" 移動 "))
    assert _count(env) == 1
    # 入金側の衝突。
    env.transactions.create(
        _income(env, account_id=env.b, amount=Decimal("1000"), memo="入 金", category_id=None)
    )
    with pytest.raises(DuplicateTransactionError):
        env.transfers.create(_transfer(env, memo="入  金"))
    assert _count(env) == 2

    pair = env.transfers.create(_transfer(env, memo="別"))
    with pytest.raises(DuplicateTransactionError):
        env.transfers.update(
            pair.outgoing.id,
            TransferUpdate(
                amount=Decimal("1000"),
                from_account_id=env.a,
                to_account_id=env.b,
                transaction_date=D,
                memo="移動",
            ),
        )
    # 自分のペアとの重複は除外される。
    env.transfers.update(
        pair.outgoing.id,
        TransferUpdate(
            amount=Decimal("1000"),
            from_account_id=env.a,
            to_account_id=env.b,
            transaction_date=D,
            memo="別",
            status=pair.outgoing.status,
        ),
    )
    assert _count(env) == 4


def test_duplicate_on_conversions(env: Env) -> None:
    env.transactions.create(_expense(env, amount=Decimal("-1000"), memo="移動"))
    src = env.transactions.create(_expense(env, amount=Decimal("-700"), memo="変換元"))
    before = _rows(env)
    with pytest.raises(DuplicateTransactionError):
        env.transfers.convert_to_transfer(src.id, _transfer(env, memo="移動"))
    assert _rows(env) == before

    # 変換元自身と同じキーなら除外されて成功する。
    result = env.transfers.convert_to_transfer(
        src.id, _transfer(env, amount=Decimal("700"), memo="変換元")
    )
    assert result.outgoing.amount == Decimal("-700")

    # 振替 -> 通常: 既存明細と衝突する場合は拒否され、ペアは残る。
    env.transactions.create(_expense(env, amount=Decimal("-700"), memo="衝突"))
    before = _rows(env)
    with pytest.raises(DuplicateTransactionError):
        env.transfers.convert_to_normal(
            result.outgoing.id, _expense(env, amount=Decimal("-700"), memo=" 衝突 ")
        )
    assert _rows(env) == before
    # 削除するペア自身との同一キーは除外される。
    normal = env.transfers.convert_to_normal(
        result.outgoing.id, _expense(env, amount=Decimal("-700"), memo="変換元")
    )
    assert normal.linked_transaction_id is None


# --- f. 区分変換の往復 -------------------------------------------------------


def test_conversion_round_trip(env: Env) -> None:
    original = env.transactions.create(_expense(env, amount=Decimal("-1500"), memo="往復"))
    pair = env.transfers.convert_to_transfer(
        original.id, _transfer(env, amount=Decimal("1500"), memo="往復")
    )
    assert _count(env) == 2
    assert {r[2] for r in _rows(env)} == {"TRANSFER"}
    assert pair.outgoing.category_id is None
    assert pair.incoming.linked_transaction_id == pair.outgoing.id

    back = env.transfers.convert_to_normal(
        pair.incoming.id, _expense(env, amount=Decimal("-1500"), memo="往復")
    )
    assert back.type == TransactionType.EXPENSE
    assert back.category_name == "食費"
    assert _count(env) == 1
    assert _orphan_links(env) == []

    # もう一度振替化でき、通常明細としての削除は不可になる。
    again = env.transfers.convert_to_transfer(
        back.id, _transfer(env, amount=Decimal("1500"), memo="往復")
    )
    with pytest.raises(TransferConsistencyError):
        env.transactions.delete(again.outgoing.id)
    # 振替でない明細の convert_to_normal は不可。
    plain = env.transactions.create(_income(env))
    with pytest.raises(TransferConsistencyError):
        env.transfers.convert_to_normal(plain.id, _income(env, memo="x"))
    # 通常明細でないものの convert_to_transfer も不可。
    with pytest.raises(TransferConsistencyError):
        env.transfers.convert_to_transfer(again.outgoing.id, _transfer(env, memo="y"))


# --- g. 残高は自動で変わらない ----------------------------------------------------


def test_balances_never_change_automatically(env: Env) -> None:
    initial = _balances(env)
    assert set(initial.values()) == {Decimal("10000.00")}
    inc = env.transactions.create(_income(env))
    exp = env.transactions.create(_expense(env))
    pair = env.transfers.create(_transfer(env, memo="残高"))
    env.transfers.update(
        pair.outgoing.id,
        TransferUpdate(
            amount=Decimal("300"),
            from_account_id=env.b,
            to_account_id=env.c,
            transaction_date=D,
            memo="残高",
        ),
    )
    converted = env.transfers.convert_to_normal(
        pair.outgoing.id, _income(env, memo="戻し", category_id=env.income_cat)
    )
    env.transactions.delete(converted.id)
    env.transactions.delete(inc.id)
    env.transactions.delete(exp.id)
    assert _balances(env) == initial

    # 手動更新だけが残高を変える。
    env.accounts.update_balance(AccountBalanceUpdate(env.a, Decimal("1234")))
    after = _balances(env)
    assert after[env.a] == Decimal("1234.00")
    assert after[env.b] == initial[env.b]
    assert after[env.c] == initial[env.c]


# --- h. 無効な口座・カテゴリ(Q4) ---------------------------------------------------


def test_inactive_account_and_category(env: Env) -> None:
    exp = env.transactions.create(_expense(env))
    pair = env.transfers.create(_transfer(env))
    env.accounts.deactivate_account(env.a)
    env.categories.deactivate_category(env.expense_cat)

    with pytest.raises(ValidationError):
        env.transactions.create(_expense(env, memo="新規"))
    with pytest.raises(ValidationError):
        env.transactions.create(_expense(env, account_id=env.b, memo="新規"))
    with pytest.raises(ValidationError):
        env.transfers.create(_transfer(env, memo="新規"))
    with pytest.raises(ValidationError):
        env.transfers.create(_transfer(env, from_account_id=env.b, to_account_id=env.a, memo="n"))
    assert _count(env) == 3

    # 既存明細は検索でき、名称も表示される。
    page = env.transactions.search(TransactionSearchCriteria(account_id=env.a))
    assert page.total_count == 2
    by_id = {t.id: t for t in page.items}
    assert by_id[exp.id].account_name == "口座A"
    assert by_id[exp.id].category_name == "食費"
    assert by_id[pair.outgoing.id].linked_account_name == "口座B"
    assert (
        env.transactions.search(TransactionSearchCriteria(category_id=env.expense_cat)).total_count
        == 1
    )
