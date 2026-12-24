"""`just limpiar-bases` (dev/clean-databases.py, m-25398483): what may be deleted. No server.

The real databases are exercised in `test_worktree_db_db.py`.
"""

from __future__ import annotations

import importlib.util
import sys
from collections.abc import Iterator
from contextlib import nullcontext
from dataclasses import replace
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[3]
GONE = "/nowhere/rama"


@pytest.fixture(scope="module")
def clean() -> Iterator[ModuleType]:
    sys.path.insert(0, str(ROOT / "dev"))
    script = ROOT / "dev" / "clean-databases.py"
    spec = importlib.util.spec_from_file_location("clean_databases", script)
    assert spec and spec.loader
    loaded = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = loaded  # dataclasses look their module up
    try:
        spec.loader.exec_module(loaded)
        yield loaded
    finally:
        sys.modules.pop(spec.name, None)
        sys.path.remove(str(ROOT / "dev"))


def _database(clean: ModuleType, name: str = "", **changes: Any) -> Any:
    values = {
        "name": name or clean.wt.database_name(Path(GONE), "p"),
        "size": 1024 * 1024,
        "connections": 0,
        "comment": {"worktree": GONE, "checkout": str(clean.wt.main_checkout())},
        "folder_exists": False,
        "in_git": False,
        "locked": False,
    }
    return clean.Database(**{**values, **changes})


def test_an_orphan_database_can_be_deleted(clean: ModuleType) -> None:
    assert clean.why_not(_database(clean), "p", "p_wt_own_0") is None


@pytest.mark.parametrize(
    ("name", "changes", "reason"),
    [
        ("", {"connections": 1}, "en uso"),
        ("", {"comment": {}}, "no tiene carpeta anotada"),
        ("", {"comment": {"worktree": 7}}, "no tiene carpeta anotada"),
        ("", {"comment": {"worktree": "/nowhere/otra"}}, "no corresponde a la carpeta anotada"),
        ("p_wt_rama_00000000", {}, "no corresponde a la carpeta anotada"),
        ("p_wt_rama_00000000_new", {}, "quedó a medio crear"),
        ("", {"comment": {"worktree": GONE}}, "no dice de qué copia del repo es"),
        (
            "",
            {"comment": {"worktree": GONE, "checkout": "/other/clone"}},
            "es de otra copia del repo: /other/clone; corre la receta allí",
        ),
        ("", {"folder_exists": True}, "todavía existe"),
        ("", {"in_git": True}, "Si está en un disco sin conectar o la moviste, no hagas nada"),
        ("", {"in_git": True, "locked": True}, "git la tiene bloqueada"),
        ("other_test", {}, "es de pruebas; esta receta no las borra"),
        ("medusa-muebles", {}, "no es la base de un worktree"),
        ("q_wt_rama_00000000", {}, "no es la base de un worktree"),
    ],
)
def test_every_other_database_says_why_not(
    clean: ModuleType, name: str, changes: dict, reason: str
) -> None:
    said = clean.why_not(_database(clean, name, **changes), "p", "p_wt_own_0")

    assert reason in said
    if changes.get("locked"):
        assert "prune" not in said


@pytest.mark.parametrize(
    "name",
    ["qualify", "qualify_test", "p_template", "postgres", "template0", "template1", "p_wt_own_0"],
)
def test_protected_databases_are_refused_even_if_they_look_orphan(
    clean: ModuleType, name: str
) -> None:
    assert clean.protection(name, 0, "p", "p_wt_own_0")
    assert clean.why_not(_database(clean, name), "p", "p_wt_own_0")


def test_an_open_connection_protects_any_database(clean: ModuleType) -> None:
    assert clean.protection("p_wt_x_0", 0, "p", "p_wt_own_0") is None
    assert clean.protection("p_wt_x_0", 1, "p", "p_wt_own_0")


class Server:
    """Stands for the Postgres connection and the lock: any statement is a failure."""

    def execute(self, *_: object) -> None:
        pytest.fail("the listing ran a statement of its own")


def _serve(clean: ModuleType, monkeypatch: pytest.MonkeyPatch, rows: list) -> None:
    def no_redis(number: int = 0) -> None:
        raise clean.wt.Refusal("Redis off")

    monkeypatch.setenv("QUALIFY_LOCAL_DB_PREFIX", "p")
    monkeypatch.setattr(clean, "inspect", lambda _: rows)
    monkeypatch.setattr(clean.wt, "_connect", lambda _: nullcontext(Server()))
    monkeypatch.setattr(clean.wt, "_redis", no_redis)
    monkeypatch.setattr(clean.wt, "_sql", lambda *_: pytest.fail("something was deleted"))


