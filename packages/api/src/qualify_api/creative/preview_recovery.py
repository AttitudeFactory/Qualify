"""A paid video that is not a 1080p final, given up by the worker (m-25419940): direct
videos, character scenes, AI parts, videos by parts, carousel scenes and avatars.

The same rule as `final_recovery`: `recover_previews`, once a minute in the creative-worker,
puts the SAME job back in the queue with growing waits while its file can still be
downloaded. The worker asks the vendor by id and downloads; it never sends anything again.
The piece stays `drafting` with its charge, and the reaper leaves it (`dispatch`).

An avatar (OmniHuman, one slot) never holds its place while waiting: a vendor that does not
answer, or does not know the task, ends the try at once.

When the video cannot come any more — the vendor's deadline passed, or it does not know the
task three tries in a row — `close_lost_preview` writes the spend and `preview_lost` on the
step in one transaction, and the usual path fails the piece and gives its creation back once.
A piece that no longer waits for the video only gets its spend on record.

The state lives in the step's request (`RECOVERY`): the job's columns are written over at
every try.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from qualify_creative.adapters.byteplus_omnihuman import (
    DEFAULT_POLL_TIMEOUT_SECONDS,
    DEFAULT_QUEUE_TIMEOUT_SECONDS,
)
from qualify_creative.adapters.byteplus_omnihuman import (
    MEDIA_URL_TTL_SECONDS as OMNIHUMAN_FILE_SECONDS,
)
from qualify_shared.db.session import tenant_session, tenant_unit_of_work
from sqlalchemy import text
from sqlalchemy.orm import Session

from qualify_api.creative import final_recovery, job_queue
from qualify_api.creative.final_orders import lock_piece
from qualify_api.creative.final_recovery import FILE_LIVES, TASK_ENDS, WAITS, Recovery
from qualify_api.creative.job_queue import FINISH_FAILED

logger = logging.getLogger(__name__)

#: The step request's record of a recovery: its job, since when, how many tries, when the
#: last one began and which of them the vendor answered that it does not know the task.
RECOVERY = "recovery"
#: The step's error for a video that will not come.
PREVIEW_LOST = "preview_lost"
#: An avatar's task and file are over this long after it was sent: its queue, its render and
#: the hour of its file.
OMNIHUMAN_TASK_ENDS = timedelta(
    seconds=DEFAULT_QUEUE_TIMEOUT_SECONDS + DEFAULT_POLL_TIMEOUT_SECONDS + OMNIHUMAN_FILE_SECONDS
)
#: Only videos sent this recently are billed or taken up for a piece that no longer waits:
#: older ones are left alone, never recorded with today's date.
RECENT = timedelta(days=7)

#: What a given-up job of a video still has to bring or close.
_GIVEN_UP = f"""
    SELECT j.id, j.draft_id, j.revision, j.finished_at, j.vendor_model, j.submitted_at,
           s.phase, s.request,
           s.result IS NOT NULL AS kept, r.dirty_version > r.prepared_version AS pending,
           d.status = 'drafting' AND d.revision = j.revision AS waits
    FROM creative_jobs j
    JOIN creative_pipeline_steps s ON s.job_id = j.id
    JOIN creative_pipeline_runs r ON r.draft_id = s.draft_id AND r.revision = s.revision
     AND r.phase = s.phase
    JOIN content_drafts d ON d.id = j.draft_id
    WHERE j.kind <> 'final' AND j.status = 'failed' AND j.last_error = '{FINISH_FAILED}'
      AND j.vendor_task_id IS NOT NULL AND (s.error IS NULL OR s.error = 'submitting')
      AND ((d.status = 'drafting' AND d.revision = j.revision)
           OR coalesce(j.submitted_at, j.queued_at) >= :recent)
"""


def file_lives(provider: str) -> timedelta:
    """How long the vendor's file can be downloaded, counted from the first give-up."""
    return timedelta(seconds=OMNIHUMAN_FILE_SECONDS) if provider == "omnihuman" else FILE_LIVES


def task_ends(provider: str) -> timedelta:
    """How long after it was sent a task is given up, whatever happened."""
    return OMNIHUMAN_TASK_ENDS if provider == "omnihuman" else TASK_ENDS


def recent(submitted_at: datetime | None, now: datetime | None = None) -> bool:
    return submitted_at is None or submitted_at >= (now or datetime.now(UTC)) - RECENT


