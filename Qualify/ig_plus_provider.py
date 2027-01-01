"""What Instagram's «+» reads and builds (m-25143229): «Formas de pago» and «Cómo llegar».

The business behind an Instagram account is `social_connections.brand_id`; when the
account has none and the tenant has exactly ONE business, that one (the usual case: one
login, one business). With several businesses and no link, nothing is guessed: the rows
read as empty and lead to where things are set up.

- **Formas de pago** are the business's own (`brand_payment_methods`, the same list
  WhatsApp's «+» and menu offer: `whatsapp.payments.active_payment_methods`). The text is
  WhatsApp's card text (`menus.engine.payment_card_caption`) without an order total —
  an Instagram chat has no order.
- **Cómo llegar**: the address and the map point live on the business's WhatsApp
  number (`whatsapp_phone_numbers.location_*`, written in «Ajustes de chats › Perfil»).
  Instagram has no location message, so what goes out is a TEXT: WhatsApp's own
  «Estamos en {address}.\\n{link}», the link at the map point when there is one, else the
  maps search of the address.

Postgres only through `tenant_session(tenant_id)` (RLS); nothing here sends: the
gateway (`conversations_provider.ConversationsGateway`) queues through the service.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from os.path import commonprefix
from typing import Any, Protocol
from uuid import UUID

from qualify_api.conversations.text_limits import MAX_REPLY_BYTES, can_cut, utf8_len
from qualify_api.whatsapp.directions import NumberLocation, directions_sentence, maps_link

from .whatsapp_chats_vm import map_href


@dataclass(frozen=True)
class PlusScope:
    """The business of an Instagram account, and the WhatsApp number whose «Perfil» and
    «Formas de pago» pages hold what the «+» sends (`None` when there is none)."""

    brand_id: UUID | None = None
    whatsapp_connection_id: UUID | None = None
    location: NumberLocation | None = None
    #: A food business («¿Te lo preparo?» in a product's text), as «Tu marca» says.
    food: bool = False


class PlusReader(Protocol):
    def scope(self, tenant_id: UUID, connection_id: UUID) -> PlusScope: ...

    def payment_methods(self, tenant_id: UUID, brand_id: UUID) -> Sequence[Any]: ...


class PostgresPlusReader:
    """`tenant_session(tenant_id)` only (RLS): another tenant's account reads as none."""

    def scope(self, tenant_id: UUID, connection_id: UUID) -> PlusScope:
        from qualify_api.connections.models import SocialConnection  # noqa: PLC0415
        from qualify_api.tenancy.models import Brand  # noqa: PLC0415
        from qualify_api.whatsapp.models import WhatsAppPhoneNumber as N  # noqa: PLC0415
        from qualify_shared.db.session import tenant_session  # noqa: PLC0415
        from sqlalchemy import select  # noqa: PLC0415

        with tenant_session(tenant_id) as session:
            found = session.execute(
                select(SocialConnection.id, SocialConnection.brand_id).where(
                    SocialConnection.id == connection_id
                )
            ).first()
            if found is None:
                return PlusScope()
            brand = found[1]
            if brand is None:
                brands = session.scalars(select(Brand.id).limit(2)).all()
                brand = brands[0] if len(brands) == 1 else None
            if brand is None:
                return PlusScope()
            number = session.execute(
                select(
                    N.connection_id,
                    N.location_latitude,
                    N.location_longitude,
                    N.location_name,
                    N.location_address,
                    N.location_updated_at,
                )
                .where(N.brand_id == brand)
                # the number that has the place first, then the oldest
                .order_by(
                    (N.location_address.is_(None) & N.location_latitude.is_(None)),
                    N.created_at,
                )
                .limit(1)
            ).first()
        food = _is_food(tenant_id, brand)
        if number is None:
            return PlusScope(brand_id=brand, food=food)
        return PlusScope(
            brand_id=brand,
            whatsapp_connection_id=number[0],
            location=NumberLocation(*number[1:]),
            food=food,
        )

    def payment_methods(self, tenant_id: UUID, brand_id: UUID) -> Sequence[Any]:
        from qualify_api.whatsapp.payments import active_payment_methods  # noqa: PLC0415

        return active_payment_methods(tenant_id, brand_id)  # `tenant_session(tenant_id)`


def _is_food(tenant_id: UUID, brand_id: UUID) -> bool:
    """«Tu marca»'s rubro, as WhatsApp's picker reads it (`whatsapp_chats_provider.
    picker_scope`); unknown is not food (the neutral question never sounds wrong)."""
    from qualify_api.creative.brand_kit_store import BrandKitStore  # noqa: PLC0415

    from .whatsapp_chats_vm import is_food_business  # noqa: PLC0415

    try:
        connect = BrandKitStore().load_details(tenant_id=tenant_id, brand_id=brand_id).connect
    except Exception:  # noqa: BLE001 — only the question's wording depends on it
        return False
    connect = connect if isinstance(connect, dict) else {}
    return is_food_business(
        str(connect.get("sector") or "").strip(), str(connect.get("rubro_text") or "").strip()
    )


