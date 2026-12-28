"""m-25400724 against Postgres: «Cancelar» on a Clip with AI parts cancels its parts with it,
gives every charge back once and leaves a made Clip as it was — or refuses with nothing
written once the provider was asked. Real connections, real ledger and RLS; no vendor is
called and no worker runs."""

from __future__ import annotations

import os
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Barrier
from typing import Any
from uuid import UUID, uuid4

import pytest
from qualify_creative.schemas import SourceSegment, VideoPartPlan
from qualify_shared.db.creative_worker import creative_worker_session
from qualify_shared.db.session import tenant_session
from sqlalchemy import create_engine, text

from qualify_api.creative import job_queue as q
from qualify_api.creative import models as orm
from qualify_api.creative import part_extend, parts, versions
from qualify_api.creative.clip_avatar import ClipBlocksWait
from qualify_api.creative.part_extend import EXTEND_SWITCH
from qualify_api.creative.queue_visibility import (
    QueueCancellationUnavailable,
    cancel_queued,
    queue_status,
)

from .test_clip_ai_part_actions_db import _fail, _Made, _made, _status, _world
from .test_clip_ai_parts import (
    assemble_at_the_sources_size,
    assembly_files,
    no_normalize_jobs,
)
from .test_clip_ai_parts_db import _clip, _create

pytestmark = pytest.mark.db

__all__ = [  # fixtures used by name
    "assemble_at_the_sources_size",
    "assembly_files",
    "no_normalize_jobs",
]


def _rows(tenant: UUID, sql: str, **params: Any) -> list[tuple[Any, ...]]:
    with tenant_session(tenant) as session:
        return [tuple(row) for row in session.execute(text(sql), params).all()]


def _run_sql(tenant: UUID, sql: str, **params: Any) -> None:
    with tenant_session(tenant) as session:
        session.execute(text(sql), params)


def _queued_jobs(tenant: UUID, draft: UUID) -> int:
    sql = "SELECT count(*) FROM creative_jobs WHERE draft_id = :d AND status = 'queued'"
    return _rows(tenant, sql, d=draft)[0][0]


def _charges(tenant: UUID, draft: UUID, revision: int) -> list[tuple[Any, ...]]:
    sql = "SELECT status FROM creation_charges WHERE draft_id = :d AND revision = :r"
    return _rows(tenant, sql, d=draft, r=revision)


def _due(*jobs: UUID) -> None:
    """Their preparation done: the jobs are due, as the preparation loop leaves them."""
    owner = create_engine(os.environ["QUALIFY_MIGRATION_DSN"])
    with owner.begin() as conn:
        for job in jobs:
            conn.execute(
                text("UPDATE creative_jobs SET not_before = now() WHERE id = :j"), {"j": job}
            )
    owner.dispose()


def _family(tenant: UUID, clip: UUID) -> list[tuple[Any, ...]]:
    """Everything a cancel may write, of the Clip and its parts."""
    ids = "(SELECT id FROM content_drafts WHERE id = :c OR parent_draft_id = :c)"
    return [
        *_rows(
            tenant,
            "SELECT id, status, revision, brief_id, failure_reason, part_removed_at "
            f"FROM content_drafts WHERE id IN {ids} ORDER BY id",
            c=clip,
        ),
        *_rows(
            tenant,
            "SELECT id, status, finished_at FROM creative_jobs "
            f"WHERE draft_id IN {ids} ORDER BY id",
            c=clip,
        ),
        *_rows(
            tenant,
            "SELECT draft_id, revision, status, refunded_at FROM creation_charges "
            f"WHERE draft_id IN {ids} ORDER BY draft_id, revision",
            c=clip,
        ),
        *_rows(
            tenant,
            "SELECT draft_id, phase, dirty_version, prepared_version FROM creative_pipeline_runs "
            f"WHERE draft_id IN {ids} ORDER BY draft_id, phase",
            c=clip,
        ),
    ]


