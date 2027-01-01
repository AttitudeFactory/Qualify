"""Bounded final retries retain each paid vendor id and the original quota charge."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Literal
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from qualify_creative.queue_errors import uncertain_error
from qualify_shared.db.session import tenant_session
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from qualify_api.creative import job_queue as q
from qualify_api.creative import models as orm
from qualify_api.creative.creations import VIDEO_INCOMPLETE
from qualify_api.creative.draft_mode import (
    DRAFT_FAILED,
    DRAFT_FINAL_SCHEDULED,
    DRAFT_READY,
    DRAFT_RENDERING,
    FINAL_FAILURE_DUE,
    FINAL_LOST,
    draft_state,
    final_retryable,
    preview_expired,
)
from qualify_api.creative.pieces import unplayed_parts_sql
from qualify_api.creative.versions import visible_version

MAX_FINAL_ATTEMPTS = 3
#: `creative_jobs.last_error` of a final withdrawn before it was sent (`parts._withdraw_unsent`).
FINAL_WITHDRAWN = "withdrawn_unsent"

#: What a tap on «Intentar de nuevo» did, or why it did nothing (m-25419928):
#: `created` a new order; `resumed` the same paid task, only its file; `initial` a final never
#: asked, which the caller orders; `inflight` on its way, nothing to do; `uncertain` nobody
#: knows whether the vendor took it; `expired` its file or its days are gone; `exhausted` no
#: tries left; `blocked` any other refusal. Only the first three move something.
RetryOutcome = Literal[
    "created", "resumed", "initial", "inflight", "uncertain", "expired", "exhausted", "blocked"
]
#: Of a piece with several videos the owner reads one: what moved first, then what is still
#: coming, then why the rest cannot.
_OUTCOME_ORDER: tuple[str, ...] = (
    "created",
    "initial",
    "resumed",
    "inflight",
    "uncertain",
    "expired",
    "exhausted",
    "blocked",
)


def one_outcome(outcomes: Iterable[str]) -> str | None:
    return min(outcomes, key=_OUTCOME_ORDER.index, default=None)


UNPREPARED = datetime(9999, 1, 1, tzinfo=UTC)
# BytePlus's documented temporary failures, never moderation or bad inputs:
# https://docs.byteplus.com/en/docs/modelark/error-codes
TRANSIENT_VENDOR_ERRORS = frozenset({"InternalServiceError", "ServerOverloaded"})


def record_final_vendor_failure(*, tenant_id: UUID, job_id: UUID, code: str | None) -> None:
    """Called by the final poller, with the vendor's structured error code only."""
    with tenant_session(tenant_id) as session:
        job = (
            session.execute(
                text("""
            SELECT draft_id,position,final_attempt FROM creative_jobs
            WHERE id=:id AND kind='final'
        """),
                {"id": job_id},
            )
            .mappings()
            .first()
        )
        if job is None:
            return
        asset = session.scalar(
            select(orm.ImageAsset)
            .where(
                orm.ImageAsset.draft_id == job["draft_id"],
                visible_version(orm.ImageAsset),
                orm.ImageAsset.position == job["position"],
            )
            .with_for_update()
        )
        if asset is None:
            return
        block = dict(draft_state(asset.params) or {})
        if int(block.get("final_attempt") or 0) != job["final_attempt"]:
            return
        block.update(
            final_vendor_error_code=code, final_transient_failure=code in TRANSIENT_VENDOR_ERRORS
        )
        asset.params = {**dict(asset.params or {}), "draft": block}


def final_phase(asset_id: UUID, attempt: int) -> str:
    return f"final:{asset_id}" + (f"@{attempt}" if attempt else "")


def automatic_retry_window(block: Mapping[str, object], *, now: datetime, timezone: str) -> bool:
    """One overnight batch plus its first morning hour; never retry forever."""
    from qualify_api.creative.final_review import configured_night_hours

    if block.get("final_origin") != "approval":
        return False
    raw = block.get("final_batch_not_before")
    if not isinstance(raw, str):
        return False
    batch = datetime.fromisoformat(raw)
    _, end = configured_night_hours()
    local_batch = batch.astimezone(ZoneInfo(timezone))
    close = local_batch.replace(hour=end % 24, minute=0, second=0, microsecond=0)
    if end == 24 or close <= local_batch:
        close += timedelta(days=1)
    return batch <= now <= close + timedelta(hours=1)


