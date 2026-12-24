"""Collect the measures and write them once a minute (m-25398455): the thread pool and the
event loop of `api` and `reflex`, the Postgres connections of every process (m-25398458), and
the time and bytes of each Reflex event (m-25398459).

Off unless `QUALIFY_RUNTIME_METRICS` says otherwise; then nothing at all is installed.
Writing happens on a thread of its own, never on the loop or the default pool, which are
what is being measured.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import math
import secrets
import sys
import threading
import time
from collections.abc import AsyncIterator, Callable, Iterator, Mapping
from concurrent.futures import Future, ThreadPoolExecutor
from datetime import UTC, datetime
from typing import Any

from qualify_shared.db import pool_metrics
from qualify_shared.db.engine import process_name
from qualify_shared.db.pool_metrics import enabled

from qualify_api.runtime_metrics import events as event_stats
from qualify_api.runtime_metrics.events import EventStats
from qualify_api.runtime_metrics.histogram import Histogram, Snapshot
from qualify_api.runtime_metrics.store import (
    DB_CONNECTIONS,
    DB_WAIT,
    METRICS,
    Connections,
    new_client,
    write_events,
    write_minute,
)

logger = logging.getLogger("qualify_api.runtime_metrics")

LAG_INTERVAL = 0.1
FINAL_FLUSH_TIMEOUT = 2.0


class MeasuringExecutor(ThreadPoolExecutor):
    """The default pool, same size, that also records how long each call waited to start."""

    def __init__(self, waits: Histogram, max_workers: int | None = None) -> None:
        super().__init__(max_workers=max_workers, thread_name_prefix="asyncio")
        self._waits = waits

    def submit(self, fn: Callable[..., Any], /, *args: Any, **kwargs: Any) -> Future:
        queued = time.perf_counter()

        def run() -> Any:
            self._waits.record(time.perf_counter() - queued)
            return fn(*args, **kwargs)

        return super().submit(run)


async def watch_loop_lag(lag: Histogram, interval: float = LAG_INTERVAL) -> None:
    """How late the loop wakes this task. Runs until cancelled.

    The next wake-up is expected from the actual one, so a long pause is one sample."""
    failed = False
    while True:
        try:
            expected = time.perf_counter() + interval
            await asyncio.sleep(interval)
            lag.record(max(0.0, time.perf_counter() - expected))
        except Exception:  # noqa: BLE001 — CancelledError is not an Exception
            if not failed:
                logger.warning("runtime.metrics.lag_failed", exc_info=True)
                failed = True


class Flusher:
    """A daemon thread that logs and stores each minute, plus what is left at shutdown."""

    def __init__(self, service: str, histograms: dict[str, Histogram]) -> None:
        self._service = service
        self._histograms = histograms
        self._instance = secrets.token_hex(4)
        self._client = None
        self._failing = False
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="runtime-metrics", daemon=True)

    def start(self) -> None:
        self._thread.start()

    def request_stop(self) -> None:
        self._stop.set()

    def is_alive(self) -> bool:
        return self._thread.is_alive()

    def join(self, timeout: float) -> None:
        self._thread.join(timeout)

    def _run(self) -> None:
        started = time.time()
        while True:
            # Just past the next minute boundary, so each period falls in one minute.
            boundary = (started // 60 + 1) * 60 + 0.05
            while not self._stop.is_set() and 0 < (left := boundary - time.time()) <= 61:
                self._stop.wait(left)
            stopping = self._stop.is_set()
            self.flush(started)
            if stopping:
                return
            started = time.time()

    def flush(self, started: float) -> None:
        """Hand over the period that began at `started` (epoch seconds). Never raises."""
        try:
            snapshots = {metric: h.drain() for metric, h in self._histograms.items()}
            peak = pool_metrics.take_peak()
            logger.info(
                "runtime.metrics service=%s %s %s[open=%d in_use=%d]",
                self._service,
                " ".join(_summary(metric, snapshot) for metric, snapshot in snapshots.items()),
                DB_CONNECTIONS,
                peak.open,
                peak.in_use,
            )
            measures = {**snapshots, DB_CONNECTIONS: Connections(peak.open, peak.in_use)}
            # No log line for these: there are too many names to print every minute.
            events = event_stats.drain() if self._service == "reflex" else {}
            if any(measures.values()) or events:
                self._store(datetime.fromtimestamp(started, UTC), measures, events)
        except Exception:  # noqa: BLE001 — measuring must never break the app
            logger.warning("runtime.metrics.flush_failed", exc_info=True)

    def _store(
        self,
        started: datetime,
        measures: Mapping[str, Snapshot | Connections],
        events: Mapping[str, EventStats],
    ) -> None:
        """A minute Redis does not take is dropped; said once per outage, not per minute."""
        try:
            if self._client is None:
                self._client = new_client()
            write_minute(self._client, self._service, started, self._instance, measures)
            write_events(self._client, self._service, started, self._instance, events)
        except Exception as error:  # noqa: BLE001
            if not self._failing:
                # The type only: a Redis message can quote the URL, password included.
                logger.warning(
                    "runtime.metrics.redis_failed service=%s error=%s",
                    self._service,
                    type(error).__name__,
                )
                self._failing = True
        else:
            if self._failing:
                logger.info("runtime.metrics.redis_recovered service=%s", self._service)
                self._failing = False


def _summary(metric: str, snapshot: Snapshot) -> str:
    def ms(value: float | None) -> str:
        if value is None:
            return "-"
        return ">60s" if math.isinf(value) else f"{value:g}ms"

    p50, p95, p99 = (ms(snapshot.percentile(p)) for p in (50, 95, 99))
    largest = ms(snapshot.max_ms if snapshot else None)
    return f"{metric}[count={snapshot.count} p50={p50} p95={p95} p99={p99} max={largest}]"


def _show_info_logs() -> None:
    """The `api` container configures no root logger (uvicorn sets up only its own), so our
    INFO lines would be lost. Where the root has a handler (Reflex), leave it to that one."""
    if logging.getLogger().handlers or logger.handlers:
        return
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)


def _start(service: str) -> tuple[Flusher, asyncio.Task[None]] | None:
    """Install the measures; None, with a warning and nothing left behind, if that fails.

    The default executor is replaced last: it is the one step that cannot be undone."""
    flusher = lag = None
    try:
        _show_info_logs()
        histograms = {metric: Histogram() for metric in (*METRICS, DB_WAIT)}
        flusher = Flusher(service, histograms)
        flusher.start()
        pool_metrics.record_waits(histograms[DB_WAIT].record)
        lag = asyncio.create_task(
            watch_loop_lag(histograms["loop_lag"]), name="runtime-metrics-lag"
        )
        # Stays installed after the block: the loop shuts its default executor down itself,
        # and other shutdown hooks still use it. An executor someone already used is left
        # alone: its queued work finishes there and the interpreter joins its threads at exit.
        asyncio.get_running_loop().set_default_executor(MeasuringExecutor(histograms["pool_wait"]))
    except Exception:  # noqa: BLE001 — measuring must never stop the app from starting
        logger.warning("runtime.metrics.start_failed", exc_info=True)
        if lag is not None:
            lag.cancel()
        if flusher is not None:
            pool_metrics.record_waits(None)
            flusher.request_stop()
        return None
    return flusher, lag


async def _stop(flusher: Flusher, lag: asyncio.Task[None]) -> None:
    """Stop the lag task and give the last flush a bounded time. Raises only CancelledError."""
    try:
        lag.cancel()
        await asyncio.wait([lag])
        flusher.request_stop()
        loop = asyncio.get_running_loop()
        deadline = loop.time() + FINAL_FLUSH_TIMEOUT
        while flusher.is_alive() and loop.time() < deadline:
            await asyncio.sleep(0.02)
    except Exception:  # noqa: BLE001 — nor from stopping
        logger.warning("runtime.metrics.stop_failed", exc_info=True)
    finally:
        pool_metrics.record_waits(None)


@contextlib.asynccontextmanager
async def measure_runtime(*, service: str) -> AsyncIterator[None]:
    """Measure this process's default pool and event loop while the block runs."""
    started = _start(service) if enabled() else None
    if started is None:
        yield
        return
    try:
        yield
    finally:
        await _stop(*started)


def _start_connections() -> Flusher | None:
    flusher = None
    try:
        _show_info_logs()
        waits = Histogram()
        flusher = Flusher(process_name(), {DB_WAIT: waits})
        flusher.start()
        pool_metrics.record_waits(waits.record)
    except Exception:  # noqa: BLE001 — measuring must never stop a worker from starting
        logger.warning("runtime.metrics.start_failed", exc_info=True)
        return None
    return flusher


@contextlib.contextmanager
def measure_connections() -> Iterator[None]:
    """Record this worker's Postgres connections, and only them, while the block runs.

    It installs no signal handler: a worker that SIGTERM kills outright loses the minute in
    progress. The others give the last write a bounded time."""
    flusher = _start_connections() if enabled() else None
    if flusher is None:
        yield
        return
    try:
        yield
    finally:
        try:
            flusher.request_stop()
            flusher.join(FINAL_FLUSH_TIMEOUT)
        except Exception:  # noqa: BLE001
            logger.warning("runtime.metrics.stop_failed", exc_info=True)
        finally:
            pool_metrics.record_waits(None)
