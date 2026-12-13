"""設計書 11.1 のログ対象が記録されること、機密情報が出ないことを確認するテスト。"""

from __future__ import annotations

import logging
from collections.abc import Iterator
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import Engine
from sqlalchemy.orm import Session, sessionmaker

from app.exceptions import ApplicationError
from app.logger import ROOT_LOGGER_NAME, setup_logging, shutdown_logging
from app.models.account import Account
from app.models.enums import CategoryType, CsvFieldName, TransactionType
from app.models.master import AccountType, Owner
from app.schemas.account import AccountBalanceUpdate
from app.schemas.bulk_edit import BulkRowDraft, BulkRowState
from app.schemas.csv_format import CsvFormatCreate
from app.schemas.master import (
    AccountTypeCreate,
    CategoryCreate,
    OwnerCreate,
    OwnerUpdate,
)
from app.schemas.transaction import (
    TransactionCreate,
    TransferCreate,
    TransferUpdate,
)
from app.services.account_service import AccountService
from app.services.account_type_service import AccountTypeService
from app.services.bulk_edit_service import BulkEditService
from app.services.category_service import CategoryService
from app.services.csv_format_service import CsvFormatService
from app.services.csv_import_service import CsvImportService
from app.services.owner_service import OwnerService
from app.services.transaction_service import TransactionService
from app.services.transfer_service import TransferService
from tests.services.test_csv_import_service import make_format

SECRET_MEMO = "秘密のメモXYZ"
SECRET_AMOUNT = "-98765"


@pytest.fixture(autouse=True)
def _isolated_logging(tmp_path: Path) -> Iterator[None]:
    shutdown_logging()
    setup_logging(tmp_path / "logs" / "app.log")
    yield
    shutdown_logging()


@pytest.fixture
def app_log(caplog: pytest.LogCaptureFixture) -> Iterator[pytest.LogCaptureFixture]:
    root = logging.getLogger(ROOT_LOGGER_NAME)
    root.addHandler(caplog.handler)
    caplog.set_level(logging.INFO, logger=ROOT_LOGGER_NAME)
    yield caplog
    root.removeHandler(caplog.handler)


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
    return result


def _text(log: pytest.LogCaptureFixture) -> str:
    return "\n".join(record.getMessage() for record in log.records)


def test_master_crud_success_and_failure(
    session_factory: sessionmaker[Session], app_log: pytest.LogCaptureFixture
) -> None:
    owners = OwnerService(session_factory)
    owner = owners.create_owner(OwnerCreate(name="家族"))
    owners.update_owner(owner.id, OwnerUpdate(name="家族2", display_order=2))
    owners.deactivate_owner(owner.id)
    owners.activate_owner(owner.id)
    AccountTypeService(session_factory).create_account_type(AccountTypeCreate(name="種別X"))
    CategoryService(session_factory).create_category(
        CategoryCreate(name="食費", type=CategoryType.EXPENSE)
    )
    fmt = CsvFormatService(session_factory).create_format(
        CsvFormatCreate(name="fmt", encoding="UTF-8")
    )
    text = _text(app_log)
    for expected in ["名義作成: 成功", "名義更新: 成功", "名義無効化: 成功", "名義再有効化: 成功"]:
        assert expected in text
    assert "口座種作成: 成功" in text
    assert "カテゴリ作成: 成功" in text
    assert f"CSVフォーマット作成: 成功 id={fmt.id}" in text
    # 名称そのものは出さない
    assert "家族" not in text

    with pytest.raises(ApplicationError):
        owners.update_owner(99999, OwnerUpdate(name="x", display_order=0))
    failure = [r for r in app_log.records if "名義更新: 失敗" in r.getMessage()]
    assert failure and failure[0].levelno == logging.WARNING
    assert "id=99999" in failure[0].getMessage()
    assert "EntityNotFoundError" in failure[0].getMessage()


def test_account_and_balance_logs(
    session_factory: sessionmaker[Session],
    ids: dict[str, int],
    app_log: pytest.LogCaptureFixture,
) -> None:
    service = AccountService(session_factory)
    service.update_balance(AccountBalanceUpdate(account_id=ids["a"], new_balance=Decimal("1234")))
    text = _text(app_log)
    assert f"account_id={ids['a']}" in text
    assert "previous_balance=1000" in text and "new_balance=1234" in text
    app_log.clear()
    with pytest.raises(ApplicationError):
        service.update_balance(AccountBalanceUpdate(account_id=99999, new_balance=Decimal("1")))
    assert "残高手動更新: 失敗 id=99999" in _text(app_log)


def test_transaction_failure_log_has_no_sensitive_values(
    session_factory: sessionmaker[Session],
    ids: dict[str, int],
    app_log: pytest.LogCaptureFixture,
) -> None:
    service = TransactionService(session_factory)
    data = TransactionCreate(
        account_id=99999,
        transaction_date=date(2026, 4, 1),
        type=TransactionType.EXPENSE,
        amount=Decimal(SECRET_AMOUNT),
        category_id=None,
        memo=SECRET_MEMO,
    )
    with pytest.raises(ApplicationError):
        service.create(data)
    text = _text(app_log)
    assert "明細登録: 失敗" in text
    assert SECRET_MEMO not in text and "98765" not in text


