"""The product cutouts against Postgres (m-25042551, migration 0205): each attempt with its
one job in one transaction, RLS, one approved cutout per photo, a piece never takes an
unapproved one, the photo a piece pins through its cutout cannot be removed, and the row
outlives the photo."""

from __future__ import annotations

import threading
from dataclasses import replace
from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from packages.api.tests.test_brand_style_db import _save
from packages.api.tests.test_piece_media_refs_db import _as_owner, _piece, _product_photo
from packages.api.tests.test_piece_media_refs_db import _provision as _provision_media
from qualify_creative import product_cutout as pc
from qualify_shared.db.session import tenant_session
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError

from qualify_api.catalog.service import CatalogService, MediaInUse
from qualify_api.creative import job_queue as q
from qualify_api.creative import product_cutout_ai as ai
from qualify_api.creative import product_cutouts as cutouts
from qualify_api.creative.models import PieceLayer

pytestmark = pytest.mark.db

TENANT = UUID("a0000000-0000-4000-8000-000025042551")
OTHER = UUID("b0000000-0000-4000-8000-000025042551")
NOW = datetime(2026, 12, 22, 15, 0, tzinfo=UTC)
CUT = pc.ProductCut(b"", 100, 120, 0.25, (0.2, 0.2, 0.8, 0.8), 0.0012, (0, 235, 40))


def _provision(tenant: UUID) -> tuple[UUID, UUID]:
    _as_owner(tenant, "DELETE FROM content_drafts WHERE tenant_id = :t", t=tenant)
    _as_owner(tenant, "DELETE FROM product_media_cutouts WHERE tenant_id = :t", t=tenant)
    brand, user, _ = _provision_media(tenant)
    return brand, user


@pytest.fixture(autouse=True)
def _automatic_cutting(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cutouts, "CUT_NEW_PHOTOS_AUTOMATICALLY", True)


@pytest.fixture
def owner() -> tuple[UUID, UUID]:
    return _provision(TENANT)


def _service(cap: int = cutouts.DAILY_PHOTO_CAP, on: bool = True) -> cutouts.ProductCutoutService:
    return cutouts.ProductCutoutService(enabled=lambda _t: on, daily_cap=cap)


REPO = cutouts.PostgresCutoutRepository()


def _ready(cutout: cutouts.Cutout, *, key: str = "green") -> None:
    """What the worker leaves after a paid call."""
    assert REPO.start_request(TENANT, cutout.id, at=NOW, key_color=cutout.key_color or key)
    raw = ai.ProductCutoutExecutor._key(cutout, 2)  # noqa: SLF001
    view = ai.ProductCutoutExecutor._key(cutout, 1)  # noqa: SLF001
    assert _service().mark_ready(TENANT, cutout.id, object_key=view, raw_object_key=raw, cut=CUT)


def _new(brand: UUID) -> tuple[UUID, cutouts.Cutout]:
    _product, media, _key = _product_photo(TENANT, brand)
    cutout = _service().cut_new_photo(TENANT, brand, media)
    assert cutout is not None
    return media, cutout


def _layer(brand: UUID, draft: UUID, cutout_id: UUID | None, position: int = 0) -> None:
    """One slide of the piece, drawn (or not) with a cutout, which needs a style (0208)."""
    style = cutout_id and _save(brand, tenant=TENANT)
    ids = {"t": TENANT, "b": brand, "d": draft}
    with tenant_session(TENANT) as session:
        found = text("SELECT id FROM piece_versions WHERE draft_id = :d")
        if (version := session.execute(found, ids).scalar_one_or_none()) is None:
            version = session.execute(
                text(
                    "INSERT INTO piece_versions (tenant_id, brand_id, draft_id, revision, status)"
                    " VALUES (:t, :b, :d, 1, 'active') RETURNING id"
                ),
                ids,
            ).scalar_one()
    with tenant_session(TENANT) as session:
        session.add(
            PieceLayer(
                tenant_id=TENANT,
                brand_id=brand,
                draft_id=draft,
                version_id=version,
                position=position,
                layout_id="headline_top",
                layout_version=1,
                spec={"title": "Copa"},
                spec_sha256="a" * 64,
                source="model",
                model_id="claude-test",
                prompt_version="layer-v1",
                pipeline_version="image-pipeline-v1",
                cutout_id=cutout_id,
                style_version_id=style,
                recipe_variant_id=style and "product_hero",
            )
        )


