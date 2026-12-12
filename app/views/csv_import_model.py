"""CSV取込画面(/import)の純粋ロジック。NiceGUI の要素は操作しない。

解析結果の行変換、サマリー文言、残高採用の表示、絞り込み、一括編集へ進めるかの判定を担う。
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from app.components.money_input import format_money
from app.components.transaction_form import TYPE_LABELS
from app.schemas.csv_import import (
    BalanceAdoption,
    CsvImportAnalysis,
    CsvImportRow,
    CsvImportRowStatus,
)

STATUS_LABELS: dict[CsvImportRowStatus, str] = {
    CsvImportRowStatus.READY: "取込可",
    CsvImportRowStatus.TRANSFER_CANDIDATE: "振替候補",
    CsvImportRowStatus.DUPLICATE_EXISTING: "重複(既存)",
    CsvImportRowStatus.DUPLICATE_IN_FILE: "重複(ファイル内)",
    CsvImportRowStatus.ERROR: "エラー",
}
STATUS_BADGE_COLORS: dict[CsvImportRowStatus, str] = {
    CsvImportRowStatus.READY: "positive",
    CsvImportRowStatus.TRANSFER_CANDIDATE: "info",
    CsvImportRowStatus.DUPLICATE_EXISTING: "grey",
    CsvImportRowStatus.DUPLICATE_IN_FILE: "grey",
    CsvImportRowStatus.ERROR: "negative",
}
SKIPPED_NOTE = "取込対象外"
TRANSFER_NOTE = "振替先の指定が必要（一括編集で指定）"
NO_BALANCE_MESSAGE = "残高列がないため残高は更新されません。"
NOTHING_TO_IMPORT_MESSAGE = "取込可能な行がないため、一括編集へ進めません。"
DISCARD_MESSAGE = "解析結果は保存されていません。破棄すると、アップロードからやり直しになります。"
LEAVE_MESSAGE = "解析結果は未保存のため、移動すると破棄されます。移動しますか。"
ACCOUNT_REQUIRED_MESSAGE = "取込先口座を選択してください。"
FORMAT_REQUIRED_MESSAGE = "CSVフォーマットを選択してください。"
UPLOAD_TOO_LARGE_MESSAGE = "ファイルサイズが上限(5MB)を超えています。"
UPLOAD_REJECTED_MESSAGE = "このファイルはアップロードできません。ファイルを確認してください。"
UPLOAD_EMPTY_NAME = "(名称なし)"

# 絞り込みの選択肢。キーは None が「すべて」、"importable" 等はまとめた区分。
FILTER_ALL = "all"
FILTER_IMPORTABLE = "importable"
FILTER_DUPLICATE = "duplicate"
FILTER_ERROR = "error"
FILTER_OPTIONS: dict[str, str] = {
    FILTER_ALL: "すべて",
    FILTER_IMPORTABLE: "取込可・振替候補",
    FILTER_DUPLICATE: "重複",
    FILTER_ERROR: "エラー",
}
_FILTER_STATUSES: dict[str, frozenset[CsvImportRowStatus]] = {
    FILTER_IMPORTABLE: frozenset({CsvImportRowStatus.READY, CsvImportRowStatus.TRANSFER_CANDIDATE}),
    FILTER_DUPLICATE: frozenset(
        {CsvImportRowStatus.DUPLICATE_EXISTING, CsvImportRowStatus.DUPLICATE_IN_FILE}
    ),
    FILTER_ERROR: frozenset({CsvImportRowStatus.ERROR}),
}

PREVIEW_COLUMNS: tuple[tuple[str, str], ...] = (
    ("row_no", "行"),
    ("status_label", "状態"),
    ("date", "日付"),
    ("type", "区分"),
    ("amount", "金額"),
    ("memo", "メモ"),
    ("balance", "残高"),
    ("note", "取込の扱い"),
    ("reason", "理由"),
    ("source", "元の値"),
)


@dataclass(frozen=True, slots=True)
class ControlState:
    """取込の操作部品の表示・有効状態。解析結果の有無だけで決まる。"""

    selectors_enabled: bool
    upload_visible: bool
    discard_visible: bool
    leave_guard: bool


def control_state(has_analysis: bool) -> ControlState:
    """解析結果の有無から操作部品の状態を返す(初期 <-> 解析済みで対称)。"""
    return ControlState(
        selectors_enabled=not has_analysis,
        upload_visible=not has_analysis,
        discard_visible=has_analysis,
        leave_guard=has_analysis,
    )


@dataclass(frozen=True, slots=True)
class ImportSummary:
    """件数サマリー。"""

    total: int
    ready: int
    transfer_candidate: int
    duplicate_existing: int
    duplicate_in_file: int
    error: int

    @property
    def duplicate(self) -> int:
        return self.duplicate_existing + self.duplicate_in_file


def build_summary(analysis: CsvImportAnalysis) -> ImportSummary:
    return ImportSummary(
        total=analysis.total_count,
        ready=analysis.ready_count,
        transfer_candidate=analysis.transfer_candidate_count,
        duplicate_existing=analysis.duplicate_existing_count,
        duplicate_in_file=analysis.duplicate_in_file_count,
        error=analysis.error_count,
    )


def summary_items(summary: ImportSummary) -> list[tuple[str, int]]:
    """サマリー表示用の(見出し, 件数)。"""
    return [
        ("全体", summary.total),
        ("取込可", summary.ready),
        ("振替候補", summary.transfer_candidate),
        ("重複(既存)", summary.duplicate_existing),
        ("重複(ファイル内)", summary.duplicate_in_file),
        ("エラー", summary.error),
    ]


def summary_text(summary: ImportSummary) -> str:
    return (
        f"全体 {summary.total}件 / 取込可 {summary.ready}件"
        f" / 振替候補 {summary.transfer_candidate}件"
        f" / 重複 {summary.duplicate}件 (既存 {summary.duplicate_existing}件・"
        f"ファイル内 {summary.duplicate_in_file}件) / エラー {summary.error}件"
    )


def row_note(row: CsvImportRow) -> str:
    """行の取込の扱い。重複・エラーは取込対象外、振替候補は振替先の指定が必要。"""
    if row.status is CsvImportRowStatus.TRANSFER_CANDIDATE:
        return TRANSFER_NOTE
    if row.status is CsvImportRowStatus.READY:
        return ""
    return SKIPPED_NOTE


def source_text(headers: Sequence[str], values: Sequence[str]) -> str:
    """元の値を「列名=値」の並びにする。列名が足りない列は列番号で補う。"""
    parts: list[str] = []
    for index, value in enumerate(values):
        name = headers[index] if index < len(headers) and headers[index] else f"列{index + 1}"
        parts.append(f"{name}={value}")
    return " | ".join(parts)


def row_to_table_row(row: CsvImportRow, headers: Sequence[str]) -> dict[str, Any]:
    """ui.table 用の1行。金額は符号付きで表示する。"""
    return {
        "row_no": row.row_no,
        "status": row.status.value,
        "status_label": STATUS_LABELS[row.status],
        "badge": STATUS_BADGE_COLORS[row.status],
        "date": row.transaction_date.isoformat() if row.transaction_date else "",
        "type": TYPE_LABELS[row.transaction_type] if row.transaction_type else "",
        "amount": format_money(row.amount),
        "memo": row.memo,
        "balance": format_money(row.balance),
        "note": row_note(row),
        "reason": row.reason,
        "source": source_text(headers, row.source_values)
        if row.status is CsvImportRowStatus.ERROR
        else "",
    }


def filter_rows(analysis: CsvImportAnalysis, key: str) -> list[CsvImportRow]:
    """絞り込みキーに該当する行を、行番号順で返す。未知のキーはすべて。"""
    statuses = _FILTER_STATUSES.get(key)
    if statuses is None:
        return list(analysis.rows)
    return [row for row in analysis.rows if row.status in statuses]


def table_rows(analysis: CsvImportAnalysis, key: str) -> list[dict[str, Any]]:
    return [row_to_table_row(row, analysis.headers) for row in filter_rows(analysis, key)]


def balance_lines(adoption: BalanceAdoption | None) -> list[str]:
    """残高採用の表示行。None のときは更新できない旨の1行。"""
    if adoption is None:
        return [NO_BALANCE_MESSAGE]
    return [
        f"採用行: {adoption.row_no}行目",
        f"更新前の残高: {format_money(adoption.previous_balance)}",
        f"更新後の残高: {format_money(adoption.balance)}",
    ]


def can_proceed(analysis: CsvImportAnalysis | None, update_balance: bool) -> tuple[bool, str]:
    """一括編集へ進めるか。進めない場合は理由を返す。

    取込可能な行が0件でも、残高を更新する(採用候補あり)なら進める。
    """
    if analysis is None:
        return False, ""
    balance_update = update_balance and analysis.balance_adoption is not None
    if analysis.importable_count == 0 and not balance_update:
        return False, NOTHING_TO_IMPORT_MESSAGE
    return True, ""


def resolve_update_balance(analysis: CsvImportAnalysis, requested: bool) -> bool:
    """採用候補がなければ、要求にかかわらず更新しない。"""
    return requested and analysis.balance_adoption is not None


def validate_selection(account_id: int | None, csv_format_id: int | None) -> str | None:
    """解析に進める選択か。不足があれば利用者向け文言を返す。"""
    if account_id is None:
        return ACCOUNT_REQUIRED_MESSAGE
    if csv_format_id is None:
        return FORMAT_REQUIRED_MESSAGE
    return None
