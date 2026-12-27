"""`db`-marked tests for `creation_charges` (0088, CREAR-5 m-24848531) through
`PostgresCreationsLedger`: the month's video apart from the 30 creations (founder,
2026-10-24) — in SECONDS since 0126 (ADR 44 F1 = (b), m-24921139: Básico 40 s) — the
refund of a failed 1080p final's seconds, the parts of a video by parts charged all or
nothing (`charge_videos_many`), a charge from before the seconds counted at 10 s per
video, idempotency by
(`draft_id`, `revision`), the CHECKs, and RLS isolation (also with an empty
`app.tenant_id` — the NULLIF).

The root `conftest.py` migrates the test database to head before any `db` test runs."""

from __future__ import annotations

from uuid import UUID, uuid4

import pytest
from qualify_creative.creations import CreationPrice, GivenBack
from qualify_shared.db.admin import admin_session
from qualify_shared.db.session import tenant_session
from sqlalchemy import select, text, update
from sqlalchemy.exc import IntegrityError

from qualify_api.creative.creations import (
    CHARGED,
    NotEnoughCreations,
    PostgresCreationsLedger,
    VideoCharge,
)
from qualify_api.creative.models import CreationCharge
from qualify_api.tenancy.models import Brand, Tenant

pytestmark = pytest.mark.db

# Distinct from the tenants of the other schema-test modules so suites stay independent.
TENANT_A = UUID("a0000000-0000-4000-8000-000000000881")
TENANT_B = UUID("b0000000-0000-4000-8000-000000000882")

CLIP = CreationPrice("generated_video", 0, videos=1)


def _brand(tenant_id: UUID) -> UUID:
    """A fresh brand (so each test starts on an empty month), its tenant created once."""
    with admin_session() as session:
        if session.get(Tenant, tenant_id) is None:
            session.add(
                Tenant(
                    id=tenant_id,
                    name=f"creations-{str(tenant_id)[:1]}",
                    country="CO",
                    timezone="America/Bogota",
                    currency="COP",
                )
            )
            session.flush()
        brand = Brand(tenant_id=tenant_id, name=f"creations-brand-{uuid4()}")
        session.add(brand)
        session.flush()
        return brand.id


def _charge(ledger: PostgresCreationsLedger, brand: UUID, price: CreationPrice) -> UUID:
    draft = uuid4()
    assert ledger.charge(
        tenant_id=TENANT_A, brand_id=brand, draft_id=draft, revision=1, price=price
    )
    return draft


def _approve(
    ledger: PostgresCreationsLedger,
    brand: UUID,
    draft: UUID,
    videos: int = 1,
    seconds: int | None = None,
) -> bool:
    """Approve `videos` videos of 10 s each unless `seconds` says otherwise."""
    charged = ledger.charge_videos(
        tenant_id=TENANT_A,
        brand_id=brand,
        draft_id=draft,
        revision=1,
        videos=videos,
        seconds=10 * videos if seconds is None else seconds,
    )
    return charged is not None


def test_charges_return_the_row_id() -> None:
    ledger = PostgresCreationsLedger()
    brand = _brand(TENANT_A)
    draft = uuid4()
    row_id = ledger.charge(
        tenant_id=TENANT_A, brand_id=brand, draft_id=draft, revision=1, price=CLIP
    )
    assert isinstance(row_id, UUID)
    assert (
        ledger.charge(tenant_id=TENANT_A, brand_id=brand, draft_id=draft, revision=1, price=CLIP)
        is None
    )
    assert (
        ledger.charge_videos(
            tenant_id=TENANT_A, brand_id=brand, draft_id=draft, revision=1, videos=1
        )
        == row_id
    )
    with tenant_session(TENANT_A) as session:
        assert (
            session.scalar(select(CreationCharge.id).where(CreationCharge.draft_id == draft))
            == row_id
        )


def test_creation_charges_a_vista_previa_and_approval_the_video() -> None:
    ledger = PostgresCreationsLedger()
    brand = _brand(TENANT_A)
    drafts = [_charge(ledger, brand, CLIP) for _ in range(5)]
    balance = ledger.balance(tenant_id=TENANT_A, brand_id=brand)
    # five vistas previas, no video yet: discarding them costs no video
    assert (balance.left, balance.previews_left, balance.videos_left) == (30, 15, 40)
    for draft in drafts[:4]:
        assert _approve(ledger, brand, draft)
    assert not _approve(ledger, brand, drafts[0])  # approving twice counts once
    assert ledger.balance(tenant_id=TENANT_A, brand_id=brand).videos_left == 0
    with pytest.raises(NotEnoughCreations) as refused:
        _approve(ledger, brand, drafts[4])
    assert (refused.value.missing, refused.value.missing_videos) == (0, 10)
    # an image still goes through: creations and videos are apart
    _charge(ledger, brand, CreationPrice("image", 1))
    assert ledger.balance(tenant_id=TENANT_A, brand_id=brand).left == 29
    with tenant_session(TENANT_A) as session:
        row = session.scalar(select(CreationCharge).where(CreationCharge.draft_id == drafts[0]))
        assert row is not None
        assert (row.previews, row.videos, row.video_seconds, row.weight) == (1, 1, 10, 0)
        # under v3 the month's video quota in force is in seconds
        assert (row.monthly_preview_quota, row.monthly_video_quota, row.monthly_quota) == (
            20,
            40,
            30,
        )
        assert row.videos_period_month is not None and row.videos_charged_at is not None
        assert (row.weights_version, row.pricing_table_version) == ("pesos-creaciones-v3", "v7")
        unapproved = session.scalar(
            select(CreationCharge).where(CreationCharge.draft_id == drafts[4])
        )
        assert unapproved is not None and unapproved.videos == 0
        assert unapproved.videos_period_month is None


