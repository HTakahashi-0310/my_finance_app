from decimal import Decimal

import pytest

from app.components.data_table import (
    TableState,
    format_cell,
    limit_rows,
    page_count,
    resolve_table_state,
)


def test_state_ready_empty() -> None:
    assert resolve_table_state(loading=False, error=None, row_count=3) is TableState.READY
    assert resolve_table_state(loading=False, error=None, row_count=1) is TableState.READY
    assert resolve_table_state(loading=False, error=None, row_count=0) is TableState.EMPTY


def test_state_priority() -> None:
    assert resolve_table_state(loading=True, error="x", row_count=5) is TableState.LOADING
    assert resolve_table_state(loading=False, error="x", row_count=5) is TableState.ERROR
    assert resolve_table_state(loading=False, error="", row_count=0) is TableState.EMPTY


def test_state_negative_count_is_empty() -> None:
    assert resolve_table_state(loading=False, error=None, row_count=-1) is TableState.EMPTY


def test_page_count_boundaries() -> None:
    assert page_count(0, 50) == 1
    assert page_count(50, 50) == 1
    assert page_count(51, 50) == 2
    with pytest.raises(ValueError):
        page_count(1, 0)


def test_limit_rows() -> None:
    assert limit_rows([1, 2, 3], None) == ([1, 2, 3], False)
    assert limit_rows([1, 2, 3], 3) == ([1, 2, 3], False)
    assert limit_rows([1, 2, 3], 2) == ([1, 2], True)
    assert limit_rows([1], 0) == ([], True)
    with pytest.raises(ValueError):
        limit_rows([1], -1)


def test_format_cell() -> None:
    assert format_cell(None) == ""
    assert format_cell(Decimal("-1234567.5")) == "-1,234,567.50"
    assert format_cell(True) == "はい"
    assert format_cell("a") == "a"