def test_an_attempt_has_one_job_on_the_seedream_pool(owner: tuple[UUID, UUID]) -> None:
    _media, cutout = _new(owner[0])
    with tenant_session(TENANT) as session:
        again = q.enqueue_product_cutout_job(
            session,
            tenant_id=TENANT,
            cutout_id=cutout.id,
            pricing_version="v11",
            pipeline_version=cutout.pipeline_version,
        )
        job = q.load_job(session, again.job_id)
    assert not again.created and job is not None
    assert (job.kind, job.product_cutout_id) == (q.KIND_PRODUCT_CUTOUT, cutout.id)
    assert job.draft_id is None and job.vendor_model == q.SEEDREAM_PRO_POOL
    assert job.pricing_version == "v11"


def test_the_switch_off_leaves_no_row_and_no_job(owner: tuple[UUID, UUID]) -> None:
    _product, media, _key = _product_photo(TENANT, owner[0])
    assert _service(on=False).cut_new_photo(TENANT, owner[0], media) is None
    assert cutouts.ProductCutoutService().cut_new_photo(TENANT, owner[0], media) is None
    with tenant_session(TENANT) as session:
        for table in ("product_media_cutouts", "creative_jobs WHERE product_cutout_id NOTNULL"):
            assert session.execute(text(f"SELECT count(*) FROM {table}")).scalar_one() == 0


def test_the_row_reads_back_whole(owner: tuple[UUID, UUID]) -> None:
    media, cutout = _new(owner[0])
    _ready(cutout)
    first = _service().photo(TENANT, owner[0], media).cutout
    assert first is not None and (first.width, first.height, first.bbox) == (100, 120, CUT.bbox)
    assert first.key_left == Decimal("0.0012") and first.key_color == "green"
    _service().reject(TENANT, owner[0], first.id, owner[1], try_other_way=True)
    second = REPO.list_brand(TENANT, owner[0])[0][1][-1]
    _ready(second)
    kept = REPO.get(TENANT, second.id)
    assert kept is not None and (kept.attempt, kept.key_color) == (2, "magenta")
    assert kept.creation_charge_id is None


def test_a_row_of_the_retired_outline_reads_back_and_is_approved(
    owner: tuple[UUID, UUID],
) -> None:
    brand, user = owner
    media, cutout = _new(brand)
    old = replace(
        cutout,
        id=uuid4(),
        version=2,
        method=cutouts.METHOD_OUTLINE,
        trigger=cutouts.TRIGGER_SECOND_WAY,
        request_key=f"{media}:2",
    )
    shape = (((0.1, 0.1), (0.9, 0.1), (0.5, 0.9)),)
    with REPO.on_photo(TENANT, brand, media) as tx:
        tx.insert_with_job(old)
        tx.save(
            replace(
                old,
                status=cutouts.READY,
                object_key=ai.ProductCutoutExecutor._key(old, 1),  # noqa: SLF001
                outline=shape,
                photo_width=1080,
                photo_height=1350,
            )
        )
    _service().approve(TENANT, brand, old.id, user)
    used = _service().approved_cutout(TENANT, brand, media)
    assert used is not None and used.outline == shape
    assert (used.photo_width, used.photo_height) == (1080, 1350)


def test_the_stamp_is_taken_once(owner: tuple[UUID, UUID]) -> None:
    _media, cutout = _new(owner[0])
    assert REPO.start_request(TENANT, cutout.id, at=NOW, key_color="magenta")
    assert not REPO.start_request(TENANT, cutout.id, at=NOW, key_color="green")
    stamped = REPO.get(TENANT, cutout.id)
    assert stamped is not None and stamped.key_color == "magenta"
    REPO.clear_request(TENANT, cutout.id)
    assert REPO.start_request(TENANT, cutout.id, at=NOW, key_color="green")


