"""The rounds of brand styles against Postgres (m-25042555, migration 0209): what is read of a
business, a whole round through the real worker, queue and versions table, one open round per
brand under concurrency, the money once, and tenant isolation. Claude, R2 and the render are the
stubs of the offline tests."""

from __future__ import annotations

import threading
from collections.abc import Iterator
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

import pytest
from packages.api.tests import test_brand_style_db as styles
from packages.api.tests import test_brand_style_rounds as offline
from packages.api.tests import test_creative_worker_db as queue
from packages.api.tests.test_piece_media_refs_db import _as_owner
from qualify_shared.db.admin import admin_session
from qualify_shared.db.creative_worker import creative_worker_session
from qualify_shared.db.session import tenant_session
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError, NoResultFound

from qualify_api import claude_tools
from qualify_api.catalog.models import BrandProduct, ProductMedia
from qualify_api.creative import brand_style, brand_style_mail, job_queue
from qualify_api.creative import brand_style_round_ai as ai
from qualify_api.creative import brand_style_rounds as br
from qualify_api.creative import brand_style_samples as samples
from qualify_api.creative import models as orm
from qualify_api.creative.worker.downloads import DownloadGate
from qualify_api.creative.worker.runner import CreativeWorker, WorkerConfig
from qualify_api.creative.worker.store import PostgresQueueStore
from qualify_api.mail import FakeMailer
from qualify_api.tenancy.models import Brand, Tenant, TenantMember, User

pytestmark = pytest.mark.db

TENANT = UUID("a0000000-0000-4000-8000-000025042555")
OTHER = UUID("b0000000-0000-4000-8000-000025042555")
#: the call and the four checks
COST = offline.CALL_USD + 4 * offline.CHECK_USD
#: a brand's monthly spend is kept in cents
CENTS = Decimal("0.23")
REPO = br.PostgresRoundRepository()


def _brand(tenant: UUID = TENANT) -> UUID:
    with admin_session() as session:
        if session.get(Tenant, tenant) is None:
            session.add(
                Tenant(
                    id=tenant,
                    name=f"rondas-{tenant}",
                    country="CO",
                    timezone="America/Bogota",
                    currency="COP",
                )
            )
            session.flush()
        brand = Brand(tenant_id=tenant, name="Panadería El Trigal")
        session.add(brand)
        session.flush()
        return brand.id


def _product(brand: UUID, name: str, position: int, *, side: int = 1200, **more: Any) -> UUID:
    product_id, media_id = uuid4(), uuid4()
    with tenant_session(TENANT) as session:
        session.add(
            BrandProduct(
                id=product_id,
                tenant_id=TENANT,
                brand_id=brand,
                name=name,
                slug=f"p-{product_id.hex[:8]}",
                position=position,
                **more,
            )
        )
        session.flush()
        session.add(
            ProductMedia(
                id=media_id,
                tenant_id=TENANT,
                brand_id=brand,
                product_id=product_id,
                media_type="image",
                object_key=f"t/{TENANT}/uploads/catalog/{product_id}/{media_id}.jpg",
                content_type="image/jpeg",
                width=side,
                height=side,
            )
        )
    return media_id


@pytest.fixture
def brand() -> UUID:
    """A business with its logo, its sector and two products."""
    made = _brand()
    with tenant_session(TENANT) as session:
        session.execute(
            text(
                "INSERT INTO brand_kits (tenant_id, brand_id, tone_axes, palette_rgb, "
                "logo_asset_key) VALUES (:t, :b, '{}'::jsonb, :palette, :logo)"
            ),
            {
                "t": TENANT,
                "b": made,
                "palette": ["#0B1F3A", "#FFD200"],
                "logo": f"t/{TENANT}/uploads/logo-{made}.png",
            },
        )
        session.add(
            orm.BrandKitDetails(
                tenant_id=TENANT,
                brand_id=made,
                connect={
                    "rubro_text": "panadería, pedidos al 300 555 1234",
                    "country_code": "CO",
                    "city": "Pereira",
                    "progress": {"logo_from_profile": True},
                },
            )
        )
    _product(
        made,
        "Pan de queso",
        0,
        description="Pan suave relleno de queso costeño.",
        price_amount=Decimal("5000"),
        price_currency="COP",
    )
    _product(made, "Torta de zanahoria", 1)
    return made


def _service(stand: Stand | None = None) -> br.BrandStyleRounds:
    executor = (stand or Stand()).executor
    return br.BrandStyleRounds(enabled=lambda _t: True, book_dead=executor.charge_if_paid)


def _ask(brand: UUID, key: str | None = None) -> br.StyleRound:
    """With every photo of the business confirmed."""
    photos = [UUID(p.media_id) for p in samples.read_material(TENANT, brand).photos]
    return _service().request_more(
        TENANT, brand, request_key=key or str(uuid4()), user_id=None, photo_ids=photos
    )


