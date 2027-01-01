#!/usr/bin/env python3
"""One local Postgres database per git worktree (m-25398473).

The main checkout stays on `qualify`. A worktree gets `qualify_wt_<folder>_<hash>`, copied
from `qualify_template` (built with main's code) and migrated with the branch's. `just app`,
`migrate`, `seed`, `migrate-down` and `worktree-db` go through here. A worktree that runs
something also gets a Redis database of its own, noted in its database's comment (m-25398483).
Standard library only at import time, Python 3.9 included: psycopg, redis and alembic load
inside the venv's python.
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import re
import signal
import subprocess
import sys
import tarfile
import tempfile
import time
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, unquote, urlsplit

WINDOWS = sys.platform == "win32"
ROOT = Path(__file__).resolve().parents[1]
PREFIX_VAR = "QUALIFY_LOCAL_DB_PREFIX"
LOCAL_HOSTS = ("localhost", "127.0.0.1", "::1")
#: A DSN that urlsplit, SQLAlchemy and libpq all read the same way: one local host, at most one
#: `@` (before it) and no `#`. In any other shape one of them may see another server.
LOCAL_DSN = re.compile(
    r"[a-z0-9+]+://(?:[^@/?#]*@)?(?:localhost|127\.0\.0\.1|\[::1\])(?::[0-9]*)?"
    r"(?:/[^@?#]*)?(?:\?(?P<query>[^@#]*))?",
    re.IGNORECASE | re.ASCII,  # ASCII: ignoring case alone, `ſ` (U+017F) matches `s`
)
#: The only query keys a local DSN may carry. Anything else is refused, known or not: libpq and
#: the driver take `host`, `hostaddr`, `service` and `conninfo` from there, over the host shown.
SAFE_QUERY_KEYS = ("application_name", "connect_timeout", "sslmode")
NOT_LOCAL = "Solo trabajo con un Postgres de esta máquina."
#: 63 is Postgres's limit, and it cuts a longer name without saying so: keep room for `_new`.
MAX_NAME = 63 - len("_new")
REDIS_VAR = "QUALIFY_REDIS_URL"  # what the code reads
REDIS_SERVER_VAR = "QUALIFY_LOCAL_REDIS_URL"  # the server of these recipes (tests)
#: Below it: 0 the main checkout, 1-14 the pytest workers, 15 the tests.
FIRST_WORKTREE_REDIS = 16
#: The DSNs each step opens. A command of the developer's (or the app) may open any.
NEEDS = {
    "migrate": ("QUALIFY_MIGRATION_DSN",),
    "migrate-down": ("QUALIFY_MIGRATION_DSN",),
    "seed": ("QUALIFY_ADMIN_DSN", "QUALIFY_APP_DSN"),
}
#: What the recipes run in the main checkout, and the same steps with this python.
UV_COMMANDS = {
    "migrate": ["uv", "run", "alembic", "upgrade", "head"],
    "seed": ["uv", "run", "python", "-m", "qualify_api.seed"],
    "migrate-down": ["uv", "run", "alembic", "downgrade", "base"],
}
STEPS = {
    "migrate": ["-m", "alembic", "upgrade", "head"],
    "seed": ["-m", "qualify_api.seed"],
    "migrate-down": ["-m", "alembic", "downgrade", "base"],
}


class Refusal(Exception):
    """Why a command does not go on. The message is printed."""


def say(message: str) -> None:
    """Straight to the descriptor: a closed terminal must not break a cleanup."""
    try:
        encoding = sys.stdout.encoding or "utf-8"
        os.write(1, f"{message}\n".encode(encoding, errors="replace"))
    except OSError:
        pass


# -- this checkout ------------------------------------------------------------------------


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


def is_worktree() -> bool:
    return os.path.normcase(str(main_checkout())) != os.path.normcase(str(ROOT))


def venv_tool(name: str) -> str:
    """A tool of one venv: this folder's, else the main checkout's. Never creates or syncs one.

    Only a venv with `reflex` counts: `uv run --no-sync` in a worktree leaves one with `python`
    and no packages."""
    for checkout in (ROOT, main_checkout()):
        scripts = checkout / ".venv" / ("Scripts" if WINDOWS else "bin")
        if (scripts / ("reflex.exe" if WINDOWS else "reflex")).is_file():
            return str(scripts / name)
    raise Refusal(
        "No encontré el entorno de Python (.venv) en esta carpeta ni en la principal.\n"
        "Corre `just actualizar` (o `just sync` en la carpeta principal) y vuelve a intentarlo."
    )


def code_path(tree: Path, extra: str = "") -> str:
    """`tree`'s code first: a borrowed venv has the main checkout's installed."""
    path = [str(tree), *sorted(str(source) for source in tree.glob("packages/*/src"))]
    return os.pathsep.join([*path, *filter(None, [extra])])


# -- names and DSNs -----------------------------------------------------------------------


def _testdb() -> Any:
    sys.path.insert(0, str(ROOT / "testing"))
    try:
        import testdb
    finally:
        sys.path.pop(0)
    return testdb


def _prefix() -> str:
    prefix = os.environ.get(PREFIX_VAR) or "qualify"
    if not re.fullmatch(r"[a-z0-9_]{1,30}", prefix):
        raise Refusal(f"{PREFIX_VAR} solo admite a-z, 0-9 y _ (máximo 30).")
    return prefix


def database_name(root: Path | None = None, prefix: str | None = None) -> str:
    folder = (root or ROOT).resolve()
    head = f"{prefix or _prefix()}_wt_"
    digest = hashlib.sha256(os.path.normcase(str(folder)).encode("utf-8")).hexdigest()[:8]
    slug = re.sub(r"[^a-z0-9]+", "_", folder.name.lower()).strip("_")
    return f"{head}{slug[: MAX_NAME - len(head) - len(digest) - 1]}_{digest}"


def shell_sets_dsn(env: Mapping[str, str]) -> bool:
    """One DSN variable set is enough: the shell chooses, and nothing is created."""
    return any(name in env for name in _testdb().DSN_VARS)


def require_dsns(names: tuple[str, ...] | None = None) -> None:
    """With some DSN in the shell, the ones not set would fall back to `qualify`."""
    missing = [name for name in names or _testdb().DSN_VARS if not os.environ.get(name)]
    if missing:
        raise Refusal(
            "Tu terminal define solo algunas variables de base de datos. Faltan: "
            f"{', '.join(missing)}.\n"
            "Sin ellas se usaría `qualify`: no hice nada. Defínelas o quítalas todas."
        )


def dsns(database: str) -> dict[str, str]:
    testdb = _testdb()
    return {
        name: testdb.TEST_DEFAULTS[name].rsplit("/", 1)[0] + f"/{database}"
        for name in testdb.DSN_VARS
    }


def _without_dsns(error: Exception) -> str:
    """A driver's error text, without any connection string it may quote."""
    return re.sub(r"[a-z+]+://\S+", "<dsn>", str(error).strip())


