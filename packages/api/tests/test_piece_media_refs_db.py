"""`db`-marked tests of the «Usar mi foto» delete lock (m-25017286, ADR 49 §2.6, 0200)
against the compose Postgres: a piece's reference keeps its Galería or catalog photo from
being removed — also an unapproved draft (6a) — until the piece is deleted, purged, or
published more than 30 days ago with nothing scheduled (6c); another business neither sees
nor blocks anything; the daily reconciler still finishes tombstones; «Quitar» tells the
owner which publication uses it. Rows only (a fake gate stands in for R2)."""

from __future__ import annotations

import os
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from qualify_shared.db.admin import admin_session
from qualify_shared.db.session import tenant_session
from sqlalchemy import create_engine, select, text
from sqlalchemy.exc import DBAPIError, IntegrityError

from qualify_api.catalog.business_media import BusinessMediaService
from qualify_api.catalog.business_media_models import BusinessMedia
from qualify_api.catalog.business_media_uses import pieces_using
from qualify_api.catalog.models import BrandProduct, ProductMedia
from qualify_api.catalog.service import CatalogService, MediaInUse
from qualify_api.connections.models import PlatformApp, SocialConnection
from qualify_api.creative import media_refs
from qualify_api.creative import models as creative
from qualify_api.planner.models import CalendarEvent
from qualify_api.tenancy.models import Brand, Tenant, User

pytestmark = pytest.mark.db

TENANT_A = UUID("a0000000-0000-4000-8000-000025017286")
TENANT_B = UUID("b0000000-0000-4000-8000-000025017286")
NOW = datetime.now(UTC)


class _Deleted:
    objects = 0
    bytes = 0


class FakeGate:
    """What `BusinessMediaService.remove_business_media` asks of R2."""

    def __init__(self) -> None:
        self.deleted: list[UUID] = []

    def delete_gallery_media(self, tenant_id: UUID, media_id: UUID) -> _Deleted:
        self.deleted.append(media_id)
        return _Deleted()


def _provision(tenant_id: UUID) -> tuple[UUID, UUID, UUID]:
    """(brand, user, connection) of `tenant_id`; the tenant's pieces and media wiped."""
    with admin_session() as session:
        if session.get(Tenant, tenant_id) is None:
            session.add(
                Tenant(
                    id=tenant_id,
                    name=f"refs-{tenant_id}",
                    country="CO",
                    timezone="America/Bogota",
                    currency="COP",
                )
            )
            session.flush()
        brand = session.scalar(select(Brand).where(Brand.tenant_id == tenant_id))
        if brand is None:
            brand = Brand(tenant_id=tenant_id, name="refs-brand")
            session.add(brand)
            session.flush()
        app = PlatformApp(app_id=f"app-{uuid4()}", secret_ref="ref", api_version="v21.0")
        user = User(tenant_id=tenant_id, email=f"u-{uuid4()}@p.co", display_name="U")
        session.add_all([app, user])
        session.flush()
        brand_id, app_id, user_id = brand.id, app.id, user.id
    with tenant_session(tenant_id) as session:
        session.execute(text("DELETE FROM calendar_events WHERE tenant_id = :t"), {"t": tenant_id})
    _as_owner(tenant_id, "DELETE FROM content_drafts WHERE tenant_id = :t", t=tenant_id)
    with tenant_session(tenant_id) as session:
        for table in ("business_media", "product_media", "brand_products"):
            session.execute(text(f"DELETE FROM {table} WHERE tenant_id = :t"), {"t": tenant_id})
        conn = SocialConnection(
            tenant_id=tenant_id,
            platform_app_id=app_id,
            platform="instagram",
            account_type="business",
            external_account_id=f"ig-{uuid4()}",
            linked_page_id="page-1",
            granted_scopes=["basic"],
            status="active",
            access_posture="development",
            current_credential_version=0,
            connected_by_user_id=user_id,
        )
        session.add(conn)
        session.flush()
        connection_id = conn.id
    return brand_id, user_id, connection_id


@pytest.fixture
def world() -> dict[str, tuple[UUID, UUID, UUID]]:
    return {"a": _provision(TENANT_A), "b": _provision(TENANT_B)}


def _photo(tenant: UUID, brand: UUID) -> UUID:
    media_id = uuid4()
    with tenant_session(tenant) as session:
        session.add(
            BusinessMedia(
                id=media_id,
                tenant_id=tenant,
                brand_id=brand,
                media_type="image",
                object_key=f"gallery/{tenant}/{media_id}/photo.jpg",
                content_type="image/jpeg",
                width=1080,
                height=1350,
                pipeline_version="gallery-ingest-v1",
            )
        )
    return media_id


