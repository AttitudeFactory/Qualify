"""A video that can never be completed gives back the seconds of all of it (m-25434896).

An approved Clip with AI children, or video by parts, one of whose parts will never have
its final, is closed by the worker: every charge row of the video is given back as
`creations.VIDEO_INCOMPLETE`, so approving it again after a fix charges it once more. The
owner does nothing.

What «never» means is the screen's own rule, read again with the video locked
(`ContentService.clip_final_view` for a Clip, `_dead_parts_final` for a video by parts):
there is no second classification here. A part still on its way is skipped — the next
passes give its seconds back once it ends, well or badly. Parts the owner took out of the
video are not its parts: an AI part by `pieces.unplayed_parts_sql` (through
`_clip_ai_children`), an avatar by `clip_avatar._taken_out`. The vendor spend
(`creative_usage_events`) is never touched.

Locks, all taken without waiting (a busy video is left for the next pass): its calendar
dates, then the video — final runs, final jobs, its row (`NO KEY UPDATE`, as
`failed_final_discard`), its videos — then each part in order, then the charge rows.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Any, NamedTuple
from uuid import UUID

from qualify_shared.db.session import tenant_session, tenant_unit_of_work
from sqlalchemy import text
from sqlalchemy.orm import Session

from qualify_api.creative.clip_final import child_final_state
from qualify_api.creative.creations import (
    CHARGED,
    VIDEO_INCOMPLETE,
    paid_video_row_sql,
    refunded_seconds,
)
from qualify_api.creative.draft_mode import closed_video_text, draft_state
from qualify_api.creative.fsm import APPROVED
from qualify_api.creative.pieces import top_level_piece

logger = logging.getLogger(__name__)

#: A video some part of which may still be settled: paid seconds left in it, and either a
#: part's final not made, a closing already begun (a part that was on its way) or a part's
#: file lost under the final join.
_CANDIDATES_SQL = f"""
SELECT p.id FROM content_drafts p
JOIN content_briefs b ON b.id = p.brief_id AND b.kind IN ('clip', 'shot_video')
WHERE p.status = :approved AND {top_level_piece("p")} AND p.media_purged_at IS NULL
  AND p.id IN (SELECT COALESCE(d.parent_draft_id, d.id) FROM content_drafts d
      JOIN creation_charges c ON c.draft_id = d.id
      WHERE d.part_removed_at IS NULL AND c.status = '{CHARGED}' AND {paid_video_row_sql("c")})
  AND (p.id IN (SELECT d.parent_draft_id FROM content_drafts d
          JOIN image_assets a ON a.draft_id = d.id
          WHERE d.part_removed_at IS NULL AND a.params ? 'draft'
            AND COALESCE(a.params->'draft'->>'status', 'draft')
                NOT IN ('part_final', 'final_ready', 'final'))
    OR p.id IN (SELECT d.parent_draft_id FROM content_drafts d
          JOIN creation_charges c ON c.draft_id = d.id
          WHERE c.final_refund_reason = '{VIDEO_INCOMPLETE}')
    OR p.id IN (SELECT j.draft_id FROM image_assets j
          WHERE j.params->'draft'->>'join_parts_gone' = 'true'
            AND j.params->'draft'->>'status' = 'failed'))
