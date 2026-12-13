"""明細一括編集のApplication Service(行検証)。"""

from __future__ import annotations

import sqlite3
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from app.csv.transformer import normalize_memo
from app.database import session_scope
from app.exceptions import (
    ApplicationError,
    EntityNotFoundError,
    ImportBalanceConflictError,
    ValidationError,
)
from app.logger import get_logger
from app.models.account import Account
from app.models.csv_format import CsvImportHistory
from app.models.enums import TransactionType
from app.models.transaction import Transaction
from app.repositories.account_repository import AccountRepository
from app.repositories.csv_format_repository import CsvImportHistoryRepository
from app.repositories.transaction_repository import TransactionRepository
from app.schemas.bulk_edit import (
    FIELD_AMOUNT,
    FIELD_CATEGORY,
    FIELD_DATE,
    FIELD_ID,
    FIELD_ROW,
    FIELD_TRANSFER_ACCOUNT,
    FIELD_TYPE,
    BulkRowDraft,
    BulkRowError,
    BulkRowOriginal,
    BulkRowState,
    BulkSaveResult,
    BulkValidationResult,
)
from app.schemas.csv_import import ImportContext
from app.schemas.transaction import TransactionCreate, TransferCreate
from app.services._errors import translate_integrity_error
from app.services._money import normalize_money
from app.services._transaction_rules import require_account
from app.services.transaction_service import TransactionService
from app.services.transfer_service import TransferService

_Key = tuple[int, date, Decimal, str]

_MSG_CHANGED = "他の操作で変更されています。再読込してください。"
_MSG_DELETED = "他の操作で削除されています。再読込してください。"


@dataclass(slots=True)
class _Checked:
    """内容検証を通過した行の、重複判定用の情報。"""

    row: BulkRowDraft
    key: _Key
    counterpart_key: _Key | None


