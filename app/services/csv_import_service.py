"""CSV本取込の全行解析Service(P6-04, P6-05)。

analyze は保存せずに、ファイル全体を行単位の状態へ分類する。
- READY: 取込可能
- TRANSFER_CANDIDATE: 区分マッピングが TRANSFER の行。方向は金額の符号で決まり、
  振替先は未指定(一括編集で行ごとに指定する。CSV由来の振替の自動判定はしない)
- DUPLICATE_EXISTING / DUPLICATE_IN_FILE: 重複。初期状態で取込対象外
- ERROR: 行エラー(理由つき)

重複キーは (account_id, transaction_date, amount, memo)。memo は保存時と同じ
normalize_memo を通した値で比べる。振替候補も取込先口座側の明細のキーで判定する。
CSV本体・行の内容はログに出さず、件数とIDだけを記録する。

サンプル用の CsvPreviewService(1MB・20行)とは別の上限(5MB・5000行)を使う。
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy.orm import Session, sessionmaker

from app.csv.mapper import build_row_source, field_mappings
from app.csv.reader import read_csv_rows
from app.csv.row_parser import ParsedRow, parse_row
from app.csv.validator import (
    extract_headers,
    validate_file_size,
    validate_import_headers,
    validate_row_count,
)
from app.database import session_scope
from app.exceptions import ApplicationError, EntityNotFoundError, ValidationError
from app.logger import get_logger
from app.models.account import Account
from app.models.enums import TransactionStatus, TransactionType
from app.repositories.transaction_repository import TransactionRepository
from app.schemas.bulk_edit import BulkRowDraft, BulkRowState
from app.schemas.csv_format import CsvFormatRead
from app.schemas.csv_import import (
    BalanceAdoption,
    CsvImportAnalysis,
    CsvImportRow,
    CsvImportRowStatus,
    ImportDraft,
    TransactionDuplicateKey,
)
from app.services._audit import audited
from app.services._money import normalize_money
from app.services.csv_format_service import CsvFormatService

_REASON_DUPLICATE_EXISTING = "既存の明細と重複しています。"


def select_balance_adoption(
    rows: Sequence[CsvImportRow], previous_balance: Decimal
) -> BalanceAdoption | None:
    """残高の採用行を決める(TASKS.md Q8)。

    取引日が最も新しい行を採用し、同じ日付が複数あればファイル内で最後の行を採用する。
    重複で取込対象外になった行も候補に含める。エラー行(balance の変換失敗を含む)と、
    balance が空欄の行は候補から外す。候補がなければ None。
    """
    best: CsvImportRow | None = None
    for row in rows:
        if row.status is CsvImportRowStatus.ERROR:
            continue
        if row.balance is None or row.transaction_date is None:
            continue
        if best is None or (row.transaction_date, row.row_no) >= (
            best.transaction_date,
            best.row_no,
        ):
            best = row
    if best is None or best.balance is None:
        return None
    return BalanceAdoption(
        row_no=best.row_no, balance=best.balance, previous_balance=previous_balance
    )


class CsvImportService:
    """CSVファイルを全行解析し、取込候補の行DTOへ変換する。"""

    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self._session_factory = session_factory

    @audited("services.csv_import", "CSV解析", id_param="account_id", log_success=False)
    def analyze(
        self,
        account_id: int,
        csv_format_id: int,
        file_name: str,
        content: bytes,
    ) -> CsvImportAnalysis:
        """全行を解析する。DBへは何も書き込まない。

        口座・フォーマットが存在しない、または無効な場合、ファイルが上限を超える場合、
        ヘッダーや列マッピングが不正な場合は ApplicationError を送出する。
        行単位の問題は例外にせず、各行の status と reasons に入れる。
        """
        get_logger("services.csv_import").info(
            "CSV取込を開始します: account_id=%s csv_format_id=%s size_bytes=%s",
            account_id,
            csv_format_id,
            len(content),
        )
        csv_format, previous_balance = self._load_format_and_check_account(
            account_id, csv_format_id
        )
        validate_file_size(content)
        rows = read_csv_rows(content, csv_format)
        validate_row_count(rows, csv_format.header_row_no)
        headers = extract_headers(rows, csv_format.header_row_no)
        validate_import_headers(headers, csv_format)

        mappings = field_mappings(csv_format)
        parsed: list[tuple[int, tuple[str, ...], ParsedRow]] = []
        for index, values in enumerate(rows[csv_format.header_row_no + 1 :]):
            if not any(value.strip() for value in values):
                continue
            row_no = csv_format.header_row_no + index + 2
            source = build_row_source(headers, values)
            parsed.append((row_no, tuple(values), parse_row(source, mappings, csv_format)))

        result_rows = self._classify(account_id, parsed)
        analysis = CsvImportAnalysis(
            account_id=account_id,
            csv_format_id=csv_format_id,
            file_name=file_name,
            headers=headers,
            rows=result_rows,
            balance_adoption=select_balance_adoption(result_rows, previous_balance),
        )
        get_logger("services.csv_import").info(
            "CSVを解析しました: account_id=%s csv_format_id=%s total=%s ready=%s "
            "transfer_candidate=%s duplicate_existing=%s duplicate_in_file=%s error=%s",
            account_id,
            csv_format_id,
            analysis.total_count,
            analysis.ready_count,
            analysis.transfer_candidate_count,
            analysis.duplicate_existing_count,
            analysis.duplicate_in_file_count,
            analysis.error_count,
        )
        return analysis

    @staticmethod
    def to_import_draft(
        analysis: CsvImportAnalysis,
        *,
        created_at: datetime | None = None,
    ) -> ImportDraft:
        """正常行と振替候補行だけを、一括編集へ渡す下書きに変換する。

        重複行とエラー行は含めない。すべて NEW 行で、振替候補は TRANSFER 区分、
        transfer_account_id=None(振替先は一括編集で行ごとに指定する)。
        BulkRowDraft.row_no にはCSV上の行番号をそのまま使う。
        """
        drafts = tuple(
            BulkRowDraft(
                row_no=row.row_no,
                state=BulkRowState.NEW,
                transaction_date=row.transaction_date,
                type=row.transaction_type,
                amount=row.amount,
                category_id=row.category_id,
                memo=row.memo,
                status=TransactionStatus.CONFIRMED,
                transfer_account_id=None,
            )
            for row in analysis.rows
            if row.is_importable
        )
        return ImportDraft(
            account_id=analysis.account_id,
            csv_format_id=analysis.csv_format_id,
            source_file_name=analysis.file_name,
            rows=drafts,
            created_at=created_at or datetime.now(),
            skip_count=analysis.skip_count,
            error_count=analysis.error_count,
            balance_adoption=analysis.balance_adoption,
            update_balance=False,
        )

    def _load_format_and_check_account(
        self, account_id: int, csv_format_id: int
    ) -> tuple[CsvFormatRead, Decimal]:
        with session_scope(self._session_factory) as session:
            account = session.get(Account, account_id)
            if account is None:
                raise EntityNotFoundError("口座が見つかりません。")
            if not account.is_active:
                raise ValidationError("無効な口座には取り込めません。")
            previous_balance = account.current_balance
        csv_format = CsvFormatService(self._session_factory).get_format(csv_format_id)
        if not csv_format.is_active:
            raise ValidationError("無効なCSVフォーマットは使用できません。")
        return csv_format, previous_balance

    def _classify(
        self,
        account_id: int,
        parsed: list[tuple[int, tuple[str, ...], ParsedRow]],
    ) -> tuple[CsvImportRow, ...]:
        # 1段目: 値の確定。行エラーのない行だけが (日付, 金額) を持つ。
        stage: list[tuple[CsvImportRow, TransactionDuplicateKey | None]] = []
        for row_no, source_values, item in parsed:
            stage.append(self._build_row(row_no, source_values, item, account_id))
        dates = [key.transaction_date for _, key in stage if key is not None]
        existing: set[tuple[date, Decimal, str]] = set()
        if dates:
            with session_scope(self._session_factory) as session:
                existing = TransactionRepository(session).list_duplicate_keys(
                    account_id=account_id,
                    start_date=min(dates),
                    end_date=max(dates),
                )
        # 2段目: 重複判定。既存明細を優先し、次にファイル内で先に現れた行を見る。
        first_seen: dict[TransactionDuplicateKey, int] = {}
        result: list[CsvImportRow] = []
        for row, key in stage:
            if key is None:
                result.append(row)
                continue
            if (key.transaction_date, key.amount, key.memo) in existing:
                result.append(
                    replace(
                        row,
                        status=CsvImportRowStatus.DUPLICATE_EXISTING,
                        reasons=(_REASON_DUPLICATE_EXISTING,),
                    )
                )
                continue
            first_row_no = first_seen.get(key)
            if first_row_no is not None:
                result.append(
                    replace(
                        row,
                        status=CsvImportRowStatus.DUPLICATE_IN_FILE,
                        reasons=(f"{first_row_no}行目と重複しています。",),
                        duplicate_of_row_no=first_row_no,
                    )
                )
                continue
            first_seen[key] = row.row_no
            result.append(row)
        return tuple(result)

    @staticmethod
    def _build_row(
        row_no: int,
        source_values: tuple[str, ...],
        item: ParsedRow,
        account_id: int,
    ) -> tuple[CsvImportRow, TransactionDuplicateKey | None]:
        errors = list(item.errors)
        transaction_date: date | None = None
        if item.transaction_date is not None:
            transaction_date = date.fromisoformat(item.transaction_date)
        amount = item.amount
        if amount is not None and not errors:
            try:
                amount = normalize_money(amount, "金額")
            except ApplicationError as error:
                errors.append(str(error))
        transaction_type = TransactionType(item.transaction_type) if item.transaction_type else None
        memo = item.memo  # parse_row で normalize_memo 済み
        if errors:
            return (
                CsvImportRow(
                    row_no=row_no,
                    status=CsvImportRowStatus.ERROR,
                    reasons=tuple(errors),
                    source_values=source_values,
                    transaction_date=transaction_date,
                    transaction_type=transaction_type,
                    amount=amount,
                    memo=memo,
                    balance=item.balance,
                ),
                None,
            )
        # エラーなしなら日付・金額・区分は必ず埋まっている。
        assert transaction_date is not None and amount is not None
        status = (
            CsvImportRowStatus.TRANSFER_CANDIDATE
            if transaction_type is TransactionType.TRANSFER
            else CsvImportRowStatus.READY
        )
        return (
            CsvImportRow(
                row_no=row_no,
                status=status,
                reasons=(),
                source_values=source_values,
                transaction_date=transaction_date,
                transaction_type=transaction_type,
                amount=amount,
                memo=memo,
                balance=item.balance,
            ),
            TransactionDuplicateKey(
                account_id=account_id,
                transaction_date=transaction_date,
                amount=amount,
                memo=memo,
            ),
        )