def recovery_in(request: Mapping[str, Any], job_id: UUID) -> Recovery:
    return final_recovery.recovery_in(request, job_id, RECOVERY)


def done_at(request: Mapping[str, Any]) -> datetime | None:
    """When the vendor was first seen to have finished the task."""
    seen = request.get("seen_done")
    return datetime.fromisoformat(seen) if isinstance(seen, str) else None


def recover_previews(tenant_ids: Sequence[UUID], *, now: datetime | None = None) -> int:
    """One pass: every video given up whose wait is over goes back to its worker. How many
    it moved. No vendor call."""
    moment = now or datetime.now(UTC)
    moved = 0
    for tenant_id in tenant_ids:
        try:
            with tenant_session(tenant_id) as session:
                due = [
                    row
                    for row in session.execute(text(_GIVEN_UP), {"recent": moment - RECENT}).all()
                    if _due(row, recovery_in(row.request, row.id), moment)
                ]
        except Exception as exc:  # one business that cannot be read never stops the others
            logger.error(
                "creative.preview_recovery.unread tenant_id=%s error_type=%s",
                tenant_id,
                type(exc).__name__,
            )
            continue
        for row in due:
            # one in its own transaction: one that breaks never stops the rest
            try:
                with tenant_unit_of_work(tenant_id), tenant_session(tenant_id) as session:
                    if row.kept:
                        _lock_run(session, row.draft_id, row.revision, row.phase)
                    lock_piece(session, row.draft_id)
                    moved += _resume(session, row.id, moment)
            except Exception as exc:
                logger.error(
                    "creative.preview_recovery.failed tenant_id=%s draft_id=%s error_type=%s",
                    tenant_id,
                    row.draft_id,
                    type(exc).__name__,
                )
    return moved


def _lock_run(session: Session, draft_id: UUID, revision: int, phase: str) -> None:
    """The preparation's run row, before the piece: the order of the assembly, of a failed
    Clip and of a cancel."""
    session.execute(
        text("""
        SELECT 1 FROM creative_pipeline_runs
        WHERE draft_id = :d AND revision = :r AND phase = :p FOR UPDATE
    """),
        {"d": draft_id, "r": revision, "p": phase},
    )


def _due(row: Any, recovery: Recovery, now: datetime) -> bool:
    last = max((at for at in (row.finished_at, recovery.at) if at is not None), default=None)
    if last is None or now >= last + WAITS[min(recovery.tries, len(WAITS) - 1)]:
        return True
    # a deadline that passed since the last try: the closing try does not wait its turn
    ends = _deadline(row, recovery)
    return ends is not None and last < ends <= now


def _deadline(row: Any, recovery: Recovery) -> datetime | None:
    """When the video of a given-up job can no longer come (None: nothing to count from)."""
    provider = "omnihuman" if row.vendor_model == job_queue.OMNIHUMAN_POOL else "seedance"
    since = recovery.since or done_at(row.request) or row.finished_at
    ends = [since + file_lives(provider)] if since else []
    if row.submitted_at is not None:
        ends.append(row.submitted_at + task_ends(provider))
    return min(ends, default=None)


def _resume(session: Session, job_id: UUID, now: datetime) -> bool:
    # read again with the piece locked: a discard or another worker may have moved it
    row = session.execute(
        text(f"{_GIVEN_UP} AND j.id = :j"), {"j": job_id, "recent": now - RECENT}
    ).one_or_none()
    if row is None:
        return False
    recovery = recovery_in(row.request, job_id)
    if not _due(row, recovery, now):
        return False
    if row.kept and row.waits:
        if row.pending:
            return False
        # the file is ours: only the piece is left to assemble
        session.execute(
            text("""
            UPDATE creative_pipeline_runs SET dirty_version = dirty_version + 1
            WHERE draft_id = :d AND revision = :r AND phase = :p
        """),
            {"d": row.draft_id, "r": row.revision, "p": row.phase},
        )
    else:
        session.execute(
            text("""
            UPDATE creative_jobs SET status = 'queued', not_before = :now, finished_at = NULL,
                last_error = NULL WHERE id = :j AND vendor_task_id IS NOT NULL
        """),
            {"j": job_id, "now": now},
        )
    _keep(
        session,
        job_id,
        replace(
            recovery,
            since=recovery.since or done_at(row.request) or row.finished_at or now,
            tries=recovery.tries + 1,
            at=now,
        ),
    )
    logger.info("creative.preview_recovery.resumed job_id=%s try=%s", job_id, recovery.tries + 1)
    return True