def _refused(tenant: UUID, clip: UUID, target: UUID | None = None) -> None:
    before = _family(tenant, clip)
    assert not queue_status(tenant_id=tenant, draft_id=target or clip, load={}).can_cancel
    with pytest.raises(QueueCancellationUnavailable):
        cancel_queued(tenant_id=tenant, draft_id=target or clip)
    assert _family(tenant, clip) == before


def _made_clip(monkeypatch: pytest.MonkeyPatch, entries: int = 1) -> _Made:
    """A made Clip whose parts have the version their generation saves."""
    clip = _Made(monkeypatch, entries=entries)
    with tenant_session(clip.tenant) as session:
        for part in clip.parts:
            versions.snapshot_current(session, session.get(orm.ContentDraft, part))
    return clip


def _redo(clip: _Made, part: UUID | None = None) -> None:
    clip.world["actions"].redo_part(
        tenant_id=clip.tenant, user_id=clip.user, clip_id=clip.clip, part_id=part or clip.parts[0]
    )


def _brief_of(clip: _Made, draft: UUID) -> UUID:
    return clip.repo.get_draft(tenant_id=clip.tenant, draft_id=draft).brief_id


def _content(brief: Any) -> dict[str, Any]:
    """What the owner sees of a recipe: its texts, cuts and joins (not the rebuild mark)."""
    media = brief.media.model_dump()
    return {key: media[key] for key in ("segments", "text_layers", "effects")}


def _approve(clip: _Made) -> None:
    """The parts' delivery here writes no text of its own: approving needs one each."""
    with tenant_session(clip.tenant) as session:
        for part in clip.parts:
            session.add(
                orm.CopyVariant(
                    tenant_id=clip.tenant,
                    draft_id=part,
                    ordinal=1,
                    version_id=session.get(orm.ContentDraft, part).active_version_id,
                    copy={"caption": "c"},
                    fidelity={},
                    model_id="test",
                )
            )
    (variant,) = clip.variants()
    clip.content.approve(
        tenant_id=clip.tenant, draft_id=clip.clip, variant_id=variant.id, user_id=clip.user
    )


def _assert_back(clip: _Made, part: UUID, brief_before: Any, part_brief: UUID) -> None:
    assert _status(clip.tenant, clip.clip)[0] == "generated"
    assert _status(clip.tenant, part)[0] == "generated"
    assert _content(clip.brief()) == _content(brief_before)
    assert _brief_of(clip, part) == part_brief
    assert _queued_jobs(clip.tenant, clip.clip) == 0 and _queued_jobs(clip.tenant, part) == 0
    (variant,) = clip.variants()
    assert (variant.edited_copy or {})["caption"] == "Texto del dueño"