def test_only_the_photos_of_the_brands_active_products_can_be_confirmed(brand: UUID) -> None:
    mine = _product(brand, "Galletas", 2)
    hidden = _product(brand, "Pan viejo", 3, is_active=False)
    elsewhere = _product(_brand(), "De otra marca", 0)
    for photo_id in (hidden, elsewhere, uuid4()):
        with pytest.raises(br.PhotoRefused):
            _service().request_more(
                TENANT, brand, request_key=str(uuid4()), user_id=None, photo_ids=[mine, photo_id]
            )
    one = _service().request_more(
        TENANT, brand, request_key=str(uuid4()), user_id=None, photo_ids=[mine]
    )
    kept = REPO.get(TENANT, one.id)
    assert kept is not None and kept.inputs.confirmed == [str(mine)]
    assert {p.media_id for p in kept.inputs.photos.values()} == {str(mine)}


class Stand:
    """The real executor, versions and ledger, with the outside world stubbed."""

    def __init__(self) -> None:
        self.claude, self.render = offline.Claude(), offline.Render()
        self.checker = offline.Checker()
        self.objects = offline.Objects()
        self.claude.answer = [self._fresh(n) for n in range(1, 5)]
        self.executor = ai.BrandStyleRoundExecutor(
            repo=REPO,
            objects=self.objects,
            ledger=ai.PostgresRoundLedger(),
            budget=lambda _t, _b: None,
            claude_client=lambda _key: self.claude,
            check_client=lambda _key: self.checker,
            draw=self.render,
            claude_key=lambda: "test",
            enabled=lambda _t: True,
            sleep=lambda _s: None,
        )

    @staticmethod
    def _fresh(n: int) -> dict[str, Any]:
        return offline.proposal(n, rationale=f"Ronda {uuid4().hex}")

    def load(self, one: br.StyleRound) -> None:
        self.objects.files[one.inputs.logo_key] = offline.picture(500)
        for photo in one.inputs.photos.values():
            self.objects.files[photo.object_key] = offline.PHOTO

    def work(self, one: br.StyleRound) -> br.StyleRound:
        """The round's job, claimed and carried by the real worker."""
        self.load(one)
        pool = job_queue.SEEDREAM_PRO_POOL
        worker = CreativeWorker(
            PostgresQueueStore(),
            {pool: self.executor},
            WorkerConfig(pools={pool: 4}, tenant_ids=(TENANT,)),
            downloads=DownloadGate(2),
        )
        for claim in worker.claim_round(4):
            worker.process(claim)
        after = REPO.get(TENANT, one.id)
        assert after is not None
        return after


def _count(sql: str, tenant: UUID = TENANT, **params: Any) -> int:
    with tenant_session(tenant) as session:
        return session.execute(text(sql), params).scalar_one()


@pytest.fixture(autouse=True)
def _no_jobs_left() -> None:
    _brand()
    with tenant_session(TENANT) as session:
        session.execute(
            text(
                "UPDATE creative_jobs SET status = 'cancelled' "
                "WHERE tenant_id = :t AND status IN ('queued', 'claimed', 'submitted')"
            ),
            {"t": TENANT},
        )
    later = datetime.now(UTC) + timedelta(hours=1)
    PostgresQueueStore().recover(now=later, tenant_ids=(TENANT,))  # and no slot held


def test_what_a_round_reads_of_a_business(brand: UUID) -> None:
    found = samples.read_material(TENANT, brand)
    assert (found.business_name, found.country, found.city) == (
        "Panadería El Trigal",
        "Colombia",
        "Pereira",
    )
    assert "300" not in found.sector and found.sector.startswith("panadería")
    assert found.logo_key.endswith(".png") and found.logo_from_profile
    assert list(found.palette) == ["#0B1F3A", "#FFD200"]
    assert [p.name for p in found.photos] == ["Pan de queso", "Torta de zanahoria"]
    assert "5.000" in found.photos[0].price and found.photos[1].price == ""
    assert found.owner_words == ["Pan suave relleno de queso costeño."]
    empty = samples.read_material(OTHER, brand)
    assert not empty.business_name and not empty.logo_key and not empty.photos


def test_a_round_goes_through_the_real_worker(brand: UUID) -> None:
    stand, asked = Stand(), _ask(brand)
    done = stand.work(asked)
    assert (done.status, len(done.accepted), done.discarded) == ("ready", 4, ())
    assert done.finished_at is not None and done.cost_usd == COST
    where = {"r": asked.id}
    stored = "SELECT count(*) FROM brand_style_versions WHERE round_id = :r"
    assert _count(f"{stored} AND origin = 'ai_proposal' AND model_id = 'claude-opus-5-5'", **where)
    assert _count(stored, **where) == 4
    assert _count("SELECT valid_count FROM brand_style_rounds WHERE id = :r", **where) == 4
    assert _count("SELECT count(*) FROM brand_style_active WHERE brand_id = :b", b=brand) == 0
    status = "SELECT count(*) FROM creative_jobs WHERE brand_style_round_id = :r"
    assert _count(f"{status} AND status = 'succeeded'", **where) == 1
    options = _service().options(TENANT, brand)
    assert [p.n for p in options.proposals] == [1, 2, 3, 4]
    assert options.rounds_left == 2 and options.preparing is None and options.failed is None


