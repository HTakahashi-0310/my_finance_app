"""明細一覧画面の純粋関数とimportのテスト。"""

from dataclasses import replace
from datetime import date, datetime
from decimal import Decimal

import pytest

from app.components.transaction_form import (
    TransactionFormValues,
    to_transaction_create,
    values_from_transaction,
)
from app.exceptions import ValidationError
from app.models.enums import CategoryType, TransactionStatus, TransactionType
from app.schemas.master import CategoryRead
from app.schemas.transaction import TransactionPage, TransactionRead
from app.views import transactions as view

NOW = datetime(2026, 1, 1)


def _item(
    *,
    type_: TransactionType = TransactionType.EXPENSE,
    amount: str = "-1000",
    linked: str | None = None,
    parent: str | None = None,
    category: str | None = "食費",
) -> TransactionRead:
    return TransactionRead(
        id=1,
        account_id=1,
        account_name="普通預金A",
        transaction_date=date(2026, 1, 5),
        type=type_,
        amount=Decimal(amount),
        category_id=None if category is None else 3,
        category_name=category,
        parent_category_name=parent,
        memo="メモ",
        status=TransactionStatus.CONFIRMED,
        linked_transaction_id=2 if linked else None,
        linked_account_id=2 if linked else None,
        linked_account_name=linked,
        created_at=NOW,
        updated_at=NOW,
    )


def _cat(
    id_: int, name: str, type_: CategoryType, parent: int | None = None, active: bool = True
) -> CategoryRead:
    return CategoryRead(id_, name, type_, parent, id_, active, NOW, NOW)


def test_register_is_callable() -> None:
    assert callable(view.register_transaction_page)


def test_build_search_criteria_empty_values() -> None:
    c = view.build_search_criteria(start_date="", end_date=None, type_value="", keyword="  ")
    assert c.start_date is None and c.end_date is None
    assert c.type is None and c.keyword is None and c.page == 1 and c.page_size == 50


def test_build_search_criteria_full() -> None:
    c = view.build_search_criteria(
        account_id=2,
        start_date="2026-01-01",
        end_date="2026-01-31",
        type_value="EXPENSE",
        category_id=5,
        keyword=" 食 ",
        page=3,
    )
    assert c.account_id == 2 and c.start_date == date(2026, 1, 1)
    assert c.end_date == date(2026, 1, 31) and c.type is TransactionType.EXPENSE
    assert c.category_id == 5 and c.keyword == "食" and c.page == 3


def test_build_search_criteria_transfer_ignores_category() -> None:
    assert view.build_search_criteria(type_value="TRANSFER", category_id=5).category_id is None


def test_build_search_criteria_invalid() -> None:
    with pytest.raises(ValidationError):
        view.build_search_criteria(start_date="2026/01/01")
    with pytest.raises(ValidationError):
        view.build_search_criteria(type_value="XXX")


def test_format_category() -> None:
    assert view.format_category("食費", "外食") == "食費 > 外食"
    assert view.format_category(None, "食費") == "食費"
    assert view.format_category(None, None) == ""


def test_format_signed_amount() -> None:
    assert view.format_signed_amount(Decimal("1234.5")) == "+1,234.50"
    assert view.format_signed_amount(Decimal("-1000")) == "-1,000.00"


def test_transfer_display() -> None:
    out = _item(type_=TransactionType.TRANSFER, linked="普通預金B", category=None)
    inn = _item(type_=TransactionType.TRANSFER, amount="500", linked="普通預金B", category=None)
    assert view.format_account_cell(out) == "普通預金A (→ 普通預金B)"
    assert view.format_account_cell(inn) == "普通預金A (← 普通預金B)"
    assert view.format_type_cell(out) == "振替(出金)"
    assert view.format_type_cell(inn) == "振替(入金)"
    assert view.format_account_cell(_item()) == "普通預金A"


def test_to_table_row() -> None:
    row = view.to_table_row(_item(parent="食費", category="外食"))
    assert row["date"] == "2026-01-05" and row["category"] == "食費 > 外食"
    assert row["amount"] == "-1,000.00" and row["status"] == "確定" and row["type"] == "支出"


