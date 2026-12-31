"""m-25026640, delivery 3: an approved Clip with AI children says the truth about its
final. The real `ContentService.approve` / `clip_final_view` / `final_view` over the
backend suite's memory world, read by the screen's own functions."""

from __future__ import annotations

import asyncio
import json
import time
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

import pytest
from qualify_api.creative import clip_final as cf
from qualify_api.creative.draft_mode import DRAFT_EXPIRED_TEXT, draft_state, draft_summary
from qualify_api.creative.fsm import APPROVED, GENERATED
from qualify_creative.queue_errors import UNCERTAIN_VIDEO_TEXT

from packages.api.tests import test_clip_ai_parts as ai
from packages.api.tests import test_clip_final as back
from packages.api.tests.test_content_service import TENANT_ID, USER_ID
from Qualify import (
    creative_pages,
    creative_state,
    final_review_provider,
    final_review_state,
    planner_vm,
    tiktok_vm,
    variations_provider,
    variations_state,
)
from Qualify import creative_provider as provider
from Qualify import creative_vm as vm
from Qualify import test_creative_state as screen
from Qualify.creative_state import CreativeState
from Qualify.final_review_panel import final_review_panel
from Qualify.final_review_state import FinalReviewState
from Qualify.final_review_vm import (
    FINAL_APPROVED_NOTE,
    FINAL_NIGHT_RUNNING_NOTE,
    FINAL_SCHEDULED_NOTE,
    PANEL_NOTICE_ID,
    PANEL_RETRY_ID,
    FinalPanelVM,
)

_OLD = time.time() - 30 * 86400


@pytest.fixture(autouse=True)
def _switches(monkeypatch: pytest.MonkeyPatch) -> None:
    back._switches.__wrapped__(monkeypatch)


def _wire(monkeypatch: pytest.MonkeyPatch, content: Any, repo: Any, store: Any) -> None:
    monkeypatch.setattr(provider, "production_content_service", lambda: content)
    monkeypatch.setattr(provider, "_plain_repository", lambda: repo)
    monkeypatch.setattr(provider, "_plain_parts", lambda: store)


