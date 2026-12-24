"""`just deploy-slow-queries <target>` (m-25398457): the reviewed SQL file goes to the
server's own `psql` over ssh's stdin, with a fake `ssh` that records what it was asked."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
SQL_FILE = REPO_ROOT / "deploy" / "slow-queries.sql"


def test_recipe_calls_the_deploy_script() -> None:
    justfile = (REPO_ROOT / "justfile").read_text(encoding="utf-8")
    assert "deploy-slow-queries target:\n    deploy/deploy.sh slow-queries {{target}}\n" in justfile


def test_the_sql_file_is_piped_to_psql_as_the_owner(tmp_path: Path) -> None:
    if shutil.which("bash") is None or shutil.which("git") is None:
        pytest.skip("needs bash and git")
    fake = tmp_path / "ssh"
    fake.write_text(
        '#!/bin/sh\nprintf "%s\\n" "$@" > "$FAKE_SSH_DIR/argv"\ncat > "$FAKE_SSH_DIR/stdin"\n'
    )
    fake.chmod(0o755)
    env = {
        **os.environ,
        "PATH": f"{tmp_path}{os.pathsep}{os.environ['PATH']}",
        "FAKE_SSH_DIR": str(tmp_path),
    }
    subprocess.run(
        ["bash", "deploy/deploy.sh", "slow-queries", "deploy@example.invalid"],
        cwd=REPO_ROOT,
        env=env,
        check=True,
        capture_output=True,
    )
    command = (tmp_path / "argv").read_text().splitlines()[-1]
    assert command.endswith("exec -T postgres psql -X -q -U qualify_owner -d qualify -f -")
    assert "PASSWORD" not in command and "postgresql://" not in command
    assert (tmp_path / "stdin").read_text() == SQL_FILE.read_text()


def test_the_sql_only_reads() -> None:
    sql = SQL_FILE.read_text(encoding="utf-8")
    assert "BEGIN TRANSACTION READ ONLY;" in sql
    assert "pg_stat_statements_reset" not in sql
