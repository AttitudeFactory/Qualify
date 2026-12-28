"""Request-side transactional outbox and configuration switch (m-24852166)."""

from __future__ import annotations

import logging
import os
from collections.abc import Callable
from datetime import UTC, datetime
from functools import wraps
from typing import Any
from uuid import UUID

from qualify_creative.enums import ContentKind, SlideSource, VideoEngine
from qualify_shared.db.session import tenant_session, tenant_unit_of_work
from sqlalchemy import text

from qualify_api.creative import job_queue as q
from qualify_api.creative.final_deadline import deadline_for_preview

SWITCH = "QUALIFY_CREATIVE_DISPATCHER"
# Preparation makes a job eligible only after its immutable request is stored.
UNPREPARED = datetime(9999, 1, 1, tzinfo=UTC)


class SubmissionUncertain(Exception):
    """A paid submission may be alive: preserve its slot until provider expiry."""


class GenerationDeferred(Exception):
    """Preparation checkpointed a video request; wait for its independent job."""


class CheckpointError(Exception):
    """Infrastructure interrupted preparation; retry from durable checkpoints."""


class WorkerStopping(CheckpointError):
    """The worker got SIGTERM: no further paid step starts; the next one resumes."""


def queue_enabled() -> bool:
    value = os.environ.get(SWITCH, "inline").strip().lower()
    if value not in {"inline", "queue"}:
        raise ValueError(f"{SWITCH} must be inline or queue")
    return value == "queue"


#: The generation queue is off (`QUALIFY_CREATIVE_DISPATCHER` is not `queue`, m-24993023):
#: only the creative worker creates the parts, so a parent created now would wait forever.
#: Nothing is created and nothing of the month is used. Shown by the screen too
#: (`Qualify/reel_parts_vm.py` imports it from here).
QUEUE_OFF_TEXT = (
    "Ahora no podemos crear con IA. Inténtalo más tarde; mientras, puedes armar tu video "
    "con tus fotos y videos."
)


def queue_on_or_off() -> bool:
    """`queue_enabled()` that fails closed: a malformed switch reads as the queue being off."""
    try:
        return queue_enabled()
    except ValueError:
        return False


INLINE_WARNING = (
    f"{SWITCH} is inline: generation runs in request threads of this process and the parts "
    "of a video by parts are never created (that step only runs in creative-worker). "
    f"Set {SWITCH}=queue and run creative-worker; inline is for local development only."
)
_inline_warned = False


def warn_if_inline(log: logging.Logger) -> bool:
    """Warn once per process, at server startup, when the dispatcher is inline (m-24993021).

    Returns whether it warned on this call. An invalid value is logged as an error instead
    of raised here, so a typo does not stop the server from booting; `queue_enabled()`
    still raises when generation actually reads the switch.
    """
    global _inline_warned
    if _inline_warned:
        return False
    try:
        inline = not queue_enabled()
    except ValueError as exc:
        _inline_warned = True
        log.error("%s", exc)
        return False
    _inline_warned = True
    if inline:
        log.warning(INLINE_WARNING)
    return inline


def reset_inline_warning() -> None:
    """For tests only: forget that this process already warned."""
    global _inline_warned
    _inline_warned = False


def transactional_dispatch(method: Callable[..., Any]) -> Callable[..., Any]:
    """Repository mutations, consumption and outbox either all commit or all roll back."""

    @wraps(method)
    def call(self: Any, *args: Any, **kwargs: Any) -> Any:
        if not isinstance(self.dispatcher, QueueDispatcher):
            return method(self, *args, **kwargs)
        with tenant_unit_of_work(kwargs["tenant_id"]):
            return method(self, *args, **kwargs)

    return call


def generation_jobs(brief: Any) -> list[tuple[str, int, str]]:
    if brief.kind.is_parts_parent:
        # ADR 44: the parent of a video by parts has no vendor job of its own — each
        # part is a child draft with its one preview, and the join is local
        return []
    if brief.kind is ContentKind.CAROUSEL:
        animated = [
            (q.KIND_CAROUSEL_SCENE, pos, q.SEEDANCE_POOL)
            for pos, slide in enumerate(brief.media.slides)
            if slide.source is SlideSource.ANIMATED
        ]
        if animated:
            return animated
    if brief.kind.is_video and brief.media.video_engine is VideoEngine.OMNIHUMAN:
        return [(q.KIND_PRESENTER, 0, q.OMNIHUMAN_POOL)]
    return [(q.KIND_PREVIEW, 0, q.SEEDANCE_POOL)]


def job_pricing_version(brief: Any, default: str) -> str:
    """The pricing table a generation's job is priced with: EF-06's local table for a
    `local` Clip the server stamped (made in preparation, no vendor: `local_video` 0.00),
    the dispatcher's own for anything else."""
    media = brief.media
    if (
        brief.kind is ContentKind.CLIP
        and media.clip_reference_mode == "local"
        and media.effects_pipeline_version >= 1
    ):
        from qualify_api.creative.video_pipeline.local import (  # noqa: PLC0415
            LOCAL_PRICING_VERSION,
        )

        return LOCAL_PRICING_VERSION
    return default


