"""Final-review panel's real, tenant-scoped reads and explicit human commands."""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

from qualify_api.creative.composition import production_content_service
from qualify_api.creative.draft_mode import draft_state, draft_summary, final_retryable
from qualify_api.creative.failed_final_discard import (
    discarded_seconds,
    failed_final_discardable,
    made_of_parts,
)
from qualify_api.creative.final_orders import shown_blocks, with_shown_block
from qualify_api.creative.final_review import FinalIdentity, final_confirmed, review_candidates
from qualify_api.creative.models import ContentDraft, ImageAsset
from qualify_api.creative.part_final import JOIN_FINAL_PENDING, JOIN_PARTS_CHANGED_TEXT
from qualify_api.creative.pieces import final_failed_piece
from qualify_api.planner.composition import tenant_timezone
from qualify_api.planner.models import CalendarEvent
from qualify_api.tenancy.models import TenantMember
from qualify_shared.db.session import tenant_session
from sqlalchemy import select, text

from .creative_provider import (
    clip_final_video,
    closed_final_video,
    dead_final_video,
    recovering_final_video,
)
from .creative_vm import (
    VIDEO_FAILED,
    VideoDraftVM,
    previews_short_text,
    renewal_day_label,
)
from .discard_dialog import discard_done_text
from .final_review_vm import (
    PANEL_DISCARDED,
    PARTS_CHANGED_REVIEW_TEXT,
    REJOINING_CHARGED_TEXT,
    REJOINING_TEXT,
    FinalPanelVM,
    FinalVideoVM,
    another_version_use,
    confirmation_note,
    final_state,
    next_label,
    other_version_pending,
)
from .final_video_card_provider import read_card
from .final_video_vm import JOINING, REJOINING
from .planner_vm import time_label_12h
from .r2_media import issue_view_path
from .review_links import review_href

logger = logging.getLogger(__name__)


def candidate_ids(tenant_id: UUID) -> tuple[str, ...]:
    return tuple(str(value) for value in review_candidates(tenant_id=tenant_id))


def event_piece(tenant_id: UUID, event_id: UUID) -> UUID | None:
    with tenant_session(tenant_id) as session:
        return session.scalar(select(CalendarEvent.post_id).where(CalendarEvent.id == event_id))


def _charges_again(tenant_id: UUID, piece_id: UUID) -> bool:
    """Whether approving this video by parts again would use seconds of the month."""
    found = production_content_service().parts_approval_videos(
        tenant_id=tenant_id, parent_id=piece_id
    )
    return found is not None and found[0] > 0


def rejoining_text(tenant_id: UUID, piece_id: UUID) -> str:
    charged = _charges_again(tenant_id, piece_id)
    return REJOINING_CHARGED_TEXT if charged else REJOINING_TEXT


def parts_changed_text(tenant_id: UUID, piece_id: UUID) -> str:
    charged = _charges_again(tenant_id, piece_id)
    return JOIN_PARTS_CHANGED_TEXT if charged else PARTS_CHANGED_REVIEW_TEXT


def parts_note(tenant_id: UUID, piece_id: UUID) -> str:
    """m-25434911: what «Revisa el video» says of a video by parts that went back to
    review: `rejoining_text` only while its parts are being joined, else the words its own
    card says (`final_video_card`). "" = nothing of its own (the new preview is there)."""
    read = read_card(tenant_id, piece_id)
    if read is None:
        return ""
    if read.state in (JOINING, REJOINING):
        return rejoining_text(tenant_id, piece_id)
    card = read.vm
    return (
        card.status_text
        or card.creating_text
        or card.unmade_text
        or card.expired_text
        or card.approve_hint
    )


