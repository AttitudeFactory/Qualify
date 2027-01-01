"""`dev/worktree_db.py` (m-25398473) with a fake `git`, `uv` and venv python: no Postgres.

The real databases are exercised in `test_worktree_db_db.py`.
"""

from __future__ import annotations

import ast
import importlib.util
import json
import os
import shutil
import subprocess
import sys
from contextlib import nullcontext
from pathlib import Path
from types import ModuleType

import psycopg
import pytest
import redis

ROOT = Path(__file__).resolve().parents[3]
SCRIPT = ROOT / "dev" / "worktree_db.py"

posix = pytest.mark.skipif(sys.platform == "win32", reason="shebang fakes")

#: `git` answers only `rev-parse --git-common-dir`; `uv` and the venv python record the call.
FAKE_GIT = """#!{python}
import os
print(os.environ["FAKE_GIT_COMMON"])
"""
FAKE_TOOL = """#!{python}
import json, os, sys
with open(os.environ["FAKE_LOG"], "a") as log:
    wanted = ("QUALIFY_", "UV_", "PYTHONPATH", "PATH")
    seen = {{k: v for k, v in os.environ.items() if k.startswith(wanted)}}
    log.write(json.dumps([os.path.basename(sys.argv[0]), sys.argv[1:], seen]) + "\\n")
"""


@pytest.fixture(scope="module")
def module() -> ModuleType:
    spec = importlib.util.spec_from_file_location("worktree_db", SCRIPT)
    assert spec and spec.loader
    loaded = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(loaded)
    return loaded


def test_the_name_tells_worktrees_apart_and_fits_postgres(module: ModuleType) -> None:
    long = Path("/tmp/a") / ("Rama Ñ-larga." * 10)
    one = module.database_name(long, "qualify")
    two = module.database_name(Path("/tmp/b") / long.name, "qualify")

    assert one != two
    assert one.startswith("qualify_wt_rama_")
    assert set(one) <= set("abcdefghijklmnopqrstuvwxyz0123456789_")
    # Room for the `_new` suffix: Postgres cuts a longer identifier without saying so.
    assert len(one + "_new") <= 63


