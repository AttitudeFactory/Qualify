"""`db`-marked tests of «Mejorar con IA» the Clip's texts (m-25367364) against Postgres, no
migration: the reservation of one tap in `creative_usage_events` (`unit =
'clip_text_suggestion'`) with the brand's spend, the settle and the void, the caps (10 a
text, 30 a business, per day of the business) under the advisory locks across connections,
the double tap, the brand's dollar cap, RLS keeping every row and read to its own business,
and the character's own ledger left exactly as it was (apart caps, same table).

Every test makes its own business (`uuid4()`): no deletes, no shared state. No model is
called."""

from __future__ import annotations

import threading
from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from qualify_shared.db.admin import admin_session
from qualify_shared.db.session import tenant_session
from sqlalchemy import func, select, text

from qualify_api.catalog.models import BrandProduct
from qualify_api.creative import character_line_ai as cl
from qualify_api.creative import clip_text_ai as ct
from qualify_api.creative import models as orm
from qualify_api.creative.fsm import DRAFTING
from qualify_api.creative.suggestion_ledger import CapReached, Reserved
from qualify_api.tenancy.models import Brand, Tenant, User

pytestmark = pytest.mark.db

BOUND = ct.TEXT_MAX_USD


def _business(*, cap: str | None = None, hard_stop: bool = True) -> tuple[UUID, UUID]:
    tenant = uuid4()
    with admin_session() as session:
        session.add(
            Tenant(
                id=tenant,
                name=f"m25367364-{tenant.hex[:6]}",
                country="CO",
                timezone="America/Bogota",
                currency="COP",
            )
        )
        session.flush()
        brand = Brand(tenant_id=tenant, name=f"m25367364-{tenant.hex[:6]}")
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
                    budget_spent_usd=Decimal("1.000000"),
                    hard_stop_on_cap=hard_stop,
                )
            )
    return tenant, brand_id


def _reserve(tenant: UUID, brand: UUID, subject: UUID, tap: str | None = None) -> Reserved:
    return ct.postgres_clip_text_ledger().reserve(
        tenant_id=tenant,
        brand_id=brand,
        subject_key=subject,
        event_id=ct.usage_event_id(tenant, subject, tap or str(uuid4())),
        bound_usd=BOUND,
        now=datetime.now(UTC),
    )


def _spent(tenant: UUID, brand: UUID) -> Decimal:
    with tenant_session(tenant) as session:
        return Decimal(
            session.scalar(
                select(orm.CreativeEngineConfig.budget_spent_usd).where(
                    orm.CreativeEngineConfig.brand_id == brand
                )
            )
        )


def _row(tenant: UUID, event_id: UUID) -> orm.CreativeUsageEvent | None:
    with tenant_session(tenant) as session:
        row = session.get(orm.CreativeUsageEvent, event_id)
        if row is not None:
            session.expunge(row)
        return row


def _refused(tenant: UUID, brand: UUID, subject: UUID, tap: str | None = None) -> str:
    with pytest.raises(CapReached) as refused:
        _reserve(tenant, brand, subject, tap)
    return refused.value.kind


# -- the reservation, the settle and the void -------------------------------------------------


def test_reserve_settle_and_void_keep_the_row_and_the_brand_spend_in_step() -> None:
    tenant, brand = _business(cap="10.00")
    subject = uuid4()
    ledger = ct.postgres_clip_text_ledger()
    got = _reserve(tenant, brand, subject, "tap-1")
    assert (got.left_today, got.subject_cap_binds) == (9, True)
    row = _row(tenant, got.event_id)
    assert row is not None
    assert (row.unit, row.subject_key, row.provider, row.draft_id) == (
        "clip_text_suggestion",
        subject,
        "anthropic",
        None,
    )
    assert Decimal(row.cost_usd) == BOUND and row.model_id == "claude-haiku-5-5"
    assert row.pricing_table_version
    assert _spent(tenant, brand) == Decimal("1.02")
    for _ in range(2):  # idempotent
        ledger.settle(
            tenant_id=tenant,
            brand_id=brand,
            event_id=got.event_id,
            cost_usd=Decimal("0.002100"),
            input_tokens=1500,
            output_tokens=600,
            cache_read_tokens=0,
            cache_creation_tokens=0,
            model_id="claude-haiku-5-5",
        )
    row = _row(tenant, got.event_id)
    assert row is not None and Decimal(row.cost_usd) == Decimal("0.0021")
    assert (row.input_tokens, row.output_tokens) == (1500, 600)
    # `budget_spent_usd` is numeric(10,2) (0009): the brand's spend keeps cents
    assert _spent(tenant, brand) == Decimal("1.00")
    # a second tap that billed nothing: voided, its dollars back, not counted
    other = _reserve(tenant, brand, subject, "tap-2")
    assert other.left_today == 8
    for _ in range(2):  # idempotent
        ledger.release(tenant_id=tenant, brand_id=brand, event_id=other.event_id)
    voided = _row(tenant, other.event_id)
    assert voided is not None
    assert (voided.unit, Decimal(voided.cost_usd)) == ("clip_text_suggestion_released", Decimal(0))
    assert _spent(tenant, brand) == Decimal("1.00")
    # the same tap may ask again once it was given back; a third tap sees 2 used
    assert _reserve(tenant, brand, subject, "tap-2").left_today == 8
    assert _reserve(tenant, brand, subject).left_today == 7


