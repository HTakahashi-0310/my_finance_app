from datetime import date, datetime
from decimal import Decimal

import pytest

from app.components.transaction_form import (
    TransactionForm,
    TransactionFormValues,
    to_transaction_create,
    to_transaction_update,
    to_transfer_create,
    to_transfer_update,
    values_from_transaction,
)
from app.exceptions import ValidationError
from app.models.enums import TransactionStatus, TransactionType
from app.schemas.transaction import TransactionRead

D = date(2026, 12, 1)
INC = TransactionType.INCOME
EXP = TransactionType.EXPENSE
TRF = TransactionType.TRANSFER


def _values(**kw: object) -> TransactionFormValues:
    base: dict[str, object] = {
        "type": EXP,
        "account_id": 1,
        "transaction_date": D,
        "amount": Decimal("1000"),
    }
    base.update(kw)
    return TransactionFormValues(**base)  # type: ignore[arg-type]


def test_income_positive_expense_negative() -> None:
    assert to_transaction_create(_values(type=INC)).amount == Decimal("1000")
    dto = to_transaction_create(_values(type=EXP, category_id=5, memo="m"))
    assert dto.amount == Decimal("-1000")
    assert dto.category_id == 5
    assert dto.memo == "m"
    assert to_transaction_update(_values(type=EXP)).amount == Decimal("-1000")


def test_category_none_and_memo_none() -> None:
    dto = to_transaction_create(_values(category_id=None, memo=None))
    assert dto.category_id is None
    assert dto.memo == ""
    assert dto.status is TransactionStatus.CONFIRMED


def test_transfer_absolute_amount() -> None:
    values = _values(type=TRF, account_id=1, to_account_id=2, memo=None)
    for dto in (to_transfer_create(values), to_transfer_update(values)):
        assert dto.amount == Decimal("1000")
        assert dto.from_account_id == 1
        assert dto.to_account_id == 2
        assert dto.memo == ""


@pytest.mark.parametrize(
    "kw",
    [
        {"account_id": None},
        {"transaction_date": None},
        {"amount": None},
        {"amount": Decimal("0")},
        {"amount": Decimal("-5")},
    ],
)
def test_required_missing_normal(kw: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        to_transaction_create(_values(**kw))


@pytest.mark.parametrize(
    "kw",
    [
        {"account_id": None},
        {"to_account_id": None},
        {"transaction_date": None},
        {"amount": None},
        {"to_account_id": 1},
    ],
)
def test_required_missing_or_same_transfer(kw: dict[str, object]) -> None:
    base = {"type": TRF, "to_account_id": 2}
    base.update(kw)
    with pytest.raises(ValidationError):
        to_transfer_create(_values(**base))


def test_wrong_type_rejected() -> None:
    with pytest.raises(ValidationError):
        to_transaction_create(_values(type=TRF, to_account_id=2))
    with pytest.raises(ValidationError):
        to_transfer_create(_values(type=EXP))


def _read(
    *,
    type_: TransactionType,
    account_id: int,
    amount: str,
    linked_account_id: int | None = None,
    category_id: int | None = None,
) -> TransactionRead:
    now = datetime(2026, 1, 1)
    return TransactionRead(
        id=1,
        account_id=account_id,
        account_name="a",
        transaction_date=D,
        type=type_,
        amount=Decimal(amount),
        category_id=category_id,
        category_name=None,
        parent_category_name=None,
        memo="memo",
        status=TransactionStatus.PENDING,
        linked_transaction_id=2 if linked_account_id else None,
        linked_account_id=linked_account_id,
        linked_account_name=None,
        created_at=now,
        updated_at=now,
    )


def test_reverse_normal() -> None:
    v = values_from_transaction(_read(type_=EXP, account_id=3, amount="-1200.50", category_id=7))
    assert v == TransactionFormValues(
        type=EXP,
        account_id=3,
        transaction_date=D,
        amount=Decimal("1200.50"),
        category_id=7,
        memo="memo",
        status=TransactionStatus.PENDING,
    )
    assert values_from_transaction(_read(type_=INC, account_id=3, amount="10")).amount == 10


def test_reverse_transfer_either_side() -> None:
    out_side = _read(type_=TRF, account_id=1, amount="-500", linked_account_id=2)
    in_side = _read(type_=TRF, account_id=2, amount="500", linked_account_id=1)
    for tx in (out_side, in_side):
        v = values_from_transaction(tx)
        assert (v.account_id, v.to_account_id) == (1, 2)
        assert v.amount == Decimal("500")
        assert v.category_id is None
        assert v.type is TRF
    # 往復変換できる
    assert to_transfer_update(values_from_transaction(out_side)).to_account_id == 2


def _build_form() -> tuple[TransactionForm, list[TransactionType]]:
    """NiceGUI のクライアント文脈の中でフォームを生成する(区分変更の回帰テスト用)。"""
    from nicegui import Client, ui

    calls: list[TransactionType] = []
    client = Client(ui.page("/_form_test"))
    with client:
        form = TransactionForm([], [], on_type_change=calls.append)
    return form, calls


@pytest.mark.parametrize("text", ["", "abc", "1.234", "-5"])
def test_type_change_keeps_invalid_amount_without_error(text: str) -> None:
    form, calls = _build_form()
    form.amount.input.value = text
    for new_type in (TransactionType.INCOME, TransactionType.TRANSFER, TransactionType.EXPENSE):
        form.type_toggle.value = new_type
    assert calls == [
        TransactionType.INCOME,
        TransactionType.TRANSFER,
        TransactionType.EXPENSE,
    ]
    assert form.amount.input.value == text
    with pytest.raises(ValidationError):
        form.get_values()


def test_draft_values_tolerate_invalid_amount_and_date() -> None:
    form, _ = _build_form()
    form.amount.input.value = "abc"
    form.date_input.value = "2026-13-99"
    draft = form.get_draft_values()
    assert draft.amount is None
    assert draft.transaction_date is None


def test_set_values_keep_free_text_preserves_raw_input() -> None:
    form, _ = _build_form()
    form.amount.input.value = "abc"
    form.set_values(TransactionFormValues(type=TransactionType.INCOME), keep_free_text=True)
    assert form.amount.input.value == "abc"
