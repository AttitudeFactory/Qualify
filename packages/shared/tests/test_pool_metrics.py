"""How many Postgres connections this process holds (m-25398458). Offline: fake connections."""

from __future__ import annotations

import gc
import logging
import threading
import time
from collections.abc import Iterator

import pytest
from sqlalchemy import event
from sqlalchemy.exc import TimeoutError as PoolTimeoutError
from sqlalchemy.pool import NullPool, QueuePool

from qualify_shared.db import (
    admin,
    connection_purge,
    creative_worker,
    credential,
    engine,
    pool_metrics,
    pool_state,
    reels_worker,
    session,
    webhook,
)
from qualify_shared.db.pool_metrics import MeasuredPool, PoolPeak, PoolState, observe


class FakeConnection:
    def rollback(self) -> None: ...

    def close(self) -> None: ...


@pytest.fixture(autouse=True)
def fresh(monkeypatch: pytest.MonkeyPatch) -> Iterator[list[float]]:
    """A process of its own, switched on; yields the waits recorded (seconds)."""
    monkeypatch.setenv(pool_metrics.SWITCH_ENV, "1")
    monkeypatch.setattr(pool_metrics, "_process", pool_metrics._Process())
    monkeypatch.setattr(pool_metrics, "_failed", False)
    waits: list[float] = []
    pool_metrics.record_waits(waits.append)
    yield waits


def _pool(size: int = 1, overflow: int = 0, timeout: float = 5) -> MeasuredPool:
    pool = MeasuredPool(FakeConnection, pool_size=size, max_overflow=overflow, timeout=timeout)
    observe(pool)
    return pool


def test_a_taken_pool_of_one_shows_one_in_use_and_the_wait(fresh: list[float]) -> None:
    pool = _pool()
    held = pool.connect()
    assert pool_state() == PoolState(in_use=1, idle=0, overflow=0)
    threading.Timer(0.1, held.close).start()
    pool.connect().close()
    assert pool_state() == PoolState(in_use=0, idle=1, overflow=0)
    first, second = fresh
    assert first == 0  # free pool: opening the connection is not a wait
    assert 0.05 < second < 5


def test_a_wait_that_ends_in_a_timeout_is_counted(fresh: list[float]) -> None:
    pool = _pool(timeout=0.05)
    held = pool.connect()
    with pytest.raises(PoolTimeoutError):
        pool.connect()
    assert len(fresh) == 2
    assert fresh[1] >= 0.05
    held.close()


def test_opening_a_slow_connection_is_not_a_wait(fresh: list[float]) -> None:
    def slow() -> FakeConnection:
        time.sleep(0.05)
        return FakeConnection()

    MeasuredPool(slow, pool_size=1).connect().close()
    assert fresh == [0]


def test_the_peak_is_of_the_simultaneous_total_across_pools() -> None:
    first, second = _pool(size=2), _pool(size=2)
    for pool in (first, second):  # one after the other: never two in use at once
        pool.connect().close()
    assert pool_metrics.take_peak() == PoolPeak(open=2, in_use=1)
    held = [first.connect(), second.connect()]
    for connection in held:
        connection.close()
    assert pool_metrics.take_peak() == PoolPeak(open=2, in_use=2)


def test_the_peak_carries_over_what_is_still_open_and_in_use() -> None:
    pool = _pool()
    held = pool.connect()
    pool_metrics.take_peak()
    assert pool_metrics.take_peak() == PoolPeak(open=1, in_use=1)  # nothing happened since
    held.close()
    assert pool_metrics.take_peak() == PoolPeak(open=1, in_use=1)
    assert pool_metrics.take_peak() == PoolPeak(open=1, in_use=0)


def test_overflow_connections_are_counted_and_forgotten_when_closed() -> None:
    pool = _pool(size=1, overflow=2)
    held = [pool.connect() for _ in range(3)]
    assert pool_state() == PoolState(in_use=3, idle=0, overflow=2)
    for connection in held:
        connection.close()
    assert pool_state() == PoolState(in_use=0, idle=1, overflow=0)
    pool.dispose()
    assert pool_state() == PoolState(in_use=0, idle=0, overflow=0)


def test_a_closed_connection_leaves_the_count_even_if_something_still_holds_it() -> None:
    kept: list[FakeConnection] = []  # without it the weak set would forget them by itself

    def open_kept() -> FakeConnection:
        kept.append(FakeConnection())
        return kept[-1]

    pool = MeasuredPool(open_kept, pool_size=1)
    observe(pool)
    pool.connect().close()
    assert pool_state() == PoolState(in_use=0, idle=1, overflow=0)
    pool.dispose()
    assert pool_state() == PoolState(in_use=0, idle=0, overflow=0)
    pool_metrics.take_peak()
    assert pool_metrics.take_peak() == PoolPeak(open=0, in_use=0)


def test_an_unpooled_connection_counts_while_it_lives(fresh: list[float]) -> None:
    pool = NullPool(FakeConnection)
    observe(pool)
    held = pool.connect()
    assert pool_state() == PoolState(in_use=1, idle=0, overflow=0)
    held.close()
    assert pool_state() == PoolState(in_use=0, idle=0, overflow=0)
    assert pool_metrics.take_peak() == PoolPeak(open=1, in_use=1)
    assert fresh == []


def test_a_lost_or_abandoned_connection_leaves_the_count() -> None:
    pool = _pool(size=2)
    lost = pool.connect()
    lost.invalidate()
    assert pool_state() == PoolState(in_use=0, idle=0, overflow=0)
    lost.close()
    abandoned = pool.connect()
    assert pool_state().in_use == 1
    del abandoned
    gc.collect()
    assert pool_state() == PoolState(in_use=0, idle=1, overflow=0)


