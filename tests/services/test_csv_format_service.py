"""CsvFormatServiceのテスト。"""

from __future__ import annotations

import pytest
from sqlalchemy.orm import Session, sessionmaker

from app.exceptions import CsvFormatError, DuplicateMasterError, EntityNotFoundError
from app.models.enums import (
    CsvAmountMode,
    CsvFieldName,
    CsvNegativeFormat,
    CsvQuotingMode,
)
from app.schemas.csv_format import (
    CsvFormatColumnCreate,
    CsvFormatColumnUpdate,
    CsvFormatCreate,
    CsvFormatUpdate,
)
from app.services.csv_format_service import CsvFormatService


def create_format(service: CsvFormatService, name: str = "銀行CSV") -> int:
    return service.create_format(CsvFormatCreate(name=name, encoding="CP932")).id


def test_create_update_and_list_format(session_factory: sessionmaker[Session]) -> None:
    service = CsvFormatService(session_factory)
    csv_format_id = create_format(service)
    updated = service.update_format(
        csv_format_id,
        CsvFormatUpdate(
            name="銀行明細CSV",
            description="入出金明細",
            header_row_no=1,
            delimiter=",",
            encoding="CP932",
        ),
    )
    assert updated.name == "銀行明細CSV"
    assert updated.header_row_no == 1
    assert [item.name for item in service.list_formats()] == ["銀行明細CSV"]


def test_v3_settings_round_trip(session_factory: sessionmaker[Session]) -> None:
    service = CsvFormatService(session_factory)
    created = service.create_format(
        CsvFormatCreate(
            name="欧州形式CSV",
            encoding="UTF-8",
            delimiter=";",
            quote_char=None,
            quoting_mode=CsvQuotingMode.NONE,
            escape_char="\\",
            skip_initial_space=True,
            amount_mode=CsvAmountMode.DEBIT_CREDIT,
            thousands_separator=".",
            decimal_separator=",",
            currency_symbols=("€", "EUR"),
            negative_format=CsvNegativeFormat.PARENTHESES,
        )
    )
    loaded = service.get_format(created.id)
    assert loaded.quote_char is None
    assert loaded.quoting_mode is CsvQuotingMode.NONE
    assert loaded.escape_char == "\\"
    assert loaded.skip_initial_space is True
    assert loaded.amount_mode is CsvAmountMode.DEBIT_CREDIT
    assert loaded.thousands_separator == "."
    assert loaded.decimal_separator == ","
    assert loaded.currency_symbols == ("€", "EUR")
    assert loaded.negative_format is CsvNegativeFormat.PARENTHESES


def test_rejects_invalid_format_values(session_factory: sessionmaker[Session]) -> None:
    service = CsvFormatService(session_factory)
    invalid_items = (
        CsvFormatCreate(name=" ", encoding="UTF-8"),
        CsvFormatCreate(name="CSV", encoding="UTF-8", header_row_no=-1),
        CsvFormatCreate(name="CSV", encoding=" "),
        CsvFormatCreate(name="CSV", encoding="UTF-8", quote_char='""'),
        CsvFormatCreate(
            name="CSV",
            encoding="UTF-8",
            quoting_mode=CsvQuotingMode.NONE,
            quote_char='"',
        ),
        CsvFormatCreate(
            name="CSV",
            encoding="UTF-8",
            thousands_separator=",",
            decimal_separator=",",
        ),
    )
    for item in invalid_items:
        with pytest.raises(CsvFormatError):
            service.create_format(item)


def test_rejects_duplicate_format_name(session_factory: sessionmaker[Session]) -> None:
    service = CsvFormatService(session_factory)
    create_format(service)
    with pytest.raises(DuplicateMasterError):
        create_format(service, " 銀行CSV ")


def test_deactivate_and_activate_format(session_factory: sessionmaker[Session]) -> None:
    service = CsvFormatService(session_factory)
    csv_format_id = create_format(service)
    assert service.deactivate_format(csv_format_id).is_active is False
    assert service.list_formats() == ()
    assert len(service.list_formats(include_inactive=True)) == 1
    assert service.activate_format(csv_format_id).is_active is True