def test_another_business_neither_sees_nor_decides(owner: tuple[UUID, UUID]) -> None:
    media, cutout = _new(owner[0])
    _ready(cutout)
    brand, user = _provision(OTHER)
    assert REPO.get(OTHER, cutout.id) is None
    assert _service().queue(OTHER, owner[0]) == ()
    with pytest.raises(cutouts.CutoutNotFound):
        _service().approve(OTHER, brand, cutout.id, user)
    with pytest.raises(cutouts.PhotoGone):
        _service().request_cutout(OTHER, brand, media, user)
    values = {
        "tenant_id": TENANT,
        "brand_id": owner[0],
        "source_object_key": "x",
        "version": 1,
        "method": cutouts.METHOD_KEY,
        "trigger": cutouts.TRIGGER_OWNER,
        "model_id": "m",
        "prompt_version": "p",
        "pipeline_version": "p",
        "pricing_table_version": "v11",
        "quoted_usd": 0,
        "request_key": "x",
    }
    insert = text(
        f"INSERT INTO product_media_cutouts ({', '.join(values)}) "
        f"VALUES ({', '.join(':' + name for name in values)})"
    )
    with tenant_session(OTHER) as session, pytest.raises(DBAPIError, match="row-level security"):
        session.execute(insert, values)


def test_one_approved_cutout_per_photo(owner: tuple[UUID, UUID]) -> None:
    brand, user = owner
    media, first = _new(brand)
    _ready(first)
    _service().reject(TENANT, brand, first.id, user, try_other_way=True)
    second = REPO.list_brand(TENANT, brand)[0][1][-1]
    _ready(second)
    _service().approve(TENANT, brand, second.id, user)
    _service().approve(TENANT, brand, first.id, user)
    used = _service().approved_cutout(TENANT, brand, media)
    assert used is not None and used.id == first.id
    with tenant_session(TENANT) as session, pytest.raises(IntegrityError):
        session.execute(
            text(
                "UPDATE product_media_cutouts SET status = 'approved', approved_at = now() "
                "WHERE id = :id"
            ),
            {"id": second.id},
        )


def test_a_piece_never_takes_an_unapproved_cutout(owner: tuple[UUID, UUID]) -> None:
    brand, user = owner
    _media, cutout = _new(brand)
    draft = _piece(TENANT, brand)
    _layer(brand, draft, None)
    for step in ("pending", "ready", "rejected"):
        if step == "ready":
            _ready(cutout)
        if step == "rejected":
            _service().reject(TENANT, brand, cutout.id, user)
        with pytest.raises(IntegrityError, match="not approved"):
            _layer(brand, draft, cutout.id, position=1)
    _service().approve(TENANT, brand, cutout.id, user)
    _layer(brand, draft, cutout.id, position=1)
    # the piece that already has it keeps it; a new one does not get it
    _service().stop_using(TENANT, brand, cutout.id, user)
    _layer(brand, draft, cutout.id, position=2)
    with pytest.raises(IntegrityError, match="not approved"):
        _layer(brand, _piece(TENANT, brand), cutout.id)


def test_a_photo_a_piece_uses_cut_out_is_not_removed(owner: tuple[UUID, UUID]) -> None:
    brand, user = owner
    media, cutout = _new(brand)
    _ready(cutout)
    _service().approve(TENANT, brand, cutout.id, user)
    product = REPO.list_brand(TENANT, brand)[0][0].product_id
    draft = _piece(TENANT, brand)
    _layer(brand, draft, cutout.id)
    catalog = CatalogService(store=object())  # type: ignore[arg-type]  # rows only
    with pytest.raises(MediaInUse):
        catalog.remove_media(tenant_id=TENANT, product_id=product, media_id=media)
    _as_owner(TENANT, "DELETE FROM content_drafts WHERE id = :d", d=draft)
    catalog.remove_media(tenant_id=TENANT, product_id=product, media_id=media)
    kept = REPO.get(TENANT, cutout.id)  # what was paid is still accounted for
    assert kept is not None and kept.source_media_id is None and kept.source_object_key
    assert _service().queue(TENANT, brand) == ()
    with pytest.raises(cutouts.PhotoGone):
        _service().approve(TENANT, brand, cutout.id, user)


