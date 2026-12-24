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
import types
from datetime import UTC, datetime, timedelta

import pytest

from qualify_api import runtime_metrics
from qualify_api.http.app import create_app
from qualify_api.runtime_metrics import cli, monitor, store
from qualify_api.runtime_metrics.histogram import BOUNDS_MS, Histogram, Snapshot

SWITCH = "QUALIFY_RUNTIME_METRICS"
# Second 0 of a minute: with the wall clock stopped here, no minute or hour boundary is crossed.
FROZEN = datetime(2026, 12, 24, 10, 0, tzinfo=UTC).timestamp()
NOW = datetime(2026, 12, 24, 12, 0, tzinfo=UTC)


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
    clock = types.SimpleNamespace(time=lambda: FROZEN, perf_counter=time.perf_counter)
    monkeypatch.setattr(monitor, "time", clock)

    async def run() -> None:
        async with runtime_metrics.measure_runtime(service="api"):
            assert await asyncio.to_thread(sum, (1, 2)) == 3
            await asyncio.sleep(0.25)
        # The pool keeps working after the exit: other shutdown hooks use it.
        assert await asyncio.to_thread(sum, (2, 2)) == 4

    asyncio.run(run())
    ((key, fields),) = fake.hashes.items()
    assert key == "qualify:runtime:api:2026122410"
    # No connection was open, so `db_conns` has nothing to say.
    assert {field.split(":")[1] for field in fields} == {"pool_wait", "loop_lag"}


def _fail_the_metrics_thread(monkeypatch: pytest.MonkeyPatch) -> None:
    """As when the process is out of threads; only ours, the test client needs its own."""
    start = threading.Thread.start

    def fail(thread: threading.Thread) -> None:
        if thread.name == "runtime-metrics":
            raise RuntimeError("can't start new thread")
        start(thread)

    monkeypatch.setattr(threading.Thread, "start", fail)


def _warnings(caplog: pytest.LogCaptureFixture) -> list[str]:
    return [
        r.getMessage()
        for r in caplog.records
        if r.levelno == logging.WARNING and r.name == "qualify_api.runtime_metrics"
    ]


def test_a_failed_start_leaves_the_app_serving_unmeasured(
    monkeypatch: pytest.MonkeyPatch, fake: FakeRedis, caplog: pytest.LogCaptureFixture
) -> None:
    from fastapi.testclient import TestClient

    monkeypatch.setenv(SWITCH, "1")
    _fail_the_metrics_thread(monkeypatch)
    app = create_app(configure_production=False)

    @app.get("/_probe")
    async def probe() -> dict[str, bool]:
        await asyncio.to_thread(sum, (1, 2))
        executor = asyncio.get_running_loop()._default_executor
        return {"ours": isinstance(executor, monitor.MeasuringExecutor)}

    with TestClient(app) as client:
        assert client.get("/_probe").json() == {"ours": False}
    assert _warnings(caplog) == ["runtime.metrics.start_failed"]
    assert fake.calls == 0