@dataclass(frozen=True)
class _Retry:
    """What `retry_final_asset` would do with a failed final, decided before any write."""

    action: Literal[
        "resume", "new", "initial", "inflight", "uncertain", "expired", "exhausted", "blocked"
    ]
    previous: Mapping[str, Any] | None = None
    phase: str = ""
    local_retries: int = 0
    when: datetime | None = None


def _clip_gone(session: Session, draft: orm.ContentDraft) -> bool:
    """A part whose Clip (or video by parts) is not approved any more: thrown out, or back
    to the gate. Its finals are never ordered (m-25406905)."""
    if draft.parent_draft_id is None:
        return False
    # read after the part's row lock, which a discard of the Clip holds until it commits
    status = session.scalar(
        select(orm.ContentDraft.status).where(orm.ContentDraft.id == draft.parent_draft_id)
    )
    return status != "approved"


def _never_charged(session: Session, draft: orm.ContentDraft) -> bool:
    """A part approved while its Clip could have no final: nothing was charged for it, so the
    worker would refuse its final (`_validate_reservation`). A piece of its own is charged by
    its approval."""
    return draft.parent_draft_id is not None and not session.scalar(
        text("""
        SELECT EXISTS (SELECT 1 FROM creation_charges
            WHERE draft_id = :d AND status = 'charged' AND videos > 0
              AND revision IN (:r, (SELECT v.revision FROM piece_versions v WHERE v.id = :v)))
    """),
        {"d": draft.id, "r": draft.revision, "v": draft.active_version_id},
    )


def _decide(
    session: Session,
    draft: orm.ContentDraft,
    asset: orm.ImageAsset,
    *,
    moment: datetime,
    automatic: bool,
    lock: bool,
    approving: bool = False,
) -> _Retry:
    """The one rule of a retry, for a failed final of an approved piece: the retry itself
    (`lock`) and the read of whether one can work (`retry_outlook`). Writes nothing."""
    from qualify_api.creative.final_orders import earlier_order
    from qualify_api.tenancy.models import Tenant

    # `approving`: the Clip is about to be approved, so it is not gone
    if not approving and _clip_gone(session, draft):
        return _Retry("blocked")
    block = dict(draft_state(asset.params) or {})
    if block.get(FINAL_LOST):
        return _Retry("expired")
    if uncertain_error(block.get("failure_reason")) or uncertain_error(block.get("error")):
        return _Retry("uncertain")
    tenant = session.get(Tenant, draft.tenant_id)
    timezone = tenant.timezone if tenant else "UTC"
    if automatic and not automatic_retry_window(block, now=moment, timezone=timezone):
        return _Retry("blocked")
    deadline_raw = block.get("final_deadline")
    if isinstance(deadline_raw, str) and datetime.fromisoformat(deadline_raw) <= moment:
        return _Retry("expired")
    previous = (
        session.execute(
            text(f"""
        SELECT * FROM creative_jobs WHERE draft_id=:draft AND revision=:revision
          AND kind='final' AND position=:position
        ORDER BY final_attempt DESC LIMIT 1 {"FOR UPDATE" if lock else ""}
    """),
            {"draft": draft.id, "revision": draft.revision, "position": asset.position},
        )
        .mappings()
        .first()
    )
    earlier = None
    if previous is None:
        # m-25418467: ordered before a new text; its result or its free retry stays on
        # the revision that ordered it, where its charge is
        earlier = earlier_order(session, draft, asset)
        if earlier is None:
            return _Retry("blocked" if _never_charged(session, draft) else "initial")
        previous = earlier.job
    if previous["status"] in {"queued", "claimed", "submitted"}:
        return _Retry("inflight")
    checkpoint = (
        session.execute(
            text("""
        SELECT phase, result, error FROM creative_pipeline_steps WHERE job_id=:job
    """),
            {"job": previous["id"]},
        )
        .mappings()
        .first()
    )
    has_result = checkpoint is not None and checkpoint["result"] is not None
    if previous["vendor_task_id"] and (has_result or previous["last_error"] == q.FINISH_FAILED):
        # Existing paid task/result: resume local work, without changing its id.
        local_retries = int(block.get("final_local_retries") or 0)
        if local_retries >= MAX_FINAL_ATTEMPTS:
            return _Retry("exhausted")
        phase = (
            checkpoint["phase"]
            if checkpoint is not None
            else final_phase(asset.id, previous["final_attempt"])
        )
        return _Retry("resume", previous, phase, local_retries)
    never_asked = earlier is not None and not previous["vendor_task_id"] and not earlier.doubt
    if previous["status"] != "failed" or not (
        never_asked or (previous["vendor_task_id"] and previous["last_error"] == "failed")
    ):
        return _Retry("blocked")
    if automatic and not block.get("final_transient_failure"):
        return _Retry("blocked")
    attempt = int(previous["final_attempt"]) + 1
    # one cancelled unsent used up no try (`cancelled_unsent`)
    if attempt - cancelled_unsent(session, previous) >= MAX_FINAL_ATTEMPTS:
        return _Retry("exhausted")
    when = moment + (timedelta(seconds=30 * attempt) if automatic else timedelta(0))
    if isinstance(deadline_raw, str) and when >= datetime.fromisoformat(deadline_raw):
        return _Retry("blocked")
    return _Retry("new", previous, when=when)


