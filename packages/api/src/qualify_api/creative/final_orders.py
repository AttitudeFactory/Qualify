"""The 1080p final of a video whose piece has moved on (m-25418467).

A new text is a new revision of the piece, but not another video: nothing of the text goes
into the final. So an order the vendor may already have been asked for stays good at the
piece's next revisions, on the charge that paid it. `order_stands` is the one rule, for the
worker and for the last write: the video ordered is the one the piece shows, its block names
that attempt, and the charge that paid it still holds.

`release_stranded` (inside «Aprobar» and «Reintentar») is for the finals an earlier worker
refused because of the new revision, and left with their seconds charged and nothing under
way. States with no agreed rule (a cancelled job, one that ended with no result, no job at
all) are left exactly as they are.

A piece of its own only; the parts of a video by parts have their own path (`parts`). Never
called without the queue: it opens the database.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import wraps
from typing import Any
from uuid import UUID

from qualify_creative.queue_errors import (
    FINAL_LEFT_BEHIND_MARK,
    FINAL_UNDERWAY_MARK,
    UNCERTAIN_VIDEO_TEXT,
)
from qualify_shared.db.session import tenant_session, tenant_unit_of_work
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from qualify_api.creative import models as orm
from qualify_api.creative.creations import refund_final_in_session
from qualify_api.creative.draft_mode import (
    DRAFT_EXPIRED_TEXT,
    DRAFT_FAILED,
    DRAFT_FINAL_SCHEDULED,
    DRAFT_RENDERING,
    FINAL_RECOVERING,
    FINAL_STALE_TEXT,
    draft_expired,
    draft_state,
    final_retryable,
    final_stale,
    kept_raw_final,
    preview_expired,
)
from qualify_api.creative.fsm import APPROVED, GENERATED
from qualify_api.creative.job_queue import FINISH_FAILED
from qualify_api.creative.queue_visibility import sent_step_sql
from qualify_api.creative.versions import visible_version

#: A job whose request was never prepared waits here (`final_retries.UNPREPARED`).
_PARKED = datetime(9998, 1, 1, tzinfo=UTC)

# What `_state` says of an order the piece's revision left behind.
KEPT = "kept"  # paid, its file is ours
DOUBT = "doubt"  # nobody knows whether the vendor took it
LIVE = "live"  # with the worker or the vendor, or its result being finished
QUEUED = "queued"  # waiting, the vendor was never asked
PARKED = "parked"  # waiting for a preparation nobody will run
UNSENT = "unsent"  # ended, the vendor was never asked
VENDOR_FAILED = "vendor_failed"
UNDECIDED = "undecided"
#: Nobody is making it, and approving (or «Reintentar») deals with it.
_STRANDED = (KEPT, UNSENT, PARKED, VENDOR_FAILED)
#: Of those, the ones that have seconds to give back (a kept one is paid).
_REFUNDABLE = (UNSENT, PARKED, VENDOR_FAILED)


@dataclass(frozen=True)
class FinalOrder:
    """The last 1080p order of one video: its job, its run and what its step kept."""

    job: Mapping[str, Any]
    phase: str
    pending: bool
    kept: bool
    doubt: bool

    @property
    def revision(self) -> int:
        return int(self.job["revision"])


def last_order(
    session: Session, *, draft_id: UUID, asset_id: UUID, position: int
) -> FinalOrder | None:
    """Found by its run, which names the video: two versions share a position."""
    row = (
        session.execute(
            text(f"""
        SELECT j.*, r.phase AS run_phase, r.dirty_version > r.prepared_version AS run_pending,
               EXISTS (SELECT 1 FROM creative_pipeline_steps s
                       WHERE s.job_id = j.id AND s.result IS NOT NULL) AS step_kept,
               {sent_step_sql("r")} AS step_doubt
        FROM creative_jobs j JOIN creative_pipeline_runs r
          ON r.draft_id = j.draft_id AND r.revision = j.revision
         AND r.phase = 'final:' || CAST(:a AS text) ||
             CASE WHEN j.final_attempt = 0 THEN '' ELSE '@' || j.final_attempt END
        WHERE j.draft_id = :d AND j.kind = 'final' AND j.position = :p
        ORDER BY j.revision DESC, j.final_attempt DESC LIMIT 1
    """),
            {"d": draft_id, "a": str(asset_id), "p": position},
        )
        .mappings()
        .first()
    )
    if row is None:
        return None
    return FinalOrder(
        row, row["run_phase"], row["run_pending"], row["step_kept"], row["step_doubt"]
    )


def _named(session: Session, block: Mapping[str, Any], order: FinalOrder) -> bool:
    """The block names this attempt, paid by this revision, and that charge holds."""
    if int(block.get("final_attempt") or 0) != order.job["final_attempt"]:
        return False
    if block.get("charge_revision") not in (None, order.revision):
        return False
    charge = order.job["charge_id"]
    return charge is None or bool(
        session.scalar(
            text("""
            SELECT EXISTS (SELECT 1 FROM creation_charges
                WHERE id = :c AND draft_id = :d AND revision = :r AND status = 'charged')
        """),
            {"c": charge, "d": order.job["draft_id"], "r": order.revision},
        )
    )


def earlier_order(
    session: Session, draft: orm.ContentDraft, asset: orm.ImageAsset
) -> FinalOrder | None:
    """The order of a video the piece shows, made at an earlier revision and still its
    own; None when there is none, or when it was ordered at this one."""
    if draft.parent_draft_id is not None or asset.draft_id != draft.id:
        return None
    if asset.version_id not in (None, draft.active_version_id):
        return None
    order = last_order(session, draft_id=draft.id, asset_id=asset.id, position=asset.position)
    if order is None or order.revision >= draft.revision:
        return None
    return order if _named(session, draft_state(asset.params) or {}, order) else None


def order_stands(
    session: Session, *, draft_id: UUID, revision: int, asset_id: UUID, phase: str
) -> bool:
    """Whether the final ordered at `revision` by the run `phase` (its attempt) is still good
    on a piece now at a later one, and still waits for its file. Only this: a caller at the
    same revision keeps its own checks, and the approval is `_validate_reservation`'s."""
    draft = session.get(orm.ContentDraft, draft_id, populate_existing=True)
    asset = session.get(orm.ImageAsset, asset_id, populate_existing=True)
    if draft is None or asset is None:
        return False
    if (draft_state(asset.params) or {}).get("status") not in (
        DRAFT_FINAL_SCHEDULED,
        DRAFT_RENDERING,
    ):
        return False
    order = earlier_order(session, draft, asset)
    return order is not None and (order.revision, order.phase) == (revision, phase)


