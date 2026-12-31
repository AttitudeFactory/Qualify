"""A paid 1080p final the worker gave up closing, and a submission nobody knows the end of
(m-25419928).

`finish_failed`: the vendor ended the task and the worker used its tries to bring the file
(or to write that it failed). `recover_finals`, once a minute in the creative-worker, puts the
SAME job back in the queue with growing waits, while the file can still be downloaded: the
worker asks the vendor by id and downloads, it never sends anything again. The block stays
`rendering` all along: going through `failed` would give the seconds back and then deliver
the final for free.

It ends in one of two ways. The file comes, and the usual path delivers it. Or it cannot come
any more — the deadline passed, the vendor does not know the task, or the piece moved on to
another version — and `close_lost_final` writes in ONE transaction: the vendor's spend (once
per task id), the video `failed` and its seconds back on the charge that paid them.

A submission in doubt (`submitting`, no id) is given up at `DOUBT_AFTER`: its step says
`submission_uncertain` and the usual path fails the final and gives the seconds back. It is
never asked again. If the id turns up later (`record_late_id`): before that, the final goes on
as any other; after it, only its spend is recorded.

The state lives in the video's draft block (`RECOVERY`): the job's own columns are written
over at every try.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from qualify_creative.adapters.byteplus_ark import MEDIA_URL_TTL_SECONDS
from qualify_shared.db.session import tenant_session, tenant_unit_of_work
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from qualify_api.creative import models as orm
from qualify_api.creative.creations import CHARGED, refund_final_in_session, refunded_seconds
from qualify_api.creative.draft_mode import (
    DRAFT_FAILED,
    DRAFT_FINAL_SCHEDULED,
    DRAFT_RENDERING,
    FINAL_LOST,
    FINAL_LOST_TEXT,
    draft_state,
)
from qualify_api.creative.final_orders import last_order, lock_piece, order_stands
from qualify_api.creative.job_queue import FINISH_FAILED, SUBMIT_FENCE

logger = logging.getLogger(__name__)

#: The draft block's record of a recovery: its job, since when, how many tries, when the last
#: one began and which of them the vendor answered that it does not know the task.
RECOVERY = "final_recovery"
#: The wait before each try, counted from the end of the one before; the last one repeats.
WAITS = tuple(timedelta(minutes=m) for m in (2, 5, 15, 30, 60))
#: How long the vendor's file can be downloaded. Counted from the first time the worker gave
#: up, never before the vendor finished: a file is not called lost too early.
FILE_LIVES = timedelta(seconds=MEDIA_URL_TTL_SECONDS)
#: A task sent this long ago is over (`execution_expires_after`, 48 h) and so is its file.
TASK_ENDS = timedelta(hours=48) + FILE_LIVES
#: The vendor can lose sight of a task for a while: it is lost when it says so this many tries
#: in a row, each after its own wait.
MISSING_TRIES = 3
#: A submission with no answer is given up, and its seconds go back.
DOUBT_AFTER = timedelta(minutes=20)

_WAITING = (DRAFT_FINAL_SCHEDULED, DRAFT_RENDERING)

# The final a job makes, by its position and its run's name: the videos of a gallery share the
# revision, two versions of a piece the position.
_JOB_VIDEO = """
    FROM creative_jobs j
    JOIN image_assets a ON a.draft_id = j.draft_id AND a.position = j.position
    JOIN creative_pipeline_runs r ON r.draft_id = j.draft_id AND r.revision = j.revision
     AND r.phase = 'final:' || CAST(a.id AS text) ||
         CASE WHEN j.final_attempt = 0 THEN '' ELSE '@' || j.final_attempt END
    WHERE j.kind = 'final'
"""
_WAITS_FOR_IT = """(
      coalesce((a.params->'draft'->>'final_attempt')::int, 0) = j.final_attempt
      AND a.params->'draft'->>'status' IN ('final_scheduled', 'rendering'))
"""
# The same video was ordered again after it: the video is not this job's any more, whatever
# its block says; only what the vendor billed is left to record.
_ORDERED_AGAIN = """EXISTS (
      SELECT 1 FROM creative_jobs n
      JOIN creative_pipeline_runs nr ON nr.draft_id = n.draft_id AND nr.revision = n.revision
       AND nr.phase = 'final:' || CAST(a.id AS text) ||
           CASE WHEN n.final_attempt = 0 THEN '' ELSE '@' || n.final_attempt END
      WHERE n.draft_id = j.draft_id AND n.kind = 'final' AND n.position = j.position
        AND (n.revision, n.final_attempt) > (j.revision, j.final_attempt))