def require_local(dsn: str) -> None:
    """Refuses a DSN, or a terminal, that could take the driver to another machine."""
    local = LOCAL_DSN.fullmatch(dsn)
    if not local:
        raise Refusal(NOT_LOCAL)
    for key, _ in parse_qsl(local["query"] or "", keep_blank_values=True):
        if key not in SAFE_QUERY_KEYS:
            allowed = ", ".join(SAFE_QUERY_KEYS)
            raise Refusal(f"{NOT_LOCAL} Después de «?», el DSN solo puede llevar: {allowed}.")
    # libpq takes from the environment what the DSN leaves unset: PGHOSTADDR moves the host,
    # and the file of a PGSERVICE can set `hostaddr`. An empty PGSERVICE is looked up too.
    if os.environ.get("PGHOSTADDR", "") not in ("", "127.0.0.1", "::1"):
        raise Refusal(f"{NOT_LOCAL} Quita la variable PGHOSTADDR de tu terminal.")
    if "PGSERVICE" in os.environ:
        raise Refusal(f"{NOT_LOCAL} Quita la variable PGSERVICE de tu terminal.")


def _branch_env() -> dict[str, str]:
    """The shell's environment, running this folder's code."""
    return {**os.environ, "PYTHONPATH": code_path(ROOT, os.environ.get("PYTHONPATH", ""))}


def _command_env(database_dsns: Mapping[str, str]) -> dict[str, str]:
    """For a command of the developer's: `uv run` inside it must use the borrowed venv as it is."""
    venv = Path(venv_tool("python")).parent
    return {
        **_branch_env(),
        **database_dsns,
        "PATH": f"{venv}{os.pathsep}{os.environ.get('PATH', '')}",
        "UV_PROJECT_ENVIRONMENT": str(venv.parent),
        "UV_NO_SYNC": "1",
    }


