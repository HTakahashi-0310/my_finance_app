"""CSV取込の一連の流れ(解析 -> 下書きストア -> 一括編集保存)の結合テスト(P6-11)。

ファイルDB(一時DB)を使い、CsvFormatService でフォーマットを作成して
CsvImportService.analyze -> to_import_draft -> ImportSessionStore -> BulkEditService.save
までを通しで確認する。
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import replace
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.exceptions import ApplicationError, ImportBalanceConflictError
from app.logger import setup_logging, shutdown_logging
from app.models.account import Account
from app.models.csv_format import CsvImportHistory
from app.models.enums import CsvAmountMode, CsvFieldName, TransactionType
from app.models.master import AccountType, Owner
from app.models.transaction import Transaction
from app.schemas.csv_import import CsvImportAnalysis, CsvImportRowStatus, ImportDraft
from app.schemas.transaction import TransactionCreate
from app.services.bulk_edit_service import BulkEditService
from app.services.csv_import_service import CsvImportService
from app.services.import_session_store import get_import_session_store
from app.services.transaction_service import TransactionService
from app.services.transfer_service import TransferService
from tests.services.test_csv_import_service import make_format

TYPE_MAP = {"収入": "INCOME", "支出": "EXPENSE", "振替": "TRANSFER"}
STALE_MESSAGE = "口座残高が他の操作で変更されています。再取込してください。"
READY = CsvImportRowStatus.READY
CAND = CsvImportRowStatus.TRANSFER_CANDIDATE
DUP_EX = CsvImportRowStatus.DUPLICATE_EXISTING
DUP_FILE = CsvImportRowStatus.DUPLICATE_IN_FILE
ERROR = CsvImportRowStatus.ERROR


@pytest.fixture(autouse=True)
def _isolated_logging(tmp_path: Path) -> Iterator[None]:
    shutdown_logging()
    setup_logging(tmp_path / "logs" / "app.log")
    yield
    shutdown_logging()


@pytest.fixture
def factory(raw_session_factory: sessionmaker[Session]) -> sessionmaker[Session]:
    return raw_session_factory


@pytest.fixture
def ids(factory: sessionmaker[Session]) -> dict[str, int]:
    with factory() as session:
        account_type = AccountType(name="普通預金", display_order=1)
        owner = Owner(name="本人", display_order=1)
        session.add_all([account_type, owner])
        session.flush()
        result: dict[str, int] = {}
        for key, name in [("a", "口座A"), ("b", "口座B")]:
            account = Account(
                name=name,
                account_type_id=account_type.id,
                owner_id=owner.id,
                current_balance=Decimal("5000"),
                display_order=1,
            )
            session.add(account)
            session.flush()
            result[key] = account.id
        session.commit()
    result["single"] = make_format(
        factory,
        [
            ("日付", CsvFieldName.TRANSACTION_DATE, None),
            ("金額", CsvFieldName.AMOUNT, None),
            ("摘要", CsvFieldName.MEMO, None),
            ("残高", CsvFieldName.BALANCE, None),
        ],
        name="single",
    )
    result["typed"] = make_format(
        factory,
        [
            ("日付", CsvFieldName.TRANSACTION_DATE, None),
            ("金額", CsvFieldName.AMOUNT, None),
            ("摘要", CsvFieldName.MEMO, None),
            ("区分", CsvFieldName.TRANSACTION_TYPE, {"type": "value_map", "mapping": TYPE_MAP}),
        ],
        name="typed",
    )
    result["dc"] = make_format(
        factory,
        [
            ("日付", CsvFieldName.TRANSACTION_DATE, {"type": "date_format", "format": "%Y/%m/%d"}),
            ("支払金額", CsvFieldName.DEBIT_AMOUNT, None),
            ("預り金額", CsvFieldName.CREDIT_AMOUNT, None),
            ("摘要", CsvFieldName.MEMO, None),
        ],
        amount_mode=CsvAmountMode.DEBIT_CREDIT,
        name="dc",
    )
    return result


def _analyze(
    factory: sessionmaker[Session], ids: dict[str, int], fmt: str, text: str
) -> CsvImportAnalysis:
    return CsvImportService(factory).analyze(ids["a"], ids[fmt], "in.csv", text.encode("utf-8"))


def _via_store(analysis: CsvImportAnalysis, *, update_balance: bool = False) -> ImportDraft:
    """下書きを共有ストアへ put/get して取り出す(画面遷移の再現)。"""
    store = get_import_session_store()
    draft = CsvImportService.to_import_draft(analysis)
    if update_balance:
        draft = replace(draft, update_balance=True)
    token = store.put(draft)
    try:
        stored = store.get(token)
        assert stored is not None
        return stored
    finally:
        store.discard(token)


def _transactions(factory: sessionmaker[Session]) -> list[Transaction]:
    with factory() as session:
        return list(session.scalars(select(Transaction).order_by(Transaction.id)))


def _histories(factory: sessionmaker[Session]) -> list[CsvImportHistory]:
    with factory() as session:
        return list(session.scalars(select(CsvImportHistory).order_by(CsvImportHistory.id)))


def _balance(factory: sessionmaker[Session], account_id: int) -> Decimal:
    with factory() as session:
        account = session.get(Account, account_id)
        assert account is not None
        return account.current_balance


def _add_existing(
    factory: sessionmaker[Session], ids: dict[str, int], day: date, amount: str, memo: str
) -> None:
    value = Decimal(amount)
    kind = TransactionType.INCOME if value > 0 else TransactionType.EXPENSE
    TransactionService(factory).create(TransactionCreate(ids["a"], day, kind, value, None, memo))


# ---- シナリオ1: 囲み文字入りの単一金額列 ----


def test_signed_single_with_quoted_fields_is_saved(
    factory: sessionmaker[Session], ids: dict[str, int]
) -> None:
    text = (
        "日付,金額,摘要,残高\n"
        '2026-04-01,"-1,200","店A, 支店",3800\n'
        '2026-04-02,"500000","給与 ""4月分""","503,800"\n'
    )
    analysis = _analyze(factory, ids, "single", text)
    assert [row.status for row in analysis.rows] == [READY, READY]
    draft = _via_store(analysis)

    result = BulkEditService(factory).save(ids["a"], draft.rows, draft.to_context())

    assert result.saved and result.new_count == 2
    rows = _transactions(factory)
    assert [(t.account_id, t.transaction_date, t.type, t.amount, t.memo) for t in rows] == [
        (ids["a"], date(2026, 4, 1), "EXPENSE", Decimal("-1200"), "店A, 支店"),
        (ids["a"], date(2026, 4, 2), "INCOME", Decimal("500000"), '給与 "4月分"'),
    ]
    assert all(isinstance(t.amount, Decimal) for t in rows)
    (history,) = _histories(factory)
    assert (history.import_count, history.skip_count, history.error_count) == (2, 0, 0)
    assert history.file_name == "in.csv" and history.csv_format_id == ids["single"]


