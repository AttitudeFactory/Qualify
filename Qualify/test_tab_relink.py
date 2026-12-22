"""SPIKE m-25384399: what `release_dead_link` decides, without a browser."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest
from reflex.utils.token_manager import LocalTokenManager

from Qualify import tab_relink


class _Socket:
    def __init__(self, answers: bool) -> None:
        self.answers, self.closed = answers, False
        self.queue: asyncio.Queue = asyncio.Queue()

    async def receive(self, pkt: object) -> None: ...

    async def send(self, pkt: object) -> None:
        if self.answers:
            asyncio.get_running_loop().call_soon(
                lambda: asyncio.ensure_future(self.receive("pong"))
            )

    async def close(self, wait: bool, abort: bool) -> None:
        self.closed = True


def _namespace(socket: _Socket | None) -> SimpleNamespace:
    eio = SimpleNamespace(sockets={"eio-old": socket} if socket else {})
    manager = SimpleNamespace(eio_sid_from_sid=lambda sid, ns: f"eio-{sid}")
    return SimpleNamespace(
        namespace="/_event",
        app=SimpleNamespace(sio=SimpleNamespace(eio=eio, manager=manager)),
        _token_manager=LocalTokenManager(),
    )


@pytest.fixture(autouse=True)
def _fast(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(tab_relink, "RELEASE_SECONDS", 0.05)
    monkeypatch.setattr(tab_relink, "PROBE_SECONDS", 0.1)


def _run(socket: _Socket | None, *, closes: bool = False) -> tuple[str, str | None]:
    async def go() -> tuple[str, str | None]:
        ns = _namespace(socket)
        await ns._token_manager.link_token_to_sid("tab", "old")
        if closes:
            asyncio.get_running_loop().call_later(
                0.02,
                lambda: asyncio.ensure_future(ns._token_manager.disconnect_token("tab", "old")),
            )
        outcome = await tab_relink.release_dead_link(ns, "tab", "new")
        return outcome, await ns._token_manager.link_token_to_sid("tab", "new")

    return asyncio.run(go())


def test_a_close_that_arrives_late_keeps_the_token() -> None:
    assert _run(_Socket(answers=True), closes=True) == ("released", None)


def test_a_live_duplicate_still_gets_its_own_token() -> None:
    socket = _Socket(answers=True)
    outcome, new_token = _run(socket)
    assert outcome == "duplicate" and new_token not in (None, "tab")
    assert not socket.closed and "receive" not in vars(socket)


def test_a_silent_socket_is_closed_and_the_tab_keeps_its_token() -> None:
    socket = _Socket(answers=False)
    assert _run(socket) == ("dead", None)
    assert socket.closed


def test_a_link_without_a_socket_is_dead() -> None:
    assert _run(None) == ("dead", None)
