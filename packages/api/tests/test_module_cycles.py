"""Static guard: no NEW import cycle between the modules of ``qualify_api``.

A module is a top-level entry of ``qualify_api`` (a package directory or a single ``.py`` file).
Every import between modules counts: absolute, relative and inside functions. Imports under
``if TYPE_CHECKING:`` are ignored because they never run.

The edge A -> B (A imports B) is cyclic when B also reaches A, that is, both are in the same
strongly connected component. Every cyclic edge must be in ``_KNOWN_CYCLIC_IMPORTS``: an import
that closes a cycle of any length is itself a cyclic edge. A pure AST test: it imports no
application code.
Accepted gaps: ``importlib``, names re-exported by ``qualify_api/__init__.py``, and TYPE_CHECKING
conditions other than the plain form (counted as runtime).
"""

from __future__ import annotations

import ast
import textwrap
from pathlib import Path

import pytest

_SRC = Path(__file__).resolve().parents[1] / "src" / "qualify_api"

Edges = dict[tuple[str, str], list[str]]
Known = dict[str, tuple[str, ...]]

# Imports that were already part of a cycle (m-25397973). It can only shrink: remove an
# entry when its cycle is gone; never add one.
# fmt: off
_KNOWN_CYCLIC_IMPORTS: Known = {
    "ads": (
        "catalog", "config", "connections", "creative", "intent", "referentes", "tenancy",
        "webhooks", "whatsapp",
    ),
    "assisted": ("catalog", "connections", "tenancy"),
    "auth": ("mail", "meegle", "tenancy"),
    "business_info": ("catalog", "creative", "planner", "tenancy", "whatsapp"),
    "catalog": ("creative", "planner", "tenancy"),
    "claude_tools": ("consumption",),
    "comment_analysis": (
        "ads", "connections", "followups", "intent", "mentions", "planner", "sentiment",
    ),
    "config": ("connections",),
    "connections": ("ads", "config", "pinterest", "tenancy", "webhooks"),
    "consumption": ("meegle", "tenancy"),
    "conversations": (
        "ads", "assisted", "claude_tools", "config", "connections", "followups", "inbox",
        "mentions", "publishing", "tenancy", "webhooks", "whatsapp",
    ),
    "creative": (
        "auth", "business_info", "catalog", "claude_tools", "config", "connections", "consumption",
        "hashtags", "inbox", "mail", "pinterest", "planner", "plans", "publishing", "referentes",
        "stock", "support", "tenancy", "vendors", "whatsapp",
    ),
    "creators": ("referentes", "tenancy", "vendors"),
    "followups": (
        "claude_tools", "config", "connections", "conversations", "inbox", "intent", "replies",
        "sentiment", "tenancy",
    ),
    "hashtags": ("claude_tools", "creators", "referentes", "tenancy", "vendors"),
    "http": (
        "assisted", "catalog", "config", "connections", "creative", "inbox", "larkbot", "leads",
        "mail", "meegle", "mentions", "pinterest", "publishing", "replies", "sentiment", "webhooks",
        "whatsapp",
    ),
    "inbox": (
        "assisted", "config", "connections", "conversations", "publishing", "tenancy", "whatsapp",
    ),
    "intent": ("ads", "claude_tools", "connections", "followups", "inbox", "sentiment", "tenancy"),
    "larkbot": ("claude_tools", "config", "meegle"),
    "leads": ("config", "tenancy"),
    "mail": ("auth", "config", "creative", "http", "meegle", "publishing", "webhooks"),
    "meegle": (
        "auth", "claude_tools", "consumption", "creative", "hashtags", "mail", "plans", "tenancy",
        "vendors", "webhooks",
    ),
    "mentions": ("config", "connections", "sentiment", "tenancy"),
    "pinterest": ("config", "connections", "http"),
    "planner": (
        "ads", "catalog", "config", "connections", "creative", "inbox", "plans", "publishing",
        "referentes", "stock", "support", "tenancy",
    ),
    "plans": ("support", "tenancy", "whatsapp"),
    "publishing": ("config", "connections", "planner", "tenancy"),
    "referentes": (
        "catalog", "claude_tools", "creative", "creators", "hashtags", "tenancy", "vendors",
    ),
    "replies": (
        "assisted", "claude_tools", "config", "connections", "conversations", "inbox", "intent",
        "sentiment", "tenancy",
    ),
    "sentiment": ("connections", "inbox", "tenancy"),
    "stock": ("tenancy",),
    "support": ("config", "tenancy"),
    "tenancy": ("auth",),
    "vendors": ("consumption", "support"),
    "webhooks": (
        "ads", "comment_analysis", "conversations", "mail", "meegle", "mentions", "sentiment",
        "whatsapp",
    ),
    "whatsapp": (
        "ads", "auth", "catalog", "claude_tools", "config", "connections", "creative", "inbox",
        "leads", "mentions", "publishing", "support", "tenancy", "webhooks",
    ),
}
# fmt: on

