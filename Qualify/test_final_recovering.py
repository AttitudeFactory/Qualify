"""m-25419928: what the screen says while a paid final is recovered by itself — its words,
no retry, the watch that goes on — and that every tap on «Intentar de nuevo» is answered."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

import pytest
from qualify_api.creative import clip_final as cf
from qualify_api.creative import draft_mode
from qualify_api.creative.part_final import JOIN_FINAL_PENDING
from qualify_creative.queue_errors import UNCERTAIN_VIDEO_TEXT

from Qualify import creative_pages, planner_drawer, planner_provider, planner_vm, tiktok_vm
from Qualify import creative_provider as provider
from Qualify import creative_state as creative_state_module
from Qualify import creative_vm as vm
from Qualify import test_creative_state as screen
from Qualify.creative_state import CreativeState
from Qualify.final_review_state import _retry_events
from Qualify.final_review_vm import FINAL_SCHEDULED_NOTE, FinalPanelVM, final_state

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
    monkeypatch.setattr(CreativeState, "_apply_detail", lambda _s, _vm: True)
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


# -- the founder's texts for a lost or late final --------------------------------------------

_PART_LOST = draft_mode.lost_part_text(given_back=True)
_PREPARING_LATE = (
    "No salió a las 3:00 p. m. porque tu video final sigue en camino. Cuando esté listo, "
    "confírmalo para que salga."
)


def test_the_lost_texts_and_how_the_screen_knows_them() -> None:
    assert _PART_LOST == (
        "No pudimos recuperar una parte de tu video final y te devolvimos sus segundos. "
        "Para tenerlo, crea la publicación otra vez."
    )
    assert draft_mode.lost_part_text(given_back=False) == (
        "No pudimos recuperar una parte de tu video final. "
        "Para tenerlo, crea la publicación otra vez."
    )
    for words in (
        _PART_LOST,
        draft_mode.lost_final_text(given_back=False, seconds=0),
        draft_mode.lost_final_text(given_back=True, seconds=8),
    ):
        assert draft_mode.says_lost(words) and words.startswith(vm.LOST_WORDS_START)
    lost_clip = vm.clip_final_video_vm(cf.ClipFinalView("expired", _PART_LOST))
    assert lost_clip.no_final and not lost_clip.can_retry and lost_clip.final_expired
    assert not vm.clip_final_video_vm(cf.ClipFinalView("expired", cf.CHILD_EXPIRED_TEXT)).no_final


@pytest.mark.parametrize("given_back", [True, False])
def test_a_clip_with_a_lost_part_says_it_and_never_offers_the_retry(given_back: bool) -> None:
    child, other = uuid4(), uuid4()
    view = cf.final_view(
        {"finish": cf.FINISH_CLIP_FINAL, "status": cf.CLIP_FINAL_PENDING},
        {
            child: (_block("failed", **{draft_mode.FINAL_LOST: True}),),
            other: (_block("failed", error="boom"),),
        },
        given_back={child} if given_back else set(),
        closed={child},
    )
    assert view.owner_text == draft_mode.lost_part_text(given_back=given_back)
    assert (view.state, view.can_retry) == ("expired", False)


@pytest.mark.parametrize("state", ["rendering", "final_scheduled"])
def test_past_its_time_a_final_on_its_way_says_so(state: str) -> None:
    hour = "3:00 p. m."
    assert final_state(state, overdue=True, hour=hour) == (
        "Preparando el video final",
        "info",
        _PREPARING_LATE,
    )
    assert final_state(state, expired=True, hour=hour) == (
        "Vencido",
        "warn",
        "La hora de esta publicación ya pasó y tu video final sigue en camino. "
        "Cuando esté listo, elige otra hora.",
    )


@pytest.mark.parametrize("when", ["overdue", "expired"])
def test_past_its_time_a_lost_final_says_the_video_is_missing(when: str) -> None:
    assert final_state("failed", lost=True, hour="3:00 p. m.", **{when: True}) == (
        "Falta el video final",
        "error",
        "No salió a las 3:00 p. m. porque falta el video final.",
    )


def test_past_its_time_a_final_ready_still_asks_for_the_confirmation() -> None:
    assert final_state("final_ready", overdue=True, hour="3:00 p. m.")[2] == (
        "No salió a las 3:00 p. m. porque falta que confirmes el video."
    )


def test_a_blocked_tap_says_later_only_while_the_button_is_still_there() -> None:
    held = vm.VideoDraftVM("failed", "Falta", "error", "viejo error", can_retry=True)
    assert vm.retry_response(held, "blocked") == (
        "warning",
        "Ahora no podemos preparar tu video final. Inténtalo más tarde.",
    )
    closed = vm.VideoDraftVM("failed", "Falta", "warn", "Texto de cierre.")
    assert vm.retry_response(closed, "blocked") == ("warning", "Texto de cierre.")


@pytest.mark.parametrize("missed", ["overdue", "expired"])
def test_the_weeks_card_says_one_thing_about_a_late_final(missed: str) -> None:
    item = planner_vm.CardInput(
        event_id="e",
        post_id="p",
        scheduled_at=datetime(2026, 12, 30, 20, tzinfo=UTC),
        status="scheduled",
        connection_id="c",
        approval=None,
        is_publishable=False,
        unpublishable_reason="",
        post_title="Video",
        caption_excerpt="",
        thumbnail_url=None,
        category="",
        item_count=1,
        content_type="",
        detail_href="",
        final_state="rendering",
        overdue=missed == "overdue",
        expired=missed == "expired",
        final_badge="Preparando el video final",
        final_tone="info",
        final_note=_WORDS,
    )
    zone = ZoneInfo("America/Bogota")
    card = planner_vm.build_card(item, zone=zone, connections={})
    assert card.readiness_note == final_state("rendering", hour="3:00 p. m.", **{missed: True})[2]
    lost = replace(item, final_state="failed", final_note=_PART_LOST, final_lost=True)
    assert planner_vm.build_card(lost, zone=zone, connections={}).readiness_note == (
        f"No salió a las 3:00 p. m. porque falta el video final. {_PART_LOST}"
    )


def test_the_review_panel_says_a_blocked_tap_cannot_be_done_yet() -> None:
    panel = FinalPanelVM(state="failed", note="viejo error", can_retry=True)
    events = str(_retry_events(panel, "blocked"))
    assert "Ahora no podemos preparar tu video final" in events


def test_a_video_by_parts_page_says_a_lost_final_above_its_card() -> None:
    assert "no_final_note" in str(creative_pages._parts_parent_made().render())
    state = SimpleNamespace(draft=SimpleNamespace(video_draft=_recovering()))
    read = CreativeState.computed_vars["no_final_note"]._fget
    assert read(state) == ""
    state.draft.video_draft = vm.VideoDraftVM("failed", "", "warn", _PART_LOST, no_final=True)
    assert read(state) == _PART_LOST


@pytest.mark.parametrize("case", ["late", "very_late", "lost", "ready", "cancelled_event"])
def test_the_events_panel_says_what_the_card_says_of_the_video(
    case: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    video = {
        "lost": vm.VideoDraftVM("failed", "", "warn", _PART_LOST, no_final=True),
        "ready": vm.VideoDraftVM("final_ready", "", "warn", ""),
    }.get(case, _recovering())
    item = planner_vm.CardInput(
        event_id="e",
        post_id="p",
        scheduled_at=datetime(2026, 12, 30, 20, tzinfo=UTC),
        status="scheduled",
        connection_id="c",
        approval=None,
        is_publishable=False,
        unpublishable_reason="",
        post_title="Video",
        caption_excerpt="",
        thumbnail_url=None,
        category="",
        item_count=1,
        content_type="",
        detail_href="",
        final_state=video.state,
        final_note=video.note,
        final_lost=video.no_final,
        overdue=case == "late",
        expired=case in ("very_late", "lost"),
    )
    monkeypatch.setattr(planner_provider, "_video_state", lambda *_a: video)
    monkeypatch.setattr(planner_provider, "_card_input", lambda *_a, **_kw: item)
    status = "cancelled" if case == "cancelled_event" else "scheduled"
    planned = SimpleNamespace(event=SimpleNamespace(status=status, post_id=_ID))
    post = SimpleNamespace(post_id=_ID)
    zone = ZoneInfo("America/Bogota")
    said = planner_provider._video_note(_ID, planned, post, zone)
    if case in ("ready", "cancelled_event"):
        assert said == ""
        return
    assert said == planner_vm.build_card(item, zone=zone, connections={}).readiness_note
    assert "Reprograma" not in said and "esté lista" not in said
    assert {"late": "confírmalo para que salga", "very_late": "elige otra hora"}.get(
        case, _PART_LOST
    ) in said


def test_the_events_panel_puts_the_videos_words_before_its_other_notes() -> None:
    drawn = str(planner_drawer._detail_body().render())
    assert "video_note" in drawn
