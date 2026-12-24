"""`db`-marked (m-25398026): an unpublished image whose printed price is no longer the one of
its product today, styled or not, and never by another business's catalog."""

from __future__ import annotations

from dataclasses import replace
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from qualify_shared.db.session import tenant_session
from sqlalchemy import select, update

from qualify_api.business_info import stale
from qualify_api.business_info.stale import StalePiece, StalePieces
from qualify_api.catalog.models import BrandProduct, ProductMedia
from qualify_api.creative import brand_style
from qualify_api.creative.fsm import GENERATED
from qualify_api.creative.image_pipeline.style_layer import drawable_document
from qualify_api.creative.layer_store import append_layer, leaf_of
from qualify_api.creative.media import LayerWrite
from qualify_api.creative.models import ImageAsset, PieceLayer
from qualify_api.creative.service import PostgresContentRepository

from .test_base_photos_db import _still
from .test_brand_style_db import _new
from .test_business_info_stale_db import _business, _connection, _event
from .test_piece_layers_db import _piece
from .test_style_layer import _style

pytestmark = pytest.mark.db


def _product(tenant: UUID, brand: UUID, price: str = "22000", *, photos: int = 1) -> UUID:
    with tenant_session(tenant) as session:
        row = BrandProduct(
            tenant_id=tenant,
            brand_id=brand,
            name="Arepa",
            slug=f"arepa-{uuid4().hex[:8]}",
            price_amount=Decimal(price),
            price_currency="COP",
        )
        session.add(row)
        session.flush()
        for position in range(photos):
            session.add(
                ProductMedia(
                    tenant_id=tenant,
                    brand_id=brand,
                    product_id=row.id,
                    media_type="image",
                    object_key=f"t/{tenant}/catalog/{uuid4().hex}.jpg",
                    position=position,
                )
            )
        return row.id


def _change(tenant: UUID, product: UUID, **values: object) -> None:
    with tenant_session(tenant) as session:
        session.execute(update(BrandProduct).where(BrandProduct.id == product).values(**values))


def _layer(product: UUID | None, style: UUID | None) -> LayerWrite:
    """An image's layer: unstyled it names its product, styled it does not."""
    ref = {"price_ref": {"product_id": str(product)}} if product and style is None else {}
    spec = {"layout_id": "plate", **ref}
    return LayerWrite(
        spec=spec,
        spec_sha256=uuid4().hex * 2,
        layout_id="plate",
        layout_version=1,
        model_id="claude-sonnet-5-5",
        prompt_version="capa-v1",
        style_version_id=style,
        recipe_variant_id="plate.side" if style else None,
    )


def _image(
    tenant: UUID,
    position: int,
    draft: UUID,
    product: UUID,
    style: UUID | None,
    *,
    label: str = "$22.000",
    status: str = "matches",
    known: bool = True,
    shared: str = "",
):
    still = _still(tenant, draft, position)
    params = {**still.params, "catalog_price_label": label, "price_status": status}
    params["price_shared"] = shared
    if style is not None:
        params["composer"] = "brand_still"
        if known:
            params["price_product_id"] = str(product)
    return replace(still, params=params, layer=_layer(product, style))


def _priced(
    tenant: UUID,
    *products: UUID,
    style: UUID | None = None,
    state: str = "generated",
    **printed: object,
) -> UUID:
    """A piece with one image per product."""
    brand, draft, _ = _piece(tenant, version=False)
    PostgresContentRepository().finish_generation(
        tenant_id=tenant,
        draft_id=draft,
        brand_id=brand,
        new_status=GENERATED,
        failure_reason=None,
        variants=(),
        usage=(),
        spent_usd=Decimal(0),
        media=tuple(
            _image(tenant, position, draft, product, style, **printed)
            for position, product in enumerate(products)
        ),
    )
    with tenant_session(tenant) as session:
        session.execute(
            update(ImageAsset).where(ImageAsset.draft_id == draft).values(media_type="image")
        )
        session.connection().exec_driver_sql(
            "UPDATE content_drafts SET status = %(s)s WHERE id = %(d)s", {"s": state, "d": draft}
        )
    return draft


def _version(tenant: UUID, brand: UUID) -> UUID:
    return brand_style.save_version(
        tenant_id=tenant, brand_id=brand, version=_new(drawable_document(_style()))
    )


def _found(tenant: UUID, brand: UUID, draft: UUID) -> StalePiece | None:
    return stale.stale_piece(tenant, brand, draft)


@pytest.mark.parametrize("styled", [False, True])
def test_a_price_that_changed_is_said_until_it_goes_back(styled: bool) -> None:
    tenant, brand, _ = _business()
    product = _product(tenant, brand)
    draft = _priced(tenant, product, style=_version(tenant, brand) if styled else None)
    assert _found(tenant, brand, draft) is None
    _change(tenant, product, price_amount=Decimal("25000"))
    found = _found(tenant, brand, draft)
    assert found is not None and found.kinds == {"price"}
    assert (found.remake_product, found.remake_photos) == (product, 1)
    assert not found.from_data
    # «Datos de tu negocio» says nothing of it
    assert stale.stale_pieces(tenant, brand) == StalePieces()
    _change(tenant, product, price_amount=Decimal("22000"))
    assert _found(tenant, brand, draft) is None


