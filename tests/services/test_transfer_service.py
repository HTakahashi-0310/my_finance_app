"""TransferService(P4-05 / P4-06)のテスト。"""

from __future__ import annotations

import logging
from collections.abc import Iterator
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy.orm import Session, sessionmaker

from app.exceptions import (
    DuplicateTransactionError,
    EntityNotFoundError,
    TransferConsistencyError,
    ValidationError,
)
from app.logger import ROOT_LOGGER_NAME
from app.models.account import Account
from app.models.enums import TransactionStatus, TransactionType
from app.models.master import AccountType, Owner
from app.models.transaction import Transaction
from app.repositories.transaction_repository import TransactionRepository
from app.schemas.transaction import (
    TransactionCreate,
    TransferCreate,
    TransferRead,
    TransferUpdate,
)
from app.services.transaction_service import TransactionService
from app.services.transfer_service import TransferService

D = date(2026, 4, 1)


@pytest.fixture
def ids(session_factory: sessionmaker[Session]) -> dict[str, int]:
    with session_factory() as session:
        account_type = AccountType(name="普通預金", display_order=1)
        owner = Owner(name="本人", display_order=1)
        session.add_all([account_type, owner])
        session.flush()
        result: dict[str, int] = {}
        for key, name, active in [
            ("a", "口座A", True),
            ("b", "口座B", True),
            ("c", "口座C", True),
            ("dead", "廃止口座", False),
        ]:
            account = Account(
                name=name,
                account_type_id=account_type.id,
                owner_id=owner.id,
                current_balance=Decimal("5000"),
                display_order=1,
                is_active=active,
            )
            session.add(account)
            session.flush()
            result[key] = account.id
        session.commit()
        return result


@pytest.fixture
def app_log(caplog: pytest.LogCaptureFixture) -> Iterator[pytest.LogCaptureFixture]:
    root = logging.getLogger(ROOT_LOGGER_NAME)
    root.addHandler(caplog.handler)
    caplog.set_level(logging.INFO, logger=ROOT_LOGGER_NAME)
    yield caplog
    root.removeHandler(caplog.handler)


def _create(ids: dict[str, int], **overrides: object) -> TransferCreate:
    values: dict[str, object] = {
        "amount": Decimal("1000"),
        "from_account_id": ids["a"],
        "to_account_id": ids["b"],
        "transaction_date": D,
        "memo": "",
    }
    values.update(overrides)
    return TransferCreate(**values)  # type: ignore[arg-type]


def _update(ids: dict[str, int], **overrides: object) -> TransferUpdate:
    values: dict[str, object] = {
        "amount": Decimal("1000"),
        "from_account_id": ids["a"],
        "to_account_id": ids["b"],
        "transaction_date": D,
        "memo": "",
    }
    values.update(overrides)
    return TransferUpdate(**values)  # type: ignore[arg-type]


def _count(session_factory: sessionmaker[Session]) -> int:
    with session_factory() as session:
        return session.query(Transaction).count()


def _assert_pair(result: TransferRead) -> None:
    out, inc = result.outgoing, result.incoming
    assert out.type == inc.type == TransactionType.TRANSFER
    assert out.amount == -inc.amount
    assert out.amount < 0 < inc.amount
    assert out.transaction_date == inc.transaction_date
    assert out.status == inc.status
    assert out.memo == inc.memo
    assert out.category_id is None and inc.category_id is None
    assert out.linked_transaction_id == inc.id
    assert inc.linked_transaction_id == out.id
    assert out.linked_account_id == inc.account_id
    assert inc.linked_account_id == out.account_id


# ---- 作成 ----


def test_create_pair(session_factory: sessionmaker[Session], ids: dict[str, int]) -> None:
    result = TransferService(session_factory).create(
        _create(ids, memo="  積立   用 ", status=TransactionStatus.PENDING)
    )
    _assert_pair(result)
    assert result.outgoing.account_id == ids["a"]
    assert result.incoming.account_id == ids["b"]
    assert result.outgoing.amount == Decimal("-1000.00")
    assert result.incoming.memo == "積立 用"
    assert result.outgoing.status == TransactionStatus.PENDING
    with session_factory() as session:
        for account_id in (ids["a"], ids["b"]):
            assert session.get(Account, account_id).current_balance == Decimal("5000")  # type: ignore[union-attr]