ORDER BY p.id
"""


@dataclass(frozen=True)
class PaidVideo:
    """One draft of the video (the Clip itself or a part) and the charge rows, by
    revision, that pay what it shows."""

    draft_id: UUID
    asset_ids: tuple[UUID, ...]
    rows: tuple[tuple[int, Any], ...]  # (revision, service._VideoRow)
    in_flight: bool


class _Block(NamedTuple):
    """What `clip_avatar._taken_out` reads of an avatar block."""

    id: UUID
    clip_id: UUID


def settle_unfinished(tenants: Iterable[UUID], service: Callable[[], Any] | None = None) -> int:
    """One pass over these businesses: close every video that can no longer be completed.
    How many charge rows were closed. One business or video that fails never stops the
    others."""
    if service is None:
        from qualify_api.creative.composition import (  # noqa: PLC0415
            production_content_service as service,
        )
    closed = 0
    built: Any = None
    for tenant_id in tenants:
        try:
            with tenant_session(tenant_id) as session:
                found = list(session.scalars(text(_CANDIDATES_SQL), {"approved": APPROVED}))
        except Exception:
            logger.exception("creative.unfinishable.read_failed tenant_id=%s", tenant_id)
            continue
        for parent_id in found:
            try:
                built = built or service()
                closed += settle_unfinishable(tenant_id, parent_id, service=built)
            except Exception:
                logger.exception("creative.unfinishable.failed draft_id=%s", parent_id)
    return closed


def settle_unfinishable(tenant_id: UUID, parent_id: UUID, *, service: Any) -> int:
    """Close the video if it can no longer be completed, all in one transaction. How many
    charge rows this call closed: 0 when it can still be completed, when somebody is
    writing it (the next pass looks again) or when it is closed already."""
    from qualify_api.creative.final_orders import _release_expired  # noqa: PLC0415

    if service._creations is None:
        return 0
    with tenant_unit_of_work(tenant_id) as session:
        if not _lock(session, parent_id):
            return 0
        record = service.repository.get_draft(tenant_id=tenant_id, draft_id=parent_id)
        if record is None or record.status != APPROVED or record.parent_draft_id is not None:
            return 0
        if not _is_unfinishable(service, tenant_id, record):
            return 0
        # an expired preview is settled first, as the owner's tap would
        _release_expired(service.repository, tenant_id=tenant_id, draft_id=parent_id)
        closed = 0
        for paid in charged_videos(service, tenant_id, record):
            if paid.in_flight:
                continue  # it gives back its own when it ends, well or badly
            for revision, row in paid.rows:
                if row.reason == VIDEO_INCOMPLETE and len(row.given_back) >= row.videos:
                    continue
                service._creations.refund_final(
                    tenant_id=tenant_id,
                    draft_id=paid.draft_id,
                    revision=revision,
                    reason=VIDEO_INCOMPLETE,
                    asset_ids=paid.asset_ids,
                )
                closed += 1
    if closed:
        logger.info("creative.unfinishable.closed draft_id=%s rows=%s", parent_id, closed)
    return closed


def _is_unfinishable(service: Any, tenant_id: UUID, record: Any) -> bool:
    """The screen's rule: a Clip whose final reads `expired`, a video by parts whose
    screen says it ended. A video with every part made is neither (but for a lost file)."""
    kind = service.repository.brief_kind(tenant_id=tenant_id, brief_id=record.brief_id)
    if kind == "shot_video":
        return service._dead_parts_final(tenant_id, record.id) is not None
    view = service.clip_final_view(tenant_id=tenant_id, clip_id=record.id)
    return view is not None and view.state == "expired"


def charged_videos(service: Any, tenant_id: UUID, record: Any) -> tuple[PaidVideo, ...]:
    """The drafts of the video that hold charge rows, each with the rows of what it shows:
    a video by parts' parts; a Clip, the AI children it plays and its avatar blocks."""
    repo = service.repository
    parts = repo.parts_of(tenant_id=tenant_id, parent_id=record.id)
    if repo.brief_kind(tenant_id=tenant_id, brief_id=record.brief_id) == "shot_video":
        pieces = [(part, True) for part in parts]
    else:
        from qualify_api.creative.clip_avatar import _taken_out  # noqa: PLC0415

        children = [c.record for c in service._clip_ai_children(tenant_id, record)]
        blocks = []
        for part in parts:
            brief = repo.get_brief(tenant_id=tenant_id, brief_id=part.brief_id)
            if brief is not None and brief.media.clip_avatar_block:
                blocks.append(part)
        if blocks:
            with tenant_session(tenant_id) as session:
                out = _taken_out(session, [_Block(b.id, record.id) for b in blocks])
            blocks = [b for b in blocks if b.id not in out]
        pieces = [(record, False)] + [(piece, True) for piece in (*children, *blocks)]
    found: list[PaidVideo] = []
    for draft, is_part in pieces:
        rows = service._video_charges(tenant_id, draft.id)
        if not rows:
            continue
        drafted = service._screen_videos(tenant_id, draft.id) if is_part else ()
        assets = drafted or service._videos_only(tenant_id, draft.id)
        if not assets:
            continue
        marked = {(draft_state(a.params) or {}).get("charge_revision") for a in assets}
        revisions = {r for r in marked if isinstance(r, int)} or {
            service._generation_revision(tenant_id, draft),
            draft.revision,
        }
        paying = tuple(
            (revision, rows[revision])
            for revision in sorted(revisions)
            if revision in rows and rows[revision].status == CHARGED and rows[revision].videos > 0
        )
        if paying:
            found.append(
                PaidVideo(
                    draft_id=draft.id,
                    asset_ids=tuple(a.id for a in assets),
                    rows=paying,
                    in_flight=any(child_final_state(a.params) == "waiting" for a in drafted),
                )
            )
    return tuple(found)


