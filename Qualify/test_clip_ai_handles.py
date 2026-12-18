"""m-25205615 (D9, «antes de crear»): the seconds bars of an AI part not created yet — the
words and rules (`ai_block_vm`) and the state (`CreativeState`): one way to change the
seconds, what follows, the joins that stop fitting, the live lines and the accessible
value. Offline, `.fn` handlers on a standalone state, nothing is created or paid."""

from __future__ import annotations

import json

import pytest
from qualify_api.creative.video_pipeline import ai_parts as contract_ai
from qualify_api.creative.video_pipeline import recipe as server_recipe

from . import ai_block_vm as vm
from . import clip_editor_vm
from . import clip_joins_vm as joins
from .creative_state import CreativeState
from .test_clip_ai_parts_state import _add, _kinds, _state
from .ui import timeline_vm


@pytest.fixture
def bars_on(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(clip_editor_vm, "CLIP_EDITOR_ON", True)
    monkeypatch.setenv(contract_ai.CLIP_AI_PARTS_SWITCH, "on")
    monkeypatch.setenv(joins.JOINS_SWITCH, "on")


def _row(state: CreativeState) -> dict[str, str]:
    (row,) = [r for r in state.clip_tl_media_rows if r["kind"] == "ai"]
    return row


def _row_of(state: CreativeState, block: str) -> dict[str, str]:
    (row,) = [r for r in state.clip_tl_media_rows if r["id"] == block]
    return row


def _seconds(state: CreativeState) -> int:
    return int(state.clip_ai_parts[0]["plan"]["seconds"])


# -- the words (pure) -------------------------------------------------------------------------


def test_the_bars_words_are_constants_here_and_the_script_has_none() -> None:
    words = json.loads(timeline_vm.AI_SECONDS_WORDS)
    assert words["below"] == vm.PART_GENERATION_MIN_SECONDS  # «se crea de 4 s»
    assert words["bubble"] == "{n} s · {desde} a {hasta}"
    assert vm.HANDLE_HELP == "Usa las flechas para cambiar los segundos."
    assert vm.PLUS_OFF_MAX == "Una parte con IA dura hasta 10 s."
    assert vm.MINUS_OFF == "1 s es lo mínimo."


def test_a_part_not_created_has_two_sliders_with_their_value_text() -> None:
    fields = vm.secs_handle_fields(2, 5, start_s=4, clip_seconds=20)
    for edge in ("start", "end"):
        assert fields[f"{edge}_value"] == "5 s, de 0:04 a 0:09 de tu video"
        assert fields[f"{edge}_now"] == "5"
        assert (fields[f"{edge}_min"], fields[f"{edge}_max"]) == ("1", "10")
        assert fields[f"{edge}_why"] == vm.HANDLE_HELP_ID
    assert fields["start_handle"] == "Cuánto dura la parte con IA 2 (tirador de inicio)"
    assert fields["end_handle"] == "Cuánto dura la parte con IA 2 (tirador de final)"
    assert fields["handles"] == "1"


def test_the_most_a_part_may_last_is_10_s_or_what_the_60_s_leave() -> None:
    assert vm.max_seconds(5, 20) == 10
    assert vm.max_seconds(5, 57) == 8  # 3 s left in the video: 5 + 3
    assert vm.max_seconds(5, 60) == 5
    assert vm.max_seconds(9, 59.5) == 9
    fields = vm.secs_handle_fields(1, 5, start_s=0, clip_seconds=58)
    assert fields["end_max"] == fields["start_max"] == "7"


def test_under_4_s_the_note_says_it_is_made_of_4_and_4_use_nothing_to_say() -> None:
    assert "se crea de 4 s" in vm.seconds_control(3, 20)["note"].lower()
    assert vm.seconds_control(4, 20)["note"] == ""
    assert vm.seconds_control(1, 20)["minus_reason"] == vm.MINUS_OFF
    assert vm.seconds_control(10, 20)["plus_reason"] == vm.PLUS_OFF_MAX
    assert vm.seconds_control(5, 60)["plus_reason"] == vm.PLUS_OFF_CLIP


def test_the_live_lines_name_the_part_and_the_block_on_the_other_side_of_the_join() -> None:
    assert vm.handles_line(2, 7) == "La parte con IA 2 dura 7 s. Lo que viene después se corrió."
    assert vm.the_block("Video 2") == "el video 2"
    assert vm.the_block("Foto 1") == "la foto 1"
    assert vm.join_cut_line("el video 2", 1, "fundido") == (
        "La unión con el video 2 pasó a «Corte»: en 1 s no cabe el fundido. "
        "Para volverlo a poner, alarga la parte."
    )


def test_the_last_block_of_the_video_has_nothing_after_it_to_slide() -> None:
    assert vm.handles_line(2, 7, last=True) == "La parte con IA 2 dura 7 s."
    assert "se corrió" not in vm.handles_line(2, 7, last=True)
    assert vm.handles_line(2, 7, last=False).endswith("Lo que viene después se corrió.")


def test_the_joins_rule_is_the_editors_own_plus_the_blocks_free_frames() -> None:
    # the script's rule (`joinsFit`) is `recipe.block_transition_room_problems`: the joins
    # eating into a block + its own BLOCK_MIN_FREE_FRAMES may not pass its frames
    assert joins.min_free_frames() == server_recipe.BLOCK_MIN_FREE_FRAMES
    assert joins.rate() == server_recipe.SPEED_FPS
    assert joins.frames_of(0.5) == round(0.5 * joins.rate())
    assert joins.frames_of(None) == 0


# -- the state ------------------------------------------------------------------------------


@pytest.mark.usefixtures("bars_on")
def test_a_part_not_created_draws_the_bars_and_the_script_gets_the_joins_frames() -> None:
    state = _state()
    _add(state, 0.5)
    row = _row(state)
    assert row["handles"] == "1"
    assert row["has_start"] == "1"
    assert row["end_value"] == "5 s, de 0:02 a 0:07 de tu video"
    assert row["end_max"] == "10"
    data = json.loads(row["secs_data"])
    assert data["fps"] == joins.rate()
    assert data["free"] == joins.min_free_frames()
    # the other blocks carry no seconds data
    assert all(r["secs_data"] == "" for r in state.clip_tl_media_rows if r["kind"] != "ai")


@pytest.mark.usefixtures("bars_on")
def test_the_bars_are_off_with_the_switch_and_with_the_part_created() -> None:
    state = _state()
    _add(state, 0.5)
    created = vm.row_fields(
        {"ai_n": 1},
        state.clip_ai_parts[0]["plan"],
        start_s=2.0,
        clip_seconds=20.0,
        state="ready",
    )
    # created: no seconds bars (its trim comes with the creation PRs)
    assert created["handles"] == ""
    assert "end_handle" not in created
    assert "secs_data" not in created
    # the screen did not say how long the video is: no bars either
    unknown = vm.row_fields({"ai_n": 1}, state.clip_ai_parts[0]["plan"], start_s=2.0)
    assert unknown["handles"] == ""
    assert "secs_data" not in unknown


def test_the_switch_off_draws_no_ai_part_at_all(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(clip_editor_vm, "CLIP_EDITOR_ON", True)
    monkeypatch.delenv(contract_ai.CLIP_AI_PARTS_SWITCH, raising=False)
    state = _state()
    assert not state.clip_ai_on
    assert "ai" not in _kinds(state)
    assert all(r["secs_data"] == "" for r in state.clip_tl_media_rows)


@pytest.mark.usefixtures("bars_on")
def test_a_released_bar_changes_the_seconds_and_what_follows_slides() -> None:
    state = _state()
    block = _add(state, 0.5)
    CreativeState.drop_clip_block.fn(state, block, "end", 8)
    assert _seconds(state) == 8
    assert state.clip_edit_notice.startswith(vm.handles_line(1, 8))
    rows = state.clip_tl_media_rows
    # photo 1 (0-2), the part (2-10), photo 2 now 10-12
    assert [r["kind"] for r in rows] == ["photo", "ai", "photo"]
    assert float(rows[2]["start"]) == 10.0
    # the start bar never moves the part: it only changes the seconds (backwards)
    CreativeState.drop_clip_block.fn(state, block, "start", 3)
    assert _seconds(state) == 3
    assert float(_row(state)["start"]) == 2.0


@pytest.mark.usefixtures("bars_on")
def test_the_seconds_stay_between_1_and_10_and_inside_the_videos_60_s() -> None:
    state = _state()
    block = _add(state, 0.5)
    CreativeState.drop_clip_block.fn(state, block, "end", 99)
    assert _seconds(state) == 10
    CreativeState.drop_clip_block.fn(state, block, "end", -4)
    assert _seconds(state) == 1
    # the video's 60 s: other parts of 10 s each leave this one what the 60 s have left
    for _ in range(5):
        _add(state, 999.0)
    others = [m["id"] for m in state._clip_tl_media() if m["kind"] == "ai" and m["id"] != block]
    for other in others:
        CreativeState.drop_clip_block.fn(state, other, "end", 10)
    CreativeState.drop_clip_block.fn(state, block, "end", 10)
    total = 4 + 10 * 5 + _seconds(state)  # two photos of 2 s + five parts of 10 s
    assert total <= 60
    assert _seconds(state) == 6
    assert _row_of(state, block)["end_max"] == "6"


@pytest.mark.usefixtures("bars_on")
def test_the_panels_buttons_and_the_bars_go_through_the_same_door() -> None:
    state = _state()
    block = _add(state, 0.5)
    state.clip_edit_block = block
    CreativeState.step_clip_ai_seconds.fn(state, 1)
    assert _seconds(state) == 6
    assert state.clip_edit_notice == vm.seconds_line(1, 6)
    # a key of a bar steps at once, the joins wait; the same clamp as the buttons
    CreativeState.drop_clip_block.fn(state, block, "step", 10)
    assert _seconds(state) == 10
    # the same key heard twice is the same place, never twice the distance
    CreativeState.drop_clip_block.fn(state, block, "step", 10)
    assert _seconds(state) == 10
    CreativeState.step_clip_ai_seconds.fn(state, 1)  # «+ 1 s» is off at 10
    assert _seconds(state) == 10


@pytest.mark.usefixtures("bars_on")
def test_escape_gives_back_the_seconds_the_keys_began_with() -> None:
    state = _state()
    block = _add(state, 0.5)
    for target in (6, 7, 8):
        CreativeState.drop_clip_block.fn(state, block, "step", target)
    assert _seconds(state) == 8
    CreativeState.drop_clip_block.fn(state, block, "undo", 0)
    assert _seconds(state) == 5
    CreativeState.drop_clip_block.fn(state, block, "undo", 0)  # nothing more to give back
    assert _seconds(state) == 5


@pytest.mark.usefixtures("bars_on")
def test_a_join_that_no_longer_fits_goes_to_cut_when_the_bar_is_released() -> None:
    state = _state()
    block = _add(state, 0.5)
    after = state._clip_tl_media()[2]["id"]
    state.clip_block_joins = {block: joins.FADE, after: joins.FADE}
    state.clip_join_seconds = {block: 0.5, after: 0.5}
    kinds_before = dict(state.clip_block_joins)
    # 1 s = 30 frames: 15 + 15 of fades + 9 of its own do not fit; 3 s does
    CreativeState.drop_clip_block.fn(state, block, "end", 3)
    assert state.clip_block_joins == kinds_before
    CreativeState.drop_clip_block.fn(state, block, "end", 1)
    assert state.clip_block_joins == {block: joins.FADE}  # the one after goes first (end bar)
    assert "pasó a «Corte»: en 1 s no cabe el fundido." in state.clip_edit_notice
    assert "la foto 3" in state.clip_edit_notice  # as the track numbers its blocks
    # nothing on the timeline is left for the server to refuse
    media = state._clip_tl_media()
    assert not joins.room_problems(clip_editor_vm.timeline_segments(media))


@pytest.mark.usefixtures("bars_on")
def test_the_keys_leave_the_joins_until_the_focus_leaves_the_bar() -> None:
    state = _state()
    block = _add(state, 0.5)
    after = state._clip_tl_media()[2]["id"]
    state.clip_block_joins = {block: joins.FADE, after: joins.FADE}
    state.clip_join_seconds = {block: 0.5, after: 0.5}
    CreativeState.drop_clip_block.fn(state, block, "step", 1)  # Home: 1 s
    assert _seconds(state) == 1
    assert len(state.clip_block_joins) == 2  # not judged at each key
    CreativeState.drop_clip_block.fn(state, block, "settle-start", 0)
    assert state.clip_block_joins == {after: joins.FADE}  # the start bar: its own join first
    assert "pasó a «Corte»" in state.clip_edit_notice


@pytest.mark.usefixtures("bars_on")
def test_the_keys_say_their_line_once_when_the_focus_leaves_not_at_each_key() -> None:
    state = _state()
    block = _add(state, 0.5)
    state.clip_edit_notice = ""
    CreativeState.drop_clip_block.fn(state, block, "step", 6)
    CreativeState.drop_clip_block.fn(state, block, "step", 7)
    assert _seconds(state) == 7
    assert state.clip_edit_notice == ""  # silent while the keys go
    CreativeState.drop_clip_block.fn(state, block, "settle-end", 0)
    assert state.clip_edit_notice.startswith(vm.handles_line(1, 7))
    # a mouse release keeps saying its line at once
    CreativeState.drop_clip_block.fn(state, block, "end", 4)
    assert state.clip_edit_notice.startswith(vm.handles_line(1, 4))


@pytest.mark.usefixtures("bars_on")
def test_escape_after_the_keys_says_the_seconds_once_and_the_settle_does_not_repeat() -> None:
    state = _state()
    block = _add(state, 0.5)
    state.clip_edit_notice = ""
    CreativeState.drop_clip_block.fn(state, block, "step", 6)
    CreativeState.drop_clip_block.fn(state, block, "step", 7)
    assert state.clip_edit_notice == ""
    CreativeState.drop_clip_block.fn(state, block, "undo", 0)
    assert _seconds(state) == 5
    said = state.clip_edit_notice
    assert said.startswith(vm.handles_line(1, 5))
    CreativeState.drop_clip_block.fn(state, block, "settle-end", 0)
    assert state.clip_edit_notice == said


@pytest.mark.usefixtures("bars_on")
def test_escape_that_changes_nothing_says_nothing() -> None:
    state = _state()
    block = _add(state, 0.5)
    CreativeState.drop_clip_block.fn(state, block, "step", 6)
    CreativeState.drop_clip_block.fn(state, block, "step", 5)  # back at the starting value
    state.clip_edit_notice = ""
    CreativeState.drop_clip_block.fn(state, block, "undo", 0)
    assert state.clip_edit_notice == ""
    CreativeState.drop_clip_block.fn(state, block, "undo", 0)  # no keys began: nothing either
    assert state.clip_edit_notice == ""


@pytest.mark.usefixtures("bars_on")
def test_the_last_block_of_the_video_does_not_say_what_follows_slid() -> None:
    state = _state()
    block = _add(state, 999.0)  # at the end: nothing comes after it
    assert state._clip_tl_media()[-1]["id"] == block
    CreativeState.drop_clip_block.fn(state, block, "end", 8)
    assert state.clip_edit_notice.startswith("La parte con IA 1 dura 8 s.")
    assert "se corrió" not in state.clip_edit_notice


@pytest.mark.usefixtures("bars_on")
def test_a_join_cut_when_the_focus_leaves_is_a_change_like_a_release(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    state = _state()
    block = _add(state, 0.5)
    after = state._clip_tl_media()[2]["id"]
    state.clip_block_joins = {block: joins.FADE, after: joins.FADE}
    state.clip_join_seconds = {block: 0.5, after: 0.5}
    CreativeState.drop_clip_block.fn(state, block, "step", 1)
    seen: list[int] = []
    real = CreativeState._clip_edit_changed
    monkeypatch.setattr(
        CreativeState,
        "_clip_edit_changed",
        lambda self, before: (seen.append(1), real(self, before))[1],
    )
    CreativeState.drop_clip_block.fn(state, block, "settle-start", 0)
    assert state.clip_block_joins == {after: joins.FADE}
    assert seen  # undo and the preview hear of it, as with a release
    assert "pasó a «Corte»" in state.clip_edit_notice


@pytest.mark.usefixtures("bars_on")
def test_a_bar_event_on_a_part_already_created_changes_nothing() -> None:
    state = _state()
    block = _add(state, 0.5)
    state.clip_ai_parts = [{**state.clip_ai_parts[0], "state": "ready"}]
    assert _row(state)["handles"] == ""
    assert _row(state)["secs_data"] == ""
    state.clip_edit_notice = ""
    for what, value in (("end", 9), ("start", 2), ("step", 2), ("undo", 0), ("settle-end", 0)):
        CreativeState.drop_clip_block.fn(state, block, what, value)
        assert _seconds(state) == 5
    assert state.clip_edit_notice == ""
    assert state._clip_ai_secs_before == {}


@pytest.mark.usefixtures("bars_on")
@pytest.mark.parametrize("value", [float("nan"), float("inf"), float("-inf")])
def test_a_bar_event_with_a_number_that_is_not_one_does_nothing(value: float) -> None:
    state = _state()
    block = _add(state, 0.5)
    for what in ("end", "start", "step"):
        CreativeState.drop_clip_block.fn(state, block, what, value)
        assert _seconds(state) == 5
    assert state._clip_ai_secs_before == {}


@pytest.mark.usefixtures("bars_on")
def test_a_bar_of_a_block_that_is_not_an_ai_part_is_ignored() -> None:
    state = _state()
    _add(state, 0.5)
    photo = state._clip_tl_media()[0]["id"]
    CreativeState.drop_clip_block.fn(state, photo, "step", 1)
    assert _seconds(state) == 5
