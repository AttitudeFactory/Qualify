"""What today's piece carries when it was to have the brand's style and does not (m-25042550): why,
every warning, of the owner's or of the product, and every other sentence that they typed for the
customer that its image does not say. The one place that decides it, after the image is drawn and
whatever left the style: no exit answers for it.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable
from typing import TYPE_CHECKING, Any
from uuid import UUID

from qualify_creative.schemas import ContentBrief

from qualify_api.creative.image_pipeline import layer_run
from qualify_api.creative.image_pipeline.layer_run import QUEUE_SIGNALS
from qualify_api.creative.image_pipeline.style_layer import OwnerWords, warnings_unsaid
from qualify_api.creative.image_pipeline.style_notices import LEFT_OUT_PARAM
from qualify_api.creative.image_pipeline.style_run import (
    StyleOutcome,
    StylePlan,
    StyleSpend,
    _context,
    _descriptions,
    _products_of,
)
from qualify_api.creative.topic_source import topic_words

if TYPE_CHECKING:
    from qualify_api.creative.media import MediaProducer

logger = logging.getLogger(__name__)


def missed_params(
    producer: MediaProducer,
    *,
    tenant_id: UUID,
    brief: ContentBrief,
    plan: StylePlan | None,
    styled: StyleOutcome | None,
    spend: StyleSpend,
    printed: Iterable[str],
    owner_photo: bool = False,
) -> dict[str, Any]:
    """What the first file of today's piece carries; {} when it never was to have the style.
    `printed`: the texts that its image has."""
    if styled is None or styled.fallback is None:
        return {}
    words = words_of(producer, tenant_id, brief, plan, owner_photo)
    labels = [found for answer in spend.answers.values() if (found := answer.get("labels"))]
    missing = warnings_unsaid(words, labels, list(printed))
    return styled.fallback.params() | ({LEFT_OUT_PARAM: missing} if missing else {})


def words_of(
    producer: MediaProducer,
    tenant_id: UUID,
    brief: ContentBrief,
    plan: StylePlan | None,
    owner_photo: bool,
) -> OwnerWords:
    """What the two models read, also in a pass that only takes up again a piece that had already
    lost the style: that one brings no request."""
    if plan and plan.request:
        return OwnerWords.of(plan.request)
    return _words(producer, tenant_id, brief, owner_photo)


def _words(
    producer: MediaProducer, tenant_id: UUID, brief: ContentBrief, owner_photo: bool
) -> OwnerWords:
    """The same as the request of the style has, for a piece that was left before it was made."""
    typed, unsure = topic_words(brief)
    try:
        _writer, _claim, layer_context = layer_run._seams(producer)
        _facts, found = layer_context(tenant_id, brief.brand_id, brief.product_ref)
        products, _price, several = _products_of(brief, found)
        asked = several or products
        described, unread = _descriptions(_context(producer), tenant_id, brief.brand_id, asked)
    except QUEUE_SIGNALS:
        raise
    except Exception as exc:  # noqa: BLE001 - the piece is made: its owner is told to look
        logger.warning("the piece's products were not read: %s", type(exc).__name__)
        several, described, unread = (), (), True
    return OwnerWords(
        owner_words=typed,
        unsure_words=unsure,
        product_description="" if several else " ".join(described),
        alike=described if several else (),
        scene_words=not owner_photo,
        alike_unread=unread,
    )


__all__ = ["missed_params", "words_of"]
