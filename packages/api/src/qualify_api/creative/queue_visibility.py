"""Tenant-scoped queue facts and atomic pre-submit cancellation (m-24852170).

The UI reads only its own jobs. Shared load estimates come from anonymous Redis
aggregates; cross-tenant queue reads remain in the worker, never in a request.

One rule (`_cancel_scope`) for the screen and the action says what a cancel does. A piece
with a version a failure would keep goes back to it (m-25406928). A Clip with AI parts
(m-25400724) is cancelled with its parts, which are child drafts with jobs, turns and charges
of their own, all or nothing.

Lock order of the action: preparation runs (the Clip's and its parts'), the Clip's row, its
parts' rows, their jobs, then the charges. Every lock asked for before the charges is
`NOWAIT`, so whoever holds one of them first (the worker's claim or pass, `_remake`,
`_touch_clip`, «Quitar», «Aprobar») makes this a safe refusal, never a deadlock. Two writes can
wait while those locks are held: the charge rows of the refund, whose holders already hold the
draft's row (taken here) or hold nothing else, and the runs of the loose «Sigue a la anterior»
tries that `release_followers_of_clip_parts` wakes (no `NOWAIT`: it waits for whoever writes
them).
"""

from __future__ import annotations

import json
import logging
import math
import os
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from qualify_creative.enums import ContentKind
from qualify_creative.queue_errors import CANCELLED_TEXT
from qualify_shared.db.session import tenant_unit_of_work
from sqlalchemy import select, text
from sqlalchemy.exc import OperationalError

from qualify_api.creative.creations import (
    PostgresCreationsLedger,
    refund_final_in_session,
    refund_in_session,
)
from qualify_api.creative.fsm import (
    DRAFTING,
    FAILED,
    GENERATED,
    DraftTrigger,
    apply_transition,
)
from qualify_api.creative.models import ContentBrief, ContentDraft, ImageAsset, PieceVersion
from qualify_api.creative.part_waiting import asked_sql

logger = logging.getLogger(__name__)
CANCEL_NOT_AVAILABLE = "Tu video ya se está preparando. Ya no se puede cancelar."
LOAD_KEY = "qualify:creative-queue:public-load:v1"
LOAD_TTL = 180


class QueueCancellationUnavailable(ValueError):
    """The piece is absent or work already started; no mutation/refund happened."""


@dataclass(frozen=True)
class QueueStatus:
    queued: bool = False
    can_cancel: bool = False
    cancelled: bool = False
    estimated_minutes: int | None = None
    #: A change was cancelled and the piece kept the version it had.
    kept_previous: bool = False
    #: The vistas previas that cancel really gave back; None when not read from the rows.
    refunded_previews: int | None = None
    #: The creations that cancel gave back to a piece that kept its version.
    refunded_creations: int = 0
    #: With `cancels_change` or `kept_previous`: whether the piece is a video.
    video: bool = True
    #: Before cancelling: it goes back to the version it had (`_cancel_scope`).
    cancels_change: bool = False
    #: Before cancelling: the first creation of a video.
    first_video: bool = False
    #: With `cancels_change` or `kept_previous`: the version it goes back to was approved
    #: when the new one was asked, and has to be approved again.
    was_approved: bool = False


_VIDEO_KINDS = frozenset({"clip", "avatar_video", "animated_avatar_video", "shot_video"})


def estimate_minutes(jobs_ahead: int, free_slots: int, mean_seconds: float) -> int | None:
    """Round an estimate to whole minutes; unknown or unavailable capacity is not a promise."""
    if jobs_ahead < 0 or free_slots <= 0 or not math.isfinite(mean_seconds) or mean_seconds <= 0:
        return None
    seconds = jobs_ahead * mean_seconds / free_slots
    if seconds < 60:
        return 0
    return max(1, math.floor(seconds / 60 + 0.5))


