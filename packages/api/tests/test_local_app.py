"""`just app` (dev/local-app.py, m-25398464) with a fake `docker` and a stub `reflex`.

The stub serves both ports and starts a grandchild, as Reflex starts node. Nothing here
reaches Docker, Reflex or the network outside localhost.
"""

from __future__ import annotations

import json
import os
import select
import shutil
import signal
import socket
import subprocess
import sys
import time
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[3] / "dev" / "local-app.py"
DEADLINE = 30.0

pytestmark = pytest.mark.skipif(
    sys.platform == "win32", reason="POSIX process groups and shebangs; Windows is untested"
)

FAKE_DOCKER = """#!{python}
import json, os, sys
with open(os.environ["FAKE_LOG"], "a") as log:
    log.write(json.dumps([sys.argv[1:], os.environ.get("COMPOSE_PROJECT_NAME")]) + "\\n")
sys.exit(int(os.environ.get("FAKE_DOCKER_EXIT", "0")))
"""

FAKE_GIT = """#!{python}
import os, sys
common = os.environ.get("FAKE_GIT_COMMON")
if not common:
    sys.exit(128)
print(common)
"""

#: Stands for the venv's python, which only answers the database check.
FAKE_PYTHON = """#!{python}
import os
print(os.environ.get("FAKE_DB", "ok"))
"""

STUB_REFLEX = """#!{python}
import http.server, json, os, signal, subprocess, sys, threading, time

args = sys.argv[1:]
ports = [int(args[args.index(flag) + 1]) for flag in ("--frontend-port", "--backend-port")]

GRANDCHILD = "import signal, time\\n"
if os.environ.get("STUB_STUBBORN"):
    GRANDCHILD += "signal.signal(signal.SIGINT, signal.SIG_IGN)\\n"
    GRANDCHILD += "signal.signal(signal.SIGTERM, signal.SIG_IGN)\\n"
GRANDCHILD += "print('up', flush=True)\\ntime.sleep(300)"
grandchild = subprocess.Popen([sys.executable, "-c", GRANDCHILD], stdout=subprocess.PIPE)
grandchild.stdout.readline()


class Ok(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()

    def log_message(self, *args):
        pass


for port in ports:
    server = http.server.ThreadingHTTPServer(("127.0.0.1", port), Ok)
    threading.Thread(target=server.serve_forever, daemon=True).start()

state = {{"pid": os.getpid(), "grandchild": grandchild.pid, "ports": ports,
         "args": args, "env": dict(os.environ)}}
with open("stub.tmp", "w") as out:
    json.dump(state, out)
os.replace("stub.tmp", "stub.json")

deadline = time.monotonic() + 300
while time.monotonic() < deadline:
    if os.path.exists("crash"):
        os._exit(3)
    time.sleep(0.05)
"""


def _executable(path: Path, body: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body.format(python=sys.executable), encoding="utf-8")
    path.chmod(0o755)


def _checkout(root: Path, venv: bool = True) -> Path:
    """A folder that looks enough like a checkout to the script."""
    (root / "dev").mkdir(parents=True, exist_ok=True)
    shutil.copyfile(SCRIPT, root / "dev" / SCRIPT.name)
    if venv:
        _executable(root / ".venv" / "bin" / "reflex", STUB_REFLEX)
        _executable(root / ".venv" / "bin" / "python", FAKE_PYTHON)
    return root


def _free_ports() -> tuple[int, int]:
    with socket.socket() as one, socket.socket() as two:
        one.bind(("127.0.0.1", 0))
        two.bind(("127.0.0.1", 0))
        return one.getsockname()[1], two.getsockname()[1]


