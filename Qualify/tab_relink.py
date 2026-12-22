"""SPIKE m-25384399: a tab that comes back is the same tab, not a duplicate.

Reflex hands a NEW, empty state (= signed out) to any socket whose token is still linked
to another socket. That is right for a duplicated tab and wrong for the same tab whose old
socket has not finished dying: «Atrás» or a reload while loading, or a phone that changed
network (the server only notices after up to 145 s).

Before Reflex decides, the old socket gets a chance to prove it is dead:
1. `RELEASE_SECONDS` for its close to arrive (the «Atrás» race: normally < 1 ms);
2. then an Engine.IO ping, which every live client library answers by itself. An answer
   within `PROBE_SECONDS` = a real second tab: Reflex goes on exactly as today. Silence =
   dead: it is unlinked and closed, and the tab keeps its own state.

Nothing here reads or writes state: whatever the token's state says (signed out, expired)
is what the tab gets. Only for the one-process local token manager, as in production.
"""

from __future__ import annotations

import asyncio
import functools
import logging
from typing import Any
from weakref import WeakValueDictionary

from engineio import packet as eio_packet
from reflex.app import EventNamespace
from reflex.utils.token_manager import LocalTokenManager
from socketio.exceptions import ConnectionRefusedError as SocketRefused

logger = logging.getLogger(__name__)

RELEASE_SECONDS = 1.0
PROBE_SECONDS = 3.0
_POLL_SECONDS = 0.02
_FLAG = "_qualify_relink"
_locks: WeakValueDictionary[str, asyncio.Lock] = WeakValueDictionary()


def _linked_sid(ns: EventNamespace, token: str) -> str | None:
    record = ns._token_manager.token_to_socket.get(token)
    return record.sid if record is not None else None


async def _until_released(ns: EventNamespace, token: str, old: str, seconds: float, answered: Any):
    """True once `old` no longer holds the token; False on an answer or when time is up."""
    loop = asyncio.get_running_loop()
    end = loop.time() + seconds
    while _linked_sid(ns, token) == old:
        if (answered is not None and answered.is_set()) or loop.time() >= end:
            return False
        await asyncio.sleep(_POLL_SECONDS)
    return True


def _engine_socket(ns: EventNamespace, sid: str) -> Any | None:
    sio = ns.app.sio
    eio_sid = sio.manager.eio_sid_from_sid(sid, ns.namespace)
    return sio.eio.sockets.get(eio_sid) if eio_sid else None


async def release_dead_link(ns: EventNamespace, token: str, sid: str) -> str:
    """Free `token` if the socket holding it is dead. Returns what happened, for the log."""
    old = _linked_sid(ns, token)
    if old is None or old == sid:
        return "free"
    if await _until_released(ns, token, old, RELEASE_SECONDS, None):
        return "released"
    socket = _engine_socket(ns, old)
    if socket is not None and not socket.closed:
        answered = asyncio.Event()
        receive = socket.receive

        async def _receive(pkt: Any) -> Any:
            answered.set()  # any packet from the old client proves it is alive
            return await receive(pkt)

        socket.receive = _receive
        try:
            await socket.send(eio_packet.Packet(eio_packet.PING))
            if await _until_released(ns, token, old, PROBE_SECONDS, answered):
                return "released"
        finally:
            del socket.receive
        if answered.is_set():
            return "duplicate"
    # Unlink first: `on_disconnect` of the old socket then finds nothing to clean up, so
    # it cannot drop the link the new socket is about to make.
    await ns._token_manager.disconnect_token(token, old)
    if socket is not None and not socket.closed:
        await socket.close(wait=False, abort=False)
        await socket.queue.put(None)  # lets the writer close the websocket itself
    return "dead"


def install() -> bool:
    original = EventNamespace.link_token_to_sid
    if getattr(original, _FLAG, False):
        return True

    @functools.wraps(original)
    async def link_token_to_sid(self: EventNamespace, sid: str, token: str, **kwargs: Any):
        if type(self._token_manager) is LocalTokenManager:
            lock = _locks.setdefault(token, asyncio.Lock())
            async with lock:
                outcome = await release_dead_link(self, token, sid)
                if outcome != "free":
                    logger.info("tab relink: %s", outcome)
                if not self.app.sio.manager.is_connected(sid, self.namespace):
                    # left while waiting: linking a dead socket would block the next one
                    raise SocketRefused("tab left")
                return await original(self, sid, token, **kwargs)
        return await original(self, sid, token, **kwargs)

    setattr(link_token_to_sid, _FLAG, True)
    EventNamespace.link_token_to_sid = link_token_to_sid  # type: ignore[method-assign]
    return True
