"""ImportSessionStore のテスト。"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

from app.schemas.bulk_edit import BulkRowDraft, BulkRowState
from app.schemas.csv_import import ImportDraft
from app.services.import_session_store import ImportSessionStore, get_import_session_store

T0 = datetime(2026, 1, 1, tzinfo=UTC)


class Clock:
    def __init__(self) -> None:
        self.now = T0

    def __call__(self) -> datetime:
        return self.now


def make_draft(account_id: int = 1) -> ImportDraft:
    return ImportDraft(
        account_id=account_id,
        csv_format_id=1,
        source_file_name="a.csv",
        rows=(BulkRowDraft(row_no=1, state=BulkRowState.NEW),),
        created_at=T0,
    )


def test_put_get_discard() -> None:
    store = ImportSessionStore()
    draft = make_draft()
    token = store.put(draft)
    assert store.get(token) is draft
    store.discard(token)
    assert store.get(token) is None
    store.discard(token)


def test_tokens_isolated() -> None:
    store = ImportSessionStore()
    t1, t2 = store.put(make_draft(1)), store.put(make_draft(2))
    assert t1 != t2
    d1, d2 = store.get(t1), store.get(t2)
    assert d1 is not None and d1.account_id == 1
    assert d2 is not None and d2.account_id == 2
    store.discard(t1)
    assert store.get(t2) is not None


def test_invalid_token_returns_none() -> None:
    store = ImportSessionStore()
    assert store.get("nope") is None
    assert store.get("") is None


def test_expiry_and_sliding_access() -> None:
    clock = Clock()
    store = ImportSessionStore(ttl=timedelta(minutes=60), clock=clock)
    token = store.put(make_draft())
    clock.now = T0 + timedelta(minutes=50)
    assert store.get(token) is not None
    clock.now = T0 + timedelta(minutes=100)
    assert store.get(token) is not None
    clock.now = T0 + timedelta(minutes=161)
    assert store.get(token) is None


def test_expired_purged_on_put() -> None:
    clock = Clock()
    store = ImportSessionStore(ttl=timedelta(minutes=60), max_entries=2, clock=clock)
    old = store.put(make_draft())
    clock.now = T0 + timedelta(minutes=61)
    store.put(make_draft())
    store.put(make_draft())
    assert store.get(old) is None


def test_max_entries_evicts_least_recently_accessed() -> None:
    clock = Clock()
    store = ImportSessionStore(max_entries=2, clock=clock)
    a = store.put(make_draft(1))
    clock.now += timedelta(seconds=1)
    b = store.put(make_draft(2))
    clock.now += timedelta(seconds=1)
    assert store.get(a) is not None
    clock.now += timedelta(seconds=1)
    c = store.put(make_draft(3))
    assert store.get(b) is None
    assert store.get(a) is not None
    assert store.get(c) is not None


def test_concurrent_access() -> None:
    store = ImportSessionStore(max_entries=1000)

    def work(i: int) -> bool:
        token = store.put(make_draft(i))
        got = store.get(token)
        ok = got is not None and got.account_id == i
        store.discard(token)
        return ok and store.get(token) is None

    with ThreadPoolExecutor(max_workers=16) as pool:
        results = list(pool.map(work, range(400)))
    assert all(results)


def test_singleton() -> None:
    assert get_import_session_store() is get_import_session_store()
