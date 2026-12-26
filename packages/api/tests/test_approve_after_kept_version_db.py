"""m-25406928 against Postgres: a piece that shows the version of an EARLIER revision (the
new version was cancelled or failed) is approved as any other: its month's seconds once, its
1080p final once, both on the piece's current revision, where the worker's own check
(`_validate_reservation`) looks for the charge. Real service, ledger, queue and that check;
no vendor is called and no worker loop runs."""

from __future__ import annotations

import os
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from threading import Barrier
from typing import Any
from uuid import UUID, uuid4

import pytest
from qualify_creative.enums import ContentFormat, ContentKind
from qualify_creative.schemas import CarouselSlide, ContentBrief, CopyPayload
from qualify_shared.db.session import tenant_session
from sqlalchemy import create_engine, text

from qualify_api.creative import models as orm
from qualify_api.creative import versions
from qualify_api.creative.creations import NotEnoughCreations, PostgresCreationsLedger
from qualify_api.creative.draft_mode import draft_summary
from qualify_api.creative.fsm import InvalidTransition
from qualify_api.creative.pipeline import PipelineStore
from qualify_api.creative.queue_visibility import cancel_queued, queue_status
from qualify_api.creative.worker.executor import JobContext
from qualify_api.creative.worker.pipeline import PipelineExecutor

from .test_cancel_keeps_version_db import _another, _brief, _rows, _state
from .test_clip_ai_part_actions_db import _came_back, _Made
from .test_clip_ai_parts import (
    assemble_at_the_sources_size,
    assembly_files,
    no_normalize_jobs,
)
from .test_clip_ai_parts_db import _world
from .test_clip_cancel_db import _approve as _approve_clip
from .test_clip_cancel_db import _made_clip
from .test_clip_cancel_db import _redo as _redo_part

pytestmark = pytest.mark.db

__all__ = [  # fixtures used by name
    "assemble_at_the_sources_size",
    "assembly_files",
    "no_normalize_jobs",
]

SECONDS = 5


def _animated(world: dict[str, Any]) -> ContentBrief:
    """A gallery of two animated slides."""
    brief = _brief(world, "clip")
    slides = tuple(CarouselSlide(source="animated", seconds=SECONDS) for _ in range(2))
    return ContentBrief.model_validate(
        {
            **brief.model_dump(),
            "kind": ContentKind.CAROUSEL,
            "format": ContentFormat.FEED_4_5,
            "media": type(brief.media)(slides=slides),
        }
    )


def _piece(
    monkeypatch: pytest.MonkeyPatch, *, videos: int = 1, drafted: bool = True
) -> tuple[dict[str, Any], UUID, UUID]:
    """A Seedance clip with its 480p draft, waiting for approval. `videos=2`: a gallery of
    two animated slides. `drafted=False`: a video made with no draft (no final to order)."""
    world = _world(monkeypatch)
    content = world["content"] = world["service"]._content  # noqa: SLF001
    if videos > 1:
        brief = _animated(world)
    else:
        brief = _brief(world, "clip")
        brief = brief.model_copy(
            update={"media": type(brief.media)(duration_seconds=SECONDS)},
        )
    tenant = world["tenant"]
    draft = content.create_draft(
        tenant_id=tenant, brand_id=world["brand"], user_id=world["user"], brief=brief
    )
    variant = uuid4()
    with tenant_session(tenant) as session:
        session.execute(
            text("UPDATE creative_jobs SET status = 'succeeded' WHERE draft_id = :d"), {"d": draft}
        )
        session.add(
            orm.CopyVariant(
                id=variant,
                tenant_id=tenant,
                draft_id=draft,
                ordinal=1,
                copy={"hook": "Hola", "caption": "Arepa", "cta": "Pide", "hashtags": ["#a"]},
                fidelity={"passed": True, "failures": []},
                model_id="fake",
            )
        )
        block = {"status": "draft", "created_at": time.time(), "task_id": "t"}
        for position in range(videos):
            key = f"t/{tenant}/generated/{draft}/r1/video-{position}.mp4"
            session.add(
                orm.ImageAsset(
                    tenant_id=tenant,
                    draft_id=draft,
                    media_url=key,
                    object_key=key,
                    media_type="video",
                    model_id="fake",
                    position=position,
                    params={"draft": block} if drafted else {},
                )
            )
        session.flush()
        record = session.get(orm.ContentDraft, draft)
        record.status = "generated"
        versions.snapshot_current(session, record)
    return world, draft, variant