def cancelled_unsent(session: Session, job: Mapping[str, Any]) -> int:
    """This video's attempts cancelled before being sent, which used up no try: of this
    revision, those cancelled because the video was closed (`parts.cancel_unsent_finals`,
    m-25434896); of any, those withdrawn because nothing was going to use them
    (`FINAL_WITHDRAWN`, m-25460119) with a number below `job`'s that no other final used."""
    return int(
        session.scalar(
            text("""
            SELECT count(DISTINCT c.final_attempt) FROM creative_jobs c WHERE c.draft_id = :d
              AND c.kind = 'final' AND c.position = :p AND c.status = 'cancelled'
              AND (c.revision = :r AND c.last_error = :why
                OR c.last_error = :withdrawn AND c.final_attempt < :n AND NOT EXISTS (
                  SELECT 1 FROM creative_jobs o WHERE o.draft_id = c.draft_id
                    AND o.kind = 'final' AND o.position = c.position
                    AND o.final_attempt = c.final_attempt
                    AND o.last_error IS DISTINCT FROM :withdrawn))
            """),
            {
                "d": job["draft_id"],
                "r": job["revision"],
                "p": job["position"],
                "n": job["final_attempt"],
                "why": VIDEO_INCOMPLETE,
                "withdrawn": FINAL_WITHDRAWN,
            },
        )
    )


def retry_outlook(
    session: Session,
    draft: orm.ContentDraft,
    asset: orm.ImageAsset,
    *,
    moment: datetime,
    approving: bool = False,
) -> Literal["works", "wait", "closed"]:
    """Whether «Intentar de nuevo» can work for this video of an approved piece
    (m-25406905): `wait` when something is still on its way for it, `closed` when no tap
    will ever order or resume its final. The queue's path only. Reads only."""
    from qualify_api.creative.final_orders import last_order, unclosed_blocks

    status = (draft_state(asset.params) or {}).get("status")
    if status != "failed":
        if asset.id in unclosed_blocks(session, draft.id):
            return "wait"  # no tap moves it: `final_recovery` does
        order = last_order(session, draft_id=draft.id, asset_id=asset.id, position=asset.position)
        gone = (not approving and _clip_gone(session, draft)) or (
            order is None and _never_charged(session, draft)
        )
        # m-25460119: one withdrawn unsent is waiting for approval again, as never asked
        unasked = order is None or order.job["status"] == "cancelled"
        if unasked and status in (None, DRAFT_READY):
            return "closed" if gone else "works"  # never asked: a tap orders it
        live = order is not None and (
            order.pending or order.job["status"] in ("queued", "claimed", "submitted")
        )
        return "wait" if live and not gone else "closed"
    action = _decide(
        session, draft, asset, moment=moment, automatic=False, lock=False, approving=approving
    ).action
    if action == "inflight":
        return "wait"
    return "works" if action in ("resume", "new", "initial") else "closed"


