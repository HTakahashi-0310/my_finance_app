"""CSV取込から一括編集画面へ渡す下書きの一時ストア。

- 内容はプロセスのメモリ上にのみ保持する。アプリ再起動で消える。DBには書かない。
- 下書きごとに推測できないトークン(secrets.token_urlsafe)を発行し、トークンを鍵にして
  保持する。利用者・タブ間でデータは混ざらない。
- 内部dictは threading.Lock で排他する。
- 保持期限は最終アクセスから既定60分。件数上限を超えたら最終アクセスが最も古いものから捨てる。
- ログにはトークン先頭数文字と件数だけを出す(金額・メモは出さない)。
"""

from __future__ import annotations

import secrets
import threading
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from app.logger import get_logger
from app.schemas.csv_import import ImportDraft

logger = get_logger(__name__)

DEFAULT_TTL = timedelta(minutes=60)
DEFAULT_MAX_ENTRIES = 100
_TOKEN_LOG_CHARS = 6


def _short(token: str) -> str:
    return token[:_TOKEN_LOG_CHARS] + "..."


@dataclass(slots=True)
class _Entry:
    draft: ImportDraft
    last_access: datetime


class ImportSessionStore:
    """トークンを鍵にした下書きの一時ストア。"""

    def __init__(
        self,
        ttl: timedelta = DEFAULT_TTL,
        max_entries: int = DEFAULT_MAX_ENTRIES,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        if max_entries < 1:
            raise ValueError("max_entries must be >= 1")
        self._ttl = ttl
        self._max_entries = max_entries
        self._clock = clock or (lambda: datetime.now(UTC))
        self._lock = threading.Lock()
        self._entries: dict[str, _Entry] = {}

    def put(self, draft: ImportDraft) -> str:
        """下書きを保存してトークンを返す。"""
        token = secrets.token_urlsafe(32)
        with self._lock:
            now = self._clock()
            expired = self._purge_expired(now)
            evicted = 0
            while len(self._entries) >= self._max_entries:
                oldest = min(self._entries, key=lambda k: self._entries[k].last_access)
                del self._entries[oldest]
                evicted += 1
            self._entries[token] = _Entry(draft, now)
        logger.info(
            "import draft stored token=%s rows=%d expired=%d evicted=%d",
            _short(token),
            len(draft.rows),
            expired,
            evicted,
        )
        return token

    def get(self, token: str) -> ImportDraft | None:
        """下書きを返す。存在しない・期限切れなら None。取得で最終アクセスを更新する。"""
        with self._lock:
            now = self._clock()
            expired = self._purge_expired(now)
            entry = self._entries.get(token)
            if entry is not None:
                entry.last_access = now
        if expired:
            logger.info("import draft expired removed=%d", expired)
        return entry.draft if entry is not None else None

    def discard(self, token: str) -> None:
        """下書きを破棄する。存在しなくてもエラーにしない。"""
        with self._lock:
            removed = self._entries.pop(token, None)
        if removed is not None:
            logger.info("import draft discarded token=%s", _short(token))

    def _purge_expired(self, now: datetime) -> int:
        """期限切れを削除し件数を返す。Lock取得済みで呼ぶこと。"""
        stale = [k for k, e in self._entries.items() if now - e.last_access > self._ttl]
        for key in stale:
            del self._entries[key]
        return len(stale)


_store = ImportSessionStore()


def get_import_session_store() -> ImportSessionStore:
    """アプリ全体で共有するストアを返す。"""
    return _store
