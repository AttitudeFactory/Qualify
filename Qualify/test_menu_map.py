"""The menu map's switch, layout and data (m-25434828, m-25434829). No browser or database."""

from __future__ import annotations

import json
import random
import re
import time
from dataclasses import replace
from functools import partial
from itertools import combinations
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
from qualify_api.whatsapp.flow_status import flow_status_notice
from qualify_api.whatsapp.menus.diff import MenuDiff
from qualify_api.whatsapp.menus.starter import PAYMENT_ANSWER_NODE_ID

from . import menu_map_vm as vm
from . import whatsapp_order_form_vm as order_vm
from .menu_map_layout import (
    CARD_H,
    NOTE_LINE_H,
    NOTE_PAD,
    NOTICE_H,
    PORT_IN,
    PORT_OUT,
    ROW_H,
    STEP_GAP,
    STEP_W,
    Direction,
    EntryBox,
    Link,
    MapShape,
    StepBox,
    layout,
)
from .whatsapp_menu_route import (
    BROKEN_TARGET,
    END_HERE,
    END_PERSON,
    FALLBACK_UNSET,
    LOOSE_FORM,
    LOOSE_STEP,
    START_LABEL,
    START_STEP,
    menu_route,
    step_lines,
)
from .whatsapp_menu_vm import (
    KIND_BUTTONS,
    KIND_COLLECT,
    KIND_FLOW,
    KIND_HANDOFF,
    KIND_LABELS,
    KIND_LIST,
    KIND_ORDER_SUMMARY,
    KIND_PRODUCTS,
    KIND_TEXT,
    NONE_VALUE,
    IceBreakerForm,
    KeywordForm,
    MenuForm,
    NodeForm,
    OptionForm,
    new_node,
    validate_form,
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
        back = ["s0"] if i else []
        nodes.append(_buttons(f"s{i}", *children, *back, title=f"Paso número {i}"))
    return _form(*nodes, *([_node(KIND_HANDOFF, "loose")] if loose else []))


def _draft(form: MenuForm, *, payments_offered: bool = False, **more: Any) -> vm.MapDraft:
    route = menu_route(form, payments_offered=payments_offered)
    lines = step_lines(form, route)
    drawn = vm.map_draft(form, route, lines, payments_offered=payments_offered, **more)
    assert drawn
    return drawn


@pytest.fixture(autouse=True)
def _on(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(vm.MENU_MAP_SWITCH, "view")


@pytest.mark.parametrize(
    ("value", "mode"),
    [
        (None, "view"),
        ("", "view"),
        ("  ", "view"),
        ("on", "off"),
        ("1", "off"),
        (" Off ", "off"),
        (" View ", "view"),
        ("edit", "edit"),
    ],
)
def test_the_map_is_view_unless_the_switch_says_otherwise(
    monkeypatch: pytest.MonkeyPatch, value: str | None, mode: str
) -> None:
    monkeypatch.delenv(vm.MENU_MAP_SWITCH)
    if value is not None:
        monkeypatch.setenv(vm.MENU_MAP_SWITCH, value)
    assert vm.menu_map_mode(uuid4()) == mode


def test_the_eight_kinds_fill_a_card_in_the_lane_of_who_acts() -> None:
    drawn = _draft(
        _form(
            _buttons("a", *(kind for kind in KIND_LABELS if kind != KIND_BUTTONS)),
            *(_node(kind, kind) for kind in KIND_LABELS if kind != KIND_BUTTONS),
        )
    )
    lane = {s.id: s.lane for s in drawn.shape.steps}
    assert lane == {
        KIND_COLLECT: 0,
        KIND_FLOW: 0,
        "a": 1,
        KIND_TEXT: 1,
        KIND_LIST: 1,
        KIND_PRODUCTS: 1,
        KIND_ORDER_SUMMARY: 1,
        KIND_HANDOFF: 2,
    }
    for step_id in lane:
        text = drawn.texts[step_id]
        assert text["title"]
        assert text["kindLabel"] == KIND_LABELS[text["kind"]]
    assert drawn.texts[KIND_HANDOFF]["ending"] == END_PERSON
    assert drawn.texts[KIND_TEXT]["ending"] == END_HERE
    assert "{total}" not in drawn.texts[KIND_ORDER_SUMMARY]["text"]


def test_words_and_notes_are_the_ones_of_the_step() -> None:
    form = _form(
        _buttons("a", "b", "c", title="Saludo"),
        _node(KIND_COLLECT, "b", title="Dato", next="a", validation="yes_no"),
        _node(KIND_PRODUCTS, "c", title="Carta", next_after_pick="b"),
        _node(KIND_HANDOFF, "x"),
    )
    drawn = _draft(form)
    for node, line in zip(form.nodes, step_lines(form, menu_route(form))):
        text = drawn.texts[node.node_id]
        assert text["ending"] == line.ending
        assert [n for n in text["notes"] if n != LOOSE_STEP] == line.notes
        assert text["returns"].replace("«", "").replace("»", "") == line.returns
        assert text["start"] == (START_STEP if node.node_id == "a" else "")
    assert drawn.texts["b"]["returns"] == "Vuelve a «Saludo»"
    assert drawn.texts["b"]["options"] == [
        {"label": "Después", "to": "Vuelve a «Saludo»", "line": False}
    ]
    assert drawn.texts["x"]["notes"][0] == LOOSE_STEP


def test_a_text_that_only_goes_back_says_it_once() -> None:
    drawn = _draft(_form(_buttons("a", "b", title="Saludo"), _node(KIND_TEXT, "b", next="a")))
    assert drawn.texts["b"]["options"] == []
    assert drawn.texts["b"]["returns"] == "Vuelve a «Saludo»"
    assert [(e.source, e.target) for e in drawn.shape.links] == [("a", "b")]


def test_one_notice_per_step_and_an_error_goes_first() -> None:
    gap = "Abrimos a las [hora de abrir]"
    form = _form(
        _buttons("a", "b", "c", "d"),
        _node(KIND_TEXT, "b", body=gap),
        _node(KIND_TEXT, "c", body=gap, errors={"body": "mal"}, has_issue=True),
        _node(KIND_TEXT, "d", body="Hola", title="[sin dato]"),  # the title is not sent
    )
    texts = _draft(form).texts
    assert texts["b"]["notice"] == {"tone": "warn", "text": "Falta completar"}
    assert texts["c"]["notice"] == {"tone": "error", "text": "Revisar"}
    assert texts["d"]["notice"] is None


def test_the_payment_answer_is_not_pending_while_methods_are_offered() -> None:
    form = _form(_node(KIND_TEXT, PAYMENT_ANSWER_NODE_ID, body="[formas de pago]"))
    assert _draft(form).texts[PAYMENT_ANSWER_NODE_ID]["notice"]
    offered = _draft(form, payments_offered=True)
    assert offered.texts[PAYMENT_ANSWER_NODE_ID]["notice"] is None


def test_each_line_leaves_from_its_option_and_the_hidden_ones_from_y_n_mas() -> None:
    drawn = _draft(
        _form(
            _buttons("a", "b", "c", "a", "b", "b", "c", title="Saludo"),
            _node(KIND_HANDOFF, "b", title="Persona"),
            _node(KIND_HANDOFF, "c", title="Otra"),
        )
    )
    links = [(e.source, e.row, e.target) for e in drawn.shape.links]
    assert links == [("a", 0, "b"), ("a", 1, "c"), ("a", 3, "b"), ("a", 3, "c")]
    assert drawn.texts["a"]["options"] == [
        {"label": "Opción 0", "to": "Lleva a «Persona»", "line": True},
        {"label": "Opción 1", "to": "Lleva a «Otra»", "line": True},
        {"label": "Opción 2", "to": "Vuelve a «Saludo»", "line": False},
        {"label": "y 3 más", "to": "Lleva a «Persona», «Otra»", "line": True},
    ]
    picture = vm.map_picture(drawn.shape)
    assert len({e["id"] for e in picture["edges"]}) == len(picture["edges"])


def test_the_entries_are_drawn_with_the_words_of_the_list() -> None:
    form = replace(
        _form(_buttons("a", "b"), _node(KIND_HANDOFF, "b")),
        keywords=[KeywordForm("menu", "a"), KeywordForm("hola", "a"), KeywordForm("ya", "b")],
        ice_breakers=[IceBreakerForm("¿Abren hoy?", "gone"), IceBreakerForm("¿Precio?", "b")],
    )
    drawn = _draft(form)
    said = {e.id: (drawn.texts[e.id]["title"], e.target) for e in drawn.shape.entries}
    assert said == {
        "entry:start:a": (START_LABEL, "a"),
        "entry:keyword:a": ("Palabras clave «menu», «hola»", "a"),
        "entry:keyword:b": ("Palabra clave «ya»", "b"),
        "entry:ice_breaker:b": ("Pregunta inicial «¿Precio?»", "b"),
        "entry:ice_breaker:": ("Pregunta inicial «¿Abren hoy?»", None),
        "entry:fallback:": (FALLBACK_UNSET, None),
        "entry:command:": ("Agregar comandos", None),  # none yet: here the first one is added
    }
    assert [k for k, text in drawn.texts.items() if text.get("empty")] == ["entry:command:"]
    assert drawn.texts["entry:ice_breaker:"]["broken"] == BROKEN_TARGET
    assert drawn.texts["entry:fallback:"]["broken"] == ""
    picture = vm.map_picture(drawn.shape)
    first_step = min(s["x"] for s in picture["steps"])
    assert all(e["x"] + STEP_W < first_step for e in picture["entries"])
    assert picture["start"] == "a"


def test_loose_steps_go_below_and_draw_no_line_into_the_menu() -> None:
    drawn = _draft(
        _form(
            _buttons("a", "b", title="Saludo"),
            _buttons("b", "c"),
            _node(KIND_HANDOFF, "c", title="Persona"),
            _buttons("x", "a", "c", "y"),
            _node(KIND_HANDOFF, "y"),
        )
    )
    links = [(e.source, e.target) for e in drawn.shape.links]
    assert links == [("a", "b"), ("b", "c"), ("x", "y")]
    options = [(o["to"], o["line"]) for o in drawn.texts["x"]["options"]]
    assert options[:2] == [("Lleva a «Saludo»", False), ("Lleva a «Persona»", False)]
    assert options[2][1]
    assert drawn.texts["x"]["loose"] == vm.LOOSE_SHORT
    picture = vm.map_picture(drawn.shape)
    assert [lane["label"] for lane in picture["lanes"]][-1] == "Pasos sueltos"
    at = {s["id"]: s for s in picture["steps"]}
    assert {i for i, s in at.items() if s["lane"] == 3} == {"x", "y"}
    assert min(at[i]["y"] for i in "xy") > max(at[i]["y"] + at[i]["h"] for i in "abc")
    without = vm.map_picture(_draft(_form(_node(KIND_HANDOFF, "a"))).shape)
    assert [lane["label"] for lane in without["lanes"]] == ["Tu cliente", "Qualify", "Tu equipo"]


def test_without_a_start_step_nothing_is_called_loose() -> None:
    drawn = _draft(replace(_tree(3), start_node="gone"))
    assert not any(s.loose for s in drawn.shape.steps)
    assert vm.map_picture(drawn.shape)["start"] == "s0"  # where it opens, not «Inicio»
    assert not any(text.get("start") for text in drawn.texts.values())


def _random_shape(count: int, seed: int) -> MapShape:
    """Any shape, loops included: the layout must not trust its input."""
    rand = random.Random(seed)
    steps = tuple(
        StepBox(
            f"s{i}",
            rand.choice([0, 1, 1, 1, 2]),
            rand.randint(0, 6),
            rand.random() < 0.1,
            rand.choice([0, 0, 30, 94, 200]),
        )
        for i in range(count)
    )
    loose = {s.id: s.loose for s in steps}
    links = dict.fromkeys(
        Link(s.id, min(row, 3), target)
        for s in steps
        for row in range(s.rows)
        if loose[target := f"s{rand.randrange(count)}"] == s.loose
    )
    ways = (EntryBox("e0", 52, "s0"), EntryBox("e1", 68, None), EntryBox("e2", 52, "s0"))
    return MapShape(steps, tuple(links), ways)


def _check_picture(shape: MapShape, direction: Direction) -> None:
    drawn = layout(shape, direction)
    assert drawn == layout(shape, direction)
    height = {s.id: s.height + NOTICE_H for s in shape.steps}
    height |= {e.id: e.height for e in shape.entries}
    assert set(drawn.at) == set(height)
    for (a, (ax, ay)), (b, (bx, by)) in combinations(drawn.at.items(), 2):
        apart = abs(ax - bx) >= STEP_W or ay + height[a] <= by or by + height[b] <= ay
        assert apart, (a, b)
    for i, (x, y) in drawn.at.items():
        assert x >= 0 and x + STEP_W <= drawn.width
        assert y >= 0 and y + height[i] <= drawn.height
    if direction == "LR":
        for step in shape.steps:
            top, tall = drawn.lanes[shape.lanes if step.loose else step.lane]
            assert top < drawn.at[step.id][1]
            assert drawn.at[step.id][1] + height[step.id] < top + tall


@pytest.mark.parametrize("direction", ["LR", "TB"])
@pytest.mark.parametrize("count", [1, 12, 25, 60])
def test_layout_is_deterministic_without_overlaps(count: int, direction: Direction) -> None:
    shape = _draft(_tree(count)).shape
    assert len(shape.steps) == count
    _check_picture(shape, direction)
    for seed in range(3):
        _check_picture(_random_shape(count, seed), direction)
    at = layout(shape, direction).at
    main = 0 if direction == "LR" else 1
    assert all(at[e.source][main] < at[e.target][main] for e in shape.links)


def test_a_line_starts_at_its_option_and_ends_at_its_step() -> None:
    shape = _draft(_tree(25)).shape
    drawn = layout(shape)
    assert set(drawn.paths) == {
        *((e.source, e.row, e.target) for e in shape.links),
        *((e.id, 0, e.target) for e in shape.entries if e.target),
    }
    for link in shape.links:
        path = drawn.paths[link.source, link.row, link.target]
        source, target = drawn.at[link.source], drawn.at[link.target]
        assert path[0] == (source[0] + STEP_W + 5, source[1] + PORT_OUT + ROW_H * link.row)
        assert path[-1] == (target[0] - 7, target[1] + PORT_IN)
        # Orthogonal, so the browser only rounds the corners.
        assert all(a[0] == b[0] or a[1] == b[1] for a, b in zip(path, path[1:]))


def _lists(count: int, options: int) -> MenuForm:
    """`count` lists of `options` options that lead anywhere: the cost follows the lines."""
    rand = random.Random(0)
    return _form(
        *(
            _node(
                KIND_LIST,
                f"s{i}",
                options=[
                    OptionForm(f"o{n}", f"Opción {n}", "", f"s{rand.randrange(count)}", "")
                    for n in range(options)
                ],
            )
            for i in range(count)
        )
    )


def _many(back: int = 20) -> MenuForm:
    """25 steps, a list of 10 options and `back` returns: the ticket's example (m-25434831)."""
    ways = [OptionForm(f"o{i}", f"Opción {i}", "", f"s{i + 1}", "") for i in range(10)]
    steps = [_node(KIND_LIST, "s0", title="Saludo", options=ways)]
    for i in range(1, 25):
        ahead = [f"s{i + 10}"] if i + 10 < 25 else []
        steps.append(_buttons(f"s{i}", *ahead, *(["s0"] if i <= back else []), title=f"Paso {i}"))
    return _form(*steps)


@pytest.mark.parametrize("form", [_tree(1), _tree(25), _tree(60), _many(), _lists(25, 10)])
def test_on_a_phone_the_map_is_one_column_with_its_lines_at_the_right(form: MenuForm) -> None:
    shape = _draft(form).shape
    drawn = layout(shape, "TB")
    assert len({x for x, _ in drawn.at.values()}) == 1  # one thumb, up and down
    edge = drawn.at[shape.steps[0].id][0] + STEP_W
    assert set(drawn.paths) == {
        *((e.source, e.row, e.target) for e in shape.links),
        *((e.id, 0, e.target) for e in shape.entries if e.target),
    }
    for link in shape.links:
        path = drawn.paths[link.source, link.row, link.target]
        assert path[0] == (edge + 5, drawn.at[link.source][1] + PORT_OUT + ROW_H * link.row)
        assert path[-1] == (edge + 7, drawn.at[link.target][1] + PORT_IN)
        assert all(a[0] == b[0] or a[1] == b[1] for a, b in zip(path, path[1:]))
        assert all(edge < x < drawn.width for x, _ in path)  # never under a card
    # Two lines share a track only when they reach the same step or leave from the same row.
    tracks: dict[int, list[tuple[int, int, set[object]]]] = {}
    for (source, row, target), path in drawn.paths.items():
        low, high = sorted((path[1][1], path[2][1]))
        for a, b, ends in tracks.setdefault(path[1][0], []):
            assert high < a or b < low or ends & {target, (source, row)}
        tracks[path[1][0]].append((low, high, {target, (source, row)}))


def test_on_a_phone_the_order_is_the_one_of_the_conversation() -> None:
    form = _form(
        _buttons("a", "b", "c", title="Saludo"),
        _node(KIND_HANDOFF, "d"),
        _node(KIND_HANDOFF, "x"),
        _node(KIND_COLLECT, "c", next="d"),
        _node(KIND_COLLECT, "b", next="d"),
    )
    shape = _draft(form).shape
    picture = vm.map_picture(shape, "TB")
    # Each option before the next one, a shared step after all that lead to it, the loose last.
    assert [s["id"] for s in picture["steps"]] == ["a", "b", "c", "d", "x"]
    heights = [e["y"] + e["h"] for e in picture["entries"]]
    assert max(heights) < picture["steps"][0]["y"]
    assert picture["start"] == "a" and picture["lanes"] == []


def test_a_finger_fits_between_two_steps_of_the_phone() -> None:
    canvas = (Path(__file__).parent / "menu_map_canvas.jsx").read_text(encoding="utf-8")
    readable = float(re.search(r"const READABLE = ([\d.]+)", canvas)[1])
    assert "const FINGER = 44;" in canvas
    assert STEP_GAP * readable >= 44


def test_a_reader_hears_where_a_step_leads() -> None:
    drawn = _draft(
        _form(
            _buttons("a", "p", "h", "p", "a", "q", title="Saludo"),
            _node(KIND_HANDOFF, "p", title="Ver productos"),
            _node(KIND_HANDOFF, "h", title="Horario"),
            _buttons("q", "i", "h", title="Hablar con una persona"),
            _node(KIND_HANDOFF, "i", title="Información"),
        )
    )
    leads = {i: text["leads"] for i, text in drawn.texts.items() if "leads" in text}
    assert leads["a"] == "Lleva a Ver productos, Horario y Hablar con una persona"
    assert leads["q"] == "Lleva a Información y Horario"
    assert leads["p"] == ""
    assert vm._leads(["Horario", "Información"]) == "Lleva a Horario e Información"


def test_a_loop_left_in_the_links_still_ends() -> None:
    shape = MapShape(
        (StepBox("a", 1, 1), StepBox("b", 1, 1)), (Link("a", 0, "b"), Link("b", 0, "a")), ()
    )
    for direction in ("LR", "TB"):
        assert set(layout(shape, direction).at) == {"a", "b"}


def test_typing_moves_nothing_and_sends_one_step() -> None:
    form = _tree(12)
    before = _draft(form)
    long = "Una respuesta mucho más larga, con [un dato pendiente] y varias líneas.\n" * 20
    nodes = list(form.nodes)
    # The name comes from its title, so no other step repeats what is typed.
    nodes[4] = replace(nodes[4], body=long, errors={"body": "mal"}, has_issue=True)
    after = _draft(replace(form, nodes=nodes))
    assert after.shape == before.shape
    assert hash(after.shape) == hash(before.shape)
    patch = vm.changed_texts(before.texts, after.texts)
    assert list(patch) == ["s4"]
    assert before.texts | patch == after.texts
    assert vm.changed_texts(after.texts, after.texts) == {}


def test_the_notes_of_the_order_have_their_height_and_one_warning_shows() -> None:
    status = order_vm.OrderFormStatus(order_vm.FORM_UNPUBLISHED, warns=True)
    form = _form(_buttons("a", "f", "p"), _node(KIND_FLOW, "f"), _node(KIND_HANDOFF, "p"))
    orders = [
        order_vm.OrderNotes(),
        order_vm.OrderNotes(intro="Escribe.", then=["Llega.", "Paga."], payment="Acuerdas."),
        order_vm.OrderNotes(person_note=order_vm.PAYMENT_REPLACES_MESSAGE),
    ]
    drawn = _draft(form, orders=orders, form_status=status)
    height = {s.id: s.height for s in drawn.shape.steps}
    plain = {s.id: s.height for s in _draft(form).shape.steps}
    assert {n["text"] for n in drawn.texts["p"]["said"]} == {order_vm.PAYMENT_REPLACES_MESSAGE}
    for step_id, text in drawn.texts.items():
        if step_id in height:
            assert height[step_id] - plain[step_id] == sum(n["h"] for n in text["said"])
    assert drawn.texts["f"]["said"][0]["tone"] == "warn" and height["f"] > plain["f"]
    assert drawn.texts["f"]["notes"] == ["Escribe.", "Acuerdas."]  # the steps, in its editor
    _check_picture(drawn.shape, "LR")

    nodes = [form.nodes[0], replace(form.nodes[1], has_issue=True), form.nodes[2]]
    typed = _draft(replace(form, nodes=nodes), orders=orders, form_status=status)
    assert typed.shape == drawn.shape  # typing still moves nothing
    assert typed.texts["f"]["notice"] and typed.texts["f"]["said"][0]["tone"] == ""


def test_what_whatsapp_says_of_the_form_fits_in_its_card() -> None:
    for status, ready in (("BLOCKED", False), ("THROTTLED", True)):
        told = order_vm.order_form_status(
            ready=ready, notice=flow_status_notice(status, "Pedido"), facts={}
        )
        text = _draft(_form(_node(KIND_FLOW, "f")), form_status=told).texts["f"]
        assert told.warns and [n["cut"] for n in text["said"]] == [False]


def test_a_loose_form_is_told_once_on_the_map() -> None:
    form = _form(_buttons("a", "b"), _node(KIND_TEXT, "b"), _node(KIND_FLOW, "f"))
    ready = order_vm.OrderFormStatus(order_vm.FORM_NOT_CONNECTED_HERE, says_loose=True)
    assert _draft(form, form_status=ready).texts["f"]["notes"] == []
    missing = order_vm.OrderFormStatus(order_vm.FORM_UNPUBLISHED, warns=True)
    assert LOOSE_FORM in _draft(form, form_status=missing).texts["f"]["notes"]


def test_a_long_notice_is_cut_on_the_card_and_whole_under_the_map() -> None:
    long = "WhatsApp limitó tu formulario de pedido. " * 8
    status = order_vm.OrderFormStatus(long, warns=True)
    text = _draft(_form(_node(KIND_FLOW, "f")), form_status=status).texts["f"]
    assert text["said"][0]["h"] == NOTE_PAD + NOTE_LINE_H * vm.NOTE_LINES
    assert text["notes"][0] == long


def test_a_new_option_does_change_the_shape() -> None:
    assert _draft(_form(_buttons("a", "a"))).shape != _draft(_form(_buttons("a", "a", "a"))).shape


def test_step_texts_travel_as_typed_and_the_browser_never_parses_them() -> None:
    drawn = _draft(_form(_node(KIND_TEXT, "a", title="<b>Hola</b>", body="<img src=x>")))
    assert drawn.texts["a"]["title"] == "<b>Hola</b>"
    assert drawn.texts["a"]["text"] == "<img src=x>"
    canvas = (Path(__file__).parent / "menu_map_canvas.jsx").read_text(encoding="utf-8")
    assert "dangerouslySetInnerHTML" not in canvas
    assert "innerHTML" not in canvas


def test_the_canvas_draws_with_the_measures_of_the_layout() -> None:
    """The card is CSS and its place is Python: a difference would cut or detach the lines."""
    folder = Path(__file__).parent
    css = (folder / "menu_map_canvas.css").read_text(encoding="utf-8")
    canvas = (folder / "menu_map_canvas.jsx").read_text(encoding="utf-8")
    head, text, gap = 52, 36, 10
    assert head + text + gap + 2 == CARD_H
    assert f".qm-head{{height:{head}px" in css
    assert f"height:{text}px;margin:0 12px {gap}px" in css
    assert f".qm-row{{height:{ROW_H}px" in css
    assert NOTE_PAD + NOTE_LINE_H == ROW_H
    assert f"padding:6px 12px 7px;line-height:{NOTE_LINE_H}px" in css  # and its 1px border
    assert f"-webkit-line-clamp:{vm.NOTE_LINES};white-space:normal" in css
    for name, value in (("STEP_W", STEP_W), ("PORT_IN", PORT_IN), ("PORT_OUT", PORT_OUT)):
        assert f"const {name} = {value};" in canvas
    assert f"const ROW_H = {ROW_H};" in canvas


def test_every_box_that_scrolls_in_the_map_is_known() -> None:
    """On the drawing the wheel moves the map, so a box that scrolls there needs the classes of
    «Cómo se mueve el mapa» (docs/design-system-mapa-menu.md). These two are under the drawing,
    where the wheel is theirs. A new one: decide which it is, then add it here."""
    folder = Path(__file__).parent
    css = re.sub(r"/\*.*?\*/", "", (folder / "menu_map_canvas.css").read_text("utf-8"), flags=re.S)
    scrolls = re.findall(r"([^{}]+)\{[^{}]*overflow(?:-[xy])?:[^;}]*(?:auto|scroll)\b", css)
    assert {selector.strip() for selector in scrolls} == {".qm-notes", ".qm-strip-text"}
    canvas = (folder / "menu_map_canvas.jsx").read_text("utf-8")
    assert not re.search(r"overflow[XY]?\"?:\s*\"(auto|scroll)", canvas)
    assert ".qm-canvas .nowheel{overscroll-behavior:contain}" in css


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
    drawn = _draft(
        _form(
            replace(first, options=same_ids),
            _node(KIND_HANDOFF, "b"),
            _node(KIND_TEXT, "b", title="repeated"),
            _node(KIND_TEXT, ""),
            _node(KIND_TEXT, "  "),
        )
    )
    assert [s.id for s in drawn.shape.steps] == ["a", "b"]
    assert [(e.row, e.target) for e in drawn.shape.links] == [(0, "b"), (1, "b")]
    assert drawn.texts["a"]["options"][3] == {
        "label": "y 2 más",
        "to": BROKEN_TARGET,
        "line": False,
    }
    vm.map_picture(drawn.shape)
    empty = _draft(replace(_form(_node(KIND_TEXT, "a")), nodes=[]))
    assert vm.map_picture(empty.shape)["steps"] == []


@pytest.mark.parametrize(("count", "limit"), [(12, 12_000), (60, 60_000)])
def test_the_payload_stays_small(count: int, limit: int) -> None:
    drawn = _draft(_tree(count))
    whole = {"picture": vm.map_picture(drawn.shape), "texts": drawn.texts}
    size = len(json.dumps(whole, ensure_ascii=False).encode())
    assert size < limit, size


@pytest.mark.parametrize("form", [_tree(60), _lists(14, 10), _lists(25, 10), _lists(60, 10)])
def test_the_picture_does_not_hold_the_event_loop(form: MenuForm) -> None:
    """Without its bound, 25 lists took 0.5 s and 60 took 5 s. Processor time and the best of
    three, so a busy machine does not fail it."""
    shape = _draft(form).shape
    _check_picture(shape, "LR")
    took = []
    for _ in range(3):
        started = time.process_time()
        vm.map_picture(shape)
        took.append(time.process_time() - started)
    assert min(took) < 0.4, took


_LIVE_3 = vm.LINE_OLDER_LIVE.format(n="3")
_BACK_3 = "Si lo reanudas, vuelve la versión 3, sin estos cambios."
_START = "Tienes cambios sin publicar al inicio del mapa."


def _diff(added: int = 0, changed: int = 0, removed: int = 0, **rest: Any) -> MenuDiff:
    def ids(name: str, n: int) -> frozenset[str]:
        return frozenset(f"{name}{i}" for i in range(n))

    return MenuDiff(ids("a", added), ids("c", changed), ids("r", removed), **rest)


@pytest.mark.parametrize(
    ("fix", "paused", "live", "diff", "said"),
    [
        ("Falta algo.", True, "3", _diff(1), ("Falta algo.", "error")),
        ("", True, "3", _diff(), (vm.PAUSED_HELP, "warn")),
        ("", True, "3", _diff(1), (f"{vm.PAUSED_HELP} 1 paso sin publicar. {_BACK_3}", "warn")),
        ("", True, "3", _diff(start=True), (f"{vm.PAUSED_HELP} {_START} {_BACK_3}", "warn")),
        ("", False, "", None, (vm.LINE_NOTHING_LIVE, "info")),
        ("", False, "3", None, (_LIVE_3, "info")),
        ("", False, "3", _diff(1), (f"1 paso sin publicar. {_LIVE_3}", "info")),
        ("", False, "3", _diff(), (vm.LINE_SEEN, "ok")),
    ],
)
def test_the_fixed_line_says_the_first_that_holds(
    fix: str, paused: bool, live: str, diff: MenuDiff | None, said: tuple[str, str]
) -> None:
    line = partial(vm.live_line, fix=fix, paused=paused, live_number=live, diff=diff)
    assert line() == said
    text, tone = said
    unsaved = text if fix else f"{text} Todavía no has guardado."  # the first one already says it
    assert line(dirty=True) == (unsaved, tone)


@pytest.mark.parametrize(
    ("diff", "on_map", "said"),
    [
        (_diff(), True, ""),
        (_diff(1), True, "1 paso sin publicar."),
        (_diff(1, 2), True, "3 pasos sin publicar."),
        (_diff(1, 1, 1), True, "3 pasos sin publicar: 2 en el mapa y 1 que quitaste."),
        (_diff(1, 1, 1), False, "3 pasos sin publicar: 2 en el menú y 1 que quitaste."),
        (_diff(removed=1), True, "Quitaste 1 paso y falta publicar ese cambio."),
        (_diff(removed=2), True, "Quitaste 2 pasos y falta publicar esos cambios."),
        (_diff(start=True), True, _START),
        (
            _diff(1, ways={"keywords": frozenset()}),
            True,
            "1 paso sin publicar. También cambiaste el inicio del mapa.",
        ),
        (_diff(1, start=True), False, "1 paso sin publicar. También hay otros cambios."),
        (_diff(start=True), False, "Tienes cambios sin publicar."),
        (_diff(other=True), True, "Tienes cambios sin publicar."),
        (_diff(1, other=True), True, "1 paso sin publicar. También hay otros cambios."),
    ],
)
def test_what_is_not_published_is_counted_in_words(diff: MenuDiff, on_map: bool, said: str) -> None:
    assert vm.unpublished_line(diff, on_map=on_map) == said


def test_two_ways_in_with_the_same_name_say_where_they_lead() -> None:
    """«Ir a…» lists them by name: the first words of each step, and how many more."""
    words = [
        KeywordForm(f"promociones del mes {w}{n}", w) for w in ("a", "b", "x") for n in range(3)
    ]
    steps = (
        _node(KIND_TEXT, "a", title="Saludo", next="b"),
        _node(KIND_TEXT, "b", title="Horario", next=NONE_VALUE),
    )
    texts = _draft(replace(_form(*steps), keywords=words)).texts
    ways = [t for key, t in texts.items() if key.startswith("entry:keyword")]
    first = "Palabras clave «promociones del…», «promociones del…» y 1 más"
    assert {t["title"] for t in ways} == {first}
    assert ways[0]["rows"] == [0, 1, 2]
    assert ways[1]["rows"] == [3, 4, 5]
    named = [t["choice"] for t in ways]
    assert named[:2] == [f"{first} → Saludo", f"{first} → Horario"]
    assert len(set(named)) == len(named) == 3
    assert "choice" not in texts["entry:start:a"]


def test_the_list_without_the_drawing_says_what_is_missing_in_each() -> None:
    form = _form(
        _node(KIND_TEXT, "a", title="Saludo", body="Hola", next=NONE_VALUE),
        _node(KIND_TEXT, "b", title="Suelto", body="Hola", next=NONE_VALUE),
        _node(KIND_TEXT, "c", title="", body="", next=NONE_VALUE),
    )
    form = replace(validate_form(form).form, start_node="a")
    steps = vm.step_choices(form.nodes, step_lines(form, menu_route(form)))
    assert [c.node_id for c in steps] == ["step:a", "step:b", "step:c"]
    assert [c.label for c in steps][:2] == ["Saludo", f"Suelto · {vm.LOOSE_SHORT}"]
    assert steps[2].label.endswith(f" · {vm.NOTICE_ERROR}")
    wrong = validate_form(replace(form, keywords=[KeywordForm("x", "no")])).form
    assert [c.label for c in vm.entry_choices(wrong) if "·" in c.label] == [
        f"{vm.ENTRY_TITLES['keyword']} · {vm.NOTICE_ERROR}"
    ]


def test_each_keyword_of_a_way_in_opens_its_own_row() -> None:
    words = [KeywordForm("menu", "a"), KeywordForm("horario", "b"), KeywordForm("hola", "a")]
    steps = (_node(KIND_TEXT, "a", title="Saludo"), _node(KIND_TEXT, "b", title="Horario"))
    form = replace(_form(*steps), keywords=words)
    route, draft = menu_route(form), _draft(form)
    key = next(k for k, text in draft.texts.items() if text.get("rows"))
    assert draft.texts[key]["title"] == "Palabras clave «menu», «hola»"
    assert draft.texts[key]["rows"] == [0, 2]
    assert vm.entry_row(route, key, 2) == 2
    for other in (-1, 1, 9):  # none, one of another step, none there is
        assert vm.entry_row(route, key, other) == 0
    assert vm.entry_row(route, "entry:keyword:no", 2) == -1


@pytest.mark.parametrize("words", [0, 3, 12])
def test_the_ways_in_are_as_near_on_a_computer_as_on_a_phone(words: int) -> None:
    form = _tree(12)
    form = replace(
        form,
        keywords=[KeywordForm(f"palabra{n}", f"s{n % 5}", "") for n in range(words)],
    )
    shape = _draft(form).shape
    for direction in ("LR", "TB"):
        ways = sorted(vm.map_picture(shape, direction)["entries"], key=lambda e: e["y"])
        apart = [b["y"] - a["y"] - a["h"] for a, b in zip(ways, ways[1:])]
        assert set(apart) == {16}, (direction, apart)
