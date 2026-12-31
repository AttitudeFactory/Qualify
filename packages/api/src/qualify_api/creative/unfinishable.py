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

Locks, taken only for a video that is dead, and without waiting (a busy video is left for
the next pass; the exception is settling an expired part, which waits): its calendar
dates, then the video — final runs, final jobs, its row (`FOR UPDATE`: the screen's reads
take it that way, so nothing is upgraded later), its videos — then each part in order
(their rows `NO KEY UPDATE`), then the charge rows.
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

#: At most this many videos of a business are looked at in one pass, taking turns.
_CAP = 20
#: Key on the video's own file: the state at which it was found with nothing left to do.
_SETTLED = "unfinishable_settled"

#: The approved videos with a paid row and what their state is, as a signature of their
#: drafts, charge rows and files. `image_assets` has no index on `draft_id`: read once.
_STATE_SQL = f"""
WITH videos AS (
  SELECT p.id FROM content_drafts p
  JOIN content_briefs b ON b.id = p.brief_id AND b.kind IN ('clip', 'shot_video')
  WHERE p.status = :approved AND {top_level_piece("p")} AND p.media_purged_at IS NULL
    AND (CAST(:only AS uuid) IS NULL OR p.id = CAST(:only AS uuid))
), drafts AS (
  SELECT v.id AS video, d.id, d.revision, d.active_version_id
  FROM videos v JOIN content_drafts d ON d.id = v.id
  UNION ALL
  SELECT v.id, d.id, d.revision, d.active_version_id
  FROM videos v JOIN content_drafts d ON d.parent_draft_id = v.id AND d.part_removed_at IS NULL
), charges AS (
  SELECT x.video, c.id, c.status, c.videos, c.final_refund_reason AS reason,
         CAST(c.final_refunded_assets AS text) AS given,
         c.status = '{CHARGED}' AND {paid_video_row_sql("c")} AS pays
  FROM drafts x JOIN creation_charges c ON c.draft_id = x.id AND c.videos > 0
), paid AS (
  SELECT DISTINCT video FROM charges WHERE pays
), files AS MATERIALIZED (
  SELECT x.video, a.id, a.draft_id, a.params
  FROM drafts x JOIN paid ON paid.video = x.video JOIN image_assets a ON a.draft_id = x.id
), state AS (
  SELECT p.video AS id, md5(concat_ws('|',
    (SELECT string_agg(concat_ws(':', x.id, x.revision, x.active_version_id), ',' ORDER BY x.id)
       FROM drafts x WHERE x.video = p.video),
    (SELECT string_agg(concat_ws(':', c.id, c.status, c.videos, c.reason, c.given), ','
                       ORDER BY c.id) FROM charges c WHERE c.video = p.video),
    (SELECT string_agg(concat_ws(':', f.id, f.params->'draft'->>'status'), ',' ORDER BY f.id)
       FROM files f WHERE f.video = p.video))) AS signature
  FROM paid p
)
"""

#: A video some part of which may still be settled: a part's final not made, a closing
#: already begun (a part that was on its way) or a part's file lost under the final join;
#: never one already found with nothing left to do in this same state.
_CANDIDATES_SQL = f"""{_STATE_SQL}
SELECT s.id FROM state s
WHERE (CAST(:after AS uuid) IS NULL OR s.id > CAST(:after AS uuid))
  AND NOT EXISTS (SELECT 1 FROM files f WHERE f.video = s.id AND f.draft_id = s.id
      AND f.params->>'{_SETTLED}' = s.signature)
  AND (EXISTS (SELECT 1 FROM files f WHERE f.video = s.id AND f.draft_id <> s.id
          AND f.params ? 'draft'
          AND COALESCE(f.params->'draft'->>'status', 'draft')
              NOT IN ('part_final', 'final_ready', 'final'))
    OR EXISTS (SELECT 1 FROM charges c WHERE c.video = s.id AND c.reason = '{VIDEO_INCOMPLETE}')
    OR EXISTS (SELECT 1 FROM files f WHERE f.video = s.id AND f.draft_id = s.id
          AND f.params->'draft'->>'join_parts_gone' = 'true'
          AND f.params->'draft'->>'status' = 'failed'))
ORDER BY s.id LIMIT :cap
"""

