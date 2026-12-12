"""TransactionService / TransferService で共有する検証ルール。"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from sqlalchemy.orm import Session

from app.exceptions import DuplicateTransactionError, EntityNotFoundError, ValidationError
from app.models.account import Account
from app.repositories.transaction_repository import TransactionRepository


def require_account(session: Session, account_id: int, *, current_account_id: int | None) -> None:
    """口座の存在と有効性を検証する。現在値のままなら無効でも許可する。"""
    account = session.get(Account, account_id)
    if account is None:
        raise EntityNotFoundError("口座が見つかりません。")
    if not account.is_active and account_id != current_account_id:
        raise ValidationError("無効な口座は選択できません。")


def require_no_duplicate(
    repository: TransactionRepository,
    account_id: int,
    transaction_date: date,
    amount: Decimal,
    memo: str,
    exclude_ids: tuple[int, ...] = (),
) -> None:
    """重複キーに一致する明細があれば DuplicateTransactionError。exclude_ids は除外する。"""
    candidates = repository.list_duplicate_candidates(
        account_id=account_id,
        transaction_date=transaction_date,
        amount=amount,
        memo=memo,
    )
    if any(candidate.id not in exclude_ids for candidate in candidates):
        raise DuplicateTransactionError("同じ明細が既に登録されています。")