def test_the_usage_row_keeps_the_draft_of_the_tap() -> None:
    tenant, brand = _business()
    with tenant_session(tenant) as session:
        user = User(tenant_id=tenant, email=f"m25367364-{uuid4()}@x.co", display_name="U")
        session.add(user)
        session.flush()
        brief = orm.ContentBrief(
            tenant_id=tenant,
            brand_id=brand,
            objective="sale",
            topic="copas",
            platform="instagram",
            format="reel_9_16",
            intent="organic",
            content_type="product",
            image_route="template_only",
            created_by=user.id,
        )
        session.add(brief)
        session.flush()
        draft = orm.ContentDraft(
            tenant_id=tenant,
            brand_id=brand,
            brief_id=brief.id,
            status=DRAFTING,
            pipeline_version="creative-v2",
        )
        session.add(draft)
        session.flush()
        draft_id = draft.id
    subject = uuid4()
    got = ct.postgres_clip_text_ledger().reserve(
        tenant_id=tenant,
        brand_id=brand,
        subject_key=subject,
        event_id=ct.usage_event_id(tenant, subject, "tap"),
        bound_usd=BOUND,
        now=datetime.now(UTC),
        draft_id=draft_id,
    )
    row = _row(tenant, got.event_id)
    assert row is not None and row.draft_id == draft_id
    plain = _reserve(tenant, brand, uuid4())
    other = _row(tenant, plain.event_id)
    assert other is not None and other.draft_id is None


def test_a_repeated_tap_is_refused_and_writes_nothing() -> None:
    tenant, brand = _business()
    subject = uuid4()
    _reserve(tenant, brand, subject, "tap")
    assert _refused(tenant, brand, subject, "tap") == "repeated"
    with tenant_session(tenant) as session:
        assert session.scalar(select(func.count()).select_from(orm.CreativeUsageEvent)) == 1


def test_two_simultaneous_double_taps_book_one_row() -> None:
    tenant, brand = _business()
    subject = uuid4()
    outcomes: list[str] = []
    start = threading.Barrier(2)

    def run() -> None:
        start.wait()
        try:
            _reserve(tenant, brand, subject, "same-tap")
            outcomes.append("ok")
        except CapReached as exc:
            outcomes.append(exc.kind)

    threads = [threading.Thread(target=run) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=60)
    assert sorted(outcomes) == ["ok", "repeated"]


def test_the_brand_hard_cap_refuses_and_a_soft_one_does_not() -> None:
    tenant, brand = _business(cap="1.00")  # 1.00 spent: nothing left for a reservation
    assert _refused(tenant, brand, uuid4()) == "budget_cap"
    assert _spent(tenant, brand) == Decimal("1.0")
    tenant, brand = _business(cap="1.00", hard_stop=False)
    assert _reserve(tenant, brand, uuid4()).left_today == 9
    # a cap with room for one reservation but not two
    tenant, brand = _business(cap="1.03")
    _reserve(tenant, brand, uuid4())
    assert _refused(tenant, brand, uuid4()) == "budget_cap"


# -- the caps ----------------------------------------------------------------------------------


def test_ten_a_text_per_day_of_the_business() -> None:
    tenant, brand = _business()
    subject = uuid4()
    left = [_reserve(tenant, brand, subject).left_today for _ in range(10)]
    assert left == [9, 8, 7, 6, 5, 4, 3, 2, 1, 0]
    assert _refused(tenant, brand, subject) == "subject_cap"
    assert _reserve(tenant, brand, uuid4()).left_today == 9  # another text
    # yesterday's (in the business's own day) do not count
    with tenant_session(tenant) as session:
        session.execute(
            text(
                "UPDATE creative_usage_events SET created_at = created_at - interval '2 days' "
                "WHERE subject_key = :s"
            ),
            {"s": subject},
        )
    assert _reserve(tenant, brand, subject).left_today == 9


def test_thirty_a_business_whatever_the_text_keys() -> None:
    tenant, brand = _business()
    for _ in range(30):
        _reserve(tenant, brand, uuid4())
    assert _refused(tenant, brand, uuid4()) == "business_cap"


