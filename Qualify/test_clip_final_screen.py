"""m-25026640, delivery 3: an approved Clip with AI children says the truth about its
final. The real `ContentService.approve` / `clip_final_view` / `final_view` over the
backend suite's memory world, read by the screen's own functions."""

from __future__ import annotations

import asyncio
import time
from dataclasses import replace
from types import SimpleNamespace
from typing import Any
from uuid import UUID

import pytest
from qualify_api.creative import clip_final as cf
from qualify_api.creative.draft_mode import DRAFT_EXPIRED_TEXT, draft_state
from qualify_api.creative.fsm import GENERATED

from packages.api.tests import test_clip_ai_parts as ai
from packages.api.tests import test_clip_final as back
from packages.api.tests.test_content_service import TENANT_ID, USER_ID
from Qualify import creative_provider as provider
from Qualify import creative_state, final_review_provider, variations_provider
from Qualify import creative_vm as vm
from Qualify import test_creative_state as screen
from Qualify.creative_state import CreativeState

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

    def mark(self, part: UUID, **changes: Any) -> None:
        self.world.repo.set_video_draft(
            tenant_id=TENANT_ID, asset_id=self.assets[part], changes=changes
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
    assert vm.final_poll_step(video) == vm.FINAL_POLL_FAILED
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
    assert vm.approval_notice(video) == ("error", cf.CHILD_EXPIRED_TEXT, True, False)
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
        waits_final=True, trimmed=False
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
    assert provider.clip_approval_facts(TENANT_ID, made.clip_id).waits_final
    back._approve(world, made)
    world.repo.set_video_draft(
        tenant_id=TENANT_ID, asset_id=made.scene_asset, changes={"status": "failed"}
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
    events = screen._no_tiktok([e async for e in CreativeState.poll_final.fn(state)])
    assert len(light) == 3 and len(events) == 1


@pytest.mark.parametrize(("kind", "version", "reads"), [("clip", None, 1), ("image", None, 0)])
def test_the_approval_card_reads_the_clips_facts_only_for_a_clip(
    monkeypatch: pytest.MonkeyPatch, kind: str, version: UUID | None, reads: int
) -> None:
    asked: list[UUID] = []

    def facts(_tenant: UUID, draft_id: UUID) -> provider.ClipApprovalFacts:
        asked.append(draft_id)
        return provider.ClipApprovalFacts(waits_final=True, trimmed=True)

    monkeypatch.setattr(creative_state, "clip_approval_facts", facts)
    monkeypatch.setattr(creative_state, "approval_videos", lambda *_a: (10, 30, 40, "1"))
    piece = UUID(int=32)

    class _State:
        draft = SimpleNamespace(draft_id=str(piece), kind=kind)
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
    assert state.approve_waits_final is state.approve_trimmed is bool(reads)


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