def test_the_preview_cap_is_20() -> None:
    ledger = PostgresCreationsLedger()
    brand = _brand(TENANT_A)
    _charge(ledger, brand, CreationPrice("carousel", 1, videos=10))
    _charge(ledger, brand, CreationPrice("carousel", 1, videos=10))
    with pytest.raises(NotEnoughCreations) as refused:
        _charge(ledger, brand, CLIP)
    assert (refused.value.missing_previews, refused.value.previews_left) == (1, 0)


def test_an_approval_that_could_not_be_written_is_uncharged() -> None:
    ledger = PostgresCreationsLedger()
    brand = _brand(TENANT_A)
    draft = _charge(ledger, brand, CLIP)
    assert _approve(ledger, brand, draft)
    assert ledger.uncharge_videos(tenant_id=TENANT_A, draft_id=draft, revision=1)
    assert ledger.balance(tenant_id=TENANT_A, brand_id=brand).videos_left == 40
    with tenant_session(TENANT_A) as session:
        row = session.scalar(select(CreationCharge).where(CreationCharge.draft_id == draft))
        assert row is not None and (row.videos, row.video_seconds) == (0, 0)


def test_a_failed_final_gives_back_its_seconds_once() -> None:
    ledger = PostgresCreationsLedger()
    brand = _brand(TENANT_A)
    draft = _charge(ledger, brand, CreationPrice("carousel", 1, videos=2))
    assert _approve(ledger, brand, draft, videos=2)
    first, second = uuid4(), uuid4()
    assert ledger.refund_final(
        tenant_id=TENANT_A, draft_id=draft, revision=1, reason="ModelArk falló.", asset_ids=(first,)
    )
    assert not ledger.refund_final(
        tenant_id=TENANT_A, draft_id=draft, revision=1, reason="again", asset_ids=(first,)
    )
    balance = ledger.balance(tenant_id=TENANT_A, brand_id=brand)
    assert (balance.left, balance.videos_left) == (29, 30)  # 20 s charged, 10 s back
    # m-25406905: what the screen reads before it says the seconds went back
    assert ledger.final_given_back(tenant_id=TENANT_A, draft_id=draft, revision=1) == {first}
    assert not ledger.final_given_back(tenant_id=TENANT_A, draft_id=draft, revision=2)
    assert not ledger.final_given_back(tenant_id=TENANT_B, draft_id=draft, revision=1)
    assert ledger.refund_final(
        tenant_id=TENANT_A, draft_id=draft, revision=1, reason="x", asset_ids=(second, uuid4())
    )
    assert ledger.balance(tenant_id=TENANT_A, brand_id=brand).videos_left == 40
    with tenant_session(TENANT_A) as session:
        row = session.scalar(select(CreationCharge).where(CreationCharge.draft_id == draft))
        assert row is not None and row.status == CHARGED
        assert row.final_refunded_assets == [first, second]
        assert row.final_refunded_at is not None and row.final_refund_reason == "x"


def test_more_refunded_finals_than_videos_is_refused_by_the_database() -> None:
    ledger = PostgresCreationsLedger()
    brand = _brand(TENANT_A)
    draft = _charge(ledger, brand, CLIP)
    assert _approve(ledger, brand, draft)
    with pytest.raises(IntegrityError), tenant_session(TENANT_A) as session:
        session.execute(
            update(CreationCharge)
            .where(CreationCharge.draft_id == draft)
            .values(final_refunded_assets=[uuid4(), uuid4()], final_refunded_at=text("now()"))
        )


def test_another_tenant_never_sees_the_charges() -> None:
    ledger = PostgresCreationsLedger()
    brand = _brand(TENANT_A)
    draft = _charge(ledger, brand, CLIP)
    _brand(TENANT_B)
    with tenant_session(TENANT_B) as session:
        assert (
            session.scalar(select(CreationCharge).where(CreationCharge.draft_id == draft)) is None
        )
    # nor a session with no tenant at all (the NULLIF)
    with tenant_session(TENANT_A) as session:
        session.execute(text("SELECT set_config('app.tenant_id', '', true)"))
        assert (
            session.scalar(select(CreationCharge).where(CreationCharge.draft_id == draft)) is None
        )


