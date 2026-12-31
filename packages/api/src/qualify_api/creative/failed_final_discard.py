"""m-25406906: the owner throws out an approved piece whose video final failed.

Its own path beside `ContentService.reject`, which asks nothing of the calendar or of a
final on its way: here both are checked again with the piece locked. One rule
(`_discardable`) for the card that offers «Descartar» and for the discard itself.

A piece can go this way when Inicio warns of it (`pieces.final_failed_piece`) and:
- it has no date and never went out: no `calendar_events` `scheduled`, `publishing` (a
  send not confirmed stays there) or `published`. A piece that went out stays `approved`;
- none of its videos, or of its parts', is still unsettled: a final ordered (`rendering`,
  `final_scheduled`, a job queued or taken) or never made or given back (`draft`);
- it is not a video of its own whose final is in doubt («En revisión»): that file may
  still appear. A Clip with AI children in doubt is terminal (m-25406905) and can go.

Discarding charges nothing and creates no job. m-25434896: a video made of parts gives
back the seconds of all of them, once, though a retry was still possible
(`unfinishable.give_back_discarded`, in the same transaction); nothing is left in flight,
since a video with a final on its way cannot go.

The locks are the ones the other writers take: the final runs and jobs before the rows
(`parts.lock_finals`), then the piece's row, which scheduling locks too
(`promote_scheduled_final`). The Clip before its parts, the order of «Intentar de nuevo» and
of approving, so none of them waits for the other (m-25406905).
"""

from __future__ import annotations

import json
import logging
from collections.abc import Sequence
from typing import Any
from uuid import UUID

from qualify_creative.queue_errors import uncertain_error
from qualify_shared.db.session import tenant_session, tenant_unit_of_work
from sqlalchemy import text
from sqlalchemy.orm import Session

from qualify_api.creative import review, unfinishable
from qualify_api.creative.fsm import DraftTrigger, apply_transition
from qualify_api.creative.parts import lock_finals
from qualify_api.creative.pieces import final_failed_piece, unplayed_parts_sql
from qualify_api.creative.service import PostgresContentRepository

logger = logging.getLogger(__name__)

# Nothing names the outer row, so each part runs once however many pieces are asked about
# (`image_assets` has no index on `draft_id`).
#: m-25389196: the parts their Clip no longer plays. One with no final ordered (still at
#: its draft) holds nothing back; a final on its way still does, as any.
_UNPLAYED = unplayed_parts_sql("uc.parent_draft_id = ANY(CAST(:ids AS uuid[]))")

_CANDIDATES_SQL = f"""
SELECT d.id, own.failed
FROM content_drafts d
LEFT JOIN (SELECT f.draft_id, jsonb_agg(f.params->'draft') AS failed FROM image_assets f
    JOIN content_drafts o ON o.id = f.draft_id
    WHERE f.draft_id = ANY(CAST(:ids AS uuid[])) AND f.params->'draft'->>'status' = 'failed'
      AND (f.version_id IS NULL OR f.version_id = o.active_version_id)
    GROUP BY f.draft_id) own ON own.draft_id = d.id
WHERE d.id = ANY(CAST(:ids AS uuid[])) AND {final_failed_piece("d")}
  AND d.id NOT IN (SELECT e.post_id FROM calendar_events e
        WHERE e.post_id = ANY(CAST(:ids AS uuid[]))
          AND e.status IN ('scheduled', 'publishing', 'published'))
  AND d.id NOT IN (SELECT COALESCE(p.parent_draft_id, p.id) FROM image_assets v
        JOIN content_drafts p ON p.id = v.draft_id
        WHERE (p.id = ANY(CAST(:ids AS uuid[]))
            OR p.parent_draft_id = ANY(CAST(:ids AS uuid[])) AND p.part_removed_at IS NULL)
          AND v.params ? 'draft'
          AND NOT (COALESCE(v.params->'draft'->>'status', 'draft') = 'draft'
              AND p.id IN ({_UNPLAYED}))
          AND (v.version_id IS NULL OR v.version_id = p.active_version_id)
          AND COALESCE(v.params->'draft'->>'status', 'draft')
              IN ('draft', 'final_scheduled', 'rendering'))
  AND d.id NOT IN (SELECT COALESCE(p.parent_draft_id, p.id) FROM creative_jobs j
        JOIN content_drafts p ON p.id = j.draft_id
        WHERE (p.id = ANY(CAST(:ids AS uuid[]))
            OR p.parent_draft_id = ANY(CAST(:ids AS uuid[])) AND p.part_removed_at IS NULL)
          AND j.kind = 'final' AND j.status IN ('queued', 'claimed', 'submitted'))
"""


class FailedFinalNotDiscardable(Exception):
    """The piece stopped being one that can be thrown out this way; nothing was written."""


