"""Static guard: every public component of `Qualify/ui/` is in the `qualify-ui` skill catalog.

An agent picks a component from the catalog before writing raw Reflex, so a component that is
not there gets written again. Sibling of `test_design_system_guard.py`: pure AST and text, no
Reflex import.

A public component is:

* any name in `__all__` of `ui/__init__.py`, except ALL_CAPS constants and the names in
  `_NOT_COMPONENTS`; and
* any public top-level function of `ui/*.py` annotated to return `rx.Component`, exported or not.

The catalog is the «Components» column of the «Ready» table in `SKILL.md` and of the tables in
`references/internal.md`; a name mentioned only in prose does not count.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

_APP_ROOT = Path(__file__).resolve().parent
_UI_DIR = _APP_ROOT / "ui"
_SKILL_DIR = _APP_ROOT.parent / ".claude" / "skills" / "qualify-ui"
_SKILL = _SKILL_DIR / "SKILL.md"
_INTERNAL = _SKILL_DIR / "references" / "internal.md"

# `__all__` entries that draw nothing (one reason each). ALL_CAPS constants need no entry.
_NOT_COMPONENTS: dict[str, str] = {
    "tokens": "the module of design tokens",
    "NavState": "the shell's state class",
    "asset_script": "returns a script's text",
    "go_to_step": "returns an event",
    "settle_step": "returns an event",
}


def _trees() -> list[ast.Module]:
    return [
        ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for path in sorted(_UI_DIR.glob("*.py"))
        if not path.name.startswith("test_")
    ]


def _exports() -> set[str]:
    tree = ast.parse((_UI_DIR / "__init__.py").read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
            isinstance(t, ast.Name) and t.id == "__all__" for t in node.targets
        ):
            return set(ast.literal_eval(node.value))
    raise AssertionError("Qualify/ui/__init__.py has no plain `__all__ = [...]`")


def _public_functions() -> list[ast.FunctionDef]:
    return [
        node
        for tree in _trees()
        for node in tree.body
        if isinstance(node, ast.FunctionDef) and not node.name.startswith("_")
    ]


def _component_functions() -> set[str]:
    return {
        node.name
        for node in _public_functions()
        if node.returns is not None and "rx.Component" in ast.unparse(node.returns)
    }


def _required() -> set[str]:
    exported = {n for n in _exports() if not n.isupper() and n not in _NOT_COMPONENTS}
    return exported | _component_functions()


def _existing() -> set[str]:
    defined = {
        node.name
        for tree in _trees()
        for node in tree.body
        if isinstance(node, ast.FunctionDef | ast.ClassDef) and not node.name.startswith("_")
    }
    return defined | _exports()


def _catalogued(markdown: str) -> set[str]:
    """Whole backticked names of the second column of every table row."""
    return {
        name
        for line in markdown.splitlines()
        if line.startswith("|") and len(cells := line.split("|")) > 3
        for name in re.findall(r"`([^`]+)`", cells[2])
    }


def _ready_section(markdown: str) -> str:
    found = re.search(r"^## Ready$(.*?)(?=^## |\Z)", markdown, re.MULTILINE | re.DOTALL)
    assert found, f"{_SKILL} has no «## Ready» section"
    return found.group(1)


def _catalog() -> set[str]:
    return _catalogued(_ready_section(_SKILL.read_text(encoding="utf-8"))) | _catalogued(
        _INTERNAL.read_text(encoding="utf-8")
    )


def _missing(required: set[str], catalog: set[str]) -> list[str]:
    return sorted(required - catalog)


def _stale(catalog: set[str], existing: set[str]) -> list[str]:
    return sorted(catalog - existing)


def test_every_ui_component_is_in_the_catalog() -> None:
    missing = _missing(_required(), _catalog())
    assert not missing, (
        f"Qualify/ui components missing from the catalog: {missing}. Add each, in backticks, to "
        "the «Components» column of «Ready» in .claude/skills/qualify-ui/SKILL.md (shell or "
        "one-screen pieces: references/internal.md)."
    )


def test_catalog_names_only_what_exists() -> None:
    stale = _stale(_catalog(), _existing())
    assert not stale, (
        f"The qualify-ui catalog names what Qualify/ui no longer has: {stale}. Remove or rename "
        "it in .claude/skills/qualify-ui/SKILL.md or references/internal.md."
    )


def test_not_components_list_is_honest() -> None:
    assert not sorted(set(_NOT_COMPONENTS) - _exports()), "_NOT_COMPONENTS names a removed export"
    drawn = sorted(set(_NOT_COMPONENTS) & _component_functions())
    assert not drawn, f"these return rx.Component, drop them from _NOT_COMPONENTS: {drawn}"


def test_every_public_ui_function_declares_its_return() -> None:
    """Without an annotation a component would slip past the guard."""
    bare = sorted(node.name for node in _public_functions() if node.returns is None)
    assert not bare, f"add a return type to: {bare}"


def test_guard_detects_a_missing_name() -> None:
    """A longer name, or a mention outside the column, does not cover a component."""
    table = _catalogued("| `clip_player` | `clip_player_script` | ready |\n\nprose `clip_player`")
    assert _missing({"clip_player", "clip_player_script"}, table) == ["clip_player"]


def test_guard_detects_a_stale_name() -> None:
    table = _catalogued("| Need of `prose` | `card`, `gone_card` | ready |")
    assert _stale(table, {"card"}) == ["gone_card"]