# ======================================================================================
# What goes out (pure)
# ======================================================================================


def payment_text(method: Any) -> str:
    """The method's text exactly as WhatsApp's card says it, with no order total."""
    from qualify_api.whatsapp.menus.engine import payment_card_caption  # noqa: PLC0415
    from qualify_api.whatsapp.payments import as_option  # noqa: PLC0415

    # one Instagram message (C2): the card's own budget, lowered until it fits — only the
    # instructions are clipped, «Cuando pagues, envíanos el comprobante…» always stays
    option = as_option(method)
    text = _within_bytes(lambda limit: payment_card_caption(option, limit=limit))
    return _whole_cut(text, option.instructions.strip())


def qr_content_type(key: str) -> str:
    """The QR's type by its key (`payments._store_qr` keeps only JPEG and PNG)."""
    return "image/png" if key.lower().endswith(".png") else "image/jpeg"


def directions_text(location: NumberLocation | None) -> str:
    """«Cómo llegar» on Instagram: one text. "" when there is neither a point nor an
    address (the row's empty state)."""
    if location is None:
        return ""
    address = (location.address or "").strip()
    place = address or (location.name or "").strip()
    if location.has_point:
        link = map_href(location.latitude, location.longitude)
    elif address:
        link = maps_link(address)
    else:
        return ""
    # N3: an address that cleans to nothing has no link — the sentence goes alone
    return directions_sentence(place, link) if place else link


#: What Instagram takes by URL (the public media linker serves the object as stored: no
#: conversion here, house rule). Anything else goes as text alone.
#: Instagram messaging's video attachment limit (send-message.md «Limitations», as
#: recorded in `conversations.contracts` and `conversations_vm.MAX_VIDEO_BYTES`).
IG_MAX_VIDEO_BYTES = 25 * 1024 * 1024


def _within_bytes(build: Callable[[int], str]) -> str:
    """`build(characters)` with the budget lowered until the text fits one Instagram
    message: WhatsApp's cutters count characters, Instagram counts bytes. The «+» never
    splits its text (review C2): a split whose second part fails would re-send the first
    on «Reintentar»."""
    limit = MAX_REPLY_BYTES
    text = build(limit)
    while (excess := utf8_len(text) - MAX_REPLY_BYTES) > 0 and limit > 1:
        limit = max(1, limit - max(1, excess // 4))  # a character is at most 4 bytes
        text = build(limit)
    return text


def fit_text(text: str) -> str:
    """The text within one Instagram message, cut the way WhatsApp cuts its caption (at
    the last sentence that fits, else a word)."""
    from qualify_api.whatsapp.attachments import fit_caption  # noqa: PLC0415

    fitted = _within_bytes(lambda limit: fit_caption(text, limit)[0])
    return _whole_cut(fitted, text.strip()) or fitted  # one giant cluster: never empty


def _whole_cut(built: str, source: str) -> str:
    """`built` starts with a cut of `source`: take that cut back to a whole character
    (WhatsApp's cutters can split an emoji), keeping whatever follows it."""
    kept = len(commonprefix((built, source)))
    safe = kept
    while not can_cut(source, safe):
        safe -= 1
    return built if safe == kept else source[:safe].rstrip() + built[kept:]


def product_message(name: str, price: str, description: str, caption: str) -> str:
    """The text a product without a photo goes as, complete: the owner's own words are
    never clipped here, so an over-long one shows and is refused. Only what Qualify writes
    by itself (no caption) is fitted."""
    from qualify_api.whatsapp.attachments import product_text  # noqa: PLC0415

    caption = caption.strip()
    text = product_text(name, price, description, caption)
    if not caption:
        return fit_text(text)
    # `product_text` clips at WhatsApp's 4096: then the caption alone is already too long
    return text if caption in text else caption


IMAGE_TYPES: dict[str, str] = {"jpg": "image/jpeg", "jpeg": "image/jpeg", "png": "image/png"}
VIDEO_TYPES: dict[str, str] = {"mp4": "video/mp4"}


def sendable_media(tenant_id: UUID, key: str | None, media_type: str = "image") -> str:
    """The content type to send `key` with, or "" when it cannot go as media: not under
    the tenant's own prefix (an old local upload-store key — the public media linker
    serves only `t/<tenant>/`), or a format Instagram does not take (WebP, HEIC…)."""
    from qualify_shared.objects.keys import tenant_prefix  # noqa: PLC0415

    if not key or not key.startswith(tenant_prefix(tenant_id)) or "." not in key:
        return ""
    table = VIDEO_TYPES if media_type == "video" else IMAGE_TYPES
    return table.get(key.rsplit(".", 1)[-1].lower(), "")


class DirectionsUnavailable(LookupError):
    """«Cómo llegar» has nothing to send (the address was removed meanwhile)."""


__all__ = [
    "DirectionsUnavailable",
    "PlusReader",
    "PlusScope",
    "PostgresPlusReader",
    "directions_text",
    "payment_text",
    "qr_content_type",
    "IG_MAX_VIDEO_BYTES",
    "fit_text",
    "product_message",
    "sendable_media",
]