def _load() -> Mapping[str, Any]:
    try:
        import redis  # noqa: PLC0415

        client = redis.Redis.from_url(
            os.environ.get("QUALIFY_REDIS_URL", "redis://localhost:6379/0"),
            decode_responses=True,
            socket_connect_timeout=0.25,
            socket_timeout=0.25,
        )
        try:
            raw = client.get(LOAD_KEY)
        finally:
            client.close()
        value = json.loads(raw) if raw else {}
        return value if isinstance(value, dict) else {}
    except Exception:
        # Loss of an estimate never prevents generation or cancellation.
        return {}


def _jobs(session: Any, draft: ContentDraft, *, lock: bool = False) -> list[Any]:
    clause = "FOR UPDATE NOWAIT" if lock else ""
    return list(
        session.execute(
            text(f"""
        SELECT id, kind, status, vendor_task_id, vendor_model, lane, priority, queued_at, not_before
        FROM creative_jobs j WHERE draft_id=:draft AND revision=:revision
          AND (kind<>'final' OR final_attempt=(SELECT max(current.final_attempt)
              FROM creative_jobs current WHERE current.draft_id=j.draft_id
                AND current.revision=j.revision AND current.position=j.position
                AND current.kind='final'))
          AND ((:generation AND kind <> 'final') OR (NOT :generation AND kind='final'))
        ORDER BY id {clause}
    """),
            {
                "draft": draft.id,
                "revision": draft.revision,
                "generation": draft.status == DRAFTING or draft.failure_reason == "cancelled",
            },
        ).mappings()
    )


def sent_step_sql(run: str) -> str:
    """Whether the vendor has, or may have, been asked by a step of `run` (the alias of a
    `creative_pipeline_runs` row): asked now, or a submission nobody knows the end of. Such a
    job can be back in the queue with no vendor task: it still is not one to take back."""
    return f"""EXISTS (
                  SELECT 1 FROM creative_pipeline_steps s
                  WHERE s.tenant_id={run}.tenant_id AND s.draft_id={run}.draft_id
                    AND s.revision={run}.revision AND s.phase={run}.phase
                    AND s.error IN ('in_flight', 'submitting', 'submission_uncertain', 'uncertain')
              )"""


def _preparing(session: Any, draft: ContentDraft, jobs: list[Any], now: datetime) -> bool:
    if not jobs:
        return False
    return bool(
        session.execute(
            text(f"""
        SELECT EXISTS (
            SELECT 1 FROM creative_pipeline_runs r
            WHERE r.draft_id=:draft AND r.revision=:revision
              AND ((:generation AND r.phase='generation')
                   OR (NOT :generation AND EXISTS (SELECT 1 FROM image_assets a
                       WHERE a.draft_id=r.draft_id AND r.phase='final:' || a.id::text ||
                       CASE WHEN coalesce((a.params->'draft'->>'final_attempt')::int,0)=0
                       THEN '' ELSE '@' || (a.params->'draft'->>'final_attempt') END)))
              AND (r.lease_until > :now OR {sent_step_sql("r")})
        )
    """),
            {
                "draft": draft.id,
                "revision": draft.revision,
                "now": now,
                "generation": draft.status == DRAFTING or draft.failure_reason == "cancelled",
            },
        ).scalar_one()
    )


@dataclass(frozen=True)
class _Scope:
    """What a cancel does beyond the piece's own jobs."""

    #: It has a version to go back to; otherwise it fails as a whole.
    made: bool
    #: The child drafts of a Clip cancelled with it: the parts the change in the queue made
    #: (every one of them on a first creation), and the avatar blocks taken out before the
    #: provider was asked for them (m-25420979).
    parts: tuple[UUID, ...] = ()


def _is_clip(session: Any, draft_id: UUID) -> bool:
    return bool(
        session.execute(
            text("""
        SELECT b.kind = 'clip' FROM content_drafts d
        JOIN content_briefs b ON b.id = d.brief_id WHERE d.id = :d
    """),
            {"d": draft_id},
        ).scalar()
    )