def test_cancelling_a_redone_part_leaves_the_clip_as_it_was(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clip = _made_clip(monkeypatch)
    part = clip.parts[0]
    brief, clip_brief_id = clip.brief(), _brief_of(clip, clip.clip)
    part_brief = _brief_of(clip, part)
    _redo(clip)
    before = queue_status(tenant_id=clip.tenant, draft_id=clip.clip, load={})
    assert before.can_cancel and before.cancels_change and not before.first_video
    assert cancel_queued(tenant_id=clip.tenant, draft_id=clip.clip)
    _assert_back(clip, part, brief, part_brief)
    assert _brief_of(clip, clip.clip) == clip_brief_id
    assert _charges(clip.tenant, part, 2) == [("refunded",)]
    assert _charges(clip.tenant, clip.clip, 2) == [("refunded",)]
    status = queue_status(tenant_id=clip.tenant, draft_id=clip.clip, load={})
    assert status.cancelled and status.kept_previous and not status.can_cancel
    assert status.refunded_previews == 1
    # a second tab: nothing more written or given back
    after = _family(clip.tenant, clip.clip)
    assert not cancel_queued(tenant_id=clip.tenant, draft_id=clip.clip)
    assert _family(clip.tenant, clip.clip) == after
    # asked again: one charge each, then the video can be approved
    _redo(clip)
    for draft in (part, clip.clip):
        assert _charges(clip.tenant, draft, 3) == [("charged",)]
    assert not queue_status(tenant_id=clip.tenant, draft_id=clip.clip, load={}).cancelled
    cancel_queued(tenant_id=clip.tenant, draft_id=clip.clip)
    _approve(clip)
    assert _status(clip.tenant, clip.clip)[0] == "approved"
    assert not queue_status(tenant_id=clip.tenant, draft_id=clip.clip, load={}).cancelled


def test_cancelling_a_change_of_mode_gives_the_part_its_own_brief_back(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clip = _made_clip(monkeypatch, entries=2)
    part = clip.parts[1]
    brief, part_brief = clip.brief(), _brief_of(clip, part)
    clip.world["actions"].change_part_mode(
        tenant_id=clip.tenant, user_id=clip.user, clip_id=clip.clip, part_id=part, mode="reference"
    )
    assert _brief_of(clip, part) != part_brief
    assert cancel_queued(tenant_id=clip.tenant, draft_id=clip.clip)
    _assert_back(clip, part, brief, part_brief)
    assert _status(clip.tenant, clip.parts[0]) == ("generated", 1)  # reused: untouched
    assert _charges(clip.tenant, clip.parts[0], 1) == [("charged",)]


@pytest.mark.parametrize("named", [True, False], ids=["by_who_cancels", "by_its_author"])
def test_cancelling_a_new_part_takes_it_out_and_gives_the_recipe_back(
    monkeypatch: pytest.MonkeyPatch, named: bool
) -> None:
    clip = _made_clip(monkeypatch)
    brief, brief_id = clip.brief(), _brief_of(clip, clip.clip)
    added = clip.world["actions"].add_part(
        tenant_id=clip.tenant,
        user_id=clip.user,
        clip_id=clip.clip,
        entry=VideoPartPlan(mode="reference", seconds=4, description="Las manos amasando"),
        position=1,
    )
    who = clip.user if named else None
    assert cancel_queued(tenant_id=clip.tenant, draft_id=clip.clip, user_id=who)
    ((status, reason, removed, by),) = _rows(
        clip.tenant,
        "SELECT status, failure_reason, part_removed_at, part_removed_by FROM content_drafts "
        "WHERE id = :p",
        p=added,
    )
    assert (status, reason, by) == ("failed", "cancelled", clip.user) and removed is not None
    assert _brief_of(clip, clip.clip) == brief_id and clip.brief() == brief
    assert _status(clip.tenant, clip.clip)[0] == "generated"
    assert _queued_jobs(clip.tenant, added) == 0 and _queued_jobs(clip.tenant, clip.clip) == 0
    assert _charges(clip.tenant, added, 1) == [("refunded",)]
    assert queue_status(tenant_id=clip.tenant, draft_id=clip.clip).refunded_previews == 1
    _approve(clip)


def test_cancelling_a_rearrangement_reuses_the_undo_of_the_change(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clip = _made_clip(monkeypatch)
    brief_id = _brief_of(clip, clip.clip)
    segments = clip.brief().media.segments
    clip.world["actions"].rearrange(
        tenant_id=clip.tenant,
        user_id=clip.user,
        clip_id=clip.clip,
        segments=tuple(reversed(segments)),
    )
    assert cancel_queued(tenant_id=clip.tenant, draft_id=clip.clip)
    assert _brief_of(clip, clip.clip) == brief_id
    assert _status(clip.tenant, clip.clip)[0] == "generated"
    status = queue_status(tenant_id=clip.tenant, draft_id=clip.clip, load={})
    assert status.kept_previous and status.refunded_previews == 0


def test_cancelling_a_trim_gives_the_kept_interval_back(monkeypatch: pytest.MonkeyPatch) -> None:
    clip = _made_clip(monkeypatch)
    part = clip.parts[0]
    sql = "SELECT params->'part' FROM image_assets WHERE draft_id = :p"
    before, brief_id = _rows(clip.tenant, sql, p=part), _brief_of(clip, clip.clip)
    clip.world["actions"].trim_part(
        tenant_id=clip.tenant,
        user_id=clip.user,
        clip_id=clip.clip,
        part_id=part,
        start_s=0.0,
        end_s=2.0,
    )
    assert _rows(clip.tenant, sql, p=part) != before
    assert cancel_queued(tenant_id=clip.tenant, draft_id=clip.clip)
    assert _brief_of(clip, clip.clip) == brief_id
    assert _rows(clip.tenant, sql, p=part) == before


def _first(monkeypatch: pytest.MonkeyPatch) -> tuple[dict[str, Any], Any]:
    world = _world(monkeypatch)
    brief = _clip(world["brand"], world["tenant"])
    media = brief.media
    brief = brief.model_copy(
        update={
            "media": media.model_copy(
                update={
                    "segments": (
                        *media.segments,
                        SourceSegment(kind="ai_part", key="ai_part:1", start_s=0, end_s=5),
                    ),
                    "ai_parts": (
                        *media.ai_parts,
                        VideoPartPlan(mode="reference", seconds=5, description="La mesa"),
                    ),
                }
            )
        }
    )
    return world, _create(world, brief=brief)


def test_cancelling_a_first_creation_cancels_every_part(monkeypatch: pytest.MonkeyPatch) -> None:
    world, made = _first(monkeypatch)
    tenant = world["tenant"]
    woken: list[UUID] = []  # a loose try waiting for one of its parts must not wait for good
    monkeypatch.setattr(
        part_extend, "release_followers_of_clip_parts", lambda _s, clip_id: woken.append(clip_id)
    )
    before = queue_status(tenant_id=tenant, draft_id=made.clip_id, load={})
    assert before.can_cancel and before.first_video and not before.cancels_change
    assert cancel_queued(tenant_id=tenant, draft_id=made.clip_id)
    assert woken == [made.clip_id]
    for draft in (made.clip_id, *made.part_ids):
        assert _status(tenant, draft)[0] == "failed"
        assert _queued_jobs(tenant, draft) == 0
        assert _charges(tenant, draft, 1) == [("refunded",)]
    status = queue_status(tenant_id=tenant, draft_id=made.clip_id, load={})
    assert status.cancelled and not status.kept_previous and status.refunded_previews == 2
    given = "SELECT COALESCE(sum(weight), 0) FROM creation_charges WHERE draft_id = ANY(:ids)"
    ids = [made.clip_id, *made.part_ids]
    assert status.refunded_creations == _rows(tenant, given, ids=ids)[0][0]
    assert not cancel_queued(tenant_id=tenant, draft_id=made.clip_id)
    jobs = _rows(tenant, "SELECT id, vendor_model FROM creative_jobs")
    _due(*(job for job, _ in jobs))
    with creative_worker_session() as session:
        for job, pool in jobs:
            assert (
                q.claim_job(
                    session,
                    job_id=job,
                    vendor_model=pool,
                    size=1000,
                    worker_id="after-cancel",
                    lease=timedelta(minutes=5),
                    now=datetime.now(UTC) + timedelta(minutes=1),
                )
                is None
            )


def test_a_clip_that_already_waited_on_its_parts_can_still_be_cancelled(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The Clip's own preparation passes while its parts are made, asking nothing."""
    world, made = _first(monkeypatch)
    tenant = world["tenant"]
    with pytest.raises(ClipBlocksWait):
        world["content"].run_generation(tenant_id=tenant, draft_id=made.clip_id)
    assert queue_status(tenant_id=tenant, draft_id=made.clip_id, load={}).can_cancel
    assert cancel_queued(tenant_id=tenant, draft_id=made.clip_id)


_STEP = (
    "INSERT INTO creative_pipeline_steps "
    "(tenant_id, draft_id, revision, phase, step, request, error) "
    "SELECT tenant_id, id, revision, 'generation', {step}, '{{}}'::jsonb, {error} "
    "FROM content_drafts WHERE id = :d"
)
_SIGNALS = {
    "step": _STEP.format(step=0, error="NULL"),
    "vendor_job": "UPDATE creative_jobs SET vendor_task_id = 'task-1' WHERE draft_id = :d",
    "lease": (
        "UPDATE creative_pipeline_runs SET lease_until = now() + interval '5 minutes' "
        "WHERE draft_id = :d"
    ),
    "uncertain": _STEP.format(step=-1, error="'submission_uncertain'"),
}


@pytest.mark.parametrize("signal", sorted(_SIGNALS))
@pytest.mark.parametrize("target", ["part", "clip"])
def test_once_the_provider_was_asked_nothing_is_cancelled(
    monkeypatch: pytest.MonkeyPatch, signal: str, target: str
) -> None:
    clip = _made_clip(monkeypatch)
    _redo(clip)
    _run_sql(clip.tenant, _SIGNALS[signal], d=clip.parts[0] if target == "part" else clip.clip)
    _refused(clip.tenant, clip.clip)


@pytest.mark.parametrize("state", ["generated", "failed"])
def test_a_part_of_the_change_already_done_or_failed_counts_as_asked(
    monkeypatch: pytest.MonkeyPatch, state: str
) -> None:
    clip = _made_clip(monkeypatch)
    _redo(clip)
    part = clip.parts[0]
    _run_sql(clip.tenant, "UPDATE content_drafts SET status = :s WHERE id = :p", s=state, p=part)
    _refused(clip.tenant, clip.clip)


def test_a_first_creation_with_a_part_done_or_failed_is_not_cancellable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    world, made = _first(monkeypatch)
    _made(world["tenant"], made.part_ids[0])
    _refused(world["tenant"], made.clip_id)
    other, again = _first(monkeypatch)
    _fail(other["tenant"], again.part_ids[0])
    _refused(other["tenant"], again.clip_id)


def test_a_part_is_never_cancelled_on_its_own(monkeypatch: pytest.MonkeyPatch) -> None:
    world, made = _first(monkeypatch)
    tenant, part = world["tenant"], made.part_ids[0]
    assert queue_status(tenant_id=tenant, draft_id=part, load={}).queued  # the screen's label
    _refused(tenant, made.clip_id, part)


def test_a_clip_waiting_for_an_avatar_or_a_scene_is_not_cancellable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    world, made = _first(monkeypatch)
    tenant = world["tenant"]
    _run_sql(
        tenant,
        "UPDATE content_briefs SET media = jsonb_set(media, '{clip_avatar_plan}', "
        "'[{\"slot\": 3}]') WHERE id = (SELECT brief_id FROM content_drafts WHERE id = :c)",
        c=made.clip_id,
    )
    _refused(tenant, made.clip_id)
    other, again = _first(monkeypatch)
    # a child that is not an AI part (a character scene, an avatar block) still being made
    _run_sql(
        other["tenant"],
        "UPDATE content_briefs SET media = media - 'part' WHERE id = "
        "(SELECT brief_id FROM content_drafts WHERE id = :p)",
        p=again.part_ids[1],
    )
    _refused(other["tenant"], again.clip_id)


def test_a_first_creation_with_a_block_already_made_is_not_cancellable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    world, made = _first(monkeypatch)
    tenant, block = world["tenant"], made.part_ids[1]
    _run_sql(
        tenant,
        "UPDATE content_briefs SET media = media - 'part' WHERE id = "
        "(SELECT brief_id FROM content_drafts WHERE id = :p)",
        p=block,
    )
    _run_sql(tenant, "UPDATE content_drafts SET status = 'generated' WHERE id = :p", p=block)
    _refused(tenant, made.clip_id)


def test_a_made_clip_waiting_for_a_block_is_not_cancellable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clip = _made_clip(monkeypatch, entries=2)
    _redo(clip)
    block = clip.parts[1]
    _run_sql(
        clip.tenant,
        "UPDATE content_briefs SET media = media - 'part' WHERE id = "
        "(SELECT brief_id FROM content_drafts WHERE id = :p)",
        p=block,
    )
    _run_sql(clip.tenant, "UPDATE content_drafts SET status = 'failed' WHERE id = :p", p=block)
    _refused(clip.tenant, clip.clip)


def test_an_approved_clip_with_parts_offers_nothing_while_its_finals_wait(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clip = _made_clip(monkeypatch)
    part = clip.parts[0]
    _approve(clip)
    # its 1080p final, queued on the part as approving orders it for a vendor draft
    with tenant_session(clip.tenant) as session:
        q.enqueue_job(
            session,
            tenant_id=clip.tenant,
            draft_id=part,
            kind=q.KIND_FINAL,
            revision=1,
            position=0,
            vendor_model=q.SEEDANCE_POOL,
            lane=q.LANE_IMMEDIATE,
            not_before=datetime.now(UTC),
        )
    _refused(clip.tenant, clip.clip)
    _refused(clip.tenant, clip.clip, part)


def test_another_business_cannot_read_or_cancel(monkeypatch: pytest.MonkeyPatch) -> None:
    clip = _made_clip(monkeypatch)
    _redo(clip)
    before = _family(clip.tenant, clip.clip)
    other = uuid4()
    assert queue_status(tenant_id=other, draft_id=clip.clip, load={}).can_cancel is False
    with pytest.raises(QueueCancellationUnavailable):
        cancel_queued(tenant_id=other, draft_id=clip.clip)
    assert _family(clip.tenant, clip.clip) == before


@pytest.mark.parametrize("target", ["part", "clip"])
def test_the_worker_claiming_first_refuses_the_cancel(
    monkeypatch: pytest.MonkeyPatch, target: str
) -> None:
    clip = _made_clip(monkeypatch)
    _redo(clip)
    draft = clip.parts[0] if target == "part" else clip.clip
    ((job, pool),) = _rows(
        clip.tenant,
        "SELECT id, vendor_model FROM creative_jobs WHERE draft_id = :d AND status = 'queued'",
        d=draft,
    )
    at = datetime.now(UTC) + timedelta(minutes=1)
    _due(job)
    with creative_worker_session() as session:
        claim = q.claim_job(
            session,
            job_id=job,
            vendor_model=pool,
            size=1000,
            worker_id="claim-first",
            lease=timedelta(minutes=5),
            now=at,
        )
        assert claim is not None
        # still uncommitted: the job's row is held, a safe refusal and no waiting
        with pytest.raises(QueueCancellationUnavailable):
            cancel_queued(tenant_id=clip.tenant, draft_id=clip.clip)
    _refused(clip.tenant, clip.clip)
    with tenant_session(clip.tenant) as session:
        q.settle_job(session, job_id=job, claim_token=claim.claim_token, status=q.FAILED, now=at)
    with creative_worker_session() as session:
        q.release_slot(session, job_id=job, now=at)


@pytest.mark.parametrize(
    "held",
    [
        "SELECT 1 FROM content_drafts WHERE id = :c FOR UPDATE",
        "SELECT 1 FROM content_drafts WHERE id = :p FOR UPDATE",
        "SELECT 1 FROM creative_pipeline_runs WHERE draft_id = :p FOR UPDATE",
        "SELECT 1 FROM creative_jobs WHERE draft_id = :p FOR UPDATE",
    ],
    ids=["the_clips_row", "the_parts_row", "the_parts_run", "the_parts_job"],
)
def test_a_row_held_by_someone_else_is_a_safe_refusal(
    monkeypatch: pytest.MonkeyPatch, held: str
) -> None:
    clip = _made_clip(monkeypatch)
    _redo(clip)
    before = _family(clip.tenant, clip.clip)
    # the pool outlives the lock: a cancel that waited fails the test instead of hanging it
    with ThreadPoolExecutor(1) as pool, tenant_session(clip.tenant) as session:
        session.execute(text(held), {"c": clip.clip, "p": clip.parts[0]})
        call = pool.submit(cancel_queued, tenant_id=clip.tenant, draft_id=clip.clip)
        with pytest.raises(QueueCancellationUnavailable):
            call.result(timeout=20)
    assert _family(clip.tenant, clip.clip) == before


def _together(*calls: Any) -> list[Any]:
    barrier = Barrier(len(calls))

    def run(call: Any) -> Any:
        barrier.wait(timeout=20)
        try:
            return call()
        except Exception as exc:  # noqa: BLE001 — the outcome is what is asserted
            return exc

    with ThreadPoolExecutor(len(calls)) as pool:
        return [f.result(timeout=60) for f in [pool.submit(run, c) for c in calls]]


def test_two_tabs_cancel_once(monkeypatch: pytest.MonkeyPatch) -> None:
    clip = _made_clip(monkeypatch)
    _redo(clip)

    def cancel() -> bool:
        return cancel_queued(tenant_id=clip.tenant, draft_id=clip.clip)

    results = _together(cancel, cancel)
    assert results.count(True) == 1
    other = next(r for r in results if r is not True)
    assert other is False or isinstance(other, QueueCancellationUnavailable)
    assert _charges(clip.tenant, clip.parts[0], 2) == [("refunded",)]
    assert _status(clip.tenant, clip.clip)[0] == "generated"


def test_cancelling_while_the_part_is_redone_leaves_no_half(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clip = _made_clip(monkeypatch)
    _redo(clip)
    results = _together(
        lambda: cancel_queued(tenant_id=clip.tenant, draft_id=clip.clip), lambda: _redo(clip)
    )
    assert all(r is None or r is True or isinstance(r, ValueError) for r in results), results
    part, whole = _status(clip.tenant, clip.parts[0]), _status(clip.tenant, clip.clip)
    assert part[0] == whole[0] and part[1] == whole[1]
    drafting = part[0] == "drafting"
    for draft, revision in ((clip.parts[0], part[1]), (clip.clip, whole[1])):
        assert _queued_jobs(clip.tenant, draft) == int(drafting)
        assert _charges(clip.tenant, draft, revision) == [("charged" if drafting else "refunded",)]


def test_parts_waiting_for_the_one_before_are_cancelled_together(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(EXTEND_SWITCH, "draft")
    monkeypatch.setattr(parts, "check_split_parts_for_tenant", lambda **_: None)
    world = _world(monkeypatch)
    brief = _clip(world["brand"], world["tenant"])
    analysis = uuid4()
    media = brief.media
    common = {"mode": "reference", "seconds": 5, "analysis_id": analysis}
    brief = brief.model_copy(
        update={
            "media": media.model_copy(
                update={
                    "segments": (
                        *media.segments,
                        SourceSegment(kind="ai_part", key="ai_part:1", start_s=0, end_s=5),
                    ),
                    "ai_parts": (
                        VideoPartPlan(**common, description="La arepa", shot_indexes=(0, 1)),
                        VideoPartPlan(
                            **{**common, "mode": "extend"},
                            description="La mesa",
                            shot_indexes=(1,),
                            original_mode="extend",
                        ),
                    ),
                }
            )
        }
    )
    made = _create(world, brief=brief)
    assert cancel_queued(tenant_id=world["tenant"], draft_id=made.clip_id)
    for draft in (made.clip_id, *made.part_ids):
        assert _status(world["tenant"], draft)[0] == "failed"
        assert _queued_jobs(world["tenant"], draft) == 0