def _product_photo(tenant: UUID, brand: UUID) -> tuple[UUID, UUID, str]:
    product_id, media_id = uuid4(), uuid4()
    key = f"t/{tenant}/uploads/catalog/{product_id}/{media_id}.jpg"
    with tenant_session(tenant) as session:
        session.add(
            BrandProduct(
                id=product_id,
                tenant_id=tenant,
                brand_id=brand,
                name=f"Copa {product_id.hex[:6]}",
                slug=f"copa-{product_id.hex[:8]}",
            )
        )
        session.flush()
        session.add(
            ProductMedia(
                id=media_id,
                tenant_id=tenant,
                brand_id=brand,
                product_id=product_id,
                media_type="image",
                object_key=key,
                content_type="image/jpeg",
            )
        )
    return product_id, media_id, key


def _piece(tenant: UUID, brand: UUID, *, title: str = "Copa de fresa", status: str = "generated"):
    with tenant_session(tenant) as session:
        brief = creative.ContentBrief(
            tenant_id=tenant,
            brand_id=brand,
            objective="sale",
            topic=title,
            platform="instagram",
            format="feed_4_5",
            intent="organic",
            content_type="promotion",
            image_route="from_upload",
            media={},
        )
        session.add(brief)
        session.flush()
        draft = creative.ContentDraft(
            tenant_id=tenant,
            brief_id=brief.id,
            brand_id=brand,
            status=status,
            pipeline_version="test",
            title=title,
        )
        session.add(draft)
        session.flush()
        return draft.id


def _ref(tenant: UUID, brand: UUID, draft: UUID, ref: str) -> None:
    with tenant_session(tenant) as session:
        media_refs.reference(session, tenant_id=tenant, brand_id=brand, draft_id=draft, ref=ref)


def _event(w: tuple[UUID, UUID, UUID], tenant: UUID, draft: UUID, *, status: str, at: datetime):
    brand, user, connection = w
    with tenant_session(tenant) as session:
        session.add(
            CalendarEvent(
                tenant_id=tenant,
                brand_id=brand,
                post_id=draft,
                connection_id=connection,
                scheduled_at=at,
                scheduled_tz="America/Bogota",
                status=status,
                created_by_user_id=user,
                created_at=at,
                updated_at=at,
            )
        )


def _tombstone(tenant: UUID, media_id: UUID) -> None:
    with tenant_session(tenant) as session:
        session.execute(
            text("UPDATE business_media SET deleted_at = now() WHERE id = :m"), {"m": media_id}
        )


def _as_owner(tenant: UUID, sql: str, **params: object) -> None:
    """The app never deletes a draft (`qualify_app` has no DELETE on it): the business's
    deletion does, as the owner role — under the tenant's RLS like everyone else."""
    engine = create_engine(os.environ["QUALIFY_MIGRATION_DSN"])
    try:
        with engine.begin() as conn:
            conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(tenant)})
            conn.execute(text(sql), params)
    finally:
        engine.dispose()


def _delete_draft(tenant: UUID, draft: UUID) -> None:
    _as_owner(tenant, "DELETE FROM content_drafts WHERE id = :d", d=draft)


def _discard(tenant: UUID, draft: UUID) -> None:
    with tenant_session(tenant) as session:
        session.execute(
            text("UPDATE content_drafts SET status = 'rejected' WHERE id = :d"), {"d": draft}
        )


def _service() -> tuple[BusinessMediaService, FakeGate]:
    gate = FakeGate()
    return BusinessMediaService(gate=gate, staging_root=Path("/nonexistent")), gate  # type: ignore[arg-type]


def test_an_unapproved_draft_keeps_its_gallery_photo_until_it_is_deleted(world) -> None:
    brand = world["a"][0]
    photo = _photo(TENANT_A, brand)
    draft = _piece(TENANT_A, brand, title="Copa de fresa")
    _ref(TENANT_A, brand, draft, f"n:{photo}")
    _ref(TENANT_A, brand, draft, f"n:{photo}")  # idempotent

    with pytest.raises(IntegrityError) as refused:
        _tombstone(TENANT_A, photo)
    assert media_refs.is_in_use_refusal(refused.value)
    with pytest.raises(IntegrityError):  # a direct delete of the live row too
        with tenant_session(TENANT_A) as session:
            session.execute(text("DELETE FROM business_media WHERE id = :m"), {"m": photo})

    service, gate = _service()
    with pytest.raises(MediaInUse) as quitar:
        service.remove_business_media(tenant_id=TENANT_A, media_id=photo)
    assert quitar.value.args[0] == (
        "No puedes quitar esta foto todavía: la usa tu publicación «Copa de fresa». "
        "Cuando borres esa publicación, podrás quitarla."
    )
    assert [h.draft_id for h in quitar.value.holders] == [draft]
    assert gate.deleted == []  # nothing left R2
    assert pieces_using(tenant_id=TENANT_A, media_id=photo) == (draft,)

    _discard(TENANT_A, draft)  # «Descartar» frees the photo
    service.remove_business_media(tenant_id=TENANT_A, media_id=photo)
    assert gate.deleted == [photo]
    with tenant_session(TENANT_A) as session:
        assert session.get(BusinessMedia, photo) is None


