"""m-25434829: the map view of the menu editor, on the server. It only looks: the draft is
changed by the list's own handlers, and every id that arrives is looked up in it."""

from __future__ import annotations

import logging
from typing import Any
from uuid import uuid4

import pytest

from . import whatsapp_menu_map_state as map_module
from .menu_map_vm import LINE_NOTHING_LIVE, MENU_MAP_SWITCH
from .test_whatsapp_menu_guided import MENU_ID, V1, V2, _detail, _state, _version
from .whatsapp_menu_map_state import MAP_FAILED, ORIGIN_GUIDED, ORIGIN_LIST
from .whatsapp_menu_state import WhatsAppMenuState
from .whatsapp_menu_vm import EMPTY_MENU, KIND_TEXT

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
    state = _state(monkeypatch)
    state._scope = {**state._scope, "tenant_id": "t-1"}
    state.advanced_open = True
    return state


def _go(address: dict[str, Any], params: dict[str, Any]) -> None:
    address.clear()
    address.update(params)


def _ids(state: WhatsAppMenuState) -> list[str]:
    return [n.node_id for n in state.nodes]


def _seen(state: WhatsAppMenuState) -> dict[str, dict[str, Any]]:
    return {**state.map_texts, **state.map_patch}


def test_looking_changes_nothing_of_the_menu(state: WhatsAppMenuState) -> None:
    before = state._form(), list(state.versions), state.menu, dict(state._valid_payload)
    state.open_map(ORIGIN_LIST)
    ids = _ids(state)
    assert state.map_shown and {s["id"] for s in state.map_picture["steps"]} == set(ids)
    state.map_select(ids[2])
    state.map_edit(ids[1])
    state.set_map_panel("preview")
    state.map_entry(next(k for k in state.map_texts if k.startswith("entry:")))
    state.leave_map(True)
    assert (state._form(), list(state.versions), state.menu, dict(state._valid_payload)) == before
    assert not state.dirty and not state.can_undo


def test_choosing_another_step_does_not_change_the_one_being_edited(
    state: WhatsAppMenuState,
) -> None:
    state.open_map(ORIGIN_LIST)
    ids = _ids(state)
    state.map_edit(ids[1])
    state.map_select(ids[2])
    assert (state.map_selected, state.map_editing, state.selected_node) == (ids[2], ids[1], 1)
    state.set_node_field("body", "Otro texto")
    assert state.nodes[1].body == "Otro texto"
    state.leave_map(True)
    assert state.selected_node == 2  # the list opens on the chosen one, with the draft intact
    assert state.dirty and state.nodes[1].body == "Otro texto"


@pytest.mark.parametrize("sent", ["", "inventado", "entry:fallback:x", None, 3, ["a"]])
def test_an_invented_id_does_nothing(state: WhatsAppMenuState, sent: Any) -> None:
    state.open_map(ORIGIN_LIST)
    before = state.map_selected, state.map_editing, state.selected_node
    state.map_select(sent)
    assert state.map_edit(sent) is None
    assert state.map_entry(sent) is None
    assert (state.map_selected, state.map_editing, state.selected_node) == before


def test_the_switch_is_read_again_by_every_event(
    state: WhatsAppMenuState, monkeypatch: pytest.MonkeyPatch
) -> None:
    state.open_map(ORIGIN_LIST)
    first, second, *_ = _ids(state)
    monkeypatch.setenv(MENU_MAP_SWITCH, "off")
    state.map_select(second)
    assert state.map_edit(second) is None
    assert state.set_map_panel("step") is None
    assert state.map_selected == first and not state.map_editing
    state.set_node_field("body", "Sigue la edición")  # the draft goes on; the map closes itself
    assert not state.map_open and not state.map_on and state.map_texts == {}
    assert state.open_map(ORIGIN_LIST) is None and not state.map_open


def test_closed_it_computes_nothing_and_open_it_sends_only_what_changed(
    state: WhatsAppMenuState, monkeypatch: pytest.MonkeyPatch
) -> None:
    drawn: list[int] = []
    draft, picture = map_module.map_draft, map_module.map_picture
    monkeypatch.setattr(map_module, "map_draft", lambda *a, **k: pytest.fail("computed closed"))
    state.set_node_field("body", "Cerrado")
    assert state.map_picture == {} and state.map_texts == {} and state.map_patch == {}

    monkeypatch.setattr(map_module, "map_draft", draft)
    monkeypatch.setattr(map_module, "map_picture", lambda s: drawn.append(1) or picture(s))
    state.open_map(ORIGIN_LIST)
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
    state.open_map(ORIGIN_LIST)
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
    state.advanced_open, state.guided_step = False, 4
    _go(address, STEP_4)
    state.open_map(ORIGIN_GUIDED)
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
    assert not state.map_open and not state.advanced_open and state.guided_step == 4
    state.set_advanced(True)
    assert not state.map_open  # opened from step 4: it is not the last view of «Pasos»


