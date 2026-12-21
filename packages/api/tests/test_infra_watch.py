"""m-25377742: the infrastructure watchdog (`support.infra_watch`) — offline, fake probes."""

from __future__ import annotations

import logging
import threading
from collections.abc import Mapping
from typing import Any
from uuid import UUID

import pytest

from qualify_api.planner import worker
from qualify_api.support import infra_watch
from qualify_api.support.infra_watch import REPEAT_SECONDS, InfraWatch

GB = 1024**3
TENANT = UUID("f7000000-0000-4000-8000-000000000001")


class Server:
    """The three things the watchdog probes, and the channel it writes to."""

    def __init__(self) -> None:
        self.now = 0.0
        self.database_up = True
        self.redis_up = True
        self.bgsave = "ok"
        self.free_gb = 20.0
        self.disk_readable = True
        self.accepts = True
        self.messages: list[str] = []

    def ping(self) -> None:
        if not self.database_up:
            raise ConnectionError("postgresql://user:secret@postgres/qualify")

    def persistence(self) -> Mapping[str, Any]:
        if not self.redis_up:
            raise ConnectionError("redis://secret@redis")
        return {"rdb_last_bgsave_status": self.bgsave}

    def disk(self) -> int:
        if not self.disk_readable:
            raise OSError("unreadable")
        return int(self.free_gb * GB)

    def send(self, message: str) -> bool:
        if self.accepts:
            self.messages.append(message)
        return self.accepts

    def watch(self) -> InfraWatch:
        return InfraWatch(
            ping_database=self.ping,
            redis_persistence=self.persistence,
            disk_free_bytes=self.disk,
            send=self.send,
            clock=lambda: self.now,
        )


def _minutes(watch: InfraWatch, server: Server, count: int) -> None:
    for _ in range(count):
        watch.check()
        server.now += 60


def test_a_healthy_server_sends_nothing() -> None:
    server = Server()
    _minutes(server.watch(), server, 10)
    assert server.messages == []


def test_low_disk_alerts_at_once_with_the_free_space() -> None:
    server = Server()
    server.free_gb = 6.4
    server.watch().check()
    (message,) = server.messages
    assert "6.4 GB libres" in message and "deploy puede no caber" in message


def test_critical_disk_sends_one_message_not_also_the_low_one() -> None:
    server = Server()
    server.free_gb = 1.2
    server.watch().check()
    (message,) = server.messages
    assert "casi lleno" in message and "1.2 GB" in message


def test_critical_disk_that_stays_low_then_recovers() -> None:
    server = Server()
    watch = server.watch()
    server.free_gb = 1.0
    watch.check()
    server.free_gb = 5.0
    watch.check()
    server.free_gb = 30.0
    watch.check()
    watch.check()
    assert len(server.messages) == 4
    assert "salió del nivel crítico" in server.messages[1]
    assert "Queda poco espacio" in server.messages[2]
    assert "espacio suficiente" in server.messages[3]


def test_database_down_alerts_even_while_the_redis_probe_also_raises() -> None:
    server = Server()
    server.database_up = server.redis_up = False
    watch = server.watch()
    _minutes(watch, server, 3)
    assert any("Postgres" in m for m in server.messages)
    assert any("Redis no responde" in m for m in server.messages)


def test_one_failure_in_the_window_does_not_alert() -> None:
    server = Server()
    watch = server.watch()
    server.database_up = server.redis_up = False
    watch.check()
    server.database_up = server.redis_up = True
    _minutes(watch, server, 6)
    assert server.messages == []


def test_a_crash_loop_alerts_once_and_recovers_only_after_a_clean_window() -> None:
    server = Server()
    watch = server.watch()
    for up in (False, False, True, False, True, False, True):
        server.database_up = up
        watch.check()
    assert len(server.messages) == 1 and "Postgres" in server.messages[0]
    server.database_up = True
    _minutes(watch, server, 5)
    assert len(server.messages) == 2 and "volvió a responder" in server.messages[1]


def test_redis_that_cannot_save_alerts_and_keeps_the_latch_while_unreachable() -> None:
    server = Server()
    watch = server.watch()
    server.bgsave = "err"
    watch.check()
    server.redis_up = False
    watch.check()
    assert len(server.messages) == 1 and "no puede guardar" in server.messages[0]
    server.redis_up, server.bgsave = True, "ok"
    watch.check()
    assert "volvió a guardar" in server.messages[-1]


def test_no_repeat_before_four_hours_and_one_after() -> None:
    server = Server()
    server.free_gb = 3.0
    watch = server.watch()
    watch.check()
    server.now = REPEAT_SECONDS - 1
    watch.check()
    assert len(server.messages) == 1
    server.now = REPEAT_SECONDS
    watch.check()
    assert len(server.messages) == 2


def test_recovery_is_sent_once() -> None:
    server = Server()
    server.free_gb = 3.0
    watch = server.watch()
    watch.check()
    server.free_gb = 12.0
    _minutes(watch, server, 3)
    assert len(server.messages) == 2 and "12.0 GB" in server.messages[1]