def test_a_business_with_its_own_style_never_gets_a_paid_automatic_round(brand: UUID) -> None:
    photos = [UUID(p.media_id) for p in samples.read_material(TENANT, brand).photos]
    queued = _service().request_automatic(TENANT, brand, reviewed_photos=photos)
    own = brand_style.save_version(
        tenant_id=TENANT, brand_id=brand, version=styles._new(styles._doc())
    )
    styles._activate(brand, own, tenant=TENANT)
    stand = Stand()
    after = stand.work(queued)
    assert (after.status, after.fail_reason) == ("failed", br.ALREADY_STYLED)
    with pytest.raises(br.AlreadyStyled):
        _service().request_automatic(TENANT, brand, reviewed_photos=photos)
    assert not stand.claude.calls and after.cost_usd == 0


def test_a_favourite_survives_the_next_round(brand: UUID) -> None:
    first = Stand().work(_ask(brand))
    kept = first.accepted[1].version_id
    brand_style.set_favorite(
        tenant_id=TENANT, brand_id=brand, version_id=kept, favorite=True, user_id=None
    )
    second = Stand().work(_ask(brand))
    shown = _service().options(TENANT, brand).proposals
    assert [p.round_id for p in shown] == [second.id] * 4 + [first.id] * 4
    assert [p.version_id for p in shown if p.favorite] == [kept]
    seen = samples.read_material(TENANT, brand).seen
    assert len(seen) == 8 and seen[0]["familia"] == "clásico cálido"


def test_a_style_of_an_earlier_round_is_not_new(brand: UUID) -> None:
    stand = Stand()
    stand.work(_ask(brand))
    again = Stand()
    again.claude.answer = [*stand.claude.answer[:1], Stand._fresh(9)]
    done = again.work(_ask(brand))
    assert [a.n for a in done.accepted] == [2] and "repeated" in done.discarded[0].reasons[0]


def test_a_crash_keeps_what_was_settled(brand: UUID) -> None:
    stand, asked = Stand(), _ask(brand)
    stand.load(asked)
    job = _job(asked)
    task = stand.executor.submit(job)
    stand.executor.poll(job, task)  # its words
    stand.executor.poll(job, task)
    half = REPO.get(TENANT, asked.id)
    assert half is not None and [a.n for a in half.accepted] == [1] and half.is_open
    REPO.note_accepted(TENANT, asked.id, half.accepted[0])  # noted twice: written once
    done = stand.work(asked)
    assert [a.n for a in done.accepted] == [1, 2, 3, 4] and len(stand.claude.calls) == 1
    assert len(stand.checker.calls) == 4 and done.cost_usd == COST


def _config(brand: UUID) -> None:
    with tenant_session(TENANT) as session:
        session.add(
            orm.CreativeEngineConfig(
                tenant_id=TENANT, brand_id=brand, monthly_budget_cap_usd=Decimal(20)
            )
        )


def _spent(brand: UUID) -> Decimal:
    with tenant_session(TENANT) as session:
        return session.scalar(
            select(orm.CreativeEngineConfig.budget_spent_usd).where(
                orm.CreativeEngineConfig.brand_id == brand
            )
        )


def test_the_checks_are_booked_once_at_what_they_cost(brand: UUID) -> None:
    _config(brand)
    done = Stand().work(_ask(brand))
    assert _spent(brand) == CENTS and done.cost_usd == COST
    events = "SELECT count(*) FROM creative_usage_events WHERE brand_id = :b AND unit = :u"
    assert _count(events, b=brand, u="brand_style_check") == 4
    assert _count(events, b=brand, u="brand_style_round") == 1
    ledger = ai.PostgresRoundLedger()
    assert not ledger.hold_check(done, 1, occurred_at=done.created_at)
    lost = f"brand-style-check:{done.id}:1"
    rows = "SELECT count(*) FROM consumption_ledger WHERE idempotency_key = :k"
    assert _count(rows, k=lost) == 0  # the interceptor books the answered ones
    for _ in range(2):
        ledger.settle_check(done, 1, ai.LOST_CHECK)
    assert _spent(brand) == CENTS + ai.CHECK_CAP_USD
    assert _count(rows, k=lost) == 1


