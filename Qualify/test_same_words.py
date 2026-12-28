"""CONS-17 (m-25418617): one name for the same thing, and one «Pronto»."""

from __future__ import annotations

import ast
from collections.abc import Iterator
from pathlib import Path

from Qualify.planner_vm import TEMPERATURE_ICONS, history_help, history_word, temperature

APP = Path(__file__).parent
#: Not the temperature: the glyph of the «popular» hashtags.
_OTHER_FLAMES = {("creative_pages.py", "flame")}


def _sources() -> Iterator[tuple[Path, ast.Module]]:
    for path in sorted(APP.rglob("*.py")):
        if not path.name.startswith("test_"):
            yield path, ast.parse(path.read_text(encoding="utf-8"))


def _strings(tree: ast.Module) -> Iterator[str]:
    """Every string literal but docstrings."""
    docs = {id(n.value) for n in ast.walk(tree) if isinstance(n, ast.Expr)}
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docs:
            yield node.value


def test_no_retired_word_or_temperature_icon_is_on_screen() -> None:
    found = [
        (path.name, text)
        for path, tree in _sources()
        for text in _strings(tree)
        if "Nueva publicación" in text
        or "Próximamente" in text
        or (text in ("flame", "snowflake") and (path.name, text) not in _OTHER_FLAMES)
    ]
    assert found == []


def test_pronto_is_drawn_only_by_soon_badge() -> None:
    drawn = [
        path.relative_to(APP).as_posix()
        for path, tree in _sources()
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and getattr(node.func, "id", "") == "tone_badge"
        and node.args
        and isinstance(node.args[0], ast.Constant)
        and node.args[0].value == "Pronto"
    ]
    assert drawn == ["ui/primitives.py"]


def test_the_hint_is_the_word_and_the_visible_help() -> None:
    assert TEMPERATURE_ICONS == {"cold": "badge-check", "hot": "flask-conical"}
    for n in (0, 1, 3):
        _key, word, hint = temperature(n)
        assert word == history_word(n)
        assert hint == f"{word}. {history_help(n)}"
        assert "funcionó" not in hint
