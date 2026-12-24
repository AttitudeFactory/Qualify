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
FLUSH_BY_HAND = (
    " Si sabes que uno sobra, en la carpeta principal: "
    "`docker compose exec redis redis-cli -n <número> flushdb`"
)
NOTHING_DELETED = "No se borró nada."
IN_USE = "está en uso (tiene conexiones abiertas)"
GIT_FAILED = "No pude preguntarle a git qué worktrees hay. Sin eso no borro ninguna base más."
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
    locked: bool


def protection(name: str, connections: int, prefix: str, own: str) -> str | None:
    """Why a database is never dropped, or None."""
    if name in (*NEVER, f"{prefix}_template"):
        return "es una base que nunca se borra"
    if name == own:
        return "es la base de este worktree"
    if connections:
        return IN_USE
    return None


def why_not(database: Database, prefix: str, own: str) -> str | None:
    """Why `database` stays. None only when every condition to delete it holds."""
    reason = protection(database.name, database.connections, prefix, own)
    if reason:
        return reason
    if not database.name.startswith(f"{prefix}_wt_"):
        if database.name.endswith("_test"):
            return "es de pruebas; esta receta no las borra"
        return "no es la base de un worktree"
    if database.name.endswith("_new"):
        return "quedó a medio crear; no la borro"
    folder = database.comment.get("worktree")
    if not isinstance(folder, str) or not folder:
        return "no tiene carpeta anotada; si sabes que sobra, bórrala a mano"
    if wt.database_name(Path(folder), prefix) != database.name:
        return "su nombre no corresponde a la carpeta anotada; revísala a mano"
    # This clone's `git worktree list` says nothing about another clone's folders.
    checkout = database.comment.get("checkout")
    if not isinstance(checkout, str) or not checkout:
        return "no dice de qué copia del repo es"
    if _key(checkout) != _key(str(wt.main_checkout())):
        return f"es de otra copia del repo: {checkout}; corre la receta allí"
    if database.folder_exists:
        return "su carpeta todavía existe"
    if database.locked:
        return "git la tiene bloqueada (`git worktree lock`)"
    if database.in_git:
        return (
            "git todavía la tiene registrada. Si está en un disco sin conectar o la moviste, "
            "no hagas nada; si de verdad la borraste, corre `git worktree prune` y repite"
        )
    return None


def _key(folder: str) -> str:
    return os.path.normcase(str(Path(folder).resolve()))


def git_worktrees() -> dict[str, bool]:
    """Each folder git has registered -> whether it is locked."""
    output = wt._git("worktree", "list", "--porcelain")
    if output is None:
        raise wt.Refusal(GIT_FAILED)
    found: dict[str, bool] = {}
    folder = ""
    for line in output.decode("utf-8", errors="surrogateescape").splitlines():
        label, _, value = line.partition(" ")
        if label == "worktree":
            folder = _key(value)
            found[folder] = False
        elif label == "locked" and folder:
            found[folder] = True
    return found


def inspect(connection: Any) -> list[Database]:
    """The worktree databases and the test ones, as they are right now."""
    listed = git_worktrees()
    rows = connection.execute(
        "SELECT d.datname, pg_database_size(d.oid), "
        # DROP DATABASE ends an autovacuum worker by itself: it is not somebody using it.
        "(SELECT count(*) FROM pg_stat_activity a WHERE a.datid = d.oid "
        "AND a.backend_type IS DISTINCT FROM 'autovacuum worker') "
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
                locked=known and listed.get(_key(folder), False),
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
            if can:
                wt.say(
                    "  Si moviste una de estas carpetas, su base de antes sale aquí con los "
                    "datos que tenía."
                )
    unknown = unknown_numbers(client, databases) if client else []
    if unknown:
        wt.say(
            "\nNúmeros de Redis con datos que ninguna base tiene anotados (no los vacío: "
            "pueden ser de alguien)."
            # Another server's numbers mean nothing in the compose Redis: no command for them.
            + ("" if os.environ.get(wt.REDIS_SERVER_VAR) else FLUSH_BY_HAND)
        )
        for number, keys in unknown:
            wt.say(f"  {number} (claves: {keys})")
    return deletable


def drop(connection: Any, client: Any, name: str, prefix: str, own: str) -> bool:
    """Under the server lock: every condition is checked again right before the DROP."""
    from psycopg import errors

    busy = f"No borré {name}: está en uso. Cierra lo que esté conectado a ella y repite el comando."
    database = next((found for found in inspect(connection) if found.name == name), None)
    if database is None:
        wt.say(f"{name} ya no existe.")
        return False
    reason = why_not(database, prefix, own)
    if reason:
        wt.say(busy if reason == IN_USE else f"No borré {name}: {reason}.")
        return False
    try:
        wt._sql(connection, "DROP DATABASE {}", name)
    except errors.ObjectInUse:
        wt.say(busy)
        return False
    wt.say(f"Borré {name}.")
    number = wt.redis_number(database.comment)
    if number is not None:
        wt.empty_redis(connection, client, name, number)
    return True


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
    if not deletable:
        wt.say("\nNo hay bases para borrar.")
        return 0
    if not delete:
        wt.say(
            "\nNo borré nada. Para borrar solo las de «Se pueden borrar»: "
            "`just limpiar-bases --borrar` (pide confirmación)"
        )
        return 0
    if not sys.stdin.isatty():
        raise wt.Refusal(
            f"\nPara borrar necesito que escribas la confirmación en una terminal. "
            f"{NOTHING_DELETED}"
        )
    wt.say(
        f"\nVoy a borrar las bases de «Se pueden borrar» ({len(deletable)}) con todos sus datos "
        "y a vaciar el Redis de cada una, si nadie más lo usa. No se puede deshacer."
    )
    try:
        answer = input(f"Escribe «{CONFIRM_WORD}» para continuar: ")
    except (EOFError, KeyboardInterrupt):
        answer = ""
    if answer.strip() != CONFIRM_WORD:
        wt.say(f"\n{NOTHING_DELETED}")
        return 1
    dropped, code = 0, 0
    with wt._server_lock() as connection:
        for name in deletable:
            try:
                dropped += drop(connection, client, name, prefix, own)
            except wt.Refusal as refusal:  # git stopped answering: nothing can be re-checked
                wt.say(str(refusal))
                code = 1
                break
    rest = "" if dropped == len(deletable) else " Las demás no las borré; arriba dice por qué."
    wt.say(f"Listo: borré {dropped} de {len(deletable)} bases.{rest}")
    return code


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
