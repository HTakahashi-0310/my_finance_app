"""build_master_options の単体テスト。"""

from __future__ import annotations

from dataclasses import dataclass

from app.components.master_options import build_master_options


@dataclass(frozen=True)
class _Item:
    id: int
    name: str
    display_order: int = 0
    is_active: bool = True


ITEMS = (
    _Item(1, "普通預金", 20, is_active=False),
    _Item(2, "証券", 10),
    _Item(3, "現金", 10),
    _Item(4, "定期", 30, is_active=False),
)


def test_only_active_when_current_is_none() -> None:
    assert build_master_options(ITEMS) == {3: "現金", 2: "証券"}
    assert list(build_master_options(ITEMS)) == [3, 2]


def test_inactive_current_is_included_with_suffix() -> None:
    options = build_master_options(ITEMS, current_id=1)
    assert options[1] == "普通預金（無効）"
    assert 4 not in options
    assert options[2] == "証券"


def test_active_current_has_no_suffix() -> None:
    assert build_master_options(ITEMS, current_id=2)[2] == "証券"


def test_order_is_display_order_then_name_then_id() -> None:
    # display_order 10: 現金(3) と 証券(2) は名前順、続いて 20 の無効現在値
    assert list(build_master_options(ITEMS, current_id=1)) == [3, 2, 1]


def test_unknown_current_id_is_ignored() -> None:
    assert set(build_master_options(ITEMS, current_id=999)) == {2, 3}


def test_empty_when_nothing_active_and_no_current() -> None:
    assert build_master_options((_Item(1, "a", is_active=False),)) == {}