class BulkEditService:
    """明細一括編集のユースケース。現状は検証のみ(DBへ書き込まない)。"""

    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self._session_factory = session_factory

    def validate(self, account_id: int, rows: Sequence[BulkRowDraft]) -> BulkValidationResult:
        """対象口座 account_id の一括編集行を全件検証する(読取専用)。

        行ごとに必須・型・区分・カテゴリ・金額符号・口座を検証し、続けて重複キー
        (account_id, transaction_date, amount, memo) を画面内の行同士とDB既存明細の両方で
        検査する。DB照合では、同じ保存で変更・削除される既存明細(振替ペアの相手側を含む)は
        除外するため、自分自身や削除予定行とは重複扱いにならない。CHANGED / DELETED 行は
        original と DB の現在値を比較し、他の操作による変更・削除を行エラーにする。
        1件でもエラーがあれば can_save は False になる。対象口座が存在しなければ
        EntityNotFoundError。CHANGED / DELETED 行に original がなければ ValueError
        (プログラム誤り)。save は同じ検証を書き込みと同一トランザクションで再実行する。
        """
        with session_scope(self._session_factory) as session:
            errors = self._validate_in_session(session, account_id, rows)
        get_logger("services.bulk_edit").info(
            "一括編集を検証しました: account_id=%s rows=%s errors=%s",
            account_id,
            len(rows),
            len(errors),
        )
        new_count, changed_count, deleted_count = _count_states(rows)
        return BulkValidationResult(
            errors=tuple(errors),
            new_count=new_count,
            changed_count=changed_count,
            deleted_count=deleted_count,
        )

    def save(
        self,
        account_id: int,
        rows: Sequence[BulkRowDraft],
        import_context: ImportContext | None = None,
    ) -> BulkSaveResult:
        """一括編集を1トランザクションで保存する。

        同じ session_scope 内でまず validate と同じ検証を行い、エラーが1件でもあれば
        何も書き込まず、エラー入りの BulkSaveResult(saved=False) を返す(検証エラーは
        利用者の入力起因の想定内の結果なので例外にしない)。エラーがなければ
        削除 -> 更新 -> 作成の順に適用する。適用中の業務例外は ApplicationError のまま
        送出し、IntegrityError は業務例外へ変換する。いずれの場合も全rollbackされる。
        保存対象の行がない場合は何も行わず saved=False を返す。口座残高は補正しない。

        検証と書き込みは同一トランザクションで行い、先頭でSQLiteの書き込みロック
        (BEGIN IMMEDIATE)を取得する。同時の save は直列化され、後から保存する側は
        先の変更を検証(元の値との比較・重複判定)で検出する。DB一意制約
        uq_transaction_duplicate が最終的な重複の防波堤になる。
        CHANGED / DELETED 行に original がなければ ValueError(プログラム誤り)。

        import_context を渡すと(CSV取込の保存)、同じトランザクション内で次も行う。
        - update_balance が True なら、口座残高を採用残高へ更新する。更新前に、口座の
          現在残高が解析時(balance_adoption.previous_balance)から変わっていないか確認し、
          変わっていれば行エラーではなく ValidationError で全体を拒否する。
        - csv_import_histories へ1件登録する。件数の定義は次のとおり。
          import_count: 今回保存した NEW 行の数(振替ペアは1行)。画面で追加した行は
          含み、削除した行は含まない。skip_count と error_count は import_context の値
          (CSV上の重複除外数・エラー行数)で、画面での行削除では増減しない。
        保存対象の行がなくても、update_balance が True なら残高更新と履歴登録を行う
        (全行が重複の再取込でも残高だけ反映できる)。それ以外で保存対象がなければ
        何も行わず saved=False を返す(履歴も残さない)。
        いずれかの段階で失敗した場合は明細・残高・履歴をすべてrollbackし、件数と
        理由だけをログへ記録する(CSVの行内容は記録しない)。
        import_context なしの振る舞いは従来と同じ。
        import_context の account_id が引数と異なる、または update_balance が True なのに
        balance_adoption がない場合は ValueError(プログラム誤り)。
        """
        if import_context is not None:
            _check_import_context(account_id, import_context)
        new_count, changed_count, deleted_count = _count_states(rows)
        update_balance = import_context is not None and import_context.update_balance
        try:
            with session_scope(self._session_factory) as session:
                _begin_write_lock(session)
                errors = self._validate_in_session(session, account_id, rows)
                if errors or (not rows and not update_balance):
                    return BulkSaveResult(
                        errors=tuple(errors),
                        saved=False,
                        new_count=new_count,
                        changed_count=changed_count,
                        deleted_count=deleted_count,
                    )
                if import_context is not None and update_balance:
                    _check_balance_unchanged(session, account_id, import_context)
                repository = TransactionRepository(session)
                _BulkApplier(session, repository, account_id).apply(rows)
                if import_context is not None:
                    _record_import(session, import_context, new_count)
        except IntegrityError as error:
            self._log_save_failure(account_id, new_count, import_context, "IntegrityError")
            raise translate_integrity_error(error) from error
        except Exception as error:
            self._log_save_failure(account_id, new_count, import_context, type(error).__name__)
            raise
        if import_context is not None:
            get_logger("services.bulk_edit").info(
                "CSV取込を完了しました: account_id=%s csv_format_id=%s import=%s skip=%s "
                "error=%s update_balance=%s",
                account_id,
                import_context.csv_format_id,
                new_count,
                import_context.skip_count,
                import_context.error_count,
                import_context.update_balance,
            )
        get_logger("services.bulk_edit").info(
            "一括編集を保存しました: account_id=%s new=%s changed=%s deleted=%s",
            account_id,
            new_count,
            changed_count,
            deleted_count,
        )
        return BulkSaveResult(
            errors=(),
            saved=True,
            new_count=new_count,
            changed_count=changed_count,
            deleted_count=deleted_count,
        )

    @staticmethod
    def _log_save_failure(
        account_id: int, new_count: int, import_context: ImportContext | None, reason: str
    ) -> None:
        """保存失敗を理由の種別だけで記録する(入力内容・例外メッセージは出さない)。"""
        if import_context is not None:
            _log_import_failure(account_id, new_count, import_context, reason)
        else:
            get_logger("services.bulk_edit").warning(
                "一括編集の保存に失敗しました: account_id=%s reason=%s", account_id, reason
            )

    def _validate_in_session(
        self, session: Session, account_id: int, rows: Sequence[BulkRowDraft]
    ) -> list[BulkRowError]:
        """検証本体。呼出し側のセッションで読取のみを行い、行番号順のエラーを返す。"""
        errors: list[BulkRowError] = []
        checked: list[_Checked] = []
        if session.get(Account, account_id) is None:
            raise EntityNotFoundError("口座が見つかりません。")
        repository = TransactionRepository(session)
        exclude_ids: set[int] = set()
        seen_ids: set[int] = set()
        for row in rows:
            entity = self._load_existing(repository, account_id, row, seen_ids, errors)
            if entity is not None:
                exclude_ids.add(entity.id)
                if entity.linked_transaction_id is not None:
                    exclude_ids.add(entity.linked_transaction_id)
            if row.state == BulkRowState.DELETED:
                continue
            item = self._validate_content(session, repository, account_id, row, entity, errors)
            if item is not None:
                checked.append(item)
        self._check_duplicates(repository, checked, exclude_ids, errors)
        errors.sort(key=lambda error: error.row_no)
        return errors

    @staticmethod
    def _load_existing(
        repository: TransactionRepository,
        account_id: int,
        row: BulkRowDraft,
        seen_ids: set[int],
        errors: list[BulkRowError],
    ) -> Transaction | None:
        """CHANGED / DELETED 行の既存明細を取得して帰属を確認する。NEW 行は None。"""
        if row.state == BulkRowState.NEW:
            if row.transaction_id is not None:
                errors.append(BulkRowError(row.row_no, FIELD_ID, "新規行にIDは指定できません。"))
            return None
        if row.transaction_id is None:
            errors.append(BulkRowError(row.row_no, FIELD_ID, "既存明細のIDが必要です。"))
            return None
        if row.transaction_id in seen_ids:
            errors.append(
                BulkRowError(row.row_no, FIELD_ID, "同じ明細が複数の行に指定されています。")
            )
            return None
        seen_ids.add(row.transaction_id)
        entity = repository.get_by_id(row.transaction_id)
        if entity is None:
            errors.append(BulkRowError(row.row_no, FIELD_ROW, _MSG_DELETED))
            return None
        if entity.account_id != account_id:
            errors.append(BulkRowError(row.row_no, FIELD_ID, "対象口座の明細ではありません。"))
            return None
        if row.original is None:
            raise ValueError(
                f"{row.row_no}行目: 既存明細の行には読込時の元の値(original)が必要です。"
            )
        if _is_modified(repository, entity, row.original):
            errors.append(BulkRowError(row.row_no, FIELD_ROW, _MSG_CHANGED))
            return None
        if row.state == BulkRowState.DELETED and _is_pair(entity):
            # 削除対象の振替はペアの整合を検証する(適用時のTransferConsistencyErrorを防ぐ)。
            try:
                _load_pair_of(repository, entity.id)
            except ApplicationError as error:
                errors.append(BulkRowError(row.row_no, FIELD_ROW, str(error)))
                return None
        return entity

    @classmethod
    def _validate_content(
        cls,
        session: Session,
        repository: TransactionRepository,
        account_id: int,
        row: BulkRowDraft,
        entity: Transaction | None,
        errors: list[BulkRowError],
    ) -> _Checked | None:
        """NEW / CHANGED 行の内容を検証する。重複判定が可能なら _Checked を返す。"""
        if row.state == BulkRowState.CHANGED and entity is None:
            return None  # IDエラーを報告済み
        count_before = len(errors)

        def check(field: str, action: Callable[[], None]) -> bool:
            try:
                action()
            except ApplicationError as error:
                errors.append(BulkRowError(row.row_no, field, str(error)))
                return False
            return True

        def fail(field: str, message: str) -> None:
            errors.append(BulkRowError(row.row_no, field, message))

        # 状態: 型と必須
        type_ = row.type
        if not isinstance(type_, TransactionType):
            fail(FIELD_TYPE, "取引区分を選択してください。")
            type_ = None
        transaction_date = row.transaction_date
        if transaction_date is None:
            fail(FIELD_DATE, "取引日を入力してください。")
        elif not isinstance(transaction_date, date) or isinstance(transaction_date, datetime):
            fail(FIELD_DATE, "取引日が不正です。")
            transaction_date = None
        amount: Decimal | None = None
        if row.amount is None:
            fail(FIELD_AMOUNT, "金額を入力してください。")
        else:
            try:
                amount = normalize_money(row.amount, "金額")
            except ApplicationError as error:
                fail(FIELD_AMOUNT, str(error))
            else:
                if amount == 0:
                    fail(FIELD_AMOUNT, "金額に0は指定できません。")
                    amount = None
        memo = normalize_memo(row.memo)

        # 区分ごとの検証
        counterpart_account_id: int | None = None
        if type_ is not None:
            if type_ == TransactionType.TRANSFER:
                counterpart_account_id = cls._validate_transfer(
                    session, repository, account_id, row, entity, amount, check, fail
                )
            else:
                cls._validate_normal(session, account_id, row, entity, type_, amount, check, fail)

        if (
            len(errors) != count_before
            or type_ is None
            or transaction_date is None
            or amount is None
        ):
            return None
        counterpart_key: _Key | None = None
        if counterpart_account_id is not None:
            counterpart_key = (counterpart_account_id, transaction_date, -amount, memo)
        return _Checked(row, (account_id, transaction_date, amount, memo), counterpart_key)

    @staticmethod
    def _validate_normal(
        session: Session,
        account_id: int,
        row: BulkRowDraft,
        entity: Transaction | None,
        type_: TransactionType,
        amount: Decimal | None,
        check: Callable[[str, Callable[[], None]], bool],
        fail: Callable[[str, str], None],
    ) -> None:
        if row.transfer_account_id is not None:
            fail(FIELD_TRANSFER_ACCOUNT, "振替以外の行に振替先口座は指定できません。")
        if amount is not None:
            if type_ == TransactionType.INCOME and amount < 0:
                fail(FIELD_AMOUNT, "収入の金額は正の値で指定してください。")
            elif type_ == TransactionType.EXPENSE and amount > 0:
                fail(FIELD_AMOUNT, "支出の金額は負の値で指定してください。")
        # 現在値のままなら無効な口座・カテゴリでも許可する(TransactionService.update と同じ)。
        is_existing_normal = entity is not None and entity.type != TransactionType.TRANSFER.value
        current_account_id = entity.account_id if is_existing_normal and entity else None
        current_category_id = entity.category_id if is_existing_normal and entity else None
        check(
            FIELD_ROW,
            lambda: require_account(session, account_id, current_account_id=current_account_id),
        )
        check(
            FIELD_CATEGORY,
            lambda: TransactionService._require_category(
                session, row.category_id, type_, current_category_id
            ),
        )

    @staticmethod
    def _validate_transfer(
        session: Session,
        repository: TransactionRepository,
        account_id: int,
        row: BulkRowDraft,
        entity: Transaction | None,
        amount: Decimal | None,
        check: Callable[[str, Callable[[], None]], bool],
        fail: Callable[[str, str], None],
    ) -> int | None:
        """振替行を検証し、相手側口座IDを返す(検証失敗時も返す場合がある)。"""
        if row.category_id is not None:
            fail(FIELD_CATEGORY, "振替にカテゴリは指定できません。")
        counterpart_account_id = row.transfer_account_id
        # 既存の振替ペアを同じ方向・同じ相手口座のまま更新する場合のみ、現在値の無効口座を
        # 許可する。方向や相手口座が変わると削除 + 新規作成になるため、口座は有効が必要。
        current_account_id: int | None = None
        current_counterpart_id: int | None = None
        if entity is not None and (
            entity.type == TransactionType.TRANSFER.value or entity.linked_transaction_id
        ):
            entity_id = entity.id
            pair_ok = check(FIELD_ROW, lambda: _load_pair_of(repository, entity_id))
            if pair_ok:
                partner = repository.get_by_id(entity.linked_transaction_id or 0)
                same_shape = (
                    partner is not None
                    and amount is not None
                    and (amount < 0) == (entity.amount < 0)
                    and partner.account_id == counterpart_account_id
                )
                if same_shape and partner is not None:
                    current_account_id = entity.account_id
                    current_counterpart_id = partner.account_id
        check(
            FIELD_ROW,
            lambda: require_account(session, account_id, current_account_id=current_account_id),
        )
        if counterpart_account_id is None:
            fail(FIELD_TRANSFER_ACCOUNT, "振替先の口座を選択してください。")
            return None
        if counterpart_account_id == account_id:
            fail(FIELD_TRANSFER_ACCOUNT, "振替元と振替先に同じ口座は指定できません。")
            return None
        if not check(
            FIELD_TRANSFER_ACCOUNT,
            lambda: require_account(
                session, counterpart_account_id, current_account_id=current_counterpart_id
            ),
        ):
            return None
        return counterpart_account_id

    @staticmethod
    def _check_duplicates(
        repository: TransactionRepository,
        checked: Sequence[_Checked],
        exclude_ids: set[int],
        errors: list[BulkRowError],
    ) -> None:
        """画面内の行同士、およびDB既存明細(同時に変更・削除される分を除く)との重複を検出する。"""
        first_row_of: dict[_Key, int] = {}
        for item in checked:
            first_row = first_row_of.setdefault(item.key, item.row.row_no)
            if first_row != item.row.row_no:
                errors.append(
                    BulkRowError(
                        item.row.row_no,
                        FIELD_ROW,
                        f"{first_row}行目と同じ明細(口座・取引日・金額・摘要)です。",
                    )
                )
                continue
            for key in (item.key, item.counterpart_key):
                if key is None:
                    continue
                candidates = repository.list_duplicate_candidates(
                    account_id=key[0], transaction_date=key[1], amount=key[2], memo=key[3]
                )
                if any(candidate.id not in exclude_ids for candidate in candidates):
                    errors.append(
                        BulkRowError(item.row.row_no, FIELD_ROW, "同じ明細が既に登録されています。")
                    )
                    break


