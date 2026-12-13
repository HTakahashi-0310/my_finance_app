"""DBのマイグレーション状態の確認(読み取り専用)。

マイグレーション本体は run.bat の ``alembic upgrade head`` が実行する。アプリ起動時に
現在のリビジョンをログへ残し、未適用なら警告するために使う。
"""

from __future__ import annotations

from dataclasses import dataclass

from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import Engine, inspect, text

from app.config import PROJECT_ROOT


@dataclass(frozen=True, slots=True)
class MigrationStatus:
    """現在のリビジョンと、コード上の最新(head)リビジョン。"""

    current: str | None
    head: str | None

    @property
    def is_up_to_date(self) -> bool:
        return self.current is not None and self.current == self.head


def get_current_revision(engine: Engine) -> str | None:
    """DBへ適用済みのリビジョンを返す。未マイグレーションなら None。"""
    with engine.connect() as connection:
        if not inspect(connection).has_table("alembic_version"):
            return None
        value = connection.execute(text("SELECT version_num FROM alembic_version")).scalar()
    return str(value) if value is not None else None


def get_head_revision() -> str | None:
    """マイグレーションスクリプト上の最新リビジョンを返す。"""
    config = Config()
    config.set_main_option("script_location", str(PROJECT_ROOT / "alembic"))
    return ScriptDirectory.from_config(config).get_current_head()


def get_migration_status(engine: Engine) -> MigrationStatus:
    return MigrationStatus(current=get_current_revision(engine), head=get_head_revision())
