"""Time and bytes per Reflex event (m-25398459): collector, store, flusher and report.
Offline: a fake Redis. The Reflex side is `Qualify/test_event_metrics.py`."""

from __future__ import annotations

import importlib.util
import json
import math
import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from qualify_api.runtime_metrics import cli, events, monitor, store
from qualify_api.runtime_metrics.histogram import BOUNDS_MS, Histogram, Snapshot

# The fake Redis of the runtime metrics tests (no tests/ package to import it from).
_spec = importlib.util.spec_from_file_location(
    "_runtime_metrics_fake", Path(__file__).with_name("test_runtime_metrics.py")
)
_base = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_base)
FakeRedis = _base.FakeRedis

NOW = datetime(2026, 12, 24, 12, 0, tzinfo=UTC)
AT = datetime(2026, 12, 24, 10, 7, 31, tzinfo=UTC)


@pytest.fixture(autouse=True)
def _empty_collector() -> None:
    events.drain()


def _stats(*samples: tuple[float, int], background: bool = False) -> events.EventStats:
    collector = events.Collector()
    for seconds, sent in samples:
        collector.record("S.e", seconds, sent, background)
    return collector.drain()["S.e"]


def test_byte_bounds_keep_percentiles_within_ten_percent() -> None:
    bounds = events.BYTE_BOUNDS
    assert bounds[0] == 0 and bounds[1] == 100 and bounds[-1] >= 20 * 1024 * 1024
    assert all(b / a <= 1.1 + 1e-9 for a, b in zip(bounds[1:], bounds[2:], strict=False))
    for size in (100, 101, 1_234, 500_000, 200_000, 19_999_999):
        reported = _stats((0.001, size)).sent.percentile(50)
        assert size <= reported <= size * 1.1
    assert _stats((0.001, 0)).sent.percentile(95) == 0  # sent nothing is not «100 B»
    assert _stats((0.001, 10**9)).sent.percentile(95) == math.inf


def test_duration_uses_the_existing_bounds() -> None:
    stats = _stats((0.008, 1))
    assert stats.duration.bounds == BOUNDS_MS
    assert stats.duration.percentile(50) == 10


def test_the_existing_histogram_format_is_unchanged() -> None:
    histogram = Histogram()
    histogram.record(0.003)
    snapshot = histogram.drain()
    assert snapshot.to_json() == '{"b":{"3":1},"n":1,"m":3.0}'
    assert Snapshot.from_json(snapshot.to_json()) == snapshot


def test_collector_groups_by_name_and_drains() -> None:
    collector = events.Collector()
    for _ in range(1000):
        collector.record("A.x", 0.01, 10, False)
    collector.record("B.y", 0.02, 20, True)
    drained = collector.drain()
    assert set(drained) == {"A.x", "B.y"}
    assert drained["A.x"].duration.count == drained["A.x"].sent.count == 1000
    assert drained["B.y"].background and not drained["A.x"].background
    assert collector.drain() == {}


def test_collector_is_thread_safe() -> None:
    collector = events.Collector()

    def work() -> None:
        for _ in range(2000):
            collector.record("A.x", 0.001, 5, False)

    threads = [threading.Thread(target=work) for _ in range(8)]
    for thread in threads:
        thread.start()
    total = 0
    while any(thread.is_alive() for thread in threads):
        total += sum(stats.sent.count for stats in collector.drain().values())
    total += sum(stats.sent.count for stats in collector.drain().values())
    assert total == 16000


def _write(redis: FakeRedis, at: datetime, instance: str, name: str, *samples) -> None:
    store.write_events(redis, "reflex", at, instance, {name: _stats(*samples)})


