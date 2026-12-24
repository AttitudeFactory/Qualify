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
from pathlib import Path
from urllib.parse import urlsplit

import psycopg
import pytest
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
        for relative in ("alembic.ini", "dev/worktree_db.py", "dev/safe.env", "testing/testdb.py"):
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

    def start(self, tree: Path, *args: str) -> subprocess.Popen[str]:
        """`just worktree-db` in `tree`, with no DSN in the shell."""
        env = {
            name: value
            for name, value in os.environ.items()
            if not (name.startswith(("QUALIFY_", "GIT_")) or name == "PYTHONPATH")
        }
        env["QUALIFY_LOCAL_DB_PREFIX"] = self.prefix
        return subprocess.Popen(
            [sys.executable, str(tree / "dev" / "worktree_db.py"), "worktree-db", *args],
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )

    def run(self, tree: Path, *args: str) -> tuple[int, str]:
        process = self.start(tree, *args)
        output, _ = process.communicate(timeout=600)
        return process.returncode, output

    def database(self, tree: Path) -> str:
        code, output = self.run(tree)
        assert code == 0, output
        return output.rsplit("Base de datos de este worktree: ", 1)[1].strip()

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


def _migration(tree: Path, revision: str, statement: str) -> Path:
    path = tree / "migrations" / "postgres" / "versions" / f"{revision}_test.py"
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
    assert json.loads(databases[first][1] or "") == {"worktree": str(one.resolve())}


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
    assert repo.revisions(database) == ["9004"]

    with psycopg.connect(f"{repo.server}/{database}"):
        code, output = repo.run(tree, "--recrear")
    assert code == 1 and "en uso" in output, output
    assert repo.revisions(database) == ["9004"]

    code, output = repo.run(tree, "--recrear")
    assert code == 0, output
    assert repo.revisions(database) == [main_head]

    code, output = repo.run(
        tree, "--", "python", "-c", "import os; print(os.environ['QUALIFY_APP_DSN'])"
    )
    assert code == 0 and output.strip().endswith(f"/{database}"), output


# Last: it moves `main` ahead for the rest of the module.
def test_behind_main_builds_from_scratch_and_the_template_follows_main(repo: Repo) -> None:
    old = repo.worktree("behind")
    before = _head(old)
    _migration(repo.main, "9005", "CREATE TABLE from_main (id int)")
    repo.commit("main moves")
    repo.git("update-ref", "refs/remotes/origin/main", "main")
    template = f"{repo.prefix}_template"
    if template not in repo.databases():  # run on its own: the template of the old main
        repo.git("update-ref", "refs/remotes/origin/main", "main~1")
        repo.database(repo.worktree("warm"))
        repo.git("update-ref", "refs/remotes/origin/main", "main")
    heads = json.loads(repo.databases()[template][1] or "")["heads"]

    database = repo.database(old)

    assert repo.revisions(database) == [before]
    assert not repo.has_table(database, "from_main")
    assert repo.sql(database, "SELECT count(*) FROM tenants")[0][0] >= 2  # seeded
    assert json.loads(repo.databases()[template][1] or "")["heads"] == heads

    ahead = repo.database(repo.worktree("ahead"))

    assert repo.has_table(ahead, "from_main")
    assert json.loads(repo.databases()[template][1] or "")["heads"] == ["9005"]
    assert repo.databases()[template][0] is False
