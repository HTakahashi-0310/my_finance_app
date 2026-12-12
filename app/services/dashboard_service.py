"""ダッシュボード集計のApplication Service。

集計はSQLのGROUP BYで一括取得し、月ごとのクエリは発行しない。
金額はDecimalのまま返す(グラフ用の変換はViewの責務)。ログに金額は出さない。
"""

from __future__ import annotations

import calendar
from collections.abc import Callable
from datetime import date
from decimal import Decimal

from sqlalchemy.orm import Session, sessionmaker

from app.database import session_scope
from app.repositories.account_repository import AccountRepository
from app.repositories.master_repository import CategoryRepository
from app.repositories.transaction_repository import TransactionRepository
from app.schemas.dashboard import (
    ASSET_TREND_NOTE,
    DEFAULT_PERIOD_PRESET,
    AccountBalanceItem,
    AssetTrend,
    AssetTrendPoint,
    CategoryExpenseItem,
    DashboardSummary,
    MonthlyTotal,
    MonthRange,
    PeriodPreset,
)

UNCATEGORIZED_NAME = "未分類"
_ZERO = Decimal("0.00")


def month_start(value: date) -> date:
    """日付の属する月の1日を返す。"""
    return value.replace(day=1)


def month_end(value: date) -> date:
    """日付の属する月の末日を返す。"""
    return value.replace(day=calendar.monthrange(value.year, value.month)[1])


