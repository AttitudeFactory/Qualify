"""Runtime metrics (m-25398455). Offline: a fake Redis."""

from __future__ import annotations

import asyncio
import contextvars
import json
import logging
import math
import subprocess
import sys
import textwrap
import threading
import time
from datetime import UTC, datetime, timedelta

import pytest

from qualify_api import runtime_metrics
from qualify_api.http.app import create_app
from qualify_api.runtime_metrics import cli, monitor, store
from qualify_api.runtime_metrics.histogram import BOUNDS_MS, Histogram, Snapshot

SWITCH = "QUALIFY_RUNTIME_METRICS"


class FakeRedis:
    """The hash commands the module uses; `fail` / `delay` simulate an outage."""

    def __init__(self) -> None:
        self.hashes: dict[str, dict[str, str]] = {}
        self.ttls: dict[str, int] = {}
        self.fail = False
        self.delay = 0.0
        self.calls = 0

    def pipeline(self) -> FakePipeline:
        return FakePipeline(self)


class FakePipeline:
    def __init__(self, redis: FakeRedis) -> None:
        self.redis = redis
        self.commands: list[tuple] = []

    def hset(self, key: str, mapping: dict[str, str]) -> None:
        self.commands.append(("hset", key, dict(mapping)))

    def expire(self, key: str, seconds: int) -> None:
        self.commands.append(("expire", key, seconds))

    def hgetall(self, key: str) -> None:
        self.commands.append(("hgetall", key, None))

    def execute(self) -> list:
        self.redis.calls += 1
        if self.redis.delay:
            time.sleep(self.redis.delay)
        if self.redis.fail:
            raise TimeoutError("redis://user:secret@host timed out")
        results: list = []
        for name, key, value in self.commands:
            if name == "hset":
                self.redis.hashes.setdefault(key, {}).update(value)
            elif name == "expire":
                self.redis.ttls[key] = value
            else:
                results.append(dict(self.redis.hashes.get(key, {})))
        return results


@pytest.fixture
def fake(monkeypatch: pytest.MonkeyPatch) -> FakeRedis:
    redis = FakeRedis()
    monkeypatch.setattr(monitor, "new_client", lambda: redis)
    return redis


def test_saturated_pool_records_the_wait_and_changes_nothing() -> None:
    histogram = Histogram()
    executor = monitor.MeasuringExecutor(histogram, max_workers=1)
    variable: contextvars.ContextVar[str] = contextvars.ContextVar("variable", default="unset")
    release = threading.Event()

    def boom() -> None:
        raise KeyError("boom")

    async def run() -> None:
        loop = asyncio.get_running_loop()
        loop.set_default_executor(executor)
        variable.set("caller")
        blocker = asyncio.create_task(asyncio.to_thread(release.wait, 5))
        queued = asyncio.create_task(asyncio.to_thread(variable.get))
        failing = asyncio.create_task(asyncio.to_thread(boom))
        await asyncio.sleep(0)  # the three tasks submit first
        cancelled = loop.run_in_executor(None, boom)
        cancelled.cancel()
        await asyncio.sleep(0.05)
        release.set()
        assert await blocker is True
        assert await queued == "caller"
        with pytest.raises(KeyError, match="boom"):
            await failing
        with pytest.raises(asyncio.CancelledError):
            await cancelled

    asyncio.run(run())
    snapshot = histogram.drain()
    assert snapshot.count == 3  # the cancelled one never started
    assert 45 <= snapshot.max_ms < 5000


def test_default_size_is_the_standard_one() -> None:
    from concurrent.futures import ThreadPoolExecutor

    ours = monitor.MeasuringExecutor(Histogram())
    theirs = ThreadPoolExecutor()
    assert ours._max_workers == theirs._max_workers
    ours.shutdown()
    theirs.shutdown()


def test_a_blocked_loop_is_detected_and_counted_once() -> None:
    histogram = Histogram()

    async def run() -> None:
        task = asyncio.create_task(monitor.watch_loop_lag(histogram, interval=0.1))
        await asyncio.sleep(0.15)
        time.sleep(0.3)
        await asyncio.sleep(0.35)
        task.cancel()
        await asyncio.wait([task])
        assert task.cancelled()

    asyncio.run(run())
    snapshot = histogram.drain()
    assert snapshot.max_ms >= 200
    # One sample carries the pause: the next ones are not late by it.
    long = [n for index, n in snapshot.counts.items() if snapshot.bound(index) >= 200]
    assert sum(long) == 1


