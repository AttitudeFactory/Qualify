"""How generation work leaves the request — and how stuck work gets swept up (§7.4).

Two seams live here, and both exist to make the in-process MVP honest about its own
failure mode:

- ``TaskDispatcher`` is the ONE place that knows how ``run_generation`` gets invoked
  (D6, design §7.4). ``InlineDispatcher`` runs it in this process, in a daemon thread;
  the future ``CeleryDispatcher`` is ``run_generation.delay(str(tenant_id),
  str(draft_id))`` and nothing else changes — the two-UUID keyword signature of
  ``dispatch_generation`` IS the Celery task signature, which is why it takes ids, never
  objects. Nothing outside the dispatcher may call ``run_generation`` out of band.

- ``reap_stale_drafts`` is the reaper, and per §7.4 it is part of the MVP, not the
  future: an ``InlineDispatcher`` thread dies with the process (deploy, crash), and
  without the reaper the draft it was working on stays ``DRAFTING`` forever behind an
  eternal spinner. Every ``DRAFTING`` draft whose LAST SIGN OF LIFE is older than the
  threshold goes to ``FAILED`` with ``failure_reason='timeout'`` through the FSM's
  ``reap`` edge. It runs on listing (``ContentService.list_drafts``) — a query, not a
  service.

The sign of life (m-24852156) is ``content_drafts.updated_at``: stamped when the draft
enters ``DRAFTING`` (insert, «Pedir otra versión») and by ``record_progress`` every time
the run keeps a file (each carousel slide, each clip). A ten-slide animated carousel
takes ~20 min because its slides run one after another; measured from ``created_at`` it
was reaped while alive and still being paid for. A dead thread stops stamping, so the
reaper still catches it the same 20 min after its last progress. The future queue's
``started_at`` (Fase 1) replaces the entry stamp, not this rule.
"""

from __future__ import annotations

import logging
import math
import threading
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol
from uuid import UUID

from qualify_creative.adapters.byteplus_omnihuman import (
    DEFAULT_POLL_TIMEOUT_SECONDS as OMNIHUMAN_POLL_TIMEOUT_SECONDS,
)
from qualify_creative.enums import ContentKind
from qualify_shared.db.session import after_tenant_commit, tenant_session
from sqlalchemy import and_, exists, literal, select, text, update

from qualify_api.creative import job_queue
from qualify_api.creative.creations import refund_clip_previews_in_session, refund_in_session
from qualify_api.creative.fsm import (
    DRAFTING,
    REAP_FAILURE_REASON,
    DraftTrigger,
    apply_transition,
)
from qualify_api.creative.models import ContentBrief, ContentDraft, CreativeVendorTask
from qualify_api.creative.preview_recovery import file_lives, task_ends
from qualify_api.creative.undelivered import settle_recorded, with_refund
from qualify_api.creative.vendor_tasks import FAILED as TASK_FAILED
from qualify_api.creative.vendor_tasks import GIVE_UP_AFTER, PENDING

logger = logging.getLogger(__name__)

#: §7.4 minimal implementation: a generation round trip is 15-60s and a carousel slide
#: ~2 min, so twenty minutes in ``DRAFTING`` WITHOUT PROGRESS means the worker is dead,
#: not slow (m-24852156: measured from the last progress, not from the start).
DEFAULT_REAP_AFTER_MINUTES = 20
#: A talking presenter is the one slow round trip (§ 2026-10-16): OmniHuman renders at
#: ~25x real time, so a one-minute script takes ~25 min and the adapter waits up to its
#: poll window. Its draft is reaped only after that window plus the presenter frame and
#: the voice (a margin of 10 min) — before, the reaper failed a render still being paid.
OMNIHUMAN_REAP_AFTER_MINUTES = math.ceil(OMNIHUMAN_POLL_TIMEOUT_SECONDS / 60) + 10
#: m-24852154: a draft whose vendor task is still pending and whose thread has been
#: silent this long (no poll stamps the heartbeat — the wait ran out, or the process
#: died) is handed to a new run that resumes the task by id. Its live thread stamps every
#: minute while polling, so it is never doubled.
RECOVER_AFTER_QUIET_MINUTES = 3
#: m-25419940: a result already in our store has this long to be assembled into its piece.
KEPT_RESULT_WAITS = timedelta(hours=2)
#: m-25419940: past a vendor's deadline the recovery makes one last try (within a minute) and
#: closes with the spend; the reaper only steps in after that.
_LAST_TRY = timedelta(minutes=30)

