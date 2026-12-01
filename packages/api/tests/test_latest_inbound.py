"""`attention.latest_inbound` offline (m-25192045): the query's shape and parameters.
What only Postgres proves (RLS, outbound and comments ignored) is
`test_latest_inbound_db.py`."""

from __future__ import annotations

from contextlib import contextmanager
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

import pytest

from qualify_api.attention import latest_inbound as module
from qualify_api.attention.latest_inbound import (
    FRESH_WINDOW,
    LATEST_INBOUND_SQL,
    SOUND_CHANNELS,
    latest_inbound_at,
)

NOW = datetime(2026, 11, 30, 15, 0, tzinfo=UTC)


class _Result:
    def __init__(self, value: Any) -> None:
        self._value = value

    def scalar(self) -> Any:
        return self._value


class _Session:
    def __init__(self, value: Any) -> None:
        self.value = value
        self.calls: list[dict[str, Any]] = []

    def execute(self, statement: Any, params: dict[str, Any]) -> _Result:
        self.calls.append(params)
        return _Result(self.value)


def _patch(monkeypatch: pytest.MonkeyPatch, value: Any) -> tuple[_Session, list[Any]]:
    session = _Session(value)
    opened: list[Any] = []

    @contextmanager
    def fake_tenant_session(tenant_id: Any):
        opened.append(tenant_id)
        yield session

    monkeypatch.setattr(module, "tenant_session", fake_tenant_session)
    return session, opened


def test_reads_through_tenant_session_with_the_fresh_bound(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    latest = datetime(2026, 11, 30, 14, 59, tzinfo=UTC)
    session, opened = _patch(monkeypatch, latest)
    tenant = uuid4()
    assert latest_inbound_at(tenant, clock=lambda: NOW) == latest
    assert opened == [tenant]
    assert session.calls == [{"since": NOW - FRESH_WINDOW, "channels": list(SOUND_CHANNELS)}]


def test_no_recent_message_is_none(monkeypatch: pytest.MonkeyPatch) -> None:
    _patch(monkeypatch, None)
    assert latest_inbound_at(uuid4(), clock=lambda: NOW) is None


def test_naive_instant_is_read_as_utc(monkeypatch: pytest.MonkeyPatch) -> None:
    _patch(monkeypatch, datetime(2026, 11, 30, 14, 59))
    assert latest_inbound_at(uuid4(), clock=lambda: NOW) == datetime(
        2026, 11, 30, 14, 59, tzinfo=UTC
    )


def test_query_uses_the_inbox_order_index_and_only_chats() -> None:
    sql = " ".join(LATEST_INBOUND_SQL.split())
    # the range column of `ix_thread_inbox_order (tenant_id, last_message_at)`
    assert "t.last_message_at >= :since" in sql
    assert "max(t.last_inbound_at)" in sql
    # RLS scopes the tenant: no hand-written tenant filter
    assert "tenant_id" not in sql
    assert set(SOUND_CHANNELS) == {"whatsapp", "dm"}
    assert FRESH_WINDOW.total_seconds() == 180