"""
_UNCLOSED = f"""
    SELECT j.id, j.draft_id, j.revision, j.finished_at, j.vendor_task_id, a.id AS asset_id,
           a.params->'draft' AS block, r.phase, r.dirty_version > r.prepared_version AS pending,
           EXISTS (SELECT 1 FROM creative_pipeline_steps s
                   WHERE s.job_id = j.id AND s.result IS NOT NULL) AS kept,
           {_ORDERED_AGAIN} AS ordered_again
    {_JOB_VIDEO}
      AND ({_WAITS_FOR_IT} OR {_ORDERED_AGAIN})
      AND j.status = 'failed' AND j.last_error = '{FINISH_FAILED}'
"""
# `not_before` is the fence `submit` raised when it asked: it says when that was. A job the
# worker still holds is not looked at; one whose worker died goes back to the queue first.
_IN_DOUBT = f"""
    SELECT j.id, j.draft_id, j.revision, r.phase
    {_JOB_VIDEO}
      AND {_WAITS_FOR_IT}
      AND j.status = 'queued' AND j.vendor_task_id IS NULL AND j.not_before <= :asked
      AND EXISTS (SELECT 1 FROM creative_pipeline_steps s
                  WHERE s.job_id = j.id AND s.error = 'submitting' AND s.result IS NULL)
"""


@dataclass(frozen=True)
class Recovery:
    """How a job's recovery stands. `since` None: it is not being recovered."""

    since: datetime | None = None
    tries: int = 0
    #: the piece shows another version, or the video was ordered again: nothing to deliver,
    #: only to close
    closing: bool = False
    #: the video already failed, with its seconds back: this job never delivers it
    settled: bool = False
    #: when the last try began
    at: datetime | None = None
    #: the tries the vendor answered with a 404
    missing: frozenset[int] = frozenset()

    def overdue(
        self,
        now: datetime,
        submitted_at: datetime | None,
        lives: timedelta = FILE_LIVES,
        ends: timedelta = TASK_ENDS,
    ) -> bool:
        """The file cannot be downloaded any more (`lives`: how long the vendor keeps it;
        `ends`: how long after sending its task and file are over)."""
        return (self.since is not None and now - self.since >= lives) or (
            submitted_at is not None and now - submitted_at >= ends
        )

    def unknown_to_the_vendor(self) -> bool:
        """This try and the ones just before it all ended in a 404."""
        return self.tries >= MISSING_TRIES and self.missing.issuperset(
            range(self.tries - MISSING_TRIES + 1, self.tries + 1)
        )


def recovery_in(block: Mapping[str, Any] | None, job_id: UUID, key: str = RECOVERY) -> Recovery:
    kept = (block or {}).get(key)
    if not isinstance(kept, Mapping) or kept.get("job") != str(job_id):
        return Recovery()
    return Recovery(
        datetime.fromisoformat(str(kept["since"])),
        int(kept.get("tries") or 0),
        bool(kept.get("closing")),
        at=datetime.fromisoformat(str(kept["at"])) if kept.get("at") else None,
        missing=frozenset(int(n) for n in kept.get("missing") or ()),
    )


def recovery_of(tenant_id: UUID, asset_id: UUID | None, job_id: UUID) -> Recovery:
    if asset_id is None:
        return Recovery()
    with tenant_session(tenant_id) as session:
        asset = session.get(orm.ImageAsset, asset_id)
        if asset is None:
            return Recovery()
        block = draft_state(asset.params) or {}
        recovery = recovery_in(block, job_id)
        return replace(
            recovery,
            closing=recovery.closing or not _last_order(session, asset, job_id),
            settled=block.get("status") == DRAFT_FAILED,
        )


def _last_order(session: Session, asset: orm.ImageAsset, job_id: UUID) -> bool:
    """The video is this job's to deliver or to give back: nothing was ordered after it."""
    order = last_order(session, draft_id=asset.draft_id, asset_id=asset.id, position=asset.position)
    return order is None or order.job["id"] == job_id


def record_missing(tenant_id: UUID, asset_id: UUID, job_id: UUID) -> Recovery:
    """The vendor answered this try with a 404: counted once per try."""
    with tenant_session(tenant_id) as session:
        asset = session.get(orm.ImageAsset, asset_id, with_for_update=True)
        block = dict(draft_state(asset.params) or {}) if asset is not None else {}
        recovery = recovery_in(block, job_id)
        if asset is None or recovery.since is None:
            return recovery
        recovery = replace(recovery, missing=recovery.missing | {recovery.tries})
        kept = {**block[RECOVERY], "missing": sorted(recovery.missing)}
        asset.params = {**dict(asset.params or {}), "draft": {**block, RECOVERY: kept}}
        return recovery


