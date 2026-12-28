"""m-25384399: what happens when a socket arrives with a token another socket holds.

Reflex's real `EventNamespace.link_token_to_sid` (wrapped) and `LocalTokenManager` run;
only the sockets underneath are fakes. The browser side is `tests/e2e/test_tab_relink_*`.
"""

from __future__ import annotations

import asyncio
import gc
import importlib.util
import logging
import time
from types import SimpleNamespace
from typing import Any

import pytest
from engineio import async_socket, packet
from engineio.async_socket import AsyncSocket
from reflex.app import EventNamespace
from reflex.utils.token_manager import LocalTokenManager, RedisTokenManager
from socketio.exceptions import ConnectionRefusedError as SocketRefused

from . import tab_relink

TOKEN = "tab-token-9f31"


class _Socket:
    """An Engine.IO socket whose client answers pings, or not."""

    def __init__(self, answers: bool) -> None:
        self.answers, self.closed, self.pings = answers, False, 0
        self.queue: asyncio.Queue = asyncio.Queue()
        self.last_ping: float | None = None  # set while the server is owed a pong

    async def receive(self, pkt: object) -> None: ...

    def delivers(self, packet_type: int, after: float = 0.0) -> None:
        """A packet from the client reaches the server `after` seconds from now."""
        _later(after, lambda: self.receive(packet.Packet(packet_type)))

    async def send(self, pkt: object) -> None:
        self.pings += 1
        if self.answers:
            for _ in range(2 if self.last_ping else 1):
                self.delivers(packet.PONG)

    async def close(self, wait: bool, abort: bool) -> None:
        self.closed = True


class _Server:
    """A namespace with its connections: sid -> fake socket."""

    def __init__(self) -> None:
        self.sockets: dict[str, _Socket] = {}
        self.connected: set[str] = set()
        self.new_tokens: dict[str, str] = {}
        manager = SimpleNamespace(
            eio_sid_from_sid=lambda sid, ns: sid if sid in self.connected else None,
            is_connected=lambda sid, ns: sid in self.connected,
        )
        sio = SimpleNamespace(eio=SimpleNamespace(sockets=self.sockets), manager=manager)

        async def emit(event: str, data: str, to: str) -> None:
            self.new_tokens[to] = data

        self.ns: Any = SimpleNamespace(
            namespace="/_event",
            app=SimpleNamespace(sio=sio, _state=None),
            _token_manager=LocalTokenManager(),
            _sessions={},  # no browser session: Reflex then links as it did before 0.12
            emit=emit,
        )

    def arrive(self, sid: str, *, answers: bool = True) -> _Socket:
        self.connected.add(sid)
        self.sockets[sid] = socket = _Socket(answers)
        return socket

    async def link(self, sid: str) -> None:
        await EventNamespace.link_token_to_sid(self.ns, sid, TOKEN, update_state=False)

    async def close_of(self, sid: str) -> None:
        """What Reflex does when a close reaches the server."""
        self.connected.discard(sid)
        await self.ns._token_manager.disconnect_token(TOKEN, sid)

    def holder(self) -> str | None:
        record = self.ns._token_manager.token_to_socket.get(TOKEN)
        return record.sid if record else None

    def token_of(self, sid: str) -> str | None:
        return self.ns._token_manager.sid_to_token.get(sid)


@pytest.fixture(autouse=True)
def _installed_and_fast(monkeypatch: pytest.MonkeyPatch) -> None:
    assert tab_relink.install()
    monkeypatch.setattr(tab_relink, "RELEASE_SECONDS", 0.05)
    monkeypatch.setattr(tab_relink, "PROBE_SECONDS", 0.1)


def _later(seconds: float, coroutine_factory: Any) -> None:
    loop = asyncio.get_running_loop()
    loop.call_later(seconds, lambda: asyncio.ensure_future(coroutine_factory()))


def _outcomes(caplog: pytest.LogCaptureFixture) -> list[str]:
    return [r.getMessage() for r in caplog.records if r.name == tab_relink.logger.name]


@pytest.fixture
def caplog_info(caplog: pytest.LogCaptureFixture) -> pytest.LogCaptureFixture:
    caplog.set_level(logging.INFO, logger=tab_relink.logger.name)
    return caplog


