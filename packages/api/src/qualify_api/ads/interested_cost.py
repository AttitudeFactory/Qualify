"""Cost per interested client, from Qualify's own conversations (m-25091391).

Meta only knows that someone wrote; Qualify sees what they wrote. Definition (decided here,
docs/diseno-referencias-rubro.md «Costo por conversación»):

- **conversations** = distinct threads with at least one inbound message that Qualify
  attributed to this promotion's ad (`ad_message_attributions`, the referral of the webhook
  event, verified against the promotion's own connections and business). Not Meta's
  `onsite_conversion.messaging_conversation_started_7d`, which is unverified live.
  Only threads with an attributed message the intent pass labeled count: an unlabeled
  one (`unclassified`, kept as provenance) never counts as «not interested».
- **interested clients** = those threads where an attributed message carries commercial
  intent under the current intent version (`comment_intent_results`). Only the attributed
  message is judged, never the rest of the conversation.
- **spend** = the sum of the stored daily Insights (`ad_promotion_insights`, the last 28
  closed days the results screen shows); conversations are counted inside the same days, in
  the ad account's time zone. No Meta call here.
- **cost per interested client** = spend ÷ interested clients, only with at least
  `min_conversations` conversations (versioned in `data/costo-interesado-v1.json`) and no
  attributed message still waiting for its intent pass (younger than `intent_max_age_hours`);
  otherwise «sin datos suficientes».
- The period runs from the first to the last stored day; a day Meta returned no row for
  (no delivery) still counts its conversations — accepted, those people came from the ad.
- Conversations are dated by the message's own time (`posted_at`), else by when it was
  attributed.

Classifying ad DMs and WhatsApp messages with Claude is behind `QUALIFY_ADS_DM_INTENT`
(off by default, founder 2026-11-30: the classifier is measured on comments only). Off: no
new Claude call, the sweep is main's, and the cost always reads «sin datos suficientes».
"""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime, time, timedelta
from decimal import ROUND_HALF_UP, Decimal
from functools import lru_cache
from pathlib import Path
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

from qualify_api.ads.results import DailyInsight

RULES_VERSION = "costo-interesado-v1"
PIPELINE_VERSION = "ad-interested-cost-v1"
_DATA = Path(__file__).parent / "data"
# shortcut: off until the intent classifier is measured on DMs and WhatsApp (qualify-measure).
DM_INTENT_ENV = "QUALIFY_ADS_DM_INTENT"


def dm_intent_on() -> bool:
    return os.environ.get(DM_INTENT_ENV, "").strip().lower() in {"1", "true"}


@lru_cache(maxsize=4)
def _table(version: str = RULES_VERSION) -> dict[str, Any]:
    raw = json.loads((_DATA / f"{version}.json").read_text(encoding="utf-8"))
    if (
        raw["version"] != version
        or int(raw["min_conversations"]) <= 0
        or int(raw["intent_max_age_hours"]) <= 0
    ):
        raise ValueError(f"interested-cost table {version!r} is malformed")
    return raw


def min_conversations() -> int:
    return int(_table()["min_conversations"])


def intent_max_age() -> timedelta:
    return timedelta(hours=int(_table()["intent_max_age_hours"]))


def ad_messages_since() -> datetime | None:
    """The oldest attribution still sent to the intent pass; None while the flag is off."""
    return datetime.now(UTC) - intent_max_age() if dm_intent_on() else None


@dataclass(frozen=True)
class InterestedCost:
    conversations: int
    interested: int
    messages: int = 0
    interested_messages: int = 0
    pending: int = 0
    attributed_conversations: int = 0
    unclassified: int = 0
    spend_minor: int | None = None
    intent_on: bool = True
    min_conversations: int = 0
    # Provenance: the rules, the attribution and intent versions and the period counted.
    rules_version: str = RULES_VERSION
    pipeline_version: str = PIPELINE_VERSION
    attribution_versions: tuple[str, ...] = ()
    intent_version: dict[str, Any] = field(default_factory=dict)
    since: str = ""
    until: str = ""

    @property
    def enough(self) -> bool:
        return (
            self.intent_on
            and self.spend_minor is not None
            and self.conversations >= self.min_conversations
            and self.pending == 0
        )

    @property
    def cost_minor(self) -> int | None:
        """None = «sin datos suficientes», or nobody interested yet."""
        if not self.enough or not self.interested or self.spend_minor is None:
            return None
        return int(
            (Decimal(self.spend_minor) / self.interested).to_integral_value(rounding=ROUND_HALF_UP)
        )

    def record(self) -> dict[str, Any]:
        return {**asdict(self), "cost_minor": self.cost_minor}


def period(daily: tuple[DailyInsight, ...], timezone_name: str) -> tuple[datetime, datetime] | None:
    """[first stored day 00:00, day after the last stored day 00:00) in the account's zone."""
    if not daily:
        return None
    zone = ZoneInfo(timezone_name)
    days = sorted(d.day for d in daily)
    return (
        datetime.combine(days[0], time(), zone),
        datetime.combine(days[-1] + timedelta(days=1), time(), zone),
    )


def spend_minor(daily: tuple[DailyInsight, ...]) -> int | None:
    spent = [d.spend for d in daily if d.spend is not None]
    if not spent:
        return None
    return int((sum(spent, Decimal(0)) * 100).to_integral_value(rounding=ROUND_HALF_UP))


def promotion_interested_cost(
    *,
    tenant_id: UUID,
    promotion_id: UUID,
    daily: tuple[DailyInsight, ...],
    timezone_name: str,
) -> InterestedCost:
    """Read-only, stored data only (the same tenant session scopes every row)."""
    from qualify_api.ads.messaging_attribution import promotion_interest_counts

    bounds = period(daily, timezone_name)
    if bounds is None:
        return InterestedCost(0, 0, intent_on=dm_intent_on(), min_conversations=min_conversations())
    counts = promotion_interest_counts(
        tenant_id=tenant_id,
        promotion_id=promotion_id,
        since=bounds[0],
        until=bounds[1],
        fresh_since=datetime.now(UTC) - intent_max_age(),
    )
    return InterestedCost(
        counts["conversations"],
        counts["interested"],
        messages=counts["messages"],
        interested_messages=counts["interested_messages"],
        pending=counts["pending"],
        attributed_conversations=counts["attributed_conversations"],
        unclassified=counts["unlabeled"] - counts["pending"],
        spend_minor=spend_minor(daily),
        intent_on=dm_intent_on(),
        min_conversations=min_conversations(),
        attribution_versions=tuple(counts["attribution_versions"]),
        intent_version=counts["intent_version"],
        since=bounds[0].isoformat(),
        until=bounds[1].isoformat(),
    )
