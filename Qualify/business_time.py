"""The business's clock for the dates the screens show (m-25418605): one reader of its zone
and one pure conversion. Read the zone once per load and pass it to every row.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from uuid import UUID
from zoneinfo import ZoneInfo

logger = logging.getLogger(__name__)


def business_zone(tenant_id: UUID) -> ZoneInfo:
    """The business's own zone (the planner's), UTC when it cannot be read. One database
    read: callers on the event loop run it off-thread."""
    from qualify_api.planner.composition import tenant_timezone  # noqa: PLC0415 — heavy

    try:
        return ZoneInfo(tenant_timezone(tenant_id))
    except Exception as exc:  # noqa: BLE001 — UTC still says the day
        logger.warning("business zone unreadable: %s", type(exc).__name__)
        return ZoneInfo("UTC")


def in_zone(when: datetime, zone: ZoneInfo) -> datetime:
    """`when` on that zone's clock; a naive value is UTC."""
    moment = when if when.tzinfo is not None else when.replace(tzinfo=UTC)
    return moment.astimezone(zone)
