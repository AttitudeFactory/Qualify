"""A creation that was not delivered: its failure and its refund, always together (CREAR-5).

The outcome of a run is written first — spend, version, files, why it failed — and only the
status and the refund go in a SAVEPOINT (`with_refund`). When the refund cannot be saved, the
rest still commits and the draft stays `drafting` and charged: the `failed` version of its
current revision is what says it is owed (`recorded_failure`). Whoever comes next, the worker's
next pass or the reaper, settles it from that version (`settle_recorded`) with the real reason,
without running anything again. A kept version settled late also undoes the owner's change that
did not come out (m-25388633), in the same write."""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

from pydantic import ValidationError
from qualify_creative.enums import ContentKind, FailureReason
from qualify_creative.schemas import OwnerRebuild
from sqlalchemy import literal, select

from qualify_api.creative import models as orm
from qualify_api.creative.fsm import DRAFTING, FAILED, GENERATED, DraftTrigger, apply_transition

logger = logging.getLogger(__name__)

#: How the note of a regeneration that kept the previous version starts.
KEPT_PREVIOUS_PREFIX = "La nueva versión no se pudo generar:"
KEPT_NOTE_END = ". Se mantiene la versión anterior"


class OutcomeNotSaved(Exception):
    """The connection broke while a refund was written: NOTHING of the outcome was saved, so
    the same write is tried again whole.

    Limit: only `ContentService._finish_generation` tries it again, and only when it owns the
    transaction. Without a queue, an outcome whose connection breaks in `update_status`, or
    inside the unit of work of `_keep_previous_version`, is not written: the reaper fails that
    draft as `timeout`. In the queue the run stays undone and its next pass writes it."""


def with_refund(session: Any, write: Callable[[], None], what: object) -> bool:
    """`write` — a failure and its refund — whole or not at all, without touching what the
    transaction already wrote. False when it could not be saved."""
    session.flush()  # an error of what was written before is not the refund's
    try:
        with session.begin_nested():
            write()
            session.flush()
    except Exception as exc:
        try:
            session.scalar(select(literal(1)))
        except Exception:
            raise OutcomeNotSaved(str(what)) from exc
        logger.exception("%s: its refund could not be saved; not marked failed yet", what)
        return False
    return True


def give_back_undelivered(session: Any, draft: orm.ContentDraft) -> None:
    """A generation that ends without a new version — the draft `failed`, or the previous
    version kept — gives its creations back in the SAME transaction that writes that outcome.
    Only this revision's row, and only while it is `charged`: a second call turns nothing, a
    delivered revision is never touched.

    m-25142725, m-25389799, m-25420979: a failed Clip also gives back the vistas previas of its
    children, only for what the owner never got. m-25205601 (D7): never for a failed try."""
    from qualify_api.creative.creations import (  # noqa: PLC0415
        refund_clip_previews_in_session,
        refund_in_session,
    )

    session.flush()
    reason = draft.failure_reason
    refund_in_session(session, ((draft.id, draft.revision),), reason or "kept_previous_version")
    if draft.status == FAILED and draft.parent_draft_id is None and draft.try_key is None:
        refund_clip_previews_in_session(session, draft.id, reason or "clip_failed", ai_parts=True)


def settle_undelivered(
    session: Any,
    draft: orm.ContentDraft,
    *,
    status: str,
    reason: str | None,
    detail: str | None,
    undo: bool = False,
) -> bool:
    """The draft's outcome and its refund — with `undo`, also the owner's change that did not
    come out. False: it stays `drafting` and charged."""

    def write() -> None:
        draft.status = status
        draft.failure_reason = reason
        draft.failure_detail = detail
        if status == FAILED:  # m-25437694: «Por aprobar» dates the failure by it
            draft.updated_at = datetime.now(UTC)
        give_back_undelivered(session, draft)
        if undo:
            undo_owner_rebuild(session, draft)

    return with_refund(session, write, f"draft {draft.id}")


def record_failure(session: Any, draft: orm.ContentDraft, reason: str | None) -> None:
    """Keep why a draft failed, when its refund could not be saved and its run left no
    version of this revision."""
    if session.scalar(_version_of(draft)) is None:
        session.add(
            orm.PieceVersion(
                id=uuid4(),
                tenant_id=draft.tenant_id,
                brand_id=draft.brand_id,
                draft_id=draft.id,
                revision=draft.revision,
                status="failed",
                model_id="",
                pipeline_version=draft.pipeline_version,
                requires_ai_disclosure=draft.requires_ai_disclosure,
                spent_usd=0,
                failure_reason=reason,
                brief_id=draft.brief_id,
            )
        )


def recorded_failure(session: Any, draft: orm.ContentDraft) -> orm.PieceVersion | None:
    """The version of a run that ended without delivering while its draft is still
    `drafting`: every new run has a new revision, so it is this one's, owed its refund."""
    if draft.status != DRAFTING or draft.media_purged_at is not None:
        return None
    return session.scalar(_version_of(draft).where(orm.PieceVersion.status == "failed"))