def _safe_env() -> dict[str, str]:
    """`dev/safe.env`: what builds a database never calls a vendor nor touches R2."""
    lines = (ROOT / "dev" / "safe.env").read_text(encoding="utf-8").splitlines()
    pairs = (line.split("=", 1) for line in lines if "=" in line and not line.startswith("#"))
    return {name.strip(): value.split(" #")[0].strip() for name, value in pairs}


# -- Postgres -----------------------------------------------------------------------------


def _connect(database: str) -> Any:
    import psycopg

    dsn = dsns(database)["QUALIFY_MIGRATION_DSN"]
    require_local(dsn)
    url = dsn.replace("+psycopg", "", 1)
    try:
        return psycopg.connect(url, autocommit=True, connect_timeout=5)
    except psycopg.OperationalError as error:
        raise Refusal(
            "No pude conectar con Postgres. Enciéndelo con `just up` en la carpeta principal: "
            f"{main_checkout()}\n{_without_dsns(error)}"
        ) from None


def _sql(connection: Any, statement: str, *names: str) -> None:
    """A statement with identifiers, which cannot be query parameters."""
    from psycopg import sql

    connection.execute(sql.SQL(statement).format(*map(sql.Identifier, names)))


def _admin(statement: str, *names: str) -> None:
    """On a connection of its own: the caller's may be the one an interruption broke."""
    with _connect("postgres") as connection:
        _sql(connection, statement, *names)


@contextmanager
def _server_lock() -> Iterator[Any]:
    """One preparation at a time on this server: two worktrees may start together."""
    with _connect("postgres") as connection:
        waiting = False
        while not connection.execute(
            "SELECT pg_try_advisory_lock(hashtext(%s))", [f"worktree-db:{_prefix()}"]
        ).fetchone()[0]:
            if not waiting:
                say("Esperando a que otro worktree termine de preparar su base...")
                waiting = True
            time.sleep(0.5)
        yield connection


def _exists(connection: Any, name: str) -> bool:
    query = "SELECT 1 FROM pg_database WHERE datname = %s"
    return connection.execute(query, [name]).fetchone() is not None


def _comment(connection: Any, name: str, content: dict) -> None:
    from psycopg import sql

    connection.execute(
        sql.SQL("COMMENT ON DATABASE {} IS {}").format(
            sql.Identifier(name), sql.Literal(json.dumps(content))
        )
    )


def _read_comment(connection: Any, name: str) -> dict:
    query = "SELECT shobj_description(oid, 'pg_database') FROM pg_database WHERE datname = %s"
    try:
        content = json.loads(connection.execute(query, [name]).fetchone()[0])
    except (TypeError, ValueError):
        return {}
    return content if isinstance(content, dict) else {}


def _annotate(connection: Any, name: str, **changes: object) -> None:
    """Every write of a comment: the other keys stay. None removes one."""
    content = {**_read_comment(connection, name), **changes}
    _comment(connection, name, {key: value for key, value in content.items() if value is not None})


# -- Redis --------------------------------------------------------------------------------


def redis_url(number: int) -> str:
    server = urlsplit(os.environ.get(REDIS_SERVER_VAR) or "redis://localhost:6379")
    if server.scheme != "redis" or server.hostname not in LOCAL_HOSTS:
        raise Refusal("Solo trabajo con un Redis de esta máquina.")
    return f"redis://{server.netloc}/{number}"


def _redis(number: int = 0) -> Any:
    """A client of one database, already answering."""
    import redis

    client = redis.Redis.from_url(
        redis_url(number), socket_connect_timeout=5, socket_timeout=5, decode_responses=True
    )
    try:
        client.ping()
    except redis.RedisError as error:
        raise Refusal(
            "No pude conectar con Redis. Enciéndelo con `just up` en la carpeta principal: "
            f"{main_checkout()}\n{_without_dsns(error)}"
        ) from None
    return client


def _redis_databases(client: Any) -> int:
    return int(client.config_get("databases")["databases"])


def _redis_keys(client: Any) -> dict[int, int]:
    """Database number -> how many keys, only those that hold some."""
    return {int(name[2:]): stats["keys"] for name, stats in client.info("keyspace").items()}


def redis_number(comment: Mapping[str, Any]) -> int | None:
    value = comment.get("redis")
    return value if type(value) is int and value >= FIRST_WORKTREE_REDIS else None


