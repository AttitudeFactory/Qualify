"""m-25398459: time and bytes per Reflex event, through the real path.

A real `rx.App` (so the real Socket.IO server and its `json=`), the real event processor and
the real Socket.IO encoding; only the Engine.IO send is replaced, to keep what went out.
"""

from __future__ import annotations

import asyncio
import contextlib
import inspect
import os
import subprocess
import sys
import textwrap
from typing import Any

import pytest
import reflex as rx
import reflex.app as reflex_app
from qualify_api.runtime_metrics import events, monitor
from reflex.istate.manager.memory import StateManagerMemory
from reflex_base.event import Event
from reflex_base.event.processor.base_state_processor import BaseStateEventProcessor
from reflex_base.registry import RegistrationContext
from reflex_base.utils.format import format_event_handler

from . import event_metrics

SWITCH = "QUALIFY_RUNTIME_METRICS"
SECRET = "sk-secret-9f31-ana@example.com"


class MeteredState(rx.State):
    text: str = ""
    other: str = ""

    @rx.event
    def send_ascii(self, size: int) -> None:
        self.text = "a" * size

    @rx.event
    def send_accents(self, size: int) -> None:
        self.text = "ñ" * size

    @rx.event
    def keep_secret(self, value: str) -> None:
        self.text = value

    @rx.event
    def fail(self, value: str) -> None:
        raise KeyError(value)

    @rx.event
    async def hang(self) -> None:
        await asyncio.sleep(30)

    @rx.event
    def parent(self):
        self.text = "p" * 10_000
        return MeteredState.child

    @rx.event
    def answer(self) -> dict[str, int]:
        return {"total": 3}

    @rx.event
    def child(self) -> None:
        self.other = "c" * 70_000

    @rx.event(background=True)
    async def in_background(self, size: int) -> None:
        async with self:
            self.text = "b" * size
        await asyncio.sleep(0.05)
        async with self:
            self.other = "d" * size


@pytest.fixture(autouse=True)
def _restored_reflex(monkeypatch: pytest.MonkeyPatch) -> None:
    """Whatever a test installs is undone after it."""
    monkeypatch.setattr(
        BaseStateEventProcessor, "_execute_event", BaseStateEventProcessor._execute_event
    )
    monkeypatch.setattr(reflex_app, "_sio_dumps", reflex_app._sio_dumps)
    monkeypatch.setenv(SWITCH, "1")
    events.drain()
    # One App per registration context; the fork keeps the registered states.
    context = RegistrationContext.set(RegistrationContext.get().fork())
    yield
    RegistrationContext.reset(context)
    events.drain()


class _Running:
    """A real app with one linked tab; `sent` holds the size of what reached each socket."""

    def __init__(self) -> None:
        assert event_metrics.install()
        self.app = rx.App()
        self.app._state_manager = StateManagerMemory()
        self.sent: dict[str, int] = {}
        self.errors: list[Exception] = []
        self.app.backend_exception_handler = lambda error: self.errors.append(error)

        async def keep(eio_sid: str, packet: Any) -> None:
            data = packet.data
            size = len(data.encode() if isinstance(data, str) else data)
            self.sent[eio_sid] = self.sent.get(eio_sid, 0) + size

        self.app.sio._send_eio_packet = keep

    async def tab(self, token: str) -> None:
        namespace = self.app.event_namespace
        sid = await self.app.sio.manager.connect(f"eio-{token}", namespace.namespace)
        await namespace._token_manager.link_token_to_sid(token, sid)

    async def run(self, token: str, handler: str, **payload: Any):
        name = format_event_handler(MeteredState.event_handlers[handler])
        assert name in RegistrationContext.get().event_handlers
        return await self.app.event_processor.enqueue(token, Event(name=name, payload=payload))


def _with_app(body) -> Any:
    async def main() -> Any:
        running = _Running()
        setup = running.app._setup_event_processor
        if inspect.isasyncgenfunction(setup):
            setup = contextlib.asynccontextmanager(setup)
        async with setup():
            await running.tab("tab-1")
            # The first event of a tab also sends the whole state (hydrate): not measured.
            await (await running.run("tab-1", "send_ascii", size=1)).wait_all()
            events.drain()
            running.sent.clear()
            return await body(running)

    return asyncio.run(main())


