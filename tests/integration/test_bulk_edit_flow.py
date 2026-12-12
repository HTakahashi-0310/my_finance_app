"""一括編集の全件rollbackを、ファイルDB(一時DB)で確認する結合テスト。"""

from __future__ import annotations

from collections.abc import Callable
from datetime import date
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from app.exceptions import ApplicationError
from app.models.account import Account
from app.models.enums import TransactionType
from app.models.master import AccountType, Category, Owner
from app.models.transaction import Transaction
from app.schemas.bulk_edit import BulkRowDraft, BulkRowState
from app.schemas.transaction import TransactionCreate, TransferCreate
from app.services.bulk_edit_service import BulkEditService
from app.services.transaction_service import TransactionService
from app.services.transfer_service import TransferService
from tests.services._bulk_helpers import original_of

D = date(2026, 4, 1)
D2 = date(2026, 4, 2)
NEW = BulkRowState.NEW
CHANGED = BulkRowState.CHANGED
DELETED = BulkRowState.DELETED

Snapshot = list[tuple[object, ...]]


@pytest.fixture
def factory(raw_session_factory: sessionmaker[Session]) -> sessionmaker[Session]:
    return raw_session_factory


@pytest.fixture
def ids(factory: sessionmaker[Session]) -> dict[str, int]:
    with factory() as session:
        account_type = AccountType(name="普通預金", display_order=1)
        owner = Owner(name="本人", display_order=1)
        session.add_all([account_type, owner])
        session.flush()
        result: dict[str, int] = {}
        for key, name, balance in [("a", "A", "5000"), ("b", "B", "7000"), ("c", "C", "9000")]:
            account = Account(
                name=name,
                account_type_id=account_type.id,
                owner_id=owner.id,
                current_balance=Decimal(balance),
                display_order=1,
            )
            session.add(account)
            session.flush()
            result[key] = account.id
        category = Category(name="食費", type="EXPENSE", display_order=1)
        session.add(category)
        session.flush()
        result["food"] = category.id
        session.commit()
    return result


def _new(row_no: int, **overrides: Any) -> BulkRowDraft:
    values: dict[str, Any] = {
        "row_no": row_no,
        "state": NEW,
        "transaction_date": D,
        "type": TransactionType.EXPENSE,
        "amount": Decimal("-100"),
        "memo": f"new{row_no}",
    }
    values.update(overrides)
    return BulkRowDraft(**values)


def _expense(factory: sessionmaker[Session], ids: dict[str, int], memo: str) -> int:
    return (
        TransactionService(factory)
        .create(
            TransactionCreate(ids["a"], D, TransactionType.EXPENSE, Decimal("-100"), None, memo)
        )
        .id
    )


def _transfer(factory: sessionmaker[Session], src: int, dst: int, memo: str) -> int:
    """振替ペアを作り、振替元(出金側)の明細IDを返す。"""
    result = TransferService(factory).create(TransferCreate(Decimal("300"), src, dst, D, memo))
    return result.outgoing.id


def _snapshot(factory: sessionmaker[Session]) -> Snapshot:
    with factory() as session:
        rows = session.scalars(select(Transaction).order_by(Transaction.id)).all()
        return [
            (
                t.id,
                t.account_id,
                t.transaction_date,
                t.type,
                t.amount,
                t.category_id,
                t.memo,
                t.status,
                t.linked_transaction_id,
            )
            for t in rows
        ]


def _count(factory: sessionmaker[Session]) -> int:
    with factory() as session:
        return session.scalar(select(func.count()).select_from(Transaction)) or 0


def _balances(factory: sessionmaker[Session]) -> list[Decimal]:
    with factory() as session:
        return [a.current_balance for a in session.scalars(select(Account).order_by(Account.id))]


def _assert_pairs_consistent(factory: sessionmaker[Session]) -> None:
    with factory() as session:
        rows = {t.id: t for t in session.scalars(select(Transaction))}
    for t in rows.values():
        if t.type == "TRANSFER":
            assert t.linked_transaction_id in rows
            partner = rows[t.linked_transaction_id]
            assert partner.type == "TRANSFER"
            assert partner.linked_transaction_id == t.id
            assert partner.amount == -t.amount
            assert partner.account_id != t.account_id
            assert partner.transaction_date == t.transaction_date
            assert partner.status == t.status
        else:
            assert t.linked_transaction_id is None


