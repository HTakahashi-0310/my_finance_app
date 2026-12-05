"""Repositoryの共通基底クラス。"""

from __future__ import annotations

from collections.abc import Sequence

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.base import Base


class BaseRepository[ModelT: Base]:
    """単一モデル向けの基本Repository。

    Repositoryはcommitまたはrollbackを実行しない。
    トランザクション境界はApplication Serviceが管理する。
    """

    def __init__(
        self,
        session: Session,
        model_type: type[ModelT],
    ) -> None:
        self._session = session
        self._model_type = model_type

    @property
    def session(self) -> Session:
        """Repositoryが使用するSessionを返す。"""
        return self._session

    @property
    def model_type(self) -> type[ModelT]:
        """Repositoryが扱うモデル型を返す。"""
        return self._model_type

    def get_by_id(self, entity_id: int) -> ModelT | None:
        """主キーによって1件取得する。"""
        return self._session.get(self._model_type, entity_id)

    def list_all(self) -> Sequence[ModelT]:
        """全件取得する。

        一覧固有の表示順が必要な場合は、各具象Repositoryの
        list_orderedなどを使用する。
        """
        statement = select(self._model_type)
        return self._session.scalars(statement).all()

    def add(self, entity: ModelT) -> ModelT:
        """エンティティをSessionへ追加する。

        flushおよびcommitは行わない。
        """
        self._session.add(entity)
        return entity

    def add_all(self, entities: Sequence[ModelT]) -> None:
        """複数エンティティをSessionへ追加する。

        flushおよびcommitは行わない。
        """
        self._session.add_all(entities)

    def delete(self, entity: ModelT) -> None:
        """エンティティを物理削除対象としてSessionへ登録する。

        マスタの通常削除には使用せず、原則として各Repositoryの
        deactivateを使用する。従属行の管理など、物理削除が設計上
        明示された場合にのみ使用する。
        """
        self._session.delete(entity)

    def flush(self) -> None:
        """Sessionの変更をDBへflushする。

        ID採番やDB制約の早期確認が必要な場合に使用する。
        commitは行わない。
        """
        self._session.flush()
