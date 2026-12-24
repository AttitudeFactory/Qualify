"""`just limpiar-bases` (dev/clean-databases.py, m-25398483): what may be deleted. No server.

The real databases are exercised in `test_worktree_db_db.py`.
"""

from __future__ import annotations

import importlib.util
import sys
from collections.abc import Iterator
from contextlib import nullcontext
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
        "comment": {"worktree": GONE},
        "folder_exists": False,
        "in_git": False,
    }
    return clean.Database(**{**values, **changes})


def test_an_orphan_database_can_be_deleted(clean: ModuleType) -> None:
    assert clean.why_not(_database(clean), "p", "p_wt_own_0") is None


@pytest.mark.parametrize(
    ("name", "changes", "reason"),
    [
        ("", {"connections": 1}, "en uso"),
        ("", {"comment": {}}, "no dice de qué carpeta es"),
        ("", {"comment": {"worktree": 7}}, "no dice de qué carpeta es"),
        ("", {"comment": {"worktree": "/nowhere/otra"}}, "no coincide"),
        ("p_wt_rama_00000000", {}, "no coincide"),
        ("", {"folder_exists": True}, "todavía existe"),
        ("", {"in_git": True}, "git worktree prune"),
        ("other_test", {}, "de pruebas, sin carpeta registrada"),
        ("medusa-muebles", {}, "no es la base de un worktree"),
        ("q_wt_rama_00000000", {}, "no es la base de un worktree"),
    ],
)
def test_every_other_database_says_why_not(
    clean: ModuleType, name: str, changes: dict, reason: str
) -> None:
    assert reason in clean.why_not(_database(clean, name, **changes), "p", "p_wt_own_0")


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
    orphan = _database(clean, comment={"worktree": GONE, "used": "2026-12-01T10:00:00"})
    _serve(clean, monkeypatch, [orphan, _database(clean, "x_test")])

    assert clean.clean(delete=False) == 0

    printed = capfd.readouterr().out
    assert "Se pueden borrar" in printed and orphan.name in printed
    assert "2026-12-01 10:00" in printed and GONE in printed
    assert "de pruebas, sin carpeta registrada" in printed
    assert "just limpiar-bases --borrar" in printed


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