def test_a_database_error_after_paying_is_booked_once_by_the_next_claim(
    brand: UUID, monkeypatch: pytest.MonkeyPatch
) -> None:
    _config(brand)
    stand, asked = Stand(), _ask(brand)
    with monkeypatch.context() as broken:
        broken.setattr(ai.PostgresRoundLedger, "record", lambda *_a, **_k: 1 / 0)
        left = stand.work(asked)
    assert left.is_open and left.cost_usd == 0 == _spent(brand) and len(stand.claude.calls) == 1
    ran_out = datetime.now(UTC) + timedelta(hours=1)
    PostgresQueueStore().recover(now=ran_out, tenant_ids=(TENANT,))
    done = stand.work(asked)
    assert done.status == "ready" and len(stand.claude.calls) == 1
    assert _spent(brand) == CENTS and done.cost_usd == COST


def test_a_cancelled_job_releases_its_round(brand: UUID) -> None:
    one = _ask(brand)
    assert REPO.dead(TENANT, brand) == []
    job = "SELECT id FROM creative_jobs WHERE brand_style_round_id = :r"
    with tenant_session(TENANT) as session:
        job_id = session.execute(text(job), {"r": one.id}).scalar_one()
        assert job_queue.cancel_job(session, job_id)
    assert REPO.dead(OTHER, brand) == []
    options = _service().options(TENANT, brand)
    assert options.preparing is None and options.failed is not None
    assert (options.failed.fail_reason, options.rounds_left) == (br.NOT_STARTED, 3)
    assert _ask(brand).id != one.id


def test_a_dead_job_of_a_paid_round_books_its_quote_once(brand: UUID) -> None:
    _config(brand)
    one = _ask(brand)
    REPO.start_request(TENANT, one.id, at=one.created_at, quoted_usd=Decimal("0.44"))
    with tenant_session(TENANT) as session:
        session.execute(
            text("UPDATE creative_jobs SET status = 'failed' WHERE brand_style_round_id = :r"),
            {"r": one.id},
        )
    for _ in range(2):
        failed = _service().options(TENANT, brand).failed
    assert failed is not None and failed.fail_reason == br.UNCERTAIN
    assert failed.cost_usd == Decimal("0.44") == _spent(brand)


def _job(one: br.StyleRound) -> offline.JobContext:
    return offline.JobContext(
        job_id=uuid4(),
        tenant_id=TENANT,
        draft_id=None,
        kind=job_queue.KIND_BRAND_STYLE_ROUND,
        revision=1,
        position=0,
        vendor_model=job_queue.SEEDREAM_PRO_POOL,
        lane="immediate",
        vendor_priority=0,
        deadline=None,
        brand_style_round_id=one.id,
    )


def test_a_job_cancelled_after_its_answer_was_stored_books_what_it_cost(
    brand: UUID, monkeypatch: pytest.MonkeyPatch
) -> None:
    _config(brand)
    stand, asked = Stand(), _ask(brand)
    with monkeypatch.context() as broken:
        broken.setattr(ai.PostgresRoundLedger, "record", lambda *_a, **_k: 1 / 0)
        stand.work(asked)  # the answer is stored, the money is not
        with tenant_session(TENANT) as session:
            session.execute(
                text("UPDATE creative_jobs SET status = 'cancelled' WHERE brand_style_round_id=:r"),
                {"r": asked.id},
            )
        options = _service(stand).options(TENANT, brand)  # still booking nothing, and no error
        assert options.preparing is not None and _spent(brand) == 0
    for _ in range(2):
        failed = _service(stand).options(TENANT, brand).failed
    assert failed is not None and failed.cost_usd == offline.CALL_USD
    assert failed.raw_response_key in stand.objects.files and _spent(brand) == CENTS


class Dies(BaseException):
    """The worker's process ends."""


@pytest.fixture
def real_ledger() -> Iterator[None]:
    before = claude_tools._consumption_sink
    claude_tools.configure_consumption_sink(None)
    yield
    claude_tools.configure_consumption_sink(before)


def _new_ids(client: Any) -> None:
    """Answers with an id of their own: the ledger keeps one row for each."""
    create = client.create

    def answer(**kwargs: Any) -> Any:
        made = create(**kwargs)
        made.id = f"msg_{uuid4().hex}"
        return made

    client.create = answer


def _booked(brand: UUID, operation: str) -> list[Decimal]:
    with tenant_session(TENANT) as session:
        rows = session.scalars(
            text(
                "SELECT cost_usd FROM consumption_ledger WHERE brand_id = :b AND operation = :o "
                "ORDER BY created_at"
            ),
            {"b": brand, "o": operation},
        )
        return list(rows)


def _dies_storing(stand: Stand, broken: pytest.MonkeyPatch, name: str) -> None:
    put = stand.objects.put_media

    def dies(tenant_id: UUID, key: str, *more: Any) -> None:
        if key.endswith(name):
            raise Dies
        put(tenant_id, key, *more)

    broken.setattr(stand.objects, "put_media", dies)


