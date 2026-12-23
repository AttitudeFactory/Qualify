"""«Elige cómo se verá tu marca antes de crear» (m-25195547): THE rule, asked by the screen and
by the server alike.

A creation that takes the brand's design is blocked while the switch is on, the brand uses no
style and there is at least one proposed style the owner can choose. When the state cannot be
read it blocks nothing, and that is logged. With the switch off nothing is queried."""

from __future__ import annotations

import logging
from typing import Final
from uuid import UUID

from qualify_creative.enums import ContentKind, SlideSource
from qualify_creative.schemas import ContentBrief
from qualify_shared.db.session import tenant_unit_of_work

from qualify_api.creative.brand_style_switch import brand_style_enabled

logger = logging.getLogger(__name__)

#: THE list of what waits for the choice (variations make `STATIC_FLYER` pieces).
GATED_KINDS: Final = frozenset(
    {ContentKind.STATIC_FLYER, ContentKind.TEMPLATE, ContentKind.CAROUSEL}
)


class StyleChoiceRequired(Exception):
    """Nothing was saved, charged or queued: the owner has to choose a style first."""

    def __init__(self, options: int) -> None:
        super().__init__("the brand has styles to choose from and has not chosen one")
        self.options = options


def takes_brand_design(brief: ContentBrief) -> bool:
    """Whether this new piece would be drawn with the brand's design. The owner's own photos
    and videos from Galería go out as they are."""
    slides = brief.media.slides
    own_only = bool(slides) and all(s.source is SlideSource.GALLERY for s in slides)
    return brief.kind in GATED_KINDS and not own_only


def options_to_choose(tenant_id: UUID, brand_id: UUID) -> int:
    """How many styles wait for the owner's choice; 0 = nothing is blocked. They are the ones
    «¿Cómo se vería tu marca?» shows (the newest round and the ones marked) that can still be
    chosen."""
    if not brand_style_enabled(tenant_id):
        return 0
    try:
        # `create_draft` asks inside the transaction that saves (the queue dispatcher's):
        # without the savepoint a failed read would leave that transaction aborted
        with tenant_unit_of_work(tenant_id) as session, session.begin_nested():
            return _choosable_options(tenant_id, brand_id)
    except Exception as exc:  # noqa: BLE001 — an unreadable state never stops a creation
        logger.warning(
            "brand_style_gate.not_read tenant=%s error=%s", tenant_id, type(exc).__name__
        )
        return 0


def _choosable_options(tenant_id: UUID, brand_id: UUID) -> int:
    from qualify_api.creative import brand_style  # noqa: PLC0415
    from qualify_api.creative.brand_style_rounds import PostgresRoundRepository  # noqa: PLC0415

    if brand_style.active_style(tenant_id=tenant_id, brand_id=brand_id) is not None:
        return 0
    proposals = PostgresRoundRepository().proposals(tenant_id, brand_id)
    if not proposals:
        return 0
    newest = proposals[0].round_id
    shown = [p.version_id for p in proposals if p.round_id == newest or p.favorite]
    return len(brand_style.choosable(tenant_id=tenant_id, brand_id=brand_id, version_ids=shown))


def require_style_choice(tenant_id: UUID, brand_id: UUID) -> None:
    """Raise `StyleChoiceRequired` when the owner has to choose first."""
    options = options_to_choose(tenant_id, brand_id)
    if options:
        raise StyleChoiceRequired(options)
