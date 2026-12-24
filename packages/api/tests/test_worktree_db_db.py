"""`dev/worktree_db.py` (m-25398473) against the real Postgres, from a throwaway repository.

The repository is a copy of this checkout's code with its own `main` and worktrees. Every
database carries a random prefix and is dropped at the end; `qualify` is never named.
The template is built once for the module: a full migration is slow.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlsplit

import psycopg
import pytest
import redis
from alembic.config import Config
from alembic.script import ScriptDirectory

ROOT = Path(__file__).resolve().parents[3]

pytestmark = [
    pytest.mark.db,
    pytest.mark.skipif(sys.platform == "win32", reason="symlinked venv; Windows is untested"),
]


class Repo:
    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self.main = folder / "main"
        self.prefix = f"qwt_{uuid.uuid4().hex[:8]}"
        # The server of this test run: CI's owner password is not the local one.
        owner = urlsplit(os.environ["QUALIFY_MIGRATION_DSN"])
        assert owner.hostname in ("localhost", "127.0.0.1")
        self.server = f"postgresql://{owner.netloc}"
        self._copy(owner.netloc)
        self.git("init", "-q", "-b", "main")
        self.commit("base")
        self.git("update-ref", "refs/remotes/origin/main", "main")
        (self.main / ".venv").symlink_to(sys.prefix)

    def _copy(self, netloc: str) -> None:
        skip = shutil.ignore_patterns("__pycache__", "*.egg-info")
        for source in [ROOT / "migrations", *ROOT.glob("packages/*/src")]:
            shutil.copytree(source, self.main / source.relative_to(ROOT), ignore=skip)
        for relative in (
            "alembic.ini",
            "dev/worktree_db.py",
            "dev/clean-databases.py",
            "dev/safe.env",
            "testing/testdb.py",
        ):
            (self.main / relative).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(ROOT / relative, self.main / relative)
        testdb = self.main / "testing" / "testdb.py"
        address = netloc.rpartition("@")[2]
        password = netloc.rpartition("@")[0].partition(":")[2]
        text = testdb.read_text(encoding="utf-8")
        text = text.replace("qualify_owner:dev_only", f"qualify_owner:{password}")
        testdb.write_text(text.replace("localhost:5432", address), encoding="utf-8")
        (self.main / ".gitignore").write_text(".venv\n__pycache__/\n", encoding="utf-8")

    def git(self, *args: str, cwd: Path | None = None) -> None:
        identity = ["-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false"]
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        subprocess.run(
            ["git", *identity, *args], cwd=cwd or self.main, env=env, check=True, timeout=60
        )

    def commit(self, message: str) -> None:
        self.git("add", "-A")
        self.git("commit", "-q", "-m", message)

    def worktree(self, name: str) -> Path:
        path = self.folder / name
        self.git("worktree", "add", "-q", "-b", name, str(path), "main")
        return path

    def env(self, **extra: str) -> dict[str, str]:
        """A shell with no DSN, on this run's prefix."""
        env = {
            name: value
            for name, value in os.environ.items()
            if not (name.startswith(("QUALIFY_", "GIT_")) or name == "PYTHONPATH")
        }
        env["QUALIFY_LOCAL_DB_PREFIX"] = self.prefix
        return {**env, **extra}

    def start(
        self, tree: Path, *args: str, command: str = "worktree-db", **env: str
    ) -> subprocess.Popen[str]:
        """`just <command>` in `tree`."""
        return subprocess.Popen(
            [sys.executable, str(tree / "dev" / "worktree_db.py"), command, *args],
            env=self.env(**env),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )

    def run(
        self, tree: Path, *args: str, command: str = "worktree-db", **env: str
    ) -> tuple[int, str]:
        process = self.start(tree, *args, command=command, **env)
        output, _ = process.communicate(timeout=600)
        return process.returncode, output

    def cleanup(self, *args: str, answer: str | None = None, **env: str) -> tuple[int, str]:
        """`just limpiar-bases` in the main checkout; `answer` is typed on a terminal."""
        command = [sys.executable, str(self.main / "dev" / "clean-databases.py"), *args]
        options: dict = {"env": self.env(**env), "text": True, "timeout": 600}
        options |= {"stdout": subprocess.PIPE, "stderr": subprocess.STDOUT}
        if answer is None:
            result = subprocess.run(command, stdin=subprocess.DEVNULL, **options)
        else:
            import pty

            master, terminal = pty.openpty()
            try:
                os.write(master, f"{answer}\n".encode())
                result = subprocess.run(command, stdin=terminal, **options)
            finally:
                os.close(master)
                os.close(terminal)
        return result.returncode, result.stdout

    def database(self, tree: Path) -> str:
        code, output = self.run(tree)
        assert code == 0, output
        lead = "Base de este worktree lista, con las migraciones al día: "
        return output.rsplit(lead, 1)[1].strip()

    def publish_main(self, message: str) -> None:
        self.commit(message)
        self.git("update-ref", "refs/remotes/origin/main", "main")

    def comment(self, database: str) -> dict:
        return json.loads(self.databases()[database][1] or "")

    def databases(self) -> dict[str, tuple[bool, str | None]]:
        """Ours only: name -> (accepts connections, comment)."""
        rows = self.sql(
            "postgres",
            "SELECT datname, datallowconn, shobj_description(oid, 'pg_database') FROM pg_database",
        )
        return {row[0]: (row[1], row[2]) for row in rows if row[0].startswith(self.prefix)}

    def sql(self, database: str, query: str) -> list[tuple]:
        with psycopg.connect(f"{self.server}/{database}", autocommit=True) as connection:
            cursor = connection.execute(query)
            return cursor.fetchall() if cursor.description else []

    def revisions(self, database: str) -> list[str]:
        return [row[0] for row in self.sql(database, "SELECT version_num FROM alembic_version")]

    def has_table(self, database: str, table: str) -> bool:
        return self.sql(database, f"SELECT to_regclass('{table}')")[0][0] is not None


