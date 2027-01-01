"""The test database: `qualify_test` (+ Redis db 15), never the development `qualify`.

Why this exists: until 2026-09-30 every `db` test wrote into the development database
(`localhost:5432/qualify`), because the DSNs in `qualify_shared.db.config` default there
and nothing redirected the tests. Thousands of test tenants accumulated next to the real
ones. This module is the whole fix, used by the root `conftest.py` and by
`just test-db-reset`:

- `apply_test_defaults()` points every DSN + Redis at the test targets, unless already set.
- `guard_problems()` is the guardrail: every DSN must name a database ending in `_test`
  (never `qualify`), all of them the same one, with no query key that could replace it, and
  Redis must not be db 0. Any violation aborts the run — whatever the command, whoever set
  the variable.
- `ensure()` creates `qualify_test` if missing and applies NEW migrations. It never
  deletes data: what a run leaves behind stays there, pass or fail, for inspection.
- `reset()` is the only destructive operation, and it is explicit (`pytest
  --reset-test-db`, `just test-db-reset`, `just test-fresh`): DROP DATABASE + CREATE +
  `alembic upgrade head` + FLUSHDB on the test Redis db. Dropping the whole database
  means no row-level cleanup, no FK ordering, nothing to know about what tests created.

Migrations edited IN PLACE (allowed pre-deploy, ADR 27 R8a) are not re-run by `upgrade
head`. `ensure()` detects them with a per-file hash stored as the database's COMMENT and
aborts with instructions instead of resetting by itself (that would erase data someone
may be inspecting).

The database name is never an argument: it comes from the validated migration DSN, and
`reset()` re-checks it right before DROP.

Under pytest-xdist every worker has its OWN database and Redis db: some tests search across
every business, so two workers on one database would see each other's rows.

- `point_at_worker()`, when the worker imports the conftest: `qualify_test` becomes
  `qualify_gw0_test` in every DSN, and Redis db 15 becomes another non-zero one.
- `prepare_worker()`, once the worker knows it has `db` tests: `ensure()` on the base (the
  first worker of the run), then DROP + CREATE ... TEMPLATE of the worker's own copy. The
  copy is new in every run, so it is never of an older schema; what a run leaves in it can
  be inspected until the next parallel run. The base only serves as template: it is not
  written by the tests, and still never emptied without `--reset-test-db`.
- The worker holds an advisory lock on its copy until it ends: a second parallel run on the
  same server is refused instead of losing its databases halfway.

CLI: `python testing/testdb.py reset`.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
from collections.abc import Mapping, MutableMapping
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

REPO_ROOT = Path(__file__).resolve().parents[1]
MIGRATIONS_DIR = REPO_ROOT / "migrations" / "postgres"

DEV_DB_NAME = "qualify"
TEST_DB_SUFFIX = "_test"
DSN_VARS = (
    "QUALIFY_APP_DSN",
    "QUALIFY_ADMIN_DSN",
    "QUALIFY_CREDENTIAL_DSN",
    "QUALIFY_WEBHOOK_DSN",
    "QUALIFY_WEBHOOK_WORKER_DSN",
    "QUALIFY_CREATIVE_WORKER_DSN",
    "QUALIFY_REELS_WORKER_DSN",
    "QUALIFY_CONNECTION_PURGE_DSN",
    "QUALIFY_MIGRATION_DSN",
)
REDIS_VAR = "QUALIFY_REDIS_URL"
#: The only query keys a test DSN may carry, as in `dev/worktree_db.py`. Anything else is
#: refused: the driver takes `dbname` (and `service`, `conninfo`...) from there, over the name
#: the address shows.
SAFE_QUERY_KEYS = ("application_name", "connect_timeout", "sslmode")

# Same roles and dev passwords as `qualify_shared.db.config` / migrations/postgres/env.py
# (roles are cluster-wide, created by 0001/0002 with IF NOT EXISTS) — only the database
# name and the Redis db differ.
TEST_DEFAULTS: dict[str, str] = {
    "QUALIFY_APP_DSN": "postgresql+psycopg://qualify_app:app_dev@localhost:5432/qualify_test",
    "QUALIFY_ADMIN_DSN": "postgresql+psycopg://qualify_admin:admin_dev@localhost:5432/qualify_test",
    "QUALIFY_CREDENTIAL_DSN": (
        "postgresql+psycopg://qualify_credential:credential_dev@localhost:5432/qualify_test"
    ),
    "QUALIFY_WEBHOOK_DSN": (
        "postgresql+psycopg://qualify_webhook:webhook_dev@localhost:5432/qualify_test"
    ),
    "QUALIFY_WEBHOOK_WORKER_DSN": (
        "postgresql+psycopg://qualify_webhook_worker:webhook_worker_dev@localhost:5432/qualify_test"
    ),
    "QUALIFY_CREATIVE_WORKER_DSN": (
        "postgresql+psycopg://qualify_creative_worker:creative_worker_dev@localhost:5432/qualify_test"
    ),
    # The reels-worker's door (role created by 0119; ADR 44 VE-04a + ADR 42 R8).
    "QUALIFY_REELS_WORKER_DSN": (
        "postgresql+psycopg://qualify_reels_worker:reels_worker_dev@localhost:5432/qualify_test"
    ),
    "QUALIFY_CONNECTION_PURGE_DSN": (
        "postgresql+psycopg://qualify_connection_purge:connection_purge_dev@localhost:5432/qualify_test"
    ),
    "QUALIFY_MIGRATION_DSN": (
        "postgresql+psycopg://qualify_owner:dev_only@localhost:5432/qualify_test"
    ),
    REDIS_VAR: "redis://localhost:6379/15",
}

_SAFE_NAME = re.compile(r"^[a-z0-9_]+$")
_COMMENT_PREFIX = "qualify-test-migrations:"
_WORKER_ID = re.compile(r"^gw([0-9]+)$")
_WORKER_DB = re.compile(r"^([a-z0-9_]*)_gw[0-9]+_test$")
_RUN_PREFIX = "qualify-test-run:"  # COMMENT of a worker's copy: the xdist run that made it
_SETUP_LOCK = "qualify-test-setup"
_MAX_IDENTIFIER = 63  # Postgres truncates a longer name: two workers could share one
_REDIS_DBS = 16  # Redis' default; 0 is the app's


class DbGuardError(RuntimeError):
    """A refusal: the run must stop, with this message."""


# -- configuration + guardrail --------------------------------------------------------


def apply_test_defaults(env: MutableMapping[str, str] | None = None) -> None:
    """Point every unset DSN / Redis URL at the test targets. A variable that is already
    set is kept — and then judged by `guard_problems`, never silently replaced."""
    env = os.environ if env is None else env
    for name, value in TEST_DEFAULTS.items():
        env.setdefault(name, value)


def _database(dsn: str) -> str | None:
    from sqlalchemy.engine import make_url  # noqa: PLC0415

    try:
        return make_url(dsn).database
    except Exception:  # noqa: BLE001 — an unparsable DSN is a guard failure, reported
        return None


def _query_keys(dsn: str) -> set[str]:
    from sqlalchemy.engine import make_url  # noqa: PLC0415

    try:
        return set(make_url(dsn).query)
    except Exception:  # noqa: BLE001 — `_database` already reports an unparsable DSN
        return set()


def _shown(name: str | None) -> str | None:
    """A database name fit to print: with an unescaped `@`, part of the password lands in it."""
    return name if name is None or _SAFE_NAME.match(name) else "(not a plain database name)"


def is_test_database(name: str | None) -> bool:
    return bool(
        name and name != DEV_DB_NAME and name.endswith(TEST_DB_SUFFIX) and _SAFE_NAME.match(name)
    )


def _redis_db(url: str) -> int | None:
    """The db redis-py would use, or None when the path alone does not decide it."""
    from urllib.parse import urlparse  # noqa: PLC0415

    parsed = urlparse(url)
    # redis-py lets `?db=` override the path, and in `unix://` the path is the socket (db 0).
    if parsed.scheme not in ("redis", "rediss") or parsed.query:
        return None
    path = parsed.path.strip("/")
    if not path:
        return 0  # redis-py's default when the URL names no db
    return int(path) if path.isdigit() else None


def guard_problems(env: Mapping[str, str] | None = None) -> list[str]:
    """Every reason this configuration may NOT be used by tests. Empty = safe."""
    env = os.environ if env is None else env
    problems: list[str] = []
    names: set[str | None] = set()
    for var in DSN_VARS:
        dsn = env.get(var, "")
        name = _database(dsn)
        names.add(name)
        if not is_test_database(name):
            problems.append(
                f"{var} points at database {_shown(name)!r}; tests may only use a database named "
                f"'*{TEST_DB_SUFFIX}' (never {DEV_DB_NAME!r})"
            )
        if _query_keys(dsn) - set(SAFE_QUERY_KEYS):
            problems.append(
                f"{var} has a query key that tests may not use; after '?' only: "
                f"{', '.join(SAFE_QUERY_KEYS)}"
            )
    if len(names) > 1:
        shown = sorted(str(_shown(name)) for name in names)
        problems.append(f"the DSNs disagree on the database: {shown}")
    redis_db = _redis_db(env.get(REDIS_VAR, ""))
    if redis_db is None or redis_db == 0:
        problems.append(
            f"{REDIS_VAR} uses Redis db {redis_db!r}; tests must use a non-zero db in the path "
            "of a redis:// or rediss:// URL with no query string (default 15) — db 0 is the app's"
        )
    return problems


def require_safe(env: Mapping[str, str] | None = None) -> str:
    """The test database name, or `DbGuardError` listing every problem."""
    env = os.environ if env is None else env
    problems = guard_problems(env)
    if problems:
        raise DbGuardError(
            "Refusing to use this database configuration for tests:\n  - " + "\n  - ".join(problems)
        )
    name = _database(env["QUALIFY_MIGRATION_DSN"])
    assert name is not None  # guard_problems proved it
    return name


# -- migration fingerprint ----------------------------------------------------------------


def migration_hashes(directory: Path = MIGRATIONS_DIR) -> dict[str, str]:
    """sha256 per migration file (+ env.py), line endings normalised so a Windows and a
    macOS checkout of the same commit agree."""
    files = sorted((directory / "versions").glob("*.py")) + [directory / "env.py"]
    return {
        str(path.relative_to(directory)).replace("\\", "/"): hashlib.sha256(
            path.read_bytes().replace(b"\r\n", b"\n")
        ).hexdigest()
        for path in files
    }


@dataclass(frozen=True)
class MigrationDiff:
    changed: tuple[str, ...]  # applied files whose content differs → edited in place
    removed: tuple[str, ...]  # applied files that no longer exist
    added: tuple[str, ...]  # new files → `upgrade head` applies them


def diff_migrations(stored: Mapping[str, str], current: Mapping[str, str]) -> MigrationDiff:
    return MigrationDiff(
        changed=tuple(sorted(f for f in stored if f in current and stored[f] != current[f])),
        removed=tuple(sorted(f for f in stored if f not in current)),
        added=tuple(sorted(f for f in current if f not in stored)),
    )


# -- Postgres operations (owner connection) --------------------------------------------


def _owner_engine(database: str):
    from sqlalchemy import create_engine  # noqa: PLC0415
    from sqlalchemy.engine import make_url  # noqa: PLC0415

    url = make_url(os.environ["QUALIFY_MIGRATION_DSN"]).set(database=database)
    return create_engine(url, isolation_level="AUTOCOMMIT", pool_pre_ping=True)


def _exists(name: str) -> bool:
    from sqlalchemy import text  # noqa: PLC0415

    engine = _owner_engine("postgres")
    try:
        with engine.connect() as conn:
            return bool(
                conn.execute(
                    text("SELECT 1 FROM pg_database WHERE datname = :n"), {"n": name}
                ).scalar()
            )
    finally:
        engine.dispose()


def _stored_hashes(name: str) -> dict[str, str] | None:
    from sqlalchemy import text  # noqa: PLC0415

    engine = _owner_engine(name)
    try:
        with engine.connect() as conn:
            comment = conn.execute(
                text(
                    "SELECT shobj_description(oid, 'pg_database') FROM pg_database "
                    "WHERE datname = current_database()"
                )
            ).scalar()
    finally:
        engine.dispose()
    if not comment or not comment.startswith(_COMMENT_PREFIX):
        return None
    return json.loads(comment[len(_COMMENT_PREFIX) :])


def _store_hashes(name: str, hashes: Mapping[str, str]) -> None:
    from sqlalchemy import text  # noqa: PLC0415

    payload = (_COMMENT_PREFIX + json.dumps(dict(hashes), sort_keys=True)).replace("'", "''")
    engine = _owner_engine(name)
    try:
        with engine.connect() as conn:
            conn.execute(text(f"COMMENT ON DATABASE \"{name}\" IS '{payload}'"))
    finally:
        engine.dispose()


def _upgrade_head() -> None:
    """In a subprocess: alembic's env.py runs `logging.config.fileConfig`, which would
    reconfigure the test process's loggers."""
    result = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=REPO_ROOT,
        env=dict(os.environ),
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        raise DbGuardError(f"alembic upgrade head failed on the test database:\n{result.stderr}")


