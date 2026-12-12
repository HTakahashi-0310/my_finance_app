"""AccountServiceのテスト。"""

from __future__ import annotations

import logging
from collections.abc import Iterator
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy.orm import Session, sessionmaker

from app.exceptions import EntityNotFoundError, ValidationError
from app.logger import ROOT_LOGGER_NAME, setup_logging, shutdown_logging
from app.models.master import AccountType, Owner
from app.models.transaction import Transaction
from app.schemas.account import AccountBalanceUpdate, AccountCreate, AccountUpdate
from app.services.account_service import AccountService


@pytest.fixture(autouse=True)
def _isolated_logging(tmp_path: Path) -> Iterator[None]:
    shutdown_logging()
    setup_logging(tmp_path / "logs" / "app.log")
    yield
    shutdown_logging()


@pytest.fixture
def app_log(caplog: pytest.LogCaptureFixture) -> Iterator[pytest.LogCaptureFixture]:
    """propagate=False の app ロガーへ caplog のハンドラを直接取り付ける。"""
    root = logging.getLogger(ROOT_LOGGER_NAME)
    root.addHandler(caplog.handler)
    caplog.set_level(logging.INFO, logger=ROOT_LOGGER_NAME)
    yield caplog
    root.removeHandler(caplog.handler)


@pytest.fixture
def masters(session_factory: sessionmaker[Session]) -> dict[str, int]:
    with session_factory() as session:
        account_type = AccountType(name="普通預金", display_order=1)
        other_type = AccountType(name="証券", display_order=2)
        inactive_type = AccountType(name="廃止種", display_order=3, is_active=False)
        owner = Owner(name="本人", display_order=1)
        other_owner = Owner(name="家族", display_order=2)
        inactive_owner = Owner(name="廃止名義", display_order=3, is_active=False)
        session.add_all(
            [account_type, other_type, inactive_type, owner, other_owner, inactive_owner]
        )
        session.commit()
        return {
            "type": account_type.id,
            "other_type": other_type.id,
            "inactive_type": inactive_type.id,
            "owner": owner.id,
            "other_owner": other_owner.id,
            "inactive_owner": inactive_owner.id,
        }


def _create(
    service: AccountService,
    masters: dict[str, int],
    name: str = "メイン口座",
    **kwargs: object,
) -> int:
    data = AccountCreate(
        name=name,
        account_type_id=kwargs.get("type_id", masters["type"]),  # type: ignore[arg-type]
        owner_id=kwargs.get("owner_id", masters["owner"]),  # type: ignore[arg-type]
        initial_balance=kwargs.get("balance", Decimal("0")),  # type: ignore[arg-type]
    )
    return service.create_account(data).id


def _add_transactions(session_factory: sessionmaker[Session], account_id: int, n: int) -> None:
    with session_factory() as session:
        for i in range(n):
            session.add(
                Transaction(
                    account_id=account_id,
                    transaction_date=date(2026, 12, 1),
                    type="INCOME",
                    amount=Decimal("100.00"),
                    memo=f"m{i}",
                )
            )
        session.commit()


def test_create_returns_read_dto(
    session_factory: sessionmaker[Session], masters: dict[str, int]
) -> None:
    service = AccountService(session_factory)

    created = service.create_account(
        AccountCreate(
            name=" メイン ",
            account_type_id=masters["type"],
            owner_id=masters["owner"],
            initial_balance=Decimal("1234.50"),
            display_order=3,
        )
    )

    assert created.name == "メイン"
    assert created.account_type_name == "普通預金"
    assert created.owner_name == "本人"
    assert created.current_balance == Decimal("1234.50")
    assert isinstance(created.current_balance, Decimal)
    assert created.display_order == 3
    assert created.is_active is True
    assert created.transaction_count == 0


def test_default_initial_balance_is_zero(
    session_factory: sessionmaker[Session], masters: dict[str, int]
) -> None:
    service = AccountService(session_factory)
    created = service.get_account(_create(service, masters))
    assert created.current_balance == Decimal("0.00")


