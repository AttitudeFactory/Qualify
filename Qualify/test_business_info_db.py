"""`db`-marked: «Datos de tu negocio» against the test Postgres (m-25017300): one business
never sees or changes another's data, and saving an address here leaves its WhatsApp
number exactly as it was."""

from __future__ import annotations

from datetime import time
from uuid import UUID, uuid4

import pytest
from qualify_api.auth import start_brand_kit_draft
from qualify_api.business_info import Shift
from qualify_api.connections.models import PlatformApp, SocialConnection
from qualify_api.whatsapp.models import WhatsAppPhoneNumber
from qualify_shared.db.admin import admin_session
from qualify_shared.db.session import tenant_session
from sqlalchemy import select

from . import business_info_provider as provider
from .creative_provider import acting_user_id, default_brand_id
from .whatsapp_payments_provider import create_method, list_methods

pytestmark = pytest.mark.db


def _business(country: str = "CO") -> UUID:
    email = f"negocio-{uuid4().hex[:8]}@example.com"
    return start_brand_kit_draft(
        email, country=country, timezone="America/Bogota", currency="COP"
    ).tenant_id


def _number(tenant_id: UUID, address: str) -> UUID:
    platform, connection = uuid4(), uuid4()
    with admin_session() as session:
        session.add(
            PlatformApp(
                id=platform, app_id=f"t-{platform}", secret_ref="env:T", api_version="v23.0"
            )
        )
    brand_id = default_brand_id(tenant_id)
    with tenant_session(tenant_id) as session:
        session.add(
            SocialConnection(
                id=connection,
                tenant_id=tenant_id,
                brand_id=brand_id,
                platform_app_id=platform,
                platform="whatsapp",
                account_type="business",
                external_account_id=f"waba-{connection}",
                external_username="+57 300 000 0000",
                granted_scopes=[],
                status="active",
                access_posture="development",
                current_credential_version=1,
                connected_by_user_id=acting_user_id(tenant_id),
            )
        )
        session.flush()
        session.add(
            WhatsAppPhoneNumber(
                connection_id=connection,
                tenant_id=tenant_id,
                brand_id=brand_id,
                phone_number_id=str(connection.int)[:20],
                waba_id=f"waba-{connection}",
                display_phone_number="+57 300 000 0000",
                location_address=address,
            )
        )
    return connection


def _row(tenant_id: UUID, connection_id: UUID) -> dict[str, object]:
    with tenant_session(tenant_id) as session:
        row = session.scalar(
            select(WhatsAppPhoneNumber).where(WhatsAppPhoneNumber.connection_id == connection_id)
        )
        assert row is not None
        return {c.key: getattr(row, c.key) for c in WhatsAppPhoneNumber.__table__.columns}


def test_saving_an_address_never_writes_the_whatsapp_number() -> None:
    tenant = _business()
    connection = _number(tenant, "Calle del WhatsApp 1")
    before = _row(tenant, connection)
    provider.save_address(tenant, "Calle de aquí 2", "Frente al parque")
    assert _row(tenant, connection) == before
    data = provider.load(tenant)
    assert data.info.address == "Calle de aquí 2"
    assert [line.address for line in data.lines] == ["Calle del WhatsApp 1"]
    provider.save_address(tenant, "", "")
    assert _row(tenant, connection) == before


def test_another_business_neither_sees_nor_changes_the_data() -> None:
    first, second = _business(), _business()
    provider.save_address(first, "Calle 1", "")
    provider.save_hours(first, [Shift(1, time(9), time(18))])
    _number(first, "Calle 3")
    other = provider.load(second)
    assert (other.info.address, other.info.shifts, other.lines, other.payments) == ("", (), (), ())
    provider.save_hours(second, [])
    provider.save_address(second, "Calle 2", "")
    mine = provider.load(first)
    assert mine.info.address == "Calle 1" and len(mine.info.shifts) == 1


def test_payment_methods_are_the_same_here_and_in_chat_settings_without_a_number() -> None:
    tenant = _business()
    brand = default_brand_id(tenant)
    assert brand is not None
    create_method(
        tenant,
        brand,
        acting_user_id(tenant),
        name="Efectivo",
        currency="COP",
        instructions="",
        pay_on_delivery=True,
    )
    data = provider.load(tenant)
    assert data.lines == () and data.payments == (("Efectivo", False),)
    assert [m["name"] for m in list_methods(tenant, brand)] == ["Efectivo"]


def test_uruguay_reads_the_24_hour_clock() -> None:
    assert provider.load(_business("UY")).twenty_four_hour is True
    assert provider.load(_business()).twenty_four_hour is False