_RULE = (
    "Break the cycle: move the shared code to a module outside it, or have the caller pass the "
    "value in. Moving the import inside a function does not help. Do not add it to "
    "_KNOWN_CYCLIC_IMPORTS. See docs/reglas-desarrollo.md §2 rule 3."
)


def _imported_names(node: ast.AST, package: list[str]) -> list[list[str]]:
    """Dotted names an import statement may load; ``package`` anchors relative imports."""
    if isinstance(node, ast.Import):
        return [alias.name.split(".") for alias in node.names]
    if isinstance(node, ast.ImportFrom):
        base = package[: len(package) - node.level + 1] if node.level else []
        base = base + (node.module.split(".") if node.module else [])
        return [[*base, alias.name] for alias in node.names]
    return []


def _runtime_nodes(node: ast.AST) -> list[ast.AST]:
    """Every node under ``node``, skipping the bodies of ``if TYPE_CHECKING:``."""
    if isinstance(node, ast.If) and ast.unparse(node.test) in (
        "TYPE_CHECKING",
        "typing.TYPE_CHECKING",
    ):
        children: list[ast.AST] = list(node.orelse)
    else:
        children = list(ast.iter_child_nodes(node))
    return [node, *(found for child in children for found in _runtime_nodes(child))]


def _module_edges(root: Path) -> Edges:
    """``(importer, imported)`` between top-level modules, with the file:line of each import."""
    files = sorted(root.rglob("*.py"))
    modules = {path.relative_to(root).parts[0].removesuffix(".py") for path in files}
    modules.discard("__init__")
    edges: Edges = {}
    for path in files:
        parts = path.relative_to(root).parts
        source = parts[0].removesuffix(".py")
        if source not in modules:
            continue
        package = [root.name, *parts[:-1]]
        text = path.read_text(encoding="utf-8")
        for node in _runtime_nodes(ast.parse(text, filename=str(path))):
            targets = {
                name[1]
                for name in _imported_names(node, package)
                if len(name) > 1 and name[0] == root.name and name[1] in modules
            }
            for target in sorted(targets - {source}):
                site = f"{path.relative_to(root.parent).as_posix()}:{node.lineno}"
                edges.setdefault((source, target), []).append(site)
    return edges


def _path(edges: Edges, start: str, goal: str) -> list[str] | None:
    """Shortest chain of imports from ``start`` to ``goal``, or None."""
    imports: dict[str, list[str]] = {}
    for source, target in sorted(edges):
        imports.setdefault(source, []).append(target)
    paths = {start: [start]}
    pending = [start]
    for current in pending:  # grows while iterating: breadth first
        for target in imports.get(current, []):
            if target not in paths:
                paths[target] = [*paths[current], target]
                pending.append(target)
    return paths.get(goal)


def _cyclic_edges(edges: Edges) -> dict[tuple[str, str], list[str]]:
    """Each cyclic edge (A, B) with the shortest path back from B to A."""
    back = {(a, b): _path(edges, b, a) for a, b in sorted(edges)}
    return {edge: path for edge, path in back.items() if path}


def _step(edges: Edges, source: str, target: str) -> str:
    return f"  {source} -> {target}: {', '.join(edges[source, target][:3])}"


def _new_cycles(edges: Edges, known: Known) -> list[str]:
    """One message per component that has unlisted cyclic edges, with one cycle as proof."""
    groups: dict[frozenset[str], dict[tuple[str, str], list[str]]] = {}
    for (a, b), back in _cyclic_edges(edges).items():
        if b not in known.get(a, ()):
            component = frozenset(
                m
                for m in {name for edge in edges for name in edge}
                if m == a or (_path(edges, a, m) and _path(edges, m, a))
            )
            groups.setdefault(component, {})[a, b] = back
    failures = []
    for unlisted in groups.values():
        (a, b), back = min(unlisted.items(), key=lambda item: (len(item[1]), item[0]))
        cycle = [a, *back]
        failures.append(
            "New import cycle. Imports that are now part of a cycle and were not before:\n"
            + "\n".join(_step(edges, *edge) for edge in unlisted)
            + f"\nOne of those cycles, {' -> '.join(cycle)}:\n"
            + "\n".join(_step(edges, x, y) for x, y in zip(cycle, cycle[1:]))
        )
    return failures


def _render(known: Known) -> str:
    """``known`` as the source of ``_KNOWN_CYCLIC_IMPORTS``, within line length 100."""
    lines = ["_KNOWN_CYCLIC_IMPORTS: Known = {"]
    for module, targets in sorted(known.items()):
        names = ", ".join(f'"{target}"' for target in sorted(targets))
        comma = "," if len(targets) == 1 else ""
        line = f'    "{module}": ({names}{comma}),'
        if len(line) <= 100:
            lines.append(line)
            continue
        wrapped = textwrap.wrap(f"{names},", 92, break_on_hyphens=False)
        lines += [f'    "{module}": (', *(f"        {part}" for part in wrapped), "    ),"]
    return "\n".join([*lines, "}"])