def test_the_lag_task_survives_an_error(caplog: pytest.LogCaptureFixture) -> None:
    class Broken(Histogram):
        calls = 0

        def record(self, seconds: float) -> None:
            self.calls += 1
            if self.calls == 1:
                raise RuntimeError("once")
            super().record(seconds)

    histogram = Broken()

    async def run() -> None:
        task = asyncio.create_task(monitor.watch_loop_lag(histogram, interval=0.01))
        await asyncio.sleep(0.1)
        assert not task.done()
        task.cancel()
        await asyncio.wait([task])

    asyncio.run(run())
    assert histogram.drain().count >= 1
    assert "lag_failed" in caplog.text


@pytest.mark.parametrize("value", [None, "", "0", "off", "false", "no"])
def test_switch_off_installs_nothing(
    value: str | None, monkeypatch: pytest.MonkeyPatch, fake: FakeRedis
) -> None:
    if value is None:
        monkeypatch.delenv(SWITCH, raising=False)
    else:
        monkeypatch.setenv(SWITCH, value)

    async def run() -> None:
        loop = asyncio.get_running_loop()
        installed: list[object] = []
        monkeypatch.setattr(loop, "set_default_executor", installed.append)
        tasks, threads = len(asyncio.all_tasks()), threading.active_count()
        async with runtime_metrics.measure_runtime(service="api"):
            assert installed == []
            assert len(asyncio.all_tasks()) == tasks
            assert threading.active_count() == threads

    asyncio.run(run())
    assert fake.calls == 0


@pytest.mark.parametrize("value", ["1", " TRUE ", "on", "Yes"])
def test_switch_on_values(value: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(SWITCH, value)
    assert monitor.enabled()


def test_context_manager_measures_and_flushes_on_exit(
    monkeypatch: pytest.MonkeyPatch, fake: FakeRedis
) -> None:
    monkeypatch.setenv(SWITCH, "1")

    async def run() -> None:
        async with runtime_metrics.measure_runtime(service="api"):
            assert await asyncio.to_thread(sum, (1, 2)) == 3
            await asyncio.sleep(0.25)
        # The pool keeps working after the exit: other shutdown hooks use it.
        assert await asyncio.to_thread(sum, (2, 2)) == 4

    asyncio.run(run())
    ((key, fields),) = fake.hashes.items()
    assert key.startswith("qualify:runtime:api:")
    assert {field.split(":")[1] for field in fields} == {"pool_wait", "loop_lag"}


def test_redis_down_warns_once_and_reports_the_recovery(
    fake: FakeRedis, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger="qualify_api.runtime_metrics")
    histograms = {"pool_wait": Histogram(), "loop_lag": Histogram()}
    flusher = monitor.Flusher("api", histograms)
    fake.fail = True
    for _ in range(3):
        histograms["loop_lag"].record(0.001)
        flusher.flush(time.time())
    fake.fail = False
    for _ in range(2):
        histograms["loop_lag"].record(0.001)
        flusher.flush(time.time())
    warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warnings) == 1
    assert "secret" not in caplog.text
    assert caplog.text.count("redis_recovered") == 1
    assert caplog.text.count("runtime.metrics service=api") == 5  # one line per flush


@pytest.mark.parametrize(("fail", "delay"), [(True, 0.0), (False, 30.0)])
def test_a_bad_redis_never_stops_the_app(
    fail: bool, delay: float, monkeypatch: pytest.MonkeyPatch, fake: FakeRedis
) -> None:
    monkeypatch.setenv(SWITCH, "1")
    monkeypatch.setattr(monitor, "FINAL_FLUSH_TIMEOUT", 0.2)
    fake.fail, fake.delay = fail, delay
    ticks: list[float] = []

    async def tick() -> None:
        while True:
            ticks.append(time.perf_counter())
            await asyncio.sleep(0.01)

    async def run() -> float:
        ticker = asyncio.create_task(tick())
        async with runtime_metrics.measure_runtime(service="api"):
            assert await asyncio.to_thread(sum, (1, 2)) == 3
            await asyncio.sleep(0.05)
            before, started = len(ticks), time.perf_counter()
        elapsed = time.perf_counter() - started
        if delay:
            assert len(ticks) - before > 3  # the loop kept running during the wait
        ticker.cancel()
        return elapsed

    assert asyncio.run(run()) < 5


