"""m-25112921 (PR A): the avatar block on the Clip's timeline — added from «Agregar», its
seconds by handles, the text that must fit, the rules before «Crear», and ONE call to the
server. Offline: a standalone `CreativeState`, the kinds' switches patched, the server's
service replaced by a double. Nothing is created or paid."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Iterator
from typing import Any
from uuid import UUID, uuid4

import pytest
from qualify_api.creative import queue_dispatch
from qualify_api.creative.video_pipeline import ai_parts as contract_ai
from qualify_api.creative.voice_access import default_public_voice
from qualify_creative.adapters.byteplus_speech import PUBLIC_SPANISH_VOICES

from . import ai_block_vm as ai_vm
from . import clip_avatar_vm as vm
from . import clip_editor_view as view
from . import clip_joins_vm as joins_vm
from . import creative_provider as provider
from . import creative_state as state_module
from .creative_state import CreativeState
from .test_clip_ai_parts_state import _BRAND, _ONE, _TENANT, _TWO, _described, _state
from .test_clip_editor_recipe_b6 import _session
from .test_generator_campaign import _Proxy

_ONE_KEY, _TWO_KEY = _ONE, _TWO

_ON = {"presenter": True, "animated": False}
_OFF = {"presenter": False, "animated": False}


@pytest.fixture
def avatars_on(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(state_module.clip_editor_vm, "CLIP_EDITOR_ON", True)
    monkeypatch.setattr(state_module, "clip_avatar_kinds", lambda: dict(_ON))
    # the generation queue is on (off, «Crear» waits: `test_crear_waits_…`)
    monkeypatch.setattr(provider, "queue_enabled", lambda: True)


@pytest.fixture
def avatars_off(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(state_module.clip_editor_vm, "CLIP_EDITOR_ON", True)
    monkeypatch.setattr(state_module, "clip_avatar_kinds", lambda: dict(_OFF))


def _add_avatar(state: CreativeState, at_s: float = 0.0) -> str:
    state.clip_edit_playhead = at_s
    CreativeState.open_clip_flow.fn(state, vm.KIND)
    return state.clip_edit_block


def _write(state: CreativeState, block: str, words: str) -> None:
    CreativeState.set_clip_avatar_script.fn(state, block, words)
    CreativeState.set_clip_avatar_field.fn(state, block, "prompt", "una chef sonriente")


def _row(state: CreativeState, block: str) -> dict[str, str]:
    return next(r for r in state._clip_tl_rows() if r["id"] == block)


# -- the switches off: nothing of avatars is shown, read or sent ------------------------------


@pytest.mark.usefixtures("avatars_off")
def test_switches_off_it_reads_nothing_and_the_option_says_proximamente(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def boom(*_a: Any, **_k: Any) -> Any:
        raise AssertionError("an avatar read with the switches off")

    class _Service:
        def __getattr__(self, name: str) -> Any:
            boom()

    monkeypatch.setattr(provider, "clip_avatar_service", lambda: _Service())
    monkeypatch.setattr(provider, "clip_avatar_kinds", lambda: dict(_OFF))

    state = _state()
    before = state._clip_edit_media()
    assert state.clip_avatar_add_off and state.clip_avatar_soon == "Próximamente"
    assert CreativeState.open_clip_flow.fn(state, vm.KIND) == []
    assert state.clip_avatars == [] and state._clip_avatar_placements() == []
    assert state._clip_edit_media() == before and "avatar" not in str(before)
    # the free reads return before touching `avatar_daily_left` / the database
    reads = provider.clip_avatar_reads(_TENANT, _BRAND)
    assert reads.used == 0 and reads.read
    assert vm.add_option(False, False)["label"] == "Avatar · Próximamente"
    # an entry left in the state (a switch turned off meanwhile) is never on the timeline
    state.clip_avatars = [vm.new_entry([], "presenter")]
    state.clip_sequence = [*state.clip_sequence, vm.token_of("a1")]
    assert [str(m["kind"]) for m in state._clip_tl_media()] == ["photo", "photo"]


# -- a kind of avatar switched off ------------------------------------------------------------


@pytest.mark.usefixtures("avatars_on")
def test_a_switched_off_kind_is_listed_off_and_cannot_be_chosen() -> None:
    state = _state()
    block = _add_avatar(state)
    assert [(r["kind"], r["off"]) for r in state.clip_avatar_kind_rows] == [
        ("presenter", ""),
        ("animated", "1"),
    ]
    before = [dict(a) for a in state.clip_avatars]
    CreativeState.set_clip_avatar_field.fn(state, block, "kind", "animated")
    assert state.clip_avatars == before


# -- add, seconds, the text that must fit ----------------------------------------------------


@pytest.mark.usefixtures("avatars_on")
def test_a_new_avatar_is_a_block_of_5_s_with_two_handles() -> None:
    state = _state()
    assert not state.clip_avatar_add_off and state.clip_avatar_soon == ""
    block = _add_avatar(state, 0.5)
    assert block == vm.token_of("a1")
    assert [str(m["kind"]) for m in state._clip_tl_media()] == ["photo", "avatar", "photo"]
    row = _row(state, block)
    assert row["label"] == "Avatar 1" and row["secs"] == "5 s"
    assert (row["start_min"], row["start_max"], row["end_min"], row["end_max"]) == (
        "1",
        "30",
        "1",
        "30",
    )
    # the screen's seconds are never part of what «Crear» sends
    assert vm.SECONDS_MAX == 30


@pytest.mark.usefixtures("avatars_on")
def test_the_quota_line_follows_the_words_and_never_the_bars() -> None:
    state = _state()
    state.videos_quota = 40
    block = _add_avatar(state)
    assert state.clip_avatar_chosen["quota"] == ""
    CreativeState.set_clip_avatar_script.fn(state, block, "   ")
    assert state.clip_avatar_chosen["quota"] == ""
    CreativeState.set_clip_avatar_script.fn(state, block, "Hola")
    assert state.clip_avatar_chosen["quota"] == vm.block_use_line(1)
    CreativeState.set_clip_avatar_script.fn(state, block, "a" * 90)
    assert state.clip_avatar_chosen["quota"] == vm.block_use_line(6)
    before = int(state.clip_avatar_chosen["seconds"])
    CreativeState.step_clip_avatar_seconds.fn(state, 1)
    CreativeState.step_clip_avatar_seconds.fn(state, 1)
    assert int(state.clip_avatar_chosen["seconds"]) == before + 2
    assert state.clip_avatar_chosen["quota"] == vm.block_use_line(6)


@pytest.mark.usefixtures("avatars_on")
def test_with_no_video_quota_there_is_no_quota_line() -> None:
    state = _state()
    state.videos_quota = 0  # unlimited plan, or the quota not read
    block = _add_avatar(state)
    CreativeState.set_clip_avatar_script.fn(state, block, "Hola")
    assert state.clip_avatar_chosen["quota"] == ""


@pytest.mark.usefixtures("avatars_on")
def test_the_handles_set_1_to_30_s_and_the_text_must_fit() -> None:
    state = _state()
    block = _add_avatar(state)
    _write(state, block, "x" * 160)  # a new block takes its text's estimate: 11 s
    assert _row(state, block)["secs"] == "11 s" and not _row(state, block)["warn"]
    assert state.clip_avatar_chosen["fit"] == "Tu texto dura unos 11 s. El tiempo se ajusta solo."
    assert state._clip_edit_problem()[0] == ""
    # the end bar to 5 s: the text no longer fits — a warning, and «Crear» waits
    CreativeState.drop_clip_block.fn(state, block, "end", 5.0)
    # the block lasts what its text lasts (11 s); the bars are the time to speak (5 s)
    assert _row(state, block)["secs"] == "11 s" and _row(state, block)["warn"] == "1"
    assert state.clip_avatars[0]["seconds"] == "5"
    words = "El texto del avatar 1 dura unos 11 s. Acórtalo o estira el bloque."
    assert (
        state.clip_avatar_chosen["long"] == "Tu texto dura unos 11 s. Acórtalo o estira el bloque."
    )
    assert state.clip_avatar_chosen["give"] == "11"
    assert state.clip_avatar_chosen["give_label"] == "Darle 11 s"
    assert state._clip_edit_problem() == (words, "warn")
    assert state.clip_avatar_problem_uid == "a1"
    # «Darle 11 s»: the time to speak becomes the text's, and «Crear» is free again
    CreativeState.give_clip_avatar_seconds.fn(state)
    assert state.clip_avatars[0]["seconds"] == "11" and state._clip_edit_problem()[0] == ""
    CreativeState.drop_clip_block.fn(state, block, "end", 5.0)
    # a key's steps and Escape: the seconds go back
    CreativeState.drop_clip_block.fn(state, block, "step", 7.0)
    CreativeState.drop_clip_block.fn(state, block, "undo", 0.0)
    assert state.clip_avatars[0]["seconds"] == "5"
    # the bars never pass 30 s, nor go under 1 s
    CreativeState.drop_clip_block.fn(state, block, "end", 99.0)
    assert int(state.clip_avatars[0]["seconds"]) <= 30
    CreativeState.drop_clip_block.fn(state, block, "start", 0.0)
    assert state.clip_avatars[0]["seconds"] == "1"


@pytest.mark.usefixtures("avatars_on")
def test_remove_and_move_keep_the_order_of_the_clip() -> None:
    state = _state()
    block = _add_avatar(state, 0.5)
    _write(state, block, "Hola")
    CreativeState.drop_clip_block.fn(state, block, "move", 0)
    assert [str(m["kind"]) for m in state._clip_tl_media()] == ["avatar", "photo", "photo"]
    CreativeState.clip_block_action.fn(state, "Quitar")
    assert state.clip_avatars == [] and block not in state.clip_sequence
    assert [str(m["kind"]) for m in state._clip_tl_media()] == ["photo", "photo"]


# -- the rules before «Crear» ----------------------------------------------------------------


@pytest.mark.usefixtures("avatars_on")
def test_a_script_is_needed_and_the_days_cap_and_smoke_are_said_first() -> None:
    state = _state()
    block = _add_avatar(state, 0.5)
    assert state._clip_edit_problem() == ("Escribe lo que dirá el avatar 1.", "warn")
    assert state.clip_avatar_problem_uid == "a1"
    _write(state, block, "Hola, hoy hay 2×1")
    assert state._clip_edit_problem()[0] == ""
    # today's cap already spent
    state._clip_avatar_used, state._clip_avatar_cap, state._clip_avatar_read = 3, 3, True
    assert "avatares" in state._clip_edit_problem()[0]
    state._clip_avatar_used = 0
    # «Humo» over the avatar
    state.clip_effect_uses = [
        {"uid": "u1", "effect_id": "humo_capa", "start": 2.0, "end": 6.0, "lane": 0, "blocks": []}
    ]
    assert state._clip_edit_problem()[0] == vm.server.AVATAR_EFFECT_TEXT


@pytest.mark.usefixtures("avatars_on")
def test_a_part_that_follows_the_previous_one_cannot_go_after_an_avatar(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(contract_ai.CLIP_AI_PARTS_SWITCH, "on")
    state = _state()
    avatar = _add_avatar(state, 0.5)
    _write(state, avatar, "Hola")
    state.clip_edit_playhead = 2.5  # inside the avatar (2-7 s): the part goes right after it
    CreativeState.open_clip_flow.fn(state, ai_vm.ADD_KEY)
    part = state.clip_edit_block
    _described(state, part)
    kinds = [str(m["kind"]) for m in state._clip_tl_media()]
    assert kinds.index("avatar") + 1 == kinds.index("ai")
    # `plan_cached` over a timeline with an avatar's placeholder key: it answers, no error
    assert state._clip_refs_plan()["parts"] is not None
    plan = state._clip_ai_plan(part)
    state._clip_ai_put(part, {**plan, "mode": "extend"})
    assert vm.EXTEND_AFTER_AVATAR in (state._clip_edit_problem()[0], str(state._clip_ai_problems()))
    # the avatars count among the 6 children of the AI
    assert ai_vm.add_reason([{}] * 3, other_ai_children=0, avatars=6) != ""


# -- «Crear»: ONE call -----------------------------------------------------------------------


class _Service:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []

    def create_clip_with_ai_parts(self, **kwargs: Any) -> Any:
        self.calls.append(("ai_parts", kwargs))
        return type("Made", (), {"clip_id": uuid4()})()

    def create_clip_with_blocks(self, **kwargs: Any) -> Any:
        self.calls.append(("blocks", kwargs))
        return type("Made", (), {"clip_id": uuid4()})()


@pytest.mark.usefixtures("avatars_on")
def test_crear_sends_avatars_and_ai_parts_in_one_call(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(contract_ai.CLIP_AI_PARTS_SWITCH, "on")
    state = _state()
    avatar = _add_avatar(state, 0.5)  # between the two photos
    _write(state, avatar, "Hola, hoy hay 2×1")
    # the avatar only: `create_clip_with_blocks`, the placeholders left out of the brief
    placements = state._clip_avatar_placements()
    assert len(placements) == 1 and placements[0]["at"] == 1
    assert placements[0]["block"]["kind"] == "presenter"
    assert placements[0]["block"]["script"] == "Hola, hoy hay 2×1"
    media = state._clip_edit_media()
    assert not any(str(s["key"]).startswith(vm.PLACEHOLDER_PREFIX) for s in media["segments"])  # type: ignore[union-attr]
    form = state._generator_form()
    service = _Service()
    clip = provider.submit_clip_blocks_brief(
        _TENANT,
        _BRAND,
        UUID(int=7),
        avatar_blocks=placements,
        service=service,
        **form,
    )
    assert isinstance(clip, UUID)
    ((name, sent),) = service.calls
    assert name == "blocks" and len(sent["blocks"]) == 1 and sent["blocks"][0].at == 1
    # an AI part too: ONE call to `create_clip_with_ai_parts`, the avatar among its blocks
    state.clip_edit_playhead = 0.0
    CreativeState.open_clip_flow.fn(state, ai_vm.ADD_KEY)
    _described(state, state.clip_edit_block)
    form = state._generator_form()
    placements = state._clip_avatar_placements()
    service = _Service()
    provider.submit_clip_blocks_brief(
        _TENANT,
        _BRAND,
        UUID(int=7),
        avatar_blocks=placements,
        service=service,
        **form,
    )
    ((name, sent),) = service.calls
    assert name == "ai_parts" and len(sent["avatar_blocks"]) == 1
    assert len(sent["brief"].media.ai_parts) == 1
    assert placements[0]["at"] == 2  # the AI part's stretch counts as the owner's


@pytest.mark.usefixtures("avatars_on")
def test_the_preview_marks_the_avatar_until_it_is_made() -> None:
    state = _state()
    _add_avatar(state, 0.5)
    sequence = state._clip_sequence(guides=False)
    block = next(b for b in sequence.blocks if b.kind == "ai")
    assert block.label == vm.name_of(1) == "Avatar 1"
    assert block.mark == "Avatar 1 · se crea al tocar «Crear»" and block.url == ""


# -- the time follows the text until the owner sizes the block by hand -------------------------


def _script(state: CreativeState, block: str, words: str) -> None:
    CreativeState.set_clip_avatar_script.fn(state, block, words)


def _seconds(state: CreativeState) -> str:
    return str(vm.seconds_of(state.clip_avatars[0]))


@pytest.mark.usefixtures("avatars_on")
def test_the_time_keeps_growing_with_the_text_typed_after_a_pause() -> None:
    state = _state()
    block = _add_avatar(state)
    _script(state, block, "Hola")  # the field sends what is written after a short pause
    assert _seconds(state) == "1"
    _script(state, block, "x" * 60)
    assert _seconds(state) == "4"
    assert not state.clip_avatar_chosen["long"] and not _row(state, block)["warn"]


@pytest.mark.usefixtures("avatars_on")
def test_the_time_goes_down_with_the_text_and_back_to_5_s_without_one() -> None:
    state = _state()
    block = _add_avatar(state)
    _script(state, block, "x" * 150)
    assert _seconds(state) == "10"
    _script(state, block, "x" * 30)
    assert _seconds(state) == "2"
    _script(state, block, "   ")
    assert _seconds(state) == "5"
    _script(state, block, "x" * 120)
    assert _seconds(state) == "8"


@pytest.mark.usefixtures("avatars_on")
def test_a_time_set_with_the_buttons_is_no_longer_moved_by_the_text() -> None:
    state = _state()
    block = _add_avatar(state)
    _script(state, block, "x" * 60)  # 4 s
    CreativeState.step_clip_avatar_seconds.fn(state, 1)  # 5 s, the default on purpose
    assert _seconds(state) == "5"
    _script(state, block, "x" * 160)
    assert _seconds(state) == "5" and state.clip_avatar_chosen["long"]
    _script(state, block, "")
    _script(state, block, "Hola")
    assert _seconds(state) == "5"


@pytest.mark.usefixtures("avatars_on")
@pytest.mark.parametrize("what", ["start", "end"])
def test_a_time_set_by_dragging_a_bar_is_no_longer_moved_by_the_text(what: str) -> None:
    state = _state()
    block = _add_avatar(state)
    CreativeState.drop_clip_block.fn(state, block, what, 9.0)
    CreativeState.drop_clip_block.fn(state, block, what, 5.0)
    _script(state, block, "x" * 160)
    assert _seconds(state) == "5"


@pytest.mark.usefixtures("avatars_on")
def test_a_drag_or_keys_that_end_where_they_began_do_not_count() -> None:
    state = _state()
    block = _add_avatar(state)
    CreativeState.drop_clip_block.fn(state, block, "end", 5.0)  # dropped where it started
    # the keys, then Escape
    CreativeState.drop_clip_block.fn(state, block, "step", 6.0)
    CreativeState.drop_clip_block.fn(state, block, "step", 7.0)
    CreativeState.drop_clip_block.fn(state, block, "undo", 0.0)
    # the keys up and down again, then the focus leaves
    CreativeState.drop_clip_block.fn(state, block, "step", 6.0)
    CreativeState.drop_clip_block.fn(state, block, "step", 5.0)
    CreativeState.drop_clip_block.fn(state, block, "settle-end", 0.0)
    _script(state, block, "x" * 160)
    assert _seconds(state) == "11"
    # keys that do move the bar count
    CreativeState.drop_clip_block.fn(state, block, "step", 12.0)
    CreativeState.drop_clip_block.fn(state, block, "settle-end", 0.0)
    _script(state, block, "Hola")
    assert _seconds(state) == "12"


@pytest.mark.usefixtures("avatars_on")
def test_darle_makes_the_block_follow_its_text_again() -> None:
    state = _state()
    block = _add_avatar(state)
    _script(state, block, "x" * 160)  # 11 s
    CreativeState.drop_clip_block.fn(state, block, "end", 5.0)
    CreativeState.give_clip_avatar_seconds.fn(state)
    assert _seconds(state) == "11"
    _script(state, block, "x" * 240)
    assert _seconds(state) == "16"


@pytest.mark.usefixtures("avatars_on")
def test_a_following_block_is_not_cut_by_the_videos_room_and_is_free_when_it_opens() -> None:
    state = _state()
    first = _add_avatar(state)
    _write(state, first, "x" * 450)  # 30 s
    second = _add_avatar(state)  # 4 s of photos and 30 s of the first: 26 s are left
    _write(state, second, "x" * 450)
    assert state.clip_avatar_chosen["seconds"] == "30" and not state.clip_avatar_chosen["long"]
    state._clip_remove_avatar(first)  # room opens after the text was written
    assert state._clip_edit_problem()[0] == "" and not _row(state, second)["warn"]


@pytest.mark.usefixtures("avatars_on")
def test_a_following_block_without_text_has_5_s_however_full_the_video_was() -> None:
    state = _state()
    first = _add_avatar(state)
    _write(state, first, "x" * 450)
    second = _add_avatar(state)
    _write(state, second, "x" * 450)  # 64 s of video
    _script(state, second, "")
    assert vm.seconds_of(state._clip_avatar_entry(second)) == 5
    state._clip_remove_avatar(first)
    assert vm.seconds_of(state._clip_avatar_entry(second)) == 5


def _panel(state: CreativeState) -> tuple[str, str, str, str]:
    row = state.clip_avatar_chosen
    return row["fit"], row["used"], row["help"], row["long"]


@pytest.mark.usefixtures("avatars_on")
def test_the_panel_says_the_time_follows_the_text_without_and_with_one() -> None:
    state = _state()
    block = _add_avatar(state)
    help_line = "De 1 a 30 s. También puedes arrastrar sus barras en la línea de tiempo."
    assert _panel(state) == ("El tiempo se ajusta solo a lo que escribas.", "", help_line, "")
    _script(state, block, "x" * 60)
    assert _panel(state) == (
        "Tu texto dura unos 4 s. El tiempo se ajusta solo.",
        "",
        help_line,
        "",
    )


@pytest.mark.usefixtures("avatars_on")
def test_one_second_of_text_is_said_without_unos_and_two_keep_it() -> None:
    state = _state()
    block = _add_avatar(state)
    _script(state, block, "Hola")
    assert state.clip_avatar_chosen["fit"] == "Tu texto dura 1 s. El tiempo se ajusta solo."
    _script(state, block, "x" * 30)
    assert state.clip_avatar_chosen["fit"] == "Tu texto dura unos 2 s. El tiempo se ajusta solo."
    CreativeState.step_clip_avatar_seconds.fn(state, 1)  # by hand: 3 s
    assert state.clip_avatar_chosen["used"] == "Llevas unos 2 s de 3 s."
    _script(state, block, "Hola")
    assert state.clip_avatar_chosen["used"] == "Llevas 1 s de 3 s."


@pytest.mark.usefixtures("avatars_on")
def test_the_panel_says_the_owner_chose_the_time() -> None:
    state = _state()
    block = _add_avatar(state)
    _script(state, block, "x" * 60)
    CreativeState.step_clip_avatar_seconds.fn(state, 1)
    assert _panel(state) == (
        "Caben unos 75 caracteres en 5 s",
        "Llevas unos 4 s de 5 s.",
        "Tú elegiste este tiempo: ya no cambia con el texto.",
        "",
    )


@pytest.mark.usefixtures("avatars_on")
@pytest.mark.parametrize("by_hand", [False, True])
def test_a_text_past_the_ceiling_says_there_is_no_more_time(by_hand: bool) -> None:
    state = _state()
    block = _add_avatar(state)
    if by_hand:
        CreativeState.step_clip_avatar_seconds.fn(state, 1)
    _write(state, block, "x" * 600)  # 40 s: more than the 30 s a block can give
    fit, used, help_line, long = _panel(state)
    assert (fit, used) == ("", "")
    assert long == "Tu texto dura unos 40 s y no cabe más tiempo. Acórtalo."
    assert state.clip_avatar_chosen["give"] == ""
    assert help_line == (vm.BY_HAND_HELP if by_hand else vm.SECONDS_HELP)
    assert state._clip_edit_problem() == (
        "El texto del avatar 1 dura unos 40 s y no cabe más tiempo. Acórtalo.",
        "warn",
    )


@pytest.mark.usefixtures("avatars_on")
def test_an_entry_saved_before_the_mark_keeps_its_time_only_if_it_has_a_text() -> None:
    state = _state()
    block = _add_avatar(state)
    old = {k: v for k, v in state.clip_avatars[0].items() if k != vm.BY_HAND}
    state.clip_avatars = [{**old, "script": "Hola", "seconds": "7"}]
    _script(state, block, "x" * 160)
    assert _seconds(state) == "7"
    state.clip_avatars = [{**old, "script": "", "seconds": "7"}]
    _script(state, block, "Hola")
    _script(state, block, "x" * 160)
    assert _seconds(state) == "11"


def test_the_mark_never_travels_to_the_server() -> None:
    entry = {**vm.new_entry([], "presenter"), vm.BY_HAND: "1"}
    assert vm.BY_HAND not in vm.request_fields(entry)


# -- the block fits its text; the joins; the queue --------------------------------------------


@pytest.mark.usefixtures("avatars_on")
def test_a_text_on_the_track_reaches_the_server_at_the_same_second() -> None:
    state = _state()
    block = _add_avatar(state, 0.5)  # photo 0-2 s, the avatar, photo
    # a 4 s text (60 characters) with 10 s of time to speak: the block lasts 4 s
    CreativeState.set_clip_avatar_script.fn(state, block, "x" * 60)
    CreativeState.drop_clip_block.fn(state, block, "end", 10.0)
    assert state.clip_avatars[0]["seconds"] == "10" and _row(state, block)["secs"] == "4 s"
    state.clip_text_uses = [
        {
            "uid": "t1",
            "text": "2×1 hoy",
            "place": "top",
            "start": 5.0,
            "end": 7.0,
            "blocks": [],
            "fade": 0.5,
        }
    ]
    sequence = state._clip_sequence(guides=False)
    assert sequence.total == pytest.approx(8.0)  # 2 + 4 + 2: what the server builds
    layer = state._clip_edit_media()["text_layers"][0]  # type: ignore[index]
    assert (layer["start_s"], layer["end_s"]) == (5.0, 7.0)
    assert (sequence.texts[0].start, sequence.texts[0].end) == (5.0, 7.0)


@pytest.mark.usefixtures("avatars_on")
def test_a_stretch_after_an_avatar_enters_with_a_cut(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(joins_vm.JOINS_SWITCH, "on")
    state = _state()
    block = _add_avatar(state, 0.5)
    _write(state, block, "Hola")
    CreativeState.drop_clip_block.fn(state, block, "move", 0)  # the avatar first
    ids = [str(m["id"]) for m in state._clip_tl_media()]
    assert ids[0] == block
    state.clip_block_joins = {ids[1]: joins_vm.FADE}  # a fade on the stretch after it
    segments = state._clip_edit_media()["segments"]
    assert [s["key"] for s in segments] == [_ONE_KEY, _TWO_KEY]  # type: ignore[index]
    assert all("transition_in" not in s for s in segments)  # type: ignore[union-attr]


# -- «Crear»: what is charged, once ------------------------------------------------------------


def _crear_setup(monkeypatch: pytest.MonkeyPatch) -> tuple[_Service, list[str]]:
    _session(monkeypatch)
    service = _Service()
    monkeypatch.setattr(provider, "clip_blocks_service", lambda: service)
    plain: list[str] = []
    monkeypatch.setattr(
        state_module, "submit_brief", lambda *a, **k: plain.append("plain") or uuid4()
    )
    return service, plain


async def _crear(state: CreativeState) -> None:
    async for _ in CreativeState.submit_generator_form.fn(_Proxy(state)):
        pass


@pytest.mark.usefixtures("avatars_on")
async def test_crear_with_an_avatar_makes_one_call_and_a_second_tap_none(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service, plain = _crear_setup(monkeypatch)
    state = _state()
    block = _add_avatar(state, 0.5)
    _write(state, block, "Hola, hoy hay 2×1")
    assert state._form_problem() == ""
    await _crear(state)
    assert state.create_error == "" and plain == []
    ((name, sent),) = service.calls
    assert name == "blocks" and len(sent["blocks"]) == 1
    # a second tap while the first is still going: nothing is called, nothing charged
    state.is_submitting = True
    await _crear(state)
    assert len(service.calls) == 1 and plain == []


@pytest.mark.usefixtures("avatars_on")
async def test_crear_without_avatars_is_the_plain_brief(monkeypatch: pytest.MonkeyPatch) -> None:
    service, plain = _crear_setup(monkeypatch)
    state = _state()
    assert state._form_problem() == ""
    await _crear(state)
    assert service.calls == [] and plain == ["plain"]


@pytest.mark.usefixtures("avatars_on")
async def test_crear_waits_for_a_text_that_lasts_longer_than_its_time(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service, plain = _crear_setup(monkeypatch)
    state = _state()
    block = _add_avatar(state, 0.5)
    _write(state, block, "x" * 160)
    CreativeState.drop_clip_block.fn(state, block, "end", 5.0)
    words = "El texto del avatar 1 dura unos 11 s. Acórtalo o estira el bloque."
    assert state._form_problem() == words
    await _crear(state)
    assert state.create_error == words and service.calls == [] and plain == []


async def test_crear_waits_while_the_generation_queue_is_off(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # with the queue off the server would make and charge the avatar inline: nothing is sent
    monkeypatch.setattr(state_module.clip_editor_vm, "CLIP_EDITOR_ON", True)
    monkeypatch.setattr(state_module, "clip_avatar_kinds", lambda: dict(_ON))
    monkeypatch.setattr(provider, "queue_enabled", lambda: False)
    service, plain = _crear_setup(monkeypatch)
    state = _state()
    block = _add_avatar(state, 0.5)
    _write(state, block, "Hola, hoy hay 2×1")
    assert state._form_problem() == provider.QUEUE_OFF_TEXT
    assert state.clip_edit_problem == [provider.QUEUE_OFF_TEXT, "info"]
    await _crear(state)
    assert state.create_error == provider.QUEUE_OFF_TEXT
    assert service.calls == [] and plain == []
    # the words are the server's own (it refuses with them before charging: its tests cover that)
    assert provider.QUEUE_OFF_TEXT == queue_dispatch.QUEUE_OFF_TEXT
    assert state_module.QUEUE_OFF_TEXT is queue_dispatch.QUEUE_OFF_TEXT


# -- live-test fixes: one notice, true words, the reason of a stopped button -------------------


@pytest.mark.usefixtures("avatars_on")
def test_the_full_children_cap_is_said_once(monkeypatch: pytest.MonkeyPatch) -> None:
    state, with_avatar = _state(), _state()
    _add_avatar(with_avatar, 0.5)
    monkeypatch.setattr(ai_vm, "add_reason", lambda *a, **k: ai_vm.FULL_AI_LINE)
    monkeypatch.setattr(CreativeState, "_clip_ai_on", lambda self: True)
    monkeypatch.setattr(CreativeState, "_clip_avatar_add_off", lambda self: vm.FULL_CHILDREN_LINE)
    # six AI parts, no avatar: the AI part's own line, alone
    assert state.clip_tl_add_note == ai_vm.FULL_AI_LINE
    # an avatar on the timeline: the line that names parts and avatars, alone
    assert with_avatar.clip_tl_add_note == vm.FULL_CHILDREN_LINE


def test_the_words_about_trying_a_part_and_the_animated_help_are_true() -> None:
    assert ai_vm.AI_CREATE_BUILT
    assert ai_vm.TRY_OFF_LINE == (
        "Por ahora no puedes probar una parte sola. Se crea con todo tu video al tocar «Crear»."
    )
    assert vm.KIND_HELP[vm.ANIMATED] == "El avatar de tu marca se mueve y dice lo que escribas."
    for line in (ai_vm.TRY_OFF_LINE, vm.KIND_HELP[vm.ANIMATED]):
        assert "no podemos crear" not in line and "personaje" not in line


def test_a_stopped_plus_says_why() -> None:
    assert vm.plus_why(30, 40.0, block_s=30) == "30 s es lo más que puede hablar un avatar."
    # 25 s of the video's 60 are left: the block is at 5 s of its own and the rest is taken
    assert vm.plus_why(30, 60.0, block_s=30) == vm.MAX_LINE_SECONDS
    assert vm.plus_why(10, 60.0, block_s=10) == "Tu video ya llega a 60 s, el máximo."
    assert vm.plus_why(10, 50.0, block_s=10) == ""
    assert vm.MIN_LINE == "1 s es lo menos que puede hablar un avatar."


@pytest.mark.usefixtures("avatars_on")
def test_the_panel_buttons_off_carry_their_reason() -> None:
    state = _state()
    block = _add_avatar(state, 0.5)
    row = state.clip_avatar_chosen
    assert row["plus_off"] == "" and row["step_why"] == "" and row["minus_off"] == ""
    CreativeState.drop_clip_block.fn(state, block, "end", 30.0)
    row = state.clip_avatar_chosen
    assert row["plus_off"] == "1" and row["step_why"] in (vm.MAX_LINE_SECONDS, vm.VIDEO_FULL_LINE)
    # the video already at 60 s: the room that is left is why it stops
    state.clip_avatars = [{**state.clip_avatars[0], "seconds": "5"}]
    CreativeState.drop_clip_block.fn(state, block, "end", 1.0)
    assert state.clip_avatar_chosen["minus_off"] == "1"
    assert state.clip_avatar_chosen["step_why"] == vm.MIN_LINE


# -- Generar's order, on every path ------------------------------------------------------------


def _run_generar(
    state: CreativeState, mp: pytest.MonkeyPatch, service: _Service, order: list[str]
) -> None:
    """Run the real `submit_generator_form` and note, in `order`, the prompt preview it
    yields and each creation it makes (plain brief or the blocks' call)."""
    _session(mp)
    mp.setattr(provider, "clip_blocks_service", lambda: service)
    mp.setattr(state_module, "submit_brief", lambda *a, **k: order.append("create") or uuid4())
    original = service.create_clip_with_blocks

    def blocks(**kwargs: Any) -> Any:
        order.append("create")
        return original(**kwargs)

    service.create_clip_with_blocks = blocks  # type: ignore[method-assign]

    async def go() -> None:
        async for event in CreativeState.submit_generator_form.fn(_Proxy(state)):
            if event is CreativeState.preview_prompt:
                order.append("preview_prompt")

    asyncio.run(go())


def _generar_order(*, with_avatar: bool) -> list[str]:
    """What Generar does, in order, with the plain brief or with an avatar."""
    order: list[str] = []
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(state_module.clip_editor_vm, "CLIP_EDITOR_ON", True)
        mp.setattr(state_module, "clip_avatar_kinds", lambda: dict(_ON))
        mp.setattr(provider, "queue_enabled", lambda: True)
        state = _state()
        if with_avatar:
            block = _add_avatar(state, 0.5)
            _write(state, block, "Hola, hoy hay 2×1")
        _run_generar(state, mp, _Service(), order)
    return order


def _generar_blocked_by_template() -> list[str]:
    """A template the router cannot make: what gets created ([] = nothing)."""
    created: list[str] = []
    with pytest.MonkeyPatch.context() as mp:
        _session(mp)
        mp.setattr(state_module, "submit_brief", lambda *a, **k: created.append("x") or uuid4())

        async def blocked(self: CreativeState, form: dict[str, object]) -> str:
            return "no se puede"

        mp.setattr(CreativeState, "_template_blocker", blocked)
        state = CreativeState()
        state.choose_category("template")
        state.brief_topic = "Promo"
        state.media_product_keys = ["uploads/t/a.jpg", "uploads/t/b.jpg"]

        async def go() -> None:
            async for _ in CreativeState.submit_generator_form.fn(_Proxy(state)):
                pass

        asyncio.run(go())
        assert state.create_error.endswith("no se puede") and not state.is_submitting
    return created


# -- the free reads: nothing with the switches off ---------------------------------------------


@pytest.mark.usefixtures("avatars_off")
async def test_the_mount_reads_nothing_with_the_switches_off(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def boom(*_a: Any, **_k: Any) -> Any:
        raise AssertionError("an avatar read with the switches off")

    monkeypatch.setattr(state_module, "clip_avatar_reads", boom)

    async def no_ids(self: CreativeState) -> None:
        boom()

    monkeypatch.setattr(CreativeState, "_session_ids", no_ids)

    class _Auth:
        session_tenant_id = str(_TENANT)

    async def get_state(self: CreativeState, _cls: Any) -> _Auth:
        return _Auth()

    monkeypatch.setattr(CreativeState, "get_state", get_state, raising=False)
    state = _state()
    # the mount remembers the business and chains no avatar read
    assert await CreativeState.remember_clip_tenant.fn(state) == []
    assert state._clip_session_tenant == str(_TENANT)
    # and the read itself returns before the session or the database
    await CreativeState.load_clip_avatar_reads.fn(_Proxy(state))
    assert not state._clip_avatar_read


# -- «Elige la voz»: each avatar has its own voice ---------------------------------------------


def _voice_sent(state: CreativeState, at: int = 0) -> str | None:
    return state._clip_avatar_placements()[at]["block"]["voice_id"]


def _other_voice(gender: str) -> str:
    """A listed voice of `gender` that is not the recommended one."""
    return next(
        v["id"]
        for v in PUBLIC_SPANISH_VOICES
        if v["gender"] == gender and v["id"] != default_public_voice()
    )


def _pick(state: CreativeState, block: str, value: str) -> None:
    CreativeState.set_clip_avatar_voice.fn(state, block, value)


@pytest.mark.usefixtures("avatars_on")
def test_the_recommended_voice_comes_chosen_and_sends_no_voice_id() -> None:
    state = _state()
    block = _add_avatar(state)
    _write(state, block, "Hola")
    assert state.clip_avatar_chosen["voice"] == vm.VOICE_PICK_DEFAULT
    assert _voice_sent(state) is None
    # back to the recommended one after another
    _pick(state, block, _other_voice("male"))
    _pick(state, block, vm.VOICE_PICK_DEFAULT)
    assert state.clip_avatar_chosen["voice"] == vm.VOICE_PICK_DEFAULT
    assert _voice_sent(state) is None


@pytest.mark.usefixtures("avatars_on")
def test_each_avatar_keeps_and_sends_its_own_voice() -> None:
    state = _state()
    first = _add_avatar(state)
    _write(state, first, "Hola")
    second = _add_avatar(state, 99.0)
    _write(state, second, "Chao")
    man, woman = _other_voice("male"), _other_voice("female")
    _pick(state, first, man)
    assert _voice_sent(state, 0) == man and _voice_sent(state, 1) is None
    _pick(state, second, woman)
    assert (_voice_sent(state, 0), _voice_sent(state, 1)) == (man, woman)
    state.clip_edit_block = first
    assert state.clip_avatar_chosen["voice"] == man


@pytest.mark.usefixtures("avatars_on")
@pytest.mark.parametrize("value", ["", "brand", "made-up-voice"])
def test_a_voice_outside_the_list_is_ignored(value: str) -> None:
    state = _state()
    block = _add_avatar(state)
    _write(state, block, "Hola")
    man = _other_voice("male")
    _pick(state, block, man)
    before = [dict(a) for a in state.clip_avatars]
    _pick(state, block, value)
    assert state.clip_avatars == before and _voice_sent(state) == man


@pytest.mark.usefixtures("avatars_on")
@pytest.mark.parametrize("stored", [None, "brand", "made-up-voice"])
def test_an_entry_without_a_listed_voice_shows_and_sends_the_recommended(
    stored: str | None,
) -> None:
    state = _state()
    block = _add_avatar(state)
    _write(state, block, "Hola")
    entry = {k: v for k, v in state.clip_avatars[0].items() if k != "voice"}
    state.clip_avatars = [entry if stored is None else {**entry, "voice": stored}]
    assert state.clip_avatar_chosen["voice"] == vm.VOICE_PICK_DEFAULT
    assert _voice_sent(state) is None


@pytest.mark.usefixtures("avatars_on")
def test_changing_the_voice_moves_no_seconds_nor_the_quota() -> None:
    state = _state()
    state.videos_quota = 40
    block = _add_avatar(state)
    _write(state, block, "Hola, hoy hay 2×1 en combos")

    def timing() -> tuple[object, ...]:
        row = state.clip_avatar_chosen
        return (row["seconds"], row["quota"], state.clip_avatars[0][vm.BY_HAND])

    before = timing()
    _pick(state, block, _other_voice("male"))
    assert timing() == before


def test_the_recommended_option_names_the_voice_the_server_uses(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for gender, word in (("female", "mujer"), ("male", "hombre")):
        voice_id = default_public_voice(gender)
        name = next(v["name"] for v in PUBLIC_SPANISH_VOICES if v["id"] == voice_id)
        monkeypatch.setattr(vm, "default_public_voice", lambda i=voice_id: i)
        assert vm.recommended_voice_label() == f"Voz recomendada · {name} ({word})"


def test_the_voices_are_grouped_by_woman_and_man_from_the_servers_list() -> None:
    groups = vm.voice_groups(provider.public_voices())
    assert [label for label, _ in groups] == ["Mujer", "Hombre"]
    assert [v["id"] for _, voices in groups for v in voices] == [
        v["id"]
        for gender in ("female", "male")
        for v in PUBLIC_SPANISH_VOICES
        if v["gender"] == gender
    ]


def test_every_voice_says_its_gender_and_the_help_says_to_match_it() -> None:
    words = {"female": "mujer", "male": "hombre"}
    shown = {
        v["id"]: v["name"]
        for _, voices in vm.voice_groups(provider.public_voices())
        for v in voices
    }
    assert shown == {
        v["id"]: f"{v['name']} · {v['style']} ({words[v['gender']]})" for v in PUBLIC_SPANISH_VOICES
    }
    assert vm.VOICE_HELP == (
        "Si tu avatar es hombre, elige una voz de hombre. "
        "La escucharás cuando el avatar esté creado."
    )
    drawn = list(_drawn(view._avatar_panel().render()))
    assert set(shown.values()) <= set(drawn)


@pytest.mark.usefixtures("avatars_on")
def test_each_voice_stays_with_its_avatar_through_kind_move_and_remove(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        state_module, "clip_avatar_kinds", lambda: {"presenter": True, "animated": True}
    )
    state = _state()
    first = _add_avatar(state)
    _write(state, first, "Hola")
    second = _add_avatar(state, 99.0)
    _write(state, second, "Chao")
    man, woman = _other_voice("male"), _other_voice("female")
    _pick(state, first, man)
    _pick(state, second, woman)

    def sent() -> list[tuple[str, str, str | None]]:
        return [
            (p["block"]["script"], p["block"]["kind"], p["block"]["voice_id"])
            for p in state._clip_avatar_placements()
        ]

    # the animated avatar sends its voice too, and going back keeps it
    CreativeState.set_clip_avatar_field.fn(state, first, "kind", "animated")
    assert sent() == [("Hola", "animated", man), ("Chao", "presenter", woman)]
    CreativeState.set_clip_avatar_field.fn(state, first, "kind", "presenter")
    assert sent() == [("Hola", "presenter", man), ("Chao", "presenter", woman)]
    CreativeState.drop_clip_block.fn(state, second, "move", 0)
    assert sent() == [("Chao", "presenter", woman), ("Hola", "presenter", man)]
    state.clip_edit_block = second
    CreativeState.clip_block_action.fn(state, "Quitar")
    assert sent() == [("Hola", "presenter", man)]
    third = _add_avatar(state, 99.0)
    assert state.clip_avatar_chosen["voice"] == vm.VOICE_PICK_DEFAULT
    _write(state, third, "Ven")
    assert sent() == [("Hola", "presenter", man), ("Ven", "presenter", None)]


def _drawn(node: object) -> Iterator[str]:
    """Every text and prop of a rendered tree (the texts decoded: accents come escaped)."""
    if isinstance(node, dict):
        if "contents" in node and str(node["contents"]).startswith('"'):
            yield json.loads(node["contents"])
        node = list(node.values())
    if isinstance(node, list):
        for child in node:
            yield from _drawn(child)
    elif isinstance(node, str):
        yield node


def test_the_panel_draws_the_voice_selector_with_its_label_and_help() -> None:
    drawn = list(_drawn(view._avatar_panel().render()))
    assert vm.VOICE_LABEL in drawn and vm.VOICE_HELP in drawn
    assert vm.recommended_voice_label() in drawn
    # the label points at the field
    assert f'htmlFor:"{vm.VOICE_FIELD_ID}"' in drawn and f'id:"{vm.VOICE_FIELD_ID}"' in drawn