def unfixable_videos(
    session: Session, draft: orm.ContentDraft, *, moment: datetime, approving: bool = False
) -> tuple[list[tuple[UUID, Mapping[str, Any]]], bool]:
    """Of an approved piece (m-25406905): the videos (with their block) whose failed final
    no retry can make (`retry_outlook`), and whether a tap still has seconds to give back.
    Reads only."""
    from qualify_api.creative.final_orders import (
        coming_blocks,
        last_order,
        refundable_stranded,
        shown_blocks,
    )

    closed: list[tuple[UUID, Mapping[str, Any]]] = []
    settle = False
    # a part's final is never left behind by a new revision: nothing to look for
    own = draft.parent_draft_id is None
    shown = shown_blocks(session, draft.id) if own else coming_blocks(session, draft.id)
    refundable = refundable_stranded(session, draft) if own and shown else frozenset()
    for asset in session.scalars(
        select(orm.ImageAsset).where(
            orm.ImageAsset.draft_id == draft.id,
            visible_version(orm.ImageAsset),
            orm.ImageAsset.params.has_key("draft"),
        )
    ):
        block = shown.get(asset.id) or dict(draft_state(asset.params) or {})
        if not final_retryable(block, moment.timestamp(), approved=True):
            continue
        order = last_order(session, draft_id=draft.id, asset_id=asset.id, position=asset.position)
        if order is not None and order.job["last_error"] == VIDEO_INCOMPLETE:
            # m-25434896: never asked because the video was closed: it ends nothing by
            # itself, approving again orders it
            continue
        if asset.id in shown:
            settle = settle or asset.id in refundable
        elif preview_expired(block, moment.timestamp()):
            # `retry_final` marks it; a final that failed gave its seconds back already (D9)
            settle = settle or block.get("status") != DRAFT_FAILED
        elif retry_outlook(session, draft, asset, moment=moment, approving=approving) == "closed":
            closed.append((asset.id, block))
    return closed, settle


def _unplayed(session: Session, clip_id: UUID) -> set[UUID]:
    """The Clip's AI parts it does not play now (`pieces.unplayed_parts_sql`)."""
    sql = unplayed_parts_sql("uc.parent_draft_id = :clip")
    return set(session.scalars(text(sql), {"clip": clip_id}))


def _set_dead(session: Session, draft: orm.ContentDraft, *, moment: datetime) -> bool:
    """Whether what `draft`'s final belongs to — its own videos, or every part of its
    Clip or video by parts — has one that will never be made: then nothing more of it is
    asked of the vendor (m-25406905). A sibling part the Clip no longer plays does not count
    (m-25389196).
    Reads only."""
    from qualify_api.creative.clip_final import child_final_state
    from qualify_api.creative.final_orders import coming_blocks, shown_blocks

    pieces = [draft]
    if draft.parent_draft_id is not None:
        clip = session.get(orm.ContentDraft, draft.parent_draft_id)
        brief = None if clip is None else session.get(orm.ContentBrief, clip.brief_id)
        if brief is not None and brief.kind in ("clip", "shot_video"):
            pieces = list(
                session.scalars(
                    select(orm.ContentDraft).where(
                        orm.ContentDraft.parent_draft_id == clip.id,
                        orm.ContentDraft.part_removed_at.is_(None),
                        orm.ContentDraft.status == "approved",
                    )
                )
            )
            out = _unplayed(session, clip.id) - {draft.id}
            pieces = [piece for piece in pieces if piece.id not in out]
    for piece in pieces:
        reader = shown_blocks if piece.parent_draft_id is None else coming_blocks
        shown = reader(session, piece.id)
        for asset in session.scalars(
            select(orm.ImageAsset).where(
                orm.ImageAsset.draft_id == piece.id,
                visible_version(orm.ImageAsset),
                orm.ImageAsset.params.has_key("draft"),
            )
        ):
            block = shown.get(asset.id) or draft_state(asset.params)
            state = child_final_state({"draft": block}, moment.timestamp())
            if state in ("uncertain", "cancelled", "expired"):
                return True
        if unfixable_videos(session, piece, moment=moment)[0]:
            return True
    return False