def test_duplicate_names_are_allowed(
    session_factory: sessionmaker[Session], masters: dict[str, int]
) -> None:
    service = AccountService(session_factory)
    first = _create(service, masters, "同名")
    second = _create(service, masters, "同名")
    assert first != second
    assert len(service.list_accounts()) == 2


def test_create_rejects_invalid_name(
    session_factory: sessionmaker[Session], masters: dict[str, int]
) -> None:
    service = AccountService(session_factory)
    with pytest.raises(ValidationError):
        _create(service, masters, "   ")
    with pytest.raises(ValidationError):
        _create(service, masters, "あ" * 201)


def test_create_rejects_inactive_and_missing_masters(
    session_factory: sessionmaker[Session], masters: dict[str, int]
) -> None:
    service = AccountService(session_factory)
    with pytest.raises(ValidationError):
        _create(service, masters, type_id=masters["inactive_type"])
    with pytest.raises(ValidationError):
        _create(service, masters, owner_id=masters["inactive_owner"])
    with pytest.raises(EntityNotFoundError):
        _create(service, masters, type_id=999_999)
    with pytest.raises(EntityNotFoundError):
        _create(service, masters, owner_id=999_999)
    assert service.list_accounts(include_inactive=True) == ()


@pytest.mark.parametrize(
    "balance",
    [
        Decimal("10000000000000.00"),
        Decimal("-10000000000000.00"),
        Decimal("1.234"),
        Decimal("NaN"),
        Decimal("Infinity"),
        1.5,
        100,
    ],
)
def test_create_rejects_invalid_balance(
    session_factory: sessionmaker[Session], masters: dict[str, int], balance: object
) -> None:
    service = AccountService(session_factory)
    with pytest.raises(ValidationError):
        _create(service, masters, balance=balance)


def test_balance_precision_boundaries(
    session_factory: sessionmaker[Session], masters: dict[str, int]
) -> None:
    service = AccountService(session_factory)
    high = service.get_account(
        _create(service, masters, "上限", balance=Decimal("9999999999999.99"))
    )
    low = service.get_account(
        _create(service, masters, "下限", balance=Decimal("-9999999999999.99"))
    )
    assert high.current_balance == Decimal("9999999999999.99")
    assert low.current_balance == Decimal("-9999999999999.99")


def test_update_account(session_factory: sessionmaker[Session], masters: dict[str, int]) -> None:
    service = AccountService(session_factory)
    account_id = _create(service, masters, balance=Decimal("500.00"))

    updated = service.update_account(
        account_id,
        AccountUpdate(
            name="新名称",
            account_type_id=masters["other_type"],
            owner_id=masters["other_owner"],
            display_order=9,
        ),
    )

    assert updated.name == "新名称"
    assert updated.account_type_name == "証券"
    assert updated.owner_name == "家族"
    assert updated.display_order == 9
    assert updated.current_balance == Decimal("500.00")


def test_update_rejects_changing_to_inactive_or_missing(
    session_factory: sessionmaker[Session], masters: dict[str, int]
) -> None:
    service = AccountService(session_factory)
    account_id = _create(service, masters)

    def data(type_id: int, owner_id: int) -> AccountUpdate:
        return AccountUpdate(name="x", account_type_id=type_id, owner_id=owner_id, display_order=0)

    with pytest.raises(ValidationError):
        service.update_account(account_id, data(masters["inactive_type"], masters["owner"]))
    with pytest.raises(ValidationError):
        service.update_account(account_id, data(masters["type"], masters["inactive_owner"]))
    with pytest.raises(EntityNotFoundError):
        service.update_account(account_id, data(999_999, masters["owner"]))
    with pytest.raises(EntityNotFoundError):
        service.update_account(account_id, data(masters["type"], 999_999))
    with pytest.raises(EntityNotFoundError):
        service.update_account(999_999, data(masters["type"], masters["owner"]))


