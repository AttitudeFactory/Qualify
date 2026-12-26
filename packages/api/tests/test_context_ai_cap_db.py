"""`db`-marked tests of «Mejorar mi texto»'s cap (m-25367365) against Postgres, no migration:
one reservation in `creative_usage_events` (`unit = 'context_enhancement'`), the business's 30
a day (in the business's own day) under the advisory lock, the double tap, the brand's dollar
cap, the void, and RLS keeping every row to its own business. No model is called; every test
makes its own business (`uuid4()`): no deletes, no shared state."""

from __future__ import annotations

import threading
from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID, uuid4, uuid5

import pytest
from qualify_shared.db.admin import admin_session
from qualify_shared.db.session import tenant_session
from sqlalchemy import func, select, text

from qualify_api.creative import context_ai as ca
from qualify_api.creative import models as orm
from qualify_api.creative.suggestion_ledger import CapReached, Reserved
from qualify_api.tenancy.models import Brand, Tenant

from .test_brand_month_spend_db import seed_spend

pytestmark = pytest.mark.db

BOUND = Decimal("0.07")


def _business(*, cap: str | None = None) -> tuple[UUID, UUID]:
    tenant = uuid4()
    with admin_session() as session:
        session.add(
            Tenant(
                id=tenant,
                name=f"m25367365-{tenant.hex[:6]}",
                country="CO",
                timezone="America/Bogota",
                currency="COP",
            )
        )
        session.flush()
        brand = Brand(tenant_id=tenant, name=f"m25367365-{tenant.hex[:6]}")
        session.add(brand)
        session.flush()
        brand_id = brand.id
    if cap is not None:
        with tenant_session(tenant) as session:
            session.add(
                orm.CreativeEngineConfig(
                    tenant_id=tenant,
                    brand_id=brand_id,
                    monthly_budget_cap_usd=Decimal(cap),
                    hard_stop_on_cap=True,
                )
            )
        seed_spend(tenant, brand_id, "1.000000")
    return tenant, brand_id


def _reserve(tenant: UUID, brand: UUID, tap: str | None = None) -> Reserved:
    return ca.postgres_context_ledger().reserve(
        tenant_id=tenant,
        brand_id=brand,
        subject_key=uuid5(ca.SUBJECT_KEY, str(tenant)),
        event_id=ca.usage_event_id(tenant, tap or str(uuid4())),
        bound_usd=BOUND,
        now=datetime.now(UTC),
    )


def _refused(tenant: UUID, brand: UUID, tap: str | None = None) -> str:
    with pytest.raises(CapReached) as refused:
        _reserve(tenant, brand, tap)
    return refused.value.kind


def _count(tenant: UUID) -> int:
    with tenant_session(tenant) as session:
        return int(session.scalar(select(func.count()).select_from(orm.CreativeUsageEvent)) or 0)


def test_thirty_a_day_then_the_business_cap_and_never_a_per_text_cap() -> None:
    tenant, brand = _business()
    left = [_reserve(tenant, brand).left_today for _ in range(30)]
    assert left == list(range(29, -1, -1))
    assert _refused(tenant, brand) == "business_cap"
    assert _count(tenant) == 30
    with tenant_session(tenant) as session:
        row = session.scalars(select(orm.CreativeUsageEvent)).first()
        assert row is not None
        assert (row.unit, row.provider, row.model_id) == (
            "context_enhancement",
            "anthropic",
            "claude-sonnet-5-6",
        )
        # yesterday's presses (in the business's own day) do not count
        session.execute(
            text("UPDATE creative_usage_events SET created_at = created_at - interval '2 days'")
        )
    assert _reserve(tenant, brand).left_today == 29


def test_the_cap_of_a_business_does_not_touch_another() -> None:
    mine, my_brand = _business()
    theirs, their_brand = _business()
    for _ in range(30):
        _reserve(mine, my_brand)
    assert _refused(mine, my_brand) == "business_cap"
    assert _reserve(theirs, their_brand).left_today == 29
    assert _count(theirs) == 1 and _count(mine) == 30  # RLS: each sees only its own


def test_the_other_suggestions_rows_do_not_count_here() -> None:
    tenant, brand = _business()
    with tenant_session(tenant) as session:
        session.execute(
            text(
                "INSERT INTO creative_usage_events (id, tenant_id, brand_id, provider, model_id, "
                "unit, subject_key, input_tokens, output_tokens, cache_read_tokens, "
                "cache_creation_tokens, pieces, cost_usd, paid_by, pricing_table_version, "
                "occurred_at) SELECT gen_random_uuid(), :t, :b, 'anthropic', 'claude-haiku-5-5', "
                "'clip_text_suggestion', gen_random_uuid(), 0, 0, 0, 0, 0, 0.02, 'platform', "
                "'v7', now() FROM generate_series(1, 30)"
            ),
            {"t": tenant, "b": brand},
        )
    assert _reserve(tenant, brand).left_today == 29


def test_a_repeated_tap_is_refused_and_two_simultaneous_ones_book_one_row() -> None:
    tenant, brand = _business()
    _reserve(tenant, brand, "tap")
    assert _refused(tenant, brand, "tap") == "repeated"
    assert _count(tenant) == 1
    outcomes: list[str] = []
    start = threading.Barrier(2)

    def run() -> None:
        start.wait()
        try:
            _reserve(tenant, brand, "same-tap")
            outcomes.append("ok")
        except CapReached as exc:
            outcomes.append(exc.kind)

    threads = [threading.Thread(target=run) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=60)
    assert sorted(outcomes) == ["ok", "repeated"]


def test_settle_and_void_keep_the_row_and_the_brand_spend_in_step() -> None:
    tenant, brand = _business(cap="10.00")
    ledger = ca.postgres_context_ledger()
    got = _reserve(tenant, brand, "tap-1")
    ledger.settle(
        tenant_id=tenant,
        brand_id=brand,
        event_id=got.event_id,
        cost_usd=Decimal("0.004000"),
        input_tokens=1500,
        output_tokens=600,
        cache_read_tokens=0,
        cache_creation_tokens=0,
        model_id="claude-sonnet-5-5",
    )
    with tenant_session(tenant) as session:
        row = session.get(orm.CreativeUsageEvent, got.event_id)
        assert row is not None and Decimal(row.cost_usd) == Decimal("0.004")
    other = _reserve(tenant, brand, "tap-2")
    ledger.release(tenant_id=tenant, brand_id=brand, event_id=other.event_id)
    with tenant_session(tenant) as session:
        voided = session.get(orm.CreativeUsageEvent, other.event_id)
        assert voided is not None
        assert (voided.unit, Decimal(voided.cost_usd)) == (
            "context_enhancement_released",
            Decimal(0),
        )
    assert _reserve(tenant, brand, "tap-2").left_today == 28  # the voided tap may ask again


def test_the_brands_monthly_dollar_cap_refuses_a_press_that_does_not_fit() -> None:
    tenant, brand = _business(cap="1.00")  # 1.00 spent: nothing left for a reservation
    assert _refused(tenant, brand) == "budget_cap"
    assert _count(tenant) == 1  # only the spend it already had
    tenant, brand = _business(cap="1.10")  # room for one worst case but not two
    _reserve(tenant, brand)
    assert _refused(tenant, brand) == "budget_cap"
