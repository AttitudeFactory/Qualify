"""Measuring hooks for the local app (this directory on PYTHONPATH + `MEDIR_SALIDA`).

One JSON line per Reflex event: wall time, time computing what is sent (`delta_ms`), queries and
time in them. `MEDIR_VARS=1` adds the time of each always-recomputed var of CreativeState and
`MEDIR_SIN_VARS=1` stops recomputing them (only to know the most H02 could give). `MEDIR_HILOS=<n>`
changes the threads of the default pool. Also a line per second with the event loop's worst pause
and the process memory.
"""

from __future__ import annotations

import builtins
import os

SALIDA = os.environ.get("MEDIR_SALIDA")

if SALIDA:
    import asyncio
    import functools
    import json
    import sys
    import threading
    import time
    from contextvars import ContextVar

    _cur: ContextVar[dict | None] = ContextVar("medir", default=None)
    _lock = threading.Lock()
    _done = False
    _vars: dict[str, list] = {}
    _real_import = builtins.__import__

    def _write(row: dict) -> None:
        with _lock, open(SALIDA, "a", encoding="utf-8") as out:
            out.write(json.dumps(row) + "\n")

    async def _beat() -> None:
        page = os.sysconf("SC_PAGE_SIZE")
        while True:
            worst, start = 0.0, time.perf_counter()
            while time.perf_counter() - start < 1:
                t = time.perf_counter()
                await asyncio.sleep(0.01)
                worst = max(worst, time.perf_counter() - t - 0.01)
            with open("/proc/self/statm") as f:
                rss = int(f.read().split()[1]) * page
            row = {
                "k": "pulso",
                "t": time.time(),
                "pausa_ms": round(worst * 1e3, 1),
                "rss_mb": round(rss / 1e6, 1),
                "cpu_s": round(time.process_time(), 2),
            }
            if _vars:
                row["vars"] = {k: [n, round(s * 1e3, 2)] for k, (n, s) in _vars.items()}
            _write(row)

    def _patch() -> None:
        from reflex.state import BaseState
        from reflex_base.event.processor.base_state_processor import BaseStateEventProcessor as P
        from sqlalchemy import event
        from sqlalchemy.engine import Engine

        original = P._execute_event
        beating: list = []

        @functools.wraps(original)
        async def _execute_event(self, *, entry, registered_handler):
            if not beating:
                beating.append(asyncio.create_task(_beat()))
            row = {
                "k": "evento",
                "t": time.time(),
                "e": entry.event.name.split("___")[-1],
                "tab": entry.ctx.token[:8],
                "bg": registered_handler.handler.is_background,
                "delta_ms": 0.0,
                "n_delta": 0,
                "q": 0,
                "q_ms": 0.0,
            }
            token = _cur.set(row)
            start = time.perf_counter()
            try:
                return await original(self, entry=entry, registered_handler=registered_handler)
            finally:
                _cur.reset(token)
                row["ms"] = round((time.perf_counter() - start) * 1e3, 2)
                row["delta_ms"] = round(row["delta_ms"], 2)
                row["q_ms"] = round(row["q_ms"], 2)
                _write(row)

        P._execute_event = _execute_event

        import reflex_base.state.node as node

        get_delta = node.StateNode.get_delta
        inside: ContextVar[bool] = ContextVar("medir_delta", default=False)

        def timed(self):
            row = _cur.get()
            if row is None or inside.get():
                return get_delta(self)
            token, start = inside.set(True), time.perf_counter()
            try:
                return get_delta(self)
            finally:
                inside.reset(token)
                row["delta_ms"] += (time.perf_counter() - start) * 1e3
                row["n_delta"] += 1

        owner = next(c for c in BaseState.__mro__ if "get_delta" in vars(c))
        get_delta = vars(owner)["get_delta"]
        owner.get_delta = timed

        @event.listens_for(Engine, "before_cursor_execute")
        def _before(conn, cursor, statement, parameters, context, executemany):
            context._medir = time.perf_counter()

        @event.listens_for(Engine, "after_cursor_execute")
        def _after(conn, cursor, statement, parameters, context, executemany):
            row = _cur.get()
            if row is not None:
                row["q"] += 1
                row["q_ms"] += (time.perf_counter() - context._medir) * 1e3

        if os.environ.get("MEDIR_HILOS"):
            # H11: how much of the wait comes from few threads for `asyncio.to_thread`.
            from qualify_api.runtime_metrics import monitor

            threads = int(os.environ["MEDIR_HILOS"])
            build = monitor.MeasuringExecutor.__init__
            monitor.MeasuringExecutor.__init__ = lambda self, waits, n=None: build(
                self, waits, n or threads
            )

        if os.environ.get("MEDIR_SIN_VARS"):
            # The ceiling of H02: CreativeState's always-recomputed vars are never recomputed,
            # but for the three of the foot, without which nobody gets past the first step.
            from Qualify.creative_state import CreativeState as State

            foot = {"create_primary_label", "create_primary_disabled", "create_reason"}
            before = len(State._always_dirty_computed_vars)
            State._always_dirty_computed_vars &= foot
            print(f"medir: {before} -> {len(State._always_dirty_computed_vars)}", file=sys.stderr)

        if os.environ.get("MEDIR_VARS"):
            from Qualify.creative_state import CreativeState

            stack: list[float] = []

            def wrap(name, fget):
                cell = _vars.setdefault(name, [0, 0.0])

                @functools.wraps(fget)
                def inner(state):
                    stack.append(0.0)
                    t = time.perf_counter()
                    try:
                        return fget(state)
                    finally:
                        total = time.perf_counter() - t
                        children = stack.pop()
                        if stack:
                            stack[-1] += total
                        cell[0] += 1
                        cell[1] += total - children

                return inner

            # `computed_vars` holds copies: Reflex reads the ones in the class.
            for name in CreativeState._always_dirty_computed_vars:
                var = next(c.__dict__[name] for c in CreativeState.__mro__ if name in c.__dict__)
                object.__setattr__(var, "_fget", wrap(name, var._fget))
        print("medir: instalado", file=sys.stderr)

    def _import(name, *args, **kwargs):
        global _done
        module = _real_import(name, *args, **kwargs)
        app = sys.modules.get("Qualify.Qualify")
        if not _done and app is not None and hasattr(app, "app"):
            spec = getattr(app, "__spec__", None)
            if spec is None or not getattr(spec, "_initializing", False):
                _done = True
                builtins.__import__ = _real_import
                _patch()
        return module

    builtins.__import__ = _import