def _cancel(world: dict[str, Any], draft: UUID) -> None:
    _another(world, draft)
    assert cancel_queued(tenant_id=world["tenant"], draft_id=draft)


def _fail(world: dict[str, Any], draft: UUID) -> None:
    """A new version that did not come out, as `run_generation` leaves it."""
    _another(world, draft)
    content, tenant = world["content"], world["tenant"]
    record = content.repository.get_draft(tenant_id=tenant, draft_id=draft)
    with tenant_session(tenant) as session:
        session.execute(
            text("UPDATE creative_jobs SET status='failed' WHERE draft_id=:d AND revision=:r"),
            {"d": draft, "r": record.revision},
        )
    content._keep_previous_version(  # noqa: SLF001
        tenant_id=tenant, draft=record, usage=[], spent=Decimal(0)
    )
    content._refund_if_not_delivered(  # noqa: SLF001
        tenant_id=tenant, draft_id=draft, revision=record.revision
    )


def _edit(world: dict[str, Any], variant: UUID) -> None:
    copy = CopyPayload(hook="Hola", caption="Arepa caliente", cta="Pide", hashtags=["#a"])
    assert not world["content"].edit_variant(
        tenant_id=world["tenant"], variant_id=variant, copy=copy, user_id=world["user"]
    )


def _approve(world: dict[str, Any], draft: UUID, variant: UUID) -> None:
    world["content"].approve(
        tenant_id=world["tenant"], draft_id=draft, variant_id=variant, user_id=world["user"]
    )


def _used(world: dict[str, Any]) -> int:
    ledger = PostgresCreationsLedger()
    return ledger.balance(tenant_id=world["tenant"], brand_id=world["brand"]).videos_used


def _videos(world: dict[str, Any], draft: UUID) -> list[tuple[Any, ...]]:
    """(revision, videos, video_seconds, finals given back) of each row that was charged."""
    return _rows(
        world["tenant"],
        "SELECT revision, videos, video_seconds, "
        "coalesce(cardinality(final_refunded_assets), 0) "
        "FROM creation_charges WHERE draft_id=:d AND videos > 0 ORDER BY revision",
        d=draft,
    )


def _jobs(world: dict[str, Any], draft: UUID) -> list[tuple[int, str]]:
    """(revision, status) of each 1080p final ordered."""
    return _rows(
        world["tenant"],
        "SELECT revision, status FROM creative_jobs WHERE draft_id=:d AND kind='final' "
        "ORDER BY revision, position, final_attempt",
        d=draft,
    )


def _quote(world: dict[str, Any], draft: UUID, version: UUID | None = None) -> int | None:
    quote = world["content"].approval_videos(
        tenant_id=world["tenant"], draft_id=draft, version_id=version
    )
    return None if quote is None else quote[0]


def _asset(world: dict[str, Any], draft: UUID) -> UUID:
    return _rows(
        world["tenant"], "SELECT id FROM image_assets WHERE draft_id=:d ORDER BY position", d=draft
    )[0][0]


def _block(world: dict[str, Any], draft: UUID) -> dict[str, Any]:
    return _rows(
        world["tenant"],
        "SELECT params->'draft' FROM image_assets WHERE draft_id=:d AND params ? 'draft' "
        "ORDER BY position",
        d=draft,
    )[0][0]


def _set_block(world: dict[str, Any], asset: UUID, **changes: Any) -> None:
    world["content"].repository.set_video_draft(
        tenant_id=world["tenant"], asset_id=asset, changes=changes
    )


