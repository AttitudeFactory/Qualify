"""m-25434821 — «Deshacer» of the menu editor: packed snapshots in the server session,
one change per run of typing, never sent to the browser. No database."""

from __future__ import annotations

import asyncio
import json
import pickle
import random
import zlib
from dataclasses import fields, replace
from typing import Any
from unittest.mock import patch

from . import whatsapp_tab_menu
from .test_whatsapp_menu_answers import _state
from .test_whatsapp_menu_answers_drag import _id, _order, _savable, _save
from .whatsapp_menu_state import WhatsAppMenuState
from .whatsapp_menu_undo import COMPUTED, UNDO_LIMIT, Snapshot, change_key, pack, unpack
from .whatsapp_menu_vm import (
    KIND_BUTTONS,
    KIND_TEXT,
    STEP_REMOVED,
    UNDO_LABEL,
    UNDO_STALE,
    UNDO_STEP_STALE,
    UNDONE,
    UNDONE_HINT,
    CommandForm,
    IceBreakerForm,
    KeywordForm,
    MenuForm,
    NodeForm,
    OptionForm,
    new_node,
    new_option,
)


def _now(state: WhatsAppMenuState) -> Snapshot:
    return pack(state._form())


def _remove(state: WhatsAppMenuState, index: int) -> Any:
    """«Quitar este paso» in the panel of one that was never published."""

    async def never(self: WhatsAppMenuState, step_id: str) -> bool:
        return False

    state.open_map()
    step = state.nodes[index].node_id if index < len(state.nodes) else "no"
    with patch.object(WhatsAppMenuState, "_was_published", never):
        return asyncio.run(WhatsAppMenuState.map_remove.fn(state, step))


def _undo(state: WhatsAppMenuState) -> str:
    return json.dumps(str(state.undo_change(0)), ensure_ascii=False)


def test_every_form_field_is_stored_or_declared_computed() -> None:
    node = replace(
        new_node(KIND_BUTTONS, "a", "Saludo"),
        options=[OptionForm("o", "Ver", "d", "a", "s")],
        offers_payment_data=True,
        categories_body="¿Qué se te antoja?",
    )
    form = MenuForm(
        welcome="Hola",
        on_first_message=False,
        start_node="a",
        fallback_node="a",
        keywords=[KeywordForm("menu", "a")],
        ice_breakers=[IceBreakerForm("¿Horario?", "a")],
        commands=[CommandForm("menu", "ver", "a")],
        nodes=[node],
    )
    back = unpack(pack(form))
    pairs = [
        (form, back),
        (node, back.nodes[0]),
        (node.options[0], back.nodes[0].options[0]),
        (form.keywords[0], back.keywords[0]),
        (form.ice_breakers[0], back.ice_breakers[0]),
        (form.commands[0], back.commands[0]),
    ]
    assert {type(a) for a, _ in pairs} == set(COMPUTED)
    for before, after in pairs:
        assert COMPUTED[type(before)] <= {f.name for f in fields(before)}
        for f in fields(before):
            if f.name not in COMPUTED[type(before)] and f.name not in (
                "keywords",
                "ice_breakers",
                "commands",
                "nodes",
                "options",
            ):
                assert getattr(after, f.name) == getattr(before, f.name), f.name
    assert "errors" not in "".join(zlib.decompress(piece).decode() for piece in pack(form))


def test_each_kind_of_change_is_undone() -> None:
    state = _state()
    state.open_map()
    assert not state.can_undo and state.undo_change(0) is None

    def add_node() -> None:
        state.add_node(KIND_TEXT)

    def change_type() -> None:
        state.selected_node = 0
        state.set_node_kind(KIND_TEXT)

    def destination() -> None:
        state.set_start_node(state.nodes[-1].node_id)

    def remove_option() -> None:
        state.selected_node = 0
        state.remove_option(0)

    def add_option() -> None:
        state.selected_node = 0
        state.add_option()

    edits: list[Any] = [
        add_node,
        remove_option,
        add_option,
        change_type,
        destination,
        lambda: state.set_fallback_node(state.nodes[1].node_id),
        lambda: state.set_on_first_message(not state.on_first_message),
        lambda: state.add_entry_row("keywords"),
        lambda: state.set_entry_row("keywords", 0, "word", "pedido"),
        lambda: state.add_entry_row("ice_breakers"),
        lambda: state.add_entry_row("commands"),
        lambda: state.remove_entry_row("commands", 0),
        lambda: state.set_welcome("Hola de nuevo"),
        lambda: state.set_guided_question("¿Qué necesitas?"),
    ]
    stored = _now(state)
    for edit in edits:
        before = _now(state)
        edit()
        after = _now(state)
        assert after != before and state.can_undo
        assert UNDONE in _undo(state)
        assert _now(state) == before
        assert state.dirty == (before != stored)
        state._apply(unpack(after))  # keep it: the next one runs over a changed menu