def _stale_edges(edges: Edges, known: Known) -> list[str]:
    """Listed edges that are gone or no longer cyclic, and the literal without them."""
    cyclic = set(_cyclic_edges(edges))
    stale = [(a, b) for a, targets in known.items() for b in targets if (a, b) not in cyclic]
    if not stale:
        return []
    kept = {a: tuple(b for b in targets if (a, b) in cyclic) for a, targets in known.items()}
    gone = ", ".join(f"{a} -> {b}" for a, b in stale)
    return [
        f"Good: the list can shrink. No longer cyclic: {gone}. "
        "Replace _KNOWN_CYCLIC_IMPORTS in packages/api/tests/test_module_cycles.py with:\n\n"
        + _render({a: targets for a, targets in kept.items() if targets})
    ]


_EDGES = _module_edges(_SRC)


def test_no_new_module_cycle() -> None:
    failures = _new_cycles(_EDGES, _KNOWN_CYCLIC_IMPORTS)
    assert not failures, "\n\n".join([*failures, _RULE])


def test_the_known_list_only_shrinks() -> None:
    stale = _stale_edges(_EDGES, _KNOWN_CYCLIC_IMPORTS)
    assert not stale, "\n".join(stale)


def _package(tmp_path: Path, files: dict[str, str]) -> Edges:
    root = tmp_path / "qualify_api"
    for name, source in {"__init__.py": "", **files}.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(source, encoding="utf-8")
    return _module_edges(root)


@pytest.mark.parametrize(
    "statement",
    [
        "import qualify_api.a.service",
        "from qualify_api.a import service",
        "from qualify_api import a",
        "from .. import a",
        "from ..a.service import thing",
        "def late() -> None:\n    from qualify_api.a import service",
    ],
)
def test_detects_every_import_form(tmp_path: Path, statement: str) -> None:
    edges = _package(
        tmp_path,
        {"a/service.py": "from qualify_api.b import service\n", "b/service.py": statement},
    )
    [failure] = _new_cycles(edges, {})
    assert "a -> b: qualify_api/a/service.py:1" in failure
    assert "b -> a: qualify_api/b/service.py:" in failure


@pytest.mark.parametrize("guard", ["TYPE_CHECKING", "typing.TYPE_CHECKING"])
def test_type_checking_imports_are_ignored(tmp_path: Path, guard: str) -> None:
    edges = _package(
        tmp_path,
        {"a.py": "from . import b\n", "b.py": f"if {guard}:\n    from qualify_api import a\n"},
    )
    assert set(edges) == {("a", "b")}


def _imports(tmp_path: Path, **modules: str) -> Edges:
    """A package of one-file modules; each value names the modules it imports."""
    return _package(
        tmp_path,
        {
            f"{name}.py": "".join(f"from qualify_api import {t}\n" for t in targets.split())
            for name, targets in modules.items()
        },
    )


def test_detects_a_three_module_cycle(tmp_path: Path) -> None:
    edges = _imports(tmp_path, a="b", b="c", c="a")
    [failure] = _new_cycles(edges, {})
    for step in ("a -> b: qualify_api/a.py:1", "b -> c: ", "c -> a: qualify_api/c.py:1"):
        assert step in failure
    assert not _new_cycles(edges, {"a": ("b",), "b": ("c",), "c": ("a",)})


def test_a_new_edge_inside_a_known_component_fails(tmp_path: Path) -> None:
    edges = _imports(tmp_path, a="b c", b="c", c="a")
    [failure] = _new_cycles(edges, {"a": ("b",), "b": ("c",), "c": ("a",)})
    assert "not before:\n  a -> c: qualify_api/a.py:2\nOne of those cycles, a -> c -> a" in failure


def test_an_edge_closing_a_long_cycle_through_known_edges_fails(tmp_path: Path) -> None:
    # a <-> b and c <-> d are known; b -> c exists one way, so d -> a closes a long cycle.
    edges = _imports(tmp_path, a="b", b="a c", c="d", d="c a")
    [failure] = _new_cycles(edges, {"a": ("b",), "b": ("a",), "c": ("d",), "d": ("c",)})
    assert "  b -> c: " in failure
    assert "  d -> a: " in failure


def test_an_edge_that_closes_no_cycle_passes(tmp_path: Path) -> None:
    edges = _imports(tmp_path, a="b c", b="a", c="")
    assert not _new_cycles(edges, {"a": ("b",), "b": ("a",)})


def test_a_stale_edge_fails_and_prints_the_new_literal(tmp_path: Path) -> None:
    edges = _imports(tmp_path, a="b c", b="a", c="")
    known = {"a": ("b", "c"), "b": ("a",), "c": ("a",)}
    [failure] = _stale_edges(edges, known)
    assert failure.startswith("Good: the list can shrink.")
    assert failure.endswith(_render({"a": ("b",), "b": ("a",)}))
