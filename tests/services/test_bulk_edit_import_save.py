"""BulkEditService.save の取込メタ付き保存(P6-07)のテスト。"""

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
from app.models.enums import CsvFieldName, TransactionType
from app.models.master import AccountType, Owner
from app.models.transaction import Transaction
from app.schemas.bulk_edit import BulkRowDraft, BulkRowState
from app.schemas.csv_import import ImportContext, ImportDraft
from app.services.bulk_edit_service import BulkEditService
from app.services.csv_import_service import CsvImportService
from tests.services.test_csv_import_service import make_format

TYPE_MAP = {"収入": "INCOME", "支出": "EXPENSE", "振替": "TRANSFER"}
STALE_MESSAGE = "口座残高が他の操作で変更されています。再取込してください。"


@pytest.fixture(autouse=True)
def _isolated_logging(tmp_path: Path) -> Iterator[None]:
    shutdown_logging()
    setup_logging(tmp_path / "logs" / "app.log")
    yield
    shutdown_logging()


@pytest.fixture
def ids(session_factory: sessionmaker[Session]) -> dict[str, int]:
    with session_factory() as session:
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
                current_balance=Decimal("1000"),
                display_order=1,
            )
            session.add(account)
            session.flush()
            result[key] = account.id
        session.commit()
    result["fmt"] = make_format(
        session_factory,
        [
            ("日付", CsvFieldName.TRANSACTION_DATE, None),
            ("金額", CsvFieldName.AMOUNT, None),
            ("摘要", CsvFieldName.MEMO, None),
            ("区分", CsvFieldName.TRANSACTION_TYPE, {"type": "value_map", "mapping": TYPE_MAP}),
            ("残高", CsvFieldName.BALANCE, None),
        ],
    )
    return result


@pytest.fixture
def bulk(session_factory: sessionmaker[Session]) -> BulkEditService:
    return BulkEditService(session_factory)


def _draft(session_factory: sessionmaker[Session], ids: dict[str, int], text: str) -> ImportDraft:
    service = CsvImportService(session_factory)
    analysis = service.analyze(ids["a"], ids["fmt"], "in.csv", text.encode("utf-8"))
    return service.to_import_draft(analysis)


def _histories(session_factory: sessionmaker[Session]) -> list[CsvImportHistory]:
    with session_factory() as session:
        return list(session.scalars(select(CsvImportHistory)))


def _count_transactions(session_factory: sessionmaker[Session]) -> int:
    with session_factory() as session:
        return len(session.scalars(select(Transaction)).all())


def _balance(session_factory: sessionmaker[Session], account_id: int) -> Decimal:
    with session_factory() as session:
        account = session.get(Account, account_id)
        assert account is not None
        return account.current_balance


CSV = "日付,金額,摘要,区分,残高\n2026-04-01,-100,昼食,支出,900\n2026-04-02,5000,給与,収入,5900\n"


def test_success_without_balance_update(
    session_factory: sessionmaker[Session], ids: dict[str, int], bulk: BulkEditService
) -> None:
    draft = _draft(session_factory, ids, CSV)
    assert draft.update_balance is False
    result = bulk.save(ids["a"], draft.rows, draft.to_context())
    assert result.saved and result.new_count == 2
    assert _count_transactions(session_factory) == 2
    assert _balance(session_factory, ids["a"]) == Decimal("1000")
    (history,) = _histories(session_factory)
    assert (history.import_count, history.skip_count, history.error_count) == (2, 0, 0)
    assert history.file_name == "in.csv"
    assert history.account_id == ids["a"] and history.csv_format_id == ids["fmt"]
    assert history.imported_at is not None


def test_success_with_balance_update(
    session_factory: sessionmaker[Session], ids: dict[str, int], bulk: BulkEditService
) -> None:
    draft = replace(_draft(session_factory, ids, CSV), update_balance=True)
    result = bulk.save(ids["a"], draft.rows, draft.to_context())
    assert result.saved
    balance = _balance(session_factory, ids["a"])
    assert balance == Decimal("5900.00") and isinstance(balance, Decimal)
    assert len(_histories(session_factory)) == 1