def _keep(session: Session, job_id: UUID, recovery: Recovery) -> None:
    kept = {
        "job": str(job_id),
        "since": recovery.since.isoformat() if recovery.since else None,
        "tries": recovery.tries,
        "at": recovery.at.isoformat() if recovery.at else None,
        "missing": sorted(recovery.missing),
    }
    session.execute(
        text("""
        UPDATE creative_pipeline_steps
        SET request = jsonb_set(request, '{recovery}', CAST(:kept AS jsonb))
        WHERE job_id = :j
    """),
        {"j": job_id, "kept": json.dumps(kept)},
    )


def record_missing(tenant_id: UUID, job_id: UUID) -> Recovery:
    """The vendor answered this try with «no such task»: counted once per try."""
    with tenant_session(tenant_id) as session:
        request = session.execute(
            text("SELECT request FROM creative_pipeline_steps WHERE job_id = :j FOR UPDATE"),
            {"j": job_id},
        ).scalar_one()
        recovery = recovery_in(request, job_id)
        if recovery.since is None:
            return recovery
        recovery = replace(recovery, missing=recovery.missing | {recovery.tries})
        _keep(session, job_id, recovery)
        return recovery


def note_answer(tenant_id: UUID, job_id: UUID, request: Mapping[str, Any], *, done: bool) -> None:
    """The vendor answered about the task. Still going: the give-up is forgotten (its clock,
    tries and 404s), never the cap counted from sending. Done, the first time: the file's clock
    starts here and does not move again. Writes nothing when there is nothing to change."""
    # No claim_token here: nothing is charged or sent again, only when to give up moves.
    # Closing does require it (`close_lost_preview`).
    recovery = recovery_in(request, job_id)
    if done:
        if request.get("seen_done"):
            return
        now = datetime.now(UTC)
        with tenant_session(tenant_id) as session:
            session.execute(
                text("""
                UPDATE creative_pipeline_steps
                SET request = jsonb_set(request, '{seen_done}', to_jsonb(CAST(:at AS text)))
                WHERE job_id = :j
            """),
                {"j": job_id, "at": now.isoformat()},
            )
            if recovery.since is not None:
                _keep(session, job_id, replace(recovery, since=now))
    elif recovery.since is not None:
        with tenant_session(tenant_id) as session:
            session.execute(
                text(
                    "UPDATE creative_pipeline_steps SET request = request - 'recovery' "
                    "WHERE job_id = :j"
                ),
                {"j": job_id},
            )


def piece_waits(tenant_id: UUID, draft_id: UUID, revision: int) -> bool:
    """Whether the piece is still being made at the revision that ordered the video."""
    with tenant_session(tenant_id) as session:
        return (
            session.execute(
                text(
                    "SELECT 1 FROM content_drafts "
                    "WHERE id = :d AND revision = :r AND status = 'drafting'"
                ),
                {"d": draft_id, "r": revision},
            ).scalar()
            is not None
        )


@dataclass(frozen=True)
class PreviewStates:
    """What a screen says of the paid videos of some pieces (only reads)."""

    #: still `drafting`, and a video of theirs is on its way by itself
    recovering: frozenset[UUID] = frozenset()
    #: failed because their video could not be brought, and the creation is back
    lost_refunded: frozenset[UUID] = frozenset()


#: The videos of each piece asked about and of its children, at their current revision.
_VIDEOS = """
    SELECT p.id AS piece_id, p.status AS piece_status, d.id = p.id AS own, j.id, j.status,
           j.last_error, j.finished_at, j.submitted_at, j.vendor_model,
           j.vendor_task_id IS NOT NULL AS sent, s.request, s.error,
           s.result IS NOT NULL AS kept,
           EXISTS (SELECT 1 FROM creation_charges c
                   WHERE c.draft_id = d.id AND c.revision = d.revision
                     AND c.status = 'refunded') AS refunded,
           EXISTS (SELECT 1 FROM content_drafts f
                   WHERE f.parent_draft_id = p.id AND f.status = 'failed'
                     AND f.part_removed_at IS NULL) AS part_failed
    FROM content_drafts p
    JOIN content_drafts d ON d.id = p.id
        OR (d.parent_draft_id = p.id AND d.part_removed_at IS NULL AND d.status = 'drafting')
    JOIN creative_jobs j ON j.draft_id = d.id AND j.revision = d.revision AND j.kind <> 'final'
    JOIN creative_pipeline_steps s ON s.job_id = j.id
    WHERE p.status = ANY(:statuses)
"""


