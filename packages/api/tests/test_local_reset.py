"""`just reset` (dev/local-reset.py, m-25398463) against a fake `docker`: no real volumes."""

from __future__ import annotations

import importlib.util
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[3] / "dev" / "local-reset.py"
DOWN = "compose --profile render down -v"
SECRET = "s3cr3t-pass"
UNSET_PGSERVICE = "Quita la variable PGSERVICE de tu terminal y vuelve a intentarlo."

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="the fake docker needs a shebang")

FAKE_DOCKER = """#!{python}
import os, sys
args = " ".join(sys.argv[1:])
with open(os.environ["FAKE_LOG"], "a") as log:
    log.write(args + "\\n")
# A failing command still prints its usual answer, so only the exit code tells it failed.
fail = os.environ.get("FAKE_FAIL")
code = 1 if fail and args.startswith(fail) else 0
if code:
    sys.stderr.write(os.environ.get("FAKE_STDERR", ""))
if args.startswith("context inspect"):
    print(os.environ.get("FAKE_CONTEXT_HOST", "unix:///var/run/docker.sock"))
elif args.startswith("compose --profile render config"):
    print(os.environ.get("FAKE_CONFIG", '{{"name": "qualify"}}'))
elif args.startswith("volume ls"):
    print(os.environ.get("FAKE_VOLUMES", "qualify_pgdata\\nqualify_renders"))
elif args == "compose --profile render down -v":
    sys.exit(int(os.environ.get("FAKE_DOWN_EXIT", "0")))
else:
    sys.exit(99)
sys.exit(code)
"""


def _reset(
    tmp_path: Path, answer: str = "borrar\n", cwd: Path | None = None, **extra: str
) -> tuple[subprocess.CompletedProcess[str], list[str]]:
    """Run a copy of the script whose repo root is `tmp_path`.

    PATH holds only the fake, so the real docker is unreachable.
    """
    script = tmp_path / "dev" / SCRIPT.name
    script.parent.mkdir(exist_ok=True)
    shutil.copyfile(SCRIPT, script)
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
        [sys.executable, str(script)],
        cwd=cwd or tmp_path,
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


@pytest.mark.parametrize("answer", ["si\n", "BORRAR\n", "no borrar\n", "borrar todo\n", "\n", ""])
def test_anything_but_the_word_deletes_nothing(tmp_path: Path, answer: str) -> None:
    result, calls = _reset(tmp_path, answer=answer)
    assert "No se borró nada." in _refused(result, calls)


def test_local_dsns_are_accepted(tmp_path: Path) -> None:
    (tmp_path / ".env").write_text(
        f"QUALIFY_APP_DSN=postgresql+psycopg://a:{SECRET}@localhost:5432/q\n"
        f'export QUALIFY_ADMIN_DSN="postgresql://a:{SECRET}@127.0.1.1/q"  # comment\n'
        f"QUALIFY_WEBHOOK_DSN=postgresql://a:{SECRET}@[::1]:5432/q\n"
        "QUALIFY_CREDENTIAL_DSN=postgresql:///q?host=/var/run/postgresql\n"
        f"QUALIFY_REELS_WORKER_DSN=postgresql://a:{SECRET}@localhost/q"
        "?application_name=x&connect_timeout=5&sslmode=disable\n"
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
    assert f"{name} apunta a db.example.com, que no es este equipo" in output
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
        f"postgresql://u:{SECRET}@localhost/q_${{SUFFIX}}",
        f"postgresql://u:{SECRET}@localhost/q?service=prod",
        f"postgresql://u:{SECRET}@localhost:5432/q#?host=db.example.com",
        f"postgresql://u:{SECRET}@localhost:5432/q?conninfo=hostaddr%3D203.0.113.9",
        f"postgresql://u:{SECRET}@localhost:5432/q?x%3D1%20host=db.example.com",
        f"postgresql://u:{SECRET}@db.example.com,@localhost:5432/q",
    ],
)
def test_a_remote_or_unreadable_dsn_in_the_dotenv_is_refused(tmp_path: Path, dsn: str) -> None:
    (tmp_path / ".env").write_text(f"QUALIFY_APP_DSN='{dsn}'\n", encoding="utf-8")
    result, calls = _reset(tmp_path)
    assert "QUALIFY_APP_DSN" in _refused(result, calls)