def _own_version(session: Any, draft: ContentDraft) -> _Scope | None:
    """A new version, in the queue, of a piece on its own that had a good one: it goes back
    to it, by the rule a failed generation keeps it (`keeps_previous_version`). None for a
    first creation, a part or a loose try."""
    if draft.status != DRAFTING or draft.parent_draft_id is not None or draft.try_key is not None:
        return None
    if draft.media_purged_at is not None:
        return None  # its files are gone: there is nothing to go back to
    from qualify_api.creative.service import (  # noqa: PLC0415
        PostgresContentRepository,
        keeps_previous_version,
    )

    kept = keeps_previous_version(
        PostgresContentRepository(),
        tenant_id=draft.tenant_id,
        draft=draft,
        kind=ContentKind(session.get(ContentBrief, draft.brief_id).kind),
    )
    return _Scope(made=True) if kept else None


def _cancel_scope(session: Any, draft: ContentDraft, now: datetime) -> tuple[bool, _Scope | None]:
    """The one rule of «Cancelar», beyond the piece's own jobs: (allowed, what it does).
    `(True, None)`: the piece fails as a whole (or it is a 1080p final). A child of a Clip is
    cancelled from the Clip; a Clip waiting for avatars or character scenes is not
    cancellable; a Clip with AI parts is only while neither it nor any part the change made
    was asked of a provider. A first creation with an avatar made or being paid, removed
    ones included, is not cancellable (m-25420979): each took a vista previa."""
    if draft.parent_draft_id is not None:
        return (not _is_clip(session, draft.parent_draft_id), None)
    if draft.status != DRAFTING or not _is_clip(session, draft.id):
        return (True, _own_version(session, draft))
    plan = session.execute(
        text("SELECT media->'clip_avatar_plan' FROM content_briefs WHERE id = :b"),
        {"b": draft.brief_id},
    ).scalar()
    # «of this change»: charged in the same write as the Clip's revision, or after it (a
    # part asked again while the Clip waits). The reused ones were charged before.
    children = session.execute(
        text(f"""
        SELECT c.id, c.status, c.part_removed_at IS NOT NULL AS removed,
               COALESCE(jsonb_typeof(b.media->'part') = 'object', false) AS is_part,
               COALESCE((b.media->>'clip_avatar_block')::boolean, false) AS is_avatar,
               {asked_sql("c")} AS asked,
               EXISTS (SELECT 1 FROM creative_pipeline_runs r
                   WHERE r.draft_id = c.id AND r.revision = c.revision
                     AND r.phase = 'generation'
                     AND (r.lease_until > :now OR {sent_step_sql("r")})) AS preparing,
               EXISTS (SELECT 1 FROM creation_charges own
                   JOIN creation_charges clip
                     ON clip.draft_id = :d AND clip.revision = :revision
                   WHERE own.draft_id = c.id AND own.revision = c.revision
                     AND own.charged_at >= clip.charged_at) AS changed,
               EXISTS (SELECT 1 FROM creation_charges k
                   WHERE k.draft_id = c.id AND k.status = 'charged' AND k.previews > 0
                     AND k.revision <> c.revision) AS kept_earlier,
               EXISTS (SELECT 1 FROM creation_charges k
                   WHERE k.draft_id = c.id AND k.status = 'charged' AND k.previews > 0
                     AND k.revision = c.revision) AS kept_current
        FROM content_drafts c JOIN content_briefs b ON b.id = c.brief_id
        WHERE c.parent_draft_id = :d ORDER BY c.id
    """),
        {"d": draft.id, "revision": draft.revision, "now": now},
    ).all()
    live = [c for c in children if not c.removed]
    blocks = [c for c in live if not c.is_part]
    if plan or any(c.status in (DRAFTING, FAILED) for c in blocks):
        return (False, None)
    made = draft.active_version_id is not None
    # m-25420979: an avatar taken out before the provider was asked for it (its kind was
    # switched off) goes with the Clip and gets its vista previa back; any other one that
    # did not fail was made or is being paid. A vista previa still charged on any attempt
    # says the same: a delivered one that the Clip refused stays spent
    unsent = [
        c
        for c in children
        if c.is_avatar and c.removed and c.status == DRAFTING and not (c.asked or c.preparing)
    ]
    if not made and any(
        c.is_avatar
        and (c.kept_earlier or (c not in unsent and (c.status != FAILED or c.kept_current)))
        for c in children
    ):
        return (False, None)
    unsent_ids = () if made else tuple(c.id for c in unsent)
    if not any(c.is_part for c in children):
        if unsent_ids:
            return (True, _Scope(False, unsent_ids))
        return (True, _own_version(session, draft))
    parts = [c for c in live if c.is_part and (not made or c.status == DRAFTING or c.changed)]
    asked_clip = session.execute(
        text(f"SELECT {asked_sql('d')} FROM content_drafts d WHERE d.id = :d"), {"d": draft.id}
    ).scalar_one()
    if (
        asked_clip
        # a first creation with a scene or an avatar already made was asked for it
        or (not made and blocks)
        or any(c.status != DRAFTING or c.asked or c.preparing for c in parts)
    ):
        return (False, None)
    return (True, _Scope(made, (*(c.id for c in parts), *unsent_ids)))