def _check_import_context(account_id: int, context: ImportContext) -> None:
    if context.account_id != account_id:
        raise ValueError("import_context の口座IDが保存対象の口座と一致しません。")
    if context.update_balance and context.balance_adoption is None:
        raise ValueError("残高を更新するには balance_adoption が必要です。")


def _check_balance_unchanged(session: Session, account_id: int, context: ImportContext) -> None:
    """残高更新の前提確認。無効口座・残高の変化(楽観的排他)は全体エラー。"""
    adoption = context.balance_adoption
    assert adoption is not None  # _check_import_context で保証
    account = session.get(Account, account_id)
    if account is None:
        raise EntityNotFoundError("口座が見つかりません。")
    if not account.is_active:
        raise ValidationError("無効な口座の残高は更新できません。再有効化してください。")
    if account.current_balance != adoption.previous_balance:
        raise ImportBalanceConflictError(
            "口座残高が他の操作で変更されています。再取込してください。"
        )


def _record_import(session: Session, context: ImportContext, import_count: int) -> None:
    """残高更新(選択時のみ)と取込履歴の登録。commit は呼出し側のトランザクション。"""
    adoption = context.balance_adoption
    if context.update_balance and adoption is not None:
        account_repository = AccountRepository(session)
        account = account_repository.get_by_id(context.account_id)
        if account is None:  # pragma: no cover - 直前に確認済み
            raise EntityNotFoundError("口座が見つかりません。")
        previous_balance = account.current_balance
        new_balance = normalize_money(adoption.balance, "残高")
        account_repository.update_balance(account, new_balance)
        get_logger("services.bulk_edit").info(
            "CSV取込で残高を更新しました: account_id=%s previous_balance=%s new_balance=%s",
            context.account_id,
            previous_balance,
            new_balance,
        )
    history_repository = CsvImportHistoryRepository(session)
    history_repository.add(
        CsvImportHistory(
            account_id=context.account_id,
            csv_format_id=context.csv_format_id,
            file_name=context.file_name[:255],
            import_count=import_count,
            skip_count=context.skip_count,
            error_count=context.error_count,
            imported_at=datetime.now(),
        )
    )
    history_repository.flush()


