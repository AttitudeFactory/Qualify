"""m-25367364 (PR 2): «Mejorar con IA» on the avatar's script and the on-screen texts of
the editor — the mark of where a text came from, the missing data said before «Crear» and
what never changes with the switch off. Offline: a standalone `CreativeState`, the model
never called."""

from __future__ import annotations

import asyncio
import shutil
import subprocess
from types import SimpleNamespace
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

import pytest
import reflex as rx
from qualify_api.creative import clip_avatar as server
from qualify_api.creative import clip_text_ai as text_server
from qualify_creative import schemas

from . import clip_avatar_vm as avatar_vm
from . import clip_text_ai_state as st
from . import clip_text_ai_vm as vm
from . import creative_provider as provider
from . import creative_state as state_module
from .clip_text_ai_view import clip_text_ai
from .creative_state import CreativeState
from .test_clip_ai_parts_state import _state

FACTS = "Arepas a $5 solo los martes"
VERSION = "Ven por tus arepas."


@pytest.fixture(autouse=True)
def editor_on(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(state_module.clip_editor_vm, "CLIP_EDITOR_ON", True)
    monkeypatch.setattr(state_module, "clip_avatar_kinds", lambda: {"presenter": True})
    monkeypatch.setattr(provider, "queue_enabled", lambda: True)


def _text(state: CreativeState, words: str = FACTS) -> str:
    uid = state._clip_text_new()
    CreativeState.set_clip_text_value.fn(state, uid, words)
    return uid


def _avatar(state: CreativeState, words: str = FACTS) -> str:
    CreativeState.open_clip_flow.fn(state, avatar_vm.KIND)
    block = state.clip_edit_block
    CreativeState.set_clip_avatar_script.fn(state, block, words)
    CreativeState.set_clip_avatar_field.fn(state, block, "prompt", "una chef sonriente")
    return block


def _use_text(state: CreativeState, uid: str, words: str = VERSION, used: bool = True) -> None:
    mark = ["v3", "claude-x", FACTS, ""] if used else ["", "", "", ""]
    CreativeState.use_suggested_clip_text.fn(state, uid, words, used, *mark)


def _use_script(state: CreativeState, block: str, words: str = VERSION, used: bool = True) -> Any:
    mark = ["v3", "claude-x", FACTS, ""] if used else ["", "", "", ""]
    return CreativeState.use_suggested_clip_script.fn(state, block, words, used, *mark)


def _layer(state: CreativeState) -> Any:
    return state._clip_edit_recipe().text_layers[0]


def test_a_chosen_text_goes_to_the_field_and_the_recipe_keeps_its_mark() -> None:
    state = _state()
    uid = _text(state)
    _use_text(state, uid)
    layer = _layer(state)
    assert layer.text == VERSION
    assert (layer.suggested, layer.prompt_version, layer.model_id) == (True, "v3", "claude-x")
    stored = state._clip_edit_media()["text_layers"][0]  # type: ignore[index]
    back = schemas.VideoTextLayer.model_validate(stored)
    assert back.suggested and back.model_id == "claude-x"


def test_an_edited_version_loses_the_mark_but_keeps_warning() -> None:
    state = _state()
    uid = _text(state)
    _use_text(state, uid)
    CreativeState.set_clip_text_value.fn(state, uid, VERSION + " Hoy")
    layer = _layer(state)
    assert (layer.suggested, layer.prompt_version, layer.model_id) == (False, None, None)
    assert "suggested" not in state._clip_edit_media()["text_layers"][0]  # type: ignore[index]
    rows = state._clip_ai_missing_rows()
    assert rows and "No incluye tu precio" in rows[0][1]


def test_going_back_or_emptying_forgets_the_version() -> None:
    state = _state()
    uid = _text(state)
    _use_text(state, uid)
    _use_text(state, uid, FACTS, used=False)
    assert not _layer(state).suggested and state._clip_ai_missing_rows() == []
    _use_text(state, uid)
    CreativeState.set_clip_text_value.fn(state, uid, "")
    CreativeState.set_clip_text_value.fn(state, uid, "Algo mío")
    assert state._clip_ai_missing_rows() == []


def test_a_text_written_by_hand_is_never_warned() -> None:
    state = _state()
    state.brief_topic = FACTS
    _text(state, "Ven hoy")
    assert state._clip_ai_missing_rows() == []


def test_the_script_repaints_follows_the_text_and_carries_its_mark() -> None:
    state = _state()
    block = _avatar(state)
    key = state.clip_avatar_chosen["key"]
    _use_script(state, block)
    row = state.clip_avatar_chosen
    assert row["script"] == VERSION and row["key"] != key
    fields = avatar_vm.request_fields(state.clip_avatars[0])
    request = server.AvatarBlockRequest(**fields)
    assert request.script_suggested and request.script_model_id == "claude-x"
    rows = state._clip_ai_missing_rows()
    assert rows[0][0] == "Avatar 1" and "No incluye tu precio" in rows[0][1]
    CreativeState.set_clip_avatar_script.fn(state, block, VERSION + " Ya")
    assert "script_suggested" not in avatar_vm.request_fields(state.clip_avatars[0])
    CreativeState.set_clip_avatar_script.fn(state, block, "")
    assert not set(state.clip_avatars[0]) & set(vm.MARK_KEYS)


def test_the_summary_says_what_is_missing_without_blocking(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    state = _state()
    uid = _text(state)
    _use_text(state, uid)
    before = state._clip_edit_problem()
    monkeypatch.setattr(CreativeState, "_on_summary", lambda self: True)
    rows = CreativeState.gen_summary.fget(state)
    warned = [r for r in rows if r["label"] == "Texto en pantalla"]
    assert warned and "No incluye tu precio" in warned[0]["value"] and warned[0]["index"]
    assert before == state._clip_edit_problem()


def test_the_scripts_time_is_the_hand_set_one_or_none() -> None:
    state = _state()
    block = _avatar(state)
    assert state.clip_avatar_ai_seconds == 0  # none set: the card takes up to 15 s
    state._clip_avatar_set_seconds(block, 9)
    assert state.clip_avatar_ai_seconds == 9


def test_the_text_time_is_what_it_is_shown() -> None:
    state = _state()
    _text(state)
    state.clip_edit_block = state_module.clip_texts_vm.text_block_id(state.clip_text_uses[0]["uid"])
    use = state._clip_text_resolved()[0]
    assert state.clip_text_ai_seconds == round(use["end"] - use["start"], 1)  # type: ignore[operator]


def test_a_new_clip_gets_its_own_cards() -> None:
    state = _state()
    first = state.clip_text_ai_key
    state._reset_clip_editor()
    assert state.clip_text_ai_key != first
    assert vm.slot_of(first, vm.ON_SCREEN, "t1") != vm.slot_of(
        state.clip_text_ai_key, vm.ON_SCREEN, "t1"
    )


def test_with_the_switch_off_the_editor_draws_no_card(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("QUALIFY_CLIP_TEXT_AI", raising=False)
    assert _state().clip_text_ai_on is False


def test_the_editor_mounts_a_card_for_each_text_behind_the_switch() -> None:
    from . import clip_editor_view as view

    for panel in (view._avatar_panel(), view._text_panel()):
        rendered = str(panel.render())
        assert "Mejorar con IA" in rendered and "clip_text_ai_on" in rendered


def test_an_unsaved_publication_line_is_not_said_in_the_editor() -> None:
    state = st.ClipTextAiState()
    slot = vm.slot_of("c0", vm.ON_SCREEN, "t1")
    state.cards = {slot: vm.Card(versions=[vm.Version(text=VERSION)], current=FACTS)}
    event = st.ClipTextAiState.choose.fn(state, slot, 0, FACTS)
    assert state.cards[slot].announcement == vm.USED_LABEL
    assert "use_suggested_clip_text" in str(event)
    slot = vm.slot_of("c0", vm.AVATAR_SCRIPT, "avatar-plan/a1")
    state.cards = {slot: vm.Card(versions=[vm.Version(text=VERSION)], current=FACTS)}
    event = st.ClipTextAiState.choose.fn(state, slot, 0, FACTS)
    assert "use_suggested_clip_script" in str(event) and "avatar-plan/a1" in str(event)


def test_the_block_brief_carries_the_mark_and_an_old_brief_reads_the_same() -> None:
    media = schemas.MediaInputs()
    assert not [k for k in media.model_dump() if k.startswith("own_script_")]
    marked = schemas.MediaInputs(own_script_suggested=True, own_script_model_id="m")
    assert marked.model_dump()["own_script_suggested"] is True


def test_the_cards_undo_takes_the_mark_away() -> None:
    state = st.ClipTextAiState()
    slot = vm.slot_of("c0", vm.ON_SCREEN, "t1")
    state.cards = {slot: vm.Card(current=VERSION, original=FACTS, used=True, facts=FACTS)}
    event = st.ClipTextAiState.undo.fn(state, slot, VERSION)
    assert "use_suggested_clip_text" in str(event)
    sent = {str(name): str(value) for name, value in event.args}
    assert sent["used"] == "false"
    assert [sent[k] for k in ("prompt_version", "model_id", "facts", "about")] == ['""'] * 4


def test_the_versions_are_named_in_feminine() -> None:
    labels = vm.APPROACH_LABELS
    assert labels["llamado"] == "Invita a comprar o escribir"
    assert (labels["directo"], labels["cercano"], labels["corto"]) == (
        "Más directa",
        "Más cercana",
        "Más corta",
    )


@pytest.mark.parametrize("tap", ["use", "back"])
def test_a_late_send_of_the_repainted_field_is_ignored(tap: str) -> None:
    state = _state()
    block = _avatar(state)
    if tap == "back":
        _use_script(state, block)
    old = state.clip_avatar_chosen["ai_rev"]
    if tap == "use":
        _use_script(state, block)
        chosen = VERSION
    else:
        _use_script(state, block, "Mi texto", used=False)
        chosen = "Mi texto"
    CreativeState.set_clip_avatar_script.fn(state, block, "lo de antes", old)
    assert state.clip_avatar_chosen["script"] == chosen
    now = state.clip_avatar_chosen["ai_rev"]
    CreativeState.set_clip_avatar_script.fn(state, block, "Lo que escribo después", now)
    assert state.clip_avatar_chosen["script"] == "Lo que escribo después"


def test_the_field_sends_which_painting_it_is() -> None:
    from . import clip_editor_view as view

    assert str(view._avatar_panel().render()).count('?.["ai_rev"]') >= 2


def _card(**over: Any) -> vm.Card:
    return vm.Card(versions=[vm.Version(text=VERSION)], left_text="Te quedan 3", **over)


def test_emptying_keeps_the_versions_and_dropping_keeps_only_the_cap() -> None:
    state = st.ClipTextAiState()
    slot = vm.slot_of("c0", vm.ON_SCREEN, "t1")
    state.cards = {slot: _card(current=FACTS, used=True, capped=True, error="tope")}
    st.ClipTextAiState.sync.fn(state, slot, "")
    card = state.cards[slot]
    assert card.versions and not card.used
    st.ClipTextAiState.drop.fn(state, slot)
    card = state.cards[slot]
    assert (card.versions, card.capped, card.left_text, card.error) == (
        [],
        True,
        "Te quedan 3",
        "tope",
    )


def _drops(events: Any, target: str, element: str, state: CreativeState) -> bool:
    slot = vm.slot_of(state.clip_text_ai_key, target, element)
    return any("drop" in str(e) and slot in str(e) for e in events)


def test_removing_or_adding_a_text_or_avatar_drops_its_card(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("QUALIFY_CLIP_TEXT_AI", "1")
    state = _state()
    added = CreativeState.open_clip_flow.fn(state, state_module.clip_editor_vm.FLOW_TEXT)
    uid = state.clip_text_uses[0]["uid"]
    assert _drops(added, vm.ON_SCREEN, uid, state)
    CreativeState.set_clip_text_value.fn(state, uid, FACTS)
    state.clip_edit_block = state_module.clip_texts_vm.text_block_id(uid)
    removed = CreativeState.clip_block_action.fn(state, state_module.clip_editor_vm.REMOVE)
    assert _drops(removed, vm.ON_SCREEN, uid, state)
    added = CreativeState.open_clip_flow.fn(state, avatar_vm.KIND)
    block = state.clip_edit_block
    assert _drops(added, vm.AVATAR_SCRIPT, block, state)
    removed = CreativeState.clip_block_action.fn(state, state_module.clip_editor_vm.REMOVE)
    assert _drops(removed, vm.AVATAR_SCRIPT, block, state)


def test_one_row_says_the_data_the_text_and_what_to_do() -> None:
    state = _state()
    uid = _text(state)
    _use_text(state, uid, "Ven hoy")
    assert state._clip_ai_missing_rows() == [
        (
            "Texto en pantalla",
            "Dice «Ven hoy». No incluye tu precio: $5. No dice el día o la fecha: «martes». "
            "Puedes crear tu video así o tocar «Cambiar» para agregarlos.",
        )
    ]


def test_an_avatars_row_with_one_missing_datum() -> None:
    state = _state()
    block = _avatar(state)
    mark = ["v3", "claude-x", "Arepas a $20", ""]
    CreativeState.use_suggested_clip_script.fn(state, block, VERSION, True, *mark)
    assert state._clip_ai_missing_rows() == [
        (
            "Avatar 1",
            "No incluye tu precio: $20. Puedes crear tu video así o tocar «Cambiar» "
            "para agregarlo.",
        )
    ]


def test_what_another_text_of_the_video_says_is_not_missing() -> None:
    state = _state()
    block = _avatar(state, "Los martes a 5 pesos")
    uid = _text(state)
    _use_text(state, uid, "Ven hoy")
    assert state._clip_ai_missing_rows() == []
    CreativeState.set_clip_avatar_script.fn(state, block, "")
    assert [label for label, _ in state._clip_ai_missing_rows()] == ["Texto en pantalla"]


def test_a_datum_two_versions_lost_is_said_once_on_the_first() -> None:
    state = _state()
    block = _avatar(state)
    _use_script(state, block)
    uid = _text(state)
    _use_text(state, uid, "Ven hoy")
    assert [label for label, _ in state._clip_ai_missing_rows()] == ["Avatar 1"]


def _answer(left: int, *, subject: bool) -> Any:
    return SimpleNamespace(
        texts=(VERSION,),
        approaches=("directo",),
        left_today=left,
        subject_cap_binds=subject,
        left_today_text=text_server.left_today_text(left, subject=subject),
        prompt_version="v3",
        model_id="claude-x",
    )


@pytest.mark.parametrize(
    ("target", "left", "subject", "line"),
    [
        (vm.ON_SCREEN, 3, True, "Puedes pedir versiones 3 veces más hoy para este texto."),
        (vm.AVATAR_SCRIPT, 1, True, "Puedes pedir versiones 1 vez más hoy para este texto."),
        (vm.ON_SCREEN, 2, False, "Puedes pedir versiones 2 veces más hoy."),
        (vm.AVATAR_SCRIPT, 1, False, "Puedes pedir versiones 1 vez más hoy."),
        (vm.ON_SCREEN, 0, True, text_server.left_today_text(0, subject=True)),
        (vm.CAPTION, 2, False, "Puedes pedir versiones 2 veces más hoy para este video."),
    ],
)
def test_the_counter_in_the_editor(target: str, left: int, subject: bool, line: str) -> None:
    state = st.ClipTextAiState()
    slot = vm.slot_of("c0", target, "t1")
    state._answered(slot, vm.Card(), _answer(left, subject=subject), target, "")
    assert state.cards[slot].left_text == line


@pytest.fixture
def paid(monkeypatch: pytest.MonkeyPatch) -> list[Any]:
    """A fake model: each call runs the next of the returned list's hooks."""
    hooks: list[Any] = []

    async def ids(_self: Any) -> tuple[UUID, UUID, UUID]:
        return UUID(int=1), UUID(int=2), UUID(int=3)

    def suggest(*_ids: Any, **_asked: Any) -> Any:
        return hooks.pop(0)()

    monkeypatch.setattr(st.ClipTextAiMixin, "_ids", ids)
    monkeypatch.setattr(st, "suggest_clip_text", suggest)
    monkeypatch.setattr(st, "clip_text_on", lambda: True)
    monkeypatch.setattr(st.inbox_provider, "tenant_zone", lambda _t: ZoneInfo("UTC"))
    return hooks


def _ask(state: Any, slot: str, target: str) -> list[Any]:
    async def run() -> list[Any]:
        return [e async for e in st.ClipTextAiState.ask.fn(state, slot, "f", target, "")]

    return asyncio.run(run())


@pytest.mark.parametrize("target", [vm.AVATAR_SCRIPT, vm.ON_SCREEN])
def test_nothing_to_write_from_says_what_to_write(paid: list[Any], target: str) -> None:
    def refuse() -> Any:
        raise text_server.ClipTextRefused(text_server.TEXT_NOTHING_TO_USE)

    paid.append(refuse)
    state = st.ClipTextAiState()
    slot = vm.slot_of("c0", target, "t1")
    _ask(state, slot, target)
    assert state.cards[slot].error == (
        "Escribe arriba, en una frase, qué quieres decir y te proponemos el texto."
    )


def test_removing_while_asking_pays_once_and_shows_nothing(paid: list[Any]) -> None:
    state = st.ClipTextAiState()
    slot = vm.slot_of("c0", vm.ON_SCREEN, "t1")
    seen: list[bool] = []

    def removed_meanwhile() -> Any:
        st.ClipTextAiState.drop.fn(state, slot)
        seen.append(state.cards[slot].busy)  # the new text's button stays busy
        return _answer(3, subject=True)

    paid.append(removed_meanwhile)
    assert _ask(state, slot, vm.ON_SCREEN) == []
    card = state.cards[slot]
    assert seen == [True]
    assert (card.versions, card.busy, card.gone) == ([], False, False)
    assert card.left_text == "Puedes pedir versiones 3 veces más hoy para este texto."


def test_the_first_answer_after_a_restart_is_shown(paid: list[Any]) -> None:
    state = st.ClipTextAiState()
    slot = vm.slot_of("c0", vm.ON_SCREEN, "t1")
    # removed while asking, then the server restarted: nobody will answer that request
    state.cards = {slot: vm.Card(busy=True, token="lost", gone=True)}
    st.ClipTextAiState.load.fn(state)
    paid.append(lambda: _answer(3, subject=True))
    _ask(state, slot, vm.ON_SCREEN)
    assert [v.text for v in state.cards[slot].versions] == [VERSION]


def _scrolled_by(in_panel: bool) -> float:
    """Runs the real alignment JS over a stand-in page: the field at y=40, the side panel's
    body starting at y=130."""
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not installed")
    script = (
        "const box = (top) => ({getBoundingClientRect: () => ({top, bottom: top})});"
        "let moved = 0;"
        "const scroller = {...box(130), scrollHeight: 900, clientHeight: 400,"
        " parentElement: null, scrollBy: (o) => { moved = o.top; }};"
        f"const panel = {'scroller' if in_panel else 'null'};"
        "const field = {...box(40), parentElement: scroller,"
        " closest: (s) => s === '.q-drawer-body' ? panel : null};"
        "const document = {body: {}, getElementById: () => field};"
        "const getComputedStyle = () => ({overflowY: 'auto'});"
        "const window = {matchMedia: () => ({matches: false})};"
        + state_module._align_below_head_js("clip-text-field")
        + " align(false); console.log(moved);"
    )
    done = subprocess.run([node, "-e", script], capture_output=True, text=True, check=True)
    return float(done.stdout)


def test_the_field_stays_below_the_side_panels_head() -> None:
    assert _scrolled_by(in_panel=True) == 40 - 130 - 12
    assert _scrolled_by(in_panel=False) == 40 - 12  # as before outside a panel


@pytest.mark.parametrize(("target", "scrolls"), [(vm.ON_SCREEN, True), (vm.CAPTION, False)])
def test_going_back_brings_the_field_into_view_in_the_editor(target: str, scrolls: bool) -> None:
    card = clip_text_ai(
        st.ClipTextAiState,
        target=target,
        editor_key="c0",
        element="t1",
        text=rx.Var.create("x"),
        field_id="the-field",
    )
    rendered = str(card.render())
    at = rendered.index(vm.RESTORE_LABEL)
    handler = rendered[rendered.rindex(".undo", 0, at) : at]  # the restore button's tap
    assert ("scrollBy" in handler) is scrolls