# A job of the piece that may still deliver: one waiting its turn, or (m-25419940) one the
# vendor has by id — still followed, given up but recoverable in time, or ended with its
# result kept. A job with no vendor id is spared only while `queued`; with one, only until
# its vendor's cap (finals: queued as ever).
_SENT_IN_TIME = """coalesce(j.submitted_at, j.queued_at)
    >= CASE WHEN j.vendor_model=:presenter THEN :presenter_task_since ELSE :task_since END"""
_JOB_STILL_DELIVERS = f"""NOT EXISTS (
    SELECT 1 FROM creative_jobs j
    WHERE j.draft_id=content_drafts.id AND j.revision=content_drafts.revision
      AND (
        (j.status='queued'
         AND (j.kind='final' OR j.vendor_task_id IS NULL OR {_SENT_IN_TIME}))
        OR (j.kind<>'final' AND j.vendor_task_id IS NOT NULL AND (
            (j.status IN ('claimed','submitted') AND {_SENT_IN_TIME})
         OR (j.status='failed' AND j.last_error=:gave_up AND {_SENT_IN_TIME}
             AND coalesce(
                   (SELECT min(CAST(s.request->'recovery'->>'since' AS timestamptz))
                    FROM creative_pipeline_steps s WHERE s.job_id=j.id),
                   j.finished_at)
                 >= CASE WHEN j.vendor_model=:presenter THEN :presenter_since
                         ELSE :video_since END)
         OR (j.status IN ('succeeded','failed') AND j.finished_at >= :kept_since
             AND EXISTS (SELECT 1 FROM creative_pipeline_steps s
                         WHERE s.job_id=j.id AND s.result IS NOT NULL))
        ))
      )
)"""


def _nothing_coming(now: datetime) -> Any:
    """No job of the draft's current revision may still deliver (`_JOB_STILL_DELIVERS`)."""
    late = now - _LAST_TRY
    return text(_JOB_STILL_DELIVERS).bindparams(
        gave_up=job_queue.FINISH_FAILED,
        presenter=job_queue.OMNIHUMAN_POOL,
        task_since=late - task_ends("seedance"),
        presenter_task_since=late - task_ends("omnihuman"),
        video_since=late - file_lives("seedance"),
        presenter_since=late - file_lives("omnihuman"),
        kept_since=now - KEPT_RESULT_WAITS,
    )


def _pending_task(now: datetime) -> Any:
    """A vendor task of the draft's current revision still pending and not given up
    (BytePlus expires a task after 48 h): such a draft is waiting, not dead."""
    return (
        exists()
        .where(
            and_(
                CreativeVendorTask.draft_id == ContentDraft.id,
                CreativeVendorTask.revision == ContentDraft.revision,
                CreativeVendorTask.status == PENDING,
                CreativeVendorTask.created_at >= now - GIVE_UP_AFTER,
            )
        )
        # correlated to the draft row of the outer SELECT / UPDATE, never a second FROM
        .correlate(ContentDraft)
    )


class GenerationRunner(Protocol):
    """The callable an ``InlineDispatcher`` invokes — ``ContentService.run_generation``
    in production, a recorder in tests."""

    def __call__(self, *, tenant_id: UUID, draft_id: UUID) -> None: ...


class TaskDispatcher(Protocol):
    """The one place that knows HOW work leaves the request. Swapping the
    implementation is the entire Celery migration (design §7.4)."""

    def dispatch_generation(self, *, tenant_id: UUID, draft_id: UUID) -> None: ...

    def dispatch_finalize(self, *, tenant_id: UUID, draft_id: UUID) -> None:
        """The finals of a draft's approved 480p drafts (m-24820142) —
        `ContentService.run_finalize`, the same two-UUID shape."""
        ...


