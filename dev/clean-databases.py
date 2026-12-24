#!/usr/bin/env python3
"""`just limpiar-bases [--borrar]` (m-25398483): the databases worktrees left behind.

Lists them and deletes nothing. With `--borrar`, after asking, drops those whose folder is
gone, never forced, and empties their Redis database. Standard library only at import time,
Python 3.9 included.
"""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import worktree_db as wt

CONFIRM_WORD = "borrar"
NOTHING_DELETED = "No se borró nada."
#: Never dropped by anyone, whatever they look like. The template of the prefix too.
NEVER = ("qualify", "qualify_test", "postgres", "template0", "template1")


@dataclass(frozen=True)
class Database:
    name: str
    size: int
    connections: int
    comment: dict
    folder_exists: bool
    in_git: bool


def protection(name: str, connections: int, prefix: str, own: str) -> str | None:
    """Why a database is never dropped, or None."""
    if name in (*NEVER, f"{prefix}_template"):
        return "es una base que nunca se borra"
    if name == own:
        return "es la base de este worktree"
    if connections:
        return "está en uso (tiene conexiones abiertas)"
    return None


def why_not(database: Database, prefix: str, own: str) -> str | None:
    """Why `database` stays. None only when every condition to delete it holds."""
    reason = protection(database.name, database.connections, prefix, own)
    if reason:
        return reason
    if not database.name.startswith(f"{prefix}_wt_"):
        if database.name.endswith("_test"):
            return "de pruebas, sin carpeta registrada"
        return "no es la base de un worktree"
    folder = database.comment.get("worktree")
    if not isinstance(folder, str) or not folder:
        return "no dice de qué carpeta es"
    if wt.database_name(Path(folder), prefix) != database.name:
        return "su nombre no coincide con la carpeta que dice"
    if database.folder_exists:
        return "su carpeta todavía existe"
    if database.in_git:
        return "git todavía tiene registrada su carpeta; corre `git worktree prune` y repite"
    return None


def _key(folder: str) -> str:
    return os.path.normcase(str(Path(folder).resolve()))


def git_worktrees() -> set[str]:
    output = wt._git("worktree", "list", "--porcelain")
    if output is None:
        raise wt.Refusal("No pude preguntarle a git qué worktrees hay: no hice nada.")
    lines = output.decode("utf-8", errors="surrogateescape").splitlines()
    return {_key(line[len("worktree ") :]) for line in lines if line.startswith("worktree ")}


def inspect(connection: Any) -> list[Database]:
    """The worktree databases and the test ones, as they are right now."""
    listed = git_worktrees()
    rows = connection.execute(
        "SELECT d.datname, pg_database_size(d.oid), "
        "(SELECT count(*) FROM pg_stat_activity a WHERE a.datid = d.oid) "
        "FROM pg_database d WHERE starts_with(d.datname, %s) OR right(d.datname, 5) = '_test' "
        "ORDER BY d.datname",
        [f"{wt._prefix()}_wt_"],
    ).fetchall()
    databases = []
    for name, size, connections in rows:
        if name in NEVER:
            continue
        comment = wt._read_comment(connection, name)
        folder = comment.get("worktree")
        known = isinstance(folder, str) and bool(folder)
        databases.append(
            Database(
                name=name,
                size=size,
                connections=connections,
                comment=comment,
                folder_exists=known and os.path.lexists(folder),
                in_git=known and _key(folder) in listed,
            )
        )
    return databases


def unknown_numbers(client: Any, databases: list[Database]) -> list[tuple[int, int]]:
    """(number, keys) of the Redis databases with data that no worktree database claims."""
    claimed = {
        wt.redis_number(database.comment)
        for database in databases
        if database.name.startswith(f"{wt._prefix()}_wt_")
    }
    return sorted(
        (number, keys)
        for number, keys in wt._redis_keys(client).items()
        if number >= wt.FIRST_WORKTREE_REDIS and number not in claimed
    )


def _table(rows: list[tuple[str, ...]]) -> None:
    head = ("Base", "Tamaño", "Último uso", "Redis", "Carpeta", "Estado")
    widths = [max(map(len, column)) for column in zip(head, *rows)]
    for row in (head, *rows):
        wt.say("  " + "  ".join(cell.ljust(width) for cell, width in zip(row, widths)).rstrip())