def _revision(world: dict[str, Any], draft: UUID) -> int:
    return _state(world["tenant"], draft)[0][1]


def _claim(world: dict[str, Any], draft: UUID) -> tuple[PipelineExecutor, JobContext, str]:
    """The queued final of `draft`, claimed as the worker does before asking the vendor."""
    tenant = world["tenant"]
    owner = create_engine(os.environ["QUALIFY_MIGRATION_DSN"])  # only the worker's role claims
    with owner.begin() as conn:
        job = conn.execute(
            text("""
            UPDATE creative_jobs SET status='claimed', claim_token=7,
                claimed_by='test', lease_until=now() + interval '1 hour'
            WHERE id = (SELECT id FROM creative_jobs WHERE draft_id=:d AND kind='final'
                        AND status='queued' ORDER BY revision DESC, position LIMIT 1)
            RETURNING id, revision, position, vendor_model, deadline, final_attempt
            """),
            {"d": draft},
        ).one()
    owner.dispose()
    asset = _rows(
        tenant,
        "SELECT id FROM image_assets WHERE draft_id=:d AND position=:p",
        d=draft,
        p=job.position,
    )[0][0]
    phase = f"final:{asset}" + (f"@{job.final_attempt}" if job.final_attempt else "")
    context = JobContext(
        job_id=job.id,
        tenant_id=tenant,
        draft_id=draft,
        kind="final",
        revision=job.revision,
        position=job.position,
        vendor_model=job.vendor_model,
        lane="now",
        vendor_priority=0,
        deadline=job.deadline,
        claim_token=7,
    )
    return PipelineExecutor(world["content"], PipelineStore(), None, "seedance"), context, phase


def _worker_accepts(world: dict[str, Any], draft: UUID) -> None:
    """The check the worker makes right before the paid call; the job goes back to the queue."""
    executor, job, _ = _claim(world, draft)
    executor._validate_reservation(job)  # noqa: SLF001
    with tenant_session(world["tenant"]) as session:
        session.execute(
            text("UPDATE creative_jobs SET status='queued' WHERE id=:j"), {"j": job.job_id}
        )


def _final_fails(world: dict[str, Any], draft: UUID) -> None:
    content, tenant = world["content"], world["tenant"]
    asset = _asset(world, draft)
    with tenant_session(tenant) as session:
        session.execute(
            text(
                "UPDATE creative_jobs SET status='failed', vendor_task_id=gen_random_uuid()::text, "
                "last_error='failed' WHERE draft_id=:d AND kind='final' AND status='queued'"
            ),
            {"d": draft},
        )
    _set_block(world, asset, status="rendering", claim="c")  # taken, as the worker leaves it
    content._fail_final(tenant, asset, "c", "no salio")  # noqa: SLF001
    content._refund_final_part(tenant, draft, "final_failed", (asset,))  # noqa: SLF001
    assert _block(world, draft)["status"] == "failed"


def _final_expires(world: dict[str, Any], draft: UUID) -> None:
    executor, job, phase = _claim(world, draft)
    executor._expire_final(job, phase)  # noqa: SLF001
    with tenant_session(world["tenant"]) as session:
        session.execute(
            text("UPDATE creative_jobs SET status='failed' WHERE id=:j"), {"j": job.job_id}
        )


def _final_cancelled(world: dict[str, Any], draft: UUID) -> None:
    assert cancel_queued(tenant_id=world["tenant"], draft_id=draft)


def _final_done(world: dict[str, Any], draft: UUID) -> None:
    with tenant_session(world["tenant"]) as session:
        session.execute(
            text("UPDATE creative_jobs SET status='succeeded' WHERE draft_id=:d AND kind='final'"),
            {"d": draft},
        )
    _set_block(world, _asset(world, draft), status="final_ready")