def test_the_prefix_can_be_replaced_and_is_checked(
    module: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("QUALIFY_LOCAL_DB_PREFIX", "mine_1")
    assert module.database_name(Path("/tmp/rama")).startswith("mine_1_wt_rama_")

    monkeypatch.setenv("QUALIFY_LOCAL_DB_PREFIX", 'x"; DROP')
    with pytest.raises(module.Refusal):
        module.database_name(Path("/tmp/rama"))


def test_the_nine_dsns_name_the_database(module: ModuleType) -> None:
    dsns = module.dsns("qualify_wt_x_0")

    assert len(dsns) == 9
    assert all(dsn.endswith("@localhost:5432/qualify_wt_x_0") for dsn in dsns.values())


def test_any_dsn_in_the_shell_wins(module: ModuleType) -> None:
    assert not module.shell_sets_dsn({"QUALIFY_REDIS_URL": "redis://x"})
    assert module.shell_sets_dsn({"QUALIFY_REELS_WORKER_DSN": ""})


LOCAL_DSN = "postgresql+psycopg://u:p@localhost:5432/x"


@pytest.fixture
def no_libpq_redirect(monkeypatch: pytest.MonkeyPatch) -> None:
    """The developer's own terminal must not be the reason for a refusal."""
    for name in ("PGHOSTADDR", "PGSERVICE"):
        monkeypatch.delenv(name, raising=False)


@pytest.mark.usefixtures("no_libpq_redirect")
@pytest.mark.parametrize(
    "dsn",
    [
        "postgresql+psycopg://u:p@db.example.com:5432/x",
        f"{LOCAL_DSN}#?host=db.example",
        "postgresql+psycopg://localhost?@db.example/x",
        "postgresql+psycopg://u:p@localhost:5432,db.example:5432/x",
        "postgresql+psycopg://u:p@localho\u017ft:5432/x",  # long s, not `localhost`
    ],
)
def test_a_dsn_that_can_reach_another_server_is_refused(module: ModuleType, dsn: str) -> None:
    with pytest.raises(module.Refusal) as refusal:
        module.require_local(dsn)
    assert str(refusal.value) == "Solo trabajo con un Postgres de esta máquina."


@pytest.mark.usefixtures("no_libpq_redirect")
@pytest.mark.parametrize(
    "query",
    [
        "host=db.example",
        "hostaddr=203.0.113.9",
        "%68ost=db.example",
        "sslmode=disable&host=db.example",
        "service=production",
        "conninfo=hostaddr%3D203.0.113.9",
        "dsn=hostaddr%3D203.0.113.9",
        "x%3D1%20host=db.example",
        "gssencmode=disable",
    ],
)
def test_a_query_key_outside_the_list_is_refused(module: ModuleType, query: str) -> None:
    with pytest.raises(module.Refusal) as refusal:
        module.require_local(f"{LOCAL_DSN}?{query}")
    assert str(refusal.value) == (
        "Solo trabajo con un Postgres de esta máquina. Después de «?», el DSN solo puede "
        "llevar: application_name, connect_timeout, sslmode."
    )


@pytest.mark.usefixtures("no_libpq_redirect")
@pytest.mark.parametrize(
    ("variable", "value"),
    [("PGHOSTADDR", "10.0.0.2"), ("PGSERVICE", "production"), ("PGSERVICE", "")],
)
def test_a_terminal_that_redirects_libpq_is_refused_by_name(
    module: ModuleType, monkeypatch: pytest.MonkeyPatch, variable: str, value: str
) -> None:
    monkeypatch.setenv(variable, value)
    with pytest.raises(module.Refusal, match=f"Quita la variable {variable}"):
        module.require_local(LOCAL_DSN)


@pytest.mark.usefixtures("no_libpq_redirect")
@pytest.mark.parametrize(
    "dsn",
    [
        LOCAL_DSN,
        "postgresql+psycopg://u:p@127.0.0.1:5432/x",
        "postgresql+psycopg://u:p@[::1]:5432/x",
        "postgresql+psycopg://u:p@LOCALHOST:5432/x",
        "postgresql+psycopg://u:p@localhost/x",
        "postgresql+psycopg://u:p%40%23%3F%2F@localhost:5432/x",
        f"{LOCAL_DSN}?sslmode=disable&connect_timeout=5",
        f"{LOCAL_DSN}?application_name=x",
    ],
)
def test_a_local_dsn_passes(module: ModuleType, dsn: str) -> None:
    module.require_local(dsn)


@pytest.mark.parametrize(
    "script",
    [
        "dev/worktree_db.py",
        "dev/local-app.py",
        "dev/clean-databases.py",
        "testing/testdb.py",
    ],
)
def test_what_runs_outside_the_venv_loads_on_the_old_system_python(script: str) -> None:
    ast.parse((ROOT / script).read_text(encoding="utf-8"), feature_version=(3, 9))


def test_a_postgres_error_is_a_message_without_the_dsn(
    module: ModuleType, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    def fail(*_: object) -> int:
        raise psycopg.errors.InsufficientPrivilege(
            "denied for postgresql+psycopg://qualify_owner:dev_only@localhost:5432/x"
        )

    monkeypatch.setattr(module, "_dispatch", fail)

    assert module.main(["migrate"]) == 1
    printed = capfd.readouterr().out
    assert "denied for" in printed
    assert "dev_only" not in printed


def test_a_server_that_is_off_names_the_main_checkout(
    module: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(*_: object, **__: object) -> None:
        raise psycopg.OperationalError("connection refused")

    monkeypatch.setattr(psycopg, "connect", refuse)

    with pytest.raises(module.Refusal) as refusal:
        module._connect("postgres")

    message = str(refusal.value)
    assert f"en la carpeta principal: {module.main_checkout()}" in message
    assert "connection refused" in message


def test_an_empty_worktree_venv_is_skipped_for_every_tool(
    module: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    scripts = Path(".venv", "Scripts" if module.WINDOWS else "bin")
    suffix = ".exe" if module.WINDOWS else ""
    worktree, main = tmp_path / "rama", tmp_path / "Qualify"
    for root, tools in ((worktree, ["python"]), (main, ["python", "reflex"])):
        (root / scripts).mkdir(parents=True)
        for tool in tools:
            (root / scripts / f"{tool}{suffix}").touch()
    monkeypatch.setattr(module, "ROOT", worktree)
    monkeypatch.setattr(module, "main_checkout", lambda: main)

    for tool in ("python", "reflex"):
        assert module.venv_tool(tool) == str(main / scripts / tool)


# -- the recipes, through the script -------------------------------------------------------


def _executable(path: Path, body: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body.format(python=sys.executable), encoding="utf-8")
    path.chmod(0o755)


class Checkouts:
    def __init__(self, tmp_path: Path) -> None:
        self.tmp_path = tmp_path
        self.log = tmp_path / "calls.log"
        _executable(tmp_path / "bin" / "git", FAKE_GIT)
        _executable(tmp_path / "bin" / "uv", FAKE_TOOL)
        self.main = self._checkout("Qualify")
        _executable(self.main / ".venv" / "bin" / "python", FAKE_TOOL)
        _executable(self.main / ".venv" / "bin" / "reflex", FAKE_TOOL)  # what makes it usable
        self.worktree = self._checkout("rama")

    def _checkout(self, name: str) -> Path:
        root = self.tmp_path / name
        for relative in ("dev/worktree_db.py", "dev/safe.env", "testing/testdb.py"):
            (root / relative).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(ROOT / relative, root / relative)
        return root

    def run(self, root: Path, *args: str, **env: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, str(root / "dev" / "worktree_db.py"), *args],
            env={
                "PATH": f"{self.tmp_path / 'bin'}{os.pathsep}/bin{os.pathsep}/usr/bin",
                "FAKE_GIT_COMMON": str(self.main / ".git"),
                "FAKE_LOG": str(self.log),
                "PYTHONIOENCODING": "utf-8",
                **env,
            },
            capture_output=True,
            text=True,
            timeout=60,
        )

    def calls(self) -> list[list]:
        if not self.log.exists():
            return []
        return [json.loads(line) for line in self.log.read_text(encoding="utf-8").splitlines()]


@pytest.fixture
def checkouts(tmp_path: Path) -> Checkouts:
    return Checkouts(tmp_path)


@posix
@pytest.mark.parametrize(
    ("command", "uv"),
    [
        ("migrate", ["run", "alembic", "upgrade", "head"]),
        ("seed", ["run", "python", "-m", "qualify_api.seed"]),
        ("migrate-down", ["run", "alembic", "downgrade", "base"]),
    ],
)
def test_the_main_checkout_keeps_its_commands(
    checkouts: Checkouts, command: str, uv: list[str]
) -> None:
    result = checkouts.run(checkouts.main, command)

    assert result.returncode == 0, result.stdout + result.stderr
    assert [call[:2] for call in checkouts.calls()] == [["uv", uv]]


@posix
@pytest.mark.parametrize("command", ["migrate", "seed"])
def test_a_worktree_goes_to_the_venv_python_never_to_uv(checkouts: Checkouts, command: str) -> None:
    result = checkouts.run(checkouts.worktree, command)

    assert result.returncode == 0, result.stdout + result.stderr
    [(tool, args, _)] = checkouts.calls()
    assert tool == "python"
    assert args[1:] == ["--in-venv", command]
    assert not (checkouts.worktree / ".venv").exists()


def _dsn(name: str) -> str:
    return f"postgresql+psycopg://qualify_owner:secret-{name}@localhost:5432/mine"


@posix
@pytest.mark.parametrize(
    ("command", "module_args", "needed"),
    [
        ("migrate", ["-m", "alembic", "upgrade", "head"], ["QUALIFY_MIGRATION_DSN"]),
        ("seed", ["-m", "qualify_api.seed"], ["QUALIFY_ADMIN_DSN", "QUALIFY_APP_DSN"]),
        ("migrate-down", ["-m", "alembic", "downgrade", "base"], ["QUALIFY_MIGRATION_DSN"]),
    ],
)
def test_a_worktree_with_the_dsns_of_the_step_runs_on_them_with_its_own_code(
    checkouts: Checkouts, command: str, module_args: list[str], needed: list[str]
) -> None:
    mine = {name: _dsn(name) for name in needed}

    result = checkouts.run(checkouts.worktree, command, **mine)

    assert result.returncode == 0, result.stdout + result.stderr
    [(tool, args, env)] = checkouts.calls()
    assert (tool, args) == ("python", module_args)
    assert {name: env[name] for name in needed} == mine
    assert env["PYTHONPATH"].split(os.pathsep)[0] == str(checkouts.worktree)


@posix
@pytest.mark.parametrize(
    ("args", "given", "missing"),
    [
        (["migrate"], "QUALIFY_APP_DSN", ["QUALIFY_MIGRATION_DSN"]),
        (["migrate-down"], "QUALIFY_APP_DSN", ["QUALIFY_MIGRATION_DSN"]),
        (["seed"], "QUALIFY_MIGRATION_DSN", ["QUALIFY_ADMIN_DSN", "QUALIFY_APP_DSN"]),
        (["seed"], "QUALIFY_ADMIN_DSN", ["QUALIFY_APP_DSN"]),
        (["worktree-db", "--", "true"], "QUALIFY_APP_DSN", ["QUALIFY_REELS_WORKER_DSN"]),
    ],
)
def test_a_partial_set_of_dsns_runs_nothing(
    checkouts: Checkouts, args: list[str], given: str, missing: list[str]
) -> None:
    result = checkouts.run(checkouts.worktree, *args, **{given: _dsn(given)})

    assert result.returncode == 1, result.stdout + result.stderr
    assert all(name in result.stdout for name in missing)
    assert "secret-" not in result.stdout + result.stderr
    assert checkouts.calls() == []


@posix
def test_migrate_down_is_refused_in_a_worktree(checkouts: Checkouts) -> None:
    result = checkouts.run(checkouts.worktree, "migrate-down")

    assert result.returncode == 1
    assert "just worktree-db --recrear" in result.stdout
    assert checkouts.calls() == []


@posix
@pytest.mark.parametrize("database", ["qualify_wt_rama_00000000", "qualify_template"])
@pytest.mark.parametrize("folder", ["main", "worktree"])
def test_migrate_down_is_refused_on_a_worktree_database_from_any_folder(
    checkouts: Checkouts, database: str, folder: str
) -> None:
    dsn = f"postgresql+psycopg://qualify_owner:dev_only@localhost:5432/{database}"

    result = checkouts.run(getattr(checkouts, folder), "migrate-down", QUALIFY_MIGRATION_DSN=dsn)

    assert result.returncode == 1
    assert checkouts.calls() == []


@posix
@pytest.mark.parametrize("args", [(), ("--recrear",), ("--", "true")])
def test_worktree_db_does_nothing_in_the_main_checkout(
    checkouts: Checkouts, args: tuple[str, ...]
) -> None:
    result = checkouts.run(checkouts.main, "worktree-db", *args)

    assert "`qualify`" in result.stdout
    assert checkouts.calls() == []


@posix
def test_worktree_db_with_a_shell_dsn_creates_nothing(checkouts: Checkouts) -> None:
    mine = "postgresql+psycopg://qualify_app:app_dev@localhost:5432/mine"

    plain = checkouts.run(checkouts.worktree, "worktree-db", QUALIFY_APP_DSN=mine)
    recreate = checkouts.run(checkouts.worktree, "worktree-db", "--recrear", QUALIFY_APP_DSN=mine)

    assert plain.returncode == 0 and "QUALIFY_*_DSN" in plain.stdout
    assert "No creé ni borré nada." in plain.stdout
    assert "cut -d= -f1" in plain.stdout
    assert recreate.returncode == 1
    assert checkouts.calls() == []


@posix
def test_a_command_with_the_dsns_in_the_shell_gets_the_same_tools(
    checkouts: Checkouts, module: ModuleType
) -> None:
    mine = module.dsns("mine")

    result = checkouts.run(checkouts.worktree, "worktree-db", "--", "uv", "run", "x", **mine)

    assert result.returncode == 0, result.stdout + result.stderr
    [(tool, args, env)] = checkouts.calls()
    venv = checkouts.main / ".venv"
    assert (tool, args) == ("uv", ["run", "x"])
    assert env["UV_NO_SYNC"] == "1"
    assert env["UV_PROJECT_ENVIRONMENT"] == str(venv)
    assert env["PATH"].split(os.pathsep)[0] == str(venv / "bin")
    assert env["PYTHONPATH"].split(os.pathsep)[0] == str(checkouts.worktree)
    assert {name: env[name] for name in mine} == mine


def test_the_recipes_go_through_the_script() -> None:
    justfile = (ROOT / "justfile").read_text(encoding="utf-8")

    for recipe, command in [
        ("migrate:", "dev/worktree_db.py migrate\n"),
        ("seed:", "dev/worktree_db.py seed\n"),
        ("migrate-down:", "dev/worktree_db.py migrate-down\n"),
        ("worktree-db *args:", 'dev/worktree_db.py worktree-db "$@"\n'),
    ]:
        body = justfile.split(f"\n{recipe}\n", 1)[1].split("\n\n", 1)[0] + "\n"
        assert command in body, recipe


# -- Redis (m-25398483): a fake server, so no test depends on how many databases it has ------


class FakeRedis:
    def __init__(self, databases: int = 128, busy: tuple[int, ...] = ()) -> None:
        self.databases, self.busy = databases, busy

    def config_get(self, name: str) -> dict[str, str]:
        return {name: str(self.databases)}

    def info(self, section: str) -> dict[str, dict]:
        return {f"db{number}": {"keys": 1} for number in self.busy}


def _registry(
    module: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    server: FakeRedis,
    comments: dict[str, dict],
) -> None:
    monkeypatch.delenv("QUALIFY_REDIS_URL", raising=False)
    monkeypatch.delenv("QUALIFY_LOCAL_REDIS_URL", raising=False)
    monkeypatch.setattr(module, "_redis", lambda number=0: server)
    monkeypatch.setattr(module, "_worktree_comments", lambda _: comments)
    monkeypatch.setattr(
        module, "_annotate", lambda _, name, **changes: comments[name].update(changes)
    )


def test_each_worktree_gets_a_redis_number_that_nobody_has_nor_holds_keys(
    module: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    comments: dict[str, dict] = {"one": {"redis": 16}, "two": {}, "three": {}}
    _registry(module, monkeypatch, FakeRedis(busy=(0, 15, 17)), comments)

    assert module._redis_for_command(None, "two") == "redis://localhost:6379/18"
    assert module._redis_for_command(None, "three") == "redis://localhost:6379/19"
    # Its own number stays, keys or not.
    assert module._redis_for_command(None, "one") == "redis://localhost:6379/16"
    assert comments["two"] == {"redis": 18}


def test_no_free_redis_number_points_to_the_cleanup(
    module: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    comments: dict[str, dict] = {"one": {"redis": 16}, "two": {}}
    _registry(module, monkeypatch, FakeRedis(databases=17), comments)

    with pytest.raises(module.Refusal, match="just limpiar-bases"):
        module._redis_for_command(None, "two")


def test_a_redis_with_16_databases_warns_and_keeps_db_0(
    module: ModuleType, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    comments: dict[str, dict] = {"one": {}}
    _registry(module, monkeypatch, FakeRedis(databases=16), comments)

    assert module._redis_for_command(None, "one") == "redis://localhost:6379/0"
    assert comments == {"one": {}}
    printed = capfd.readouterr().out
    assert "Redis todavía no tiene una base para cada worktree" in printed
    assert str(module.main_checkout()) in printed


def test_a_redis_url_of_the_shell_wins(module: ModuleType, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("QUALIFY_REDIS_URL", "")
    monkeypatch.setattr(module, "_redis", lambda number=0: pytest.fail("Redis was touched"))

    assert module._redis_for_command(None, "one") is None


@pytest.mark.parametrize(
    "url", ["redis://cache.example.com:6379", "rediss://localhost:6379", "unix:///tmp/r.sock"]
)
def test_only_a_local_redis_is_touched(
    module: ModuleType, monkeypatch: pytest.MonkeyPatch, url: str
) -> None:
    monkeypatch.setenv("QUALIFY_LOCAL_REDIS_URL", url)

    with pytest.raises(module.Refusal):
        module.redis_url(16)


def test_a_redis_that_is_off_names_the_main_checkout(
    module: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("QUALIFY_LOCAL_REDIS_URL", "redis://localhost:1")

    with pytest.raises(module.Refusal) as refusal:
        module._redis()

    assert f"en la carpeta principal: {module.main_checkout()}" in str(refusal.value)
    assert "redis://" not in str(refusal.value)


def test_writing_the_comment_keeps_the_other_keys(
    module: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    stored = {"worktree": "/w", "redis": 16, "pending": {}}
    written: list[dict] = []
    monkeypatch.setattr(module, "_read_comment", lambda *_: dict(stored))
    monkeypatch.setattr(module, "_comment", lambda _, __, content: written.append(content))

    module._annotate(None, "x", used="now", pending=None)

    assert written == [{"worktree": "/w", "redis": 16, "used": "now"}]


class FlushServer(FakeRedis):
    """Also who is connected, and what got emptied."""

    def __init__(self, *, connected: tuple[int, ...] = (), broken: bool = False) -> None:
        super().__init__(databases=64)
        self.connected, self.broken, self.flushed = connected, broken, []

    def client_list(self) -> list[dict[str, str]]:
        return [{"db": str(number)} for number in self.connected]

    def of(self, number: int) -> object:
        server = self

        class One:
            def flushdb(self) -> None:
                if server.broken:
                    raise redis.ConnectionError("gone")
                server.flushed.append(number)

        return One()


def _flushing(
    module: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    server: FlushServer,
    comments: dict[str, dict],
) -> None:
    monkeypatch.setattr(module, "_redis", lambda number=0: server.of(number) if number else server)
    monkeypatch.setattr(module, "_worktree_comments", lambda _: comments)


@pytest.mark.parametrize(
    ("number", "comments", "connected", "outcome"),
    [
        (20, {}, (), "emptied"),
        (20, {"mine": {"redis": 20}}, (), "emptied"),
        (20, {"other": {"redis": 20}}, (), "noted"),
        (20, {}, (20,), "connected"),
        (64, {}, (), "absent"),
        (15, {}, (), "absent"),
        (0, {}, (), "absent"),
    ],
)
def test_a_redis_number_is_emptied_only_when_nobody_else_has_it(
    module: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    number: int,
    comments: dict[str, dict],
    connected: tuple[int, ...],
    outcome: str,
) -> None:
    server = FlushServer(connected=connected)
    _flushing(module, monkeypatch, server, comments)

    assert module.empty_redis(None, server, "mine", number) == outcome
    assert server.flushed == ([number] if outcome == "emptied" else [])


def test_a_redis_that_fails_while_emptying_is_reported_not_raised(
    module: ModuleType, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    server = FlushServer(broken=True)
    _flushing(module, monkeypatch, server, {})

    assert module.empty_redis(None, server, "mine", 20) == "failed"
    assert "No vacié el Redis 20" in capfd.readouterr().out


@pytest.mark.parametrize(
    ("comments", "connected", "kept", "flushed"),
    [
        ({}, (), 20, [20]),
        ({"other": {"redis": 20}}, (), None, []),
        ({}, (20,), 20, []),
    ],
)
def test_recreating_keeps_the_number_only_while_it_is_its_own(
    module: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    comments: dict[str, dict],
    connected: tuple[int, ...],
    kept: int | None,
    flushed: list[int],
) -> None:
    server = FlushServer(connected=connected)
    _flushing(module, monkeypatch, server, comments)
    written: dict[str, object] = {}
    exists = iter([True, False])
    monkeypatch.setattr(module, "_server_lock", lambda: nullcontext())
    monkeypatch.setattr(module, "_exists", lambda *_: next(exists))
    monkeypatch.setattr(module, "_read_comment", lambda *_: {"redis": 20})
    monkeypatch.setattr(module, "_drop_own", lambda *_: None)
    monkeypatch.setattr(module, "_create", lambda *_: None)
    monkeypatch.setattr(module, "_annotate", lambda _, __, **changes: written.update(changes))

    module.ensure(recreate=True)

    assert server.flushed == flushed
    assert written.get("redis") == kept
    # Every run notes which copy of the repo the database belongs to.
    assert written["checkout"] == str(module.main_checkout())


def test_the_local_compose_gives_every_worktree_a_redis_database() -> None:
    compose = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")

    assert '["redis-server", "--databases", "128"]' in compose