# --- ADR 44 F1 = (b): seconds (0126, m-24921139) -----------------------------------------


def test_a_video_by_parts_is_charged_in_seconds_all_or_nothing() -> None:
    """Four parts of 4, 5, 4 and 5 s use 18 s at approval, in one transaction; with 15 s
    left nothing is charged on any part."""
    ledger = PostgresCreationsLedger()
    brand = _brand(TENANT_A)
    spent = _charge(ledger, brand, CLIP)
    assert _approve(ledger, brand, spent, seconds=25)  # 15 s left
    parts = [_charge(ledger, brand, CLIP) for _ in range(4)]
    charges = [
        VideoCharge(draft, 1, 1, seconds)
        for draft, seconds in zip(parts, (4, 5, 4, 5), strict=True)
    ]
    with pytest.raises(NotEnoughCreations) as refused:
        ledger.charge_videos_many(tenant_id=TENANT_A, brand_id=brand, charges=charges)
    assert (refused.value.videos, refused.value.videos_left) == (18, 15)
    with tenant_session(TENANT_A) as session:
        rows = session.scalars(select(CreationCharge).where(CreationCharge.draft_id.in_(parts)))
        assert all(row.videos == 0 and row.video_seconds == 0 for row in rows)
    assert ledger.uncharge_videos(tenant_id=TENANT_A, draft_id=spent, revision=1)
    ids = ledger.charge_videos_many(tenant_id=TENANT_A, brand_id=brand, charges=charges)
    assert len(ids) == 4
    assert ledger.balance(tenant_id=TENANT_A, brand_id=brand).videos_left == 22
    # approving again charges nothing
    assert ledger.charge_videos_many(tenant_id=TENANT_A, brand_id=brand, charges=charges) == []
    # a part's failed final gives back exactly its 5 s (D9)
    assert ledger.refund_final(
        tenant_id=TENANT_A, draft_id=parts[1], revision=1, reason="x", asset_ids=(uuid4(),)
    )
    assert ledger.balance(tenant_id=TENANT_A, brand_id=brand).videos_left == 27


def test_a_charge_from_before_the_seconds_counts_10_seconds_per_video() -> None:
    """The transition (§13.5): a row charged in videos (D5, `video_seconds` = 0) counts
    as 10 s per video still counted, so nobody loses."""
    ledger = PostgresCreationsLedger()
    brand = _brand(TENANT_A)
    draft = _charge(ledger, brand, CreationPrice("carousel", 1, videos=2))
    assert _approve(ledger, brand, draft, videos=2, seconds=12)
    with tenant_session(TENANT_A) as session:
        session.execute(
            update(CreationCharge).where(CreationCharge.draft_id == draft).values(video_seconds=0)
        )
    assert ledger.balance(tenant_id=TENANT_A, brand_id=brand).videos_left == 20
    assert ledger.refund_final(
        tenant_id=TENANT_A, draft_id=draft, revision=1, reason="x", asset_ids=(uuid4(),)
    )
    assert ledger.balance(tenant_id=TENANT_A, brand_id=brand).videos_left == 30


def test_seconds_need_videos_on_the_row() -> None:
    ledger = PostgresCreationsLedger()
    brand = _brand(TENANT_A)
    draft = _charge(ledger, brand, CLIP)
    with pytest.raises(IntegrityError), tenant_session(TENANT_A) as session:
        session.execute(
            update(CreationCharge).where(CreationCharge.draft_id == draft).values(video_seconds=5)
        )


def test_the_ledger_says_what_the_latest_charge_gave_back() -> None:
    ledger = PostgresCreationsLedger()
    brand = _brand(TENANT_A)
    image, own = CreationPrice("image", 1), CreationPrice("own_photo", 0)
    piece, clip, charged, charged_clip, free = (
        _charge(ledger, brand, p) for p in (image, CLIP, image, CLIP, own)
    )
    unknown = uuid4()
    for draft in (piece, clip, free):
        assert ledger.refund(
            tenant_id=TENANT_A, draft_id=draft, revision=1, reason="budget_exceeded"
        )
    asked = [piece, clip, charged, charged_clip, free, unknown]
    assert ledger.given_back(tenant_id=TENANT_A, draft_ids=asked) == {
        piece: GivenBack(creations=1),
        clip: GivenBack(previews=1),
        charged: None,
        charged_clip: None,
        free: GivenBack(),
        unknown: GivenBack(),
    }
    # the latest revision speaks: another version of the refunded piece, still charged
    assert ledger.charge(
        tenant_id=TENANT_A, brand_id=brand, draft_id=piece, revision=2, price=image
    )
    assert ledger.given_back(tenant_id=TENANT_A, draft_ids=[piece]) == {piece: None}
    # another business reads none of these charges
    _brand(TENANT_B)
    assert ledger.given_back(tenant_id=TENANT_B, draft_ids=[clip]) == {clip: GivenBack()}
    assert ledger.given_back(tenant_id=TENANT_A, draft_ids=[]) == {}