def test_two_publications_are_named_in_the_refusal(world) -> None:
    brand = world["a"][0]
    photo = _photo(TENANT_A, brand)
    for title in ("Primera", "Segunda", "Tercera"):
        _ref(TENANT_A, brand, _piece(TENANT_A, brand, title=title), f"n:{photo}")
    service, _gate = _service()
    with pytest.raises(MediaInUse) as quitar:
        service.remove_business_media(tenant_id=TENANT_A, media_id=photo)
    text_ = quitar.value.args[0]
    assert text_.startswith("No puedes quitar esta foto todavía: la usan 3 de tus publicaciones:")
    assert "y otra más." in text_ and "pieza" not in text_ and "borrador" not in text_


def test_a_publication_holds_its_photo_30_days_unless_still_scheduled(world) -> None:
    w = world["a"]
    brand = w[0]
    recent, old, old_scheduled, purged = (_photo(TENANT_A, brand) for _ in range(4))
    dates = ((recent, NOW - timedelta(days=10)), (old, NOW - timedelta(days=31)))
    for media_id, published_at in dates:
        draft = _piece(TENANT_A, brand, status="published")
        _ref(TENANT_A, brand, draft, f"n:{media_id}")
        _event(w, TENANT_A, draft, status="published", at=published_at)
    draft = _piece(TENANT_A, brand, status="published")
    _ref(TENANT_A, brand, draft, f"n:{old_scheduled}")
    _event(w, TENANT_A, draft, status="published", at=NOW - timedelta(days=40))
    _event(w, TENANT_A, draft, status="scheduled", at=NOW + timedelta(days=2))
    draft = _piece(TENANT_A, brand)
    _ref(TENANT_A, brand, draft, f"n:{purged}")
    with tenant_session(TENANT_A) as session:
        session.execute(
            text("UPDATE content_drafts SET media_purged_at = now() WHERE id = :d"), {"d": draft}
        )

    with pytest.raises(IntegrityError):
        _tombstone(TENANT_A, recent)
    with pytest.raises(IntegrityError):
        _tombstone(TENANT_A, old_scheduled)
    _tombstone(TENANT_A, old)  # day 31: nobody had to do anything
    _tombstone(TENANT_A, purged)  # released by the purge mark, not by R2
    # the reconciler finishes tombstones; the expired references go with the row
    with tenant_session(TENANT_A) as session:
        session.execute(
            text("DELETE FROM business_media WHERE id IN (:a, :b)"), {"a": old, "b": purged}
        )
        left = session.scalars(
            select(creative.PieceMediaRef.business_media_id).where(
                creative.PieceMediaRef.business_media_id.in_([old, purged])
            )
        ).all()
    assert left == []


def test_a_catalog_photo_in_use_cannot_be_removed(world) -> None:
    brand = world["a"][0]
    product, media_id, key = _product_photo(TENANT_A, brand)
    with tenant_session(TENANT_A) as session:
        ref = media_refs.resolve_own_photo(session, brand_id=brand, object_key=key)
        assert media_refs.resolve_own_photo(session, brand_id=brand, object_key="t/x/y.jpg") is None
    assert ref == f"p:{media_id}"
    draft = _piece(TENANT_A, brand, title="Copa")
    _ref(TENANT_A, brand, draft, ref)

    catalog = CatalogService(store=object())  # type: ignore[arg-type]  # rows only
    with pytest.raises(MediaInUse) as refused:
        catalog.remove_media(tenant_id=TENANT_A, product_id=product, media_id=media_id)
    assert "«Copa»" in refused.value.args[0]
    with pytest.raises(IntegrityError):
        with tenant_session(TENANT_A) as session:
            session.execute(text("DELETE FROM product_media WHERE id = :m"), {"m": media_id})

    _delete_draft(TENANT_A, draft)  # the piece deleted: its references go with it (CASCADE)
    catalog.remove_media(tenant_id=TENANT_A, product_id=product, media_id=media_id)
    with tenant_session(TENANT_A) as session:
        assert session.get(ProductMedia, media_id) is None