def _state(block: Mapping[str, Any], order: FinalOrder) -> str:
    status, task = order.job["status"], order.job["vendor_task_id"]
    if order.pending:
        return LIVE  # the worker still has to look at it
    if order.kept or kept_raw_final(block) is not None:
        return KEPT
    if order.doubt and task is None:
        return LIVE if status == "claimed" else DOUBT
    if status in ("claimed", "submitted") or (status == "queued" and task is not None):
        return LIVE
    if status == "queued":
        return PARKED if order.job["not_before"] >= _PARKED else QUEUED
    if status == "failed" and task is None:
        return UNSENT
    if status == "failed" and order.job["last_error"] == "failed":
        return VENDOR_FAILED
    return UNDECIDED


def _waiting(
    session: Session, draft: orm.ContentDraft, *, lock: bool = False
) -> list[tuple[orm.ImageAsset, dict[str, Any], FinalOrder]]:
    """The visible videos waiting for a final that an earlier revision ordered."""
    query = (
        select(orm.ImageAsset)
        .where(
            orm.ImageAsset.draft_id == draft.id,
            visible_version(orm.ImageAsset),
            orm.ImageAsset.params["draft"]["status"].astext.in_(
                (DRAFT_FINAL_SCHEDULED, DRAFT_RENDERING)
            ),
        )
        .order_by(orm.ImageAsset.position, orm.ImageAsset.id)
        .execution_options(populate_existing=True)
    )
    found = []
    for asset in session.scalars(query.with_for_update() if lock else query).all():
        order = earlier_order(session, draft, asset)
        if order is not None:
            found.append((asset, dict(draft_state(asset.params) or {}), order))
    return found


def lock_piece(session: Session, draft_id: UUID) -> orm.ContentDraft | None:
    """The locks of every change of a piece, in their one order: its calendar dates, its
    finals, the piece."""
    from qualify_api.creative.parts import lock_finals  # noqa: PLC0415
    from qualify_api.planner.models import CalendarEvent  # noqa: PLC0415

    session.scalars(
        select(CalendarEvent)
        .where(CalendarEvent.post_id == draft_id)
        .order_by(CalendarEvent.id)
        .with_for_update()
    ).all()
    lock_finals(session, draft_id)
    return session.get(orm.ContentDraft, draft_id, with_for_update=True, populate_existing=True)


