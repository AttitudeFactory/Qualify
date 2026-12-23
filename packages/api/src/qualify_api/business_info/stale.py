"""The unpublished pieces whose picture still shows the old hours or address (m-25017300).

Read only: nothing is changed, unscheduled or published. A piece counts when the current
layer of any of its files carries an `hours` or `location` block whose value is not the one
a piece made today would print. What is written in the text itself is not looked at.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from uuid import UUID

from qualify_shared.db import tenant_session
from sqlalchemy import select


@dataclass(frozen=True)
class StaleCounts:
    """Each piece once: scheduled, else approved, else waiting for approval."""

    week: int = 0
    pending: int = 0
    approved: int = 0

    @property
    def total(self) -> int:
        return self.week + self.pending + self.approved


@dataclass(frozen=True)
class StalePieces:
    hours: StaleCounts = StaleCounts()
    location: StaleCounts = StaleCounts()


def outdated_kinds(
    specs: Iterable[Mapping[str, object]], *, hours: str | None, location: str | None
) -> set[str]:
    """Which of «hours» / «location» these layer specs print with a value other than today's."""
    today = {"hours": hours, "location": location}
    found: set[str] = set()
    for spec in specs:
        for block in spec.get("info_blocks") or ():
            kind = block.get("kind")
            if kind in today and block.get("value") != today[kind]:
                found.add(kind)
    return found


def bucket(status: str, event_statuses: set[str]) -> str:
    """Where the owner finds the piece: "week", "approved", "pending", or "" when it is
    published (or on its way) with nothing else scheduled."""
    if "scheduled" in event_statuses:
        return "week"
    if event_statuses & {"published", "publishing"}:
        return ""
    return "pending" if status == "generated" else "approved"


def stale_pieces(tenant_id: UUID, brand_id: UUID) -> StalePieces:
    from qualify_api.creative import models as orm  # noqa: PLC0415
    from qualify_api.creative.layer_store import load_business_facts  # noqa: PLC0415
    from qualify_api.creative.pieces import orm_top_level_piece  # noqa: PLC0415
    from qualify_api.planner.models import CalendarEvent  # noqa: PLC0415

    facts = load_business_facts(tenant_id, brand_id)
    draft, layer = orm.ContentDraft, orm.PieceLayer
    with tenant_session(tenant_id) as session:
        rows = session.execute(
            select(draft.id, draft.status, layer.id, layer.parent_layer_id, layer.spec)
            .join(
                layer,
                (layer.draft_id == draft.id) & (layer.version_id == draft.active_version_id),
            )
            .where(
                draft.brand_id == brand_id,
                draft.status.in_(("generated", "approved", "staged")),
                draft.media_purged_at.is_(None),
                orm_top_level_piece(draft),
            )
        ).all()
        parents = {parent for _, _, _, parent, _ in rows if parent is not None}
        specs: dict[UUID, list[Mapping[str, object]]] = {}
        statuses: dict[UUID, str] = {}
        for draft_id, status, layer_id, _, spec in rows:
            if layer_id not in parents:  # the current one of its file
                specs.setdefault(draft_id, []).append(spec)
                statuses[draft_id] = status
        stale = {
            draft_id: kinds
            for draft_id, found in specs.items()
            if (kinds := outdated_kinds(found, hours=facts.hours, location=facts.location))
        }
        events: dict[UUID, set[str]] = {}
        if stale:
            for post_id, status in session.execute(
                select(CalendarEvent.post_id, CalendarEvent.status).where(
                    CalendarEvent.post_id.in_(stale)
                )
            ):
                events.setdefault(post_id, set()).add(status)
    counts = {kind: {"week": 0, "pending": 0, "approved": 0} for kind in ("hours", "location")}
    for draft_id, kinds in stale.items():
        where = bucket(statuses[draft_id], events.get(draft_id, set()))
        if where:
            for kind in kinds:
                counts[kind][where] += 1
    return StalePieces(
        hours=StaleCounts(**counts["hours"]), location=StaleCounts(**counts["location"])
    )


def has_published_menu(tenant_id: UUID, brand_id: UUID) -> bool:
    """Whether a WhatsApp number of the brand has a published menu (the owner may have
    written the hours there by hand)."""
    from qualify_api.whatsapp.models import WhatsAppMenu, WhatsAppPhoneNumber  # noqa: PLC0415

    with tenant_session(tenant_id) as session:
        found = session.execute(
            select(WhatsAppMenu.id)
            .join(WhatsAppPhoneNumber, WhatsAppPhoneNumber.id == WhatsAppMenu.phone_number_row_id)
            .where(
                WhatsAppPhoneNumber.brand_id == brand_id,
                WhatsAppMenu.published_version_id.is_not(None),
            )
            .limit(1)
        ).first()
    return found is not None