def add_months(value: date, months: int) -> date:
    """月の1日へ月数を加算した月の1日を返す(負数可)。"""
    index = value.year * 12 + (value.month - 1) + months
    return date(index // 12, index % 12 + 1, 1)


def month_keys(period: MonthRange) -> list[date]:
    """期間内の各月の1日を昇順で返す。"""
    result: list[date] = []
    current = month_start(period.start)
    last = month_start(period.end)
    while current <= last:
        result.append(current)
        current = add_months(current, 1)
    return result


def resolve_period(
    preset: PeriodPreset,
    today: date,
    oldest_transaction_date: date | None = None,
) -> MonthRange:
    """期間プリセットを月単位の開始月〜終了月へ解決する純粋関数。

    全期間は最古の明細の月から当月まで(明細0件なら当月のみ)。
    """
    current = month_start(today)
    if preset is PeriodPreset.LAST_3_MONTHS:
        return MonthRange(add_months(current, -2), current)
    if preset is PeriodPreset.LAST_6_MONTHS:
        return MonthRange(add_months(current, -5), current)
    if preset is PeriodPreset.LAST_12_MONTHS:
        return MonthRange(add_months(current, -11), current)
    if preset is PeriodPreset.THIS_YEAR:
        return MonthRange(date(today.year, 1, 1), current)
    if preset is PeriodPreset.LAST_YEAR:
        return MonthRange(date(today.year - 1, 1, 1), date(today.year - 1, 12, 1))
    start = month_start(oldest_transaction_date) if oldest_transaction_date else current
    return MonthRange(min(start, current), current)


def _month_key(value: date) -> str:
    return f"{value.year:04d}-{value.month:02d}"


class DashboardService:
    """総資産・月次収支・カテゴリ別支出・推計資産推移を提供する。"""

    def __init__(
        self,
        session_factory: sessionmaker[Session],
        clock: Callable[[], date] = date.today,
    ) -> None:
        self._session_factory = session_factory
        self._clock = clock

    def today(self) -> date:
        """注入されたclockによる今日の日付を返す。"""
        return self._clock()

    def resolve_period(
        self,
        preset: PeriodPreset = DEFAULT_PERIOD_PRESET,
        today: date | None = None,
    ) -> MonthRange:
        """期間プリセットを解決する。全期間のときだけ最古の明細日を照会する。"""
        base = today or self._clock()
        oldest: date | None = None
        if preset is PeriodPreset.ALL:
            with session_scope(self._session_factory) as session:
                oldest = TransactionRepository(session).min_transaction_date()
        return resolve_period(preset, base, oldest)

    def get_summary(self, today: date | None = None) -> DashboardSummary:
        """KPI(当月収支)、総資産(有効口座のみ)、口座別残高を返す。"""
        base = today or self._clock()
        current = month_start(base)
        with session_scope(self._session_factory) as session:
            accounts = AccountRepository(session)
            total_assets = accounts.sum_active_balance()
            balances = tuple(
                AccountBalanceItem(
                    account_id=a.id,
                    name=a.name,
                    account_type_name=a.account_type.name,
                    owner_name=a.owner.name,
                    balance=a.current_balance,
                )
                for a in accounts.list_ordered()
            )
            rows = TransactionRepository(session).sum_by_month_and_type(
                start_date=current, end_date=month_end(current)
            )
        income = sum((v for _, t, v in rows if t == "INCOME"), _ZERO)
        expense = -sum((v for _, t, v in rows if t == "EXPENSE"), _ZERO)
        return DashboardSummary(
            month=current,
            total_assets=total_assets,
            month_income=income,
            month_expense=expense,
            month_balance=income - expense,
            account_balances=balances,
        )

    def get_monthly_trend(self, period: MonthRange) -> tuple[MonthlyTotal, ...]:
        """期間内の月次収支を返す。明細0件の月も0で埋める。全口座(無効含む)が対象。"""
        keys = month_keys(period)
        with session_scope(self._session_factory) as session:
            rows = TransactionRepository(session).sum_by_month_and_type(
                start_date=month_start(period.start), end_date=month_end(period.end)
            )
        income: dict[str, Decimal] = {}
        expense: dict[str, Decimal] = {}
        for key, tx_type, total in rows:
            if tx_type == "INCOME":
                income[key] = total
            else:
                expense[key] = -total
        result: list[MonthlyTotal] = []
        for month in keys:
            key = _month_key(month)
            inc = income.get(key, _ZERO)
            exp = expense.get(key, _ZERO)
            result.append(MonthlyTotal(month=month, income=inc, expense=exp, balance=inc - exp))
        return tuple(result)

    def get_category_expenses(self, period: MonthRange) -> tuple[CategoryExpenseItem, ...]:
        """期間内の支出を最上位カテゴリへ合算して金額降順で返す。TRANSFER除外、絶対額。"""
        with session_scope(self._session_factory) as session:
            rows = TransactionRepository(session).sum_expense_by_category(
                start_date=month_start(period.start), end_date=month_end(period.end)
            )
            hierarchy = CategoryRepository(session).list_hierarchy()
        names = {cid: name for cid, name, _ in hierarchy}
        parents = {cid: parent for cid, _, parent in hierarchy}

        def root_of(category_id: int) -> int:
            seen: set[int] = set()
            current = category_id
            while current not in seen:
                seen.add(current)
                parent = parents.get(current)
                if parent is None:
                    break
                current = parent
            return current

        totals: dict[int | None, Decimal] = {}
        for category_id, total in rows:
            root = None if category_id is None else root_of(category_id)
            totals[root] = totals.get(root, _ZERO) - total
        items = [
            CategoryExpenseItem(
                category_id=cid,
                name=UNCATEGORIZED_NAME if cid is None else names.get(cid, UNCATEGORIZED_NAME),
                amount=amount,
            )
            for cid, amount in totals.items()
        ]
        items.sort(key=lambda i: (-i.amount, i.category_id is None, i.category_id or 0))
        return tuple(items)

    def get_asset_trend(self, period: MonthRange) -> AssetTrend:
        """各月末時点の推計総資産を返す(有効口座のみ)。

        推計 = 有効口座のcurrent_balance合計 - 有効口座の明細のうち月末より後のamount合計。
        """
        keys = month_keys(period)
        if not keys:
            return AssetTrend(points=(), is_estimate=True, note=ASSET_TREND_NOTE)
        with session_scope(self._session_factory) as session:
            total_assets = AccountRepository(session).sum_active_balance()
            after_rows = TransactionRepository(session).sum_active_accounts_after_by_month(
                after_date=month_end(keys[0])
            )
        points: list[AssetTrendPoint] = []
        for month in keys:
            key = _month_key(month)
            after = sum((v for k, v in after_rows if k > key), _ZERO)
            points.append(
                AssetTrendPoint(
                    month=month,
                    month_end=month_end(month),
                    estimated_assets=total_assets - after,
                )
            )
        return AssetTrend(points=tuple(points), is_estimate=True, note=ASSET_TREND_NOTE)
