"""`just app` (dev/local-app.py, m-25398464) with a fake `docker` and a stub `reflex`.

The stub serves both ports and starts a grandchild, as Reflex starts node. Nothing here
reaches Docker, Reflex or the network outside localhost.
"""

from __future__ import annotations

import ast
import json
import os
import random
import re
import select
import shutil
import signal
import socket
import subprocess
import sys
import time
from collections.abc import Callable, Iterator
from contextlib import suppress
from pathlib import Path

import pytest

if sys.platform != "win32":
    import fcntl

SCRIPT = Path(__file__).resolve().parents[3] / "dev" / "local-app.py"
TESTDB = SCRIPT.parents[1] / "testing" / "testdb.py"
DEADLINE = 30.0
#: Stand for 3000 and 8000 in the copied script: two suites on one machine must not share
#: them. Below the ports the system hands out.
FRONTEND = random.randrange(10000, 20000)
DEFAULT_PORTS = (FRONTEND, FRONTEND + 10000)

pytestmark = pytest.mark.skipif(
    sys.platform == "win32", reason="POSIX process groups and shebangs; Windows is untested"
)

FAKE_DOCKER = """#!{python}
import json, os, sys
with open(os.environ["FAKE_LOG"], "a") as log:
    log.write(json.dumps([sys.argv[1:], os.environ.get("COMPOSE_PROJECT_NAME")]) + "\\n")
if os.environ.get("FAKE_DOCKER_HANG"):
    import time
    open(os.environ["FAKE_DOCKER_HANG"], "w").close()
    time.sleep(30)
sys.exit(int(os.environ.get("FAKE_DOCKER_EXIT", "0")))
"""

FAKE_GIT = """#!{python}
import os, sys
common = os.environ.get("FAKE_GIT_COMMON")
if not common:
    sys.exit(128)
print(common)
"""

#: Stands for the venv's python: the database check, and `worktree_db.py worktree-db`.
FAKE_PYTHON = """#!{python}
import os, sys, time
if "worktree-db" in sys.argv:
    with open(os.environ["FAKE_LOG"] + ".db", "a") as log:
        log.write("ensure\\n")
    hanging = os.environ.get("FAKE_ENSURE_HANG")
    if hanging:
        open(hanging, "w").close()
        time.sleep(60)
    if os.environ.get("FAKE_REDIS_URL") and "--redis-a" in sys.argv:
        with open(sys.argv[sys.argv.index("--redis-a") + 1], "w") as out:
            out.write(os.environ["FAKE_REDIS_URL"])
    sys.exit(int(os.environ.get("FAKE_ENSURE_EXIT", "0")))
waiting = os.environ.get("FAKE_DB_WAIT")
if waiting:
    open(waiting, "w").close()
    while not os.path.exists(waiting + ".go"):
        time.sleep(0.05)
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
    source = SCRIPT.read_text(encoding="utf-8")
    real = "DEFAULT_PORTS = (3000, 8000)"
    assert source.count(real) == 1
    copy = source.replace(real, f"DEFAULT_PORTS = {DEFAULT_PORTS}")
    (root / "dev" / SCRIPT.name).write_text(copy, encoding="utf-8")
    for relative in ("dev/worktree_db.py", "testing/testdb.py"):
        (root / relative).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(SCRIPT.parents[1] / relative, root / relative)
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
        python: str = sys.executable,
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
                [*(prefix or []), python, str(root / "dev" / SCRIPT.name), *args],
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
            # It may end by itself between the question and the signal.
            with suppress(ProcessLookupError):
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
    _until(lambda: not _records(tmp_path), "the guardian to remove the record")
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


@pytest.mark.parametrize(
    ("given", "seen"),
    [
        ({}, "redis://localhost:6379/17"),
        ({"QUALIFY_REDIS_URL": "redis://localhost:6379/3"}, "redis://localhost:6379/3"),
    ],
)
def test_a_worktree_app_gets_its_redis_unless_the_shell_has_one(
    start,  # noqa: ANN001
    tmp_path: Path,
    given: dict[str, str],
    seen: str,
) -> None:
    main = _checkout(tmp_path / "Qualify")
    worktree = _checkout(tmp_path / "rama", venv=False)
    assigned = "" if given else "redis://localhost:6379/17"

    env = start(
        root=worktree,
        FAKE_GIT_COMMON=str(main / ".git"),
        FAKE_REDIS_URL=assigned,
        **given,
    ).ready()["env"]

    assert env["QUALIFY_REDIS_URL"] == seen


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

    assert "corre `just migrate`" in run.output()


def test_the_recipes_run_the_script() -> None:
    justfile = (SCRIPT.parents[1] / "justfile").read_text(encoding="utf-8")

    assert 'exec "$p" dev/local-app.py {{args}}' in justfile
    assert 'exec "$p" dev/local-app.py --render {{args}}' in justfile


def test_the_script_needs_nothing_newer_than_python_3_9() -> None:
    """The recipe takes whatever `python3` is on PATH; macOS ships 3.9."""
    source = SCRIPT.read_text(encoding="utf-8")

    ast.parse(source, feature_version=(3, 9))
    assert "strict=" not in source


def test_it_runs_on_the_old_system_python(start) -> None:  # noqa: ANN001
    old = "/usr/bin/python3"
    probe = "import sys; sys.exit(sys.version_info >= (3, 10))"
    if not os.path.exists(old) or subprocess.run([old, "-c", probe], timeout=60).returncode:
        pytest.skip("no Python older than 3.10 here")

    start(python=old).ready()


#: Stands for a parent of the supervisor that dies without passing anything on.
PARENT = """import subprocess, sys
sys.exit(subprocess.Popen(sys.argv[1:]).wait())
"""

#: Starts the supervisor only once its own parent is gone.
ORPHAN = """import os, subprocess, sys, time
if sys.argv[1] == "go":
    parent = int(sys.argv[2])
    while os.getppid() == parent:
        time.sleep(0.02)
    os.execv(sys.argv[3], sys.argv[3:])