def test_create_rejects_same_account(
    session_factory: sessionmaker[Session], ids: dict[str, int]
) -> None:
    with pytest.raises(ValidationError):
        TransferService(session_factory).create(_create(ids, to_account_id=ids["a"]))
    assert _count(session_factory) == 0


@pytest.mark.parametrize(
    "amount", [Decimal("0"), Decimal("-1"), Decimal("1.234"), Decimal("99999999999999.99")]
)
def test_create_rejects_bad_amount(
    session_factory: sessionmaker[Session], ids: dict[str, int], amount: Decimal
) -> None:
    with pytest.raises(ValidationError):
        TransferService(session_factory).create(_create(ids, amount=amount))
    assert _count(session_factory) == 0


def test_create_rejects_float_amount(
    session_factory: sessionmaker[Session], ids: dict[str, int]
) -> None:
    with pytest.raises(ValidationError):
        TransferService(session_factory).create(_create(ids, amount=10.5))


def test_create_rejects_inactive_or_missing_account(
    session_factory: sessionmaker[Session], ids: dict[str, int]
) -> None:
    service = TransferService(session_factory)
    with pytest.raises(ValidationError):
        service.create(_create(ids, from_account_id=ids["dead"]))
    with pytest.raises(ValidationError):
        service.create(_create(ids, to_account_id=ids["dead"]))
    with pytest.raises(EntityNotFoundError):
        service.create(_create(ids, to_account_id=99999))
    assert _count(session_factory) == 0


def test_create_one_sided_duplicate_leaves_nothing(
    session_factory: sessionmaker[Session], ids: dict[str, int]
) -> None:
    # 入金側 (b, +1000) だけが重複する
    TransactionService(session_factory).create(
        TransactionCreate(
            account_id=ids["b"],
            transaction_date=D,
            type=TransactionType.INCOME,
            amount=Decimal("1000"),
            category_id=None,
        )
    )
    with pytest.raises(DuplicateTransactionError):
        TransferService(session_factory).create(_create(ids))
    assert _count(session_factory) == 1


def test_create_one_sided_duplicate_outgoing(
    session_factory: sessionmaker[Session], ids: dict[str, int]
) -> None:
    TransactionService(session_factory).create(
        TransactionCreate(
            account_id=ids["a"],
            transaction_date=D,
            type=TransactionType.EXPENSE,
            amount=Decimal("-1000"),
            category_id=None,
        )
    )
    with pytest.raises(DuplicateTransactionError):
        TransferService(session_factory).create(_create(ids))
    assert _count(session_factory) == 1


