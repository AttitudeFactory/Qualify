"""Postgres connections per process (m-25398458). Offline: fake Redis, fake connections."""

from __future__ import annotations

import ast
import asyncio
import json
import logging
import time
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from qualify_shared.db import engine, pool_metrics
from qualify_shared.db.pool_metrics import MeasuredPool, observe

from qualify_api import runtime_metrics
from qualify_api.runtime_metrics import cli, monitor, store
from qualify_api.runtime_metrics.histogram import Histogram, Snapshot
from qualify_api.runtime_metrics.store import Connections

SRC = Path(runtime_metrics.__file__).resolve().parents[1]
AT = datetime(2026, 12, 24, 10, 3, tzinfo=UTC)
NOW = datetime(2026, 12, 24, 12, 0, tzinfo=UTC)
RANGE = ["--from", "2026-12-24T10:00", "--to", "2026-12-24T10:10"]


class FakeRedis:
    """Its own pipeline; `fail` / `delay` simulate an outage."""

    def __init__(self) -> None:
        self.hashes: dict[str, dict[str, str]] = {}
        self.ttls: dict[str, int] = {}
        self.fail = False
        self.delay = 0.0
        self.calls = 0
        self._read: list[dict[str, str]] = []

    def pipeline(self) -> FakeRedis:
        return self

    def hset(self, key: str, mapping: dict[str, str]) -> None:
        if not self.fail:
            self.hashes.setdefault(key, {}).update(mapping)

    def expire(self, key: str, seconds: int) -> None:
        self.ttls[key] = seconds

    def hgetall(self, key: str) -> None:
        self._read.append(dict(self.hashes.get(key, {})))

    def execute(self) -> list[dict[str, str]]:
        self.calls += 1
        time.sleep(self.delay)
        if self.fail:
            raise TimeoutError("redis://user:secret@host timed out")
        read, self._read = self._read, []
        return read


def _snapshot(*milliseconds: float) -> Snapshot:
    histogram = Histogram()
    for value in milliseconds:
        histogram.record(value / 1000)
    return histogram.drain()


class FakeConnection:
    def rollback(self) -> None: ...

    def close(self) -> None: ...


@pytest.fixture(autouse=True)
def redis(monkeypatch: pytest.MonkeyPatch) -> Iterator[FakeRedis]:
    fake = FakeRedis()
    monkeypatch.setenv(pool_metrics.SWITCH_ENV, "1")
    monkeypatch.setenv(engine.PROCESS_ENV, "calendar-worker")
    monkeypatch.setattr(pool_metrics, "_process", pool_metrics._Process())
    monkeypatch.setattr(monitor, "new_client", lambda: fake)
    monkeypatch.setattr(cli, "new_client", lambda: fake)
    monkeypatch.setattr(cli, "_now", lambda: NOW)
    yield fake


def _pool() -> MeasuredPool:
    pool = MeasuredPool(FakeConnection, pool_size=2)
    observe(pool)
    return pool


def _stored(redis: FakeRedis) -> dict[str, str]:
    """metric -> raw value, of the only hash."""
    ((key, fields),) = redis.hashes.items()
    assert key.startswith("qualify:runtime:calendar-worker:")
    assert redis.ttls[key] == 14 * 24 * 3600
    return {name.split(":")[1]: raw for name, raw in fields.items()}


# -- recording -----------------------------------------------------------------------------


def test_a_worker_records_its_peak_and_its_waits(redis: FakeRedis) -> None:
    with runtime_metrics.measure_connections():
        pool = _pool()
        held = [pool.connect(), pool.connect()]
        for connection in held:
            connection.close()
    stored = _stored(redis)
    assert set(stored) == {"db_wait", "db_conns"}
    assert json.loads(stored["db_conns"]) == [2, 2]
    assert Snapshot.from_json(stored["db_wait"]).count == 2
    assert pool_metrics._process.record_wait is None  # nothing piles up after the block