class _Injector:
    """n 回目の呼出しで例外を送出する差し替え関数(それ以前は本来の処理を実行する)。"""

    def __init__(self, original: Callable[..., Any], fail_at: int, error: Exception) -> None:
        self.original = original
        self.fail_at = fail_at
        self.error = error
        self.calls = 0

    def __call__(self, *args: Any, **kwargs: Any) -> Any:
        self.calls += 1
        if self.calls == self.fail_at:
            raise self.error
        return self.original(*args, **kwargs)


def _inject(
    monkeypatch: pytest.MonkeyPatch, target: type, fail_at: int, error: Exception
) -> _Injector:
    injector = _Injector(target._create_in_session, fail_at, error)  # type: ignore[attr-defined]
    monkeypatch.setattr(target, "_create_in_session", injector)
    return injector


def _integrity_error() -> IntegrityError:
    return IntegrityError("INSERT", {}, Exception("injected"))


# ---- シナリオ1: 検証エラー ----


@pytest.mark.parametrize("kind", ["zero_amount", "duplicate"])
def test_one_invalid_row_of_100_registers_nothing(
    factory: sessionmaker[Session], ids: dict[str, int], kind: str
) -> None:
    _expense(factory, ids, "new57")  # 57行目と同じキーの既存明細
    rows = [_new(i) for i in range(1, 101)]
    if kind == "zero_amount":
        rows[56] = _new(57, amount=Decimal("0"))
    before = _snapshot(factory)
    balances = _balances(factory)

    result = BulkEditService(factory).save(ids["a"], rows)

    assert not result.saved
    assert [e.row_no for e in result.errors] == [57]
    assert _snapshot(factory) == before
    assert _count(factory) == 1
    assert _balances(factory) == balances

    # 不正行を直せば100件すべて登録される(rollbackの副作用が残っていない)。
    fixed = [_new(i, memo=f"fixed{i}") for i in range(1, 101)]
    saved = BulkEditService(factory).save(ids["a"], fixed)
    assert saved.saved and saved.new_count == 100
    assert _count(factory) == 101
    assert _balances(factory) == balances


# ---- シナリオ2: 適用途中の失敗(通常明細) ----


@pytest.mark.parametrize("error_kind", ["integrity", "application"])
def test_failure_midway_rolls_back_creates_updates_and_deletes(
    factory: sessionmaker[Session],
    ids: dict[str, int],
    monkeypatch: pytest.MonkeyPatch,
    error_kind: str,
) -> None:
    changed_id = _expense(factory, ids, "to_change")
    deleted_id = _expense(factory, ids, "to_delete")
    pair_id = _transfer(factory, ids["a"], ids["b"], "pair_upd")
    pair_del_id = _transfer(factory, ids["a"], ids["c"], "pair_del")
    rows = [
        BulkRowDraft(
            1,
            CHANGED,
            changed_id,
            D2,
            TransactionType.EXPENSE,
            Decimal("-999"),
            ids["food"],
            "changed",
            original=original_of(factory, changed_id),
        ),
        BulkRowDraft(2, DELETED, deleted_id, original=original_of(factory, deleted_id)),
        BulkRowDraft(
            3,
            CHANGED,
            pair_id,
            D2,
            TransactionType.TRANSFER,
            Decimal("-777"),
            None,
            "pair_changed",
            transfer_account_id=ids["b"],
            original=original_of(factory, pair_id),
        ),
        BulkRowDraft(4, DELETED, pair_del_id, original=original_of(factory, pair_del_id)),
    ]
    rows += [_new(i) for i in range(5, 105)]  # 新規100件
    before = _snapshot(factory)
    balances = _balances(factory)

    error: Exception = _integrity_error() if error_kind == "integrity" else ApplicationError("x")
    injector = _inject(monkeypatch, TransactionService, 50, error)

    with pytest.raises(ApplicationError):
        BulkEditService(factory).save(ids["a"], rows)

    assert injector.calls == 50  # 49件作成後に失敗したことの確認
    assert _snapshot(factory) == before
    assert _balances(factory) == balances
    _assert_pairs_consistent(factory)


# ---- シナリオ3・4: 振替を含む混在保存 ----


