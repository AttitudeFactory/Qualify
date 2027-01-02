"""m-25434965: «¿Qué quieres cambiar?» by the map, without a browser and with a made-up answer of
the AI: when it is sent, what reaches the draft, one «Deshacer», and who wrote each version."""

# ruff: noqa: F811 — the fixtures are imported by name
from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from dataclasses import replace
from types import SimpleNamespace
from typing import Any
from uuid import UUID, uuid4

import pytest
from qualify_api.claude_tools import Attribution
from qualify_api.menu_proposals import (
    MENU_MAP_AI_SWITCH,
    EditLimitReached,
    MenuAiOff,
)
from qualify_api.whatsapp.menus import MemoryMenuRepository
from qualify_api.whatsapp.menus.edit import AiSource, Refusal
from qualify_api.whatsapp.menus.edit_ai import PROMPT_VERSION, TOOL_NAME, MenuEdit, Why, edit_menu
from qualify_api.whatsapp.menus.import_ai import ImportUnavailable
from qualify_api.whatsapp.menus.schema import MenuDefinition
from qualify_api.whatsapp.menus.starter import StarterFacts, build_starter_menu

from . import whatsapp_menu_ask_state as ask_state
from . import whatsapp_menu_ask_vm as vm
from . import whatsapp_menu_map_state as map_module
from . import whatsapp_menu_provider as provider
from .menu_map_vm import MENU_MAP_SWITCH, MENU_MAP_TENANTS
from .test_menu_map_connect import _every_kind
from .test_whatsapp_menu_editor import _demo_form
from .test_whatsapp_menu_guided import _Proxy
from .test_whatsapp_menu_map import (  # noqa: F401 — fixtures
    _seen,
    address,
    state,
    store,
)
from .whatsapp_menu_edit_vm import REFUSED
from .whatsapp_menu_state import WhatsAppMenuState
from .whatsapp_menu_vm import (
    KIND_FLOW,
    KIND_ORDER_SUMMARY,
    KIND_PRODUCTS,
    KIND_TEXT,
    MenuForm,
    answer_set_label,
    definition_to_form,
    form_to_payload,
    new_node,
    validate_form,
)
from .whatsapp_tab_menu import PREVIEW_STALE, _preview_notice

MODEL = "claude-sonnet-5-6"
SOURCE = AiSource(MODEL, PROMPT_VERSION)
WORDS = "Agrega Domicilios a las opciones del horario"
FIELDS = ("step", "exit", "to", "kind", "name", "text")


def _do(do: str, **fields: str) -> dict[str, str]:
    return {"do": do, **dict.fromkeys(FIELDS, ""), **fields}


DELIVERY = (
    _do("add_step", step="nuevo_1", kind="text", name="Domicilios", text="Vale [precio]."),
    _do("connect", step="info", exit="ubicacion", to="nuevo_1"),
)
DROP = (_do("remove_step", step="ubicacion"),)
TEXT = (_do("set_text", step="horario", text="Abrimos de martes a domingo."),)


def _answer(*actions: dict[str, str], outcome: str = "done") -> dict[str, Any]:
    return {"outcome": outcome, "actions": list(actions), "summary": "Cambié el menú."}


def _edited(words: str, draft: Any, answer: dict[str, Any], taken: Any = ()) -> MenuEdit:
    use = SimpleNamespace(type="tool_use", name=TOOL_NAME, input=answer)
    usage = SimpleNamespace(input_tokens=3_000, output_tokens=300, cache_read_input_tokens=0)
    said = SimpleNamespace(model=MODEL, stop_reason="tool_use", usage=usage, content=[use])
    client = SimpleNamespace(messages=SimpleNamespace(create=lambda **_: said))
    who = Attribution.no_business("test")
    return edit_menu(words, draft, attribution=who, taken=taken, client_factory=lambda _key: client)


class Ai:
    """`edit_menu_today`: `answer` is the next one, or what it raises."""

    def __init__(self) -> None:
        self.answer: Any = _answer(*DELIVERY)
        self.calls: list[dict[str, Any]] = []
        self.meanwhile: Callable[[], object] = lambda: None

    def __call__(self, request: str, **kw: Any) -> MenuEdit:
        self.calls.append({"request": request, **kw})
        self.meanwhile()
        if isinstance(self.answer, Exception):
            raise self.answer
        return _edited(request, kw["draft"], self.answer, kw["taken"])


@pytest.fixture(autouse=True)
def ai(monkeypatch: pytest.MonkeyPatch) -> Ai:
    monkeypatch.setenv(MENU_MAP_SWITCH, "edit")
    monkeypatch.setenv(MENU_MAP_AI_SWITCH, "on")
    monkeypatch.setenv("QUALIFY_ANTHROPIC_API_KEY", "test-key")
    fake = Ai()
    monkeypatch.setattr(provider, "edit_menu_today", fake)
    return fake


@pytest.fixture
def open_map(
    state: WhatsAppMenuState,
    store: MemoryMenuRepository,
    monkeypatch: pytest.MonkeyPatch,
) -> WhatsAppMenuState:
    monkeypatch.setenv(MENU_MAP_SWITCH, "edit")  # `address` set it to view
    state._refresh_map(state._route(state._form()))
    return state


def _ask(state: WhatsAppMenuState, words: str = WORDS, *, card: bool = True) -> list[Any]:
    """From its card in the panel; without `card`, as if the panel had been left meanwhile."""
    if card and not state.map_panel:
        state.map_open_ask()
    state.set_ask_text(words)

    async def run() -> list[Any]:
        return [e async for e in WhatsAppMenuState.ask_change.fn(_Proxy(state))]

    return asyncio.run(run())


def _reply(state: WhatsAppMenuState, yes: Any, turn: int | None = None) -> Any:
    turn = state.ask_answer.turn if turn is None else turn
    return asyncio.run(WhatsAppMenuState.answer_ask.fn(state, turn, yes))


