"""`attention.latest_inbound` offline (m-25192045): the query's shape and parameters.
What only Postgres proves (RLS, storage vs send time, outbound and comments ignored) is
`test_latest_inbound_db.py`."""

from __future__ import annotations

from contextlib import contextmanager
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

import pytest

from qualify_api.attention import latest_inbound as module
from qualify_api.attention.latest_inbound import (
    FRESH_WINDOW,
    LATEST_INBOUND_SQL,
    SENT_WINDOW,
    SOUND_CHANNELS,
    InboundMark,
    latest_inbound,
)

NOW = datetime(2026, 11, 30, 15, 0, tzinfo=UTC)


class _Result:
    def __init__(self, row: Any) -> None:
        self._row = row

    def first(self) -> Any:
        return self._row


class _Session:
    def __init__(self, row: Any) -> None:
        self.row = row
        self.calls: list[dict[str, Any]] = []

    def execute(self, statement: Any, params: dict[str, Any]) -> _Result:
        self.calls.append(params)
        return _Result(self.row)


def _patch(monkeypatch: pytest.MonkeyPatch, row: Any) -> tuple[_Session, list[Any]]:
    session = _Session(row)
    opened: list[Any] = []

    @contextmanager
    def fake_tenant_session(tenant_id: Any):
        opened.append(tenant_id)
        yield session

    monkeypatch.setattr(module, "tenant_session", fake_tenant_session)
    return session, opened


def test_reads_through_tenant_session_with_both_bounds(monkeypatch: pytest.MonkeyPatch) -> None:
    stored, message_id = datetime(2026, 11, 30, 14, 59, tzinfo=UTC), uuid4()
    session, opened = _patch(monkeypatch, SimpleNamespace(stored_at=stored, message_id=message_id))
    tenant = uuid4()
    assert latest_inbound(tenant, clock=lambda: NOW) == InboundMark(stored, message_id)
    assert opened == [tenant]
    assert session.calls == [
        {
            "sent_since": NOW - SENT_WINDOW,
            "stored_since": NOW - FRESH_WINDOW,
            "channels": list(SOUND_CHANNELS),
        }
    ]


def test_no_recent_message_is_none(monkeypatch: pytest.MonkeyPatch) -> None:
    _patch(monkeypatch, None)
    assert latest_inbound(uuid4(), clock=lambda: NOW) is None


def test_naive_instant_is_read_as_utc(monkeypatch: pytest.MonkeyPatch) -> None:
    message_id = uuid4()
    _patch(
        monkeypatch,
        SimpleNamespace(stored_at=datetime(2026, 11, 30, 14, 59), message_id=message_id),
    )
    mark = latest_inbound(uuid4(), clock=lambda: NOW)
    assert mark == InboundMark(datetime(2026, 11, 30, 14, 59, tzinfo=UTC), message_id)


def test_marks_order_by_storage_then_id() -> None:
    a, b = sorted([uuid4(), uuid4()])
    assert InboundMark(NOW, a) < InboundMark(NOW, b)
    assert InboundMark(NOW, b) < InboundMark(NOW.replace(microsecond=1), a)


def test_query_reads_storage_time_bounded_by_send_time() -> None:
    sql = " ".join(LATEST_INBOUND_SQL.split())
    # the range column of `ix_thread_inbox_order (tenant_id, last_message_at)`
    assert "t.last_message_at >= :sent_since" in sql
    assert "m.ingested_at >= :stored_since" in sql
    assert "(m.posted_at >= :sent_since OR m.posted_at IS NULL)" in sql
    assert "m.direction = 'inbound'" in sql
    assert "ORDER BY m.ingested_at DESC, m.id DESC LIMIT 1" in sql
    # RLS scopes the tenant: no hand-written tenant filter
    assert "tenant_id" not in sql
    assert set(SOUND_CHANNELS) == {"whatsapp", "dm"}
    assert FRESH_WINDOW.total_seconds() == 180
    assert SENT_WINDOW.total_seconds() == 3600
