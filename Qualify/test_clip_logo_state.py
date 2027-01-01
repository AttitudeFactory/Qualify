"""m-25454613 / m-25454614 in the Clip editor's state: the logo is added, changed, sized
and removed; what the preview sends moves a text or the logo; a video nobody put a logo on
is sent as before. A standalone `CreativeState`, handlers called through `.fn`."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from . import clip_editor_vm, clip_logo_state, clip_texts_vm
from . import clip_logo_vm as vm
from .creative_state import CreativeState
from .test_clip_editor_state import _put_text, _timeline_state

_A, _B = "tenants/t/logo-a.png", "tenants/t/logo-b.png"
_BRAND = [
    {"kind": "logo", "key": _A, "label": "Blanco", "view": "/_upload/a.png"},
    {"kind": "logo", "key": _B, "label": "Negro", "view": "/_upload/b.png"},
]


@pytest.fixture
def state(monkeypatch: pytest.MonkeyPatch) -> CreativeState:
    monkeypatch.setattr(clip_editor_vm, "CLIP_EDITOR_ON", True)
    made = _timeline_state()
    made.brand_media_items = [dict(row) for row in _BRAND]
    return made


def _choose(state: CreativeState, key: str) -> None:
    CreativeState.choose_clip_logo.fn(state, key)


def _move(state: CreativeState, block: str, action: str, x: float = 0, y: float = 0) -> Any:
    return CreativeState.move_on_clip_preview.fn(state, block, action, x, y)


def test_without_a_logo_of_the_owners_the_editors_clip_carries_none(
    state: CreativeState,
) -> None:
    # the app picked one by itself: it is not the owner's, and stays for other videos
    state.brand_logo_key, state.brand_logo_reference_keys = _A, [_B]
    brief = state._clip_media()
    assert "clip_logo" not in brief
    assert brief["brand_logo_key"] is None and brief["brand_logo_reference_keys"] == []
    assert state.brand_logo_key == _A
    assert state.clip_logo_row["view"] == ""


def test_add_change_size_and_remove(state: CreativeState) -> None:
    _choose(state, _A)
    assert state.clip_edit_notice == vm.ADDED_LINE
    assert state.clip_logo_row["view"] == "/_upload/a.png"
    CreativeState.resize_clip_logo.fn(state, [40])
    _move(state, vm.BLOCK, "move", 0.6, 0.5)
    _choose(state, _B)
    assert state.clip_edit_notice == vm.CHANGED_LINE
    media = state._clip_edit_media()
    assert media["brand_logo_key"] == _B
    assert media["clip_logo"] == {"x": 0.6, "y": 0.5, "width": 0.4}
    CreativeState.remove_clip_logo.fn(state)
    assert state.clip_logo == {} and "clip_logo" not in state._clip_edit_media()


def test_only_a_logo_of_the_brand_can_be_put(state: CreativeState) -> None:
    _choose(state, "tenants/other/logo.png")
    assert state.clip_logo == {}


def test_a_deleted_logo_is_said_before_creating_and_can_be_removed(state: CreativeState) -> None:
    _choose(state, _A)
    assert state._clip_edit_problem() == ("", "")
    state.brand_media_items = [dict(_BRAND[1])]
    assert state.clip_logo_missing
    assert state._clip_edit_problem() == (vm.MISSING, "warn")
    CreativeState.remove_clip_logo.fn(state)
    assert not state.clip_logo_missing and state._clip_edit_problem() == ("", "")


def test_the_summary_asks_for_a_logo_that_left_the_brand(state: CreativeState) -> None:
    def said() -> str:
        state.gen_step = len(state.gen_views) - 1  # the summary, as ?paso=N
        return {row["label"]: row["value"] for row in state.gen_summary}["Recursos de tu marca"]

    _choose(state, _A)
    assert said().startswith("Tu logo")
    state.brand_media_items = [dict(_BRAND[1])]
    assert said().startswith("Falta elegir tu logo")


def test_a_deleted_logo_does_not_stop_a_clip_that_would_not_carry_it(
    state: CreativeState,
) -> None:
    _choose(state, _A)
    state.brand_media_items = [dict(_BRAND[1])]
    state.clip_images, state.clip_videos, state.clip_sequence = [], [], []
    assert state._clip_edit_problem() == ("", "")


@pytest.mark.parametrize(("flow", "block"), [("logo", vm.BLOCK), ("text", "")])
def test_closing_the_panel_leaves_what_was_just_put_chosen(
    state: CreativeState, flow: str, block: str
) -> None:
    _choose(state, _A)
    if flow == "text":
        CreativeState.open_clip_flow.fn(state, "text")
        uid = state._clip_text_current()
        CreativeState.set_clip_text_value.fn(state, uid, "2x1 hoy")
        block = clip_texts_vm.text_block_id(uid)
    else:
        state.clip_edit_block = clip_editor_vm.FLOW_MARK + flow
    CreativeState.done_clip_block.fn(state)
    assert state.clip_edit_block == block


def test_closing_the_text_tab_with_nothing_written_chooses_nothing(state: CreativeState) -> None:
    CreativeState.open_clip_flow.fn(state, "text")
    CreativeState.done_clip_block.fn(state)
    assert state.clip_edit_block == "" and state.clip_text_uses == []


class _Renewing:
    """What `renew_clip_logo` reads and writes, without a running app."""

    def __init__(self) -> None:
        self.clip_logo = vm.put({}, _A)
        self.brand_media_items = [{**_BRAND[0], "view": "/u0"}]
        self._clip_logo_asked = self._clip_logo_minted = ""
        self._clip_logo_minted_at = 0.0

    async def __aenter__(self) -> _Renewing:
        return self

    async def __aexit__(self, *_: object) -> None:
        return None

    async def _session_ids(self) -> tuple[str, str]:
        return "t", "b"


def test_an_expired_address_is_asked_again_and_a_broken_file_only_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    asked: list[int] = []

    def media(*_: object) -> list[dict[str, str]]:
        asked.append(1)
        return [{"key": _A, "view": f"/u{len(asked)}"}]

    clock = [1000.0]
    monkeypatch.setattr(clip_logo_state, "brand_media", media)
    monkeypatch.setattr(clip_logo_state.time, "time", lambda: clock[0])
    screen = _Renewing()

    def fails() -> int:
        asyncio.run(CreativeState.renew_clip_logo.fn(screen))
        return len(asked)

    assert fails() == 1 and screen.brand_media_items[0]["view"] == "/u1"
    # the new one fails at once: the file cannot be drawn, no loop
    assert fails() == 1
    clock[0] += 3600  # …and an hour later it is an address that expired
    assert fails() == 2
    clock[0] += 3600
    assert fails() == 3


def test_a_video_of_the_ai_never_carries_it(state: CreativeState) -> None:
    _choose(state, _A)
    state.clip_images, state.clip_videos, state.clip_sequence = [], [], []
    assert state._clip_edit_media() == {}
    assert state.clip_logo_row["view"] == ""


def test_starting_over_leaves_no_logo(state: CreativeState) -> None:
    _choose(state, _A)
    state._reset_clip_editor()
    assert state.clip_logo == {}


def test_a_text_moved_on_the_preview_is_saved_and_its_place_brings_it_back(
    state: CreativeState,
) -> None:
    _put_text(state, "2×1 hoy")
    uid = state.clip_text_uses[0]["uid"]
    block = clip_texts_vm.text_block_id(uid)
    _move(state, block, "move", 0.4, 0.62)
    assert state.clip_edit_block == block  # the one moved is chosen
    layer = state._clip_edit_media()["text_layers"][0]
    assert layer["position"] == {"x": 0.4, "y": 0.62}
    CreativeState.set_clip_text_place.fn(state, uid, "bottom")
    assert not state._clip_edit_media()["text_layers"][0].get("position")


def test_choose_and_release_move_nothing(state: CreativeState) -> None:
    _choose(state, _A)
    before = dict(state.clip_logo)
    _move(state, vm.BLOCK, "choose")
    assert state.clip_edit_block == vm.BLOCK and state.clip_logo == before
    assert (
        _move(state, clip_texts_vm.text_block_id("other"), "release") == []
    )  # late, of another one
    assert state.clip_edit_block == vm.BLOCK
    _move(state, vm.BLOCK, "release")
    assert state.clip_edit_block == "" and state.clip_logo == before


def test_the_preview_marks_what_the_side_panel_is_about(state: CreativeState) -> None:
    state.clip_edit_block = clip_editor_vm.FLOW_MARK + clip_editor_vm.FLOW_LOGO
    assert state.clip_preview_picked == state.clip_edit_block  # no logo yet: nothing to mark
    _choose(state, _A)
    assert state.clip_preview_picked == vm.BLOCK
    _put_text(state, "2×1 hoy")
    block = clip_texts_vm.text_block_id(state.clip_text_uses[0]["uid"])
    state._clip_text_put = [state.clip_text_uses[0]["uid"]]
    state.clip_edit_block = clip_editor_vm.FLOW_MARK + clip_editor_vm.FLOW_TEXT
    assert state.clip_preview_picked == block
    state.clip_edit_block = ""
    assert state.clip_preview_picked == ""


def test_a_move_of_something_already_removed_is_ignored(state: CreativeState) -> None:
    assert _move(state, vm.BLOCK, "move", 0.5, 0.5) == []
    assert _move(state, clip_texts_vm.text_block_id("nope"), "move", 0.5, 0.5) == []
    assert state.clip_logo == {} and state.clip_text_uses == []
