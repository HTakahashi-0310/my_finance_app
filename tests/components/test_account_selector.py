from datetime import datetime
from decimal import Decimal

from app.components.account_selector import (
    INACTIVE_SUFFIX,
    build_account_options,
    format_account_label,
)
from app.schemas.account import AccountRead

_NOW = datetime(2026, 1, 1)
YAMADA = "山田"
BANK = "銀行"
FUTSU = "普通預金A"


def _acc(
    id_: int,
    name: str,
    *,
    order: int = 0,
    active: bool = True,
    owner: str = YAMADA,
    type_name: str = BANK,
) -> AccountRead:
    return AccountRead(
        id=id_,
        name=name,
        account_type_id=1,
        account_type_name=type_name,
        owner_id=1,
        owner_name=owner,
        current_balance=Decimal("0"),
        display_order=order,
        is_active=active,
        transaction_count=0,
        created_at=_NOW,
        updated_at=_NOW,
    )


def test_only_active_accounts() -> None:
    options = build_account_options([_acc(1, "a"), _acc(2, "b", active=False)])
    assert list(options) == [1]


def test_current_inactive_account_included_with_marker() -> None:
    accounts = [_acc(1, "a"), _acc(2, "b", active=False), _acc(3, "c", active=False)]
    options = build_account_options(accounts, current_account_id=2)
    assert list(options) == [1, 2]
    assert options[2].endswith(INACTIVE_SUFFIX)
    assert not options[1].endswith(INACTIVE_SUFFIX)


def test_exclude_account() -> None:
    accounts = [_acc(1, "a"), _acc(2, "b")]
    assert list(build_account_options(accounts, exclude_account_id=1)) == [2]


def test_exclude_wins_over_current() -> None:
    accounts = [_acc(1, "a"), _acc(2, "b", active=False)]
    options = build_account_options(accounts, current_account_id=2, exclude_account_id=2)
    assert list(options) == [1]


def test_order_by_display_order_name_id() -> None:
    accounts = [
        _acc(5, "z", order=1),
        _acc(4, "b", order=2),
        _acc(3, "a", order=2),
        _acc(2, "a", order=2),
        _acc(1, "x", order=0),
    ]
    assert list(build_account_options(accounts)) == [1, 5, 2, 3, 4]


def test_label_format() -> None:
    label = format_account_label(_acc(1, FUTSU, owner=YAMADA, type_name=BANK))
    assert label == f"{FUTSU}（{YAMADA} / {BANK}）"


def test_empty() -> None:
    assert build_account_options([]) == {}
