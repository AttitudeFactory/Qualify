"""The unpublished pieces whose picture still shows the old hours, address (m-25017300),
website (m-25396352) or ways of paying (m-25042561).

Read only: nothing is changed, unscheduled or published. A piece counts when the current
layer of any of its files prints hours, an address or a website (an info block, or for the
first two a fact slot of the brand's style) other than the ones a piece made today would print.
What is written in the text itself is not looked at.

Bounded: it reads the unpublished pieces with a scheduled event, plus the `RECENT_PIECES`
newest others.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from qualify_shared.db import tenant_session
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)

#: Unpublished pieces read besides the scheduled ones, newest first.
RECENT_PIECES = 200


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
    website: StaleCounts = StaleCounts()  # «página web»
    payment: StaleCounts = StaleCounts()  # «formas de pago»
    contact: StaleCounts = StaleCounts()  # WhatsApp and Instagram
    products: StaleCounts = StaleCounts()  # the menu's names and prices


@dataclass(frozen=True)
class StalePiece:
    """One unpublished piece that prints an old datum."""

    draft_id: UUID
    kinds: frozenset[str]  # the field names of `StalePieces`
    where: str  # `bucket`
    from_data: bool  # drawn from the business's data (a data template)
    scheduled_at: datetime | None = None  # its next scheduled event


def outdated_kinds(
    specs: Iterable[Mapping[str, object]],
    *,
    hours: str | None,
    location: str | None,
    website: str | None = None,
    payment: str | None = None,
    contact: str | frozenset[str] | None = None,
    products: frozenset[str] | None = None,
) -> set[str]:
    """Which of «hours» / «location» / «website» / «payment» / «contact» / «products» these
    layer specs print with a value other than today's (one removed since leaves another
    value, or none). `contact` may be every way the business is reached today; `products`,
    every line of today's menu, and None where the pieces are not menus."""
    today = {"hours": hours, "location": location, "website": website, "payment": payment}
    contacts = contact if isinstance(contact, frozenset) else frozenset({contact})
    found: set[str] = set()
    for spec in specs:
        for block in spec.get("info_blocks") or ():
            kind = block.get("kind")
            if kind in today and block.get("value") != today[kind]:
                found.add(kind)
            if kind == "contact" and block.get("value") not in contacts:
                found.add(kind)
            if kind == "products" and products is not None and block.get("value") not in products:
                found.add(kind)
    return found


def styled_blocks(style: object, spec: Mapping[str, object]) -> list[dict[str, object]]:
    """The hours, address, ways of paying and number a piece drawn with the brand's style prints,
    as info blocks: the values its recipe's fact slots hold in `spec["content"]`."""
    from qualify_creative.brand_system.ported_v0 import BrandVisualSystem  # noqa: PLC0415
    from qualify_creative.brand_system.slots import SlotKind, read_recipe  # noqa: PLC0415

    from qualify_api.creative.image_pipeline.style_layer import drawable_document  # noqa: PLC0415

    system = BrandVisualSystem.model_validate(drawable_document(style))
    blocks: list[dict[str, object]] = []
    for slot in read_recipe(system, str(spec.get("layout_id"))).slots:
        if slot.kind not in (
            SlotKind.HOURS,
            SlotKind.LOCATION,
            SlotKind.PAYMENT,
            SlotKind.CONTACT,  # our code prints the connected number there
        ):
            continue
        value: object = spec.get("content")
        for name in slot.path.split("."):
            value = value.get(name) if isinstance(value, Mapping) else None
        if isinstance(value, str) and value:
            blocks.append({"kind": slot.kind.value, "value": value})
    return blocks


def _as_drawn(value: str | None) -> str | None:
    """A saved datum as the style's template takes it (no markup characters)."""
    from qualify_api.creative.image_pipeline.style_layer import _plain  # noqa: PLC0415

    return _plain(value) if value else None