@dataclass(frozen=True)
class _Cancelled:
    """What a cancel of the current revision left, read from the rows."""

    kept: bool
    previews: int
    creations: int


def _asked_over_an_approval(draft: ContentDraft) -> bool:
    """The revision being cancelled (or cancelled) was asked over an approved piece:
    approving pins `approved_revision`, and another version is the next one. It stays in the
    row, so it reads the same after a reload."""
    return draft.approved_revision == draft.revision - 1


def _cancelled(session: Any, draft: ContentDraft) -> _Cancelled | None:
    """For a cancelled revision that kept the piece's version, or of a Clip with AI parts
    or avatars: what was given back. None for anything else. Read from the rows, so the screen
    says the same after a reload."""
    kept = draft.status == GENERATED and draft.failure_reason is None
    failed = draft.status == FAILED and draft.failure_reason == "cancelled"
    if not (kept or failed) or draft.parent_draft_id is not None:
        return None
    row = session.execute(
        text("""
        WITH given AS (
            SELECT c.previews, c.weight FROM creation_charges c
            WHERE c.refund_reason = 'queue_cancelled'
              AND c.refunded_at = (SELECT own.refunded_at FROM creation_charges own
                  WHERE own.draft_id = :d AND own.revision = :r
                    AND own.refund_reason = 'queue_cancelled')
              AND c.draft_id IN (SELECT id FROM content_drafts
                  WHERE id = :d OR parent_draft_id = :d)
        )
        SELECT EXISTS (SELECT 1 FROM content_drafts c JOIN content_briefs b ON b.id = c.brief_id
                   WHERE c.parent_draft_id = :d
                     AND (jsonb_typeof(b.media->'part') = 'object'
                       OR COALESCE((b.media->>'clip_avatar_block')::boolean, false))
                   ) AS has_parts,
               (SELECT bool_and(j.status = 'cancelled') FROM creative_jobs j
                   WHERE j.draft_id = :d AND j.revision = :r AND j.kind <> 'final') AS jobs,
               (SELECT COALESCE(sum(previews), 0) FROM given) AS previews,
               (SELECT COALESCE(sum(weight), 0) FROM given) AS creations,
               EXISTS (SELECT 1 FROM image_assets a
                   WHERE a.draft_id = :d AND a.media_type = 'image'
                     AND a.updated_at > (SELECT max(j.finished_at) FROM creative_jobs j
                         WHERE j.draft_id = :d AND j.revision = :r
                           AND j.kind <> 'final')) AS edited
    """),
        {"d": draft.id, "r": draft.revision},
    ).one()
    if not (row.jobs and (kept or row.has_parts)):
        return None
    if kept and row.edited:
        # the owner has since changed the words of an image on it: the notice is old news
        # (as `text_edit` clears a failed version's)
        return None
    return _Cancelled(kept, int(row.previews), int(row.creations))


def is_video_piece(session: Any, draft: ContentDraft) -> bool:
    return session.get(ContentBrief, draft.brief_id).kind in _VIDEO_KINDS


