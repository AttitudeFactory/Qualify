"""How many Postgres connections this process holds, and how long it waits for one
(m-25398458).

Observation only, and only with `QUALIFY_RUNTIME_METRICS` on. Everything here is in memory:
`qualify_api.runtime_metrics` takes the figures once a minute. Nothing hands out an engine
or a connection.

One process has several engines (one per door), so the counts are of the whole process: the
peak is of the simultaneous total, not a sum of per-engine peaks.
"""

from __future__ import annotations

import logging
import os
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from functools import wraps
from typing import Any
from weakref import WeakSet

from sqlalchemy import event
from sqlalchemy.pool import Pool, PoolProxiedConnection, QueuePool
from sqlalchemy.util.queue import Queue

logger = logging.getLogger("qualify_shared.db.pool_metrics")

SWITCH_ENV = "QUALIFY_RUNTIME_METRICS"


def enabled() -> bool:
    return os.environ.get(SWITCH_ENV, "").strip().lower() in {"1", "true", "on", "yes"}


@dataclass(frozen=True)
class PoolState:
    """This process now. `in_use` + `idle` are the connections open in Postgres; `overflow`
    is how many of them are above the pools' fixed size."""

    in_use: int
    idle: int
    overflow: int


@dataclass(frozen=True)
class PoolPeak:
    """The most connections open, and the most in use, at one moment of a period."""

    open: int
    in_use: int


class _Process:
    """Sets, not counters: SQLAlchemy may report a return without its checkout, or a close
    twice. Weak: a connection dropped without a close leaves by itself."""

    def __init__(self) -> None:
        # Reentrant: the garbage collector can return an abandoned connection to its pool
        # (a checkin) in the middle of any of these methods.
        self._lock = threading.RLock()
        self._pools: WeakSet[QueuePool] = WeakSet()
        self._open: WeakSet[Any] = WeakSet()
        self._in_use: WeakSet[Any] = WeakSet()
        self._peak_open = 0
        self._peak_in_use = 0
        self.record_wait: Callable[[float], None] | None = None

    def add_pool(self, pool: QueuePool) -> None:
        with self._lock:
            self._pools.add(pool)

    def opened(self, connection: object, record: object) -> None:
        with self._lock:
            self._open.add(connection)
            self._peak_open = max(self._peak_open, len(self._open))

    def closed(self, connection: object, record: object) -> None:
        with self._lock:
            self._open.discard(connection)
            self._in_use.discard(record)

    def taken(self, connection: object, record: object, proxy: object) -> None:
        with self._lock:
            self._in_use.add(record)
            self._peak_in_use = max(self._peak_in_use, len(self._in_use))

    def returned(self, connection: object, record: object) -> None:
        with self._lock:
            self._in_use.discard(record)

    def waited(self, seconds: float) -> None:
        if self.record_wait is not None:
            self.record_wait(seconds)

    def state(self) -> PoolState:
        with self._lock:
            in_use = len(self._in_use)
            return PoolState(
                in_use=in_use,
                idle=max(0, len(self._open) - in_use),
                overflow=sum(max(0, pool.overflow()) for pool in self._pools),
            )

    def take_peak(self) -> PoolPeak:
        with self._lock:
            peak = PoolPeak(self._peak_open, self._peak_in_use)
            # What is still open or in use belongs to the next period too.
            self._peak_open, self._peak_in_use = len(self._open), len(self._in_use)
            return peak


_process = _Process()
_failed = False


def _harmless(measure: Callable[..., None]) -> Callable[..., None]:
    """A failure here must not reach the query that is being measured. Said once."""

    @wraps(measure)
    def run(*args: Any) -> None:
        global _failed
        try:
            measure(*args)
        except Exception:  # noqa: BLE001
            if not _failed:
                _failed = True
                logger.warning("db.pool_metrics.failed", exc_info=True)

    return run


@_harmless
def _opened(connection: object, record: object) -> None:
    _process.opened(connection, record)


@_harmless
def _closed(connection: object, record: object) -> None:
    _process.closed(connection, record)


@_harmless
def _taken(connection: object, record: object, proxy: object) -> None:
    _process.taken(connection, record, proxy)


@_harmless
def _returned(connection: object, record: object) -> None:
    _process.returned(connection, record)


@_harmless
def _waited(seconds: float) -> None:
    _process.waited(seconds)


@_harmless
def _add_pool(pool: QueuePool) -> None:
    _process.add_pool(pool)


_waiting = threading.local()


class _WaitQueue(Queue):
    """`QueuePool` blocks here only when every connection it may open is taken."""

    def get(self, block: bool = True, timeout: float | None = None) -> Any:
        if not block:
            return super().get(block, timeout)
        started = time.perf_counter()
        try:
            return super().get(block, timeout)
        finally:
            _waiting.seconds = getattr(_waiting, "seconds", 0.0) + time.perf_counter() - started


class MeasuredPool(QueuePool):
    """The default pool that also records, for every request of a connection, how long it
    waited because the pool was full: 0 when it was not, the whole wait when it ended in
    `TimeoutError`. Opening a connection and the pre-ping are not part of it."""

    _queue_class = _WaitQueue

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        _add_pool(self)

    def connect(self) -> PoolProxiedConnection:
        _waiting.seconds = 0.0
        try:
            return super().connect()
        finally:
            _waited(_waiting.seconds)


def observe(pool: Pool) -> None:
    """Count this pool's connections in the process total."""
    event.listen(pool, "connect", _opened)
    event.listen(pool, "close", _closed)
    event.listen(pool, "checkout", _taken)
    event.listen(pool, "checkin", _returned)


def pool_state() -> PoolState | None:
    """What this process holds right now; None when it is not measured."""
    return _process.state() if enabled() else None


def take_peak() -> PoolPeak:
    """The peak since the previous call. For the one recorder of the process."""
    return _process.take_peak()


def record_waits(record: Callable[[float], None] | None) -> None:
    """Send each wait (seconds) to `record`, on the thread that waited; None stops it."""
    _process.record_wait = record