def test_a_connection_held_since_an_earlier_minute_counts_in_the_next_ones(
    redis: FakeRedis,
) -> None:
    held = _pool().connect()
    flusher = monitor.Flusher("calendar-worker", {"db_wait": Histogram()})
    for minute in range(3):
        flusher.flush((AT + timedelta(minutes=minute)).timestamp())
    held.close()
    reading = store.read_range(redis, "calendar-worker", AT, AT + timedelta(minutes=5))
    assert reading.connections == {
        AT + timedelta(minutes=minute): Connections(1, 1) for minute in range(3)
    }


def test_api_and_reflex_record_them_too(redis: FakeRedis) -> None:
    async def run() -> None:
        async with runtime_metrics.measure_runtime(service="calendar-worker"):
            _pool().connect().close()

    asyncio.run(run())
    assert {"db_wait", "db_conns"} <= set(_stored(redis))


def test_switched_off_starts_nothing(redis: FakeRedis, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(pool_metrics.SWITCH_ENV)
    monkeypatch.setattr(monitor, "Flusher", None)  # calling it would fail
    with runtime_metrics.measure_connections():
        assert pool_metrics._process.record_wait is None
    assert redis.calls == 0


def test_redis_down_leaves_queries_and_the_worker_alone(
    redis: FakeRedis, caplog: pytest.LogCaptureFixture
) -> None:
    redis.fail = True
    with runtime_metrics.measure_connections():
        _pool().connect().close()
    warnings = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert warnings == ["runtime.metrics.redis_failed service=calendar-worker error=TimeoutError"]


def test_a_hung_redis_does_not_hold_the_exit(
    redis: FakeRedis, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(monitor, "FINAL_FLUSH_TIMEOUT", 0.1)
    redis.delay = 2
    started = time.perf_counter()
    with runtime_metrics.measure_connections():
        _pool().connect().close()
    assert time.perf_counter() - started < 1


def test_the_workers_own_result_and_error_pass_through() -> None:
    def work() -> int:
        with runtime_metrics.measure_connections():
            return 3

    assert work() == 3
    with pytest.raises(KeyError, match="own"), runtime_metrics.measure_connections():
        raise KeyError("own")


def test_a_failed_start_leaves_the_worker_running(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def refuse(self: monitor.Flusher) -> None:
        raise RuntimeError("can't start new thread")

    monkeypatch.setattr(monitor.Flusher, "start", refuse)
    with runtime_metrics.measure_connections():
        _pool().connect().close()
    assert "runtime.metrics.start_failed" in caplog.text


@pytest.mark.parametrize(
    ("path", "loop"),
    [
        ("ads/reads_cli.py", "run"),
        ("catalog/media_worker.py", "run_loop"),
        ("connections/purge_worker.py", "run_worker"),
        ("conversations/worker.py", "run_worker"),
        ("creative/worker/__main__.py", "run_loop"),
        ("planner/worker.py", "run_worker"),
        ("referentes/worker.py", "run_loop"),
        ("webhooks/worker.py", "_run_loop"),
        ("whatsapp/worker.py", "_run_all"),
    ],
)
def test_every_worker_measures_its_loop(path: str, loop: str) -> None:
    tree = ast.parse((SRC / path).read_text(encoding="utf-8"))
    (main,) = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "main"]
    (measured,) = [
        node
        for node in ast.walk(main)
        if isinstance(node, ast.With)
        for item in node.items
        if ast.unparse(item.context_expr) == "measure_connections()"
    ]

    def loop_calls(*roots: ast.AST) -> set[ast.AST]:
        return {
            node
            for root in roots
            for node in ast.walk(root)
            if isinstance(node, ast.Call) and ast.unparse(node.func) == loop
        }

    assert loop_calls(main)
    assert loop_calls(*measured.body) == loop_calls(main)  # none runs unmeasured


# -- reading -------------------------------------------------------------------------------


def _write(
    redis: FakeRedis, service: str, instance: str, held: Connections, minute: int = 0
) -> None:
    at = AT + timedelta(minutes=minute)
    store.write_minute(redis, service, at, instance, {"db_conns": held})


def test_only_numbers_are_stored(redis: FakeRedis) -> None:
    _write(redis, "api", "aa", Connections(5, 2))
    assert redis.hashes == {"qualify:runtime:api:2026122410": {"03:db_conns:aa": "[5,2]"}}


def test_the_two_containers_of_a_deploy_add_up(redis: FakeRedis) -> None:
    _write(redis, "api", "old", Connections(5, 2))
    _write(redis, "api", "new", Connections(3, 1))
    _write(redis, "api", "new", Connections(6, 1), minute=1)
    reading = store.read_range(redis, "api", AT, AT + timedelta(minutes=2))
    assert reading.connections == {
        AT: Connections(8, 3),
        AT + timedelta(minutes=1): Connections(6, 1),
    }


def _report(capsys: pytest.CaptureFixture[str], *args: str) -> dict:
    assert cli.main([*RANGE, "--json", *args]) == 0
    return json.loads(capsys.readouterr().out)


def test_the_report_has_each_process_and_the_worst_minute(
    redis: FakeRedis, capsys: pytest.CaptureFixture[str]
) -> None:
    _write(redis, "api", "aa", Connections(15, 4))
    _write(redis, "media-worker", "bb", Connections(9, 9), minute=1)
    _write(redis, "api", "aa", Connections(10, 10), minute=1)
    store.write_minute(redis, "api", AT, "aa", {"db_wait": _snapshot(0, 0, 0, 80)})
    report = _report(capsys)
    api = report["connections"]["services"]["api"]
    assert (api["max_open"], api["max_in_use"]) == (15, 10)
    assert api["wait"] == {
        "count": 4,
        "p50_ms": 0.5,
        "p95_ms": 100,
        "p99_ms": 100,
        "max_ms": 80,
    }
    assert (api["minutes_with_data"], api["minutes_in_range"]) == (2, 10)
    # 15 + 9 never happened in the same minute.
    assert report["connections"]["peak_total"] == {
        "open": 19,
        "at": "2026-12-24 10:04",
        "alarm": False,
        "by_service": {"api": 10, "media-worker": 9},
    }
    assert set(report["services"]) == {"api", "reflex"}
    assert set(report["connections"]["services"]) == set(store.PROCESSES)


@pytest.mark.parametrize(("opened", "alarm"), [(69, False), (70, True)])
def test_the_alarm(
    opened: int, alarm: bool, redis: FakeRedis, capsys: pytest.CaptureFixture[str]
) -> None:
    _write(redis, "api", "aa", Connections(40, 1))
    _write(redis, "reflex", "bb", Connections(opened - 40, 1))
    assert cli.main(RANGE) == 0
    out = capsys.readouterr().out
    assert (
        f"Máximo entre todos los procesos: {opened} abiertas (2026-12-24 10:03).\n"
        f"En ese minuto: api 40, reflex {opened - 40}.\n"
        "Es aproximado: suma el máximo de cada proceso en ese minuto (juntos pudieron ser "
        "menos) y no cuenta migrate, respaldos ni psql." in out
    )
    warning = (
        "Atención: llegó a 70 o más y Postgres admite 100 por defecto. No des más hilos a "
        "ningún proceso. Si a esa hora hubo un deploy, puede ser pasajero: cuentan el "
        "contenedor viejo y el nuevo. Si no, mira quién las tiene: "
        "docs/despliegue-hetzner.md §7.7."
    )
    assert (warning in out) is alarm
    assert "Sin datos en ese rango" not in out


def test_the_worst_minute_by_process_largest_first(
    redis: FakeRedis, capsys: pytest.CaptureFixture[str]
) -> None:
    _write(redis, "api", "old", Connections(8, 1))
    _write(redis, "api", "new", Connections(7, 1))
    _write(redis, "creative-worker", "cc", Connections(10, 1))
    _write(redis, "reflex", "bb", Connections(20, 1))
    _write(redis, "media-worker", "dd", Connections(30, 1), minute=1)
    assert cli.main(RANGE) == 0
    assert "En ese minuto: reflex 20, api 15, creative-worker 10." in capsys.readouterr().out


def test_a_worst_minute_with_nothing_open_has_no_breakdown_line(
    redis: FakeRedis, capsys: pytest.CaptureFixture[str]
) -> None:
    _write(redis, "api", "aa", Connections(0, 1))
    assert cli.main(RANGE) == 0
    out = capsys.readouterr().out
    assert "0 abiertas" in out
    assert "En ese minuto" not in out


def test_processes_without_connections_share_one_line(
    redis: FakeRedis, capsys: pytest.CaptureFixture[str]
) -> None:
    for service in store.PROCESSES:
        if service not in ("media-worker", "reels-worker"):
            _write(redis, service, "aa", Connections(1, 1))
    assert cli.main(RANGE) == 0
    out = capsys.readouterr().out
    assert (
        "Sin datos de conexiones: media-worker, reels-worker. No abrieron ninguna, están "
        "detenidos o no miden." in out
    )
    assert "media-worker /" not in out and "reels-worker /" not in out
    assert "api / 1 / 1 / 0 /" in out


def test_no_connections_at_all_keeps_the_rows_and_the_message(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert cli.main(RANGE) == 0
    out = capsys.readouterr().out
    assert "Sin datos en ese rango." in out
    assert "Sin datos de conexiones" not in out
    assert "media-worker / — / — / 0 /" in out


def test_the_headers_and_the_percentile_note(
    redis: FakeRedis, capsys: pytest.CaptureFixture[str]
) -> None:
    store.write_minute(redis, "api", AT, "aa", {"pool_wait": _snapshot(2)})
    assert cli.main(RANGE) == 0
    out = capsys.readouterr().out
    assert "api / espera de un hilo / 1 /" in out
    assert (
        "proceso / máximo abiertas / máximo en uso / pedidos de conexión / espera p50 / "
        "espera p95 / espera p99 / espera máxima / minutos con datos" in out
    )
    assert (
        "por eso puede ser menor. 0.5 ms es el tramo más bajo: incluye los que no esperaron." in out
    )


def test_one_worker_alone(redis: FakeRedis, capsys: pytest.CaptureFixture[str]) -> None:
    _write(redis, "media-worker", "aa", Connections(4, 3))
    _write(redis, "api", "bb", Connections(9, 3))
    assert cli.main([*RANGE, "--service", "media-worker"]) == 0
    out = capsys.readouterr().out
    assert out.startswith("Conexiones, 2026-12-24 10:00 a 2026-12-24 10:10 (UTC)")
    assert "media-worker / 4 / 3 / 0 / — / — / — / — / 1/10" in out
    assert "api" not in out and "todos los procesos" not in out
    report = _report(capsys, "--service", "media-worker")
    assert report["services"] == {}
    assert "peak_total" not in report["connections"]


def test_what_was_stored_before_connections_is_still_readable(
    redis: FakeRedis, capsys: pytest.CaptureFixture[str]
) -> None:
    store.write_minute(redis, "api", AT, "aa", {"pool_wait": _snapshot(2)})
    report = _report(capsys)
    assert report["services"]["api"]["pool_wait"]["count"] == 1
    assert report["connections"]["services"]["api"]["max_open"] is None
    assert report["connections"]["peak_total"] is None
    assert report["damaged"] == 0


@pytest.mark.parametrize("raw", ["[1]", "5", "null", '{"a":1,"b":2}', '["x",1]', "nope"])
def test_damaged_connections_are_skipped_and_counted(
    raw: str, redis: FakeRedis, capsys: pytest.CaptureFixture[str]
) -> None:
    _write(redis, "api", "aa", Connections(5, 2))
    redis.hashes["qualify:runtime:api:2026122410"]["03:db_conns:bb"] = raw
    report = _report(capsys)
    assert report["damaged"] == 1
    assert report["connections"]["services"]["api"]["max_open"] == 5
