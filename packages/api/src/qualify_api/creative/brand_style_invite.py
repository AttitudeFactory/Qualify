"""The message in Inicio for a business that already creates with Qualify and was never asked
about its brand's style (m-25042560): said until the owner closes it.

Stored without a table, like the seasons' «Ahora no» (`whatsapp.seasons`): ONE reserved key of
the brand's `connect` details document (RLS of `brand_kit_details`, kept across the wizards'
saves by `RESERVED_DETAIL_KEYS`). Reading it starts no round and writes nothing.
"""

from __future__ import annotations

import logging
from typing import Final
from uuid import UUID

from qualify_shared.db.session import tenant_session
from sqlalchemy import text

from qualify_api.creative import brand_style, brand_style_samples
from qualify_api.creative.brand_kit_store import BrandKitStore
from qualify_api.creative.brand_style_switch import brand_style_enabled

logger = logging.getLogger(__name__)

DOCUMENT: Final = "connect"
KEY: Final = "brand_style_invite_closed"


def _asked_or_new(tenant_id: UUID, brand_id: UUID) -> bool:
    """Nothing to say: closed, nothing ever created, or a round was already asked for."""
    with tenant_session(tenant_id) as session:
        closed, created, asked = session.execute(
            text("""
            SELECT
              EXISTS(SELECT 1 FROM brand_kit_details
                     WHERE brand_id = :brand AND connect ->> :key = 'true'),
              EXISTS(SELECT 1 FROM content_drafts WHERE brand_id = :brand),
              EXISTS(SELECT 1 FROM brand_style_rounds WHERE brand_id = :brand)
            """),
            {"brand": brand_id, "key": KEY},
        ).one()
    return closed or asked or not created


def _missing(material: brand_style_samples.Material) -> tuple[str, ...]:
    """A photo counts as soon as it is in the catalogue and large enough: the owner confirms
    it on «¿Cómo se vería tu marca?», so it needs no cutout yet."""
    missing = [] if material.logo_key else [brand_style_samples.MISSING_LOGO]
    ids = [photo.media_id for photo in material.photos]
    if not brand_style_samples.still_usable(material, ids):
        missing.append(brand_style_samples.MISSING_PHOTO)
    return tuple(missing)


def invite_missing(tenant_id: UUID, brand_id: UUID) -> tuple[str, ...] | None:
    """What the brand still lacks for its options (`MISSING_LOGO`, `MISSING_PHOTO`; empty:
    nothing) when the message is due, else None. No query with the switch off; a state that
    cannot be read says nothing."""
    if not brand_style_enabled(tenant_id):
        return None
    try:
        if _asked_or_new(tenant_id, brand_id):
            return None
        if brand_style.active_style(tenant_id=tenant_id, brand_id=brand_id) is not None:
            return None
        return _missing(brand_style_samples.read_material(tenant_id, brand_id))
    except Exception as exc:  # noqa: BLE001 — Inicio loads without the message
        logger.warning("brand_style_invite.not_read %s", type(exc).__name__)
        return None


def close_invite(tenant_id: UUID, brand_id: UUID) -> None:
    """The owner answered it, or saw «¿Cómo se vería tu marca?»: never again for this brand."""
    BrandKitStore().set_document_key(
        tenant_id=tenant_id,
        brand_id=brand_id,
        document=DOCUMENT,
        key=KEY,
        value=True,
        keep_current=bool,
    )