def _pending(state: WhatsAppMenuState) -> list[tuple[str, str]]:
    return [(r.word, r.text) for r in state.ask_answer.pending]


def _rows(state: WhatsAppMenuState) -> list[tuple[str, str]]:
    return [(r.word, r.text) for r in state.ask_answer.rows]


def _write(state: WhatsAppMenuState, step: str, text: str) -> None:
    state.selected_node = state._step_index(step)
    state.set_node_field("body", text)


def _marks(state: WhatsAppMenuState) -> dict[str, str]:
    return {k: text["mark"] for k, text in _seen(state).items() if text.get("mark")}


def _publish(store: MemoryMenuRepository, state: WhatsAppMenuState) -> None:
    tenant, menu = UUID(state._scope["tenant_id"]), UUID(state.menu.menu_id)
    version = store.save_version(
        tenant_id=tenant,
        menu_id=menu,
        definition=MenuDefinition.model_validate(state._valid_payload),
        expected_latest=None,
    )
    store.publish_version(tenant_id=tenant, menu_id=menu, version_id=version.id, user_id=None)


# -- the form ------------------------------------------------------------------------------

EDITS = [
    DELIVERY,
    DROP,
    TEXT,
    (_do("set_welcome", text="Hola, vecino."), _do("start", step="info")),
    (_do("set_label", step="inicio", exit="info", text="Dónde estamos"),),
    (_do("remove_option", step="info", exit="volver"),),
    (_do("remove_option", step="info", exit="volver"), _do("remove_step", step="horario")),
    (
        _do("add_step", step="n1", kind="list", name="Zonas", text="Elige tu zona."),
        _do("add_step", step="n2", kind="handoff", name="Persona", text="Ya te escribimos."),
        _do("add_option", step="n1", to="n2", text="Laureles"),
        _do("connect", step="info", exit="ubicacion", to="n1"),
    ),
]


@pytest.mark.parametrize("actions", EDITS)
def test_the_form_holds_exactly_the_draft_and_the_rest_is_untouched(actions: Any) -> None:
    form = _demo_form()
    edit = _edited("cambia", form_to_payload(form), _answer(*actions))
    assert edit.ok, edit.why
    after = vm.asked_form(form, edit)
    assert after is not None and vm._bare(form_to_payload(after)) == vm._bare(edit.draft)
    kept = {id(n) for n in after.nodes}
    touched = {*edit.changed, *edit.removed}
    assert all(id(n) in kept for n in form.nodes if n.node_id not in touched)
    assert after.keywords is form.keywords
    listed = vm.done(
        vm.change_of(form, edit), after, edit.unreached, blocked=False, gaps={}, held=False
    )
    assert listed.rows and all(r.word and r.text for r in (*listed.pending, *listed.rows))
    assert (listed.left > 0) == bool(listed.pending)


def test_what_is_typed_and_not_valid_stays_as_it_was() -> None:
    form = _every_kind()
    nodes = [replace(n, body="") if n.node_id == "q" else n for n in form.nodes]
    form = replace(form, nodes=[*nodes, form.nodes[0]])  # an empty text and a repeated step
    edit = _edited("x", form_to_payload(form), _answer(_do("set_text", step="b", text="Hoy.")))
    if edit.ok:
        after = vm.asked_form(form, edit)
        assert after and len(after.nodes) == len(form.nodes) and after.nodes[-1] is form.nodes[0]
    else:
        assert edit.why is Why.BREAKS_MENU


def test_a_draft_that_the_form_cannot_hold_changes_nothing() -> None:
    form = _demo_form()
    edit = _edited("x", form_to_payload(form), _answer(*TEXT))
    assert vm.asked_form(form, replace(edit, changed=())) is None


def test_every_answer_has_words() -> None:
    assert set(REFUSED) >= set(Refusal) and set(vm.WHY) == set(Why)
    for why in Why:
        for refusal in (None, *Refusal) if why is Why.NOT_APPLIED else (None,):
            text = vm.why_text(MenuEdit({}, why, refusal))
            assert text.endswith(".") and "IA" not in text


# -- asking --------------------------------------------------------------------------------


def test_the_change_is_one_change_of_undo_with_its_marks_and_list(
    open_map: WhatsAppMenuState, ai: Ai, caplog: pytest.LogCaptureFixture
) -> None:
    state = open_map
    before = state._form()
    caplog.set_level(logging.INFO)
    _ask(state)
    (call,) = ai.calls
    assert call["request"] == WORDS and set(call["taken"]) >= {n.node_id for n in before.nodes}
    new = state.nodes[-1].node_id
    assert _marks(state) == {"info": vm.CHANGED, new: vm.NEW}
    answer = state.ask_answer
    assert (answer.state, answer.text, answer.summary) == ("done", vm.DONE_GAPS, "Cambié el menú.")
    assert _pending(state) == [("«Domicilios»", "[precio]")] and answer.left == 1
    assert _rows(state) == [
        (vm.CHANGED, "«Horario y ubicación»"),
        (vm.NEW, "«Domicilios»"),
    ]
    assert state.ask_spoken == (
        f"{vm.DONE_GAPS} Cambié el menú. Te falta completar: «Domicilios»: [precio]."
        " Cambiado: «Horario y ubicación». Nuevo: «Domicilios»."
    )
    assert state.dirty and state.can_undo_ask and state.ask_text == "" and not state.ask_busy
    assert len(state._undo_stack) == 1 and state._ai_source == SOURCE
    assert state.map_selected == new
    state.undo_ask()
    assert state._form() == before and not state._undo_stack
    assert state._ai_source is None and not _marks(state)
    assert state.ask_answer == vm.said(vm.UNDONE, "undone") and state.ask_text == WORDS
    lines = [r.getMessage() for r in caplog.records if "menu_map_ai_edit" in r.getMessage()]
    assert [line.split(" ", 2)[2] for line in lines] == [
        "actions=2 undone=false",
        "actions=2 undone=true",
    ]
    assert WORDS not in caplog.text and "Domicilios" not in caplog.text