class QueueDispatcher:
    """The same two-UUID contract as InlineDispatcher, with no request threads."""

    supports_deferred_final = True

    def __init__(self, repository: Any, *, pricing_version: str) -> None:
        self.repo = repository
        self.pricing_version = pricing_version

    def dispatch_generation(self, *, tenant_id: UUID, draft_id: UUID) -> None:
        draft = self.repo.get_draft(tenant_id=tenant_id, draft_id=draft_id)
        if draft is None:
            return
        brief = self.repo.get_brief(tenant_id=tenant_id, brief_id=draft.brief_id)
        if brief is None:
            raise ValueError("draft has no brief")
        self._enqueue(
            tenant_id,
            draft,
            "generation",
            generation_jobs(brief),
            pricing_version=job_pricing_version(brief, self.pricing_version),
        )

    def dispatch_finalize(self, *, tenant_id: UUID, draft_id: UUID) -> None:
        draft = self.repo.get_draft(tenant_id=tenant_id, draft_id=draft_id)
        if draft is None:
            return
        for asset in self.repo.draft_videos_for(tenant_id=tenant_id, draft_id=draft_id):
            block = (asset.params or {}).get("draft") or {}
            if block.get("status") in {"rendering", "final_scheduled"} and not self._asked_before(
                tenant_id, draft, asset, block
            ):
                from qualify_api.creative.final_retries import final_phase

                self._enqueue(
                    tenant_id,
                    draft,
                    final_phase(asset.id, int(block.get("final_attempt") or 0)),
                    [(q.KIND_FINAL, asset.position, q.SEEDANCE_POOL)],
                    policy=block,
                    preview_created_at=block.get("created_at"),
                )

    @staticmethod
    def _asked_before(tenant_id: UUID, draft: Any, asset: Any, block: Any) -> bool:
        """This video's final is on its way since an earlier revision (the piece's text
        changed while the vendor made it): ordering a sibling's, in a gallery, never pays it
        twice. One still queued, ended, or whose submission nobody knew the end of, is this
        order's own when the block names its revision. m-25419928: one the vendor took and
        that ended without closing (its file is still being brought, or is ours) was asked
        too, whatever its job says."""
        from qualify_api.creative.final_retries import final_phase
        from qualify_api.creative.queue_visibility import sent_step_sql

        attempt = int(block.get("final_attempt") or 0)
        paid_at = block.get("charge_revision")
        live = ["claimed", "submitted"]
        # a job still queued, or a step left in doubt, may be of a final already given back
        # and charged again
        in_doubt = ""
        if paid_at != draft.revision:
            live.append("queued")
            in_doubt = f"""OR {sent_step_sql("r")}
                OR (j.status = 'failed' AND (j.vendor_task_id IS NOT NULL OR EXISTS (
                    SELECT 1 FROM creative_pipeline_steps s
                    WHERE s.job_id = j.id AND s.result IS NOT NULL)))"""
        if isinstance(paid_at, int) and paid_at != draft.revision:
            if block.get("final_origin") == "approval":
                live.append("succeeded")
        with tenant_session(tenant_id) as session:
            return bool(
                session.scalar(
                    text(f"""
                    SELECT EXISTS (
                        SELECT 1 FROM creative_jobs j JOIN creative_pipeline_runs r
                          ON r.draft_id=j.draft_id AND r.revision=j.revision AND r.phase=:phase
                        WHERE j.draft_id=:d AND j.kind='final' AND j.position=:p
                          AND j.final_attempt=:a AND j.revision<>:r
                          AND (j.status = ANY(:live) {in_doubt}))
                """),
                    {
                        "d": draft.id,
                        "phase": final_phase(asset.id, attempt),
                        "p": asset.position,
                        "a": attempt,
                        "r": draft.revision,
                        "live": live,
                    },
                )
            )

    def _enqueue(
        self,
        tenant_id: UUID,
        draft: Any,
        phase: str,
        jobs: list[tuple[str, int, str]],
        *,
        policy: Any = None,
        preview_created_at: float | datetime | None = None,
        pricing_version: str | None = None,
    ) -> None:
        deadline = deadline_for_preview(preview_created_at) if phase.startswith("final:") else None
        policy_deadline = (
            datetime.fromisoformat(policy["final_deadline"])
            if policy and policy.get("final_deadline")
            else None
        )
        if policy_deadline is not None:
            deadline = min(deadline, policy_deadline) if deadline else policy_deadline
        with tenant_session(tenant_id) as session:
            session.execute(
                text("""
                INSERT INTO creative_pipeline_runs
                    (tenant_id, draft_id, revision, phase, pipeline_version)
                VALUES (:t, :d, :r, :p, :v) ON CONFLICT DO NOTHING
            """),
                {
                    "t": tenant_id,
                    "d": draft.id,
                    "r": draft.revision,
                    "p": phase,
                    "v": draft.pipeline_version,
                },
            )
            charge_id = session.execute(
                text(
                    "SELECT id FROM creation_charges WHERE draft_id=:d AND revision=:r "
                    "AND status='charged'"
                ),
                {"d": draft.id, "r": draft.revision},
            ).scalar()
            for kind, position, pool in jobs:
                q.enqueue_job(
                    session,
                    tenant_id=tenant_id,
                    draft_id=draft.id,
                    kind=kind,
                    revision=draft.revision,
                    position=position,
                    vendor_model=pool,
                    lane=(policy or {}).get("final_lane", q.LANE_IMMEDIATE),
                    priority=int((policy or {}).get("final_priority") or 0),
                    final_attempt=int((policy or {}).get("final_attempt") or 0),
                    not_before=UNPREPARED,
                    deadline=deadline,
                    charge_id=charge_id,
                    pricing_version=pricing_version or self.pricing_version,
                    pipeline_version=draft.pipeline_version,
                )