def release_stranded(
    *,
    tenant_id: UUID,
    draft_id: UUID,
    now: datetime | None = None,
    expired_only: bool = False,
    give_back_only: bool = False,
) -> None:
    """Put back on its way each final an earlier revision ordered and nobody is making:
    paid and kept, its run is finished with that file; never sent, it is asked again on the
    charge that paid it; failed at the vendor, or its preview too old to be asked again, its
    seconds go back and the video is `failed`, which approving (or «Reintentar») then treats
    as any other. `expired_only`: only the last of these. `give_back_only` (m-25406905): the
    piece's final can no longer be completed, so nothing is asked nor finished — the seconds
    of what was never sent or failed at the vendor go back (a parked job is cancelled)."""
    from qualify_api.creative.final_deadline import deadline_for_preview  # noqa: PLC0415
    from qualify_api.creative.final_retries import (  # noqa: PLC0415
        MAX_FINAL_ATTEMPTS,
        cancelled_unsent,
        order_new_attempt,
    )
    from qualify_api.creative.final_review import FINAL_FAILED_TEXT  # noqa: PLC0415

    moment = now or datetime.now(UTC)
    with tenant_unit_of_work(tenant_id), tenant_session(tenant_id) as session:
        draft = lock_piece(session, draft_id)
        if draft is None:
            return
        for asset, block, order in _waiting(session, draft, lock=True):
            state = _state(block, order)
            needs_preview = state in (UNSENT, PARKED, QUEUED, VENDOR_FAILED)
            if needs_preview and draft_expired(block, moment.timestamp()):
                if order.job["status"] == "queued":
                    _cancel_queued_job(session, order, moment)
                _give_back(session, asset, block, order, DRAFT_EXPIRED_TEXT, moment)
            elif expired_only:
                continue
            elif give_back_only:
                if state == PARKED:
                    _cancel_queued_job(session, order, moment)
                if state in _REFUNDABLE:
                    _give_back(session, asset, block, order, FINAL_FAILED_TEXT, moment)
            elif state == KEPT:
                asset.params = {
                    **dict(asset.params or {}),
                    "draft": {**block, "status": DRAFT_RENDERING, "error": None},
                }
                _wake(session, order)
            elif state == PARKED:
                _wake(session, order)
            elif (
                state == UNSENT
                and order.job["final_attempt"] + 1 - cancelled_unsent(session, order.job)
                < MAX_FINAL_ATTEMPTS
            ):
                created = block.get("created_at")
                order_new_attempt(
                    session,
                    draft=draft,
                    asset=asset,
                    previous=order.job,
                    when=moment,
                    deadline=(
                        deadline_for_preview(created)
                        if isinstance(created, int | float) and not isinstance(created, bool)
                        else None
                    ),
                )
            elif state in (UNSENT, VENDOR_FAILED):
                _give_back(session, asset, block, order, FINAL_FAILED_TEXT, moment)


def _cancel_queued_job(session: Session, order: FinalOrder, now: datetime) -> None:
    session.execute(
        text("""
        UPDATE creative_jobs SET status = 'cancelled', finished_at = :now WHERE id = :j
    """),
        {"j": order.job["id"], "now": now},
    )


def refundable_stranded(session: Session, draft: orm.ContentDraft) -> frozenset[UUID]:
    """The videos whose stranded final still holds seconds that go back: never sent, parked
    or failed at the vendor — never a kept one, which is paid. Reads only."""
    return frozenset(
        asset.id
        for asset, block, order in _waiting(session, draft)
        if _state(block, order) in _REFUNDABLE
    )


def _wake(session: Session, order: FinalOrder) -> None:
    session.execute(
        text("""
        UPDATE creative_pipeline_runs SET dirty_version = dirty_version + 1
        WHERE draft_id = :d AND revision = :r AND phase = :p
    """),
        {"d": order.job["draft_id"], "r": order.revision, "p": order.phase},
    )


def _give_back(
    session: Session,
    asset: orm.ImageAsset,
    block: Mapping[str, Any],
    order: FinalOrder,
    error: str,
    now: datetime,
) -> None:
    asset.params = {
        **dict(asset.params or {}),
        "draft": {**block, "status": DRAFT_FAILED, "error": error},
    }
    refund_final_in_session(
        session,
        draft_id=order.job["draft_id"],
        revision=order.revision,
        reason="draft_expired" if error == DRAFT_EXPIRED_TEXT else "final_failed",
        asset_ids=(asset.id,),
        now=now,
    )


