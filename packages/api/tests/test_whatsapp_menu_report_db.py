"""`just wa-menu-report` (m-25389304) against Postgres: tenant scope and per-number facts."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID, uuid4

import pytest
from qualify_shared.db.admin import admin_session
from qualify_shared.db.session import tenant_session

from qualify_api.catalog.models import BrandProduct
from qualify_api.connections.models import PlatformApp, SocialConnection
from qualify_api.tenancy.models import Brand, Tenant, User
from qualify_api.whatsapp.menus import report
from qualify_api.whatsapp.menus.repository import PostgresMenuRepository
from qualify_api.whatsapp.models import BrandPaymentMethod, WhatsAppPhoneNumber

pytestmark = pytest.mark.db

_DEFINITION = {
    "nodes": {
        "start": {"kind": "products", "body": "SECRETO", "next_after_pick": "total"},
        "total": {
            "kind": "order_summary",
            "body": "Total {total}",
            "confirm_next": "person",
            "add_more_next": "start",
            "cancel_next": "bye",
        },
        "person": {"kind": "handoff", "message": "SECRETO", "reason": "order"},
        "bye": {"kind": "text", "body": "SECRETO", "title": "Saludo"},
    },
    "start_node": "start",
}


def _tenant(tenant_id: UUID, name: str) -> tuple[UUID, UUID]:
    with admin_session() as session:
        session.add(
            Tenant(id=tenant_id, name=name, country="CO", timezone="America/Bogota", currency="COP")
        )
        session.flush()
        app = PlatformApp(app_id=f"app-{uuid4()}", secret_ref="ref", api_version="v21.0")
        user = User(tenant_id=tenant_id, email=f"{uuid4()}@report.co", display_name="U")
        session.add_all([app, user])
        session.flush()
        return app.id, user.id


def _number(
    tenant_id: UUID,
    owner: tuple[UUID, UUID],
    name: str,
    *,
    status: str = "active",
    methods: int = 1,
    product: bool = False,
    paused: bool = False,
) -> None:
    """A number with its own brand, payment methods, maybe a product, and a published menu."""
    app_id, user_id = owner
    with admin_session() as session:
        brand = Brand(tenant_id=tenant_id, name=f"report-{uuid4()}")
        session.add(brand)
        session.flush()
        brand_id = brand.id
    with tenant_session(tenant_id) as session:
        conn = SocialConnection(
            tenant_id=tenant_id,
            platform_app_id=app_id,
            platform="whatsapp",
            account_type="waba_phone_number",
            external_account_id=f"wa-{uuid4()}",
            linked_page_id=None,
            granted_scopes=["whatsapp_business_messaging"],
            status=status,
            access_posture="development",
            current_credential_version=0,
            connected_by_user_id=user_id,
        )
        session.add(conn)
        session.flush()
        phone = WhatsAppPhoneNumber(
            tenant_id=tenant_id,
            brand_id=brand_id,
            connection_id=conn.id,
            waba_id=f"waba-{uuid4()}",
            phone_number_id=f"pn-{uuid4()}",
            display_phone_number="+57 300 000 0000",
            verified_name=name,
        )
        session.add(phone)
        for n in range(methods):
            session.add(
                BrandPaymentMethod(
                    tenant_id=tenant_id,
                    brand_id=brand_id,
                    name=f"Banco {n}",
                    name_key=f"banco {n}",
                    instructions="CUENTA-SECRETA",
                    active=True,
                )
            )
        if product:
            session.add(
                BrandProduct(tenant_id=tenant_id, brand_id=brand_id, name="Café", slug="cafe")
            )
        session.flush()
        phone_id = phone.id
    repo = PostgresMenuRepository()
    menu = repo.create_menu(tenant_id=tenant_id, phone_number_row_id=phone_id, name="Principal")
    version = repo.save_version(
        tenant_id=tenant_id, menu_id=menu.id, definition=_DEFINITION, expected_latest=None
    )
    repo.publish_version(tenant_id=tenant_id, menu_id=menu.id, version_id=version.id, user_id=None)
    if paused:
        repo.set_paused(tenant_id=tenant_id, menu_id=menu.id, paused=True)


def _block(out: str, number: str) -> str:
    return next(b for b in out.split("\n\n") if f"Número: {number} |" in b)


def test_each_number_reads_its_own_brand_menu_and_connection(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    mine, other = uuid4(), uuid4()
    owner = _tenant(mine, f"mine-{mine}")
    _number(mine, owner, "sin-productos")
    _number(mine, owner, "revocado", status="revoked", methods=2, product=True, paused=True)
    _number(other, _tenant(other, f"other-{other}"), "ajeno", product=True)

    assert report.main(["--tenant", str(mine)]) == report.EXIT_OK
    out = capsys.readouterr().out
    assert f"mine-{mine}" in out and str(other) not in out and "ajeno" not in out
    for secret in ("SECRETO", "CUENTA-SECRETA", "300 000", "waba-", "pn-"):
        assert secret not in out
    first = _block(out, "sin-productos")
    assert "Número conectado: sí" in first
    assert "«Principal», versión 1" in first
    assert "no puede pedir: no hay productos a la venta" in first
    assert "Formas de pago activas: 1 (con QR: 0, sin QR: 1)" in first
    second = _block(out, "revocado")
    assert "Número conectado: no" in second and "volver a conectar el número" in second
    assert "versión 1 (en pausa)" in second
    assert "Cómo pide un cliente: pedido por menú\n" in second
    assert "Formas de pago activas: 2 (con QR: 0, sin QR: 2)" in second

    class Discovered:
        def tenants(self, *, now: datetime) -> list[UUID]:
            return [mine, other]

    monkeypatch.setattr(report, "DiscoveredTenants", Discovered)
    assert report.main([]) == report.EXIT_OK
    out = capsys.readouterr().out
    assert str(mine) in out and str(other) in out and "ajeno" in out

    assert report.main(["--tenant", str(uuid4())]) == report.EXIT_USAGE