def test_info_line_reaches_stdout_once_without_a_root_handler() -> None:
    """As in the api container: uvicorn configures its own loggers and nothing else."""
    script = """
        import asyncio, logging, sys
        from uvicorn.config import Config
        from qualify_api import runtime_metrics
        from qualify_api.runtime_metrics import monitor

        class Pipe:
            def hset(self, *a, **k): pass
            def expire(self, *a): pass
            def execute(self): return []

        class Redis:
            def pipeline(self): return Pipe()

        monitor.new_client = Redis
        Config("x:app").configure_logging()
        if sys.argv[1] == "basic":
            logging.basicConfig(level=logging.INFO, stream=sys.stdout)

        async def main():
            for _ in range(2):
                async with runtime_metrics.measure_runtime(service="api"):
                    await asyncio.sleep(0.15)

        asyncio.run(main())
        assert not logging.getLogger("qualify_api").handlers
    """
    for mode in ("bare", "basic"):
        done = subprocess.run(
            [sys.executable, "-c", textwrap.dedent(script), mode],
            capture_output=True,
            text=True,
            env={**_env(), SWITCH: "1"},
            timeout=60,
            check=True,
        )
        assert (done.stdout + done.stderr).count("runtime.metrics service=api") == 2, mode


def _env() -> dict[str, str]:
    import os

    return {**os.environ, "PYTHONPATH": os.pathsep.join(p for p in sys.path if p)}


def test_api_lifespan_measures_as_api(monkeypatch: pytest.MonkeyPatch) -> None:
    import contextlib

    from fastapi.testclient import TestClient

    from qualify_api.http import app as app_module

    seen: list[str] = []

    @contextlib.asynccontextmanager
    async def spy(*, service: str):
        seen.append(f"enter:{service}")
        yield
        seen.append(f"exit:{service}")

    monkeypatch.setattr(app_module, "measure_runtime", spy)
    with TestClient(create_app(configure_production=False)):
        assert seen == ["enter:api"]
    assert seen == ["enter:api", "exit:api"]


def _snapshot(*milliseconds: float) -> Snapshot:
    histogram = Histogram()
    for value in milliseconds:
        histogram.record(value / 1000)
    return histogram.drain()


def test_percentiles_are_bucket_upper_bounds() -> None:
    snapshot = _snapshot(*[0.2] * 50, *[8] * 45, *[40] * 4, 900)
    assert snapshot.count == 100
    assert snapshot.percentile(50) == 0.5
    assert snapshot.percentile(95) == 10
    assert snapshot.percentile(99) == 50
    assert snapshot.max_ms == pytest.approx(900)


def test_bounds_overflow_and_empty() -> None:
    assert BOUNDS_MS[0] == 0.5
    assert BOUNDS_MS[-1] == 60_000
    assert list(BOUNDS_MS) == sorted(set(BOUNDS_MS))
    assert _snapshot(61_000).percentile(50) == math.inf
    assert _snapshot(60_000).percentile(50) == 60_000
    assert _snapshot().percentile(50) is None
    assert not _snapshot()


def test_drain_empties_and_json_round_trips() -> None:
    histogram = Histogram()
    histogram.record(0.003)
    first = histogram.drain()
    assert histogram.drain().count == 0
    assert Snapshot.from_json(first.to_json()) == first
    merged = first.merge(_snapshot(3, 100))
    assert merged.count == 3
    assert merged.max_ms == pytest.approx(100, abs=0.01)


def test_keys_expire_in_14_days_and_hold_only_numbers() -> None:
    redis = FakeRedis()
    started = datetime(2026, 12, 24, 10, 7, 31, tzinfo=UTC)
    store.write_minute(
        redis, "api", started, "aa", {"loop_lag": _snapshot(1, 70_000), "pool_wait": _snapshot()}
    )
    (key,) = redis.hashes
    assert key == "qualify:runtime:api:2026122410"
    assert redis.ttls[key] == 14 * 24 * 3600
    ((field, raw),) = redis.hashes[key].items()  # the empty metric is not stored
    assert field == "07:loop_lag:aa"
    value = json.loads(raw)
    assert set(value) == {"b", "n", "m"}
    numbers = [value["n"], value["m"], *value["b"].values(), *map(int, value["b"])]
    assert all(isinstance(number, int | float) for number in numbers)


