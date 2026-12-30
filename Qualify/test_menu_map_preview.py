"""m-25434837: where the test conversation is, on the map, without a browser: which step or note is
pointed at, when it stops being true, and what is heard. The engine's own cases, one for each kind
of step, are in packages/api/tests/test_whatsapp_menu_place.py."""

# ruff: noqa: F811 — the fixtures are imported by name
from __future__ import annotations

from typing import Any

import pytest
from qualify_api.whatsapp.menus import MemoryMenuRepository
from qualify_api.whatsapp.menus.schema import MenuDefinition
from qualify_api.whatsapp.payments import PaymentOption

from .menu_map_vm import MENU_MAP_SWITCH
from .test_menu_map_ask import TEXT, _answer, _ask, ai  # noqa: F401 — fixtures
from .test_whatsapp_menu_guided import V1, V2, _detail, _version
from .test_whatsapp_menu_map import _seen, address, state, store  # noqa: F401 — fixtures
from .whatsapp_menu_map_state import ORIGIN_GUIDED, ORIGIN_LIST
from .whatsapp_menu_place_state import SHOW_PREVIEW, place_said
from .whatsapp_menu_state import WhatsAppMenuState
from .whatsapp_menu_vm import PREVIEW_PAUSED, definition_to_form
from .whatsapp_order_form_vm import ASKED_BEFORE_PERSON
from .whatsapp_tab_menu import PREVIEW_STALE, SEE_ON_MAP, _preview_card, back_from_map

CASH = PaymentOption(id="m1", name="Efectivo", currency="", instructions="En el local")


def _menu() -> MenuDefinition:
    options = [
        {"id": "o_horario", "label": "Horario", "next": "horario"},
        {"id": "o_resumen", "label": "Mi pedido", "next": "resumen"},
        {"id": "o_form", "label": "Formulario", "next": "form"},
    ]
    summary = {"confirm_next": "direccion", "add_more_next": "inicio", "cancel_next": "horario"}
    ask = {"field": "nombre", "validation": "text", "next": "persona"}
    return MenuDefinition.model_validate(
        {
            "start_node": "inicio",
            "entry": {"keywords": {"hola": "inicio", "horario": "horario", "asesor": "persona"}},
            "nodes": {
                "inicio": {"kind": "buttons", "body": "¿Qué quieres?", "options": options},
                "horario": {"kind": "text", "body": "Abrimos a las 8."},
                "resumen": {"kind": "order_summary", "body": "Total: {total}", **summary},
                "direccion": {"kind": "collect", "prompt": "¿Cómo te llamas?", **ask},
                "persona": {"kind": "handoff", "message": "Te atienden ya.", "reason": "x"},
                "form": {"kind": "flow", "body": "Pide aquí", "cta": "Pedir"},
            },
        }
    )


@pytest.fixture(params=["view", "edit"])
def chat(
    request: pytest.FixtureRequest, state: WhatsAppMenuState, monkeypatch: pytest.MonkeyPatch
) -> WhatsAppMenuState:
    """Beside the map, on a computer, with nothing said yet."""
    monkeypatch.setenv(MENU_MAP_SWITCH, request.param)
    state._payment_options, state.payments_offered = [CASH], 1
    state._apply(definition_to_form(_menu()), edited=False)
    state._restart_preview()
    state.open_map(ORIGIN_LIST, False)
    return state


def _say(state: WhatsAppMenuState, text: str) -> tuple[str, bool]:
    state.set_preview_text(text)
    state.preview_send()
    return _at(state)


def _at(state: WhatsAppMenuState) -> tuple[str, bool]:
    place = state.map_place
    return (place["step"], place["payment"]) if place else ("", False)


def _edit(state: WhatsAppMenuState, text: str = "Abrimos a las 9.") -> None:
    state.selected_node = state._step_index("horario")
    state.set_node_field("body", text)


def test_each_answer_points_at_its_step_and_chooses_none(chat: WhatsAppMenuState) -> None:
    chosen = chat.map_selected
    assert chat.map_place == {} and not chat.has_map_place
    told = []
    for words, step in [
        ("hola", "inicio"),
        ("Horario", "horario"),  # a final step
        ("asesor", "persona"),  # a keyword, from anywhere
    ]:
        assert _say(chat, words) == (step, False)
        told.append(chat.map_place["turn"])
    assert told == [told[0], told[0] + 1, told[0] + 2]
    assert chat.map_selected == chosen and not chat.map_editing and not chat.dirty
    # A chat with a person has no more answers: nothing moves.
    assert _say(chat, "hola") == ("persona", False)
    assert chat.map_place["turn"] == told[-1]


def test_a_form_stays_at_its_step(chat: WhatsAppMenuState) -> None:
    _say(chat, "hola")
    chat.preview_choose("button_reply", "o_form", "Formulario")
    assert _at(chat) == ("form", False)
    assert not chat.preview_order


