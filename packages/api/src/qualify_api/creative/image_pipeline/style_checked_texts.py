"""The checker's answers about one image's texts, kept beside the image (m-25192166): an owner who
saves the same words again, or taps twice, is not charged a second check.

They live in the image's own row (`image_assets.params`), one entry per slot and text, under the
checker that answered (`style_check.reader`): another prompt or model asks again. What is kept is
what the model READ in the text, never the verdict: `judge` decides again for free with the data
the business has now, so a claim the owner has just added to their product passes."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from qualify_shared.db.session import tenant_session

from qualify_api.creative import models as orm
from qualify_api.creative.image_pipeline.style_check import reader

#: `image_assets.params`: {digest: {"listed": [...]} | {"until": ISO time}} — an answer, or a
#: check that is being asked for.
CHECKED_KEY = "text_checks"
#: The newest texts kept for one image [H]: an answer is about 200 bytes.
_KEPT = 40

Listed = list[dict[str, Any]]


class BeingChecked(Exception):  # noqa: N818 - a refusal, not a failure
    """The same words are being read right now, for another tap."""


def _digest(slot: str, text: str) -> str:
    return hashlib.sha256(json.dumps([reader(), slot, text]).encode()).hexdigest()[:24]


def _change(tenant_id: UUID, asset_id: UUID, change: Any) -> None:
    with tenant_session(tenant_id) as session:
        asset = session.get(orm.ImageAsset, asset_id, with_for_update=True)
        if asset is None:
            return
        kept = dict((asset.params or {}).get(CHECKED_KEY) or {})
        change(kept)
        newest = dict(list(kept.items())[-_KEPT:])
        asset.params = {**(asset.params or {}), CHECKED_KEY: newest}


def claim(
    tenant_id: UUID, asset_id: UUID, texts: Mapping[str, str], *, seconds: float
) -> dict[str, Listed]:
    """The answers there are for `texts`; the rest are the caller's to ask about, for `seconds`
    (a process that dies asking blocks nobody after that). `BeingChecked` if another tap is."""
    known: dict[str, Listed] = {}

    def look(kept: dict[str, Any]) -> None:
        now = datetime.now(UTC)
        missing = []
        for slot, text in texts.items():
            entry = kept.get(_digest(slot, text)) or {}
            if "listed" in entry:
                known[slot] = entry["listed"]
            elif "until" in entry and datetime.fromisoformat(entry["until"]) > now:
                raise BeingChecked(slot)
            else:
                missing.append(_digest(slot, text))
        until = {"until": (now + timedelta(seconds=seconds)).isoformat()}
        kept |= dict.fromkeys(missing, until)

    _change(tenant_id, asset_id, look)
    return known


def settle(
    tenant_id: UUID,
    asset_id: UUID,
    texts: Mapping[str, str],
    listed: Mapping[str, Listed] | None,
) -> None:
    """What the checker read in `texts`; None when it did not answer. A text without an answer, or
    in which it read nothing, can be asked about again."""

    def write(kept: dict[str, Any]) -> None:
        for slot, text in texts.items():
            kept.pop(_digest(slot, text), None)
            if listed and listed.get(slot):
                kept[_digest(slot, text)] = {"listed": listed[slot]}

    _change(tenant_id, asset_id, write)


__all__ = ["CHECKED_KEY", "BeingChecked", "Listed", "claim", "settle"]