@pytest.mark.parametrize(
    "rest",
    [
        "TAIL/word@db.example.com/q",
        "TAIL#word@db.example.com/q",
        "TAIL?word@db.example.com/q",
        "TAIL?word=b@db.example.com/q",
    ],
)
def test_a_password_cut_in_two_is_never_printed(tmp_path: Path, rest: str) -> None:
    result, calls = _reset(tmp_path, QUALIFY_APP_DSN=f"postgresql://u:{SECRET}@{rest}")
    output = _refused(result, calls)
    assert "No pude leer" in output
    assert "TAIL" not in output
    assert "word" not in output


def test_an_encoded_at_sign_in_the_query_is_accepted(tmp_path: Path) -> None:
    dsn = f"postgresql://u:{SECRET}@localhost/q?application_name=a%40b"
    result, calls = _reset(tmp_path, QUALIFY_APP_DSN=dsn)
    assert result.returncode == 0, result.stdout + result.stderr
    assert calls[-1] == DOWN


@pytest.mark.parametrize(
    "variable",
    [
        {"PGHOST": "db.example.com"},
        {"PGHOSTADDR": "10.0.0.5"},
    ],
)
def test_a_hostless_dsn_follows_libpq_variables(tmp_path: Path, variable: dict[str, str]) -> None:
    result, calls = _reset(tmp_path, QUALIFY_APP_DSN="postgresql:///q", **variable)
    assert "QUALIFY_APP_DSN" in _refused(result, calls)


def test_pghost_does_not_matter_when_the_dsn_names_a_host(tmp_path: Path) -> None:
    result, _ = _reset(
        tmp_path, QUALIFY_APP_DSN="postgresql://localhost/q", PGHOST="db.example.com"
    )
    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.parametrize("service", ["prod", ""])
@pytest.mark.parametrize("dsn", ["postgresql://localhost/q", "postgresql:///q"])
def test_pgservice_is_refused_even_empty_or_when_the_dsn_names_a_host(
    tmp_path: Path, dsn: str, service: str
) -> None:
    result, calls = _reset(tmp_path, QUALIFY_APP_DSN=dsn, PGSERVICE=service)
    assert UNSET_PGSERVICE in _refused(result, calls)


def test_pgservice_is_named_for_a_dsn_of_the_dotenv_too(tmp_path: Path) -> None:
    (tmp_path / ".env").write_text("QUALIFY_APP_DSN=postgresql://localhost/q\n", encoding="utf-8")
    result, calls = _reset(tmp_path, PGSERVICE="prod")
    assert UNSET_PGSERVICE in _refused(result, calls)


def test_pgservice_does_not_matter_without_any_dsn(tmp_path: Path) -> None:
    (tmp_path / ".env").write_text("QUALIFY_APP_DSN=\n", encoding="utf-8")
    result, calls = _reset(tmp_path, PGSERVICE="prod")
    assert result.returncode == 0, result.stdout + result.stderr
    assert calls[-1] == DOWN


