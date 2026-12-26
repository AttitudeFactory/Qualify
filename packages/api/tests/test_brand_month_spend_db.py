"""`db`: m-25379485 against Postgres — the brand's monthly dollar cap is checked against the
exact sum of the month's `creative_usage_events` (`brand_spend`), not against a running
total: fractions of a cent add up, the month is the business's, a reservation stays in its
month, simultaneous spends neither pass the cap nor lose each other, and only this brand of
this business is summed, without the placement calls.

Every test makes its own business (`uuid4()`). No model is called."""

from __future__ import annotations

import threading
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from qualify_shared.db.admin import admin_session
from qualify_shared.db.session import tenant_session

from qualify_api.creative import models as orm
from qualify_api.creative.brand_spend import month_spend_usd
from qualify_api.creative.placement_advice import PLACEMENT_USAGE_UNIT
from qualify_api.creative.service import PostgresContentRepository, UsageWrite
from qualify_api.creative.suggestion_ledger import CapReached, PostgresSuggestionLedger
from qualify_api.tenancy.models import Brand, Tenant

from .test_creative_regenerate_db import _drafting_draft

pytestmark = pytest.mark.db


# -- helpers (also used by the other files that read the brand's spend) -----------------------


def spent_usd(tenant: UUID, brand: UUID, now: datetime | None = None) -> Decimal:
    with tenant_session(tenant) as session:
        return month_spend_usd(
            session, tenant_id=tenant, brand_id=brand, now=now or datetime.now(UTC)
        )


def seed_spend(
    tenant: UUID,
    brand: UUID,
    cost: str,
    *,
    occurred_at: datetime | None = None,
    unit: str = "piece",
) -> None:
    """One usage event: spend the brand already has."""
    with tenant_session(tenant) as session:
        session.add(
            orm.CreativeUsageEvent(
                tenant_id=tenant,
                brand_id=brand,
                provider="test",
                model_id="test",
                unit=unit,
                input_tokens=0,
                output_tokens=0,
                cache_read_tokens=0,
                cache_creation_tokens=0,
                cost_usd=Decimal(cost),
                paid_by="platform",
                pricing_table_version="test",
                occurred_at=occurred_at or datetime.now(UTC),
            )
        )


def _brand_of(tenant: UUID) -> UUID:
    with admin_session() as session:
        brand = Brand(tenant_id=tenant, name=f"m25379485-{uuid4().hex[:8]}")
        session.add(brand)
        session.flush()
        return brand.id


def _business(cap: str | None = None) -> tuple[UUID, UUID]:
    tenant = uuid4()
    with admin_session() as session:
        session.add(
            Tenant(
                id=tenant,
                name=f"m25379485-{tenant.hex[:6]}",
                country="CO",
                timezone="America/Bogota",
                currency="COP",
            )
        )
    brand = _brand_of(tenant)
    if cap is not None:
        _cap(tenant, brand, cap)
    return tenant, brand


def _cap(tenant: UUID, brand: UUID, cap: str) -> None:
    with tenant_session(tenant) as session:
        session.add(
            orm.CreativeEngineConfig(
                tenant_id=tenant, brand_id=brand, monthly_budget_cap_usd=Decimal(cap)
            )
        )


def _ledger(space: str = "m25379485") -> PostgresSuggestionLedger:
    return PostgresSuggestionLedger(
        unit="m25379485_tap",
        released_unit="m25379485_released",
        lock_space=space,
        subject_lock_space=f"{space}-subject",
        subject_cap=10_000,
        business_cap=10_000,
        model_id="claude-haiku-5-5",
    )


def _reserve(
    tenant: UUID,
    brand: UUID,
    bound: str,
    *,
    now: datetime | None = None,
    ledger: PostgresSuggestionLedger | None = None,
) -> UUID:
    event_id = uuid4()
    (ledger or _ledger()).reserve(
        tenant_id=tenant,
        brand_id=brand,
        subject_key=uuid4(),
        event_id=event_id,
        bound_usd=Decimal(bound),
        now=now or datetime.now(UTC),
    )
    return event_id


def _settle(tenant: UUID, brand: UUID, event_id: UUID, cost: str) -> None:
    _ledger().settle(
        tenant_id=tenant,
        brand_id=brand,
        event_id=event_id,
        cost_usd=Decimal(cost),
        input_tokens=1,
        output_tokens=1,
        cache_read_tokens=0,
        cache_creation_tokens=0,
        model_id="claude-haiku-5-5",
    )


def _remaining(tenant: UUID, brand: UUID) -> Decimal:
    state = PostgresContentRepository().budget_state(tenant_id=tenant, brand_id=brand)
    assert state is not None
    return state.remaining_usd


def _together(*calls: Callable[[], None]) -> None:
    """Every call at once, each on its own connection; the first error is raised."""
    barrier = threading.Barrier(len(calls))
    errors: list[BaseException] = []

    def run(call: Callable[[], None]) -> None:
        try:
            barrier.wait(timeout=30)
            call()
        except BaseException as exc:  # noqa: BLE001 — reported below
            errors.append(exc)

    threads = [threading.Thread(target=run, args=(call,)) for call in calls]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=60)
    assert not any(thread.is_alive() for thread in threads)
    if errors:
        raise errors[0]


# -- exact sum --------------------------------------------------------------------------------