def preview_states(
    session: Session, draft_ids: Sequence[UUID] | None = None, *, now: datetime | None = None
) -> PreviewStates:
    """In one query, which of `draft_ids` (None: every piece of the business) is
    recovering a video, and which failed for a lost one already given back. A piece
    counts its children's videos, never while one of them failed and waits for the owner."""
    if draft_ids is not None and not draft_ids:
        return PreviewStates()
    moment = now or datetime.now(UTC)
    # the whole business (the menu) only asks what is still being made
    query, params = _VIDEOS, {"statuses": ["drafting"]}
    if draft_ids is not None:
        params["statuses"] = ["drafting", "failed"]
        query += " AND p.id = ANY(:ids)"
        params["ids"] = list(draft_ids)
    recovering: set[UUID] = set()
    lost: set[UUID] = set()
    for row in session.execute(text(query), params).all():
        if row.piece_status == "failed":
            if row.own and row.error == PREVIEW_LOST and row.refunded:
                lost.add(row.piece_id)
        elif (row.own or not row.part_failed) and _on_its_way(row, moment):
            recovering.add(row.piece_id)
    return PreviewStates(frozenset(recovering), frozenset(lost))


def _on_its_way(row: Any, now: datetime) -> bool:
    """The vendor has this video and the worker gave up on it, or the recovery has it
    in hand, and its deadline has not passed."""
    if not row.sent or row.kept or row.error not in (None, "submitting"):
        return False
    recovery = recovery_in(row.request, row.id)
    given_up = row.status == job_queue.FAILED and row.last_error == FINISH_FAILED
    taken_up = recovery.since is not None and row.status in (
        job_queue.QUEUED,
        job_queue.CLAIMED,
        job_queue.SUBMITTED,
    )
    if not (given_up or taken_up):
        return False
    ends = _deadline(row, recovery)
    return ends is not None and now < ends


#: What the vendor billed for a video whose piece no longer waits: only its spend, once per
#: task id.
record_unbilled = final_recovery.record_spend


def close_lost_preview(
    *,
    tenant_id: UUID,
    draft_id: UUID,
    job_id: UUID,
    claim_token: int,
    brand_id: UUID,
    usage: Sequence[Any],
) -> None:
    """The video will not come: its spend and `preview_lost` on the step, all or nothing.
    The preparation then fails the piece and gives the creation back as for any failure.
    Again for the same job it writes nothing new."""
    from qualify_api.creative.service import _add_usage  # noqa: PLC0415

    with tenant_unit_of_work(tenant_id), tenant_session(tenant_id) as session:
        run = session.execute(
            text("SELECT revision, phase FROM creative_pipeline_steps WHERE job_id = :j"),
            {"j": job_id},
        ).one_or_none()
        if run is not None:
            _lock_run(session, draft_id, run.revision, run.phase)
        lock_piece(session, draft_id)
        job = session.execute(
            text("""
            SELECT 1 FROM creative_jobs
            WHERE id = :j AND claim_token = :token AND status IN ('claimed', 'submitted')
            FOR UPDATE
        """),
            {"j": job_id, "token": claim_token},
        ).scalar()
        if job is None:
            raise ValueError("the video no longer belongs to this claim")
        _add_usage(session, tenant_id, brand_id, draft_id, usage)
        step = session.execute(
            text("""
            UPDATE creative_pipeline_steps SET error = :lost
            WHERE job_id = :j AND result IS NULL AND (error IS NULL OR error = 'submitting')
            RETURNING draft_id, revision, phase
        """),
            {"j": job_id, "lost": PREVIEW_LOST},
        ).one_or_none()
        if step is not None:
            session.execute(
                text("""
                UPDATE creative_pipeline_runs SET dirty_version = dirty_version + 1
                WHERE draft_id = :d AND revision = :r AND phase = :p
            """),
                {"d": step.draft_id, "r": step.revision, "p": step.phase},
            )
    logger.warning("creative.preview_recovery.lost job_id=%s", job_id)
