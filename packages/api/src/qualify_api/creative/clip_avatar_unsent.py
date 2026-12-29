"""m-25434848: «Quitar avatar» gives back the vista previa of a block the avatar provider
was never asked for (its kind switched off while it waited its turn). The block's current
revision is cancelled and refunded in the SAME transaction that marks it removed
(`clip_avatar._remove_block_once`), so the worker never pays a video nobody will see.
Presenter and voice may already be made: the avatar video was never requested.

Lock order, inside the unit of work and under the business's avatar lock: preparation runs
→ Clip → block → jobs, all `NOWAIT`, then the charge. A block that fails
(`update_status`, `settle_recorded_failure`) takes the block first and the Clip's run after,
the reverse of this: waiting on any row here would deadlock with it. A claim locks its job
(`SKIP LOCKED`) and a cancel takes everything `NOWAIT`. A busy row (`is_busy`) rolls all of
it back and the caller tries again.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.exc import OperationalError

from qualify_api.creative import models as orm
from qualify_api.creative.creations import refund_in_session
from qualify_api.creative.queue_visibility import _fail_cancelled, sent_step_sql

#: `creation_charges.refund_reason` of a vista previa given back here.
REFUND_REASON = "removed_before_sent"

#: How many times a busy row is tried before «Quitar avatar» is refused, nothing written.
BUSY_TRIES = 3

BUSY_TEXT = "No pudimos hacerlo ahora. Inténtalo de nuevo en un momento."


def is_busy(exc: OperationalError) -> bool:
    """A row held by another transaction, or one Postgres ended to break a cycle."""
    return getattr(exc.orig, "sqlstate", None) in {"55P03", "40P01", "40001"}


def lock_unsent(session: Any, *, clip_id: UUID, block_id: UUID) -> int | None:
    """Lock the current preparation runs of the Clip and of the block BEFORE their drafts,
    as assembly and «Cancelar» do. The block's revision that has a run; None with none —
    nothing then proves the queue owns it, so nothing may be taken back."""
    rows = session.execute(
        text("""
        SELECT r.draft_id, r.revision
        FROM creative_pipeline_runs r
        JOIN content_drafts d ON d.id = r.draft_id AND d.revision = r.revision
        WHERE r.draft_id IN (:clip, :block) AND r.phase = 'generation'
        FOR UPDATE OF r NOWAIT
    """),
        {"clip": clip_id, "block": block_id},
    ).all()
    return next((int(row.revision) for row in rows if row.draft_id == block_id), None)


def cancel_unsent(session: Any, *, block_id: UUID, revision: int, now: datetime) -> bool:
    """With `lock_unsent` and the drafts' locks held, and the block `drafting` at
    `revision`: cancel it and give its vista previa back if the avatar video was never
    asked for — every job still `queued` with no vendor task, no preparation turn alive,
    no paid step in flight or in doubt, no vendor task. False with nothing written:
    taken, being paid or in doubt (a failure of its own gives it back later). Only this
    revision is refunded: earlier delivered ones stay charged."""
    params = {"d": block_id, "r": revision, "now": now}
    jobs = session.execute(
        text("""
        SELECT id, status, vendor_task_id FROM creative_jobs
        WHERE draft_id = :d AND revision = :r
        ORDER BY id FOR UPDATE NOWAIT
    """),
        params,
    ).all()
    if any(job.status != "queued" or job.vendor_task_id for job in jobs):
        return False
    taken = session.execute(
        text(f"""
        SELECT EXISTS (SELECT 1 FROM creative_pipeline_runs r
                   WHERE r.draft_id = :d AND r.revision = :r AND r.phase = 'generation'
                     AND (r.lease_until > :now OR {sent_step_sql("r")}))
            OR EXISTS (SELECT 1 FROM creative_vendor_tasks t
                   WHERE t.draft_id = :d AND t.revision = :r)
    """),
        params,
    ).scalar_one()
    if taken:
        return False
    session.execute(
        text("""
        UPDATE creative_pipeline_runs
        SET prepared_version = dirty_version, lease_token = NULL, lease_until = NULL
        WHERE draft_id = :d AND revision = :r AND phase = 'generation'
    """),
        params,
    )
    session.execute(
        text("""
        UPDATE creative_jobs SET status = 'cancelled', finished_at = :now
        WHERE draft_id = :d AND revision = :r AND status = 'queued'
    """),
        params,
    )
    refund_in_session(session, ((block_id, revision),), REFUND_REASON, now)
    _fail_cancelled(session.get(orm.ContentDraft, block_id, populate_existing=True))
    session.flush()
    return True
