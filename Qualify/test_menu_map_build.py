"""m-25434836: adding and removing steps on the map, without a browser: the action over the form,
its message, where the map draws them, and the events of the state."""

from __future__ import annotations

import asyncio
import logging
from dataclasses import replace
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

import pytest
from qualify_api.whatsapp.menus import MemoryMenuRepository
from qualify_api.whatsapp.menus.edit import FINAL, Refusal
from qualify_api.whatsapp.menus.schema import MenuDefinition
from sqlalchemy.exc import SQLAlchemyError

from . import menu_map_vm as vm
from . import whatsapp_menu_map_state as map_state
from . import whatsapp_menu_provider as provider
from .menu_map_vm import MENU_MAP_SWITCH
from .test_menu_map import _buttons, _draft, _form, _node
from .test_menu_map_connect import (  # noqa: F401 — fixtures
    _boxes,
    _every_kind,
    _exit,
    _leads,
    edit,
)
from .test_menu_map_moves import _overlaps, _run
from .test_whatsapp_menu_editor import _demo_form
from .test_whatsapp_menu_guided import TENANT
from .test_whatsapp_menu_map import (  # noqa: F401 — fixtures
    _move,
    _seen,
    address,
    state,
    store,
)
from .whatsapp_menu_edit_vm import (
    NOW_COMPLETE,
    NOW_COMPLETE_FINAL,
    REFUSED,
    AddStep,
    Connect,
    RemoveStep,
    edit_form,
    edit_said,
    edit_warned,
)
from .whatsapp_menu_map_state import FOCUS_STEP_TEXT, PANEL_EDIT, SHOW_MAP
from .whatsapp_menu_route import LOOSE_PUBLISHED
from .whatsapp_menu_state import WhatsAppMenuState
from .whatsapp_menu_vm import (
    KIND_BUTTONS,
    KIND_COLLECT,
    KIND_FLOW,
    KIND_HANDOFF,
    KIND_LABELS,
    KIND_LIST,
    KIND_ORDER_SUMMARY,
    KIND_TEXT,
    NODE_KINDS,
    UNDONE,
    CommandForm,
    IceBreakerForm,
    KeywordForm,
    MenuForm,
    form_to_payload,
    new_node,
    validate_form,
)

KINDS = [kind for kind, _label in NODE_KINDS]