def _styled_stale(
    session: Session,
    brand_id: UUID,
    layers: list[tuple[UUID, UUID, Mapping[str, object]]],
    *,
    hours: str | None,
    location: str | None,
    payment: str | None,
    contact: str | None,
) -> dict[UUID, set[str]]:
    """(draft, style version, spec) → the drafts whose style prints an old datum. A layer
    whose style cannot be read says nothing."""
    from qualify_api.creative import brand_style  # noqa: PLC0415
    from qualify_api.creative.brand_style_models import BrandStyleVersion  # noqa: PLC0415

    if not layers:
        return {}
    versions = {
        row.id: brand_style.StyleVersion(**brand_style._fields(row))
        for row in session.scalars(
            select(BrandStyleVersion).where(
                BrandStyleVersion.brand_id == brand_id,
                BrandStyleVersion.id.in_({version for _, version, _ in layers}),
            )
        )
    }
    found: dict[UUID, set[str]] = {}
    for draft_id, version_id, spec in layers:
        try:
            blocks = styled_blocks(versions[version_id], spec)
        except Exception as exc:  # noqa: BLE001 - one unreadable style, not the notice
            logger.warning("style of draft %s not read: %s", draft_id, type(exc).__name__)
            continue
        kinds = outdated_kinds(
            [{"info_blocks": blocks}],
            hours=_as_drawn(hours),
            location=_as_drawn(location),
            payment=_as_drawn(payment),
            contact=_as_drawn(contact),
        )
        if kinds:
            found.setdefault(draft_id, set()).update(kinds)
    return found


def bucket(status: str, event_statuses: set[str]) -> str:
    """Where the owner finds the piece: "week", "approved", "pending", or "" when it is
    published (or on its way) with nothing else scheduled."""
    if "scheduled" in event_statuses:
        return "week"
    if event_statuses & {"published", "publishing"}:
        return ""
    return "pending" if status == "generated" else "approved"


def _menu_today(tenant_id: UUID, brand_id: UUID, home: str) -> frozenset[str]:
    """Every line a menu would print today."""
    from qualify_api.catalog.read import price_label  # noqa: PLC0415
    from qualify_api.creative.data_templates import Dish, menu_blocks  # noqa: PLC0415
    from qualify_api.creative.image_pipeline.style_layer import _plain  # noqa: PLC0415
    from qualify_api.creative.layer_store import load_menu  # noqa: PLC0415

    dishes = [
        Dish(section, _plain(name), price_label(price, currency or home))
        for _, name, price, currency, section, _ in load_menu(tenant_id, brand_id)
    ]
    return frozenset(block["value"] for block in menu_blocks(dishes))