def _mixed_setup(factory: sessionmaker[Session], ids: dict[str, int]) -> list[BulkRowDraft]:
    """振替の更新・方向変更・削除、通常<->振替の変換、新規振替を含む保存内容を作る。"""
    a, b, c = ids["a"], ids["b"], ids["c"]
    upd = _transfer(factory, a, b, "t_update")
    flip = _transfer(factory, a, b, "t_flip")  # 出金 -> 入金へ方向変更
    dele = _transfer(factory, a, c, "t_delete")
    to_normal = _transfer(factory, a, b, "t_to_normal")
    normal = _expense(factory, ids, "n_to_transfer")
    normal_del = _expense(factory, ids, "n_delete")

    def orig(tid: int) -> Any:
        return original_of(factory, tid)

    rows = [
        BulkRowDraft(
            1,
            CHANGED,
            upd,
            D2,
            TransactionType.TRANSFER,
            Decimal("-450"),
            None,
            "t_update2",
            transfer_account_id=b,
            original=orig(upd),
        ),
        BulkRowDraft(
            2,
            CHANGED,
            flip,
            D,
            TransactionType.TRANSFER,
            Decimal("300"),
            None,
            "t_flip",
            transfer_account_id=b,
            original=orig(flip),
        ),
        BulkRowDraft(3, DELETED, dele, original=orig(dele)),
        BulkRowDraft(
            4,
            CHANGED,
            to_normal,
            D,
            TransactionType.EXPENSE,
            Decimal("-300"),
            ids["food"],
            "t_to_normal",
            original=orig(to_normal),
        ),
        BulkRowDraft(
            5,
            CHANGED,
            normal,
            D,
            TransactionType.TRANSFER,
            Decimal("-120"),
            None,
            "n_to_transfer",
            transfer_account_id=c,
            original=orig(normal),
        ),
        BulkRowDraft(6, DELETED, normal_del, original=orig(normal_del)),
        _new(7, type=TransactionType.TRANSFER, amount=Decimal("-50"), transfer_account_id=c),
        _new(8, type=TransactionType.TRANSFER, amount=Decimal("60"), transfer_account_id=b),
        _new(9),
        _new(10, type=TransactionType.TRANSFER, amount=Decimal("-70"), transfer_account_id=b),
    ]
    return rows


@pytest.mark.parametrize(
    ("target", "fail_at"),
    [
        (TransferService, 1),  # 最初の振替作成で失敗
        (TransferService, 4),  # 振替作成の途中(変換2件+新規の途中)で失敗
        (TransactionService, 2),  # 通常明細作成の途中で失敗
    ],
)
def test_mixed_transfer_save_failure_keeps_pairs_intact(
    factory: sessionmaker[Session],
    ids: dict[str, int],
    monkeypatch: pytest.MonkeyPatch,
    target: type,
    fail_at: int,
) -> None:
    rows = _mixed_setup(factory, ids)
    before = _snapshot(factory)
    balances = _balances(factory)
    _assert_pairs_consistent(factory)

    injector = _inject(monkeypatch, target, fail_at, _integrity_error())
    with pytest.raises(ApplicationError):
        BulkEditService(factory).save(ids["a"], rows)

    assert injector.calls == fail_at
    after = _snapshot(factory)
    assert after == before  # 孤立明細・片側だけのリンクが残らず、ID・値も保存前と同一
    _assert_pairs_consistent(factory)
    assert _balances(factory) == balances


def test_mixed_transfer_save_succeeds_without_injection(
    factory: sessionmaker[Session], ids: dict[str, int]
) -> None:
    rows = _mixed_setup(factory, ids)
    balances = _balances(factory)
    before_count = _count(factory)

    result = BulkEditService(factory).save(ids["a"], rows)

    assert result.saved
    assert (result.new_count, result.changed_count, result.deleted_count) == (4, 4, 2)
    assert before_count == 10
    assert _count(factory) == 14
    _assert_pairs_consistent(factory)
    assert _balances(factory) == balances

    with factory() as session:
        by_memo: dict[str, list[Transaction]] = {}
        for t in session.scalars(select(Transaction)):
            by_memo.setdefault(t.memo, []).append(t)
    assert "t_delete" not in by_memo
    assert "n_delete" not in by_memo
    assert len(by_memo["t_update2"]) == 2
    assert {t.amount for t in by_memo["t_update2"]} == {Decimal("450"), Decimal("-450")}
    assert {t.account_id for t in by_memo["t_flip"]} == {ids["a"], ids["b"]}
    flip_in_a = next(t for t in by_memo["t_flip"] if t.account_id == ids["a"])
    assert flip_in_a.amount == Decimal("300")  # 方向変更後は対象口座が入金側
    assert [(t.type, t.linked_transaction_id) for t in by_memo["t_to_normal"]] == [
        ("EXPENSE", None)
    ]
    assert {t.type for t in by_memo["n_to_transfer"]} == {"TRANSFER"}
    assert len(by_memo["n_to_transfer"]) == 2
    for memo in ("new7", "new8", "new10"):
        assert len(by_memo[memo]) == 2
    assert len(by_memo["new9"]) == 1
