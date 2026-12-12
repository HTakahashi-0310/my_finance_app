"""CsvImportService(全行解析・重複検知)のテスト。"""

from __future__ import annotations

import logging
import time
from collections.abc import Iterator
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy.orm import Session, sessionmaker

from app.config import CSV_IMPORT_MAX_BYTES, CSV_IMPORT_MAX_ROWS
from app.exceptions import CsvFormatError, EntityNotFoundError, ValidationError
from app.logger import ROOT_LOGGER_NAME, setup_logging, shutdown_logging
from app.models.account import Account
from app.models.enums import CsvAmountMode, CsvFieldName, TransactionType
from app.models.master import AccountType, Owner
from app.models.transaction import Transaction
from app.schemas.bulk_edit import BulkRowState
from app.schemas.csv_format import CsvFormatColumnCreate, CsvFormatCreate
from app.schemas.csv_import import CsvImportAnalysis, CsvImportRowStatus
from app.services.bulk_edit_service import BulkEditService
from app.services.csv_format_service import CsvFormatService
from app.services.csv_import_service import CsvImportService

READY = CsvImportRowStatus.READY
CAND = CsvImportRowStatus.TRANSFER_CANDIDATE
DUP_EX = CsvImportRowStatus.DUPLICATE_EXISTING
DUP_FILE = CsvImportRowStatus.DUPLICATE_IN_FILE
ERROR = CsvImportRowStatus.ERROR

TYPE_MAP = {"収入": "INCOME", "支出": "EXPENSE", "振替": "TRANSFER"}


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
        for key, name, active in [
            ("a", "口座A", True),
            ("b", "口座B", True),
            ("off", "停止", False),
        ]:
            account = Account(
                name=name,
                account_type_id=account_type.id,
                owner_id=owner.id,
                current_balance=Decimal("0"),
                display_order=1,
                is_active=active,
            )
            session.add(account)
            session.flush()
            result[key] = account.id
        session.commit()
        return result


@pytest.fixture
def service(session_factory: sessionmaker[Session]) -> CsvImportService:
    return CsvImportService(session_factory)


def make_format(
    session_factory: sessionmaker[Session],
    columns: list[tuple[str, CsvFieldName, dict[str, Any] | None]],
    *,
    amount_mode: CsvAmountMode = CsvAmountMode.SIGNED_SINGLE,
    name: str = "fmt",
    encoding: str = "UTF-8",
    **kwargs: Any,
) -> int:
    format_service = CsvFormatService(session_factory)
    created = format_service.create_format(
        CsvFormatCreate(name=name, encoding=encoding, amount_mode=amount_mode, **kwargs)
    )
    for order, (column_name, field, rule) in enumerate(columns, start=1):
        format_service.add_column(
            created.id,
            CsvFormatColumnCreate(
                csv_column_name=column_name,
                field_name=field,
                transform_rule=rule,
                is_required=field
                in {
                    CsvFieldName.TRANSACTION_DATE,
                    CsvFieldName.AMOUNT,
                    CsvFieldName.DEBIT_AMOUNT,
                    CsvFieldName.CREDIT_AMOUNT,
                },
                sort_order=order,
            ),
        )
    return created.id


@pytest.fixture
def single_id(session_factory: sessionmaker[Session]) -> int:
    return make_format(
        session_factory,
        [
            ("日付", CsvFieldName.TRANSACTION_DATE, None),
            ("金額", CsvFieldName.AMOUNT, None),
            ("摘要", CsvFieldName.MEMO, None),
            ("残高", CsvFieldName.BALANCE, None),
        ],
    )


@pytest.fixture
def typed_id(session_factory: sessionmaker[Session]) -> int:
    return make_format(
        session_factory,
        [
            ("日付", CsvFieldName.TRANSACTION_DATE, None),
            ("金額", CsvFieldName.AMOUNT, None),
            ("摘要", CsvFieldName.MEMO, None),
            ("区分", CsvFieldName.TRANSACTION_TYPE, {"type": "value_map", "mapping": TYPE_MAP}),
        ],
        name="typed",
    )


