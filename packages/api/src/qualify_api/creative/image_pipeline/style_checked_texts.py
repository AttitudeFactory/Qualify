"""The checker's answers about one image's texts, kept beside the image (m-25192166): an owner who
saves the same words again, or taps twice, is not charged a second check.

They live in the image's own row (`image_assets.params`), one entry per slot and text, under the
checker that answered (`style_check.reader`): another prompt or model asks again. What is kept is
what the model READ in the text, never the verdict: `judge` decides again for free with the data
the business has now, so a claim the owner has just added to their product passes.

**A guard against loops:** a business pays at most `A_DAY_PER_BUSINESS` checks in its local day, and
`A_DAY_PER_PUBLICATION` in one publication (coordination, 2026-12-22). They are counted over the
consumption ledger, where each check has one row since before it is asked for
(`consumption.reserve`), so the ones in flight count; one that was never answered counts too. What
is already read costs nothing and is never refused."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

from qualify_shared.db.session import tenant_session
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from qualify_api import consumption
from qualify_api.consumption.models import ConsumptionLedger
from qualify_api.creative import models as orm
from qualify_api.creative.image_pipeline.style_check import (
    CHECK_MODEL,
    CHECK_PROMPT_VERSION,
    reader,
)
from qualify_api.vendors.usage import local_bounds, zone_of

#: `image_assets.params`: {digest: {"listed": [...]} | {"until": ISO time}} — an answer, or a
#: check that is being asked for.
CHECKED_KEY = "text_checks"
#: The newest texts kept for one image [H]: an answer is about 200 bytes.
_KEPT = 40
#: The checks of a changed text in the ledger: apart from `layer.FEATURE`, which the generation of
#: the images also uses.
FEATURE = "revision-de-texto"
#: Paid checks in the business's local day (coordination, 2026-12-22): a guard, not a quota.
A_DAY_PER_PUBLICATION = 20
A_DAY_PER_BUSINESS = 60
#: One claim of a business at a time, so two at the limit cannot both pass.
_LOCK = text("SELECT pg_advisory_xact_lock(hashtextextended('text_checks:' || :tenant, 0))")
_CLOCK = text("SELECT now(), (SELECT timezone FROM tenants WHERE id = :tenant)")

Listed = list[dict[str, Any]]


class BeingChecked(Exception):  # noqa: N818 - a refusal, not a failure
    """The same words are being read right now, for another tap."""


class DailyLimit(Exception):  # noqa: N818 - a refusal, not a failure
    """No more paid checks today, of this publication or of the `whole_business`."""

    def __init__(self, *, whole_business: bool) -> None:
        super().__init__("business" if whole_business else "publication")
        self.whole_business = whole_business


class NobodyToAsk(Exception):  # noqa: N818 - a refusal, not a failure
    """A text needs an answer and the checker cannot be called: nothing was reserved."""


@dataclass(frozen=True)
class Claim:
    """The answers there are, by slot, and the ledger row of the check for the rest: None when
    there is nothing to ask."""

    known: dict[str, Listed]
    reserved_key: str | None


def _digest(slot: str, said: str) -> str:
    return hashlib.sha256(json.dumps([reader(), slot, said]).encode()).hexdigest()[:24]


def _locked(session: Session, asset_id: UUID) -> tuple[orm.ImageAsset | None, dict[str, Any]]:
    asset = session.get(orm.ImageAsset, asset_id, with_for_update=True)
    return asset, dict((asset.params or {}).get(CHECKED_KEY) or {}) if asset else {}


def _keep(asset: orm.ImageAsset | None, kept: dict[str, Any]) -> None:
    if asset is not None:
        newest = dict(list(kept.items())[-_KEPT:])
        asset.params = {**(asset.params or {}), CHECKED_KEY: newest}


def _look(kept: Mapping[str, Any], texts: Mapping[str, str]) -> tuple[dict[str, Listed], list[str]]:
    """The answers in `kept`, and the texts without one. `BeingChecked` if they are being asked."""
    known: dict[str, Listed] = {}
    missing = []
    for slot, said in texts.items():
        entry = kept.get(_digest(slot, said)) or {}
        if "listed" in entry:
            known[slot] = entry["listed"]
        elif "until" in entry and datetime.fromisoformat(entry["until"]) > datetime.now(UTC):
            raise BeingChecked(slot)
        else:
            missing.append(_digest(slot, said))
    return known, missing


def _paid_today(session: Session, tenant_id: UUID, draft_id: UUID) -> tuple[int, int]:
    """The checks of the business and of the publication in the business's local day."""
    now, zone = session.execute(_CLOCK, {"tenant": tenant_id}).one()
    today, _month = local_bounds(now, zone_of(zone, subject=str(tenant_id)))
    of_draft = ConsumptionLedger.extra_metadata["draft_id"].astext == str(draft_id)
    business, publication = session.execute(
        select(func.count(), func.count().filter(of_draft)).where(
            ConsumptionLedger.tenant_id == tenant_id,
            ConsumptionLedger.operation == FEATURE,
            ConsumptionLedger.created_at >= today,
        )
    ).one()
    return business, publication


