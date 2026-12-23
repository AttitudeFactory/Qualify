"""`db`-marked: what «Horario, menú y más» reads (m-25042561) against the test Postgres —
products, the food rule, and nothing of another business."""

from __future__ import annotations

from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from qualify_api.auth import start_brand_kit_draft
from qualify_api.catalog.models import BrandProduct
from qualify_api.creative.brand_kit_store import BrandKitStore
from qualify_api.creative.data_template_piece import sells_food
from qualify_api.creative.layer_store import has_products, load_menu
from qualify_shared.db.session import tenant_session

from . import data_post_provider as provider
from .creative_provider import default_brand_id

pytestmark = pytest.mark.db


@pytest.fixture(autouse=True)
def styled(monkeypatch: pytest.MonkeyPatch) -> None:
    """Only whether there is a style matters here; styles have their own `db` tests."""
    monkeypatch.setattr(provider, "active_style", lambda **_: object())


def _business() -> tuple[UUID, UUID]:
    email = f"negocio-{uuid4().hex[:8]}@example.com"
    tenant = start_brand_kit_draft(
        email, country="CO", timezone="America/Bogota", currency="COP"
    ).tenant_id
    brand = default_brand_id(tenant)
    assert brand is not None
    return tenant, brand


def _sector(tenant: UUID, brand: UUID, sector: str) -> None:
    BrandKitStore().save_details(
        tenant_id=tenant, brand_id=brand, user_id=None, documents={"connect": {"sector": sector}}
    )


def _product(tenant: UUID, brand: UUID, name: str, *, active: bool = True) -> None:
    with tenant_session(tenant) as session:
        session.add(
            BrandProduct(
                tenant_id=tenant,
                brand_id=brand,
                name=name,
                slug=name.lower(),
                price_amount=Decimal("1000"),
                price_currency="COP",
                is_active=active,
            )
        )


@pytest.mark.parametrize(
    ("sector", "food"), [(None, False), ("food_drink", True), ("real_estate", False)]
)
def test_the_food_rule_follows_the_saved_sector(sector: str | None, food: bool) -> None:
    tenant, brand = _business()
    if sector:
        _sector(tenant, brand, sector)
    assert provider.load(tenant).food is food
    assert sells_food(tenant, brand) is food


def test_a_product_that_is_off_counts_but_is_not_offered() -> None:
    tenant, brand = _business()
    assert provider.load(tenant).has_products is False
    _product(tenant, brand, "Apagado", active=False)
    snap = provider.load(tenant)
    assert snap.has_products is True and snap.products == ()
    _product(tenant, brand, "Arepa")
    assert [p.name for p in provider.load(tenant).products] == ["Arepa"]


def test_another_business_reads_nothing_of_the_first() -> None:
    (first, first_brand), (second, _) = _business(), _business()
    _sector(first, first_brand, "food_drink")
    _product(first, first_brand, "Arepa")
    other = provider.load(second)
    assert (other.has_products, other.products, other.food) == (False, (), False)
    # the other business's session, asking for the first one's brand
    assert has_products(second, first_brand) is False
    assert load_menu(second, first_brand) == []
    assert sells_food(second, first_brand) is False
    mine = provider.load(first)
    assert mine.has_products is True and mine.food is True