@pytest.mark.parametrize(
    ("handler", "size", "text_bytes"),
    [("send_ascii", 200_000, 200_000), ("send_accents", 100_000, 200_000)],
)
def test_bytes_of_a_known_text_within_ten_percent(handler: str, size: int, text_bytes: int) -> None:
    async def body(running: _Running):
        await (await running.run("tab-1", handler, size=size)).wait_all()
        return events.drain(), sum(running.sent.values())

    drained, wire = _with_app(body)
    stats = drained[f"MeteredState.{handler}"]
    assert stats.sent.count == 1 and not stats.background
    assert abs(stats.sent.max_ms - text_bytes) <= text_bytes * 0.1
    assert abs(stats.sent.percentile(50) - text_bytes) <= text_bytes * 0.1
    assert abs(stats.sent.max_ms - wire) <= 20  # only the Socket.IO prefix is left out


def test_what_a_handler_returns_still_reaches_the_event() -> None:
    async def body(running: _Running):
        return await (await running.run("tab-1", "answer"))

    assert _with_app(body) == {"total": 3}


def test_chained_events_are_measured_apart() -> None:
    async def body(running: _Running):
        await (await running.run("tab-1", "parent")).wait_all()
        return events.drain()

    drained = _with_app(body)
    assert 10_000 <= drained["MeteredState.parent"].sent.max_ms < 11_000
    assert 70_000 <= drained["MeteredState.child"].sent.max_ms < 71_000


def test_a_background_handler_counts_what_each_block_sends() -> None:
    async def body(running: _Running):
        await (await running.run("tab-1", "in_background", size=50_000)).wait_all()
        return events.drain()

    stats = _with_app(body)["MeteredState.in_background"]
    assert stats.background
    assert 100_000 <= stats.sent.max_ms < 102_000
    assert stats.duration.max_ms >= 50


def test_two_events_at_once_keep_their_own_bytes() -> None:
    async def body(running: _Running):
        await running.tab("tab-2")
        await (await running.run("tab-2", "send_ascii", size=1)).wait_all()
        events.drain()
        first = await running.run("tab-1", "in_background", size=30_000)
        second = await running.run("tab-2", "send_accents", size=5_000)
        await asyncio.gather(first.wait_all(), second.wait_all())
        return events.drain()

    drained = _with_app(body)
    assert 60_000 <= drained["MeteredState.in_background"].sent.max_ms < 62_000
    assert 10_000 <= drained["MeteredState.send_accents"].sent.max_ms < 11_000