@pytest.fixture
def dc_id(session_factory: sessionmaker[Session]) -> int:
    return make_format(
        session_factory,
        [
            ("日付", CsvFieldName.TRANSACTION_DATE, {"type": "date_format", "format": "%Y/%m/%d"}),
            ("出金", CsvFieldName.DEBIT_AMOUNT, None),
            ("入金", CsvFieldName.CREDIT_AMOUNT, None),
            ("摘要", CsvFieldName.MEMO, None),
        ],
        amount_mode=CsvAmountMode.DEBIT_CREDIT,
        name="dc",
    )


def csv_bytes(text: str) -> bytes:
    return text.encode("utf-8")


def add_existing(
    session_factory: sessionmaker[Session],
    account_id: int,
    day: date,
    amount: str,
    memo: str,
) -> None:
    with session_factory() as session:
        session.add(
            Transaction(
                account_id=account_id,
                type=TransactionType.INCOME if Decimal(amount) > 0 else TransactionType.EXPENSE,
                transaction_date=day,
                amount=Decimal(amount),
                memo=memo,
            )
        )
        session.commit()


def row_of(analysis: CsvImportAnalysis, row_no: int) -> Any:
    return next(row for row in analysis.rows if row.row_no == row_no)


# ---------------------------------------------------------------- 正常系


def test_signed_single_rows(service: CsvImportService, ids: dict[str, int], single_id: int) -> None:
    text = (
        '日付,金額,摘要,残高\n2026-04-01,"-1,200",  昼食　弁当 ,"10,000"\n2026-04-02,5000,給与,\n'
    )
    analysis = service.analyze(ids["a"], single_id, "a.csv", csv_bytes(text))
    assert analysis.headers == ("日付", "金額", "摘要", "残高")
    assert analysis.total_count == 2 and analysis.ready_count == 2
    first, second = analysis.rows
    assert first.row_no == 2 and second.row_no == 3
    assert first.status is READY and first.reasons == () and first.reason == ""
    assert first.transaction_date == date(2026, 4, 1)
    assert first.transaction_type is TransactionType.EXPENSE
    assert first.amount == Decimal("-1200") and isinstance(first.amount, Decimal)
    assert first.memo == "昼食 弁当"
    assert first.balance == Decimal("10000")
    assert first.source_values == ("2026-04-01", "-1,200", "  昼食　弁当 ", "10,000")
    assert second.transaction_type is TransactionType.INCOME and second.balance is None
    assert first.category_id is None


def test_quoted_field_with_delimiter_and_newline(
    service: CsvImportService, ids: dict[str, int], single_id: int
) -> None:
    text = '日付,金額,摘要,残高\n2026-04-01,-100,"店A, 支店\n二行目",\n2026-04-02,-200,x,\n'
    analysis = service.analyze(ids["a"], single_id, "a.csv", csv_bytes(text))
    assert analysis.ready_count == 2
    assert analysis.rows[0].memo == "店A, 支店 二行目"
    assert analysis.rows[1].row_no == 3  # 引用符内の改行は1レコード


def test_blank_rows_are_skipped(
    service: CsvImportService, ids: dict[str, int], single_id: int
) -> None:
    text = "日付,金額,摘要,残高\n\n2026-04-01,-100,x,\n,,,\n"
    analysis = service.analyze(ids["a"], single_id, "a.csv", csv_bytes(text))
    assert [row.row_no for row in analysis.rows] == [3]


def test_debit_credit_mode(service: CsvImportService, ids: dict[str, int], dc_id: int) -> None:
    text = '日付,出金,入金,摘要\n2025/12/5,"1,500",,買物\n2025/12/6,,"646,554",賞与\n'
    analysis = service.analyze(ids["a"], dc_id, "dc.csv", csv_bytes(text))
    out, inc = analysis.rows
    assert out.status is READY and out.amount == Decimal("-1500")
    assert out.transaction_type is TransactionType.EXPENSE
    assert out.transaction_date == date(2025, 12, 5)
    assert inc.amount == Decimal("646554") and inc.transaction_type is TransactionType.INCOME


