"""CSVフォーマットおよび取込履歴向けRepository。"""

from __future__ import annotations

from collections.abc import Sequence

from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload, selectinload

from app.models.csv_format import (
    CsvFormat,
    CsvFormatColumn,
    CsvImportHistory,
)
from app.repositories.base import BaseRepository


class CsvFormatRepository(BaseRepository[CsvFormat]):
    """CSVフォーマットのRepository。"""

    def __init__(self, session: Session) -> None:
        super().__init__(session, CsvFormat)

    def get_by_name(
        self,
        name: str,
    ) -> CsvFormat | None:
        """名称が完全一致するCSVフォーマットを取得する。"""
        statement = (
            select(CsvFormat).where(CsvFormat.name == name).options(selectinload(CsvFormat.columns))
        )
        return self.session.scalar(statement)

    def get_with_columns(
        self,
        csv_format_id: int,
    ) -> CsvFormat | None:
        """列マッピング付きでCSVフォーマットを取得する。"""
        statement = (
            select(CsvFormat)
            .where(CsvFormat.id == csv_format_id)
            .options(selectinload(CsvFormat.columns))
        )
        return self.session.scalar(statement)

    def list_ordered(
        self,
        *,
        include_inactive: bool = False,
    ) -> Sequence[CsvFormat]:
        """名称順でCSVフォーマットと列定義を取得する。"""
        statement = select(CsvFormat).options(selectinload(CsvFormat.columns))

        if not include_inactive:
            statement = statement.where(CsvFormat.is_active.is_(True))

        statement = statement.order_by(
            CsvFormat.name,
            CsvFormat.id,
        )
        return self.session.scalars(statement).all()

    def deactivate(
        self,
        csv_format: CsvFormat,
    ) -> CsvFormat:
        """CSVフォーマットを論理的に無効化する。"""
        csv_format.is_active = False
        return csv_format

    def activate(
        self,
        csv_format: CsvFormat,
    ) -> CsvFormat:
        """CSVフォーマットを再度有効化する。"""
        csv_format.is_active = True
        return csv_format


class CsvFormatColumnRepository(BaseRepository[CsvFormatColumn]):
    """CSV列マッピングのRepository。"""

    def __init__(self, session: Session) -> None:
        super().__init__(session, CsvFormatColumn)

    def list_by_format(
        self,
        csv_format_id: int,
    ) -> Sequence[CsvFormatColumn]:
        """指定フォーマットの列マッピングを表示順で取得する。"""
        statement = (
            select(CsvFormatColumn)
            .where(CsvFormatColumn.csv_format_id == csv_format_id)
            .order_by(
                CsvFormatColumn.sort_order,
                CsvFormatColumn.id,
            )
        )
        return self.session.scalars(statement).all()

    def find_mapping(
        self,
        *,
        csv_format_id: int,
        csv_column_name: str,
        field_name: str,
        exclude_id: int | None = None,
    ) -> CsvFormatColumn | None:
        """CSV列名と内部項目名が一致する定義を検索する。"""
        statement = select(CsvFormatColumn).where(
            CsvFormatColumn.csv_format_id == csv_format_id,
            CsvFormatColumn.csv_column_name == csv_column_name,
            CsvFormatColumn.field_name == field_name,
        )

        if exclude_id is not None:
            statement = statement.where(CsvFormatColumn.id != exclude_id)

        return self.session.scalar(statement)


class CsvImportHistoryRepository(BaseRepository[CsvImportHistory]):
    """CSV取込履歴のRepository。"""

    def __init__(self, session: Session) -> None:
        super().__init__(session, CsvImportHistory)

    def list_recent(
        self,
        *,
        limit: int = 50,
    ) -> Sequence[CsvImportHistory]:
        """新しい順にCSV取込履歴を取得する。"""
        if limit <= 0:
            raise ValueError("limit must be greater than zero")

        statement = (
            select(CsvImportHistory)
            .options(
                joinedload(CsvImportHistory.account),
                joinedload(CsvImportHistory.csv_format),
            )
            .order_by(
                CsvImportHistory.imported_at.desc(),
                CsvImportHistory.id.desc(),
            )
            .limit(limit)
        )
        return self.session.scalars(statement).all()

    def list_by_account(
        self,
        account_id: int,
    ) -> Sequence[CsvImportHistory]:
        """指定口座のCSV取込履歴を新しい順に取得する。"""
        statement = (
            select(CsvImportHistory)
            .where(CsvImportHistory.account_id == account_id)
            .options(joinedload(CsvImportHistory.csv_format))
            .order_by(
                CsvImportHistory.imported_at.desc(),
                CsvImportHistory.id.desc(),
            )
        )
        return self.session.scalars(statement).all()