def test_the_other_undo_returns_the_same_and_keeps_what_is_written_since(
    open_map: WhatsAppMenuState,
) -> None:
    state = open_map
    _ask(state)
    state.set_ask_text("Otra cosa")
    state.undo_change()
    assert state._ai_source is None and state.ask_text == "Otra cosa"
    assert state.ask_answer == vm.NO_ANSWER and not _marks(state)


def test_who_wrote_it_follows_each_draft_of_the_history(
    open_map: WhatsAppMenuState, ai: Ai, monkeypatch: pytest.MonkeyPatch
) -> None:
    state = open_map
    first = AiSource("model-1", "v1")
    monkeypatch.setattr(MenuEdit, "source", property(lambda e: first))
    _ask(state)
    state.set_welcome("A mano")
    ai.answer = _answer(*TEXT)
    second = AiSource("model-2", "v2")
    monkeypatch.setattr(MenuEdit, "source", property(lambda e: second))
    _ask(state)
    assert state._ai_source == second
    state.undo_change()
    assert state._ai_source == first
    state.undo_change()  # the one made by hand
    assert state._ai_source == first
    state.undo_change()
    assert state._ai_source is None


def test_a_change_by_hand_keeps_the_list_and_takes_off_what_is_done(
    open_map: WhatsAppMenuState,
) -> None:
    state = open_map
    _ask(state)
    listed = state.ask_answer
    _write(state, state.nodes[-1].node_id, "Vale $5.000.")
    assert _pending(state) == [] and _rows(state) == [(r.word, r.text) for r in listed.rows]
    assert state.ask_answer.text == vm.DONE and state.ask_spoken == vm.LEFT_NONE
    assert not state.can_undo_ask and _marks(state)
    state.undo_change()
    assert state.can_undo_ask and state.ask_answer == listed, "undone, it is left to do again"
    assert state.ask_spoken == "", "the notice of «Deshacer» tells it"


def test_the_reader_hears_the_list_once_and_then_only_what_is_left(
    open_map: WhatsAppMenuState, ai: Ai
) -> None:
    state = open_map
    add = _do("add_step", step="n", kind="text", name="Zonas", text="[zonas], [precio] y [hora].")
    ai.answer = _answer(add, _do("connect", step="info", exit="ubicacion", to="n"))
    _ask(state)
    assert _pending(state) == [("«Zonas»", "[zonas], [precio] y [hora]")]
    whole = state.ask_spoken
    new = state.nodes[-1].node_id
    state.set_welcome("Nada de lo que falta")
    assert state.ask_spoken == whole, "it does not change, so it is not said again"
    _write(state, new, "Centro, [precio] y [hora].")
    assert state.ask_spoken == "Quedan 2 cosas por completar."
    _write(state, new, "Centro, $1 y [hora].")
    assert state.ask_spoken == "Queda 1 cosa por completar."
    _write(state, new, "Centro, $1 y siempre.")
    assert state.ask_spoken == "Ya no falta nada por completar."


def test_each_loose_exit_goes_by_itself(open_map: WhatsAppMenuState, ai: Ai) -> None:
    state = open_map
    ai.answer = _answer(
        _do("connect", step="info", exit="volver", to="ubicacion"),
        *DROP,
    )
    _ask(state)
    one, two, *ways = _pending(state)
    assert one == ("Falta elegir a dónde lleva", "«Ubicación», en «Horario y ubicación»")
    assert state.ask_answer.text == vm.DONE_BLOCKED and state.error_count
    state.map_connect("info", "ubicacion", "horario")
    assert _pending(state) == [two, *ways] and state.ask_answer.left == 1 + len(ways)
    assert state.map_said["left"] == f"Quedan {1 + len(ways)} cosas por completar."
    assert state.ask_spoken == "", "the message of the map tells both, once"
    state.map_connect("info", "volver", "inicio")
    assert _pending(state) == ways
    state.undo_change()
    assert _pending(state) == [two, *ways]


def test_a_step_taken_out_by_hand_leaves_the_list(open_map: WhatsAppMenuState) -> None:
    state = open_map
    _ask(state)
    new = state.nodes[-1].node_id
    asyncio.run(WhatsAppMenuState.map_remove.fn(state, new))
    assert vm.NEW not in dict(_rows(state)) and "«Domicilios»" not in dict(_pending(state))
    assert state.error_count and state.ask_answer.text == vm.DONE_BLOCKED
    assert _pending(state) == [(vm.ONLY, "«Horario y ubicación»")]
    told = (state.map_said.get("left"), state.ask_spoken)
    assert "Queda 1 cosa por completar." in told and vm.LEFT_NONE not in told
    asyncio.run(WhatsAppMenuState.map_remove.fn(state, "info"))
    assert _rows(state) == []
    state.undo_change()
    state.undo_change()
    assert _rows(state) == [(vm.CHANGED, "«Horario y ubicación»"), (vm.NEW, "«Domicilios»")]


def _body(state: WhatsAppMenuState, steps: dict[str, str]) -> None:
    """Texts that were there before anything was asked for."""
    form = state._form()
    nodes = [replace(n, body=steps.get(n.node_id, n.body)) for n in form.nodes]
    state._apply(replace(form, nodes=nodes))


@pytest.mark.parametrize(("text", "said"), [("", vm.DONE_BLOCKED), ("De [hora].", vm.DONE_GAPS)])
def test_what_was_left_before_the_change_is_told(
    open_map: WhatsAppMenuState, ai: Ai, text: str, said: str
) -> None:
    state, ai.answer = open_map, _answer(_do("set_welcome", text="Hola, vecino."))
    _body(state, {"info": text})
    _ask(state)
    assert state.ask_answer.text == said and state.ask_answer.left == 1
    assert _pending(state) == [(vm.ONLY, "«Horario y ubicación»")]
    assert "En tu menú: «Horario y ubicación»." in state.ask_spoken
    _write(state, "info", "Abrimos todos los días.")
    assert _pending(state) == [] and state.ask_answer.text == vm.DONE
    assert state.ask_spoken == vm.LEFT_NONE and state.can_publish


