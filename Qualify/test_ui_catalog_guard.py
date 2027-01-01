"""Static guard: every public component of `Qualify/ui/` is in the `qualify-ui` skill catalog.

An agent picks a component from the catalog before writing raw Reflex, so a component that is
not there gets written again. Sibling of `test_design_system_guard.py`: pure AST and text, no
Reflex import.

A public component is:

* any name in `__all__` of `ui/__init__.py`, except ALL_CAPS constants and the names in
  `_NOT_COMPONENTS`; and
* exported or not: a public top-level function of `ui/*.py` annotated to return `rx.Component`,
  a public class built on an `rx.*` component, an `rx.memo` (assigned or decorating), and a
  public function returning a `Var` unless it is in `_VAR_HELPERS`.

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

# Public functions returning a `Var` that draw nothing (one reason each).
_VAR_HELPERS: dict[str, str] = {
    "busy_label": "the text of a menu label",
    "route_is_current": "a condition",
    "drawer_open": "a condition",
    "assist_shown_closed": "a condition",
    "body_class": "a class name",
    "tone_color": "a colour",
    "figure_color": "a colour",
    "zone_tint": "a colour",
    "zone_line": "a colour",
    "zone_ink": "a colour",
    "opens_chat": "attributes for a control",
    "chat_heading": "attributes for a heading",
}

# `rx.*` bases that are not components.
_NOT_COMPONENT_BASES = {"rx.State", "rx.Base", "rx.Model"}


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


def _public_functions(trees: list[ast.Module]) -> list[ast.FunctionDef]:
    return [
        node
        for tree in trees
        for node in tree.body
        if isinstance(node, ast.FunctionDef) and not node.name.startswith("_")
    ]


def _returns(node: ast.FunctionDef) -> str:
    return ast.unparse(node.returns) if node.returns is not None else ""


def _component_functions(trees: list[ast.Module]) -> set[str]:
    return {n.name for n in _public_functions(trees) if "rx.Component" in _returns(n)}


def _var_functions(trees: list[ast.Module]) -> set[str]:
    return {n.name for n in _public_functions(trees) if re.search(r"\bVar\b", _returns(n))}


def _component_classes(trees: list[ast.Module]) -> set[str]:
    """Classes on an `rx.*` component base, directly or through another such class."""
    found: set[str] = set()
    classes = [n for tree in trees for n in tree.body if isinstance(n, ast.ClassDef)]
    while True:
        more = {
            node.name
            for node in classes
            for base in map(ast.unparse, node.bases)
            if base in found or (base.startswith("rx.") and base not in _NOT_COMPONENT_BASES)
        } - found
        if not more:
            return {name for name in found if not name.startswith("_")}
        found |= more


def _is_memo(node: ast.expr) -> bool:
    return any(isinstance(n, ast.Attribute) and ast.unparse(n) == "rx.memo" for n in ast.walk(node))


def _memos(trees: list[ast.Module]) -> set[str]:
    found: set[str] = set()
    for node in (n for tree in trees for n in tree.body):
        if isinstance(node, ast.FunctionDef) and any(map(_is_memo, node.decorator_list)):
            found.add(node.name)
        if isinstance(node, ast.Assign | ast.AnnAssign) and node.value and _is_memo(node.value):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            found |= {t.id for t in targets if isinstance(t, ast.Name)}
    return {name for name in found if not name.startswith("_")}


def _unexported(trees: list[ast.Module]) -> set[str]:
    return (
        _component_functions(trees)
        | _component_classes(trees)
        | _memos(trees)
        | (_var_functions(trees) - set(_VAR_HELPERS))
    )


def _required() -> set[str]:
    exported = {n for n in _exports() if not n.isupper() and n not in _NOT_COMPONENTS}
    return exported | _unexported(_trees())


def _existing() -> set[str]:
    defined = {
        node.name
        for tree in _trees()
        for node in tree.body
        if isinstance(node, ast.FunctionDef | ast.ClassDef) and not node.name.startswith("_")
    }
    return defined | _memos(_trees()) | _exports()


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
    drawn = sorted(set(_NOT_COMPONENTS) & _component_functions(_trees()))
    assert not drawn, f"these return rx.Component, drop them from _NOT_COMPONENTS: {drawn}"


def test_var_helpers_list_is_honest() -> None:
    gone = sorted(set(_VAR_HELPERS) - _var_functions(_trees()))
    assert not gone, f"_VAR_HELPERS names what no longer returns a Var: {gone}"


def test_every_public_ui_function_declares_its_return() -> None:
    """Without an annotation a component would slip past the guard."""
    bare = sorted(node.name for node in _public_functions(_trees()) if node.returns is None)
    assert not bare, f"add a return type to: {bare}"


def test_guard_detects_a_missing_name() -> None:
    """A longer name, or a mention outside the column, does not cover a component."""
    table = _catalogued("| `clip_player` | `clip_player_script` | ready |\n\nprose `clip_player`")
    assert _missing({"clip_player", "clip_player_script"}, table) == ["clip_player"]


def test_guard_detects_a_stale_name() -> None:
    table = _catalogued("| Need of `prose` | `card`, `gone_card` | ready |")
    assert _stale(table, {"card"}) == ["gone_card"]


def test_guard_detects_component_classes() -> None:
    trees = [
        ast.parse(
            "class Img(rx.el.Img): pass\n"
            "class Sub(Img): pass\n"
            "class Shell(rx.State): pass\n"
            "class Item: pass\n"
            "class _Private(rx.Component): pass\n"
        )
    ]
    assert _unexported(trees) == {"Img", "Sub"}


def test_guard_detects_memos() -> None:
    trees = [
        ast.parse(
            "row = rx.memo(_row)\n_hidden = rx.memo(_row)\n@rx.memo\ndef tile(): pass\nWIDTH = 3\n"
        )
    ]
    assert _memos(trees) == {"row", "tile"}


def test_guard_detects_var_helpers() -> None:
    trees = [
        ast.parse(
            "def warning() -> Var[str]: pass\n"
            "def body_class() -> str | rx.Var[str]: pass\n"
            "def plain() -> str: pass\n"
        )
    ]
    assert _unexported(trees) == {"warning"}
