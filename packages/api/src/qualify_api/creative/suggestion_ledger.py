"""The reservation ledger of a paid «Sugerir con IA» tap, shared by the services that suggest
text (m-25129386 the character's line, m-25367364 the Clip's texts).

One suggestion is ONE `creative_usage_events` row (provider `anthropic`, draft-less,
`subject_key` = what the tap was asked for), RESERVED before the model is called in one
`tenant_session` under the business's and the subject's transaction locks, SETTLED to what
was billed, or VOIDED when nothing was (the app role has no DELETE on the cost table, 0009).
The brand's monthly dollar cap (`creative_engine_config`, hard stop) must hold the
reservation, which is added to its spend at once and corrected on settle or release.

What differs per service is a constructor parameter — the usage `unit`, the unit of a
voided row, the lock spaces, the two daily caps and the model id — and so is how a refused
reservation is worded: this module only raises the neutral `CapReached(kind)`; each service
translates it to its own code and owner text. Rules and guarantees: `character_line_ai`'s
module docstring, which this module was lifted out of.

`MemorySuggestionLedger` is the same rules in a dict, for the services' offline tests.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any, Final, Literal
from uuid import UUID

PROVIDER: Final = "anthropic"

CapKind = Literal["repeated", "subject_cap", "business_cap", "budget_cap"]


class CapReached(Exception):  # noqa: N818 — a refusal kind, not an error class by name
    """A reservation the ledger refused. `kind`: `repeated` (the same tap again),
    `subject_cap` (the subject's daily cap), `business_cap` (the business's) or
    `budget_cap` (the brand's monthly dollars). `raw` is English, for logs."""

    def __init__(self, kind: CapKind, raw: str = "") -> None:
        super().__init__(raw or kind)
        self.kind = kind
        self.raw = raw or kind


@dataclass(frozen=True)
class Reserved:
    event_id: UUID
    #: Suggestions left today AFTER this one (the lower of both caps).
    left_today: int
    #: Whether the subject's cap is the lower one.
    subject_cap_binds: bool = False


def left_after(
    subject_used: int, business_used: int, *, subject_cap: int, business_cap: int, event_id: UUID
) -> Reserved:
    """The reservation after this one: the lower cap, and whether it is the subject's."""
    subject_left = subject_cap - subject_used - 1
    business_left = business_cap - business_used - 1
    return Reserved(
        event_id=event_id,
        left_today=max(0, min(subject_left, business_left)),
        subject_cap_binds=subject_left < business_left,
    )


_DAY_START_SQL: Final = """
    (date_trunc('day', now() AT TIME ZONE z.zone) AT TIME ZONE z.zone)
"""
_ZONE_CTE: Final = """
    WITH z AS (
      SELECT COALESCE(NULLIF(
        (SELECT timezone FROM tenants WHERE id = :tenant), ''), 'UTC') AS zone
    )
"""


class PostgresSuggestionLedger:
    """The ledger over `creative_usage_events` + the brand's `creative_engine_config`.
    Every write in ONE `tenant_session` per step."""

    def __init__(
        self,
        *,
        unit: str,
        released_unit: str,
        lock_space: str,
        subject_lock_space: str,
        subject_cap: int,
        business_cap: int,
        model_id: str,
        session_factory: Callable[[UUID], Any] | None = None,
    ) -> None:
        self._unit = unit
        self._released_unit = released_unit
        self._lock_space = lock_space
        self._subject_lock_space = subject_lock_space
        self._subject_cap = subject_cap
        self._business_cap = business_cap
        self._model_id = model_id
        self._session_factory = session_factory

    def _session(self, tenant_id: UUID) -> Any:
        if self._session_factory is not None:
            return self._session_factory(tenant_id)
        from qualify_shared.db.session import tenant_session  # noqa: PLC0415

        return tenant_session(tenant_id)

    def reserve(
        self,
        *,
        tenant_id: UUID,
        brand_id: UUID,
        subject_key: UUID,
        event_id: UUID,
        bound_usd: Decimal,
        now: datetime,
        draft_id: UUID | None = None,
    ) -> Reserved:
        """Count, check and reserve in ONE step, or raise `CapReached`. `draft_id`: the
        draft the tap is about (the Clip), kept on the usage row for provenance."""
        from sqlalchemy import func, select, text  # noqa: PLC0415

        from qualify_api.creative import models as orm  # noqa: PLC0415

        with self._session(tenant_id) as session:
            # the business first, then the subject: the same order everywhere, and the
            # business's lock is what keeps its daily cap exact across subjects
            session.execute(
                text("SELECT pg_advisory_xact_lock(hashtext(:space), hashtext(:t))"),
                {"space": self._lock_space, "t": str(tenant_id)},
            )
            session.execute(
                text("SELECT pg_advisory_xact_lock(hashtext(:space), hashtext(:s))"),
                {"space": self._subject_lock_space, "s": str(subject_key)},
            )
            existing = session.get(orm.CreativeUsageEvent, event_id, with_for_update=True)
            if existing is not None and existing.unit != self._released_unit:
                raise CapReached("repeated", f"event {event_id}")
            counted = session.execute(
                text(
                    _ZONE_CTE
                    + """
                    SELECT count(*) AS business,
                           count(*) FILTER (WHERE u.subject_key = :subject) AS subject
                    FROM creative_usage_events u, z
                    WHERE u.tenant_id = :tenant AND u.unit = :unit
                      AND u.subject_key IS NOT NULL AND u.created_at >= """
                    + _DAY_START_SQL
                ),
                {"tenant": tenant_id, "unit": self._unit, "subject": subject_key},
            ).one()
            subject_used, business_used = int(counted.subject or 0), int(counted.business or 0)
            if subject_used >= self._subject_cap:
                raise CapReached("subject_cap", f"subject {subject_key}: {subject_used}")
            if business_used >= self._business_cap:
                raise CapReached("business_cap", f"business: {business_used}")
            config = session.scalar(
                select(orm.CreativeEngineConfig)
                .where(orm.CreativeEngineConfig.brand_id == brand_id)
                .with_for_update()
            )
            if config is not None:
                remaining = Decimal(config.monthly_budget_cap_usd) - Decimal(
                    config.budget_spent_usd
                )
                if config.hard_stop_on_cap and bound_usd > remaining:
                    raise CapReached("budget_cap", f"brand cap: {remaining} left")
            if existing is not None:
                # a tap whose call billed nothing (released): the same tap may ask again
                existing.unit = self._unit
                existing.cost_usd = bound_usd
                existing.occurred_at = now
                existing.created_at = func.now()
                booked = existing.id
            else:
                booked = self._insert(
                    session, tenant_id, brand_id, subject_key, event_id, bound_usd, now, draft_id
                )
            if booked is None:  # another business's row with this id, or a race
                raise CapReached("repeated", f"event {event_id} taken")
            if config is not None:
                config.budget_spent_usd = Decimal(config.budget_spent_usd) + bound_usd
        return left_after(
            subject_used,
            business_used,
            subject_cap=self._subject_cap,
            business_cap=self._business_cap,
            event_id=event_id,
        )

    def _insert(
        self,
        session: Any,
        tenant_id: UUID,
        brand_id: UUID,
        subject_key: UUID,
        event_id: UUID,
        bound_usd: Decimal,
        now: datetime,
        draft_id: UUID | None = None,
    ) -> UUID | None:
        from qualify_creative.enums import PaidBy  # noqa: PLC0415
        from sqlalchemy.dialects.postgresql import insert  # noqa: PLC0415

        from qualify_api.claude_tools import PRICING_TABLE_VERSION  # noqa: PLC0415
        from qualify_api.creative import models as orm  # noqa: PLC0415

        return session.scalar(
            insert(orm.CreativeUsageEvent)
            .values(
                id=event_id,
                tenant_id=tenant_id,
                brand_id=brand_id,
                draft_id=draft_id,
                provider=PROVIDER,
                model_id=self._model_id,
                unit=self._unit,
                subject_key=subject_key,
                input_tokens=0,
                output_tokens=0,
                cache_read_tokens=0,
                cache_creation_tokens=0,
                pieces=0,
                cost_usd=bound_usd,
                paid_by=PaidBy.PLATFORM.value,
                pricing_table_version=PRICING_TABLE_VERSION,
                occurred_at=now,
            )
            .on_conflict_do_nothing(index_elements=["id"])
            .returning(orm.CreativeUsageEvent.id)
        )

    def settle(
        self,
        *,
        tenant_id: UUID,
        brand_id: UUID,
        event_id: UUID,
        cost_usd: Decimal,
        input_tokens: int,
        output_tokens: int,
        cache_read_tokens: int,
        cache_creation_tokens: int,
        model_id: str,
    ) -> None:
        """Set the reservation to what was billed (idempotent)."""
        from sqlalchemy import select  # noqa: PLC0415

        from qualify_api.creative import models as orm  # noqa: PLC0415

        with self._session(tenant_id) as session:
            row = session.get(orm.CreativeUsageEvent, event_id, with_for_update=True)
            if row is None or row.unit != self._unit:
                return
            delta = Decimal(cost_usd) - Decimal(row.cost_usd)
            row.cost_usd = cost_usd
            row.model_id = model_id
            row.input_tokens = int(input_tokens)
            row.output_tokens = int(output_tokens)
            row.cache_read_tokens = int(cache_read_tokens)
            row.cache_creation_tokens = int(cache_creation_tokens)
            if delta:
                config = session.scalar(
                    select(orm.CreativeEngineConfig)
                    .where(orm.CreativeEngineConfig.brand_id == brand_id)
                    .with_for_update()
                )
                if config is not None:
                    config.budget_spent_usd = Decimal(config.budget_spent_usd) + delta

    def release(self, *, tenant_id: UUID, brand_id: UUID, event_id: UUID) -> None:
        """Void the reservation and give its dollars back: nothing was billed."""
        from sqlalchemy import select  # noqa: PLC0415

        from qualify_api.creative import models as orm  # noqa: PLC0415

        with self._session(tenant_id) as session:
            row = session.get(orm.CreativeUsageEvent, event_id, with_for_update=True)
            if row is None or row.unit != self._unit:
                return
            cost = Decimal(row.cost_usd)
            # voided, not deleted: the app role has no DELETE on the cost table (0009),
            # and the voided row still says a tap was asked and billed nothing
            row.unit = self._released_unit
            row.cost_usd = Decimal(0)
            config = session.scalar(
                select(orm.CreativeEngineConfig)
                .where(orm.CreativeEngineConfig.brand_id == brand_id)
                .with_for_update()
            )
            if config is not None:
                config.budget_spent_usd = Decimal(config.budget_spent_usd) - cost


@dataclass
class _MemoryRow:
    tenant_id: UUID
    subject_key: UUID
    cost_usd: Decimal
    day: str
    draft_id: UUID | None = None
    input_tokens: int = 0
    output_tokens: int = 0


class MemorySuggestionLedger:
    """The same rules as `PostgresSuggestionLedger`, in a dict. The day is the UTC date of
    `now`; `spent_usd` is the brand's spend, `remaining_usd` its cap (None = none)."""

    def __init__(
        self,
        *,
        subject_cap: int,
        business_cap: int,
        remaining_usd: Decimal | None = None,
    ) -> None:
        self.rows: dict[UUID, _MemoryRow] = {}
        self.spent_usd = Decimal(0)
        self.remaining_usd = remaining_usd
        self._subject_cap = subject_cap
        self._business_cap = business_cap

    def reserve(
        self,
        *,
        tenant_id: UUID,
        brand_id: UUID,
        subject_key: UUID,
        event_id: UUID,
        bound_usd: Decimal,
        now: datetime,
        draft_id: UUID | None = None,
    ) -> Reserved:
        if event_id in self.rows:
            raise CapReached("repeated", f"event {event_id}")
        day = now.astimezone(UTC).date().isoformat()
        today = [r for r in self.rows.values() if r.tenant_id == tenant_id and r.day == day]
        subject_used = sum(1 for r in today if r.subject_key == subject_key)
        if subject_used >= self._subject_cap:
            raise CapReached("subject_cap", f"subject {subject_key}")
        if len(today) >= self._business_cap:
            raise CapReached("business_cap", "business")
        if self.remaining_usd is not None and bound_usd > self.remaining_usd - self.spent_usd:
            raise CapReached("budget_cap", "brand cap")
        self.rows[event_id] = _MemoryRow(tenant_id, subject_key, bound_usd, day, draft_id)
        self.spent_usd += bound_usd
        return left_after(
            subject_used,
            len(today),
            subject_cap=self._subject_cap,
            business_cap=self._business_cap,
            event_id=event_id,
        )

    def settle(
        self,
        *,
        tenant_id: UUID,
        brand_id: UUID,
        event_id: UUID,
        cost_usd: Decimal,
        input_tokens: int,
        output_tokens: int,
        cache_read_tokens: int,
        cache_creation_tokens: int,
        model_id: str,
    ) -> None:
        row = self.rows.get(event_id)
        if row is None:
            return
        self.spent_usd += Decimal(cost_usd) - row.cost_usd
        row.cost_usd = Decimal(cost_usd)
        row.input_tokens, row.output_tokens = input_tokens, output_tokens

    def release(self, *, tenant_id: UUID, brand_id: UUID, event_id: UUID) -> None:
        row = self.rows.pop(event_id, None)
        if row is not None:
            self.spent_usd -= row.cost_usd


__all__ = [
    "CapKind",
    "CapReached",
    "MemorySuggestionLedger",
    "PostgresSuggestionLedger",
    "Reserved",
    "left_after",
]