def test_category_filter_options() -> None:
    cats = [
        _cat(1, "食費", CategoryType.EXPENSE),
        _cat(2, "外食", CategoryType.EXPENSE, parent=1, active=False),
        _cat(3, "給与", CategoryType.INCOME),
    ]
    assert view.build_category_filter_options(cats, "EXPENSE") == {
        1: "食費",
        2: "食費 > 外食（無効）",
    }
    assert view.build_category_filter_options(cats, "TRANSFER") == {}
    all_options = view.build_category_filter_options(cats, "")
    assert all_options[3] == "[収入] 給与" and all_options[1] == "[支出] 食費"


def _values(type_: TransactionType, **kwargs: object) -> TransactionFormValues:
    return TransactionFormValues(type=type_, **kwargs)  # type: ignore[arg-type]


def _transfer_item(amount: str, account_id: int, linked_id: int) -> TransactionRead:
    return replace(
        _item(type_=TransactionType.TRANSFER, amount=amount, linked="相手口座", category=None),
        account_id=account_id,
        linked_account_id=linked_id,
    )


def test_decide_save_action() -> None:
    expense = _item()
    transfer = _item(type_=TransactionType.TRANSFER, amount="-500", linked="B", category=None)
    decide = view.decide_save_action
    assert decide(None, _values(TransactionType.EXPENSE)) is view.SaveAction.CREATE_NORMAL
    assert decide(None, _values(TransactionType.INCOME)) is view.SaveAction.CREATE_NORMAL
    assert decide(None, _values(TransactionType.TRANSFER)) is view.SaveAction.CREATE_TRANSFER
    assert decide(expense, _values(TransactionType.EXPENSE)) is view.SaveAction.UPDATE_NORMAL
    assert decide(expense, _values(TransactionType.INCOME)) is view.SaveAction.UPDATE_NORMAL
    assert decide(transfer, _values(TransactionType.TRANSFER)) is view.SaveAction.UPDATE_TRANSFER
    assert decide(expense, _values(TransactionType.TRANSFER)) is view.SaveAction.CONVERT_TO_TRANSFER
    assert decide(transfer, _values(TransactionType.INCOME)) is view.SaveAction.CONVERT_TO_NORMAL
    assert decide(transfer, _values(TransactionType.EXPENSE)) is view.SaveAction.CONVERT_TO_NORMAL


def test_requires_conversion_confirm() -> None:
    assert view.requires_conversion_confirm(view.SaveAction.CONVERT_TO_TRANSFER)
    assert view.requires_conversion_confirm(view.SaveAction.CONVERT_TO_NORMAL)
    assert not view.requires_conversion_confirm(view.SaveAction.UPDATE_NORMAL)
    assert not view.requires_conversion_confirm(view.SaveAction.CREATE_TRANSFER)


def test_values_on_type_change_from_outgoing_side() -> None:
    original = _transfer_item("-500", account_id=1, linked_id=2)
    current = values_from_transaction(original)
    out = view.values_on_type_change(original, current, TransactionType.EXPENSE)
    assert out is not None
    assert out.type is TransactionType.EXPENSE and out.account_id == 1
    assert out.to_account_id is None and out.category_id is None
    assert out.amount == Decimal("500")
    assert to_transaction_create(out).amount == Decimal("-500")


def test_values_on_type_change_from_incoming_side() -> None:
    original = _transfer_item("500", account_id=2, linked_id=1)
    current = values_from_transaction(original)
    assert current.account_id == 1 and current.to_account_id == 2
    inc = view.values_on_type_change(original, current, TransactionType.INCOME)
    assert inc is not None and inc.account_id == 2 and inc.type is TransactionType.INCOME
    assert to_transaction_create(inc).amount == Decimal("500")
    back = view.values_on_type_change(original, inc, TransactionType.TRANSFER)
    assert back is not None
    assert back.account_id == 1 and back.to_account_id == 2


def test_values_on_type_change_not_applicable() -> None:
    expense = _item()
    current = values_from_transaction(expense)
    assert view.values_on_type_change(expense, current, TransactionType.TRANSFER) is None
    assert view.values_on_type_change(None, current, TransactionType.INCOME) is None


def test_summarize_page() -> None:
    items = tuple(_item() for _ in range(2))
    page = TransactionPage(items=items, total_count=52, page=2, page_size=50, total_pages=2)
    assert "全 52 件中 51〜52 件" in view.summarize_page(page)
    empty = TransactionPage(items=(), total_count=0, page=1, page_size=50, total_pages=0)
    assert view.summarize_page(empty) == "該当する明細はありません。"
