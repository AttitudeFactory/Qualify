"""CPU and queries of one read, called directly, with nobody else on the server.

    python perfil.py <users.json> <module:function> [times] [json args after the tenant]

Prints milliseconds (median of `times`), Postgres round trips grouped by statement, and the
functions that spend the CPU. LOCAL database only.
"""

import cProfile
import importlib
import json
import pstats
import re
import sys
import time
from collections import Counter
from statistics import median
from uuid import UUID

from solo_local import assert_local
from sqlalchemy import event
from sqlalchemy.engine import Engine

users = json.loads(open(sys.argv[1]).read())
module, name = sys.argv[2].split(":")
times = int(sys.argv[3]) if sys.argv[3:] else 15
args = json.loads(sys.argv[4]) if sys.argv[4:] else []
call = getattr(importlib.import_module(module), name)
assert_local()  # after the import: it may load a .env (Reflex does)
tenants = [UUID(u["tenant"]) for u in users]
seen: Counter[str] = Counter()
spent: Counter[str] = Counter()


@event.listens_for(Engine, "before_cursor_execute")
def _before(conn, cursor, statement, params, context, many) -> None:  # noqa: ANN001
    conn.info["t0"] = time.perf_counter()


@event.listens_for(Engine, "after_cursor_execute")
def _after(conn, cursor, statement, params, context, many) -> None:  # noqa: ANN001
    key = re.sub(r"\s+", " ", statement)[:110]
    seen[key] += 1
    spent[key] += time.perf_counter() - conn.info["t0"]


call(tenants[0], *args)
seen.clear()
spent.clear()
wall, cpu = [], []
for i in range(times):
    t0, c0 = time.perf_counter(), time.thread_time()
    call(tenants[i % len(tenants)], *args)
    wall.append(1000 * (time.perf_counter() - t0))
    cpu.append(1000 * (time.thread_time() - c0))
print(
    f"{name}: {median(wall):.0f} ms, CPU {median(cpu):.0f} ms, "
    f"{sum(seen.values()) / times:.0f} consultas ({1000 * sum(spent.values()) / times:.0f} ms)"
)
for key, n in seen.most_common(14):
    print(f"  {n / times:5.1f} veces {1000 * spent[key] / times:6.1f} ms  {key}")
profile = cProfile.Profile()
profile.runcall(call, tenants[0], *args)
pstats.Stats(profile).sort_stats("cumulative").print_stats(r"Qualify|qualify", 28)
