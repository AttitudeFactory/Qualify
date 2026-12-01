"""`attention.latest_inbound` against Postgres (m-25192045): only chats' customer
messages count, read by when Qualify STORED them (a late arrival still sounds, a
backfill of old messages does not), and RLS keeps another tenant's chats out.

Seeding as `test_attention_counts_db.py`: fresh tenants per test, so it re-runs clean.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from qualify_shared.db.admin import admin_session
from qualify_shared.db.session import tenant_session

from qualify_api.attention.latest_inbound import InboundMark, latest_inbound
from qualify_api.connections.models import PlatformApp, SocialConnection
from qualify_api.inbox.models import Message, Thread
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


def _chat(
    tenant_id: UUID,
    connection_id: UUID,
    messages: list[tuple[str, datetime | None, datetime]],
    *,
    channel: str = "dm",
) -> list[UUID]:
    """One chat with `(direction, posted_at, ingested_at)` messages; the thread row as
    both ingestions keep it (`GREATEST` of the send instants). Returns the message ids."""
    sent = [p or i for _, p, i in messages]
    inbound = [p or i for d, p, i in messages if d == "inbound"]
    with tenant_session(tenant_id) as session:
        thread = Thread(
            tenant_id=tenant_id,
            connection_id=connection_id,
            channel=channel,
            external_thread_id=f"x-{uuid4().hex[:10]}",
            status="open",
            last_message_at=max(sent),
            last_inbound_at=max(inbound) if inbound else None,
        )
        session.add(thread)
        session.flush()
        rows = [
            Message(
                tenant_id=tenant_id,
                thread_id=thread.id,
                connection_id=connection_id,
                external_message_id=f"mid-{uuid4().hex[:10]}",
                direction=direction,
                text="hola",
                posted_at=posted,
                ingested_at=ingested,
                shape_version="test",
            )
            for direction, posted, ingested in messages
        ]
        session.add_all(rows)
        session.flush()
        return [r.id for r in rows]


def _at(tenant_id: UUID) -> InboundMark | None:
    return latest_inbound(tenant_id, clock=lambda: NOW)


def test_a_message_stored_late_still_counts_by_its_storage_instant() -> None:
    tenant_id, connection_id = _tenant()
    # sent 10 min ago, stored 30 s ago (the fallback sync, a backlog)
    late = NOW - timedelta(seconds=30)
    (late_id,) = _chat(tenant_id, connection_id, [("inbound", NOW - timedelta(minutes=10), late)])
    # another chat: sent and stored 1 min ago — sent later, but stored earlier
    _chat(
        tenant_id,
        connection_id,
        [("inbound", NOW - timedelta(minutes=1), NOW - timedelta(minutes=1))],
    )
    assert _at(tenant_id) == InboundMark(late, late_id)


def test_replies_comments_and_backfills_never_count() -> None:
    tenant_id, connection_id = _tenant()
    recent = NOW - timedelta(seconds=10)
    # the owner's reply, stored now
    _chat(tenant_id, connection_id, [("outbound", recent, recent)])
    # a public comment, stored now
    _chat(tenant_id, connection_id, [("inbound", recent, recent)], channel="comment")
    # a first connection / backfill: sent 2 h ago, stored now
    _chat(tenant_id, connection_id, [("inbound", NOW - timedelta(hours=2), recent)])
    # stored 10 min ago: no longer news
    old = NOW - timedelta(minutes=10)
    _chat(tenant_id, connection_id, [("inbound", old, old)])
    assert _at(tenant_id) is None


def test_unknown_send_instant_is_judged_by_storage() -> None:
    tenant_id, connection_id = _tenant()
    stored = NOW - timedelta(seconds=20)
    (message_id,) = _chat(tenant_id, connection_id, [("inbound", None, stored)])
    assert _at(tenant_id) == InboundMark(stored, message_id)


def test_another_tenants_chat_is_invisible() -> None:
    mine, _ = _tenant()
    other, other_connection = _tenant()
    stored = NOW - timedelta(seconds=30)
    (message_id,) = _chat(other, other_connection, [("inbound", stored, stored)])
    assert _at(mine) is None
    assert _at(other) == InboundMark(stored, message_id)