def test_another_business_neither_sees_nor_blocks(world) -> None:
    brand_a, brand_b = world["a"][0], world["b"][0]
    photo_b = _photo(TENANT_B, brand_b)
    draft_a = _piece(TENANT_A, brand_a)
    # A cannot reference B's photo: not found under A's RLS, and the key carries tenant_id
    with pytest.raises(media_refs.OwnPhotoGone):
        _ref(TENANT_A, brand_a, draft_a, f"n:{photo_b}")
    with pytest.raises((IntegrityError, DBAPIError)):
        with tenant_session(TENANT_A) as session:
            session.execute(
                text(
                    "INSERT INTO piece_media_refs (tenant_id, brand_id, draft_id,"
                    " business_media_id) VALUES (:t, :b, :d, :m)"
                ),
                {"t": TENANT_A, "b": brand_a, "d": draft_a, "m": photo_b},
            )
    # B's own reference is invisible to A, and B's photo goes when B's piece is gone
    draft_b = _piece(TENANT_B, brand_b)
    _ref(TENANT_B, brand_b, draft_b, f"n:{photo_b}")
    with tenant_session(TENANT_A) as session:
        assert session.scalars(select(creative.PieceMediaRef)).all() == []
        assert (
            media_refs.holders(
                session, tenant_id=TENANT_B, kind=media_refs.BUSINESS, media_id=photo_b
            )
            == ()
        )
    with pytest.raises(IntegrityError):
        _tombstone(TENANT_B, photo_b)
    _discard(TENANT_B, draft_b)
    _tombstone(TENANT_B, photo_b)


def test_a_removed_or_tombstoned_photo_cannot_be_referenced(world) -> None:
    brand = world["a"][0]
    photo = _photo(TENANT_A, brand)
    _tombstone(TENANT_A, photo)
    with pytest.raises(media_refs.OwnPhotoGone):
        _ref(TENANT_A, brand, _piece(TENANT_A, brand), f"n:{photo}")
    with pytest.raises(media_refs.OwnPhotoGone):
        _ref(TENANT_A, brand, _piece(TENANT_A, brand), f"p:{uuid4()}")


def test_a_galeria_copy_references_the_medium_it_came_from(world) -> None:
    """«Elegir de tu Galería» copies a business medium into the uploads under its id
    (`gen_gallery_pick_provider._copy`): the copy resolves to the Galería item — checked
    live, this brand's and this business's — so the item cannot go while the piece uses it."""
    brand_a, brand_b = world["a"][0], world["b"][0]
    photo = _photo(TENANT_A, brand_a)
    copy = f"t/{TENANT_A}/uploads/gallery/{photo}/{uuid4().hex}_photo.jpg"
    other_b = _photo(TENANT_B, brand_b)
    with tenant_session(TENANT_A) as session:
        assert media_refs.resolve_own_photo(session, brand_id=brand_a, object_key=copy) == (
            f"n:{photo}"
        )
        # a key naming another business's medium, or under another tenant, resolves nothing
        forged = f"t/{TENANT_A}/uploads/gallery/{other_b}/{uuid4().hex}_x.jpg"
        assert media_refs.resolve_own_photo(session, brand_id=brand_a, object_key=forged) is None
        wrong = f"t/{TENANT_B}/uploads/gallery/{photo}/{uuid4().hex}_x.jpg"
        assert media_refs.resolve_own_photo(session, brand_id=brand_a, object_key=wrong) is None
    draft = _piece(TENANT_A, brand_a)
    _ref(TENANT_A, brand_a, draft, f"n:{photo}")
    with pytest.raises(IntegrityError):
        _tombstone(TENANT_A, photo)
    _discard(TENANT_A, draft)
    _tombstone(TENANT_A, photo)
    with tenant_session(TENANT_A) as session:  # gone: the copy no longer resolves
        assert media_refs.resolve_own_photo(session, brand_id=brand_a, object_key=copy) is None


def test_an_archived_product_s_photo_still_resolves(world) -> None:
    """Regenerating after the product was archived: the photo is still there and still the
    one locked (`own_photo._live_photo` asks the same rule)."""
    brand = world["a"][0]
    product, media_id, key = _product_photo(TENANT_A, brand)
    with tenant_session(TENANT_A) as session:
        session.execute(
            text("UPDATE brand_products SET is_active = false WHERE id = :p"), {"p": product}
        )
    assert (
        media_refs.DbOwnPhotoRefs().resolve(tenant_id=TENANT_A, brand_id=brand, object_key=key)
        == f"p:{media_id}"
    )
