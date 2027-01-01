"""The test-database guardrail (`testing/testdb.py`, wired by the root conftest.py).

Pure: no Postgres, no Redis. Pins that no configuration pointing at the development
database — or at Redis db 0 — can be used by a test run, and how in-place migration
edits are told apart from new migrations.
"""

from __future__ import annotations

import importlib.util
import re
import subprocess
from pathlib import Path

import pytest
import testdb

DEV = {
    "QUALIFY_APP_DSN": "postgresql+psycopg://qualify_app:app_dev@localhost:5432/qualify",
    "QUALIFY_ADMIN_DSN": "postgresql+psycopg://qualify_admin:admin_dev@localhost:5432/qualify",
    "QUALIFY_CREDENTIAL_DSN": (
        "postgresql+psycopg://qualify_credential:credential_dev@localhost:5432/qualify"
    ),
    "QUALIFY_WEBHOOK_DSN": "postgresql+psycopg://qualify_webhook:webhook_dev@localhost:5432/qualify",
    "QUALIFY_WEBHOOK_WORKER_DSN": (
        "postgresql+psycopg://qualify_webhook_worker:webhook_worker_dev@localhost:5432/qualify"
    ),
    "QUALIFY_CREATIVE_WORKER_DSN": (
        "postgresql+psycopg://qualify_creative_worker:creative_worker_dev@localhost:5432/qualify"
    ),
    "QUALIFY_REELS_WORKER_DSN": (
        "postgresql+psycopg://qualify_reels_worker:reels_worker_dev@localhost:5432/qualify"
    ),
    "QUALIFY_CONNECTION_PURGE_DSN": (
        "postgresql+psycopg://qualify_connection_purge:connection_purge_dev@localhost:5432/qualify"
    ),
    "QUALIFY_MIGRATION_DSN": "postgresql+psycopg://qualify_owner:dev_only@localhost:5432/qualify",
    "QUALIFY_REDIS_URL": "redis://localhost:6379/0",
}


def test_the_defaults_are_the_test_database_and_redis_15() -> None:
    env: dict[str, str] = {}
    testdb.apply_test_defaults(env)
    assert testdb.guard_problems(env) == []
    assert testdb.require_safe(env) == "qualify_test"
    assert env["QUALIFY_REDIS_URL"].endswith("/15")


def test_a_variable_already_set_is_kept_and_then_judged() -> None:
    env = {"QUALIFY_APP_DSN": DEV["QUALIFY_APP_DSN"]}
    testdb.apply_test_defaults(env)
    assert env["QUALIFY_APP_DSN"] == DEV["QUALIFY_APP_DSN"]  # never silently replaced
    problems = testdb.guard_problems(env)
    assert any("QUALIFY_APP_DSN" in p and "'qualify'" in p for p in problems)


def test_the_development_configuration_is_refused_entirely() -> None:
    problems = testdb.guard_problems(DEV)
    assert len([p for p in problems if "DSN points at" in p]) == len(testdb.DSN_VARS) == 9
    assert any("Redis db 0" in p for p in problems)
    with pytest.raises(testdb.DbGuardError, match="Refusing"):
        testdb.require_safe(DEV)


@pytest.mark.parametrize(
    "database",
    ["qualify", "postgres", "qualify_testing", "test", "qualify-test", "Qualify_test", None],
)
def test_only_a_lowercase_star_test_name_is_a_test_database(database: str | None) -> None:
    assert not testdb.is_test_database(database)


def test_all_dsns_must_agree_on_one_test_database() -> None:
    env: dict[str, str] = {}
    testdb.apply_test_defaults(env)
    env["QUALIFY_ADMIN_DSN"] = env["QUALIFY_ADMIN_DSN"].replace("qualify_test", "other_test")
    assert any("disagree" in p for p in testdb.guard_problems(env))


@pytest.mark.parametrize("url", ["redis://localhost:6379/0", "redis://localhost:6379", "x"])
def test_redis_db_0_or_unknown_is_refused(url: str) -> None:
    env: dict[str, str] = {}
    testdb.apply_test_defaults(env)
    env["QUALIFY_REDIS_URL"] = url
    assert any("Redis db" in p for p in testdb.guard_problems(env))