def test_add_update_and_delete_column(session_factory: sessionmaker[Session]) -> None:
    service = CsvFormatService(session_factory)
    csv_format_id = create_format(service)
    column = service.add_column(
        csv_format_id,
        CsvFormatColumnCreate(
            csv_column_name="取引日",
            field_name=CsvFieldName.TRANSACTION_DATE,
            transform_rule={"type": "date_format", "format": "%Y/%m/%d"},
            is_required=True,
        ),
    )
    updated = service.update_column(
        column.id,
        CsvFormatColumnUpdate(
            csv_column_name="日付",
            field_name=CsvFieldName.TRANSACTION_DATE,
            transform_rule={"type": "date_format", "format": "%Y-%m-%d"},
            is_required=True,
            sort_order=1,
        ),
    )
    assert updated.csv_column_name == "日付"
    assert updated.transform_rule == {"format": "%Y-%m-%d", "type": "date_format"}
    service.delete_column(column.id)
    assert service.get_format(csv_format_id).columns == ()


def test_rejects_duplicate_mapping(session_factory: sessionmaker[Session]) -> None:
    service = CsvFormatService(session_factory)
    csv_format_id = create_format(service)
    mapping = CsvFormatColumnCreate(
        csv_column_name="取引日", field_name=CsvFieldName.TRANSACTION_DATE
    )
    service.add_column(csv_format_id, mapping)
    with pytest.raises(DuplicateMasterError):
        service.add_column(csv_format_id, mapping)


def test_rejects_unknown_transform_type(session_factory: sessionmaker[Session]) -> None:
    service = CsvFormatService(session_factory)
    csv_format_id = create_format(service)
    with pytest.raises(CsvFormatError):
        service.add_column(
            csv_format_id,
            CsvFormatColumnCreate(
                csv_column_name="金額",
                field_name=CsvFieldName.AMOUNT,
                transform_rule={"type": "python_eval", "code": "__import__('os')"},
            ),
        )


def test_rejects_unknown_key_and_forbidden_value_map_output(
    session_factory: sessionmaker[Session],
) -> None:
    service = CsvFormatService(session_factory)
    csv_format_id = create_format(service)
    with pytest.raises(CsvFormatError):
        service.add_column(
            csv_format_id,
            CsvFormatColumnCreate(
                csv_column_name="区分",
                field_name=CsvFieldName.TRANSACTION_TYPE,
                transform_rule={"type": "value_map", "mapping": {"a": "TRANSFERX"}},
            ),
        )
    with pytest.raises(CsvFormatError):
        service.add_column(
            csv_format_id,
            CsvFormatColumnCreate(
                csv_column_name="摘要",
                field_name=CsvFieldName.MEMO,
                transform_rule={"type": "remove_chars", "chars": "x", "code": "y"},
            ),
        )
    assert service.get_format(csv_format_id).columns == ()


def test_sign_by_column_allowed_only_for_signed_single_amount(
    session_factory: sessionmaker[Session],
) -> None:
    service = CsvFormatService(session_factory)
    rule = {"type": "sign_by_column", "column": "区分", "mapping": {"入": "INCOME"}}
    signed_id = create_format(service, "符号付き")
    added = service.add_column(
        signed_id,
        CsvFormatColumnCreate(
            csv_column_name="金額", field_name=CsvFieldName.AMOUNT, transform_rule=rule
        ),
    )
    assert added.transform_rule == rule
    with pytest.raises(CsvFormatError):
        service.update_column(
            added.id,
            CsvFormatColumnUpdate(
                csv_column_name="金額",
                field_name=CsvFieldName.MEMO,
                transform_rule=rule,
                is_required=False,
                sort_order=0,
            ),
        )
    debit_id = service.create_format(
        CsvFormatCreate(name="2列", encoding="CP932", amount_mode=CsvAmountMode.DEBIT_CREDIT)
    ).id
    with pytest.raises(CsvFormatError):
        service.add_column(
            debit_id,
            CsvFormatColumnCreate(
                csv_column_name="支出", field_name=CsvFieldName.DEBIT_AMOUNT, transform_rule=rule
            ),
        )


def test_combine_columns_allowed_for_memo(session_factory: sessionmaker[Session]) -> None:
    service = CsvFormatService(session_factory)
    csv_format_id = create_format(service)
    rule = {"type": "combine_columns", "columns": ["備考"], "separator": "/"}
    column = service.add_column(
        csv_format_id,
        CsvFormatColumnCreate(
            csv_column_name="摘要", field_name=CsvFieldName.MEMO, transform_rule=rule
        ),
    )
    assert column.transform_rule == rule
    with pytest.raises(CsvFormatError):
        service.add_column(
            csv_format_id,
            CsvFormatColumnCreate(
                csv_column_name="金額", field_name=CsvFieldName.AMOUNT, transform_rule=rule
            ),
        )


