"""m-25419928: what the screen says while a paid final is recovered by itself — its words,
no retry, the watch that goes on — and that every tap on «Intentar de nuevo» is answered."""

from __future__ import annotations

from dataclasses import replace
from types import SimpleNamespace
from typing import Any
from uuid import UUID

import pytest
from qualify_api.creative import clip_final as cf
from qualify_api.creative import draft_mode
from qualify_api.creative.part_final import JOIN_FINAL_PENDING
from qualify_creative.queue_errors import UNCERTAIN_VIDEO_TEXT

from Qualify import creative_provider as provider
from Qualify import creative_state as creative_state_module
from Qualify import creative_vm as vm
from Qualify import test_creative_state as screen
from Qualify import tiktok_vm
from Qualify.creative_state import CreativeState
from Qualify.final_review_state import _retry_events
from Qualify.final_review_vm import FINAL_SCHEDULED_NOTE, FinalPanelVM

_WORDS = "Tu video final sigue en camino. No tienes que hacer nada."
_ID = UUID(int=50)


def _block(status: str = "rendering", **more: Any) -> dict[str, Any]:
    return {"draft": {"status": status, **more}}


def _recovering() -> vm.VideoDraftVM:
    return vm.video_draft_vm("rendering", None, approved=True, recovering=True)


def test_a_recovering_final_says_so_everywhere_and_offers_nothing() -> None:
    video = _recovering()
    assert vm.FINAL_RECOVERING_TEXT == draft_mode.FINAL_RECOVERING_TEXT == _WORDS
    assert (video.note, video.can_retry, video.rendering) == (_WORDS, False, True)
    assert vm.final_pending_note(video) == _WORDS
    assert vm.approval_notice(video).text == _WORDS
    wait = tiktok_vm.final_wait_vm(tiktok_vm.REASON_DRAFT_PENDING, video.state, video.note)
    assert wait.note == _WORDS


def test_the_pieces_blocks_carry_it_to_its_page_and_the_review_panel() -> None:
    params = [_block(**{draft_mode.FINAL_RECOVERING: True})]
    assert provider._summary_video(params, approved=True).note == _WORDS  # noqa: SLF001
    assert provider.recovering_final_video(params, approved=True) == _recovering()
    assert provider.recovering_final_video([_block()], approved=True) is None
    assert provider.recovering_final_video(params, approved=False) is None


def test_a_recovering_clip_is_marked_from_the_servers_words() -> None:
    waiting = vm.clip_final_video_vm(cf.ClipFinalView("waiting", cf.RECOVERING_TEXT))
    plain = vm.clip_final_video_vm(cf.ClipFinalView("waiting", cf.WAITING_TEXT))
    assert waiting is not None and plain is not None
    assert waiting.recovering and not plain.recovering and not waiting.can_retry


@pytest.mark.parametrize(
    ("parts", "note"),
    [
        ([_block(**{draft_mode.FINAL_RECOVERING: True}), _block()], _WORDS),
        ([_block(), _block()], vm.FINAL_RENDERING_NOTE),
        ([_block("final_scheduled")], FINAL_SCHEDULED_NOTE),
        ([_block(), _block("failed", error="no salio")], None),
    ],
)
def test_an_approved_video_by_parts_reads_its_parts_finals(
    monkeypatch: pytest.MonkeyPatch, parts: list[dict[str, Any]], note: str | None
) -> None:
    service = SimpleNamespace(parts_final_params=lambda **_kw: parts)
    monkeypatch.setattr(provider, "production_content_service", lambda: service)
    video = provider.clip_final_video(_ID, _ID, [_block(JOIN_FINAL_PENDING)], approved=True)
    if note is None:
        assert video is None
    else:
        assert video is not None and (video.note, video.can_retry) == (note, False)


@pytest.mark.parametrize(
    ("video", "outcome", "said"),
    [
        (vm.video_draft_vm("rendering", None, approved=True), "created", "info"),
        (vm.video_draft_vm("rendering", None, approved=True), "resumed", "info"),
        (vm.video_draft_vm("rendering", None, approved=True), "initial", "info"),
        (_recovering(), "inflight", "info"),
        (vm.video_draft_vm("failed", None, "no salio", approved=True), "blocked", "error"),
        (vm.video_draft_vm("failed", None, "no salio", approved=True), "exhausted", "error"),
        (vm.video_draft_vm("final", None, approved=True), "", "success"),
    ],
)
def test_a_tap_is_answered_with_the_videos_own_words(
    video: vm.VideoDraftVM, outcome: str, said: str
) -> None:
    assert vm.retry_response(video, outcome) == (said, video.note)


def test_a_tap_in_doubt_or_still_on_its_way_says_so_whatever_the_screen_read() -> None:
    stale = vm.video_draft_vm("failed", None, "no salio", approved=True)
    assert vm.retry_response(stale, "inflight") == ("info", _WORDS)
    assert vm.retry_response(stale, "uncertain") == ("warning", UNCERTAIN_VIDEO_TEXT)
    assert vm.retry_response(vm.NO_VIDEO_DRAFT, "") is None


@pytest.mark.parametrize("outcome", ["created", "inflight", "blocked"])
async def test_the_pages_button_toasts_the_answer(
    monkeypatch: pytest.MonkeyPatch, outcome: str
) -> None:
    state = screen._state(monkeypatch)
    monkeypatch.setattr(CreativeState, "_route_draft_id", lambda _s: _ID)
    after = SimpleNamespace(video_draft=_recovering(), final_retry=outcome)
    monkeypatch.setattr(creative_state_module, "retry_final", lambda *_a: after)
    monkeypatch.setattr(CreativeState, "_apply_detail", lambda _s, _vm: None)
    monkeypatch.setattr(CreativeState, "_starts_final_poll", lambda _s, _vm: False)
    events = [e async for e in CreativeState.retry_final_render.fn(state)]
    assert len(events) == 2 and _WORDS in str(events[1])