def test_sample_mufg_csv_through_docs_layout(
    service: CsvImportService,
    ids: dict[str, int],
    session_factory: sessionmaker[Session],
) -> None:
    fid = make_format(
        session_factory,
        [
            ("日付", CsvFieldName.TRANSACTION_DATE, {"type": "date_format", "format": "%Y/%m/%d"}),
            ("支払い金額", CsvFieldName.DEBIT_AMOUNT, None),
            ("預かり金額", CsvFieldName.CREDIT_AMOUNT, None),
            ("摘要", CsvFieldName.MEMO, None),
            ("差引残高", CsvFieldName.BALANCE, None),
        ],
        amount_mode=CsvAmountMode.DEBIT_CREDIT,
        name="mufg",
        encoding="CP932",
    )
    sample = Path(__file__).resolve().parents[2] / "docs" / "sample_MUFG.csv"
    analysis = service.analyze(ids["a"], fid, sample.name, sample.read_bytes())
    assert analysis.total_count >= 1
    assert analysis.error_count == 0
    assert analysis.rows[0].balance == Decimal("1122132")


# ---------------------------------------------------------------- TRANSFER


def test_transfer_value_map_becomes_candidate_with_direction(
    service: CsvImportService, ids: dict[str, int], typed_id: int
) -> None:
    text = "日付,金額,摘要,区分\n2026-04-01,-3000,他行へ,振替\n2026-04-02,4000,他行から,振替\n"
    analysis = service.analyze(ids["a"], typed_id, "t.csv", csv_bytes(text))
    out, inc = analysis.rows
    assert out.status is CAND and out.transaction_type is TransactionType.TRANSFER
    assert out.amount == Decimal("-3000") and out.reasons == ()
    assert inc.status is CAND and inc.amount == Decimal("4000")
    assert analysis.transfer_candidate_count == 2 and analysis.importable_count == 2


def test_type_column_must_agree_with_sign_but_not_for_transfer(
    service: CsvImportService, ids: dict[str, int], typed_id: int
) -> None:
    text = (
        "日付,金額,摘要,区分\n"
        "2026-04-01,-3000,x,収入\n"
        "2026-04-02,100,y,支出\n"
        "2026-04-03,100,z,収入\n"
    )
    analysis = service.analyze(ids["a"], typed_id, "t.csv", csv_bytes(text))
    assert [row.status for row in analysis.rows] == [ERROR, ERROR, READY]
    assert "一致しません" in analysis.rows[0].reason


def test_unknown_type_value_is_row_error(
    service: CsvImportService, ids: dict[str, int], typed_id: int
) -> None:
    text = "日付,金額,摘要,区分\n2026-04-01,-3000,x,謎\n"
    analysis = service.analyze(ids["a"], typed_id, "t.csv", csv_bytes(text))
    assert analysis.rows[0].status is ERROR and "謎" in analysis.rows[0].reason


def test_transfer_in_debit_credit_mode(
    service: CsvImportService,
    ids: dict[str, int],
    session_factory: sessionmaker[Session],
) -> None:
    fid = make_format(
        session_factory,
        [
            ("日付", CsvFieldName.TRANSACTION_DATE, None),
            ("出金", CsvFieldName.DEBIT_AMOUNT, None),
            ("入金", CsvFieldName.CREDIT_AMOUNT, None),
            ("区分", CsvFieldName.TRANSACTION_TYPE, {"type": "value_map", "mapping": TYPE_MAP}),
        ],
        amount_mode=CsvAmountMode.DEBIT_CREDIT,
        name="dct",
    )
    text = "日付,出金,入金,区分\n2026-04-01,500,,振替\n2026-04-02,,700,振替\n2026-04-03,,700,支出\n"
    analysis = service.analyze(ids["a"], fid, "t.csv", csv_bytes(text))
    assert [row.status for row in analysis.rows] == [CAND, CAND, ERROR]
    assert analysis.rows[0].amount == Decimal("-500") and analysis.rows[1].amount == Decimal("700")


