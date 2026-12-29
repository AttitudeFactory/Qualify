"""The menu map's switch, layout and data (m-25434828). No browser, database or network."""

from __future__ import annotations

import json
import re
from dataclasses import replace
from itertools import combinations
from pathlib import Path

import pytest

from . import menu_map_vm as vm
from .menu_map_layout import StepSize, layout
from .whatsapp_menu_vm import (
    KIND_BUTTONS,
    KIND_HANDOFF,
    KIND_TEXT,
    NONE_VALUE,
    MenuForm,
    NodeForm,
    OptionForm,
    new_node,
)


def _node(kind: str, node_id: str, **fields: object) -> NodeForm:
    return replace(new_node(kind, node_id), **fields)


def _buttons(node_id: str, *targets: str, title: str = "") -> NodeForm:
    options = [OptionForm(f"o{i}", f"Opción {i}", "", t, "") for i, t in enumerate(targets)]
    return _node(KIND_BUTTONS, node_id, title=title, options=options)


def _form(*nodes: NodeForm) -> MenuForm:
    return MenuForm(
        welcome="",
        on_first_message=True,
        start_node=nodes[0].node_id,
        fallback_node=NONE_VALUE,
        keywords=[],
        ice_breakers=[],
        commands=[],
        nodes=list(nodes),
    )


def _tree(count: int) -> MenuForm:
    """`count` steps: each leads to two more and back to the start; the last one is loose."""
    loose = 1 if count > 1 else 0
    used = count - loose
    nodes = []
    for i in range(used):
        children = [f"s{c}" for c in (2 * i + 1, 2 * i + 2) if c < used]
        nodes.append(_buttons(f"s{i}", *children, *(["s0"] if i else [])))
    return _form(*nodes, *([_node(KIND_HANDOFF, "loose")] if loose else []))


@pytest.fixture(autouse=True)
def _on(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(vm.MENU_MAP_SWITCH, "view")


@pytest.mark.parametrize(
    ("value", "mode"),
    [(None, "off"), ("", "off"), ("on", "off"), ("1", "off"), (" View ", "view"), ("edit", "edit")],
)
def test_only_view_and_edit_turn_the_map_on(
    monkeypatch: pytest.MonkeyPatch, value: str | None, mode: str
) -> None:
    monkeypatch.delenv(vm.MENU_MAP_SWITCH)
    if value is not None:
        monkeypatch.setenv(vm.MENU_MAP_SWITCH, value)
    assert vm.menu_map_mode() == mode


def test_off_computes_and_sends_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(vm.MENU_MAP_SWITCH, "off")
    monkeypatch.setattr(vm, "menu_route", lambda *a, **k: pytest.fail("computed"))
    assert vm.menu_map(_tree(12)) is None


def test_no_screen_imports_the_map_yet() -> None:
    """While no screen imports it, nothing of the map runs, travels or downloads.
    m-25434828 leaves it unmounted; the story that shows it replaces this test."""
    imports = re.compile(r"^\s*(from|import)\b.*\bmenu_map", re.MULTILINE)
    found = [
        path.name
        for path in Path(__file__).parent.rglob("*.py")
        if not path.name.startswith(("test_", "menu_map", "tmp_"))
        and imports.search(path.read_text(encoding="utf-8"))
    ]
    assert found == []


@pytest.mark.parametrize("direction", ["LR", "TB"])
@pytest.mark.parametrize("count", [1, 12, 25, 60])
def test_layout_is_deterministic_without_overlaps(count: int, direction: str) -> None:
    size = StepSize(width=200, height=90, rank_gap=40, sibling_gap=10)
    drawn = vm.menu_map(_tree(count), direction, size)
    assert drawn == vm.menu_map(_tree(count), direction, size)
    nodes = drawn["nodes"]
    assert len(nodes) == count
    for a, b in combinations(nodes, 2):
        assert abs(a["x"] - b["x"]) >= size.width or abs(a["y"] - b["y"]) >= size.height
    main = "x" if direction == "LR" else "y"
    at = {n["id"]: n[main] for n in nodes}
    assert all(at[e["source"]] < at[e["target"]] for e in drawn["edges"])
    if count > 1:  # loose steps apart, after everything else
        assert at["loose"] > max(v for i, v in at.items() if i != "loose")


def test_a_custom_gap_and_a_loop_left_in_the_links() -> None:
    size = StepSize(width=10, height=10, rank_gap=5, sibling_gap=1)
    assert layout(["a", "b"], [("a", "b")], size=size) == {"a": (0, 0), "b": (15, 0)}
    assert len(layout(["a", "b"], [("a", "b"), ("b", "a")], size=size)) == 2


def test_returns_are_flagged_instead_of_drawn() -> None:
    drawn = vm.menu_map(
        _form(
            _buttons("a", "b", title="Saludo"),
            _node(KIND_TEXT, "b", title="<b>Hola</b>", next="a"),
        )
    )
    assert drawn["edges"] == [{"id": "a:o0", "source": "a", "target": "b"}]
    start, text = drawn["nodes"]
    assert "returns" not in start
    assert text["title"] == "<b>Hola</b>"
    assert text["returns"] == [{"id": "b:next", "label": "Vuelve a Saludo"}]


def test_a_loose_step_draws_no_line_back_into_the_menu() -> None:
    drawn = vm.menu_map(
        _form(
            _buttons("a", "b", title="Saludo"),
            _buttons("b", "c"),
            _node(KIND_HANDOFF, "c", title="Persona"),
            _buttons("x", "a", "c", "y"),
            _node(KIND_HANDOFF, "y"),
        )
    )
    links = [(e["source"], e["target"]) for e in drawn["edges"]]
    assert links == [("a", "b"), ("b", "c"), ("x", "y")]
    at = {n["id"]: n for n in drawn["nodes"]}
    assert [r["label"] for r in at["x"]["returns"]] == ["Lleva a Saludo", "Lleva a Persona"]
    assert all(at[source]["x"] < at[target]["x"] for source, target in links)


def test_the_pinned_react_flow_is_the_locked_one() -> None:
    root = Path(__file__).parents[1]
    config = (root / "rxconfig.py").read_text(encoding="utf-8")
    pinned = re.search(r'"@xyflow/react@([^"]+)"', config)
    lock = json.loads((root / "reflex.lock" / "package-lock.json").read_text(encoding="utf-8"))
    assert pinned
    assert pinned[1] == lock["packages"]["node_modules/@xyflow/react"]["version"]


def test_a_broken_draft_still_draws() -> None:
    first = _buttons("a", "b", "b", "a", "gone", "")
    same_ids = [replace(o, option_id="x") for o in first.options]
    drawn = vm.menu_map(
        _form(
            replace(first, options=same_ids),
            _node(KIND_HANDOFF, "b"),
            _node(KIND_TEXT, "b", title="repeated"),
            _node(KIND_TEXT, ""),
            _node(KIND_TEXT, "  "),
        )
    )
    assert [n["id"] for n in drawn["nodes"]] == ["a", "b"]
    assert [e["id"] for e in drawn["edges"]] == ["a:x", "a:x#2"]
    assert [r["id"] for r in drawn["nodes"][0]["returns"]] == ["a:x#3"]


def test_the_payload_stays_small() -> None:
    drawn = vm.menu_map(_tree(60))
    assert len(json.dumps(drawn, ensure_ascii=False).encode()) < 20_000