def test_update_keeps_current_inactive_masters(
    session_factory: sessionmaker[Session], masters: dict[str, int]
) -> None:
    service = AccountService(session_factory)
    account_id = _create(service, masters)
    # 口座作成後にマスタを無効化する。
    with session_factory() as session:
        session.get(AccountType, masters["type"]).is_active = False  # type: ignore[union-attr]
        session.get(Owner, masters["owner"]).is_active = False  # type: ignore[union-attr]
        session.commit()

    updated = service.update_account(
        account_id,
        AccountUpdate(
            name="改名",
            account_type_id=masters["type"],
            owner_id=masters["owner"],
            display_order=1,
        ),
    )
    assert updated.name == "改名"


def test_deactivate_and_activate(
    session_factory: sessionmaker[Session], masters: dict[str, int]
) -> None:
    service = AccountService(session_factory)
    account_id = _create(service, masters)

    assert service.deactivate_account(account_id).is_active is False
    assert service.list_accounts() == ()
    assert [a.id for a in service.list_accounts(include_inactive=True)] == [account_id]

    assert service.activate_account(account_id).is_active is True
    assert [a.id for a in service.list_accounts()] == [account_id]

    with pytest.raises(EntityNotFoundError):
        service.deactivate_account(999_999)
    with pytest.raises(EntityNotFoundError):
        service.activate_account(999_999)


def test_inactive_account_can_be_edited(
    session_factory: sessionmaker[Session], masters: dict[str, int]
) -> None:
    service = AccountService(session_factory)
    account_id = _create(service, masters)
    service.deactivate_account(account_id)

    updated = service.update_account(
        account_id,
        AccountUpdate(
            name="無効のまま改名",
            account_type_id=masters["type"],
            owner_id=masters["owner"],
            display_order=0,
        ),
    )
    assert updated.name == "無効のまま改名"
    assert updated.is_active is False


def test_transaction_counts(
    session_factory: sessionmaker[Session], masters: dict[str, int]
) -> None:
    service = AccountService(session_factory)
    with_tx = _create(service, masters, "明細あり")
    without_tx = _create(service, masters, "明細なし")
    _add_transactions(session_factory, with_tx, 3)

    by_name = {a.name: a.transaction_count for a in service.list_accounts()}
    assert by_name == {"明細あり": 3, "明細なし": 0}
    assert service.get_account(with_tx).transaction_count == 3
    assert service.get_account(without_tx).transaction_count == 0
    assert dict(service.get_transaction_counts()) == {with_tx: 3}

    # 明細がある口座も無効化のみ可能で、明細は残る。
    assert service.deactivate_account(with_tx).transaction_count == 3


def test_get_account_not_found(session_factory: sessionmaker[Session]) -> None:
    with pytest.raises(EntityNotFoundError):
        AccountService(session_factory).get_account(1)


def test_no_physical_delete_api() -> None:
    assert not [n for n in dir(AccountService) if "delete" in n and "deactivate" not in n]


def test_operations_are_logged(
    session_factory: sessionmaker[Session],
    masters: dict[str, int],
    app_log: pytest.LogCaptureFixture,
) -> None:
    service = AccountService(session_factory)
    account_id = _create(service, masters, "秘密の名前")
    service.update_account(
        account_id,
        AccountUpdate(
            name="秘密の名前2",
            account_type_id=masters["type"],
            owner_id=masters["owner"],
            display_order=0,
        ),
    )
    service.deactivate_account(account_id)
    service.activate_account(account_id)

    messages = [r.getMessage() for r in app_log.records]
    assert any("作成" in m and f"account_id={account_id}" in m for m in messages)
    assert any("更新" in m and f"account_id={account_id}" in m for m in messages)
    assert any("無効化" in m for m in messages)
    assert any("再有効化" in m for m in messages)
    assert not any("秘密の名前" in m for m in messages)


