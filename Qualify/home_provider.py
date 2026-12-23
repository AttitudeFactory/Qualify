"""Inicio's backend door (m-24842962): the counts through `tenant_session`, as a VM.

Blocking (DB) — the state runs it with `asyncio.to_thread`.

«Publicaciones que esperan tu revisión» opens the gallery on «Por completar», so it is
counted with the gallery's own rule (`planner.gallery.gallery_state` over the planner's
`list_posts`): the number on Inicio is the number the owner finds on arrival (N11). The
SQL count of `read_home_counts` stays only as the fallback when the brand or the planner
cannot be read.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable
from dataclasses import replace
from uuid import UUID

from qualify_api.home import HomeCounts, read_home_counts
from qualify_api.planner.composition import production_planner_service
from qualify_api.planner.gallery import GalleryState, gallery_state
from qualify_api.planner.post_reader import PostSummary

from .brand_style_choice_provider import options_ready
from .creative_provider import default_brand_id
from .home_vm import BRAND_STEP_LABEL, HomeVM, build_home_vm

logger = logging.getLogger(__name__)


def count_needs_review(posts: Iterable[PostSummary]) -> int:
    """How many POSTs the gallery's «Por completar» filter shows (pure)."""
    return sum(1 for post in posts if gallery_state(post) is GalleryState.NEEDS_ACTION)


def _drafts_to_review(tenant_id: UUID) -> int | None:
    brand_id = default_brand_id(tenant_id)
    if brand_id is None:
        return None
    posts = production_planner_service().list_posts(tenant_id=tenant_id, brand_id=brand_id)
    return count_needs_review(posts)


def _brand_left(tenant_id: UUID) -> str:
    """Inicio's «Termina tu marca» line, with what the saved kit still misses."""
    from . import brand_minimal_vm
    from .brand_minimal import read_brand_facts

    facts = read_brand_facts(tenant_id)
    return brand_minimal_vm.brand_left_label(brand_minimal_vm.missing_steps(facts))


def _style_options(tenant_id: UUID) -> int:
    """The style options the owner has not chosen from yet (m-25042557)."""
    try:
        return options_ready(tenant_id)
    except Exception as exc:  # noqa: BLE001 — the rest of Inicio still loads, without the card
        logger.warning("home style options failed: %s", type(exc).__name__)
        return 0


def load_home(tenant_id: UUID, *, brand_done: bool = True) -> HomeVM:
    counts: HomeCounts = read_home_counts(tenant_id)
    try:
        to_review = _drafts_to_review(tenant_id)
    except Exception as exc:  # the rest of Inicio still loads; keep the SQL figure
        logger.warning("home drafts-to-review count failed: %s", type(exc).__name__)
        to_review = None
    if to_review is not None:
        counts = replace(counts, drafts_to_approve=to_review)
    brand_label = BRAND_STEP_LABEL
    if not brand_done:
        try:
            brand_label = _brand_left(tenant_id)
        except Exception as exc:  # the line falls back to «Termina tu marca»
            logger.warning("home brand facts failed: %s", type(exc).__name__)
    return build_home_vm(
        counts,
        brand_done=brand_done,
        brand_label=brand_label,
        style_options=_style_options(tenant_id),
    )


__all__ = ["count_needs_review", "load_home"]