def test_store_round_trip_ttl_and_own_key() -> None:
    redis = FakeRedis()
    _write(redis, AT, "aa", "S.e", (0.008, 1000))
    ((key, fields),) = redis.hashes.items()
    assert key == "qualify:runtime-events:reflex:2026122410"
    assert redis.ttls[key] == store.TTL_SECONDS
    ((field, raw),) = fields.items()
    assert field == "07:S.e:aa"
    assert set(json.loads(raw)) == {"d", "s", "bg"}
    reading = store.read_events(redis, "reflex", AT.replace(second=0), AT + timedelta(minutes=1))
    assert reading.events["S.e"] == _stats((0.008, 1000))
    assert reading.damaged == 0
    # The existing report neither sees nor counts them.
    old = store.read_range(redis, "reflex", AT - timedelta(hours=1), AT + timedelta(hours=1))
    assert old.damaged == 0 and not any(n for _, n in old.metrics.values())


def test_range_edges_instances_and_hours_merge() -> None:
    redis = FakeRedis()
    base = datetime(2026, 12, 24, 10, 58, tzinfo=UTC)
    for minute, instance in [(0, "aa"), (1, "aa"), (1, "bb"), (2, "bb"), (3, "bb")]:
        _write(redis, base + timedelta(minutes=minute), instance, "S.e", (0.001, 500))
    reading = store.read_events(
        redis, "reflex", base + timedelta(minutes=1), base + timedelta(minutes=3)
    )
    assert reading.events["S.e"].duration.count == 3


class _RoundCounter(FakeRedis):
    """How many hours were asked for in each round trip."""

    def __init__(self) -> None:
        super().__init__()
        self.rounds: list[int] = []

    def pipeline(self):
        pipe = super().pipeline()
        execute = pipe.execute

        def counted() -> list:
            self.rounds.append(sum(name == "hgetall" for name, _, _ in pipe.commands))
            return execute()

        pipe.execute = counted
        return pipe


def test_a_long_range_is_read_an_hour_at_a_time() -> None:
    redis = _RoundCounter()
    for hours in (0, 1, 30):
        _write(redis, AT + timedelta(hours=hours), "aa", "S.e", (0.008, 1000))
    redis.hashes["qualify:runtime-events:reflex:2026122410"]["07:S.e:zz"] = "not json"
    redis.rounds.clear()
    reading = store.read_events(redis, "reflex", AT - timedelta(hours=2), AT + timedelta(days=2))
    assert redis.rounds and max(redis.rounds) == 1
    assert reading.events["S.e"] == _stats((0.008, 1000), (0.008, 1000), (0.008, 1000))
    assert reading.damaged == 1


@pytest.mark.parametrize(
    ("field", "raw"),
    [
        ("07:S.e:aa", "not json"),
        ("07:S.e:aa", '{"d":{}}'),
        ("07:S.e", "{}"),
        ("99:S.e:aa", _stats((0.001, 1)).to_json()),
    ],
)
def test_a_damaged_field_is_skipped_and_counted(field: str, raw: str) -> None:
    redis = FakeRedis()
    _write(redis, AT, "bb", "T.ok", (0.001, 1))
    redis.hashes["qualify:runtime-events:reflex:2026122410"][field] = raw
    reading = store.read_events(redis, "reflex", AT - timedelta(hours=1), AT + timedelta(hours=1))
    assert reading.damaged == 1
    assert set(reading.events) == {"T.ok"}


def test_the_flusher_writes_events_only_for_reflex(monkeypatch: pytest.MonkeyPatch) -> None:
    redis = FakeRedis()
    monkeypatch.setattr(monitor, "new_client", lambda: redis)
    events.record("S.e", 0.01, 100, False)
    monitor.Flusher("api", {}).flush(AT.timestamp())
    assert redis.hashes == {}
    monitor.Flusher("reflex", {}).flush(AT.timestamp())
    assert list(redis.hashes) == ["qualify:runtime-events:reflex:2026122410"]
    assert events.drain() == {}


def _report(redis: FakeRedis, monkeypatch: pytest.MonkeyPatch, *args: str) -> int:
    monkeypatch.setattr(cli, "new_client", lambda: redis)
    monkeypatch.setattr(cli, "_now", lambda: NOW)
    return cli.main(["--events", *args])