def test_update_balance_returns_before_and_after(
    session_factory: sessionmaker[Session], masters: dict[str, int]
) -> None:
    service = AccountService(session_factory)
    account_id = _create(service, masters, balance=Decimal("1000.50"))

    result = service.update_balance(AccountBalanceUpdate(account_id, Decimal("2500")))

    assert result.account_id == account_id
    assert result.account_name == "メイン口座"
    assert result.previous_balance == Decimal("1000.50")
    assert result.new_balance == Decimal("2500.00")
    assert result.account.current_balance == Decimal("2500.00")
    assert service.get_account(account_id).current_balance == Decimal("2500.00")


def test_update_balance_allows_zero_and_negative(
    session_factory: sessionmaker[Session], masters: dict[str, int]
) -> None:
    service = AccountService(session_factory)
    account_id = _create(service, masters, balance=Decimal("10"))

    assert service.update_balance(AccountBalanceUpdate(account_id, Decimal("0"))).new_balance == 0
    result = service.update_balance(AccountBalanceUpdate(account_id, Decimal("-5.25")))
    assert result.previous_balance == Decimal("0.00")
    assert result.new_balance == Decimal("-5.25")


@pytest.mark.parametrize(
    "value",
    [
        Decimal("10000000000000.00"),
        Decimal("-10000000000000.00"),
        Decimal("1.001"),
        Decimal("NaN"),
        Decimal("Infinity"),
        1.5,
        "100",
    ],
)
def test_update_balance_rejects_invalid_values(
    session_factory: sessionmaker[Session], masters: dict[str, int], value: object
) -> None:
    service = AccountService(session_factory)
    account_id = _create(service, masters, balance=Decimal("100"))

    with pytest.raises(ValidationError):
        service.update_balance(AccountBalanceUpdate(account_id, value))  # type: ignore[arg-type]
    assert service.get_account(account_id).current_balance == Decimal("100.00")


def test_update_balance_rejects_inactive_account(
    session_factory: sessionmaker[Session], masters: dict[str, int]
) -> None:
    service = AccountService(session_factory)
    account_id = _create(service, masters, balance=Decimal("100"))
    service.deactivate_account(account_id)

    with pytest.raises(ValidationError):
        service.update_balance(AccountBalanceUpdate(account_id, Decimal("200")))
    assert service.get_account(account_id).current_balance == Decimal("100.00")

    service.activate_account(account_id)
    assert (
        service.update_balance(AccountBalanceUpdate(account_id, Decimal("200"))).new_balance == 200
    )


def test_update_balance_account_not_found(session_factory: sessionmaker[Session]) -> None:
    with pytest.raises(EntityNotFoundError):
        AccountService(session_factory).update_balance(AccountBalanceUpdate(999, Decimal("1")))


def test_update_balance_is_independent_of_transactions(
    session_factory: sessionmaker[Session], masters: dict[str, int]
) -> None:
    service = AccountService(session_factory)
    account_id = _create(service, masters, balance=Decimal("500"))
    _add_transactions(session_factory, account_id, 3)

    assert service.get_account(account_id).current_balance == Decimal("500.00")
    result = service.update_balance(AccountBalanceUpdate(account_id, Decimal("700")))
    assert result.previous_balance == Decimal("500.00")
    assert result.account.current_balance == Decimal("700.00")
    assert result.account.transaction_count == 3


def test_update_balance_is_logged_without_account_name(
    session_factory: sessionmaker[Session],
    masters: dict[str, int],
    app_log: pytest.LogCaptureFixture,
) -> None:
    service = AccountService(session_factory)
    account_id = _create(service, masters, "秘密の名前", balance=Decimal("100"))
    service.update_balance(AccountBalanceUpdate(account_id, Decimal("250.50")))

    messages = [r.getMessage() for r in app_log.records if "残高" in r.getMessage()]
    assert len(messages) == 1
    assert f"account_id={account_id}" in messages[0]
    assert "previous_balance=100.00" in messages[0]
    assert "new_balance=250.50" in messages[0]
    assert "秘密の名前" not in messages[0]