def has_queue(service: Any) -> bool:
    """Finals are jobs in Postgres; without the queue nothing here may open it."""
    from qualify_api.creative.service import PostgresContentRepository  # noqa: PLC0415

    return bool(getattr(service.dispatcher, "supports_deferred_final", False)) and isinstance(
        service.repository, PostgresContentRepository
    )


def _release_expired(repository: Any, *, tenant_id: UUID, draft_id: UUID) -> None:
    """The finals ordered at the piece's own revision, its parts' and its AI scenes' too,
    whose preview is too old to order them again: `failed` with their seconds back. Of an
    APPROVED piece only: before that nothing was charged for them. A final the vendor has,
    or may have, or whose paid file is kept, is left as it is."""
    with tenant_unit_of_work(tenant_id), tenant_session(tenant_id) as session:
        draft = lock_piece(session, draft_id)
        if draft is None or draft.status != APPROVED:
            return
        children = session.scalars(
            select(orm.ContentDraft.id)
            .where(
                orm.ContentDraft.parent_draft_id == draft_id,
                orm.ContentDraft.part_removed_at.is_(None),
                orm.ContentDraft.status == APPROVED,
            )
            .order_by(orm.ContentDraft.part_index, orm.ContentDraft.id)
        ).all()
        for piece_id in (draft_id, *children):
            piece = draft if piece_id == draft_id else lock_piece(session, piece_id)
            if piece is None or piece.status != APPROVED:
                continue
            paid = unclosed_blocks(session, piece_id)  # m-25406905: never given back here
            for asset in repository.draft_videos_for(tenant_id=tenant_id, draft_id=piece_id):
                if asset.id in paid:
                    continue
                block = draft_state(asset.params) or {}
                if not (final_retryable(block, approved=True) and preview_expired(block)):
                    continue
                order = last_order(
                    session, draft_id=piece_id, asset_id=asset.id, position=asset.position
                )
                if order is not None and block.get("status") != DRAFT_FAILED:
                    if piece.parent_draft_id is None and order.revision < piece.revision:
                        continue  # `release_stranded` decided it
                    if order.doubt or order.kept or order.job["status"] in ("claimed", "submitted"):
                        continue
                    if order.job["status"] == "queued" and order.job["vendor_task_id"]:
                        continue  # m-25419928: asked already, its worker only brings the file
                repository.set_video_draft(
                    tenant_id=tenant_id,
                    asset_id=asset.id,
                    changes={"status": DRAFT_FAILED, "error": DRAFT_EXPIRED_TEXT},
                )


def keeps_expired_refund(method: Callable[..., Any]) -> Callable[..., Any]:
    """Outside `transactional_dispatch`, whose rollback on `DraftExpired` would also undo
    the seconds given back: they are given back again on their own, whichever revision
    ordered them (`release_stranded` for an earlier one, `_release_expired` for the rest)."""

    @wraps(method)
    def call(self: Any, *args: Any, **kwargs: Any) -> Any:
        from qualify_api.creative.service import DraftExpired  # noqa: PLC0415

        try:
            return method(self, *args, **kwargs)
        except DraftExpired:
            if has_queue(self):
                release_stranded(
                    tenant_id=kwargs["tenant_id"], draft_id=kwargs["draft_id"], expired_only=True
                )
                _release_expired(
                    self.repository, tenant_id=kwargs["tenant_id"], draft_id=kwargs["draft_id"]
                )
            raise

    return call


def unclosed_blocks(session: Session, draft_id: UUID) -> dict[UUID, dict[str, Any]]:
    """m-25406905, m-25419928: of an APPROVED piece, the finals the vendor finished and the
    worker gave up closing: paid, so never given back here nor asked again. Shown as still on
    their way (`FINAL_RECOVERING`) until `final_recovery` brings their file or, past its days,
    marks them `failed` with their seconds back. A kept one of an earlier revision is not one:
    `release_stranded` finishes it. Reads only."""
    found: dict[UUID, dict[str, Any]] = {}
    for asset, block, order, revision in _waiting_orders(session, draft_id):
        if order.job["status"] != "failed":
            continue
        if order.revision < revision and _state(block, order) == KEPT:
            continue
        paid_and_done = order.job["vendor_task_id"] and order.job["last_error"] == FINISH_FAILED
        if paid_and_done or order.kept or kept_raw_final(block) is not None:
            found[asset.id] = _on_its_way(block)
    return found