def test_a_failed_and_a_cancelled_event_are_recorded_and_untouched(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    left_over: list[object] = []

    async def body(running: _Running):
        measured = BaseStateEventProcessor._execute_event

        async def around(self: Any, **kwargs: Any) -> None:
            try:
                await measured(self, **kwargs)
            finally:  # the event's own task and context
                left_over.append(event_metrics._current.get())

        monkeypatch.setattr(BaseStateEventProcessor, "_execute_event", around)
        failed = await running.run("tab-1", "fail", value="boom")
        with pytest.raises(KeyError, match="boom"):
            await failed
        hung = await running.run("tab-1", "hang")
        await asyncio.sleep(0.05)
        hung.cancel()
        await asyncio.sleep(0.05)
        assert hung.cancelled()
        return events.drain(), running.errors

    drained, errors = _with_app(body)
    assert drained["MeteredState.fail"].duration.count == 1
    assert drained["MeteredState.hang"].duration.max_ms >= 40
    assert [type(error) for error in errors] == [KeyError]
    assert left_over == [None, None]


def test_only_names_are_stored_never_values(monkeypatch: pytest.MonkeyPatch) -> None:
    stored: dict[str, dict[str, str]] = {}

    class Pipe:
        def hset(self, key: str, mapping: dict[str, str]) -> None:
            stored.setdefault(key, {}).update(mapping)

        def expire(self, *args: object) -> None: ...

        def execute(self) -> None: ...

    class Redis:
        def pipeline(self) -> Pipe:
            return Pipe()

    monkeypatch.setattr(monitor, "new_client", Redis)

    async def body(running: _Running):
        await (await running.run("tab-1", "keep_secret", value=SECRET)).wait_all()
        with pytest.raises(KeyError):
            await (await running.run("tab-1", "fail", value=SECRET))
        monitor.Flusher("reflex", {}).flush(0.0)

    _with_app(body)
    everything = repr(stored)
    assert "MeteredState.keep_secret" in everything
    assert SECRET not in everything and "tab-1" not in everything


def test_a_failure_of_ours_never_breaks_an_event(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def broken(*args: object) -> None:
        raise RuntimeError("collector")

    monkeypatch.setattr(event_metrics, "_warned", False)

    async def body(running: _Running):
        monkeypatch.setattr(events, "record", broken)
        for _ in range(2):
            await (await running.run("tab-1", "child")).wait_all()
            await (await running.run("tab-1", "send_ascii", size=3)).wait_all()
        return running.errors, sum(running.sent.values())

    errors, wire = _with_app(body)
    assert errors == [] and wire > 70_000
    assert caplog.text.count("event metrics: failed") == 1


def test_switch_off_touches_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(SWITCH)
    execute, dumps = BaseStateEventProcessor._execute_event, reflex_app._sio_dumps
    assert event_metrics.install() is False
    assert BaseStateEventProcessor._execute_event is execute
    assert reflex_app._sio_dumps is dumps


def test_the_patch_fits_the_pinned_reflex() -> None:
    """Fails on a Reflex upgrade that changes what it relies on."""
    assert event_metrics._shape_problem() is None
    assert event_metrics.install() is True
    wrapped = BaseStateEventProcessor._execute_event, reflex_app._sio_dumps
    assert event_metrics.install() is True  # never wrapped twice
    assert (BaseStateEventProcessor._execute_event, reflex_app._sio_dumps) == wrapped


@pytest.mark.parametrize(
    ("owner", "name"),
    [
        (BaseStateEventProcessor, "_execute_event"),
        (BaseStateEventProcessor, "_process_event_queue_entry"),
        (BaseStateEventProcessor, "_execute_reporting_result"),
        (reflex_app, "_sio_dumps"),
        (reflex_app.App, "_setup_state"),
        (reflex_app.App, "_setup_event_processor"),
    ],
)
def test_changed_internals_leave_reflex_as_it_is(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, owner: Any, name: str
) -> None:
    def changed(*args: object) -> None: ...

    monkeypatch.setattr(owner, name, changed)
    execute, dumps = BaseStateEventProcessor._execute_event, reflex_app._sio_dumps
    assert event_metrics.install() is False
    assert BaseStateEventProcessor._execute_event is execute
    assert reflex_app._sio_dumps is dumps
    assert "event metrics: not installed" in caplog.text


@pytest.mark.parametrize(
    ("owner", "name"),
    [(reflex_app, "_sio_dumps"), (BaseStateEventProcessor, "_execute_event")],
)
def test_a_removed_internal_does_not_stop_the_app(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, owner: Any, name: str
) -> None:
    monkeypatch.delattr(owner, name)
    assert event_metrics.install() is False
    assert "event metrics: not installed" in caplog.text


@pytest.mark.parametrize("switch", ["1", "0"])
def test_the_app_installs_it_before_the_socket_server_is_built(switch: str) -> None:
    """`rx.App()` keeps the function it finds: installed later, no byte would be counted.
    The app's state names must also be unique: they are what an event is stored as."""
    script = """
        import collections, sys
        import Qualify.Qualify as app_module
        import reflex.app
        from reflex_base.registry import RegistrationContext

        dumps = app_module.app.sio.packet_class.json.dumps
        dumps = getattr(dumps, "__func__", dumps)
        assert dumps is reflex.app._sio_dumps
        print(hasattr(dumps, "__wrapped__"))
        states = {r.states[0] for r in RegistrationContext.get().event_handlers.values()}
        names = collections.Counter(state.__name__ for state in states)
        assert not [name for name, times in names.items() if times > 1]
    """
    done = subprocess.run(
        [sys.executable, "-c", textwrap.dedent(script)],
        capture_output=True,
        text=True,
        env={**os.environ, "PYTHONPATH": os.pathsep.join(p for p in sys.path if p), SWITCH: switch},
        timeout=120,
        check=False,
    )
    assert done.returncode == 0, done.stderr[-2000:]
    assert done.stdout.strip().splitlines()[-1] == str(switch == "1")
