"""Time and bytes sent per Reflex event (m-25398459). Only the class and handler names.

Reflex has no public hook for this (`rx.Middleware` sees neither the end of an event nor what
is sent), so two private things are wrapped:

- `BaseStateEventProcessor._execute_event` runs one event. Its time starts when the handler's
  turn does: it includes waiting for the tab's state lock (a background event may hold it), not
  the queue behind another normal event of the tab, nor the disk manager's deferred write. A
  slow event can make the next ones wait without that showing in their own time;
- `reflex.app._sio_dumps` serializes what goes out on the socket. Its UTF-8 size, before
  websocket compression, is added to the event running in that context. `rx.App()` keeps the
  function it finds, so `install()` runs before the app is built.

What an upload handler sends (`rx.upload_files`), and what the events it chains send, answers
that HTTP request instead of the socket: it counts as 0 bytes. Nor are counted the bytes sent
by a task a handler leaves running after it ends, or by the backend exception handler.

Off unless `QUALIFY_RUNTIME_METRICS` is on: then nothing is touched. `install()` refuses (and
warns) when Reflex does not have the expected shape, `test_event_metrics.py` fails on such an
upgrade, and an error of ours never reaches the event. `qualify_api.runtime_metrics` stores
and reports what is collected.
"""

from __future__ import annotations

import dataclasses
import functools
import inspect
import logging
import time
from contextvars import ContextVar
from typing import Any

from qualify_api.runtime_metrics import events
from qualify_api.runtime_metrics.monitor import enabled

# Reflex's internals: a renamed one must not stop the app from starting.
try:
    import reflex.app as reflex_app
    from reflex_base.event.processor.base_state_processor import BaseStateEventProcessor
    from reflex_base.event.processor.event_processor import EventProcessor
    from reflex_base.registry import RegisteredEventHandler
except ImportError as exc:
    _import_problem: str | None = f"import ({exc.name})"
else:
    _import_problem = None

logger = logging.getLogger(__name__)

_INSTALLED_FLAG = "_qualify_event_metrics"


@dataclasses.dataclass(slots=True)
class _Running:
    sent: int = 0


#: The event running in this context. A chained or concurrent one runs in its own task and
#: sets its own.
_current: ContextVar[_Running | None] = ContextVar("qualify_event_metrics", default=None)
_warned = False


def _warn(error: Exception) -> None:
    """Once: the type only, a message could carry a value."""
    global _warned
    if not _warned:
        _warned = True
        logger.warning("event metrics: failed (%s)", type(error).__name__)


def _shape_problem() -> str | None:
    """What this module relies on and the installed Reflex no longer has, or None."""
    if _import_problem:
        return _import_problem
    try:
        execute = inspect.signature(BaseStateEventProcessor._execute_event).parameters
        dumps = inspect.signature(reflex_app._sio_dumps).parameters.values()
        checks = {
            # Its own, not the one it would inherit from `EventProcessor`.
            "BaseStateEventProcessor._execute_event (own)": "_execute_event"
            in vars(BaseStateEventProcessor),
            "BaseStateEventProcessor._execute_event": list(execute)
            == ["self", "entry", "registered_handler"]
            and execute["entry"].kind
            == execute["registered_handler"].kind
            == inspect.Parameter.KEYWORD_ONLY
            and inspect.iscoroutinefunction(BaseStateEventProcessor._execute_event),
            "EventProcessor._process_event_queue_entry": "self._execute_event\n"
            in inspect.getsource(BaseStateEventProcessor._process_event_queue_entry)
            and issubclass(BaseStateEventProcessor, EventProcessor),
            # An event the page awaits the answer of goes through this one.
            "EventProcessor._execute_reporting_result": "self._execute_event("
            in inspect.getsource(BaseStateEventProcessor._execute_reporting_result),
            "RegisteredEventHandler": {"handler", "states"}
            <= {field.name for field in dataclasses.fields(RegisteredEventHandler)},
            "reflex.app._sio_dumps": [(p.name, p.kind) for p in dumps]
            == [
                ("obj", inspect.Parameter.POSITIONAL_OR_KEYWORD),
                ("kwargs", inspect.Parameter.VAR_KEYWORD),
            ],
            "App._setup_state": "dumps=staticmethod(_sio_dumps)"
            in inspect.getsource(reflex_app.App._setup_state),
            "App._setup_event_processor": "BaseStateEventProcessor("
            in inspect.getsource(reflex_app.App._setup_event_processor),
        }
    except AttributeError as exc:
        return exc.name or "AttributeError"
    except Exception as exc:
        return type(exc).__name__
    return ", ".join(name for name, ok in checks.items() if not ok) or None


def _measured_execute(original: Any) -> Any:
    @functools.wraps(original)
    async def _execute_event(self: Any, *, entry: Any, registered_handler: Any) -> Any:
        running = _Running()
        token = _current.set(running)
        started = time.perf_counter()
        try:
            # What the handler returns is the event's answer (Reflex 0.12).
            return await original(self, entry=entry, registered_handler=registered_handler)
        finally:
            seconds = time.perf_counter() - started
            _current.reset(token)
            try:
                # The registered handler, never the name the client sent.
                handler = registered_handler.handler
                name = f"{registered_handler.states[0].__name__}.{handler.fn.__name__}"
                events.record(name, seconds, running.sent, handler.is_background)
            except Exception as exc:
                _warn(exc)

    return _execute_event


def _measured_dumps(original: Any) -> Any:
    @functools.wraps(original)
    def _sio_dumps(obj: Any, **kwargs: Any) -> str:
        data = original(obj, **kwargs)
        if (running := _current.get()) is not None:
            try:
                running.sent += len(data) if data.isascii() else len(data.encode())
            except Exception as exc:
                _warn(exc)
        return data

    return _sio_dumps


def install() -> bool:
    """Wrap both, only with the switch on. Idempotent; False when off or when Reflex does not
    have the expected shape, and the app then works unmeasured."""
    if not enabled():
        return False
    if not _import_problem and getattr(
        getattr(reflex_app, "_sio_dumps", None), _INSTALLED_FLAG, False
    ):
        return True
    if problem := _shape_problem():
        logger.warning("event metrics: not installed, unexpected shape of %s", problem)
        return False
    execute = _measured_execute(BaseStateEventProcessor._execute_event)
    dumps = _measured_dumps(reflex_app._sio_dumps)
    setattr(dumps, _INSTALLED_FLAG, True)
    BaseStateEventProcessor._execute_event = execute  # type: ignore[method-assign]
    reflex_app._sio_dumps = dumps
    return True
