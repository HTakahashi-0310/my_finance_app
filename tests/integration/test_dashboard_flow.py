"""ダッシュボード集計の整合を実Serviceで確認する結合テスト(P7-07)。"""

from __future__ import annotations

import dataclasses
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy.orm import Session, sessionmaker

from app.models.enums import CategoryType, TransactionType
from app.schemas.account import AccountCreate
from app.schemas.dashboard import (
    AssetTrend,
    AssetTrendPoint,
    CategoryExpenseItem,
    DashboardSummary,
    MonthlyTotal,
    PeriodPreset,
)
from app.schemas.master import AccountTypeCreate, CategoryCreate, OwnerCreate
from app.schemas.transaction import TransactionCreate, TransferCreate
from app.services.account_service import AccountService
from app.services.account_type_service import AccountTypeService
from app.services.category_service import CategoryService
from app.services.dashboard_service import DashboardService
from app.services.owner_service import OwnerService
from app.services.transaction_service import TransactionService
from app.services.transfer_service import TransferService

TODAY = date(2026, 12, 12)


@dataclass
class Env:
    dashboard: DashboardService
    accounts: AccountService
    transactions: TransactionService
    transfers: TransferService
    a: int
    b: int
    income_cat: int
    expense_cat: int


@pytest.fixture
def env(raw_session_factory: sessionmaker[Session]) -> Env:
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
                initial_balance=Decimal(balance),
                display_order=i,
            )
        ).id
        for i, (name, balance) in enumerate([("口座A", "10000"), ("口座B", "5000")], start=1)
    ]
    categories = CategoryService(factory)
    income_cat = categories.create_category(CategoryCreate("給与", CategoryType.INCOME)).id
    expense_cat = categories.create_category(CategoryCreate("食費", CategoryType.EXPENSE)).id
    return Env(
        dashboard=DashboardService(factory, clock=lambda: TODAY),
        accounts=accounts,
        transactions=TransactionService(factory),
        transfers=TransferService(factory),
        a=ids[0],
        b=ids[1],
        income_cat=income_cat,
        expense_cat=expense_cat,
    )


def _register_normal(env: Env) -> None:
    env.transactions.create(
        TransactionCreate(
            account_id=env.a,
            transaction_date=date(2026, 12, 5),
            type=TransactionType.INCOME,
            amount=Decimal("3000"),
            category_id=env.income_cat,
            memo="給与",
        )
    )
    env.transactions.create(
        TransactionCreate(
            account_id=env.a,
            transaction_date=date(2026, 12, 6),
            type=TransactionType.EXPENSE,
            amount=Decimal("-500"),
            category_id=env.expense_cat,
            memo="昼食",
        )
    )


def _snapshot(
    env: Env,
) -> tuple[DashboardSummary, tuple[MonthlyTotal, ...], tuple[CategoryExpenseItem, ...]]:
    period = env.dashboard.resolve_period(PeriodPreset.LAST_12_MONTHS)
    return (
        env.dashboard.get_summary(),
        env.dashboard.get_monthly_trend(period),
        tuple(env.dashboard.get_category_expenses(period)),
    )


def test_transfer_does_not_change_income_expense_or_category_totals(env: Env) -> None:
    _register_normal(env)
    summary_before, trend_before, categories_before = _snapshot(env)

    env.transfers.create(
        TransferCreate(
            amount=Decimal("2000"),
            from_account_id=env.a,
            to_account_id=env.b,
            transaction_date=date(2026, 12, 7),
            memo="積立",
        )
    )

    summary_after, trend_after, categories_after = _snapshot(env)
    assert summary_after.month_income == summary_before.month_income == Decimal("3000")
    assert summary_after.month_expense == summary_before.month_expense == Decimal("500")
    assert summary_after.month_balance == summary_before.month_balance
    assert trend_after == trend_before
    assert categories_after == categories_before
    assert [(c.name, c.amount) for c in categories_after] == [("食費", Decimal("500"))]


def test_total_assets_equals_sum_of_active_account_balances(env: Env) -> None:
    summary = env.dashboard.get_summary()
    listed = [a for a in env.accounts.list_accounts() if a.is_active]
    assert summary.total_assets == sum((a.current_balance for a in listed), Decimal("0"))
    assert summary.total_assets == Decimal("15000")
    assert sum((b.balance for b in summary.account_balances), Decimal("0")) == summary.total_assets


def test_deactivated_account_leaves_total_assets_and_balance_list(env: Env) -> None:
    env.accounts.deactivate_account(env.b)
    summary = env.dashboard.get_summary()
    assert summary.total_assets == Decimal("10000")
    assert [b.name for b in summary.account_balances] == ["口座A"]


def test_empty_database_state_returns_zero_values(env: Env) -> None:
    summary = env.dashboard.get_summary()
    period = env.dashboard.resolve_period(PeriodPreset.LAST_3_MONTHS)
    assert summary.month_income == summary.month_expense == Decimal("0")
    assert env.dashboard.get_category_expenses(period) == ()
    assert env.dashboard.get_asset_trend(period).is_estimate is True


def test_dto_has_no_unrealized_gain_or_holding_fields() -> None:
    forbidden = (
        "unrealized",
        "valuation",
        "market",
        "holding",
        "gain",
        "pnl",
        "profit",
        "quantity",
    )
    for dto in (
        DashboardSummary,
        MonthlyTotal,
        CategoryExpenseItem,
        AssetTrend,
        AssetTrendPoint,
    ):
        names = [f.name.lower() for f in dataclasses.fields(dto)]
        assert not [n for n in names if any(word in n for word in forbidden)], dto