@pytest.mark.parametrize(
    "gone", [{"is_active": False}, {"price_amount": None}], ids=["inactive", "no price"]
)
def test_a_product_that_cannot_be_priced_today_offers_no_new_one(gone: dict) -> None:
    tenant, brand, _ = _business()
    product = _product(tenant, brand)
    draft = _priced(tenant, product)
    _change(tenant, product, **gone)
    found = _found(tenant, brand, draft)
    assert found is not None and found.kinds == {"price"} and found.remake_product is None


def test_a_removed_product_and_one_without_a_photo() -> None:
    tenant, brand, _ = _business()
    removed, bare = _product(tenant, brand), _product(tenant, brand, photos=0)
    first, second = _priced(tenant, removed), _priced(tenant, bare)
    with tenant_session(tenant) as session:
        session.delete(session.scalar(select(BrandProduct).where(BrandProduct.id == removed)))
    _change(tenant, bare, price_amount=Decimal("25000"))
    for draft, product in ((first, None), (second, bare)):
        found = _found(tenant, brand, draft)
        assert found is not None
        assert (found.remake_product, found.remake_photos) == (product, 0)


@pytest.mark.parametrize(
    "printed",
    [{"status": "edited"}, {"label": ""}],
    ids=["typed by the owner", "no price shown"],
)
def test_what_is_never_compared(printed: dict) -> None:
    tenant, brand, _ = _business()
    product = _product(tenant, brand)
    draft = _priced(tenant, product, **printed)
    _change(tenant, product, price_amount=Decimal("25000"))
    assert _found(tenant, brand, draft) is None


def test_a_styled_image_made_before_it_kept_its_product_says_nothing() -> None:
    tenant, brand, _ = _business()
    product = _product(tenant, brand)
    draft = _priced(tenant, product, style=_version(tenant, brand), known=False)
    _change(tenant, product, price_amount=Decimal("25000"))
    assert _found(tenant, brand, draft) is None


def test_a_shared_price_on_an_unstyled_image_is_never_compared() -> None:
    tenant, brand, _ = _business()
    product = _product(tenant, brand)
    draft = _priced(tenant, product, shared="yes")
    _change(tenant, product, price_amount=Decimal("25000"))
    assert _found(tenant, brand, draft) is None


def test_a_carousel_with_one_old_slide() -> None:
    tenant, brand, _ = _business()
    kept, changed = _product(tenant, brand), _product(tenant, brand, photos=2)
    draft = _priced(tenant, kept, changed)
    _change(tenant, changed, price_amount=Decimal("25000"))
    found = _found(tenant, brand, draft)
    assert found is not None and found.kinds == {"price"} and found.remake_photos == 2


def test_after_the_price_is_taken_off_the_image_it_does_not_count() -> None:
    tenant, brand, _ = _business()
    product = _product(tenant, brand)
    draft = _priced(tenant, product)
    _change(tenant, product, price_amount=Decimal("25000"))
    with tenant_session(tenant) as session:
        version = session.scalar(select(PieceLayer.version_id).where(PieceLayer.draft_id == draft))
        root = leaf_of(session, version_id=version, position=0)
        append_layer(session, parent=root, layer=_layer(None, None), source="model")
    assert _found(tenant, brand, draft) is None


def test_the_week_has_it_and_a_published_piece_never() -> None:
    tenant, brand, user = _business()
    product = _product(tenant, brand)
    connection = _connection(tenant, brand, user)
    scheduled = _priced(tenant, product, state="approved")
    _event(tenant, brand, user, connection, scheduled, "scheduled")
    published = _priced(tenant, product, state="published")
    out = _priced(tenant, product, state="approved")
    _event(tenant, brand, user, connection, out, "published")
    _change(tenant, product, price_amount=Decimal("25000"))
    assert [p.draft_id for p in stale.stale_scheduled(tenant, brand)] == [scheduled]
    assert _found(tenant, brand, published) is None and _found(tenant, brand, out) is None


def test_another_business_s_catalog_is_never_read() -> None:
    tenant, brand, _ = _business()
    other, other_brand, _ = _business()
    mine, theirs = _product(tenant, brand), _product(other, other_brand, "99000")
    draft = _priced(tenant, mine)
    assert _found(tenant, brand, draft) is None  # the same name, another price: not mine
    assert stale.stale_piece(other, brand, draft) is None
    # an id of another business's product is no product of this one
    foreign = _priced(tenant, theirs, label="$99.000")
    found = _found(tenant, brand, foreign)
    assert found is not None and found.remake_product is None