#: Per business, the last video a pass looked at (this process's turn).
_turn: dict[UUID, UUID] = {}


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
    """One pass over these businesses: close every video that can no longer be completed,
    `_CAP` of each at most. How many charge rows were closed. One business or video that
    fails never stops the others."""
    if service is None:
        from qualify_api.creative.composition import (  # noqa: PLC0415
            production_content_service as service,
        )
    closed = 0
    built: Any = None
    for tenant_id in tenants:
        try:
            found = _next_videos(tenant_id)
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


def _next_videos(tenant_id: UUID) -> list[UUID]:
    """The next `_CAP` candidates after the last one looked at, wrapping around, so that
    none is left without a turn."""
    after = _turn.get(tenant_id)
    found = _candidates(tenant_id, after, _CAP)
    if after is not None and len(found) < _CAP:
        found += [v for v in _candidates(tenant_id, None, _CAP - len(found)) if v <= after]
    if found:
        _turn[tenant_id] = found[-1]
    return found


def _candidates(tenant_id: UUID, after: UUID | None, cap: int) -> list[UUID]:
    with tenant_session(tenant_id) as session:
        return list(
            session.scalars(
                text(_CANDIDATES_SQL),
                {"approved": APPROVED, "only": None, "after": after, "cap": cap},
            )
        )


def settle_unfinishable(tenant_id: UUID, parent_id: UUID, *, service: Any) -> int:
    """Close the video if it can no longer be completed, all in one transaction. How many
    charge rows this call closed: 0 when it can still be completed, when somebody is
    writing it (the next pass looks again) or when it is closed already."""
    from qualify_api.creative.final_orders import _release_expired  # noqa: PLC0415

    if service._creations is None:
        return 0
    # first holding nothing: a video that can still be completed is never held. The screen's
    # reads lock the video's row for a moment, so one being written is left before them
    if _being_written(tenant_id, parent_id):
        return 0
    record = _approved_video(service, tenant_id, parent_id)
    if record is None or not _dead(service, tenant_id, record)[0]:
        return 0
    closed = 0
    with tenant_unit_of_work(tenant_id) as session:
        if not _lock(session, parent_id):
            return 0
        record = _approved_video(service, tenant_id, parent_id)
        if record is None:
            return 0
        dead, cause = _dead(service, tenant_id, record)
        if not dead:
            return 0
        if cause is None:
            # an expired preview is still to be settled, as the owner's tap would. This
            # one does wait for locks
            _release_expired(service.repository, tenant_id=tenant_id, draft_id=parent_id)
            dead, cause = _dead(service, tenant_id, record)
            if cause is None:
                return 0  # it was left: in doubt, taken or sent
        _cancel_unsent(service, session, tenant_id, record)
        paid_videos = charged_videos(service, tenant_id, record)
        closed = _give_back(service, tenant_id, paid_videos)
        if not any(paid.in_flight for paid in paid_videos):
            _mark_settled(session, parent_id)
    if closed:
        logger.info("creative.unfinishable.closed draft_id=%s rows=%s", parent_id, closed)
    return closed


def _cancel_unsent(service: Any, session: Session, tenant_id: UUID, record: Any) -> None:
    """Nothing more of a video that will never be completed is asked of the vendor: the
    queued finals of the drafts whose seconds are about to go back are cancelled. One
    already sent, or in doubt, is left and gives its own back when it ends."""
    from qualify_api.creative.parts import cancel_unsent_finals  # noqa: PLC0415

    for paid in charged_videos(service, tenant_id, record):
        cancel_unsent_finals(session, paid.draft_id)


def _give_back(service: Any, tenant_id: UUID, paid_videos: Iterable[PaidVideo]) -> int:
    """Give back every charge row of these videos that is not closed yet; how many."""
    closed = 0
    for paid in paid_videos:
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
    return closed


class DiscardedSeconds(NamedTuple):
    """What a discard says about the video's seconds: those it gave back itself, or —
    when it gave none and every second charged had already come back — those."""

    now: int = 0
    earlier: int = 0