def claim(
    tenant_id: UUID,
    asset_id: UUID,
    texts: Mapping[str, str],
    *,
    draft_id: UUID,
    brand_id: UUID | None,
    seconds: float,
    can_ask: bool = True,
) -> Claim:
    """The answers there are for `texts`; the rest are the caller's to ask about, for `seconds`
    (a process that dies asking blocks nobody after that). `BeingChecked` if another tap is,
    `DailyLimit` if there are no paid checks left today, `NobodyToAsk` if one is needed and the
    caller `can_ask` nobody."""
    with tenant_session(tenant_id) as session:
        params = session.scalar(select(orm.ImageAsset.params).where(orm.ImageAsset.id == asset_id))
    known, missing = _look((params or {}).get(CHECKED_KEY) or {}, texts)
    if not missing:
        return Claim(known, None)
    if not can_ask:
        raise NobodyToAsk
    # on its own, before the call: what is reserved is seen by every other tap
    with tenant_session(tenant_id, independent=True) as session:
        session.execute(_LOCK, {"tenant": str(tenant_id)})  # always before the image's row
        asset, kept = _locked(session, asset_id)
        known, missing = _look(kept, texts)
        if not missing:
            return Claim(known, None)
        business, publication = _paid_today(session, tenant_id, draft_id)
        if business >= A_DAY_PER_BUSINESS:
            raise DailyLimit(whole_business=True)
        if publication >= A_DAY_PER_PUBLICATION:
            raise DailyLimit(whole_business=False)
        until = (datetime.now(UTC) + timedelta(seconds=seconds)).isoformat()
        _keep(asset, kept | dict.fromkeys(missing, {"until": until}))
        key = f"{FEATURE}:{uuid4()}"
        consumption.reserve(
            session,
            tenant_id=tenant_id,
            brand_id=brand_id,
            operation=FEATURE,
            provider=consumption.ANTHROPIC,
            model_id=CHECK_MODEL.model_id,
            idempotency_key=key,
            metadata={"draft_id": str(draft_id), "prompt_version": CHECK_PROMPT_VERSION},
        )
    return Claim(known, key)


def settle(
    tenant_id: UUID,
    asset_id: UUID,
    texts: Mapping[str, str],
    listed: Mapping[str, Listed] | None,
) -> None:
    """What the checker read in `texts`; None when it did not answer. A text without an answer, or
    in which it read nothing, can be asked about again."""
    with tenant_session(tenant_id, independent=True) as session:
        asset, kept = _locked(session, asset_id)
        for slot, said in texts.items():
            kept.pop(_digest(slot, said), None)
            if listed and listed.get(slot):
                kept[_digest(slot, said)] = {"listed": listed[slot]}
        _keep(asset, kept)


__all__ = [
    "A_DAY_PER_BUSINESS",
    "A_DAY_PER_PUBLICATION",
    "CHECKED_KEY",
    "FEATURE",
    "BeingChecked",
    "Claim",
    "DailyLimit",
    "Listed",
    "NobodyToAsk",
    "claim",
    "settle",
]
