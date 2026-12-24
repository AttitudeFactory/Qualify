#!/usr/bin/env python3
"""`just app` / `just app-render` (m-25398464): the local app in safe mode, closed cleanly.

Starts Postgres and Redis (and the render service), then `reflex run` with
`dev/safe.env`, and takes every process of the app down when the command ends, however it
ends. One app per machine unless `--otra`. It never migrates, seeds or stops containers.
Standard library only: runs outside any venv. The Windows branches are untested.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import select
import signal
import socket
import subprocess
import sys
import time
import urllib.request
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import IO

WINDOWS = sys.platform == "win32"
ROOT = Path(__file__).resolve().parents[1]
DEFAULT_PORTS = (3000, 8000)
DROPPED = ("REFLEX_ENV_FILE", "REFLEX_API_URL", "REFLEX_DEPLOY_URL")
#: Run with the venv's python. Reads only.
DB_CHECK = """
import os
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine, text

url = os.environ.get(
    "QUALIFY_MIGRATION_DSN", "postgresql+psycopg://qualify_owner:dev_only@localhost:5432/qualify"
)
with create_engine(url, connect_args={"connect_timeout": 5}).connect() as connection:
    rows = connection.execute(text("select version_num from alembic_version"))
    applied = {row[0] for row in rows}
scripts = ScriptDirectory.from_config(Config("alembic.ini"))
known = {revision.revision for revision in scripts.walk_revisions()}
# A database ahead of this branch is not behind it.
print("behind" if applied <= known and set(scripts.get_heads()) - applied else "ok")
"""


class Refusal(Exception):
    """Why the app does not start. The message is printed."""


def say(message: str) -> None:
    """Straight to the descriptor: a closed terminal must not break the cleanup."""
    try:
        encoding = sys.stdout.encoding or "utf-8"
        os.write(1, f"{message}\n".encode(encoding, errors="replace"))
    except OSError:
        pass


# -- one app per machine -----------------------------------------------------------------


def state_dir() -> Path:
    """Per user, outside every checkout."""
    given = os.environ.get("QUALIFY_LOCAL_APP_STATE_DIR")
    if given:
        return Path(given)
    base = os.environ.get("LOCALAPPDATA" if WINDOWS else "XDG_STATE_HOME")
    return (Path(base) if base else Path.home() / ".local" / "state") / "qualify-local-app"


def lock(file: IO[str], wait: bool) -> bool:
    """An OS lock: it goes away with its process, however that process ends."""
    if WINDOWS:
        import msvcrt

        file.seek(1 << 20)  # past the content, which others must still read
        while True:
            try:
                msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
                return True
            except OSError:
                if not wait:
                    return False
                time.sleep(0.2)
    import fcntl

    try:
        fcntl.flock(file, fcntl.LOCK_EX | (0 if wait else fcntl.LOCK_NB))
    except BlockingIOError:
        return False
    return True


def live_instances(directory: Path) -> list[dict]:
    """The records still locked by their supervisor. The others are removed."""
    live = []
    for path in directory.glob("instance-*.json"):
        with path.open("r+", encoding="utf-8") as file:
            stale = lock(file, wait=False)
            if not stale:
                file.seek(0)
                live.append(json.load(file))
        if stale:
            path.unlink(missing_ok=True)
    return live


def port_in_use(port: int) -> bool:
    for host in ("127.0.0.1", "::1"):
        try:
            with socket.create_connection((host, port), timeout=1):
                return True
        except OSError:
            pass
    return False


def choose_ports(options: argparse.Namespace, live: list[dict]) -> tuple[int, int]:
    taken = {port for instance in live for port in instance["ports"]}
    given = (options.frontend_port, options.backend_port)
    wanted = tuple(port or default for port, default in zip(given, DEFAULT_PORTS, strict=True))
    busy = [port for port in wanted if port in taken or port_in_use(port)]
    if not busy:
        return wanted[0], wanted[1]
    if not options.otra or any(given):
        raise Refusal(
            f"El puerto {busy[0]} ya está ocupado por un programa que este comando no "
            "arrancó (puede ser una app vieja). No lo voy a cerrar.\n"
            "Ciérralo tú, o usa `just app --otra` para abrir en otros puertos."
        )
    for offset in range(10, 500, 10):
        ports = (DEFAULT_PORTS[0] + offset, DEFAULT_PORTS[1] + offset)
        if not any(port in taken or port_in_use(port) for port in ports):
            return ports
    raise Refusal("No encontré puertos libres.")


@contextmanager
def instance(options: argparse.Namespace) -> Iterator[tuple[int, int]]:
    """Hold this app's record, locked, while it runs. Yields its ports."""
    directory = state_dir()
    directory.mkdir(parents=True, exist_ok=True)
    folder = os.path.normcase(str(ROOT))
    path = directory / f"instance-{os.getpid()}.json"
    # The registry lock makes "look, then write" one step for simultaneous starts.
    with (directory / "registry.lock").open("a+", encoding="utf-8") as registry:
        lock(registry, wait=True)
        live = live_instances(directory)
        for other in live:
            same = other["folder"] == folder
            if same or not options.otra:
                where = "esta misma carpeta" if same else other["folder"]
                hint = (
                    "Úsala, o ciérrala en su terminal con Ctrl+C."
                    if same
                    else "Úsala, o usa `just app --otra` para abrir una segunda."
                )
                raise Refusal(
                    f"Ya hay una app abierta desde {where}: "
                    f"http://localhost:{other['ports'][0]} (proceso {other['pid']}).\n{hint}"
                )
        ports = choose_ports(options, live)
        record = path.open("w+", encoding="utf-8")
        lock(record, wait=True)
        json.dump({"pid": os.getpid(), "ports": ports, "folder": folder}, record)
        record.flush()
    try:
        yield ports
    finally:
        record.close()
        path.unlink(missing_ok=True)