def test_skip_and_error_counts_in_history(
    session_factory: sessionmaker[Session], ids: dict[str, int], bulk: BulkEditService
) -> None:
    text = CSV + "2026-04-01,-100,昼食,支出,900\n2026-04-03,abc,err,支出,1\n"
    draft = _draft(session_factory, ids, text)
    result = bulk.save(ids["a"], draft.rows, draft.to_context())
    assert result.saved
    (history,) = _histories(session_factory)
    assert (history.import_count, history.skip_count, history.error_count) == (2, 1, 1)


def test_user_deleted_and_added_rows_affect_only_import_count(
    session_factory: sessionmaker[Session], ids: dict[str, int], bulk: BulkEditService
) -> None:
    draft = _draft(session_factory, ids, CSV)
    added = BulkRowDraft(
        row_no=99,
        state=BulkRowState.NEW,
        transaction_date=date(2026, 4, 9),
        type=TransactionType.EXPENSE,
        amount=Decimal("-1"),
        memo="追加",
    )
    rows = (draft.rows[0], added)  # 2行目を削除し、1行を追加
    assert bulk.save(ids["a"], rows, draft.to_context()).saved
    (history,) = _histories(session_factory)
    assert (history.import_count, history.skip_count, history.error_count) == (2, 0, 0)


def test_transfer_row_saved_as_pair_and_counts_once(
    session_factory: sessionmaker[Session], ids: dict[str, int], bulk: BulkEditService
) -> None:
    text = "日付,金額,摘要,区分,残高\n2026-04-01,-300,移動,振替,700\n"
    draft = _draft(session_factory, ids, text)
    rows = tuple(replace(row, transfer_account_id=ids["b"]) for row in draft.rows)
    assert bulk.save(ids["a"], rows, draft.to_context()).saved
    with session_factory() as session:
        transactions = session.scalars(select(Transaction).order_by(Transaction.id)).all()
        assert len(transactions) == 2
        assert {t.account_id for t in transactions} == {ids["a"], ids["b"]}
        assert sorted(t.amount for t in transactions) == [Decimal("-300"), Decimal("300")]
        assert all(t.linked_transaction_id is not None for t in transactions)
    (history,) = _histories(session_factory)
    assert history.import_count == 1


def test_transfer_without_destination_is_cell_error_and_saves_nothing(
    session_factory: sessionmaker[Session], ids: dict[str, int], bulk: BulkEditService
) -> None:
    text = "日付,金額,摘要,区分,残高\n2026-04-01,-300,移動,振替,700\n"
    draft = replace(_draft(session_factory, ids, text), update_balance=True)
    result = bulk.save(ids["a"], draft.rows, draft.to_context())
    assert not result.saved
    assert [(e.row_no, e.field) for e in result.errors] == [(2, "transfer_account_id")]
    assert _count_transactions(session_factory) == 0
    assert _histories(session_factory) == []
    assert _balance(session_factory, ids["a"]) == Decimal("1000")


def test_validation_error_saves_nothing(
    session_factory: sessionmaker[Session], ids: dict[str, int], bulk: BulkEditService
) -> None:
    draft = _draft(session_factory, ids, CSV)
    bad = replace(draft.rows[1], amount=Decimal("0"))
    result = bulk.save(ids["a"], (draft.rows[0], bad), draft.to_context())
    assert not result.saved and result.errors
    assert _count_transactions(session_factory) == 0 and _histories(session_factory) == []


def test_stale_balance_rejects_whole_save(
    session_factory: sessionmaker[Session], ids: dict[str, int], bulk: BulkEditService
) -> None:
    draft = replace(_draft(session_factory, ids, CSV), update_balance=True)
    with session_factory() as session:
        account = session.get(Account, ids["a"])
        assert account is not None
        account.current_balance = Decimal("1234")
        session.commit()
    with pytest.raises(ImportBalanceConflictError, match=STALE_MESSAGE):
        bulk.save(ids["a"], draft.rows, draft.to_context())
    assert _count_transactions(session_factory) == 0 and _histories(session_factory) == []
    assert _balance(session_factory, ids["a"]) == Decimal("1234")