def queue_status(
    *,
    tenant_id: UUID,
    draft_id: UUID,
    now: datetime | None = None,
    load: Mapping[str, Any] | None = None,
) -> QueueStatus:
    at = now or datetime.now(UTC)
    with tenant_unit_of_work(tenant_id) as session:
        draft = session.get(ContentDraft, draft_id)
        if draft is None:
            return QueueStatus()
        done = _cancelled(session, draft)
        if done is not None:
            previews, creations = done.previews, done.creations
            if done.kept:
                ledger = PostgresCreationsLedger()
                if ledger.balance(tenant_id=tenant_id, brand_id=draft.brand_id).unlimited:
                    previews = creations = 0  # no screen of that plan speaks of them
            return QueueStatus(
                cancelled=True,
                kept_previous=done.kept,
                refunded_previews=previews,
                refunded_creations=creations,
                video=is_video_piece(session, draft),
                was_approved=done.kept and _asked_over_an_approval(draft),
            )
        jobs = _jobs(session, draft)
        if not jobs:
            return QueueStatus()
        cancelled = all(row["status"] == "cancelled" for row in jobs)
        queued = all(row["status"] == "queued" and not row["vendor_task_id"] for row in jobs)
        available = queued and not _preparing(session, draft, jobs, at)
        allowed, scope = _cancel_scope(session, draft, at) if available else (False, None)
        can_cancel = available and allowed
        cancels_change = can_cancel and scope is not None and scope.made
        video = not cancels_change or is_video_piece(session, draft)
        was_approved = cancels_change and _asked_over_an_approval(draft)
        first_video = (
            can_cancel
            and draft.status == DRAFTING  # not a queued 1080p final
            and draft.parent_draft_id is None
            and draft.active_version_id is None
            and is_video_piece(session, draft)
        )
    estimates = []
    values = _load() if load is None else load
    for job in jobs if queued else ():
        if job["not_before"] > at:
            continue
        lane = (
            "scheduled"
            if job["lane"] == "nightly"
            else (
                "now"
                if job["priority"] >= 8
                else ("final" if job["kind"] == "final" else "standard")
            )
        )
        group = values.get(job["vendor_model"], {}).get(lane, {})
        if not isinstance(group, dict):
            continue
        # Counts are rounded minute buckets, with no business, piece or job ids.
        minute = int(job["queued_at"].timestamp() // 60)
        buckets = group.get("waiting", {})
        try:
            ahead = sum(int(count) for bucket, count in buckets.items() if int(bucket) < minute)
            estimate = estimate_minutes(ahead, int(group["free"]), float(group["mean_seconds"]))
        except (ValueError, TypeError, KeyError, AttributeError):
            continue
        if estimate is not None:
            estimates.append(estimate)
    return QueueStatus(
        available,
        can_cancel,
        cancelled,
        max(estimates) if estimates else None,
        video=video,
        cancels_change=cancels_change,
        first_video=first_video,
        was_approved=was_approved,
    )


def _restore_version(
    session: Any,
    tenant_id: UUID,
    user_id: UUID | None,
    draft: ContentDraft,
    parts: list[ContentDraft],
    at: datetime,
) -> None:
    """A piece and the parts its cancelled change made, back to what they were: each part to
    its version and that version's brief (a new one, with none, is taken out of the video),
    the piece to its version and, when the change was marked (`owner_rebuild`), to the brief
    and the kept intervals it had before it."""
    from qualify_api.creative.clip_ai_parts import PostgresAiPartsStore  # noqa: PLC0415
    from qualify_api.creative.service import PostgresContentRepository  # noqa: PLC0415

    for part in parts:
        if part.active_version_id is None:
            # read first: the mark and its author are written together
            author = user_id or session.get(ContentBrief, part.brief_id).created_by
            _fail_cancelled(part)
            part.part_removed_at, part.part_removed_by = at, author
            continue
        part.status = apply_transition(part.status, DraftTrigger.GENERATE_OK)
        part.failure_reason = part.failure_detail = None
        version = session.get(PieceVersion, part.active_version_id)
        part.pipeline_version = version.pipeline_version
        if version.brief_id is not None:
            part.brief_id = version.brief_id
    draft.status = apply_transition(draft.status, DraftTrigger.GENERATE_OK)
    draft.failure_reason = draft.failure_detail = None
    draft.pipeline_version = session.get(PieceVersion, draft.active_version_id).pipeline_version
    session.flush()
    repo = PostgresContentRepository()
    brief = repo.get_brief(tenant_id=tenant_id, brief_id=draft.brief_id)
    mark = brief.media.owner_rebuild if brief is not None else None
    if mark is None or mark.revision != draft.revision or mark.previous_brief_id is None:
        return  # nothing of the brief changed (another version of the same recipe)
    if not repo.restore_brief(
        tenant_id=tenant_id,
        draft_id=draft.id,
        revision=draft.revision,
        brief_id=mark.previous_brief_id,
        note="",
    ):
        raise QueueCancellationUnavailable(CANCEL_NOT_AVAILABLE)
    draft.failure_detail = None
    for trim in mark.trims:
        PostgresAiPartsStore().restore_part_trim(
            tenant_id=tenant_id, asset_id=trim.asset_id, start_s=trim.start_s, end_s=trim.end_s
        )


def _fail_cancelled(draft: ContentDraft) -> None:
    draft.status = apply_transition(
        draft.status, DraftTrigger.GENERATE_FAIL, failure_reason="cancelled"
    )
    draft.failure_reason = "cancelled"


def _cancel_queued(
    *, tenant_id: UUID, draft_id: UUID, user_id: UUID | None = None, now: datetime | None = None
) -> bool:
    """Cancel the whole revision's current phase or nothing, racing safely with claim.

    Locking jobs fences the claim query. A claimed job is rejected even before its
    vendor id is persisted. The same transaction fences preparation and refunds the
    existing ledger entry once; no per-scene new refund records are created. What the piece
    goes back to, and the parts it takes with it (`_cancel_scope`), are written in that same
    transaction.
    """
    at = now or datetime.now(UTC)
    with tenant_unit_of_work(tenant_id) as session:
        draft = session.get(ContentDraft, draft_id)
        if draft is None:
            raise QueueCancellationUnavailable(CANCEL_NOT_AVAILABLE)
        if _cancelled(session, draft) is not None:
            return False
        revision = draft.revision
        generation = draft.status == DRAFTING or draft.failure_reason == "cancelled"
        # Assembly fences its run before locking the draft. Use the same order;
        # NOWAIT turns an active assembly/claim into a safe, retryable refusal.
        phases = list(
            session.execute(
                text("""
            SELECT phase FROM creative_pipeline_runs
            WHERE draft_id=:draft AND revision=:revision
              AND ((:generation AND phase='generation')
                   OR (NOT :generation AND phase LIKE 'final:%'))
            FOR UPDATE NOWAIT
        """),
                {"draft": draft_id, "revision": revision, "generation": generation},
            ).scalars()
        )
        family = generation and draft.parent_draft_id is None and _is_clip(session, draft_id)
        if family:
            session.execute(
                text("""
            SELECT r.draft_id FROM creative_pipeline_runs r
            JOIN content_drafts c ON c.id = r.draft_id AND c.revision = r.revision
            WHERE c.parent_draft_id = :draft AND r.phase = 'generation'
            ORDER BY r.draft_id FOR UPDATE OF r NOWAIT
        """),
                {"draft": draft_id},
            )
        draft = session.scalar(
            select(ContentDraft)
            .where(ContentDraft.id == draft_id)
            .execution_options(populate_existing=True)
            .with_for_update(nowait=True)
        )
        if (
            draft is None
            or draft.revision != revision
            or generation != (draft.status == DRAFTING or draft.failure_reason == "cancelled")
        ):
            raise QueueCancellationUnavailable(CANCEL_NOT_AVAILABLE)
        if not generation:
            from qualify_api.creative.final_retries import final_phase

            current_phases = {
                final_phase(
                    asset.id, int((asset.params.get("draft") or {}).get("final_attempt") or 0)
                )
                for asset in session.scalars(
                    select(ImageAsset).where(ImageAsset.draft_id == draft_id)
                )
                if asset.params and asset.params.get("draft")
            }
            phases = [phase for phase in phases if phase in current_phases]
        if family:
            session.execute(
                text(
                    "SELECT id FROM content_drafts WHERE parent_draft_id = :draft "
                    "ORDER BY id FOR UPDATE NOWAIT"
                ),
                {"draft": draft_id},
            )
        jobs = _jobs(session, draft, lock=True)
        if jobs and all(row["status"] == "cancelled" for row in jobs):
            return False
        # Hold the run locks before inspecting leases/intents. Otherwise preparation
        # could acquire a lease between the eligibility read and its invalidation.
        if (
            not jobs
            or any(row["status"] != "queued" or row["vendor_task_id"] for row in jobs)
            or _preparing(session, draft, jobs, at)
        ):
            raise QueueCancellationUnavailable(CANCEL_NOT_AVAILABLE)
        allowed, scope = _cancel_scope(session, draft, at)
        if not allowed:
            raise QueueCancellationUnavailable(CANCEL_NOT_AVAILABLE)
        parts: list[ContentDraft] = []
        for part_id in scope.parts if scope else ():
            part = session.get(ContentDraft, part_id, populate_existing=True)
            jobs += _jobs(session, part, lock=True)
            parts.append(part)
        session.execute(
            text("""
            UPDATE creative_pipeline_runs
            SET prepared_version=dirty_version, lease_token=NULL, lease_until=NULL
            WHERE draft_id=:draft AND revision=:revision AND phase=ANY(:phases)
        """),
            {"draft": draft_id, "revision": draft.revision, "phases": phases},
        )
        for part in parts:
            session.execute(
                text("""
            UPDATE creative_pipeline_runs
            SET prepared_version=dirty_version, lease_token=NULL, lease_until=NULL
            WHERE draft_id=:draft AND revision=:revision AND phase='generation'
        """),
                {"draft": part.id, "revision": part.revision},
            )
        session.execute(
            text("""
            UPDATE creative_jobs SET status='cancelled', finished_at=:now
            WHERE id=ANY(CAST(:ids AS uuid[]))
        """),
            {"ids": [row["id"] for row in jobs], "now": at},
        )
        if generation:
            charged = [(draft_id, draft.revision), *((p.id, p.revision) for p in parts)]
            refund_in_session(session, charged, "queue_cancelled", at)
            if scope is not None:
                from qualify_api.creative.part_extend import (  # noqa: PLC0415
                    release_followers_of_clip_parts,
                )

                release_followers_of_clip_parts(session, draft_id)
            if scope is not None and scope.made:
                _restore_version(session, tenant_id, user_id, draft, parts, at)
            else:
                for piece in (draft, *parts):
                    _fail_cancelled(piece)
        else:
            assets = [UUID(phase.removeprefix("final:").split("@", 1)[0]) for phase in phases]
            for asset in session.scalars(
                select(ImageAsset).where(ImageAsset.id.in_(assets)).with_for_update()
            ):
                params = dict(asset.params or {})
                block = dict(params.get("draft") or {})
                block.update(status="failed", error=CANCELLED_TEXT, failure_reason="cancelled")
                params["draft"] = block
                asset.params = params
            refund_final_in_session(
                session,
                draft_id=draft_id,
                revision=draft.revision,
                reason="queue_cancelled",
                asset_ids=assets,
                now=at,
            )
        return True


def cancel_queued(
    *, tenant_id: UUID, draft_id: UUID, user_id: UUID | None = None, now: datetime | None = None
) -> bool:
    """A racing claim/preparation is unavailable, never a partial refund or a 500.
    `user_id`: who cancels, recorded on a new part taken out of its Clip."""
    try:
        return _cancel_queued(tenant_id=tenant_id, draft_id=draft_id, user_id=user_id, now=now)
    except OperationalError as exc:
        if getattr(exc.orig, "sqlstate", None) in {"55P03", "40P01", "40001"}:
            raise QueueCancellationUnavailable(CANCEL_NOT_AVAILABLE) from None
        raise
