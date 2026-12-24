#!/usr/bin/env python3
"""`just app` / `just app-render` (m-25398464): the local app in safe mode, closed cleanly.

Starts Postgres and Redis (and the render service), then `reflex run` with
`dev/safe.env`, and takes every process of the app down when the command ends, however it
ends. One app per machine unless `--otra`. It never stops containers, and in the main
checkout never migrates or seeds; from a worktree it prepares that worktree's own database
(`worktree_db.py`). Standard library only: runs outside any venv. The Windows branches are
untested.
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
import tempfile
import time
import urllib.request
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import IO

from worktree_db import (
    WINDOWS,
    Refusal,
    code_path,
    database_name,
    dsns,
    is_worktree,
    main_checkout,
    require_dsns,
    say,
    shell_sets_dsn,
    venv_tool,
)

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_PORTS = (3000, 8000)
DROPPED = ("REFLEX_ENV_FILE", "REFLEX_API_URL", "REFLEX_DEPLOY_URL")
# The fake sign-in keeps its users outside the database; their businesses are inside it.
NEW_DATABASE = (
    "Si la base es nueva o la recreaste, vuelve a registrarte: con otro correo, o con el mismo "
    "y la misma contraseña. Los negocios de los usuarios anteriores no están en ella.\n"
)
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
    """The records still locked, by a supervisor or its guardian. The others are removed."""
    live = []
    for path in directory.glob("instance-*.json"):
        try:
            file = path.open("r+", encoding="utf-8")
        except FileNotFoundError:  # its owner just removed it
            continue
        with file:
            stale = lock(file, wait=False)
            if not stale:
                file.seek(0)
                try:
                    live.append(json.loads(file.read()))
                except ValueError:  # half written
                    pass
        if stale:
            path.unlink(missing_ok=True)
    return live


def closing(instance: dict) -> bool:
    """Still locked but its supervisor is gone: the guardian is closing the app."""
    if WINDOWS:  # there `os.kill(pid, 0)` is not a harmless question
        return False
    try:
        os.kill(instance["pid"], 0)
    except ProcessLookupError:
        return True
    except PermissionError:
        pass
    return False


def port_in_use(port: int) -> bool:
    for host in ("127.0.0.1", "::1"):
        try:
            with socket.create_connection((host, port), timeout=1):
                return True
        except OSError:
            pass
    return False


def recipe(options: argparse.Namespace) -> str:
    return "just app-render" if options.render else "just app"


def busy_port(options: argparse.Namespace, port: int, given: bool) -> Refusal:
    if given:
        then = "" if options.otra else f" y usa `{recipe(options)} --otra`"
        return Refusal(
            f"El puerto {port} está ocupado. Elige otro, o quita `--frontend-port` y "
            f"`--backend-port`{then} para que yo busque uno libre."
        )
    find = "" if WINDOWS else f"Para ver cuál es: `lsof -i :{port}`.\n"
    return Refusal(
        f"El puerto {port} ya está ocupado por un programa que este comando no arrancó "
        f"(puede ser una app vieja). No lo voy a cerrar.\n{find}"
        f"Ciérralo tú, o usa `{recipe(options)} --otra` para abrir en otros puertos."
    )


def choose_ports(options: argparse.Namespace, live: list[dict]) -> tuple[int, int]:
    taken = {port for instance in live for port in instance["ports"]}
    given = (options.frontend_port, options.backend_port)
    wanted = (given[0] or DEFAULT_PORTS[0], given[1] or DEFAULT_PORTS[1])
    busy = [port for port in wanted if port in taken or port_in_use(port)]
    if not busy:
        return wanted
    if not options.otra or any(given):
        raise busy_port(options, busy[0], any(given))
    for offset in range(10, 500, 10):
        ports = (DEFAULT_PORTS[0] + offset, DEFAULT_PORTS[1] + offset)
        if not any(port in taken or port_in_use(port) for port in ports):
            return ports
    raise Refusal("No encontré puertos libres.")


@contextmanager
def instance(options: argparse.Namespace) -> Iterator[tuple[tuple[int, int], Path, IO[str]]]:
    """Hold this app's record, locked, while it runs. Yields its ports and the record."""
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
                if closing(other):
                    where = "de esta misma carpeta" if same else f"de {other['folder']}"
                    raise Refusal(
                        f"La app {where} se está cerrando. Espera unos segundos y vuelve a "
                        "intentarlo."
                    )
                where = "esta misma carpeta" if same else other["folder"]
                hint = (
                    "Úsala, o ciérrala en su terminal con Ctrl+C."
                    if same
                    else f"Úsala, o usa `{recipe(options)} --otra` para abrir una segunda."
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
        yield ports, path, record
    finally:
        record.close()
        path.unlink(missing_ok=True)


# -- this checkout's tools ---------------------------------------------------------------


def elsewhere() -> str:
    """Says where `just` must run when this folder's compose project is not the one used."""
    main = main_checkout()
    if os.path.normcase(str(main)) == os.path.normcase(str(ROOT)):
        return ""
    return f" en la carpeta principal: {main}"


def app_env() -> dict[str, str]:
    env = {name: value for name, value in os.environ.items() if name not in DROPPED}
    env["QUALIFY_LOCAL_ENV_FILE"] = "dev/safe.env"
    # This folder's code first: a borrowed venv has the main checkout's installed.
    env["PYTHONPATH"] = code_path(ROOT, env.get("PYTHONPATH", ""))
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


def ensure_database(env: dict[str, str], asked_to_stop: Callable[[], bool]) -> None:
    """This worktree's own database, created or upgraded before the app opens. Puts its
    Redis URL in `env`, unless the shell already set one."""
    with tempfile.TemporaryDirectory(prefix="qualify-app-") as folder:
        url_file = Path(folder) / "redis"
        _prepare(env, asked_to_stop, url_file)
        if url_file.is_file() and (url := url_file.read_text(encoding="utf-8")):
            env["QUALIFY_REDIS_URL"] = url


def _prepare(env: dict[str, str], asked_to_stop: Callable[[], bool], url_file: Path) -> None:
    script = str(Path(__file__).with_name("worktree_db.py"))
    command = [sys.executable, script, "worktree-db", "--redis-a", str(url_file)]
    process = subprocess.Popen(command, cwd=ROOT, env=env)
    passed_on = False
    while process.poll() is None:
        # A signal may reach only this process; the other must unwind too.
        if asked_to_stop() and not passed_on:
            passed_on = True
            if WINDOWS:
                process.terminate()
            else:
                process.send_signal(signal.SIGINT)
        time.sleep(0.1)
    if process.returncode != 0:
        raise Refusal("No abro la app: la base de este worktree no está lista (mira arriba).")


def database_ready(env: dict[str, str]) -> bool:
    """Read only: this command never migrates a database."""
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
    return state == "ok"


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


def guardian(record: str) -> int:
    """Closes the app's group if the supervisor dies without doing it (SIGKILL).

    Reads the group id, then waits: "done" is a clean exit, end of file is a death. It
    inherits the locked record, so the instance stays taken until the app is closed.
    """
    for name in ("SIGINT", "SIGTERM", "SIGHUP"):
        if hasattr(signal, name):
            signal.signal(getattr(signal, name), signal.SIG_IGN)
    pgid = sys.stdin.readline().strip()
    if pgid and sys.stdin.readline().strip() != "done":
        if stop_group(int(pgid)):
            Path(record).unlink(missing_ok=True)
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


def supervise(
    ports: tuple[int, int],
    env: dict[str, str],
    asked_to_stop: Callable[[], bool],
    record: tuple[Path, IO[str]],
    render: bool,
    own_database: bool,
) -> int:
    """Run Reflex until a signal, its terminal closing or its own death, then leave none of
    its processes."""
    frontend, backend = ports
    command = [venv_tool("reflex"), "run"]
    command += ["--frontend-port", str(frontend), "--backend-port", str(backend)]
    command += ["--backend-host", "127.0.0.1"]  # signup is open: this machine only
    path, locked = record
    inherit = {} if WINDOWS else {"pass_fds": (locked.fileno(),)}
    watcher = subprocess.Popen(
        [sys.executable, str(Path(__file__).resolve()), "--guardian", str(path)],
        stdin=subprocess.PIPE,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        text=True,
        **inherit,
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
        while app.poll() is None and not (asked_to_stop() or hung_up(terminals)):
            if not ready and answers(f"http://localhost:{backend}/ping"):
                ready = answers(f"http://localhost:{frontend}/login")
                if ready:
                    say(
                        f"\nQualify está lista en http://localhost:{frontend} "
                        f"({time.monotonic() - started:.0f} s).\n"
                        "Para entrar, usa el usuario que ya creaste en esta carpeta, o crea "
                        f"uno en http://localhost:{frontend}/registro\n"
                        f"{NEW_DATABASE if own_database else ''}"
                        "Modo seguro: nada se publica, se envía ni se cobra.\n"
                        "Ciérrala con Ctrl+C."
                    )
            time.sleep(0.2)
    finally:
        # Read before closing: afterwards the app is dead either way.
        died = app is not None and app.poll() is not None and not asked_to_stop()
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
    say("La app se cerró sola; el motivo está arriba." if died else "App cerrada.")
    services = "Postgres, Redis y render" if render else "Postgres y Redis"
    say(f"{services} siguen encendidos; para apagarlos, corre `just down`{elsewhere()}.")
    return (app.returncode or 1) if died else 0


def main() -> int:
    if sys.argv[1:2] == ["--guardian"]:
        return guardian(sys.argv[2])
    parent = os.getppid()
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

    def asked_to_stop() -> bool:
        # A new parent means ours died without passing its signal on.
        if os.getppid() != parent:
            stop.append(0)
        return bool(stop)

    def cancelled() -> int:
        say("Cancelado. La app no se abrió.")
        return 0

    try:
        env = app_env()
        venv_tool("reflex")
        worktree = is_worktree()
        if worktree and shell_sets_dsn(os.environ):
            require_dsns()
        with instance(options) as (ports, path, record):
            try:
                start_containers(options.render)
            except Refusal:
                if not asked_to_stop():  # the same Ctrl+C that ended docker
                    raise
            if asked_to_stop():
                return cancelled()
            own_database = worktree and not shell_sets_dsn(os.environ)
            if own_database:
                try:
                    ensure_database(env, asked_to_stop)
                except Refusal:
                    if not asked_to_stop():
                        raise
                if asked_to_stop():
                    return cancelled()
                env.update(dsns(database_name()))
            else:
                ready = database_ready(env)
                if asked_to_stop():
                    return cancelled()
                if not ready:
                    say(
                        "Aviso: la base de datos no está lista o le faltan cambios. La app abre, "
                        "pero puede fallar.\nPara prepararla corre `just migrate` (no lo hago "
                        "solo: la base es compartida)."
                    )
            return supervise(
                ports, env, asked_to_stop, (path, record), options.render, own_database
            )
    except Refusal as refusal:
        say(str(refusal))
        return 1


if __name__ == "__main__":
    sys.exit(main())