def _flush_test_redis() -> None:
    import redis  # noqa: PLC0415

    url = os.environ[REDIS_VAR]
    db = _redis_db(url)
    if not db:  # re-checked here, right before the destructive call
        raise DbGuardError(f"refusing to FLUSHDB Redis db {db!r}")
    client = redis.Redis.from_url(url)
    try:
        client.flushdb()
    finally:
        client.close()


# -- the two entry points -----------------------------------------------------------------


def ensure() -> str:
    """Make the test database usable WITHOUT deleting anything: create it if missing,
    apply new migrations, refuse in-place edits. Returns a one-line status."""
    name = require_safe()
    current = migration_hashes()
    if not _exists(name):
        _create(name)
        _upgrade_head()
        _store_hashes(name, current)
        return f"{name}: created and migrated"
    stored = _stored_hashes(name)
    if stored is not None:
        diff = diff_migrations(stored, current)
        if diff.changed or diff.removed:
            raise DbGuardError(
                f"The migrations applied to {name} were modified in place "
                f"(changed: {list(diff.changed) or '-'}, removed: {list(diff.removed) or '-'}).\n"
                f"`alembic upgrade head` cannot re-run them, so {name} no longer matches the "
                "code. Nothing was reset — inspect its data first if you need to, then run:\n"
                "    just test-db-reset"
            )
    _upgrade_head()
    _store_hashes(name, current)
    added = diff_migrations(stored or {}, current).added if stored is not None else ()
    return f"{name}: up to date" + (f" (applied {len(added)} new)" if added else "")