def test_the_patch_is_installed_on_the_pinned_libraries() -> None:
    """Fails on a Reflex / Socket.IO / Engine.IO upgrade that changes what it relies on."""
    assert tab_relink._shape_problem() is None
    assert tab_relink.install() is True  # idempotent: never wrapped twice
    wrapped = EventNamespace.link_token_to_sid.__wrapped__
    assert not getattr(wrapped, tab_relink._INSTALLED_FLAG, False)


def test_the_engine_server_keeps_its_sockets_where_the_probe_looks() -> None:
    import socketio

    server = socketio.AsyncServer(async_mode="asgi")
    assert server.eio.sockets == {}
    assert server.eio.sockets is not None and hasattr(server.manager, "eio_sid_from_sid")


@pytest.mark.parametrize(
    ("owner", "name"),
    [
        (EventNamespace, "link_token_to_sid"),
        (AsyncSocket, "receive"),
        (AsyncSocket, "_websocket_handler"),
        (LocalTokenManager, "disconnect_token"),
        (tab_relink.AsyncServer, "_engineio_server_class"),
    ],
)
def test_changed_internals_leave_reflex_as_it_is(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    owner: type,
    name: str,
) -> None:
    async def renamed(self: object, something_else: object) -> None: ...

    monkeypatch.setattr(EventNamespace, "link_token_to_sid", _original())
    monkeypatch.setattr(owner, name, renamed)
    before = EventNamespace.link_token_to_sid

    assert tab_relink.install() is False
    assert EventNamespace.link_token_to_sid is before
    assert "not installed" in caplog.text


def _original() -> Any:
    return EventNamespace.link_token_to_sid.__wrapped__


def test_a_first_connection_just_links(caplog_info: pytest.LogCaptureFixture) -> None:
    async def go() -> None:
        server = _Server()
        server.arrive("first")
        await server.link("first")
        assert server.holder() == "first" and not server.new_tokens

    asyncio.run(go())
    assert _outcomes(caplog_info) == []


@pytest.mark.parametrize("close_after", [0.02, 0.09])  # while waiting, while probing
def test_a_close_that_arrives_late_keeps_the_token(
    caplog_info: pytest.LogCaptureFixture, close_after: float
) -> None:
    async def go() -> None:
        server = _Server()
        server.arrive("old", answers=False)
        await server.link("old")
        server.arrive("new")
        _later(close_after, lambda: server.close_of("old"))
        await server.link("new")
        assert server.holder() == "new" and server.token_of("new") == TOKEN
        assert not server.new_tokens

    asyncio.run(go())
    assert _outcomes(caplog_info) == ["tab relink: released"]


def test_a_live_duplicate_still_gets_its_own_token(
    caplog_info: pytest.LogCaptureFixture,
) -> None:
    async def go() -> None:
        server = _Server()
        old = server.arrive("old", answers=True)
        await server.link("old")
        server.arrive("new")
        await server.link("new")
        assert server.holder() == "old" and server.token_of("old") == TOKEN
        assert server.token_of("new") == server.new_tokens["new"] != TOKEN
        assert old.pings == 1 and not old.closed and "receive" not in vars(old)

    asyncio.run(go())
    assert _outcomes(caplog_info) == ["tab relink: duplicate"]


def test_a_silent_socket_is_closed_and_the_tab_keeps_its_token(
    caplog_info: pytest.LogCaptureFixture,
) -> None:
    async def go() -> None:
        server = _Server()
        old = server.arrive("old", answers=False)
        await server.link("old")
        server.arrive("new")
        await server.link("new")
        assert old.closed and server.holder() == "new" and not server.new_tokens
        assert server.token_of("old") is None and server.token_of("new") == TOKEN

    asyncio.run(go())
    assert _outcomes(caplog_info) == ["tab relink: dead"]


@pytest.mark.parametrize(("owed_ping", "late_packet"), [(None, packet.MESSAGE), (1.0, packet.PONG)])
def test_what_a_tab_sent_before_leaving_is_not_an_answer(
    caplog_info: pytest.LogCaptureFixture, owed_ping: float | None, late_packet: int
) -> None:
    """An event, or the pong to an earlier ping of the server's, then the goodbye."""

    async def go() -> None:
        server = _Server()
        old = server.arrive("old", answers=False)
        old.last_ping = owed_ping
        await server.link("old")

        async def send(pkt: object) -> None:
            old.delivers(late_packet)
            _later(0.04, lambda: server.close_of("old"))

        old.send = send
        server.arrive("new")
        await server.link("new")
        assert server.holder() == "new" and not server.new_tokens

    asyncio.run(go())
    assert _outcomes(caplog_info) == ["tab relink: released"]


