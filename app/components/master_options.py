"""マスタ(口座種・名義など)の選択肢を作る純粋関数。NiceGUIに依存しない。"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Protocol

INACTIVE_SUFFIX = "（無効）"


class MasterItem(Protocol):
    """選択肢の元になるマスタ。口座種・名義のRead DTOが満たす。"""

    @property
    def id(self) -> int: ...
    @property
    def name(self) -> str: ...
    @property
    def display_order(self) -> int: ...
    @property
    def is_active(self) -> bool: ...


def build_master_options(
    items: Iterable[MasterItem],
    *,
    current_id: int | None = None,
) -> dict[int, str]:
    """有効なマスタと、編集中の現在値(無効でも)を表示順の選択肢にする。

    現在値が無効な場合は名前に「（無効）」を付ける。
    新たに選べるのは有効なものだけ。現在値の無効マスタは選択肢に残すのみ。
    """
    selected = [item for item in items if item.is_active or item.id == current_id]
    selected.sort(key=lambda item: (item.display_order, item.name, item.id))
    return {
        item.id: item.name if item.is_active else f"{item.name}{INACTIVE_SUFFIX}"
        for item in selected
    }