def _worktree_comments(connection: Any) -> dict[str, dict]:
    query = "SELECT datname FROM pg_database WHERE starts_with(datname, %s)"
    rows = connection.execute(query, [f"{_prefix()}_wt_"]).fetchall()
    return {row[0]: _read_comment(connection, row[0]) for row in rows}


def empty_redis(connection: Any, client: Any, name: str, number: int) -> str:
    """Empty the Redis database `name` had, only if it is nobody else's; says what happened.

    Returns emptied, noted (another database has it), connected, absent (not a worktree
    number of this server) or failed. Never raises for Redis: something is already dropped.
    """
    import redis

    try:
        if not FIRST_WORKTREE_REDIS <= number < _redis_databases(client):
            return "absent"
        others = _worktree_comments(connection).items()
        if any(redis_number(note) == number for other, note in others if other != name):
            say(f"No vacié el Redis {number}: otra base lo tiene anotado.")
            return "noted"
        if any(str(entry.get("db")) == str(number) for entry in client.client_list()):
            say(f"No vacié el Redis {number}: hay un programa conectado.")
            return "connected"
        _redis(number).flushdb()
    except (redis.RedisError, Refusal):
        say(f"No vacié el Redis {number}: Redis dejó de responder.")
        return "failed"
    say(f"Vacié el Redis {number}.")
    return "emptied"


def _redis_for_command(connection: Any, name: str) -> str | None:
    """The Redis of a worktree about to run something. None: the shell already chose one.

    Call it under the server lock: the comments are the registry of who has which number.
    """
    if REDIS_VAR in os.environ:
        return None
    client = _redis()
    databases = _redis_databases(client)
    if databases <= FIRST_WORKTREE_REDIS:
        say(
            "Redis todavía no tiene una base para cada worktree: este worktree usa la misma "
            "que la carpeta principal. Para separarlas, corre `just up` en la carpeta principal "
            "con `main` al día (recrea Redis y se pierde lo que tenga guardado): "
            f"{main_checkout()}"
        )
        return redis_url(0)
    comments = _worktree_comments(connection)
    number = redis_number(comments.get(name, {}))
    if number is None or number >= databases:
        # One with keys may belong to somebody: it is skipped, never emptied.
        taken = {redis_number(comment) for comment in comments.values()} | set(_redis_keys(client))
        free = (n for n in range(FIRST_WORKTREE_REDIS, databases) if n not in taken)
        number = next(free, None)
        if number is None:
            raise Refusal(
                "No quedan bases de Redis libres para este worktree. Mira qué se puede borrar "
                "con `just limpiar-bases`."
            )
        _annotate(connection, name, redis=number)
    return redis_url(number)


def _build(
    connection: Any, name: str, fill: Callable[[str], None], template: str | None = None
) -> None:
    """Built as `<name>_new` and renamed when finished: nothing half-built keeps the name."""
    new = f"{name}_new"
    drop = "DROP DATABASE IF EXISTS {} WITH (FORCE)"  # only ever the `_new` one
    _sql(connection, drop, new)
    try:
        if template:
            _sql(connection, "CREATE DATABASE {} TEMPLATE {}", new, template)
        else:
            _sql(connection, "CREATE DATABASE {}", new)
        fill(new)
        _sql(connection, "ALTER DATABASE {} RENAME TO {}", new, name)
    except BaseException:
        _admin(drop, new)
        raise


# -- migrations and seed ------------------------------------------------------------------


def _run(tree: Path, database: str, args: list[str]) -> None:
    """`tree`'s code on `database`, in safe mode."""
    inherited = os.environ.get("PYTHONPATH", "") if tree == ROOT else ""
    env = {**os.environ, **_safe_env(), **dsns(database), "PYTHONPATH": code_path(tree, inherited)}
    result = subprocess.run(
        [sys.executable, *args], cwd=tree, env=env, capture_output=True, text=True
    )
    if result.returncode != 0:
        detail = "\n".join((result.stderr or result.stdout).strip().splitlines()[-15:])
        raise Refusal(f"Falló `python {' '.join(args)}` en la base {database}:\n{detail}")


def _scripts(tree: Path) -> Any:
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    return ScriptDirectory.from_config(Config(str(tree / "alembic.ini")))


def _known(tree: Path) -> set[str]:
    return {revision.revision for revision in _scripts(tree).walk_revisions()}