def _log_import_failure(
    account_id: int, import_count: int, context: ImportContext, reason: str
) -> None:
    """取込保存の失敗を件数と理由だけで記録する(CSVの行内容は出さない)。"""
    get_logger("services.bulk_edit").warning(
        "CSV取込の保存に失敗しました。全件rollbackしました: account_id=%s import=%s "
        "skip=%s error=%s update_balance=%s reason=%s",
        account_id,
        import_count,
        context.skip_count,
        context.error_count,
        context.update_balance,
        reason,
    )


def _begin_write_lock(session: Session) -> None:
    """SQLiteの書き込みロックを先に取得する(検証と書き込みを同一の排他区間にする)。

    pysqlite は SELECT ではトランザクションを開始しないため、何もしないと検証の読取りと
    書き込みの間に他の保存が割り込める。すでにトランザクション中なら何もしない。
    """
    raw: object = session.connection().connection.dbapi_connection
    if isinstance(raw, sqlite3.Connection) and not raw.in_transaction:
        session.execute(text("BEGIN IMMEDIATE"))


def _is_modified(
    repository: TransactionRepository, entity: Transaction, original: BulkRowOriginal
) -> bool:
    """DBの現在値が読込時の元の値と異なるかを返す(振替は相手側明細も比較する)。"""
    if (
        entity.transaction_date != original.transaction_date
        or entity.type != original.type.value
        or entity.amount != original.amount
        or entity.category_id != original.category_id
        or entity.memo != original.memo
        or entity.status != original.status.value
    ):
        return True
    if original.type != TransactionType.TRANSFER:
        return entity.linked_transaction_id is not None
    if entity.linked_transaction_id is None:
        return True
    partner = repository.get_by_id(entity.linked_transaction_id)
    return (
        partner is None
        or partner.linked_transaction_id != entity.id
        or partner.account_id != original.transfer_account_id
        or partner.amount != -original.amount
        or partner.transaction_date != original.transaction_date
        or partner.status != original.status.value
        or partner.memo != original.memo
    )


