"""A tab that comes back is the same tab, not a duplicate (m-25384399).

Reflex gives a NEW, empty state (= signed out) to any socket whose token is still linked
to another socket. That is right for a duplicated tab and wrong for the same tab whose old
socket has not finished dying: «Atrás» or a reload while loading, or a phone that changed
network (the server can take up to 145 s to notice).

So before Reflex decides, the old socket gets a chance to prove it is dead:

1. `RELEASE_SECONDS` for its close to arrive (the «Atrás» race);
2. then an Engine.IO ping, which every live client answers by itself. Its pong within
   `PROBE_SECONDS` (nothing else it sent counts) is a real second tab and Reflex goes on
   as it always did. Silence means dead: the socket is unlinked and closed, and the tab
   keeps its own state.

A lock per token makes connections of one token take turns, so two of them are never
linked to it at once. At most `MAX_IN_LINE` wait their turn; while the token is taken, any
further one gets Reflex's own answer. Nothing here reads or writes state: whatever the
token's state says (signed out, expired, nothing) is what the tab gets. Only for the local
token manager, as in production; with Redis it steps aside.

It relies on private parts of Reflex, python-socketio and python-engineio: `install()`
refuses (and warns) when they do not have the expected shape, `test_tab_relink.py` fails
on such an upgrade, and any error in here falls back to Reflex's own behaviour. Only the
outcome is logged, never the token.
"""

from __future__ import annotations

import asyncio
import dataclasses
import functools
import inspect
import logging
from types import SimpleNamespace
from typing import Any
from weakref import WeakValueDictionary

# The libraries' internals: a renamed one must not stop the app from starting, so a failed
# import is kept for `install()` to report and Reflex works as it always did.
try:
    from engineio import packet as eio_packet
    from engineio.async_socket import AsyncSocket
    from reflex.app import EventNamespace
    from reflex.utils.token_manager import LocalTokenManager, SocketRecord
    from socketio import AsyncManager, AsyncServer
    from socketio.exceptions import ConnectionRefusedError as SocketRefused
except ImportError as exc:
    _import_problem: str | None = f"import ({exc.name})"
else:
    _import_problem = None

logger = logging.getLogger(__name__)

RELEASE_SECONDS = 1.0
PROBE_SECONDS = 3.0
_POLL_SECONDS = 0.02
MAX_IN_LINE = 5
_INSTALLED_FLAG = "_qualify_tab_relink"
#: Weak values: a token's lock lives only while some connection holds or awaits it.
_locks: WeakValueDictionary[str, asyncio.Lock] = WeakValueDictionary()
#: How many connections of a token hold or await its lock; no entry when none does.
_in_line: dict[str, int] = {}


def _linked_sid(ns: EventNamespace, token: str) -> str | None:
    record = ns._token_manager.token_to_socket.get(token)
    return record.sid if record is not None else None


async def _until_released(
    ns: EventNamespace, token: str, old: str, seconds: float, answered: asyncio.Event
) -> bool:
    """True once `old` no longer holds the token; False on an answer or when time is up.

    Time is counted in polls actually run, not on the clock: after the process was frozen
    (swapping, a suspended machine) what the client sent is still waiting to be read."""
    for _ in range(max(1, round(seconds / _POLL_SECONDS))):
        if _linked_sid(ns, token) != old or answered.is_set():
            break
        await asyncio.sleep(_POLL_SECONDS)
    return _linked_sid(ns, token) != old


def _engine_socket(ns: EventNamespace, sid: str) -> Any | None:
    """The Engine.IO socket under `sid`, or None when that connection is gone. Raises when
    Socket.IO calls it connected and there is no socket to ask: that is not «dead», it is
    a layout this module does not know."""
    sio = ns.app.sio
    eio_sid = sio.manager.eio_sid_from_sid(sid, ns.namespace)
    socket = sio.eio.sockets.get(eio_sid) if eio_sid else None
    if socket is None and sio.manager.is_connected(sid, ns.namespace):
        raise LookupError("connected client without an Engine.IO socket")
    return socket


async def release_dead_link(ns: EventNamespace, token: str, sid: str) -> str:
    """Free `token` if the socket holding it is dead. Returns what happened."""
    old = _linked_sid(ns, token)
    if old is None or old == sid:
        return "free"
    answered = asyncio.Event()
    if await _until_released(ns, token, old, RELEASE_SECONDS, answered):
        return "released"
    socket = _engine_socket(ns, old)
    if socket is not None and not socket.closed:
        receive = socket.receive
        # Pongs come back in order and carry nothing: one the server is still owed for
        # its own ping may have left before the client did, so ours is the one after it.
        pongs_due = 2 if socket.last_ping else 1

        async def _receive(pkt: Any) -> Any:
            nonlocal pongs_due
            if pkt.packet_type == eio_packet.PONG:
                pongs_due -= 1
                if not pongs_due:
                    answered.set()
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
    # Unlink first: the old socket's `on_disconnect` then finds nothing to clean up, so it
    # cannot drop the link the new socket is about to make.
    await ns._token_manager.disconnect_token(token, old)
    if socket is not None and not socket.closed:
        await socket.close(wait=False, abort=False)
        await socket.queue.put(None)  # lets the writer close the websocket itself
    # A cleanup task Reflex had already scheduled for the old socket drops the token
    # whoever holds it: let it run before the new socket is linked.
    await asyncio.sleep(0)
    return "dead"