def closed_words(service: Any, tenant_id: UUID, record: Any, cause: str) -> str | None:
    """What the owner of a CLOSED video reads, with the seconds the ledger gave back and
    those still to come; None while it is not closed or no seconds are on record (the
    screen keeps its words)."""
    from qualify_api.creative.final_recovery import seconds_given_back  # noqa: PLC0415

    if service._creations is None:
        return None
    paid = charged_videos(service, tenant_id, record)
    if not any(row.reason == VIDEO_INCOMPLETE for video in paid for _, row in video.rows):
        return None
    given = pending = 0
    with tenant_session(tenant_id) as session:
        for video in paid:
            assets = {asset for _, row in video.rows for asset in row.given_back}
            if assets:
                given += seconds_given_back(session, video.draft_id, tuple(assets))
            if video.in_flight:
                pending += sum(
                    row.video_seconds
                    - refunded_seconds(row.video_seconds, row.videos, len(row.given_back))
                    for _, row in video.rows
                )
    if given <= 0:
        return None
    return closed_video_text(cause, seconds=given, pending=pending)


def _lock(session: Session, parent_id: UUID) -> bool:
    """Every row of the video, in the writers' order, without waiting for any; False when
    one is busy (the caller writes nothing and its transaction lets the others go)."""
    if not _take(
        session,
        "SELECT CAST(id AS text) FROM calendar_events WHERE post_id = :d ORDER BY id",
        parent_id,
    ):
        return False
    parts = session.scalars(
        text("SELECT id FROM content_drafts WHERE parent_draft_id = :d ORDER BY part_index, id"),
        {"d": parent_id},
    ).all()
    for draft_id in (parent_id, *parts):
        for sql, mode in (
            (
                "SELECT phase || '@' || revision FROM creative_pipeline_runs "
                "WHERE draft_id = :d AND phase LIKE 'final:%' ORDER BY revision, phase",
                "UPDATE",
            ),
            (
                "SELECT CAST(id AS text) FROM creative_jobs "
                "WHERE draft_id = :d AND kind = 'final' ORDER BY id",
                "UPDATE",
            ),
            # NO KEY UPDATE: a run opened for the piece (its foreign key) is not held up
            ("SELECT CAST(id AS text) FROM content_drafts WHERE id = :d", "NO KEY UPDATE"),
            (
                "SELECT CAST(id AS text) FROM image_assets WHERE draft_id = :d ORDER BY id",
                "UPDATE",
            ),
        ):
            if not _take(session, sql, draft_id, mode):
                return False
    return all(
        _take(
            session,
            "SELECT CAST(id AS text) FROM creation_charges WHERE draft_id = :d ORDER BY id",
            draft_id,
        )
        for draft_id in (parent_id, *parts)
    )


def _take(session: Session, sql: str, draft_id: UUID, mode: str = "UPDATE") -> bool:
    """Lock the rows of `sql`; False when one of them is another transaction's."""
    params = {"d": draft_id}
    wanted = set(session.scalars(text(sql), params))
    return wanted <= set(session.scalars(text(f"{sql} FOR {mode} SKIP LOCKED"), params))


__all__ = [
    "PaidVideo",
    "charged_videos",
    "closed_words",
    "settle_unfinishable",
    "settle_unfinished",
]