def settle_recorded(session: Any, draft: orm.ContentDraft) -> bool | None:
    """Settle a failure recorded without its refund, from its own version. None: there is
    none; False: the refund still cannot be saved. The draft's row is locked by the caller."""
    version = recorded_failure(session, draft)
    if version is None:
        return None
    if (version.failure_detail or "").startswith(KEPT_PREVIOUS_PREFIX):
        kept = True
        status, reason = apply_transition(DRAFTING, DraftTrigger.GENERATE_OK), None
    else:
        kept = False
        reason = version.failure_reason or FailureReason.PROVIDER_ERROR.value
        status = apply_transition(DRAFTING, DraftTrigger.GENERATE_FAIL, failure_reason=reason)
    if not settle_undelivered(
        session, draft, status=status, reason=reason, detail=version.failure_detail, undo=kept
    ):
        return False
    wake_after(session, draft)
    return True


def undone_note(kept_note: str) -> str:
    """The note of a kept version whose change was undone too, with its same reason."""
    reason = kept_note.split(KEPT_NOTE_END)[0][:340]
    return (
        f"{reason}. Tu video y tu texto siguen como antes del cambio. Para intentarlo otra "
        "vez, vuelve a hacer el cambio."
    )


def restore_brief_in_session(
    session: Any, draft: orm.ContentDraft, *, revision: int, brief_id: UUID, note: str
) -> bool:
    """`restore_brief` on a draft whose row the caller holds locked."""
    if draft.revision != revision or draft.status != GENERATED or draft.active_version_id is None:
        return False
    shown = session.get(orm.PieceVersion, draft.active_version_id)
    if shown is None or shown.revision == revision:
        return False
    previous = session.get(orm.ContentBrief, brief_id)  # RLS: this business's
    if previous is None or previous.brand_id != draft.brand_id:
        return False
    draft.brief_id = brief_id
    draft.failure_detail = note
    return True


def undo_owner_rebuild(session: Any, draft: orm.ContentDraft) -> None:
    """What `ContentService._keep_previous_version` undoes, for a kept version settled later:
    the Clip's brief and its parts' kept intervals back to those before the change, so asking
    it again builds it again (m-25388633). A mark that cannot be read undoes nothing."""
    if draft.parent_draft_id is not None or draft.try_key is not None:
        return
    brief = session.get(orm.ContentBrief, draft.brief_id)
    stored = (brief.media or {}).get("owner_rebuild") if brief is not None else None
    if stored is None or brief.kind != ContentKind.CLIP.value:
        return
    try:
        mark = OwnerRebuild.model_validate(stored)
    except ValidationError:
        logger.exception("draft %s: change mark unreadable, nothing is undone", draft.id)
        return
    if (
        not mark.restore_on_failure
        or mark.previous_brief_id is None
        or not restore_brief_in_session(
            session,
            draft,
            revision=mark.revision,
            brief_id=mark.previous_brief_id,
            note=undone_note(draft.failure_detail or ""),
        )
    ):
        return
    from qualify_api.creative.clip_ai_parts import restore_part_trim_in_session  # noqa: PLC0415

    for trim in mark.trims:
        restore_part_trim_in_session(
            session, asset_id=trim.asset_id, start_s=trim.start_s, end_s=trim.end_s
        )


def wake_after(session: Any, draft: orm.ContentDraft) -> None:
    """What waits for this draft goes on: the «Sigue a la anterior» try after it
    (m-25205601, D15) and the video by parts it belongs to."""
    if draft.try_key is not None:
        from qualify_api.creative.part_extend import release_next_try_extend  # noqa: PLC0415

        session.flush()
        release_next_try_extend(session, draft.id)
    if draft.parent_draft_id is not None:
        from qualify_api.creative.parts import mark_parent_dirty  # noqa: PLC0415

        mark_parent_dirty(session, draft.id)


def settle_recorded_failure(session: Any, *, draft_id: UUID, revision: int) -> bool | None:
    """`settle_recorded` for one run of a draft, taking its row lock only when it is owed."""
    draft = session.get(orm.ContentDraft, draft_id)
    if draft is None or draft.revision != revision or recorded_failure(session, draft) is None:
        return None
    # NO KEY: a failed Clip locks its children next, and a settling child references it
    draft = session.get(
        orm.ContentDraft, draft_id, with_for_update={"key_share": True}, populate_existing=True
    )
    if draft is None or draft.revision != revision:
        return None
    return settle_recorded(session, draft)


def _version_of(draft: orm.ContentDraft) -> Any:
    return select(orm.PieceVersion).where(
        orm.PieceVersion.draft_id == draft.id, orm.PieceVersion.revision == draft.revision
    )