def _git(*args: str) -> bytes | None:
    result = subprocess.run(["git", *args], cwd=ROOT, capture_output=True)
    return result.stdout if result.returncode == 0 else None


def _export_main(folder: Path) -> Path | None:
    """What alembic and the seed need of main, from the local ref: nothing is fetched."""
    for ref in ("origin/main", "main"):
        if _git("rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}") is None:
            continue
        packages = (_git("ls-tree", "--name-only", ref, "packages/") or b"").decode().split()
        wanted = [f"{package}/src" for package in packages]
        sources = _git("ls-tree", "-d", "--name-only", ref, "--", *wanted) or b""
        paths = ["alembic.ini", "migrations", *sources.decode().split()]
        archive = _git("archive", "--format=tar", ref, "--", *paths)
        if archive is None:
            raise Refusal(f"No pude leer el código de {ref}.")
        with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
            tar.extractall(folder, filter="data")
        return folder
    return None


def _hashes(tree: Path) -> dict[str, str]:
    """The content of each migration file: ids are bare numbers, two branches repeat them."""
    hashes = _testdb().migration_hashes(tree / "migrations" / "postgres")
    return {name: value for name, value in hashes.items() if name != "env.py"}


def _current_template(connection: Any, main: Path) -> str | None:
    """The template, with main's migrations. None when it holds files main does not have."""
    name = f"{_prefix()}_template"
    hashes = _hashes(main)

    def fill(database: str) -> None:
        _run(main, database, STEPS["migrate"])
        _run(main, database, STEPS["seed"])
        _annotate(connection, database, hashes=hashes, pending=None)

    # Closed to connections except while building it: Postgres cannot copy a database in use.
    closed = "ALTER DATABASE {} ALLOW_CONNECTIONS false"
    build = not _exists(connection, name)
    upgrade = False
    if build:
        say("Preparando primero la plantilla, con el código de main...")
    else:
        comment = _read_comment(connection, name)
        stored = comment.get("hashes")
        # Without hashes (an older version of this script), or left half upgraded by an
        # interrupted run, its content is unknown.
        known = stored and not comment.get("pending")
        diff = _testdb().diff_migrations(stored, hashes) if known else None
        if diff and diff.removed:
            say("La plantilla tiene migraciones que main ya no tiene: la base se crea desde cero.")
            return None  # built from a newer main: left alone
        build = diff is None or bool(diff.changed)
        upgrade = bool(diff and diff.added) and not build
        if build:
            say("Rehaciendo la plantilla: no coincide con las migraciones de main...")
            _sql(connection, "DROP DATABASE {}", name)
    if build:
        _build(connection, name, fill)
    elif upgrade:
        say("Poniendo al día la plantilla con main...")
        _annotate(connection, name, hashes=stored, pending=hashes)
        _sql(connection, "ALTER DATABASE {} ALLOW_CONNECTIONS true", name)
        try:
            fill(name)
        finally:
            _admin(closed, name)
    _sql(connection, closed, name)
    return name


def _owner() -> dict[str, str]:
    """Whose a database is: the folder, and the clone its `git worktree list` belongs to."""
    return {"worktree": str(ROOT), "checkout": str(main_checkout())}


def _create(connection: Any, name: str) -> None:
    say(f"Creando la base de datos de este worktree ({name}); puede tardar un minuto...")
    template = None
    with tempfile.TemporaryDirectory(prefix="qualify-main-") as folder:
        main = _export_main(Path(folder))
        # Only for a branch that has every migration of main, with the same content.
        if main and _hashes(main).items() <= _hashes(ROOT).items():
            template = _current_template(connection, main)

    def fill(database: str) -> None:
        _run(ROOT, database, STEPS["migrate"])
        if not template:
            _run(ROOT, database, STEPS["seed"])
        _annotate(connection, database, hashes=_hashes(ROOT), **_owner())

    _build(connection, name, fill, template)


