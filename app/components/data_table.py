"""一覧表示コンポーネント。空、読み込み中、エラー、正常の4状態を区別して表示する。"""

from __future__ import annotations

import inspect
import math
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from typing import Any

from nicegui import ui

from app.components.notification import error_message, notify_exception
from app.exceptions import ApplicationError

DEFAULT_PAGE_SIZE = 50
ACTIONS_COLUMN = "_actions"

RowCallback = Callable[[Mapping[str, Any]], Awaitable[None] | None]


class TableState(StrEnum):
    LOADING = "loading"
    ERROR = "error"
    EMPTY = "empty"
    READY = "ready"


def resolve_table_state(*, loading: bool, error: str | None, row_count: int) -> TableState:
    """表示状態を決める。優先順位は読み込み中、エラー、空、正常。"""
    if loading:
        return TableState.LOADING
    if error:
        return TableState.ERROR
    if row_count <= 0:
        return TableState.EMPTY
    return TableState.READY


def page_count(total: int, page_size: int) -> int:
    """総件数とページサイズから総ページ数を返す。0件でも1ページとする。"""
    if page_size <= 0:
        raise ValueError("page_size は1以上を指定してください。")
    return max(1, math.ceil(max(total, 0) / page_size))


def limit_rows[T](rows: Sequence[T], max_rows: int | None) -> tuple[list[T], bool]:
    """表示件数を max_rows に制限する。戻り値は (表示行, 切り詰めたか)。"""
    if max_rows is None:
        return list(rows), False
    if max_rows < 0:
        raise ValueError("max_rows は0以上を指定してください。")
    return list(rows[:max_rows]), len(rows) > max_rows


def format_cell(value: object) -> str:
    """セル表示用に文字列化する。金額はDecimalのまま桁区切りにする。"""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "はい" if value else "いいえ"
    if isinstance(value, Decimal):
        return f"{value:,.2f}"
    return str(value)


@dataclass(frozen=True, slots=True)
class TableColumn:
    key: str
    label: str
    align: str = "left"


@dataclass(frozen=True, slots=True)
class RowAction:
    name: str
    label: str
    on_click: RowCallback
    icon: str | None = None
    danger: bool = False


class DataTable:
    """状態付きの一覧。set_loading / set_error / set_rows で表示を切り替える。"""

    def __init__(
        self,
        columns: Sequence[TableColumn],
        *,
        row_key: str = "id",
        actions: Sequence[RowAction] = (),
        page_size: int | None = DEFAULT_PAGE_SIZE,
        max_rows: int | None = None,
        empty_message: str = "データがありません。",
        loading_message: str = "読み込み中です。",
    ) -> None:
        if page_size is not None and page_size <= 0:
            raise ValueError("page_size は1以上を指定してください。")
        self._columns = list(columns)
        self._row_key = row_key
        self._actions = {a.name: a for a in actions}
        self._page_size = page_size
        self._max_rows = max_rows
        self._empty_message = empty_message
        self._loading_message = loading_message
        self._rows: list[dict[str, Any]] = []
        self._loading = False
        self._error: str | None = None
        self._truncated = False
        self._total = 0

        with ui.column().classes("w-full gap-2") as self.container:
            self._status = ui.label("").classes("text-sm text-slate-600")
            self._spinner = ui.spinner(size="md")
            self._table = self._build_table()
            self._note = ui.label("").classes("text-xs text-slate-500")
        self._render()

    def _build_table(self) -> ui.table:
        cols: list[dict[str, Any]] = [
            {"name": c.key, "label": c.label, "field": c.key, "align": c.align}
            for c in self._columns
        ]
        if self._actions:
            cols.append(
                {"name": ACTIONS_COLUMN, "label": "操作", "field": ACTIONS_COLUMN, "align": "right"}
            )
        pagination = {"rowsPerPage": self._page_size} if self._page_size else {"rowsPerPage": 0}
        table = ui.table(
            columns=cols, rows=[], row_key=self._row_key, pagination=pagination
        ).classes("w-full")
        if self._actions:
            table.add_slot(
                f"body-cell-{ACTIONS_COLUMN}",
                r"""
                <q-td :props="props" class="text-right">
                  <q-btn v-for="a in props.row._actions" :key="a.name" flat dense size="sm"
                    :icon="a.icon" :label="a.icon ? undefined : a.label"
                    :color="a.danger ? 'negative' : 'primary'"
                    @click="() => $parent.$emit('row_action',
                      {name: a.name, key: props.row[__KEY__]})">
                    <q-tooltip>{{ a.label }}</q-tooltip>
                  </q-btn>
                </q-td>
                """.replace("__KEY__", repr(self._row_key)),
            )
            table.on("row_action", self._handle_action)
        return table

    async def _handle_action(self, event: Any) -> None:
        args = event.args
        action = self._actions.get(args.get("name"))
        if action is None:
            return
        row = next((r for r in self._rows if r.get(self._row_key) == args.get("key")), None)
        if row is None:
            return
        try:
            result = action.on_click(row)
            if inspect.isawaitable(result):
                await result
        except ApplicationError as exc:
            notify_exception(exc)

    def set_loading(self, loading: bool = True) -> None:
        self._loading = loading
        self._render()

    def set_error(self, exc: Exception) -> None:
        """エラー状態にする。文言は error_message で利用者向けに変換する。"""
        self._error = error_message(exc)
        self._loading = False
        self._render()

    def set_rows(self, rows: Sequence[Mapping[str, Any]]) -> None:
        """正常取得した行を設定し、読み込み中とエラーを解除する。"""
        limited, self._truncated = limit_rows(list(rows), self._max_rows)
        total = len(rows)
        self._total = total
        self._rows = [dict(r) for r in limited]
        self._loading = False
        self._error = None
        self._render()

    @property
    def state(self) -> TableState:
        return resolve_table_state(
            loading=self._loading, error=self._error, row_count=len(self._rows)
        )

    def _display_row(self, row: Mapping[str, Any]) -> dict[str, Any]:
        shown: dict[str, Any] = {c.key: format_cell(row.get(c.key)) for c in self._columns}
        shown[self._row_key] = row.get(self._row_key)
        shown[ACTIONS_COLUMN] = [
            {"name": a.name, "label": a.label, "icon": a.icon, "danger": a.danger}
            for a in self._actions.values()
        ]
        return shown

    def _render(self) -> None:
        state = self.state
        self._spinner.set_visibility(state is TableState.LOADING)
        self._table.set_visibility(state is TableState.READY)
        message = {
            TableState.LOADING: self._loading_message,
            TableState.ERROR: self._error or "",
            TableState.EMPTY: self._empty_message,
            TableState.READY: "",
        }[state]
        self._status.set_text(message)
        self._status.set_visibility(bool(message))
        self._status.classes(
            replace="text-sm " + ("text-red-600" if state is TableState.ERROR else "text-slate-600")
        )
        self._table.rows = [self._display_row(r) for r in self._rows]
        self._table.update()
        note = (
            f"全 {self._total} 件中 {len(self._rows)} 件を表示しています。"
            if self._truncated
            else ""
        )
        self._note.set_text(note)
        self._note.set_visibility(bool(note))
