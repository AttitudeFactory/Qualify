"""m-25017283 review: what the layer stage reads from the database, with real rows — the
business's saved data (its WhatsApp line's address and number, its ACTIVE payment methods
in order, at most four) and the catalog products a brief names (whether each price prints
whole) — and that one business never reads another's data, regeneration claims included."""

from __future__ import annotations

from datetime import time
from uuid import UUID, uuid4

import pytest
from qualify_shared.db.session import tenant_session
from sqlalchemy import select

from qualify_api.business_info import BusinessInfoService, PostgresBusinessInfoRepository, Shift
from qualify_api.creative.layer_store import (
    claim_base_regeneration,
    load_business_facts,
    load_catalog_products,
)
from qualify_api.creative.models import PieceBaseRegeneration
from qualify_api.tenancy.models import Brand, Tenant
from qualify_api.whatsapp.models import BrandPaymentMethod, WhatsAppPhoneNumber

from .test_piece_layers_db import _piece
from .test_whatsapp_catalog_grants_db import OTHER_TENANT, TENANT, _product, seeded

pytestmark = pytest.mark.db

__all__ = ["seeded"]  # the fixture, imported for this module


def _methods(brand: UUID, *rows: tuple[str, bool]) -> None:
    with tenant_session(TENANT) as session:
        for position, (name, active) in enumerate(rows):
            session.add(
                BrandPaymentMethod(
                    tenant_id=TENANT,
                    brand_id=brand,
                    name=name,
                    name_key=f"{name.lower()}-{uuid4().hex[:6]}",
                    pay_on_delivery=True,
                    active=active,
                    position=position,
                )
            )


def test_the_saved_data_is_the_line_and_the_active_payment_methods(seeded) -> None:  # noqa: ANN001
    with tenant_session(TENANT) as session:
        line = session.get(WhatsAppPhoneNumber, seeded["phone"])
        line.location_address = "C.C. Las Palmas, local 5"
    _methods(
        seeded["brand"],
        ("Efectivo", True),
        ("Tarjeta", False),
        ("Nequi", True),
        ("Daviplata", True),
        ("Transferencia", True),
        ("Bancolombia", True),
    )
    facts = load_business_facts(TENANT, seeded["brand"])
    assert facts.location == "C.C. Las Palmas, local 5"
    assert facts.contact == "+57 300 000 0015"
    assert facts.payment == "Efectivo · Nequi · Daviplata · Transferencia"  # active, ≤ 4
    assert facts.hours is None and facts.products is None  # no hours saved


def _save(brand: UUID, *, address: str = "", days: tuple[int, ...] = ()) -> None:
    service = BusinessInfoService(PostgresBusinessInfoRepository())
    keys = {"tenant_id": TENANT, "brand_id": brand, "user_id": None}
    service.save_address(**keys, address=address, reference="Frente al parque" if address else "")
    service.save_hours(**keys, shifts=[Shift(d, time(17), time(23)) for d in days])


@pytest.fixture
def saved_info(seeded):  # noqa: ANN001, ANN201
    """The line has an address; whatever the test saves in `business_info` is cleared after."""
    with tenant_session(TENANT) as session:
        session.get(WhatsAppPhoneNumber, seeded["phone"]).location_address = "Local del número"
    yield seeded
    _save(seeded["brand"])
    with tenant_session(TENANT) as session:
        session.get(Tenant, TENANT).country = "CO"


@pytest.mark.parametrize(
    ("country", "hours"),
    [
        ("CO", "Mar y mié 5 p. m. a 11 p. m."),
        ("VE", "Mar y mié 5 p. m. a 11 p. m."),
        ("UY", "Mar y mié 17:00 a 23:00"),
    ],
)
def test_the_brand_s_address_wins_and_hours_follow_the_country(
    saved_info,
    country: str,
    hours: str,  # noqa: ANN001
) -> None:
    with tenant_session(TENANT) as session:
        session.get(Tenant, TENANT).country = country
    _save(saved_info["brand"], address="Calle 10 # 5-20", days=(2, 3))
    facts = load_business_facts(TENANT, saved_info["brand"])
    assert facts.location == "Calle 10 # 5-20"  # never the reference
    assert facts.hours == hours