def test_a_live_tab_owed_an_earlier_pong_is_still_a_duplicate() -> None:
    async def go() -> None:
        server = _Server()
        old = server.arrive("old")
        old.last_ping = 1.0
        await server.link("old")
        server.arrive("new")
        await server.link("new")
        assert server.holder() == "old" and not old.closed

    asyncio.run(go())


def test_a_frozen_process_does_not_take_a_live_tab_for_dead() -> None:
    """The whole process stops longer than the probe lasts; the pong is read after."""

    async def go() -> None:
        server = _Server()
        old = server.arrive("old", answers=False)
        await server.link("old")

        async def send(pkt: object) -> None:
            _later(0.01, lambda: _freeze(0.3))
            old.delivers(packet.PONG, after=0.33)

        async def _freeze(seconds: float) -> None:
            time.sleep(seconds)

        old.send = send
        server.arrive("new")
        await server.link("new")
        assert server.holder() == "old" and not old.closed

    asyncio.run(go())


@pytest.mark.parametrize("copies", [2, 20])
def test_only_so_many_wait_their_turn(monkeypatch: pytest.MonkeyPatch, copies: int) -> None:
    probed: list[str] = []
    release_dead_link = tab_relink.release_dead_link

    async def probe(ns: Any, token: str, sid: str) -> str:
        probed.append(sid)
        return await release_dead_link(ns, token, sid)

    monkeypatch.setattr(tab_relink, "release_dead_link", probe)

    async def go() -> None:
        server = _Server()
        server.arrive("old")
        await server.link("old")
        probed.clear()
        sids = [f"copy-{n}" for n in range(copies)]
        for sid in sids:
            server.arrive(sid)
        await asyncio.gather(*(server.link(sid) for sid in sids))
        assert server.holder() == "old" and server.token_of("old") == TOKEN
        assert len({server.token_of(sid) for sid in sids} - {TOKEN, None}) == copies

    asyncio.run(go())
    assert len(probed) == min(copies, tab_relink.MAX_IN_LINE)
    assert TOKEN not in tab_relink._in_line


def test_a_free_token_is_never_handed_past_the_line(monkeypatch: pytest.MonkeyPatch) -> None:
    """With the line full and the token momentarily free, a newcomer waits like the rest."""
    monkeypatch.setattr(tab_relink, "MAX_IN_LINE", 0)

    async def go() -> None:
        server = _Server()
        server.arrive("first")
        await server.link("first")
        assert server.holder() == "first"

    asyncio.run(go())
    assert TOKEN not in tab_relink._in_line


def test_a_silent_socket_has_its_writer_stopped() -> None:
    async def go() -> None:
        server = _Server()
        old = server.arrive("old", answers=False)
        await server.link("old")
        server.arrive("new")
        await server.link("new")
        assert old.queue.get_nowait() is None

    asyncio.run(go())


def test_a_renamed_import_leaves_reflex_as_it_is(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.delattr(async_socket, "AsyncSocket")
    spec = importlib.util.spec_from_file_location("Qualify._relink_copy", tab_relink.__file__)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)  # must not raise: the app imports it at start-up

    assert module.install() is False
    assert "not installed" in caplog.text


def test_a_link_whose_socket_is_gone_is_dead() -> None:
    async def go() -> None:
        server = _Server()
        server.arrive("old")
        await server.link("old")
        server.connected.discard("old")
        del server.sockets["old"]
        server.arrive("new")
        await server.link("new")
        assert server.holder() == "new" and not server.new_tokens

    asyncio.run(go())


def test_a_cleanup_already_scheduled_for_the_old_socket_cannot_drop_the_new_link() -> None:
    """Reflex's `disconnect_token` drops the token whoever holds it."""

    async def go() -> None:
        server = _Server()
        old = server.arrive("old", answers=False)
        await server.link("old")

        async def close(wait: bool, abort: bool) -> None:
            old.closed = True
            asyncio.ensure_future(server.ns._token_manager.disconnect_token(TOKEN, "old"))

        old.close = close
        server.arrive("new")
        await server.link("new")
        await asyncio.sleep(0.02)
        assert server.holder() == "new"

    asyncio.run(go())