def load_final_panel(
    tenant_id: UUID,
    piece_id: UUID,
    user_id: UUID,
    *,
    now: datetime | None = None,
    failed_only: bool = False,
) -> tuple[FinalPanelVM, tuple[FinalIdentity, ...]]:
    """The panel of one piece. `failed_only`: «Revisar el siguiente» walks, and counts,
    only the pieces whose final failed (the owner came from Inicio's notice)."""
    at = now or datetime.now(UTC)
    service = production_content_service()
    with tenant_session(tenant_id) as session:
        piece = session.get(ContentDraft, piece_id)
        if piece is None:
            raise ValueError("No encontramos esta publicación en tu negocio.")
        title, status, brand_id = piece.title or "Tu publicación", piece.status, piece.brand_id
        assets = list(
            session.scalars(
                select(ImageAsset)
                .where(ImageAsset.draft_id == piece_id)
                .order_by(ImageAsset.position)
            )
        )
        # m-25418467: an approved piece's finals nobody is making, as its own page shows them
        waiting = status == "approved" and any(
            (draft_state(asset.params) or {}).get("status") in ("final_scheduled", "rendering")
            for asset in assets
        )
        shown = shown_blocks(session, piece_id) if waiting else {}
        params = [with_shown_block(asset.params, shown.get(asset.id)) for asset in assets]
        keys = [asset.object_key for asset in assets if draft_state(asset.params)]
        events = list(
            session.scalars(
                select(CalendarEvent)
                .where(CalendarEvent.post_id == piece_id, CalendarEvent.status == "scheduled")
                .order_by(CalendarEvent.scheduled_at)
            )
        )
        dates = [event.scheduled_at for event in events]
        event_id = str(events[0].id) if events else ""
        member = session.scalar(select(TenantMember).where(TenantMember.user_id == user_id))
        approver = member is not None and member.role in {"owner", "admin"}
        state = draft_summary(params, approved=status == "approved")[0]
        if status in {"drafting", "generated"}:
            state = "other_version"
        elif state == "final" and any(
            not final_confirmed(asset.params, object_key=asset.object_key, revision=piece.revision)
            for asset in assets
            if draft_state(asset.params)
        ):
            state = "final_ready"
        nightly = any((draft_state(param) or {}).get("final_nightly") for param in params)
        # m-25434911: until its parts are joined again, the failed join still says why
        changed = any(
            (draft_state(asset.params) or {}).get("join_parts_changed")
            and asset.version_id == piece.active_version_id
            for asset in assets
        )
        parts_changed = changed and status == "generated"
    if status == "rejected":
        others = _others(tenant_id, piece_id, failed_only=failed_only)
        return FinalPanelVM(
            title=title,
            state=PANEL_DISCARDED,
            note=discard_done_text(*_discarded_seconds(tenant_id, piece_id)),
            date_note="",
            next_count=len(others),
            next_label=next_label(len(others)),
            always_next=failed_only and bool(others),
        ), ()
    zone = ZoneInfo(tenant_timezone(tenant_id))
    local = at.astimezone(zone)
    earliest = dates[0].astimezone(zone) if dates else None
    overdue = any(moment <= at < moment + timedelta(hours=24) for moment in dates)
    expired = bool(dates) and all(moment + timedelta(hours=24) <= at for moment in dates)
    day = (
        ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo")[
            earliest.weekday()
        ]
        + f" {earliest.day}"
        if earliest
        else ""
    )
    hour = time_label_12h(earliest) if earliest else ""
    # an approved Clip with AI children: the server's own state and words, over the
    # draft summary (which does not know that block)
    clip = clip_final_video(
        tenant_id, piece_id, params, approved=status == "approved"
    ) or closed_final_video(tenant_id, piece_id, params, approved=status == "approved")
    clip = clip or dead_final_video(params, approved=status == "approved")
    clip = clip or recovering_final_video(params, approved=status == "approved")
    if clip is not None:
        state = clip.state
    badge, tone, note = final_state(
        state,
        nightly=nightly,
        during_night=local.hour < 6,
        overdue=overdue,
        expired=expired,
        hour=hour,
        lost=clip is not None and clip.no_final,
    )
    clip_note = ""
    if clip is not None:
        if expired or overdue:  # that the publication missed its time is said first
            # a final being made is already said by those words
            if state not in ("rendering", "final_scheduled"):
                clip_note = clip.note
        else:
            badge, tone, note = clip.badge, clip.tone, clip.note
    joining_note = parts_note(tenant_id, piece_id) if parts_changed else ""
    note = joining_note or note
    if changed and status == "approved":  # «Intentar de nuevo» takes it back to review
        if expired or overdue:  # that the publication missed its time is said first
            clip_note = parts_changed_text(tenant_id, piece_id)
        else:
            note = parts_changed_text(tenant_id, piece_id)
    manifest: tuple[FinalIdentity, ...] = ()
    if state in {"final_ready", "final"} and approver:
        manifest = service.review_final(tenant_id=tenant_id, draft_id=piece_id, user_id=user_id)
        keys = [item.object_key for item in manifest]
    videos = tuple(
        FinalVideoVM(issue_view_path(tenant_id, key, "video", "video/mp4"), f"Video {index + 1}")
        for index, key in enumerate(keys)
        if key and state != "other_version"
    )
    balance = service.creations_balance(tenant_id=tenant_id, brand_id=brand_id)
    left = balance.videos_left if balance is not None else None
    previews = balance.previews_left if balance is not None else None
    # ADR 44 F1 = (b): another version uses its own requested seconds when approved
    need = _another_seconds(service, tenant_id, piece_id) if balance is not None else 0
    can_another = (
        approver
        and state in {"final_ready", "final"}
        and (left is None or left >= max(need, 1))
        and (previews is None or previews > 0)
    )
    remaining = _others(tenant_id, piece_id, failed_only=failed_only)
    pending = other_version_pending(
        day=day,
        hour=hour,
        today=bool(earliest and earliest.date() == local.date()),
        dates=len(dates),
    )
    date_note = f"Sale el {day} a las {hour.rstrip(chr(46))}." if earliest else "Todavía sin fecha"
    can_discard = _can_discard(tenant_id, piece_id, status, params, clip)
    return FinalPanelVM(
        piece_id=str(piece_id),
        title=title,
        state=state,
        badge=badge,
        tone=tone,
        note=note,
        clip_note=clip_note,
        create_another=clip is not None and clip.final_expired and not clip.can_retry,
        videos=videos,
        date_note=date_note,
        can_confirm=bool(manifest) and state == "final_ready" and not expired,
        can_retry=approver
        and (
            clip.can_retry
            if clip is not None
            else state == "failed"
            and any(
                final_retryable(draft_state(param), at.timestamp(), approved=True)
                # m-25434896: a video by parts with a failed part says nothing of it in
                # its own block; no `clip` here means the piece's page offers the retry
                or (draft_state(param) or {}).get("status") == JOIN_FINAL_PENDING
                for param in params
            )
        ),
        failed_parts=clip.failed_parts if clip is not None else "",
        can_another=can_another,
        can_discard=can_discard,
        discard_gives_back=can_discard and _made_of_parts(tenant_id, piece_id),
        another_note=(
            another_version_use(
                left,
                quota=balance.video_quota,
                renews=renewal_day_label(balance.renews_on),
                seconds=need,
            )
            if left is not None and balance is not None and (previews is None or previews > 0)
            else previews_short_text(
                1,
                balance.previews_left,
                balance.preview_quota,
                renews=renewal_day_label(balance.renews_on),
            )
            if balance is not None and previews is not None and previews <= 0
            else ""
        ),
        confirm_label="Confirmar y publicar ahora" if overdue else "Confirmar video",
        confirmed_note=confirmation_note(dates=len(dates), day=day, hour=hour),
        reschedule_href=review_href(str(piece_id)),
        event_id=event_id,
        next_count=len(remaining),
        next_label=next_label(len(remaining)),
        always_next=failed_only and bool(remaining),
        other_version_pending=(
            (joining_note if joining_note and not dates else pending)
            if state == "other_version"
            else ""
        ),
    ), manifest


