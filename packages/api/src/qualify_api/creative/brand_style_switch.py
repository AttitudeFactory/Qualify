"""THE switch of the brand's visual system (ADR 52 §4, epic m-25042540): every story of the
epic that the client sees or that spends money asks `brand_style_enabled(tenant_id)` and
nothing else, so one variable turns the whole system on or off without a code change.

`QUALIFY_BRAND_STYLE`:

- `on` (any case): every business.
- A comma-separated list of TENANT UUIDs: only those businesses. For tests only.
- Anything else — unset, empty, `off`, a typo, a list with an entry that is not a UUID — is
  off for everybody: a mistake in the variable never spends money.

Read on every call, so a new value only needs the containers to be recreated."""

from __future__ import annotations

import logging
import os
from functools import cache
from uuid import UUID

logger = logging.getLogger(__name__)

BRAND_STYLE_SWITCH_ENV = "QUALIFY_BRAND_STYLE"


@cache
def _parsed(raw: str) -> bool | frozenset[UUID]:
    """`True` = every business; else the businesses listed (empty = nobody). A value that is
    neither is logged once, without the value."""
    value = raw.strip().lower()
    if value == "on":
        return True
    if value in ("", "off"):
        return frozenset()
    try:
        return frozenset(UUID(entry.strip()) for entry in value.split(",") if entry.strip())
    except ValueError:
        logger.warning(
            "%s is neither `on`, `off` nor a list of tenant ids: off", BRAND_STYLE_SWITCH_ENV
        )
        return frozenset()


def brand_style_enabled(tenant_id: UUID) -> bool:
    """Whether the brand's visual system is on for this business."""
    allowed = _parsed(os.environ.get(BRAND_STYLE_SWITCH_ENV, ""))
    return allowed if isinstance(allowed, bool) else tenant_id in allowed


__all__ = ["BRAND_STYLE_SWITCH_ENV", "brand_style_enabled"]