# ---------------------------------------------------------------- 行エラー


def test_debit_credit_row_errors(
    service: CsvImportService, ids: dict[str, int], dc_id: int
) -> None:
    text = (
        "日付,出金,入金,摘要\n"
        "2026/04/01,100,200,両方\n"
        "2026/04/02,,,両空\n"
        "2026/04/03,0,,ゼロ\n"
        "2026/04/04,,0,ゼロ入金\n"
        "2026/04/05,100,,正常\n"
    )
    analysis = service.analyze(ids["a"], dc_id, "d.csv", csv_bytes(text))
    assert [row.status for row in analysis.rows] == [ERROR, ERROR, ERROR, ERROR, READY]
    assert "両方に値" in analysis.rows[0].reason
    assert "両方が空" in analysis.rows[1].reason
    assert "0" in analysis.rows[2].reason and "0" in analysis.rows[3].reason
    assert analysis.error_count == 4


def test_date_amount_and_zero_errors(
    service: CsvImportService, ids: dict[str, int], single_id: int
) -> None:
    text = (
        "日付,金額,摘要,残高\n"
        "2026-13-01,-100,日付不正,\n"
        "2026-04-01,abc,金額不正,\n"
        "2026-04-02,0,ゼロ,\n"
        "2026-04-03,-100.123,小数3桁,\n"
        "2026-04-04,-100,残高不正,xyz\n"
        ",-100,日付空,\n"
    )
    analysis = service.analyze(ids["a"], single_id, "e.csv", csv_bytes(text))
    assert all(row.status is ERROR for row in analysis.rows)
    assert len(analysis.rows) == 6
    assert "小数" in analysis.rows[3].reason
    assert all(row.reasons for row in analysis.rows)
    # 複数の問題は理由に全部入る
    both = service.analyze(ids["a"], single_id, "e.csv", csv_bytes("日付,金額,摘要,残高\nx,y,,\n"))
    assert len(both.rows[0].reasons) == 2


def test_sign_by_column_conflict_is_row_error(
    service: CsvImportService,
    ids: dict[str, int],
    session_factory: sessionmaker[Session],
) -> None:
    fid = make_format(
        session_factory,
        [
            ("日付", CsvFieldName.TRANSACTION_DATE, None),
            (
                "金額",
                CsvFieldName.AMOUNT,
                {
                    "type": "sign_by_column",
                    "column": "入払",
                    "mapping": {"入金": "INCOME", "出金": "EXPENSE"},
                },
            ),
        ],
        name="sbc",
    )
    text = "日付,金額,入払\n2026-04-01,100,出金\n2026-04-02,-100,入金\n2026-04-03,100,不明\n"
    analysis = service.analyze(ids["a"], fid, "s.csv", csv_bytes(text))
    assert analysis.rows[0].amount == Decimal("-100") and analysis.rows[0].status is READY
    assert analysis.rows[1].status is ERROR and analysis.rows[2].status is ERROR


# ---------------------------------------------------------------- 上限・拒否


def test_file_size_limit(service: CsvImportService, ids: dict[str, int], single_id: int) -> None:
    with pytest.raises(CsvFormatError):
        service.analyze(ids["a"], single_id, "big.csv", b"x" * (CSV_IMPORT_MAX_BYTES + 1))
    with pytest.raises(CsvFormatError):
        service.analyze(ids["a"], single_id, "empty.csv", b"")


def test_row_limit(service: CsvImportService, ids: dict[str, int], single_id: int) -> None:
    body = "日付,金額,摘要,残高\n" + "".join(
        f"2026-04-01,-{i + 1},m{i},\n" for i in range(CSV_IMPORT_MAX_ROWS + 1)
    )
    with pytest.raises(CsvFormatError, match="行数"):
        service.analyze(ids["a"], single_id, "rows.csv", csv_bytes(body))


