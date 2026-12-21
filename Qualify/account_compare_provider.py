"""The backend door of «Comparar cuentas» (RF-10 m-25119468): `compare` reads what is
stored through `qualify_api.creators.account_compare` (every statement inside
`tenant_session`: RLS on `brand_account_labels` and `brand_reel_verdicts`; the public
`public_reels`, `reel_accounts` and `creators` name no business). Free: never the vendor,
never the model, no write, no usage row.

`store` and `load_niche` are module attributes so the offline tests swap them for the
in-memory twin."""

from __future__ import annotations

import logging
from collections.abc import Sequence
from datetime import datetime
from uuid import UUID

from qualify_api.creators import account_compare as ac
from qualify_api.referentes import reviewed_reels

from .reels_filters_vm import parse_account_key

logger = logging.getLogger(__name__)


def store() -> ac.CompareStore:
    return ac.default_store()


def load_niche(tenant_id: UUID, brand_id: UUID) -> str:
    """The brand's rubro key (`connect.sector`, through `tenant_session`), "" when none."""
    return reviewed_reels.brand_niche(tenant_id, brand_id).key


def brand_rubros(tenant_id: UUID, brand_id: UUID) -> frozenset[str]:
    """«Top 10 % de tu rubro» compares within the brand's own rubro only; none, no row."""
    try:
        niche = load_niche(tenant_id, brand_id)
    except Exception as exc:  # noqa: BLE001 — only the «Top 10 %» row is lost
        logger.warning("brand rubro unreadable for the comparison: %s", type(exc).__name__)
        return frozenset()
    return frozenset({niche}) if niche else frozenset()


def compare(
    tenant_id: UUID, brand_id: UUID, keys: Sequence[str], *, now: datetime | None = None
) -> ac.AccountComparison:
    """2-3 of the brand's accounts (`account_key`s), side by side. Raises
    `ac.CompareRefused` when they cannot be compared."""
    pairs = [pair for pair in (parse_account_key(k) for k in keys) if pair is not None]
    if len(pairs) != len(keys):
        raise ac.CompareRefused(ac.REFUSED_UNKNOWN)
    return ac.compare_accounts(
        tenant_id,
        brand_id,
        pairs,
        brand_rubros=brand_rubros(tenant_id, brand_id),
        store=store(),
        now=now,
    )
