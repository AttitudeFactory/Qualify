"""`attention.latest_inbound` against Postgres (m-25192045): only chats' customer
messages count, only recent ones, and RLS keeps another tenant's chats out.

Seeding as `test_attention_counts_db.py`: fresh tenants per test, so it re-runs clean.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from qualify_shared.db.admin import admin_session
from qualify_shared.db.session import tenant_session

from qualify_api.attention.latest_inbound import latest_inbound_at
from qualify_api.connections.models import PlatformApp, SocialConnection
from qualify_api.inbox.models import Thread
from qualify_api.tenancy.models import Brand, Tenant, User

pytestmark = pytest.mark.db

NOW = datetime(2026, 11, 30, 15, 0, tzinfo=UTC)


def _tenant() -> tuple[UUID, UUID]:
    tenant_id = uuid4()
    with admin_session() as session:
        session.add(
            Tenant(
                id=tenant_id,
                name=f"t-sound-{tenant_id.hex[:8]}",
                country="CO",
                timezone="America/Bogota",
                currency="COP",
            )
        )
        session.flush()
        app = PlatformApp(app_id=f"app-{uuid4()}", secret_ref="ref", api_version="v21.0")
        user = User(tenant_id=tenant_id, email=f"u-{uuid4()}@sound.co", display_name="U")
        session.add_all([app, user])
        session.flush()
        app_id, user_id = app.id, user.id
    with tenant_session(tenant_id) as session:
        brand = Brand(tenant_id=tenant_id, name="Bianki")
        session.add(brand)
        session.flush()
        connection = SocialConnection(
            tenant_id=tenant_id,
            platform_app_id=app_id,
            brand_id=brand.id,
            platform="instagram",
            account_type="business",
            external_account_id=f"ig-{uuid4().hex[:12]}",
            linked_page_id="page-1",
            granted_scopes=["instagram_manage_messages"],
            status="active",
            access_posture="development",
            current_credential_version=0,
            connected_by_user_id=user_id,
        )
        session.add(connection)
        session.flush()
        return tenant_id, connection.id


def _thread(
    tenant_id: UUID,
    connection_id: UUID,
    *,
    channel: str,
    last_message_at: datetime,
    last_inbound_at: datetime | None,
) -> None:
    with tenant_session(tenant_id) as session:
        session.add(
            Thread(
                tenant_id=tenant_id,
                connection_id=connection_id,
                channel=channel,
                external_thread_id=f"x-{uuid4().hex[:10]}",
                status="open",
                last_message_at=last_message_at,
                last_inbound_at=last_inbound_at,
            )
        )
        session.flush()


def test_newest_recent_customer_message_of_chats_only() -> None:
    tenant_id, connection_id = _tenant()
    # an Instagram chat a customer wrote in a minute ago
    _thread(
        tenant_id,
        connection_id,
        channel="dm",
        last_message_at=NOW - timedelta(minutes=1),
        last_inbound_at=NOW - timedelta(minutes=1),
    )
    # the owner answered later: last_message_at moves, last_inbound_at does not
    _thread(
        tenant_id,
        connection_id,
        channel="dm",
        last_message_at=NOW - timedelta(seconds=10),
        last_inbound_at=NOW - timedelta(minutes=2),
    )
    # a newer public comment is not a chat
    _thread(
        tenant_id,
        connection_id,
        channel="comment",
        last_message_at=NOW - timedelta(seconds=5),
        last_inbound_at=NOW - timedelta(seconds=5),
    )
    assert latest_inbound_at(tenant_id, clock=lambda: NOW) == NOW - timedelta(minutes=1)


def test_old_chats_are_not_read() -> None:
    tenant_id, connection_id = _tenant()
    _thread(
        tenant_id,
        connection_id,
        channel="dm",
        last_message_at=NOW - timedelta(hours=1),
        last_inbound_at=NOW - timedelta(hours=1),
    )
    assert latest_inbound_at(tenant_id, clock=lambda: NOW) is None


def test_another_tenants_chat_is_invisible() -> None:
    mine, _ = _tenant()
    other, other_connection = _tenant()
    _thread(
        other,
        other_connection,
        channel="dm",
        last_message_at=NOW - timedelta(seconds=30),
        last_inbound_at=NOW - timedelta(seconds=30),
    )
    assert latest_inbound_at(mine, clock=lambda: NOW) is None
    assert latest_inbound_at(other, clock=lambda: NOW) == NOW - timedelta(seconds=30)