def test_without_a_brand_address_the_number_s_is_used(saved_info) -> None:  # noqa: ANN001
    facts = load_business_facts(TENANT, saved_info["brand"])
    assert facts.location == "Local del número" and facts.hours is None


def test_another_brand_and_another_business_never_read_the_info(saved_info) -> None:  # noqa: ANN001
    _save(saved_info["brand"], address="Calle 10 # 5-20", days=(2,))
    with tenant_session(TENANT) as session:
        other = Brand(tenant_id=TENANT, name=f"otra-{uuid4().hex[:6]}")
        session.add(other)
        session.flush()
        other_id = other.id
    for facts in (
        load_business_facts(TENANT, other_id),
        load_business_facts(OTHER_TENANT, saved_info["brand"]),
    ):
        assert facts.location is None and facts.hours is None


def test_a_business_without_saved_data_has_none(seeded) -> None:  # noqa: ANN001
    facts = load_business_facts(TENANT, uuid4())
    assert facts.available() == []


def test_another_business_s_data_is_never_read(seeded) -> None:  # noqa: ANN001
    _methods(seeded["brand"], ("Efectivo", True))
    facts = load_business_facts(OTHER_TENANT, seeded["brand"])  # A's brand, as B
    assert facts.payment is None and facts.contact is None and facts.location is None
    assert load_catalog_products(OTHER_TENANT, seeded["brand"], "Agua") == ()


def test_the_products_a_brief_names_with_whether_their_price_prints(seeded) -> None:  # noqa: ANN001
    with tenant_session(TENANT) as session:
        _product(session, TENANT, seeded["brand"], "Shawarma mixto", position=3)
        _product(session, TENANT, seeded["brand"], "Shawarma de pollo", position=4, price=None)
    exact = load_catalog_products(TENANT, seeded["brand"], "Agua")
    assert [(p.name, p.has_price) for p in exact] == [("Agua", True)]
    prefix = load_catalog_products(TENANT, seeded["brand"], "shawarma")
    assert [(p.name, p.has_price) for p in prefix] == [
        ("Shawarma mixto", True),
        ("Shawarma de pollo", False),  # no price: the layer may not point at it
    ]
    # m-25040499: the compositor prints the catalog's own label, whole (price_label)
    assert all(bool(p.price_text) == p.has_price for p in prefix)
    assert prefix[1].price_text == ""
    assert [getattr(p, "currency", None) for p in prefix] == ["COP", "COP"]
    assert load_catalog_products(TENANT, seeded["brand"], "Descontinuado") == ()  # inactive
    assert load_catalog_products(TENANT, seeded["brand"], " ") == ()
    # every match: a price that only one of three has may be that of a fourth too
    with tenant_session(TENANT) as session:
        for position, name in enumerate(("Shawarma XL", "Shawarma mini"), start=5):
            _product(session, TENANT, seeded["brand"], name, position=position)
    assert len(load_catalog_products(TENANT, seeded["brand"], "shawarma")) == 4


def test_another_business_cannot_read_a_regeneration_claim(
    seeded_ab: tuple[UUID, UUID],
) -> None:
    tenant_a, tenant_b = seeded_ab
    brand, draft, _ = _piece(tenant_a, version=False)
    assert claim_base_regeneration(
        tenant_id=tenant_a,
        brand_id=brand,
        draft_id=draft,
        revision=1,
        position=0,
        reason="base_has_invented_text",
        model_id="claude-sonnet-5-5",
        prompt_version="capa-v2",
    )
    query = select(PieceBaseRegeneration).where(PieceBaseRegeneration.draft_id == draft)
    with tenant_session(tenant_a) as session:
        assert len(session.scalars(query).all()) == 1
    with tenant_session(tenant_b) as session:
        assert session.scalars(query).all() == []