def test_a_new_connection_that_dies_while_waiting_is_not_linked() -> None:
    async def go() -> None:
        server = _Server()
        server.arrive("old", answers=False)
        await server.link("old")
        server.arrive("gone")

        async def leave() -> None:
            server.connected.discard("gone")

        _later(0.02, leave)
        with pytest.raises(SocketRefused):
            await server.link("gone")
        assert server.holder() is None and server.token_of("gone") is None
        server.arrive("next")
        await server.link("next")
        assert server.holder() == "next" and not server.new_tokens

    asyncio.run(go())


@pytest.mark.parametrize("original_answers", [False, True])
def test_three_connections_at_once_never_share_the_token(original_answers: bool) -> None:
    async def go() -> None:
        server = _Server()
        server.arrive("old", answers=original_answers)
        await server.link("old")
        for sid in ("a", "b", "c"):
            server.arrive(sid)
        await asyncio.gather(*(server.link(sid) for sid in ("a", "b", "c")))
        tokens = dict(server.ns._token_manager.sid_to_token)
        assert [sid for sid, token in tokens.items() if token == TOKEN] == [
            "old" if original_answers else "a"
        ]
        assert len(set(tokens.values())) == len(tokens)

    asyncio.run(go())


def test_the_locks_are_not_kept(monkeypatch: pytest.MonkeyPatch) -> None:
    async def go() -> None:
        server = _Server()
        server.arrive("first")
        await server.link("first")

    asyncio.run(go())
    gc.collect()
    assert TOKEN not in tab_relink._locks


@pytest.mark.parametrize("breaks", ["send", "lookup", "no_socket"])
def test_an_error_inside_falls_back_to_reflex(
    caplog_info: pytest.LogCaptureFixture, breaks: str
) -> None:
    """Reflex's own answer to a taken token: a new one. The connection goes through."""

    async def go() -> None:
        server = _Server()
        old = server.arrive("old", answers=False)
        await server.link("old")

        async def broken_send(pkt: object) -> None:
            raise RuntimeError(f"boom {TOKEN}")

        def broken_lookup(sid: str, ns: str) -> str:
            raise KeyError(TOKEN)

        if breaks == "send":
            old.send = broken_send
        elif breaks == "lookup":
            server.ns.app.sio.manager.eio_sid_from_sid = broken_lookup
        else:  # connected, yet no socket where one is expected: not «dead»
            del server.sockets["old"]
        server.arrive("new")
        await server.link("new")
        assert server.holder() == "old" and server.token_of("new") != TOKEN
        assert "receive" not in vars(old)

    asyncio.run(go())
    assert TOKEN not in caplog_info.text
    assert "tab relink: failed" in caplog_info.text


def test_a_failing_liveness_check_does_not_refuse_the_connection() -> None:
    async def go() -> None:
        server = _Server()
        server.arrive("first")

        def broken(sid: str, ns: str) -> bool:
            raise RuntimeError("boom")

        server.ns.app.sio.manager.is_connected = broken
        await server.link("first")
        assert server.holder() == "first"

    asyncio.run(go())


def test_no_log_line_carries_the_token(caplog_info: pytest.LogCaptureFixture) -> None:
    async def go() -> None:
        server = _Server()
        server.arrive("old", answers=False)
        await server.link("old")
        server.arrive("new")
        await server.link("new")
        server.arrive("twin")
        await server.link("twin")

    asyncio.run(go())
    assert _outcomes(caplog_info) == ["tab relink: dead", "tab relink: duplicate"]
    assert TOKEN not in caplog_info.text


def test_it_steps_aside_with_redis(monkeypatch: pytest.MonkeyPatch) -> None:
    called: list[str] = []

    async def probe(*args: object) -> str:
        called.append("probe")
        return "free"

    monkeypatch.setattr(tab_relink, "release_dead_link", probe)

    class _Redis(RedisTokenManager):
        def __init__(self) -> None:
            LocalTokenManager.__init__(self)

        async def link_token_to_sid(self, token: str, sid: str) -> str | None:
            called.append("reflex")
            return None

    async def go() -> None:
        server = _Server()
        server.ns._token_manager = _Redis()
        await server.link("first")

    asyncio.run(go())
    assert called == ["reflex"]
