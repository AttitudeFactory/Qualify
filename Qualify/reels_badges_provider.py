"""The app's door to the reel badges (RF-09 UI, m-25119466): «En ascenso» and «Top 10 %
de tu rubro» for the cards «Ideas para tus reels» is about to show.

Free and read-only: `reel_badges.reel_badges` reads what is stored (`public_reels`,
`creators`, through `tenant_session`) and `reviewed_reels.brand_niche` reads the brand's
Brand Kit (`tenant_session`, RLS) — no ScrapeCreators, no model, no write. Called from
`reels_discovery.load_ideas` and `more_reviewed`, which already run off the event loop,
ONCE per read: one Brand Kit read and at most three badge queries, whatever the lists.

Never raises: an unreadable badge leaves the cards without badges (and without a figure)
— the screen claims nothing it did not read, and the reels still show.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from datetime import datetime
from uuid import UUID

from qualify_api.referentes import reel_badges, reviewed_reels
from qualify_api.referentes.reel_badges import Badge, ReelBadgeStore
from qualify_api.referentes.reel_store import PublicReel
from qualify_api.referentes.reviewed_reels import ConnectLoader

from . import reels_badges_vm

logger = logging.getLogger(__name__)

BadgeMap = dict[tuple[str, str], tuple[Badge, ...]]


def read_badges(
    tenant_id: UUID,
    brand_id: UUID,
    reels: Sequence[PublicReel],
    *,
    now: datetime | None = None,
    store: ReelBadgeStore | None = None,
    connect: ConnectLoader | None = None,
) -> BadgeMap:
    """`(network, reel_id) → badges` for the `reels` the screen shows; «Top 10 % de tu
    rubro» only in the brand's own rubro (`brand_niche` → `brand_rubros`). {} when there
    is nothing to measure or the read fails."""
    if not reels:
        return {}
    try:
        niche = reviewed_reels.brand_niche(tenant_id, brand_id, connect=connect)
        return reel_badges.reel_badges(
            tenant_id,
            reels,
            brand_rubros=reels_badges_vm.brand_rubros(niche),
            store=store,
            now=now,
        )
    except Exception as exc:  # noqa: BLE001 — the reels go on without their badges
        logger.warning("reel badges unreadable: %s: %s", type(exc).__name__, exc)
        return {}


def shown_reels(
    reels: Sequence[PublicReel], *card_lists: Sequence[dict[str, str]]
) -> list[PublicReel]:
    """The `reels` some card of `card_lists` shows — only those are measured."""
    shown = {(c.get("network", ""), c.get("id", "")) for cards in card_lists for c in cards}
    return [reel for reel in reels if (reel.network, reel.reel_id) in shown]


def with_reel_badges(
    tenant_id: UUID,
    brand_id: UUID,
    cards: Sequence[dict[str, str]],
    reels: Sequence[PublicReel],
    *,
    now: datetime | None = None,
    store: ReelBadgeStore | None = None,
    connect: ConnectLoader | None = None,
) -> list[dict[str, str]]:
    """`cards` with their badges, measured on the `reels` behind them (one list; a
    caller with two lists reads once with `read_badges` and applies
    `reels_badges_vm.with_reel_badges` to each)."""
    if not cards:
        return []
    wanted = shown_reels(reels, cards)
    badges = read_badges(tenant_id, brand_id, wanted, now=now, store=store, connect=connect)
    return reels_badges_vm.with_reel_badges(cards, badges)


__all__ = ["BadgeMap", "read_badges", "shown_reels", "with_reel_badges"]