def test_the_rest_of_the_menu_goes_last_and_is_not_told_twice(
    open_map: WhatsAppMenuState, ai: Ai
) -> None:
    state = open_map
    _body(state, {"info": "De [hora]."})
    _ask(state)
    assert _pending(state) == [
        ("«Domicilios»", "[precio]"),
        ("En tu menú también falta completar", "«Horario y ubicación»"),
    ]
    _write(state, state.nodes[-1].node_id, "Vale [precio] y [algo más].")
    assert _pending(state)[-1] == (vm.ALSO, "«Horario y ubicación» y «Domicilios»")
    assert state.ask_answer.left == 3
    state.set_welcome("Hola de [nombre].")
    assert _pending(state)[-1][1].endswith("«Domicilios» y la bienvenida")
    assert state.ask_spoken == "Quedan 4 cosas por completar."


def test_one_thing_done_and_another_left_is_said_with_the_same_count(
    open_map: WhatsAppMenuState,
) -> None:
    state = open_map
    _ask(state)
    form = state._form()
    new = form.nodes[-1].node_id
    nodes = [
        replace(n, body={"info": "De [hora].", new: "Vale $1."}.get(n.node_id, n.body))
        for n in form.nodes
    ]
    state._apply(replace(form, nodes=nodes))
    assert _pending(state) == [(vm.ONLY, "«Horario y ubicación»")]
    assert state.ask_spoken == "Queda 1 cosa por completar."


def _listed_after(form: MenuForm, **changes: Any) -> vm.AskAnswerVM:
    edit = _edited("x", form_to_payload(form), _answer(_do("set_welcome", text="Hola.")))
    after = validate_form(replace(vm.asked_form(form, edit), **changes))
    known: dict[str, Any] = {"blocked": after.error_count > 0, "gaps": {}, "held": False}
    return vm.done(vm.change_of(form, edit), after.form, (), **known)


def test_many_steps_the_entry_and_the_errors_of_the_menu() -> None:
    form = _demo_form()
    nodes = [replace(n, body="") if n.kind == KIND_TEXT else n for n in form.nodes]
    nodes += [new_node(KIND_TEXT, f"n{i}", f"Paso {i}") for i in range(5)]
    listed = _listed_after(form, nodes=nodes, start_node="no")
    (row,) = listed.pending
    marked = "lo marcado en rojo en «Cuando te escriben», al inicio del mapa"
    empty = len([n for n in nodes if n.kind == KIND_TEXT])
    assert row.word == vm.ONLY and listed.left == empty + 1
    assert row.text.endswith(f", {empty - 3} pasos más y {marked}") and row.text.count("«") == 4
    only = _listed_after(form, start_node="no")
    assert only.pending == [vm.AskRowVM(vm.ROW_PENDING, vm.ONLY, marked)]
    summary = next(n for n in form.nodes if n.kind == KIND_ORDER_SUMMARY)
    two = _listed_after(form, nodes=[*form.nodes, replace(summary, node_id="resumen_2")])
    text = "Solo puede haber un paso «Resumen del pedido» por menú."
    assert two.pending == [vm.AskRowVM(vm.ROW_PENDING, "", text)] and two.left == 1
    assert vm.spoken(two).count(f"Te falta completar: {text} Cambiado") == 1


def test_a_step_with_a_loose_exit_and_another_error_is_told_for_both(
    open_map: WhatsAppMenuState, ai: Ai
) -> None:
    state, ai.answer = open_map, _answer(*DROP)
    _ask(state)
    assert not any(word == vm.ALSO for word, _ in _pending(state)), "what it left loose is there"
    _write(state, "info", "")
    assert _pending(state)[-1] == (vm.ALSO, "«Horario y ubicación»")


def test_publishing_blocked_for_what_the_list_cannot_name(
    open_map: WhatsAppMenuState, ai: Ai
) -> None:
    state, ai.answer = open_map, _answer(_do("set_welcome", text="Hola, vecino."))
    form = definition_to_form(build_starter_menu(StarterFacts(business_name="La Esquina")))
    nodes = [replace(n, body=n.body.replace("[", "").replace("]", "")) for n in form.nodes]
    form = replace(form, nodes=nodes)
    state._apply(answer_set_label(form, 2, "Horario"))
    assert not state.error_count and not state.gap_count and not state.can_publish
    _ask(state)
    assert _pending(state) == [] and state.ask_answer.text == (
        "Hicimos el cambio, pero todavía no está guardado. Revisa lo que falta antes de publicar."
    )
    _write(state, "horario", "De [hora].")
    assert state.ask_answer.text == vm.DONE_CHECK, "completing it is not enough"
    _write(state, "horario", "Todos los días.")
    assert state.ask_spoken == "Revisa lo que falta antes de publicar."
    state._apply(answer_set_label(state._form(), 2, "Domicilios"))
    assert state.ask_answer.text == vm.DONE and state.ask_spoken == vm.LEFT_NONE
    assert state.can_publish


def test_the_order_form_and_a_newer_version_also_hold_it(
    open_map: WhatsAppMenuState, ai: Ai
) -> None:
    state, ai.answer = open_map, _answer(_do("set_welcome", text="Hola, vecino."))
    form = state._form()
    flow = replace(new_node(KIND_FLOW, "pedido_form", "Pedido"), body="Llena tu pedido.")
    state._apply(replace(form, nodes=[*form.nodes, flow]))
    assert not state.error_count, [n.errors for n in state.nodes if n.has_issue]
    _ask(state)
    assert state.needs_order_form and state.ask_answer.text == vm.DONE_CHECK
    state._show_order_form((True, True, "", {}))
    state._list_again()
    assert state.ask_answer.text == vm.DONE and state.can_publish
    state.conflict_latest = 3
    state._list_again()
    assert state.ask_answer.text == vm.DONE_CHECK and not state.can_publish