def closed_final_text(*, given_back: bool) -> str:
    """What the owner of a video reads when no retry can work (the founder's words); the
    refund is said only when it is on record."""
    refund = " Te devolvimos sus segundos." if given_back else ""
    return (
        "No pudimos preparar tu video final y ya no se puede intentar otra vez."
        f"{refund} Crea otra publicación para tenerlo."
    )


def retry_final_asset(
    *,
    tenant_id: UUID,
    draft_id: UUID,
    asset_id: UUID,
    now: datetime | None = None,
    automatic: bool = False,
) -> RetryOutcome:
    """What the retry did (`RetryOutcome`); every decision is row locked.

    A failed paid vendor task gets a NEW final attempt and a NEW preparation phase.
    A paid success whose local assembly failed reuses its result/id, never another
    POST. A paid final the worker gave up closing is `inflight`: `final_recovery` brings
    it, whoever taps. An ambiguous submission is never sent again.
    A part of a Clip that is not approved any more is `blocked`.
    """
    from qualify_api.creative.final_orders import last_order
    from qualify_api.creative.final_review import FINAL_FAILED_TEXT
    from qualify_api.creative.parts import lock_finals

    moment = now or datetime.now(UTC)
    with tenant_session(tenant_id) as session:
        lock_finals(session, draft_id)  # before the piece, as every change of it
        draft = session.get(orm.ContentDraft, draft_id, with_for_update=True)
        asset = session.get(orm.ImageAsset, asset_id, with_for_update=True)
        if (
            draft is None
            or asset is None
            or asset.draft_id != draft_id
            or draft.status != "approved"
        ):
            return "blocked"
        block = dict(draft_state(asset.params) or {})
        if block.get("status") != "failed":
            never_asked = (
                block.get("status") in (None, DRAFT_READY)
                and last_order(
                    session, draft_id=draft_id, asset_id=asset_id, position=asset.position
                )
                is None
                and not _clip_gone(session, draft)
            )
            if not never_asked:
                return "inflight"
            return "blocked" if _never_charged(session, draft) else "initial"
        plan = _decide(session, draft, asset, moment=moment, automatic=automatic, lock=True)
        asks = plan.action in ("resume", "new", "initial")
        if automatic and asks and _set_dead(session, draft, moment=moment):
            return "blocked"
        # m-25389196: a part taken out of the Clip is not asked for again on its own (a
        # task already sent is still finished: `resume`)
        parent = draft.parent_draft_id
        if automatic and plan.action in ("new", "initial") and parent is not None:
            if draft.id in _unplayed(session, parent):
                return "blocked"
        if plan.action == "exhausted":
            block.update(error=FINAL_FAILED_TEXT, final_retry_exhausted=True)
            asset.params = {**dict(asset.params or {}), "draft": block}
            return "exhausted"
        if plan.action == "resume":
            _resume(session, draft, asset, block, plan, moment)
            return "resumed"
        if plan.action != "new":
            return plan.action
        order_new_attempt(
            session,
            draft=draft,
            asset=asset,
            previous=plan.previous,
            when=plan.when,
            deadline=plan.previous["deadline"],
        )
        return "created"


def _resume(
    session: Session,
    draft: orm.ContentDraft,
    asset: orm.ImageAsset,
    block: dict[str, Any],
    plan: _Retry,
    moment: datetime,
) -> None:
    """Finish the paid task or result of `plan` (`_decide` said `resume`): its own job again,
    nothing sent to the vendor. The caller holds the piece's locks."""
    session.execute(
        text("""
        UPDATE creative_jobs SET status='queued', not_before=:now, finished_at=NULL,
          last_error=NULL WHERE id=:job AND status IN ('failed','succeeded')
    """),
        {"job": plan.previous["id"], "now": moment},
    )
    session.execute(
        text("""
        UPDATE creative_pipeline_runs SET dirty_version=dirty_version+1
        WHERE draft_id=:draft AND revision=:revision AND phase=:phase
    """),
        {"draft": draft.id, "revision": plan.previous["revision"], "phase": plan.phase},
    )
    block.update(status="rendering", error=None, final_local_retries=plan.local_retries + 1)
    asset.params = {**dict(asset.params or {}), "draft": block}