@pytest.fixture(autouse=True)
def _switch(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(MENU_MAP_SWITCH, "edit")


# -- the form --------------------------------------------------------------------------


@pytest.mark.parametrize("kind", KINDS)
def test_a_new_step_is_the_one_of_the_list(kind: str) -> None:
    form = _every_kind()
    label = KIND_LABELS[kind]
    changed, refusal = edit_form(form, AddStep(kind, label))
    assert refusal is None and changed.nodes[:-1] == form.nodes
    new = changed.nodes[-1]
    assert new == new_node(kind, new.node_id, label)
    assert edit_said(form, AddStep(kind, label)) == (
        NOW_COMPLETE_FINAL if kind in FINAL else NOW_COMPLETE
    )


@pytest.mark.parametrize("kind", KINDS)
def test_on_a_connection_the_new_step_goes_on_to_where_it_led(kind: str) -> None:
    form = _every_kind()  # a.o0 → «Horario»
    action = AddStep(kind, KIND_LABELS[kind], ("a", "o0"))
    changed, _ = edit_form(form, action)
    new = changed.nodes[-1]
    assert changed.nodes[0].options[0].next == new.node_id
    assert changed.nodes[0].options[1] == form.nodes[0].options[1]
    assert changed.nodes[1:-1] == form.nodes[1:]
    leads = {
        KIND_TEXT: [new.next],
        KIND_COLLECT: [new.next],
        KIND_BUTTONS: [o.next for o in new.options],
        KIND_LIST: [o.next for o in new.options],
        KIND_ORDER_SUMMARY: [new.confirm_next],
        "products": [new.next_after_pick],
    }.get(kind, [])
    assert leads == ([] if kind in FINAL else ["b"])
    assert (new.add_more_next, new.cancel_next) == ("", "")
    warned = "Este paso termina la conversación: «Horario» puede quedar sin conectar."
    assert edit_warned(form, action) == (warned if kind in FINAL else "")
    # Without a name its first option still has to be written.
    assert all(o.label == "" and o.option_id for o in new.options)
    if kind == KIND_LIST:
        assert new.options[0].section


def test_a_final_that_cuts_nothing_does_not_ask() -> None:
    assert edit_warned(_every_kind(), AddStep(KIND_HANDOFF, "", ("a", "o1"))) == ""
    assert edit_warned(_every_kind(), AddStep(KIND_HANDOFF, "", ("no", "o1"))) == ""
    assert edit_warned(_every_kind(), AddStep(KIND_HANDOFF)) == ""


def test_removing_leaves_the_destinations_as_the_list_does() -> None:
    form = _every_kind()
    changed, refusal = edit_form(form, RemoveStep("b"))
    assert refusal is None
    assert changed == replace(form, nodes=[form.nodes[0], *form.nodes[2:]])
    alone = replace(form, nodes=form.nodes[:1])
    assert edit_form(alone, RemoveStep("a")) == (alone, Refusal.LAST_STEP)
    twice = replace(form, nodes=[*form.nodes, _node(KIND_TEXT, "b", title="otro")])
    assert [n.title for n in edit_form(twice, RemoveStep("b"))[0].nodes][-1] == "otro"
    assert edit_said(twice, RemoveStep("b")) == "Quitaste «Horario»."


def _entries(**more: Any) -> MenuForm:
    return replace(_every_kind(), **more)


@pytest.mark.parametrize(
    ("form", "step", "said"),
    [
        (_every_kind(), "f", "Quitaste «Formulario»."),
        (_every_kind(), "o", "Quitaste «Pedido». 1 opción quedó sin destino."),
        (_every_kind(), "b", "Quitaste «Horario». 2 opciones quedaron sin destino."),
        (
            _every_kind(),
            "a",
            "Quitaste «Saludo». 1 opción quedó sin destino."
            " También quedó sin destino el paso inicial.",
        ),
        (
            _entries(keywords=[KeywordForm("envío", "f")]),
            "f",
            "Quitaste «Formulario». Quedó sin destino la palabra clave «envío».",
        ),
        (
            _entries(
                ice_breakers=[IceBreakerForm("¿Qué venden?", "f")],
                commands=[CommandForm("pedir", "", "f")],
            ),
            "f",
            "Quitaste «Formulario». Quedaron sin destino la pregunta inicial «¿Qué venden?» y"
            " el comando «/pedir».",
        ),
        (
            _entries(
                keywords=[KeywordForm(w, "f") for w in ("uno", "dos", "tres")], fallback_node="f"
            ),
            "f",
            "Quitaste «Formulario». Quedaron sin destino las palabras clave «uno», «dos» y"
            " «tres». Falta elegir qué pasa si seguimos sin entender.",
        ),
        (
            _entries(fallback_node="f"),
            "f",
            "Quitaste «Formulario». Falta elegir qué pasa si seguimos sin entender.",
        ),
        (
            _entries(
                start_node="f",
                keywords=[KeywordForm(w, "f") for w in ("uno", "dos")],
                commands=[CommandForm("pedir", "", "f")],
            ),
            "f",
            "Quitaste «Formulario». Quedaron sin destino el paso inicial, las palabras clave"
            " «uno» y «dos», y el comando «/pedir».",
        ),
        (  # more than three names: how many of each
            _entries(
                keywords=[KeywordForm(w, "f") for w in ("uno", "dos", "tres")],
                ice_breakers=[IceBreakerForm("¿Qué venden?", "f")],
            ),
            "f",
            "Quitaste «Formulario». Quedaron sin destino 3 palabras clave y la pregunta"
            " inicial «¿Qué venden?».",
        ),
        (
            _entries(ice_breakers=[IceBreakerForm(" ", "f")]),
            "f",
            "Quitaste «Formulario». Quedó sin destino una pregunta inicial sin texto.",
        ),
        (
            _entries(ice_breakers=[IceBreakerForm("", "f")], commands=[CommandForm("", "", "f")]),
            "f",
            "Quitaste «Formulario». Quedaron sin destino una pregunta inicial sin texto y un"
            " comando sin nombre.",
        ),
        (
            _entries(commands=[CommandForm("", "", "f"), CommandForm("pedir", "", "f")]),
            "f",
            "Quitaste «Formulario». Quedaron sin destino 2 comandos.",
        ),
    ],
)
def test_what_lost_its_destination_is_said(form: MenuForm, step: str, said: str) -> None:
    assert edit_said(form, RemoveStep(step)) == said


# -- the drawing -----------------------------------------------------------------------


def _held(
    form: MenuForm, action: Any, places: dict[str, tuple[int, int]] | None = None
) -> tuple[dict[str, Any], dict[str, Any], str]:
    """(the picture before, the one after, the id of the new step)."""
    before = _draft(form, edits=True).shape
    picture = vm.map_picture(before)
    changed, _ = edit_form(form, action)
    added = {}
    new = ""
    if isinstance(action, AddStep):
        new = changed.nodes[-1].node_id
        source = action.after[0] if action.after else "a"
        loose = action.after is None
        added[new] = vm.beside(picture, places or {}, source, action.kind, loose=loose)
    held = vm.held_picture(before, picture, _draft(changed, edits=True).shape, added)
    assert held and held["held"]
    return picture, held, new


@pytest.mark.parametrize("after", [("a", "o0"), ("a", "o1"), ("l", "r4"), ("f2", "next"), None])
@pytest.mark.parametrize("kind", KINDS)
def test_a_new_step_is_near_and_moves_nobody(kind: str, after: tuple[str, str] | None) -> None:
    form = _every_kind()
    form = replace(form, nodes=[*form.nodes, _node(KIND_TEXT, "f2", title="Suelto")])
    source = after[0] if after else "a"
    places = {"l": (40, 700)}
    picture, held, new = _held(form, AddStep(kind, "Nuevo", after), places)
    [was, now] = _run({"picture": picture, "moved": places}, {"picture": held, "moved": places})
    assert not _overlaps(now["drawn"])
    before = {k: tuple(v) for k, v in was["places"].items()}
    boxes = {k: tuple(v) for k, v in now["places"].items()}
    assert {k: v for k, v in boxes.items() if k != new} == before
    x, _y = boxes[new]
    assert 0 <= x - before[source][0] <= vm.STEP_W + 70
    lanes = {s["id"]: s["lane"] for s in held["steps"]}
    loose = after is None or source in ("f2", "l")  # nobody leads to «Más» either
    assert lanes[new] == (len(vm.LANES) if loose else vm.LANE_OF[kind])


def test_the_loose_lane_is_made_and_goes_with_its_step() -> None:
    form = _form(_buttons("a", "b"), _node(KIND_HANDOFF, "b"))
    picture, held, new = _held(form, AddStep(KIND_TEXT, "Nuevo"))
    assert len(picture["lanes"]) == 3
    assert [lane["label"] for lane in held["lanes"]][3] == vm.LOOSE_LANE[0]
    assert held["lanes"][:3] == picture["lanes"] and held["height"] > picture["height"]
    lane = held["lanes"][3]
    assert lane["y"] + lane["h"] == held["height"]
    changed, _ = edit_form(form, AddStep(KIND_TEXT, "Nuevo"))
    gone = vm.held_picture(
        _draft(form, edits=True).shape, picture, _draft(form, edits=True).shape, {new: {}}
    )
    assert gone and gone["lanes"] == picture["lanes"] and gone["steps"] == picture["steps"]


def test_the_loose_lane_says_when_one_of_its_steps_is_connected() -> None:
    form = _form(_buttons("a", "b"), _node(KIND_HANDOFF, "b"))
    form = replace(form, nodes=[*form.nodes, *(_node(KIND_TEXT, i, title=i) for i in "xy")])
    before = _draft(form, edits=True).shape
    picture = vm.map_picture(before)
    changed, _ = edit_form(form, Connect("a", "o0", "x"))
    drawn = _draft(changed, edits=True)
    held = vm.held_picture(before, picture, drawn.shape)
    assert held
    lane = held["lanes"][3]
    assert (lane["label"], lane["hint"]) == ("Por acomodar", "Ordena el mapa")
    assert {**lane, "label": "", "hint": ""} == {**picture["lanes"][3], "label": "", "hint": ""}
    spots = lambda p: {s["id"]: (s["x"], s["y"], s["lane"]) for s in p["steps"]}  # noqa: E731
    assert spots(held) == spots(picture)
    # Each card says its own: the connected one, nothing; the other, that nobody leads to it.
    assert (drawn.texts["x"]["loose"], drawn.texts["y"]["loose"]) == ("", vm.LOOSE_SHORT)
    assert picture["lanes"][3]["label"] == vm.LOOSE_LANE[0]  # what «Deshacer» goes back to
    assert vm.map_picture(drawn.shape)["lanes"][3]["label"] == vm.LOOSE_LANE[0]


@pytest.mark.parametrize("step", ["a", "b", "q", "l", "p", "o", "f", "fin"])
def test_removing_moves_nobody(step: str) -> None:
    form = _entries(keywords=[KeywordForm("x", step), KeywordForm("y", "no")], fallback_node=step)
    picture, held, _new = _held(form, RemoveStep(step))
    was = {s["id"]: (s["x"], s["y"], s["lane"]) for s in picture["steps"]}
    now = {s["id"]: (s["x"], s["y"], s["lane"]) for s in held["steps"]}
    assert was.pop(step) and now == was
    assert held["start"] in now  # the tab stop of the map
    assert all(e["target"] in now and e["source"] != step for e in held["edges"])
    assert not _overlaps(_run({"picture": held, "moved": {}})[0]["drawn"])


def test_a_step_just_added_is_not_a_mistake() -> None:
    form = validate_form(_form(_buttons("a", "b"), _node(KIND_HANDOFF, "b"))).form
    for kind in KINDS:
        for after in (None, ("a", "o0")):
            changed, _ = edit_form(form, AddStep(kind, "Nuevo", after))
            checked = validate_form(changed)
            new = checked.form.nodes[-1]
            notice = _draft(checked.form, edits=True).texts[new.node_id]["notice"]
            if kind == KIND_FLOW:
                assert notice is None and not new.has_issue  # it comes complete
            else:
                assert notice == {"tone": "warn", "text": vm.NOTICE_PENDING}, kind
                assert checked.error_count  # and it does not let the menu be saved
    looked = _draft(checked.form).texts
    assert looked is not None
    gone, _ = edit_form(form, RemoveStep("b"))
    texts = _draft(validate_form(gone).form, edits=True).texts
    assert texts["a"]["notice"] == {"tone": "error", "text": vm.NOTICE_ERROR}


# -- the line above ------------------------------------------------------------------------


def test_the_line_above_names_what_stops_saving(edit: WhatsAppMenuState) -> None:  # noqa: F811
    form = edit._form()

    def line(form: MenuForm, **where: bool) -> str:
        return vm.save_line(validate_form(form).form, **where)

    assert line(form) == ""
    one, _ = edit_form(form, AddStep(KIND_BUTTONS, "Botones"))
    two, _ = edit_form(one, AddStep(KIND_TEXT, "Texto"))
    three, _ = edit_form(two, AddStep(KIND_LIST, "Lista"))
    assert line(one) == "Para guardar, completa «Botones»."
    assert line(two) == "Para guardar, completa «Botones» y 1 paso más."
    assert line(three) == "Para guardar, completa «Botones» y 2 pasos más."
    for name, broken in {
        "Cuando te escriben": {"start_node": "no"},
        "Palabras clave": {"keywords": [KeywordForm("x", "no")]},
        "Preguntas iniciales": {"ice_breakers": [IceBreakerForm("¿Qué venden?", "no")]},
        "Comandos": {"commands": [CommandForm("pedir", "Pide", "no")]},
        "Si seguimos sin entender": {"fallback_node": "no"},
    }.items():
        only = replace(form, **broken)
        assert line(only) == (
            f"Para guardar, completa lo marcado en rojo en «{name}», al inicio del mapa."
        )
        assert line(only, on_map=False) == (
            f"Para guardar, completa lo marcado en rojo en «{name}»."
        )
    several = replace(form, start_node="no", keywords=[KeywordForm("x", "no")])
    assert "en «Cuando te escriben» y «Palabras clave», al inicio del mapa." in line(several)
    both = {"start_node": "no"}
    end = "lo marcado en rojo en «Cuando te escriben», al inicio del mapa."
    assert line(replace(one, **both)) == f"Para guardar, completa «Botones» y {end}"
    assert line(replace(two, **both)) == f"Para guardar, completa «Botones», 1 paso más y {end}"
    assert line(replace(three, **both)) == f"Para guardar, completa «Botones», 2 pasos más y {end}"


def test_the_line_of_the_open_map_follows_the_draft(edit: WhatsAppMenuState) -> None:  # noqa: F811
    edit.add_node(KIND_BUTTONS)
    edit._tell_missing()
    assert edit.map_line == ["Para guardar, completa «Botones».", "error"]
    edit._apply(replace(edit._form(), start_node="no"))
    named = "y lo marcado en rojo en «Cuando te escriben», al inicio del mapa."
    assert edit.map_line[0].endswith(named)
    edit.map_width(True)
    assert edit.map_line[0].endswith(named)
    edit.map_failed()  # chosen from a list, not at the start of any map
    assert edit.map_line[0].endswith("en «Cuando te escriben».")


TWO_SUMMARIES = "Solo puede haber un paso «Resumen del pedido» por menú."


def _two_summaries() -> MenuForm:
    form = _demo_form()
    summary = next(n for n in form.nodes if n.kind == KIND_ORDER_SUMMARY)
    return replace(form, nodes=[*form.nodes, replace(summary, node_id="resumen_2")])


def test_the_line_above_says_the_menu_error_when_nothing_is_marked() -> None:
    checked = validate_form(_two_summaries()).form
    assert checked.menu_errors == [TWO_SUMMARIES] and not checked.entry_errors
    assert not any(n.has_issue for n in checked.nodes)
    assert vm.save_line(checked) == TWO_SUMMARIES
    assert vm.save_line(checked, on_map=False) == TWO_SUMMARIES
    several = replace(checked, menu_errors=[TWO_SUMMARIES, "Otra cosa."])
    assert vm.save_line(several) == f"{TWO_SUMMARIES} Otra cosa."


def test_a_marked_step_or_entry_goes_before_the_menu_error() -> None:
    # Set by hand: an unfinished step stops the schema before its menu rules.
    form = _two_summaries()
    one, _ = edit_form(form, AddStep(KIND_BUTTONS, "Botones"))
    step = replace(validate_form(one).form, menu_errors=[TWO_SUMMARIES])
    assert vm.save_line(step) == "Para guardar, completa «Botones»."
    entry = validate_form(replace(form, start_node="no")).form
    assert entry.entry_errors
    assert vm.save_line(replace(entry, menu_errors=[TWO_SUMMARIES]), on_map=False) == (
        "Para guardar, completa lo marcado en rojo en «Cuando te escriben»."
    )


def test_the_map_says_the_menu_error_and_the_list_stays(edit: WhatsAppMenuState) -> None:  # noqa: F811
    edit._apply(_two_summaries())
    assert edit.map_line == [TWO_SUMMARIES, "error"]
    assert edit.menu_errors == [TWO_SUMMARIES]
    assert edit.issues_text == "Hay 1 cosa por corregir antes de publicar."


# -- the events ------------------------------------------------------------------------


def _logged(caplog: pytest.LogCaptureFixture) -> list[str]:
    return [r.message for r in caplog.records if "map_edit" in r.message]


def _remove(state: WhatsAppMenuState, step: str, warned: bool = False) -> Any:  # noqa: F811
    return asyncio.run(WhatsAppMenuState.map_remove.fn(state, step, warned))


@pytest.fixture
def never(edit: WhatsAppMenuState, monkeypatch: pytest.MonkeyPatch) -> WhatsAppMenuState:  # noqa: F811
    """A menu that was never published."""

    async def was_published(self: WhatsAppMenuState, step_id: str) -> bool:
        return False

    monkeypatch.setattr(WhatsAppMenuState, "_was_published", was_published)
    return edit


def test_a_step_from_an_exit_is_one_change(
    edit: WhatsAppMenuState,  # noqa: F811
    caplog: pytest.LogCaptureFixture,
) -> None:
    step, exit_, was, _other = _exit(edit)
    form, boxes = edit._form(), _boxes(edit)
    with caplog.at_level(logging.INFO):
        assert edit.map_add(KIND_TEXT, step, exit_) == FOCUS_STEP_TEXT
    new = edit.nodes[-1]
    assert _leads(edit, step, exit_) == new.node_id and new.next == was
    assert new.title == KIND_LABELS[KIND_TEXT]
    assert _logged(caplog) == [f"whatsapp_menu_map_edit tenant={TENANT} kind=add"]
    assert edit.map_selected == edit.map_editing == new.node_id
    assert edit.map_panel == PANEL_EDIT and edit.nodes[edit.selected_node] == new
    assert edit.map_said["text"] == NOW_COMPLETE and edit.map_said["undo"]
    assert (edit.map_said["step"], edit.map_said["exit"]) == (step, exit_)
    now = _boxes(edit)
    assert now.pop(new.node_id) and now == boxes and len(edit._undo_stack) == 1
    edit.map_undo(edit.map_said["serial"])
    assert edit._form() == form and not edit.dirty and not edit.map_editing
    assert edit.map_said["text"].startswith(UNDONE)
    assert _boxes(edit) == boxes and "held" not in edit.map_picture


def test_the_new_step_keeps_its_place_while_it_is_completed(edit: WhatsAppMenuState) -> None:  # noqa: F811
    step, exit_, _was, _other = _exit(edit)
    edit.map_add(KIND_BUTTONS, step, exit_)
    boxes = _boxes(edit)
    edit.set_node_field("body", "¿Qué necesitas?")
    edit.add_option()
    edit.add_option()
    edit.set_option_field(0, "label", "Pedir")
    assert _boxes(edit) == boxes
    edit.map_add(KIND_LIST, edit.nodes[-1].node_id, edit.nodes[-1].options[1].option_id)
    assert {k: v for k, v in _boxes(edit).items() if k in boxes} == boxes


def test_a_final_asks_before_it_cuts(edit: WhatsAppMenuState) -> None:  # noqa: F811
    step, exit_, _was, _other = _exit(edit)
    form = edit._form()
    assert edit.map_add(KIND_HANDOFF, step, exit_) is None
    said = edit.map_said
    assert said["text"].startswith("Este paso termina la conversación: «") and not said["undo"]
    asked = (said["ask"], said["kind"], said["step"], said["exit"])
    assert asked == ("add", KIND_HANDOFF, step, exit_)
    assert edit._form() == form and not edit.dirty and not edit.can_undo
    edit.map_add(KIND_HANDOFF, step, exit_, True)
    assert _leads(edit, step, exit_) == edit.nodes[-1].node_id
    assert edit.map_said["text"] == NOW_COMPLETE_FINAL and "ask" not in edit.map_said


def _publish(state: WhatsAppMenuState, *steps: str) -> None:  # noqa: F811
    state.versions = [SimpleNamespace(version_id="v0", published_at="x")]
    state._payloads = {"v0": {"nodes": {step: {} for step in steps}}}


def test_a_yes_counts_once(edit: WhatsAppMenuState) -> None:  # noqa: F811
    step, exit_, _was, _other = _exit(edit)
    edit.map_add(KIND_HANDOFF, step, exit_)
    edit.map_add(KIND_HANDOFF, step, exit_, True)
    form, said = edit._form(), edit.map_said
    assert edit.map_add(KIND_HANDOFF, step, exit_, True) is None
    assert edit._form() == form and edit.map_said == said and len(edit._undo_stack) == 1
    gone = edit.nodes[0].node_id
    _publish(edit, gone)
    _remove(edit, gone)
    _remove(edit, gone, True)
    form, said = edit._form(), edit.map_said
    _remove(edit, gone, True)
    assert edit._form() == form and edit.map_said == said and len(edit._undo_stack) == 2


@pytest.mark.parametrize("late", ["nobody asked", "typed", "undone", "opened", "another question"])
@pytest.mark.parametrize("ask", ["add", "remove"])
def test_a_late_yes_changes_nothing(edit: WhatsAppMenuState, ask: str, late: str) -> None:  # noqa: F811
    """The menu, or the question, is no longer the one that was read."""
    step, exit_, was, other = _exit(edit)
    _publish(edit, *(n.node_id for n in edit.nodes))

    def answer(sure: bool) -> None:
        if ask == "add":
            assert edit.map_add(KIND_HANDOFF, step, exit_, sure) is None
        else:
            _remove(edit, was, sure)

    if late == "undone":
        edit.map_connect(step, exit_, other)
    if late != "nobody asked":
        answer(False)
        assert edit.map_said["ask"] == ask
    if late == "typed":
        edit.map_connect(step, exit_, other)
    elif late == "undone":
        edit.undo_change(0)
    elif late == "opened":
        edit.versions = []
        edit._load_definition(MenuDefinition.model_validate(form_to_payload(edit._form())), "v0")
    elif late == "another question":
        if ask == "add":
            _remove(edit, was)
        else:
            _remove(edit, other)
    form, said, undos = edit._form(), edit.map_said, len(edit._undo_stack)
    answer(True)
    assert edit._form() == form and edit.map_said == said and len(edit._undo_stack) == undos


@pytest.mark.parametrize(
    "other", [(KIND_FLOW, "", ""), ("", "no", ""), ("", "", "no")], ids=["kind", "step", "exit"]
)
def test_a_yes_is_only_for_what_was_asked(edit: WhatsAppMenuState, other: Any) -> None:  # noqa: F811
    step, exit_, _was, _other = _exit(edit)
    edit.map_add(KIND_HANDOFF, step, exit_)
    form, said = edit._form(), edit.map_said
    kind, another, its = other
    edit.map_add(kind or KIND_HANDOFF, another or step, its or exit_, True)
    assert edit._form() == form and edit.map_said == said


def test_the_button_of_the_title_adds_a_loose_step(
    edit: WhatsAppMenuState,  # noqa: F811
    caplog: pytest.LogCaptureFixture,
) -> None:
    form, boxes = edit._form(), _boxes(edit)
    with caplog.at_level(logging.INFO):
        assert edit.add_node(KIND_FLOW) == FOCUS_STEP_TEXT
        first = edit.nodes[-1].node_id
        edit.add_node(KIND_FLOW)
    assert _logged(caplog) == [f"whatsapp_menu_map_edit tenant={TENANT} kind=add"] * 2
    now = _boxes(edit)
    second = edit.nodes[-1].node_id
    assert now[second][0] > now[first][0] and now[second][1] == now[first][1]
    assert {k: v for k, v in now.items() if k in boxes} == boxes
    assert _seen(edit)[first]["loose"] and edit.map_picture["steps"][-1]["lane"] == 3
    edit.map_undo(edit.map_said["serial"])
    edit.undo_change(0)
    assert edit._form() == form and _boxes(edit) == boxes


def test_a_new_id_is_none_of_another_version(
    edit: WhatsAppMenuState,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from qualify_api.whatsapp.menus import ids

    monkeypatch.setattr(ids.new_node_id, "__kwdefaults__", {"token": lambda: "00"})
    edit._payloads = {**edit._payloads, "old": {"nodes": {"texto-00": {}}}, "bad": {}}
    edit._map_places = {"texto-002": (1, 1)}  # a step that is gone left its place
    edit.add_node(KIND_TEXT)
    assert edit.nodes[-1].node_id == "texto-003"
    edit.undo_change(0)


def test_removing_is_one_change_and_undoing_it_brings_all_back(
    never: WhatsAppMenuState, caplog: pytest.LogCaptureFixture
) -> None:
    step, exit_, was, _other = _exit(never)
    form, boxes = never._form(), _boxes(never)
    never.map_edit(was)
    open_ = never.nodes[never.selected_node].node_id
    with caplog.at_level(logging.INFO):
        assert _remove(never, was) == SHOW_MAP  # as adding does
    assert _logged(caplog) == [f"whatsapp_menu_map_edit tenant={TENANT} kind=remove"]
    assert was == open_ and never.map_editing == never.map_selected == ""
    assert was not in {n.node_id for n in never.nodes} and _leads(never, step, exit_) == was
    said = never.map_said
    assert said["text"].startswith("Quitaste «") and "sin destino" in said["text"]
    assert said["undo"] and said["removed"] == said["step"] == was and said["near"] == step
    del boxes[was]
    assert _boxes(never) == boxes and len(never._undo_stack) == 1
    _remove(never, was)  # the key pressed twice
    assert never.map_said is said or never.map_said == said
    never.map_undo(said["serial"])
    assert never._form() == form and not never.dirty and was in _boxes(never)
    assert never.map_said["step"] == was and "removed" not in never.map_said
    assert "held" not in never.map_picture


def test_the_step_in_the_editor_stays_open_when_another_goes(never: WhatsAppMenuState) -> None:
    last, first = never.nodes[-1].node_id, never.nodes[0].node_id
    never.map_edit(last)
    _remove(never, first)
    assert never.map_editing == last and never.nodes[never.selected_node].node_id == last


def test_the_last_step_stays(never: WhatsAppMenuState) -> None:
    never._apply(replace(never._form(), nodes=never.nodes[:1]))
    [only] = never.nodes
    _remove(never, only.node_id)
    assert never.nodes == [only] and never.map_said["text"] == REFUSED[Refusal.LAST_STEP]
    assert "removed" not in never.map_said


def test_a_step_that_was_published_asks_first(edit: WhatsAppMenuState) -> None:  # noqa: F811
    step = edit.nodes[0].node_id
    version = SimpleNamespace(version_id="v0", published_at="x")
    edit.versions = [version]
    edit._payloads = {"v0": {"nodes": {step: {}}}}
    form = edit._form()
    _remove(edit, step)
    assert edit._form() == form and not edit.can_undo
    said = edit.map_said
    assert (said["text"], said["ask"], said["step"]) == (LOOSE_PUBLISHED, "remove", step)
    assert not said["undo"]
    _remove(edit, step, True)
    assert step not in {n.node_id for n in edit.nodes}


def test_any_published_version_counts_and_a_failed_read_warns(
    state: WhatsAppMenuState,  # noqa: F811
    store: MemoryMenuRepository,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Versions of another session or tab, that this screen has not read."""
    ids = [n.node_id for n in state.nodes]
    found: list[Any] = []
    monkeypatch.setattr(store, "list_versions", lambda **_: found)
    asked = lambda step: asyncio.run(state._was_published(step))  # noqa: E731
    assert not asked(ids[0])
    definition = SimpleNamespace(nodes={ids[0]: None})
    found.append(SimpleNamespace(published_at=None, definition=definition))
    assert not asked(ids[0])
    found.append(SimpleNamespace(published_at=datetime.now(UTC), definition=definition))
    assert asked(ids[0]) and not asked(ids[1])

    def fails(*_: Any, **__: Any) -> bool:
        raise SQLAlchemyError("no")

    monkeypatch.setattr(map_state, "step_was_published", fails)
    assert asked(ids[1])


def test_another_business_cannot_ask() -> None:
    repo, tenant, phone = MemoryMenuRepository(), uuid4(), uuid4()
    menu = repo.create_menu(tenant_id=tenant, phone_number_row_id=phone, name="M", brand_id=None)
    other = provider.NumberScope(phone_row_id=uuid4(), brand_id=None, brand_name="")
    for who, scope in ((uuid4(), replace(other, phone_row_id=phone)), (tenant, other)):
        with pytest.raises(provider.MenuNotFound):
            provider.step_was_published(who, scope, menu.id, "a", repo=repo)


@pytest.mark.parametrize("how", ["off", "view", "phone", "closed"])
def test_only_edit_on_a_computer_adds_on_the_lines_and_the_others_still_remove(
    never: WhatsAppMenuState, monkeypatch: pytest.MonkeyPatch, how: str
) -> None:
    step, exit_, _was, other = _exit(never)
    form = never._form()
    if how == "phone":
        never.map_width(True)
    elif how == "closed":
        never.leave_map()
    else:
        monkeypatch.setenv(MENU_MAP_SWITCH, how)
    never.map_add(KIND_TEXT, step, exit_)
    never.map_add(KIND_HANDOFF, step, exit_)
    never.map_add(KIND_HANDOFF, step, exit_, True)
    _remove(never, other, True)  # a yes to a question nobody asked
    assert never._form() == form and not never.can_undo and never.map_said == {}
    _remove(never, other)
    gone = other not in {n.node_id for n in never.nodes}
    assert gone == never.can_undo == (how != "closed")


def test_what_is_gone_changes_nothing(never: WhatsAppMenuState) -> None:
    step, exit_, _was, _other = _exit(never)
    form = never._form()
    for ask in (
        lambda: never.map_add("otro", step, exit_),
        lambda: never.map_add(KIND_TEXT, "no", exit_),
        lambda: never.map_add(KIND_HANDOFF, step, "no"),
        lambda: _remove(never, "no"),
    ):
        never.map_said = {}
        ask()
        assert never.map_said["text"] in REFUSED.values() and not never.map_said["undo"]
        assert never._form() == form and not never.can_undo and not never.map_editing


def test_a_new_step_can_be_moved_and_ordered(
    edit: WhatsAppMenuState,  # noqa: F811
    store: MemoryMenuRepository,  # noqa: F811
) -> None:
    edit.add_node(KIND_TEXT)
    new = edit.nodes[-1].node_id
    assert store.stored() == {}  # its place is not kept until a person chooses one
    _move(edit, {new: [400, 60]})
    assert store.stored() == {new: (400, 60)}
    asyncio.run(WhatsAppMenuState.map_tidy.fn(edit, 2, edit.menu.menu_id))
    assert "held" not in edit.map_picture and store.stored() == {}
    asyncio.run(WhatsAppMenuState.map_untidy.fn(edit, 1))
    assert edit.map_picture["held"] and store.stored() == {new: (400, 60)}


# -- without the points of the lines: production, a phone, and no drawing ----------------


@pytest.fixture(params=["view", "phone", "off", "broken"])
def plain(
    state: WhatsAppMenuState,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    request: pytest.FixtureRequest,
) -> WhatsAppMenuState:
    how = request.param
    monkeypatch.setenv(MENU_MAP_SWITCH, "view" if how == "phone" else how)
    monkeypatch.setattr(map_state, "step_was_published", lambda *_, **__: False)
    if how == "broken":
        monkeypatch.setenv(MENU_MAP_SWITCH, "edit")
    state.open_map(how == "phone")
    if how == "broken":
        state.map_failed()
    assert not state.map_edits or how == "broken"
    return state


def test_adding_and_removing_leaves_the_same_menu_everywhere(
    plain: WhatsAppMenuState, caplog: pytest.LogCaptureFixture
) -> None:
    before, drawn = plain._form(), not (plain.map_plain or plain.map_phone)
    with caplog.at_level(logging.INFO):
        assert plain.add_node(KIND_BUTTONS) == FOCUS_STEP_TEXT
        new = plain.nodes[-1]
        assert plain.selected_node == len(plain.nodes) - 1
        assert plain.map_editing == new.node_id and plain.map_panel == PANEL_EDIT
        assert (new.title, new.options, new.next) == (KIND_LABELS[KIND_BUTTONS], [], "")
        assert len(plain._undo_stack) == 1
        form = plain._form()
        told = _remove(plain, plain.nodes[0].node_id)
    assert _logged(caplog) == [
        f"whatsapp_menu_map_edit tenant={TENANT} kind={kind}" for kind in ("add", "remove")
    ]
    assert plain.nodes[-1].node_id == new.node_id and len(plain._undo_stack) == 2
    assert plain.selected_node == len(plain.nodes) - 1
    if drawn:  # beside the map, with its own «Deshacer»
        assert told == SHOW_MAP and plain.map_said["undo"]
    else:
        assert "Quitamos el paso" in str(told) and "Deshacer" in str(told)
        assert plain.map_said == {}
    kept = form_to_payload(form)
    del kept["nodes"][form.nodes[0].node_id]
    assert form_to_payload(plain._form()) == kept  # what led to it asks for another
    plain.undo_change(0, True)
    plain.undo_change(0)
    assert plain._form() == before and not plain.dirty