def test_create_db_constraint_translated_and_rolled_back(
    session_factory: sessionmaker[Session],
    ids: dict[str, int],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service = TransferService(session_factory)
    service.create(_create(ids))
    monkeypatch.setattr(TransactionRepository, "list_duplicate_candidates", lambda self, **kw: [])
    with pytest.raises(DuplicateTransactionError):
        service.create(_create(ids))
    assert _count(session_factory) == 2


# ---- 更新 ----


def test_update_from_either_side(
    session_factory: sessionmaker[Session], ids: dict[str, int]
) -> None:
    service = TransferService(session_factory)
    created = service.create(_create(ids))
    for side_id in (created.outgoing.id, created.incoming.id):
        result = service.update(
            side_id,
            _update(
                ids,
                amount=Decimal("2500.50") if side_id == created.outgoing.id else Decimal("300"),
                transaction_date=date(2026, 5, 2),
                memo=" 変更  後 ",
                status=TransactionStatus.PENDING,
            ),
        )
        _assert_pair(result)
        assert result.outgoing.id == created.outgoing.id
        assert result.incoming.id == created.incoming.id
        assert result.outgoing.transaction_date == date(2026, 5, 2)
        assert result.incoming.memo == "変更 後"
        assert result.incoming.status == TransactionStatus.PENDING
    assert _count(session_factory) == 2


def test_update_swap_and_change_accounts(
    session_factory: sessionmaker[Session], ids: dict[str, int]
) -> None:
    service = TransferService(session_factory)
    created = service.create(_create(ids))
    swapped = service.update(
        created.incoming.id, _update(ids, from_account_id=ids["b"], to_account_id=ids["a"])
    )
    _assert_pair(swapped)
    assert swapped.outgoing.account_id == ids["b"]
    assert swapped.incoming.account_id == ids["a"]
    assert swapped.outgoing.id == created.outgoing.id
    changed = service.update(
        created.outgoing.id, _update(ids, from_account_id=ids["c"], to_account_id=ids["a"])
    )
    _assert_pair(changed)
    assert changed.outgoing.account_id == ids["c"]


def test_update_excludes_both_pair_members_from_duplicates(
    session_factory: sessionmaker[Session], ids: dict[str, int]
) -> None:
    service = TransferService(session_factory)
    created = service.create(_create(ids))
    # 変更なしの保存、およびメモだけの変更が自己重複にならない
    service.update(created.outgoing.id, _update(ids))
    service.update(created.incoming.id, _update(ids, memo="x"))
    # 他の明細との重複は拒否される
    other = service.create(_create(ids, memo="other"))
    with pytest.raises(DuplicateTransactionError):
        service.update(other.outgoing.id, _update(ids, memo="x"))


def test_update_failure_keeps_both_unchanged(
    session_factory: sessionmaker[Session], ids: dict[str, int]
) -> None:
    service = TransferService(session_factory)
    created = service.create(_create(ids))
    TransactionService(session_factory).create(
        TransactionCreate(
            account_id=ids["c"],
            transaction_date=D,
            type=TransactionType.INCOME,
            amount=Decimal("1000"),
            category_id=None,
        )
    )
    with pytest.raises(DuplicateTransactionError):
        service.update(created.outgoing.id, _update(ids, to_account_id=ids["c"]))
    with pytest.raises(ValidationError):
        service.update(created.outgoing.id, _update(ids, amount=Decimal("0")))
    with session_factory() as session:
        out = session.get(Transaction, created.outgoing.id)
        inc = session.get(Transaction, created.incoming.id)
        assert out is not None and inc is not None
        assert (out.account_id, out.amount) == (ids["a"], Decimal("-1000"))
        assert (inc.account_id, inc.amount) == (ids["b"], Decimal("1000"))
        assert out.linked_transaction_id == inc.id and inc.linked_transaction_id == out.id


def test_update_inactive_account_allowed_only_if_unchanged(
    session_factory: sessionmaker[Session], ids: dict[str, int]
) -> None:
    service = TransferService(session_factory)
    created = service.create(_create(ids))
    with session_factory() as session:
        session.get(Account, ids["a"]).is_active = False  # type: ignore[union-attr]
        session.commit()
    result = service.update(created.outgoing.id, _update(ids, amount=Decimal("10")))
    assert result.outgoing.amount == Decimal("-10.00")
    with pytest.raises(ValidationError):
        service.update(created.outgoing.id, _update(ids, from_account_id=ids["dead"]))
    with pytest.raises(ValidationError):
        service.update(
            created.outgoing.id, _update(ids, to_account_id=ids["a"], from_account_id=ids["c"])
        )


def test_update_rejects_same_account_and_missing(
    session_factory: sessionmaker[Session], ids: dict[str, int]
) -> None:
    service = TransferService(session_factory)
    created = service.create(_create(ids))
    with pytest.raises(ValidationError):
        service.update(created.outgoing.id, _update(ids, to_account_id=ids["a"]))
    with pytest.raises(EntityNotFoundError):
        service.update(99999, _update(ids))


# ---- 削除 ----


def test_delete_removes_both(session_factory: sessionmaker[Session], ids: dict[str, int]) -> None:
    service = TransferService(session_factory)
    first = service.create(_create(ids))
    keep = service.create(_create(ids, memo="keep"))
    service.delete(first.incoming.id)
    with session_factory() as session:
        remaining = {t.id for t in session.query(Transaction).all()}
        assert remaining == {keep.outgoing.id, keep.incoming.id}
        for t in session.query(Transaction).all():
            assert t.linked_transaction_id in remaining
        for account_id in (ids["a"], ids["b"]):
            assert session.get(Account, account_id).current_balance == Decimal("5000")  # type: ignore[union-attr]
    with pytest.raises(EntityNotFoundError):
        service.delete(first.outgoing.id)


# ---- 不整合データ ----


def _raw(
    session_factory: sessionmaker[Session],
    *,
    type_: str = "TRANSFER",
    amounts: tuple[str, str] = ("-100", "100"),
    link_first: bool = True,
    link_second: bool = True,
    memo_second: str = "",
    category_id: int | None = None,
    accounts: tuple[str, str] = ("a", "b"),
    ids: dict[str, int] | None = None,
) -> tuple[int, int]:
    assert ids is not None
    with session_factory() as session:
        first = Transaction(
            account_id=ids[accounts[0]],
            transaction_date=D,
            type=type_,
            amount=Decimal(amounts[0]),
            memo="",
            category_id=category_id,
        )
        second = Transaction(
            account_id=ids[accounts[1]],
            transaction_date=D,
            type=type_,
            amount=Decimal(amounts[1]),
            memo=memo_second,
        )
        session.add_all([first, second])
        session.flush()
        if link_first:
            first.linked_transaction_id = second.id
        if link_second:
            second.linked_transaction_id = first.id
        session.commit()
        return first.id, second.id


@pytest.mark.parametrize(
    "kwargs",
    [
        {"link_second": False},
        {"link_first": False, "link_second": False},
        {"amounts": ("-100", "-100")},
        {"amounts": ("-100", "99")},
        {"type_": "INCOME"},
        {"memo_second": "different"},
        {"accounts": ("a", "a")},
    ],
)
def test_inconsistent_pair_rejected(
    session_factory: sessionmaker[Session], ids: dict[str, int], kwargs: dict[str, object]
) -> None:
    first, second = _raw(session_factory, ids=ids, **kwargs)  # type: ignore[arg-type]
    service = TransferService(session_factory)
    for target in (first, second):
        with pytest.raises(TransferConsistencyError):
            service.update(target, _update(ids))
        with pytest.raises(TransferConsistencyError):
            service.delete(target)
    assert _count(session_factory) == 2


def test_orphan_partner_rejected(
    session_factory: sessionmaker[Session], ids: dict[str, int]
) -> None:
    with session_factory() as session:
        tx = Transaction(
            account_id=ids["a"], transaction_date=D, type="TRANSFER", amount=Decimal("-5"), memo=""
        )
        session.add(tx)
        session.commit()
        tx_id = tx.id
    with pytest.raises(TransferConsistencyError):
        TransferService(session_factory).delete(tx_id)


def test_normal_transaction_rejected(
    session_factory: sessionmaker[Session], ids: dict[str, int]
) -> None:
    created = TransactionService(session_factory).create(
        TransactionCreate(
            account_id=ids["a"],
            transaction_date=D,
            type=TransactionType.EXPENSE,
            amount=Decimal("-5"),
            category_id=None,
        )
    )
    with pytest.raises(TransferConsistencyError):
        TransferService(session_factory).delete(created.id)


def test_transaction_service_still_rejects_transfer_sides(
    session_factory: sessionmaker[Session], ids: dict[str, int]
) -> None:
    created = TransferService(session_factory).create(_create(ids))
    tx_service = TransactionService(session_factory)
    with pytest.raises(TransferConsistencyError):
        tx_service.delete(created.outgoing.id)
    with pytest.raises(TransferConsistencyError):
        tx_service.update(
            created.incoming.id,
            _tx_update(ids),
        )


def _tx_update(ids: dict[str, int]):  # type: ignore[no-untyped-def]
    from app.schemas.transaction import TransactionUpdate

    return TransactionUpdate(
        account_id=ids["b"],
        transaction_date=D,
        type=TransactionType.INCOME,
        amount=Decimal("1000"),
        category_id=None,
    )


# ---- ログ ----


def test_logs_without_memo_or_amount(
    session_factory: sessionmaker[Session],
    ids: dict[str, int],
    app_log: pytest.LogCaptureFixture,
) -> None:
    service = TransferService(session_factory)
    created = service.create(_create(ids, memo="秘密メモ", amount=Decimal("7777")))
    service.update(created.outgoing.id, _update(ids, memo="秘密メモ", amount=Decimal("7778")))
    service.delete(created.incoming.id)
    text = app_log.text
    assert f"outgoing_id={created.outgoing.id}" in text
    assert f"incoming_id={created.incoming.id}" in text
    assert "登録" in text and "更新" in text and "削除" in text
    assert "秘密メモ" not in text
    assert "7777" not in text and "7778" not in text
