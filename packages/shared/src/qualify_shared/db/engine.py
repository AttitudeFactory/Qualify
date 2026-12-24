"""The one place that builds an engine for the doors of this package (m-25398458).

Only the doors may call it (C-01, `test_session_sanctity.py`). It adds two things to
`create_engine` and changes neither the pool settings nor the role: the process name
Postgres shows in `pg_stat_activity`, and the connection counts when they are switched on.
"""

from __future__ import annotations

import os
from typing import Any

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine

from qualify_shared.db import pool_metrics

PROCESS_ENV = "QUALIFY_PROCESS_NAME"
_MAX_NAME_BYTES = 63  # Postgres cuts `application_name` there


def process_name() -> str:
    """The service this process is in production (`api`, `calendar-worker`…). Never data of
    a business: anyone connected to Postgres can read it."""
    name = os.environ.get(PROCESS_ENV, "").strip() or "qualify-local"
    return name.encode("ascii", "replace")[:_MAX_NAME_BYTES].decode("ascii")


def build_engine(dsn: str, **options: Any) -> Engine:
    # `fallback_`: libpq uses it only when neither the DSN nor PGAPPNAME sets a name.
    options["connect_args"] = {
        "fallback_application_name": process_name(),
        **options.get("connect_args", {}),
    }
    measured = pool_metrics.enabled()
    if measured:
        options.setdefault("poolclass", pool_metrics.MeasuredPool)
    engine = create_engine(dsn, **options)
    if measured:
        pool_metrics.observe(engine.pool)
    return engine
