"""DashboardServiceのテスト。"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy.orm import Session, sessionmaker

from app.models.account import Account
from app.models.master import AccountType, Category, Owner
from app.models.transaction import Transaction
from app.schemas.dashboard import MonthRange, PeriodPreset
from app.services.dashboard_service import DashboardService, resolve_period

TODAY = date(2026, 12, 12)


def D(value: str) -> Decimal:
    return Decimal(value)


@pytest.fixture
def service(session_factory: sessionmaker[Session]) -> DashboardService:
    return DashboardService(session_factory, clock=lambda: TODAY)


@pytest.fixture
def base(session_factory: sessionmaker[Session]) -> dict[str, int]:
    with session_factory() as s:
        at = AccountType(name="普通", display_order=1)
        ow = Owner(name="本人", display_order=1)
        s.add_all([at, ow])
        s.flush()
        a = Account(name="A", account_type_id=at.id, owner_id=ow.id, current_balance=D("1000"))
        b = Account(name="B", account_type_id=at.id, owner_id=ow.id, current_balance=D("500"))
        c = Account(
            name="C無効",
            account_type_id=at.id,
            owner_id=ow.id,
            current_balance=D("9999"),
            is_active=False,
        )
        s.add_all([a, b, c])
        s.commit()
        return {"a": a.id, "b": b.id, "c": c.id}


def add_tx(
    factory: sessionmaker[Session],
    account_id: int,
    day: date,
    tx_type: str,
    amount: str,
    *,
    category_id: int | None = None,
    memo: str = "",
) -> None:
    with factory() as s:
        s.add(
            Transaction(
                account_id=account_id,
                transaction_date=day,
                type=tx_type,
                amount=D(amount),
                category_id=category_id,
                memo=memo,
            )
        )
        s.commit()


def add_category(
    factory: sessionmaker[Session],
    name: str,
    parent_id: int | None = None,
    *,
    active: bool = True,
) -> int:
    with factory() as s:
        c = Category(name=name, type="EXPENSE", parent_id=parent_id, is_active=active)
        s.add(c)
        s.commit()
        return c.id


class TestResolvePeriod:
    def test_last_n_months_cross_year(self) -> None:
        today = date(2026, 2, 10)
        assert resolve_period(PeriodPreset.LAST_3_MONTHS, today) == MonthRange(
            date(2025, 12, 1), date(2026, 2, 1)
        )
        assert resolve_period(PeriodPreset.LAST_6_MONTHS, today).start == date(2025, 9, 1)
        assert resolve_period(PeriodPreset.LAST_12_MONTHS, today) == MonthRange(
            date(2025, 3, 1), date(2026, 2, 1)
        )

    def test_this_and_last_year(self) -> None:
        assert resolve_period(PeriodPreset.THIS_YEAR, TODAY) == MonthRange(
            date(2026, 1, 1), date(2026, 12, 1)
        )
        assert resolve_period(PeriodPreset.LAST_YEAR, TODAY) == MonthRange(
            date(2025, 1, 1), date(2025, 12, 1)
        )

    def test_all_uses_oldest_month(self) -> None:
        assert resolve_period(PeriodPreset.ALL, TODAY, date(2024, 5, 20)) == MonthRange(
            date(2024, 5, 1), date(2026, 12, 1)
        )

    def test_all_without_transactions_is_current_month(self) -> None:
        assert resolve_period(PeriodPreset.ALL, TODAY, None) == MonthRange(
            date(2026, 12, 1), date(2026, 12, 1)
        )

    def test_service_all_queries_oldest(
        self,
        service: DashboardService,
        base: dict[str, int],
        session_factory: sessionmaker[Session],
    ) -> None:
        assert service.resolve_period(PeriodPreset.ALL).start == date(2026, 12, 1)
        add_tx(session_factory, base["a"], date(2025, 3, 31), "INCOME", "10")
        assert service.resolve_period(PeriodPreset.ALL) == MonthRange(
            date(2025, 3, 1), date(2026, 12, 1)
        )

    def test_default_is_last_12(self, service: DashboardService) -> None:
        assert service.resolve_period() == MonthRange(date(2026, 1, 1), date(2026, 12, 1))


class TestSummary:
    def test_empty(self, service: DashboardService) -> None:
        s = service.get_summary()
        assert s.total_assets == D("0")
        assert s.account_balances == ()
        assert (s.month_income, s.month_expense, s.month_balance) == (D("0"), D("0"), D("0"))

    def test_total_assets_active_only_and_decimal(
        self, service: DashboardService, base: dict[str, int]
    ) -> None:
        s = service.get_summary()
        assert s.total_assets == D("1500.00")
        assert isinstance(s.total_assets, Decimal)
        assert [b.name for b in s.account_balances] == ["A", "B"]
        assert all(isinstance(b.balance, Decimal) for b in s.account_balances)

    def test_decimal_precision(
        self,
        service: DashboardService,
        session_factory: sessionmaker[Session],
        base: dict[str, int],
    ) -> None:
        with session_factory() as s:
            for _ in range(3):
                pass
            acc = s.get(Account, base["a"])
            assert acc is not None
            acc.current_balance = D("0.10")
            other = s.get(Account, base["b"])
            assert other is not None
            other.current_balance = D("0.20")
            s.commit()
        assert service.get_summary().total_assets == D("0.30")

    def test_current_month_kpi_excludes_transfer_and_other_months(
        self,
        service: DashboardService,
        base: dict[str, int],
        session_factory: sessionmaker[Session],
    ) -> None:
        add_tx(session_factory, base["a"], date(2026, 12, 1), "INCOME", "300")
        add_tx(session_factory, base["a"], date(2026, 12, 31), "EXPENSE", "-120.50")
        add_tx(session_factory, base["a"], date(2026, 12, 5), "TRANSFER", "-50")
        add_tx(session_factory, base["b"], date(2026, 12, 5), "TRANSFER", "50")
        add_tx(session_factory, base["a"], date(2026, 11, 30), "EXPENSE", "-999")
        s = service.get_summary()
        assert s.month == date(2026, 12, 1)
        assert s.month_income == D("300")
        assert s.month_expense == D("120.50")
        assert s.month_balance == D("179.50")

    def test_negative_balance(
        self,
        service: DashboardService,
        base: dict[str, int],
        session_factory: sessionmaker[Session],
    ) -> None:
        add_tx(session_factory, base["a"], date(2026, 12, 2), "EXPENSE", "-80")
        add_tx(session_factory, base["a"], date(2026, 12, 3), "INCOME", "30")
        assert service.get_summary().month_balance == D("-50")


class TestMonthlyTrend:
    def test_zero_fill_and_boundaries(
        self,
        service: DashboardService,
        base: dict[str, int],
        session_factory: sessionmaker[Session],
    ) -> None:
        add_tx(session_factory, base["a"], date(2026, 9, 30), "INCOME", "100")
        add_tx(session_factory, base["a"], date(2026, 10, 1), "EXPENSE", "-40")
        add_tx(session_factory, base["c"], date(2026, 10, 31), "EXPENSE", "-10")
        add_tx(session_factory, base["a"], date(2026, 11, 1), "TRANSFER", "-5")
        result = service.get_monthly_trend(MonthRange(date(2026, 9, 1), date(2026, 12, 1)))
        assert [m.month for m in result] == [date(2026, m, 1) for m in (9, 10, 11, 12)]
        assert (result[0].income, result[0].expense, result[0].balance) == (
            D("100"),
            D("0"),
            D("100"),
        )
        assert result[1].expense == D("50")  # inactive account included
        assert result[1].balance == D("-50")
        assert (result[2].income, result[2].expense) == (D("0"), D("0"))
        assert result[3].balance == D("0")
        assert all(isinstance(m.income, Decimal) for m in result)

    def test_outside_period_excluded(
        self,
        service: DashboardService,
        base: dict[str, int],
        session_factory: sessionmaker[Session],
    ) -> None:
        add_tx(session_factory, base["a"], date(2026, 8, 31), "INCOME", "100")
        result = service.get_monthly_trend(MonthRange(date(2026, 9, 1), date(2026, 9, 1)))
        assert len(result) == 1
        assert result[0].income == D("0")

    def test_no_transactions(self, service: DashboardService) -> None:
        result = service.get_monthly_trend(MonthRange(date(2026, 1, 1), date(2026, 3, 1)))
        assert len(result) == 3


class TestCategoryExpenses:
    def test_root_aggregation_uncategorized_and_inactive(
        self,
        service: DashboardService,
        base: dict[str, int],
        session_factory: sessionmaker[Session],
    ) -> None:
        food = add_category(session_factory, "食費")
        eat_out = add_category(session_factory, "外食", food)
        lunch = add_category(session_factory, "ランチ", eat_out, active=False)
        living = add_category(session_factory, "生活")
        a = base["a"]
        add_tx(session_factory, a, date(2026, 12, 1), "EXPENSE", "-100", category_id=food, memo="1")
        add_tx(session_factory, a, date(2026, 12, 2), "EXPENSE", "-200", category_id=eat_out)
        add_tx(session_factory, a, date(2026, 12, 3), "EXPENSE", "-50.25", category_id=lunch)
        add_tx(session_factory, a, date(2026, 12, 4), "EXPENSE", "-30", category_id=living)
        add_tx(session_factory, a, date(2026, 12, 5), "EXPENSE", "-7")
        add_tx(session_factory, a, date(2026, 12, 6), "INCOME", "5000")
        add_tx(session_factory, a, date(2026, 12, 7), "TRANSFER", "-999")
        add_tx(session_factory, a, date(2026, 11, 30), "EXPENSE", "-1000", category_id=living)
        items = service.get_category_expenses(MonthRange(date(2026, 12, 1), date(2026, 12, 1)))
        assert [(i.name, i.amount) for i in items] == [
            ("食費", D("350.25")),
            ("生活", D("30.00")),
            ("未分類", D("7.00")),
        ]
        assert items[0].category_id == food
        assert items[2].category_id is None
        assert all(isinstance(i.amount, Decimal) and i.amount > 0 for i in items)

    def test_empty(self, service: DashboardService) -> None:
        assert service.get_category_expenses(MonthRange(TODAY, TODAY)) == ()


class TestAssetTrend:
    def test_backcalculation(
        self,
        service: DashboardService,
        base: dict[str, int],
        session_factory: sessionmaker[Session],
    ) -> None:
        # total 1500 now. Oct income 200 (A), Nov expense -50 (B), Dec expense -30 (A).
        add_tx(session_factory, base["a"], date(2026, 10, 31), "INCOME", "200")
        add_tx(session_factory, base["b"], date(2026, 11, 1), "EXPENSE", "-50")
        add_tx(session_factory, base["a"], date(2026, 12, 31), "EXPENSE", "-30")
        # inactive account tx must not affect
        add_tx(session_factory, base["c"], date(2026, 11, 15), "INCOME", "777")
        trend = service.get_asset_trend(MonthRange(date(2026, 10, 1), date(2026, 12, 1)))
        assert trend.is_estimate is True
        assert "推計" in trend.note
        assert [p.estimated_assets for p in trend.points] == [
            D("1500") - (-50) - (-30),
            D("1500") + 30,
            D("1500"),
        ]
        assert [p.month_end for p in trend.points] == [
            date(2026, 10, 31),
            date(2026, 11, 30),
            date(2026, 12, 31),
        ]
        assert all(isinstance(p.estimated_assets, Decimal) for p in trend.points)

    def test_transfer_cancels_in_total_but_not_per_account(
        self,
        service: DashboardService,
        base: dict[str, int],
        session_factory: sessionmaker[Session],
    ) -> None:
        add_tx(session_factory, base["a"], date(2026, 12, 10), "TRANSFER", "-100")
        add_tx(session_factory, base["b"], date(2026, 12, 10), "TRANSFER", "100")
        trend = service.get_asset_trend(MonthRange(date(2026, 11, 1), date(2026, 12, 1)))
        assert [p.estimated_assets for p in trend.points] == [D("1500"), D("1500")]

    def test_transfer_with_inactive_account_shifts_estimate(
        self,
        service: DashboardService,
        base: dict[str, int],
        session_factory: sessionmaker[Session],
    ) -> None:
        add_tx(session_factory, base["a"], date(2026, 12, 10), "TRANSFER", "-100")
        add_tx(session_factory, base["c"], date(2026, 12, 10), "TRANSFER", "100")
        trend = service.get_asset_trend(MonthRange(date(2026, 11, 1), date(2026, 12, 1)))
        assert trend.points[0].estimated_assets == D("1600")

    def test_manual_balance_update_skews_estimate(
        self,
        service: DashboardService,
        base: dict[str, int],
        session_factory: sessionmaker[Session],
    ) -> None:
        add_tx(session_factory, base["a"], date(2026, 12, 10), "INCOME", "100")
        with session_factory() as s:
            acc = s.get(Account, base["a"])
            assert acc is not None
            acc.current_balance = D("5000")
            s.commit()
        trend = service.get_asset_trend(MonthRange(date(2026, 11, 1), date(2026, 12, 1)))
        assert trend.points[0].estimated_assets == D("5400")  # 5500 - 100

    def test_no_accounts_no_transactions(self, service: DashboardService) -> None:
        trend = service.get_asset_trend(MonthRange(date(2026, 11, 1), date(2026, 12, 1)))
        assert [p.estimated_assets for p in trend.points] == [D("0"), D("0")]

    def test_month_end_boundary(
        self,
        service: DashboardService,
        base: dict[str, int],
        session_factory: sessionmaker[Session],
    ) -> None:
        add_tx(session_factory, base["a"], date(2026, 11, 30), "INCOME", "10")
        add_tx(session_factory, base["a"], date(2026, 12, 1), "INCOME", "20")
        trend = service.get_asset_trend(MonthRange(date(2026, 11, 1), date(2026, 11, 1)))
        assert trend.points[0].estimated_assets == D("1480")