def show(databases: list[Database], client: Any, prefix: str, own: str) -> list[str]:
    """Print the groups; the names that can be deleted."""
    groups: dict[bool, list[tuple[str, ...]]] = {True: [], False: []}
    deletable = []
    for database in databases:
        reason = why_not(database, prefix, own)
        if not reason:
            deletable.append(database.name)
        used = str(database.comment.get("used") or "sin dato")[:16].replace("T", " ")
        number = wt.redis_number(database.comment)
        groups[not reason].append(
            (
                database.name,
                f"{database.size / 1024 / 1024:.0f} MB",
                used,
                "-" if number is None else str(number),
                str(database.comment.get("worktree") or "-"),
                reason or "su carpeta ya no existe",
            )
        )
    for can, title in ((True, "Se pueden borrar"), (False, "No se borran")):
        wt.say(f"\n{title} ({len(groups[can])}):")
        if groups[can]:
            _table(groups[can])
    unknown = unknown_numbers(client, databases) if client else []
    if unknown:
        wt.say("\nNúmeros de Redis con datos y sin dueño conocido (no los borro):")
        for number, keys in unknown:
            wt.say(f"  {number} (claves: {keys})")
    return deletable


def empty_redis(connection: Any, client: Any, comment: dict) -> None:
    """The Redis database of a database just dropped, if it is still nobody else's."""
    number = wt.redis_number(comment)
    if number is None or number >= wt._redis_databases(client):
        return
    others = wt._worktree_comments(connection).values()
    if any(wt.redis_number(other) == number for other in others):
        wt.say(f"No vacié el Redis {number}: otra base lo tiene anotado.")
    elif any(str(entry.get("db")) == str(number) for entry in client.client_list()):
        wt.say(f"No vacié el Redis {number}: hay un programa conectado.")
    else:
        wt._redis(number).flushdb()
        wt.say(f"Vacié el Redis {number}.")


def drop(connection: Any, client: Any, name: str, prefix: str, own: str) -> None:
    """Under the server lock: every condition is checked again right before the DROP."""
    from psycopg import errors

    database = next((found for found in inspect(connection) if found.name == name), None)
    if database is None:
        wt.say(f"{name} ya no existe.")
        return
    reason = why_not(database, prefix, own)
    if reason:
        wt.say(f"No borré {name}: {reason}.")
        return
    try:
        wt._sql(connection, "DROP DATABASE {}", name)
    except errors.ObjectInUse:
        wt.say(f"No borré {name}: está en uso.")
        return
    wt.say(f"Borré {name}.")
    empty_redis(connection, client, database.comment)


def clean(delete: bool) -> int:
    prefix, own = wt._prefix(), wt.database_name()
    client = None
    try:
        client = wt._redis()
    except wt.Refusal as refusal:
        if delete:
            raise wt.Refusal(f"{refusal}\n{NOTHING_DELETED}") from None
        wt.say(f"{refusal}\nSigo sin revisar los números de Redis.")
    with wt._connect("postgres") as connection:
        databases = inspect(connection)
    deletable = show(databases, client, prefix, own)
    if not delete:
        if deletable:
            wt.say("\nNo borré nada. Para borrar las primeras: `just limpiar-bases --borrar`")
        return 0
    if not deletable:
        wt.say("\nNo hay bases para borrar.")
        return 0
    if not sys.stdin.isatty():
        raise wt.Refusal(
            f"\nPara borrar necesito que escribas la confirmación en una terminal. "
            f"{NOTHING_DELETED}"
        )
    wt.say(f"\nSe borran {len(deletable)} bases con todos sus datos. No se puede deshacer.")
    try:
        answer = input(f"Escribe «{CONFIRM_WORD}» para continuar: ")
    except (EOFError, KeyboardInterrupt):
        answer = ""
    if answer.strip() != CONFIRM_WORD:
        wt.say(f"\n{NOTHING_DELETED}")
        return 1
    with wt._server_lock() as connection:
        for name in deletable:
            drop(connection, client, name, prefix, own)
    return 0


def main(argv: list[str]) -> int:
    in_venv = argv[:1] == ["--in-venv"]
    args = argv[1:] if in_venv else argv

    def action() -> int:
        if args not in ([], ["--borrar"]):
            raise wt.Refusal("Uso: just limpiar-bases [--borrar]")
        if in_venv:
            return clean(delete=bool(args))
        command = [wt.venv_tool("python"), str(Path(__file__).resolve()), "--in-venv", *args]
        return wt._replace(command, os.environ)

    return wt.reported(action)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