def test_listing_deletes_nothing_and_shows_each_group(
    clean: ModuleType, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    comment = {**_database(clean).comment, "used": "2026-12-01T10:00:00"}
    orphan = _database(clean, comment=comment)
    _serve(clean, monkeypatch, [orphan, _database(clean, "x_test")])

    assert clean.clean(delete=False) == 0

    printed = capfd.readouterr().out
    assert "Se pueden borrar" in printed and orphan.name in printed
    assert "2026-12-01 10:00" in printed and GONE in printed
    assert "es de pruebas" in printed
    assert "No borré nada. Para borrar solo las de «Se pueden borrar»" in printed
    assert "Si moviste una de estas carpetas" in printed


def test_a_list_without_candidates_says_so(
    clean: ModuleType, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    _serve(clean, monkeypatch, [_database(clean, "x_test")])

    assert clean.clean(delete=False) == 0

    printed = capfd.readouterr().out
    assert "No hay bases para borrar." in printed
    assert "--borrar" not in printed and "Si moviste" not in printed


@pytest.mark.parametrize("other_server", [False, True])
def test_the_flush_command_is_only_for_the_compose_redis(
    clean: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    other_server: bool,
) -> None:
    _serve(clean, monkeypatch, [])
    monkeypatch.delenv("QUALIFY_LOCAL_REDIS_URL", raising=False)
    if other_server:
        monkeypatch.setenv("QUALIFY_LOCAL_REDIS_URL", "redis://localhost:6390")
    monkeypatch.setattr(clean.wt, "_redis", lambda number=0: object())
    monkeypatch.setattr(clean, "unknown_numbers", lambda *_: [(20, 3)])

    clean.clean(delete=False)

    printed = capfd.readouterr().out
    assert "20 (claves: 3)" in printed
    assert ("flushdb" in printed) is not other_server


def test_deleting_with_redis_off_is_refused_before_anything(
    clean: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    _serve(clean, monkeypatch, [_database(clean)])

    with pytest.raises(clean.wt.Refusal, match="Redis off"):
        clean.clean(delete=True)


@pytest.mark.parametrize(("terminal", "answer"), [(False, "borrar"), (True, "si")])
def test_deleting_needs_a_terminal_and_the_word(
    clean: ModuleType, monkeypatch: pytest.MonkeyPatch, terminal: bool, answer: str
) -> None:
    _serve(clean, monkeypatch, [_database(clean)])
    monkeypatch.setattr(clean.wt, "_redis", lambda number=0: None)
    monkeypatch.setattr(clean, "unknown_numbers", lambda *_: [])
    monkeypatch.setattr(clean.wt, "_server_lock", lambda: pytest.fail("went on to delete"))
    monkeypatch.setattr(sys.stdin, "isatty", lambda: terminal, raising=False)
    monkeypatch.setattr("builtins.input", lambda _: answer)

    if terminal:
        assert clean.clean(delete=True) == 1
    else:
        with pytest.raises(clean.wt.Refusal, match="terminal"):
            clean.clean(delete=True)


def test_the_recipe_goes_through_the_script() -> None:
    justfile = (ROOT / "justfile").read_text(encoding="utf-8")

    body = justfile.split("\nlimpiar-bases *args:\n", 1)[1].split("\n\n", 1)[0]
    assert "dev/clean-databases.py {{args}}" in body


# -- what inspect reads from git and Postgres ----------------------------------------------


class Rows:
    def __init__(self, rows: list[tuple]) -> None:
        self.rows, self.queries = rows, []

    def execute(self, query: str, params: list) -> Rows:
        self.queries.append(query)
        return self

    def fetchall(self) -> list[tuple]:
        return self.rows


def test_inspect_leaves_only_this_clone_s_forgotten_folders(
    clean: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("QUALIFY_LOCAL_DB_PREFIX", "p")
    mine = str(clean.wt.main_checkout())
    comments = {}
    for folder, checkout in [
        ("/nowhere/forgotten", mine),
        ("/nowhere/other_clone", "/other/clone"),
        ("/nowhere/old", None),
        ("/nowhere/locked", mine),
        ("/Volumes/unplugged/rama", mine),
    ]:
        comment = {"worktree": folder} | ({"checkout": checkout} if checkout else {})
        comments[clean.wt.database_name(Path(folder), "p")] = comment
    porcelain = (
        f"worktree {mine}\nHEAD abc\n\n"
        "worktree /nowhere/locked\nHEAD abc\nlocked on a disk\n\n"
        "worktree /Volumes/unplugged/rama\nHEAD abc\nprunable gone\n"
    )
    monkeypatch.setattr(clean.wt, "_git", lambda *_: porcelain.encode())
    monkeypatch.setattr(clean.wt, "_read_comment", lambda _, name: comments[name])
    server = Rows([(name, 1, 0) for name in comments])

    found = {d.comment["worktree"]: d for d in clean.inspect(server)}
    reasons = {folder: clean.why_not(d, "p", "own") for folder, d in found.items()}

    assert reasons["/nowhere/forgotten"] is None
    assert "otra copia" in reasons["/nowhere/other_clone"]
    assert "qué copia" in reasons["/nowhere/old"]
    assert "bloqueada" in reasons["/nowhere/locked"]
    assert "disco sin conectar" in reasons["/Volumes/unplugged/rama"]
    assert "autovacuum worker" in server.queries[0]


def test_git_failing_is_refused(clean: ModuleType, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(clean.wt, "_git", lambda *_: None)

    with pytest.raises(clean.wt.Refusal, match="Sin eso no borro ninguna base más"):
        clean.inspect(Rows([]))


# -- deleting -------------------------------------------------------------------------------


def _deleting(
    clean: ModuleType, monkeypatch: pytest.MonkeyPatch, *looks: list, flush: bool = False
) -> list[str]:
    """Run `--borrar`, confirmed; each look at the server returns the next of `looks`.
    Returns the names that got a DROP."""
    dropped: list[str] = []
    _serve(clean, monkeypatch, [])
    seen = iter(looks)
    monkeypatch.setattr(clean, "inspect", lambda _: next(seen))
    monkeypatch.setattr(clean.wt, "_redis", lambda number=0: None)
    monkeypatch.setattr(clean, "unknown_numbers", lambda *_: [])
    monkeypatch.setattr(clean.wt, "_server_lock", lambda: nullcontext(Server()))
    monkeypatch.setattr(clean.wt, "_sql", lambda _, __, name: dropped.append(name))
    if not flush:
        monkeypatch.setattr(clean.wt, "empty_redis", lambda *_: "emptied")
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True, raising=False)
    monkeypatch.setattr("builtins.input", lambda _: "borrar")
    assert clean.clean(delete=True) == 0
    return dropped


def _orphan(clean: ModuleType, folder: str, **comment: object) -> Any:
    name = clean.wt.database_name(Path(folder), "p")
    checkout = str(clean.wt.main_checkout())
    return _database(clean, name, comment={"worktree": folder, "checkout": checkout, **comment})


def test_a_database_is_dropped_only_if_the_re_check_still_says_yes(
    clean: ModuleType, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("QUALIFY_LOCAL_DB_PREFIX", "p")
    first, second = _orphan(clean, "/nowhere/a"), _orphan(clean, "/nowhere/b")
    busy = replace(second, connections=1)

    # The listing, then one look before each DROP: the second got a connection meanwhile.
    dropped = _deleting(clean, monkeypatch, [first, second], [first, second], [first, busy])

    assert dropped == [first.name]
    printed = capfd.readouterr().out
    assert f"No borré {second.name}: está en uso. Cierra lo que esté conectado" in printed
    assert "Listo: borré 1 de 2 bases. Las demás no las borré; arriba dice por qué." in printed


def test_a_redis_failure_after_a_drop_goes_on_with_the_next(
    clean: ModuleType, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    def gone(_: object) -> int:
        raise clean.wt.Refusal("Redis off")

    monkeypatch.setenv("QUALIFY_LOCAL_DB_PREFIX", "p")
    monkeypatch.setattr(clean.wt, "_redis_databases", gone)
    rows = [_orphan(clean, "/nowhere/a", redis=20), _orphan(clean, "/nowhere/b", redis=21)]

    dropped = _deleting(clean, monkeypatch, rows, rows, rows, flush=True)

    assert dropped == [row.name for row in rows]
    printed = capfd.readouterr().out
    assert "No vacié el Redis 20" in printed and "No vacié el Redis 21" in printed
    assert "Listo: borré 2 de 2 bases." in printed