def _head(tree: Path) -> str:
    [head] = ScriptDirectory.from_config(Config(str(tree / "alembic.ini"))).get_heads()
    return head


def _migration(tree: Path, revision: str, statement: str, label: str = "test") -> Path:
    path = tree / "migrations" / "postgres" / "versions" / f"{revision}_{label}.py"
    path.write_text(
        "from alembic import op\n"
        f"revision = {revision!r}\ndown_revision = {_head(tree)!r}\n"
        "branch_labels = depends_on = None\n"
        f"def upgrade() -> None:\n    op.execute({statement!r})\n"
        "def downgrade() -> None:\n    pass\n",
        encoding="utf-8",
    )
    return path


@pytest.fixture(scope="module")
def repo(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Repo]:
    repo = Repo(tmp_path_factory.mktemp("worktrees"))
    try:
        yield repo
    finally:
        for name in repo.databases():
            repo.sql("postgres", f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')


def test_two_worktrees_starting_together_each_get_their_own_database(repo: Repo) -> None:
    one, two = repo.worktree("one"), repo.worktree("two")
    _migration(one, "9001", "CREATE TABLE only_one (id int)")
    _migration(two, "9002", "CREATE TABLE only_two (id int)")

    started = [repo.start(one), repo.start(two)]
    outputs = [process.communicate(timeout=600)[0] for process in started]

    assert [process.returncode for process in started] == [0, 0], outputs
    first, second = repo.database(one), repo.database(two)
    assert repo.revisions(first) == ["9001"]
    assert repo.revisions(second) == ["9002"]
    assert repo.has_table(first, "only_one") and not repo.has_table(first, "only_two")
    repo.sql(
        first,
        "INSERT INTO tenants (id, name, country, timezone, currency) "
        f"VALUES ('{uuid.uuid4()}', 'Solo aqui', 'CO', 'America/Bogota', 'COP')",
    )
    count = "SELECT count(*) FROM tenants WHERE name = 'Solo aqui'"
    assert repo.sql(first, count) == [(1,)]
    assert repo.sql(second, count) == [(0,)]

    databases = repo.databases()
    assert set(databases) == {f"{repo.prefix}_template", first, second}
    assert databases[f"{repo.prefix}_template"][0] is False
    comment = repo.comment(first)
    assert comment["worktree"] == str(one.resolve())
    assert comment["checkout"] == str(repo.main.resolve())
    assert "versions/9001_test.py" in comment["hashes"]


def test_a_failed_migration_of_the_branch_leaves_no_database(repo: Repo) -> None:
    broken = repo.worktree("broken")
    _migration(broken, "9003", "SELECT * FROM no_such_table")
    before = set(repo.databases()) | {f"{repo.prefix}_template"}

    code, output = repo.run(broken)

    assert code == 1, output
    assert "no_such_table" in output
    assert set(repo.databases()) == before
    assert repo.databases()[f"{repo.prefix}_template"][0] is False


def test_an_unknown_revision_is_refused_until_asked_to_recreate(repo: Repo) -> None:
    tree = repo.worktree("switched")
    main_head = _head(tree)
    migration = _migration(tree, "9004", "CREATE TABLE gone (id int)")
    database = repo.database(tree)
    migration.unlink()

    code, output = repo.run(tree)

    assert code == 1, output
    assert "9004" in output and "just worktree-db --recrear" in output
    assert "Para conservar sus datos, vuelve a la rama anterior." in output
    assert repo.revisions(database) == ["9004"]

    with psycopg.connect(f"{repo.server}/{database}"):
        code, output = repo.run(tree, "--recrear")
    assert code == 1 and "en uso" in output, output
    assert repo.revisions(database) == ["9004"]

    code, output = repo.run(tree, "--recrear")
    assert code == 0, output
    assert f"Borré la base {database} con sus datos. La creo de nuevo." in output
    assert repo.revisions(database) == [main_head]

    code, output = repo.run(tree, command="seed")
    assert code == 0 and f"Datos de ejemplo cargados en {database}." in output, output

    code, output = repo.run(
        tree, "--", "python", "-c", "import os; print(os.environ['QUALIFY_APP_DSN'])"
    )
    assert code == 0 and output.strip().endswith(f"/{database}"), output


def test_an_edited_migration_is_refused_and_a_failed_upgrade_says_what_to_do(repo: Repo) -> None:
    tree = repo.worktree("edited")
    migration = _migration(tree, "9006", "CREATE TABLE edited_table (id int)")
    database = repo.database(tree)

    # A database of the previous version has no hashes: it gets them, on its ids alone.
    repo.sql("postgres", f"""COMMENT ON DATABASE "{database}" IS '{{}}'""")
    assert repo.database(tree) == database
    stored = repo.comment(database)["hashes"]
    assert "versions/9006_test.py" in stored

    original = migration.read_text(encoding="utf-8")
    migration.write_text(original.replace("(id int)", "(id bigint)"), encoding="utf-8")
    code, output = repo.run(tree)
    assert code == 1 and "9006_test.py" in output, output
    assert repo.comment(database)["hashes"] == stored

    migration.write_text(original, encoding="utf-8")
    broken = _migration(tree, "9007", "SELECT * FROM no_such_table")
    code, output = repo.run(tree)
    assert code == 1, output
    assert "Corrige el error y repite el comando." in output
    assert repo.comment(database)["hashes"] == stored

    broken.unlink()
    migration.write_text(original.replace("edited_table", "other"), encoding="utf-8")
    _migration(tree, "9007", "SELECT * FROM no_such_table")
    code, output = repo.run(tree, "--recrear")
    assert code == 1, output
    assert "La base anterior ya se borró y la nueva no quedó lista." in output
    assert database not in repo.databases()


def test_a_renumbered_migration_is_refused_and_nothing_is_touched(repo: Repo) -> None:
    tree = repo.worktree("renumbered")
    mine = _migration(tree, "9008", "CREATE TABLE mine (id int)", "mine")
    database = repo.database(tree)
    # After a rebase: another 9008 arrived, and this branch's one became 9009.
    mine.unlink()
    _migration(tree, "9008", "CREATE TABLE theirs (id int)", "theirs")
    _migration(tree, "9009", "CREATE TABLE mine (id int)", "mine")

    code, output = repo.run(tree)

    assert code == 1 and "9008_mine.py" in output, output
    assert repo.revisions(database) == ["9008"]
    assert not repo.has_table(database, "theirs")


@contextmanager
def _stops_after_upgrading(tree: Path, database_suffix: str) -> Iterator[None]:
    """The upgrade commits and the script stops before writing anything about it."""
    script = tree / "dev" / "worktree_db.py"
    original = script.read_text(encoding="utf-8")
    marker = "def _drop_own("
    assert marker in original
    stop = (
        "_real_run = _run\n\n\n"
        "def _run(tree, database, args):\n"
        "    _real_run(tree, database, args)\n"
        f"    if database.endswith({database_suffix!r}):\n"
        "        raise KeyboardInterrupt\n\n\n"
    )
    script.write_text(original.replace(marker, stop + marker), encoding="utf-8")
    try:
        yield
    finally:
        script.write_text(original, encoding="utf-8")


def test_an_edit_after_an_interrupted_upgrade_is_refused(repo: Repo) -> None:
    tree = repo.worktree("interrupted")
    database = repo.database(tree)
    migration = _migration(tree, "9012", "CREATE TABLE first (id int)")
    with _stops_after_upgrading(tree, database):
        code, output = repo.run(tree)
    assert code == 130, output
    assert repo.revisions(database) == ["9012"]

    original = migration.read_text(encoding="utf-8")
    migration.write_text(original.replace("first", "second"), encoding="utf-8")
    code, output = repo.run(tree)
    assert code == 1 and "9012_test.py" in output, output

    migration.write_text(original, encoding="utf-8")
    assert repo.database(tree) == database

    # A new one that never applied can be fixed and retried.
    broken = _migration(tree, "9013", "SELECT * FROM no_such_table")
    code, output = repo.run(tree)
    assert code == 1, output
    broken.write_text(broken.read_text("utf-8").replace("* FROM no_such_table", "1"), "utf-8")
    assert repo.database(tree) == database
    assert repo.revisions(database) == ["9013"]


def test_cleanup_lists_first_and_drops_only_the_orphans(repo: Repo) -> None:
    orphan_tree, busy_tree, kept_tree = (repo.worktree(n) for n in ("orphan", "busy", "kept"))
    orphan, busy, kept = map(repo.database, (orphan_tree, busy_tree, kept_tree))
    repo.git("worktree", "remove", "--force", str(busy_tree))
    shutil.rmtree(orphan_tree)  # git still has it registered

    code, output = repo.cleanup()
    assert code == 0 and "git worktree prune" in output, output
    repo.git("worktree", "prune")

    before = set(repo.databases())
    with psycopg.connect(f"{repo.server}/{busy}"):
        code, output = repo.cleanup()
        assert code == 0, output
        deletable = output.split("No se borran")[0]
        assert orphan in deletable and busy not in deletable and kept not in deletable
        assert "está en uso" in output
        assert set(repo.databases()) == before

        code, output = repo.cleanup("--borrar")
        assert code == 1 and "en una terminal" in output, output
        code, output = repo.cleanup("--borrar", answer="no")
        assert code == 1 and "No se borró nada." in output, output
        assert set(repo.databases()) == before

        code, output = repo.cleanup("--borrar", answer="borrar")
        assert code == 0 and f"Borré {orphan}." in output, output
        assert set(repo.databases()) == before - {orphan}


def test_recreating_with_redis_off_drops_nothing(repo: Repo) -> None:
    tree = repo.worktree("noredis")
    database = repo.database(tree)
    comment = {**repo.comment(database), "redis": 17}
    repo.sql("postgres", f"""COMMENT ON DATABASE "{database}" IS '{json.dumps(comment)}'""")
    repo.sql(database, "CREATE TABLE still_here (id int)")
    off = {"QUALIFY_LOCAL_REDIS_URL": "redis://localhost:1"}

    code, output = repo.run(tree, "--recrear", **off)
    assert code == 1 and "No pude conectar con Redis" in output, output
    code, output = repo.run(tree, "--", "true", **off)
    assert code == 1 and "No pude conectar con Redis" in output, output

    assert repo.has_table(database, "still_here")
    # `just migrate` and `seed` do not need it, and keep what is noted.
    code, output = repo.run(tree, command="migrate", **off)
    assert code == 0, output
    assert repo.comment(database)["redis"] == 17
    assert repo.comment(database)["used"] >= comment["used"]


#: The real-Redis test takes its numbers from here up.
TEST_FIRST_REDIS = 100


def _starts_high(tree: Path) -> None:
    """It empties what it takes and cannot see other registries: stay away from low numbers."""
    script = tree / "dev" / "worktree_db.py"
    text = script.read_text(encoding="utf-8")
    real = "FIRST_WORKTREE_REDIS = 16\n"
    assert text.count(real) == 1
    script.write_text(
        text.replace(real, f"FIRST_WORKTREE_REDIS = {TEST_FIRST_REDIS}\n"), encoding="utf-8"
    )


@pytest.fixture
def big_redis(repo: Repo) -> Iterator[str]:
    """A throwaway server with a database per worktree. Opt in by naming it: the numbers a
    test gets are emptied, and CI's service has only 16."""
    url = os.environ.get("QUALIFY_LOCAL_REDIS_URL")
    if not url:
        pytest.skip("set QUALIFY_LOCAL_REDIS_URL to a throwaway Redis with 128 databases")
    with redis.Redis.from_url(url) as client:
        if int(client.config_get("databases")["databases"]) < TEST_FIRST_REDIS + 8:
            pytest.skip("this Redis has no databases for worktrees")
    script = repo.main / "dev" / "worktree_db.py"
    original = script.read_text(encoding="utf-8")
    _starts_high(repo.main)  # the cleanup runs this copy
    try:
        yield url.rstrip("/")
    finally:
        script.write_text(original, encoding="utf-8")


def test_each_worktree_has_a_redis_of_its_own(repo: Repo, big_redis: str) -> None:
    server = {"QUALIFY_LOCAL_REDIS_URL": big_redis}
    read = "import os; print(os.environ['QUALIFY_REDIS_URL'])"

    def worktree(name: str) -> Path:
        tree = repo.worktree(name)
        _starts_high(tree)
        return tree

    one, two, three = (worktree(n) for n in ("cache_a", "cache_b", "cache_c"))

    def url(tree: Path) -> str:
        code, output = repo.run(tree, "--", "python", "-c", read, **server)
        assert code == 0, output
        return output.strip().splitlines()[-1]

    first, second = url(one), url(two)
    assert first != second and url(one) == first
    assert int(first.rsplit("/", 1)[1]) >= TEST_FIRST_REDIS
    with redis.Redis.from_url(first) as a, redis.Redis.from_url(second) as b:
        a.set("only-mine", "1")
        assert b.get("only-mine") is None

        # A number with keys is nobody's to take.
        following = int(second.rsplit("/", 1)[1]) + 1
        with redis.Redis.from_url(f"{big_redis}/{following}") as squatter:
            squatter.set("unknown", "1")
            assert int(url(three).rsplit("/", 1)[1]) > following

            # Connected to it: kept as it is. Then emptied, and still its own.
            code, output = repo.run(one, "--recrear", **server)
            assert code == 0 and "hay un programa conectado" in output, output
            assert a.dbsize() == 1
            a.connection_pool.disconnect()
            code, output = repo.run(one, "--recrear", **server)
            assert code == 0 and "Vacié el Redis" in output, output
            assert a.dbsize() == 0
            a.connection_pool.disconnect()
            assert url(one) == first

            # A client connected to it keeps a dropped database's number as it is.
            repo.git("worktree", "remove", "--force", str(two))
            b.set("leftover", "1")
            code, output = repo.cleanup("--borrar", answer="borrar", **server)
            assert code == 0 and "hay un programa conectado" in output, output
            assert b.dbsize() == 1
            b.flushdb()
            b.close()
            b.connection_pool.disconnect()

            four = worktree("cache_d")
            fourth = url(four)
            with redis.Redis.from_url(fourth) as d:
                d.set("leftover", "1")
            repo.git("worktree", "remove", "--force", str(four))
            code, output = repo.cleanup("--borrar", answer="borrar", **server)
            assert code == 0 and "Vacié el Redis" in output, output
            with redis.Redis.from_url(fourth) as d:
                assert d.dbsize() == 0
            assert f"{following} (claves: 1)" in output and squatter.get("unknown")
            squatter.flushdb()


# Last: they move `main` for the rest of the module.
def test_behind_main_builds_from_scratch_and_the_template_follows_main(repo: Repo) -> None:
    template = f"{repo.prefix}_template"
    old = repo.worktree("behind")
    twin = repo.worktree("twin")
    before = _head(old)
    if template not in repo.databases():  # run on its own: the template of the old main
        repo.database(repo.worktree("warm"))
    stored = repo.comment(template)["hashes"]
    _migration(repo.main, "9010", "CREATE TABLE from_main (id int)", "theirs")
    repo.publish_main("main moves")

    database = repo.database(old)

    assert repo.revisions(database) == [before]
    assert not repo.has_table(database, "from_main")
    assert repo.sql(database, "SELECT count(*) FROM tenants")[0][0] >= 2  # seeded
    assert repo.comment(template)["hashes"] == stored

    ahead = repo.database(repo.worktree("ahead"))

    assert repo.has_table(ahead, "from_main")
    assert "versions/9010_theirs.py" in repo.comment(template)["hashes"]
    assert repo.databases()[template][0] is False

    # The same number with another migration: the branch cannot use what has main's.
    _migration(twin, "9010", "CREATE TABLE from_branch (id int)", "mine")
    own = repo.database(twin)
    assert repo.has_table(own, "from_branch") and not repo.has_table(own, "from_main")


def test_the_template_is_rebuilt_after_an_edit_and_left_alone_when_ahead(repo: Repo) -> None:
    template = f"{repo.prefix}_template"
    migration = _migration(repo.main, "9011", "CREATE TABLE first_shape (id int)")
    repo.publish_main("9011")
    repo.database(repo.worktree("shape"))
    text = migration.read_text(encoding="utf-8")
    migration.write_text(text.replace("first_shape", "second_shape"), encoding="utf-8")
    repo.publish_main("9011 edited")

    database = repo.database(repo.worktree("reshaped"))

    assert repo.has_table(database, "second_shape")
    assert not repo.has_table(database, "first_shape")
    rebuilt = repo.comment(template)["hashes"]

    repo.git("update-ref", "refs/remotes/origin/main", "main~2")  # an older main here
    code, output = repo.run(repo.worktree("older"))

    assert code == 0, output
    assert "La plantilla tiene migraciones que main ya no tiene" in output
    assert repo.comment(template)["hashes"] == rebuilt


def test_a_template_left_half_upgraded_is_rebuilt(repo: Repo) -> None:
    template = f"{repo.prefix}_template"
    repo.git("update-ref", "refs/remotes/origin/main", "main")
    repo.database(repo.worktree("current"))
    _migration(repo.main, "9014", "CREATE TABLE late (id int)")
    repo.publish_main("9014")
    tree = repo.worktree("cut")
    with _stops_after_upgrading(tree, "_template"):
        code, output = repo.run(tree)
    assert code == 130, output

    code, output = repo.run(tree)

    assert code == 0 and "Rehaciendo la plantilla" in output, output
    assert "versions/9014_test.py" in repo.comment(template)["hashes"]