def test_report_table_sorted_and_limited(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    redis = FakeRedis()
    _write(redis, AT, "aa", "Slow.load", (4.0, 2_000))
    _write(redis, AT, "aa", "Heavy.list", (0.008, 3_000_000), (0.008, 3_000_000))
    store.write_events(redis, "reflex", AT, "cc", {"Bg.task": _stats((50.0, 10), background=True)})
    assert _report(redis, monkeypatch) == 0
    text = capsys.readouterr().out
    assert text.index("Bg.task (en segundo plano)") < text.index("Slow.load")
    assert text.index("Slow.load") < text.index("Heavy.list")
    assert "5000 ms" in text and "MB" in text and "KB" in text
    assert "3 eventos, de mayor a menor p95 de duración." in text
    assert "límite superior del tramo" in text and "sin la red" in text
    assert "no el tiempo en cola" in text and "antes de comprimir" in text
    assert text.strip().endswith("Cómo leerlo: docs/despliegue-hetzner.md §7.7.")
    assert _report(redis, monkeypatch, "--sort", "bytes", "--limit", "1", "--json") == 0
    report = json.loads(capsys.readouterr().out)
    assert [row["event"] for row in report["events"]] == ["Heavy.list"]
    row = report["events"][0]
    assert row["count"] == 2 and not row["background"]
    assert 3_000_000 <= row["sent_p95_bytes"] <= 3_300_000
    assert row["duration_p50_ms"] == 10
    assert report["events_total"] == 3


@pytest.mark.parametrize(
    ("names", "args", "heading"),
    [
        (
            3,
            ["--limit", "2"],
            "Los 2 eventos con mayor p95 de duración, de 3. Para ver más: --limit 3.",
        ),
        (
            2,
            ["--limit", "1", "--sort", "bytes"],
            "El evento con mayor p95 de bytes enviados, de 2. Para ver más: --limit 2.",
        ),
        (1, [], "1 evento."),
    ],
)
def test_report_heading_says_whether_it_was_cut(
    names: int,
    args: list[str],
    heading: str,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    redis = FakeRedis()
    for number in range(names):
        _write(redis, AT, "aa", f"S.e{number}", (0.01, 100))
    assert _report(redis, monkeypatch, *args) == 0
    assert heading in capsys.readouterr().out.splitlines()


def test_report_says_when_there_is_no_data(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    assert _report(FakeRedis(), monkeypatch) == 0
    assert capsys.readouterr().out.splitlines()[1:] == [
        "Sin datos de eventos en ese rango. Puede que nadie usara la app, que "
        "QUALIFY_RUNTIME_METRICS esté apagada en reflex o que una actualización de Reflex "
        "impida medir: busca «event metrics» en `dc logs reflex`. Se guardan 14 días."
    ]


_ONLY_EVENTS = "--sort y --limit solo valen con --events. Añade --events o quítalos."
_BAD_LIMIT = "--limit debe ser un número entero, 1 o más."


@pytest.mark.parametrize(
    ("args", "message"),
    [
        (["--events", "--limit", "0"], _BAD_LIMIT),
        (["--events", "--limit", "-2"], _BAD_LIMIT),
        (["--events", "--limit", "diez"], _BAD_LIMIT),
        (["--events", "--sort", "size"], "--sort debe ser duration (duración) o bytes."),
        (
            ["--events", "--service", "api"],
            "Los eventos solo se miden en reflex. Quita --service o usa --service reflex.",
        ),
        (["--sort", "bytes"], _ONLY_EVENTS),
        (["--limit", "3"], _ONLY_EVENTS),
    ],
)
def test_report_refuses_options_that_mean_nothing(
    args: list[str], message: str, capsys: pytest.CaptureFixture[str]
) -> None:
    assert cli.main(args) == 2
    assert capsys.readouterr().err == message + "\n"