# -- this checkout's tools ---------------------------------------------------------------


def main_checkout() -> Path:
    """The checkout that owns the venv and the compose project, seen from any worktree."""
    try:
        result = subprocess.run(
            ["git", "rev-parse", "--git-common-dir"], cwd=ROOT, capture_output=True, text=True
        )
    except OSError:
        return ROOT
    if result.returncode != 0:
        return ROOT
    return (ROOT / result.stdout.strip()).resolve().parent


def venv_tool(name: str) -> str:
    """This folder's venv, else the main checkout's. Never creates or syncs one."""
    for checkout in (ROOT, main_checkout()):
        tool = checkout / ".venv" / ("Scripts" if WINDOWS else "bin") / name
        if tool.with_suffix(".exe" if WINDOWS else "").is_file():
            return str(tool)
    raise Refusal(
        "No encontré el entorno de Python (.venv) en esta carpeta ni en la principal.\n"
        "Corre `just actualizar` (o `just sync` en la carpeta principal) y vuelve a intentarlo."
    )


def app_env() -> dict[str, str]:
    env = {name: value for name, value in os.environ.items() if name not in DROPPED}
    env["QUALIFY_LOCAL_ENV_FILE"] = "dev/safe.env"
    # This folder's code first: a borrowed venv has the main checkout's installed.
    path = [str(ROOT), *sorted(str(source) for source in ROOT.glob("packages/*/src"))]
    env["PYTHONPATH"] = os.pathsep.join([*path, *filter(None, [env.get("PYTHONPATH")])])
    return env


def start_containers(render: bool) -> None:
    # A worktree would otherwise be its own compose project, fighting for the same ports.
    name = re.sub(r"[^a-z0-9_-]", "", main_checkout().name.lower()).lstrip("_-")
    env = {"COMPOSE_PROJECT_NAME": name, **os.environ}
    profile = ["--profile", "render"] if render else []
    services = ["postgres", "redis", *(["render"] if render else [])]
    # --no-recreate: the containers may be in use by someone else; `just up` updates them.
    command = ["docker", "compose", *profile, "up", "-d", "--wait", "--no-recreate", *services]
    try:
        code = subprocess.run(command, cwd=ROOT, env=env).returncode
    except OSError:
        code = 1
    if code != 0:
        raise Refusal(
            "No pude encender los contenedores. Revisa que Docker esté abierto y que sus "
            "puertos estén libres."
        )


def check_database(env: dict[str, str]) -> None:
    """A warning only: this command never migrates a database."""
    try:
        result = subprocess.run(
            [venv_tool("python"), "-c", DB_CHECK],
            cwd=ROOT,
            env=env,
            capture_output=True,
            text=True,
            timeout=30,
        )
        state = result.stdout.strip() if result.returncode == 0 else "unready"
    except (OSError, subprocess.TimeoutExpired):
        state = "unready"
    if state != "ok":
        say(
            "Aviso: la base de datos no está lista o le faltan cambios. La app abre, pero "
            "puede fallar.\nPara prepararla corre `just dev` (no lo hago solo: la base es "
            "compartida)."
        )


# -- the app's processes -----------------------------------------------------------------


def group_alive(pgid: int, reap: Callable[[], object]) -> bool:
    reap()
    try:
        os.killpg(pgid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:  # macOS: only zombies left, not yet reaped
        return True
    return True


def stop_group(pgid: int, reap: Callable[[], object] = lambda: None) -> bool:
    """Ask, insist, kill. True when nothing of the group is left."""
    if WINDOWS:
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(pgid)], capture_output=True)
        reap()
        return True
    grace = float(os.environ.get("QUALIFY_LOCAL_APP_GRACE", "10"))
    for signum, wait in (
        (signal.SIGINT, grace),
        (signal.SIGTERM, grace / 2),
        (signal.SIGKILL, grace),
    ):
        if not group_alive(pgid, reap):
            return True
        try:
            os.killpg(pgid, signum)
        except (ProcessLookupError, PermissionError):
            pass
        deadline = time.monotonic() + wait
        while time.monotonic() < deadline and group_alive(pgid, reap):
            time.sleep(0.05)
    return not group_alive(pgid, reap)