def test_header_and_mapping_errors(
    service: CsvImportService, ids: dict[str, int], single_id: int
) -> None:
    with pytest.raises(CsvFormatError):
        service.analyze(ids["a"], single_id, "h.csv", csv_bytes("日付,摘要\n2026-04-01,x\n"))
    with pytest.raises(CsvFormatError):
        service.analyze(ids["a"], single_id, "h.csv", csv_bytes("日付,日付,金額\n1,2,3\n"))
    with pytest.raises(CsvFormatError):
        service.analyze(ids["a"], single_id, "h.csv", "日付,金額".encode("cp932"))  # UTF-8以外


def test_missing_reference_column_is_rejected(
    service: CsvImportService,
    ids: dict[str, int],
    session_factory: sessionmaker[Session],
) -> None:
    fid = make_format(
        session_factory,
        [
            ("日付", CsvFieldName.TRANSACTION_DATE, None),
            ("金額", CsvFieldName.AMOUNT, None),
            (
                "摘要",
                CsvFieldName.MEMO,
                {"type": "combine_columns", "columns": ["内容"], "separator": " "},
            ),
        ],
        name="ref",
    )
    with pytest.raises(CsvFormatError, match="内容"):
        service.analyze(ids["a"], fid, "r.csv", csv_bytes("日付,金額,摘要\n2026-04-01,-1,x\n"))


def test_rejects_missing_or_inactive_account_and_format(
    service: CsvImportService,
    ids: dict[str, int],
    single_id: int,
    session_factory: sessionmaker[Session],
) -> None:
    data = csv_bytes("日付,金額,摘要,残高\n2026-04-01,-1,x,\n")
    with pytest.raises(ValidationError):
        service.analyze(ids["off"], single_id, "a.csv", data)
    with pytest.raises(EntityNotFoundError):
        service.analyze(99999, single_id, "a.csv", data)
    with pytest.raises(EntityNotFoundError):
        service.analyze(ids["a"], 99999, "a.csv", data)
    CsvFormatService(session_factory).deactivate_format(single_id)
    with pytest.raises(ValidationError):
        service.analyze(ids["a"], single_id, "a.csv", data)


# ---------------------------------------------------------------- 重複


def test_duplicate_with_existing_transaction(
    service: CsvImportService,
    ids: dict[str, int],
    single_id: int,
    session_factory: sessionmaker[Session],
) -> None:
    add_existing(session_factory, ids["a"], date(2026, 4, 1), "-1200", "昼食")
    add_existing(session_factory, ids["b"], date(2026, 4, 2), "-300", "別口座")
    text = (
        "日付,金額,摘要,残高\n"
        "2026-04-01,-1200,昼食,\n"  # 重複
        "2026-04-01,1200,昼食,\n"  # 符号違いは重複でない
        "2026-04-02,-300,別口座,\n"  # 別口座の明細とは重複でない
        "2026-04-03,-1200,昼食,\n"  # 日付違い
    )
    analysis = service.analyze(ids["a"], single_id, "d.csv", csv_bytes(text))
    assert [row.status for row in analysis.rows] == [DUP_EX, READY, READY, READY]
    assert "既存" in analysis.rows[0].reason
    assert analysis.duplicate_existing_count == 1 and analysis.duplicate_count == 1
    # 重複行も解析値は保持される
    assert analysis.rows[0].amount == Decimal("-1200")


def test_duplicate_within_file_marks_later_rows(
    service: CsvImportService, ids: dict[str, int], single_id: int
) -> None:
    text = (
        "日付,金額,摘要,残高\n"
        "2026-04-01,-100,x,\n"
        "2026-04-01,-100,x,\n"
        "2026-04-02,-100,x,\n"
        "2026-04-01,-100,x,\n"
    )
    analysis = service.analyze(ids["a"], single_id, "d.csv", csv_bytes(text))
    assert [row.status for row in analysis.rows] == [READY, DUP_FILE, READY, DUP_FILE]
    assert "2行目と重複" in analysis.rows[1].reason
    assert analysis.rows[3].duplicate_of_row_no == 2
    assert analysis.duplicate_in_file_count == 2