def test_a_failed_send_is_retried_the_next_minute_alert_and_recovery() -> None:
    server = Server()
    server.free_gb = 3.0
    server.accepts = False
    watch = server.watch()
    _minutes(watch, server, 2)
    server.accepts = True
    _minutes(watch, server, 2)
    assert len(server.messages) == 1
    server.free_gb, server.accepts = 20.0, False
    watch.check()
    server.accepts = True
    _minutes(watch, server, 2)
    assert len(server.messages) == 2


def test_a_raising_probe_or_sender_never_stops_the_others(
    caplog: pytest.LogCaptureFixture,
) -> None:
    server = Server()
    server.database_up = server.redis_up = server.disk_readable = False
    watch = server.watch()
    _minutes(watch, server, 3)
    assert len(server.messages) == 2  # database and redis, despite the disk probe

    def explode(message: str) -> bool:
        raise RuntimeError("https://hook.example/secret")

    broken = InfraWatch(
        ping_database=lambda: None,
        redis_persistence=lambda: {"rdb_last_bgsave_status": "err"},
        disk_free_bytes=lambda: GB,
        send=explode,
    )
    with caplog.at_level(logging.WARNING):
        broken.check()
    assert "disk_critical" in caplog.text and "redis_cannot_save" in caplog.text
    assert "secret" not in caplog.text


def test_a_hung_probe_times_out_and_is_not_started_twice() -> None:
    server = Server()
    release = threading.Event()
    calls: list[int] = []

    def hang() -> None:
        calls.append(1)
        release.wait(5)

    watch = InfraWatch(
        ping_database=hang,
        redis_persistence=server.persistence,
        disk_free_bytes=server.disk,
        send=server.send,
        timeout=0.01,
    )
    try:
        for _ in range(3):
            watch.check()
    finally:
        release.set()
    assert len(calls) == 1
    assert len(server.messages) == 1 and "Postgres" in server.messages[0]


def test_without_a_channel_it_warns_once_and_keeps_logging_the_condition(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(infra_watch, "_ping_database", lambda: None)
    monkeypatch.setattr(
        infra_watch, "_redis_persistence", lambda: {"rdb_last_bgsave_status": "err"}
    )
    with caplog.at_level(logging.WARNING):
        watch = infra_watch.production_watch({})
        watch.check()
        watch.check()
    assert caplog.text.count("infra.watch.no_channel") == 1
    assert caplog.text.count("condition=redis_cannot_save") == 2


@pytest.mark.parametrize(("raw", "expected"), [("", 8.0), ("12", 12.0), ("mucho", 8.0)])
def test_disk_threshold_from_the_environment(raw: str, expected: float) -> None:
    assert infra_watch.disk_alert_free_gb({"QUALIFY_DISK_ALERT_FREE_GB": raw}) == expected


def test_the_loop_checks_until_stopped() -> None:
    stop = threading.Event()
    checks: list[int] = []

    class Watch:
        def check(self) -> None:
            checks.append(1)
            if len(checks) == 3:
                stop.set()

    infra_watch.run_watch(Watch(), stop, interval=0)  # type: ignore[arg-type]
    assert len(checks) == 3


# --- the worker wiring ------------------------------------------------------------


@pytest.fixture
def no_loop(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """`worker.main` without its loop, its `.env` or the queue watchdog."""
    from qualify_api.creative.worker import operations

    events: list[str] = []

    async def loop(make_runner: object, **kwargs: object) -> int:
        events.append("loop")
        return 0

    monkeypatch.setattr(worker, "run_worker", loop)
    monkeypatch.setattr(worker, "_load_dotenv", lambda: None)
    monkeypatch.setattr(operations, "watchdog_chore", lambda ids=None: lambda: None)
    monkeypatch.setattr(infra_watch, "start_infra_watch", lambda: events.append("watch"))
    return events


@pytest.mark.parametrize(
    ("argv", "expected"),
    [
        (["--all-tenants"], ["watch", "loop"]),
        (["--all-tenants", "--once"], ["loop"]),
        (["--tenant", str(TENANT)], ["loop"]),
    ],
)
def test_the_worker_starts_it_only_in_the_all_tenants_loop(
    no_loop: list[str], argv: list[str], expected: list[str]
) -> None:
    assert worker.main(argv, chore=lambda: None, recovery=lambda: None) == 0
    assert no_loop == expected


def test_it_starts_before_the_runner_that_may_fail_without_postgres(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    events: list[str] = []

    def unreachable() -> None:
        events.append("runner")
        raise ConnectionError("postgres down")

    async def loop(make_runner: Any, **kwargs: object) -> int:
        make_runner()
        return 0

    from qualify_api.creative.worker import operations

    monkeypatch.setattr(worker, "run_worker", loop)
    monkeypatch.setattr(worker, "_load_dotenv", lambda: None)
    monkeypatch.setattr(operations, "watchdog_chore", lambda ids=None: lambda: None)
    with pytest.raises(ConnectionError):
        worker.main(
            ["--all-tenants"],
            scoped=lambda _ids: None,  # type: ignore[arg-type,return-value]
            production=unreachable,  # type: ignore[arg-type]
            chore=lambda: None,
            infra_watch=lambda: events.append("watch"),
        )
    assert events == ["watch", "runner"]