subprocess.Popen([sys.executable, "-c", sys.argv[1], "go", str(os.getpid()), *sys.argv[1:]])
"""


def test_a_dead_parent_closes_the_app(start, tmp_path: Path) -> None:  # noqa: ANN001
    run = start(prefix=[sys.executable, "-c", PARENT])
    seen = run.ready()

    run.process.kill()
    run.process.wait(timeout=DEADLINE)

    _gone(seen)
    _until(lambda: not _records(tmp_path), "the record to go")


def test_a_parent_already_gone_at_start_does_not_close_the_app(start, tmp_path: Path) -> None:  # noqa: ANN001
    launcher = ORPHAN.replace('sys.argv[1], "go"', 'CODE, "go"')
    run = start(prefix=[sys.executable, "-c", f"CODE = {ORPHAN!r}\n{launcher}"])
    _until(lambda: "Qualify está lista" in run.output(), "the app")
    seen = json.loads((run.root / "stub.json").read_text(encoding="utf-8"))
    supervisor = json.loads(_records(tmp_path)[0].read_text(encoding="utf-8"))["pid"]
    try:
        # Several turns of the supervisor's loop.
        until = time.monotonic() + 1
        _until(lambda: time.monotonic() > until, "a second")
        assert _alive(seen["pid"])
        assert "Cerrando" not in run.output()
    finally:
        os.kill(supervisor, signal.SIGTERM)
    _gone(seen)


def test_records_that_vanish_or_are_half_written_are_ignored(start, tmp_path: Path) -> None:  # noqa: ANN001
    state = tmp_path / "state"
    state.mkdir()
    (state / "instance-1.json").symlink_to(state / "deleted-meanwhile")
    (state / "instance-2.json").write_text("", encoding="utf-8")
    (state / "instance-3.json").write_text('{"pid": 3, "po', encoding="utf-8")
    with (state / "instance-4.json").open("w+") as held:
        fcntl.flock(held, fcntl.LOCK_EX)

        start().ready()


def test_ctrl_c_while_the_containers_start_is_a_cancel(start, tmp_path: Path) -> None:  # noqa: ANN001
    started = tmp_path / "docker.started"
    run = start(FAKE_DOCKER_HANG=str(started))
    _until(started.exists, "docker")

    os.killpg(run.process.pid, signal.SIGINT)

    assert run.exit_code() == 0, run.output()
    assert "Cancelado. La app no se abrió." in run.output()
    assert "No pude" not in run.output()
    assert not (run.root / "stub.json").exists()


def test_ctrl_c_during_the_database_check_starts_nothing(start, tmp_path: Path) -> None:  # noqa: ANN001
    waiting = tmp_path / "db.waiting"
    run = start(FAKE_DB="behind", FAKE_DB_WAIT=str(waiting))
    _until(waiting.exists, "the check")

    run.process.send_signal(signal.SIGINT)
    Path(f"{waiting}.go").touch()

    assert run.exit_code() == 0, run.output()
    assert "Cancelado. La app no se abrió." in run.output()
    assert "Aviso" not in run.output()
    assert not (run.root / "stub.json").exists()


@pytest.mark.parametrize("extra", [(), ("--otra",)])
def test_a_restart_while_the_guardian_closes_is_told_so(  # noqa: ANN201
    start,  # noqa: ANN001
    tmp_path: Path,
    extra: tuple[str, ...],
):
    run = start(STUB_STUBBORN="1", QUALIFY_LOCAL_APP_GRACE="3")
    seen = run.ready()
    run.process.kill()
    run.process.wait(timeout=DEADLINE)

    again = start(*extra)

    assert again.exit_code() != 0, again.output()
    assert "se está cerrando" in again.output()
    assert "puerto" not in again.output()
    _gone(seen)
    _until(lambda: not _records(tmp_path), "the guardian to remove the record")


def test_the_backend_listens_on_this_machine_only(start) -> None:  # noqa: ANN001
    args = start().ready()["args"]

    assert args[args.index("--backend-host") + 1] == "127.0.0.1"


@pytest.mark.parametrize(
    ("extra", "advice"),
    [((), "y usa `just app --otra`"), (("--otra",), "para que yo busque uno libre")],
)
def test_a_busy_port_given_by_hand(start, extra: tuple[str, ...], advice: str) -> None:  # noqa: ANN001
    with socket.socket() as other:
        other.bind(("127.0.0.1", 0))
        other.listen()
        port = other.getsockname()[1]

        run = start(*extra, ports=(port, _free_ports()[1]))

        assert run.exit_code() != 0
        assert f"El puerto {port} está ocupado. Elige otro" in run.output()
        assert advice in run.output()
        assert "no arrancó" not in run.output()


def test_a_busy_default_port_says_how_to_find_the_program(start) -> None:  # noqa: ANN001
    with socket.socket() as other:
        other.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        other.bind(("127.0.0.1", FRONTEND))
        other.listen()
        run = start("--render", ports=())

        assert run.exit_code() != 0
        assert f"lsof -i :{FRONTEND}" in run.output()
        assert "just app-render --otra" in run.output()


def test_an_app_that_died_says_so_first_and_names_every_container(start) -> None:  # noqa: ANN001
    run = start("--render")
    run.ready()

    (run.root / "crash").touch()

    assert run.exit_code() == 3
    output = run.output()
    assert output.index("se cerró sola") < output.index("siguen encendidos")
    assert "Postgres, Redis y render siguen encendidos" in output


def test_the_login_hint_names_the_user_already_created(start) -> None:  # noqa: ANN001
    run = start()
    run.ready()

    assert "usa el usuario que ya creaste en esta carpeta, o crea uno en" in run.output()


def _worktree(start, tmp_path: Path, **extra: str) -> tuple[Run, Path, Path]:  # noqa: ANN001
    main = _checkout(tmp_path / "Qualify")
    worktree = _checkout(tmp_path / "rama", venv=False)
    run = start(root=worktree, FAKE_GIT_COMMON=str(main / ".git"), **extra)
    return run, main, worktree


def _ensured(tmp_path: Path) -> int:
    log = tmp_path / "docker.log.db"
    return len(log.read_text(encoding="utf-8").splitlines()) if log.exists() else 0


def test_from_a_worktree_the_app_gets_that_worktree_database(start, tmp_path: Path) -> None:  # noqa: ANN001
    run, _, worktree = _worktree(start, tmp_path, FAKE_DB="behind")

    env = run.ready()["env"]

    names = {value.rsplit("/", 1)[1] for key, value in env.items() if key.endswith("_DSN")}
    [name] = names
    assert name.startswith("qualify_wt_rama_")
    assert sum(key.endswith("_DSN") for key in env) == 9
    assert _ensured(tmp_path) == 1
    assert "Aviso" not in run.output()
    assert "con otro correo, o con el mismo y la misma contraseña" in run.output()


def test_the_main_checkout_stays_on_the_shared_database(start, tmp_path: Path) -> None:  # noqa: ANN001
    run = start()
    env = run.ready()["env"]

    assert "otro correo" not in run.output()
    assert not [key for key in env if key.endswith("_DSN")]
    assert _ensured(tmp_path) == 0


def test_a_worktree_database_that_fails_does_not_open_the_app(start, tmp_path: Path) -> None:  # noqa: ANN001
    run, _, worktree = _worktree(start, tmp_path, FAKE_ENSURE_EXIT="1")

    assert run.exit_code() != 0
    assert "No abro la app" in run.output()
    assert not (worktree / "stub.json").exists()
    assert _records(tmp_path) == []


def test_ctrl_c_while_the_database_is_created_is_a_cancel(start, tmp_path: Path) -> None:  # noqa: ANN001
    creating = tmp_path / "db.creating"
    run, _, worktree = _worktree(start, tmp_path, FAKE_ENSURE_HANG=str(creating))
    _until(creating.exists, "the creation")

    # To the supervisor alone, as a signal that does not come from the terminal.
    run.process.send_signal(signal.SIGINT)

    assert run.exit_code() == 0, run.output()
    assert "Cancelado. La app no se abrió." in run.output()
    assert "No abro la app" not in run.output()
    assert not (worktree / "stub.json").exists()


def _nine(tmp_path: Path) -> dict[str, str]:
    names = re.findall(r'^    "(QUALIFY_\w+_DSN)",$', TESTDB.read_text("utf-8"), re.MULTILINE)
    assert len(names) == 9
    return {name: "postgresql+psycopg://u:secret@localhost:5432/mine" for name in names}


def test_from_a_worktree_with_the_dsns_in_the_shell_nothing_changes(start, tmp_path: Path) -> None:  # noqa: ANN001
    mine = _nine(tmp_path)
    run, main, _ = _worktree(start, tmp_path, FAKE_DB="behind", **mine)

    env = run.ready()["env"]
    run.process.send_signal(signal.SIGINT)

    assert run.exit_code() == 0
    assert {key: env[key] for key in env if key.endswith("_DSN")} == mine
    assert _ensured(tmp_path) == 0
    assert "Para prepararla corre `just migrate` (" in run.output()
    assert f"`just down` en la carpeta principal: {main}" in run.output()
    assert "otro correo" not in run.output()


def test_from_a_worktree_a_partial_set_of_dsns_does_not_open_the_app(
    start,  # noqa: ANN001
    tmp_path: Path,
) -> None:
    mine = _nine(tmp_path)
    given = {"QUALIFY_APP_DSN": mine.pop("QUALIFY_APP_DSN")}
    run, _, worktree = _worktree(start, tmp_path, **given)

    assert run.exit_code() != 0
    assert all(name in run.output() for name in mine)
    assert "secret" not in run.output()
    assert not (worktree / "stub.json").exists()
    assert not (tmp_path / "docker.log").exists()
