"""m-25142806: the production backend starts without deleting the saved tab states, so a
deploy, OOM kill or restart does not log out everyone with the app open.

`test_state_keepalive.py` builds `StateManagerDisk` directly and never went through
`reflex run`, whose start-up wiped `.states/` — which is how the wipe went unnoticed.
These tests drive the real click CLI (`reflex run --env prod --backend-only`) up to the
point where the server would start, over a states directory seeded beforehand."""

from __future__ import annotations

import importlib
import logging
import os
import pathlib
import socket
import time
from collections.abc import Iterator
from pathlib import Path

import pytest
import reflex.reflex as reflex_cli
import yaml
from reflex_base.config import reload_config
from reflex_base.environment import environment

from . import serve_backend, state_keepalive

REPO_ROOT = Path(__file__).resolve().parents[1]
COMPOSE = REPO_ROOT / "deploy" / "docker-compose.prod.yml"
SITE_PACKAGES_REFLEX = Path(reflex_cli.__file__).resolve().parent


class _ServerWouldStart(Exception):
    """Raised where Reflex would start Granian: the start-up phase is over."""


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@pytest.fixture
def states_dir(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[Path]:
    """A seeded states dir, the repo as cwd (rxconfig.py), and the process env/config
    restored afterwards: `reflex run` writes its settings into `os.environ`."""
    saved_env = dict(os.environ)
    manager_module = importlib.import_module(serve_backend.RESET_MODULE)
    # restore whatever the test installs over the reset
    monkeypatch.setattr(
        manager_module, serve_backend.RESET_NAME, getattr(manager_module, serve_backend.RESET_NAME)
    )
    states = tmp_path / ".states"
    states.mkdir()
    monkeypatch.setenv("REFLEX_STATES_WORKDIR", str(states))
    monkeypatch.setenv("REFLEX_CHECK_LATEST_VERSION", "false")
    monkeypatch.delenv("REFLEX_LOG_JSON", raising=False)
    monkeypatch.chdir(REPO_ROOT)

    def _stop(*_args: object, **_kwargs: object) -> None:
        raise _ServerWouldStart

    monkeypatch.setattr(reflex_cli, "_run_prod", _stop)
    yield states
    os.environ.clear()
    os.environ.update(saved_env)
    reload_config()


def _seed(states: Path) -> list[Path]:
    """Two tabs' pickles written before the restart (one 20 min old) + a non-pickle."""
    now = time.time()
    files = [states / "aaaa.pkl", states / "bbbb.pkl", states / "notes.txt"]
    for path in files:
        path.write_bytes(b"state")
    os.utime(files[1], (now - 20 * 60, now - 20 * 60))
    return files


def _prod_args() -> list[str]:
    return ["--env", "prod", "--backend-only", "--backend-port", str(_free_port())]


def test_the_shipped_start_path_keeps_the_states_written_before_it(states_dir: Path) -> None:
    files = _seed(states_dir)

    with pytest.raises(_ServerWouldStart):
        serve_backend.main(_prod_args())

    for path in files:
        assert path.exists(), f"{path.name} was deleted by the start-up"
    # backend-only still skips the compile, as with `reflex run`
    assert environment.REFLEX_SKIP_COMPILE.get() is True


def test_plain_reflex_run_wipes_them_which_is_the_bug(states_dir: Path) -> None:
    """Guards the test above: without the launcher the same start-up deletes the files.
    When this starts failing, Reflex stopped wiping and the launcher can go."""
    files = _seed(states_dir)

    with pytest.raises(_ServerWouldStart):
        reflex_cli.cli.main(args=["run", *_prod_args()], prog_name="reflex", standalone_mode=False)

    assert not any(path.exists() for path in files)


def test_the_browser_session_outlives_an_idle_logged_in_tab() -> None:
    """m-25419925: the cookie must never be what ends a login. It is renewed once a day while
    in use, so what is left of it after a renewal has to cover the idle time."""
    config = reload_config()
    idle = state_keepalive.DEFAULT_SESSION_IDLE_SECONDS
    assert config.session_token_refresh_interval is not None
    assert config.session_token_ttl - config.session_token_refresh_interval >= idle
    assert config.session_token_max_age >= state_keepalive.MAX_SESSION_IDLE_SECONDS


def test_production_does_not_start_without_the_key_of_the_session() -> None:
    """m-25419925: a key made up at each start would log everyone out at each deploy."""
    assert "REFLEX_SECRET_KEY: ${REFLEX_SECRET_KEY:?" in COMPOSE.read_text(encoding="utf-8")
    example = (COMPOSE.parent / ".env.prod.example").read_text(encoding="utf-8")
    assert "\nREFLEX_SECRET_KEY=\n" in example


KEY = "k" * 32


@pytest.mark.parametrize("value", [KEY, f"{KEY},{KEY}", f" {KEY} , {KEY} "])
def test_the_check_before_a_deploy_accepts_a_valid_key(
    value: str, states_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("REFLEX_SECRET_KEY", value)
    serve_backend.main([serve_backend.CHECK_FLAG])  # returns: nothing would start


@pytest.mark.parametrize(
    "value", ["", "short-one", f"{KEY},short-one", f"short-one,{KEY}", f"{KEY},"]
)
def test_a_key_reflex_refuses_stops_the_deploy_and_is_not_printed(
    value: str,
    states_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("REFLEX_SECRET_KEY", value)
    with pytest.raises(SystemExit) as stopped:
        serve_backend.main([serve_backend.CHECK_FLAG])
    captured = capsys.readouterr()
    message = f"{stopped.value}{captured.out}{captured.err}"
    assert "REFLEX_SECRET_KEY" in message
    assert "short-one" not in message and KEY not in message


def test_migrate_checks_the_start_before_it_touches_the_database() -> None:
    migrate = yaml.safe_load(COMPOSE.read_text(encoding="utf-8"))["services"]["migrate"]
    assert migrate["command"][-1].startswith(
        "python -m Qualify.serve_backend --check && alembic upgrade head && "
    )
    assert migrate["environment"]["REFLEX_SECRET_KEY"] == "${REFLEX_SECRET_KEY}"


def test_the_installed_reflex_has_the_shape_the_launcher_relies_on() -> None:
    """Fails on a Reflex upgrade that renames or moves the reset."""
    serve_backend.check_reflex_shape()
    callers = sorted(
        str(path.relative_to(SITE_PACKAGES_REFLEX))
        for path in SITE_PACKAGES_REFLEX.rglob("*.py")
        if serve_backend.RESET_NAME in path.read_text(encoding="utf-8")
    )
    # defined in istate/manager, called only from reflex.py's _run
    assert callers == ["istate/manager/__init__.py", "reflex.py"]


def test_a_changed_reflex_makes_the_launcher_refuse_instead_of_wiping(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    manager_module = importlib.import_module(serve_backend.RESET_MODULE)
    monkeypatch.delattr(manager_module, serve_backend.RESET_NAME)
    with pytest.raises(SystemExit, match="refusing to start"):
        serve_backend.main(["--env", "prod", "--backend-only"])

    monkeypatch.undo()
    monkeypatch.setattr(serve_backend.inspect, "getsource", lambda obj: "def _run():\n    pass\n")
    with pytest.raises(serve_backend.ReflexShapeError):
        serve_backend.check_reflex_shape()


@pytest.mark.parametrize("value", ["true", "1", "yes", "y", "Y", "TRUE", "maybe"])
def test_json_log_mode_is_refused(monkeypatch: pytest.MonkeyPatch, value: str) -> None:
    """`--json` re-executes `python -m reflex`, out of the swap's reach. Every value
    Reflex reads as true (and one it cannot read) is refused."""
    with pytest.raises(SystemExit, match="JSON"):
        serve_backend.main(["--env", "prod", "--backend-only", "--json"])
    monkeypatch.setenv("REFLEX_LOG_JSON", value)
    with pytest.raises(SystemExit, match="JSON"):
        serve_backend.main(["--env", "prod", "--backend-only"])


@pytest.mark.parametrize("value", ["", "false", "0", "no"])
def test_json_log_mode_off_is_not_refused(monkeypatch: pytest.MonkeyPatch, value: str) -> None:
    monkeypatch.setenv("REFLEX_LOG_JSON", value)
    assert serve_backend._json_mode_requested(["--env", "prod"]) is False


def test_the_launcher_leaves_the_root_logger_to_the_app(
    states_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A root handler added before Granian starts its worker would make the app's
    `logging.basicConfig` (Qualify/Qualify.py, with timestamps) a no-op."""
    root = logging.getLogger()
    # as in the container: no handler yet (pytest's own are set aside for the test)
    monkeypatch.setattr(root, "handlers", [])

    with pytest.raises(_ServerWouldStart):
        serve_backend.main(_prod_args())

    assert root.handlers == []
    assert logging.getLogger("qualify.serve_backend").propagate is False


def test_compose_and_ci_smoke_start_the_backend_through_the_launcher() -> None:
    compose = COMPOSE.read_text(encoding="utf-8")
    assert '"python", "-m", "Qualify.serve_backend"' in compose
    assert '"reflex", "run"' not in compose
    images = pathlib.Path(REPO_ROOT / ".github" / "workflows" / "images.yml").read_text(
        encoding="utf-8"
    )
    assert "python -m Qualify.serve_backend --env prod --backend-only" in images
