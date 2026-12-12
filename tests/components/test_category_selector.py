from datetime import datetime

from app.components.category_selector import (
    INACTIVE_SUFFIX,
    MAX_DEPTH,
    build_category_options,
)
from app.models.enums import CategoryType, TransactionType
from app.schemas.master import CategoryRead

_NOW = datetime(2026, 1, 1)
EXP = CategoryType.EXPENSE
INC = CategoryType.INCOME


def _cat(
    id_: int,
    name: str,
    type_: CategoryType = EXP,
    *,
    parent: int | None = None,
    order: int = 0,
    active: bool = True,
) -> CategoryRead:
    return CategoryRead(
        id=id_,
        name=name,
        type=type_,
        parent_id=parent,
        display_order=order,
        is_active=active,
        created_at=_NOW,
        updated_at=_NOW,
    )


def test_filters_by_type() -> None:
    cats = [_cat(1, "食費"), _cat(2, "給与", INC)]
    assert list(build_category_options(cats, TransactionType.EXPENSE)) == [1]
    assert list(build_category_options(cats, TransactionType.INCOME)) == [2]
    assert list(build_category_options(cats, "EXPENSE")) == [1]


def test_transfer_and_none_are_empty() -> None:
    cats = [_cat(1, "食費"), _cat(2, "給与", INC)]
    assert build_category_options(cats, TransactionType.TRANSFER) == {}
    assert build_category_options(cats, None) == {}


def test_inactive_excluded() -> None:
    cats = [_cat(1, "a"), _cat(2, "b", active=False)]
    assert list(build_category_options(cats, TransactionType.EXPENSE)) == [1]


def test_current_inactive_included_with_marker() -> None:
    cats = [_cat(1, "a"), _cat(2, "b", active=False), _cat(3, "c", active=False)]
    options = build_category_options(cats, TransactionType.EXPENSE, current_category_id=2)
    assert list(options) == [1, 2]
    assert options[2] == "b" + INACTIVE_SUFFIX


def test_current_of_other_type_not_included() -> None:
    cats = [_cat(1, "a"), _cat(2, "給与", INC, active=False)]
    options = build_category_options(cats, TransactionType.EXPENSE, current_category_id=2)
    assert list(options) == [1]


def test_two_level_label() -> None:
    cats = [_cat(1, "食費"), _cat(2, "外食", parent=1)]
    options = build_category_options(cats, TransactionType.EXPENSE)
    assert options == {1: "食費", 2: "食費 > 外食"}


def test_three_level_label() -> None:
    cats = [_cat(1, "A"), _cat(2, "B", parent=1), _cat(3, "C", parent=2)]
    options = build_category_options(cats, TransactionType.EXPENSE)
    assert options[3] == "A > B > C"


def test_parent_inactive_child_active_keeps_child_with_parent_name() -> None:
    cats = [_cat(1, "食費", active=False), _cat(2, "外食", parent=1)]
    options = build_category_options(cats, TransactionType.EXPENSE)
    assert options == {2: "食費 > 外食"}


def test_hierarchy_order_by_parent_then_child_display_order() -> None:
    cats = [
        _cat(1, "B親", order=2),
        _cat(2, "A親", order=1),
        _cat(3, "子2", parent=2, order=2),
        _cat(4, "子1", parent=2, order=1),
        _cat(5, "B子", parent=1, order=1),
    ]
    options = build_category_options(cats, TransactionType.EXPENSE)
    assert list(options) == [2, 4, 3, 1, 5]


def test_order_ties_by_name_then_id() -> None:
    cats = [_cat(3, "b"), _cat(2, "a"), _cat(1, "a")]
    assert list(build_category_options(cats, TransactionType.EXPENSE)) == [1, 2, 3]


def test_empty_list() -> None:
    assert build_category_options([], TransactionType.EXPENSE) == {}


def test_cycle_does_not_loop() -> None:
    cats = [_cat(1, "a", parent=2), _cat(2, "b", parent=1)]
    options = build_category_options(cats, TransactionType.EXPENSE)
    assert set(options) == {1, 2}


def test_depth_is_limited() -> None:
    cats = [_cat(1, "n1")]
    for i in range(2, MAX_DEPTH + 6):
        cats.append(_cat(i, f"n{i}", parent=i - 1))
    options = build_category_options(cats, TransactionType.EXPENSE)
    assert options[MAX_DEPTH + 5].count(" > ") == MAX_DEPTH - 1


def test_missing_parent_is_ignored() -> None:
    cats = [_cat(2, "子", parent=99)]
    assert build_category_options(cats, TransactionType.EXPENSE) == {2: "子"}
