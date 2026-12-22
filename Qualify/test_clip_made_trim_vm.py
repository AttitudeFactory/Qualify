"""m-25367033: the pure trim panel and button mapping shared by the editor and the detail of a
made Clip (`ai_block_vm.trim_panel` / `trim_nudge`). Offline."""

from __future__ import annotations

import pytest
from qualify_api.creative.local_cap import local_daily_cap

from . import ai_block_vm as vm
from .creative_state import CreativeState
from .test_clip_ai_trim import _block, _created, _stretch, trim_on  # noqa: F401

_ACTIONS = tuple(vm.TRIM_BUTTON_NAMES)


@pytest.mark.usefixtures("trim_on")
@pytest.mark.parametrize("action", _ACTIONS)
@pytest.mark.parametrize(("start", "end"), [(0.0, 5.0), (1.0, 6.0), (0.5, 1.5), (0.0, 6.0)])
def test_nudge_gives_what_the_editor_gives(action: str, start: float, end: float) -> None:
    state = _created(start=start, end=end)
    room = state._clip_ai_trim_room(end - start)
    CreativeState.nudge_clip_ai_trim.fn(state, action)
    assert vm.trim_nudge(start, end, 6.0, room, action) == _stretch(state)


def test_nudge_never_plays_more_than_the_room() -> None:
    assert vm.trim_nudge(0.0, 4.0, 6.0, 4.0, "end_more") == (0.0, 4.0)
    assert vm.trim_nudge(0.0, 4.0, 6.0, 6.0, "unknown") == (0.0, 4.0)


@pytest.mark.usefixtures("trim_on")
def test_panel_is_the_editors_panel() -> None:
    state = _created(start=1.0, end=5.0)
    built = vm.trim_panel(
        1.0,
        5.0,
        6.0,
        room=state._clip_ai_trim_room(4.0),
        cap=local_daily_cap(),
        spent=False,
        says="",
    )
    assert built == state._clip_ai_trim_panel(_block(state))


@pytest.mark.parametrize(
    ("made", "offered"), [(4.04, 4.0), (3.8, 3.5), (3.9999999, 4.0), (6.0, 6.0), (1.4, 1.0)]
)
def test_the_most_offered_is_what_was_made_to_the_half_second_below(
    made: float, offered: float
) -> None:
    assert vm.trim_data({"made_s": made}) == (0.0, offered, offered)


@pytest.mark.usefixtures("trim_on")
def test_a_part_of_3_8_s_left_alone_is_no_change_in_the_editor() -> None:
    state = _created(made=3.8, end=3.8)
    assert not state._clip_ai_trim_dirty(_block(state))
    assert state._clip_ai_trim_events() == []


@pytest.mark.usefixtures("trim_on")
def test_a_part_of_3_8_s_never_asks_for_4_s_in_the_editor() -> None:
    state = _created(made=3.8, end=3.8)
    CreativeState.nudge_clip_ai_trim.fn(state, "start_more")
    assert _stretch(state) == (0.5, 3.5)
    assert state._clip_ai_trim_dirty(_block(state))


def test_panel_says_why_each_button_is_off() -> None:
    panel = vm.trim_panel(0.0, 1.0, 6.0, room=6.0, cap=10, spent=False, says="x")
    assert panel["slide_back_off"] == vm.TRIM_START_OFF
    assert panel["end_less_off"] == vm.TRIM_MIN_OFF
    assert panel["end_more_off"] == ""
    assert panel["says"] == "x"
    spent = vm.trim_panel(0.0, 1.0, 6.0, room=6.0, cap=10, spent=True, says="")
    assert spent["end_more_off"] == vm.TRIM_SPENT_OFF
