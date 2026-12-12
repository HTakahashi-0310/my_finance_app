"""CSV取込画面の純粋ロジックのテスト。"""

from datetime import date
from decimal import Decimal

from app.models.enums import TransactionType
from app.schemas.csv_import import (
    BalanceAdoption,
    CsvImportAnalysis,
    CsvImportRow,
    CsvImportRowStatus,
)
from app.views import csv_import as view  # noqa: F401  (import できること)
from app.views.csv_import_model import (
    ACCOUNT_REQUIRED_MESSAGE,
    FILTER_DUPLICATE,
    FILTER_ERROR,
    FILTER_IMPORTABLE,
    NO_BALANCE_MESSAGE,
    NOTHING_TO_IMPORT_MESSAGE,
    SKIPPED_NOTE,
    TRANSFER_NOTE,
    balance_lines,
    build_summary,
    can_proceed,
    control_state,
    filter_rows,
    resolve_update_balance,
    row_to_table_row,
    source_text,
    summary_text,
    table_rows,
    validate_selection,
)

S = CsvImportRowStatus


def _row(no: int, status: CsvImportRowStatus, **kw: object) -> CsvImportRow:
    reasons = () if status in {S.READY, S.TRANSFER_CANDIDATE} else ("理由",)
    return CsvImportRow(
        row_no=no,
        status=status,
        reasons=reasons,
        source_values=("a", "b"),
        **kw,  # type: ignore[arg-type]
    )


def _analysis(
    rows: tuple[CsvImportRow, ...], adoption: BalanceAdoption | None = None
) -> CsvImportAnalysis:
    return CsvImportAnalysis(
        account_id=1,
        csv_format_id=2,
        file_name="f.csv",
        headers=("日付", "金額"),
        rows=rows,
        balance_adoption=adoption,
    )


ADOPTION = BalanceAdoption(row_no=3, balance=Decimal("1500"), previous_balance=Decimal("1000"))
ALL_ROWS = (
    _row(2, S.READY),
    _row(3, S.TRANSFER_CANDIDATE),
    _row(4, S.DUPLICATE_EXISTING),
    _row(5, S.DUPLICATE_IN_FILE, duplicate_of_row_no=2),
    _row(6, S.ERROR),
)


def test_summary_counts_and_text() -> None:
    summary = build_summary(_analysis(ALL_ROWS))
    assert (summary.total, summary.ready, summary.transfer_candidate) == (5, 1, 1)
    assert (summary.duplicate, summary.error) == (2, 1)
    text = summary_text(summary)
    assert "全体 5件" in text and "重複 2件" in text and "エラー 1件" in text


def test_row_notes() -> None:
    analysis = _analysis(ALL_ROWS)
    notes = {r["row_no"]: r["note"] for r in table_rows(analysis, "all")}
    assert notes == {2: "", 3: TRANSFER_NOTE, 4: SKIPPED_NOTE, 5: SKIPPED_NOTE, 6: SKIPPED_NOTE}


def test_table_row_values_and_source_only_for_error() -> None:
    row = _row(
        2,
        S.READY,
        transaction_date=date(2026, 1, 5),
        transaction_type=TransactionType.EXPENSE,
        amount=Decimal("-1234.5"),
        memo="m",
        balance=Decimal("100"),
    )
    d = row_to_table_row(row, ("日付", "金額"))
    assert d["date"] == "2026-01-05"
    assert d["type"] == "支出"
    assert d["amount"] == "-1,234.50"
    assert d["balance"] == "100.00"
    assert d["source"] == ""
    err = row_to_table_row(_row(6, S.ERROR), ("日付", "金額"))
    assert err["source"] == "日付=a | 金額=b"
    assert err["reason"] == "理由"


def test_source_text_fills_missing_headers() -> None:
    assert source_text(("x",), ("1", "2")) == "x=1 | 列2=2"


def test_filters() -> None:
    analysis = _analysis(ALL_ROWS)
    assert [r.row_no for r in filter_rows(analysis, FILTER_IMPORTABLE)] == [2, 3]
    assert [r.row_no for r in filter_rows(analysis, FILTER_DUPLICATE)] == [4, 5]
    assert [r.row_no for r in filter_rows(analysis, FILTER_ERROR)] == [6]
    assert len(filter_rows(analysis, "unknown")) == 5


def test_balance_lines() -> None:
    assert balance_lines(None) == [NO_BALANCE_MESSAGE]
    lines = balance_lines(ADOPTION)
    assert "3行目" in lines[0]
    assert "1,000.00" in lines[1] and "1,500.00" in lines[2]


def test_can_proceed() -> None:
    assert can_proceed(None, False) == (False, "")
    ok_rows = _analysis(ALL_ROWS)
    assert can_proceed(ok_rows, False) == (True, "")
    none_rows = _analysis((_row(4, S.DUPLICATE_EXISTING), _row(6, S.ERROR)))
    assert can_proceed(none_rows, False) == (False, NOTHING_TO_IMPORT_MESSAGE)
    # 残高採用候補がなければ、更新指定でも進めない
    assert can_proceed(none_rows, True) == (False, NOTHING_TO_IMPORT_MESSAGE)
    with_balance = _analysis((_row(4, S.DUPLICATE_EXISTING),), ADOPTION)
    assert can_proceed(with_balance, True) == (True, "")
    assert can_proceed(with_balance, False) == (False, NOTHING_TO_IMPORT_MESSAGE)


def test_resolve_update_balance() -> None:
    assert resolve_update_balance(_analysis(ALL_ROWS), True) is False
    assert resolve_update_balance(_analysis(ALL_ROWS, ADOPTION), True) is True
    assert resolve_update_balance(_analysis(ALL_ROWS, ADOPTION), False) is False


def test_validate_selection() -> None:
    assert validate_selection(None, 1) == ACCOUNT_REQUIRED_MESSAGE
    assert validate_selection(1, None) is not None
    assert validate_selection(1, 2) is None


def test_control_state_transitions_are_symmetric() -> None:
    initial = control_state(False)
    analyzed = control_state(True)
    assert (initial.selectors_enabled, initial.upload_visible) == (True, True)
    assert (initial.discard_visible, initial.leave_guard) == (False, False)
    assert (analyzed.selectors_enabled, analyzed.upload_visible) == (False, False)
    assert (analyzed.discard_visible, analyzed.leave_guard) == (True, True)
    # 初期 -> 解析済み -> 破棄 -> 初期 で元に戻る
    assert control_state(False) == initial
