"""CSV取込前検証と明細候補で使用するDTO。"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum

from app.models.enums import TransactionType
from app.schemas.bulk_edit import BulkRowDraft


class CsvImportRowStatus(StrEnum):
    """CSV取込候補行の状態。"""

    READY = "READY"
    TRANSFER_CANDIDATE = "TRANSFER_CANDIDATE"  # 区分マッピングが TRANSFER。要振替先
    ERROR = "ERROR"
    DUPLICATE_IN_FILE = "DUPLICATE_IN_FILE"
    DUPLICATE_EXISTING = "DUPLICATE_EXISTING"


@dataclass(frozen=True, slots=True)
class TransactionDuplicateKey:
    """重複判定に使用する最小キー。"""

    account_id: int
    transaction_date: date
    amount: Decimal
    memo: str


@dataclass(frozen=True, slots=True)
class CsvImportCandidate:
    """CSVから生成された未保存の明細候補。"""

    row_no: int
    account_id: int
    transaction_date: date | None
    transaction_type: str | None
    amount: Decimal | None
    memo: str
    status: CsvImportRowStatus
    errors: tuple[str, ...]
    duplicate_key: TransactionDuplicateKey | None

    @property
    def can_import(self) -> bool:
        return self.status is CsvImportRowStatus.READY


@dataclass(frozen=True, slots=True)
class CsvImportPreparationResult:
    """CSV取込前検証の集計結果。"""

    file_name: str
    candidates: tuple[CsvImportCandidate, ...]

    @property
    def ready_count(self) -> int:
        return sum(candidate.can_import for candidate in self.candidates)

    @property
    def error_count(self) -> int:
        return sum(candidate.status is CsvImportRowStatus.ERROR for candidate in self.candidates)

    @property
    def duplicate_count(self) -> int:
        return sum(
            candidate.status
            in {
                CsvImportRowStatus.DUPLICATE_IN_FILE,
                CsvImportRowStatus.DUPLICATE_EXISTING,
            }
            for candidate in self.candidates
        )


@dataclass(frozen=True, slots=True)
class BalanceAdoption:
    """CSV残高列から採用した残高。更新するかどうかは別に利用者が選ぶ。

    row_no は採用した行のCSV上の行番号、balance は更新後残高(その行の残高列の値)、
    previous_balance は解析時点の口座の現在残高(保存時に変化していないか確認する)。
    """

    row_no: int
    balance: Decimal
    previous_balance: Decimal


@dataclass(frozen=True, slots=True)
class ImportContext:
    """取込メタ情報。一括編集の保存で、残高更新と取込履歴の登録に使う。

    skip_count は重複のため取込対象外にした行数、error_count はCSV上のエラー行数。
    update_balance が True のときは balance_adoption が必須(なければ保存時に ValueError)。
    既定は更新しない。CSV本体や行の内容は持たない。
    """

    account_id: int
    csv_format_id: int
    file_name: str
    skip_count: int = 0
    error_count: int = 0
    balance_adoption: BalanceAdoption | None = None
    update_balance: bool = False


@dataclass(frozen=True, slots=True)
class ImportDraft:
    """CSV取込から一括編集画面へ渡す、DB保存前の下書き。

    行DTOのみを持ち、CSV本体全文は保持しない。取込メタ情報(skip・error 件数、
    残高の採用候補、残高を更新するかの選択)も持つ。選択は取込画面で決め、
    dataclasses.replace(draft, update_balance=True) のように更新する。既定は更新しない。
    """

    account_id: int
    csv_format_id: int
    source_file_name: str
    rows: tuple[BulkRowDraft, ...]
    created_at: datetime
    skip_count: int = 0
    error_count: int = 0
    balance_adoption: BalanceAdoption | None = None
    update_balance: bool = False

    def to_context(self) -> ImportContext:
        """BulkEditService.save へ渡す取込メタ情報を作る。"""
        return ImportContext(
            account_id=self.account_id,
            csv_format_id=self.csv_format_id,
            file_name=self.source_file_name,
            skip_count=self.skip_count,
            error_count=self.error_count,
            balance_adoption=self.balance_adoption,
            update_balance=self.update_balance,
        )


@dataclass(frozen=True, slots=True)
class CsvImportRow:
    """本取込の全行解析結果の1行。

    row_no はCSV上の行番号(1始まり、ヘッダー行を含む。引用符内の改行は1行と数える)。
    amount は符号付き。TRANSFER_CANDIDATE は取込先口座から見た符号で、負は出金、正は入金。
    transaction_type は解析できた範囲の値で、エラー行や重複行でも埋まっていることがある。
    category_id は現行のCSV項目に対応列がないため常に None(将来の拡張用)。
    reasons はエラー・重複の理由(READY と TRANSFER_CANDIDATE は空)。
    duplicate_of_row_no はファイル内重複のとき、先に現れた行の行番号。
    """

    row_no: int
    status: CsvImportRowStatus
    reasons: tuple[str, ...]
    source_values: tuple[str, ...]
    transaction_date: date | None = None
    transaction_type: TransactionType | None = None
    amount: Decimal | None = None
    memo: str = ""
    balance: Decimal | None = None
    category_id: int | None = None
    duplicate_of_row_no: int | None = None

    @property
    def reason(self) -> str:
        return " / ".join(self.reasons)

    @property
    def is_importable(self) -> bool:
        """一括編集へ渡す対象(正常行または振替候補)か。"""
        return self.status in {CsvImportRowStatus.READY, CsvImportRowStatus.TRANSFER_CANDIDATE}


@dataclass(frozen=True, slots=True)
class CsvImportAnalysis:
    """本取込の全行解析結果。CSV本体は保持せず、行ごとの値だけを持つ。"""

    account_id: int
    csv_format_id: int
    file_name: str
    headers: tuple[str, ...]
    rows: tuple[CsvImportRow, ...]
    balance_adoption: BalanceAdoption | None = None

    def _count(self, status: CsvImportRowStatus) -> int:
        return sum(row.status is status for row in self.rows)

    @property
    def total_count(self) -> int:
        return len(self.rows)

    @property
    def ready_count(self) -> int:
        return self._count(CsvImportRowStatus.READY)

    @property
    def transfer_candidate_count(self) -> int:
        return self._count(CsvImportRowStatus.TRANSFER_CANDIDATE)

    @property
    def duplicate_existing_count(self) -> int:
        return self._count(CsvImportRowStatus.DUPLICATE_EXISTING)

    @property
    def duplicate_in_file_count(self) -> int:
        return self._count(CsvImportRowStatus.DUPLICATE_IN_FILE)

    @property
    def duplicate_count(self) -> int:
        return self.duplicate_existing_count + self.duplicate_in_file_count

    @property
    def error_count(self) -> int:
        return self._count(CsvImportRowStatus.ERROR)

    @property
    def skip_count(self) -> int:
        """重複のため取込対象外になった行数。"""
        return self.duplicate_count

    @property
    def importable_count(self) -> int:
        return self.ready_count + self.transfer_candidate_count