def give_back_discarded(service: Any, tenant_id: UUID, record: Any) -> DiscardedSeconds:
    """For the discard of a video whose final failed, in its transaction and with the
    video locked: one made of parts gives back the seconds of all of them, as closing it
    would, though a retry was still possible."""
    if service._creations is None:
        return DiscardedSeconds()
    parts = service.repository.parts_of(tenant_id=tenant_id, parent_id=record.id)
    if not any(service._video_charges(tenant_id, d.id) for d in (record, *parts)):
        return DiscardedSeconds()  # nothing was ever charged for it
    paid = charged_videos(service, tenant_id, record)
    before = _seconds_back(tenant_id, paid)
    if parts:
        _give_back(service, tenant_id, paid)
    paid = charged_videos(service, tenant_id, record)
    now = _seconds_back(tenant_id, paid) - before
    if now > 0 or any(
        refunded_seconds(row.video_seconds, row.videos, len(row.given_back)) < row.video_seconds
        for video in paid
        for _, row in video.rows
    ):
        return DiscardedSeconds(now=now)
    return DiscardedSeconds(earlier=before)


def closed_seconds(service: Any, tenant_id: UUID, record: Any) -> tuple[int, int] | None:
    """(seconds given back, seconds still to come) of a CLOSED video; None otherwise."""
    if service._creations is None:
        return None
    paid = charged_videos(service, tenant_id, record)
    if not any(row.reason == VIDEO_INCOMPLETE for video in paid for _, row in video.rows):
        return None
    pending = sum(
        row.video_seconds - refunded_seconds(row.video_seconds, row.videos, len(row.given_back))
        for video in paid
        if video.in_flight
        for _, row in video.rows
    )
    return _seconds_back(tenant_id, paid), pending


def _seconds_back(tenant_id: UUID, paid: Iterable[PaidVideo]) -> int:
    """The ledger's sum of the seconds given back on these videos' rows."""
    from qualify_api.creative.final_recovery import seconds_given_back  # noqa: PLC0415

    given = 0
    with tenant_session(tenant_id) as session:
        for video in paid:
            assets = {asset for _, row in video.rows for asset in row.given_back}
            if assets:
                given += seconds_given_back(session, video.draft_id, tuple(assets))
    return given


def _being_written(tenant_id: UUID, parent_id: UUID) -> bool:
    with tenant_session(tenant_id) as session:
        free = session.scalar(
            text("SELECT 1 FROM content_drafts WHERE id = :d FOR UPDATE SKIP LOCKED"),
            {"d": parent_id},
        )
    return free is None


def _approved_video(service: Any, tenant_id: UUID, parent_id: UUID) -> Any:
    record = service.repository.get_draft(tenant_id=tenant_id, draft_id=parent_id)
    if record is None or record.status != APPROVED or record.parent_draft_id is not None:
        return None
    return record


def _dead(service: Any, tenant_id: UUID, record: Any) -> tuple[bool, str | None]:
    """The screen's rule, as (can never be completed, why): a Clip whose final reads
    `expired`, a video by parts whose screen says it ended. Why is None while an expired
    part is still to be settled. A video with every part made is neither (but for a lost
    file)."""
    kind = service.repository.brief_kind(tenant_id=tenant_id, brief_id=record.brief_id)
    if kind == "shot_video":
        ended = service._dead_parts_final(tenant_id, record.id)
        return (False, None) if ended is None else (True, ended[0])
    view = service.clip_final_view(tenant_id=tenant_id, clip_id=record.id)
    if view is None or view.state != "expired":
        return False, None
    return True, view.cause


def _mark_settled(session: Session, parent_id: UUID) -> None:
    """Nothing is left to give back in this state: not looked at again until a draft, a
    charge row or a file of the video changes."""
    signature = session.scalar(
        text(f"{_STATE_SQL} SELECT signature FROM state"),
        {"approved": APPROVED, "only": parent_id},
    )
    if signature is None:
        return
    session.execute(
        text("""
        UPDATE image_assets SET params = jsonb_set(params, CAST(:path AS text[]),
            to_jsonb(CAST(:signature AS text)))
        WHERE draft_id = :d AND media_type = 'video'
    """),
        {"path": f"{{{_SETTLED}}}", "signature": signature, "d": parent_id},
    )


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
    seconds = closed_seconds(service, tenant_id, record)
    if seconds is None or seconds[0] <= 0:
        return None
    given, pending = seconds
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
            (
                "SELECT CAST(id AS text) FROM content_drafts WHERE id = :d",
                # the video's own row: `get_draft` reads it `FOR UPDATE` right after; a part's
                # does not hold up a run opened for it (its foreign key)
                "UPDATE" if draft_id == parent_id else "NO KEY UPDATE",
            ),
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
    "closed_seconds",
    "closed_words",
    "DiscardedSeconds",
    "give_back_discarded",
    "settle_unfinishable",
    "settle_unfinished",
]