def _has_left(ns: EventNamespace, sid: str) -> bool:
    try:
        return not ns.app.sio.manager.is_connected(sid, ns.namespace)
    except Exception as exc:
        logger.warning("tab relink: failed (%s)", type(exc).__name__)
        return False


def _parameters(function: Any) -> list[str]:
    return list(inspect.signature(function).parameters)


def _shape_problem() -> str | None:
    """What this module relies on and the installed libraries no longer have, or None."""
    if _import_problem:
        return _import_problem
    try:
        socket = AsyncSocket(SimpleNamespace(create_queue=asyncio.Queue), "shape")
        checks = {
            "EventNamespace.link_token_to_sid": _parameters(EventNamespace.link_token_to_sid)
            == ["self", "sid", "token", "update_state"],
            "LocalTokenManager.disconnect_token": _parameters(LocalTokenManager.disconnect_token)
            == ["self", "token", "sid"],
            "LocalTokenManager.token_to_socket": isinstance(
                LocalTokenManager().token_to_socket, dict
            ),
            "SocketRecord.sid": "sid" in {f.name for f in dataclasses.fields(SocketRecord)},
            "AsyncManager.eio_sid_from_sid": _parameters(AsyncManager.eio_sid_from_sid)
            == ["self", "sid", "namespace"],
            "AsyncManager.is_connected": _parameters(AsyncManager.is_connected)
            == ["self", "sid", "namespace"],
            "AsyncSocket.closed": socket.closed is False,
            "AsyncSocket.queue": isinstance(socket.queue, asyncio.Queue),
            "AsyncSocket.last_ping": hasattr(socket, "last_ping"),
            "engineio.packet": {"PING", "PONG", "Packet"} <= set(dir(eio_packet)),
            "AsyncServer.eio.sockets": isinstance(AsyncServer(async_mode="asgi").eio.sockets, dict),
            "AsyncSocket.send": _parameters(AsyncSocket.send) == ["self", "pkt"],
            "AsyncSocket.close": {"wait", "abort"} <= set(_parameters(AsyncSocket.close)),
            # the probe listens by replacing `receive` on the instance
            "AsyncSocket.receive": _parameters(AsyncSocket.receive) == ["self", "pkt"]
            and "self.receive(" in inspect.getsource(AsyncSocket._websocket_handler),
        }
    except Exception as exc:
        return type(exc).__name__
    return ", ".join(name for name, ok in checks.items() if not ok) or None


def install() -> bool:
    """Wrap `EventNamespace.link_token_to_sid`. Idempotent; False (and a warning) when the
    libraries do not have the shape this relies on, and the app then works without it."""
    installed = not _import_problem and getattr(
        getattr(EventNamespace, "link_token_to_sid", None), _INSTALLED_FLAG, False
    )
    if installed:
        return True
    if problem := _shape_problem():
        logger.warning("tab relink: not installed, unexpected shape of %s", problem)
        return False
    original = EventNamespace.link_token_to_sid

    @functools.wraps(original)
    async def link_token_to_sid(
        self: EventNamespace, sid: str, token: str, **kwargs: Any
    ) -> str | None:
        if type(getattr(self, "_token_manager", None)) is not LocalTokenManager:
            return await original(self, sid, token, **kwargs)
        waiting = _in_line.get(token, 0)
        # Only while the token is taken, so Reflex can only answer with a new one.
        if waiting >= MAX_IN_LINE and _linked_sid(self, token) not in (None, sid):
            logger.info("tab relink: line full")
            return await original(self, sid, token, **kwargs)
        _in_line[token] = waiting + 1
        try:
            async with _locks.setdefault(token, asyncio.Lock()):
                try:
                    outcome = await release_dead_link(self, token, sid)
                    if outcome != "free":
                        logger.info("tab relink: %s", outcome)
                except Exception as exc:  # the type only: a message could carry the token
                    logger.warning("tab relink: failed (%s)", type(exc).__name__)
                if _has_left(self, sid):
                    # linking a socket that is gone would hold the token against the next one
                    raise SocketRefused("tab left")
                return await original(self, sid, token, **kwargs)
        finally:
            _in_line[token] -= 1
            if not _in_line[token]:
                del _in_line[token]

    setattr(link_token_to_sid, _INSTALLED_FLAG, True)
    EventNamespace.link_token_to_sid = link_token_to_sid  # type: ignore[method-assign]
    return True