# ---- シナリオ2: 支出・収入2列 ----


def test_debit_credit_error_rows_are_excluded_and_counted(
    factory: sessionmaker[Session], ids: dict[str, int]
) -> None:
    text = (
        "日付,支払金額,預り金額,摘要\n"
        '2026/04/01,"1,500",,買物\n'
        "2026/04/02,,30000,賞与\n"
        "2026/04/03,100,200,両方\n"
        "2026/04/04,,,両空\n"
        "2026/04/05,0,,ゼロ支払\n"
        "2026/04/06,,0,ゼロ預り\n"
    )
    analysis = _analyze(factory, ids, "dc", text)
    assert [row.status for row in analysis.rows] == [READY, READY, ERROR, ERROR, ERROR, ERROR]
    assert analysis.error_count == 4
    assert all(row.reason for row in analysis.rows[2:])
    draft = _via_store(analysis)
    assert [row.row_no for row in draft.rows] == [2, 3]

    result = BulkEditService(factory).save(ids["a"], draft.rows, draft.to_context())

    assert result.saved and result.new_count == 2
    rows = _transactions(factory)
    assert [(t.type, t.amount, t.memo) for t in rows] == [
        ("EXPENSE", Decimal("-1500"), "買物"),
        ("INCOME", Decimal("30000"), "賞与"),
    ]
    (history,) = _histories(factory)
    assert (history.import_count, history.skip_count, history.error_count) == (2, 0, 4)


# ---- シナリオ3: 振替候補 ----

TRANSFER_CSV = (
    "日付,金額,摘要,区分\n"
    "2026-04-01,-3000,他行へ,振替\n"
    "2026-04-02,4000,他行から,振替\n"
    "2026-04-03,-100,昼食,支出\n"
)


