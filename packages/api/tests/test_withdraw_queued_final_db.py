"""m-25406928 against Postgres: an approved piece changes (another version, a saved one, a new
text) while its 1080p final is still in the queue. The worker would refuse that final, so it is
withdrawn with its seconds given back once, and approving again charges and orders it on the new
revision. A final the vendor already has is never given back nor paid twice. Real service,
ledger, queue, claim and `_validate_reservation`; no vendor is called."""

from __future__ import annotations

import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from qualify_shared.db.creative_worker import creative_worker_session
from qualify_shared.db.session import tenant_session, tenant_unit_of_work
from sqlalchemy import text

from qualify_api.creative import creations, versions
from qualify_api.creative import job_queue as q
from qualify_api.creative import models as orm
from qualify_api.creative.creations import NotEnoughCreations, PostgresCreationsLedger
from qualify_api.creative.draft_mode import DRAFT_EXPIRED_TEXT, draft_summary
from qualify_api.creative.final_retries import retry_final_asset
from qualify_api.creative.fsm import InvalidTransition
from qualify_api.creative.parts import (
    POST_FINAL_IN_FLIGHT_TEXT,
    VIDEO_FINAL_IN_FLIGHT_TEXT,
    PartChangeRefused,
    lock_finals,
    withdraw_queued_finals,
)
from qualify_api.creative.queue_visibility import cancel_queued
from qualify_api.creative.service import DraftExpired
from qualify_api.plans.read import plan_in_session

from .test_approve_after_kept_version_db import (
    SECONDS,
    _approve,
    _asset,
    _block,
    _cancel,
    _edit,
    _fail,
    _final_done,
    _final_fails,
    _jobs,
    _piece,
    _quote,
    _revision,
    _set_block,
    _used,
    _videos,
    _worker_accepts,
    assemble_at_the_sources_size,
    assembly_files,
    no_normalize_jobs,
)
from .test_cancel_keeps_version_db import _another, _rows, _state
from .test_clip_cancel_db import _approve as _approve_clip
from .test_clip_cancel_db import _made_clip

pytestmark = pytest.mark.db

__all__ = ["assemble_at_the_sources_size", "assembly_files", "no_normalize_jobs"]


def _restore(world: dict[str, Any], draft: UUID) -> None:
    version = _state(world["tenant"], draft)[0][4]
    world["content"].restore_version(tenant_id=world["tenant"], draft_id=draft, version_id=version)


def _discard_and_ask(world: dict[str, Any], draft: UUID) -> None:
    world["content"].reject(
        tenant_id=world["tenant"], draft_id=draft, reason="no", user_id=world["user"]
    )
    _cancel(world, draft)


#: What the owner does to the approved piece, and the revision it is approved at again.
CHANGES: dict[str, tuple[Callable[..., None], int]] = {
    "text": (lambda w, d, v: _edit(w, v), 2),
    "version_cancelled": (lambda w, d, v: _cancel(w, d), 3),
    "version_failed": (lambda w, d, v: _fail(w, d), 3),
    "saved_version": (lambda w, d, v: _restore(w, d), 2),
    "discarded_then_version": (lambda w, d, v: _discard_and_ask(w, d), 3),
}
every_change = pytest.mark.parametrize(("change", "revision"), CHANGES.values(), ids=CHANGES)


@every_change
def test_the_queued_final_is_withdrawn_and_approving_again_orders_it(
    monkeypatch: pytest.MonkeyPatch, change: Callable[..., None], revision: int
) -> None:
    world, draft, variant = _piece(monkeypatch)
    _approve(world, draft, variant)
    assert (_used(world), _jobs(world, draft)) == (SECONDS, [(1, "queued")])
    change(world, draft, variant)
    given = [(1, 1, SECONDS, 1)]
    assert (_used(world), _videos(world, draft)) == (0, given)
    assert _jobs(world, draft) == [(1, "cancelled")]
    # it waits for approval as before the first one, and says what approving uses
    state = world["content"].video_drafts_state(tenant_id=world["tenant"], draft_id=draft)
    assert state is not None and draft_summary(list(state[1]))[::2] == ("draft", "")
    assert _quote(world, draft) == SECONDS
    _approve(world, draft, variant)
    assert _revision(world, draft) == revision
    assert _used(world) == SECONDS
    assert _videos(world, draft) == [*given, (revision, 1, SECONDS, 0)]
    assert _jobs(world, draft) == [(1, "cancelled"), (revision, "queued")]
    _worker_accepts(world, draft)
    # the new final's own failure gives back its own charge, and the first is not given twice
    _final_fails(world, draft)
    assert (_used(world), _videos(world, draft)) == (0, [*given, (revision, 1, SECONDS, 1)])


