"""The single sanctioned door to Postgres for tenant-scoped code (C-01.4).

`tenant_session(tenant_id)` is the ONLY public way to obtain a Session that touches
tenant data. It fixes the `app.tenant_id` GUC per transaction, so Row Level Security
isolates the tenant even if a query forgets its `WHERE tenant_id = ...`. The
application `Engine` (the `qualify_app` role) is private to this module — there is no
exported `get_engine`/`SessionLocal`, and a static test (C-01) fails if any repository
constructs its own Session or engine outside this module.

Why `set_config(..., is_local => true)` and not `SET LOCAL app.tenant_id = ...`:
`SET LOCAL` cannot bind parameters, which would force interpolating the tenant id into
SQL (an injection surface). `set_config(key, value, is_local => true)` is the
parameterizable equivalent and is scoped to the transaction — so when the pooled
connection is reused by the next transaction the tenant's value is already gone.

Precisely what "gone" means (R7): the value reverts, but it reverts to the placeholder's
*reset value* — the EMPTY STRING, not "undefined" — because a custom GUC stays defined
for the rest of the session once it has been set. That is exactly why the RLS policies
wrap the read in `NULLIF(current_setting('app.tenant_id', true), '')`: without it, the
`::uuid` cast of `''` raises instead of failing closed. The fail-closed guarantee lives
in the policy shape, NOT in this module resetting anything on scope exit — an explicit
reset here was considered and rejected as a redundant round-trip that would move the
guarantee away from where it is actually enforced.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import NullPool

from qualify_shared.db.config import app_dsn
from qualify_shared.db.engine import build_engine

# Private to the module. Built lazily so importing this module never opens a socket
# (tests that don't touch the DB, tooling, etc. import it freely).
_engine: Engine | None = None
_unit: ContextVar[tuple[UUID, Session] | None] = ContextVar("tenant_unit", default=None)
_commit_callbacks: ContextVar[list[Callable[[], None]] | None] = ContextVar(
    "tenant_commit_callbacks", default=None
)


@contextmanager
def tenant_unit_of_work(tenant_id: UUID) -> Iterator[Session]:
    """Opt in to one transaction across repository calls (transactional outbox).

    Normal sessions remain independent. Only the owning request's context inherits
    this transaction; a different tenant is rejected before executing SQL.
    """
    if _unit.get() is not None:
        # Nested units share the outer transaction and its commit callbacks.
        with tenant_session(tenant_id) as session:
            yield session
        return
    callbacks: list[Callable[[], None]] = []
    with tenant_session(tenant_id) as session:
        token = _unit.set((tenant_id, session))
        callback_token = _commit_callbacks.set(callbacks)
        try:
            yield session
        finally:
            _commit_callbacks.reset(callback_token)
            _unit.reset(token)
    # tenant_session commits on exit. A flush/commit failure skips this block, so no
    # worker can observe rolled-back state or read the previous committed revision.
    for callback in callbacks:
        callback()


def after_tenant_commit(tenant_id: UUID, callback: Callable[[], None]) -> None:
    """Run after the owning unit commits, or immediately outside a unit of work.

    Rollbacks discard the callback. Nested units defer to the outermost commit.
    The callback runs with the request's transaction context already cleared.
    """
    active = _unit.get()
    if active is None:
        callback()
        return
    if active[0] != tenant_id:
        raise ValueError("a tenant commit callback cannot change tenant")
    callbacks = _commit_callbacks.get()
    assert callbacks is not None
    callbacks.append(callback)


def _get_engine() -> Engine:
    global _engine
    if _engine is None:
        _engine = build_engine(app_dsn(), pool_pre_ping=True)
    return _engine


PING_TIMEOUT_SECONDS = 5
_ping_engine: Engine | None = None


def _get_ping_engine() -> Engine:
    """Apart from `_engine` so these limits touch no other caller, and unpooled so a probe
    never reuses a connection an earlier outage left half open."""
    global _ping_engine
    if _ping_engine is None:
        milliseconds = PING_TIMEOUT_SECONDS * 1000
        _ping_engine = build_engine(
            app_dsn(),
            poolclass=NullPool,
            connect_args={
                "connect_timeout": PING_TIMEOUT_SECONDS,
                "options": f"-c statement_timeout={milliseconds}",
                "keepalives": 1,
                "keepalives_idle": PING_TIMEOUT_SECONDS,
                "keepalives_interval": 2,
                "keepalives_count": 3,
                "tcp_user_timeout": milliseconds,
            },
        )
    return _ping_engine


def ping_database() -> None:
    """`SELECT 1` as `qualify_app`, with short timeouts, for health probes only
    (`support.infra_watch`). No tenant and no table; raises when Postgres does not answer."""
    with _get_ping_engine().connect() as conn:
        conn.execute(text("SELECT 1"))


@contextmanager
def global_session() -> Iterator[Session]:
    """Yield a Session on the same `qualify_app` role that NEVER sets `app.tenant_id`.

    Only for global tables without `tenant_id` and without RLS that code reaches with no
    tenant at hand — today `vendor_balance` (0117), which the ScrapeCreators gate reads
    and writes on every paid call wherever it happens (ADR 42 R2, m-24854847), and the two
    global reel tables «Replicar» reads (R8) and the idea covers' purge clears (R12,
    `referentes.reel_covers`). Fail-closed by construction: every tenant table's policy
    compares against
    `NULLIF(current_setting('app.tenant_id', true), '')`, which is NULL here, so a tenant
    row can be neither read nor written through this door. Who may import it is pinned by
    `test_scrapecreators_gate_sanctity.py`. Commits on clean exit, rolls back on error.
    """
    with _get_engine().begin() as conn:
        session = Session(bind=conn)
        try:
            yield session
            session.flush()
        finally:
            session.close()


@contextmanager
def tenant_session(tenant_id: UUID, *, independent: bool = False) -> Iterator[Session]:
    """Yield a Session bound to a transaction with `app.tenant_id` set to `tenant_id`.

    Everything read or written inside is RLS-scoped to that tenant. The transaction
    commits on clean exit and rolls back on exception (via `Engine.begin`). Re-running
    the same work under the same tenant is safe; a write for another tenant is rejected
    by the policies' `WITH CHECK`.

    `independent=True` supports runtime connection-health reports and durable
    write-ahead intents (ad promotions): commit that diagnosis or intent even if
    the surrounding business operation rolls back, and publish its
    event only after this transaction commits. It uses the same tenant role and RLS.
    Call after releasing outer locks on the relevant connection, promotion and
    provenance rows to avoid self-deadlock. Source rows must already be committed.
    """
    active = _unit.get()
    if active is not None:
        if active[0] != tenant_id:
            raise ValueError("a tenant unit of work cannot change tenant")
        if not independent:
            yield active[1]
            active[1].flush()
            return
    with _get_engine().begin() as conn:
        conn.execute(
            text("SELECT set_config('app.tenant_id', :tid, true)"),
            {"tid": str(tenant_id)},
        )
        session = Session(bind=conn)
        try:
            yield session
            session.flush()
        finally:
            session.close()
