"""Whether a business's new images are designed freely by Claude (docs/plan-diseno-libre.md).

`QUALIFY_FREE_DESIGN`: unset, empty or `off`, for nobody; `on`, for every business; else the list
of the businesses (tenant ids, separated by commas) that have it. A list that cannot be read turns
it off for everybody. It only decides how a NEW version is made: a piece already designed is a
finished image and stays as it is.
"""

from __future__ import annotations

import logging
import os
from functools import cache
from uuid import UUID

logger = logging.getLogger(__name__)

FREE_DESIGN_SWITCH_ENV = "QUALIFY_FREE_DESIGN"
#: the `piece_layers.layout_id` of a free design, and the `composer` its file says
FREE_DESIGN = "diseno_libre"


@cache
def _parsed(raw: str) -> bool | frozenset[UUID]:
    """True = every business; else the businesses that have it (none = off)."""
    value = raw.strip().lower()
    if value == "on":
        return True
    if value in ("", "off"):
        return frozenset()
    try:
        return frozenset(UUID(entry.strip()) for entry in value.split(",") if entry.strip())
    except ValueError:
        logger.warning(
            "%s is neither `on`, `off` nor a list of tenant ids: off for every business",
            FREE_DESIGN_SWITCH_ENV,
        )
        return frozenset()


def free_design_enabled(tenant_id: UUID) -> bool:
    allowed = _parsed(os.environ.get(FREE_DESIGN_SWITCH_ENV, ""))
    return allowed if isinstance(allowed, bool) else tenant_id in allowed


__all__ = ["FREE_DESIGN", "FREE_DESIGN_SWITCH_ENV", "free_design_enabled"]