def test_a_failure_after_the_thread_started_stops_it(
    monkeypatch: pytest.MonkeyPatch, fake: FakeRedis, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setenv(SWITCH, "1")

    def no_executor(waits: Histogram) -> None:
        raise RuntimeError("no executor")

    monkeypatch.setattr(monitor, "MeasuringExecutor", no_executor)

    async def run() -> None:
        tasks = len(asyncio.all_tasks())
        async with runtime_metrics.measure_runtime(service="api"):
            await asyncio.sleep(0.05)
            assert len(asyncio.all_tasks()) == tasks
            assert not [t for t in threading.enumerate() if t.name == "runtime-metrics"]

    asyncio.run(run())
    assert _warnings(caplog) == ["runtime.metrics.start_failed"]


@pytest.mark.parametrize("broken", [None, "start", "stop"])
def test_an_error_from_the_app_body_propagates(
    broken: str | None, monkeypatch: pytest.MonkeyPatch, fake: FakeRedis
) -> None:
    monkeypatch.setenv(SWITCH, "1")
    if broken == "start":
        _fail_the_metrics_thread(monkeypatch)
    elif broken == "stop":
        monkeypatch.setattr(monitor.Flusher, "request_stop", _raise_runtime_error)
        monkeypatch.setattr(monitor, "FINAL_FLUSH_TIMEOUT", 0.05)
    error = KeyError("from the app")

    async def run() -> None:
        async with runtime_metrics.measure_runtime(service="api"):
            raise error

    with pytest.raises(KeyError) as raised:
        asyncio.run(run())
    assert raised.value is error


def _raise_runtime_error(*args: object) -> None:
    raise RuntimeError("teardown")


def test_a_failed_stop_only_warns(
    monkeypatch: pytest.MonkeyPatch, fake: FakeRedis, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setenv(SWITCH, "1")
    monkeypatch.setattr(monitor.Flusher, "request_stop", _raise_runtime_error)

    async def run() -> None:
        async with runtime_metrics.measure_runtime(service="api"):
            pass

    asyncio.run(run())
    assert _warnings(caplog) == ["runtime.metrics.stop_failed"]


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
        import asyncio, logging, sys, time, types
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
        # A stopped wall clock: only the exit of each block writes a line.
        monitor.time = types.SimpleNamespace(time=lambda: 0.0, perf_counter=time.perf_counter)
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
    reading = store.read_range(
        redis, "api", base + timedelta(minutes=1), base + timedelta(minutes=3)
    )
    snapshot, minutes = reading.metrics["loop_lag"]
    assert snapshot.count == 3
    assert snapshot.max_ms == pytest.approx(4)
    assert minutes == 2
    assert reading.metrics["pool_wait"] == (Snapshot(), 0)
    assert reading.damaged == 0
    assert (
        store.read_range(redis, "reflex", base, base + timedelta(hours=1)).metrics["loop_lag"][1]
        == 0
    )


@pytest.fixture
def cli_redis(monkeypatch: pytest.MonkeyPatch) -> FakeRedis:
    fake = FakeRedis()
    monkeypatch.setattr(cli, "new_client", lambda: fake)
    monkeypatch.setattr(cli, "_now", lambda: NOW)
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
    out = capsys.readouterr().out
    assert (
        "Sin datos en ese rango. Se guardan 14 días y solo si QUALIFY_RUNTIME_METRICS "
        "está encendida en el servicio." in out
    )
    assert (
        "Los percentiles son el límite superior del tramo donde cae la muestra; "
        "el máximo es exacto, por eso puede ser menor." in out
    )
    assert "Solo se guardan" not in out
    assert "dañado" not in out


def test_cli_read_failure(cli_redis: FakeRedis, capsys: pytest.CaptureFixture[str]) -> None:
    cli_redis.fail = True
    assert cli.main(RANGE) == 1
    assert capsys.readouterr().err == (
        "No se pudieron leer las medidas (TimeoutError). Revisa que Redis esté arriba y que "
        "QUALIFY_REDIS_URL sea correcta.\n"
    )


@pytest.mark.parametrize(
    ("name", "raw"),
    [
        ("04:pool_wait:bb", "not json"),
        ("04:pool_wait:bb", "[]"),
        ("04:pool_wait:bb", '{"b":[],"m":1}'),
        ("04:pool_wait:bb", '{"b":{"1":1}}'),
        ("unexpected", "{}"),
        ("xx:pool_wait:bb", "{}"),
        ("99:pool_wait:bb", "{}"),
        ("04:other:bb", "{}"),
    ],
)
def test_cli_skips_and_counts_damaged_fields(
    name: str, raw: str, cli_redis: FakeRedis, capsys: pytest.CaptureFixture[str]
) -> None:
    _fill(cli_redis)
    cli_redis.hashes["qualify:runtime:api:2026122410"][name] = raw
    assert cli.main(RANGE) == 0
    out = capsys.readouterr().out
    assert "1/10" in out
    assert "Se omitió 1 dato dañado." in out
    assert cli.main([*RANGE, "--json"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["damaged"] == 1
    assert report["services"]["api"]["pool_wait"]["count"] == 2


def test_cli_counts_several_damaged_fields(
    cli_redis: FakeRedis, capsys: pytest.CaptureFixture[str]
) -> None:
    cli_redis.hashes["qualify:runtime:api:2026122410"] = {"a": "", "b": ""}
    assert cli.main(RANGE) == 0
    assert "Se omitieron 2 datos dañados." in capsys.readouterr().out


def test_cli_clamps_the_start_to_the_retention(
    cli_redis: FakeRedis, capsys: pytest.CaptureFixture[str]
) -> None:
    args = ["--from", "2026-01-01", "--to", "2026-12-24T10:10"]
    assert cli.main(args) == 0
    out = capsys.readouterr().out
    assert "Solo se guardan 14 días: se muestra desde 2026-12-10 12:00." in out
    assert cli.main([*args, "--json"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["from"] == "2026-12-10 12:00"
    assert report["retention_clamped"] is True


def test_cli_never_reads_past_now(cli_redis: FakeRedis, capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["--from", "2026-12-24", "--to", "2090-01-01", "--json"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["to"] == "2026-12-24 12:01"
    assert report["services"]["api"]["pool_wait"]["minutes_in_range"] == 12 * 60 + 1


def test_cli_future_end_without_start_shows_the_last_day(
    cli_redis: FakeRedis, capsys: pytest.CaptureFixture[str]
) -> None:
    assert cli.main(["--to", "2026-12-25", "--json"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert (report["from"], report["to"]) == ("2026-12-23 12:00", "2026-12-24 12:01")


def test_cli_range_older_than_the_retention(
    cli_redis: FakeRedis, capsys: pytest.CaptureFixture[str]
) -> None:
    assert cli.main(["--from", "2026-01-01", "--to", "2026-01-02", "--json"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["from"] == report["to"] == "2026-12-10 12:00"
    assert report["services"]["api"]["pool_wait"]["minutes_in_range"] == 0


@pytest.mark.parametrize(
    ("args", "message"),
    [
        (
            ["--from", "ayer"],
            'Fecha no válida: "ayer". Usa 2026-12-24 o 2026-12-24T15:00 (UTC si no indicas zona).',
        ),
        (["--to", "9999-12-31"], 'Fecha no válida: "9999-12-31".'),
        (["--to", "0001-01-01T00:00"], 'Fecha no válida: "0001-01-01T00:00".'),
        (["--from", "2026-12-24", "--to", "2026-12-20"], "--from debe ser anterior a --to"),
    ],
)
def test_cli_invalid_range(
    args: list[str],
    message: str,
    cli_redis: FakeRedis,
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert cli.main(args) == 2
    err = capsys.readouterr().err
    assert err.startswith(message)
    assert "isoformat" not in err


def test_cli_help_is_spanish(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as done:
        cli.main(["--help"])
    assert done.value.code == 0
    out = " ".join(capsys.readouterr().out.split())
    for english in ("usage", "options:", "show this help", "ISO date", "team command"):
        assert english not in out
    assert out.startswith("uso:")
    assert "últimas 24 horas" in out
    assert "la espera de un hilo" in out and "pool" not in out
    assert "con solo fecha incluye ese día completo" in out
    assert "con hora excluye ese minuto" in out
    for option in ("--from", "--to", "--service", "--json", "--help"):
        assert option in out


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