def test_every_round_gives_back_once(monkeypatch: pytest.MonkeyPatch) -> None:
    world, draft, variant = _piece(monkeypatch)
    for round_ in range(1, 4):
        _approve(world, draft, variant)
        assert _used(world) == SECONDS
        _edit(world, variant)
        _edit(world, variant)  # a second change finds nothing to withdraw
        assert _used(world) == 0
        assert [row[3] for row in _videos(world, draft)] == [1] * round_


def test_a_new_version_that_comes_out_is_charged_and_ordered(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    world, draft, variant = _piece(monkeypatch)
    _approve(world, draft, variant)
    _another(world, draft)
    assert _used(world) == 0
    _deliver(world, draft, fresh := uuid4())
    _approve(world, draft, fresh)
    assert _used(world) == SECONDS
    assert _videos(world, draft) == [(1, 1, SECONDS, 1), (2, 1, SECONDS, 0)]
    assert _jobs(world, draft) == [(1, "cancelled"), (2, "queued")]


def _deliver(world: dict[str, Any], draft: UUID, fresh: UUID) -> None:
    """The new version (revision 2) comes out, with its text `fresh` and its own draft."""
    tenant = world["tenant"]
    with tenant_session(tenant) as session:
        session.execute(
            text("UPDATE creative_jobs SET status='succeeded' WHERE draft_id=:d AND revision=2"),
            {"d": draft},
        )
        key = f"t/{tenant}/generated/{draft}/r2/video-0.mp4"
        session.add_all(
            [
                orm.CopyVariant(
                    id=fresh,
                    tenant_id=tenant,
                    draft_id=draft,
                    ordinal=1,
                    copy={"hook": "Hola", "caption": "Otra", "cta": "Pide", "hashtags": ["#a"]},
                    fidelity={"passed": True, "failures": []},
                    model_id="fake",
                ),
                orm.ImageAsset(
                    tenant_id=tenant,
                    draft_id=draft,
                    media_url=key,
                    object_key=key,
                    media_type="video",
                    model_id="fake",
                    position=0,
                    params={"draft": {"status": "draft", "created_at": time.time()}},
                ),
            ]
        )
        session.flush()
        record = session.get(orm.ContentDraft, draft)
        record.status, record.active_version_id = "generated", None  # delivered at 2
        versions.snapshot_current(session, record)


def test_a_free_retry_in_the_queue_gives_nothing_more_back(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    world, draft, variant = _piece(monkeypatch)
    _approve(world, draft, variant)
    _final_fails(world, draft)
    world["content"].retry_final(tenant_id=world["tenant"], draft_id=draft)  # free (D9)
    _edit(world, variant)
    assert (_used(world), _videos(world, draft)) == (0, [(1, 1, SECONDS, 1)])
    assert _jobs(world, draft) == [(1, "failed"), (1, "cancelled")]
    _approve(world, draft, variant)
    assert _used(world) == SECONDS
    _worker_accepts(world, draft)


def test_a_refused_version_leaves_the_final_in_the_queue(monkeypatch: pytest.MonkeyPatch) -> None:
    world, draft, variant = _piece(monkeypatch)
    _approve(world, draft, variant)
    tenant, state, block = world["tenant"], None, _block(world, draft)
    state = _state(tenant, draft)

    def short(self: Any, **_: Any) -> None:
        raise NotEnoughCreations(weight=1, left=0)

    monkeypatch.setattr(PostgresCreationsLedger, "charge", short)
    with pytest.raises(NotEnoughCreations):
        _another(world, draft)
    assert (_state(tenant, draft), _block(world, draft)) == (state, block)
    assert (_used(world), _jobs(world, draft)) == (SECONDS, [(1, "queued")])
    _worker_accepts(world, draft)


def test_a_made_final_is_left_alone(monkeypatch: pytest.MonkeyPatch) -> None:
    world, draft, variant = _piece(monkeypatch)
    _approve(world, draft, variant)
    _final_done(world, draft)
    for change in (_cancel, lambda w, d: _edit(w, variant)):
        change(world, draft)
        assert (_used(world), _block(world, draft)["status"]) == (SECONDS, "final_ready")
        _approve(world, draft, variant)
    assert _videos(world, draft) == [(1, 1, SECONDS, 0)]
    assert _jobs(world, draft) == [(1, "succeeded")]


# -- a final the vendor has, or is about to have ------------------------------------------


def _job_ids(world: dict[str, Any], draft: UUID) -> list[UUID]:
    return [
        row[0]
        for row in _rows(
            world["tenant"],
            "SELECT id FROM creative_jobs WHERE draft_id=:d AND kind='final' "
            "ORDER BY revision, position",
            d=draft,
        )
    ]


def _take(session: Any, job: UUID) -> q.ClaimedJob | None:
    """The worker's own claim."""
    return q.claim_job(
        session,
        job_id=job,
        vendor_model=q.SEEDANCE_POOL,
        size=10,
        worker_id="m-25406928",
        lease=timedelta(minutes=5),
        now=datetime(9999, 1, 2, tzinfo=UTC),  # past its unprepared night slot
    )


def _free(job: UUID) -> None:
    """The vendor's slots are everyone's: given back at the end."""
    with creative_worker_session() as session:
        session.execute(
            text(
                "UPDATE vendor_slots SET holder_job_id=NULL, lease_until=NULL "
                "WHERE holder_job_id=:j"
            ),
            {"j": job},
        )


@pytest.mark.parametrize(
    ("videos", "said"),
    [(1, VIDEO_FINAL_IN_FLIGHT_TEXT), (2, POST_FINAL_IN_FLIGHT_TEXT)],
    ids=["video", "gallery"],
)
@pytest.mark.parametrize("sent", [False, True], ids=["claimed", "submitted"])
def test_another_version_waits_for_a_final_being_made(
    monkeypatch: pytest.MonkeyPatch, sent: bool, videos: int, said: str
) -> None:
    world, draft, variant = _piece(monkeypatch, videos=videos)
    _approve(world, draft, variant)
    job = _job_ids(world, draft)[0]
    with creative_worker_session() as session:
        claim = _take(session, job)
        assert claim is not None
    if sent:
        with tenant_session(world["tenant"]) as session:
            assert q.record_submission(
                session,
                job_id=job,
                claim_token=claim.claim_token,
                vendor_task_id=f"task-{job}",
                now=datetime.now(UTC),
            )
    try:
        state = _state(world["tenant"], draft)
        with pytest.raises(PartChangeRefused) as refused:
            _another(world, draft)
        assert str(refused.value) == said
        with pytest.raises(versions.VersionRefused) as kept:  # what the screen shows
            _restore(world, draft)
        assert str(kept.value) == said
        assert _state(world["tenant"], draft) == state
        # a new text is still taken: that final and its seconds stay as they are
        if videos == 1:  # a gallery's other final is still queued: its own test
            _edit(world, variant)
            assert (_used(world), _videos(world, draft)) == (SECONDS, [(1, 1, SECONDS, 0)])
            assert _jobs(world, draft) == [(1, "submitted" if sent else "claimed")]
            assert _quote(world, draft) is None
    finally:
        _free(job)


def test_the_worker_does_not_take_a_final_being_withdrawn(monkeypatch: pytest.MonkeyPatch) -> None:
    world, draft, variant = _piece(monkeypatch)
    _approve(world, draft, variant)
    (job,) = _job_ids(world, draft)
    with tenant_unit_of_work(world["tenant"]) as session:
        lock_finals(session, draft)  # what every change does first
        with creative_worker_session() as worker:
            assert _take(worker, job) is None
        assert withdraw_queued_finals(session, draft, "test", refuse_in_flight=True)
    with creative_worker_session() as worker:
        assert _take(worker, job) is None
    assert (_used(world), _jobs(world, draft)) == (0, [(1, "cancelled")])


@pytest.mark.parametrize("change", ["version", "text"])
def test_a_change_waits_for_the_worker_that_is_taking_it(
    monkeypatch: pytest.MonkeyPatch, change: str
) -> None:
    """The claim commits while the change is waiting on it: the change reads it as taken."""
    world, draft, variant = _piece(monkeypatch)
    _approve(world, draft, variant)
    (job,) = _job_ids(world, draft)
    try:
        with ThreadPoolExecutor(1) as pool:
            with creative_worker_session() as worker:
                assert _take(worker, job) is not None
                act = (lambda: _another(world, draft)) if change == "version" else None
                running = pool.submit(act or (lambda: _edit(world, variant)))
                time.sleep(1.0)
                assert not running.done()
            if change == "version":
                with pytest.raises(PartChangeRefused):
                    running.result(timeout=20)
            else:
                running.result(timeout=20)
        assert (_used(world), _jobs(world, draft)) == (SECONDS, [(1, "claimed")])
        assert _videos(world, draft) == [(1, 1, SECONDS, 0)]
    finally:
        _free(job)


def _back_in_the_queue(world: dict[str, Any], draft: UUID, error: str) -> UUID:
    """The worker marked the submission (`submitting`) and died, or never learned its end:
    recovery puts the job back in the queue with no vendor task."""
    (job, *_) = _job_ids(world, draft)
    asset = _asset(world, draft)
    _set_block(world, asset, status="rendering", rendering_at=time.time())
    with tenant_session(world["tenant"]) as session:
        session.execute(
            text("""
            INSERT INTO creative_pipeline_steps
                (tenant_id, draft_id, revision, phase, step, job_id, request, error)
            VALUES (:t, :d, 1, :p, 0, :j, '{}', :e)
        """),
            {"t": world["tenant"], "d": draft, "p": f"final:{asset}", "j": job, "e": error},
        )
    return job


in_doubt = pytest.mark.parametrize("error", ["submitting", "submission_uncertain"])


@in_doubt
def test_a_final_that_may_have_been_sent_is_not_withdrawn(
    monkeypatch: pytest.MonkeyPatch, error: str
) -> None:
    world, draft, variant = _piece(monkeypatch)
    _approve(world, draft, variant)
    _back_in_the_queue(world, draft, error)
    before = (_state(world["tenant"], draft), _block(world, draft))
    with pytest.raises(PartChangeRefused):
        _another(world, draft)
    with pytest.raises(versions.VersionRefused):
        _restore(world, draft)
    assert (_state(world["tenant"], draft), _block(world, draft)) == before
    _edit(world, variant)
    assert (_used(world), _videos(world, draft)) == (SECONDS, [(1, 1, SECONDS, 0)])
    assert _jobs(world, draft) == [(1, "queued")]


@in_doubt
def test_a_gallery_does_not_order_again_the_final_in_doubt(
    monkeypatch: pytest.MonkeyPatch, error: str
) -> None:
    world, draft, variant = _piece(monkeypatch, videos=2)
    _approve(world, draft, variant)
    _back_in_the_queue(world, draft, error)
    _edit(world, variant)
    assert (_used(world), _videos(world, draft)) == (SECONDS, [(1, 2, 2 * SECONDS, 1)])
    _approve(world, draft, variant)
    assert _videos(world, draft) == [(1, 2, 2 * SECONDS, 1), (2, 1, SECONDS, 0)]
    assert _jobs(world, draft) == [(1, "queued"), (1, "cancelled"), (2, "queued")]


def test_a_retry_and_a_change_at_once_do_not_block_each_other(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    world, draft, variant = _piece(monkeypatch)
    _approve(world, draft, variant)
    _final_fails(world, draft)
    asset = _asset(world, draft)
    with ThreadPoolExecutor(1) as pool:
        with tenant_session(world["tenant"]) as session:
            lock_finals(session, draft)  # a change, before it reaches the piece
            retry = pool.submit(
                retry_final_asset, tenant_id=world["tenant"], draft_id=draft, asset_id=asset
            )
            time.sleep(1.0)
            assert not retry.done()
            session.execute(
                text("SELECT 1 FROM content_drafts WHERE id = :d FOR UPDATE NOWAIT"), {"d": draft}
            )
        assert retry.result(timeout=20) == "created"


# -- what the screen says before a saved version is approved ------------------------------


def _two_versions(
    monkeypatch: pytest.MonkeyPatch,
) -> tuple[dict[str, Any], UUID, UUID, UUID]:
    """Version 2 approved with its final in the queue; (world, piece, version 1, its text)."""
    world, draft, variant = _piece(monkeypatch)
    first = _state(world["tenant"], draft)[0][4]
    _another(world, draft)
    _deliver(world, draft, fresh := uuid4())
    _approve(world, draft, fresh)
    assert (_used(world), _jobs(world, draft)) == (SECONDS, [(2, "queued")])
    return world, draft, first, variant


def _month(monkeypatch: pytest.MonkeyPatch, quota: int) -> None:
    """The plan of the month brings `quota` seconds of video."""
    monkeypatch.setattr(
        creations,
        "plan_in_session",
        lambda *a, **kw: replace(plan_in_session(*a, **kw), video_seconds=quota),
    )


def _left(world: dict[str, Any], draft: UUID, version: UUID) -> tuple[int, int]:
    """(what approving that version uses, what the month has for it), as the screen reads."""
    quote = world["content"].approval_videos(
        tenant_id=world["tenant"], draft_id=draft, version_id=version
    )
    assert quote is not None
    return quote[0], quote[1].videos_left


def test_a_saved_version_is_quoted_with_the_seconds_it_gives_back(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    world, draft, first, variant = _two_versions(monkeypatch)
    _month(monkeypatch, SECONDS)  # all of it used by version 2
    before = (_state(world["tenant"], draft), _videos(world, draft), _block(world, draft))
    assert _left(world, draft, first) == (SECONDS, SECONDS)
    # asking wrote nothing
    assert (_state(world["tenant"], draft), _videos(world, draft), _block(world, draft)) == before
    assert (_used(world), _jobs(world, draft)) == (SECONDS, [(2, "queued")])
    world["content"].approve_version(
        tenant_id=world["tenant"],
        draft_id=draft,
        version_id=first,
        variant_id=variant,
        user_id=world["user"],
    )
    assert _used(world) == SECONDS
    assert _jobs(world, draft) == [(2, "cancelled"), (3, "queued")]


def test_a_final_already_taken_adds_nothing_to_the_quote(monkeypatch: pytest.MonkeyPatch) -> None:
    world, draft, first, _ = _two_versions(monkeypatch)
    _month(monkeypatch, SECONDS)
    (job,) = _job_ids(world, draft)
    with creative_worker_session() as session:
        assert _take(session, job) is not None
    try:
        assert _left(world, draft, first) == (SECONDS, 0)
    finally:
        _free(job)


def test_the_seconds_of_another_month_are_not_in_the_quote(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    world, draft, first, _ = _two_versions(monkeypatch)
    with tenant_session(world["tenant"]) as session:
        session.execute(
            text("""
            UPDATE creation_charges SET videos_period_month =
                (videos_period_month - interval '1 month')::date
            WHERE draft_id = :d AND videos > 0
        """),
            {"d": draft},
        )
    _month(monkeypatch, 2 * SECONDS)
    assert _left(world, draft, first) == (SECONDS, 2 * SECONDS)  # and not three times


# -- galleries, Clips with AI parts -------------------------------------------------------


@every_change
def test_a_gallery_gets_every_queued_final_back(
    monkeypatch: pytest.MonkeyPatch, change: Callable[..., None], revision: int
) -> None:
    world, draft, variant = _piece(monkeypatch, videos=2)
    _approve(world, draft, variant)
    assert _used(world) == 2 * SECONDS
    change(world, draft, variant)
    assert (_used(world), _videos(world, draft)) == (0, [(1, 2, 2 * SECONDS, 2)])
    _approve(world, draft, variant)
    assert _used(world) == 2 * SECONDS
    assert _videos(world, draft)[-1] == (revision, 2, 2 * SECONDS, 0)
    assert _jobs(world, draft) == [(1, "cancelled")] * 2 + [(revision, "queued")] * 2
    _worker_accepts(world, draft)


@pytest.mark.parametrize("state", ["claimed", "succeeded"])
def test_a_gallery_never_pays_twice_the_final_on_its_way(
    monkeypatch: pytest.MonkeyPatch, state: str
) -> None:
    """One slide's final is with the vendor (or its file being finished), the other's in the
    queue: the new text withdraws the queued one only, and approving orders that one only."""
    world, draft, variant = _piece(monkeypatch, videos=2)
    _approve(world, draft, variant)
    first, _ = _job_ids(world, draft)
    with creative_worker_session() as session:
        assert _take(session, first) is not None
    _free(first)
    _set_block(world, _asset(world, draft), status="rendering", rendering_at=time.time())
    if state == "succeeded":
        with tenant_session(world["tenant"]) as session:
            session.execute(
                text("UPDATE creative_jobs SET status='succeeded' WHERE id=:j"), {"j": first}
            )
    _edit(world, variant)
    assert (_used(world), _videos(world, draft)) == (SECONDS, [(1, 2, 2 * SECONDS, 1)])
    assert _quote(world, draft) == SECONDS
    _approve(world, draft, variant)
    assert _used(world) == 2 * SECONDS
    assert _videos(world, draft) == [(1, 2, 2 * SECONDS, 1), (2, 1, SECONDS, 0)]
    assert _jobs(world, draft) == [(1, state), (1, "cancelled"), (2, "queued")]


@pytest.mark.parametrize("change", ["text", "version_cancelled"])
def test_a_clip_s_parts_keep_their_finals(monkeypatch: pytest.MonkeyPatch, change: str) -> None:
    """A Clip's own change does not touch its parts: their finals stay in the queue, paid
    once, and the worker still takes them after the Clip is approved again."""
    clip = _made_clip(monkeypatch)
    world, part = {**clip.world, "content": clip.content}, clip.parts[0]
    _set_block(
        world, _asset(world, part), status="draft", created_at=time.time(), draft_task_id="t"
    )
    _approve_clip(clip)
    _worker_accepts(world, part)
    if change == "text":
        (variant,) = clip.variants()
        _edit(world, variant.id)
    else:
        _another(world, clip.clip)
        assert cancel_queued(tenant_id=clip.tenant, draft_id=clip.clip)
    assert (_used(world), _jobs(world, part)) == (SECONDS, [(1, "queued")])
    assert _quote(world, clip.clip) is None
    (variant,) = clip.variants()
    _approve(world, clip.clip, variant.id)
    assert (_used(world), _jobs(world, part)) == (SECONDS, [(1, "queued")])
    assert _videos(world, part) == [(1, 1, SECONDS, 0)]
    _worker_accepts(world, part)


# -- a piece already stranded before this fix ---------------------------------------------


def _stranded(
    monkeypatch: pytest.MonkeyPatch,
) -> tuple[dict[str, Any], UUID, UUID]:
    """As the old code left it: a new text at revision 2, its final queued at 1."""
    from qualify_api.creative import parts

    world, draft, variant = _piece(monkeypatch)
    _approve(world, draft, variant)
    with monkeypatch.context() as before:
        before.setattr(parts, "withdraw_queued_finals", lambda *_, **__: ())
        _edit(world, variant)
    assert (_used(world), _jobs(world, draft)) == (SECONDS, [(1, "queued")])
    return world, draft, variant


def test_a_stranded_piece_is_freed_by_its_next_change(monkeypatch: pytest.MonkeyPatch) -> None:
    """Approving alone orders nothing (nothing leaves the approved revision); the next
    change withdraws the old final while it is still in the queue."""
    world, draft, variant = _stranded(monkeypatch)
    _approve(world, draft, variant)
    assert (_used(world), _jobs(world, draft)) == (SECONDS, [(1, "queued")])
    _edit(world, variant)
    assert (_used(world), _jobs(world, draft)) == (0, [(1, "cancelled")])
    _approve(world, draft, variant)
    assert _used(world) == SECONDS
    _worker_accepts(world, draft)


# -- a submission in doubt that ended as failed -------------------------------------------


def _fail_asset(world: dict[str, Any], draft: UUID, asset: UUID) -> None:
    """Its final ends as failed and its seconds are given back, as the worker leaves it."""
    content, tenant = world["content"], world["tenant"]
    _set_block(world, asset, status="rendering", claim="c")
    content._fail_final(tenant, asset, "c", "no salio")  # noqa: SLF001
    content._refund_final_part(tenant, draft, "final_failed", (asset,))  # noqa: SLF001


@in_doubt
@pytest.mark.parametrize("videos", [1, 2], ids=["video", "gallery"])
@pytest.mark.parametrize("change", ["text", "version_cancelled"])
@pytest.mark.parametrize("left", ["failed", "queued"], ids=["job_failed", "job_still_queued"])
def test_a_final_in_doubt_that_failed_is_ordered_again_when_charged_again(
    monkeypatch: pytest.MonkeyPatch, error: str, videos: int, change: str, left: str
) -> None:
    """`left`: the job of the submission resolved as failed, closed or still queued."""
    world, draft, variant = _piece(monkeypatch, videos=videos)
    _approve(world, draft, variant)
    job = _back_in_the_queue(world, draft, error)
    with tenant_session(world["tenant"]) as session:
        session.execute(
            text("UPDATE creative_jobs SET status=:s WHERE id=:j"), {"s": left, "j": job}
        )
    _fail_asset(world, draft, _asset(world, draft))
    assert _used(world) == (videos - 1) * SECONDS
    CHANGES[change][0](world, draft, variant)
    assert _used(world) == 0
    _approve(world, draft, variant)
    assert _used(world) == videos * SECONDS
    revision = _revision(world, draft)
    ordered = [job for job in _jobs(world, draft) if job[0] == revision]
    assert ordered == [(revision, "queued")] * videos


def test_reintentar_and_a_new_text_at_once_do_not_block_each_other(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A gallery with one final expired and one to try again: «Reintentar» gives back the
    expired one before it orders the other."""
    world, draft, variant = _piece(monkeypatch, videos=2)
    tenant = world["tenant"]
    _approve(world, draft, variant)
    with tenant_session(tenant) as session:
        session.execute(
            text(
                "UPDATE creative_jobs SET status='failed', vendor_task_id=id::text "
                "WHERE draft_id=:d AND kind='final'"
            ),
            {"d": draft},
        )
    assets = [
        row[0]
        for row in _rows(
            tenant, "SELECT id FROM image_assets WHERE draft_id=:d ORDER BY position", d=draft
        )
    ]
    for asset in assets:
        _fail_asset(world, draft, asset)
    _set_block(world, assets[0], created_at=time.time() - 8 * 86400)
    with ThreadPoolExecutor(1) as pool:
        with tenant_unit_of_work(tenant) as session:
            lock_finals(session, draft)  # the new text, as `edit_variant` starts
            retry = pool.submit(world["content"].retry_final, tenant_id=tenant, draft_id=draft)
            time.sleep(1.5)
            assert not retry.done()
            _edit(world, variant)
            for table in ("image_assets", "creation_charges"):
                session.execute(
                    text(f"SELECT 1 FROM {table} WHERE draft_id = :d FOR UPDATE NOWAIT"),
                    {"d": draft},
                )
        with pytest.raises(InvalidTransition):  # read after the change: not approved any more
            retry.result(timeout=20)


def _owes_its_seconds(world: dict[str, Any], draft: UUID) -> None:
    """Its final failed long ago and the refund could not be saved: still charged."""
    with tenant_session(world["tenant"]) as session:
        session.execute(
            text(
                "UPDATE creative_jobs SET status='failed', vendor_task_id=id::text, "
                "last_error='failed' WHERE draft_id=:d AND kind='final'"
            ),
            {"d": draft},
        )
    asset = _asset(world, draft)
    _set_block(world, asset, status="rendering", rendering_at=1.0)
    due = {"attempt": _block(world, draft)["attempt"], "error": "no salio"}
    _set_block(world, asset, final_failure_due=due)


@pytest.mark.parametrize("change", ["version_cancelled", "saved_version"])
def test_a_final_that_owes_its_seconds_gives_them_back_when_its_version_is_left(
    monkeypatch: pytest.MonkeyPatch, change: str
) -> None:
    world, draft, variant = _piece(monkeypatch)
    _approve(world, draft, variant)
    _owes_its_seconds(world, draft)
    assert _used(world) == SECONDS
    CHANGES[change][0](world, draft, variant)
    assert (_used(world), _videos(world, draft)) == (0, [(1, 1, SECONDS, 1)])
    block = _block(world, draft)
    assert (block["status"], block["error"]) == ("failed", "no salio")
    asset = _asset(world, draft)
    # its own run, late: nothing more to give
    world["content"].run_queued_final(tenant_id=world["tenant"], draft_id=draft, asset_id=asset)
    assert _videos(world, draft) == [(1, 1, SECONDS, 1)]


def test_a_final_that_owes_its_seconds_is_still_settled_after_a_new_text(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    world, draft, variant = _piece(monkeypatch)
    _approve(world, draft, variant)
    _owes_its_seconds(world, draft)
    _edit(world, variant)
    assert (_used(world), _block(world, draft)["status"]) == (SECONDS, "rendering")
    asset = _asset(world, draft)
    world["content"].run_queued_final(tenant_id=world["tenant"], draft_id=draft, asset_id=asset)
    assert (_used(world), _videos(world, draft)) == (0, [(1, 1, SECONDS, 1)])
    assert _block(world, draft)["status"] == "failed"
    _approve(world, draft, variant)
    assert _videos(world, draft) == [(1, 1, SECONDS, 1), (2, 1, SECONDS, 0)]


@pytest.mark.parametrize("sent", [False, True])
def test_retrying_an_expired_final_gives_back_only_what_nobody_is_making(
    monkeypatch: pytest.MonkeyPatch, sent: bool
) -> None:
    world, draft, variant = _piece(monkeypatch)
    _approve(world, draft, variant)
    if sent:
        with tenant_session(world["tenant"]) as session:
            session.execute(
                text(
                    "UPDATE creative_jobs SET status='submitted', vendor_task_id=id::text "
                    "WHERE draft_id=:d AND kind='final'"
                ),
                {"d": draft},
            )
    _set_block(world, _asset(world, draft), status="rendering", rendering_at=1.0, created_at=1.0)
    for _ in range(2):
        if sent:  # m-25419928: the vendor has it, so nothing expired
            detail = world["content"].retry_final(tenant_id=world["tenant"], draft_id=draft)
            assert detail.final_retry == "inflight"
        else:
            with pytest.raises(DraftExpired):
                world["content"].retry_final(tenant_id=world["tenant"], draft_id=draft)
        block = _block(world, draft)
        if sent:
            assert (_used(world), block["status"]) == (SECONDS, "rendering")
        else:
            assert (block["status"], block["error"]) == ("failed", DRAFT_EXPIRED_TEXT)
            assert _videos(world, draft) == [(1, 1, SECONDS, 1)]
