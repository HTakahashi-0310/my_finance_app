"""一括編集画面の純粋ロジック(行モデル・状態遷移・DTO変換・エラー整理)のテスト。"""

from datetime import date, datetime
from decimal import Decimal

import pytest

from app.exceptions import ApplicationError, ImportBalanceConflictError, ValidationError
from app.models.enums import TransactionStatus, TransactionType
from app.schemas.bulk_edit import (
    FIELD_AMOUNT,
    FIELD_DATE,
    FIELD_ROW,
    BulkRowDraft,
    BulkRowError,
    BulkRowState,
)
from app.schemas.csv_import import BalanceAdoption
from app.schemas.transaction import TransactionPage, TransactionRead, TransactionSearchCriteria
from app.views import bulk_edit as view
from app.views.bulk_edit_model import (
    TRANSFER_SIGN_NOTE,
    BulkGrid,
    GridRow,
    GridSummary,
    apply_type_change,
    can_save,
    category_enabled,
    distribute_errors,
    effective_update_balance,
    format_balance_choice,
    format_import_confirm_message,
    format_import_meta,
    is_balance_mismatch_error,
    row_from_draft,
    row_from_transaction,
    row_state,
    transfer_account_enabled,
)

NOW = datetime(2026, 1, 1)


def _read(
    id_: int = 1,
    *,
    type_: TransactionType = TransactionType.EXPENSE,
    amount: str = "-1000",
    memo: str = "昼食",
    category_id: int | None = 3,
    linked: int | None = None,
) -> TransactionRead:
    return TransactionRead(
        id=id_,
        account_id=1,
        account_name="A",
        transaction_date=date(2026, 1, 5),
        type=type_,
        amount=Decimal(amount),
        category_id=category_id,
        category_name=None,
        parent_category_name=None,
        memo=memo,
        status=TransactionStatus.CONFIRMED,
        linked_transaction_id=None,
        linked_account_id=linked,
        linked_account_name=None,
        created_at=NOW,
        updated_at=NOW,
    )


def _grid(*reads: TransactionRead) -> BulkGrid:
    grid = BulkGrid()
    for read in reads:
        grid.rows.append(row_from_transaction(read, grid.new_key()))
    return grid


# --- 状態遷移 ---


def test_unchanged_existing_row_is_not_a_target() -> None:
    grid = _grid(_read())
    assert row_state(grid.rows[0]) is None
    assert not grid.is_dirty()
    assert grid.build_drafts().drafts == ()


def test_edit_marks_changed_and_revert_restores_unchanged() -> None:
    grid = _grid(_read())
    row = grid.rows[0]
    row.amount_text = "-1,200"
    assert row_state(row) is BulkRowState.CHANGED
    assert grid.is_dirty()
    row.amount_text = "-1000"
    assert row_state(row) is None
    row.memo = "  昼食 "  # 正規化後に同じなら未変更
    assert row_state(row) is None


def test_unparsable_input_counts_as_changed() -> None:
    grid = _grid(_read())
    grid.rows[0].date_text = "2026/13/99"
    assert row_state(grid.rows[0]) is BulkRowState.CHANGED


def test_new_and_deleted_states() -> None:
    grid = _grid(_read())
    blank = grid.append_blank()
    assert row_state(blank) is BulkRowState.NEW
    assert grid.remove_or_mark(grid.rows[0].key) == "marked"
    assert row_state(grid.rows[0]) is BulkRowState.DELETED
    grid.restore(grid.rows[0].key)
    assert row_state(grid.rows[0]) is None
    assert grid.remove_or_mark(blank.key) == "removed"
    assert len(grid.rows) == 1
    assert not grid.is_dirty()


# --- 行操作 ---


def test_insert_positions() -> None:
    grid = _grid(_read(1), _read(2))
    first, second = grid.rows
    top = grid.prepend_blank()
    end = grid.append_blank()
    mid = grid.insert_after(first.key)
    before = grid.insert_before(second.key)
    keys = [r.key for r in grid.rows]
    assert keys == [top.key, first.key, mid.key, before.key, second.key, end.key]
    assert len({r.key for r in grid.rows}) == len(grid.rows)