def _due(row: Any, recovery: Recovery, now: datetime) -> bool:
    # a kept file is finished without its job, whose end does not move: the try's own start
    # counts too
    last = max((at for at in (row.finished_at, recovery.at) if at is not None), default=None)
    # only a spend is left of one ordered again: no hurry, and no block of its own to count in
    tries = len(WAITS) if row.ordered_again else recovery.tries
    return last is None or now >= last + WAITS[min(tries, len(WAITS) - 1)]


def recover_finals(tenant_ids: Sequence[UUID], *, now: datetime | None = None) -> int:
    """One pass: every final given up whose wait is over goes back to its worker, and every
    submission in doubt past its time is given up. How many it moved. No vendor call."""
    moment = now or datetime.now(UTC)
    moved = 0
    for tenant_id in tenant_ids:
        asked = {"asked": moment + SUBMIT_FENCE - DOUBT_AFTER}
        with tenant_session(tenant_id) as session:
            unclosed = [
                row
                for row in session.execute(text(_UNCLOSED)).all()
                if _due(row, recovery_in(row.block, row.id), moment)
            ]
            doubtful = session.execute(text(_IN_DOUBT), asked).all()
        for row in unclosed:
            moved += _one(tenant_id, row, _resume, moment)
        for row in doubtful:
            moved += _one(tenant_id, row, _give_up_doubt, moment)
    return moved


def _one(tenant_id: UUID, row: Any, act: Any, now: datetime) -> bool:
    """One final in its own transaction: one that breaks never stops the rest."""
    try:
        with tenant_unit_of_work(tenant_id), tenant_session(tenant_id) as session:
            draft = lock_piece(session, row.draft_id)
            return draft is not None and act(session, draft, row.id, now)
    except Exception as exc:
        logger.error(
            "creative.final_recovery.failed job_id=%s error_type=%s", row.id, type(exc).__name__
        )
        return False


def _resume(session: Session, draft: orm.ContentDraft, job_id: UUID, now: datetime) -> bool:
    # read again with the piece locked: a tap, a discard or another worker may have moved it
    row = session.execute(text(f"{_UNCLOSED} AND j.id = :j"), {"j": job_id}).one_or_none()
    if row is None:
        return False
    recovery = recovery_in(row.block, job_id)
    if not _due(row, recovery, now):
        return False
    asset = session.get(orm.ImageAsset, row.asset_id, with_for_update=True, populate_existing=True)
    moved_on = row.ordered_again or not _still_the_pieces(session, draft, asset, row)
    if row.kept and not moved_on:
        if row.pending:
            return False
        _wake(session, row)  # the file is ours: only the piece is left to finish
    elif row.vendor_task_id is None:
        return False  # nothing to ask by and nothing kept
    else:
        session.execute(
            text("""
            UPDATE creative_jobs SET status = 'queued', not_before = :now, finished_at = NULL,
                last_error = NULL WHERE id = :j
        """),
            {"j": job_id, "now": now},
        )
    if row.ordered_again:
        logger.info("creative.final_recovery.superseded job_id=%s", job_id)
        return True  # its block is the newer order's
    asset.params = {
        **dict(asset.params or {}),
        "draft": {
            **dict(draft_state(asset.params) or {}),
            RECOVERY: {
                "job": str(job_id),
                "since": (recovery.since or row.finished_at or now).isoformat(),
                "tries": recovery.tries + 1,
                "closing": moved_on,
                "at": now.isoformat(),
                "missing": sorted(recovery.missing),
            },
        },
    }
    logger.info(
        "creative.final_recovery.resumed job_id=%s try=%s closing=%s",
        job_id,
        recovery.tries + 1,
        moved_on,
    )
    return True


def _still_the_pieces(
    session: Session, draft: orm.ContentDraft, asset: orm.ImageAsset, row: Any
) -> bool:
    """The video ordered is the one the piece shows, so its file can still be delivered."""
    if draft.media_purged_at is not None:
        return False
    if asset.version_id not in (None, draft.active_version_id):
        return False
    return draft.revision == row.revision or order_stands(
        session, draft_id=draft.id, revision=row.revision, asset_id=asset.id, phase=row.phase
    )


def _wake(session: Session, row: Any) -> None:
    session.execute(
        text("""
        UPDATE creative_pipeline_runs SET dirty_version = dirty_version + 1
        WHERE draft_id = :d AND revision = :r AND phase = :p
    """),
        {"d": row.draft_id, "r": row.revision, "p": row.phase},
    )


def _give_up_doubt(session: Session, _draft: orm.ContentDraft, job_id: UUID, now: datetime) -> bool:
    row = session.execute(
        text(f"{_IN_DOUBT} AND j.id = :j"),
        {"j": job_id, "asked": now + SUBMIT_FENCE - DOUBT_AFTER},
    ).one_or_none()
    if row is None:
        return False
    session.execute(
        text("""
        UPDATE creative_pipeline_steps SET error = 'submission_uncertain'
        WHERE job_id = :j AND error = 'submitting' AND result IS NULL
    """),
        {"j": job_id},
    )
    _wake(session, row)
    logger.warning("creative.final_recovery.doubt_given_up job_id=%s", job_id)
    return True


