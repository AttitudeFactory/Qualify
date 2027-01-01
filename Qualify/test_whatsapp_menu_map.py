"""m-25434829: the map of the menu editor, on the server. Moving around it changes nothing: the
draft is changed by the editor's own handlers, and every id that arrives is looked up in it.
Without the drawing a list to choose from opens the same editor (m-25434833)."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from dataclasses import replace
from types import SimpleNamespace
from typing import Any
from uuid import UUID, uuid4

import pytest
from qualify_api.whatsapp.menus import MemoryMenuRepository
from sqlalchemy.exc import SQLAlchemyError

from . import whatsapp_menu_map_state as map_module
from . import whatsapp_menu_provider as provider
from .menu_map_vm import ENTRY_TITLES, LINE_NOTHING_LIVE, LOOSE_SHORT, MENU_MAP_SWITCH
from .test_whatsapp_menu_guided import MENU_ID, TENANT, V1, V2, _detail, _state, _version
from .whatsapp_menu_map_state import (
    CHOOSE_ID,
    FOCUS_MAP,
    FOCUS_STEP_TEXT,
    KEEP_STEP_ID,
    MAP_BACK,
    MAP_STILL_FAILED,
    OPEN_PREVIEW_ID,
    ORDER_FAILED,
    REMOVE_STEP_ID,
    STEP_TITLE_ID,
    TIDIED,
    UNTIDIED,
    UNTIDY_FAILED,
    UNTIDY_GONE,
    WAY_ROW_ID,
)
from .whatsapp_menu_route import LOOSE_PUBLISHED
from .whatsapp_menu_state import WhatsAppMenuState
from .whatsapp_menu_vm import (
    EMPTY_MENU,
    KIND_BUTTONS,
    KIND_TEXT,
    REQUIRED,
    SAVE_NEEDS_FIX,
    SAVE_NEEDS_NEW_STEP,
    UNDO_LABEL,
    UNDONE,
    UNDONE_ON_MAP,
    KeywordForm,
    validate_form,
)
from .whatsapp_state import WhatsAppState

STEP_4 = {"flujo": "menu", "paso": "4", "objeto": MENU_ID}
MAP = {"flujo": "mapa", "paso": "1", "objeto": MENU_ID}
EDITOR = {"flujo": "mapa", "paso": "2", "objeto": MENU_ID}


@pytest.fixture
def address(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    params: dict[str, Any] = {}
    monkeypatch.setenv(MENU_MAP_SWITCH, "view")
    monkeypatch.setattr(WhatsAppMenuState, "_flow_params", lambda self: dict(params))
    return params


@pytest.fixture
def state(address: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> WhatsAppMenuState:
    return _state(monkeypatch)


@pytest.fixture
def visit(state: WhatsAppMenuState, monkeypatch: pytest.MonkeyPatch) -> Callable[..., None]:
    """The page's own `enter_history`, with what was on screen when the visit began."""

    async def get_state(self: WhatsAppState, cls: type) -> object:
        if cls is WhatsAppMenuState:
            return state
        return SimpleNamespace(session_tenant_id="t-1", follow_address=lambda *_: None)

    monkeypatch.setattr(WhatsAppState, "get_state", get_state)
    page = WhatsAppState()
    page.history_ack, page.active_tab = "doc:1", "menu"

    def enter(opening: int | str = "", document: str = "doc") -> None:
        lease = {"visit": f"{document}:2", "href": "", "opening": str(opening)}
        asyncio.run(WhatsAppState.enter_history.fn(page, lease))  # type: ignore[attr-defined]
        assert not state.flow_ready

    return enter


def _go(address: dict[str, Any], params: dict[str, Any]) -> None:
    address.clear()
    address.update(params)


def _ids(state: WhatsAppMenuState) -> list[str]:
    return [n.node_id for n in state.nodes]


async def _never(self: WhatsAppMenuState, step_id: str) -> bool:
    return False


def _remove(state: WhatsAppMenuState, step_id: str, warned: bool = False) -> Any:
    return asyncio.run(WhatsAppMenuState.map_remove.fn(state, step_id, warned))


def _seen(state: WhatsAppMenuState) -> dict[str, dict[str, Any]]:
    return {**state.map_texts, **state.map_patch}


def test_looking_changes_nothing_of_the_menu(state: WhatsAppMenuState) -> None:
    before = state._form(), list(state.versions), state.menu, dict(state._valid_payload)
    state.open_map()
    ids = _ids(state)
    assert state.map_shown and {s["id"] for s in state.map_picture["steps"]} == set(ids)
    state.map_select(ids[2])
    state.map_edit(ids[1])
    state.set_map_panel("preview")
    state.map_entry(next(k for k in state.map_texts if k.startswith("entry:")))
    state.leave_map()
    assert (state._form(), list(state.versions), state.menu, dict(state._valid_payload)) == before
    assert not state.dirty and not state.can_undo


def test_choosing_another_step_does_not_change_the_one_being_edited(
    state: WhatsAppMenuState,
) -> None:
    state.open_map()
    ids = _ids(state)
    state.map_edit(ids[1])
    state.map_select(ids[2])
    assert (state.map_selected, state.map_editing, state.selected_node) == (ids[2], ids[1], 1)
    state.set_node_field("body", "Otro texto")
    assert state.nodes[1].body == "Otro texto"
    state.leave_map()
    assert state.dirty and state.nodes[1].body == "Otro texto"


@pytest.mark.parametrize("sent", ["", "inventado", "entry:fallback:x", None, 3, ["a"]])
def test_an_invented_id_does_nothing(state: WhatsAppMenuState, sent: Any) -> None:
    state.open_map()
    before = state.map_selected, state.map_editing, state.selected_node
    if sent != "":  # the background of the map: no step
        state.map_select(sent)
    assert state.map_edit(sent) is None
    assert state.map_entry(sent) is None
    assert (state.map_selected, state.map_editing, state.selected_node) == before