def test_the_dsn_reader_itself_refuses_pgservice(monkeypatch: pytest.MonkeyPatch) -> None:
    spec = importlib.util.spec_from_file_location("local_reset", SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setenv("PGSERVICE", "")
    with pytest.raises(ValueError):
        module._dsn_hosts("postgresql://localhost/q")


@pytest.mark.parametrize("query", ["", "?host=localhost"])
def test_pghostaddr_redirects_a_dsn_that_names_a_host(tmp_path: Path, query: str) -> None:
    dsn = f"postgresql://localhost/q{query}"
    result, calls = _reset(tmp_path, QUALIFY_APP_DSN=dsn, PGHOSTADDR="10.0.0.5")
    assert "apunta a 10.0.0.5, que no es este equipo" in _refused(result, calls)


@pytest.mark.parametrize("query", ["?hostaddr=", "?hostaddr"])
def test_a_blank_hostaddr_does_not_override_pghostaddr(tmp_path: Path, query: str) -> None:
    """The driver drops a blank value, so libpq still takes the variable."""
    dsn = f"postgresql://localhost/q{query}"
    result, calls = _reset(tmp_path, QUALIFY_APP_DSN=dsn, PGHOSTADDR="10.0.0.5")
    assert "apunta a 10.0.0.5, que no es este equipo" in _refused(result, calls)


def test_a_blank_host_does_not_override_pghost(tmp_path: Path) -> None:
    result, calls = _reset(
        tmp_path, QUALIFY_APP_DSN="postgresql:///q?host=", PGHOST="db.example.com"
    )
    assert "apunta a db.example.com, que no es este equipo" in _refused(result, calls)


@pytest.mark.parametrize(
    "query", ["conninfo=hostaddr%3D203.0.113.9", "port=5433", "x%3D1%20host=db.example.com"]
)
def test_a_refused_query_key_says_which_variable_and_what_may_go(
    tmp_path: Path, query: str
) -> None:
    dsn = f"postgresql://u:{SECRET}@localhost/q?{query}"
    result, calls = _reset(tmp_path, QUALIFY_APP_DSN=dsn)
    output = _refused(result, calls)
    assert (
        "Después de «?», QUALIFY_APP_DSN solo puede llevar: host, hostaddr, application_name, "
        "connect_timeout, sslmode." in output
    )
    for leaked in ("conninfo", "203.0.113.9", "5433", "x=1", "x%3D1", "db.example", "postgresql"):
        assert leaked not in output


def test_the_dsn_hostaddr_wins_over_pghostaddr(tmp_path: Path) -> None:
    dsn = "postgresql://localhost/q?hostaddr=127.0.0.1"
    result, _ = _reset(tmp_path, QUALIFY_APP_DSN=dsn, PGHOSTADDR="10.0.0.5")
    assert result.returncode == 0, result.stdout + result.stderr


def test_the_dotenv_is_the_repo_one_wherever_it_runs_from(tmp_path: Path) -> None:
    (tmp_path / ".env").write_text(
        "QUALIFY_APP_DSN=postgresql://db.example.com/q\n", encoding="utf-8"
    )
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    result, calls = _reset(tmp_path, cwd=elsewhere)
    assert "apunta a db.example.com, que no es este equipo" in _refused(result, calls)


@pytest.mark.parametrize(
    "command", ["context inspect", "compose --profile render config", "volume ls"]
)
def test_a_failing_docker_command_is_refused_without_its_stderr(
    tmp_path: Path, command: str
) -> None:
    result, calls = _reset(tmp_path, FAKE_FAIL=command, FAKE_STDERR=f"line 3: {SECRET}")
    assert ".env" in _refused(result, calls)


@pytest.mark.parametrize("config", ["not json", "{}", "[]"])
def test_an_unreadable_compose_config_is_refused(tmp_path: Path, config: str) -> None:
    result, calls = _reset(tmp_path, FAKE_CONFIG=config)
    _refused(result, calls)


def test_the_volumes_are_those_of_the_compose_project(tmp_path: Path) -> None:
    result, calls = _reset(tmp_path, FAKE_CONFIG='{"name": "otro-arbol"}')
    assert "Proyecto: otro-arbol" in result.stdout
    assert any("label=com.docker.compose.project=otro-arbol " in call for call in calls)


def test_the_warning_and_the_farewell(tmp_path: Path) -> None:
    result, _ = _reset(tmp_path)
    assert "y los datos del Redis local. No se puede deshacer." in result.stdout
    assert "Listo. Para empezar de cero, corre `just dev`." in result.stdout
    failed, _ = _reset(tmp_path, FAKE_DOWN_EXIT="1")
    assert "Listo" not in failed.stdout


@pytest.mark.parametrize("host", ["ssh://me@server.example.com", "tcp://10.0.0.5:2375"])
def test_a_remote_docker_host_is_refused(tmp_path: Path, host: str) -> None:
    result, calls = _reset(tmp_path, DOCKER_HOST=host)
    _refused(result, calls)
    assert calls == []


def test_an_empty_docker_endpoint_is_refused(tmp_path: Path) -> None:
    result, calls = _reset(tmp_path, FAKE_CONTEXT_HOST="")
    _refused(result, calls)


def test_a_remote_docker_context_is_refused(tmp_path: Path) -> None:
    result, calls = _reset(tmp_path, FAKE_CONTEXT_HOST="ssh://me@server.example.com")
    assert "Docker apunta a server.example.com, no a este equipo" in _refused(result, calls)


def test_without_volumes_nothing_is_run(tmp_path: Path) -> None:
    result, calls = _reset(tmp_path, answer="", FAKE_VOLUMES="")
    assert result.returncode == 0, result.stdout + result.stderr
    assert DOWN not in calls
    assert "No hay" in result.stdout