def test_a_removed_step_comes_back_with_its_texts_and_what_led_to_it() -> None:
    state = _state()
    index = next(i for i, n in enumerate(state.nodes) if n.node_id != state.start_node)
    gone = state.nodes[index]
    state.add_entry_row("keywords")
    state.set_entry_row("keywords", 0, "word", "pedido")
    state.set_entry_row("keywords", 0, "node", gone.node_id)
    state.selected_node = len(state.nodes) - 1
    selected = state.nodes[-1].node_id
    before = _now(state)
    _remove(state, index)
    state.undo_change(0)
    assert _now(state) == before
    assert state.nodes[index] == gone and state.keywords[0].node == gone.node_id
    assert state.nodes[state.selected_node].node_id == selected


def test_only_the_last_twenty_changes_are_kept() -> None:
    state = _state()
    for _ in range(UNDO_LIMIT + 5):
        state.set_on_first_message(not state.on_first_message)
        state.add_entry_row("keywords")
    assert len(state._undo_stack) == UNDO_LIMIT
    for _ in range(UNDO_LIMIT):
        state.undo_change(0)
    assert not state.can_undo


def test_typing_in_one_field_is_one_change_until_something_else_happens() -> None:
    state = _state()
    start = _now(state)
    for text in ("H", "Ho", "Hola"):
        state.set_welcome(text)
    assert len(state._undo_stack) == 1
    state.set_guided_question("¿Qué?")  # another field
    state.set_welcome("Hola!")  # and back: a new change
    assert len(state._undo_stack) == 3
    state.undo_change(0)
    state.set_welcome("Hola?")  # typing after an undo never merges
    assert len(state._undo_stack) == 3
    for _ in range(3):
        state.undo_change(0)
    assert _now(state) == start

    state.selected_node = 0
    state.set_node_field("title", "a")
    state.selected_node = 1
    state.set_node_field("title", "a")  # same field, another step
    assert len(state._undo_stack) == 2


def test_renaming_each_starter_answer_is_one_change() -> None:
    state = _state()
    original = _now(state)
    count = state.answers.count
    renamed_steps = 0
    for index in range(count):
        before = _now(state)
        depth = len(state._undo_stack)
        state.open_answer_panel(index)
        for text in ("N", "Nu", "Nuevo ", "Nuevo n", f"Nuevo {index}"):
            state.set_answer_label(text)
        assert len(state._undo_stack) == depth + 1, index
        renamed_steps += sum(a != b for a, b in zip(before, _now(state), strict=True)) > 1
    assert renamed_steps  # some answers rename their step along: the case that broke
    for _ in range(count):
        before = len(state._undo_stack)
        state.undo_change(0)
        assert len(state._undo_stack) == before - 1
    assert not state.can_undo and _now(state) == original


def test_every_other_text_field_is_one_change_per_run() -> None:
    state = _state()
    for index in range(state.answers.count):
        state.open_answer_panel(index)
        if state.open_answer.text_editable:
            break
    state.add_entry_row("keywords")
    state.add_entry_row("ice_breakers")
    state.add_entry_row("commands")
    state.set_guided_address("ask")
    handlers: list[Any] = [
        state.set_welcome,
        state.set_guided_greeting,
        state.set_guided_question,
        lambda v: state.set_guided_button_label(0, v),
        state.set_guided_products_intro,
        state.set_guided_address_prompt,
        state.set_answer_text,
        lambda v: state.set_node_field("title", v),
        lambda v: state.set_node_field("body", v),
        lambda v: state.set_entry_row("keywords", 0, "word", v),
        lambda v: state.set_entry_row("ice_breakers", 0, "text", v),
        lambda v: state.set_entry_row("commands", 0, "name", v),
        lambda v: state.set_entry_row("commands", 0, "hint", v),
    ]
    for number, type_in in enumerate(handlers):
        state._clear_undo()
        before = _now(state)
        for text in ("a", "ab", "abc"):
            type_in(f"{number}{text}")
        assert len(state._undo_stack) == 1 and _now(state) != before, number
        state.undo_change(0)
        assert _now(state) == before, number
    state.set_guided_button_action(0, "text")
    state._clear_undo()
    before = _now(state)
    for text in ("a", "ab", "abc"):
        state.set_guided_button_text(0, text)
    assert len(state._undo_stack) == 1 and _now(state) != before