def test_transfer_candidates_require_destination_then_save_as_pairs(
    factory: sessionmaker[Session], ids: dict[str, int]
) -> None:
    analysis = _analyze(factory, ids, "typed", TRANSFER_CSV)
    assert [row.status for row in analysis.rows] == [CAND, CAND, READY]
    draft = _via_store(analysis)
    bulk = BulkEditService(factory)

    # 振替先が未指定のままでは保存できない(振替候補の2行がエラー、何も登録されない)。
    rejected = bulk.save(ids["a"], draft.rows, draft.to_context())
    assert not rejected.saved
    assert [(e.row_no, e.field) for e in rejected.errors] == [
        (2, "transfer_account_id"),
        (3, "transfer_account_id"),
    ]
    assert _transactions(factory) == [] and _histories(factory) == []

    rows = tuple(
        replace(row, transfer_account_id=ids["b"]) if row.type is TransactionType.TRANSFER else row
        for row in draft.rows
    )
    saved = bulk.save(ids["a"], rows, draft.to_context())

    assert saved.saved
    stored = {t.id: t for t in _transactions(factory)}
    assert len(stored) == 5  # 振替2組(4件) + 通常1件
    transfers = [t for t in stored.values() if t.type == "TRANSFER"]
    assert len(transfers) == 4
    for t in transfers:
        partner = stored[t.linked_transaction_id]  # type: ignore[index]
        assert partner.linked_transaction_id == t.id
        assert partner.amount == -t.amount
        assert partner.account_id != t.account_id
        assert partner.transaction_date == t.transaction_date
        assert t.category_id is None
    # 出金側(-3000: A -> B)と入金側(+4000: B -> A)の両方向。
    by_memo = {(t.account_id, t.amount) for t in transfers}
    assert by_memo == {
        (ids["a"], Decimal("-3000")),
        (ids["b"], Decimal("3000")),
        (ids["a"], Decimal("4000")),
        (ids["b"], Decimal("-4000")),
    }
    (history,) = _histories(factory)
    assert history.import_count == 3  # 振替は1件として数える


# ---- シナリオ4: 重複(既存・ファイル内) ----


def test_existing_and_in_file_duplicates_are_not_saved(
    factory: sessionmaker[Session], ids: dict[str, int]
) -> None:
    _add_existing(factory, ids, date(2026, 4, 1), "-1200", "昼食")
    text = (
        "日付,金額,摘要,残高\n"
        "2026-04-01,-1200,昼食,\n"  # 既存と重複
        "2026-04-02,-300,夕食,\n"
        "2026-04-02,-300,夕食,\n"  # ファイル内重複
        "2026-04-03,-50,  茶 ,\n"
    )
    analysis = _analyze(factory, ids, "single", text)
    assert [row.status for row in analysis.rows] == [DUP_EX, READY, DUP_FILE, READY]
    assert analysis.skip_count == 2
    draft = _via_store(analysis)
    assert draft.skip_count == 2 and [row.row_no for row in draft.rows] == [3, 5]

    assert BulkEditService(factory).save(ids["a"], draft.rows, draft.to_context()).saved

    rows = _transactions(factory)
    assert [(t.transaction_date, t.amount, t.memo) for t in rows] == [
        (date(2026, 4, 1), Decimal("-1200"), "昼食"),
        (date(2026, 4, 2), Decimal("-300"), "夕食"),
        (date(2026, 4, 3), Decimal("-50"), "茶"),
    ]
    (history,) = _histories(factory)
    assert (history.import_count, history.skip_count, history.error_count) == (2, 2, 0)


# ---- シナリオ5: 再取込 ----


def test_reimporting_same_csv_marks_all_rows_duplicate(
    factory: sessionmaker[Session], ids: dict[str, int]
) -> None:
    text = "日付,金額,摘要,残高\n2026-04-01,-100,a,4900\n2026-04-02,200,b,5100\n"
    first = _via_store(_analyze(factory, ids, "single", text))
    bulk = BulkEditService(factory)
    assert bulk.save(ids["a"], first.rows, first.to_context()).saved
    before = [(t.id, t.transaction_date, t.amount, t.memo) for t in _transactions(factory)]

    again_analysis = _analyze(factory, ids, "single", text)
    assert [row.status for row in again_analysis.rows] == [DUP_EX, DUP_EX]
    again = _via_store(again_analysis)
    assert again.rows == () and again.skip_count == 2

    result = bulk.save(ids["a"], again.rows, again.to_context())

    assert not result.saved
    after = [(t.id, t.transaction_date, t.amount, t.memo) for t in _transactions(factory)]
    assert after == before
    assert len(_histories(factory)) == 1