@pytest.mark.parametrize(
    "query",
    [
        "dbname=qualify",
        "db%6Eame=qualify",
        "service=s3cr3t",
        "conninfo=dbname%3Dqualify",
        "x%3D1%20dbname=qualify",
        "sslmode=disable&host=db.example",
    ],
)
def test_a_query_key_that_could_replace_the_database_is_refused(query: str) -> None:
    env: dict[str, str] = {}
    testdb.apply_test_defaults(env)
    env["QUALIFY_APP_DSN"] += f"?{query}"
    (problem,) = testdb.guard_problems(env)
    assert problem.startswith("QUALIFY_APP_DSN ")
    assert "application_name, connect_timeout, sslmode" in problem
    # neither the DSN nor what it carries
    for leaked in ("postgresql", "app_dev", "dbname", "s3cr3t", "db.example", "host", "x=1"):
        assert leaked not in problem


def test_a_password_that_spilled_into_the_database_name_is_not_printed() -> None:
    env: dict[str, str] = {}
    testdb.apply_test_defaults(env)
    env["QUALIFY_APP_DSN"] = "postgresql+psycopg://u:pa@ss/s3cr3t@localhost:5432/qualify_test"
    problems = testdb.guard_problems(env)
    assert any(p.startswith("QUALIFY_APP_DSN ") for p in problems)
    assert any("disagree" in p for p in problems)
    for problem in problems:
        assert "not a plain database name" in problem
        assert "s3cr3t" not in problem


def test_the_query_keys_that_cannot_move_the_connection_are_accepted() -> None:
    env: dict[str, str] = {}
    testdb.apply_test_defaults(env)
    env["QUALIFY_APP_DSN"] += "?application_name=x&connect_timeout=5&sslmode=disable"
    assert testdb.guard_problems(env) == []


def test_the_allowed_query_keys_are_those_of_the_worktree_databases() -> None:
    script = Path(testdb.__file__).resolve().parents[1] / "dev" / "worktree_db.py"
    spec = importlib.util.spec_from_file_location("worktree_db_query_keys", script)
    assert spec and spec.loader
    worktree_db = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(worktree_db)
    assert testdb.SAFE_QUERY_KEYS == worktree_db.SAFE_QUERY_KEYS


@pytest.mark.parametrize(
    "url",
    [
        "redis://localhost:6379/15?db=0",  # redis-py takes the db from here
        "redis://localhost:6379/15?socket_timeout=1",
        "unix:///15",  # the socket's path: redis-py uses db 0
    ],
)
def test_a_redis_url_whose_path_does_not_decide_the_db_is_refused(url: str) -> None:
    env: dict[str, str] = {}
    testdb.apply_test_defaults(env)
    env["QUALIFY_REDIS_URL"] = url
    (problem,) = testdb.guard_problems(env)
    assert problem.startswith("QUALIFY_REDIS_URL ") and "Redis db" in problem
    assert url not in problem


def test_reset_refuses_the_development_database_before_any_connection(monkeypatch) -> None:
    for name, value in DEV.items():
        monkeypatch.setenv(name, value)

    def _no_connection(*_a, **_k):
        raise AssertionError("reset must refuse before opening any connection")

    monkeypatch.setattr(testdb, "_owner_engine", _no_connection)
    with pytest.raises(testdb.DbGuardError):
        testdb.reset()
    with pytest.raises(testdb.DbGuardError):
        testdb.ensure()


def test_the_cli_takes_no_database_name(capsys) -> None:
    assert testdb.main(["reset", "qualify"]) == 2
    assert "usage" in capsys.readouterr().err


# --- pytest-xdist: a database and a Redis db per worker ----------------------------------


def _worker_env(worker: str, **extra: str) -> dict[str, str]:
    env = dict(extra)
    testdb.apply_test_defaults(env)
    testdb.point_at_worker(worker, env)
    return env


def test_a_worker_moves_every_dsn_together_and_stays_inside_the_guard() -> None:
    env = _worker_env("gw3")
    base: dict[str, str] = {}
    testdb.apply_test_defaults(base)
    assert testdb.require_safe(env) == "qualify_gw3_test"
    for var in testdb.DSN_VARS:  # role, password and host as they were
        assert env[var] == base[var].replace("/qualify_test", "/qualify_gw3_test")