def test_error_rows_do_not_register_duplicate_keys(
    service: CsvImportService, ids: dict[str, int], single_id: int
) -> None:
    text = "日付,金額,摘要,残高\n2026-04-01,-100,x,zzz\n2026-04-01,-100,x,\n"
    analysis = service.analyze(ids["a"], single_id, "d.csv", csv_bytes(text))
    assert [row.status for row in analysis.rows] == [ERROR, READY]


def test_memo_blank_vs_space_difference(
    service: CsvImportService,
    ids: dict[str, int],
    single_id: int,
    session_factory: sessionmaker[Session],
) -> None:
    add_existing(session_factory, ids["a"], date(2026, 4, 1), "-100", "")
    add_existing(session_factory, ids["a"], date(2026, 4, 2), "-100", "a b")
    text = (
        "日付,金額,摘要,残高\n"
        "2026-04-01,-100,,\n"  # 空 == 空
        '2026-04-01,-100,"   ",\n'  # 空白のみは正規化で空になり、既存と重複
        "2026-04-01,-100,x,\n"  # memo違い
        "2026-04-02,-100,a   b,\n"  # 連続空白は正規化され既存と一致
        "2026-04-02,-100,ab,\n"  # 空白の有無の差は別物
    )
    analysis = service.analyze(ids["a"], single_id, "m.csv", csv_bytes(text))
    assert [row.status for row in analysis.rows] == [DUP_EX, DUP_EX, READY, DUP_EX, READY]
    assert analysis.rows[1].memo == ""


def test_in_file_duplicate_uses_normalized_memo(
    service: CsvImportService, ids: dict[str, int], single_id: int
) -> None:
    text = "日付,金額,摘要,残高\n2026-04-01,-100,a b,\n2026-04-01,-100,  a　　b ,\n"
    analysis = service.analyze(ids["a"], single_id, "m.csv", csv_bytes(text))
    assert [row.status for row in analysis.rows] == [READY, DUP_FILE]


def test_transfer_candidate_duplicates_use_import_account_key(
    service: CsvImportService,
    ids: dict[str, int],
    typed_id: int,
    session_factory: sessionmaker[Session],
) -> None:
    add_existing(session_factory, ids["a"], date(2026, 4, 1), "-3000", "他行へ")
    text = (
        "日付,金額,摘要,区分\n"
        "2026-04-01,-3000,他行へ,振替\n"  # 取込先口座側のキーが既存と一致
        "2026-04-02,-500,同一,振替\n"
        "2026-04-02,-500,同一,振替\n"  # ファイル内重複
        "2026-04-02,500,同一,振替\n"  # 符号違いは別
    )
    analysis = service.analyze(ids["a"], typed_id, "t.csv", csv_bytes(text))
    assert [row.status for row in analysis.rows] == [DUP_EX, CAND, DUP_FILE, CAND]
    assert analysis.rows[0].transaction_type is TransactionType.TRANSFER


# ---------------------------------------------------------------- ImportDraft