def test_back_to_the_list_keeps_the_unsaved_change(
    state: WhatsAppMenuState, address: dict[str, Any]
) -> None:
    origin = {**STEP_4, "paso": "2"}
    _go(address, origin)
    state.open_map(ORIGIN_LIST)
    _go(address, MAP)
    state.map_edit(_ids(state)[1])
    state.set_node_field("body", "Sin guardar")
    _go(address, origin)
    state.flow_ready = False
    state.restore_flow()
    assert state.advanced_open and not state.map_open
    assert state.dirty and state.nodes[1].body == "Sin guardar"
    state.open_map(ORIGIN_LIST)
    state.restore_flow()  # the second one of the same «atrás», late
    assert state.map_shown


def test_the_last_view_of_the_steps_is_remembered(
    state: WhatsAppMenuState, address: dict[str, Any]
) -> None:
    state.open_map(ORIGIN_LIST)
    state._leave_page()
    assert not state.map_open and state.map_texts == {}
    state.set_advanced(False)
    state.set_advanced(True)
    assert state.map_shown
    state.leave_map(True)
    state.set_advanced(False)
    state.set_advanced(True)
    assert not state.map_open


def test_leaving_for_the_four_steps_closes_the_map(state: WhatsAppMenuState) -> None:
    state.open_map(ORIGIN_LIST)
    state._leave_advanced()  # the end of the AI proposal and of «Usar mi formulario»
    assert not state.map_open and state.map_texts == {}
    state.set_advanced(True)
    assert state.map_shown and state.map_texts


def test_a_failure_shows_the_list_with_the_draft_and_says_so(
    state: WhatsAppMenuState, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    state.open_map(ORIGIN_LIST)
    monkeypatch.setattr(map_module, "map_draft", lambda *a, **k: 1 / 0)
    with caplog.at_level(logging.INFO, logger=map_module.__name__):
        state.set_node_field("body", "Texto privado")
    assert state.advanced_open and not state.map_open
    assert state.nodes[0].body == "Texto privado" and state.dirty
    assert state.banner == MAP_FAILED
    assert "whatsapp_menu_map_failed tenant=t-1 where=server" in caplog.text
    assert "Texto privado" not in caplog.text


def test_the_browser_can_fail_and_recover(state: WhatsAppMenuState) -> None:
    state.open_map(ORIGIN_LIST)
    state.map_failed()
    assert state.map_broken and state.map_shown  # its notice, and the list under it
    state.select_node(1)
    state.map_ready()
    assert not state.map_broken and state.map_selected == _ids(state)[1]


def test_a_recovered_map_has_no_other_step_open(
    state: WhatsAppMenuState, address: dict[str, Any]
) -> None:
    state.open_map(ORIGIN_LIST)
    state.map_edit(_ids(state)[1])
    state.map_failed()
    state.add_node(KIND_TEXT)
    assert state.map_editing == "" and state.selected_node == len(state.nodes) - 1
    _go(address, EDITOR)
    state.restore_flow()  # «adelante», with the list under the notice
    state.select_node(1)
    state.map_ready()
    assert (state.map_editing, state.map_selected) == ("", _ids(state)[1])
    state.map_edit(_ids(state)[2])
    assert state.selected_node == 2


@pytest.mark.parametrize("to_list", [True, False])
def test_after_a_lost_session_the_map_still_leaves_to_the_list(
    state: WhatsAppMenuState, address: dict[str, Any], to_list: bool
) -> None:
    state.advanced_open = False
    _go(address, MAP)
    state.restore_flow()  # nothing remembered: neither the origin nor its address
    assert state.map_shown and not state._map_from
    state.leave_map(to_list)
    _go(address, {**STEP_4, "paso": "1"})
    for _ in range(2):  # one «atrás» restores twice
        state.flow_ready = False
        state.restore_flow()
        assert state.advanced_open and not state.map_open
    _go(address, STEP_4)  # another address is not that one
    state.restore_flow()
    assert not state.advanced_open


def test_a_close_without_atras_does_not_change_a_later_one(
    state: WhatsAppMenuState, address: dict[str, Any]
) -> None:
    _go(address, MAP)
    state.restore_flow()
    state.leave_map(True)  # opened by its address: no «atrás» follows
    state.set_advanced(False)
    state.set_advanced(True)
    _go(address, STEP_4)
    state.restore_flow()
    assert not state.advanced_open


def test_the_logs_carry_the_business_and_no_words(
    state: WhatsAppMenuState, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.INFO, logger=map_module.__name__):
        state.set_advanced(True)
        state.open_map(ORIGIN_LIST)
        state.map_edit(_ids(state)[1])
    assert [r.getMessage() for r in caplog.records] == [
        "whatsapp_menu_advanced_open tenant=t-1",
        "whatsapp_menu_map_open tenant=t-1 origin=list device=computer",
        "whatsapp_menu_map_step_open tenant=t-1",
    ]
    assert state._map_used


def test_without_a_menu_there_is_no_map(state: WhatsAppMenuState) -> None:
    assert state.map_line == [LINE_NOTHING_LIVE, "info"]
    state.menu = EMPTY_MENU
    assert state.open_map(ORIGIN_LIST) is None and not state.map_open
    assert state.open_map(str(uuid4())) is None