def _assert_as_plain(world: dict[str, Any], draft: UUID, *, before: int = 0) -> None:
    """What approving a plain clip does: 5 s and one final, charge, order and piece on ONE
    revision, and the worker takes it. `before`: finals ordered (and given back) earlier."""
    revision = _revision(world, draft)
    assert _state(world["tenant"], draft)[0][0] == "approved"
    assert _used(world) == SECONDS
    assert _videos(world, draft)[-1] == (revision, 1, SECONDS, 0)
    assert len(_videos(world, draft)) == before + 1
    jobs = _jobs(world, draft)
    assert len(jobs) == before + 1 and jobs[-1] == (revision, "queued")
    _worker_accepts(world, draft)


def _nothing(world: dict[str, Any], draft: UUID, variant: UUID) -> None:
    """The piece as it came out."""


def _edited(world: dict[str, Any], draft: UUID, variant: UUID) -> None:
    _edit(world, variant)


def _cancelled(world: dict[str, Any], draft: UUID, variant: UUID) -> None:
    _cancel(world, draft)


def _failed(world: dict[str, Any], draft: UUID, variant: UUID) -> None:
    _fail(world, draft)


def _cancelled_twice(world: dict[str, Any], draft: UUID, variant: UUID) -> None:
    _cancel(world, draft)
    _cancel(world, draft)


def _edited_cancelled(world: dict[str, Any], draft: UUID, variant: UUID) -> None:
    _edit(world, variant)
    _cancel(world, draft)


def _cancelled_edited(world: dict[str, Any], draft: UUID, variant: UUID) -> None:
    _cancel(world, draft)
    _edit(world, variant)


#: What happened before approving, and the revision the piece is approved at. A plain or an
#: edited piece stays where it was; one that kept its version moves to the next.
PATHS = {
    "1_plain": (_nothing, 1),
    "2_edited": (_edited, 2),
    "3_cancelled": (_cancelled, 3),
    "4_failed": (_failed, 3),
    "5_cancelled_twice": (_cancelled_twice, 4),
    "6_edited_then_cancelled": (_edited_cancelled, 4),
    "6_cancelled_then_edited": (_cancelled_edited, 3),
}
Step = Callable[[dict[str, Any], UUID, UUID], None]
every_path = pytest.mark.parametrize(("before", "revision"), PATHS.values(), ids=PATHS)


@every_path
def test_an_approval_charges_and_orders_once_and_the_worker_takes_it(
    monkeypatch: pytest.MonkeyPatch, before: Step, revision: int
) -> None:
    world, draft, variant = _piece(monkeypatch)
    before(world, draft, variant)
    assert _used(world) == 0
    # the screen's video notice has something to say about the video that stayed
    state = world["content"].video_drafts_state(tenant_id=world["tenant"], draft_id=draft)
    assert state is not None and draft_summary(list(state[1]), approved=False)[0] == "draft"
    assert _quote(world, draft) == SECONDS  # what is said is what is charged
    _approve(world, draft, variant)
    assert _revision(world, draft) == revision
    _assert_as_plain(world, draft)
    assert _block(world, draft)["charge_revision"] == revision
    (approved,) = _rows(
        world["tenant"], "SELECT approved_revision FROM content_drafts WHERE id=:d", d=draft
    )
    assert approved == (revision,)


@every_path
def test_7_without_seconds_left_nothing_is_written_nor_ordered(
    monkeypatch: pytest.MonkeyPatch, before: Step, revision: int
) -> None:
    world, draft, variant = _piece(monkeypatch)
    before(world, draft, variant)
    ledger = PostgresCreationsLedger()
    tenant, brand = world["tenant"], world["brand"]
    month = ledger.balance(tenant_id=tenant, brand_id=brand).video_quota
    ledger.charge_videos(
        tenant_id=tenant,
        brand_id=brand,
        draft_id=uuid4(),
        revision=1,
        videos=1,
        seconds=month,
    )
    state = _state(tenant, draft)
    runs = "SELECT revision, phase FROM creative_pipeline_runs WHERE draft_id=:d ORDER BY 1, 2"
    opened, block = _rows(tenant, runs, d=draft), _block(world, draft)
    with pytest.raises(NotEnoughCreations):
        _approve(world, draft, variant)
    assert _state(tenant, draft) == state  # its revision, jobs and charges included
    assert (_rows(tenant, runs, d=draft), _block(world, draft)) == (opened, block)
    assert (_used(world), _videos(world, draft), _jobs(world, draft)) == (month, [], [])


