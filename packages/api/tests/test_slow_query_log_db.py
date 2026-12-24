"""Proof for m-25398457: with the production `postgres` flags, a bound value reaches neither
the server log nor `pg_stat_statements`.

Starts its own throwaway `postgres:16` with the exact `command` of
`deploy/docker-compose.prod.yml` (the flags cannot drift from what is deployed) and talks to
it through the app's driver and `build_engine`. Skipped where there is no Docker daemon.
"""

from __future__ import annotations

import importlib.util
import os
import shutil
import subprocess
import threading
import time
import uuid
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType

import psycopg
import pytest
from psycopg import sql
from qualify_shared.db.engine import build_engine
from sqlalchemy import Engine, text
from sqlalchemy.exc import DataError, IntegrityError
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column

yaml = pytest.importorskip("yaml")

pytestmark = pytest.mark.db

REPO_ROOT = Path(__file__).resolve().parents[3]
COMMAND = yaml.safe_load(
    (REPO_ROOT / "deploy" / "docker-compose.prod.yml").read_text(encoding="utf-8")
)["services"]["postgres"]["command"]

MARKER = "MARKER-client-text-7f3a91"


class _Base(DeclarativeBase):
    pass


class _Note(_Base):
    __tablename__ = "proof_notes"

    id: Mapped[int] = mapped_column(primary_key=True)
    body: Mapped[str] = mapped_column(unique=True)


def _docker(*args: str, stdin: str | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["docker", *args], input=stdin, check=True, capture_output=True, text=True, timeout=120
    )


@dataclass
class _Server:
    name: str
    port: int

    @property
    def libpq(self) -> str:
        return f"postgresql://qualify_owner:proof@127.0.0.1:{self.port}/qualify"

    def log(self) -> str:
        result = _docker("logs", self.name)
        return result.stdout + result.stderr

    def psql_file(self, path: Path) -> str:
        args = ("exec", "-i", self.name, "psql", "-X", "-q", "-U", "qualify_owner")
        return _docker(*args, "-d", "qualify", "-f", "-", stdin=path.read_text()).stdout


def _docker_answers() -> bool:
    if shutil.which("docker") is None:
        return False
    try:
        return subprocess.run(["docker", "info"], capture_output=True, timeout=30).returncode == 0
    except subprocess.TimeoutExpired:
        return False


@pytest.fixture(scope="module")
def server() -> Iterator[_Server]:
    if not _docker_answers():
        if os.environ.get("CI"):
            pytest.fail("CI must run this proof and Docker does not answer")
        pytest.skip("needs Docker")
    name = f"qualify-slowlog-proof-{uuid.uuid4().hex[:8]}"
    try:
        _docker(
            "run", "-d", "--name", name, "-p", "127.0.0.1::5432",
            "-e", "POSTGRES_USER=qualify_owner", "-e", "POSTGRES_PASSWORD=proof",
            "-e", "POSTGRES_DB=qualify", "postgres:16", *COMMAND,
        )  # fmt: skip
        port = int(_docker("port", name, "5432/tcp").stdout.split()[0].rsplit(":", 1)[1])
        found = _Server(name, port)
        deadline = time.monotonic() + 90
        while True:
            try:
                psycopg.connect(found.libpq, connect_timeout=2).close()
                break
            except psycopg.OperationalError:
                if time.monotonic() > deadline:
                    raise
                time.sleep(0.5)
        yield found
    finally:
        subprocess.run(["docker", "rm", "-f", "-v", name], capture_output=True, timeout=60)


@pytest.fixture(scope="module")
def engine(server: _Server) -> Iterator[Engine]:
    built = build_engine(server.libpq.replace("postgresql://", "postgresql+psycopg://"))
    yield built
    built.dispose()


def _wait_for_log(server: _Server, needle: str) -> str:
    for _ in range(50):
        if needle in (log := server.log()):
            return log
        time.sleep(0.1)
    raise AssertionError(f"{needle!r} never reached the server log")


def test_the_report_says_so_before_the_extension_exists(server: _Server) -> None:
    out = server.psql_file(REPO_ROOT / "deploy" / "slow-queries.sql")
    assert "Las estadísticas de consultas todavía no están activas" in out


