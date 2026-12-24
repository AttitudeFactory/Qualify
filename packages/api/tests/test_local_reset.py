"""`just reset` (dev/local-reset.py, m-25398463) against a fake `docker`: no real volumes."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[3] / "dev" / "local-reset.py"
DOWN = "compose --profile render down -v"
SECRET = "s3cr3t-pass"

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="the fake docker needs a shebang")

FAKE_DOCKER = """#!{python}
import os, sys
args = " ".join(sys.argv[1:])
with open(os.environ["FAKE_LOG"], "a") as log:
    log.write(args + "\\n")
if args.startswith("context inspect"):
    print(os.environ.get("FAKE_CONTEXT_HOST", "unix:///var/run/docker.sock"))
elif args.startswith("compose --profile render config"):
    print('{{"name": "qualify"}}')
elif args.startswith("volume ls"):
    print(os.environ.get("FAKE_VOLUMES", "qualify_pgdata\\nqualify_renders"))
elif args == "compose --profile render down -v":
    sys.exit(int(os.environ.get("FAKE_DOWN_EXIT", "0")))
else:
    sys.exit(99)
"""


def _reset(
    tmp_path: Path, answer: str = "borrar\n", **extra: str
) -> tuple[subprocess.CompletedProcess[str], list[str]]:
    """Run the script in `tmp_path`; PATH holds only the fake, so real docker is unreachable."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    docker = bin_dir / "docker"
    docker.write_text(FAKE_DOCKER.format(python=sys.executable), encoding="utf-8")
    docker.chmod(0o755)
    log = tmp_path / "docker.log"
    env = {"PATH": str(bin_dir), "FAKE_LOG": str(log), "PYTHONIOENCODING": "utf-8", **extra}
    if "SYSTEMROOT" in os.environ:
        env["SYSTEMROOT"] = os.environ["SYSTEMROOT"]
    result = subprocess.run(
        [sys.executable, str(SCRIPT)],
        cwd=tmp_path,
        env=env,
        input=answer,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
    )
    calls = log.read_text(encoding="utf-8").splitlines() if log.exists() else []
    return result, calls


def _refused(result: subprocess.CompletedProcess[str], calls: list[str]) -> str:
    output = result.stdout + result.stderr
    assert result.returncode != 0, output
    assert DOWN not in calls
    assert SECRET not in output
    assert "Traceback" not in output
    return output


def test_confirming_deletes_the_listed_volumes(tmp_path: Path) -> None:
    result, calls = _reset(tmp_path)
    assert result.returncode == 0, result.stdout + result.stderr
    assert calls[-1] == DOWN
    assert "qualify_pgdata" in result.stdout
    assert "qualify_renders" in result.stdout
    assert "label=com.docker.compose.project=qualify" in " ".join(calls)


def test_the_exit_code_of_down_is_propagated(tmp_path: Path) -> None:
    result, _ = _reset(tmp_path, FAKE_DOWN_EXIT="7")
    assert result.returncode == 7


@pytest.mark.parametrize("answer", ["si\n", "BORRAR\n", "\n", ""])
def test_anything_but_the_word_deletes_nothing(tmp_path: Path, answer: str) -> None:
    result, calls = _reset(tmp_path, answer=answer)
    assert "No se borró nada." in _refused(result, calls)


def test_local_dsns_are_accepted(tmp_path: Path) -> None:
    (tmp_path / ".env").write_text(
        f"QUALIFY_APP_DSN=postgresql+psycopg://a:{SECRET}@localhost:5432/q\n"
        f'export QUALIFY_ADMIN_DSN="postgresql://a:{SECRET}@127.0.1.1/q"  # comment\n'
        f"QUALIFY_WEBHOOK_DSN=postgresql://a:{SECRET}@[::1]:5432/q\n"
        "QUALIFY_CREDENTIAL_DSN=postgresql:///q?host=/var/run/postgresql\n"
        "# QUALIFY_MIGRATION_DSN=postgresql://a:b@db.example.com/q\n",
        encoding="utf-8",
    )
    result, calls = _reset(tmp_path)
    assert result.returncode == 0, result.stdout + result.stderr
    assert calls[-1] == DOWN


@pytest.mark.parametrize("name", ["DATABASE_URL", "QUALIFY_APP_DSN", "QUALIFY_REELS_WORKER_DSN"])
def test_a_remote_dsn_in_the_environment_is_refused(tmp_path: Path, name: str) -> None:
    result, calls = _reset(tmp_path, **{name: f"postgresql://u:{SECRET}@db.example.com:5432/q"})
    output = _refused(result, calls)
    assert name in output
    assert "db.example.com" in output
    assert calls == []


@pytest.mark.parametrize(
    "dsn",
    [
        f"postgresql://u:{SECRET}@db.example.com/q",
        f"postgresql://u:{SECRET}@localhost/q?host=db.example.com",
        f"postgresql://u:{SECRET}@/q?host=localhost:5432&host=db.example.com:5432",
        f"postgresql://u:{SECRET}@localhost/q?hostaddr=10.0.0.5",
        f"postgresql://u:{SECRET}@localhost:5432,db.example.com:5432/q",
        f"postgresql://u:{SECRET}@[2001:db8::1]:5432/q",
        f"host=localhost password={SECRET}",
        f"postgresql://u:{SECRET}/x@localhost/q",
        f"postgresql://u:{SECRET}@[::1/q",
    ],
)
def test_a_remote_or_unreadable_dsn_in_the_dotenv_is_refused(tmp_path: Path, dsn: str) -> None:
    (tmp_path / ".env").write_text(f"QUALIFY_APP_DSN='{dsn}'\n", encoding="utf-8")
    result, calls = _reset(tmp_path)
    assert "QUALIFY_APP_DSN" in _refused(result, calls)


def test_a_hostless_dsn_follows_pghost(tmp_path: Path) -> None:
    result, calls = _reset(tmp_path, QUALIFY_APP_DSN="postgresql:///q", PGHOST="db.example.com")
    assert "db.example.com" in _refused(result, calls)


@pytest.mark.parametrize("host", ["ssh://me@server.example.com", "tcp://10.0.0.5:2375"])
def test_a_remote_docker_host_is_refused(tmp_path: Path, host: str) -> None:
    result, calls = _reset(tmp_path, DOCKER_HOST=host)
    _refused(result, calls)
    assert calls == []


def test_a_remote_docker_context_is_refused(tmp_path: Path) -> None:
    result, calls = _reset(tmp_path, FAKE_CONTEXT_HOST="ssh://me@server.example.com")
    assert "server.example.com" in _refused(result, calls)


def test_without_volumes_nothing_is_run(tmp_path: Path) -> None:
    result, calls = _reset(tmp_path, answer="", FAKE_VOLUMES="")
    assert result.returncode == 0, result.stdout + result.stderr
    assert DOWN not in calls
    assert "No hay" in result.stdout