def test_a_failed_open_leaves_nothing_counted(fresh: list[float]) -> None:
    def refused() -> FakeConnection:
        raise OSError("refused")

    pool = MeasuredPool(refused, pool_size=1)
    observe(pool)
    with pytest.raises(OSError, match="refused"):
        pool.connect()
    assert pool_state() == PoolState(in_use=0, idle=0, overflow=0)
    assert fresh == [0]


def test_a_recreated_pool_is_still_measured(fresh: list[float]) -> None:
    pool = _pool().recreate()
    held = pool.connect()
    assert isinstance(pool, MeasuredPool)
    assert pool_state().in_use == 1
    assert len(fresh) == 1
    held.close()


def test_a_failure_while_measuring_never_reaches_the_query(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def boom(*_args: object) -> None:
        raise RuntimeError("boom")

    pool_metrics.record_waits(boom)
    monkeypatch.setattr(pool_metrics._process, "opened", boom)
    pool = _pool()
    for _ in range(3):
        pool.connect().close()
    warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert [r.getMessage() for r in warnings] == ["db.pool_metrics.failed"]


def test_many_threads_leave_an_exact_count(fresh: list[float]) -> None:
    pool = _pool(size=3, overflow=2)

    def work() -> None:
        for _ in range(200):
            pool.connect().close()

    threads = [threading.Thread(target=work) for _ in range(12)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    state, peak = pool_state(), pool_metrics.take_peak()
    assert state.in_use == 0 and state.idle <= 3
    assert 1 <= peak.in_use <= peak.open <= 5
    assert len(fresh) == 12 * 200  # one sample per request, whatever the races


# -- the engine every door builds ----------------------------------------------------------


def _connect_params(built: object) -> dict[str, object]:
    """What the driver would receive, without connecting."""
    seen: dict[str, object] = {}

    @event.listens_for(built, "do_connect")
    def capture(dialect: object, record: object, cargs: object, cparams: dict) -> None:
        seen.update(cparams)
        raise OSError("not today")

    with pytest.raises(OSError, match="not today"):
        built.connect()  # type: ignore[attr-defined]
    return seen


DSN = "postgresql+psycopg://u:p@localhost/x"


@pytest.mark.parametrize("value", [None, "", "0", "off"])
def test_switched_off_installs_only_the_name(
    value: str | None, monkeypatch: pytest.MonkeyPatch
) -> None:
    if value is None:
        monkeypatch.delenv(pool_metrics.SWITCH_ENV)
    else:
        monkeypatch.setenv(pool_metrics.SWITCH_ENV, value)
    monkeypatch.setenv(engine.PROCESS_ENV, "api")
    built = engine.build_engine(DSN, pool_pre_ping=True)
    assert type(built.pool) is QueuePool
    assert not built.pool.dispatch.checkout and not built.pool.dispatch.checkin
    assert _connect_params(built)["fallback_application_name"] == "api"
    assert pool_state() is None


def test_switched_on_keeps_the_pool_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    measured = engine.build_engine(DSN, pool_pre_ping=True).pool
    monkeypatch.delenv(pool_metrics.SWITCH_ENV)
    plain = engine.build_engine(DSN, pool_pre_ping=True).pool
    assert isinstance(measured, MeasuredPool)
    for name in ("_max_overflow", "_timeout", "_recycle", "_pre_ping", "_reset_on_return"):
        assert getattr(measured, name) == getattr(plain, name)
    assert measured.size() == plain.size() == 5


def test_an_unpooled_engine_stays_unpooled_and_is_counted() -> None:
    pool = engine.build_engine(DSN, poolclass=NullPool).pool
    assert type(pool) is NullPool
    assert pool.dispatch.checkout


def test_the_name_never_replaces_one_the_dsn_or_the_door_sets() -> None:
    params = _connect_params(engine.build_engine(f"{DSN}?application_name=mine"))
    assert params["application_name"] == "mine"  # libpq uses the fallback only without this
    params = _connect_params(engine.build_engine(DSN, connect_args={"connect_timeout": 7}))
    assert params["connect_timeout"] == 7
    assert params["fallback_application_name"]


def test_a_door_keeps_its_own_connection_options(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(connection_purge, "_engine", None)
    params = _connect_params(connection_purge._get_engine())
    assert params["options"] == "-c statement_timeout=60000 -c lock_timeout=10000"
    assert params["connect_timeout"] == 10


@pytest.mark.parametrize(
    ("door", "cache", "getter"),
    [
        (session, "_engine", "_get_engine"),
        (admin, "_admin_engine", "_get_admin_engine"),
        (credential, "_credential_engine", "_get_credential_engine"),
        (webhook, "_webhook_engine", "_get_webhook_engine"),
        (webhook, "_webhook_worker_engine", "_get_webhook_worker_engine"),
        (creative_worker, "_engine", "_get_engine"),
        (reels_worker, "_engine", "_get_engine"),
        (connection_purge, "_engine", "_get_engine"),
    ],
)
def test_a_pooled_door_still_checks_a_connection_before_using_it(
    door: object, cache: str, getter: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(door, cache, None)
    assert getattr(door, getter)().pool._pre_ping is True


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (None, "qualify-local"),
        ("  ", "qualify-local"),
        ("calendar-worker", "calendar-worker"),
        ("x" * 80, "x" * 63),
        ("ñandú", "?and?"),
    ],
)
def test_process_name(value: str | None, expected: str, monkeypatch: pytest.MonkeyPatch) -> None:
    if value is None:
        monkeypatch.delenv(engine.PROCESS_ENV, raising=False)
    else:
        monkeypatch.setenv(engine.PROCESS_ENV, value)
    assert engine.process_name() == expected