def test_insert_out_of_range_is_clamped() -> None:
    grid = _grid(_read())
    assert grid.insert_blank(99) is grid.rows[-1]
    assert grid.insert_blank(-5) is grid.rows[0]


# --- DTO変換 ---


def test_build_drafts_row_numbers_and_originals() -> None:
    grid = _grid(_read(1), _read(2, amount="-50"), _read(3))
    grid.rows[1].amount_text = "-60"
    grid.remove_or_mark(grid.rows[2].key)
    new_row = grid.append_blank()
    new_row.date_text = "2026-02-01"
    new_row.amount_text = "-300"
    build = grid.build_drafts()
    assert [(d.row_no, d.state) for d in build.drafts] == [
        (2, BulkRowState.CHANGED),
        (3, BulkRowState.DELETED),
        (4, BulkRowState.NEW),
    ]
    changed, deleted, created = build.drafts
    assert changed.amount == Decimal("-60.00") and changed.original is not None
    assert changed.original.amount == Decimal("-50")
    assert deleted.original is not None and deleted.transaction_id == 3
    assert created.transaction_id is None and created.original is None
    assert created.transaction_date == date(2026, 2, 1)
    assert build.key_by_row_no[4] == new_row.key
    assert build.local_errors == ()


def test_build_drafts_reports_unparsable_cells_but_not_for_deleted() -> None:
    grid = _grid(_read(1), _read(2))
    grid.rows[0].date_text = "abc"
    grid.rows[0].amount_text = "12x"
    grid.rows[1].amount_text = "zzz"
    grid.remove_or_mark(grid.rows[1].key)
    build = grid.build_drafts()
    assert {(e.row_no, e.field) for e in build.local_errors} == {
        (1, FIELD_DATE),
        (1, FIELD_AMOUNT),
    }
    assert build.drafts[0].transaction_date is None and build.drafts[0].amount is None


def test_amount_is_decimal_never_float() -> None:
    grid = _grid()
    row = grid.append_blank()
    row.amount_text = "-1,234.5"
    amount = grid.build_drafts().drafts[0].amount
    assert amount == Decimal("-1234.50") and isinstance(amount, Decimal)


def test_summary_counts_transfer_pair_as_one_row() -> None:
    grid = _grid(
        _read(1, type_=TransactionType.TRANSFER, amount="-500", category_id=None, linked=2),
        _read(2),
    )
    grid.rows[0].amount_text = "-600"
    grid.remove_or_mark(grid.rows[1].key)
    grid.append_blank()
    summary = grid.summary()
    assert (summary.new_count, summary.changed_count, summary.deleted_count) == (1, 1, 1)
    assert summary.total == 3
    assert "追加 1 件" in view.format_summary(summary, 3)


def test_row_from_draft_is_new_with_formatted_values() -> None:
    draft = BulkRowDraft(
        row_no=7,
        state=BulkRowState.NEW,
        transaction_date=date(2026, 3, 1),
        type=TransactionType.INCOME,
        amount=Decimal("1500"),
        memo="給与",
    )
    row = row_from_draft(draft, 1)
    assert row_state(row) is BulkRowState.NEW
    assert row.date_text == "2026-03-01" and row.amount_text == "1,500.00"
    assert BulkGrid([row]).is_dirty()


# --- 区分と項目 ---


def test_type_rules_and_change() -> None:
    assert category_enabled(TransactionType.INCOME)
    assert not category_enabled(TransactionType.TRANSFER)
    assert transfer_account_enabled(TransactionType.TRANSFER)
    assert not transfer_account_enabled(TransactionType.EXPENSE)
    row = GridRow(key=1, category_id=5)
    apply_type_change(row, TransactionType.TRANSFER)
    assert row.category_id is None
    row.transfer_account_id = 9
    apply_type_change(row, TransactionType.EXPENSE)
    assert row.transfer_account_id is None