def test_what_the_page_says_of_a_save_is_not_left_behind_the_map(
    open_map: WhatsAppMenuState,
) -> None:
    state = open_map
    state.banner, state.banner_tone = "Guardamos la versión 2.", "ok"
    assert state._told_over_map() is None, "on a computer the notice is above the map"
    state._show_conflict()
    assert state.map_shown
    state.leave_map()
    state.open_map(True)
    assert "Guardamos la versión 2." in str(state._told_over_map())
    state.map_broken = True
    assert state.map_plain and state._told_over_map() is None
    state.map_choose("step:horario")
    assert state._told_over_map(), "the step covers the page also without the drawing"
    state._show_conflict()
    assert not state.map_shown and state.guided_step == 4, "the choice is where a menu is saved"


def test_the_card_tells_the_change_only_where_it_is_on_screen(open_map: WhatsAppMenuState) -> None:
    state = open_map
    assert not state.ask_heard
    state.map_open_ask()
    _ask(state)
    assert state.ask_heard
    state.leave_map()
    assert state.ask_answer.state == "done" and not state.ask_heard, "the four steps have no card"
    state.open_map(False)
    assert not state.ask_heard, "the panel is closed"
    state.map_edit("horario")
    assert state.ask_heard
    state.set_map_panel("preview")
    assert not state.ask_heard, "the preview took its place"
    state.set_map_panel("edit")
    assert state.ask_heard
    state.map_phone = state.map_broken = True
    assert not state.ask_heard
    notice = str(_preview_notice(PREVIEW_STALE, "info"))
    assert "ask_heard" in notice and "ask_answer" not in notice


@pytest.mark.parametrize("left", ["closed", "preview"])
def test_with_its_card_away_the_strip_tells_what_came(
    open_map: WhatsAppMenuState, ai: Ai, left: str
) -> None:
    state = open_map
    before = state._form()
    if left == "preview":
        state.map_entry(next(k for k in state.map_texts if k.startswith("entry:start")))
        state.set_map_panel("preview")
    _ask(state, card=False)
    assert state.map_panel == ("" if left == "closed" else "preview")
    told = state.map_said
    assert (told["text"], told["undo"], told["left"]) == (vm.DONE_GAPS, True, "")
    assert state.ask_spoken == "" and state.ask_heard, "one voice"
    state.map_open_ask()
    assert state.ask_answer.state == "done" and state.ask_heard, "the list waits in the card"
    state.map_undo(told["serial"])
    assert state._form() == before and state.ask_text == WORDS

    ai.answer = RuntimeError("down")
    state.map_close_step()
    _ask(state, card=False)
    assert (state.map_said["text"], state.map_said["undo"]) == (vm.FAILED, False)
    _write(state, "horario", "Otro")
    assert state.map_said == {} and not state.ask_heard


@pytest.mark.parametrize("left", ["closed", "preview"])
def test_a_question_opens_its_card(
    open_map: WhatsAppMenuState, store: MemoryMenuRepository, ai: Ai, left: str
) -> None:
    state = open_map
    _publish(store, state)
    ai.answer = _answer(*DROP)
    if left == "preview":
        state.map_open_preview()
    [*_, last] = _ask(state, card=False)
    assert state.ask_answer.state == "ask" and state.map_panel == "edit"
    assert ask_state.ASK_ANSWER_ID in str(last) and state.ask_spoken == ""
    _reply(state, False)
    assert state.ask_answer.text == vm.KEPT and state.ask_spoken == vm.KEPT


def test_an_open_way_in_stays_the_only_one_marked(open_map: WhatsAppMenuState, ai: Ai) -> None:
    state = open_map
    state.map_entry(next(k for k in state.map_texts if k.startswith("entry:command")))
    _ask(state)
    assert state.ask_answer.state == "done"
    assert (state.map_selected, state.map_entry_kind) == ("", "command")


def test_without_the_drawing_nothing_is_done_unseen(
    open_map: WhatsAppMenuState, store: MemoryMenuRepository, ai: Ai
) -> None:
    state = open_map
    _publish(store, state)
    ai.answer = _answer(*DROP)
    _ask(state)
    state.map_failed()
    assert not state._ask_pending and state.ask_answer.text == vm.LEFT


@pytest.mark.parametrize("asks", [False, True])
def test_a_drawing_the_server_loses_meanwhile_leaves_the_request(
    open_map: WhatsAppMenuState,
    store: MemoryMenuRepository,
    ai: Ai,
    monkeypatch: pytest.MonkeyPatch,
    asks: bool,
) -> None:
    state = open_map
    _publish(store, state)

    def fails() -> None:
        monkeypatch.setattr(map_module, "map_draft", lambda *a, **k: 1 / 0)
        state._refresh_map(state._route(state._form()))

    ai.answer = _answer(*(DROP if asks else TEXT))
    ai.meanwhile = fails
    before = state._form()
    _ask(state, card=False)
    assert state.map_undrawn and state._form() == before
    assert not state._ask_pending and state.ask_answer.text == vm.LEFT


