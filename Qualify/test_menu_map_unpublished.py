"""m-25434833: on the map, what customers do not see yet: the mark of each step and way in, and the
fixed line above. That it is seen in the browser is in `tests/e2e/test_menu_map_unpublished.py`."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

import pytest
from qualify_api.whatsapp.menus.examples import BIANKI_DEMO_MENU
from qualify_api.whatsapp.menus.schema import MenuDefinition

from . import whatsapp_menu_map_state as map_module
from .menu_map_vm import (
    LINE_NOT_SAVED,
    LINE_NOTHING_LIVE,
    LINE_OLDER_LIVE,
    LINE_SEEN,
    MENU_MAP_SWITCH,
    PAUSED_HELP,
    UNPUBLISHED,
)
from .test_whatsapp_menu_guided import MENU_ID, V1, V2, _detail, _state, _version
from .whatsapp_menu_provider import MenuDetail
from .whatsapp_menu_state import WhatsAppMenuState
from .whatsapp_menu_vm import (
    EMPTY_MENU,
    KIND_BUTTONS,
    KIND_PRODUCTS,
    KIND_TEXT,
    CommandForm,
    IceBreakerForm,
    KeywordForm,
    definition_to_form,
    form_to_payload,
)

LIVE_1 = LINE_OLDER_LIVE.format(n="1")


def _live(latest: MenuDefinition = BIANKI_DEMO_MENU, **summary: Any) -> MenuDetail:
    """Version 1 is the published one, and `latest` the version 2 in the editor."""
    detail = _detail([_version(V2, 2), _version(V1, 1, live=True)], published=True)
    payloads = detail.payloads | {V2: latest.model_dump(mode="json")}
    return replace(
        detail,
        latest=latest,
        payloads=payloads,
        summary=replace(detail.summary, **summary),
    )


@pytest.fixture
def state(monkeypatch: pytest.MonkeyPatch) -> WhatsAppMenuState:
    monkeypatch.setenv(MENU_MAP_SWITCH, "edit")
    monkeypatch.setattr(WhatsAppMenuState, "_flow_params", lambda self: {})
    state = _state(monkeypatch)
    state._show_detail(_live(), load_form=True)
    state.open_map()
    return state


def _marked(state: WhatsAppMenuState) -> set[str]:
    texts = state.map_texts | state.map_patch
    drawn = {n["id"] for key in ("steps", "entries") for n in state.map_picture[key]}
    return {key for key in drawn if texts[key].get("unpublished") == UNPUBLISHED}


def _first(state: WhatsAppMenuState, kind: str) -> int:
    return next(i for i, n in enumerate(state.nodes) if n.kind == kind)


def _write(state: WhatsAppMenuState, index: int, **change: Any) -> str:
    form = state._form()
    form.nodes[index] = replace(form.nodes[index], **change)
    state._apply(form)
    return form.nodes[index].node_id


def test_a_version_that_only_went_through_the_editor_marks_nothing(
    state: WhatsAppMenuState,
) -> None:
    assert _marked(state) == set() and state.map_line == [LINE_SEEN, "ok"]
    again = MenuDefinition.model_validate(state._valid_payload)
    state._show_detail(_live(again), load_form=True)
    state.open_map()
    assert _marked(state) == set() and state.map_line == [LINE_SEEN, "ok"]


def test_a_changed_step_is_marked_until_it_is_as_it_was(state: WhatsAppMenuState) -> None:
    index = _first(state, KIND_TEXT)
    body, shape = state.nodes[index].body, state.map_picture
    step = _write(state, index, body="Otro texto")
    assert _marked(state) == {step}
    assert state.map_line == [f"1 paso sin publicar. {LIVE_1} {LINE_NOT_SAVED}", "info"]
    _write(state, index, body=body)  # by hand: the draft still counts as touched
    assert state.dirty and _marked(state) == set()
    assert state.map_line == [LINE_SEEN, "ok"]  # and the line looks at what it says
    assert state.map_picture is shape or state.map_picture == shape


def test_an_option_and_the_undo(state: WhatsAppMenuState) -> None:
    index = _first(state, KIND_BUTTONS)
    options = list(state.nodes[index].options)
    options[0] = replace(options[0], label="Otro")
    step = _write(state, index, options=options)
    assert _marked(state) == {step}
    state.undo_change()
    assert _marked(state) == set()


def test_a_step_added_and_one_removed_are_counted(state: WhatsAppMenuState) -> None:
    form = state._form()
    gone = form.nodes[_first(state, KIND_TEXT)]
    form.nodes.remove(gone)
    state._apply(form)
    assert gone.node_id not in {s["id"] for s in state.map_picture["steps"]}
    assert state._map_diff.removed == {gone.node_id}
    form = state._form()
    form.nodes.append(replace(gone, node_id="nuevo"))
    state._apply(form)
    assert "nuevo" in _marked(state)
    assert state._map_diff.steps == 2


def test_with_something_to_fix_the_line_says_that_first(state: WhatsAppMenuState) -> None:
    step = _write(state, _first(state, KIND_TEXT), body="")
    assert state.map_line[1] == "error" and "sin publicar" not in state.map_line[0]
    assert _marked(state) == {step}


def test_moving_a_step_by_hand_is_no_change(state: WhatsAppMenuState) -> None:
    state._places_stored({state.nodes[0].node_id: (400, 90)})
    state._order_again()
    assert _marked(state) == set() and state.map_line == [LINE_SEEN, "ok"]


def test_each_way_in_has_its_own_mark(state: WhatsAppMenuState) -> None:
    def ways() -> set[str]:
        assert all(key.startswith("entry:") for key in _marked(state))
        return {key.split(":")[1] for key in _marked(state)}

    form = state._form()
    state._apply(replace(form, welcome="Otro saludo"))
    assert ways() == {"start"}
    assert state.map_line == [
        f"Tienes cambios sin publicar al inicio del mapa. {LIVE_1} {LINE_NOT_SAVED}",
        "info",
    ]
    state._apply(replace(form, keywords=[*form.keywords, KeywordForm("nueva", form.start_node)]))
    [key] = _marked(state)
    assert key == f"entry:keyword:{form.start_node}"
    state._apply(replace(form, keywords=[]))
    assert ways() == {"keyword"}  # the one that invites to add them
    state._apply(form)
    assert ways() == set()


def test_never_published_marks_nothing(state: WhatsAppMenuState) -> None:
    state._show_detail(_detail([_version(V1, 1)]), load_form=True)
    state.open_map()
    assert state.map_line == [LINE_NOTHING_LIVE, "info"]
    _write(state, 0, body="Otro texto")
    assert _marked(state) == set()
    assert state.map_line == [f"{LINE_NOTHING_LIVE} {LINE_NOT_SAVED}", "info"]


def test_publishing_takes_the_marks_away(state: WhatsAppMenuState) -> None:
    _write(state, _first(state, KIND_TEXT), body="Otro texto")
    saved = MenuDefinition.model_validate(state._valid_payload)
    state._show_detail(_live(saved), load_form=False)  # saved, and not published
    state.dirty = False
    assert len(_marked(state)) == 1
    detail = _live(saved)
    now = replace(detail, versions=[_version(V2, 2, live=True), _version(V1, 1)])
    state._show_detail(now, load_form=False)
    assert _marked(state) == set() and state.map_line == [LINE_SEEN, "ok"]


def test_publishing_another_menu_of_the_number_leaves_this_one_unseen(
    state: WhatsAppMenuState,
) -> None:
    _write(state, _first(state, KIND_TEXT), body="Otro texto")
    assert _marked(state)
    other = replace(_live().summary, menu_id="99999999-0000-0000-0000-000000000000")
    state._absorb_detail(replace(_live(), summary=other))
    assert _marked(state) == set()
    assert state.map_line == [f"{LINE_NOTHING_LIVE} {LINE_NOT_SAVED}", "info"]


def test_a_paused_menu_compares_with_what_comes_back(state: WhatsAppMenuState) -> None:
    state._show_detail(_live(is_paused=True), load_form=False)
    assert state.map_line == [PAUSED_HELP, "warn"]
    step = _write(state, _first(state, KIND_TEXT), body="Otro texto")
    assert _marked(state) == {step}
    back = "Si lo reanudas, vuelve la versión 1, sin estos cambios."
    told = f"{PAUSED_HELP} 1 paso sin publicar. {back}"
    assert state.map_line == [f"{told} {LINE_NOT_SAVED}", "warn"]
    state.dirty = False
    assert state.map_line == [told, "warn"]


def test_what_a_change_with_ai_did_goes_first(state: WhatsAppMenuState) -> None:
    step = _write(state, _first(state, KIND_TEXT), body="Otro texto")
    state._ai_marks = {step: "Cambiado"}
    state._refresh_map(state._route(state._form()))
    told = (state.map_texts | state.map_patch)[step]
    assert told["mark"] == "Cambiado" and "unpublished" not in told
    assert state.map_line[0].startswith("1 paso sin publicar.")  # it is counted all the same
    state._ai_marks = {}
    state._refresh_map(state._route(state._form()))
    assert _marked(state) == {step}


def test_the_published_version_is_read_once(
    state: WhatsAppMenuState, monkeypatch: pytest.MonkeyPatch
) -> None:
    def again(*_: object) -> None:
        raise AssertionError("read again")

    monkeypatch.setattr(map_module, "definition_to_form", again)
    _write(state, _first(state, KIND_TEXT), body="Otro texto")
    assert len(_marked(state)) == 1


def test_a_comparison_that_fails_stops_no_edit(
    state: WhatsAppMenuState, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(*_: object) -> None:
        raise ValueError

    monkeypatch.setattr(map_module, "menu_diff", broken)
    _write(state, 0, body="Otro texto")
    assert _marked(state) == set() and state.nodes[0].body == "Otro texto"
    assert state.map_line == [f"{LIVE_1} {LINE_NOT_SAVED}", "info"]


def test_another_business_keeps_nothing(state: WhatsAppMenuState) -> None:
    _write(state, _first(state, KIND_TEXT), body="Otro texto")
    assert state._map_live[0] == V1 and state.menu.menu_id == MENU_ID
    state._reset_number_scoped()
    assert state.menu == EMPTY_MENU
    assert state._map_diff is None and state._map_live == ("", {})


def test_without_the_drawing_the_list_says_it(
    state: WhatsAppMenuState, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(MENU_MAP_SWITCH, "off")
    step = _write(state, _first(state, KIND_TEXT), body="Otro texto")
    assert state.map_plain
    said = {c.node_id: c.label for c in state.map_choices}
    assert said[f"step:{step}"].endswith(f"· {UNPUBLISHED}")
    assert sum(UNPUBLISHED in label for label in said.values()) == 1


def _asking(text: str) -> MenuDefinition:
    """The menu, whose products step asks `text` before its categories."""
    menu = BIANKI_DEMO_MENU.model_dump(mode="json")
    step = next(n for n in menu["nodes"].values() if n["kind"] == KIND_PRODUCTS)
    step["categories_body"] = text
    return MenuDefinition.model_validate(menu)


@pytest.mark.parametrize("text", ["¿Qué se te antoja?", "¿Qué quieres ver?"])
def test_what_a_products_step_asks_goes_through_the_editor(text: str) -> None:
    menu = _asking(text)
    assert MenuDefinition.model_validate(form_to_payload(definition_to_form(menu))) == menu


def test_only_what_a_products_step_asks_is_another(state: WhatsAppMenuState) -> None:
    step = state.nodes[_first(state, KIND_PRODUCTS)].node_id
    state._show_detail(_live(_asking("¿Qué se te antoja?")), load_form=True)
    state.open_map()
    assert _marked(state) == {step}
    assert state.map_line == [f"1 paso sin publicar. {LIVE_1}", "info"]
    _write(state, _first(state, KIND_TEXT), body="Otro texto")
    state.undo_change()
    assert _marked(state) == {step}
    assert state._valid_payload["nodes"][step]["categories_body"] == "¿Qué se te antoja?"


def test_unsaved_is_said_until_it_is_saved_or_left(state: WhatsAppMenuState) -> None:
    def unsaved() -> bool:
        return state.map_line[0].endswith(f" {LINE_NOT_SAVED}")

    index = _first(state, KIND_TEXT)
    assert not unsaved()
    _write(state, index, body="Otro texto")
    assert unsaved()
    state.undo_change()
    assert not unsaved() and state.map_line == [LINE_SEEN, "ok"]
    _write(state, index, body="Otro texto")
    assert state._open_version(V2)  # «Cambiar sin guardar»
    assert not unsaved() and _marked(state) == set()


_ROWS: dict[str, tuple[str, Any]] = {
    "keyword": ("keywords", lambda n, to: KeywordForm(f"palabra{n}", to)),
    "ice_breaker": ("ice_breakers", lambda n, to: IceBreakerForm(f"¿Pregunta {n}?", to)),
    "command": ("commands", lambda n, to: CommandForm(f"orden{n}", "Ver", to)),
}


@pytest.mark.parametrize("kind", _ROWS)
def test_one_of_several_ways_in(state: WhatsAppMenuState, kind: str) -> None:
    field, row = _ROWS[kind]
    first, second, third = (n.node_id for n in state.nodes[:3])
    form = state._form()
    rows = [row(1, first), row(2, second), row(3, second)]
    form = replace(form, **{field: rows})
    menu = MenuDefinition.model_validate(form_to_payload(form))
    detail = _live(menu)
    detail.payloads[V1] = detail.payloads[V2]
    state._map_live = ("", {})
    state._show_detail(detail, load_form=True)
    state.open_map()
    assert _marked(state) == set() and state.map_line == [LINE_SEEN, "ok"]

    def marked(*left: Any) -> set[str]:
        state._apply(replace(form, **{field: list(left)}))
        return {key.split("#")[0] for key in _marked(state)}

    at = f"entry:{kind}:"
    # The only one that led to its step is gone: the others are as they were.
    assert marked(*rows[1:]) == set()
    assert state.map_line[0].startswith("Tienes cambios sin publicar al inicio del mapa.")
    assert marked(*rows[:2]) == {at + second}  # another one still leads there
    assert marked(*rows, row(4, third)) == {at + third}
    assert marked(rows[0], replace(rows[1], node=third), rows[2]) == {at + second, at + third}
    assert marked() == {at}  # the one that invites to add them
    another_order = {at + first, at + second} if kind != "keyword" else set()
    assert marked(*reversed(rows)) == another_order


def test_an_old_version_against_the_newer_one_that_is_live(state: WhatsAppMenuState) -> None:
    """What is open is compared with what customers get, not with the version it comes from."""
    step = state.nodes[_first(state, KIND_TEXT)].node_id
    menu = BIANKI_DEMO_MENU.model_dump(mode="json")
    menu["nodes"][step]["body"] = "Lo de ahora"
    versions = [_version(V2, 2, live=True), _version(V1, 1)]
    now = replace(_live(MenuDefinition.model_validate(menu)), versions=versions)
    state._show_detail(now, load_form=True)
    state.open_map()
    assert _marked(state) == set() and state.map_line == [LINE_SEEN, "ok"]
    assert state._open_version(V1)
    assert _marked(state) == {step}
    live_2 = LINE_OLDER_LIVE.format(n="2")
    assert state.map_line == [f"1 paso sin publicar. {live_2}", "info"]
    _write(state, _first(state, KIND_TEXT), body="Lo de ahora")
    assert _marked(state) == set()


def test_opening_another_menu_compares_with_its_own(state: WhatsAppMenuState) -> None:
    _write(state, _first(state, KIND_TEXT), body="Otro texto")
    assert _marked(state)
    v3, v4 = (f"{n}0000000-0000-0000-0000-000000000000" for n in "34")
    menu = _asking("¿Qué se te antoja?")
    payload = menu.model_dump(mode="json")
    other = replace(
        _live(menu),
        summary=replace(_live().summary, menu_id="99999999-0000-0000-0000-000000000000"),
        versions=[_version(v4, 4), _version(v3, 3, live=True)],
        payloads={v3: payload, v4: payload},
    )
    state._show_detail(other, load_form=True)
    state.open_map()
    assert _marked(state) == set() and state.map_line == [LINE_SEEN, "ok"]
    step = _write(state, 0, title="Otro nombre")
    assert _marked(state) == {step} and state._map_live[0] == v3