def _others(tenant_id: UUID, piece_id: UUID, *, failed_only: bool) -> list[str]:
    """The videos «Revisar el siguiente» walks after this one."""
    candidates = (failed_candidate_ids if failed_only else candidate_ids)(tenant_id)
    return [value for value in candidates if value != str(piece_id)]


def _can_discard(
    tenant_id: UUID,
    piece_id: UUID,
    status: str,
    params: list[dict | None],
    clip: VideoDraftVM | None,
) -> bool:
    """m-25406906: the card's own rule (`failed_final_discardable`), asked only when a
    final failed. A failed read offers nothing."""
    # a video by parts waiting for its join says nothing of a part that failed: the
    # server's rule is asked for it too (m-25434896)
    failed = (clip is not None and clip.state == VIDEO_FAILED) or any(
        (draft_state(param) or {}).get("status")
        in ("failed", "clip_final_failed", JOIN_FINAL_PENDING)
        for param in params
    )
    if status != "approved" or not failed:
        return False
    try:
        return piece_id in failed_final_discardable(tenant_id=tenant_id, draft_ids=[piece_id])
    except Exception as exc:  # noqa: BLE001 — the panel still opens, without «Descartar»
        logger.warning("final panel discard not read (%s)", type(exc).__name__)
        return False


def _made_of_parts(tenant_id: UUID, piece_id: UUID) -> bool:
    try:
        return piece_id in made_of_parts(tenant_id=tenant_id, draft_ids=[piece_id])
    except Exception as exc:  # noqa: BLE001 — the dialog only says less
        logger.warning("parts of a video not read (%s)", type(exc).__name__)
        return False