def test_the_button_and_the_key_listener_are_on_the_screen() -> None:
    button = str(whatsapp_tab_menu._undo_button())
    assert UNDO_LABEL in button and whatsapp_tab_menu.TARGET_MIN == "44px"
    assert "44px" in button and "can_undo" in button
    # focusable while off: never the native attribute
    assert "aria-disabled" in button and "q-button-off" in button
    assert "disabled:" not in button.replace("aria-disabled", "aria")
    for other in ("saving", "publishing"):
        assert other not in button  # one condition, `can_undo`
    screen = str(whatsapp_tab_menu.menu_tab())
    assert whatsapp_tab_menu.UNDO_KEY_ID in screen
    script = whatsapp_tab_menu._UNDO_KEY_ARM
    for guard in (
        "e.ctrlKey || e.metaKey",
        "e.shiftKey",
        "e.altKey",
        "isContentEditable",
        "INPUT|TEXTAREA|SELECT",
        "[role=dialog],[role=alertdialog],[role=menu]",
    ):
        assert guard in script, guard
    assert "removeEventListener" in whatsapp_tab_menu._UNDO_KEY_DISARM
    assert "removeEventListener" in str(whatsapp_tab_menu._undo_key().event_triggers["on_unmount"])


def test_typing_back_to_where_it_began_leaves_no_change() -> None:
    state = _state()
    welcome = state.welcome
    state.set_welcome(welcome + "x")
    state.set_welcome(welcome)
    assert not state.can_undo


def test_change_key_names_one_field_only() -> None:
    state = _state()
    form = state._form()
    assert change_key(pack(form), pack(replace(form, welcome="x"))) == "0/welcome"
    both = replace(form, welcome="x", on_first_message=not form.on_first_message)
    assert change_key(pack(form), pack(both)) == ""
    more = replace(form, keywords=[KeywordForm("a", "")])
    assert change_key(pack(form), pack(more)) == ""
    # an untouched step is the very same object in both snapshots
    first = pack(form)
    assert all(a is b for a, b in zip(first[1:], pack(form, first)[1:], strict=True))


def test_the_history_is_emptied_on_another_menu_version_or_number() -> None:
    state = _state()
    version = state.editing_version_id
    state.set_welcome("Uno")
    state._apply(state._form(), edited=False)  # a re-read of the same draft
    assert state.can_undo
    state.versions, payload = state.versions, state._valid_payload
    state._payloads = {version: payload}
    assert state._open_version(version) and not state.can_undo
    state.set_welcome("Dos")
    state._clear_open_menu()
    assert not state.can_undo
    other = _state()
    other.set_welcome("Tres")
    other._reset_number_scoped()
    assert not other.can_undo and other._undo_last == ()


