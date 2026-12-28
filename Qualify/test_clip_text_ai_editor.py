"""m-25367364 (PR 2): «Mejorar con IA» on the avatar's script and the on-screen texts of
the editor — the mark of where a text came from, the missing data said before «Crear» and
what never changes with the switch off. Offline: a standalone `CreativeState`, the model
never called."""

from __future__ import annotations

from typing import Any

import pytest
from qualify_api.creative import clip_avatar as server
from qualify_creative import schemas

from . import clip_avatar_vm as avatar_vm
from . import clip_text_ai_state as st
from . import clip_text_ai_vm as vm
from . import creative_provider as provider
from . import creative_state as state_module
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
    event = str(st.ClipTextAiState.undo.fn(state, slot, VERSION))
    assert "use_suggested_clip_text" in event and "false" in event.lower()


def test_the_versions_are_named_in_feminine() -> None:
    labels = vm.APPROACH_LABELS
    assert labels["llamado"] == "Invita a comprar o escribir"
    assert (labels["directo"], labels["cercano"], labels["corto"]) == (
        "Más directa",
        "Más cercana",
        "Más corta",
    )
