"""The «local database only» guard of the measuring scripts.

Modelled on `assert_local` in packages/api/evals/alta_prefill_cost/run_experiment.py.
"""

from __future__ import annotations

import os
import sys

from qualify_shared.db.config import admin_dsn, app_dsn
from sqlalchemy.engine import make_url

_LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}
# the query keys that cannot move the connection
_SAFE_QUERY_KEYS = ("application_name", "connect_timeout", "sslmode")


def assert_local() -> None:
    """Exit unless every DSN of this process points at a database on this machine."""
    if os.environ.get("QUALIFY_DEPLOY_ENV", "").lower() == "production":
        sys.exit("refused: QUALIFY_DEPLOY_ENV=production")
    # libpq takes from the environment what the DSN leaves unset, and both can move the host
    if "PGSERVICE" in os.environ:
        sys.exit("refused: PGSERVICE is set")
    if os.environ.get("PGHOSTADDR", "") not in ("", "127.0.0.1", "::1"):
        sys.exit("refused: PGHOSTADDR is not this machine")
    # the unset ones default to localhost in qualify_shared
    dsns = {"QUALIFY_APP_DSN": app_dsn(), "QUALIFY_ADMIN_DSN": admin_dsn()}
    dsns |= {name: v for name, v in os.environ.items() if name.endswith("_DSN") and v}
    # no message carries the DSN: it holds a password
    for name, dsn in dsns.items():
        try:
            url = make_url(dsn)
        except Exception:  # noqa: BLE001 — its message may quote the DSN
            sys.exit(f"refused: {name} cannot be read")
        if (url.host or "").lower() not in _LOCAL_HOSTS:
            sys.exit(f"refused: {name} is not local")
        if set(url.query) - set(_SAFE_QUERY_KEYS):
            sys.exit(f"refused: {name} may only carry {', '.join(_SAFE_QUERY_KEYS)} after '?'")