def _discardable(session: Session, draft_ids: Sequence[UUID]) -> frozenset[UUID]:
    rows = session.execute(text(_CANDIDATES_SQL), {"ids": [str(i) for i in draft_ids]}).all()
    return frozenset(
        row.id
        for row in rows
        # the piece's own videos only: a Clip's doubt is on its part, and terminal
        if not any(
            uncertain_error(block.get("failure_reason")) or uncertain_error(block.get("error"))
            for block in row.failed or ()
        )
    )


def failed_final_discardable(*, tenant_id: UUID, draft_ids: Sequence[UUID]) -> frozenset[UUID]:
    """Which of `draft_ids` can be thrown out for their failed final. One query."""
    if not draft_ids:
        return frozenset()
    with tenant_session(tenant_id) as session:
        return _discardable(session, draft_ids)


def discard_failed_final(
    *, tenant_id: UUID, draft_id: UUID, user_id: UUID, reason: str, service: Any = None
) -> unfinishable.DiscardedSeconds:
    """Reject the piece, checking again with it locked that it can still go
    (`FailedFinalNotDiscardable` otherwise, a second tap included). What to say of its
    seconds of video, also kept on the piece to say the same when it is read again."""
    service = service or _service()
    repo = PostgresContentRepository()
    with tenant_unit_of_work(tenant_id) as session:
        parts = session.scalars(
            text("""
            SELECT id FROM content_drafts
            WHERE parent_draft_id = :d AND part_removed_at IS NULL ORDER BY part_index
        """),
            {"d": draft_id},
        ).all()
        for piece in (draft_id, *parts):
            lock_finals(session, piece)
            # NO KEY UPDATE: a run opened for the piece (its foreign key) is not held up
            session.execute(
                text("SELECT id FROM content_drafts WHERE id = :d FOR NO KEY UPDATE"),
                {"d": piece},
            )
            session.execute(
                text("SELECT id FROM image_assets WHERE draft_id = :d ORDER BY id FOR UPDATE"),
                {"d": piece},
            )
        # a new statement: it sees what the writers it waited for committed
        if draft_id not in _discardable(session, (draft_id,)):
            raise FailedFinalNotDiscardable(str(draft_id))
        record = repo.get_draft(tenant_id=tenant_id, draft_id=draft_id)
        assert record is not None  # the rule just read it
        seconds = unfinishable.give_back_discarded(service, tenant_id, record)
        repo.update_status(
            tenant_id=tenant_id,
            draft_id=draft_id,
            new_status=apply_transition(record.status, DraftTrigger.REJECT),
            failure_reason=None,
        )
        # on its videos, with the revision: a restored piece discarded some other way
        # later does not repeat these
        if any(seconds):
            session.execute(
                text("""
                UPDATE image_assets SET params = jsonb_set(
                    coalesce(params, '{}'::jsonb), '{discarded_seconds}', CAST(:said AS jsonb))
                WHERE draft_id = :d
                """),
                {"said": json.dumps([record.revision, *seconds]), "d": draft_id},
            )
    logger.info("draft %s rejected by user %s: %s", draft_id, user_id, reason)
    review.score_rejection(draft_id=draft_id, revision=record.revision, reason=reason)
    return seconds


def discarded_seconds(*, tenant_id: UUID, draft_id: UUID) -> unfinishable.DiscardedSeconds:
    """What a discarded piece read again says: what the discard answered. Reads only."""
    with tenant_session(tenant_id) as session:
        said = session.scalar(
            text("""
            SELECT a.params->'discarded_seconds'
            FROM image_assets a JOIN content_drafts d ON d.id = a.draft_id
            WHERE d.id = :d AND a.params->'discarded_seconds'->0 = to_jsonb(d.revision)
            LIMIT 1
            """),
            {"d": draft_id},
        )
    return unfinishable.DiscardedSeconds(*said[1:]) if said else unfinishable.DiscardedSeconds()


def made_of_parts(*, tenant_id: UUID, draft_ids: Sequence[UUID]) -> frozenset[UUID]:
    """Which of `draft_ids` are videos made of parts (a Clip's, or a video by parts'):
    discarding one gives back the seconds of all of them."""
    if not draft_ids:
        return frozenset()
    with tenant_session(tenant_id) as session:
        return frozenset(
            session.scalars(
                text("""
                SELECT DISTINCT parent_draft_id FROM content_drafts
                WHERE parent_draft_id = ANY(CAST(:ids AS uuid[])) AND part_removed_at IS NULL
                """),
                {"ids": [str(i) for i in draft_ids]},
            )
        )


def _service() -> Any:
    from qualify_api.creative.composition import production_content_service  # noqa: PLC0415

    return production_content_service()


__all__ = [
    "FailedFinalNotDiscardable",
    "discard_failed_final",
    "discarded_seconds",
    "made_of_parts",
    "failed_final_discardable",
]