def test_transfer_pair_logs(
    session_factory: sessionmaker[Session],
    ids: dict[str, int],
    app_log: pytest.LogCaptureFixture,
) -> None:
    service = TransferService(session_factory)
    created = service.create(
        TransferCreate(
            amount=Decimal("5555"),
            from_account_id=ids["a"],
            to_account_id=ids["b"],
            transaction_date=date(2026, 4, 1),
            memo=SECRET_MEMO,
        )
    )
    service.update(
        created.outgoing.id,
        TransferUpdate(
            amount=Decimal("6666"),
            from_account_id=ids["a"],
            to_account_id=ids["b"],
            transaction_date=date(2026, 4, 2),
            memo=SECRET_MEMO,
        ),
    )
    service.delete(created.outgoing.id)
    text = _text(app_log)
    assert "振替" in text
    transfer_records = [r for r in app_log.records if r.name.endswith("services.transfer")]
    assert len(transfer_records) >= 3
    assert SECRET_MEMO not in text and "5555" not in text and "6666" not in text
    app_log.clear()
    with pytest.raises(ApplicationError):
        service.delete(99999)
    assert "振替削除: 失敗 id=99999" in _text(app_log)


CSV = f"日付,金額,摘要,残高\n2026-04-01,{SECRET_AMOUNT},{SECRET_MEMO},900\n"


def test_csv_import_logs_without_row_content(
    session_factory: sessionmaker[Session],
    ids: dict[str, int],
    app_log: pytest.LogCaptureFixture,
) -> None:
    fmt_id = make_format(
        session_factory,
        [
            ("日付", CsvFieldName.TRANSACTION_DATE, None),
            ("金額", CsvFieldName.AMOUNT, None),
            ("摘要", CsvFieldName.MEMO, None),
            ("残高", CsvFieldName.BALANCE, None),
        ],
    )
    service = CsvImportService(session_factory)
    analysis = service.analyze(ids["a"], fmt_id, "bank.csv", CSV.encode("utf-8"))
    draft = service.to_import_draft(analysis)
    result = BulkEditService(session_factory).save(ids["a"], draft.rows, draft.to_context())
    assert result.saved
    text = _text(app_log)
    assert "CSV取込を開始します" in text and "bank.csv" not in text
    assert "CSVを解析しました" in text and "total=1" in text
    assert "CSV取込を完了しました" in text and "import=1" in text
    assert SECRET_MEMO not in text and "98765" not in text

    app_log.clear()
    with pytest.raises(ApplicationError):
        service.analyze(ids["a"], fmt_id, "bad.csv", "別ヘッダー\n1\n".encode())
    text = _text(app_log)
    assert "CSV解析: 失敗" in text
    assert "別ヘッダー" not in text


def test_csv_import_save_failure_logs_reason_only(
    session_factory: sessionmaker[Session],
    ids: dict[str, int],
    app_log: pytest.LogCaptureFixture,
) -> None:
    bulk = BulkEditService(session_factory)
    row = BulkRowDraft(
        row_no=1,
        state=BulkRowState.NEW,
        transaction_date=date(2026, 4, 1),
        type=TransactionType.EXPENSE,
        amount=Decimal(SECRET_AMOUNT),
        memo=SECRET_MEMO,
    )
    with pytest.raises(ApplicationError):
        bulk.save(99999, [row])
    text = _text(app_log)
    assert "一括編集の保存に失敗しました" in text and "account_id=99999" in text
    assert SECRET_MEMO not in text and "98765" not in text


def test_backup_and_restore_logs(tmp_path: Path, app_log: pytest.LogCaptureFixture) -> None:
    from tests.services.test_backup_service import _make_db, _service

    live = tmp_path / "live.db"
    _make_db(live, "current")
    service = _service(live, tmp_path)
    created = service.create_backup()
    service.restore_backup(created.filename)
    text = _text(app_log)
    assert "バックアップを作成しました" in text and created.filename in text
    assert "復元が完了しました" in text and "復元前の自動退避を作成しました" in text
    app_log.clear()
    with pytest.raises(ApplicationError):
        service.restore_backup("finance_backup_20200101_000000.db")
    assert any(r.levelno >= logging.WARNING for r in app_log.records)


def test_migration_status(engine: Engine) -> None:
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    from app.config import PROJECT_ROOT
    from app.migration_status import get_current_revision, get_head_revision, get_migration_status

    config = Config()
    config.set_main_option("script_location", str(PROJECT_ROOT / "alembic"))
    head = ScriptDirectory.from_config(config).get_current_head()
    assert head is not None and get_head_revision() == head
    assert get_current_revision(engine) is None  # create_all のみ。alembic_version なし
    assert not get_migration_status(engine).is_up_to_date
    with engine.begin() as connection:
        connection.exec_driver_sql("CREATE TABLE alembic_version (version_num VARCHAR(32))")
        connection.exec_driver_sql("INSERT INTO alembic_version VALUES (?)", (head,))
    assert get_migration_status(engine).is_up_to_date