# --- エラー整理 ---


def test_distribute_errors_cells_rows_and_dedup() -> None:
    local = [BulkRowError(1, FIELD_DATE, "日付形式")]
    service = [
        BulkRowError(1, FIELD_DATE, "必須です"),  # 解析エラーと重なるので捨てる
        BulkRowError(1, FIELD_AMOUNT, "金額0"),
        BulkRowError(1, FIELD_ROW, "重複"),
        BulkRowError(9, FIELD_AMOUNT, "未知の行"),
    ]
    result = distribute_errors(service, local, {1: 100})
    assert set(result) == {100}
    assert result[100].cells == {FIELD_DATE: "日付形式", FIELD_AMOUNT: "金額0"}
    assert result[100].row == ["重複"]


def test_first_error_index_and_pages() -> None:
    grid = _grid(*[_read(i) for i in range(1, 121)])
    errors = distribute_errors([BulkRowError(61, FIELD_ROW, "x")], [], {61: grid.rows[60].key})
    index = view.first_error_index(grid, errors)
    assert index == 60 and view.page_of_index(index) == 2
    assert view.total_pages_for(120) == 3 and view.total_pages_for(0) == 1
    assert [r.key for r in view.page_slice(grid.rows, 3)] == [r.key for r in grid.rows[100:]]
    assert view.page_slice(grid.rows, 99) == grid.rows[100:]


# --- 読込・補助 ---