def test_no_two_workers_share_a_database_or_a_redis_db() -> None:
    envs = [_worker_env(f"gw{n}") for n in range(14)]
    assert len({env["QUALIFY_APP_DSN"] for env in envs}) == 14
    redis_dbs = {testdb._redis_db(env["QUALIFY_REDIS_URL"]) for env in envs}
    assert len(redis_dbs) == 14
    assert redis_dbs.isdisjoint({0, 15})  # the app's, and the one runs without xdist use


def test_the_redis_db_never_becomes_0_and_the_url_keeps_the_rest() -> None:
    url = "rediss://user:pw@cache:6380/3"
    for n in range(40):
        moved = _worker_env(f"gw{n}", QUALIFY_REDIS_URL=url)["QUALIFY_REDIS_URL"]
        assert testdb._redis_db(moved) not in (0, 3, None)
        assert re.fullmatch(r"rediss://user:pw@cache:6380/[0-9]+", moved)


def test_pointing_twice_at_the_same_worker_changes_nothing() -> None:
    env = _worker_env("gw0")
    again = dict(env)
    testdb.point_at_worker("gw0", again)  # a pytest started by a worker's own test
    assert again == env


def test_a_worker_of_the_development_configuration_is_refused_and_moves_nothing() -> None:
    env = dict(DEV)
    with pytest.raises(testdb.DbGuardError, match="Refusing"):
        testdb.point_at_worker("gw0", env)
    assert env == DEV


@pytest.mark.parametrize(
    ("base", "worker"),
    [
        ("qualify", "gw0"),
        ("postgres", "gw0"),
        ("qualify_test", "master"),
        ("qualify_test", 'gw0"; --'),
        ("qualify_test", ""),
        ("q" * 58 + "_test", "gw0"),  # Postgres would cut it: two workers, one database
    ],
)
def test_no_worker_name_outside_the_guard(base: str, worker: str) -> None:
    with pytest.raises(testdb.DbGuardError):
        testdb.worker_database(base, worker)


def _point_process_at(monkeypatch: pytest.MonkeyPatch, env: dict[str, str]) -> None:
    for name, value in env.items():
        monkeypatch.setenv(name, value)


class _Server:
    """The owner's connection to `postgres`: records the statements, answers the queries."""

    def __init__(self, *, lock_free: bool = True, base_ready: bool = False) -> None:
        self.lock_free, self.base_ready = lock_free, base_ready
        self.statements: list[str] = []
        self.closed = False

    def connect(self) -> _Server:
        return self

    def execute(self, statement: object, _params: object = None) -> _Server:
        self._last = str(statement)
        self.statements.append(self._last)
        return self

    exec_driver_sql = execute

    def scalar(self) -> object:
        if "pg_try_advisory_lock" in self._last:
            return self.lock_free
        return int(self.base_ready) if "count(*)" in self._last else "qualify_owner"

    def invalidate(self) -> None:
        self.closed = True

    def ran(self, verb: str) -> list[str]:
        return [s for s in self.statements if s.startswith(verb)]