def test_two_taps_for_the_last_place_take_it_once() -> None:
    """The count and the insert are one step under the locks, across connections."""
    tenant, brand = _business()
    subject = uuid4()
    for _ in range(9):
        _reserve(tenant, brand, subject)
    outcomes: list[str] = []
    start = threading.Barrier(2)

    def run() -> None:
        start.wait()
        try:
            _reserve(tenant, brand, subject)
            outcomes.append("ok")
        except CapReached as exc:
            outcomes.append(exc.kind)

    threads = [threading.Thread(target=run) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=60)
    assert sorted(outcomes) == ["ok", "subject_cap"]


def test_the_characters_taps_and_the_clips_texts_count_apart() -> None:
    tenant, brand = _business()
    subject = uuid4()
    line_ledger = cl.PostgresLineLedger()
    for _ in range(10):
        line_ledger.reserve(
            tenant_id=tenant,
            brand_id=brand,
            scene_key=subject,
            event_id=cl.usage_event_id(tenant, subject, str(uuid4())),
            bound_usd=cl.LINE_MAX_USD,
            now=datetime.now(UTC),
        )
    # the scene's 10 are used and the same key still has its own 10 for the Clip's text
    assert _reserve(tenant, brand, subject).left_today == 9
    with pytest.raises(cl.CharacterLineRefused) as refused:
        line_ledger.reserve(
            tenant_id=tenant,
            brand_id=brand,
            scene_key=subject,
            event_id=cl.usage_event_id(tenant, subject, "one-more"),
            bound_usd=cl.LINE_MAX_USD,
            now=datetime.now(UTC),
        )
    assert refused.value.code == cl.LINE_DAILY_CAP  # the character's own words, unchanged
    with tenant_session(tenant) as session:
        units = dict(
            session.execute(
                select(orm.CreativeUsageEvent.unit, func.count()).group_by(
                    orm.CreativeUsageEvent.unit
                )
            ).all()
        )
    assert units == {"character_line": 10, "clip_text_suggestion": 1}


# -- RLS -----------------------------------------------------------------------------------------


def test_another_business_neither_sees_nor_shares_the_rows() -> None:
    tenant, brand = _business()
    other, other_brand = _business()
    subject = uuid4()
    for _ in range(10):
        _reserve(tenant, brand, subject)
    with tenant_session(other) as session:
        seen = session.scalar(
            select(func.count())
            .select_from(orm.CreativeUsageEvent)
            .where(orm.CreativeUsageEvent.subject_key == subject)
        )
    assert seen == 0
    # the same text key in another business has its own 10
    assert _reserve(other, other_brand, subject).left_today == 9


def test_the_reads_only_see_this_brands_product_and_draft() -> None:
    tenant, brand = _business()
    other, other_brand = _business()
    with tenant_session(tenant) as session:
        user = User(tenant_id=tenant, email=f"m25367364-{uuid4()}@x.co", display_name="U")
        session.add(user)
        product = BrandProduct(
            tenant_id=tenant,
            brand_id=brand,
            name="Copa de mango",
            slug=f"copa-{uuid4().hex[:6]}",
            description="Mango fresco con crema.",
            category="Helados",
            price_amount=Decimal("9000"),
            price_currency="COP",
        )
        session.add(product)
        session.flush()
        brief = orm.ContentBrief(
            tenant_id=tenant,
            brand_id=brand,
            objective="sale",
            topic="copas",
            platform="instagram",
            format="reel_9_16",
            intent="organic",
            content_type="product",
            image_route="template_only",
            created_by=user.id,
        )
        session.add(brief)
        session.flush()
        draft = orm.ContentDraft(
            tenant_id=tenant,
            brand_id=brand,
            brief_id=brief.id,
            status=DRAFTING,
            pipeline_version="creative-v2",
            title="Copas de la tarde",
        )
        session.add(draft)
        session.flush()
        product_id, draft_id = product.id, draft.id
    reads = ct.PostgresClipTextReads()
    assert reads.product(tenant_id=tenant, brand_id=brand, product_id=product_id) == (
        cl.LineProduct(
            name="Copa de mango", category="Helados", description="Mango fresco con crema."
        )
    )
    assert reads.draft_title(tenant_id=tenant, brand_id=brand, draft_id=draft_id) == (
        "Copas de la tarde"
    )
    assert reads.draft_title(tenant_id=tenant, brand_id=other_brand, draft_id=draft_id) is None
    assert reads.draft_title(tenant_id=other, brand_id=other_brand, draft_id=draft_id) is None
    assert reads.draft_title(tenant_id=tenant, brand_id=brand, draft_id=uuid4()) is None
    assert reads.product(tenant_id=other, brand_id=other_brand, product_id=product_id) is None