def _upgrade(connection: Any, name: str) -> None:
    with _connect(name) as database:
        applied: set[str] = set()
        if database.execute("SELECT to_regclass('alembic_version')").fetchone()[0]:
            rows = database.execute("SELECT version_num FROM alembic_version")
            applied = {row[0] for row in rows}
    current = _hashes(ROOT)
    comment = _read_comment(connection, name)
    stored = dict(comment.get("hashes") or {})

    def changed() -> list[str]:
        diff = _testdb().diff_migrations(stored, current) if stored else None
        return [Path(file).name for file in (*diff.changed, *diff.removed)] if diff else []

    # The files first: alembic cannot even read a history with a piece missing.
    different = changed() or sorted(applied - _known(ROOT))
    pending = comment.get("pending")
    if pending and applied and not different:
        # An interrupted upgrade: what it did apply counts too, what it did not can be fixed.
        history = _scripts(ROOT).iterate_revisions(tuple(applied), "base")
        done = {script.revision for script in history}
        for file, value in pending.items():
            if Path(file).name.split("_")[0] in done:
                stored[file] = value
        different = changed()
    if different:
        raise Refusal(
            f"La base {name} se preparó con migraciones que esta rama no tiene o tiene "
            f"distintas ({', '.join(different)}). ¿Cambiaste de rama en esta carpeta?\n"
            "Para conservar sus datos, vuelve a la rama anterior.\n"
            "Para recrearla (se pierden sus datos): `just worktree-db --recrear`"
        )
    _annotate(connection, name, hashes=stored, pending=current, **_owner())
    try:
        _run(ROOT, name, STEPS["migrate"])
    except Refusal as refusal:
        raise Refusal(
            f"{refusal}\nCorrige el error y repite el comando. Si editaste una migración que ya "
            "estaba aplicada, recrea la base (se pierden sus datos): `just worktree-db --recrear`"
        ) from None
    _annotate(connection, name, hashes=current, pending=None, **_owner())


def _drop_own(connection: Any, name: str) -> None:
    """`--recrear`: this worktree's own database, never forced."""
    from psycopg import errors

    if not (name.startswith(f"{_prefix()}_wt_") and name == database_name()):
        raise Refusal(f"No borro {name}: no es la base de este worktree.")
    try:
        _sql(connection, "DROP DATABASE IF EXISTS {}", name)
    except errors.ObjectInUse:
        raise Refusal(
            f"La base {name} está en uso. Cierra la app y los workers de este worktree y "
            "vuelve a intentarlo."
        ) from None


def ensure(recreate: bool = False, running: bool = False) -> tuple[str, str | None]:
    """This worktree's database, created or upgraded, and, when something is about to run on
    it (`running`), its Redis URL. Never recreated unless asked."""
    name = database_name()
    with _server_lock() as connection:
        if running and REDIS_VAR not in os.environ:
            _redis()  # off: say so before any slow work
        dropped = recreate and _exists(connection, name)
        number = None
        if dropped:
            number = redis_number(_read_comment(connection, name))
            # Answering before anything is dropped.
            client = None if number is None else _redis()
            _drop_own(connection, name)
            say(f"Borré la base {name} con sus datos. La creo de nuevo.")
            if client and empty_redis(connection, client, name, number) == "noted":
                number = None  # somebody else's too: the next run gets another one
        if _exists(connection, name):
            _upgrade(connection, name)
        else:
            try:
                _create(connection, name)
            except BaseException as error:
                if dropped:
                    lost = (
                        "La base anterior ya se borró y la nueva no quedó lista. "
                        "Vuelve a correr `just worktree-db`."
                    )
                    if isinstance(error, Refusal):
                        raise Refusal(f"{error}\n{lost}") from None
                    say(lost)
                raise
        used = datetime.now().isoformat(timespec="seconds")
        kept = {} if number is None else {"redis": number}
        _annotate(connection, name, used=used, checkout=str(main_checkout()), **kept)
        url = _redis_for_command(connection, name) if running else None
    say(f"Base de este worktree lista, con las migraciones al día: {name}")
    return name, url


# -- the recipes --------------------------------------------------------------------------


def _replace(command: list[str], env: Mapping[str, str]) -> int:
    """Become `command`, so Ctrl+C and the exit code are its own."""
    try:
        if WINDOWS:
            return subprocess.run(command, cwd=ROOT, env=dict(env)).returncode
        os.chdir(ROOT)
        os.execvpe(command[0], command, dict(env))
    except OSError as error:
        raise Refusal(f"No pude correr `{command[0]}`: {error.strerror}.") from None


def _enter_venv(argv: list[str]) -> int:
    command = [venv_tool("python"), str(Path(__file__).resolve()), "--in-venv", *argv]
    return _replace(command, os.environ)