def test_hundreds_of_sub_cent_reservations_settles_and_releases_sum_exactly() -> None:
    tenant, brand = _business(cap="10.00")
    expected = Decimal(0)
    for n in range(210):
        event = _reserve(tenant, brand, "0.010000")
        if n % 3 == 0:
            _settle(tenant, brand, event, "0.000123")
            expected += Decimal("0.000123")
        elif n % 3 == 1:
            _ledger().release(tenant_id=tenant, brand_id=brand, event_id=event)
        else:
            _settle(tenant, brand, event, "0.004999")
            expected += Decimal("0.004999")
    assert spent_usd(tenant, brand) == expected == Decimal("0.358540")
    assert _remaining(tenant, brand) == Decimal("10.00") - expected


def test_the_cap_cuts_exactly_where_the_sum_does() -> None:
    tenant, brand = _business(cap="1.00")
    seed_spend(tenant, brand, "0.999000")
    assert _remaining(tenant, brand) == Decimal("0.001000")
    with pytest.raises(CapReached) as refused:
        _reserve(tenant, brand, "0.001001")
    assert refused.value.kind == "budget_cap"
    _reserve(tenant, brand, "0.001000")
    assert _remaining(tenant, brand) == Decimal(0)
    with pytest.raises(CapReached):
        _reserve(tenant, brand, "0.000001")


# -- the month --------------------------------------------------------------------------------


def test_the_month_starts_at_zero_in_the_business_zone() -> None:
    tenant, brand = _business(cap="1.00")  # America/Bogota, UTC-5
    # 03:00 UTC on 1 March is still 28 February there; 05:00 UTC is 1 March
    _reserve(tenant, brand, "0.900000", now=datetime(2026, 3, 1, 3, tzinfo=UTC))
    now = datetime(2026, 3, 1, 6, tzinfo=UTC)
    assert spent_usd(tenant, brand, now) == Decimal(0)
    _reserve(tenant, brand, "0.500000", now=now)
    seed_spend(tenant, brand, "0.10", occurred_at=datetime(2026, 3, 1, 5, tzinfo=UTC))
    assert spent_usd(tenant, brand, now) == Decimal("0.60")


def test_spend_of_an_earlier_month_no_longer_counts_against_the_cap() -> None:
    tenant, brand = _business(cap="1.00")
    _reserve(tenant, brand, "1.000000", now=datetime.now(UTC) - timedelta(days=40))
    assert _remaining(tenant, brand) == Decimal("1.00")
    _reserve(tenant, brand, "1.000000")


def test_a_reservation_settled_after_the_month_ends_stays_in_its_month() -> None:
    tenant, brand = _business()
    january = datetime(2026, 2, 1, 4, tzinfo=UTC)  # 31 January, 23:00 in Bogota
    event = _reserve(tenant, brand, "0.010000", now=january)
    _settle(tenant, brand, event, "0.000700")  # settled today, long after
    assert spent_usd(tenant, brand, january) == Decimal("0.000700")
    assert spent_usd(tenant, brand) == Decimal(0)


# -- at once ----------------------------------------------------------------------------------


def test_simultaneous_reservations_never_pass_the_cap() -> None:
    """Each tap takes its own advisory locks, so only the config row's lock holds them
    back: the sum read under it sees every reservation committed before."""
    tenant, brand = _business(cap="0.05")
    outcomes: list[str] = []

    def tap(n: int) -> None:
        try:
            _reserve(tenant, brand, "0.010000", ledger=_ledger(f"m25379485-{uuid4()}"))
            outcomes.append("ok")
        except CapReached as exc:
            outcomes.append(exc.kind)

    _together(*(lambda n=n: tap(n) for n in range(10)))
    assert sorted(outcomes) == ["budget_cap"] * 5 + ["ok"] * 5
    assert spent_usd(tenant, brand) == Decimal("0.05")


def test_piece_spends_at_once_lose_none() -> None:
    tenant, brand = _business(cap="10.00")
    drafts = [_drafting_draft(tenant, brand) for _ in range(8)]
    repo = PostgresContentRepository()
    usage = UsageWrite(
        provider="anthropic",
        model_id="test",
        unit="token",
        input_tokens=1,
        output_tokens=1,
        cache_read_tokens=0,
        cache_creation_tokens=0,
        cost_usd=Decimal("0.001234"),
        paid_by="platform",
        pricing_table_version="test",
    )

    def finish(draft_id: UUID) -> None:
        repo.finish_generation(
            tenant_id=tenant,
            draft_id=draft_id,
            brand_id=brand,
            new_status="drafting",
            failure_reason=None,
            variants=(),
            usage=(usage,),
            spent_usd=usage.cost_usd,
        )

    _together(*(lambda d=d: finish(d) for d in drafts))
    assert _remaining(tenant, brand) == Decimal("10.00") - 8 * Decimal("0.001234")


# -- what is summed ----------------------------------------------------------------------------


def test_placement_calls_other_brands_and_other_businesses_do_not_count() -> None:
    tenant, brand = _business()
    sibling = _brand_of(tenant)
    other_tenant, other_brand = _business()
    seed_spend(tenant, brand, "0.25")
    seed_spend(tenant, brand, "0.002100", unit=PLACEMENT_USAGE_UNIT)
    seed_spend(tenant, sibling, "3.00")
    seed_spend(other_tenant, other_brand, "7.00")
    assert spent_usd(tenant, brand) == Decimal("0.25")
    assert spent_usd(tenant, sibling) == Decimal("3.00")
    # RLS: another business asking for this brand sums nothing
    assert spent_usd(other_tenant, brand) == Decimal(0)
    assert PostgresContentRepository().budget_state(tenant_id=tenant, brand_id=brand) is None