def test_stale_balance_ignored_when_not_updating(
    session_factory: sessionmaker[Session], ids: dict[str, int], bulk: BulkEditService
) -> None:
    draft = _draft(session_factory, ids, CSV)
    with session_factory() as session:
        account = session.get(Account, ids["a"])
        assert account is not None
        account.current_balance = Decimal("1234")
        session.commit()
    assert bulk.save(ids["a"], draft.rows, draft.to_context()).saved
    assert _balance(session_factory, ids["a"]) == Decimal("1234")


def test_failure_in_history_rolls_back_rows_and_balance(
    session_factory: sessionmaker[Session],
    ids: dict[str, int],
    bulk: BulkEditService,
    caplog: pytest.LogCaptureFixture,
) -> None:
    draft = replace(_draft(session_factory, ids, CSV), update_balance=True)
    context = replace(draft.to_context(), csv_format_id=999999)  # FK違反で履歴登録が失敗
    with pytest.raises(ApplicationError):
        bulk.save(ids["a"], draft.rows, context)
    assert _count_transactions(session_factory) == 0
    assert _histories(session_factory) == []
    assert _balance(session_factory, ids["a"]) == Decimal("1000")


def test_failure_log_has_counts_and_reason_but_no_csv_content(
    session_factory: sessionmaker[Session],
    ids: dict[str, int],
    bulk: BulkEditService,
    tmp_path: Path,
) -> None:
    draft = _draft(session_factory, ids, CSV)
    context = replace(draft.to_context(), csv_format_id=999999)
    with pytest.raises(ApplicationError):
        bulk.save(ids["a"], draft.rows, context)
    shutdown_logging()
    log = (tmp_path / "logs" / "app.log").read_text(encoding="utf-8")
    assert "CSV取込の保存に失敗しました" in log and "reason=" in log
    assert "昼食" not in log and "給与" not in log


def test_all_duplicates_without_balance_update_saves_nothing(
    session_factory: sessionmaker[Session], ids: dict[str, int], bulk: BulkEditService
) -> None:
    draft = _draft(session_factory, ids, CSV)
    assert bulk.save(ids["a"], draft.rows, draft.to_context()).saved
    again = _draft(session_factory, ids, CSV)
    assert again.rows == () and again.skip_count == 2
    result = bulk.save(ids["a"], again.rows, again.to_context())
    assert not result.saved
    assert len(_histories(session_factory)) == 1


def test_all_duplicates_with_balance_update_updates_balance_and_history(
    session_factory: sessionmaker[Session], ids: dict[str, int], bulk: BulkEditService
) -> None:
    first = _draft(session_factory, ids, CSV)
    assert bulk.save(ids["a"], first.rows, first.to_context()).saved
    again = replace(_draft(session_factory, ids, CSV), update_balance=True)
    assert bulk.save(ids["a"], again.rows, again.to_context()).saved
    assert _balance(session_factory, ids["a"]) == Decimal("5900.00")
    histories = _histories(session_factory)
    assert [(h.import_count, h.skip_count) for h in histories] == [(2, 0), (0, 2)]


def test_save_without_context_does_not_write_history(
    session_factory: sessionmaker[Session], ids: dict[str, int], bulk: BulkEditService
) -> None:
    draft = _draft(session_factory, ids, CSV)
    assert bulk.save(ids["a"], draft.rows).saved
    assert _histories(session_factory) == []
    assert _balance(session_factory, ids["a"]) == Decimal("1000")


def test_inconsistent_context_is_programming_error(
    session_factory: sessionmaker[Session], ids: dict[str, int], bulk: BulkEditService
) -> None:
    draft = _draft(session_factory, ids, CSV)
    with pytest.raises(ValueError):
        bulk.save(ids["a"], draft.rows, replace(draft.to_context(), account_id=ids["b"]))
    with pytest.raises(ValueError):
        bulk.save(
            ids["a"], draft.rows, ImportContext(ids["a"], ids["fmt"], "x.csv", update_balance=True)
        )
    assert _count_transactions(session_factory) == 0
