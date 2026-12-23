"""Static guard: no NEW import cycle between the modules of ``qualify_api``.

A module is a top-level entry of ``qualify_api`` (a package directory or a single ``.py`` file).
Every import between modules counts: absolute, relative and inside functions. Imports under
``if TYPE_CHECKING:`` are ignored because they never run. Today's cycles are debt, listed below;
both lists can only shrink.

Two checks: (1) no mutual pair (A imports B and B imports A) beyond ``_KNOWN_PAIRS``; (2) once
the edges of those pairs (both directions) and ``_KNOWN_CYCLE_EDGES`` are removed, no cycle of
any length is left. Limit of (2): a new longer cycle that runs through a removed edge is not
seen. A pure AST test: it imports no application code.
"""

from __future__ import annotations

import ast
from graphlib import CycleError, TopologicalSorter
from pathlib import Path

import pytest

_SRC = Path(__file__).resolve().parents[1] / "src" / "qualify_api"

# Mutual pairs that already existed (m-25397973). Remove a line when its cycle is gone; never add.
_KNOWN_PAIRS: list[tuple[str, str]] = [
    ("ads", "connections"),
    ("ads", "intent"),
    ("ads", "webhooks"),
    ("ads", "whatsapp"),
    ("auth", "mail"),
    ("auth", "meegle"),
    ("auth", "tenancy"),
    ("business_info", "creative"),
    ("catalog", "creative"),
    ("catalog", "planner"),
    ("config", "connections"),
    ("connections", "pinterest"),
    ("consumption", "meegle"),
    ("conversations", "followups"),
    ("conversations", "inbox"),
    ("conversations", "webhooks"),
    ("creative", "mail"),
    ("creative", "planner"),
    ("creative", "referentes"),
    ("creative", "whatsapp"),
    ("creators", "referentes"),
    ("followups", "intent"),
    ("hashtags", "referentes"),
    ("http", "mail"),
    ("http", "pinterest"),
    ("inbox", "whatsapp"),
    ("mail", "meegle"),
    ("mail", "webhooks"),
    ("meegle", "webhooks"),
    ("planner", "publishing"),
    ("webhooks", "whatsapp"),
]

# Imports (importer, imported) that close longer cycles with no mutual pair in them. Without the
# pairs above, connections/purge.py -> webhooks still leads back to connections through other
# modules (webhooks -> mentions -> connections, for one). This single edge is the smallest set
# that leaves the rest acyclic. Same rule: it can only shrink.
_KNOWN_CYCLE_EDGES: list[tuple[str, str]] = [
    ("connections", "webhooks"),
]

_RULE = "See docs/reglas-desarrollo.md §2 rule 3."

Edges = dict[tuple[str, str], list[str]]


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
                site = f"{path.relative_to(root.parent)}:{node.lineno}"
                edges.setdefault((source, target), []).append(site)
    return edges


def _reaches(edges: set[tuple[str, str]], start: str, goal: str) -> bool:
    seen: set[str] = set()
    pending = [start]
    while pending:
        current = pending.pop()
        for source, target in edges:
            if source == current and target not in seen:
                seen.add(target)
                pending.append(target)
    return goal in seen


def _new_cycles(
    edges: Edges, pairs: list[tuple[str, str]], cycle_edges: list[tuple[str, str]]
) -> list[str]:
    known = set(pairs)
    failures = [
        f"New import cycle between '{a}' and '{b}'.\n"
        f"  {a} -> {b}: {', '.join(edges[a, b][:3])}\n"
        f"  {b} -> {a}: {', '.join(edges[b, a][:3])}"
        for a, b in sorted(edges)
        if a < b and (b, a) in edges and (a, b) not in known
    ]
    skipped = {*pairs, *((b, a) for a, b in pairs), *cycle_edges}
    graph: dict[str, list[str]] = {}
    for source, target in sorted(edges):
        # Mutual pairs are reported above (or known): here only longer cycles remain.
        if (source, target) not in skipped and (target, source) not in edges:
            graph.setdefault(source, []).append(target)
    try:
        TopologicalSorter(graph).prepare()
    except CycleError as error:
        cycle: list[str] = error.args[1][::-1]  # reversed: each one imports the next
        steps = "\n".join(
            f"  {a} -> {b}: {', '.join(edges[a, b][:3])}" for a, b in zip(cycle, cycle[1:])
        )
        failures.append(f"New import cycle: {' -> '.join(cycle)}.\n{steps}")
    return failures


def _stale_exceptions(
    edges: Edges, pairs: list[tuple[str, str]], cycle_edges: list[tuple[str, str]]
) -> list[str]:
    stale = [
        f"'{a}' and '{b}' are no longer a cycle: remove the pair from _KNOWN_PAIRS."
        for a, b in pairs
        if (a, b) not in edges or (b, a) not in edges
    ]
    skipped = {*pairs, *((b, a) for a, b in pairs), *cycle_edges}
    rest = set(edges) - skipped
    stale += [
        f"'{a}' -> '{b}' no longer closes a cycle: remove it from _KNOWN_CYCLE_EDGES."
        for a, b in cycle_edges
        if (a, b) not in edges or not _reaches(rest, b, a)
    ]
    return stale


_EDGES = _module_edges(_SRC)


def test_no_new_module_cycle() -> None:
    failures = _new_cycles(_EDGES, _KNOWN_PAIRS, _KNOWN_CYCLE_EDGES)
    assert not failures, "\n".join([*failures, _RULE])


def test_the_exception_lists_only_shrink() -> None:
    stale = _stale_exceptions(_EDGES, _KNOWN_PAIRS, _KNOWN_CYCLE_EDGES)
    assert not stale, "\n".join(stale)
    assert _KNOWN_PAIRS == sorted({tuple(sorted(pair)) for pair in _KNOWN_PAIRS})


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
    [failure] = _new_cycles(edges, [], [])
    assert "'a' and 'b'" in failure
    assert "qualify_api/a/service.py:1" in failure
    assert "qualify_api/b/service.py:" in failure


@pytest.mark.parametrize("guard", ["TYPE_CHECKING", "typing.TYPE_CHECKING"])
def test_type_checking_imports_are_ignored(tmp_path: Path, guard: str) -> None:
    edges = _package(
        tmp_path,
        {"a.py": "from . import b\n", "b.py": f"if {guard}:\n    from qualify_api import a\n"},
    )
    assert set(edges) == {("a", "b")}


def test_detects_a_three_module_cycle(tmp_path: Path) -> None:
    edges = _package(
        tmp_path,
        {
            "a.py": "from qualify_api import b\n",
            "b.py": "from qualify_api import c\n",
            "c/__init__.py": "from .. import a\n",
        },
    )
    [failure] = _new_cycles(edges, [], [])
    for step in ("a -> b: qualify_api/a.py:1", "b -> c: ", "c -> a: qualify_api/c/__init__.py:1"):
        assert step in failure
    assert not _new_cycles(edges, [], [("c", "a")])
    assert not _stale_exceptions(edges, [], [("c", "a")])


def test_reports_stale_exceptions(tmp_path: Path) -> None:
    edges = _package(tmp_path, {"a.py": "from qualify_api import b\n", "b.py": ""})
    pair, edge = _stale_exceptions(edges, [("a", "b")], [("a", "b")])
    assert "remove the pair" in pair
    assert "_KNOWN_CYCLE_EDGES" in edge
