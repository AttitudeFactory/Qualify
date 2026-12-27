"""A brand's spend of the month, in dollars — what its cap (`creative_engine_config`) is
checked against (m-25379485).

The sum of `creative_usage_events.cost_usd` of the brand from the start of the month in the
business's zone (`creations.month_start`), over `(brand_id, occurred_at)`, without the
placement advice calls (`PLACEMENT_USAGE_UNIT`): the platform pays those and they never
counted against the cap. Nothing is kept added up: an event counts in the month of its
`occurred_at`, so a reservation settled after the month ended stays in its month.
"""

from __future__ import annotations

from datetime import datetime, time
from decimal import Decimal
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from qualify_api.creative import models as orm
from qualify_api.creative.creations import month_start
from qualify_api.creative.placement_advice import PLACEMENT_USAGE_UNIT
from qualify_api.tenancy.models import Tenant


def month_spend_usd(session: Session, *, tenant_id: UUID, brand_id: UUID, now: datetime) -> Decimal:
    """What the brand spent in `now`'s month, exact (`numeric(12,6)` summed, never rounded).
    `session` is the tenant's (`tenant_session`): the caller decides the transaction and
    holds whatever lock its check needs."""
    tenant = session.get(Tenant, tenant_id)
    zone = tenant.timezone if tenant is not None and tenant.timezone else "UTC"
    try:
        tz = ZoneInfo(zone)
    except (ZoneInfoNotFoundError, ValueError):
        tz = ZoneInfo("UTC")
    since = datetime.combine(month_start(now, zone), time.min, tzinfo=tz)
    total = session.scalar(
        select(func.coalesce(func.sum(orm.CreativeUsageEvent.cost_usd), 0)).where(
            orm.CreativeUsageEvent.brand_id == brand_id,
            orm.CreativeUsageEvent.occurred_at >= since,
            orm.CreativeUsageEvent.unit != PLACEMENT_USAGE_UNIT,
        )
    )
    return Decimal(total)