def _stale_drafts(
    tenant_id: UUID, brand_id: UUID, *, only: UUID | None = None, scheduled_only: bool = False
) -> list[StalePiece]:
    """THE rule of the three notices; a published piece is never here. `only` reads that piece,
    `scheduled_only` the scheduled ones; else the scheduled and the newest."""
    from qualify_api.creative import models as orm  # noqa: PLC0415
    from qualify_api.creative.data_templates import SOURCE as TEMPLATE_SOURCE  # noqa: PLC0415
    from qualify_api.creative.data_templates import payment_rows, payments_value  # noqa: PLC0415
    from qualify_api.creative.layer_store import (  # noqa: PLC0415
        load_business_facts,
        load_public_contacts,
    )
    from qualify_api.creative.pieces import orm_top_level_piece  # noqa: PLC0415
    from qualify_api.planner.models import CalendarEvent  # noqa: PLC0415
    from qualify_api.tenancy.locale import read_business_locale  # noqa: PLC0415
    from qualify_api.whatsapp.payments import active_payment_methods  # noqa: PLC0415

    draft, layer = orm.ContentDraft, orm.PieceLayer
    unpublished = (
        draft.brand_id == brand_id,
        draft.status.in_(("generated", "approved", "staged")),
        draft.media_purged_at.is_(None),
        orm_top_level_piece(draft),
    )
    scheduled = select(CalendarEvent.post_id).where(CalendarEvent.status == "scheduled")
    if only is not None:
        wanted = draft.id == only
    elif scheduled_only:
        wanted = draft.id.in_(scheduled)
    else:
        recent = (
            select(draft.id)
            .where(*unpublished)
            .order_by(draft.created_at.desc())
            .limit(RECENT_PIECES)
        )
        wanted = or_(draft.id.in_(scheduled), draft.id.in_(recent))
    facts = load_business_facts(tenant_id, brand_id)
    locale = read_business_locale(tenant_id)
    home = locale.currency if locale else ""
    with tenant_session(tenant_id) as session:
        rows = session.execute(
            select(
                draft.id,
                draft.status,
                layer.id,
                layer.parent_layer_id,
                layer.style_version_id,
                layer.spec,
                layer.source,
            )
            .join(
                layer,
                (layer.draft_id == draft.id) & (layer.version_id == draft.active_version_id),
            )
            .where(*unpublished, wanted)
        ).all()
        parents = {row.parent_layer_id for row in rows if row.parent_layer_id is not None}
        specs: dict[UUID, list[Mapping[str, object]]] = {}
        templated: dict[UUID, list[Mapping[str, object]]] = {}
        styled: list[tuple[UUID, UUID, Mapping[str, object]]] = []
        statuses: dict[UUID, str] = {}
        for draft_id, status, layer_id, _, style_id, spec, source in rows:
            if layer_id in parents:  # only the current one of its file
                continue
            statuses[draft_id] = status
            # a data template keeps what it prints in its own `info_blocks`, styled or not
            if source == TEMPLATE_SOURCE:
                templated.setdefault(draft_id, []).append(spec)
            elif style_id is None:
                specs.setdefault(draft_id, []).append(spec)
            else:
                styled.append((draft_id, style_id, spec))
        # «Formas de pago» lists every method in its own words; other pieces, the short line
        listed = payments_value(payment_rows(active_payment_methods(tenant_id, brand_id), home))
        saved = load_public_contacts(tenant_id, brand_id)
        reached = frozenset(
            [number for _, number in saved.phones] + [f"@{user}" for _, user in saved.accounts]
        )
        stale: dict[UUID, set[str]] = {}
        offered = _menu_today(tenant_id, brand_id, home)
        for found, payment, contact, products in (
            (specs, facts.payment, facts.contact, None),
            (templated, listed, reached, offered),
        ):
            for draft_id, theirs in found.items():
                kinds = outdated_kinds(
                    theirs,
                    hours=facts.hours,
                    location=facts.location,
                    website=facts.website,
                    payment=payment,
                    contact=contact,
                    products=products,
                )
                if kinds:
                    stale.setdefault(draft_id, set()).update(kinds)
        for draft_id, kinds in _styled_stale(
            session,
            brand_id,
            styled,
            hours=facts.hours,
            location=facts.location,
            payment=facts.payment,
            contact=facts.contact,
        ).items():
            stale.setdefault(draft_id, set()).update(kinds)
        events: dict[UUID, set[str]] = {}
        next_at: dict[UUID, datetime] = {}
        if stale:
            for post_id, status, at in session.execute(
                select(
                    CalendarEvent.post_id, CalendarEvent.status, CalendarEvent.scheduled_at
                ).where(CalendarEvent.post_id.in_(stale))
            ):
                events.setdefault(post_id, set()).add(status)
                if status == "scheduled" and at is not None:
                    next_at[post_id] = min(at, next_at.get(post_id, at))
    return [
        StalePiece(
            draft_id,
            frozenset(kinds),
            where,
            draft_id in templated,
            next_at.get(draft_id),
        )
        for draft_id, kinds in stale.items()
        if (where := bucket(statuses[draft_id], events.get(draft_id, set())))
    ]


def stale_pieces(tenant_id: UUID, brand_id: UUID) -> StalePieces:
    kinds_counted = ("hours", "location", "website", "payment", "contact", "products")
    counts = {kind: {"week": 0, "pending": 0, "approved": 0} for kind in kinds_counted}
    for piece in _stale_drafts(tenant_id, brand_id):
        for kind in piece.kinds:
            counts[kind][piece.where] += 1
    return StalePieces(**{kind: StaleCounts(**found) for kind, found in counts.items()})


def stale_scheduled(tenant_id: UUID, brand_id: UUID) -> list[StalePiece]:
    """The scheduled pieces that print any old datum, each once, the next to go out first."""
    found = _stale_drafts(tenant_id, brand_id, scheduled_only=True)
    waiting = [piece for piece in found if piece.where == "week"]
    return sorted(waiting, key=lambda p: (p.scheduled_at is None, p.scheduled_at, p.draft_id))


def stale_piece(tenant_id: UUID, brand_id: UUID, draft_id: UUID) -> StalePiece | None:
    """What this unpublished piece prints old, or None."""
    found = _stale_drafts(tenant_id, brand_id, only=draft_id)
    return next((piece for piece in found if piece.draft_id == draft_id), None)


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
