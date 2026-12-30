"""Videos by parts left in `join_final_pending` with nothing to move them (m-25434911).

The final join runs only when something dirties the parent's `join_final` run. A video
whose parts are all made and whose run is done would wait forever, so the worker calls
`reopen_idle_joins` from time to time: the run is opened again, at most `MAX_REOPENS`
times, and then the join row fails so the owner has a way out. A part still on its way is
left alone, and a run with work pending is never touched, so calling it twice changes
nothing. No charge, no refund, no vendor call.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Iterable
from uuid import UUID

from qualify_shared.db.session import tenant_session, tenant_unit_of_work
from sqlalchemy import text
from sqlalchemy.orm import Session

from qualify_api.creative.draft_mode import DRAFT_FAILED
from qualify_api.creative.fsm import APPROVED
from qualify_api.creative.part_final import (
    JOIN_FINAL_FAILED_TEXT,
    JOIN_FINAL_PENDING,
    JOIN_FINAL_PHASE,
    parts_done,
)
from qualify_api.creative.part_join import FINISH_JOIN, DbPartJoins
from qualify_api.creative.parts import open_parent_join_final
from qualify_api.creative.pieces import TOP_LEVEL_PIECE, top_level_piece

logger = logging.getLogger(__name__)

#: How many times a video's idle final join is opened again before its row fails.
MAX_REOPENS = 3


def reopen_idle_joins(tenants: Iterable[UUID]) -> int:
    """Look at these businesses' approved videos by parts and reopen the idle final joins
    (or fail the ones reopened `MAX_REOPENS` times). How many were reopened. One business
    or video that fails never stops the others."""
    reopened = 0
    for tenant_id in tenants:
        try:
            pending = _pending(tenant_id)
        except Exception:
            logger.exception("creative.idle_joins.read_failed tenant_id=%s", tenant_id)
            continue
        for parent_id in pending:
            try:
                reopened += _reopen(tenant_id, parent_id)
            except Exception:
                logger.exception("creative.idle_joins.reopen_failed draft_id=%s", parent_id)
    return reopened


def _pending(tenant_id: UUID) -> list[UUID]:
    """The approved videos by parts whose active version's join row is still pending."""
    with tenant_session(tenant_id) as session:
        return list(
            session.scalars(
                text(f"""
                SELECT p.id FROM content_drafts p
                JOIN content_briefs b ON b.id = p.brief_id AND b.kind = 'shot_video'
                JOIN image_assets a ON a.draft_id = p.id
                    AND a.version_id IS NOT DISTINCT FROM p.active_version_id
                WHERE p.status = :approved AND {top_level_piece("p")}
                  AND p.media_purged_at IS NULL
                  AND a.params->'draft'->>'finish' = :finish
                  AND a.params->'draft'->>'status' = :pending
                ORDER BY p.id
            """),
                {"approved": APPROVED, "finish": FINISH_JOIN, "pending": JOIN_FINAL_PENDING},
            )
        )


def _run_has_work(session: Session, parent_id: UUID) -> bool:
    """Lock the parent's `join_final` run at its revision (when there is one); whether it
    still has work a worker will take."""
    run = session.execute(
        text("""
        SELECT r.dirty_version > r.prepared_version AS waiting
        FROM creative_pipeline_runs r JOIN content_drafts p
          ON p.tenant_id = r.tenant_id AND p.id = r.draft_id AND p.revision = r.revision
        WHERE r.draft_id = :p AND r.phase = :phase FOR UPDATE OF r
    """),
        {"p": parent_id, "phase": JOIN_FINAL_PHASE},
    ).scalar()
    return bool(run)


def _reopen(tenant_id: UUID, parent_id: UUID) -> int:
    snapshot = DbPartJoins().read(tenant_id=tenant_id, parent_id=parent_id)
    if snapshot is None or not parts_done(snapshot):
        return 0  # a part on its way reopens the join itself when it ends
    with tenant_unit_of_work(tenant_id) as session:
        # the locks in `save_final`'s order: run, parent, join row. A tap on «Intentar de
        # nuevo» takes the parent first: a busy parent is skipped, never waited for
        if _run_has_work(session, parent_id):
            return 0
        parent = session.execute(
            text(f"""
            SELECT status, active_version_id FROM content_drafts
            WHERE id = :p AND {TOP_LEVEL_PIECE} FOR UPDATE SKIP LOCKED
        """),
            {"p": parent_id},
        ).first()
        if parent is None or parent.status != APPROVED:
            return 0
        row = session.execute(
            text("""
            SELECT id, params->'draft' AS block FROM image_assets
            WHERE draft_id = :p AND params->'draft'->>'finish' = :finish
              AND version_id IS NOT DISTINCT FROM :v
            ORDER BY updated_at DESC LIMIT 1 FOR UPDATE
        """),
            {"p": parent_id, "finish": FINISH_JOIN, "v": parent.active_version_id},
        ).first()
        block = dict(row.block or {}) if row is not None else {}
        # read again under the parent's lock: it may have been opened meanwhile
        if block.get("status") != JOIN_FINAL_PENDING or _run_has_work(session, parent_id):
            return 0
        tries = int(block.get("join_reopens") or 0)
        if tries >= MAX_REOPENS:
            logger.error("creative.idle_joins.gave_up draft_id=%s", parent_id)
            changes = {"status": DRAFT_FAILED, "error": JOIN_FINAL_FAILED_TEXT}
            _merge(session, row.id, changes)
            return 0
        logger.warning("creative.idle_joins.reopened draft_id=%s try=%s", parent_id, tries + 1)
        _merge(session, row.id, {"join_reopens": tries + 1})
        open_parent_join_final(session, parent_id)
    return 1


def _merge(session: Session, asset_id: UUID, changes: dict[str, object]) -> None:
    """Merge `changes` into the draft block of the (locked) join row."""
    session.execute(
        text("""
        UPDATE image_assets SET params = jsonb_set(params, '{draft}',
                (params->'draft') || CAST(:changes AS jsonb)), updated_at = now()
        WHERE id = :id
    """),
        {"id": asset_id, "changes": json.dumps(changes)},
    )


__all__ = ["MAX_REOPENS", "reopen_idle_joins"]
