"""The brand's first round of styles starting by itself (m-25042552): when the owner saves or
accepts a logo and there is already a photo with its approved cutout, or approves a cutout and
there is already a logo. Never by opening a screen.

Nothing here raises: saving the logo and approving a cutout never fail for it. With the switch
off nothing is read. Never while «Tu marca» is unfinished (the Alta), and `request_automatic`
refuses a brand with a style or without the minimum, and keeps it to one round at a time.
Blocking: callers on the event loop run them off-thread."""

from __future__ import annotations

import logging
from uuid import UUID

from qualify_api.creative import brand_style_samples as samples
from qualify_api.creative.brand_style_rounds import (
    BrandStyleRounds,
    StyleRoundError,
)
from qualify_api.creative.brand_style_switch import brand_style_enabled

logger = logging.getLogger(__name__)


def _finished(tenant_id: UUID, brand_id: UUID) -> bool:
    from .brand_finish import kit_status  # noqa: PLC0415 — cycle

    return kit_status(tenant_id, brand_id).completed


def logo_before_save(tenant_id: UUID, brand_id: UUID) -> str | None:
    """The logo there is before a save of «Tu marca» ("" without one). None: that save starts
    nothing (switch off, unfinished «Tu marca», or it could not be read)."""
    if not brand_style_enabled(tenant_id):
        return None
    try:
        if not _finished(tenant_id, brand_id):
            return None
        return samples.read_material(tenant_id, brand_id).logo_key
    except Exception as exc:  # noqa: BLE001 — the save goes on
        logger.warning("automatic style round not checked: %s", type(exc).__name__)
        return None


def after_logo_save(tenant_id: UUID, brand_id: UUID, before: str | None) -> bool:
    """After the save, with what `logo_before_save` read. A new logo starts the first round, and
    only while the brand never had any: changing the logo later never starts another one.
    True when this save started it."""
    if before is None:
        return False
    try:
        logo = samples.read_material(tenant_id, brand_id).logo_key
        return bool(logo and logo != before) and _start(tenant_id, brand_id, again=False)
    except Exception as exc:  # noqa: BLE001 — the logo is saved already
        logger.warning("automatic style round not started: %s", type(exc).__name__)
        return False


def after_cutout_approved(tenant_id: UUID, brand_id: UUID) -> bool:
    """True when this approval started a round. A round that failed without showing anything
    may be asked for again (`request_automatic` says how many times)."""
    if not brand_style_enabled(tenant_id):
        return False
    try:
        return _finished(tenant_id, brand_id) and _start(tenant_id, brand_id, again=True)
    except Exception as exc:  # noqa: BLE001 — the cutout is approved already
        logger.warning("automatic style round not started: %s", type(exc).__name__)
        return False


def _start(tenant_id: UUID, brand_id: UUID, *, again: bool) -> bool:
    service = BrandStyleRounds()
    before = service.options(tenant_id, brand_id).newest
    if before is not None and not again:
        return False
    try:
        found = service.request_automatic(tenant_id, brand_id)
    except StyleRoundError:  # something is still missing, or there is a style already
        return False
    return found.is_open and found.id != before
