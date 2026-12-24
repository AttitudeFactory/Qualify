"""m-25398458 against a real Postgres: who holds each connection, and how many."""

from __future__ import annotations

import os
from collections.abc import Iterator
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine

from qualify_shared.db import engine, pool_metrics, pool_state, session, tenant_session
from qualify_shared.db.pool_metrics import PoolPeak, PoolState

pytestmark = pytest.mark.db


@pytest.fixture(params=["1", "0"], ids=["measured", "switched off"])
def switch(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> str:
    monkeypatch.setenv(pool_metrics.SWITCH_ENV, request.param)
    monkeypatch.setenv(engine.PROCESS_ENV, "calendar-worker")
    monkeypatch.setattr(pool_metrics, "_process", pool_metrics._Process())
    return request.param


@pytest.fixture
def door(switch: str, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """`tenant_session` over an engine of this test only, under its production name."""
    monkeypatch.setattr(session, "_engine", None)
    yield
    session._get_engine().dispose()


@pytest.fixture
def owner() -> Iterator[Engine]:
    built = create_engine(os.environ["QUALIFY_MIGRATION_DSN"])
    yield built
    built.dispose()


def _name_of(owner: Engine, pid: int) -> str:
    query = text("SELECT application_name FROM pg_stat_activity WHERE pid = :pid")
    with owner.connect() as conn:
        return conn.execute(query, {"pid": pid}).scalar_one()


def test_postgres_shows_which_process_holds_the_connection(door: None, owner: Engine) -> None:
    with tenant_session(uuid4()) as db:
        pid = db.execute(text("SELECT pg_backend_pid()")).scalar_one()
        assert _name_of(owner, pid) == "calendar-worker"


def test_a_name_in_the_dsn_wins(switch: str, owner: Engine) -> None:
    dsn = os.environ["QUALIFY_APP_DSN"] + "?application_name=mine"
    built = engine.build_engine(dsn)
    with built.connect() as conn:
        pid = conn.execute(text("SELECT pg_backend_pid()")).scalar_one()
        assert _name_of(owner, pid) == "mine"
    built.dispose()


def test_the_counts_follow_real_connections(door: None, switch: str) -> None:
    with tenant_session(uuid4()), session.global_session():
        during = pool_state()
    after = pool_state()
    if switch == "0":
        assert during is None and after is None
        return
    assert during == PoolState(in_use=2, idle=0, overflow=0)
    assert after == PoolState(in_use=0, idle=2, overflow=0)
    assert pool_metrics.take_peak() == PoolPeak(open=2, in_use=2)


def test_the_tenant_setting_does_not_survive_in_a_measured_connection(door: None) -> None:
    query = text("SELECT pg_backend_pid(), NULLIF(current_setting('app.tenant_id', true), '')")
    tenant = uuid4()
    with tenant_session(tenant) as db:
        pid, scoped = db.execute(query).one()
    with session.global_session() as db:
        same_pid, leaked = db.execute(query).one()
    assert (same_pid, scoped, leaked) == (pid, str(tenant), None)