def test_the_payment_question_points_at_its_note(chat: WhatsAppMenuState) -> None:
    chat._preview_thread = {
        "node_id": "direccion",
        "context": {"order": [{"id": "p1", "title": "Arepa", "quantity": 1, "price": "5000"}]},
        "paused": False,
        "attempts": 0,
    }
    chat._preview_thread["context"]["order_confirmed"] = True
    assert _say(chat, "Ana") == ("direccion", True)
    assert _seen(chat)["direccion"]["pays"] == ASKED_BEFORE_PERSON
    assert chat.preview_said == f"Vas por aquí: «¿Cómo te llamas?». {ASKED_BEFORE_PERSON}"
    assert "pays" not in _seen(chat)["persona"]  # its own note is about something else
    assert _say(chat, "Efectivo") == ("persona", False)


def test_a_changed_menu_has_no_place_until_it_is_undone(chat: WhatsAppMenuState) -> None:
    _say(chat, "hola")
    turn = chat.map_place["turn"]
    _edit(chat)
    assert chat.preview_stale and chat.map_place == {} and chat.preview_said == ""
    assert PREVIEW_STALE == "Cambiaste el menú. Reinicia para probar los cambios."
    assert _say(chat, "horario") == ("", False)  # the old menu goes on; nothing is pointed at
    assert chat.preview_said == ""
    chat.undo_change()
    # The same menu again: the place is true, and it is no new answer.
    assert _at(chat) == ("horario", False) and chat.map_place["turn"] == turn
    assert chat.preview_said == ""


def test_restarting_takes_it_off(chat: WhatsAppMenuState) -> None:
    _say(chat, "hola")
    _edit(chat)
    chat.restart_preview()
    assert chat.map_place == {} and not chat._preview_place and not chat.preview_stale
    chat.undo_change()
    assert chat.map_place == {}
    chat.restart_preview()
    assert _say(chat, "hola") == ("inicio", False)
    chat.restart_preview()
    assert chat.map_place == {} and chat.preview_said == ""


def test_another_version_and_no_menu_take_it_off(chat: WhatsAppMenuState) -> None:
    _say(chat, "hola")
    chat._show_detail(_detail([_version(V2, 2), _version(V1, 1)]), load_form=True)
    assert chat.map_place == {}
    _say(chat, "hola")
    assert chat.has_map_place
    chat._clear_open_menu()
    assert chat.map_place == {}


def test_a_change_of_the_ai_is_a_change(
    state: WhatsAppMenuState, store: MemoryMenuRepository, ai: Any, monkeypatch: Any
) -> None:
    monkeypatch.setenv(MENU_MAP_SWITCH, "edit")
    state.open_map(ORIGIN_LIST, False)
    _say(state, "hola")
    assert state.has_map_place
    turn, ai.answer = state.map_place["turn"], _answer(*TEXT)
    _ask(state)
    assert state.preview_stale and state.map_place == {}
    state.undo_ask()
    assert state.map_place["turn"] == turn  # not told again


def test_one_voice_tells_each_answer(chat: WhatsAppMenuState) -> None:
    _say(chat, "hola")
    assert chat.preview_said == place_said("¿Qué quieres?") == "Vas por aquí: «¿Qué quieres?»."
    key = chat.preview_turn
    _say(chat, "hola")
    assert chat.preview_turn == key + 1  # the key of its line: the same words are news
    _say(chat, "asesor")
    assert chat.preview_said == f"Vas por aquí: «Pasar a una persona». {PREVIEW_PAUSED}"
    # The editor took the column of the preview: coming back says nothing.
    chat.map_edit("horario")
    assert chat.preview_said == "" and chat.has_map_place


def test_with_the_map_off_nothing_is_told(
    state: WhatsAppMenuState, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(MENU_MAP_SWITCH, "off")
    state._refresh_map(state._route(state._form()))
    _say(state, "hola")
    assert state.map_place == {} and not state.has_map_place and state.preview_said == ""
    state.see_on_map(True)
    assert not state.map_open and state.preview_messages


@pytest.mark.parametrize("guided", [True, False])
def test_on_a_phone_the_map_opens_there_and_goes_back(chat: Any, guided: bool) -> None:
    chat.leave_map(True)
    chat.advanced_open = not guided
    assert chat.see_on_map(True) is None and not chat.map_open  # nowhere yet
    _say(chat, "hola")
    assert chat.preview_said == ""  # in the list there is no map to tell of
    chat.see_on_map(True)
    assert chat.map_shown and chat.map_phone and chat.map_place["landing"] > 0
    assert chat.map_origin == (ORIGIN_GUIDED if guided else ORIGIN_LIST)
    assert chat.back_is_preview
    talked = list(chat.preview_messages)
    *_, last = chat.back_to_preview()
    assert last is SHOW_PREVIEW and not chat.map_shown
    assert chat.preview_messages == talked and chat.has_map_place
    chat.open_map(ORIGIN_LIST, True)  # the usual way: where it always opened
    assert chat.map_place["landing"] == 0 and not chat.back_is_preview


def test_the_preview_has_one_live_line_and_the_button_of_the_phone() -> None:
    card, back = str(_preview_card()), str(back_from_map())
    assert SEE_ON_MAP == "Ver en el mapa" and card.count(SEE_ON_MAP) == 1
    assert "preview_said" in card and card.count("q-order-live") == 1
    assert "Vista previa" in back