def test_bound_values_reach_neither_the_log_nor_the_statistics(
    server: _Server, engine: Engine
) -> None:
    with engine.begin() as conn:
        conn.execute(text("CREATE EXTENSION IF NOT EXISTS pg_stat_statements"))
        _Base.metadata.create_all(conn)
        # A trigger that sleeps makes the ORM's own INSERT a slow statement.
        conn.execute(
            text(
                "CREATE FUNCTION proof_slow() RETURNS trigger LANGUAGE plpgsql AS "
                "$$ BEGIN PERFORM pg_sleep(0.3); RETURN NEW; END $$"
            )
        )
        conn.execute(
            text(
                "CREATE TRIGGER proof_slow BEFORE INSERT ON proof_notes "
                "FOR EACH ROW EXECUTE FUNCTION proof_slow()"
            )
        )

    # Seven runs: past psycopg's prepare threshold, so server-side prepared too.
    slow = text("SELECT pg_sleep(0.26), length(:body) AS slow_bound")
    with engine.connect() as conn:
        for _ in range(7):
            conn.execute(slow, {"body": MARKER})
    with Session(engine) as session:
        session.add(_Note(body=MARKER))
        session.commit()
    # A repeated value: Postgres names it in the DETAIL line of the error.
    with pytest.raises(IntegrityError, match=MARKER):
        with Session(engine) as session:
            session.add(_Note(body=MARKER))
            session.commit()
    failing = text(
        "SELECT pg_sleep(0.3), 1 / (length(:body) - length(:body)) AS failing_bound FROM "
        "generate_series(1, 1)"
    )
    with pytest.raises(DataError, match="division by zero"):
        with engine.connect() as conn:
            conn.execute(failing, {"body": MARKER})

    log = _wait_for_log(server, "failing_bound")
    logged = [line for line in log.splitlines() if "duration:" in line]
    assert sum("pg_sleep" in line for line in logged) >= 7, "the slow SELECT is logged"
    assert any("INSERT INTO proof_notes" in line for line in logged), "the ORM insert is logged"
    assert "division by zero" in log
    assert "duplicate key value violates unique constraint" in log
    assert MARKER not in log

    with engine.connect() as conn:
        queries = conn.scalars(text("SELECT query FROM pg_stat_statements")).all()
    assert any("slow_bound" in q for q in queries)
    assert any("INSERT INTO proof_notes" in q for q in queries)
    assert not any(MARKER in q for q in queries)

    report = server.psql_file(REPO_ROOT / "deploy" / "slow-queries.sql")
    assert "slow_bound" in report and "pct_del_total" in report
    assert MARKER not in report


def _bootstrap() -> ModuleType:
    script = REPO_ROOT / "deploy" / "bootstrap_db_roles.py"
    spec = importlib.util.spec_from_file_location("bootstrap_db_roles_proof", script)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _while_roles_are_locked(server: _Server, action: Callable[[], object]) -> None:
    """Run `action` while another transaction locks the roles catalog, so that its
    `ALTER ROLE` waits well over the 250 ms of the slow-statement log."""
    with psycopg.connect(server.libpq) as blocker:
        blocker.execute("LOCK TABLE pg_catalog.pg_authid IN EXCLUSIVE MODE")
        release = threading.Timer(0.8, blocker.commit)
        release.start()
        try:
            action()
        finally:
            release.join()


def test_a_slow_password_change_is_not_written_anywhere(
    server: _Server, monkeypatch: pytest.MonkeyPatch
) -> None:
    bootstrap = _bootstrap()
    secret = "PASSWORD-from-env-prod-4c1d8e22"
    with psycopg.connect(server.libpq, autocommit=True) as conn:
        for role, env in bootstrap.ROLE_ENV_VARS.items():
            conn.execute(sql.SQL("CREATE ROLE {} LOGIN").format(sql.Identifier(role)))
            monkeypatch.setenv(env, secret)
        for env in bootstrap.OPTIONAL_ROLE_ENV_VARS.values():
            monkeypatch.delenv(env, raising=False)

    # Control: without the protection the same wait does write the password to the log.
    control = "PASSWORD-control-unprotected-91ab"
    with psycopg.connect(server.libpq, autocommit=True) as conn:
        statement = sql.SQL("ALTER ROLE qualify_app PASSWORD {}").format(sql.Literal(control))
        _while_roles_are_locked(server, lambda: conn.execute(statement))
    _wait_for_log(server, control)

    with psycopg.connect(server.libpq, autocommit=True) as conn:
        started = time.monotonic()
        _while_roles_are_locked(server, lambda: bootstrap.apply(conn))
        assert time.monotonic() - started > 0.6, "the ALTER ROLE did wait"
        # A failing one on the same session: its text stays out of the log too.
        failing = sql.SQL("ALTER ROLE no_such_role PASSWORD {}").format(sql.Literal(secret))
        with pytest.raises(psycopg.errors.UndefinedObject):
            conn.execute(failing)
    # An ordinary slow statement, from a session that does log: the log was read past here.
    with psycopg.connect(server.libpq, autocommit=True) as conn:
        conn.execute("SELECT pg_sleep(0.3) AS after_bootstrap")

    assert secret not in _wait_for_log(server, "after_bootstrap")
    with psycopg.connect(server.libpq) as conn:
        queries = [row[0] for row in conn.execute("SELECT query FROM pg_stat_statements")]
    assert not any(secret in q or control in q for q in queries)