def live_blocks(session: Session, draft_id: UUID) -> dict[UUID, dict[str, Any]]:
    """m-25419928: of an APPROVED piece, the finals that aged with the worker, the vendor or
    the queue still on them. No tap moves one, so the screen offers none. Not one whose
    preview is too old and was never asked for: a tap gives its seconds back. For the screen
    only: `unclosed_blocks` is what must never be given back. Reads only."""
    return {
        asset.id: _on_its_way(block)
        for asset, block, order, _ in _waiting_orders(session, draft_id)
        if final_stale(block)
        and (order.job["vendor_task_id"] or order.doubt or not draft_expired(block))
        and (
            order.pending
            or order.job["status"] in ("claimed", "submitted")
            or (order.job["status"] == "queued" and order.job["not_before"] < _PARKED)
        )
    }


def coming_blocks(session: Session, draft_id: UUID) -> dict[UUID, dict[str, Any]]:
    """Every final the screen shows on its way whatever its age. Reads only."""
    return {**live_blocks(session, draft_id), **unclosed_blocks(session, draft_id)}


def _on_its_way(block: Mapping[str, Any]) -> dict[str, Any]:
    return {
        **block,
        "status": DRAFT_RENDERING,
        "error": None,
        "rendering_at": None,
        "final_nightly": False,
        FINAL_RECOVERING: True,
    }


def _waiting_orders(
    session: Session, draft_id: UUID
) -> list[tuple[orm.ImageAsset, dict[str, Any], FinalOrder, int]]:
    """The visible videos of an APPROVED piece that wait for a final, with its last order,
    and the piece's revision."""
    draft = session.get(orm.ContentDraft, draft_id)
    if draft is None or draft.status != APPROVED:
        return []
    found = []
    for asset in session.scalars(
        select(orm.ImageAsset).where(
            orm.ImageAsset.draft_id == draft_id,
            visible_version(orm.ImageAsset),
            orm.ImageAsset.params["draft"]["status"].astext.in_(
                (DRAFT_FINAL_SCHEDULED, DRAFT_RENDERING)
            ),
        )
    ):
        order = last_order(session, draft_id=draft.id, asset_id=asset.id, position=asset.position)
        if order is not None:
            found.append((asset, dict(draft_state(asset.params) or {}), order, draft.revision))
    return found


def shown_blocks(session: Session, draft_id: UUID) -> dict[UUID, dict[str, Any]]:
    """What the screen says of the finals an earlier revision ordered. Of an APPROVED piece,
    the stranded ones, instead of «Preparando» for ever: `failed`, so «Reintentar» lights, or
    in review when nobody knows whether the vendor took it. Of one waiting for approval
    again, whether they are under way or were left behind (`_shown_unapproved`). Reads only."""
    draft = session.get(orm.ContentDraft, draft_id)
    if draft is None or draft.status not in (APPROVED, GENERATED):
        return {}
    waiting = [
        (asset, block, order, _state(block, order))
        for asset, block, order in _waiting(session, draft)
    ]
    if draft.status == GENERATED:
        return _shown_unapproved(waiting)
    shown = {}
    for asset, block, order, state in waiting:
        if state == DOUBT and order.job["status"] == "failed":
            shown[asset.id] = {
                **block,
                "status": DRAFT_FAILED,
                "error": UNCERTAIN_VIDEO_TEXT,
                "failure_reason": "submission_uncertain",
            }
        elif state in _STRANDED:
            # no date: an old preview would hide the button that gives its seconds back
            shown[asset.id] = {
                **block,
                "status": DRAFT_FAILED,
                "error": FINAL_STALE_TEXT,
                "created_at": None,
            }
    return {**live_blocks(session, draft_id), **shown, **unclosed_blocks(session, draft_id)}


def _shown_unapproved(
    waiting: list[tuple[orm.ImageAsset, dict[str, Any], FinalOrder, str]],
) -> dict[UUID, dict[str, Any]]:
    """Marks for the screen's words; a final in doubt is left as it is, and then no other
    is said to be under way (the piece has one note)."""
    underway = all(state in (LIVE, QUEUED) for *_, state in waiting)
    shown = {}
    for asset, block, _, state in waiting:
        if state in _STRANDED:
            shown[asset.id] = {
                **block,
                "status": DRAFT_FAILED,
                "error": FINAL_LEFT_BEHIND_MARK,
                "created_at": None,
            }
        elif underway:
            shown[asset.id] = {**block, "error": FINAL_UNDERWAY_MARK}
    return shown


def with_shown_block(params: Any, block: Mapping[str, Any] | None) -> Any:
    return params if block is None else {**dict(params or {}), "draft": dict(block)}