@pytest.mark.parametrize("lost", [_cancelled, _failed], ids=["cancelled", "failed"])
def test_8_a_made_final_is_neither_charged_nor_ordered_again(
    monkeypatch: pytest.MonkeyPatch, lost: Step
) -> None:
    world, draft, variant = _piece(monkeypatch)
    _approve(world, draft, variant)
    _final_done(world, draft)
    lost(world, draft, variant)
    assert _quote(world, draft) is None
    _approve(world, draft, variant)
    assert (_used(world), _videos(world, draft)) == (SECONDS, [(1, 1, SECONDS, 0)])
    assert _jobs(world, draft) == [(1, "succeeded")]
    assert _revision(world, draft) == 2  # nothing to charge: no new revision either


@every_path
@pytest.mark.parametrize("ends", [_final_fails, _final_expires, _final_cancelled])
def test_9_a_final_that_does_not_come_out_gives_back_once(
    monkeypatch: pytest.MonkeyPatch, before: Step, revision: int, ends: Any
) -> None:
    world, draft, variant = _piece(monkeypatch)
    before(world, draft, variant)
    _approve(world, draft, variant)
    ends(world, draft)
    given = (0, [(revision, 1, SECONDS, 1)])
    assert (_used(world), _videos(world, draft)) == given
    world["content"]._refund_final_part(  # noqa: SLF001
        world["tenant"], draft, "again", (_asset(world, draft),)
    )
    assert (_used(world), _videos(world, draft)) == given
    if ends is not _final_fails:
        return
    # «Reintentar» orders it again on the row that paid it, as a plain approval's: free (D9)
    world["content"].retry_final(tenant_id=world["tenant"], draft_id=draft)
    assert (_used(world), _videos(world, draft)) == given
    assert _jobs(world, draft) == [(revision, "failed"), (revision, "queued")]
    _worker_accepts(world, draft)


@pytest.mark.parametrize("ends", [_final_fails, _final_expires, _final_cancelled])
@pytest.mark.parametrize("again", [_edited, _cancelled, _failed])
@pytest.mark.parametrize("first", [_nothing, _edited, _cancelled])
def test_10_approving_again_after_a_final_given_back_charges_it(
    monkeypatch: pytest.MonkeyPatch, first: Step, again: Step, ends: Any
) -> None:
    world, draft, variant = _piece(monkeypatch)
    first(world, draft, variant)
    _approve(world, draft, variant)
    ends(world, draft)
    again(world, draft, variant)
    assert _used(world) == 0 and _quote(world, draft) == SECONDS
    _approve(world, draft, variant)
    _assert_as_plain(world, draft, before=1)
    # and if this one fails, it gives back its own and can be tried again
    _final_fails(world, draft)
    assert _used(world) == 0
    world["content"].retry_final(tenant_id=world["tenant"], draft_id=draft)
    assert _used(world) == 0
    _worker_accepts(world, draft)


def test_10_an_approved_piece_edited_twice_is_charged_once(monkeypatch: pytest.MonkeyPatch) -> None:
    world, draft, variant = _piece(monkeypatch)
    _cancel(world, draft)
    _approve(world, draft, variant)
    _final_done(world, draft)
    for _ in range(2):
        _edit(world, variant)
        assert _quote(world, draft) is None
        _approve(world, draft, variant)
    assert (_used(world), _videos(world, draft)) == (SECONDS, [(3, 1, SECONDS, 0)])
    assert len(_jobs(world, draft)) == 1