#: What became of a final charged again (`resume_paid_final`): its paid job goes on
#: (`resumed`), the video waits again for the job already on its way (`underway`), nobody
#: knows whether the vendor was asked (`doubt`: never sent again), or it has to be ordered
#: anew (`order`).
PaidFinal = Literal["resumed", "underway", "doubt", "order"]


def _latest_job(
    session: Session, draft_id: UUID, position: int, *, lock: bool
) -> Mapping[str, Any] | None:
    """The video's last final job, whatever revision ordered it."""
    return (
        session.execute(
            text(f"""
            SELECT * FROM creative_jobs
            WHERE draft_id=:draft AND kind='final' AND position=:position
            ORDER BY revision DESC, final_attempt DESC LIMIT 1 {"FOR UPDATE" if lock else ""}
        """),
            {"draft": draft_id, "position": position},
        )
        .mappings()
        .first()
    )


def _in_doubt(session: Session, job: Mapping[str, Any], asset_id: UUID) -> bool:
    """Whether the vendor may have been asked for this job and no task says so. A job a
    worker holds is not in doubt: it is being sent."""
    from qualify_api.creative.queue_visibility import sent_step_sql

    if job["status"] in ("claimed", "submitted") or job["vendor_task_id"]:
        return False
    return bool(
        session.execute(
            text(f"""
            SELECT {sent_step_sql("r")} FROM creative_pipeline_runs r
            WHERE r.draft_id=:draft AND r.revision=:revision AND r.phase=:phase
        """),
            {
                "draft": job["draft_id"],
                "revision": job["revision"],
                "phase": final_phase(asset_id, job["final_attempt"]),
            },
        ).scalar()
    )


def final_in_doubt(*, tenant_id: UUID, draft_id: UUID, asset_id: UUID) -> bool:
    """Whether the video's last final may have been sent with nothing to show it (`_in_doubt`),
    so it is never ordered again. Reads only."""
    with tenant_session(tenant_id) as session:
        asset = session.get(orm.ImageAsset, asset_id)
        if asset is None:
            return False
        job = _latest_job(session, draft_id, asset.position, lock=False)
        return job is not None and _in_doubt(session, job, asset_id)


# The job's `finish` may have read the video `failed` before this write (m-25434896):
# `final_recovery.close_lost_final(only_if_failed=True)` then writes nothing and the job is
# asked again, so the video it now waits for is delivered.
def _wait_for(
    session: Session, asset: orm.ImageAsset, block: dict[str, Any], job: Mapping[str, Any]
) -> None:
    """The video waits again for `job`, on its way: the worker only delivers a video that is
    `rendering` (or scheduled) at the job's own attempt. `rendering`, as a resumed job, also
    for one back in the queue: the vendor already has its task, or a worker holds it.
    A recovery of this job told to only close it delivers it again."""
    from qualify_api.creative.final_recovery import RECOVERY

    recovery = block.get(RECOVERY)
    if isinstance(recovery, Mapping) and recovery.get("job") == str(job["id"]):
        block = {**block, RECOVERY: {**recovery, "closing": False}}
    block = {key: value for key, value in block.items() if key != FINAL_FAILURE_DUE}
    block.update(
        status="rendering",
        error=None,
        failure_reason=None,
        rendering_at=None,
        final_attempt=job["final_attempt"],
    )
    asset.params = {**dict(asset.params or {}), "draft": block}
    session.execute(
        text("""
        UPDATE creative_pipeline_runs SET dirty_version=dirty_version+1
        WHERE draft_id=:draft AND revision=:revision AND phase=:phase
    """),
        {
            "draft": job["draft_id"],
            "revision": job["revision"],
            "phase": final_phase(asset.id, job["final_attempt"]),
        },
    )