def _create(name: str) -> None:
    if not is_test_database(name):
        raise DbGuardError(f"refusing to create {name!r}")
    engine = _owner_engine("postgres")
    try:
        with engine.connect() as conn:
            from sqlalchemy import text  # noqa: PLC0415

            role = conn.execute(text("SELECT current_user")).scalar()
            conn.execute(text(f'CREATE DATABASE "{name}" OWNER "{role}"'))
    finally:
        engine.dispose()


def reset() -> str:
    """DROP + CREATE + migrate the test database, FLUSHDB the test Redis db. The ONLY
    destructive operation, and only ever on a `*_test` database."""
    name = require_safe()
    # Belt and braces, right before the irreversible statement: the name is the one the
    # guard validated, never an argument, and it can never be the development database.
    if not is_test_database(name) or name == DEV_DB_NAME:
        raise DbGuardError(f"refusing to drop {name!r}")
    from sqlalchemy import text  # noqa: PLC0415

    engine = _owner_engine("postgres")
    try:
        with engine.connect() as conn:
            conn.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
    finally:
        engine.dispose()
    _create(name)
    _upgrade_head()
    _store_hashes(name, migration_hashes())
    _flush_test_redis()
    redis_db = _redis_db(os.environ[REDIS_VAR])
    return f"{name}: dropped, recreated and migrated; Redis db {redis_db} flushed"