@pytest.mark.parametrize("asks", [False, True])
@pytest.mark.parametrize("phone", [False, True])
def test_a_change_that_cannot_be_drawn_is_told_by_a_notice(
    open_map: WhatsAppMenuState,
    store: MemoryMenuRepository,
    ai: Ai,
    monkeypatch: pytest.MonkeyPatch,
    phone: bool,
    asks: bool,
) -> None:
    state = open_map
    _publish(store, state)
    state.map_width(phone)
    before = state._form()
    real = map_module.map_draft

    def draws(form: MenuForm, *args: Any, **kwargs: Any) -> Any:
        if form != before:
            raise ZeroDivisionError
        return real(form, *args, **kwargs)

    monkeypatch.setattr(map_module, "map_draft", draws)
    ai.answer = _answer(*(DROP if asks else TEXT))
    [*_, last] = _ask(state, card=False)
    if asks:
        assert state._form() == before and not state.map_undrawn
        last = _reply(state, True)
    assert state.map_undrawn and state._form() != before
    assert state.ask_answer.text in str(last) and "Deshacer" in str(last)
    state.undo_change(state._newest_change())
    assert state._form() == before


def _save(state: WhatsAppMenuState) -> None:
    async def run() -> None:
        proxy = _Proxy(state)
        await WhatsAppMenuState._save_now(proxy)

    asyncio.run(run())


def _stored(store: MemoryMenuRepository, state: WhatsAppMenuState) -> list[AiSource | None]:
    found = store.list_versions(
        tenant_id=UUID(state._scope["tenant_id"]), menu_id=UUID(state.menu.menu_id)
    )
    return [v.ai for v in sorted(found, key=lambda v: v.version)]


@pytest.mark.parametrize("fails", [False, True])
def test_saving_ends_what_the_strip_said(open_map: WhatsAppMenuState, ai: Ai, fails: bool) -> None:
    state = open_map
    state.seen_version = 0
    ai.answer = RuntimeError("down") if fails else _answer(*TEXT)
    state.set_welcome("A mano")
    _ask(state, card=False)
    assert state.map_said and state.ask_heard
    _save(state)
    assert not state.dirty and state.map_said == {} and not state.ask_heard


def test_the_version_says_who_wrote_it_and_nothing_when_it_was_undone(
    open_map: WhatsAppMenuState,
    store: MemoryMenuRepository,
    ai: Ai,
) -> None:
    state = open_map
    state.seen_version = 0
    ai.answer = _answer(*TEXT)
    _ask(state)
    assert _stored(store, state) == [], "asking never saves"
    state.undo_ask()
    state.set_welcome("A mano")
    _save(state)
    assert _stored(store, state) == [None]
    _ask(state)
    _save(state)
    assert _stored(store, state) == [None, SOURCE]
    assert not state.dirty and state.ask_answer == vm.NO_ANSWER and not _marks(state)
    state.undo_change()  # back to the version before the change, and saved again
    _save(state)
    assert _stored(store, state) == [None, SOURCE, None]


def test_a_version_opened_again_keeps_its_author(
    open_map: WhatsAppMenuState, store: MemoryMenuRepository, ai: Ai
) -> None:
    state = open_map
    state.seen_version = 0
    state.set_welcome("A mano")
    _save(state)
    ai.answer = _answer(*TEXT)
    _ask(state)
    _save(state)
    by_hand, by_ai = (v.version_id for v in reversed(state.versions))
    state._open_version(by_hand)
    assert state._ai_source is None
    state._open_version(by_ai)
    assert state._ai_source == SOURCE and not state.dirty
    state.set_welcome("Otra bienvenida")
    _save(state)
    assert _stored(store, state) == [None, SOURCE, SOURCE]
    state._open_version(by_hand)
    state.set_welcome("Una más")
    _save(state)
    assert _stored(store, state)[-1] is None
    # Another load of the page, and then the editor without a menu.
    detail = provider.menu_detail(
        UUID(state._scope["tenant_id"]),
        state._scope_value(),
        UUID(state.menu.menu_id),
        repo=store,
    )
    state._show_detail(replace(detail, latest=None, versions=[]), load_form=True)
    assert state._ai_source is None
    state._show_detail(detail, load_form=True)
    state._open_version(by_ai)
    state._clear_open_menu()
    assert state._ai_source is None and state._version_ai == {}


# -- nothing changes -----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("answer", "said"),
    [
        (_answer(outcome="not_understood"), vm.WHY[Why.NOT_UNDERSTOOD]),
        (_answer(outcome="off_topic"), vm.WHY[Why.OFF_TOPIC]),
        (_answer(*TEXT, _do("remove_step", step="nadie")), vm.WHY[Why.NOT_APPLIED]),
        (ImportUnavailable("x"), vm.FAILED),
        (RuntimeError("secreto del dueño"), vm.FAILED),
        (provider.MenuNotFound("x"), vm.GONE),
    ],
)
def test_what_cannot_be_done_is_said_and_nothing_else(
    open_map: WhatsAppMenuState, ai: Ai, answer: Any, said: str, caplog: pytest.LogCaptureFixture
) -> None:
    state, ai.answer = open_map, answer
    before = state._form()
    _ask(state)
    assert state.ask_answer == vm.said(said) and state.ask_text == WORDS
    assert state.ask_spoken == said
    assert state._form() == before and not state.dirty and not state._undo_stack
    assert not state.ask_busy and state._ai_source is None and "secreto" not in caplog.text


@pytest.mark.parametrize("error", [EditLimitReached, MenuAiOff])
def test_the_limits_speak_in_their_own_words(
    open_map: WhatsAppMenuState, ai: Ai, error: type[Exception]
) -> None:
    ai.answer = error()
    _ask(open_map)
    assert open_map.ask_answer == vm.said(str(error())) and str(error())


@pytest.mark.parametrize("words", ["", "   ", "a" * 1001])
def test_nothing_is_sent_without_something_to_ask(
    open_map: WhatsAppMenuState, ai: Ai, words: str
) -> None:
    _ask(open_map, words)
    assert ai.calls == [] and open_map.ask_answer.state == "no" and open_map.ask_text == words