def guardian() -> int:
    """Closes the app's group if the supervisor dies without doing it (SIGKILL).

    Reads the group id, then waits: "done" is a clean exit, end of file is a death.
    """
    for name in ("SIGINT", "SIGTERM", "SIGHUP"):
        if hasattr(signal, name):
            signal.signal(getattr(signal, name), signal.SIG_IGN)
    pgid = sys.stdin.readline().strip()
    if pgid and sys.stdin.readline().strip() != "done":
        stop_group(int(pgid))
    return 0


def detached() -> dict:
    """Popen arguments for a process the terminal's signals do not reach."""
    if WINDOWS:
        return {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP}
    return {"start_new_session": True}


def answers(url: str) -> bool:
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(url, timeout=2) as response:
            return response.status == 200
    except OSError:
        return False


def hung_up(terminals: list[int]) -> bool:
    """True once the terminal closed. The kernel signals only its session leader (`just`,
    a script), which may not pass SIGHUP on."""
    if not terminals or not hasattr(select, "poll"):
        return False
    poller = select.poll()
    for descriptor in terminals:
        poller.register(descriptor, select.POLLOUT)
    return any(event & select.POLLHUP for _, event in poller.poll(0))


def supervise(ports: tuple[int, int], env: dict[str, str], stop: list[int]) -> int:
    """Run Reflex until a signal, its terminal closing or its own death, then leave none of
    its processes."""
    frontend, backend = ports
    command = [venv_tool("reflex"), "run"]
    command += ["--frontend-port", str(frontend), "--backend-port", str(backend)]
    watcher = subprocess.Popen(
        [sys.executable, str(Path(__file__).resolve()), "--guardian"],
        stdin=subprocess.PIPE,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        text=True,
        **detached(),
    )
    app = None
    clean = True
    started = time.monotonic()
    ready = False
    terminals = [descriptor for descriptor in (0, 1, 2) if os.isatty(descriptor)]
    try:
        app = subprocess.Popen(command, cwd=ROOT, env=env, stdin=subprocess.DEVNULL, **detached())
        watcher.stdin.write(f"{app.pid}\n")
        watcher.stdin.flush()
        while not stop and app.poll() is None:
            if hung_up(terminals):
                stop.append(0)
                break
            if not ready and answers(f"http://localhost:{backend}/ping"):
                ready = answers(f"http://localhost:{frontend}/login")
                if ready:
                    say(
                        f"\nQualify está lista en http://localhost:{frontend} "
                        f"({time.monotonic() - started:.0f} s).\n"
                        f"Para entrar, crea un usuario en http://localhost:{frontend}/registro "
                        "(modo seguro: nada se publica, se envía ni se cobra).\n"
                        "Ciérrala con Ctrl+C."
                    )
            time.sleep(0.2)
    finally:
        if app is not None:
            say("\nCerrando la app...")
            clean = stop_group(app.pid, app.poll)
        try:
            # Without "done" the guardian takes over what could not be closed.
            if clean:
                watcher.stdin.write("done\n")
            watcher.stdin.close()
        except OSError:
            pass
        watcher.wait()
    if not clean:
        say(f"No pude cerrar todos los procesos del grupo {app.pid}.")
        return 1
    say("App cerrada. Postgres y Redis siguen encendidos; para apagarlos: `just down`.")
    if stop:
        return 0
    say("La app se cerró sola; el motivo está arriba.")
    return app.returncode or 1


def main() -> int:
    if sys.argv[1:] == ["--guardian"]:
        return guardian()
    parser = argparse.ArgumentParser(prog="just app", description="La app local, en modo seguro.")
    parser.add_argument("--otra", action="store_true", help="abrir una segunda app")
    parser.add_argument("--render", action="store_true", help="encender también el servicio render")
    parser.add_argument("--frontend-port", type=int, help=f"por defecto {DEFAULT_PORTS[0]}")
    parser.add_argument("--backend-port", type=int, help=f"por defecto {DEFAULT_PORTS[1]}")
    options = parser.parse_args()

    stop: list[int] = []
    # The handlers only take note, so a second Ctrl+C cannot cut the cleanup short.
    for name in ("SIGINT", "SIGTERM", "SIGHUP", "SIGBREAK"):
        if hasattr(signal, name):
            signal.signal(getattr(signal, name), lambda signum, _: stop.append(signum))
    try:
        env = app_env()
        venv_tool("reflex")
        with instance(options) as ports:
            start_containers(options.render)
            if stop:
                return 0
            check_database(env)
            return supervise(ports, env, stop)
    except Refusal as refusal:
        say(str(refusal))
        return 1


if __name__ == "__main__":
    sys.exit(main())