class InlineDispatcher:
    """MVP dispatcher (D6): runs the generation callable in a daemon thread of THIS
    process. It dies with the process — hence the reaper below. The thread target
    receives exactly ``(tenant_id, draft_id)`` as keywords, the same two serializable
    UUIDs a ``CeleryDispatcher`` would put on the wire, so migrating means swapping this
    class and nothing else (§7.4's four-property contract)."""

    def __init__(self, run: GenerationRunner, finalize: GenerationRunner | None = None) -> None:
        self._run = run
        self._finalize = finalize

    def dispatch_generation(self, *, tenant_id: UUID, draft_id: UUID) -> None:
        after_tenant_commit(
            tenant_id, lambda: self._start(self._run, "creative-generation", tenant_id, draft_id)
        )

    def dispatch_finalize(self, *, tenant_id: UUID, draft_id: UUID) -> None:
        if self._finalize is None:
            raise RuntimeError("this dispatcher was wired without a finalize runner")
        after_tenant_commit(
            tenant_id, lambda: self._start(self._finalize, "creative-final", tenant_id, draft_id)
        )

    @staticmethod
    def _start(target: GenerationRunner, name: str, tenant_id: UUID, draft_id: UUID) -> None:
        thread = threading.Thread(
            target=target,
            kwargs={"tenant_id": tenant_id, "draft_id": draft_id},
            name=f"{name}-{draft_id}",
            daemon=True,
        )
        thread.start()


def record_progress(*, tenant_id: UUID, draft_id: UUID) -> None:
    """The run's heartbeat (m-24852156): stamp ``updated_at`` of a draft still
    ``DRAFTING`` — inside the owning tenant's session, so RLS keeps it to that business.
    A draft past ``DRAFTING`` (reaped, finished) is left alone. Never a reason to break
    the run: a stamp that cannot be written is logged and the run goes on."""
    try:
        with tenant_session(tenant_id) as session:
            session.execute(
                update(ContentDraft)
                .where(ContentDraft.id == draft_id, ContentDraft.status == DRAFTING)
                .values(updated_at=datetime.now(UTC))
            )
    except Exception:
        logger.warning("draft %s: progress stamp not written", draft_id, exc_info=True)


def reap_stale_drafts(
    *, tenant_id: UUID, older_than_minutes: int = DEFAULT_REAP_AFTER_MINUTES
) -> int:
    """Fail every ``DRAFTING`` draft with no progress for longer than the threshold
    (``updated_at``, see the module docstring); return how many flipped.

    The status write goes through ``apply_transition`` (the ``reap`` edge — no status
    mutation outside the FSM), and the reason is forced to ``timeout``, never
    caller-supplied. Safe to run repeatedly and concurrently with ``run_generation``:
    a draft the reaper already failed makes the runner's idempotency check a no-op, and
    a draft the runner already finished is no longer ``DRAFTING`` so the reaper skips it.

    m-24852154: a draft waiting on a vendor task (pending, under 49 h) is NOT reaped —
    its video may still come, and BytePlus bills it if it does; `claim_waiting_drafts`
    resumes it instead. Past that the task is given up: reaped, refunded, and its tasks
    marked failed.

    m-25419940: a queued-generation draft whose video the vendor has by id is not reaped
    either while it can still be brought (`_JOB_STILL_DELIVERS`); `preview_recovery` closes it.

    m-25389799: a reaped Clip also gives back the vistas previas still charged on its
    character scenes, AI parts and avatar blocks, only for what the owner never got and
    never an approval charge (`refund_clip_previews_in_session`); the children themselves
    are left as they are. A Clip that moved while the reaper waited for its row is not reaped.

    Each draft is settled apart: one whose refund fails is logged and left for the next read.
    """
    now = datetime.now(UTC)
    cutoff = now - timedelta(minutes=older_than_minutes)
    presenter_cutoff = now - timedelta(
        minutes=max(older_than_minutes, OMNIHUMAN_REAP_AFTER_MINUTES)
    )
    with tenant_session(tenant_id) as session:
        rows = session.execute(
            select(ContentDraft, ContentBrief.media, ContentBrief.kind)
            .join(ContentBrief, ContentBrief.id == ContentDraft.brief_id)
            .where(
                ContentDraft.status == DRAFTING,
                ContentDraft.updated_at < cutoff,
                ~_pending_task(now),
                _nothing_coming(now),
            )
        ).all()
        stale = [
            draft
            for draft, media, _ in rows
            if not (
                isinstance(media, dict)
                and media.get("video_engine") == "omnihuman"
                and draft.updated_at >= presenter_cutoff
            )
        ]
        kinds = {draft.id: kind for draft, _, kind in rows}
        # only a Clip: the parts of a video by parts (`shot_video`) live on their own
        clips = [
            draft.id
            for draft in stale
            if kinds[draft.id] == ContentKind.CLIP.value and draft.parent_draft_id is None
        ]
        if clips:
            # the lock order of `_fail_waiting_clip`: the Clip's row first, then its
            # children's (a stale child is written by the flush below). Read again under
            # the lock: a Clip that finished (or stirred) meanwhile is left alone.
            # `FOR NO KEY UPDATE`: a settling child can still reference its Clip
            held = set(
                session.scalars(
                    select(ContentDraft.id)
                    .where(
                        ContentDraft.id.in_(clips),
                        ContentDraft.status == DRAFTING,
                        ContentDraft.updated_at < cutoff,
                    )
                    .with_for_update(key_share=True)
                )
            )
            stale = [draft for draft in stale if draft.id not in clips or draft.id in held]
            clips = [clip_id for clip_id in clips if clip_id in held]
        # the Clips, already locked, go first. One savepoint per draft: one whose refund
        # cannot be saved stays as it was, and never holds back the others
        stale.sort(key=lambda draft: (draft.id not in clips, draft.id))
        reaped = [draft for draft in stale if _reap(session, draft, cutoff, now, clips)]
        if reaped:
            # m-25205601 (D15): a «Sigue a la anterior» try waiting for a reaped try is woken
            # (it fails and gives its vista previa back); only tries have followers
            tries = [draft.id for draft in reaped if draft.try_key is not None]
            if tries:
                from qualify_api.creative.part_extend import release_try_followers

                session.flush()
                release_try_followers(session, tries)
            # a task given up with its piece is never resumed
            session.execute(
                update(CreativeVendorTask)
                .where(
                    CreativeVendorTask.draft_id.in_([draft.id for draft in reaped]),
                    CreativeVendorTask.status == PENDING,
                )
                .values(status=TASK_FAILED, settled_at=now, updated_at=now)
            )
        return len(reaped)