@pytest.mark.parametrize(
    ("switch", "value"),
    [(MENU_MAP_SWITCH, "view"), (MENU_MAP_AI_SWITCH, ""), (MENU_MAP_TENANTS, ",")],
)
def test_every_switch_is_read_again(
    open_map: WhatsAppMenuState,
    ai: Ai,
    monkeypatch: pytest.MonkeyPatch,
    switch: str,
    value: str,
) -> None:
    state = open_map
    assert state.map_ai_on
    before = state._form()
    ai.meanwhile = lambda: monkeypatch.setenv(switch, value)
    _ask(state)
    assert state._form() == before and state.ask_answer == vm.said(vm.LEFT) and not state.map_ai_on
    _ask(state)
    assert len(ai.calls) == 1


def test_a_phone_may_ask_with_a_map_that_is_not_changed_by_hand(
    open_map: WhatsAppMenuState, ai: Ai
) -> None:
    state = open_map
    state.leave_map()
    state.open_map(True)
    assert state.map_ai_on and not state.map_edits
    _ask(state)
    assert state.ask_answer.state == "done" and len(_marks(state)) == 2


def test_a_second_click_sends_nothing(open_map: WhatsAppMenuState, ai: Ai) -> None:
    state = open_map

    async def run() -> None:
        async def click() -> None:
            async for _ in WhatsAppMenuState.ask_change.fn(_Proxy(state)):
                pass

        await asyncio.gather(click(), click())

    state.set_ask_text(WORDS)
    asyncio.run(run())
    assert len(ai.calls) == 1 and len(state._undo_stack) == 1


# -- another menu on screen ----------------------------------------------------------------


@pytest.mark.parametrize("how", ["edit", "undo", "version", "menu", "map"])
def test_a_draft_that_changed_is_not_written_over(
    open_map: WhatsAppMenuState, ai: Ai, how: str
) -> None:
    state = open_map
    state.set_welcome("Antes")
    other = replace(_demo_form(), welcome="Otra versión")
    todo: dict[str, Callable[[], object]] = {
        "edit": lambda: state.set_welcome("A mano"),
        "undo": state.undo_change,
        "version": lambda: state._load_definition(
            MenuDefinition.model_validate(form_to_payload(other)), "v9"
        ),
        "menu": state._clear_open_menu,
        "map": lambda: state.leave_map(),
    }
    seen: list[MenuForm] = []

    def meanwhile() -> None:
        todo[how]()
        seen.append(state._form())

    ai.meanwhile = meanwhile
    _ask(state)
    assert state._form() == seen[0] and not state.ask_busy
    assert state.ask_answer == vm.said(vm.LEFT if how == "map" else vm.STALE)
    assert state.ask_text == WORDS and state._ai_source is None


WAYS_OUT: dict[str, Callable[[WhatsAppMenuState], object]] = {
    "back": lambda s: s.leave_map(),
    "publish": lambda s: s.publish_from_map(),
    "page": lambda s: s._leave_page(),
}


@pytest.mark.parametrize("how", WAYS_OUT)
@pytest.mark.parametrize("phone", [False, True])
def test_leaving_the_map_drops_the_request(
    open_map: WhatsAppMenuState, ai: Ai, how: str, phone: bool
) -> None:
    state = open_map
    state.leave_map()
    state.open_map(phone)
    before = state._form()

    def out_and_back() -> None:
        WAYS_OUT[how](state)
        assert not state.map_shown and not state.ask_busy
        state.open_map(phone)

    ai.meanwhile = out_and_back
    _ask(state)
    assert state._form() == before and not state._undo_stack
    assert state.ask_answer == vm.said(vm.LEFT) and state.ask_text == WORDS


@pytest.mark.parametrize("phone", [False, True])
def test_the_editor_of_a_step_does_not_leave_the_map(
    open_map: WhatsAppMenuState, ai: Ai, phone: bool
) -> None:
    state = open_map
    state.leave_map()
    state.open_map(phone)

    def look() -> None:
        state.map_edit("horario")
        assert state.ask_busy
        state.map_close_step()

    ai.meanwhile = look
    _ask(state)
    assert state.ask_answer.state == "done"


def test_leaving_the_map_drops_the_question(
    open_map: WhatsAppMenuState, store: MemoryMenuRepository, ai: Ai
) -> None:
    state, ai.answer = open_map, _answer(*DROP)
    _publish(store, state)
    _ask(state)
    turn = state.ask_answer.turn
    state.leave_map()
    state.open_map(False)
    assert state.ask_answer == vm.said(vm.LEFT)
    _reply(state, True, turn)
    assert "ubicacion" in [n.node_id for n in state.nodes]


def test_the_answer_stays_when_the_map_is_left_with_nothing_asked(
    open_map: WhatsAppMenuState,
) -> None:
    _ask(open_map)
    listed = open_map.ask_answer
    open_map.leave_map()
    open_map.open_map(False)
    assert open_map.ask_answer == listed


def test_another_number_forgets_what_was_written(open_map: WhatsAppMenuState) -> None:
    _ask(open_map)
    open_map.set_ask_text("algo")
    open_map._reset_number_scoped()
    assert open_map.ask_text == "" and open_map.ask_answer == vm.NO_ANSWER
    assert open_map._ai_source is None


def test_cancelling_drops_the_answer(open_map: WhatsAppMenuState, ai: Ai) -> None:
    state = open_map
    before, ai.meanwhile = state._form(), lambda: state.cancel_ask()
    _ask(state)
    assert state._form() == before and state.ask_answer == vm.said(vm.CANCELLED, "kept")
    assert state.ask_text == WORDS and not state.ask_busy
    ai.meanwhile = lambda: None
    _ask(state)
    assert state.ask_answer.state == "done"


# -- a step that was published --------------------------------------------------------------


