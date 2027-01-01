#!/usr/bin/env python3
"""`just reset` (m-25398463): delete this checkout's local Docker volumes, after asking.

Refuses, deleting nothing, when `DATABASE_URL`, a `QUALIFY_*_DSN` (process environment or the
repo's `.env`) or the Docker daemon is not on this machine, or cannot be read. There is no flag
to skip the confirmation. Standard library only: runs outside any venv.
"""

from __future__ import annotations

import ipaddress
import json
import os
import re
import subprocess
import sys
from urllib.parse import parse_qsl, unquote, urlsplit

DSN_NAME = re.compile(r"DATABASE_URL|QUALIFY_\w*_DSN")
#: The only query keys a DSN may carry: the driver also takes `service` and `conninfo` from
#: there, which can move the connection. The values of `host` and `hostaddr` are checked.
QUERY_KEYS = ("host", "hostaddr", "application_name", "connect_timeout", "sslmode")
CONFIRM_WORD = "borrar"
NOTHING_DELETED = "No se borró nada."
COMPOSE = ["docker", "compose", "--profile", "render"]


class Refusal(Exception):
    """Why nothing may be deleted. The message is printed: never put a DSN in it."""


class QueryKeyRefused(ValueError):
    """A DSN carries a query key outside `QUERY_KEYS`."""


def _dotenv(path: str) -> list[tuple[str, str]]:
    """Every DSN assignment in a dotenv file, repeated names included."""
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8-sig", errors="replace") as file:
        lines = file.read().splitlines()
    found = []
    for line in lines:
        match = re.match(r"\s*(?:export\s+)?(\w+)\s*=\s*(.*)", line)
        if not match or not DSN_NAME.fullmatch(match[1]):
            continue
        raw = match[2].strip()
        quoted = re.match(r"""(["'])(.*?)\1""", raw)
        found.append((match[1], quoted[2] if quoted else re.split(r"\s+#", raw)[0]))
    return found


def _host(entry: str) -> str:
    """The host of one `host[:port]` entry. ValueError when it cannot be told apart."""
    if entry.startswith("/"):  # unix socket directory
        return entry
    if entry.startswith("["):
        host, bracket, port = entry[1:].partition("]")
        if not bracket or (port and not port.startswith(":")):
            raise ValueError
        port = port[1:]
    elif entry.count(":") > 1:  # bare IPv6, as in `?host=::1`
        host, port = entry, ""
    else:
        host, _, port = entry.partition(":")
    if port and not port.isdigit():
        raise ValueError
    return unquote(host)


def _dsn_hosts(dsn: str) -> list[str]:
    """Every host a DSN may connect to. ValueError when it cannot be parsed."""
    parts = urlsplit(dsn)
    # The driver does not cut at `#` as `urlsplit` does: what follows it would go unread here.
    if not parts.scheme.startswith("postgres") or "://" not in dsn or "$" in dsn or "#" in dsn:
        raise ValueError
    # An unescaped `/` or `?` in the password would cut the URL in the wrong place, and with two
    # `@` the driver does not take the host from the last one.
    if "@" in parts.path + parts.query or parts.netloc.count("@") > 1:
        raise ValueError
    # The file of a PGSERVICE can set `hostaddr`, over any host. Empty is looked up too.
    if "PGSERVICE" in os.environ:
        raise ValueError
    entries = parts.netloc.rpartition("@")[2].split(",")
    query = parse_qsl(parts.query, keep_blank_values=True)
    for key, value in query:
        if key not in QUERY_KEYS:
            raise QueryKeyRefused
        if key in ("host", "hostaddr"):
            entries += value.split(",")
    hosts = [_host(entry) for entry in entries]
    if not any(hosts):  # libpq falls back to its environment variables
        hosts = [_host(entry) for entry in os.environ.get("PGHOST", "").split(",")]
    # PGHOSTADDR redirects a DSN that names a host too; only its own `hostaddr` overrides it,
    # and not a blank one: the driver drops it.
    if not any(key == "hostaddr" and value for key, value in query):
        hosts += [_host(entry) for entry in os.environ.get("PGHOSTADDR", "").split(",")]
    return hosts