async def test_undo_after_a_save_is_unsaved_and_the_version_is_untouched(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    state = _savable(monkeypatch)
    welcome = state.welcome
    state.set_welcome("Guardado")
    await _save(state)
    saved = dict(state._payloads)
    assert not state.dirty and state.can_undo
    state.set_welcome("Guardado!")  # typing after the save is its own change
    state.undo_change(0)
    assert state.welcome == "Guardado"
    state.undo_change(0)
    assert state.welcome == welcome and state.dirty
    assert state._payloads == saved


def test_one_keyboard_move_is_one_change_and_escape_leaves_none() -> None:
    state = _state()
    start = _order(state)
    oid = _id(state, start[4])
    state.answer_key(oid, " ")
    state.answer_key(oid, "ArrowUp")
    state.answer_key(oid, "ArrowUp")
    state.answer_key(oid, " ")
    assert len(state._undo_stack) == 1
    state.undo_change(0)
    assert _order(state) == start
    state.answer_key(oid, " ")
    state.answer_key(oid, "ArrowUp")
    state.answer_key(oid, "ArrowUp")
    state.answer_key(oid, "Escape")
    assert not state.can_undo and _order(state) == start


def test_a_moves_toast_never_undoes_something_newer() -> None:
    state = _state()
    start = _order(state)
    state.move_answer_to(_id(state, start[4]), 0)
    serial = state._undo_stack[-1][0]
    state.set_guided_question("¿Qué necesitas?")
    stale = json.dumps(str(state.undo_change(serial)), ensure_ascii=False)
    assert UNDO_STALE in stale and _order(state)[0] == start[4]
    state.undo_change(0)
    state.undo_change(serial)
    assert _order(state) == start
    assert state.undo_change(serial) is None  # already undone: nothing to say


def test_the_open_answer_follows_its_answer() -> None:
    state = _state()
    label = _order(state)[4]
    state.move_answer_to(_id(state, label), 0)
    state.answer_open = 0
    state.undo_change(0)
    assert _order(state)[state.answer_open] == label


def test_an_ai_suggestion_keeps_its_own_undo_and_loses_it_when_the_text_goes() -> None:
    state = _state()
    state.set_welcome("Lo mío")
    state._suggest_undo = {"greeting": "Lo mío"}
    state._suggest_last = {"greeting": "Propuesta"}
    state._put_field("greeting", "Propuesta")
    state.set_on_first_message(not state.on_first_message)
    state.undo_change(0)
    assert state._suggest_undo == {"greeting": "Lo mío"}  # the proposal is still there
    state.undo_change(0)  # the proposal goes: exactly the owner's text, not before it
    assert state.welcome == "Lo mío" and state._suggest_undo == {}
    state._suggest_undo = {"greeting": "Lo mío"}
    state._suggest_last = {"greeting": "Propuesta"}
    state._put_field("greeting", "Propuesta")
    state.undo_greeting_suggestion()
    assert state.welcome == "Lo mío"


def test_undo_waits_while_something_is_being_written() -> None:
    state = _state()
    state.set_welcome("x")
    for flag, on, off in (
        ("saving", True, False),
        ("publishing", True, False),
        ("opening", True, False),
        ("suggest_busy", "greeting", ""),
        ("card_busy", "m", ""),
    ):
        setattr(state, flag, on)
        assert not state.can_undo  # the button is off for the same reasons
        assert state.undo_change(0) is None and state.welcome == "x"
        setattr(state, flag, off)
    state.undo_change(0)
    assert state.welcome != "x"


def test_the_history_never_reaches_the_browser() -> None:
    state = _state()
    state.get_delta()
    state._clean()
    state.set_welcome("Secreto uno")
    state.set_guided_question("¿Qué?")
    delta = str(state.get_delta())
    assert "can_undo" in delta
    sent = delta + str(state.dict())
    for name in ("_undo_stack", "_undo_last", "_undo_key", "_undo_serial"):
        assert name not in sent


def _said(event: object) -> str:
    return json.dumps(str(event), ensure_ascii=False)


def test_removing_a_step_offers_to_undo_that_removal() -> None:
    state = _state()
    count = len(state.nodes)
    name = state.nodes[1].label
    said = _said(_remove(state, 1))
    assert STEP_REMOVED.format(name=name) in said and UNDO_LABEL in said
    serial = state._undo_stack[-1][0]
    assert UNDONE_HINT in _said(state.undo_change(serial, True))
    assert len(state.nodes) == count
    assert UNDO_LABEL not in _said(_remove(state, count))  # nothing removed: nothing to undo


def test_an_older_removals_toast_says_how_to_get_the_step_back() -> None:
    state = _state()
    count = len(state.nodes)
    _remove(state, 1)
    first = state._undo_stack[-1][0]
    _remove(state, 1)
    second = state._undo_stack[-1][0]
    assert UNDO_STEP_STALE in _said(state.undo_change(first, True))
    assert len(state.nodes) == count - 2
    state.undo_change(second, True)
    state.set_welcome("Otro cambio")
    assert state.undo_change(second, True) is None  # undone, even with a newer change
    state.undo_change(0)
    state.undo_change(first, True)
    assert len(state.nodes) == count


def test_undoing_back_to_what_is_stored_leaves_nothing_unsaved() -> None:
    state = _state()
    assert not state.dirty
    state.set_welcome("Uno")
    _remove(state, 1)
    state.undo_change(0)
    assert state.dirty
    state.undo_change(0)
    assert not state.dirty


def test_a_form_that_is_not_stored_is_never_marked_clean() -> None:
    state = _state()
    state._load_definition(None)  # a menu with no saved version
    state.set_welcome("x")
    state.undo_change(0)
    assert state.dirty
    # an unsaved proposal replaces the form, then the owner types and undoes
    state = _state()
    state._apply(replace(state._form(), welcome="Propuesta"))
    state.set_guided_question("¿Qué?")
    state.undo_change(0)
    assert state.welcome == "Propuesta" and state.dirty
    # another version took the screen's place without loading (a save under an edit)
    state = _state()
    state.set_welcome("y")
    state.editing_version_id = "otra"
    state.undo_change(0)
    assert state.dirty


async def test_undoing_to_the_newly_saved_form_is_clean(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    state = _savable(monkeypatch)
    state.set_welcome("Guardado")
    await _save(state)
    state.set_guided_question("¿Qué?")
    state.undo_change(0)
    assert state.welcome == "Guardado" and not state.dirty
    state.undo_change(0)
    assert state.dirty


def _from_before_the_deploy() -> WhatsAppMenuState:
    state = _state()
    state._undo_last, state._undo_stack, state._stored = (), [], ("", ())
    return state


def test_a_tab_opened_before_undo_existed_records_its_first_change() -> None:
    def move(state: WhatsAppMenuState) -> object:
        return state.move_answer_to(_id(state, _order(state)[4]), 0)

    edits: list[Any] = [
        lambda s: _remove(s, 1),
        move,
        lambda s: s.set_welcome("x"),
        lambda s: s.set_on_first_message(not s.on_first_message),
        lambda s: s.set_start_node(s.nodes[1].node_id),
        lambda s: s.set_fallback_node(s.nodes[1].node_id),
    ]
    for edit in edits:
        state = _from_before_the_deploy()
        before = _now(state)
        edit(state)
        assert _now(state) != before and len(state._undo_stack) == 1
        state.undo_change(0)
        assert _now(state) == before and state.dirty  # nothing known as stored


def test_a_toast_with_nothing_recorded_has_no_undo() -> None:
    assert UNDO_LABEL not in _said(_state()._undo_toast("Listo"))


def test_a_toast_from_before_the_history_was_cleared_says_nothing() -> None:
    state = _state()
    _remove(state, 1)
    old = state._undo_stack[-1][0]
    state.undo_change(0)
    state._load_definition(None)  # another menu or version
    assert state._undone == set()
    state.set_welcome("Otro")
    assert state.undo_change(old, True) is None and state.welcome == "Otro"


def _big_state() -> WhatsAppMenuState:
    """60 steps of 40 words each, varied enough not to compress better than real text."""
    rng = random.Random(1)
    parts = "pe di do ho ra en vi pa go me nu sa bor gra cias cen tro com lla ma ña que".split()
    words = ["".join(rng.choices(parts, k=rng.randint(1, 4))) for _ in range(1500)]

    def text(n: int) -> str:
        return " ".join(rng.choice(words) for _ in range(n))

    state = _state()
    nodes: list[NodeForm] = []
    for i in range(60):
        node = replace(new_node(KIND_BUTTONS, f"paso_{i:02d}", text(3)), body=text(40))
        for _ in range(3):
            node = replace(node, options=[*node.options, new_option(node, text(2), "paso_00")])
        nodes.append(node)
    state._apply(replace(state._form(), nodes=nodes, start_node="paso_00"), edited=False)
    state._clear_undo()
    return state


def test_twenty_changes_of_sixty_steps_stay_under_200_kb() -> None:
    state = _big_state()
    for i in range(UNDO_LIMIT):
        state.selected_node = i
        state.set_node_field("body", f"Cambio {i}")
    assert len(state._undo_stack) == UNDO_LIMIT
    size = len(pickle.dumps((state._undo_stack, state._undo_last)))
    print(f"history: {size} bytes")
    assert size <= 200_000