def test_a_published_step_asks_first_and_no_applies_nothing(
    open_map: WhatsAppMenuState,
    store: MemoryMenuRepository,
    ai: Ai,
) -> None:
    state, ai.answer = open_map, _answer(*DROP)
    _publish(store, state)
    before = state._form()
    _ask(state)
    answer = state.ask_answer
    assert answer.state == "ask" and "«Ubicación»" in answer.text
    assert answer.text == (
        "¿Quitamos «Ubicación»? Los botones de ese paso en mensajes viejos dejarán de funcionar."
    )
    assert state._form() == before and not state.dirty
    _reply(state, True, answer.turn + 1)  # of another question
    assert state._form() == before and state.ask_answer == answer
    _reply(state, "yes")
    assert state._form() == before and state.ask_answer == vm.said(vm.KEPT, "kept")
    assert state.ask_text == WORDS
    _reply(state, True, answer.turn)
    assert state._form() == before


def test_the_question_names_what_goes_and_what_a_no_leaves_out() -> None:
    form = _demo_form()

    def asks(*actions: dict[str, str], warned: tuple[str, ...]) -> str:
        edit = _edited("x", form_to_payload(form), _answer(*actions))
        assert edit.ok, edit.why
        return vm.question(form, warned, edit)

    both = (*DROP, _do("remove_step", step="horario"))
    old = " en mensajes viejos dejarán de funcionar."
    assert asks(*both, warned=("horario", "ubicacion")) == (
        "¿Quitamos «Horario» y «Ubicación»? Los botones de esos pasos" + old
    )
    more = asks(*both, _do("set_welcome", text="Hola."), warned=("horario", "ubicacion"))
    assert more.endswith(old + " Si no los quitas, no hacemos ningún cambio.")
    assert asks(*DROP, *TEXT, warned=("ubicacion",)) == (
        "¿Quitamos «Ubicación»? Los botones de ese paso"
        + old
        + " Si no lo quitas, no hacemos ningún cambio."
    )


def test_a_yes_applies_it_once(
    open_map: WhatsAppMenuState,
    store: MemoryMenuRepository,
    ai: Ai,
) -> None:
    state, ai.answer = open_map, _answer(*DROP)
    _publish(store, state)
    _ask(state)
    turn = state.ask_answer.turn
    _reply(state, True)
    assert "ubicacion" not in [n.node_id for n in state.nodes]
    assert _rows(state) == [("Quitado", "«Ubicación»")]
    assert _pending(state) == [
        ("Falta elegir a dónde lleva", "«Ubicación», en «Horario y ubicación»"),
        ("Falta elegir a dónde lleva", "la palabra clave «ubicacion»"),
        ("Falta elegir a dónde lleva", "la pregunta inicial «Ubicación»"),
        ("Falta elegir a dónde lleva", "el comando «/ubicacion»"),
    ]
    state.undo_change()
    _reply(state, True, turn)
    assert "ubicacion" in [n.node_id for n in state.nodes]


@pytest.mark.parametrize("how", ["edit", "version", "off"])
def test_a_late_yes_applies_nothing(
    open_map: WhatsAppMenuState,
    store: MemoryMenuRepository,
    ai: Ai,
    how: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    state, ai.answer = open_map, _answer(*DROP)
    _publish(store, state)
    _ask(state)
    turn = state.ask_answer.turn
    if how == "edit":
        state.set_welcome("A mano")
    elif how == "version":
        state._load_definition(MenuDefinition.model_validate(state._valid_payload), "v9")
    else:
        monkeypatch.setenv(MENU_MAP_AI_SWITCH, "off")
    _reply(state, True, turn)
    assert "ubicacion" in [n.node_id for n in state.nodes]
    assert state.ask_answer == vm.said(vm.LEFT if how == "off" else vm.STALE)


def test_what_cannot_be_known_counts_as_published(
    open_map: WhatsAppMenuState, ai: Ai, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(*_: Any, **__: Any) -> bool:
        raise ValueError("no")

    monkeypatch.setattr(provider, "step_was_published", broken)
    ai.answer = _answer(*DROP)
    _ask(open_map)
    assert open_map.ask_answer.state == "ask"


def test_only_the_menu_of_this_number(open_map: WhatsAppMenuState, ai: Ai) -> None:
    open_map._scope = {**open_map._scope, "phone_row_id": str(uuid4())}
    _ask(open_map)
    assert ai.calls == [] and open_map.ask_answer == vm.said(vm.GONE)


def test_with_the_switch_off_the_map_is_the_same(
    state: WhatsAppMenuState,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(MENU_MAP_SWITCH, "edit")
    monkeypatch.setenv(MENU_MAP_AI_SWITCH, "off")
    state.open_map()
    assert not state.map_ai_on and state.map_edits
    assert not any("mark" in text for text in _seen(state).values())


def test_slow_is_said(open_map: WhatsAppMenuState, ai: Ai, monkeypatch: pytest.MonkeyPatch) -> None:
    import time

    monkeypatch.setattr(ask_state, "SLOW_AFTER", 0.01)
    seen: list[bool] = []
    ai.meanwhile = lambda: (time.sleep(0.2), seen.append(open_map.ask_slow))
    _ask(open_map)
    assert seen == [True] and not open_map.ask_slow and open_map.ask_answer.state == "done"


def test_a_change_with_ai_keeps_what_a_products_step_asks() -> None:
    """No control of the editor shows it, so nobody would see it go (m-25434833)."""
    form = _demo_form()
    index = next(i for i, n in enumerate(form.nodes) if n.kind == KIND_PRODUCTS)
    form.nodes[index] = replace(form.nodes[index], categories_body="¿Qué se te antoja?")
    step = form.nodes[index].node_id
    for actions in (DELIVERY, (_do("set_text", step=step, text="Elige y te lo anoto."),)):
        edit = _edited(WORDS, form_to_payload(form), _answer(*actions))
        after = vm.asked_form(form, edit)
        assert after is not None and after != form
        kept = next(n for n in after.nodes if n.node_id == step)
        assert kept.categories_body == "¿Qué se te antoja?"