def record_late_id(session: Session, *, job_id: UUID, vendor_task_id: str, now: datetime) -> bool:
    """The vendor's id came after the claim was lost: kept on the final's job, back in the
    queue and never sent again (`submit` refuses it), so the worker asks by it."""
    return (
        session.execute(
            text("""
            UPDATE creative_jobs SET vendor_task_id = :task, submitted_at = :now, not_before = :now
            WHERE id = :j AND kind = 'final' AND status = 'queued' AND vendor_task_id IS NULL
              AND EXISTS (SELECT 1 FROM creative_pipeline_steps s WHERE s.job_id = :j
                          AND s.error IN ('submitting', 'submission_uncertain'))
            RETURNING id
        """),
            {"j": job_id, "task": vendor_task_id, "now": now},
        ).scalar_one_or_none()
        is not None
    )


def close_lost_final(
    *,
    tenant_id: UUID,
    draft_id: UUID,
    job_id: UUID,
    claim_token: int,
    asset_id: UUID,
    brand_id: UUID,
    usage: Sequence[Any],
    only_if_failed: bool = False,
) -> bool:
    """The file will not come: the spend, the failure and the refund, all or nothing. Again
    for the same job it writes nothing new. A video ordered again since, or no longer waiting
    for this attempt, is left as it is: only the spend.

    `only_if_failed` (m-25434896): the caller decided to close ONLY because the video read
    `failed`. When an approval made it wait for this job again meanwhile, nothing at all is
    written and the answer is False: the job is asked again and delivers it."""
    from qualify_api.creative.service import _add_usage  # noqa: PLC0415

    now = datetime.now(UTC)
    with tenant_unit_of_work(tenant_id), tenant_session(tenant_id) as session:
        lock_piece(session, draft_id)
        job = session.execute(
            text("""
            SELECT revision, final_attempt FROM creative_jobs
            WHERE id = :j AND claim_token = :token AND status IN ('claimed', 'submitted')
            FOR UPDATE
        """),
            {"j": job_id, "token": claim_token},
        ).one_or_none()
        if job is None:
            raise ValueError("the final no longer belongs to this claim")
        asset = session.get(orm.ImageAsset, asset_id, with_for_update=True, populate_existing=True)
        block = dict(draft_state(asset.params) or {}) if asset is not None else {}
        if only_if_failed and block.get("status") != DRAFT_FAILED:
            return False
        _add_usage(session, tenant_id, brand_id, draft_id, usage)
        if (
            asset is not None
            and block.get("status") in _WAITING
            and int(block.get("final_attempt") or 0) == job.final_attempt
            and _last_order(session, asset, job_id)
        ):
            block.update({"status": DRAFT_FAILED, "error": FINAL_LOST_TEXT, FINAL_LOST: True})
            asset.params = {**dict(asset.params or {}), "draft": block}
            paid_at = block.get("charge_revision")
            refund_final_in_session(
                session,
                draft_id=draft_id,
                revision=paid_at if isinstance(paid_at, int) else job.revision,
                reason=FINAL_LOST,
                asset_ids=(asset_id,),
                now=now,
            )
        session.execute(
            text("""
            UPDATE creative_pipeline_steps SET error = :lost WHERE job_id = :j AND result IS NULL
        """),
            {"j": job_id, "lost": FINAL_LOST},
        )
    logger.warning("creative.final_recovery.lost job_id=%s", job_id)
    return True


def record_spend(*, tenant_id: UUID, draft_id: UUID, brand_id: UUID, usage: Sequence[Any]) -> None:
    """What the vendor billed for a final given up for doubtful: only its spend."""
    from qualify_api.creative.service import _add_usage  # noqa: PLC0415

    with tenant_session(tenant_id) as session:
        _add_usage(session, tenant_id, brand_id, draft_id, usage)


def seconds_given_back(session: Session, draft_id: UUID, asset_ids: Sequence[UUID]) -> int:
    """The seconds the ledger records as given back for these videos' finals; 0 when one of
    them is not on record, or was charged in videos."""
    total, left = 0, set(asset_ids)
    for charge in session.scalars(
        select(orm.CreationCharge).where(
            orm.CreationCharge.draft_id == draft_id, orm.CreationCharge.status == CHARGED
        )
    ):
        given = left & set(charge.final_refunded_assets or ())
        left -= given
        total += refunded_seconds(charge.video_seconds, charge.videos, len(given))
    return 0 if left else total