def _discarded_seconds(tenant_id: UUID, piece_id: UUID) -> tuple[int, int]:
    try:
        return discarded_seconds(tenant_id=tenant_id, draft_id=piece_id)
    except Exception as exc:  # noqa: BLE001 — the panel still says it was discarded
        logger.warning("discarded seconds not read (%s)", type(exc).__name__)
        return 0, 0


def _another_seconds(service: Any, tenant_id: UUID, piece_id: UUID) -> int:
    """The seconds one more version of the piece uses at approval (0 when unknown: the
    ledger still refuses what the month cannot pay)."""
    try:
        return int(service.video_seconds_of(tenant_id=tenant_id, draft_id=piece_id))
    except Exception:  # noqa: BLE001 — a hint for the owner, never a reason to fail
        return 0


def confirm_review(
    tenant_id: UUID, piece_id: UUID, user_id: UUID, manifest: tuple[FinalIdentity, ...]
) -> None:
    production_content_service().confirm_final(
        tenant_id=tenant_id, draft_id=piece_id, user_id=user_id, expected=manifest
    )


def retry_review(tenant_id: UUID, piece_id: UUID) -> str:
    """Order again the finals that failed; returns what it did (`DraftDetail.final_retry`)."""
    detail = production_content_service().retry_final(tenant_id=tenant_id, draft_id=piece_id)
    return detail.final_retry or ""


def request_another(tenant_id: UUID, piece_id: UUID, user_id: UUID) -> None:
    service = production_content_service()
    with tenant_session(tenant_id) as session:
        draft = session.get(ContentDraft, piece_id)
        member = session.scalar(select(TenantMember).where(TenantMember.user_id == user_id))
        if draft is None or member is None or member.role not in {"owner", "admin"}:
            raise PermissionError("Solo los dueños y administradores pueden pedir otra versión.")
        brand_id = draft.brand_id
    balance = service.creations_balance(tenant_id=tenant_id, brand_id=brand_id)
    if balance is not None and balance.previews_left < 1:
        raise ValueError(
            previews_short_text(
                1,
                balance.previews_left,
                balance.preview_quota,
                renews=renewal_day_label(balance.renews_on),
            )
        )
    need = _another_seconds(service, tenant_id, piece_id) if balance is not None else 0
    if balance is not None and balance.videos_left < max(need, 1):
        raise ValueError(
            another_version_use(
                balance.videos_left,
                quota=balance.video_quota,
                renews=renewal_day_label(balance.renews_on),
                seconds=need,
            )
        )
    service.reject(
        tenant_id=tenant_id,
        draft_id=piece_id,
        user_id=user_id,
        reason="otra versión del video final",
        regenerate=True,
    )


def failed_candidate_ids(tenant_id: UUID) -> tuple[str, ...]:
    with tenant_session(tenant_id) as session:
        values = session.scalars(
            select(ContentDraft.id)
            # the same rule Inicio counts with, so the notice and this list cannot differ
            .where(text(final_failed_piece(ContentDraft.__tablename__)))
            .order_by(ContentDraft.id)
        )
        return tuple(str(value) for value in values)


def pending_version_note(tenant_id: UUID, piece_id: UUID) -> str:
    with tenant_session(tenant_id) as session:
        dates = list(
            session.scalars(
                select(CalendarEvent.scheduled_at)
                .where(CalendarEvent.post_id == piece_id, CalendarEvent.status == "scheduled")
                .order_by(CalendarEvent.scheduled_at)
            )
        )
    local = datetime.now(UTC).astimezone(ZoneInfo(tenant_timezone(tenant_id)))
    first = dates[0].astimezone(local.tzinfo) if dates else None
    day = (
        ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo")[first.weekday()]
        + f" {first.day}"
        if first
        else ""
    )
    if first is not None and first <= local < first + timedelta(hours=24):
        return f"No salió a las {time_label_12h(first)} porque falta que confirmes el video."
    return other_version_pending(
        day=day,
        hour=time_label_12h(first) if first else "",
        dates=len(dates),
        today=bool(first and first.date() == local.date()),
    )