def resume_paid_final(
    *, tenant_id: UUID, draft_id: UUID, asset_id: UUID, now: datetime | None = None
) -> PaidFinal:
    """m-25434896: a final charged again never asks the vendor twice. A paid task that only
    has to be finished (`_decide` says `resume`) goes on with its job; for a job claimed,
    submitted, or queued with its vendor task the video waits again; one that may have been
    sent is left in doubt; only one never sent may be ordered. The new charge paid for a
    fresh try, so the old order's deadline and the local retries it used up do not count.
    Called only for a final this approval has just charged again."""
    from qualify_api.creative.parts import lock_finals

    moment = now or datetime.now(UTC)
    with tenant_session(tenant_id) as session:
        lock_finals(session, draft_id)
        draft = session.get(orm.ContentDraft, draft_id, with_for_update=True)
        asset = session.get(orm.ImageAsset, asset_id, with_for_update=True)
        if (
            draft is None
            or asset is None
            or asset.draft_id != draft_id
            or draft.status != "approved"
        ):
            return "order"
        before = dict(asset.params or {})
        block = {
            **(draft_state(before) or {}),
            "final_local_retries": 0,
            "final_retry_exhausted": False,
            "final_deadline": None,
        }
        asset.params = {**before, "draft": block}
        plan = _decide(session, draft, asset, moment=moment, automatic=False, lock=True)
        if plan.action != "resume":
            asset.params = before
            job = _latest_job(session, draft_id, asset.position, lock=True)
            if job is None:
                return "order"
            if job["status"] in ("claimed", "submitted") or (
                job["status"] == "queued" and job["vendor_task_id"]
            ):
                _wait_for(session, asset, block, job)
                return "underway"
            return "doubt" if _in_doubt(session, job, asset_id) else "order"
        _resume(session, draft, asset, {**block, "failure_reason": None}, plan, moment)
        return "resumed"


def retry_answer(session: Session, draft: orm.ContentDraft, *, moment: datetime) -> str | None:
    """Why a tap moves nothing of an approved piece, in the same words as a tap that does
    (`one_outcome`); None when none of its videos waits for a final. Reads only."""
    found: list[str] = []
    for asset in session.scalars(
        select(orm.ImageAsset).where(
            orm.ImageAsset.draft_id == draft.id,
            visible_version(orm.ImageAsset),
            orm.ImageAsset.params.has_key("draft"),
        )
    ):
        status = (draft_state(asset.params) or {}).get("status")
        if status in (DRAFT_RENDERING, DRAFT_FINAL_SCHEDULED):
            found.append("inflight")
        elif status == DRAFT_FAILED:
            action = _decide(
                session, draft, asset, moment=moment, automatic=False, lock=False
            ).action
            # one that could go again stopped for another video of the piece
            found.append("blocked" if action in ("resume", "new", "initial") else action)
        elif status in (None, DRAFT_READY):
            found.append("blocked")
    return one_outcome(found)


def order_new_attempt(
    session: Session,
    *,
    draft: orm.ContentDraft,
    asset: orm.ImageAsset,
    previous: Mapping[str, Any],
    when: datetime,
    deadline: datetime | None,
) -> None:
    """A new job and preparation for the same final, at the revision that ordered it and on
    the charge that paid it (`previous`: its last `creative_jobs` row). The caller holds the
    piece's locks."""
    attempt = int(previous["final_attempt"]) + 1
    session.execute(
        text("""
        INSERT INTO creative_pipeline_runs(tenant_id,draft_id,revision,phase,pipeline_version)
        VALUES(:tenant,:draft,:revision,:phase,:version) ON CONFLICT DO NOTHING
    """),
        {
            "tenant": draft.tenant_id,
            "draft": draft.id,
            "revision": previous["revision"],
            "phase": final_phase(asset.id, attempt),
            "version": draft.pipeline_version,
        },
    )
    q.enqueue_job(
        session,
        tenant_id=draft.tenant_id,
        draft_id=draft.id,
        revision=previous["revision"],
        kind=q.KIND_FINAL,
        position=asset.position,
        final_attempt=attempt,
        vendor_model=previous["vendor_model"],
        lane=previous["lane"],
        priority=previous["priority"],
        not_before=UNPREPARED,
        deadline=deadline,
        charge_id=previous["charge_id"],
        pricing_version=previous["pricing_version"],
        pipeline_version=previous["pipeline_version"],
    )
    block = dict(draft_state(asset.params) or {})
    block.update(
        status="rendering",
        final_attempt=attempt,
        final_not_before=when.isoformat(),
        rendering_at=None,
        error=None,
        attempt=uuid4().hex,
        claim=None,
        final_retry_exhausted=False,
    )
    asset.params = {**dict(asset.params or {}), "draft": block}