# -- pytest-xdist: a database and a Redis db per worker ---------------------------------


def worker_database(base: str, worker: str) -> str:
    """`qualify_test` + `gw0` -> `qualify_gw0_test`: still a `*_test` name for the guard."""
    if not _WORKER_ID.match(worker) or not is_test_database(base):
        raise DbGuardError(f"no worker database for {worker!r} on {base!r}")
    name = f"{base.removesuffix(TEST_DB_SUFFIX)}_{worker}{TEST_DB_SUFFIX}"
    if len(name) > _MAX_IDENTIFIER:
        raise DbGuardError(f"{name!r} is longer than Postgres allows ({_MAX_IDENTIFIER})")
    return name


def is_worker_database(name: str | None) -> bool:
    return is_test_database(name) and bool(_WORKER_DB.match(name or ""))


def _base_database(name: str) -> str:
    match = _WORKER_DB.match(name)
    if match is None:
        raise DbGuardError(f"{name!r} is not a worker's database")
    return f"{match[1]}{TEST_DB_SUFFIX}"


def _worker_redis_dbs(base_db: int) -> list[int]:
    return [db for db in range(_REDIS_DBS - 1, 0, -1) if db != base_db]


def _set_database(env: MutableMapping[str, str], name: str) -> None:
    from sqlalchemy.engine import make_url  # noqa: PLC0415

    for var in DSN_VARS:
        env[var] = make_url(env[var]).set(database=name).render_as_string(hide_password=False)