def test_the_quote_of_a_saved_version_is_what_using_it_charges(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    world, draft, variant = _piece(monkeypatch)
    _approve(world, draft, variant)
    _final_fails(world, draft)
    version = _state(world["tenant"], draft)[0][4]
    assert _quote(world, draft, version) == SECONDS
    with tenant_session(world["tenant"]) as session:
        versions.restore(session, draft, version)
    assert _quote(world, draft) == SECONDS
    _approve(world, draft, variant)
    _assert_as_plain(world, draft, before=1)


def test_a_gallery_pays_again_only_the_final_that_was_given_back(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    world, draft, variant = _piece(monkeypatch, videos=2)
    _cancel(world, draft)
    assert _quote(world, draft) == 2 * SECONDS
    _approve(world, draft, variant)
    assert _videos(world, draft) == [(3, 2, 2 * SECONDS, 0)]
    first, second = _rows(
        world["tenant"], "SELECT id FROM image_assets WHERE draft_id=:d ORDER BY position", d=draft
    )
    _final_fails(world, draft)
    _set_block(world, second[0], status="final_ready")
    assert _used(world) == SECONDS
    _edit(world, variant)
    assert _quote(world, draft) == SECONDS
    _approve(world, draft, variant)
    assert _used(world) == 2 * SECONDS
    assert _videos(world, draft) == [(3, 2, 2 * SECONDS, 1), (4, 1, SECONDS, 0)]
    assert _jobs(world, draft)[-1] == (4, "queued") and len(_jobs(world, draft)) == 3
    _worker_accepts(world, draft)
    assert first[0] == _asset(world, draft)


@pytest.mark.parametrize("lost", [_cancelled, _failed], ids=["cancelled", "failed"])
def test_a_video_with_no_draft_is_charged_once_whatever_comes_after(
    monkeypatch: pytest.MonkeyPatch, lost: Step
) -> None:
    world, draft, variant = _piece(monkeypatch, drafted=False)
    lost(world, draft, variant)
    for _ in range(3):
        _approve(world, draft, variant)
        assert _used(world) == SECONDS and _jobs(world, draft) == []
        _edit(world, variant)
        assert _quote(world, draft) is None


@every_path
def test_13_two_approvals_at_once_charge_one(
    monkeypatch: pytest.MonkeyPatch, before: Step, revision: int
) -> None:
    world, draft, variant = _piece(monkeypatch)
    before(world, draft, variant)
    gate = Barrier(2)

    def approve() -> str:
        gate.wait()
        try:
            _approve(world, draft, variant)
        except InvalidTransition:
            return "refused"
        return "approved"

    with ThreadPoolExecutor(2) as pool:
        done = [f.result() for f in [pool.submit(approve) for _ in range(2)]]
    assert sorted(done) == ["approved", "refused"]
    assert _revision(world, draft) == revision
    _assert_as_plain(world, draft)


@pytest.mark.parametrize("marked", [True, False], ids=["marked", "older_block"])
@pytest.mark.parametrize("ends", [None, _final_fails, _final_expires, _final_cancelled])
def test_12_a_piece_approved_before_the_deploy_goes_on_as_it_was(
    monkeypatch: pytest.MonkeyPatch, marked: bool, ends: Any
) -> None:
    """Charge, order and piece on one revision, written by hand as main leaves them."""
    world, draft, _ = _piece(monkeypatch)
    content, tenant, asset = world["content"], world["tenant"], _asset(world, draft)
    charge = PostgresCreationsLedger().charge_videos(
        tenant_id=tenant,
        brand_id=world["brand"],
        draft_id=draft,
        revision=1,
        videos=1,
        seconds=SECONDS,
    )
    assert charge is not None
    with tenant_session(tenant) as session:
        session.execute(
            text("UPDATE content_drafts SET status='approved', approved_revision=1 WHERE id=:d"),
            {"d": draft},
        )
    mark = {"charge_revision": 1} if marked else {}
    _set_block(world, asset, status="rendering", final_origin="approval", **mark)
    content.dispatcher.dispatch_finalize(tenant_id=tenant, draft_id=draft)
    _assert_as_plain(world, draft)
    if ends:
        ends(world, draft)
        assert (_used(world), _videos(world, draft)) == (0, [(1, 1, SECONDS, 1)])


def test_13_a_second_tab_without_the_queue_finds_the_charge(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Without the queue the approval is not one transaction: the charge step alone is."""
    world, draft, _ = _piece(monkeypatch)
    _cancel(world, draft)
    content, tenant = world["content"], world["tenant"]
    content.dispatcher = None
    stale = content.repository.get_draft(tenant_id=tenant, draft_id=draft)
    first = content._charge_videos(tenant, stale)  # noqa: SLF001
    assert first[0] == 3 and first[1] is not None
    assert content._charge_videos(tenant, stale) == (3, None)  # noqa: SLF001
    assert _used(world) == SECONDS


def test_a_version_asked_over_a_discarded_approval_is_not_over_an_approval(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Approved, discarded, another version, cancelled: it was not approved any more, so
    nothing says «Apruébalo de nuevo»."""
    world, draft, variant = _piece(monkeypatch)
    tenant = world["tenant"]
    _approve(world, draft, variant)
    _final_done(world, draft)
    world["content"].reject(tenant_id=tenant, draft_id=draft, reason="no", user_id=world["user"])
    _another(world, draft)
    assert not queue_status(tenant_id=tenant, draft_id=draft, load={}).was_approved
    assert cancel_queued(tenant_id=tenant, draft_id=draft)
    status = queue_status(tenant_id=tenant, draft_id=draft, load={})
    assert status.kept_previous and not status.was_approved
    # over a standing approval it still says so
    _approve(world, draft, variant)
    _another(world, draft)
    assert queue_status(tenant_id=tenant, draft_id=draft, load={}).was_approved


def _cancel_clip(clip: _Made) -> None:
    _redo_part(clip)
    assert cancel_queued(tenant_id=clip.tenant, draft_id=clip.clip)
    status = queue_status(tenant_id=clip.tenant, draft_id=clip.clip)
    assert status.cancelled and status.kept_previous


def _fail_part(clip: _Made) -> None:
    """The part's new version does not come out: the Clip keeps the previous one."""
    part = clip.parts[0]
    _redo_part(clip)
    record = clip.repo.get_draft(tenant_id=clip.tenant, draft_id=part)
    clip.content._keep_previous_version(  # noqa: SLF001
        tenant_id=clip.tenant, draft=record, usage=[], spent=Decimal(0)
    )
    clip.content._refund_if_not_delivered(  # noqa: SLF001
        tenant_id=clip.tenant, draft_id=part, revision=record.revision
    )
    _came_back(clip.tenant, part)
    clip.fail()
    assert clip.draft().status == "generated"


@pytest.mark.parametrize(
    "lost", [None, _cancel_clip, _fail_part], ids=["plain", "cancelled", "failed"]
)
def test_11_a_clip_with_ai_parts(
    monkeypatch: pytest.MonkeyPatch, lost: Callable[[_Made], None] | None
) -> None:
    clip = _made_clip(monkeypatch)
    part = clip.parts[0]
    world = {**clip.world, "content": clip.content}
    # as the vendor leaves it: a 480p draft whose final the approval orders
    _set_block(
        world, _asset(world, part), status="draft", created_at=time.time(), draft_task_id="t"
    )
    if lost:
        lost(clip)
    own = clip.draft().revision
    assert _quote(world, clip.clip) == SECONDS
    _approve_clip(clip)
    _assert_as_plain(world, part)
    assert _revision(world, part) == (3 if lost else 1)
    # the Clip charges nothing of its own: it stays at its revision, which its final reads
    assert clip.draft().revision == own and _videos(world, clip.clip) == []
    block = _block(world, clip.clip)
    assert (block["status"], block["approved_revision"]) == ("clip_final_pending", own)
    _final_fails(world, part)
    assert _used(world) == 0
    clip.content.retry_final(tenant_id=clip.tenant, draft_id=clip.clip)
    assert _used(world) == 0
    _worker_accepts(world, part)
