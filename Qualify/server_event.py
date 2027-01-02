"""Start an event from code that returns nothing to the browser. It runs in the server, so it also
ends when the tab closes right after."""

from __future__ import annotations

import asyncio

import reflex as rx
from reflex_base.event.context import EventContext

#: The loop keeps only weak references to its tasks.
_starting: set[asyncio.Task[object]] = set()


def start_event(event: rx.event.EventSpec) -> bool:
    """Queue `event` for the tab whose handler is running. False outside a handler. Only for
    background events: a normal one would wait for the handler that starts it."""
    try:
        context = EventContext.get()
        loop = asyncio.get_running_loop()
    except (LookupError, RuntimeError):
        return False
    queued = loop.create_task(context.enqueue(event._to_event(context.router_data)))
    _starting.add(queued)
    queued.add_done_callback(_starting.discard)
    return True