def test_merge_across_minutes_hours_instances_and_range_edges() -> None:
    redis = FakeRedis()
    base = datetime(2026, 12, 24, 10, 58, tzinfo=UTC)
    for minute, instance, value in [
        (0, "aa", 1),  # 10:58
        (1, "aa", 2),  # 10:59
        (1, "bb", 3),  # 10:59, a second process in the same minute
        (2, "bb", 4),  # 11:00, next hour
        (3, "bb", 5000),  # 11:01, the excluded end
    ]:
        started = base + timedelta(minutes=minute)
        store.write_minute(redis, "api", started, instance, {"loop_lag": _snapshot(value)})
    merged = store.read_range(
        redis, "api", base + timedelta(minutes=1), base + timedelta(minutes=3)
    )
    snapshot, minutes = merged["loop_lag"]
    assert snapshot.count == 3
    assert snapshot.max_ms == pytest.approx(4)
    assert minutes == 2
    assert merged["pool_wait"] == (Snapshot(), 0)
    assert store.read_range(redis, "reflex", base, base + timedelta(hours=1))["loop_lag"][1] == 0


@pytest.fixture
def cli_redis(monkeypatch: pytest.MonkeyPatch) -> FakeRedis:
    fake = FakeRedis()
    monkeypatch.setattr(cli, "new_client", lambda: fake)
    return fake


RANGE = ["--from", "2026-12-24T10:00", "--to", "2026-12-24T10:10"]


def _fill(redis: FakeRedis) -> None:
    started = datetime(2026, 12, 24, 10, 3, tzinfo=UTC)
    store.write_minute(redis, "api", started, "aa", {"pool_wait": _snapshot(2, 70_000)})


def test_cli_table(cli_redis: FakeRedis, capsys: pytest.CaptureFixture[str]) -> None:
    _fill(cli_redis)
    assert cli.main(RANGE) == 0
    out = capsys.readouterr().out
    assert "UTC" in out
    assert "2026-12-24 10:00" in out
    assert "api" in out and "reflex" in out
    assert ">60 s" in out
    assert "1/10" in out


def test_cli_json_one_service(cli_redis: FakeRedis, capsys: pytest.CaptureFixture[str]) -> None:
    _fill(cli_redis)
    before = dict(cli_redis.hashes)
    assert cli.main([*RANGE, "--service", "api", "--json"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["timezone"] == "UTC"
    assert list(report["services"]) == ["api"]
    pool = report["services"]["api"]["pool_wait"]
    assert pool["count"] == 2
    assert pool["p50_ms"] == 2
    assert pool["p99_ms"] == ">60 s"
    assert (pool["minutes_with_data"], pool["minutes_in_range"]) == (1, 10)
    assert cli_redis.hashes == before


def test_cli_without_data(cli_redis: FakeRedis, capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(RANGE) == 0
    assert "Sin datos" in capsys.readouterr().out


def test_cli_redis_down(cli_redis: FakeRedis, capsys: pytest.CaptureFixture[str]) -> None:
    cli_redis.fail = True
    assert cli.main(RANGE) == 1
    err = capsys.readouterr().err
    assert "Redis no responde" in err
    assert "secret" not in err


def test_cli_dates_and_default_range() -> None:
    now = datetime(2026, 12, 24, 12, 0, 30, tzinfo=UTC)
    start, end = cli.parse_range(None, None, now)
    assert (start, end) == (
        now - timedelta(hours=24) - timedelta(seconds=30),
        now.replace(minute=1, second=0),
    )
    start, end = cli.parse_range("2026-12-20", "2026-12-21", now)
    assert start == datetime(2026, 12, 20, tzinfo=UTC)
    assert end == datetime(2026, 12, 22, tzinfo=UTC)  # a date as --to includes that day
    start, _ = cli.parse_range("2026-12-24T08:00-05:00", None, now + timedelta(hours=2))
    assert start == datetime(2026, 12, 24, 13, 0, tzinfo=UTC)
    with pytest.raises(ValueError):
        cli.parse_range("2026-12-24", "2026-12-01", now)