def test_to_import_draft_includes_only_ready_and_candidates(
    service: CsvImportService,
    ids: dict[str, int],
    typed_id: int,
    session_factory: sessionmaker[Session],
) -> None:
    add_existing(session_factory, ids["a"], date(2026, 4, 5), "-1", "既存")
    text = (
        "日付,金額,摘要,区分\n"
        "2026-04-01,-100,通常,支出\n"
        "2026-04-02,-3000,振替出金,振替\n"
        "2026-04-03,abc,エラー,支出\n"
        "2026-04-01,-100,通常,支出\n"
        "2026-04-05,-1,既存,支出\n"
        "2026-04-06,200,振替入金,振替\n"
    )
    analysis = service.analyze(ids["a"], typed_id, "mix.csv", csv_bytes(text))
    now = datetime(2026, 4, 30, 12, 0)
    draft = service.to_import_draft(analysis, created_at=now)
    assert draft.account_id == ids["a"] and draft.csv_format_id == typed_id
    assert draft.source_file_name == "mix.csv" and draft.created_at == now
    assert [row.row_no for row in draft.rows] == [2, 3, 7]
    assert all(
        row.state is BulkRowState.NEW and row.transfer_account_id is None for row in draft.rows
    )
    assert [row.type for row in draft.rows] == [
        TransactionType.EXPENSE,
        TransactionType.TRANSFER,
        TransactionType.TRANSFER,
    ]
    assert [row.amount for row in draft.rows] == [Decimal("-100"), Decimal("-3000"), Decimal("200")]
    assert draft.rows[1].memo == "振替出金" and draft.rows[1].category_id is None


def test_transfer_candidate_draft_requires_transfer_account_in_bulk_validation(
    service: CsvImportService,
    ids: dict[str, int],
    typed_id: int,
    session_factory: sessionmaker[Session],
) -> None:
    text = "日付,金額,摘要,区分\n2026-04-02,-3000,振替出金,振替\n"
    draft = service.to_import_draft(service.analyze(ids["a"], typed_id, "t.csv", csv_bytes(text)))
    result = BulkEditService(session_factory).validate(ids["a"], draft.rows)
    assert not result.can_save
    assert [(error.row_no, error.field) for error in result.errors] == [(2, "transfer_account_id")]


# ---------------------------------------------------------------- 性能・ログ


def test_5000_rows_finish_in_reasonable_time(
    service: CsvImportService,
    ids: dict[str, int],
    single_id: int,
    session_factory: sessionmaker[Session],
) -> None:
    for i in range(50):
        add_existing(session_factory, ids["a"], date(2026, 1, 1), f"-{i + 1}", f"m{i}")
    lines = ["日付,金額,摘要,残高"]
    for i in range(CSV_IMPORT_MAX_ROWS):
        lines.append(f'2026-01-{i % 28 + 1:02d},-{i + 1},memo {i},"{i + 1:,}"')
    started = time.perf_counter()
    analysis = service.analyze(ids["a"], single_id, "big.csv", csv_bytes("\n".join(lines) + "\n"))
    elapsed = time.perf_counter() - started
    assert analysis.total_count == CSV_IMPORT_MAX_ROWS
    assert analysis.ready_count + analysis.duplicate_count == CSV_IMPORT_MAX_ROWS
    assert elapsed < 10.0


def test_log_has_counts_only(
    service: CsvImportService,
    ids: dict[str, int],
    single_id: int,
    caplog: pytest.LogCaptureFixture,
) -> None:
    root = logging.getLogger(ROOT_LOGGER_NAME)
    root.addHandler(caplog.handler)
    caplog.set_level(logging.INFO, logger=ROOT_LOGGER_NAME)
    try:
        service.analyze(
            ids["a"],
            single_id,
            "secret_name.csv",
            csv_bytes("日付,金額,摘要,残高\n2026-04-01,-100,極秘メモ,\n"),
        )
    finally:
        root.removeHandler(caplog.handler)
    text = " ".join(record.getMessage() for record in caplog.records)
    assert "total=1" in text and "ready=1" in text
    assert "極秘メモ" not in text and "secret_name" not in text and "-100" not in text


# ---------------------------------------------------------------- 残高の採用行 (P6-06)