# ---- シナリオ6: 残高の更新 ----

BALANCE_CSV = (
    "日付,金額,摘要,残高\n2026-04-03,-100,c,7000\n2026-04-01,-100,a,9000\n2026-04-02,-100,b,8000\n"
)


def test_balance_updated_to_adopted_row_when_chosen(
    factory: sessionmaker[Session], ids: dict[str, int]
) -> None:
    analysis = _analyze(factory, ids, "single", BALANCE_CSV)
    assert analysis.balance_adoption is not None
    draft = _via_store(analysis, update_balance=True)

    assert BulkEditService(factory).save(ids["a"], draft.rows, draft.to_context()).saved

    balance = _balance(factory, ids["a"])
    assert balance == Decimal("7000") and isinstance(balance, Decimal)  # 最新日付の行
    assert _balance(factory, ids["b"]) == Decimal("5000")
    assert len(_transactions(factory)) == 3


def test_balance_unchanged_when_not_chosen(
    factory: sessionmaker[Session], ids: dict[str, int]
) -> None:
    draft = _via_store(_analyze(factory, ids, "single", BALANCE_CSV))
    assert draft.update_balance is False

    assert BulkEditService(factory).save(ids["a"], draft.rows, draft.to_context()).saved

    assert _balance(factory, ids["a"]) == Decimal("5000")
    assert len(_transactions(factory)) == 3


def test_balance_changed_after_analysis_is_rejected(
    factory: sessionmaker[Session], ids: dict[str, int]
) -> None:
    draft = _via_store(_analyze(factory, ids, "single", BALANCE_CSV), update_balance=True)
    with factory() as session:
        account = session.get(Account, ids["a"])
        assert account is not None
        account.current_balance = Decimal("1234")
        session.commit()

    with pytest.raises(ImportBalanceConflictError, match=STALE_MESSAGE):
        BulkEditService(factory).save(ids["a"], draft.rows, draft.to_context())

    assert _transactions(factory) == [] and _histories(factory) == []
    assert _balance(factory, ids["a"]) == Decimal("1234")


# ---- シナリオ7: 保存途中の失敗 ----


@pytest.mark.parametrize("fail_at", [1, 2, 3])
def test_failure_midway_leaves_transactions_balance_and_history_untouched(
    factory: sessionmaker[Session],
    ids: dict[str, int],
    monkeypatch: pytest.MonkeyPatch,
    fail_at: int,
) -> None:
    draft = _via_store(_analyze(factory, ids, "single", BALANCE_CSV), update_balance=True)
    original = TransactionService._create_in_session
    calls = {"n": 0}

    def failing(*args: object, **kwargs: object) -> object:
        calls["n"] += 1
        if calls["n"] == fail_at:
            raise ApplicationError("injected failure")
        return original(*args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(TransactionService, "_create_in_session", failing)

    with pytest.raises(ApplicationError):
        BulkEditService(factory).save(ids["a"], draft.rows, draft.to_context())

    assert calls["n"] == fail_at
    assert _transactions(factory) == []
    assert _histories(factory) == []
    assert _balance(factory, ids["a"]) == Decimal("5000")


def test_failure_in_transfer_creation_rolls_back_everything(
    factory: sessionmaker[Session],
    ids: dict[str, int],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    analysis = _analyze(factory, ids, "typed", TRANSFER_CSV)
    draft = _via_store(analysis)
    rows = tuple(
        replace(row, transfer_account_id=ids["b"]) if row.type is TransactionType.TRANSFER else row
        for row in draft.rows
    )
    original = TransferService._create_in_session
    calls = {"n": 0}

    def failing(*args: object, **kwargs: object) -> object:
        calls["n"] += 1
        if calls["n"] == 2:
            raise ApplicationError("injected failure")
        return original(*args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(TransferService, "_create_in_session", failing)

    with pytest.raises(ApplicationError):
        BulkEditService(factory).save(ids["a"], rows, draft.to_context())

    assert _transactions(factory) == [] and _histories(factory) == []
    assert _balance(factory, ids["a"]) == Decimal("5000")