def _is_local(host: str) -> bool:
    if host == "" or host.startswith("/") or host.lower() == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def check_dsns() -> None:
    environment = [(k, v) for k, v in os.environ.items() if DSN_NAME.fullmatch(k)]
    found = [(name, dsn) for name, dsn in environment + _dotenv(".env") if dsn]
    if found and "PGSERVICE" in os.environ:  # every DSN would be refused: say what to do
        raise Refusal("Quita la variable PGSERVICE de tu terminal y vuelve a intentarlo.")
    for name, dsn in found:
        try:
            hosts = _dsn_hosts(dsn)
        except QueryKeyRefused:
            raise Refusal(
                f"Después de «?», {name} solo puede llevar: {', '.join(QUERY_KEYS)}. "
                "Cámbialo en tu entorno o en .env y vuelve a intentarlo."
            ) from None
        except ValueError:
            raise Refusal(
                f"No pude leer a qué servidor apunta {name}. Revísalo en tu entorno o en .env."
            ) from None
        for host in hosts:
            if not _is_local(host):
                raise Refusal(
                    f"{name} apunta a {host}, que no es este equipo. "
                    "Cámbialo en tu entorno o en .env y vuelve a intentarlo."
                )


def _docker(cmd: list[str]) -> str:
    """Standard output of a read-only docker command.

    Its stderr is dropped: compose quotes the lines of a malformed `.env`, secrets included.
    """
    result = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if result.returncode != 0:
        raise Refusal(
            f"Falló `{' '.join(cmd[:3])}`. Revisa que Docker esté encendido "
            "y que .env esté bien escrito."
        )
    return result.stdout.strip()


def check_daemon() -> None:
    """The volumes live where the Docker daemon is, so it must be this machine."""
    endpoint = os.environ.get("DOCKER_HOST") or _docker(
        ["docker", "context", "inspect", "--format", "{{.Endpoints.docker.Host}}"]
    )
    if endpoint.startswith(("unix://", "npipe://")):
        return
    try:
        url = urlsplit(endpoint if "://" in endpoint else f"tcp://{endpoint}")
        host = url.hostname or ""
    except ValueError:
        raise Refusal("No pude leer a qué servidor apunta Docker.") from None
    if not endpoint or not _is_local(host):
        raise Refusal(f"Docker apunta a {host or 'un destino desconocido'}, no a este equipo.")


def reset() -> int:
    check_dsns()
    check_daemon()
    config = _docker([*COMPOSE, "config", "--format", "json"])
    try:
        project = json.loads(config)["name"]
    except (ValueError, KeyError, TypeError):
        raise Refusal("No pude leer la configuración de Docker Compose.") from None
    volumes = _docker(
        [
            "docker",
            "volume",
            "ls",
            "--filter",
            f"label=com.docker.compose.project={project}",
            "--format",
            "{{.Name}}",
        ]
    ).split()
    if not volumes:
        print(f"No hay volúmenes del proyecto «{project}»: no hay nada que borrar.")
        return 0
    print(f"Proyecto: {project}")
    print("Se van a borrar estos volúmenes:")
    for volume in volumes:
        print(f"  - {volume}")
    print(
        "Se pierden todas las bases de datos locales que hay en ellos "
        "y los datos del Redis local. No se puede deshacer."
    )
    try:
        answer = input(f"Escribe «{CONFIRM_WORD}» para continuar: ")
    except (EOFError, KeyboardInterrupt):
        answer = ""
    if answer.strip() != CONFIRM_WORD:
        print(f"\n{NOTHING_DELETED}")
        return 1
    sys.stdout.flush()
    code = subprocess.run([*COMPOSE, "down", "-v"]).returncode
    if code == 0:
        print("Listo. Para empezar de cero, corre `just dev`.")
    return code


def main() -> int:
    # The repo root, not the cwd, decides which `.env`, compose file and project are used.
    os.chdir(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    try:
        return reset()
    except Refusal as refusal:
        print(f"{refusal}\n{NOTHING_DELETED}", file=sys.stderr)
    except OSError as error:
        print(f"No pude ejecutar Docker: {error}\n{NOTHING_DELETED}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