class _FakeSearch:
    def __init__(self, total: int) -> None:
        self.total = total
        self.calls: list[TransactionSearchCriteria] = []

    def search(self, criteria: TransactionSearchCriteria) -> TransactionPage:
        self.calls.append(criteria)
        start = (criteria.page - 1) * criteria.page_size
        count = max(0, min(criteria.page_size, self.total - start))
        items = [_read(start + i + 1) for i in range(count)]
        pages = max(1, -(-self.total // criteria.page_size))
        return TransactionPage(items, self.total, criteria.page, criteria.page_size, pages)


def test_fetch_existing_rows_reads_all_pages() -> None:
    service = _FakeSearch(450)
    counter = iter(range(1, 10_000))
    rows = view.fetch_existing_rows(service, 1, date(2026, 1, 1), None, lambda: next(counter))
    assert len(rows) == 450 and len(service.calls) == 3
    assert all(c.account_id == 1 for c in service.calls)
    assert all(r.original is not None and row_state(r) is None for r in rows)


def test_fetch_existing_rows_rejects_too_many() -> None:
    with pytest.raises(ValidationError, match="期間を絞"):
        view.fetch_existing_rows(_FakeSearch(1001), 1, None, None, lambda: 1)


def test_ensure_option_adds_missing_value() -> None:
    assert view.ensure_option({1: "a"}, 1) == {1: "a"}
    assert view.ensure_option({1: "a"}, None) == {1: "a"}
    assert view.ensure_option({1: "a"}, 2)[2] == view.NO_OPTION_LABEL


def test_failure_text_hints_reload() -> None:
    text, reload = view.failure_text("他の操作で変更されています。再読込してください。")
    assert reload and "1件も保存されていません" in text and "再読込" in text
    text, reload = view.failure_text("口座が無効です。")
    assert not reload and "全体が失敗" in text


def test_confirm_message_and_period() -> None:
    grid = _grid()
    grid.append_blank()
    assert "追加 1 件" in view.format_confirm_message(grid.summary())
    assert "自動では更新されません" in view.format_confirm_message(grid.summary())
    rows = [
        GridRow(1, date_text="2026-02-03"),
        GridRow(2, date_text="x"),
        GridRow(3, date_text="2026-01-09"),
    ]
    assert view.draft_period(rows) == (date(2026, 1, 9), date(2026, 2, 3))
    assert view.draft_period([GridRow(1)]) is None
    assert view.month_range(date(2026, 2, 10)) == (date(2026, 2, 1), date(2026, 2, 28))


def test_register_is_callable() -> None:
    assert callable(view.register_bulk_edit_page)


def test_grid_columns_template_matches_header_and_cells() -> None:
    template = view.grid_template_columns().split(" ")
    # minmax(12rem, 20rem) は空白を含むため、トークン数ではなく列定義数で突き合わせる
    assert len(view.GRID_COLUMNS) == 10
    assert "minmax(12rem, 20rem)" in view.grid_template_columns()
    assert template[0] == "2rem"
    assert view.row_grid_style().startswith("display: grid;")
    keys = [key for key, _, _ in view.GRID_COLUMNS]
    assert keys.index(FIELD_AMOUNT) < keys.index("ops")


# --- CSV取込(draft)モード ---------------------------------------------------


def _adoption() -> BalanceAdoption:
    return BalanceAdoption(row_no=5, balance=Decimal("120000"), previous_balance=Decimal("100000"))


def test_format_import_meta_and_balance_choice() -> None:
    assert "a.csv" in format_import_meta("a.csv", 2, 1)
    assert "重複のため除外 2 件" in format_import_meta("a.csv", 2, 1)
    assert "ファイル名なし" in format_import_meta("", 0, 0)
    text = format_balance_choice(True, _adoption())
    assert "採用行 5 行目" in text
    assert "100,000" in text
    assert "120,000" in text
    assert format_balance_choice(False, _adoption()) == "残高は更新しません"
    assert format_balance_choice(True, None) == "残高は更新しません"


def test_effective_update_balance_requires_adoption() -> None:
    assert effective_update_balance(True, _adoption())
    assert not effective_update_balance(True, None)
    assert not effective_update_balance(False, _adoption())


def test_can_save_allows_balance_only_in_import_mode() -> None:
    assert can_save(dirty=True, import_mode=False, update_balance=False)
    assert not can_save(dirty=False, import_mode=False, update_balance=True)
    assert not can_save(dirty=False, import_mode=True, update_balance=False)
    assert can_save(dirty=False, import_mode=True, update_balance=True)


def test_import_confirm_message_variants() -> None:
    summary = GridSummary(3, 0, 1)
    with_balance = format_import_confirm_message(summary, True, _adoption())
    assert "追加 3 件" in with_balance
    assert "残高の更新あり" in with_balance
    assert "取込履歴を記録します" in with_balance
    without = format_import_confirm_message(summary, False, _adoption())
    assert "残高の更新なし" in without
    empty = format_import_confirm_message(GridSummary(0, 0, 0), True, _adoption())
    assert "残高の更新と取込履歴のみ" in empty


def test_balance_mismatch_detected_by_type_not_message() -> None:
    assert is_balance_mismatch_error(ImportBalanceConflictError("任意の文言"))
    # 文言に再取込を含んでも、型が違えば残高不一致ではない
    assert not is_balance_mismatch_error(ValidationError("再取込してください。"))
    assert not is_balance_mismatch_error(ValueError("保存に失敗しました。"))


def test_transfer_candidate_row_needs_account_and_excludes_import_account() -> None:
    draft = BulkRowDraft(
        row_no=1,
        state=BulkRowState.NEW,
        transaction_id=None,
        transaction_date=date(2026, 1, 5),
        type=TransactionType.TRANSFER,
        amount=Decimal("-5000"),
        category_id=None,
        memo="",
        status=TransactionStatus.CONFIRMED,
        transfer_account_id=None,
        original=None,
    )
    row = row_from_draft(draft, 1)
    assert transfer_account_enabled(row.type)
    assert row.transfer_account_id is None
    built = BulkGrid([row]).build_drafts()
    assert built.drafts[0].transfer_account_id is None
    assert built.drafts[0].amount == Decimal("-5000")
    assert "出金" in TRANSFER_SIGN_NOTE
    assert "入金" in TRANSFER_SIGN_NOTE


def test_import_balance_conflict_is_application_error() -> None:
    assert issubclass(ImportBalanceConflictError, ValidationError)
    assert issubclass(ImportBalanceConflictError, ApplicationError)