class Parts:
    """A Clip with `count` AI parts, made and assembled, «Por aprobar»."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, count: int = 2) -> None:
        self.world = ai._world()
        brief = ai._clip(
            (ai._own(4.0), *(ai._block(n, 4 + n % 2) for n in range(count))),
            tuple(ai._entry(4 + n % 2) for n in range(count)),
        )
        made = ai._create(self.world, brief)
        self.clip, self.parts = made.clip_id, made.part_ids
        keys = {part: ai._made(self.world, part) for part in self.parts}
        self.world.content.run_generation(tenant_id=TENANT_ID, draft_id=self.clip)
        repo = self.world.repo
        assert repo.drafts[self.clip].status == GENERATED
        back._wire_children(repo)
        self.world.content.dispatcher = back.FinalsDispatcher()
        self.world.content._clip_final_store = back.MemoryClipFinal(repo)  # noqa: SLF001
        self.assets: dict[UUID, UUID] = {}
        for part, key in keys.items():
            back._variant(repo, part)
            video = back._video(key, {"draft": back._draft(finish="clip")})
            repo.media[part] = [video]
            self.assets[part] = video.id
        self.video = back._video(f"t/{TENANT_ID}/generated/c/r1/local.mp4", {})
        repo.media[self.clip] = [self.video]
        _wire(monkeypatch, self.world.content, repo, self.world.store)

    def approve(self) -> None:
        (variant,) = self.world.repo.variants_for(tenant_id=TENANT_ID, draft_id=self.clip)[:1]
        self.world.content.approve(
            tenant_id=TENANT_ID, draft_id=self.clip, variant_id=variant.id, user_id=USER_ID
        )

    def mark(self, part: UUID, *, refund: bool = True, **changes: Any) -> None:
        self.world.repo.set_video_draft(
            tenant_id=TENANT_ID, asset_id=self.assets[part], changes=changes
        )
        if refund and changes.get("status") == "failed":
            # D9, as the worker: a final that failed gives its seconds back
            self.world.content._refund_final_part(  # noqa: SLF001
                TENANT_ID, part, "final_failed", (self.assets[part],)
            )

    def mark_clip(self, **changes: Any) -> None:
        self.world.repo.set_video_draft(
            tenant_id=TENANT_ID, asset_id=self.video.id, changes=changes
        )

    def seen(self) -> vm.VideoDraftVM:
        found = provider.final_video_state(TENANT_ID, self.clip)
        assert found is not None
        return found

    def used(self) -> int:
        assert self.world.ledger is not None
        return self.world.ledger.balance(tenant_id=TENANT_ID, brand_id=back.BRAND_ID).videos_used


@pytest.mark.parametrize("count", [2, 3])
def test_waiting_says_the_servers_words_and_is_no_error(
    monkeypatch: pytest.MonkeyPatch, count: int
) -> None:
    clip = Parts(monkeypatch, count)
    clip.approve()
    video = clip.seen()
    assert video.state == vm.VIDEO_RENDERING and video.rendering and not video.can_retry
    assert video.badge == vm.FINAL_PREPARING_LABEL and video.note == cf.WAITING_TEXT
    assert vm.final_poll_step(video) == vm.FINAL_POLL_CONTINUE
    notice = vm.approval_notice(video, ready=False)
    assert notice.kind == "info" and notice.text == cf.WAITING_TEXT
    assert vm.final_pending_note(video) == cf.WAITING_TEXT
    assert video.failed_parts == ""


@pytest.mark.parametrize("count", [2, 3])
def test_a_failed_part_is_named_and_offers_a_retry(
    monkeypatch: pytest.MonkeyPatch, count: int
) -> None:
    clip = Parts(monkeypatch, count)
    clip.approve()
    clip.mark(clip.parts[1], status="failed")
    video = clip.seen()
    assert video.state == vm.VIDEO_FAILED and video.can_retry and not video.expired
    assert video.note == cf.CHILD_FINAL_FAILED_TEXT and video.tone == "error"
    assert video.failed_parts == "No salió: parte con IA 2."
    assert vm.final_poll_step(video) == vm.FINAL_POLL_CONTINUE
    assert vm.approval_notice(video).kind == "error"
    assert vm.approval_notice(video).text == cf.CHILD_FINAL_FAILED_TEXT
    assert vm.final_pending_note(video) == cf.CHILD_FINAL_FAILED_TEXT


@pytest.mark.parametrize(
    ("count", "failed", "line"),
    [
        (2, (0, 1), "No salieron: partes con IA 1 y 2."),
        (3, (2, 1), "No salieron: partes con IA 2 y 3."),
        (3, (0, 1, 2), "No salieron: partes con IA 1, 2 y 3."),
    ],
)
def test_several_failed_parts_are_named_in_order(
    monkeypatch: pytest.MonkeyPatch, count: int, failed: tuple[int, ...], line: str
) -> None:
    clip = Parts(monkeypatch, count)
    clip.approve()
    for at in failed:
        clip.mark(clip.parts[at], status="failed")
    assert clip.seen().failed_parts == line


def test_a_part_that_never_left_is_stuck(monkeypatch: pytest.MonkeyPatch) -> None:
    clip = Parts(monkeypatch)
    clip.approve()
    clip.mark(clip.parts[0], status="draft")
    video = clip.seen()
    assert video.note == cf.CHILD_FINAL_STUCK_TEXT and video.can_retry
    assert video.failed_parts == "No salió: parte con IA 1."


@pytest.mark.parametrize("count", [2, 3])
def test_a_failed_assembly_names_no_part(monkeypatch: pytest.MonkeyPatch, count: int) -> None:
    clip = Parts(monkeypatch, count)
    clip.approve()
    clip.mark_clip(status=cf.CLIP_FINAL_FAILED)
    video = clip.seen()
    assert video.note == cf.CLIP_FINAL_FAILED_TEXT and video.can_retry
    assert video.failed_parts == ""


@pytest.mark.parametrize("count", [2, 3])
def test_expired_not_given_back_offers_the_retry_that_settles_it(
    monkeypatch: pytest.MonkeyPatch, count: int
) -> None:
    clip = Parts(monkeypatch, count)
    clip.approve()
    clip.mark(clip.parts[0], status="draft", created_at=_OLD)
    video = clip.seen()
    assert video.note == cf.CHILD_EXPIRED_UNSETTLED_TEXT and video.can_retry
    assert video.failed_parts == "" and not video.expired


@pytest.mark.parametrize("also_failed", [False, True])
def test_expired_and_given_back_has_no_button_and_never_recreate(
    monkeypatch: pytest.MonkeyPatch, also_failed: bool
) -> None:
    clip = Parts(monkeypatch, 3)
    clip.approve()
    clip.mark(clip.parts[0], status="failed", error=DRAFT_EXPIRED_TEXT)
    if also_failed:
        clip.mark(clip.parts[2], status="failed")
    video = clip.seen()
    assert video.note == cf.CHILD_EXPIRED_TEXT and video.tone == "warn"
    assert not video.can_retry and not video.expired and video.failed_parts == ""
    assert vm.approval_notice(video) == ("warning", cf.CHILD_EXPIRED_TEXT, True, False)
    assert vm.final_pending_note(video) == cf.CHILD_EXPIRED_TEXT


def test_ready_takes_the_path_of_any_other_video(monkeypatch: pytest.MonkeyPatch) -> None:
    clip = Parts(monkeypatch)
    clip.approve()
    clip.mark_clip(status="final_ready", final_object_key="t/x/final.mp4")
    video = clip.seen()
    assert video.state == vm.VIDEO_FINAL_READY and video.can_review_final
    assert not video.clip_final


def test_the_piece_and_variations_read_the_same_state(monkeypatch: pytest.MonkeyPatch) -> None:
    clip = Parts(monkeypatch)
    clip.approve()
    detail = SimpleNamespace(
        id=clip.clip, status="approved", media=clip.world.repo.media[clip.clip]
    )
    monkeypatch.setattr(
        variations_provider,
        "_service",
        lambda: SimpleNamespace(approve_angle=lambda **_kw: detail),
    )
    video = variations_provider.approve_variation_angle(TENANT_ID, str(clip.clip), USER_ID, "s")
    assert video == clip.seen()


def test_any_other_video_is_untouched_and_not_read(monkeypatch: pytest.MonkeyPatch) -> None:
    def no_read() -> Any:
        raise AssertionError("read for a video that is not a Clip's final")

    monkeypatch.setattr(provider, "production_content_service", no_read)
    for block in (
        {"status": "rendering"},
        {"status": "failed"},
        {"finish": "video", "status": "draft"},
        {"finish": cf.FINISH_CLIP_FINAL, "status": "final_ready"},
    ):
        assert (
            provider.clip_final_video(TENANT_ID, TENANT_ID, [{"draft": block}], approved=True)
            is None
        )
    waiting = {"draft": {"finish": cf.FINISH_CLIP_FINAL, "status": cf.CLIP_FINAL_PENDING}}
    assert provider.clip_final_video(TENANT_ID, TENANT_ID, [waiting], approved=False) is None


@pytest.mark.parametrize("count", [2, 3])
def test_what_is_announced_is_what_approving_charges_with_a_trimmed_part(
    monkeypatch: pytest.MonkeyPatch, count: int
) -> None:
    clip = Parts(monkeypatch, count)
    assert provider.clip_approval_facts(TENANT_ID, clip.clip) == provider.ClipApprovalFacts(
        ai_parts=True, trimmed=False
    )
    record = clip.world.repo.drafts[clip.clip]
    brief = clip.world.repo.briefs[record.brief_id]
    segments = list(brief.media.segments)
    segments[1] = segments[1].model_copy(update={"end_s": segments[1].end_s - 2})
    clip.world.repo.briefs[record.brief_id] = brief.model_copy(
        update={"media": brief.media.model_copy(update={"segments": tuple(segments)})}
    )
    assert provider.clip_approval_facts(TENANT_ID, clip.clip).trimmed
    quote = provider.approval_videos(TENANT_ID, clip.clip)
    assert quote is not None
    before = clip.used()
    clip.approve()
    assert clip.used() - before == quote[0] > 0
    assert provider.clip_approval_facts(TENANT_ID, clip.clip) == provider.ClipApprovalFacts()


def test_a_failed_scene_shows_no_part_line(monkeypatch: pytest.MonkeyPatch) -> None:
    world = back._world()
    made = back._made_scene_clip(world, duration=6)
    _wire(monkeypatch, world.content, world.repo, SimpleNamespace(parts_of=lambda **_kw: ()))
    assert not provider.clip_approval_facts(TENANT_ID, made.clip_id).ai_parts
    back._approve(world, made)
    world.repo.set_video_draft(
        tenant_id=TENANT_ID, asset_id=made.scene_asset, changes={"status": "failed"}
    )
    world.content._refund_final_part(  # noqa: SLF001
        TENANT_ID, made.scene_id, "final_failed", (made.scene_asset,)
    )
    video = provider.final_video_state(TENANT_ID, made.clip_id)
    assert video is not None and video.note == cf.CHILD_FINAL_FAILED_TEXT
    assert video.failed_parts == ""
    block = draft_state(world.repo.media[made.clip_id][0].params)
    assert block is not None and block["finish"] == cf.FINISH_CLIP_FINAL


def test_the_part_line_is_sorted_without_repeats() -> None:
    assert vm.failed_parts_line([3, 1, 3]) == "No salieron: partes con IA 1 y 3."
    assert vm.failed_parts_line([]) == ""
    assert replace(vm.NO_VIDEO_DRAFT).failed_parts == ""


def _on_route(monkeypatch: pytest.MonkeyPatch, path: str) -> None:
    router = SimpleNamespace(url=SimpleNamespace(path=path, query_parameters={}))
    monkeypatch.setattr(CreativeState, "router", property(lambda _s: router), raising=False)


# -- the screen's state: the approval card, the poll and «Revisa el video» ----------------


async def test_the_poll_says_the_servers_words_when_a_clips_final_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    words = cf.CHILD_EXPIRED_TEXT
    failed = vm.clip_final_video_vm(cf.ClipFinalView("expired", words))
    assert failed is not None
    monkeypatch.delenv("QUALIFY_CREATIVE_DISPATCHER", raising=False)
    state, _light, _full = screen._polling(monkeypatch, str(UUID(int=30)), [failed])
    events = screen._no_tiktok([e async for e in CreativeState.poll_final.fn(state)])
    assert len(events) == 1 and "Crea el video de nuevo" in str(events[0])
    assert "reintentarlo" not in str(events[0])


async def test_a_clips_final_is_watched_past_the_usual_window(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert provider.CLIP_FINAL_POLL_WINDOW_SECONDS == 7 * provider.FINAL_POLL_WINDOW_SECONDS
    waiting = vm.clip_final_video_vm(cf.ClipFinalView("waiting", cf.WAITING_TEXT))
    ready = screen._video("final")
    assert waiting is not None
    monkeypatch.delenv("QUALIFY_CREATIVE_DISPATCHER", raising=False)
    state, light, _full = screen._polling(monkeypatch, str(UUID(int=31)), [waiting, waiting, ready])
    # the usual window is over at once: only a Clip's own keeps it looking
    monkeypatch.setattr(creative_state, "_FINAL_POLL_BUDGET_SECONDS", 0)
    monkeypatch.setattr(creative_state, "_CLIP_FINAL_POLL_SLOW_SECONDS", 0)
    state.draft.video_draft = waiting
    _on_route(monkeypatch, f"/drafts/{UUID(int=31)}")
    events = screen._no_tiktok([e async for e in CreativeState.poll_final.fn(state)])
    assert len(light) == 3 and len(events) == 1


@pytest.mark.parametrize(("kind", "version", "reads"), [("clip", None, 1), ("image", None, 0)])
def test_the_approval_card_reads_the_clips_facts_only_for_a_clip(
    monkeypatch: pytest.MonkeyPatch, kind: str, version: UUID | None, reads: int
) -> None:
    asked: list[UUID] = []

    def facts(_tenant: UUID, draft_id: UUID, *_v: UUID) -> provider.ClipApprovalFacts:
        asked.append(draft_id)
        return provider.ClipApprovalFacts(ai_parts=True, trimmed=True)

    monkeypatch.setattr(creative_state, "clip_approval_facts", facts)
    monkeypatch.setattr(creative_state, "approval_videos", lambda *_a: (10, 30, 40, "1"))
    piece = UUID(int=32)

    class _State:
        draft = SimpleNamespace(draft_id=str(piece), kind=kind, can_approve=True)
        approve_videos_text, approve_videos_short = "", False

        async def __aenter__(self) -> Any:
            return self

        async def __aexit__(self, *_a: object) -> None:
            return None

        def _moved_on(self, _draft_id: UUID) -> bool:
            return False

    state = _State()
    asyncio.run(CreativeState._load_approval_videos(state, TENANT_ID, piece, version))  # type: ignore[arg-type]
    assert len(asked) == reads
    assert state.approve_ai_parts is state.approve_trimmed is bool(reads)


@pytest.mark.parametrize("count", [2, 3])
def test_revisa_el_video_shows_the_clips_failure_not_the_drafts(
    monkeypatch: pytest.MonkeyPatch, count: int
) -> None:
    clip = Parts(monkeypatch, count)
    clip.approve()
    clip.mark(clip.parts[1], status="failed")
    repo = clip.world.repo

    class _Session:
        def __enter__(self) -> Any:
            return self

        def __exit__(self, *_a: object) -> None:
            return None

        def get(self, _model: Any, _id: UUID) -> Any:
            return SimpleNamespace(
                title="Video", status="approved", brand_id=back.BRAND_ID, revision=1
            )

        def scalars(self, query: Any) -> list[Any]:
            return repo.media[clip.clip] if "image_assets" in str(query) else []

        def scalar(self, _query: Any) -> Any:
            return SimpleNamespace(role="owner")

    monkeypatch.setattr(final_review_provider, "tenant_session", lambda _t: _Session())
    monkeypatch.setattr(final_review_provider, "tenant_timezone", lambda _t: "America/Bogota")
    monkeypatch.setattr(final_review_provider, "candidate_ids", lambda _t: ())
    monkeypatch.setattr(
        final_review_provider,
        "failed_final_discardable",
        lambda *, tenant_id, draft_ids: frozenset(draft_ids),
    )
    monkeypatch.setattr(final_review_provider, "issue_view_path", lambda *_a: "/v")
    monkeypatch.setattr(
        final_review_provider,
        "production_content_service",
        lambda: SimpleNamespace(creations_balance=lambda **_kw: None),
    )
    panel, _manifest = final_review_provider.load_final_panel(TENANT_ID, clip.clip, USER_ID)
    assert panel.state == vm.VIDEO_FAILED and panel.can_retry and not panel.can_confirm
    assert panel.note == cf.CHILD_FINAL_FAILED_TEXT
    assert panel.failed_parts == "No salió: parte con IA 2."
    assert panel.can_discard  # the card's rule, asked for this piece


# -- after the UX and code reviews --------------------------------------------------------


class _Night(back.FinalsDispatcher):
    supports_deferred_final = True


@pytest.mark.parametrize("count", [2, 3])
def test_finals_left_to_the_night_say_what_any_other_video_says(
    monkeypatch: pytest.MonkeyPatch, count: int
) -> None:
    clip = Parts(monkeypatch, count)
    clip.world.content.dispatcher = _Night()
    clip.approve()
    video = clip.seen()
    assert video.state == vm.VIDEO_FINAL_SCHEDULED and video.badge == "Video final mañana"
    assert video.note == "Tu video final estará listo mañana temprano."
    assert not video.rendering and not video.clip_final
    assert vm.final_poll_step(video) == vm.FINAL_POLL_STOP
    assert vm.approval_notice(video).text == FINAL_APPROVED_NOTE
    wait = tiktok_vm.final_wait_vm(tiktok_vm.REASON_DRAFT_PENDING, video.state, video.note)
    assert wait.note == tiktok_vm.FINAL_WAIT_TOMORROW


def test_the_night_run_is_watched_and_one_part_at_once_is_not_the_night(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clip = Parts(monkeypatch)
    clip.world.content.dispatcher = _Night()
    clip.approve()
    for part in clip.parts:
        clip.mark(part, status="rendering")
    video = clip.seen()
    assert video.rendering and video.badge == "Video final mañana"
    assert video.note in (FINAL_NIGHT_RUNNING_NOTE, FINAL_SCHEDULED_NOTE)
    clip.mark(clip.parts[0], final_nightly=False)
    assert clip.seen().note == cf.WAITING_TEXT


@pytest.mark.parametrize("count", [2, 3])
def test_a_failed_part_keeps_watching_the_others_and_the_line_grows(
    monkeypatch: pytest.MonkeyPatch, count: int
) -> None:
    clip = Parts(monkeypatch, count)
    clip.approve()
    clip.mark(clip.parts[0], status="failed")
    video = clip.seen()
    assert video.state == vm.VIDEO_FAILED and video.can_retry and video.rendering
    assert vm.final_poll_step(video) == vm.FINAL_POLL_CONTINUE
    assert vm.approval_notice(video).kind == "error"
    clip.mark(clip.parts[1], status="failed")
    later = clip.seen()
    assert later != video and later.failed_parts == "No salieron: partes con IA 1 y 2."
    assert later.rendering is (count == 3)


def test_a_failed_scene_besides_a_part_leaves_the_line_out(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clip = Parts(monkeypatch)
    clip.approve()
    for part in clip.parts:
        clip.mark(part, status="failed")
    # one of the two has no «Parte con IA n»: naming the other would tell half of it
    monkeypatch.setattr(provider, "_ai_part_numbers", lambda *_a: [1])
    assert clip.seen().failed_parts == ""


def test_elsewhere_the_toast_is_the_label_with_the_way_to_the_piece() -> None:
    for state, retry, kind in (("waiting", False, "info"), ("failed", True, "error")):
        video = vm.clip_final_video_vm(cf.ClipFinalView(state, "texto", can_retry=retry))
        assert video is not None
        notice = vm.approval_notice(video, ready=True, elsewhere="Ábrela")
        assert notice == (kind, video.badge, False, True)
    gone = vm.clip_final_video_vm(cf.ClipFinalView("expired", cf.CHILD_EXPIRED_TEXT))
    assert gone is not None
    notice = vm.approval_notice(gone, elsewhere="Ábrela")
    assert notice == ("warning", "Falta el video final", False, True)
    assert variations_state._NOTICE_TONES[notice.kind] == "warn"


def test_tiktok_promises_no_minutes_for_a_clip_and_says_why_once_expired() -> None:
    reason = tiktok_vm.REASON_DRAFT_PENDING
    waiting = tiktok_vm.final_wait_vm(reason, "rendering", cf.WAITING_TEXT, clip_final=True)
    assert waiting.note == tiktok_vm.FINAL_WAIT_NOTE
    gone = tiktok_vm.final_wait_vm(
        reason, "failed", cf.CHILD_EXPIRED_TEXT, clip_final=True, expired=True
    )
    assert gone.note == cf.CHILD_EXPIRED_TEXT


@pytest.mark.parametrize("missed", ["", "overdue", "expired"])
def test_the_weeks_card_says_the_clips_own_words_unless_the_time_passed(missed: str) -> None:
    item = planner_vm.CardInput(
        event_id="e",
        post_id="p",
        scheduled_at=datetime(2026, 12, 30, 15, tzinfo=UTC),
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
        final_state="failed",
        overdue=missed == "overdue",
        expired=missed == "expired",
        final_badge="Falta el video final",
        final_tone="warn",
        final_note=cf.CHILD_EXPIRED_TEXT,
    )
    card = planner_vm.build_card(item, zone=ZoneInfo("America/Bogota"), connections={})
    if not missed:
        assert card.readiness_note == cf.CHILD_EXPIRED_TEXT and card.approval_tone == "warn"
        return
    assert card.readiness_note != cf.CHILD_EXPIRED_TEXT
    plain = planner_vm.build_card(
        replace(item, final_note=""), zone=ZoneInfo("America/Bogota"), connections={}
    )
    assert card == plain
    if missed == "overdue":
        assert card.readiness_note.startswith("No salió a las")


def _panel(monkeypatch: pytest.MonkeyPatch, clip: Parts, events: list[Any]) -> Any:
    repo = clip.world.repo
    queries: list[str] = []

    class _Session:
        def __enter__(self) -> Any:
            return self

        def __exit__(self, *_a: object) -> None:
            return None

        def get(self, _model: Any, _id: UUID) -> Any:
            return SimpleNamespace(
                title="Video", status="approved", brand_id=back.BRAND_ID, revision=1
            )

        def scalars(self, query: Any) -> list[Any]:
            queries.append(str(query))
            text = str(query)
            if "FROM image_assets" in text:
                return repo.media[clip.clip]
            return events if "FROM calendar_events" in text else []

        def scalar(self, _query: Any) -> Any:
            return SimpleNamespace(role="owner")

    monkeypatch.setattr(final_review_provider, "tenant_session", lambda _t: _Session())
    monkeypatch.setattr(final_review_provider, "tenant_timezone", lambda _t: "America/Bogota")
    monkeypatch.setattr(final_review_provider, "candidate_ids", lambda _t: ())
    monkeypatch.setattr(
        final_review_provider,
        "failed_final_discardable",
        lambda *, tenant_id, draft_ids: frozenset(),
    )
    monkeypatch.setattr(final_review_provider, "issue_view_path", lambda *_a: "/v")
    monkeypatch.setattr(
        final_review_provider,
        "production_content_service",
        lambda: SimpleNamespace(creations_balance=lambda **_kw: None),
    )
    panel, _manifest = final_review_provider.load_final_panel(TENANT_ID, clip.clip, USER_ID)
    final_review_provider.failed_candidate_ids(TENANT_ID)
    assert "parent_draft_id IS NULL" in queries[-1] and "try_key IS NULL" in queries[-1]
    return panel


@pytest.mark.parametrize("hours", [-2, -48])
def test_a_missed_time_is_still_said_above_the_clips_words(
    monkeypatch: pytest.MonkeyPatch, hours: int
) -> None:
    clip = Parts(monkeypatch)
    clip.approve()
    clip.mark(clip.parts[1], status="failed")
    event = SimpleNamespace(id=uuid4(), scheduled_at=datetime.now(UTC) + timedelta(hours=hours))
    panel = _panel(monkeypatch, clip, [event])
    assert panel.note.startswith("No salió a las" if hours == -2 else "La hora de esta")
    assert panel.clip_note == cf.CHILD_FINAL_FAILED_TEXT
    assert panel.failed_parts == "No salió: parte con IA 2." and panel.can_retry


@pytest.mark.parametrize("still_failed", [False, True])
async def test_the_retry_button_shows_it_works_takes_one_tap_and_keeps_the_focus(
    monkeypatch: pytest.MonkeyPatch, still_failed: bool
) -> None:
    state = screen._state(monkeypatch)
    piece = UUID(int=40)
    monkeypatch.setattr(CreativeState, "_route_draft_id", lambda _s: piece)
    calls: list[UUID] = []
    busy: list[bool] = []

    def retry(_tenant: UUID, draft_id: UUID) -> Any:
        calls.append(draft_id)
        busy.append(state.retrying_final)
        return SimpleNamespace(video_draft=replace(vm.NO_VIDEO_DRAFT, can_retry=still_failed))

    monkeypatch.setattr(creative_state, "retry_final", retry)
    monkeypatch.setattr(CreativeState, "_apply_detail", lambda _s, _vm: True)
    monkeypatch.setattr(CreativeState, "_starts_final_poll", lambda _s, _vm: False)
    events = [e async for e in CreativeState.retry_final_render.fn(state)]
    assert calls == [piece] and busy == [True] and not state.retrying_final
    wanted = vm.VIDEO_RETRY_ID if still_failed else vm.VIDEO_NOTICE_ID
    assert len(events) == 1 and wanted in str(events[0])
    state.retrying_final = True  # the second tap, while the first is on its way
    assert [e async for e in CreativeState.retry_final_render.fn(state)] == []
    assert calls == [piece]


async def test_a_clips_watch_stops_once_the_owner_goes_elsewhere(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    waiting = vm.clip_final_video_vm(cf.ClipFinalView("waiting", cf.WAITING_TEXT))
    assert waiting is not None
    monkeypatch.delenv("QUALIFY_CREATIVE_DISPATCHER", raising=False)
    state, light, _full = screen._polling(monkeypatch, str(UUID(int=41)), [waiting])
    state.draft.video_draft = waiting
    _on_route(monkeypatch, "/planner")
    events = screen._no_tiktok([e async for e in CreativeState.poll_final.fn(state)])
    assert events == [] and light == [] and state._final_polling_id == ""


@pytest.mark.parametrize("count", [2, 3])
def test_the_trim_note_is_only_for_a_trim_of_a_part_still_to_pay(
    monkeypatch: pytest.MonkeyPatch, count: int
) -> None:
    clip = Parts(monkeypatch, count)
    repo = clip.world.repo
    record = repo.drafts[clip.clip]
    brief = repo.briefs[record.brief_id]
    own, part, *rest = brief.media.segments

    def play(*segments: Any) -> bool:
        media = brief.media.model_copy(update={"segments": tuple(segments)})
        repo.briefs[record.brief_id] = brief.model_copy(update={"media": media})
        return provider.clip_approval_facts(TENANT_ID, clip.clip).trimmed

    middle = (part.start_s + part.end_s) / 2
    halves = (
        part.model_copy(update={"end_s": middle}),
        part.model_copy(update={"start_s": middle}),
    )
    short = part.model_copy(update={"end_s": part.end_s - 2})
    assert not play(own, part, *rest)
    assert not play(own, part, part, *rest)  # twice on the track
    assert not play(own, *halves, *rest)  # split, all of it played
    assert play(own, short, *rest)
    assert play(own, short, short, *rest)
    # the same on a previous version, read with its own brief
    monkeypatch.setattr(provider, "_version_brief_id", lambda *_a: record.brief_id)
    facts = provider.clip_approval_facts(TENANT_ID, clip.clip, uuid4())
    assert facts == provider.ClipApprovalFacts(ai_parts=True, trimmed=True)
    # paid already: nothing of it is counted now
    first = clip.parts[0]
    repo.drafts[first] = replace(repo.drafts[first], status=APPROVED)
    assert not provider.clip_approval_facts(TENANT_ID, clip.clip).trimmed


def test_the_other_piece_does_not_keep_the_approval_lines(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    state = screen._state(monkeypatch)
    state.approve_ai_parts = state.approve_trimmed = True
    monkeypatch.setattr(CreativeState, "_fill_edit_fields", lambda _s: None)
    other = screen._final_vm(str(UUID(int=42)), "draft")
    other.variants, other.image_texts = (), ()
    CreativeState._apply_detail(state, other)
    assert not state.approve_ai_parts and not state.approve_trimmed


# -- the sentence before approving (founder, 2026-12-24) ----------------------------------


def test_the_card_puts_the_ai_parts_sentence_over_the_other_two() -> None:
    rendered = str(creative_pages._decision_bar())
    encoded = [
        json.dumps(text)[1:-1]
        for text in (
            vm.APPROVE_AI_PARTS_NOTE,
            "Tarda unos minutos. Cuando esté listo eliges el día",
            "Te quedas con esta versión. Después eliges el día",
        )
    ]
    assert vm.APPROVE_AI_PARTS_NOTE == (
        "Te quedas con esta versión y preparamos el video en alta calidad. Puede estar en "
        "unos minutos o mañana temprano. Antes de que salga, lo miras y lo confirmas."
    )
    at = [rendered.index(text) for text in encoded]
    assert rendered.index("approve_ai_parts") < at[0] < at[1] < at[2]


@pytest.mark.parametrize("count", [2, 3])
def test_a_clip_with_ai_parts_gets_the_new_sentence(
    monkeypatch: pytest.MonkeyPatch, count: int
) -> None:
    clip = Parts(monkeypatch, count)
    assert provider.clip_approval_facts(TENANT_ID, clip.clip).ai_parts


def test_a_clip_with_only_scenes_keeps_the_sentence_it_had(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    world = back._world()
    made = back._made_scene_clip(world)
    _wire(monkeypatch, world.content, world.repo, SimpleNamespace(parts_of=lambda **_kw: ()))
    assert not provider.clip_approval_facts(TENANT_ID, made.clip_id).ai_parts
    # and its own video has no vista previa: the plain «Después eliges…»
    params = [item.params for item in world.repo.media[made.clip_id]]
    assert draft_summary(params)[0] == ""


def test_any_other_video_keeps_its_sentence(monkeypatch: pytest.MonkeyPatch) -> None:
    piece = SimpleNamespace(status=GENERATED, brief_id=uuid4())
    repo = SimpleNamespace(get_draft=lambda **_kw: piece)
    _wire(monkeypatch, None, repo, SimpleNamespace(parts_of=lambda **_kw: ()))
    assert not provider.clip_approval_facts(TENANT_ID, uuid4()).ai_parts
    assert draft_summary([{"draft": back._draft()}])[0] == vm.VIDEO_DRAFT


def test_a_previous_version_that_can_be_approved_gets_it_too(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clip = Parts(monkeypatch)
    record = clip.world.repo.drafts[clip.clip]
    monkeypatch.setattr(provider, "_version_brief_id", lambda *_a: record.brief_id)
    piece, version = str(clip.clip), uuid4()

    class _State:
        draft = SimpleNamespace(draft_id=piece, kind="clip", can_approve=True)
        approve_videos_text, approve_videos_short = "", False

        async def __aenter__(self) -> Any:
            return self

        async def __aexit__(self, *_a: object) -> None:
            return None

        def _moved_on(self, _draft_id: UUID) -> bool:
            return False

    monkeypatch.setattr(creative_state, "approval_videos", lambda *_a: None)
    state = _State()
    asyncio.run(
        CreativeState._load_approval_videos(state, TENANT_ID, clip.clip, version)  # type: ignore[arg-type]
    )
    assert state.approve_ai_parts and not state.approve_trimmed


# -- an expired Clip offers a new one (founder, 2026-12-24) --------------------------------


def test_an_expired_clip_offers_a_new_one_and_never_to_make_it_again(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clip = Parts(monkeypatch)
    clip.approve()
    clip.mark(clip.parts[0], status="failed", error=DRAFT_EXPIRED_TEXT)
    video = clip.seen()
    assert video.final_expired and not video.can_retry
    assert video.state != vm.VIDEO_EXPIRED  # «Crearla otra vez» hangs off that state
    assert _panel(monkeypatch, clip, []).create_another


@pytest.mark.parametrize("status", ["rendering", "failed"])
def test_a_clip_that_is_not_expired_offers_no_new_one(
    monkeypatch: pytest.MonkeyPatch, status: str
) -> None:
    clip = Parts(monkeypatch)
    clip.approve()
    clip.mark(clip.parts[0], status=status)
    assert not clip.seen().final_expired
    assert not _panel(monkeypatch, clip, []).create_another


def test_the_link_is_the_approved_cards_own_button_once_per_screen() -> None:
    notice = str(creative_pages._video_draft_notice())
    panel = str(final_review_panel())
    label = json.dumps(creative_pages.APPROVED_CREATE_ANOTHER)[1:-1]
    for rendered in (notice, panel):
        assert rendered.count(label) == 1 and "go_create_another" in rendered
        assert "var(--q-tap)" in rendered or "44px" in rendered
    condition = notice[: notice.index(label)]
    for name in ("final_expired", "can_retry", "show_approved_next"):
        assert name in condition
    assert "create_another" in panel


@pytest.mark.parametrize("still_failed", [False, True])
async def test_the_panels_retry_keeps_the_focus_in_the_panel(
    monkeypatch: pytest.MonkeyPatch, still_failed: bool
) -> None:
    class _Panel:
        panel = FinalPanelVM(piece_id=str(UUID(int=43)), can_retry=True)
        busy, _load_token = False, 0

        async def __aenter__(self) -> Any:
            return self

        async def __aexit__(self, *_a: object) -> None:
            return None

        async def _identity(self) -> tuple[UUID, UUID]:
            return TENANT_ID, USER_ID

        async def _write_if_current(self, *_a: object, **_kw: object) -> bool:
            return True

        async def _read(self, _piece: UUID) -> None:
            self.panel = replace(self.panel, can_retry=still_failed)

    monkeypatch.setattr(final_review_state, "retry_review", lambda *_a: "inflight")
    state = _Panel()
    event = await FinalReviewState.retry.fn(state)  # type: ignore[arg-type]
    assert (PANEL_RETRY_ID if still_failed else PANEL_NOTICE_ID) in str(event[0])
    assert not state.busy


# -- with «Cancelar» of a Clip with AI parts (m-25400724) ----------------------------------


@pytest.mark.parametrize("night", [False, True], ids=["running", "tomorrow"])
def test_an_approved_clips_finals_leave_the_notice_and_nothing_of_its_own_to_cancel(
    monkeypatch: pytest.MonkeyPatch, night: bool
) -> None:
    clip = Parts(monkeypatch)
    if night:
        clip.world.content.dispatcher = _Night()
    dispatcher = clip.world.content.dispatcher
    clip.approve()
    video = clip.seen()
    assert video.state != ""  # with `queue_vm()`'s defaults the notice is on the page
    assert video.badge == ("Video final mañana" if night else "Preparando el video final")
    # «Cancelar» reads the Clip's own jobs, and every final is a part's
    assert dispatcher.finals and set(dispatcher.finals) <= set(clip.parts)


@pytest.mark.parametrize("change", ["redone", "new_part_taken_out"])
async def test_after_cancelling_a_part_the_approval_card_is_read_with_its_lines(
    monkeypatch: pytest.MonkeyPatch, change: str
) -> None:
    clip = Parts(monkeypatch)
    repo = clip.world.repo
    record = repo.drafts[clip.clip]
    brief = repo.briefs[record.brief_id]
    if change == "new_part_taken_out":  # the recipe it had, without the new part
        media = brief.media.model_copy(update={"segments": brief.media.segments[:-1]})
        repo.briefs[record.brief_id] = brief.model_copy(update={"media": media})
    after = SimpleNamespace(
        draft_id=str(clip.clip),
        kind="clip",
        can_approve=True,
        is_failed=False,
        queue=vm.queue_vm(cancelled=True, kept_previous=True),
    )

    class _State:
        draft, gen_draft_id, queue_cancelling, action_error = after, "", False, ""
        approve_videos_text, approve_videos_short = "", False
        approve_ai_parts, approve_trimmed = False, True
        _final_polling_id = _polling_draft_id = ""
        _load_approval_videos = CreativeState._load_approval_videos

        async def __aenter__(self) -> Any:
            return self

        async def __aexit__(self, *_a: object) -> None:
            return None

        async def _session_ids(self) -> tuple[UUID, UUID, UUID]:
            return TENANT_ID, uuid4(), USER_ID

        def _refresh_video(self, detail: Any) -> None:
            self.draft = detail

        def _moved_on(self, _draft_id: UUID) -> bool:
            return False

        async def _load_regen_creations(self, *_a: object) -> None:
            return None

        async def _refresh_creations(self, *_a: object) -> None:
            return None

    monkeypatch.setattr(creative_state, "cancel_draft_queue", lambda *_a: None)
    monkeypatch.setattr(creative_state, "draft_detail", lambda *_a: after)
    monkeypatch.setattr(creative_state, "approval_videos", lambda *_a: (1, 9, 10, "1 ene"))
    state = _State()
    await CreativeState.event_handlers["cancel_queue"].fn(state, str(clip.clip))
    assert state.approve_videos_text == vm.approval_videos_notice(1, 9, 10)
    assert state.approve_ai_parts and not state.approve_trimmed
    assert not state.queue_cancelling and not state.action_error


async def test_opening_a_piece_frees_a_retry_button_left_working(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class _State:
        retrying_final = True
        draft = None
        detail_loading, detail_error, action_error = False, "", ""
        poll_timed_out = edit_mode = just_approved = False

        async def __aenter__(self) -> Any:
            return self

        async def __aexit__(self, *_a: object) -> None:
            return None

        def _route_draft_id(self) -> UUID | None:
            return None

        async def _edit_login_context(self) -> str:
            return ""

        def _keeps_text_edit(self) -> bool:
            return False

    state = _State()
    async for _event in CreativeState.load_draft.fn(state):  # type: ignore[arg-type]
        pass
    assert not state.retrying_final


def test_on_a_phone_the_notice_takes_the_row_and_the_button_goes_below() -> None:
    rendered = str(creative_pages._video_draft_notice())
    wide = '["@media screen and (min-width: 0px)"] : ({ ["flex"] : "1 1 100%" })'
    desktop = '["@media screen and (min-width: 48em)"] : ({ ["flex"] : "1" })'
    assert wide in rendered and desktop in rendered
    assert 'wrap:"wrap"' in rendered  # without it the whole row would not push the button


# -- a final in doubt, or cancelled: a way out (m-25406905) ---------------------------------


@pytest.mark.parametrize(
    ("reason", "words"),
    [
        ("submission_uncertain", "No pudimos confirmar si la versión final"),
        ("cancelled", "Se canceló la versión final"),
    ],
)
async def test_a_dead_final_offers_a_new_one_and_the_watch_stops(
    monkeypatch: pytest.MonkeyPatch, reason: str, words: str
) -> None:
    clip = Parts(monkeypatch)
    clip.approve()
    clip.mark(clip.parts[0], status="failed", failure_reason=reason)
    clip.mark(clip.parts[1], status="part_final", part_final_key="t/x/part.mp4")
    video = clip.seen()
    assert video.note.startswith(words) and video.tone == "warn"
    assert video.final_expired and not video.can_retry and not video.rendering
    assert vm.final_poll_step(video) == vm.FINAL_POLL_FAILED
    panel = _panel(monkeypatch, clip, [])
    assert panel.create_another and not panel.can_retry and panel.note == video.note
    monkeypatch.delenv("QUALIFY_CREATIVE_DISPATCHER", raising=False)
    state, light, _full = screen._polling(monkeypatch, str(UUID(int=44)), [video])
    events = screen._no_tiktok([e async for e in CreativeState.poll_final.fn(state)])
    assert len(light) == 1 and len(events) == 1 and state._final_polling_id == ""


# -- a retry that cannot work, and taps from an older screen (m-25406905) -------------------


def _spent(clip: Parts) -> tuple[Any, ...]:
    ledger = clip.world.ledger
    assert ledger is not None
    return (
        clip.used(),
        list(clip.world.content.dispatcher.finals),
        list(clip.world.content._clip_final_store.opened),  # noqa: SLF001
        {key: list(row.final_refunded_assets) for key, row in ledger.rows.items()},
    )


def _tap_twice(clip: Parts) -> None:
    for _ in range(2):
        clip.world.content.retry_final(tenant_id=TENANT_ID, draft_id=clip.clip)


@pytest.mark.parametrize(
    "marks",
    [
        ({"status": "failed", "failure_reason": "submission_uncertain"}, {"status": "failed"}),
        ({"status": "failed", "failure_reason": "cancelled"}, {"status": "failed"}),
        (
            {"status": "failed", "failure_reason": "submission_uncertain"},
            {"status": "part_final", "part_final_key": "t/x/part.mp4"},
        ),
    ],
)
def test_a_tap_from_an_older_screen_on_a_dead_clip_asks_and_opens_nothing(
    monkeypatch: pytest.MonkeyPatch, marks: tuple[dict[str, Any], dict[str, Any]]
) -> None:
    clip = Parts(monkeypatch)
    clip.approve()
    for part, mark in zip(clip.parts, marks, strict=True):
        clip.mark(part, **mark)
    before = _spent(clip)
    _tap_twice(clip)
    assert _spent(clip) == before


@pytest.mark.parametrize("sibling", ["submission_uncertain", "", "cancelled"])
def test_the_tap_on_an_unmarked_expired_part_only_gives_back(
    monkeypatch: pytest.MonkeyPatch, sibling: str
) -> None:
    clip = Parts(monkeypatch)
    clip.approve()
    clip.mark(clip.parts[0], status="draft", created_at=_OLD)
    clip.mark(clip.parts[1], status="failed", failure_reason=sibling or None)
    used, finals, opened, _rows = _spent(clip)
    assert clip.seen().can_retry
    clip.world.content.retry_final(tenant_id=TENANT_ID, draft_id=clip.clip)
    after = _spent(clip)
    assert after[0] < used and after[1:3] == (finals, opened)
    video = clip.seen()
    assert video.note == cf.CHILD_EXPIRED_TEXT and not video.can_retry
    _tap_twice(clip)
    assert _spent(clip) == after


def test_a_video_no_retry_can_make_shows_why_and_the_way_on(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    words = "No pudimos preparar tu video final y ya no se puede intentar otra vez."
    service = SimpleNamespace(closed_final=lambda **_kw: words)
    monkeypatch.setattr(provider, "production_content_service", lambda: service)
    params = [{"draft": {"status": "failed"}}]
    video = provider.closed_final_video(TENANT_ID, TENANT_ID, params, approved=True)
    assert video is not None and video.note == words and video.tone == "warn"
    assert video.final_expired and not video.can_retry
    assert vm.approval_notice(video).text == words and vm.final_pending_note(video) == words
    assert vm.final_poll_step(video) == vm.FINAL_POLL_FAILED
    # nothing asked while there is nothing to offer: waiting, in doubt, or not approved
    monkeypatch.setattr(provider, "production_content_service", lambda: None)
    for block, approved in (
        ({"status": "rendering", "rendering_at": time.time()}, True),
        ({"status": "failed", "error": UNCERTAIN_VIDEO_TEXT}, True),
        ({"status": "failed"}, False),
    ):
        seen = provider.closed_final_video(
            TENANT_ID, TENANT_ID, [{"draft": block}], approved=approved
        )
        assert seen is None


@pytest.mark.parametrize("expired", [False, True])
def test_a_part_that_failed_without_a_refund_on_record_does_not_promise_one(
    monkeypatch: pytest.MonkeyPatch, expired: bool
) -> None:
    clip = Parts(monkeypatch)
    clip.approve()
    error = DRAFT_EXPIRED_TEXT if expired else "x"
    clip.mark(clip.parts[0], refund=False, status="failed", error=error)
    note = clip.seen().note
    assert "Te devolvimos" not in note and "segundos." not in note
    assert note.startswith("Ya no podemos" if expired else "No pudimos preparar")


@pytest.mark.parametrize("hours", [-2, -48])
def test_a_late_clip_still_on_its_way_adds_no_second_note(
    monkeypatch: pytest.MonkeyPatch, hours: int
) -> None:
    clip = Parts(monkeypatch)
    clip.approve()
    event = SimpleNamespace(id=uuid4(), scheduled_at=datetime.now(UTC) + timedelta(hours=hours))
    panel = _panel(monkeypatch, clip, [event])
    assert "sigue en camino" in panel.note and panel.clip_note == ""
