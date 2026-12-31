"""m-25434833: the menu map is on for every business by default; `QUALIFY_MENU_MAP_TENANTS`
restricts it and `QUALIFY_MENU_MAP` turns it off."""

from __future__ import annotations

import asyncio
import logging
from typing import Any
from uuid import UUID, uuid4

import pytest
from qualify_api.menu_proposals import MENU_MAP_AI_SWITCH
from qualify_api.whatsapp.menus import MemoryMenuRepository

from . import menu_map_vm as vm
from . import whatsapp_menu_map_state as map_module
from . import whatsapp_menu_provider as provider
from .test_whatsapp_menu_guided import MENU_ID, TENANT, V1, _detail, _state, _version
from .whatsapp_menu_map_state import MAP_OFF, ORDER_FAILED, ORIGIN_GUIDED, ORIGIN_LIST
from .whatsapp_menu_state import WhatsAppMenuState
from .whatsapp_menu_vm import KIND_TEXT

#: The business of the team, listed; `TENANT` is another one.
OURS = UUID("11111111-2222-4333-8444-555555555555")
_OTHER = UUID("99999999-8888-4777-a666-555555555555")


@pytest.fixture(autouse=True)
def _edit(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(vm.MENU_MAP_SWITCH, "edit")
    monkeypatch.setenv(MENU_MAP_AI_SWITCH, "on")
    monkeypatch.setattr(vm, "_warned_lists", set())


@pytest.mark.parametrize(
    ("listed", "mode"),
    [
        (str(OURS), "edit"),
        (f"  {str(OURS).upper()} ", "edit"),
        (f"{_OTHER}, {OURS},", "edit"),
        ("all", "edit"),
        (" ALL ", "edit"),
        (str(_OTHER), "off"),
        (None, "edit"),
        ("", "edit"),
        ("  ", "edit"),
        (",", "off"),
        ("bianki", "off"),
        (f"{OURS},nope", "off"),
        (f"all,{OURS}", "off"),
        (f"{OURS};{_OTHER}", "off"),
    ],
)
def test_a_list_restricts_the_map_to_its_businesses(
    monkeypatch: pytest.MonkeyPatch, listed: str | None, mode: str
) -> None:
    monkeypatch.delenv(vm.MENU_MAP_TENANTS)
    if listed is not None:
        monkeypatch.setenv(vm.MENU_MAP_TENANTS, listed)
    assert vm.menu_map_mode(OURS) == vm.menu_map_mode(str(OURS)) == mode


@pytest.mark.parametrize("business", [None, "", "t-1", "all"])
def test_without_a_business_it_is_off_even_for_all(business: Any) -> None:
    assert vm.menu_map_mode(business) == "off"


@pytest.mark.parametrize("switch", ["off", "on"])
def test_the_list_alone_turns_nothing_on(monkeypatch: pytest.MonkeyPatch, switch: str) -> None:
    monkeypatch.setenv(vm.MENU_MAP_SWITCH, switch)
    assert vm.menu_map_mode(OURS) == "off"


@pytest.mark.parametrize("value", [None, "", "  "])
def test_with_no_switches_every_business_gets_the_map_to_view(
    monkeypatch: pytest.MonkeyPatch, value: str | None
) -> None:
    for name in (vm.MENU_MAP_SWITCH, vm.MENU_MAP_TENANTS):
        monkeypatch.delenv(name)
        if value is not None:
            monkeypatch.setenv(name, value)
    assert vm.menu_map_mode(OURS) == vm.menu_map_mode(TENANT) == "view"
    assert vm.menu_map_mode(None) == "off"


@pytest.mark.parametrize("listed", [None, "", "all", str(OURS)])
@pytest.mark.parametrize("switch", ["off", " OFF ", "on", "vista"])
def test_off_or_an_unknown_mode_beats_any_list(
    monkeypatch: pytest.MonkeyPatch, switch: str, listed: str | None
) -> None:
    monkeypatch.setenv(vm.MENU_MAP_SWITCH, switch)
    monkeypatch.delenv(vm.MENU_MAP_TENANTS)
    if listed is not None:
        monkeypatch.setenv(vm.MENU_MAP_TENANTS, listed)
    assert vm.menu_map_mode(OURS) == "off"


def test_the_default_map_neither_edits_nor_offers_the_ai(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(vm.MENU_MAP_SWITCH)
    monkeypatch.delenv(vm.MENU_MAP_TENANTS)  # the AI switch is on: the mode alone withholds it
    state = _state(monkeypatch)
    _business(monkeypatch, state, TENANT)
    state.advanced_open = True
    state.open_map(ORIGIN_LIST)
    assert state.map_shown and state.map_on
    assert not (state.map_edits or state.map_ai_on)


@pytest.mark.parametrize("event", ["map_edit", "map_entry", "set_map_panel"])
def test_a_map_turned_off_while_open_closes_and_says_so(
    monkeypatch: pytest.MonkeyPatch, event: str
) -> None:
    state = _state(monkeypatch)
    _business(monkeypatch, state, TENANT)
    state.advanced_open = True
    state.open_map(ORIGIN_LIST)
    state.set_node_field("body", "Sigue la edición")
    before = state._form()
    argument = {
        "map_edit": state.nodes[1].node_id,
        "map_entry": next(key for key in state.map_texts if key.startswith("entry:")),
        "set_map_panel": "step",
    }[event]
    assert state.map_shown and state.map_on and state.map_edits and state.map_ai_on

    monkeypatch.setenv(vm.MENU_MAP_SWITCH, "off")
    said = getattr(state, event)(argument)
    assert MAP_OFF in str(said)
    _off(state)
    assert state._form() == before and state.dirty
    assert getattr(state, event)(argument) is None  # closed: nothing more to say


def test_an_invalid_list_is_warned_once_and_without_its_value(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.WARNING, logger=vm.__name__):
        for bad in ("secreto-1", "secreto-1", "secreto-2", "secreto-1"):
            monkeypatch.setenv(vm.MENU_MAP_TENANTS, bad)
            assert vm.menu_map_mode(OURS) == "off"
    assert len(caplog.records) == 2 and "secreto" not in caplog.text


def _business(monkeypatch: pytest.MonkeyPatch, state: WhatsAppMenuState, tenant: UUID) -> None:
    """The session and the loaded number are of `tenant`."""

    async def session(self: object) -> tuple[str, UUID, str]:
        return str(tenant), tenant, "duena@example.com"

    monkeypatch.setattr(WhatsAppMenuState, "_session", session)
    state._scope = {**state._scope, "tenant_id": str(tenant)}


def _off(state: WhatsAppMenuState) -> None:
    assert not (state.map_open or state.map_on or state.map_edits or state.map_ai_on)
    assert not state.map_shown and state.map_picture == {} and state.map_texts == {}
    assert state.map_editing == ""


def _run(name: str, state: WhatsAppMenuState, *args: Any) -> Any:
    return asyncio.run(getattr(WhatsAppMenuState, name).fn(state, *args))


def test_another_business_gets_no_map_by_any_event(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(vm.MENU_MAP_TENANTS, str(OURS))
    address: dict[str, Any] = {}
    monkeypatch.setattr(WhatsAppMenuState, "_flow_params", lambda self: dict(address))
    monkeypatch.setattr(map_module, "map_draft", lambda *a, **k: pytest.fail("computed"))
    for name in ("save_step_positions", "clear_step_positions", "restore_step_positions"):
        monkeypatch.setattr(map_module, name, lambda *a, **k: pytest.fail("stored"))
    state = _state(monkeypatch)  # `TENANT`: not listed
    state.advanced_open = state._map_remembered = True
    before = state._form()
    first, second = (n.node_id for n in state.nodes[:2])

    assert state.open_map(ORIGIN_LIST) is None
    assert state.open_map(ORIGIN_GUIDED) is None
    assert state.show_steps_as("map") is None
    state.set_advanced(False)
    state.set_advanced(True)  # the remembered view was the map
    address.update({"flujo": "mapa", "paso": "2", "objeto": MENU_ID})  # by its address
    state.restore_flow()
    assert not state.flow_ready
    address.clear()
    state.map_width(False)
    state.map_select(second)
    assert state.map_edit(first) is None
    assert state.map_entry("entry:start:x") is None
    assert state.set_map_panel("step") is None
    exit_id = "next"
    state.map_connect(first, exit_id, second)
    state.map_disconnect(first, exit_id)
    state.map_start(second)
    assert state.map_add(KIND_TEXT, first, exit_id) is None
    assert _run("map_remove", state, second, True) is None
    assert ORDER_FAILED in str(_run("map_move", state, {first: [1, 1]}, 1, MENU_ID))
    assert ORDER_FAILED in str(_run("map_tidy", state, 2, MENU_ID))
    state._map_tidied = (1, MENU_ID, {first: (1, 1)})
    _run("map_untidy", state, 1)
    state.map_undo(0)
    state.set_ask_text("Agrega un horario")

    async def ask() -> list[Any]:
        return [event async for event in WhatsAppMenuState.ask_change.fn(state)]

    assert asyncio.run(ask()) == [] and not state.ask_busy
    assert state._form() == before
    _off(state)


def test_the_listed_business_has_it_and_another_one_never_inherits_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(vm.MENU_MAP_TENANTS, str(OURS))
    state = _state(monkeypatch)
    _business(monkeypatch, state, OURS)
    state.advanced_open = True
    state.open_map(ORIGIN_LIST)
    state.map_edit(state.nodes[1].node_id)
    assert state.map_shown and state.map_on and state.map_edits and state.map_ai_on

    state._reset_number_scoped()  # another number is loading: no business yet
    _off(state)
    assert state._map_mode() == "off"

    _business(monkeypatch, state, TENANT)
    state.menu = state.menu.__class__(**{**state.menu.__dict__, "menu_id": MENU_ID})
    state._show_detail(_detail([_version(V1, 1)]), load_form=True)
    state.advanced_open = True
    assert state.open_map(ORIGIN_LIST) is None
    _off(state)


def test_an_open_map_closes_when_the_business_is_not_listed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(vm.MENU_MAP_TENANTS, str(OURS))
    state = _state(monkeypatch)
    _business(monkeypatch, state, OURS)
    state.advanced_open = True
    state.open_map(ORIGIN_LIST)
    _business(monkeypatch, state, TENANT)
    state.set_node_field("body", "Sigue la edición")
    _off(state)
    assert state.dirty


def test_a_new_state_has_no_map() -> None:
    state = WhatsAppMenuState()  # before a number is chosen, after logout or a switch
    assert state._scope == {} and state._map_mode() == "off" and not state.map_on


def test_the_places_of_the_steps_are_not_read_for_another_business(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repo = MemoryMenuRepository()
    monkeypatch.setattr(repo, "step_positions", lambda **_: {"a": (1, 2)})
    monkeypatch.setenv(vm.MENU_MAP_TENANTS, str(OURS))
    menu_id = uuid4()
    assert provider._positions(repo, OURS, menu_id) == {"a": (1, 2)}
    assert provider._positions(repo, TENANT, menu_id) == {}