def test_validate_required_fields_for_signed_single(
    session_factory: sessionmaker[Session],
) -> None:
    service = CsvFormatService(session_factory)
    csv_format_id = create_format(service)
    service.add_column(
        csv_format_id,
        CsvFormatColumnCreate(csv_column_name="取引日", field_name=CsvFieldName.TRANSACTION_DATE),
    )
    with pytest.raises(CsvFormatError, match="amount"):
        service.validate_required_fields(csv_format_id)
    service.add_column(
        csv_format_id,
        CsvFormatColumnCreate(csv_column_name="金額", field_name=CsvFieldName.AMOUNT),
    )
    service.validate_required_fields(csv_format_id)


def test_validate_required_fields_for_debit_credit(
    session_factory: sessionmaker[Session],
) -> None:
    service = CsvFormatService(session_factory)
    csv_format = service.create_format(
        CsvFormatCreate(
            name="2列方式",
            encoding="UTF-8",
            amount_mode=CsvAmountMode.DEBIT_CREDIT,
        )
    )
    for name, field in (
        ("取引日", CsvFieldName.TRANSACTION_DATE),
        ("支払金額", CsvFieldName.DEBIT_AMOUNT),
        ("預り金額", CsvFieldName.CREDIT_AMOUNT),
    ):
        service.add_column(
            csv_format.id,
            CsvFormatColumnCreate(csv_column_name=name, field_name=field),
        )
    service.validate_required_fields(csv_format.id)


def test_rejects_amount_field_incompatible_with_mode(
    session_factory: sessionmaker[Session],
) -> None:
    service = CsvFormatService(session_factory)
    signed_id = create_format(service)
    with pytest.raises(CsvFormatError, match="debit_amount"):
        service.add_column(
            signed_id,
            CsvFormatColumnCreate(csv_column_name="支払金額", field_name=CsvFieldName.DEBIT_AMOUNT),
        )


def test_rejects_amount_mode_change_with_incompatible_mapping(
    session_factory: sessionmaker[Session],
) -> None:
    service = CsvFormatService(session_factory)
    csv_format_id = create_format(service)
    service.add_column(
        csv_format_id,
        CsvFormatColumnCreate(csv_column_name="金額", field_name=CsvFieldName.AMOUNT),
    )
    with pytest.raises(CsvFormatError, match="amount"):
        service.update_format(
            csv_format_id,
            CsvFormatUpdate(
                name="銀行CSV",
                description=None,
                header_row_no=0,
                delimiter=",",
                encoding="CP932",
                amount_mode=CsvAmountMode.DEBIT_CREDIT,
            ),
        )


def test_create_format_accepts_tab_delimiter(
    session_factory: sessionmaker[Session],
) -> None:
    service = CsvFormatService(session_factory)
    created = service.create_format(
        CsvFormatCreate(name="タブ区切りCSV", encoding="UTF-8", delimiter="\t")
    )
    assert created.delimiter == "\t"


def test_missing_entities_are_rejected(session_factory: sessionmaker[Session]) -> None:
    service = CsvFormatService(session_factory)
    with pytest.raises(EntityNotFoundError):
        service.get_format(999)
    with pytest.raises(EntityNotFoundError):
        service.add_column(
            999,
            CsvFormatColumnCreate(csv_column_name="金額", field_name=CsvFieldName.AMOUNT),
        )
    with pytest.raises(EntityNotFoundError):
        service.delete_column(999)


def test_save_column_returns_remove_chars_warning(
    session_factory: sessionmaker[Session],
) -> None:
    service = CsvFormatService(session_factory)
    csv_format_id = create_format(service)
    added = service.add_column(
        csv_format_id,
        CsvFormatColumnCreate(
            csv_column_name="金額",
            field_name=CsvFieldName.AMOUNT,
            transform_rule={"type": "remove_chars", "chars": ",円"},
        ),
    )
    assert added.transform_rule == {"type": "remove_chars", "chars": ",円"}
    assert len(added.warnings) == 1
    updated = service.update_column(
        added.id,
        CsvFormatColumnUpdate(
            csv_column_name="金額",
            field_name=CsvFieldName.AMOUNT,
            transform_rule={"type": "remove_chars", "chars": "x"},
            is_required=False,
            sort_order=0,
        ),
    )
    assert updated.warnings == ()
