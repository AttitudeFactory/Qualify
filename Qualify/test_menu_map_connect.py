"""m-25434835: connecting steps on the map, without a browser: the action over the form, what the
map draws of it, and the events of the state."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from qualify_api.whatsapp.menus import MemoryMenuRepository
from qualify_api.whatsapp.menus.edit import Refusal

from . import menu_map_vm as vm
from .menu_map_vm import MENU_MAP_SWITCH
from .test_menu_map import _buttons, _draft, _form, _node
from .test_whatsapp_menu_guided import TENANT
from .test_whatsapp_menu_map import (  # noqa: F401 — fixtures
    _move,
    _seen,
    address,
    state,
    store,
)
from .whatsapp_menu_edit_vm import (
    REFUSED,
    Connect,
    Disconnect,
    SetStart,
    edit_form,
    edit_said,
)
from .whatsapp_menu_map_state import (
    ORIGIN_LIST,
    TIDIED,
    UNTIDIED,
    UNTIDIED_MOVED,
    UNTIDY_GONE,
)
from .whatsapp_menu_route import END_HERE, EXIT_AFTER, EXIT_PRODUCT_PICKED
from .whatsapp_menu_state import WhatsAppMenuState
from .whatsapp_menu_vm import (
    KIND_COLLECT,
    KIND_FLOW,
    KIND_HANDOFF,
    KIND_LIST,
    KIND_ORDER_SUMMARY,
    KIND_PRODUCTS,
    KIND_TEXT,
    NONE_VALUE,
    UNDONE,
    KeywordForm,
    MenuForm,
    OptionForm,
    validate_form,
)


@pytest.fixture(autouse=True)
def _switch(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(MENU_MAP_SWITCH, "edit")


def _every_kind() -> MenuForm:
    rows = [OptionForm(f"r{i}", f"Fila {i}", "", "fin", "A") for i in range(5)]
    return _form(
        _buttons("a", "b", "", title="Saludo"),
        _node(KIND_TEXT, "b", title="Horario", next=NONE_VALUE),
        _node(KIND_COLLECT, "q", title="Dirección", next="b"),
        _node(KIND_LIST, "l", title="Más", options=rows),
        _node(KIND_PRODUCTS, "p", title="Productos", next_after_pick="o"),
        _node(
            KIND_ORDER_SUMMARY,
            "o",
            title="Pedido",
            confirm_next="fin",
            add_more_next="p",
            cancel_next="a",
        ),
        _node(KIND_FLOW, "f", title="Formulario"),
        _node(KIND_HANDOFF, "fin", title="Persona"),
    )


# -- the form --------------------------------------------------------------------------


def test_the_form_keeps_everything_that_was_typed() -> None:
    """What the definition leaves out does not take the trip: fields of other kinds, rows without
    a word, spaces, repeated steps, errors."""
    form = _every_kind()
    nodes = list(form.nodes)
    nodes[0] = replace(
        nodes[0], next="b", field_name="x", body=" a medio ", errors={"body": "Obligatorio."}
    )
    nodes.append(_node(KIND_TEXT, "b", title="repetido", next="a"))
    form = replace(form, nodes=nodes, keywords=[KeywordForm("", "a"), KeywordForm("x", "no")])
    changed, refusal = edit_form(form, Connect("a", "o1", "q"))
    assert refusal is None
    options = [form.nodes[0].options[0], replace(form.nodes[0].options[1], next="q")]
    assert changed == replace(form, nodes=[replace(nodes[0], options=options), *nodes[1:]])
    ended, _ = edit_form(form, Connect("b", "next", "a"))
    assert [n.next for n in ended.nodes if n.node_id == "b"] == ["a", "a"]
    assert edit_form(ended, Disconnect("b", "next"))[0].nodes[1].next == NONE_VALUE
    started, _ = edit_form(form, SetStart("q"))
    assert started == replace(form, start_node="q")


@pytest.mark.parametrize(
    ("action", "said"),
    [
        (
            Connect("a", "o0", "q"),
            "Ahora «Opción 0» lleva a «Dirección». Antes llevaba a «Horario».",
        ),
        (Connect("a", "o1", "q"), "Ahora «Opción 1» lleva a «Dirección»."),
        (Connect("a", "o0", "b"), "«Opción 0» ya lleva a «Horario»."),
        (Connect("b", "next", "a"), f"Ahora «{EXIT_AFTER}» lleva a «Saludo»."),
        (
            Connect("p", "next_after_pick", "a"),
            f"Ahora «{EXIT_PRODUCT_PICKED}» lleva a «Saludo». Antes llevaba a «Pedido».",
        ),
        (Disconnect("b", "next"), "La conversación ya termina en «Horario»."),
        (SetStart("q"), "Ahora tu menú empieza en «Dirección». Antes empezaba en «Saludo»."),
        (SetStart("a"), "Tu menú ya empieza en «Saludo»."),
    ],
)
def test_what_is_said_of_each_change(action: Any, said: str) -> None:
    assert edit_said(_every_kind(), action) == said


def test_each_button_of_the_order_has_its_name() -> None:
    form = _every_kind()
    order = form.nodes[5]
    for exit_, label in (
        ("confirm_next", order.confirm_label),
        ("add_more_next", order.add_more_label),
        ("cancel_next", order.cancel_label),
    ):
        assert edit_said(form, Connect("o", exit_, "b")).startswith(f"Ahora «{label}» lleva a")
        changed, _ = edit_form(form, Connect("o", exit_, "b"))
        assert getattr(changed.nodes[5], exit_) == "b"


def test_a_destination_that_was_gone_is_not_named() -> None:
    form = _form(_buttons("a", "no_existe"), _node(KIND_TEXT, "b", title="Horario"))
    assert edit_said(form, Connect("a", "o0", "b")) == "Ahora «Opción 0» lleva a «Horario»."


# -- the drawing -----------------------------------------------------------------------


def test_every_exit_has_its_point_with_name_and_destination() -> None:
    texts = _draft(_every_kind(), edits=True).texts
    exits = {
        step: [(o.get("id"), o["label"]) for o in texts[step]["options"]]
        for step in ("a", "b", "q", "l", "p", "o", "f", "fin")
    }
    order = _every_kind().nodes[5]
    assert exits == {
        "a": [("o0", "Opción 0"), ("o1", "Opción 1")],
        "b": [("next", EXIT_AFTER)],
        "q": [("next", EXIT_AFTER)],
        "l": [("r0", "Fila 0"), ("r1", "Fila 1"), ("r2", "Fila 2"), (None, "y 2 más")],
        "p": [("next_after_pick", EXIT_PRODUCT_PICKED)],
        "o": [
            ("confirm_next", order.confirm_label),
            ("add_more_next", order.add_more_label),
            ("cancel_next", order.cancel_label),
        ],
        "f": [],
        "fin": [],
    }
    assert [(o["id"], o["target"]) for o in texts["l"]["more"]] == [("r3", "fin"), ("r4", "fin")]
    assert texts["b"]["options"][0]["to"] == END_HERE and not texts["b"]["ending"]


def test_an_id_that_two_options_share_names_none() -> None:
    first = _buttons("a", "b", "b")
    twice = replace(first, options=[replace(o, option_id="x") for o in first.options])
    texts = _draft(_form(twice, _node(KIND_HANDOFF, "b")), edits=True).texts
    assert [o["id"] for o in texts["a"]["options"]] == ["", ""]


def test_looking_sends_what_it_sent() -> None:
    texts = _draft(_every_kind()).texts
    assert all("more" not in t for t in texts.values())
    assert all("id" not in o for t in texts.values() for o in t.get("options", []))


_ACTIONS = [
    Connect("a", "o0", "fin"),  # «Horario» may stay loose
    Connect("a", "o1", "l"),
    Connect("a", "o1", "a"),  # to itself
    Connect("b", "next", "a"),  # back
    Connect("b", "next", "b"),
    Connect("q", "next", "a"),
    Connect("l", "r4", "q"),  # one of the hidden ones
    Connect("p", "next_after_pick", "a"),
    Connect("o", "confirm_next", "a"),
    SetStart("l"),
    SetStart("fin"),
]


@pytest.mark.parametrize("action", _ACTIONS)
def test_connecting_moves_no_step_and_changes_no_height(action: Any) -> None:
    form = replace(_every_kind(), keywords=[KeywordForm("hora", "b"), KeywordForm("menu", "l")])
    before = _draft(form, edits=True).shape
    picture = vm.map_picture(before)
    changed, refusal = edit_form(form, action)
    assert refusal is None
    after = _draft(changed, edits=True).shape
    held = vm.held_picture(before, picture, after)
    assert held and held["held"]

    def boxes(of: dict[str, Any]) -> dict[str, tuple[int, ...]]:
        return {s["id"]: (s["x"], s["y"], s["h"], s["lane"]) for s in of["steps"]}

    assert boxes(held) == boxes(picture)
    assert [(x["y"], x["h"]) for x in held["lanes"]] == [(x["y"], x["h"]) for x in picture["lanes"]]
    places = [sorted((e["x"], e["y"]) for e in of["entries"]) for of in (held, picture)]
    assert places[0] == places[1]
    assert {(e["source"], e["row"], e["target"]) for e in held["edges"]} == {
        (e["source"], e["row"], e["target"]) for e in vm.map_picture(after)["edges"]
    }


def test_a_change_inside_a_step_is_ordered_again() -> None:
    form = _every_kind()
    before = _draft(form, edits=True).shape
    picture = vm.map_picture(before)
    kind = replace(form, nodes=[*form.nodes[:-1], _node(KIND_COLLECT, "fin")])
    option = replace(form, nodes=[_buttons("a", "b", "", "b"), *form.nodes[1:]])
    first = [KeywordForm("hora", "b")]
    another = replace(form, keywords=[*first, KeywordForm("menu", "a")])
    for changed in (kind, option, another):
        assert vm.held_picture(before, picture, _draft(changed, edits=True).shape) is None
    # The first one goes where the map said there was none.
    after = _draft(replace(form, keywords=first), edits=True).shape
    held = vm.held_picture(before, picture, after)
    places = [{e["id"]: (e["x"], e["y"]) for e in p["entries"]} for p in (held or {}, picture)]
    assert places[0]["entry:keyword:b"] == places[1]["entry:keyword:"]


# -- the events ------------------------------------------------------------------------


@pytest.fixture
def edit(
    state: WhatsAppMenuState,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> WhatsAppMenuState:
    monkeypatch.setenv(MENU_MAP_SWITCH, "edit")
    state.open_map(ORIGIN_LIST)
    assert state.map_edits
    return state


def _exit(state: WhatsAppMenuState) -> tuple[str, str, str, str]:  # noqa: F811
    """(step, exit, where it leads, a step it does not lead to) of the first button."""
    node = next(n for n in state.nodes if n.options)
    option = node.options[0]
    other = next(n.node_id for n in state.nodes if n.node_id not in (node.node_id, option.next))
    return node.node_id, option.option_id, option.next, other


def _leads(state: WhatsAppMenuState, step: str, exit_: str) -> str:  # noqa: F811
    node = next(n for n in state.nodes if n.node_id == step)
    return next(o.next for o in node.options if o.option_id == exit_)


def _boxes(state: WhatsAppMenuState) -> dict[str, tuple[int, int]]:  # noqa: F811
    return {s["id"]: (s["x"], s["y"]) for s in state.map_picture["steps"]}


def test_a_connection_is_one_change_with_its_message(
    edit: WhatsAppMenuState, caplog: pytest.LogCaptureFixture
) -> None:
    step, exit_, was, other = _exit(edit)
    form, boxes = edit._form(), _boxes(edit)
    with caplog.at_level(logging.INFO):
        edit.map_connect(step, exit_, other)
    assert _leads(edit, step, exit_) == other and edit.dirty
    assert _boxes(edit) == boxes and edit.map_picture["held"]
    assert edit.map_said["undo"] and edit.map_said["text"].startswith("Ahora «")
    assert (edit.map_said["step"], edit.map_said["exit"]) == (step, exit_)
    [line] = [r.message for r in caplog.records if "map_edit" in r.message]
    assert line == f"whatsapp_menu_map_edit tenant={TENANT} kind=connect"
    # A render that is not a change leaves the message; one more connection of the same exit is
    # one more change.
    edit._apply(edit._form(), edited=False)
    first = edit.map_said
    assert first["undo"]
    edit.map_connect(step, exit_, step)
    assert edit.map_said["serial"] != first["serial"] and len(edit._undo_stack) == 2
    edit.map_undo(first["serial"])  # an old button
    assert _leads(edit, step, exit_) == step
    edit.map_undo(edit.map_said["serial"])
    assert _leads(edit, step, exit_) == other
    assert edit.map_said["text"].startswith(UNDONE) and not edit.map_said["undo"]
    edit.map_undo(edit.map_said["serial"])  # the message of an undo has no button
    assert _leads(edit, step, exit_) == other
    edit.undo_change(0)
    assert _leads(edit, step, exit_) == was and edit._form() == form and not edit.dirty
    assert _boxes(edit) == boxes and "held" not in edit.map_picture


def test_the_message_goes_with_another_change(edit: WhatsAppMenuState) -> None:
    step, exit_, _was, other = _exit(edit)
    edit.map_connect(step, exit_, other)
    edit.map_select(other)
    edit.map_edit(other)
    assert edit.map_said["undo"]
    edit.set_node_field("body", "Otro texto")
    assert edit.map_said == {}
    edit.map_connect(step, exit_, step)
    edit.undo_change(0)
    assert edit.map_said == {}
    edit.map_connect(step, exit_, step)
    edit.leave_map(True)
    assert edit.map_said == {}


def test_what_is_gone_changes_nothing_and_the_map_is_sent_again(edit: WhatsAppMenuState) -> None:
    step, exit_, _was, other = _exit(edit)
    form = edit._form()
    for sent in (("no", exit_, other), (step, "no", other), (step, exit_, "no")):
        edit.map_said = {}
        edit._clean()
        edit.map_connect(*sent)
        assert edit._form() == form and not edit.dirty and not edit.can_undo
        assert edit.map_said["text"] == REFUSED[Refusal.STEP_GONE] and not edit.map_said["undo"]
        assert "map_picture" in edit.dirty_vars
    edit.map_disconnect(step, exit_)
    assert edit.map_said["text"] == REFUSED[Refusal.EXIT_NEEDED] and edit._form() == form
    for bad in (None, 3, ["a"], {}):
        edit.map_connect(bad, bad, bad)
        edit.map_start(bad)
    assert edit._form() == form


@pytest.mark.parametrize("switch", ["view", "off", ""])
def test_only_edit_takes_the_events(
    edit: WhatsAppMenuState, monkeypatch: pytest.MonkeyPatch, switch: str
) -> None:
    step, exit_, _was, other = _exit(edit)
    form = edit._form()
    monkeypatch.setenv(MENU_MAP_SWITCH, switch)
    edit.map_connect(step, exit_, other)
    edit.map_disconnect(step, exit_)
    edit.map_start(other)
    assert edit._form() == form and not edit.can_undo and edit.map_said == {}
    assert not edit.map_edits  # its points go


def test_a_phone_and_a_closed_map_do_not_connect(edit: WhatsAppMenuState) -> None:
    step, exit_, _was, other = _exit(edit)
    form = edit._form()
    edit.map_width(True)
    assert not edit.map_edits
    edit.map_connect(step, exit_, other)
    edit.map_start(other)
    edit.map_width(False)
    edit.leave_map(True)
    edit.map_connect(step, exit_, other)
    edit.map_start(other)
    assert edit._form() == form and not edit.can_undo


def test_only_a_text_is_disconnected_and_any_step_starts(edit: WhatsAppMenuState) -> None:
    text = next(n.node_id for n in edit.nodes if n.kind == KIND_TEXT)
    edit.map_connect(text, "next", edit.start_node)
    edit.map_disconnect(text, "next")
    assert next(n.next for n in edit.nodes if n.node_id == text) == NONE_VALUE
    assert edit.map_said["text"].startswith("Ahora la conversación termina en «")
    boxes, was = _boxes(edit), edit.start_node
    edit.map_start(text)
    assert edit.start_node == text and _boxes(edit) == boxes
    assert _seen(edit)[text]["start"] and edit.map_picture["start"] == text
    edit.map_undo(edit.map_said["serial"])
    assert edit.start_node == was


def test_a_loop_of_texts_shows_its_error_on_the_step(edit: WhatsAppMenuState) -> None:
    text = next(n.node_id for n in edit.nodes if n.kind == KIND_TEXT)
    edit.map_connect(text, "next", text)
    assert "círculo" in next(n.errors.get("next", "") for n in edit.nodes if n.node_id == text)
    assert _seen(edit)[text]["notice"]["tone"] == "error"


def test_the_list_goes_through_the_same_action(edit: WhatsAppMenuState) -> None:
    step, exit_, _was, other = _exit(edit)
    boxes = _boxes(edit)
    edit.map_edit(step)
    edit.set_option_field(0, "next", other)
    assert _leads(edit, step, exit_) == other and _boxes(edit) == boxes
    assert edit.map_said["undo"] and len(edit._undo_stack) == 1
    text = next(n.node_id for n in edit.nodes if n.kind == KIND_TEXT)
    edit.map_edit(text)
    edit.set_node_field("next", step)
    edit.set_node_field("next", NONE_VALUE)
    assert edit.map_said["text"].startswith("Ahora la conversación termina en «")
    edit.set_start_node(text)
    assert edit.start_node == text and edit.map_said["undo"]


def test_an_option_with_a_repeated_id_is_still_changed_in_the_list(
    edit: WhatsAppMenuState,
) -> None:
    step, _exit_id, _was, other = _exit(edit)
    index = [n.node_id for n in edit.nodes].index(step)
    node = edit.nodes[index]
    nodes = list(edit.nodes)
    nodes[index] = replace(node, options=[replace(o, option_id="x") for o in node.options[:2]])
    edit._apply(replace(edit._form(), nodes=nodes))
    before = edit.nodes[index].options[0].next
    edit.map_connect(step, "x", other)
    assert edit.map_said["text"] == REFUSED[Refusal.EXIT_REPEATED]
    edit.map_edit(step)
    edit.set_option_field(1, "next", other)
    assert [o.next for o in edit.nodes[index].options] == [before, other]


def test_ordering_again_after_connecting_and_undoing_it(
    edit: WhatsAppMenuState,
    store: MemoryMenuRepository,  # noqa: F811
) -> None:
    step, exit_, _was, other = _exit(edit)
    edit.map_connect(step, exit_, other)
    held = edit.map_picture
    assert held["held"]
    toast = asyncio.run(WhatsAppMenuState.map_tidy.fn(edit, 1, edit.menu.menu_id))
    assert TIDIED in str(toast) and "map_untidy" in str(toast)
    assert "held" not in edit.map_picture and edit.map_moves["answered"] == 1
    toast = asyncio.run(WhatsAppMenuState.map_untidy.fn(edit, 1))
    assert UNTIDIED in str(toast) and edit.map_picture == held


def test_undoing_an_order_of_other_steps_does_not_say_they_went_back(
    edit: WhatsAppMenuState,
    store: MemoryMenuRepository,  # noqa: F811
) -> None:
    step, exit_, _was, other = _exit(edit)
    edit.map_connect(step, exit_, other)
    asyncio.run(WhatsAppMenuState.map_tidy.fn(edit, 1, edit.menu.menu_id))
    edit.add_node(KIND_TEXT)
    toast = asyncio.run(WhatsAppMenuState.map_untidy.fn(edit, 1))
    assert UNTIDIED not in str(toast) and UNTIDY_GONE in str(toast)
    assert "held" not in edit.map_picture


@pytest.mark.parametrize(
    ("meanwhile", "said"),
    [
        (lambda s: s.leave_map(True), UNTIDIED),
        (lambda s: s.map_width(True), UNTIDIED),
        (lambda s: s.add_node(KIND_TEXT), UNTIDIED_MOVED),
    ],
    ids=["map closed", "phone", "step added"],
)
def test_undoing_an_order_that_cannot_come_back_says_the_moved_steps_did(
    edit: WhatsAppMenuState,
    store: MemoryMenuRepository,  # noqa: F811
    meanwhile: Callable[[WhatsAppMenuState], Any],
    said: str,
) -> None:
    step, exit_, _was, other = _exit(edit)
    edit.map_connect(step, exit_, other)
    _move(edit, {step: [300, 60]})
    assert edit.map_picture["held"]
    asyncio.run(WhatsAppMenuState.map_tidy.fn(edit, 2, edit.menu.menu_id))
    meanwhile(edit)
    toast = asyncio.run(WhatsAppMenuState.map_untidy.fn(edit, 1))
    assert said in str(toast) and store.stored() == {step: (300, 60)}


@pytest.fixture
def load(edit: WhatsAppMenuState, address: dict[str, Any]) -> Callable[[MenuForm], None]:  # noqa: F811
    """Another version is opened with the map on screen, and at its address."""

    def loads(form: MenuForm) -> None:
        definition = validate_form(form).definition
        assert definition is not None
        address.update(flujo="mapa", paso="1", objeto=edit.menu.menu_id)
        edit._load_definition(definition)
        assert edit.map_shown

    return loads


def test_another_version_has_its_own_order(
    edit: WhatsAppMenuState, load: Callable[[MenuForm], None]
) -> None:
    """Also one with the same shape, whose picture is not computed for being another."""
    step, exit_, _was, other = _exit(edit)
    edit.map_connect(step, exit_, other)
    assert edit.map_picture["held"]
    load(edit._form())
    own = _boxes(edit)
    assert "held" not in edit.map_picture
    edit.map_connect(step, exit_, step)
    assert _boxes(edit) == own and edit.map_picture["held"]


def test_opening_the_same_version_again_keeps_its_steps_when_connecting(
    edit: WhatsAppMenuState, load: Callable[[MenuForm], None]
) -> None:
    step, exit_, _was, other = _exit(edit)
    load(edit._form())
    boxes = _boxes(edit)
    edit.map_connect(step, exit_, other)
    assert _boxes(edit) == boxes and edit.map_picture["held"]


def test_the_message_goes_with_another_version(
    edit: WhatsAppMenuState, load: Callable[[MenuForm], None]
) -> None:
    step, exit_, _was, other = _exit(edit)
    saved = edit._form()
    for to in ("no", other):  # a refusal, and a change with its «Deshacer»
        edit.map_connect(step, exit_, to)
        assert edit.map_said["undo"] == (to == other)
        load(saved)
        assert edit.map_said == {}


def test_a_message_without_a_change_goes_with_the_next_letter(edit: WhatsAppMenuState) -> None:
    step, exit_, was, _other = _exit(edit)
    edit.map_edit(step)
    for to in (was, "no"):  # «ya lleva a», and a refusal
        edit.set_node_field("body", "Ho")
        edit.map_connect(step, exit_, to)
        assert edit.map_said["text"] and not edit.map_said["undo"]
        edit.set_node_field("body", "Hola")  # the same field: one change of «Deshacer»
        assert edit.map_said == {}


def test_only_the_answer_of_an_undo_says_which_one(edit: WhatsAppMenuState) -> None:
    """The browser moves the focus with it: «Deshacer» while a save is on its way does nothing,
    and the next message is not its answer."""
    step, exit_, _was, other = _exit(edit)
    edit.map_connect(step, exit_, other)
    serial = edit.map_said["serial"]
    edit.saving = True
    edit.map_undo(serial)
    edit.saving = False
    assert edit.map_said["undo"] and "undone" not in edit.map_said
    edit.map_undo(serial)
    assert edit.map_said["undone"] == serial
    edit.map_connect(step, exit_, step)
    assert "undone" not in edit.map_said


# -- the list, which is in production ---------------------------------------------------


@pytest.fixture(params=["off", "view", "edit", "open"])
def listed(
    state: WhatsAppMenuState,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    request: pytest.FixtureRequest,
) -> WhatsAppMenuState:
    """The list with each switch, and «Lleva a» beside a map that only looks."""
    looking = request.param == "open"
    monkeypatch.setenv(MENU_MAP_SWITCH, "view" if looking else request.param)
    if looking:
        state.open_map(ORIGIN_LIST)
    return state


def test_the_list_groups_the_changes_of_one_field(listed: WhatsAppMenuState) -> None:
    step, exit_, was, other = _exit(listed)
    listed.selected_node = [n.node_id for n in listed.nodes].index(step)
    listed.set_option_field(0, "next", other)
    listed.set_option_field(0, "next", step)
    assert len(listed._undo_stack) == 1
    listed.set_option_field(0, "next", was)
    assert listed._undo_stack == []
    start = listed.start_node
    listed.set_start_node(other)
    listed.set_start_node(next(n.node_id for n in listed.nodes if n.node_id not in (start, other)))
    assert len(listed._undo_stack) == 1
    listed.set_start_node(start)
    assert listed._undo_stack == [] and listed.map_said == {}


def test_a_new_text_ends_here_when_it_is_chosen(listed: WhatsAppMenuState) -> None:
    listed.add_node(KIND_TEXT)
    assert listed.nodes[listed.selected_node].next == ""
    listed.set_node_field("next", NONE_VALUE)
    assert listed.nodes[listed.selected_node].next == NONE_VALUE


def test_what_the_draft_does_not_tell_apart_is_written_from_the_map(
    edit: WhatsAppMenuState,
) -> None:
    edit.add_node(KIND_TEXT)
    index = edit.selected_node
    edit.set_node_field("next", NONE_VALUE)
    assert edit.nodes[index].next == NONE_VALUE
    assert edit.map_said["text"].startswith("La conversación ya termina")
    assert not edit.map_said["undo"]  # there is nothing to see undone


def test_a_destination_typed_with_spaces_is_written() -> None:
    form = _form(_buttons("a", " b "), _node(KIND_TEXT, "b", next=" a "))
    form = replace(form, start_node=" a ")
    assert edit_form(form, Connect("a", "o0", "b"))[0].nodes[0].options[0].next == "b"
    assert edit_form(form, Connect("b", "next", "a"))[0].nodes[1].next == "a"
    assert edit_form(form, SetStart("a"))[0].start_node == "a"
    assert " ya lleva a " in edit_said(form, Connect("a", "o0", "b"))
    assert edit_said(form, SetStart("a")).startswith("Tu menú ya empieza")
    clean = edit_form(form, SetStart("a"))[0]
    assert edit_form(clean, SetStart("a"))[0] is clean


# -- the browser's part -----------------------------------------------------------------


def test_editing_leaves_the_tip_of_shift_to_the_accessible_description() -> None:
    canvas = (Path(__file__).parent / "menu_map_canvas.jsx").read_text(encoding="utf-8")
    hint = "para agregar un paso ahí o cambiar a dónde lleva."
    assert f"{hint} Toca una entrada para cambiarla. Arrastra un paso" in canvas
    assert "Mayús y las flechas" in canvas and "ARROWS + (edits ? EXIT_KEYS" in canvas