def _migrate_down(shell: bool) -> int:
    dsn = os.environ.get("QUALIFY_MIGRATION_DSN", "")
    target = unquote(urlsplit(dsn).path.lstrip("/"))
    ours = target.startswith((f"{_prefix()}_wt_", f"{_prefix()}_template"))
    if ours or (is_worktree() and not shell):
        raise Refusal(
            "`just migrate-down` no se usa con las bases de los worktrees: los roles son de todo "
            "el servidor y puede fallar o afectar otras bases.\n"
            "Para empezar de cero, en ese worktree: `just worktree-db --recrear`"
        )
    if not is_worktree():
        return _replace(UV_COMMANDS["migrate-down"], os.environ)
    require_dsns(NEEDS["migrate-down"])
    return _replace([venv_tool("python"), *STEPS["migrate-down"]], _branch_env())


def _worktree_db(args: list[str], argv: list[str], shell: bool, in_venv: bool) -> int:
    command = args[1:] if args[:1] == ["--"] else []
    recreate = args == ["--recrear"]
    # `just app`'s own: prepare for running and leave the Redis URL in this file.
    url_file = args[1] if len(args) == 2 and args[0] == "--redis-a" else None
    if args and not (command or recreate or url_file):
        raise Refusal("Uso: just worktree-db [--recrear | -- <comando>]")
    if not is_worktree():
        say("Esta es la carpeta principal: usa la base `qualify`. No hice nada.")
        return 1 if args else 0
    if shell:
        say("Tu terminal define QUALIFY_*_DSN: mandan esas variables, no la base del worktree.")
        if command:
            require_dsns()
            return _replace(command, _command_env({}))
        say(
            "No creé ni borré nada. Para usar la base del worktree, quita esas variables "
            "(`env | grep '^QUALIFY_.*_DSN' | cut -d= -f1` muestra cuáles) y repite el comando."
        )
        return 1 if recreate else 0
    if not in_venv:
        return _enter_venv(argv)
    name, url = ensure(recreate, running=bool(command or url_file))
    if url_file:
        Path(url_file).write_text(url or "", encoding="utf-8")
    if not command:
        return 0
    redis = {REDIS_VAR: url} if url else {}
    return _replace(command, _command_env({**dsns(name), **redis}))


def _dispatch(argv: list[str], in_venv: bool) -> int:
    command = argv[0] if argv else ""
    if command not in (*STEPS, "worktree-db"):
        raise Refusal("Uso: worktree_db.py migrate|seed|migrate-down|worktree-db")
    shell = shell_sets_dsn(os.environ)
    if command == "worktree-db":
        return _worktree_db(argv[1:], argv, shell, in_venv)
    if command == "migrate-down":
        return _migrate_down(shell)
    if not is_worktree():
        return _replace(UV_COMMANDS[command], os.environ)
    if shell:
        require_dsns(NEEDS[command])
        return _replace([venv_tool("python"), *STEPS[command]], _branch_env())
    if not in_venv:
        return _enter_venv(argv)
    name, _ = ensure()
    if command == "seed":
        _run(ROOT, name, STEPS["seed"])
        say(f"Datos de ejemplo cargados en {name}.")
    return 0


def _interrupt_once() -> None:
    """The first signal unwinds; the next ones must not cut the cleanup short."""
    names = [name for name in ("SIGINT", "SIGTERM", "SIGHUP") if hasattr(signal, name)]

    def stop(signum: int, frame: object) -> None:
        for name in names:
            signal.signal(getattr(signal, name), signal.SIG_IGN)
        raise KeyboardInterrupt

    for name in names:
        signal.signal(getattr(signal, name), stop)


def reported(action: Callable[[], int]) -> int:
    """Run a recipe: what stops it becomes a message, without any connection string."""
    try:
        return action()
    except Refusal as refusal:
        say(str(refusal))
        return 1
    except KeyboardInterrupt:
        return 130
    except Exception as error:
        for module, base, label in (
            ("psycopg", "Error", "Postgres"),
            ("redis", "RedisError", "Redis"),
        ):
            library = sys.modules.get(module)
            if library and isinstance(error, getattr(library, base)):
                detail = _without_dsns(error)
                say(f"{label} devolvió un error ({type(error).__name__}): {detail}")
                return 1
        raise


def main(argv: list[str]) -> int:
    in_venv = argv[:1] == ["--in-venv"]

    def action() -> int:
        if in_venv:
            _interrupt_once()
        return _dispatch(argv[1:] if in_venv else argv, in_venv)

    return reported(action)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