def point_at_worker(worker: str, env: MutableMapping[str, str] | None = None) -> None:
    """Move every DSN and Redis from the validated base to this worker's own. Call it before
    any engine exists. No-op if already there (a pytest that a worker's test starts)."""
    env = os.environ if env is None else env
    base = require_safe(env)
    if base.endswith(f"_{worker}{TEST_DB_SUFFIX}"):
        return
    _set_database(env, worker_database(base, worker))
    base_db = _redis_db(env[REDIS_VAR])
    assert base_db  # require_safe proved it
    # Wraps around on a many-core offline run; `prepare_worker` refuses that for `db` tests.
    dbs = _worker_redis_dbs(base_db)
    db = dbs[int(worker.removeprefix("gw")) % len(dbs)]
    env[REDIS_VAR] = urlsplit(env[REDIS_VAR])._replace(path=f"/{db}").geturl()
    require_safe(env)


_worker_lock = None  # the connection that holds this worker's lock, open until it exits


def prepare_worker(worker: str, run: str) -> str:
    """Give this worker a fresh copy of the migrated base, and an empty Redis db."""
    global _worker_lock
    from sqlalchemy import text  # noqa: PLC0415
    from sqlalchemy.exc import OperationalError  # noqa: PLC0415

    name = require_safe()
    base = _base_database(name)
    if name != worker_database(base, worker):
        raise DbGuardError(f"{worker} is pointed at {name!r}, not at its own database")
    # At most this many whatever the base's Redis db is (one less if it is among them).
    if int(worker.removeprefix("gw")) >= _REDIS_DBS - 2:
        raise DbGuardError(
            f"no Redis db left for {worker}: run the `db` tests with -n {_REDIS_DBS - 2} or less"
        )
    conn = _owner_engine("postgres").connect()
    try:
        if not conn.execute(
            text("SELECT pg_try_advisory_lock(hashtextextended(:n, 0))"), {"n": name}
        ).scalar():
            raise DbGuardError(
                f"{name} is in use by another parallel pytest run on this server; wait for it"
            )
        # One worker at a time: the first of the run migrates the base, and nobody may be
        # connected to a template while it is copied.
        conn.execute(text("SELECT pg_advisory_lock(hashtextextended(:n, 0))"), {"n": _SETUP_LOCK})
        stamp = _RUN_PREFIX + run
        if not conn.execute(
            text(
                "SELECT count(*) FROM pg_database WHERE shobj_description(oid, 'pg_database') = :s"
            ),
            {"s": stamp},
        ).scalar():
            _ensure_base(base)
        _drop_worker_database(conn, name)
        role = conn.execute(text("SELECT current_user")).scalar()
        try:
            conn.execute(text(f'CREATE DATABASE "{name}" OWNER "{role}" TEMPLATE "{base}"'))
        except OperationalError as exc:
            if getattr(exc.orig, "sqlstate", None) != "55006":  # object_in_use
                raise
            raise DbGuardError(
                f"{base} cannot be copied while something is connected to it: close the other "
                "pytest run or the SQL client that has it open"
            ) from exc
        comment = stamp.replace("'", "''")
        conn.exec_driver_sql(f"COMMENT ON DATABASE \"{name}\" IS '{comment}'")
        conn.execute(text("SELECT pg_advisory_unlock(hashtextextended(:n, 0))"), {"n": _SETUP_LOCK})
    except BaseException:
        conn.invalidate()  # closes it for real: both locks go with it
        raise
    _worker_lock = conn
    _flush_test_redis()  # its ids start over with the new copy: no key of the last run may match
    return f"{name}: new copy of {base}"