def test_a_crash_before_storing_the_answer_is_one_row_of_the_ledger(
    brand: UUID, real_ledger: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    _config(brand)
    stand, asked = Stand(), _ask(brand)
    _new_ids(stand.claude)
    stand.load(asked)
    with monkeypatch.context() as broken:
        _dies_storing(stand, broken, "answer.json")
        with pytest.raises(Dies):
            stand.executor.submit(_job(asked))
    assert _booked(brand, ai.FEATURE) == [offline.CALL_USD]
    stand.executor._clock = lambda: datetime.now(UTC) + ai.CALL_WINDOW
    with pytest.raises(offline.SubmissionAborted):
        stand.executor.submit(_job(asked))
    lost = REPO.get(TENANT, asked.id)
    assert lost is not None and lost.fail_reason == br.UNCERTAIN
    assert _booked(brand, ai.FEATURE) == [offline.CALL_USD]  # not its quote on top
    assert _spent(brand) == round(lost.quoted_usd, 2)  # the budget keeps the worst case

    # an earlier round's answer says nothing about the next one
    stand, again = Stand(), _ask(brand)
    stand.load(again)
    stand.claude.answer = offline.ApiError(None)
    with pytest.raises(offline.ApiError):
        stand.executor.submit(_job(again))
    after = REPO.get(TENANT, again.id)
    assert after is not None
    assert _booked(brand, ai.FEATURE) == [offline.CALL_USD, after.quoted_usd]


def test_a_crash_before_storing_a_check_is_one_row_of_the_ledger(
    brand: UUID, real_ledger: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    stand, asked = Stand(), _ask(brand)
    _new_ids(stand.claude)
    _new_ids(stand.checker)
    stand.load(asked)
    task = stand.executor.submit(_job(asked))
    with monkeypatch.context() as broken:
        _dies_storing(stand, broken, "1-check.json")
        with pytest.raises(Dies):
            stand.executor.poll(_job(asked), task)
    stand.executor.poll(_job(asked), task)  # lost: held at its cap in the budget
    both = [offline.CHECK_USD - offline.READ_USD, offline.READ_USD]
    assert sorted(_booked(brand, ai.CHECK_FEATURE)) == both
    stand.checker.errors = [offline.ApiError(500)]
    stand.executor.poll(_job(asked), task)
    stand.executor.poll(_job(asked), task)  # this one has no answer: its row is ours
    assert len(_booked(brand, ai.CHECK_FEATURE)) == 3


def test_a_second_question_without_an_answer_has_its_row_too(
    brand: UUID, real_ledger: None
) -> None:
    stand, asked = Stand(), _ask(brand)
    _new_ids(stand.claude)
    _new_ids(stand.checker)
    stand.checker.fit_errors = [offline.ApiError(500)]
    done = stand.work(asked)
    booked = _booked(brand, ai.CHECK_FEATURE)
    assert len(booked) == 8 and booked.count(offline.READ_USD) == 4
    assert done.cost_usd == offline.CALL_USD + sum(booked)


def _round_job(brand: UUID, *, automatic: bool) -> UUID:
    """A round of `brand` in the queue; which job, by its id."""
    photos = [UUID(p.media_id) for p in samples.read_material(TENANT, brand).photos]
    if automatic:
        one = _service().request_automatic(TENANT, brand, reviewed_photos=photos)
    else:
        one = _ask(brand)
    with tenant_session(TENANT) as session:
        found = "SELECT id FROM creative_jobs WHERE brand_style_round_id = :r"
        return session.execute(text(found), {"r": one.id}).scalar_one()


def _claims(tenants: tuple[UUID, ...] = (TENANT,)) -> list[UUID]:
    """Every job of these businesses that may start now."""
    found, store = [], PostgresQueueStore()
    while claim := store.claim_fair(
        vendor_model=job_queue.SEEDREAM_PRO_POOL,
        size=10,
        worker_id="w",
        lease=timedelta(minutes=5),
        now=datetime.now(UTC),
        tenant_ids=tenants,
    ):
        found.append(claim.job_id)
    return found


def test_two_businesses_of_one_account_run_one_automatic_round_at_a_time(brand: UUID) -> None:
    brands = [brand, *(_with_a_product() for _ in range(3))]
    rounds = {_round_job(b, automatic=True) for b in brands[:2]}
    first = _claims()
    assert len(first) == 1 and first[0] in rounds
    asked = {_round_job(b, automatic=False) for b in brands[2:]}
    assert set(_claims()) == asked  # both of the owner's, with the round still running


@pytest.fixture
def twenty_ahead(brand: UUID) -> Iterator[tuple[UUID, ...]]:
    """Twenty other businesses, each with its automatic round already in the queue."""
    _round_job(brand, automatic=True)
    model = REPO.get(TENANT, _open_round(brand))
    assert model is not None
    tenants = tuple(UUID(f"c0000000-0000-4000-8000-0250425550{i:02d}") for i in range(20))
    for tenant in tenants:
        theirs = _brand(tenant)
        with REPO.on_brand(tenant, theirs) as tx:
            tx.insert_with_job(
                replace(
                    model, id=uuid4(), tenant_id=tenant, brand_id=theirs, request_key=str(uuid4())
                )
            )
        # by tenant: the owner role is a superuser here, so RLS does not narrow it
        _as_owner(
            tenant,
            "UPDATE creative_jobs SET queued_at = now() - interval '5 minutes' "
            "WHERE tenant_id = :t",
            t=tenant,
        )
    yield tenants
    for tenant in tenants:
        with tenant_session(tenant) as session:
            session.execute(text("UPDATE creative_jobs SET status = 'cancelled'"))
    later = datetime.now(UTC) + timedelta(hours=1)
    PostgresQueueStore().recover(now=later, tenant_ids=tenants)


def _open_round(brand: UUID) -> UUID:
    with REPO.on_brand(TENANT, brand) as tx:
        (one,) = [r for r in tx.rounds if r.is_open]
    return one.id


def _lane(round_id: UUID) -> tuple[str, str]:
    with tenant_session(TENANT) as session:
        found = "SELECT lane, status FROM creative_jobs WHERE brand_style_round_id = :r"
        lane, status = session.execute(text(found), {"r": round_id}).one()
    return lane, status


def test_the_owners_tap_takes_a_queued_automatic_round_past_twenty_businesses(
    brand: UUID, twenty_ahead: tuple[UUID, ...]
) -> None:
    _config(brand)
    mine, everyone = _open_round(brand), (TENANT, *twenty_ahead)
    assert len(_claims(everyone)) == 2 and _lane(mine) == ("nightly", "queued")

    assert _ask(brand).id == mine == _ask(brand).id  # two taps, the round there was
    assert _lane(mine) == ("immediate", "queued")
    assert len(_claims(everyone)) == 1 and _lane(mine) == ("immediate", "claimed")
    PostgresQueueStore().recover(now=datetime.now(UTC) + timedelta(minutes=6), tenant_ids=(TENANT,))

    stand, kept = Stand(), REPO.get(TENANT, mine)
    assert kept is not None and stand.work(kept).status == br.READY
    assert len(stand.claude.calls) == 1 and _spent(brand) == CENTS
    assert _count("SELECT count(*) FROM brand_style_rounds WHERE brand_id = :b", b=brand) == 1
    assert _service().options(TENANT, brand).rounds_left == 2  # the owner's two, untouched


def test_the_owners_tap_leaves_a_running_automatic_round_as_it_is(
    brand: UUID, twenty_ahead: tuple[UUID, ...]
) -> None:
    mine = _open_round(brand)
    assert len(_claims()) == 1  # its turn came
    assert _ask(brand).id == mine and _lane(mine) == ("nightly", "claimed")
    assert _count("SELECT count(*) FROM brand_style_rounds WHERE brand_id = :b", b=brand) == 1


@pytest.mark.parametrize("claimed", [True, False])
def test_a_tap_while_a_worker_claims_the_round(brand: UUID, claimed: bool) -> None:
    """The claim's transaction is still open when the owner taps: the tap waits for it, and
    moves the round only if the claim did not happen."""
    job_id, mine, asked = _round_job(brand, automatic=True), _open_round(brand), []
    tap = threading.Thread(target=lambda: asked.append(_ask(brand)))
    with creative_worker_session() as session:
        claim = job_queue.claim_job(
            session,
            job_id=job_id,
            vendor_model=job_queue.SEEDREAM_PRO_POOL,
            size=10,
            worker_id="w",
            lease=timedelta(minutes=5),
            now=datetime.now(UTC),
        )
        assert claim is not None
        tap.start()
        tap.join(timeout=1)
        assert tap.is_alive()
        if not claimed:
            session.rollback()
    tap.join(timeout=20)
    assert [one.id for one in asked] == [mine]
    assert _lane(mine) == (("nightly", "claimed") if claimed else ("immediate", "queued"))


def test_a_worker_never_waits_for_a_tap_and_takes_the_round_moved(brand: UUID) -> None:
    job_id = _round_job(brand, automatic=True)
    with REPO.on_brand(TENANT, brand) as tx:
        assert tx.expedite(tx.rounds[0].id) and not tx.expedite(tx.rounds[0].id)
        assert _claims() == []  # locked by the tap: the next pass takes it
    assert _claims() == [job_id]


def test_the_rounds_that_wait_hide_no_other_job_of_their_lane(brand: UUID) -> None:
    for each in (brand, *(_with_a_product() for _ in range(3))):
        _round_job(each, automatic=True)
    assert len(_claims()) == 1  # three more wait
    pool = job_queue.SEEDREAM_PRO_POOL
    other = queue._enqueue(TENANT, pool, lane=job_queue.LANE_NIGHTLY)
    assert _claims() == [other]


def _with_a_product() -> UUID:
    made = _brand()
    _product(made, "Galletas", 0)
    with tenant_session(TENANT) as session:
        session.execute(
            text(
                "INSERT INTO brand_kits (tenant_id, brand_id, tone_axes, logo_asset_key) "
                "VALUES (:t, :b, '{}'::jsonb, 'k')"
            ),
            {"t": TENANT, "b": made},
        )
    return made


def test_what_an_owner_asked_for_goes_before_an_automatic_round(brand: UUID) -> None:
    photos = [UUID(p.media_id) for p in samples.read_material(TENANT, brand).photos]
    automatic = _service().request_automatic(TENANT, brand, reviewed_photos=photos)
    asked = _ask(_with_a_product())
    store, pool = PostgresQueueStore(), job_queue.SEEDREAM_PRO_POOL
    first = store.claim_fair(
        vendor_model=pool,
        size=4,
        worker_id="w",
        lease=timedelta(minutes=5),
        now=datetime.now(UTC),
        tenant_ids=(TENANT,),
    )
    assert first is not None
    row = store.load(first)
    assert row is not None and row.brand_style_round_id == asked.id != automatic.id
    lane = "SELECT count(*) FROM creative_jobs WHERE brand_style_round_id = :r AND lane = :l"
    assert _count(lane, r=automatic.id, l="nightly") == 1 == _count(lane, r=asked.id, l="immediate")


CUTOUT_STATUSES = ("pending", "ready", "failed", "rejected", "retired", "approved")


def _cutout(brand: UUID, media: UUID, status: str) -> None:
    """The photo's only cutout, in this status."""
    cutout = uuid4()
    with tenant_session(TENANT) as session:
        session.execute(
            text(
                "INSERT INTO product_media_cutouts (id, tenant_id, brand_id, source_media_id, "
                "source_object_key, version, method, key_color, trigger, status, object_key, "
                "model_id, prompt_version, pipeline_version, pricing_table_version, quoted_usd, "
                "request_key, approved_at) VALUES (:id, :t, :b, :m, 'k', 1, 'seedream_key', "
                "'green', 'owner', :s, :key, 'm', 'p', 'p', 'v11', 0, :rk, "
                "CASE WHEN :s = 'approved' THEN now() END)"
            ),
            {
                "id": cutout,
                "t": TENANT,
                "b": brand,
                "m": media,
                "s": status,
                "key": f"seasonal/{TENANT}/{brand}/recortes/{cutout}-1.webp",
                "rk": str(cutout),
            },
        )


@pytest.mark.parametrize("status", CUTOUT_STATUSES)
def test_only_an_approved_cutout_counts(brand: UUID, status: str) -> None:
    media = UUID(samples.read_material(TENANT, brand).photos[0].media_id)
    _cutout(brand, media, status)
    approved = status == "approved"
    assert (samples.read_material(TENANT, brand).photos[0].cut is not None) is approved
    if approved:
        one = _service().request_automatic(TENANT, brand)
        assert {p.media_id for p in one.inputs.photos.values()} == {str(media)}
        return
    # not even to the owner: without a photo of an earlier round, one has to be chosen
    with pytest.raises(br.MissingMinimum) as refused:
        _service().request_more(TENANT, brand, request_key=str(uuid4()), user_id=None)
    assert refused.value.choose_photo


def test_two_requests_at_once_give_one_round(brand: UUID) -> None:
    found: list[UUID] = []
    gate = threading.Barrier(4)

    def ask() -> None:
        gate.wait()
        found.append(_ask(brand).id)

    threads = [threading.Thread(target=ask) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert len(found) == 4 and len(set(found)) == 1
    jobs = "SELECT count(*) FROM creative_jobs WHERE brand_style_round_id = :r"
    assert _count(jobs, r=found[0]) == 1


def test_the_database_itself_keeps_one_open_round(brand: UUID) -> None:
    one = _ask(brand)
    with pytest.raises(IntegrityError, match="uq_brand_style_rounds_open"):
        with tenant_session(TENANT) as session:
            session.execute(
                text(
                    "INSERT INTO brand_style_rounds (tenant_id, brand_id, request_key, trigger, "
                    "requested_n, input_fingerprint, model_id, prompt_version, "
                    "pricing_table_version, quoted_usd) SELECT tenant_id, brand_id, 'other', "
                    "trigger, 4, 'f', 'm', 'p', 'v12', 0 FROM brand_style_rounds WHERE id = :r"
                ),
                {"r": one.id},
            )


def test_a_job_has_exactly_the_subject_of_its_kind(brand: UUID) -> None:
    one = _ask(brand)
    with tenant_session(TENANT) as session:
        again = job_queue.enqueue_brand_style_round_job(
            session,
            tenant_id=TENANT,
            round_id=one.id,
            pricing_version="v12",
            pipeline_version="x",
        )
        job = job_queue.load_job(session, again.job_id)
    assert not again.created and job is not None
    assert (job.kind, job.brand_style_round_id) == (job_queue.KIND_BRAND_STYLE_ROUND, one.id)
    with pytest.raises(IntegrityError, match="ck_creative_jobs_brand_style_round_kind"):
        _as_owner(TENANT, "UPDATE creative_jobs SET kind = 'final' WHERE id = :j", j=again.job_id)


def test_the_money_is_booked_once(brand: UUID) -> None:
    with tenant_session(TENANT) as session:
        session.add(
            orm.CreativeEngineConfig(
                tenant_id=TENANT, brand_id=brand, monthly_budget_cap_usd=Decimal(20)
            )
        )
    one, ledger = _ask(brand), ai.PostgresRoundLedger()
    lost = {"cost_usd": Decimal("0.44"), "occurred_at": one.created_at, "answer": None}
    assert ledger.record(one, **lost) is True
    assert ledger.record(one, **lost) is False
    with tenant_session(TENANT) as session:
        spent = session.scalar(
            select(orm.CreativeEngineConfig.budget_spent_usd).where(
                orm.CreativeEngineConfig.brand_id == brand
            )
        )
        event = session.get(orm.CreativeUsageEvent, ai.usage_event_id(one.id))
        assert event is not None and event.draft_id is None and event.paid_by == "platform"
    assert spent == Decimal("0.44") == event.cost_usd
    ledgered = "SELECT count(*) FROM consumption_ledger WHERE idempotency_key = :k"
    assert _count(ledgered, k=f"brand-style-round:{one.id}") == 1


def test_another_business_sees_nothing(brand: UUID) -> None:
    done = Stand().work(_ask(brand))
    _brand(OTHER)
    assert REPO.get(OTHER, done.id) is None
    assert REPO.version_round(OTHER, done.accepted[0].version_id) is None
    assert REPO.proposals(OTHER, brand) == []
    assert not REPO.settle(OTHER, done.id, status="failed", reason="x", at=done.created_at)
    assert _service().options(OTHER, brand).proposals == ()


def test_a_settled_round_is_history(brand: UUID) -> None:
    done = Stand().work(_ask(brand))
    REPO.note_discarded(TENANT, done.id, br.DiscardedStyle(9, ("late",)))
    assert not REPO.start_request(TENANT, done.id, at=done.created_at, quoted_usd=Decimal("0.1"))
    assert REPO.get(TENANT, done.id) == done


def _member(tenant: UUID, role: str) -> UUID:
    """A member with a login; returns its auth user id."""
    auth = uuid4()
    with admin_session() as session:
        email = f"{auth.hex}@example.com"
        user = User(tenant_id=tenant, auth_user_id=auth, email=email, display_name="Equipo")
        session.add(user)
        session.flush()
        session.add(TenantMember(tenant_id=tenant, user_id=user.id, role=role))
    return auth


def test_the_email_reads_only_its_own_business(brand: UUID) -> None:
    """m-25389269: the reads of the «options ready» email go through RLS."""
    stand = Stand()
    one = stand.work(_ask(brand))
    reads = brand_style_mail.PostgresStyleMailReads()
    versions = [s.version_id for s in one.accepted]
    other = uuid4()
    login, address = uuid4(), f"{uuid4().hex}@example.com"
    with admin_session() as session:
        user = User(tenant_id=TENANT, auth_user_id=login, email=address, display_name="Dueña")
        session.add(user)
        session.flush()
        session.add(TenantMember(tenant_id=TENANT, user_id=user.id, role="owner"))
    outbox = FakeMailer()
    assert brand_style_mail.send_ready_mail(
        one,
        mailer=lambda: outbox,
        verify=lambda auth, email: email if auth == login else None,
        base_url=lambda: "https://app.example.com",
        enabled=lambda _t: True,
    )
    assert [m.to for m in outbox.sent] == [address]
    assert (login, address) in reads.owners(TENANT)
    agent = _member(TENANT, "agent")
    _brand(OTHER)
    stranger = _member(OTHER, "owner")
    found = {auth for auth, _email in reads.owners(TENANT)}
    assert login in found and not found & {agent, stranger}
    assert reads.business(TENANT, brand)
    with pytest.raises(NoResultFound):
        reads.business(other, brand)
    assert reads.owners(other) == []
    assert not reads.chosen(TENANT, brand, versions)
    assert not reads.has_style(TENANT, brand)
    brand_style.activate(
        tenant_id=TENANT,
        brand_id=brand,
        version_id=versions[0],
        kind="choose",
        request_key=str(uuid4()),
        actor_user_id=None,
    )
    assert reads.chosen(TENANT, brand, versions)
    assert reads.has_style(TENANT, brand) and not reads.has_style(other, brand)
    assert not reads.chosen(other, brand, versions)