def test_turned_off_with_the_map_open_a_list_to_choose_from_takes_its_place(
    state: WhatsAppMenuState, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name, argument in (("map_edit", 1), ("set_map_panel", "edit"), ("set_node_field", None)):
        monkeypatch.setenv(MENU_MAP_SWITCH, "view")
        state.open_map()
        second = _ids(state)[1]
        assert not state.map_plain and state.map_picture
        monkeypatch.setenv(MENU_MAP_SWITCH, "off")
        if name == "set_node_field":
            state.set_node_field("body", "Sigue la edición")
        else:
            getattr(state, name)(second if argument == 1 else argument)
        assert state.map_shown and state.map_plain and not state.map_on
        assert state.map_picture == {} and state.map_texts == {}
        state._leave_page()
    assert state.nodes[state.selected_node].body == "Sigue la edición" and state.dirty


@pytest.mark.parametrize("why", ["off", "server", "browser"])
def test_without_the_drawing_everything_is_still_edited(
    state: WhatsAppMenuState, monkeypatch: pytest.MonkeyPatch, why: str
) -> None:
    monkeypatch.setattr(WhatsAppMenuState, "_was_published", _never)
    if why == "off":
        monkeypatch.setenv(MENU_MAP_SWITCH, "off")
    elif why == "server":
        monkeypatch.setattr(map_module, "map_draft", lambda *a, **k: 1 / 0)
    state.open_map()
    if why == "browser":
        state.map_failed()
    assert state.map_shown and state.map_plain and state.map_line[0]
    ids = _ids(state)
    assert [c.node_id for c in state.map_choices] == [f"step:{i}" for i in ids]
    assert [c.node_id for c in state.map_entry_choices] == [f"entry:{k}" for k in ENTRY_TITLES]
    assert STEP_TITLE_ID in str(state.map_choose(f"step:{ids[1]}"))
    assert state.map_chosen == f"step:{ids[1]}" and _seen_step(state)[1:] == (ids[1], "edit")
    state.set_node_field("body", "")
    assert state.map_choices[1].label.endswith(" · Revisar")
    assert "completa «" in state.map_line[0] and "del mapa" not in state.map_line[0]
    state.undo_change(0)
    assert CHOOSE_ID in str(state.map_close_step()) and state.map_chosen == ""
    state.map_choose("entry:command")
    assert (state.map_entry_kind, state.map_panel) == ("command", "edit")
    state.add_entry_row("commands")
    assert state.map_entry_choices[3].label == "Comandos · Revisar"
    assert "«Comandos»" in state.map_line[0] and "del mapa" not in state.map_line[0]
    state.undo_change(0)
    assert state.add_node(KIND_TEXT) is FOCUS_STEP_TEXT
    added = _ids(state)[-1]
    assert state.map_chosen == f"step:{added}"
    assert not state.map_choices[-1].label.endswith(" · Revisar")  # just added
    state.step_field_left("body")
    assert state.map_choices[-1].label.endswith(" · Revisar")  # its text is empty
    state.set_node_field("body", "Abrimos a las 9")
    assert state.map_choices[-1].label.endswith(f" · {LOOSE_SHORT}")
    said = str(_remove(state, added))
    assert UNDO_LABEL in said and _ids(state) == ids and state.map_panel == ""
    state.undo_change(0)
    assert _ids(state) == [*ids, added]
    state.map_open_preview()
    assert state.map_panel == "preview"
    for sent in ("", "step:inventado", "entry:inventado", "otro", None):
        assert state.map_choose(sent) is None and state.map_panel == "preview"


def test_the_drawing_the_server_could_not_make_is_tried_again(
    state: WhatsAppMenuState, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert state.map_retry() is None  # nothing failed
    with monkeypatch.context() as patch:
        patch.setattr(map_module, "map_draft", lambda *a, **k: 1 / 0)
        state.open_map()
        assert MAP_STILL_FAILED in str(state.map_retry()) and state.map_undrawn
    assert MAP_BACK in str(state.map_retry()[0])
    assert not state.map_plain and state.map_picture["steps"]


def test_a_question_before_removing_is_asked_in_the_panel_of_a_phone(
    state: WhatsAppMenuState,
) -> None:
    state.open_map(True)
    ids = _ids(state)
    state.map_edit(ids[1])
    assert KEEP_STEP_ID in str(_remove(state, ids[1]))  # it was in a published version
    assert state.map_asks_remove == LOOSE_PUBLISHED and _ids(state) == ids
    assert REMOVE_STEP_ID in str(state.map_keep()) and state.map_asks_remove == ""
    assert _remove(state, ids[1], True) is None and _ids(state) == ids  # no question, no yes
    _remove(state, ids[1])
    state.map_edit(ids[2])
    state.map_edit(ids[1])
    assert state.map_asks_remove == ""  # another step was opened: it is not asked again
    _remove(state, ids[1])
    toast, focus = _remove(state, ids[1], True)
    first = state._change_notice
    assert UNDO_LABEL in str(toast) and first in str(toast) and focus is FOCUS_MAP
    assert ids[1] not in _ids(state) and state.map_panel == "" and state.map_said == {}

    # One notice at a time, each closed by its name: one that is not of a change stays.
    old, undone = state.undo_change()
    second = state._change_notice
    assert f'"dismiss"]("{first}")' in str(old)
    assert second != first and second in str(undone) and "dismiss" not in str(undone)


def test_a_step_just_added_says_what_it_lacks_when_a_field_is_left(
    state: WhatsAppMenuState,
) -> None:
    state.open_map()
    state.add_node(KIND_BUTTONS)
    node = lambda: state.nodes[state.selected_node]  # noqa: E731
    count = state.error_count
    assert count > 0 and not state.can_save  # it does not save nor publish all the same
    assert state.publish_block_reason == SAVE_NEEDS_NEW_STEP
    assert not node().has_issue and state.issues_text == "" and state.map_line[1] != "error"
    state.step_field_left("title")
    assert not node().errors
    state.step_field_left("body")
    assert node().errors == {"body": REQUIRED} and state.error_count == count
    state.add_option()
    state.set_option_field(0, "label", "")
    assert not node().options[0].errors
    state.step_option_left(0, "label")
    assert node().options[0].errors["label"] == REQUIRED
    assert "«" in state.map_line[0] and state.map_line[1] == "error"


@pytest.mark.parametrize("how", ["close", "other", "entry", "preview", "leave"])
def test_leaving_a_step_just_added_says_all_it_lacks(state: WhatsAppMenuState, how: str) -> None:
    state.open_map()
    first = _ids(state)[0]
    state.add_node(KIND_TEXT)
    assert not state.nodes[-1].errors
    {
        "close": state.map_close_step,
        "other": lambda: state.map_edit(first),
        "entry": lambda: state.map_choose("entry:command"),
        "preview": state.map_open_preview,
        "leave": state.leave_map,
    }[how]()
    assert state.nodes[-1].errors == {"body": REQUIRED}
    assert state.issues_text and state.map_line[1] == "error"
    assert state.publish_block_reason == SAVE_NEEDS_FIX


def test_the_keyword_tapped_is_the_row_marked(state: WhatsAppMenuState) -> None:
    state.open_map()
    first = _ids(state)[0]
    state._apply(replace(state._form(), keywords=[KeywordForm(w, first) for w in "abc"]))
    key = next(k for k in state.map_texts if k.startswith("entry:keyword"))
    assert f"{WAY_ROW_ID}2" in str(state.map_entry(key, 2)) and state.map_entry_row == 2
    state.map_entry(key, 7)
    assert state.map_entry_row == 0
    state.map_close_step()
    assert state.map_entry_row == -1


def test_leaving_the_map_focuses_the_title_of_the_guided_step(state: WhatsAppMenuState) -> None:
    state.open_map()
    gone, focus = state.leave_map()
    assert "q-menu-guided-panel" in str(focus) and not state.map_shown
    assert "q-menu-guided-panel" not in str(gone)
    assert state.leave_map() is None


def test_the_only_step_is_not_removed(state: WhatsAppMenuState) -> None:
    state.open_map(True)
    state.nodes = state.nodes[:1]
    only = _ids(state)
    assert "al menos un paso" in str(_remove(state, only[0])) and _ids(state) == only


def test_what_was_typed_goes_with_its_step_when_another_one_is_opened_at_once(
    state: WhatsAppMenuState,
) -> None:
    """On a phone: «‹ Mapa» and another step, with the last text still on its way."""
    state.open_map(True)
    ids = _ids(state)
    state.map_edit(ids[1])
    state.set_node_field("body", "Escrito al final")
    state.map_close_step()
    state.map_edit(ids[2])
    assert [n.body for n in state.nodes].count("Escrito al final") == 1
    assert state.nodes[1].body == "Escrito al final" and state.selected.node_id == ids[2]


def test_closed_it_computes_nothing_and_open_it_sends_only_what_changed(
    state: WhatsAppMenuState, monkeypatch: pytest.MonkeyPatch
) -> None:
    drawn: list[int] = []
    draft, picture = map_module.map_draft, map_module.map_picture
    monkeypatch.setattr(map_module, "map_draft", lambda *a, **k: pytest.fail("computed closed"))
    state.set_node_field("body", "Cerrado")
    assert state.map_picture == {} and state.map_texts == {} and state.map_patch == {}

    monkeypatch.setattr(map_module, "map_draft", draft)
    monkeypatch.setattr(map_module, "map_picture", lambda *a: drawn.append(1) or picture(*a))
    state.open_map()
    step = _ids(state)[0]
    state.map_edit(step)
    sent = state.map_picture, state.map_texts
    state.set_node_field("body", "Hola, vecina")
    assert (state.map_picture, state.map_texts) == sent and drawn == [1]
    assert list(state.map_patch) == [step]
    assert "Hola, vecina" in _seen(state)[step]["text"]

    state.add_node(KIND_TEXT)  # another step: another picture, open in the editor
    assert drawn == [1, 1] and state.map_patch == {}
    assert state.map_editing == state.map_selected == _ids(state)[-1]
    state.undo_change()
    assert drawn == [1, 1, 1] and state.map_editing == ""
    assert {s["id"] for s in state.map_picture["steps"]} == set(_ids(state))


def test_another_version_redraws_and_mounts_again(
    state: WhatsAppMenuState, address: dict[str, Any]
) -> None:
    state.open_map()
    _go(address, MAP)
    state.map_edit(_ids(state)[1])
    key = state.map_key
    state._show_detail(_detail([_version(V2, 2), _version(V1, 1)]), load_form=True)
    assert state.map_shown and state.map_key > key
    assert state.map_selected == state.map_editing == ""
    assert state.map_picture["steps"]


def test_back_goes_from_the_editor_to_the_map_and_to_step_4(
    state: WhatsAppMenuState, address: dict[str, Any]
) -> None:
    state.guided_step = 4
    _go(address, STEP_4)
    state.open_map()
    _go(address, MAP)
    state.map_edit(_ids(state)[1])
    _go(address, EDITOR)
    state.restore_flow()
    assert state.map_editing
    _go(address, MAP)
    state.restore_flow()
    assert state.map_shown and not state.map_editing
    _go(address, STEP_4)
    state.flow_ready = False  # `prepare_flow_address`, on every «atrás»
    state.restore_flow()
    assert not state.map_shown and state.guided_step == 4


def test_back_to_the_four_steps_keeps_the_unsaved_change(
    state: WhatsAppMenuState, address: dict[str, Any], visit: Callable[..., None]
) -> None:
    origin = {**STEP_4, "paso": "2"}
    _go(address, origin)
    state.open_map()
    _go(address, MAP)
    state.map_edit(_ids(state)[1])
    state.set_node_field("body", "Sin guardar")
    _go(address, origin)
    visit(state.flow_move)
    state.restore_flow()
    assert (state.guided_step, state.map_shown) == (2, False)
    assert state.dirty and state.nodes[1].body == "Sin guardar"
    state.open_map()
    state.restore_flow()  # the second one of the same «atrás», late
    assert state.map_shown


def test_a_late_pass_of_an_atras_does_not_close_the_map_just_opened(
    state: WhatsAppMenuState, address: dict[str, Any], visit: Callable[..., None]
) -> None:
    _go(address, STEP_4)
    state.open_map()
    left = state.flow_move
    visit(left)
    state.restore_flow()  # the «atrás», its first pass
    assert not state.map_shown
    state.open_map()
    for opening in (left, ""):  # its late pass began with the map it left, or none, on screen
        visit(opening)
        state.restore_flow()
        assert state.map_shown and state.flow_ready  # ready: its address gets written
    # A real «atrás» right after: nothing told the server that the map's address was reached.
    # The page's own load may restore first; the visit still closes it.
    state.flow_ready = False
    state.restore_flow()
    visit(state.flow_move)
    state.restore_flow()
    assert not state.map_shown


@pytest.mark.parametrize("landed", [True, False])
def test_the_map_opened_again_right_after_leaving_it_stays(
    state: WhatsAppMenuState, address: dict[str, Any], visit: Callable[..., None], landed: bool
) -> None:
    _go(address, STEP_4)
    state.open_map()
    _go(address, MAP)
    left = state.flow_move
    state.leave_map()  # «‹ Paso 4»: its script goes back in the history
    if landed:
        _go(address, STEP_4)
    state.open_map()  # «Más opciones», before any pass of that «atrás»
    _go(address, STEP_4)
    for opening in ("", left):
        visit(opening)
        state.restore_flow()
        assert state.map_shown and state.flow_ready
    _go(address, MAP)
    state.leave_map()  # and «‹ Paso 4» still leaves it
    _go(address, STEP_4)
    visit()
    state.restore_flow()
    assert not state.map_shown and state.guided_step == 4


@pytest.mark.parametrize("params", [{}, {**STEP_4, "paso": "1"}, {"flujo": "formulario"}])
def test_another_address_is_not_a_late_pass(
    state: WhatsAppMenuState, address: dict[str, Any], params: dict[str, Any]
) -> None:
    _go(address, STEP_4)
    state.open_map()
    _go(address, params)
    state.flow_ready = False
    state.restore_flow()
    assert state.map_shown == (params.get("flujo") == "formulario")  # it waits behind the form
    assert not (state.map_shown and state.flow_ready)


def test_a_reload_at_the_address_before_the_map_closes_it(
    state: WhatsAppMenuState, address: dict[str, Any], visit: Callable[..., None]
) -> None:
    _go(address, STEP_4)
    state.open_map()
    visit(document="other")
    state.restore_flow()
    assert not state.map_shown


Move = Callable[[WhatsAppMenuState], Any]
ADVANCED: Move = lambda s: s.open_map()  # noqa: E731
NEXT: Move = lambda s: s.guided_next()  # noqa: E731
BACK: Move = lambda s: s.guided_back()  # noqa: E731
LINK: Move = lambda s: s.guided_go(1)  # noqa: E731


def _at(state: WhatsAppMenuState) -> tuple[int, bool]:
    return state.guided_step, state.map_shown


@pytest.mark.parametrize("lowered", [True, False])
@pytest.mark.parametrize(
    ("landing", "moves"),
    [
        ("4", [ADVANCED]),
        ("4", [ADVANCED, lambda s: s.leave_map()]),
        ("4", [BACK]),
        ("4", [LINK]),
        ("2", [NEXT]),
        ("2", [NEXT, NEXT, ADVANCED]),
        ("", [NEXT]),
        ("", [ADVANCED]),
    ],
)
def test_a_late_pass_does_not_undo_what_a_button_did(
    state: WhatsAppMenuState,
    address: dict[str, Any],
    visit: Callable[..., None],
    landing: str,
    moves: list[Move],
    lowered: bool,
) -> None:
    lands = {**STEP_4, "paso": landing} if landing else {}
    _go(address, lands)
    left = state.flow_move
    visit(left)
    state.restore_flow()  # the «atrás», its first pass
    state.set_guided_greeting("Sin guardar")
    for count, move in enumerate(moves):
        if count:  # the address follows the buttons, the late pass does not
            _go(address, {**STEP_4, "paso": str(state.guided_step)})
        move(state)
    there = _at(state)
    ready = state.flow_ready or state._map_leaving  # «‹ Paso 4» waits for this very pass
    _go(address, lands)
    for opening in (left, ""):
        if lowered:
            visit(opening)
        state.restore_flow()
        assert (_at(state), state.flow_ready) == (there, ready)
    assert state.dirty and state.guided.greeting == "Sin guardar"
    # A real «atrás» right after, to where the buttons were pressed.
    if state.guided_step != 1 and landing == "2":
        visit(state.flow_move)
        state.restore_flow()
        assert _at(state) == (2, False)


@pytest.mark.parametrize("known", [MAP, EDITOR], ids=["landed", "not-landed"])
def test_a_late_pass_does_not_close_the_step_opened_right_after_the_map(
    state: WhatsAppMenuState,
    address: dict[str, Any],
    visit: Callable[..., None],
    known: dict[str, Any],
) -> None:
    _go(address, STEP_4)
    state.open_map(True)
    ids = _ids(state)
    _go(address, MAP)
    visit(state.flow_move)
    state.restore_flow()
    state.map_edit(ids[1])
    _go(address, EDITOR)
    state.map_close_step()  # «‹ Mapa»: the page goes back by itself
    left = state.flow_move
    _go(address, MAP)
    visit(left)
    state.restore_flow()  # that «atrás», its first pass
    _go(address, known)  # tapped with the address at the map, or before the server knew
    state.map_edit(ids[2])
    _go(address, MAP)
    for opening in (left, ""):
        state.flow_ready = False
        visit(opening)
        state.restore_flow()
        assert state.map_editing == ids[2] and state.flow_ready
    # A real «atrás» from the new editor still closes it.
    visit(state.flow_move)
    state.restore_flow()
    assert state.map_shown and not state.map_editing


def test_the_address_between_two_atras_does_not_reopen_the_map(
    state: WhatsAppMenuState,
    address: dict[str, Any],
    visit: Callable[..., None],
) -> None:
    """«Cerrar panel» and at once «Listo, ir a publicar»: the panel's «atrás», then the map's."""
    state.guided_go(4)
    _go(address, STEP_4)
    state.open_map()
    _go(address, MAP)
    state.map_edit(_ids(state)[1])
    _go(address, EDITOR)
    state.map_close_step()
    state.publish_from_map()
    _go(address, MAP)
    for _ in range(2):  # the panel's, read twice
        state.flow_ready = False
        state.restore_flow()
        assert (state.map_shown, state.guided_step, state.flow_ready) == (False, 4, False)
    _go(address, STEP_4)
    visit("")
    state.restore_flow()
    assert (state.map_shown, state.guided_step, state.flow_ready) == (False, 4, True)
    _go(address, MAP)  # the browser's «adelante» still opens it, and so does a reload
    state.restore_flow()
    assert state.map_shown


@pytest.mark.parametrize("passes", [1, 2])
@pytest.mark.parametrize("over", ["", "formulario"], ids=["plain", "order-form"])
def test_a_late_pass_does_not_reopen_the_step_just_closed(
    state: WhatsAppMenuState,
    address: dict[str, Any],
    visit: Callable[..., None],
    over: str,
    passes: int,
) -> None:
    state.open_map(True)
    ids = _ids(state)
    _go(address, MAP)
    state.map_edit(ids[1])
    _go(address, EDITOR)
    if over:  # the order form, over the editor, then closed: its «atrás» comes back here
        _go(address, {"flujo": over})
        state.restore_flow()
        _go(address, EDITOR)
    state.map_close_step()
    for _ in range(passes):
        state.flow_ready = False
        visit()
        state.restore_flow()
        assert state.map_shown and not state.map_editing and state.flow_ready
    # «adelante», once the «atrás» has landed, reopens it.
    _go(address, MAP)
    visit(state.flow_move)
    state.restore_flow()
    _go(address, EDITOR)
    visit()
    state.restore_flow()
    assert state.map_editing == ids[1]


def test_another_step_opened_right_after_closing_one_stays(
    state: WhatsAppMenuState, address: dict[str, Any], visit: Callable[..., None]
) -> None:
    state.open_map(True)
    ids = _ids(state)
    _go(address, MAP)
    visit(state.flow_move)
    state.restore_flow()
    state.map_edit(ids[1])
    _go(address, EDITOR)
    state.map_close_step()
    state.map_edit(ids[2])  # before the «atrás» of the close has landed
    for params in (MAP, EDITOR):
        _go(address, params)
        state.flow_ready = False
        visit()
        state.restore_flow()
        assert state.map_editing == ids[2] and state.flow_ready


def test_a_phone_opens_on_the_start_and_a_computer_with_nothing_chosen(
    state: WhatsAppMenuState, address: dict[str, Any]
) -> None:
    _go(address, STEP_4)
    state.open_map(False)
    assert state.map_selected == ""
    state.map_width(True)  # turned, or read after a reload
    assert state.map_selected == state.start_node != ""
    state.leave_map()
    state.map_selected = state.node_ids[1]
    _go(address, STEP_4)
    state.open_map(True)
    assert state.map_selected == state.node_ids[1]  # the one it was left on


def test_publish_goes_to_step_4_from_wherever_the_map_was_opened(
    state: WhatsAppMenuState, address: dict[str, Any], visit: Callable[..., None]
) -> None:
    for phone in (False, True):
        for step in (4, 2):
            _go(address, {**STEP_4, "paso": str(step)})
            state.guided_step = step
            state.open_map(phone)
            assert state.map_from_step == step
            _go(address, MAP)
            state.publish_from_map()
            assert _at(state) == (4, False)
            _go(address, STEP_4)
            visit()
            state.restore_flow()
            assert _at(state) == (4, False)


@pytest.mark.parametrize("known", [MAP, EDITOR], ids=["landed", "not-landed"])
def test_a_late_pass_does_not_reopen_the_map_left_to_publish(
    state: WhatsAppMenuState,
    address: dict[str, Any],
    visit: Callable[..., None],
    known: dict[str, Any],
) -> None:
    """«‹ Mapa» and at once «Listo, ir a publicar»."""
    _go(address, {**STEP_4, "paso": "1"})
    state.guided_step = 1
    state.open_map(True)
    _go(address, MAP)
    visit(state.flow_move)
    state.restore_flow()
    state.map_edit(_ids(state)[1])
    _go(address, EDITOR)
    state.map_close_step()
    left = state.flow_move
    _go(address, known)
    state.publish_from_map()
    _go(address, MAP)
    for opening in (left, ""):
        state.flow_ready = False
        visit(opening)
        state.restore_flow()
        assert _at(state) == (4, False) and state.flow_ready
    # A real «atrás» from step 4 does open it.
    visit(state.flow_move)
    state.restore_flow()
    assert state.map_shown


@pytest.mark.parametrize("how", ["reload", "forward", "page", "menu", "number"])
def test_what_a_button_did_does_not_outlive_it(
    state: WhatsAppMenuState, address: dict[str, Any], visit: Callable[..., None], how: str
) -> None:
    state.guided_step = 4
    _go(address, STEP_4)
    state.open_map()
    if how == "forward":
        _go(address, MAP)
        visit()
        state.restore_flow()
        assert state.map_shown
        _go(address, STEP_4)
    elif how == "page":
        state._leave_page()
    elif how == "number":
        state._reset_number_scoped()
    elif how == "menu":
        state.menu = replace(state.menu, menu_id=str(uuid4()))
        state._load_definition(None)
    visit(document="other" if how == "reload" else "doc")
    state.flow_ready = state.flow_ready and how != "menu"  # that «atrás» finds the map open
    event = state.restore_flow()
    if how == "menu":
        assert event is not None and "open_menu" in str(event)
    elif how != "number":
        assert _at(state) == (4, False)
    assert not state._just_moved


def test_leaving_the_page_closes_the_map(state: WhatsAppMenuState) -> None:
    state.open_map()
    state._leave_page()
    assert not state.map_shown and state.map_texts == {}


def test_leaving_for_the_four_steps_closes_the_map(state: WhatsAppMenuState) -> None:
    state.open_map()
    state._close_map()  # the end of the AI proposal and of «Usar mi formulario»
    assert not state.map_shown and state.map_texts == {}
    state.open_map()
    assert state.map_shown and state.map_texts


def test_a_failure_keeps_the_draft_and_the_step_open(
    state: WhatsAppMenuState, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    state.open_map()
    state.map_edit(_ids(state)[0])
    monkeypatch.setattr(map_module, "map_draft", lambda *a, **k: 1 / 0)
    with caplog.at_level(logging.INFO, logger=map_module.__name__):
        state.set_node_field("body", "Texto privado")
    assert state.map_shown and state.map_plain and state.map_panel == "edit"
    assert state.nodes[0].body == "Texto privado" and state.dirty
    assert f"whatsapp_menu_map_failed tenant={TENANT} where=server" in caplog.text
    assert "Texto privado" not in caplog.text


def test_the_browser_can_fail_and_recover(state: WhatsAppMenuState) -> None:
    state.open_map()
    state.map_failed()
    assert state.map_broken and state.map_plain and state.map_shown
    second = _ids(state)[1]
    state.map_choose(f"step:{second}")
    state.map_ready()
    assert not state.map_plain and state.map_selected == state.map_editing == second
    assert state.map_choices == []


def test_after_a_lost_session_the_map_leaves_to_the_four_steps(
    state: WhatsAppMenuState, address: dict[str, Any]
) -> None:
    _go(address, MAP)
    state.restore_flow()  # nothing remembered: neither the step nor its address
    assert state.map_shown and not state._map_from and state.map_from_step == 0
    state.leave_map()
    assert _at(state) == (1, False)
    _go(address, STEP_4)
    for _ in range(2):  # one «atrás» restores twice
        state.flow_ready = False
        state.restore_flow()
        assert _at(state) == (4, False) and state.flow_ready


def test_a_close_without_atras_does_not_change_a_later_one(
    state: WhatsAppMenuState, address: dict[str, Any]
) -> None:
    _go(address, MAP)
    state.restore_flow()
    state.leave_map()  # opened by its address: no «atrás» follows
    state.open_map()
    _go(address, STEP_4)
    state.flow_ready = False
    state.restore_flow()
    assert _at(state) == (4, False)


def test_the_logs_carry_the_business_and_no_words(
    state: WhatsAppMenuState, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.INFO, logger=map_module.__name__):
        state.open_map()
        state.map_edit(_ids(state)[1])
    assert [r.getMessage() for r in caplog.records] == [
        f"whatsapp_menu_map_open tenant={TENANT} step=1 device=computer mode=view",
        f"whatsapp_menu_map_step_open tenant={TENANT}",
    ]


# -- on a phone (m-25434831) -------------------------------------------------------------


def _seen_step(state: WhatsAppMenuState) -> tuple[str, str, str]:
    return state.map_selected, state.map_editing, state.map_panel


def test_a_phone_opens_in_one_column(
    state: WhatsAppMenuState, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.INFO, logger=map_module.__name__):
        state.open_map(True)
    assert state.map_shown and state.map_picture["direction"] == "TB"
    assert caplog.records[0].getMessage().endswith("device=phone mode=view")


def test_turning_the_phone_keeps_the_draft_the_step_and_the_address(
    state: WhatsAppMenuState,
) -> None:
    state.open_map(False)
    ids = _ids(state)
    state.map_edit(ids[1])
    state.set_node_field("body", "Sin guardar")
    form, opening = state._form(), state.flow_move
    for phone in (True, False, True):
        state.map_width(phone)
        assert state.map_picture["direction"] == ("TB" if phone else "LR")
        assert _seen_step(state) == (ids[1], ids[1], "edit")
        assert (state._form(), state.flow_move, state.dirty) == (form, opening, True)
    assert state.map_texts[ids[1]]["text"] == "Sin guardar" and state.map_patch == {}
    for sent in (None, "1", 1):
        state.map_width(sent)
    assert state.map_picture["direction"] == "TB"


def test_the_background_takes_the_choice_off_and_back_to_the_map_keeps_it(
    state: WhatsAppMenuState,
) -> None:
    state.open_map(True)
    ids = _ids(state)
    state.map_select(ids[2])
    state.map_select("")
    assert state.map_selected == ""
    opened = state.map_edit(ids[2])
    assert STEP_TITLE_ID in str(opened)
    assert state.map_step_name and _seen_step(state) == (ids[2], ids[2], "edit")
    assert state.map_close_step() is FOCUS_MAP
    assert _seen_step(state) == (ids[2], "", "") and state.map_shown
    assert state.map_close_step() is None and state.map_step_name == ""


@pytest.mark.parametrize("phone", [False, True])
def test_a_way_in_opens_the_panel_with_those_of_its_kind(
    state: WhatsAppMenuState, phone: bool
) -> None:
    state.open_map(phone)
    ids, move = _ids(state), state.flow_move
    kinds = {key.split(":")[1] for key in state.map_texts if key.startswith("entry:")}
    assert kinds == set(ENTRY_TITLES)  # each kind has a place, also the ones with none yet
    state.map_edit(ids[1])
    for kind, title in ENTRY_TITLES.items():
        key = next(k for k in state.map_texts if k.startswith(f"entry:{kind}:"))
        assert STEP_TITLE_ID in str(state.map_entry(key))
        assert (state.map_entry_kind, state.map_step_name) == (kind, title)
        assert _seen_step(state) == ("", "", "edit") and state.map_shown
    assert state.flow_move == move + 1  # the panel was open: no more history
    state.map_edit(ids[2])
    assert state.map_entry_kind == "" and _seen_step(state) == (ids[2], ids[2], "edit")


def test_an_empty_way_in_takes_its_first_one_and_gives_it_back(state: WhatsAppMenuState) -> None:
    state.open_map()
    for index in reversed(range(len(state.keywords))):
        state.remove_entry_row("keywords", index)
    empty = "entry:keyword:"
    assert state.map_texts[empty]["empty"] and state.map_texts[empty]["broken"] == ""
    state.map_entry(empty)
    first = _ids(state)[0]
    state.add_entry_row("keywords")
    assert _seen(state)[empty]["title"] == "Palabras clave"  # a row with no word yet
    state.set_entry_row("keywords", 0, "word", "catálogo")
    state.set_entry_row("keywords", 0, "node", first)
    assert empty not in state.map_texts and f"{empty}{first}" in state.map_texts
    assert state.map_entry_kind == "keyword" and state.map_panel == "edit"
    while state.can_undo and state.keywords:
        state.undo_change()
    assert _seen(state)[empty]["empty"]


def test_the_preview_keeps_what_was_being_edited(state: WhatsAppMenuState) -> None:
    state.open_map()
    ids = _ids(state)
    assert state.map_panel == "" and state.set_map_panel("edit") is None  # closed by default
    state.map_open_preview()
    assert state.map_panel == "preview"
    assert STEP_TITLE_ID in str(state.set_map_panel("edit"))  # nothing yet: the chosen step
    assert _seen_step(state) == (ids[0], ids[0], "edit")
    state.map_entry(next(k for k in state.map_texts if k.startswith("entry:command")))
    state.set_map_panel("preview")
    state.set_map_panel("edit")
    assert state.map_entry_kind == "command" and state.map_editing == ""


def test_closing_the_panel_gives_the_focus_to_what_opened_it(state: WhatsAppMenuState) -> None:
    state.open_map()
    state.map_open_preview()
    state.set_map_panel("edit")
    assert OPEN_PREVIEW_ID in str(state.map_close_step())
    state.map_open_preview()
    state.map_edit(_ids(state)[1])
    assert state.map_close_step() is FOCUS_MAP


@pytest.mark.parametrize("way", ["preview", "entry", "step"])
def test_forward_opens_again_what_the_panel_had(state: WhatsAppMenuState, way: str) -> None:
    state.open_map()
    ids = _ids(state)
    if way == "preview":
        state.map_open_preview()
    else:
        state.map_entry(next(k for k in state.map_texts if k.startswith("entry:start")))
    opened = state.map_panel, state.map_entry_kind
    state._restore_map(1)
    assert state.map_panel == state.map_entry_kind == ""
    if way == "step":  # chosen since
        state.map_select(ids[2])
        opened = "edit", ""
    state._restore_map(2)
    assert (state.map_panel, state.map_entry_kind) == opened
    assert state.map_editing == (ids[2] if way == "step" else "")


def test_the_button_of_the_fixed_line_opens_the_first_thing_it_names(
    state: WhatsAppMenuState,
) -> None:
    state.open_map()
    assert state.map_fix == ["", "", ""] and state.map_to_fix() is None
    state.add_entry_row("commands")
    assert state.map_fix == ["", "command", "Completar comandos"]
    assert "«Comandos», al inicio del mapa" in state.map_line[0]
    state.map_to_fix()
    assert (state.map_panel, state.map_entry_kind, state.map_entry_key) == ("edit", "command", "")
    # The line names the steps first, and so does the button.
    second = _ids(state)[1]
    state.selected_node = 1
    state.set_node_field("title", "Horario de atención en los días festivos")
    state.set_node_field("body", "")
    assert state.map_line[0].startswith("Para guardar, completa «Horario de atención en los días")
    step, kind, name = state.map_fix
    assert (step, kind) == (second, "")
    assert name.startswith("Completar «Horario de") and name.endswith("…»") and len(name) <= 36
    state.map_to_fix()
    assert (state.map_editing, state.map_entry_kind) == (second, "")


def test_the_way_in_tapped_is_followed(state: WhatsAppMenuState) -> None:
    """Its row comes into view and only it is marked, though its step or its place change."""
    state.open_map()
    ids = _ids(state)
    while state.keywords:
        state.remove_entry_row("keywords", 0)
    for word, step in (("uno", 0), ("dos", 1), ("tres", 1), ("cuatro", 2)):
        state.add_entry_row("keywords")
        last = len(state.keywords) - 1
        state.set_entry_row("keywords", last, "word", word)
        state.set_entry_row("keywords", last, "node", ids[step])
    key = "entry:keyword:{}".format
    assert "whatsapp-menu-way-3" in str(state.map_entry(key(ids[2])))
    assert state.map_entry_key == key(ids[2])
    state.remove_entry_row("keywords", 0)
    assert state.map_entry_key == key(ids[2]) and state._entry_at[0] == 2
    state.undo_change()
    assert state.map_entry_key == key(ids[2]) and state._entry_at[0] == 3
    state.set_entry_row("keywords", 3, "node", ids[0])
    assert state.map_entry_key == key(ids[0]), "it leads to another step"
    state.set_entry_row("keywords", 3, "word", "")
    assert state.map_entry_key == ""  # not on the map while it has no word
    state.set_entry_row("keywords", 3, "word", "cinco")
    assert state.map_entry_key == key(ids[0])
    assert "whatsapp-menu-way-1" in str(state.map_entry(key(ids[1])))  # two words, one place
    state.remove_entry_row("keywords", 1)
    assert (state.map_entry_kind, state.map_entry_key) == ("keyword", "")
    state.set_entry_row("keywords", 1, "word", "dos")
    state.add_entry_row("keywords")
    state.set_entry_row("keywords", 3, "word", "dos")
    state.set_entry_row("keywords", 3, "node", state.keywords[1].node)
    state.map_entry(key(state.keywords[1].node))
    assert state._entry_at[0] == 1
    state.remove_entry_row("keywords", 1)
    assert state._entry_at[0] == -1, "another row that says the same is not it"
    state.map_edit(ids[0])
    assert state.map_entry_key == ""


@pytest.mark.parametrize("way", ["preview", "entry", "step"])
def test_another_version_comes_with_the_panel_closed(state: WhatsAppMenuState, way: str) -> None:
    """The address may still be the one of the panel: it is not opened again."""
    state.open_map()
    if way == "preview":
        state.map_open_preview()
    elif way == "entry":
        state.map_entry(next(k for k in state.map_texts if k.startswith("entry:start")))
    else:
        state.map_edit(_ids(state)[1])
    state._load_definition(validate_form(state._form()).definition)
    state._restore_map(2)
    assert (state.map_panel, state.map_editing, state.map_entry_kind) == ("", "", "")


def test_without_a_menu_there_is_no_map(state: WhatsAppMenuState) -> None:
    assert state.map_line == [LINE_NOTHING_LIVE, "info"]
    state.menu = EMPTY_MENU
    assert state.open_map() is None and not state.map_shown


# -- where each step was put (m-25434838) ------------------------------------------------


@pytest.fixture
def store(state: WhatsAppMenuState, monkeypatch: pytest.MonkeyPatch) -> MemoryMenuRepository:
    """The open menu, in a repository of its own, and a session to write it with."""
    repo, tenant, phone = MemoryMenuRepository(), uuid4(), uuid4()
    menu = repo.create_menu(tenant_id=tenant, phone_number_row_id=phone, name="Menú", brand_id=None)
    state.menu = replace(state.menu, menu_id=str(menu.id))
    state._scope = {"tenant_id": str(tenant), "phone_row_id": str(phone)}

    async def session(self: WhatsAppMenuState) -> tuple[str, UUID, str]:
        return str(tenant), tenant, "duena@example.com"

    monkeypatch.setattr(WhatsAppMenuState, "_session", session)
    monkeypatch.setattr(provider, "default_repository", lambda: repo)
    repo.stored = lambda: repo.step_positions(tenant_id=tenant, menu_id=menu.id)
    state.open_map()
    return repo


def _move(state: WhatsAppMenuState, moves: Any, turn: Any = 1, menu: str | None = None) -> Any:
    menu = state.menu.menu_id if menu is None else menu
    return asyncio.run(WhatsAppMenuState.map_move.fn(state, moves, turn, menu))


def _tidy(state: WhatsAppMenuState, turn: Any = 1, menu: str | None = None) -> Any:
    menu = state.menu.menu_id if menu is None else menu
    return asyncio.run(WhatsAppMenuState.map_tidy.fn(state, turn, menu))


def _untidy(state: WhatsAppMenuState, serial: int) -> Any:
    return asyncio.run(WhatsAppMenuState.map_untidy.fn(state, serial))


def test_moving_steps_never_touches_the_menu(
    state: WhatsAppMenuState, store: MemoryMenuRepository
) -> None:
    before = state._form(), list(state.versions), state.menu, dict(state._valid_payload)
    drawn, texts = state.map_picture, state.map_texts
    first, second, *_ = _ids(state)
    assert _move(state, {first: [300, 60], second: [600, 90], "ya-no-existe": [1, 1]}) is None
    assert store.stored() == {first: (300, 60), second: (600, 90)}  # one send, both steps
    assert state.map_moves == {
        "at": {first: [300, 60], second: [600, 90]},
        "answered": 1,
        "menu": state.menu.menu_id,
    }
    _move(state, {first: [320, 60]}, 2)
    assert store.stored() == {first: (320, 60), second: (600, 90)}
    assert _tidy(state) is not None and UNTIDIED in str(_untidy(state, 1))
    assert (state._form(), list(state.versions), state.menu, dict(state._valid_payload)) == before
    assert not state.dirty and not state.can_undo
    assert (state.map_picture, state.map_texts) == (drawn, texts)  # the layout did not run again


@pytest.mark.parametrize(
    "moves",
    [
        {"first": [1.5, 2]},
        {"first": [True, 2]},
        {"first": [1]},
        {"first": [200_000, 1]},
        ["a"],
        None,
    ],
)
def test_a_refused_move_goes_back_and_says_so(
    state: WhatsAppMenuState, store: MemoryMenuRepository, moves: Any
) -> None:
    first = _ids(state)[0]
    _move(state, {first: [300, 60]})
    sent = {first: moves["first"]} if isinstance(moves, dict) else moves
    assert ORDER_FAILED in str(_move(state, sent, 2))
    assert state.map_moves["at"] == {first: [300, 60]} and state.map_moves["answered"] == 2
    assert store.stored() == {first: (300, 60)}


def test_a_move_is_refused_for_another_menu_with_the_switch_off_or_without_a_database(
    state: WhatsAppMenuState, store: MemoryMenuRepository, monkeypatch: pytest.MonkeyPatch
) -> None:
    first = _ids(state)[0]
    move = {first: [300, 60]}
    assert ORDER_FAILED in str(_move(state, move, 1, str(uuid4())))
    monkeypatch.setenv(MENU_MAP_SWITCH, "off")
    assert ORDER_FAILED in str(_move(state, move, 2))
    assert ORDER_FAILED in str(_tidy(state, 3)) and state.map_moves["answered"] == 3
    monkeypatch.setenv(MENU_MAP_SWITCH, "view")

    def broken(**_: Any) -> None:
        raise SQLAlchemyError("down")

    monkeypatch.setattr(store, "save_step_positions", broken)
    assert ORDER_FAILED in str(_move(state, move, 4))
    assert store.stored() == {} and state.map_moves["at"] == {}
    assert state.map_moves["answered"] == 4
    state._scope = {**state._scope, "phone_row_id": str(uuid4())}  # not this number's menu
    assert ORDER_FAILED in str(_move(state, move, 5))


def test_a_session_that_was_lost_answers_the_move_and_says_it_was_not_stored(
    state: WhatsAppMenuState, store: MemoryMenuRepository
) -> None:
    first, menu = _ids(state)[0], state.menu.menu_id
    _move(state, {first: [300, 60]})
    state._reset_number_scoped()
    state.menu = EMPTY_MENU
    assert ORDER_FAILED in str(_move(state, {first: [500, 60]}, 2, menu))
    # The number is what makes the browser forget the move.
    assert state.map_moves == {"at": {}, "answered": 2, "menu": ""}
    assert ORDER_FAILED in str(_tidy(state, 3)) and state.map_moves["answered"] == 3
    state._map_tidied = (1, menu, {first: (1, 1)})
    said = str(_untidy(state, 1))  # no menu to write to: nothing to try again
    assert UNTIDY_GONE in said and UNDO_LABEL not in said
    assert store.stored() == {first: (300, 60)}


def test_a_move_is_stored_when_the_map_was_closed_behind_it(
    state: WhatsAppMenuState, store: MemoryMenuRepository
) -> None:
    first = _ids(state)[0]
    state.leave_map()
    assert _move(state, {first: [300, 60]}) is None and store.stored() == {first: (300, 60)}


def test_only_a_stored_move_is_counted(
    state: WhatsAppMenuState, store: MemoryMenuRepository, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[str] = []
    monkeypatch.setattr(WhatsAppMenuState, "_log_map", lambda _s, event, _d="": seen.append(event))
    assert _move(state, {"ya-no-existe": [1, 1]}) is None  # removed meanwhile: not a failure
    assert seen == []
    _move(state, {_ids(state)[0]: [300, 60]}, 2)
    assert seen == ["map_step_moved"]


def test_order_automatically_and_its_undo(
    state: WhatsAppMenuState, store: MemoryMenuRepository
) -> None:
    first, second, *_ = _ids(state)
    _move(state, {first: [300, 60], second: [600, 90]})
    toast = str(_tidy(state))
    assert TIDIED in toast and UNDO_LABEL in toast
    assert store.stored() == {} and state.map_moves["at"] == {}
    assert state.map_moves["answered"] == 1
    _move(state, {first: [900, 60]}, 2)
    assert _untidy(state, 7) is None and store.stored() == {first: (900, 60)}  # an old toast
    _untidy(state, 1)
    assert store.stored() == {first: (900, 60), second: (600, 90)}  # moved since: it stays
    assert state.map_moves["at"] == {first: [900, 60], second: [600, 90]}
    _tidy(state)
    assert _untidy(state, 1) is None and store.stored() == {}
    _tidy(state)
    assert UNDO_LABEL not in str(_tidy(state))  # nothing was forgotten


def test_undo_shows_the_place_another_tab_chose_meanwhile(
    state: WhatsAppMenuState, store: MemoryMenuRepository
) -> None:
    first, second, *_ = _ids(state)
    _move(state, {first: [300, 60], second: [600, 90]})
    _tidy(state, 2)
    tenant, _scope, menu = asyncio.run(state._map_store())
    store.save_step_positions(
        tenant_id=tenant, menu_id=menu, positions={first: (900, 60)}, step_ids={first}
    )
    assert _untidy(state, 1) is None
    assert store.stored() == {first: (900, 60), second: (600, 90)}
    assert state.map_moves["at"] == {first: [900, 60], second: [600, 90]}


def test_tidying_another_menu_than_the_one_on_screen_is_refused(
    state: WhatsAppMenuState, store: MemoryMenuRepository
) -> None:
    first = _ids(state)[0]
    _move(state, {first: [300, 60]})
    assert ORDER_FAILED in str(_tidy(state, 2, str(uuid4())))
    assert store.stored() == {first: (300, 60)} and state.map_moves["answered"] == 2


def test_a_failed_untidy_can_be_tried_again(
    state: WhatsAppMenuState, store: MemoryMenuRepository, monkeypatch: pytest.MonkeyPatch
) -> None:
    first = _ids(state)[0]
    _move(state, {first: [300, 60]})
    _tidy(state, 2)

    def broken(**_: Any) -> None:
        raise SQLAlchemyError("down")

    with monkeypatch.context() as patch:
        patch.setattr(store, "restore_step_positions", broken)
        said = str(_untidy(state, 1))
    assert UNTIDY_FAILED in said and UNDO_LABEL in said and "map_untidy" in said
    assert UNTIDIED in str(_untidy(state, 1))
    assert store.stored() == {first: (300, 60)}


def test_a_toast_from_before_a_reset_restores_nothing(
    state: WhatsAppMenuState, store: MemoryMenuRepository
) -> None:
    first, menu, scope = _ids(state)[0], state.menu, state._scope
    nodes = list(state.nodes)
    _move(state, {first: [300, 60]})
    _tidy(state, 2)
    state._reset_number_scoped()
    state.menu, state._scope, state.nodes, state.advanced_open = menu, scope, nodes, True
    _move(state, {first: [500, 60]}, 3)
    _tidy(state, 4)
    assert _untidy(state, 1) is None and store.stored() == {}
    assert UNTIDIED in str(_untidy(state, 2)) and store.stored() == {first: (500, 60)}


def test_undoing_the_menu_warns_about_the_map_only_with_moved_steps(
    state: WhatsAppMenuState, store: MemoryMenuRepository
) -> None:
    def undone() -> str:
        _remove(state, _ids(state)[-1])
        return str(state.undo_change(0))

    assert UNDONE in undone()
    _move(state, {_ids(state)[0]: [300, 60]})
    assert UNDONE_ON_MAP in undone()
    state.map_failed()  # nothing drawn: nothing to say of it
    assert UNDONE in undone()


def test_a_menu_read_before_a_move_does_not_take_it_back(
    state: WhatsAppMenuState, store: MemoryMenuRepository
) -> None:
    first = _ids(state)[0]
    old = replace(_detail([_version(V1, 1)]), summary=state.menu, positions={first: (1, 1)})
    _move(state, {first: [300, 60]})
    state._show_detail(replace(old, read_at=state._map_written - 1), load_form=True)
    assert state._map_places == {first: (300, 60)}
    state._show_detail(replace(old, read_at=state._map_written + 1), load_form=True)
    assert state._map_places == {first: (1, 1)}
    another = replace(state.menu, menu_id=str(uuid4()))
    state._show_detail(replace(old, summary=another, positions={}), load_form=True)
    assert state._map_places == {}


def test_undo_with_another_menu_open_gives_the_places_back_to_their_menu(
    state: WhatsAppMenuState, store: MemoryMenuRepository
) -> None:
    first = _ids(state)[0]
    _move(state, {first: [300, 60]})
    _tidy(state)
    state.menu = replace(state.menu, menu_id=str(uuid4()))
    state._map_places = {}
    state._send_places()
    _untidy(state, 1)
    assert store.stored() == {first: (300, 60)} and state.map_moves["at"] == {}


def test_the_places_come_with_the_menu_and_without_them_it_still_opens(
    state: WhatsAppMenuState, store: MemoryMenuRepository, monkeypatch: pytest.MonkeyPatch
) -> None:
    first = _ids(state)[0]
    _move(state, {first: [300, 60]})
    tenant, scope, menu = asyncio.run(state._map_store())
    assert provider.menu_detail(tenant, scope, menu).positions == {first: (300, 60)}
    detail = provider.menu_detail(tenant, scope, menu)
    detail = replace(_detail([_version(V1, 1)]), positions=detail.positions, read_at=detail.read_at)
    state._map_places = {}
    state._show_detail(detail, load_form=False)  # a save: what is on screen is newer
    assert state._map_places == {}
    state._show_detail(detail, load_form=True)
    state.open_map()
    assert state.map_moves["at"] == {first: [300, 60]}
    state._reset_number_scoped()
    assert state._map_places == {} and state.map_moves == {}

    def broken(**_: Any) -> None:
        raise SQLAlchemyError("down")

    monkeypatch.setattr(store, "step_positions", broken)
    assert provider.menu_detail(tenant, scope, menu).positions == {}
    monkeypatch.setenv(MENU_MAP_SWITCH, "off")
    monkeypatch.setattr(store, "step_positions", lambda **_: pytest.fail("read with it off"))
    assert provider.menu_detail(tenant, scope, menu).positions == {}