@pytest.fixture
def ensured(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """`prepare_worker` without Postgres nor Redis: the bases it asked to migrate."""
    bases: list[str] = []
    monkeypatch.setattr(testdb, "_ensure_base", bases.append)
    monkeypatch.setattr(testdb, "_flush_test_redis", lambda: None)
    monkeypatch.setattr(testdb, "_worker_lock", None)
    return bases


@pytest.mark.parametrize(("worker", "base_ready"), [("gw0", False), ("gw1", True)])
def test_every_run_replaces_the_workers_copy_and_only_reads_the_base(
    monkeypatch: pytest.MonkeyPatch, ensured: list[str], worker: str, base_ready: bool
) -> None:
    _point_process_at(monkeypatch, _worker_env(worker))
    server = _Server(base_ready=base_ready)
    monkeypatch.setattr(testdb, "_owner_engine", lambda _db: server)
    testdb.prepare_worker(worker, "run1")
    name = f"qualify_{worker}_test"
    # The copy of an older run goes first: never a stale schema.
    drop = f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'
    create = f'CREATE DATABASE "{name}" OWNER "qualify_owner" TEMPLATE "qualify_test"'
    assert server.ran("DROP") == [drop]
    assert server.ran("CREATE") == [create]
    assert server.statements.index(drop) < server.statements.index(create)
    assert server.ran("COMMENT")[0].endswith("IS 'qualify-test-run:run1'")
    assert ensured == ([] if base_ready else ["qualify_test"])  # once per run
    assert not server.closed  # it holds the worker's lock


def test_a_copy_in_use_by_another_run_is_not_dropped(
    monkeypatch: pytest.MonkeyPatch, ensured: list[str]
) -> None:
    _point_process_at(monkeypatch, _worker_env("gw0"))
    server = _Server(lock_free=False)
    monkeypatch.setattr(testdb, "_owner_engine", lambda _db: server)
    with pytest.raises(testdb.DbGuardError, match="in use"):
        testdb.prepare_worker("gw0", "run1")
    assert server.ran("DROP") == server.ran("CREATE") == ensured == []
    assert server.closed


@pytest.mark.parametrize(
    ("worker", "env"),
    [
        ("gw0", DEV),
        ("gw0", dict(testdb.TEST_DEFAULTS)),  # the base itself
        ("gw1", _worker_env("gw0")),  # another worker's
        ("gw14", _worker_env("gw14")),  # its Redis db would be another worker's
    ],
    ids=["dev", "base", "another-worker", "too-many-workers"],
)
def test_a_worker_refuses_any_database_but_its_own_before_connecting(
    monkeypatch: pytest.MonkeyPatch, worker: str, env: dict[str, str]
) -> None:
    _point_process_at(monkeypatch, env)

    def _no_connection(*_a: object, **_k: object) -> None:
        raise AssertionError("it must refuse before opening any connection")

    monkeypatch.setattr(testdb, "_owner_engine", _no_connection)
    with pytest.raises(testdb.DbGuardError):
        testdb.prepare_worker(worker, "run1")


@pytest.mark.parametrize(
    "name", ["qualify", "postgres", "qualify_test", "other_test", "qualify_gw0", "gw0_test"]
)
def test_only_a_workers_copy_is_dropped(name: str) -> None:
    server = _Server()
    with pytest.raises(testdb.DbGuardError, match="refusing to drop"):
        testdb._drop_worker_database(server, name)
    assert server.statements == []


def test_the_base_is_migrated_by_a_process_that_names_it(monkeypatch: pytest.MonkeyPatch) -> None:
    _point_process_at(monkeypatch, _worker_env("gw2"))
    seen: dict[str, str] = {}

    def _run(command: list[str], *, env: dict[str, str], **_k: object) -> object:
        assert command[-1] == "ensure"  # never `reset`
        seen.update(env)
        return subprocess.CompletedProcess(command, 1, "", "modified in place\n")

    monkeypatch.setattr(testdb.subprocess, "run", _run)
    with pytest.raises(testdb.DbGuardError, match="modified in place"):
        testdb._ensure_base("qualify_test")
    assert testdb.require_safe(seen) == "qualify_test"
    assert testdb.require_safe() == "qualify_gw2_test"


# --- migration fingerprint ---------------------------------------------------------------


def test_an_in_place_edit_is_told_apart_from_a_new_migration() -> None:
    stored = {"versions/0001.py": "a", "versions/0002.py": "b", "env.py": "e"}
    added = {**stored, "versions/0003.py": "c"}
    edited = {**stored, "versions/0002.py": "B"}
    removed = {"versions/0001.py": "a", "env.py": "e"}

    assert testdb.diff_migrations(stored, added) == testdb.MigrationDiff(
        (), (), ("versions/0003.py",)
    )
    assert testdb.diff_migrations(stored, edited).changed == ("versions/0002.py",)
    assert testdb.diff_migrations(stored, removed).removed == ("versions/0002.py",)


def test_hashes_ignore_line_endings(tmp_path: Path) -> None:
    for sub, newline in (("crlf", b"\r\n"), ("lf", b"\n")):
        root = tmp_path / sub
        (root / "versions").mkdir(parents=True)
        (root / "versions" / "0001.py").write_bytes(b"x = 1" + newline + b"y = 2" + newline)
        (root / "env.py").write_bytes(b"env" + newline)
    assert testdb.migration_hashes(tmp_path / "crlf") == testdb.migration_hashes(tmp_path / "lf")


def test_the_real_migrations_are_all_fingerprinted() -> None:
    hashes = testdb.migration_hashes()
    assert "env.py" in hashes
    assert any(name.startswith("versions/0001") for name in hashes)