def test_balance_adopts_latest_date_row(
    service: CsvImportService, ids: dict[str, int], single_id: int
) -> None:
    text = (
        "日付,金額,摘要,残高\n"
        "2026-04-03,-100,c,7000\n"
        "2026-04-01,-100,a,9000\n"
        "2026-04-02,-100,b,8000\n"
    )
    analysis = service.analyze(ids["a"], single_id, "b.csv", csv_bytes(text))
    adoption = analysis.balance_adoption
    assert adoption is not None
    assert (adoption.row_no, adoption.balance) == (2, Decimal("7000"))
    assert isinstance(adoption.balance, Decimal)
    assert adoption.previous_balance == Decimal("0")


def test_balance_same_date_adopts_last_row(
    service: CsvImportService, ids: dict[str, int], single_id: int
) -> None:
    text = "日付,金額,摘要,残高\n2026-04-01,-100,a,9000\n2026-04-01,-200,b,8800\n"
    adoption = service.analyze(ids["a"], single_id, "b.csv", csv_bytes(text)).balance_adoption
    assert adoption is not None and (adoption.row_no, adoption.balance) == (3, Decimal("8800"))


def test_balance_includes_duplicate_rows(
    service: CsvImportService,
    ids: dict[str, int],
    single_id: int,
    session_factory: sessionmaker[Session],
) -> None:
    add_existing(session_factory, ids["a"], date(2026, 4, 2), "-100", "b")
    text = (
        "日付,金額,摘要,残高\n2026-04-01,-100,a,9000\n2026-04-02,-100,b,8000\n"
        "2026-04-02,-100,b,7500\n"
    )
    analysis = service.analyze(ids["a"], single_id, "b.csv", csv_bytes(text))
    assert [row.status for row in analysis.rows] == [READY, DUP_EX, DUP_EX]
    adoption = analysis.balance_adoption
    assert adoption is not None and (adoption.row_no, adoption.balance) == (4, Decimal("7500"))
    assert analysis.skip_count == 2


def test_balance_excludes_error_blank_and_unparsable_rows(
    service: CsvImportService, ids: dict[str, int], single_id: int
) -> None:
    text = (
        "日付,金額,摘要,残高\n"
        "2026-04-01,-100,a,9000\n"
        "2026-04-05,abc,err,1\n"
        "2026-04-04,-100,blank,\n"
        "2026-04-03,-100,bad,xyz\n"
    )
    analysis = service.analyze(ids["a"], single_id, "b.csv", csv_bytes(text))
    assert [row.status for row in analysis.rows] == [READY, ERROR, READY, ERROR]
    adoption = analysis.balance_adoption
    assert adoption is not None and (adoption.row_no, adoption.balance) == (2, Decimal("9000"))


def test_balance_none_without_balance_column_or_candidates(
    service: CsvImportService, ids: dict[str, int], typed_id: int, single_id: int
) -> None:
    no_column = "日付,金額,摘要,区分\n2026-04-01,-100,a,支出\n"
    assert (
        service.analyze(ids["a"], typed_id, "x.csv", csv_bytes(no_column)).balance_adoption is None
    )
    all_blank = "日付,金額,摘要,残高\n2026-04-01,-100,a,\n"
    assert (
        service.analyze(ids["a"], single_id, "x.csv", csv_bytes(all_blank)).balance_adoption is None
    )


def test_draft_carries_import_meta_and_defaults_to_no_balance_update(
    service: CsvImportService,
    ids: dict[str, int],
    single_id: int,
    session_factory: sessionmaker[Session],
) -> None:
    add_existing(session_factory, ids["a"], date(2026, 4, 1), "-100", "a")
    text = "日付,金額,摘要,残高\n2026-04-01,-100,a,9000\n2026-04-02,-50,b,8950\n2026-04-03,x,e,1\n"
    analysis = service.analyze(ids["a"], single_id, "m.csv", csv_bytes(text))
    draft = service.to_import_draft(analysis)
    assert (draft.skip_count, draft.error_count) == (1, 1)
    assert draft.update_balance is False
    assert draft.balance_adoption is not None and draft.balance_adoption.balance == Decimal("8950")
    context = draft.to_context()
    assert context.file_name == "m.csv" and context.account_id == ids["a"]
    assert context.update_balance is False