def _ensure_base(base: str) -> None:
    """`ensure()` on the base, in a process whose DSNs name it: this one's name the copy."""
    env = dict(os.environ)
    _set_database(env, base)
    done = subprocess.run(
        [sys.executable, str(Path(__file__).resolve()), "ensure"],
        cwd=REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
    )
    if done.returncode != 0:
        raise DbGuardError(done.stderr.strip())


def _drop_worker_database(conn, name: str) -> None:  # noqa: ANN001 — sqlalchemy Connection
    # Same re-check as `reset()`, right before the DROP: only ever a worker's own copy.
    if not is_worker_database(name) or name == DEV_DB_NAME:
        raise DbGuardError(f"refusing to drop {name!r}: not a worker's copy")
    from sqlalchemy import text  # noqa: PLC0415

    conn.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))


def verify_live_connections() -> None:
    """The guard on the REAL connections: every sanctioned door, as the application code
    will open it, must land on the test database."""
    from uuid import uuid4  # noqa: PLC0415

    from qualify_shared.db.admin import admin_session  # noqa: PLC0415
    from qualify_shared.db.connection_purge import connection_purge_session  # noqa: PLC0415
    from qualify_shared.db.credential import credential_session  # noqa: PLC0415
    from qualify_shared.db.reels_worker import reels_worker_session  # noqa: PLC0415
    from qualify_shared.db.session import tenant_session  # noqa: PLC0415
    from sqlalchemy import text  # noqa: PLC0415

    expected = require_safe()
    probe = uuid4()
    seen = {}
    with admin_session() as s:
        seen["admin_session"] = s.execute(text("SELECT current_database()")).scalar()
    with tenant_session(probe) as s:
        seen["tenant_session"] = s.execute(text("SELECT current_database()")).scalar()
    with credential_session(probe) as s:
        seen["credential_session"] = s.execute(text("SELECT current_database()")).scalar()
    with connection_purge_session(probe) as s:
        seen["connection_purge_session"] = s.execute(text("SELECT current_database()")).scalar()
    with reels_worker_session() as s:
        seen["reels_worker_session"] = s.execute(text("SELECT current_database()")).scalar()
    wrong = {door: db for door, db in seen.items() if db != expected}
    if wrong:
        raise DbGuardError(f"sanctioned DB doors are connected to the wrong database: {wrong}")


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if args not in (["reset"], ["ensure"]):
        print("usage: python testing/testdb.py reset|ensure", file=sys.stderr)
        return 2
    apply_test_defaults()
    try:
        print(reset() if args == ["reset"] else ensure())
    except DbGuardError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