def _load_pair_of(repository: TransactionRepository, transaction_id: int) -> None:
    """既存の振替ペアの整合性を検証する(不整合なら TransferConsistencyError)。"""
    TransferService._load_pair(repository, transaction_id)


def _count_states(rows: Sequence[BulkRowDraft]) -> tuple[int, int, int]:
    """(新規, 変更, 削除) の行数を返す。振替ペアも1行として数える。"""
    counts = {state: sum(1 for row in rows if row.state == state) for state in BulkRowState}
    return counts[BulkRowState.NEW], counts[BulkRowState.CHANGED], counts[BulkRowState.DELETED]


def _is_pair(entity: Transaction) -> bool:
    return entity.type == TransactionType.TRANSFER.value or entity.linked_transaction_id is not None


class _BulkApplier:
    """検証済みの行を、削除 -> 更新 -> 作成の順に適用する(トランザクションは呼出し側)。

    一意制約 uq_transaction_duplicate に途中で違反しないよう、更新は2段階で行う。
    先に更新対象の memo を一意な仮値へ退避してflushし、その後に最終値を書き込む。
    これにより、更新同士のキー入替や、削除済みキーの再利用でも一時的な衝突が起きない。
    """

    def __init__(
        self, session: Session, repository: TransactionRepository, account_id: int
    ) -> None:
        self._session = session
        self._repository = repository
        self._account_id = account_id

    def apply(self, rows: Sequence[BulkRowDraft]) -> None:
        delete_singles: list[Transaction] = []
        delete_pairs: list[tuple[Transaction, Transaction]] = []
        update_normals: list[tuple[Transaction, BulkRowDraft]] = []
        update_pairs: list[tuple[Transaction, Transaction, BulkRowDraft]] = []
        creates: list[BulkRowDraft] = []

        for row in rows:
            if row.state == BulkRowState.NEW:
                creates.append(row)
                continue
            entity = self._repository.get_by_id(row.transaction_id or 0)
            if entity is None:  # pragma: no cover - 検証済み
                raise EntityNotFoundError("明細が見つかりません。")
            is_pair = _is_pair(entity)
            pair = TransferService._load_pair(self._repository, entity.id) if is_pair else None
            if row.state == BulkRowState.DELETED:
                if pair is None:
                    delete_singles.append(entity)
                else:
                    delete_pairs.append(pair)
                continue
            new_is_transfer = row.type == TransactionType.TRANSFER
            if pair is None and not new_is_transfer:
                update_normals.append((entity, row))
            elif pair is not None and new_is_transfer and self._same_shape(entity, pair, row):
                update_pairs.append((pair[0], pair[1], row))
            else:
                # 区分の変更、または振替の方向・相手口座の変更は削除 + 新規作成。
                if pair is None:
                    delete_singles.append(entity)
                else:
                    delete_pairs.append(pair)
                creates.append(row)

        self._apply_deletes(delete_singles, delete_pairs)
        self._apply_updates(update_normals, update_pairs)
        for row in creates:
            self._create(row)

    @staticmethod
    def _same_shape(
        entity: Transaction, pair: tuple[Transaction, Transaction], row: BulkRowDraft
    ) -> bool:
        """振替の方向と相手口座が変わらないか。"""
        partner = pair[1] if pair[0].id == entity.id else pair[0]
        amount = row.amount
        if amount is None:  # pragma: no cover - 検証済み
            return False
        return (amount < 0) == (entity.amount < 0) and partner.account_id == row.transfer_account_id

    def _apply_deletes(
        self,
        singles: Sequence[Transaction],
        pairs: Sequence[tuple[Transaction, Transaction]],
    ) -> None:
        for outgoing, incoming in pairs:
            # 相互参照のFK(RESTRICT)を避けるため、先にリンクを外す。
            outgoing.linked_transaction_id = None
            incoming.linked_transaction_id = None
        self._repository.flush()
        for entity in singles:
            self._repository.delete(entity)
        for outgoing, incoming in pairs:
            self._repository.delete(outgoing)
            self._repository.delete(incoming)
        self._repository.flush()

    def _apply_updates(
        self,
        normals: Sequence[tuple[Transaction, BulkRowDraft]],
        pairs: Sequence[tuple[Transaction, Transaction, BulkRowDraft]],
    ) -> None:
        targets: list[Transaction] = [entity for entity, _ in normals]
        for outgoing, incoming, _ in pairs:
            targets.extend((outgoing, incoming))
        for entity in targets:
            entity.memo = f"__bulk_tmp_{entity.id}"
        self._repository.flush()

        for entity, row in normals:
            type_, transaction_date, amount = _required(row)
            entity.transaction_date = transaction_date
            entity.type = type_.value
            entity.amount = amount
            entity.category_id = row.category_id
            entity.memo = normalize_memo(row.memo)
            entity.status = row.status.value
        for outgoing, incoming, row in pairs:
            _, transaction_date, amount = _required(row)
            memo = normalize_memo(row.memo)
            outgoing.amount = -abs(amount)
            incoming.amount = abs(amount)
            for side in (outgoing, incoming):
                side.transaction_date = transaction_date
                side.memo = memo
                side.status = row.status.value
        self._repository.flush()

    def _create(self, row: BulkRowDraft) -> None:
        type_, transaction_date, amount = _required(row)
        memo = normalize_memo(row.memo)
        if type_ == TransactionType.TRANSFER:
            counterpart = row.transfer_account_id
            if counterpart is None:  # pragma: no cover - 検証済み
                raise EntityNotFoundError("振替先の口座が見つかりません。")
            from_id, to_id = (
                (self._account_id, counterpart) if amount < 0 else (counterpart, self._account_id)
            )
            TransferService._create_in_session(
                self._session,
                self._repository,
                TransferCreate(abs(amount), from_id, to_id, transaction_date, memo, row.status),
                abs(amount),
                memo,
            )
        else:
            TransactionService._create_in_session(
                self._session,
                self._repository,
                TransactionCreate(
                    self._account_id,
                    transaction_date,
                    type_,
                    amount,
                    row.category_id,
                    memo,
                    row.status,
                ),
                amount,
                memo,
            )


def _required(row: BulkRowDraft) -> tuple[TransactionType, date, Decimal]:
    """検証済みの行から必須値を取り出す(型の絞り込み用)。"""
    if row.type is None or row.transaction_date is None or row.amount is None:
        raise EntityNotFoundError("行の内容が不足しています。")  # pragma: no cover
    return row.type, row.transaction_date, normalize_money(row.amount, "金額")