def _alive(pid: int) -> bool:
    """A zombie counts as gone."""
    result = subprocess.run(
        ["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True, timeout=10
    )
    return bool(result.stdout.strip()) and not result.stdout.strip().startswith("Z")


def _until(condition: Callable[[], object], what: str) -> None:
    deadline = time.monotonic() + DEADLINE
    while not condition():
        assert time.monotonic() < deadline, f"timed out waiting for {what}"
        time.sleep(0.05)


class Run:
    def __init__(self, root: Path, process: subprocess.Popen[bytes], log: Path) -> None:
        self.root, self.process, self.log = root, process, log

    def output(self) -> str:
        return self.log.read_text(encoding="utf-8", errors="replace")

    def ready(self) -> dict:
        """Wait for the URL to be printed; return what the stub saw."""

        def up() -> bool:
            assert self.process.poll() is None, self.output()
            return "Qualify está lista" in self.output()

        _until(up, "the app")
        return json.loads((self.root / "stub.json").read_text(encoding="utf-8"))

    def exit_code(self) -> int:
        return self.process.wait(timeout=DEADLINE)


@pytest.fixture
def start(tmp_path: Path) -> Iterator[Callable[..., Run]]:
    bin_dir = tmp_path / "bin"
    _executable(bin_dir / "docker", FAKE_DOCKER)
    _executable(bin_dir / "git", FAKE_GIT)
    runs: list[Run] = []

    def _start(
        *args: str,
        root: Path | None = None,
        ports: tuple[int, int] | None = None,
        popen: dict | None = None,
        prefix: list[str] | None = None,
        **extra: str,
    ) -> Run:
        root = root or _checkout(tmp_path / "Qualify")
        (root / "stub.json").unlink(missing_ok=True)
        log = tmp_path / f"run-{len(runs)}.log"
        if ports != ():
            frontend, backend = ports or _free_ports()
            args = (*args, "--frontend-port", str(frontend), "--backend-port", str(backend))
        env = {
            "PATH": f"{bin_dir}{os.pathsep}/bin{os.pathsep}/usr/bin",
            "FAKE_LOG": str(tmp_path / "docker.log"),
            "QUALIFY_LOCAL_APP_STATE_DIR": str(tmp_path / "state"),
            "QUALIFY_LOCAL_APP_GRACE": "1",
            "PYTHONIOENCODING": "utf-8",
            **extra,
        }
        with log.open("wb") as out:
            streams = {"stdin": subprocess.DEVNULL, "stdout": out, "stderr": out}
            process = subprocess.Popen(
                [*(prefix or []), sys.executable, str(root / "dev" / SCRIPT.name), *args],
                env=env,
                **{**streams, "start_new_session": True, **(popen or {})},
            )
        runs.append(Run(root, process, log))
        return runs[-1]

    yield _start
    for run in runs:
        if run.process.poll() is None:
            run.process.kill()
            run.process.wait(timeout=DEADLINE)
    # A failing test must not leave its stub processes behind.
    for state in tmp_path.glob("*/stub.json"):
        seen = json.loads(state.read_text(encoding="utf-8"))
        for pid in (seen["pid"], seen["grandchild"]):
            if _alive(pid):
                os.kill(pid, signal.SIGKILL)


def _gone(seen: dict) -> None:
    pids = [seen["pid"], seen["grandchild"]]
    _until(lambda: not any(map(_alive, pids)), f"processes {pids} to end")


def _records(tmp_path: Path) -> list[Path]:
    return sorted((tmp_path / "state").glob("instance-*.json"))


@pytest.mark.parametrize("signum", [signal.SIGINT, signal.SIGTERM, signal.SIGHUP])
def test_a_signal_leaves_no_process(start, tmp_path: Path, signum: int) -> None:  # noqa: ANN001
    run = start()
    seen = run.ready()

    run.process.send_signal(signum)

    assert run.exit_code() == 0, run.output()
    _gone(seen)
    assert _records(tmp_path) == []
    assert "siguen encendidos" in run.output()
    assert "just down" in run.output()


def test_a_second_ctrl_c_does_not_stop_the_cleanup(start) -> None:  # noqa: ANN001
    run = start(STUB_STUBBORN="1")
    seen = run.ready()

    run.process.send_signal(signal.SIGINT)
    _until(lambda: "Cerrando" in run.output(), "the cleanup to begin")
    run.process.send_signal(signal.SIGINT)

    assert run.exit_code() == 0, run.output()
    _gone(seen)


#: Stands for `just`: it owns the terminal, so only it gets the kernel's SIGHUP on a close,
#: and it does not pass it on.
JUST = """import signal, subprocess, sys
signal.signal(signal.SIGHUP, lambda *_: None)
child = subprocess.Popen(sys.argv[1:])
sys.exit(child.wait())
"""


@pytest.mark.parametrize("behind_just", [False, True])
def test_closing_the_terminal_leaves_no_process(start, behind_just: bool) -> None:  # noqa: ANN001
    import fcntl
    import pty
    import termios

    master, slave = pty.openpty()
    run = start(
        STUB_STUBBORN="1",
        popen={
            "stdin": slave,
            "stdout": slave,
            "stderr": slave,
            "preexec_fn": lambda: fcntl.ioctl(0, termios.TIOCSCTTY, 0),
        },
        prefix=[sys.executable, "-c", JUST] if behind_just else [],
    )
    os.close(slave)
    printed = b""
    deadline = time.monotonic() + DEADLINE
    while "Qualify está lista".encode() not in printed:
        assert time.monotonic() < deadline, printed
        if select.select([master], [], [], 0.1)[0]:
            printed += os.read(master, 4096)
    seen = json.loads((run.root / "stub.json").read_text(encoding="utf-8"))

    os.close(master)  # the kernel sends SIGHUP and every later write fails

    assert run.exit_code() == 0
    _gone(seen)


def test_a_killed_supervisor_leaves_no_process_and_no_refusal(start, tmp_path: Path) -> None:  # noqa: ANN001
    run = start(STUB_STUBBORN="1")
    seen = run.ready()

    run.process.kill()
    run.process.wait(timeout=DEADLINE)

    _gone(seen)
    assert len(_records(tmp_path)) == 1  # nobody removed it
    again = start()
    again.ready()
    assert len(_records(tmp_path)) == 1


def test_a_crash_of_the_app_ends_the_command_and_the_rest(start) -> None:  # noqa: ANN001
    run = start()
    seen = run.ready()

    (run.root / "crash").touch()

    assert run.exit_code() == 3, run.output()
    _gone(seen)


def test_a_second_instance_is_refused(start, tmp_path: Path) -> None:  # noqa: ANN001
    first = start()
    seen = first.ready()

    second = start(root=_checkout(tmp_path / "otro"))

    assert second.exit_code() != 0
    assert str(first.root) in second.output()
    assert str(seen["ports"][0]) in second.output()
    assert "--otra" in second.output()
    assert not (second.root / "stub.json").exists()
    assert first.process.poll() is None


def test_otra_starts_a_second_instance_on_free_ports(start, tmp_path: Path) -> None:  # noqa: ANN001
    first = start().ready()

    second = start("--otra", root=_checkout(tmp_path / "otro"), ports=()).ready()

    assert not set(first["ports"]) & set(second["ports"])


def test_the_same_folder_is_refused_even_with_otra(start) -> None:  # noqa: ANN001
    first = start()
    first.ready()

    second = start("--otra")

    assert second.exit_code() != 0
    assert "esta misma carpeta" in second.output()
    assert first.process.poll() is None


def test_two_simultaneous_starts_leave_one_app(start, tmp_path: Path) -> None:  # noqa: ANN001
    runs = [start(root=_checkout(tmp_path / name)) for name in ("uno", "dos")]

    _until(lambda: any(run.process.poll() is not None for run in runs), "one refusal")
    refused = [run for run in runs if run.process.poll() is not None]

    assert len(refused) == 1
    assert "Ya hay una app" in refused[0].output()
    next(run for run in runs if run not in refused).ready()


def test_a_port_taken_by_something_else_is_left_alone(start) -> None:  # noqa: ANN001
    with socket.socket() as other:
        other.bind(("127.0.0.1", 0))
        other.listen()
        port = other.getsockname()[1]

        run = start(ports=(port, _free_ports()[1]))

        assert run.exit_code() != 0
        assert str(port) in run.output()
        assert "--otra" in run.output()
        with socket.create_connection(("127.0.0.1", port), timeout=5):
            pass


def test_the_app_gets_safe_mode_and_nothing_inherited(start) -> None:  # noqa: ANN001
    seen = start(
        REFLEX_ENV_FILE=".env",
        REFLEX_API_URL="https://elsewhere.invalid",
        REFLEX_DEPLOY_URL="https://elsewhere.invalid",
        QUALIFY_LOCAL_ENV_FILE=".env",
    ).ready()

    env = seen["env"]
    assert env["QUALIFY_LOCAL_ENV_FILE"] == "dev/safe.env"
    assert not {"REFLEX_ENV_FILE", "REFLEX_API_URL", "REFLEX_DEPLOY_URL"} & set(env)
    assert seen["args"][0] == "run"


def test_only_postgres_and_redis_are_started_without_recreating(start, tmp_path: Path) -> None:  # noqa: ANN001
    start().ready()

    log = (tmp_path / "docker.log").read_text(encoding="utf-8").splitlines()
    calls = [json.loads(line) for line in log]
    assert calls == [
        [["compose", "up", "-d", "--wait", "--no-recreate", "postgres", "redis"], "qualify"]
    ]


def test_render_is_added_by_its_flag(start, tmp_path: Path) -> None:  # noqa: ANN001
    start("--render").ready()

    args, _ = json.loads((tmp_path / "docker.log").read_text(encoding="utf-8").splitlines()[0])
    assert args[:3] == ["compose", "--profile", "render"]
    assert args[-3:] == ["postgres", "redis", "render"]


def test_a_worktree_uses_the_main_checkout_venv_and_compose_project(  # noqa: ANN201
    start,  # noqa: ANN001
    tmp_path: Path,
):
    main = _checkout(tmp_path / "Qualify")
    worktree = _checkout(tmp_path / "rama", venv=False)
    for package in ("api", "shared"):
        (worktree / "packages" / package / "src").mkdir(parents=True)

    seen = start(root=worktree, FAKE_GIT_COMMON=str(main / ".git")).ready()

    path = seen["env"]["PYTHONPATH"].split(os.pathsep)
    assert path[:3] == [
        str(worktree),
        str(worktree / "packages" / "api" / "src"),
        str(worktree / "packages" / "shared" / "src"),
    ]
    call = (tmp_path / "docker.log").read_text(encoding="utf-8").splitlines()[0]
    assert json.loads(call)[1] == "qualify"
    assert not (worktree / ".venv").exists()


def test_without_a_venv_it_says_what_to_do(start, tmp_path: Path) -> None:  # noqa: ANN001
    run = start(root=_checkout(tmp_path / "sin", venv=False))

    assert run.exit_code() != 0
    assert "just actualizar" in run.output()
    assert _records(tmp_path) == []


def test_docker_failing_stops_before_the_app(start, tmp_path: Path) -> None:  # noqa: ANN001
    run = start(FAKE_DOCKER_EXIT="1")

    assert run.exit_code() != 0
    assert "Docker" in run.output()
    assert not (run.root / "stub.json").exists()
    assert _records(tmp_path) == []


def test_a_database_behind_is_reported_and_not_migrated(start) -> None:  # noqa: ANN001
    run = start(FAKE_DB="behind")

    run.ready()

    assert "just dev" in run.output()


def test_the_recipes_run_the_script() -> None:
    justfile = (SCRIPT.parents[1] / "justfile").read_text(encoding="utf-8")

    assert '"$p" dev/local-app.py {{args}}' in justfile
    assert '"$p" dev/local-app.py --render {{args}}' in justfile
