"""A daily US$ cap per business over the consumption ledger, for paid calls no person asks
for one by one (m-24854496, the automatic sentiment of comments and mentions).

Each call takes its WORST possible cost before it leaves (`take`): one advisory lock per
business and operation, then today's rows (`cost_usd`, plus the reservation of those still
waiting for an answer) and, when it fits, the row itself (`consumption.reserve`). The answer
completes that row at its real cost (`claude_tools.ledger_sink`). So two processes cannot
spend the same money, a restart forgets nothing, and a call that got no answer keeps its
worst cost for the day, because it may have been billed. The total never passes the cap as
long as the worst cost is an upper bound. The day is the business's own (`tenants.timezone`,
empty → UTC), as in `menu_proposals`. If the ledger cannot be read or written, `take` raises
and nothing is paid.
"""

from __future__ import annotations

from collections.abc import Sequence
from decimal import Decimal
from typing import Any, Final
from uuid import UUID

from qualify_shared.db.session import tenant_session
from sqlalchemy import cast, text, update
from sqlalchemy.dialects.postgresql import JSONB

from qualify_api import consumption
from qualify_api.consumption.models import ConsumptionLedger

#: `metadata` of a waiting row: the most its call can cost.
RESERVED_USD: Final = "reserved_usd"
#: `metadata` of a call that was surely not billed: it holds no money.
NOT_BILLED: Final = "not_billed"
#: `metadata` of an answered call: the references of the items it gave no usable answer for.
UNUSABLE: Final = "unusable"
#: `metadata` of a call that got no answer because of its own items (refused, or timed out
#: while Claude answered another call).
UNANSWERED: Final = "unanswered"


class DailySpend:
    """What `operation` may still spend today, per business."""

    def __init__(self, operation: str) -> None:
        self.operation = operation

    def take(
        self,
        *,
        tenant_id: UUID,
        key: str,
        provider: str,
        model_id: str,
        worst_usd: Decimal,
        cap_usd: Decimal,
        metadata: dict[str, Any],
    ) -> bool:
        """Reserve `worst_usd` for the call `key`. False, and no row, when it does not fit in
        what is left of `cap_usd` today."""
        # Independent: the row must be committed before the call leaves, whatever the
        # caller's own transaction does later.
        with tenant_session(tenant_id, independent=True) as session:
            session.execute(
                text("SELECT pg_advisory_xact_lock(hashtext(:operation), hashtext(:t))"),
                {"operation": f"daily_cap:{self.operation}", "t": str(tenant_id)},
            )
            used = session.scalar(
                text(f"""
                WITH z AS (
                  SELECT COALESCE(NULLIF(
                    (SELECT timezone FROM tenants WHERE id = :tenant), ''), 'UTC') AS zone
                )
                SELECT COALESCE(sum(
                  c.cost_usd + CASE WHEN c.metadata ? '{consumption.RESERVED}'
                    THEN COALESCE((c.metadata ->> '{RESERVED_USD}')::numeric, 0) ELSE 0 END
                ), 0)
                FROM consumption_ledger c, z
                WHERE c.tenant_id = :tenant AND c.operation = :operation
                  AND c.created_at
                      >= (date_trunc('day', now() AT TIME ZONE z.zone) AT TIME ZONE z.zone)
                """),
                {"tenant": tenant_id, "operation": self.operation},
            )
            if Decimal(used or 0) + worst_usd > cap_usd:
                return False
            consumption.reserve(
                session,
                tenant_id=tenant_id,
                brand_id=None,
                operation=self.operation,
                provider=provider,
                model_id=model_id,
                idempotency_key=key,
                metadata={**metadata, RESERVED_USD: str(worst_usd)},
            )
            return True

    def give_back(self, *, tenant_id: UUID, key: str) -> None:
        consumption.complete_reserved(
            tenant_id=tenant_id, idempotency_key=key, metadata={NOT_BILLED: True}
        )

    def mark_failed(
        self, *, tenant_id: UUID, key: str, refs: Sequence[str], answered: bool
    ) -> None:
        """Write on the call's row which items it left without a label: `answered` without a
        usable one, or never answered."""
        with tenant_session(tenant_id, independent=True) as session:
            session.execute(
                update(ConsumptionLedger)
                .where(
                    ConsumptionLedger.tenant_id == tenant_id,
                    ConsumptionLedger.idempotency_key == key,
                )
                .values(
                    extra_metadata=ConsumptionLedger.extra_metadata.op("||")(
                        cast({UNUSABLE if answered else UNANSWERED: list(refs)}, JSONB)
                    )
                )
                .execution_options(synchronize_session=False)
            )

    def failed_counts(self, *, tenant_id: UUID, prompt_version: str) -> dict[str, tuple[int, int]]:
        """Item -> calls of `prompt_version` that left it without a label: (answered, not
        answered)."""
        with tenant_session(tenant_id) as session:
            rows = session.execute(
                text(f"""
                SELECT item.ref,
                  count(*) FILTER (WHERE kind.name = '{UNUSABLE}') AS answered,
                  count(*) FILTER (WHERE kind.name = '{UNANSWERED}') AS unanswered
                FROM consumption_ledger c
                CROSS JOIN (VALUES ('{UNUSABLE}'), ('{UNANSWERED}')) AS kind(name)
                CROSS JOIN LATERAL jsonb_array_elements_text(
                  COALESCE(c.metadata -> kind.name, '[]'::jsonb)) AS item(ref)
                WHERE c.tenant_id = :tenant AND c.operation = :operation
                  AND c.metadata ?| ARRAY['{UNUSABLE}', '{UNANSWERED}']
                  AND c.metadata ->> 'prompt_version' = :prompt
                GROUP BY item.ref
                """),
                {"tenant": tenant_id, "operation": self.operation, "prompt": prompt_version},
            ).all()
        return {row.ref: (int(row.answered), int(row.unanswered)) for row in rows}


__all__ = ["DailySpend"]
