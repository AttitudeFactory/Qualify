"""`just wa-menu-report` (m-25389304) against Postgres: `--tenant` shows only that tenant."""

from __future__ import annotations

from uuid import UUID, uuid4

import pytest
from qualify_shared.db.admin import admin_session
from qualify_shared.db.session import tenant_session

from qualify_api.connections.models import PlatformApp, SocialConnection
from qualify_api.tenancy.models import Brand, Tenant, User
from qualify_api.whatsapp.menus import report
from qualify_api.whatsapp.menus.repository import PostgresMenuRepository
from qualify_api.whatsapp.models import BrandPaymentMethod, WhatsAppPhoneNumber

pytestmark = pytest.mark.db

_DEFINITION = {
    "nodes": {"start": {"kind": "text", "body": "SECRETO", "title": "Saludo"}},
    "start_node": "start",
}


def _seed(tenant_id: UUID, name: str) -> None:
    with admin_session() as session:
        session.add(
            Tenant(id=tenant_id, name=name, country="CO", timezone="America/Bogota", currency="COP")
        )
        session.flush()
        app = PlatformApp(app_id=f"app-{uuid4()}", secret_ref="ref", api_version="v21.0")
        user = User(tenant_id=tenant_id, email=f"{uuid4()}@report.co", display_name="U")
        brand = Brand(tenant_id=tenant_id, name=f"report-{uuid4()}")
        session.add_all([app, user, brand])
        session.flush()
        app_id, user_id, brand_id = app.id, user.id, brand.id
    with tenant_session(tenant_id) as session:
        conn = SocialConnection(
            tenant_id=tenant_id,
            platform_app_id=app_id,
            platform="whatsapp",
            account_type="waba_phone_number",
            external_account_id=f"wa-{uuid4()}",
            linked_page_id=None,
            granted_scopes=["whatsapp_business_messaging"],
            status="pending",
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
        session.add(
            BrandPaymentMethod(
                tenant_id=tenant_id,
                brand_id=brand_id,
                name="Banco",
                name_key="banco",
                instructions="CUENTA-SECRETA",
                active=True,
            )
        )
        session.flush()
        phone_id = phone.id
    repo = PostgresMenuRepository()
    menu = repo.create_menu(tenant_id=tenant_id, phone_number_row_id=phone_id, name="Principal")
    version = repo.save_version(tenant_id=tenant_id, menu_id=menu.id, definition=_DEFINITION)
    repo.publish_version(tenant_id=tenant_id, menu_id=menu.id, version_id=version.id, user_id=None)


def test_tenant_shows_only_that_tenant(capsys: pytest.CaptureFixture[str]) -> None:
    mine, other = uuid4(), uuid4()
    _seed(mine, f"mine-{mine}")
    _seed(other, f"other-{other}")

    assert report.main(["--tenant", str(mine)]) == report.EXIT_OK
    out = capsys.readouterr().out
    assert f"mine-{mine}" in out and str(other) not in out
    assert "«Principal», versión 1" in out
    assert "Formas de pago activas: 1 (con QR: 0, sin QR: 1)" in out
    for secret in ("SECRETO", "CUENTA-SECRETA", "300 000", "waba-", "pn-"):
        assert secret not in out

    assert report.main(["--tenant", str(uuid4())]) == report.EXIT_USAGE