def test_a_removed_product_is_neither_listed_nor_queued(owner: tuple[UUID, UUID]) -> None:
    brand, user = owner
    media, cutout = _new(brand)
    ((photo, _rows),) = REPO.list_brand(TENANT, brand)
    CatalogService(store=object()).update_product(  # type: ignore[arg-type]  # rows only
        tenant_id=TENANT, product_id=photo.product_id, is_active=False
    )
    assert _service().queue(TENANT, brand) == ()
    with pytest.raises(cutouts.PhotoGone):
        _service().request_cutout(TENANT, brand, media, user)
    with REPO.on_cutout(TENANT, cutout.id) as tx:
        assert tx.photo is None


def test_a_cutout_never_takes_a_creation(owner: tuple[UUID, UUID]) -> None:
    _media, cutout = _new(owner[0])
    with tenant_session(TENANT) as session, pytest.raises(IntegrityError):
        session.execute(
            text("UPDATE product_media_cutouts SET creation_charge_id = :c WHERE id = :id"),
            {"c": uuid4(), "id": cutout.id},
        )


def test_the_cost_is_booked_once_as_ours(owner: tuple[UUID, UUID]) -> None:
    _media, cutout = _new(owner[0])
    ledger = ai.PostgresCutoutUsageLedger()
    booking = {
        "provider": ai.BYTEPLUS,
        "unit": ai.KEY_USAGE_UNIT,
        "cost_usd": Decimal("0.045"),
        "occurred_at": NOW,
        "pieces": 1,
    }
    assert ledger.record(cutout, **booking)  # type: ignore[arg-type]
    assert not ledger.record(cutout, **booking)  # type: ignore[arg-type]
    with tenant_session(TENANT) as session:
        paid_by, version = session.execute(
            text("SELECT paid_by, pricing_table_version FROM creative_usage_events WHERE id = :i"),
            {"i": ai.usage_event_id(cutout.id)},
        ).one()
        charges = session.execute(text("SELECT count(*) FROM creation_charges")).scalar_one()
    assert (paid_by, version, charges) == ("platform", "v11", 0)


def test_the_cap_holds_with_uploads_at_the_same_time(owner: tuple[UUID, UUID]) -> None:
    brand, _user = owner
    photos = [_product_photo(TENANT, brand)[1] for _ in range(6)]
    service = _service(cap=2)
    threads = [
        threading.Thread(target=service.cut_new_photo, args=(TENANT, brand, media))
        for media in photos
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join(30)
    assert len(service.queue(TENANT, brand)) == 2


def test_the_same_photo_asked_twice_at_once_is_one_attempt(owner: tuple[UUID, UUID]) -> None:
    brand, user = owner
    media = _product_photo(TENANT, brand)[1]
    threads = [
        threading.Thread(target=_service().request_cutout, args=(TENANT, brand, media, user))
        for _ in range(4)
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join(30)
    ((_photo, rows),) = REPO.list_brand(TENANT, brand)
    assert len(rows) == 1


def test_a_travel_business_is_read_from_its_saved_sector(owner: tuple[UUID, UUID]) -> None:
    brand, user = owner
    with tenant_session(TENANT) as session:
        session.execute(
            text(
                "INSERT INTO brand_kit_details (tenant_id, brand_id, connect) "
                'VALUES (:t, :b, \'{"sector": "travel_lifestyle"}\') '
                "ON CONFLICT (brand_id) DO UPDATE SET connect = excluded.connect"
            ),
            {"t": TENANT, "b": brand},
        )
    try:
        media = _product_photo(TENANT, brand)[1]
        assert _service().cut_new_photo(TENANT, brand, media) is None
        asked = _service().request_cutout(TENANT, brand, media, user)
        assert asked.state == cutouts.STATE_WORKING
    finally:
        _as_owner(TENANT, "DELETE FROM brand_kit_details WHERE brand_id = :b", b=brand)


def test_the_paths_must_be_the_attempts_own(owner: tuple[UUID, UUID]) -> None:
    _media, cutout = _new(owner[0])
    _media2, other = _new(owner[0])
    with pytest.raises(IntegrityError), REPO.on_cutout(TENANT, cutout.id) as tx:
        tx.save(replace(cutout, object_key=ai.ProductCutoutExecutor._key(other, 1)))  # noqa: SLF001