def test_the_panels_tap_is_answered_with_the_panels_words() -> None:
    panel = FinalPanelVM(state="rendering", tone="info", note=_WORDS)
    events = _retry_events(panel, "inflight")
    assert len(events) == 2 and _WORDS in str(events[1])


async def test_the_watch_goes_on_past_its_window_and_shows_the_final(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    waiting, landed = _recovering(), vm.video_draft_vm("final", None, approved=True)
    monkeypatch.delenv("QUALIFY_CREATIVE_DISPATCHER", raising=False)
    piece = str(_ID)
    state, light, full = screen._polling(monkeypatch, piece, [waiting, waiting, landed])
    state.draft.video_draft = waiting
    monkeypatch.setattr(creative_state_module, "_FINAL_POLL_BUDGET_SECONDS", 0)
    monkeypatch.setattr(creative_state_module, "_CLIP_FINAL_POLL_SLOW_SECONDS", 0)
    monkeypatch.setattr(
        CreativeState,
        "router",
        property(lambda _s: SimpleNamespace(url=SimpleNamespace(path=f"/drafts/{piece}"))),
    )
    events = screen._no_tiktok([e async for e in CreativeState.poll_final.fn(state)])
    assert len(light) == 3 and len(events) == 1 and state.draft.video_draft.state == "final"


async def test_a_failure_with_no_retry_never_tells_to_retry(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    lost = replace(screen._video("failed"), note="Perdido.", can_retry=False)
    monkeypatch.delenv("QUALIFY_CREATIVE_DISPATCHER", raising=False)
    state, _, _ = screen._polling(monkeypatch, str(_ID), [lost])
    events = screen._no_tiktok([e async for e in CreativeState.poll_final.fn(state)])
    assert "Perdido." in str(events[0]) and "reintentarlo" not in str(events[0])


# -- a lost final stays lost once its vista previa is past its days ---------------------------

_OLD = 1_000_000.0


def _lost(**more: Any) -> dict[str, Any]:
    return _block(
        "failed",
        error=draft_mode.FINAL_LOST_TEXT,
        created_at=_OLD,
        **{draft_mode.FINAL_LOST: True},
        **more,
    )


def test_a_lost_final_is_not_an_expired_preview() -> None:
    lost = [_lost()]
    state, _, error = draft_mode.draft_summary(lost, approved=True)
    assert (state, error) == ("failed", draft_mode.FINAL_LOST_TEXT)
    assert cf.child_final_state(lost[0]) == "failed"
    assert not draft_mode.preview_expired(lost[0]["draft"])


@pytest.mark.parametrize("approved", [True, False])
def test_a_preview_that_expired_without_being_lost_still_says_so(approved: bool) -> None:
    old = [_block("draft", created_at=_OLD)]
    assert draft_mode.draft_summary(old, approved=approved)[0] == "expired"
    assert draft_mode.preview_expired(old[0]["draft"])
    if approved:
        assert cf.child_final_state(old[0]) == "expired"


# -- the watch ends with the tab --------------------------------------------------------------


def _watching(
    monkeypatch: pytest.MonkeyPatch, states: list[vm.VideoDraftVM]
) -> tuple[CreativeState, list]:
    monkeypatch.delenv("QUALIFY_CREATIVE_DISPATCHER", raising=False)
    piece = str(_ID)
    state, light, _full = screen._polling(monkeypatch, piece, states)
    state.draft.video_draft = states[0]
    monkeypatch.setattr(creative_state_module, "_CLIP_FINAL_POLL_SLOW_SECONDS", 0)
    monkeypatch.setattr(
        CreativeState,
        "router",
        property(lambda _s: SimpleNamespace(url=SimpleNamespace(path=f"/drafts/{piece}"))),
    )
    return state, light


async def test_the_watch_stops_once_the_page_stops_saying_it_is_there(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    state, light = _watching(monkeypatch, [_recovering()])
    real_sleep = creative_state_module.asyncio.sleep

    async def sleep(_seconds: float) -> None:
        if light:  # the tab closed: no heartbeat for longer than it may be silent
            state._final_seen_at -= creative_state_module._REEL_CLIENT_GONE_SECONDS
        await real_sleep(0)

    monkeypatch.setattr(creative_state_module.asyncio, "sleep", sleep)
    events = screen._no_tiktok([e async for e in CreativeState.poll_final.fn(state)])
    assert events == [] and len(light) == 1 and state._final_polling_id == ""


async def test_a_newer_watch_of_the_same_piece_retires_the_older_one(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    state, light = _watching(monkeypatch, [_recovering()])
    real_sleep = creative_state_module.asyncio.sleep

    async def sleep(_seconds: float) -> None:
        if light:  # the owner left and came back: a second watch claimed the piece
            state._final_poll_token += 1
        await real_sleep(0)

    monkeypatch.setattr(creative_state_module.asyncio, "sleep", sleep)
    events = screen._no_tiktok([e async for e in CreativeState.poll_final.fn(state)])
    assert events == [] and len(light) == 1
    assert state._final_polling_id == str(_ID)  # the slot is the newer watch's


def test_the_heartbeat_restarts_a_watch_only_when_none_runs(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    state = screen._state(monkeypatch)
    state.draft = SimpleNamespace(draft_id=str(_ID), video_draft=_recovering())
    assert CreativeState.final_wait_heartbeat.fn(state) == [CreativeState.poll_final]
    assert state._final_seen_at > 0
    assert CreativeState.final_wait_heartbeat.fn(state) == []