def _reap(
    session: Any, draft: ContentDraft, cutoff: datetime, now: datetime, clips: Sequence[UUID]
) -> bool:
    """One stale draft: `timeout` and its refund, together (CREAR-5) — or, when its run ended
    and only the refund was missing, that run's own reason (`settle_recorded`). False when it
    moved meanwhile, or when its refund cannot be saved: it stays `drafting` for the next pass."""
    session.refresh(draft, with_for_update={"key_share": True})
    if draft.status != DRAFTING or draft.updated_at >= cutoff:
        return False
    # m-25419940: read again under the lock — a recovery may have taken its job back up
    still = select(literal(1)).select_from(ContentDraft)
    if session.scalar(still.where(ContentDraft.id == draft.id, _nothing_coming(now))) is None:
        return False
    settled = settle_recorded(session, draft)
    if settled is not None:
        return settled

    def write() -> None:
        draft.status = apply_transition(draft.status, DraftTrigger.REAP)
        draft.failure_reason = REAP_FAILURE_REASON
        draft.updated_at = now  # m-25437694: when it failed, not its last sign of life
        session.flush()
        refund_in_session(session, ((draft.id, draft.revision),), REAP_FAILURE_REASON, now)
        if draft.id in clips:
            refund_clip_previews_in_session(
                session, draft.id, REAP_FAILURE_REASON, ai_parts=True, now=now
            )

    return with_refund(session, write, f"stale draft {draft.id}")


def claim_waiting_drafts(
    *,
    tenant_id: UUID,
    quiet_minutes: int = RECOVER_AFTER_QUIET_MINUTES,
    draft_ids: Sequence[UUID] | None = None,
) -> list[UUID]:
    """The drafts to resume (m-24852154): ``DRAFTING``, a vendor task of their revision
    still pending, and no sign of life for ``quiet_minutes``. Claimed atomically by
    stamping ``updated_at`` (one ``UPDATE … RETURNING`` in the owning tenant's session),
    so two concurrent reads never resume the same draft twice and the next claim waits
    another quiet window. The caller dispatches ``run_generation`` for each.

    ``draft_ids`` (m-24852492) narrows the claim to those drafts: the worker's recovery
    pass claims only the drafts whose tasks BytePlus already ended — the same atomic
    stamp, so a screen read and the worker never both resume one draft."""
    now = datetime.now(UTC)
    conditions = [
        ContentDraft.status == DRAFTING,
        ContentDraft.updated_at < now - timedelta(minutes=quiet_minutes),
        _pending_task(now),
    ]
    if draft_ids is not None:
        if not draft_ids:
            return []
        conditions.append(ContentDraft.id.in_(list(draft_ids)))
    with tenant_session(tenant_id) as session:
        claimed = session.scalars(
            update(ContentDraft)
            .where(*conditions)
            .values(updated_at=now)
            .returning(ContentDraft.id)
        ).all()
        return list(claimed)
