"""一括編集画面の画面状態モデル(NiceGUI 非依存の純粋ロジック)。

画面の1行を `GridRow` で表し、行の並び・追加・挿入・削除予定・状態判定・
`BulkRowDraft` への変換・サマリー計算・エラーの行別整理を `BulkGrid` と純粋関数で行う。
日付と金額は入力文字列のまま保持し、解析できない入力は行エラーとして返す
(解析できない値で保存を試みることはない)。金額は Decimal のみで扱う。
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from app.components.money_input import format_money, parse_money
from app.csv.transformer import normalize_memo
from app.exceptions import ImportBalanceConflictError, ValidationError
from app.models.enums import TransactionStatus, TransactionType
from app.schemas.bulk_edit import (
    FIELD_AMOUNT,
    FIELD_CATEGORY,
    FIELD_DATE,
    FIELD_MEMO,
    FIELD_STATUS,
    FIELD_TRANSFER_ACCOUNT,
    FIELD_TYPE,
    BulkRowDraft,
    BulkRowError,
    BulkRowOriginal,
    BulkRowState,
)
from app.schemas.csv_import import BalanceAdoption
from app.schemas.transaction import TransactionRead

# セルとして画面に表示する項目。これ以外(FIELD_ROW など)は行全体のエラーにする。
CELL_FIELDS = frozenset(
    {
        FIELD_DATE,
        FIELD_TYPE,
        FIELD_AMOUNT,
        FIELD_CATEGORY,
        FIELD_MEMO,
        FIELD_STATUS,
        FIELD_TRANSFER_ACCOUNT,
    }
)
DATE_FORMAT_MESSAGE = "取引日は YYYY-MM-DD 形式の日付で入力してください。"


@dataclass(slots=True)
class GridRow:
    """画面の1行。key は画面内で一意な不変の識別子(行番号とは別)。"""

    key: int
    transaction_id: int | None = None
    original: BulkRowOriginal | None = None
    deleted: bool = False
    date_text: str = ""
    type: TransactionType | None = TransactionType.EXPENSE
    amount_text: str = ""
    category_id: int | None = None
    memo: str = ""
    status: TransactionStatus = TransactionStatus.CONFIRMED
    transfer_account_id: int | None = None

    @property
    def is_existing(self) -> bool:
        return self.transaction_id is not None


@dataclass(frozen=True, slots=True)
class ParsedRow:
    """画面入力の解析結果。解析できなかった値は None で、errors に理由が入る。"""

    transaction_date: date | None
    amount: Decimal | None
    errors: tuple[tuple[str, str], ...]


@dataclass(frozen=True, slots=True)
class DraftBuild:
    """画面の行から作った保存用DTOと、画面側で検出した解析エラー。"""

    drafts: tuple[BulkRowDraft, ...]
    local_errors: tuple[BulkRowError, ...]
    key_by_row_no: dict[int, int]


@dataclass(frozen=True, slots=True)
class GridSummary:
    """保存前サマリー(追加・変更・削除の行数。振替ペアは1行)。"""

    new_count: int
    changed_count: int
    deleted_count: int

    @property
    def total(self) -> int:
        return self.new_count + self.changed_count + self.deleted_count


# --- 行の生成・解析 --------------------------------------------------------


def row_from_transaction(read: TransactionRead, key: int) -> GridRow:
    """既存明細(対象口座側)から未変更の行を作る。original を必ず保持する。"""
    return GridRow(
        key=key,
        transaction_id=read.id,
        original=BulkRowOriginal.from_transaction_read(read),
        date_text=read.transaction_date.isoformat(),
        type=read.type,
        amount_text=format_money(read.amount),
        category_id=read.category_id,
        memo=read.memo,
        status=read.status,
        transfer_account_id=read.linked_account_id,
    )


def row_from_draft(draft: BulkRowDraft, key: int) -> GridRow:
    """CSV取込の下書き行から新規行を作る。取込由来の行は常に新規として扱う。"""
    return GridRow(
        key=key,
        date_text=draft.transaction_date.isoformat() if draft.transaction_date else "",
        type=draft.type,
        amount_text=format_money(draft.amount) if draft.amount is not None else "",
        category_id=draft.category_id,
        memo=draft.memo or "",
        status=draft.status,
        transfer_account_id=draft.transfer_account_id,
    )


def parse_row(row: GridRow) -> ParsedRow:
    """日付・金額の入力文字列を解析する。空欄は None(必須チェックは Service 側)。"""
    errors: list[tuple[str, str]] = []
    parsed_date: date | None = None
    text = row.date_text.strip()
    if text:
        try:
            parsed_date = date.fromisoformat(text)
        except ValueError:
            errors.append((FIELD_DATE, DATE_FORMAT_MESSAGE))
    amount: Decimal | None = None
    try:
        amount = parse_money(row.amount_text, allow_zero=True, required=False, label="金額")
    except ValidationError as exc:
        errors.append((FIELD_AMOUNT, str(exc)))
    return ParsedRow(parsed_date, amount, tuple(errors))


def _differs_from_original(row: GridRow, original: BulkRowOriginal) -> bool:
    parsed = parse_row(row)
    if parsed.errors:
        return True  # 解析できない入力は変更扱い(保存前に行エラーとして指摘する)
    return (
        parsed.transaction_date != original.transaction_date
        or row.type != original.type
        or parsed.amount != original.amount
        or row.category_id != original.category_id
        or normalize_memo(row.memo) != original.memo
        or row.status != original.status
        or row.transfer_account_id != original.transfer_account_id
    )


def row_state(row: GridRow) -> BulkRowState | None:
    """行の状態。未変更の既存行は None(保存対象外)。

    既存行を編集して元の値に戻した場合も None に戻る。
    """
    if not row.is_existing:
        return BulkRowState.NEW
    if row.deleted:
        return BulkRowState.DELETED
    if row.original is None or _differs_from_original(row, row.original):
        return BulkRowState.CHANGED
    return None


def to_draft(row: GridRow, row_no: int, state: BulkRowState) -> BulkRowDraft:
    """行を保存用DTOへ変換する。解析できない日付・金額は None にする。"""
    parsed = parse_row(row)
    return BulkRowDraft(
        row_no=row_no,
        state=state,
        transaction_id=row.transaction_id,
        transaction_date=parsed.transaction_date,
        type=row.type,
        amount=parsed.amount,
        category_id=row.category_id,
        memo=normalize_memo(row.memo),
        status=row.status,
        transfer_account_id=row.transfer_account_id,
        original=row.original,
    )


# --- 行の並び・操作 --------------------------------------------------------


class BulkGrid:
    """行の並びを保持し、行操作と保存用DTO生成を行う。"""

    def __init__(self, rows: Iterable[GridRow] = ()) -> None:
        self.rows: list[GridRow] = list(rows)
        self._next_key = max((r.key for r in self.rows), default=0) + 1

    def new_key(self) -> int:
        key = self._next_key
        self._next_key += 1
        return key

    def index_of(self, key: int) -> int:
        for index, row in enumerate(self.rows):
            if row.key == key:
                return index
        raise KeyError(key)

    def get(self, key: int) -> GridRow:
        return self.rows[self.index_of(key)]

    def insert_blank(self, index: int, *, status: TransactionStatus | None = None) -> GridRow:
        """index の位置に空の新規行を挿入する(範囲外は先頭/末尾に丸める)。"""
        index = max(0, min(index, len(self.rows)))
        row = GridRow(key=self.new_key())
        if status is not None:
            row.status = status
        self.rows.insert(index, row)
        return row

    def append_blank(self) -> GridRow:
        return self.insert_blank(len(self.rows))

    def prepend_blank(self) -> GridRow:
        return self.insert_blank(0)

    def insert_before(self, key: int) -> GridRow:
        return self.insert_blank(self.index_of(key))

    def insert_after(self, key: int) -> GridRow:
        return self.insert_blank(self.index_of(key) + 1)

    def remove_or_mark(self, key: int) -> str:
        """新規行は行ごと除去(戻り値 "removed")、既存行は削除予定にする("marked")。"""
        index = self.index_of(key)
        row = self.rows[index]
        if not row.is_existing:
            del self.rows[index]
            return "removed"
        row.deleted = True
        return "marked"

    def restore(self, key: int) -> None:
        """削除予定を解除する。"""
        self.get(key).deleted = False

    # --- 状態・サマリー ---

    def summary(self) -> GridSummary:
        counts = {BulkRowState.NEW: 0, BulkRowState.CHANGED: 0, BulkRowState.DELETED: 0}
        for row in self.rows:
            state = row_state(row)
            if state is not None:
                counts[state] += 1
        return GridSummary(
            counts[BulkRowState.NEW],
            counts[BulkRowState.CHANGED],
            counts[BulkRowState.DELETED],
        )

    def is_dirty(self) -> bool:
        """未保存の変更(新規・変更・削除予定のいずれか)があるか。"""
        return any(row_state(row) is not None for row in self.rows)

    def build_drafts(self) -> DraftBuild:
        """保存対象の行(未変更の既存行を除く)を BulkRowDraft にする。

        row_no は画面上の行番号(全行を数えた1始まり)で、エラーを行へ戻すのに使う。
        """
        drafts: list[BulkRowDraft] = []
        local_errors: list[BulkRowError] = []
        key_by_row_no: dict[int, int] = {}
        for index, row in enumerate(self.rows):
            state = row_state(row)
            if state is None:
                continue
            row_no = index + 1
            key_by_row_no[row_no] = row.key
            drafts.append(to_draft(row, row_no, state))
            if state is not BulkRowState.DELETED:
                for field_name, message in parse_row(row).errors:
                    local_errors.append(BulkRowError(row_no, field_name, message))
        return DraftBuild(tuple(drafts), tuple(local_errors), key_by_row_no)


# --- エラーの整理 ----------------------------------------------------------


@dataclass(slots=True)
class RowErrors:
    """1行分のエラー。cells は項目名からメッセージ、row は行全体のメッセージ。"""

    cells: dict[str, str] = field(default_factory=dict)
    row: list[str] = field(default_factory=list)

    def is_empty(self) -> bool:
        return not self.cells and not self.row


def distribute_errors(
    errors: Sequence[BulkRowError],
    local_errors: Sequence[BulkRowError],
    key_by_row_no: dict[int, int],
) -> dict[int, RowErrors]:
    """画面側の解析エラーと Service の検証エラーを、行キーごとに整理する。

    解析エラーのある項目は Service 側の「必須」等の二次的なエラーを重ねない。
    セル項目以外(FIELD_ROW 等)は行全体のエラーにする。
    """
    local_fields = {(e.row_no, e.field) for e in local_errors}
    result: dict[int, RowErrors] = {}
    tagged = [(e, True) for e in local_errors] + [(e, False) for e in errors]
    for error, is_local in tagged:
        if not is_local and (error.row_no, error.field) in local_fields:
            continue
        key = key_by_row_no.get(error.row_no)
        if key is None:
            continue
        entry = result.setdefault(key, RowErrors())
        if error.field in CELL_FIELDS:
            previous = entry.cells.get(error.field)
            entry.cells[error.field] = (
                error.message if previous is None else f"{previous} / {error.message}"
            )
        else:
            entry.row.append(error.message)
    return result


def count_error_rows(errors: dict[int, RowErrors]) -> int:
    return sum(1 for e in errors.values() if not e.is_empty())


# --- 区分に応じた項目の有効・無効 -------------------------------------------


def category_enabled(transaction_type: TransactionType | None) -> bool:
    """カテゴリは収入・支出のときだけ入力できる(振替は category_id = NULL)。"""
    return transaction_type in (TransactionType.INCOME, TransactionType.EXPENSE)


def transfer_account_enabled(transaction_type: TransactionType | None) -> bool:
    """振替先口座は振替のときだけ入力できる。"""
    return transaction_type is TransactionType.TRANSFER


def apply_type_change(row: GridRow, new_type: TransactionType | None) -> None:
    """区分変更に伴い、使えなくなった項目をクリアする。

    振替ではカテゴリを、通常明細では振替先口座を消す。収入と支出の間で変えた場合は
    カテゴリの区分が合わなくなるためクリアする。
    """
    if row.type == new_type:
        return
    row.type = new_type
    row.category_id = None
    if not transfer_account_enabled(new_type):
        row.transfer_account_id = None


# --- CSV取込(draft)モードの表示文言・保存可否 -------------------------------

TRANSFER_SIGN_NOTE = (
    "振替の方向は金額の符号で決まります。負は取込先口座からの出金、正は取込先口座への入金です。"
    "振替の行は振替先口座を選択してください(取込先口座は選べません)。"
)
BALANCE_NOT_UPDATED_TEXT = "残高は更新しません"
HISTORY_NOTE = "取込履歴を記録します"
BALANCE_MISSING_TEXT = "残高列から採用できる行がないため、残高は更新できません。"
IMPORT_BACK_PATH = "/import"


def format_import_meta(file_name: str, skip_count: int, error_count: int) -> str:
    """取込メタ情報の1行表示。"""
    name = file_name or "ファイル名なし"
    return f"取込ファイル: {name} / 重複のため除外 {skip_count} 件 / CSV上のエラー {error_count} 件"


def format_balance_choice(update_balance: bool, adoption: BalanceAdoption | None) -> str:
    """残高の更新の選択を表す文言(更新する場合は採用行と更新前後の残高)。"""
    if not update_balance or adoption is None:
        return BALANCE_NOT_UPDATED_TEXT
    return (
        f"採用行 {adoption.row_no} 行目、"
        f"{format_money(adoption.previous_balance)} → {format_money(adoption.balance)}"
    )


def effective_update_balance(update_balance: bool, adoption: BalanceAdoption | None) -> bool:
    """採用できる残高がなければ、更新の選択は無効として扱う。"""
    return update_balance and adoption is not None


def can_save(*, dirty: bool, import_mode: bool, update_balance: bool) -> bool:
    """保存を実行できるか。取込モードでは、行がなくても残高更新があれば保存できる。"""
    return dirty or (import_mode and update_balance)


def format_import_confirm_message(
    summary: GridSummary, update_balance: bool, adoption: BalanceAdoption | None
) -> str:
    """取込保存の確認文言。追加・変更・削除件数、残高更新の有無、履歴記録を示す。"""
    if effective_update_balance(update_balance, adoption):
        assert adoption is not None
        balance_line = (
            f"残高の更新あり({format_money(adoption.previous_balance)}"
            f" → {format_money(adoption.balance)})"
        )
    else:
        balance_line = "残高の更新なし"
    lines = [
        "次の内容でCSV取込を保存します。",
        f"追加 {summary.new_count} 件 / 変更 {summary.changed_count} 件 / "
        f"削除 {summary.deleted_count} 件",
        balance_line,
        HISTORY_NOTE,
    ]
    if summary.total == 0:
        lines.append("保存する明細の行はありません。残高の更新と取込履歴のみ行います。")
    lines.append(
        "振替は出金側・入金側のペアで反映されます。1件でも失敗した場合は全体を取り消します。"
    )
    return "\n".join(lines)


def is_balance_mismatch_error(error: BaseException) -> bool:
    """残高が解析時から変わっていたことを示すエラーか(再取込の案内を出す)。"""
    return isinstance(error, ImportBalanceConflictError)
