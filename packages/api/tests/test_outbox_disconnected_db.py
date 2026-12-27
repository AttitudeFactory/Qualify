"""m-25407368 — queued replies of a disconnected account, on the real database.

Both outboxes claim only rows of an `active` connection, so a reply queued before an account
degraded used to stay `pending` forever. Once its deadline passes it is now settled as
`failed` (`account_disconnected`, or `private_reply_expired`); before that it waits, and an
account that comes back in time still sends it once. Also here: the Instagram worker must
visit a tenant whose account is disconnected, or none of this runs.

Every test seeds its own tenant: the app role cannot DELETE, and a claim is per tenant.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from qualify_shared.db.admin import admin_session
from qualify_shared.db.session import tenant_session
from sqlalchemy import text

from qualify_api.connections.models import PlatformApp, SocialConnection
from qualify_api.conversations.contracts import CHANNEL_DM, ChannelRegistry, SourceConnection
from qualify_api.conversations.memory_source import (
    MemoryConversationSender,
    MemoryConversationSource,
)
from qualify_api.conversations.outbox import (
    HumanApproval,
    PostgresConversationOutboxRepository,
    PrivateReplyTarget,
)
from qualify_api.conversations.repository import PostgresConversationRepository
from qualify_api.conversations.sender import ConversationOutboxSender
from qualify_api.conversations.worker import DiscoveredTenants
from qualify_api.inbox.models import Thread
from qualify_api.tenancy.models import Tenant, User
from qualify_api.whatsapp.chats import (
    AccountDisconnected,
    ChatService,
    PostgresChatRepository,
    TextSend,
)
from qualify_api.whatsapp.client import build_template_body, build_text_body
from qualify_api.whatsapp.models import WhatsAppTemplate
from qualify_api.whatsapp.outbox import OutboxSender, PostgresOutboxRepository
from qualify_api.whatsapp.window import WINDOW

pytestmark = pytest.mark.db

TO = "+573001234567"
DOWN = ("degraded", "revoked")
#: Comfortably on each side of the deadline, whatever the clock does during a test.
CLOSED = WINDOW + timedelta(minutes=5)
OPEN = WINDOW - timedelta(minutes=5)


@dataclass
class Account:
    tenant: UUID
    user: UUID
    connection: UUID
    platform: str

    def set_status(self, status: str) -> None:
        with tenant_session(self.tenant) as session:
            session.get(SocialConnection, self.connection).status = status

    def thread(self, *, inbound_ago: timedelta | None) -> UUID:
        with tenant_session(self.tenant) as session:
            thread = Thread(
                tenant_id=self.tenant,
                connection_id=self.connection,
                channel="whatsapp" if self.platform == "whatsapp" else CHANNEL_DM,
                external_thread_id=f"c-{uuid4().hex[:12]}",
                status="open",
                last_inbound_at=None if inbound_ago is None else datetime.now(UTC) - inbound_ago,
            )
            session.add(thread)
            session.flush()
            return thread.id


def _account(platform: str) -> Account:
    tenant = uuid4()
    with admin_session() as session:
        session.add(
            Tenant(
                id=tenant,
                name=f"t-off-{tenant.hex[:8]}",
                country="CO",
                timezone="America/Bogota",
                currency="COP",
            )
        )
        session.flush()
        app = PlatformApp(app_id=f"app-{uuid4()}", secret_ref="ref", api_version="v21.0")
        user = User(tenant_id=tenant, email=f"u-{uuid4()}@off.co", display_name="U")
        session.add_all([app, user])
        session.flush()
        app_id, user_id = app.id, user.id
    with tenant_session(tenant) as session:
        whatsapp = platform == "whatsapp"
        connection = SocialConnection(
            tenant_id=tenant,
            platform_app_id=app_id,
            platform=platform,
            account_type="waba_phone_number" if whatsapp else "business",
            external_account_id=f"x-{uuid4().hex[:12]}",
            linked_page_id=None if whatsapp else "page-1",
            granted_scopes=[],
            status="active",
            access_posture="development",
            current_credential_version=0,
            connected_by_user_id=user_id,
        )
        session.add(connection)
        session.flush()
        return Account(tenant, user_id, connection.id, platform)


def _row(table: str, tenant: UUID, item_id: UUID) -> Any:
    assert table in ("whatsapp_outbox", "conversation_outbox")
    with tenant_session(tenant) as session:
        return session.execute(
            text(
                f"SELECT status, error_code, attempts, locked_at, locked_by FROM {table} "
                "WHERE id = :id"
            ),
            {"id": item_id},
        ).one()


def _stale_sending(table: str, tenant: UUID, item_id: UUID, *, attempts: int) -> None:
    assert table in ("whatsapp_outbox", "conversation_outbox")
    with tenant_session(tenant) as session:
        session.execute(
            text(
                f"UPDATE {table} SET status = 'sending', locked_by = 'gone', "
                "locked_at = now() - interval '1 hour', attempts = :attempts WHERE id = :id"
            ),
            {"id": item_id, "attempts": attempts},
        )


# --- WhatsApp -------------------------------------------------------------------------


class _Client:
    def __init__(self) -> None:
        self.sent: list[dict[str, Any]] = []

    async def send_payload(self, payload: dict[str, Any]) -> str:
        self.sent.append(payload)
        return f"wamid.{uuid4().hex}"


class _OptedIn:
    def is_opted_in(self, *, tenant_id: UUID, phone: str) -> bool:
        return True


def _wa_sender(client: _Client) -> OutboxSender:
    async def factory(*, tenant_id: UUID, connection_id: UUID) -> _Client:
        return client

    return OutboxSender(
        PostgresOutboxRepository(),
        factory,
        lambda **_: None,
        worker_id="test:off",
        opt_ins=_OptedIn(),
    )


def _wa_enqueue(
    account: Account, thread: UUID | None, *, kind: str = "reply", body: str = "hola"
) -> UUID:
    payload = (
        build_text_body(TO, body, False)
        if kind in ("reply", "automation")
        else build_template_body(TO, "promo", "es", None)
    )
    return PostgresOutboxRepository().enqueue(
        tenant_id=account.tenant,
        connection_id=account.connection,
        thread_id=thread,
        kind=kind,
        payload=payload,
        created_by_user_id=account.user,
    )


@pytest.mark.parametrize("status", DOWN)
@pytest.mark.parametrize("kind", ["reply", "automation"])
async def test_whatsapp_reply_of_a_disconnected_account_fails_after_the_window(
    status: str, kind: str
) -> None:
    account, client = _account("whatsapp"), _Client()
    item = _wa_enqueue(account, account.thread(inbound_ago=CLOSED), kind=kind)
    account.set_status(status)

    await _wa_sender(client).run_once(account.tenant)

    row = _row("whatsapp_outbox", account.tenant, item)
    assert (row.status, row.error_code) == ("failed", "account_disconnected")
    assert (row.attempts, row.locked_at, row.locked_by) == (0, None, None)
    assert client.sent == []


async def test_whatsapp_thread_without_an_inbound_counts_as_closed() -> None:
    account = _account("whatsapp")
    item = _wa_enqueue(account, account.thread(inbound_ago=None))
    account.set_status("degraded")
    await _wa_sender(_Client()).run_once(account.tenant)
    assert _row("whatsapp_outbox", account.tenant, item).error_code == "account_disconnected"


@pytest.mark.parametrize("status", DOWN)
async def test_whatsapp_waits_inside_the_window_and_sends_once_when_the_account_returns(
    status: str,
) -> None:
    account, client = _account("whatsapp"), _Client()
    item = _wa_enqueue(account, account.thread(inbound_ago=OPEN))
    account.set_status(status)
    sender = _wa_sender(client)

    await sender.run_once(account.tenant)
    assert _row("whatsapp_outbox", account.tenant, item).status == "pending"
    assert client.sent == []

    account.set_status("active")
    await sender.run_once(account.tenant)
    await sender.run_once(account.tenant)
    assert _row("whatsapp_outbox", account.tenant, item).status == "sent"
    assert len(client.sent) == 1


async def test_whatsapp_the_window_is_closed_at_the_instant() -> None:
    account = _account("whatsapp")
    repo = PostgresOutboxRepository()
    now = datetime.now(UTC) + timedelta(seconds=5)
    at = _wa_enqueue(account, account.thread(inbound_ago=None))
    before = _wa_enqueue(account, account.thread(inbound_ago=None))
    with tenant_session(account.tenant) as session:
        for item, inbound in ((at, now - WINDOW), (before, now - WINDOW + timedelta(seconds=1))):
            session.execute(
                text(
                    "UPDATE threads SET last_inbound_at = :at WHERE id = "
                    "(SELECT thread_id FROM whatsapp_outbox WHERE id = :item)"
                ),
                {"at": inbound, "item": item},
            )
    account.set_status("degraded")

    repo.claim(tenant_id=account.tenant, worker_id="w", now=now, limit=10)

    assert _row("whatsapp_outbox", account.tenant, at).status == "failed"
    assert _row("whatsapp_outbox", account.tenant, before).status == "pending"


@pytest.mark.parametrize("status", DOWN)
async def test_whatsapp_approved_templates_of_a_disconnected_account_are_left_alone(
    status: str,
) -> None:
    account = _account("whatsapp")
    campaign = _wa_enqueue(account, None, kind="campaign_send")
    with tenant_session(account.tenant) as session:
        row = WhatsAppTemplate(
            tenant_id=account.tenant,
            waba_id="waba-1",
            name="promo",
            language="es",
            category="utility",
            status="APPROVED",
        )
        session.add(row)
        session.flush()
        template_id = row.id
    template = PostgresOutboxRepository().enqueue(
        tenant_id=account.tenant,
        connection_id=account.connection,
        thread_id=account.thread(inbound_ago=CLOSED),
        kind="template_reply",
        payload=build_template_body(TO, "promo", "es", None),
        created_by_user_id=account.user,
        request_key=str(uuid4()),
        template_id=template_id,
        template_category="utility",
    )
    account.set_status(status)
    await _wa_sender(_Client()).run_once(account.tenant)
    for item in (campaign, template):
        row = _row("whatsapp_outbox", account.tenant, item)
        assert (row.status, row.error_code) == ("pending", None)


async def test_whatsapp_a_stale_lock_is_failed_with_its_attempts_unchanged() -> None:
    account = _account("whatsapp")
    item = _wa_enqueue(account, account.thread(inbound_ago=CLOSED))
    _stale_sending("whatsapp_outbox", account.tenant, item, attempts=2)
    account.set_status("degraded")
    await _wa_sender(_Client()).run_once(account.tenant)
    row = _row("whatsapp_outbox", account.tenant, item)
    assert (row.status, row.error_code, row.attempts, row.locked_at) == (
        "failed",
        "send_ambiguous",
        2,
        None,
    )


@pytest.mark.parametrize("ago", [OPEN, CLOSED])
async def test_whatsapp_active_accounts_follow_the_same_path_as_before(ago: timedelta) -> None:
    account, client = _account("whatsapp"), _Client()
    thread = account.thread(inbound_ago=ago)
    item = _wa_enqueue(account, thread)
    spent = _wa_enqueue(account, account.thread(inbound_ago=ago), body="old")
    _stale_sending("whatsapp_outbox", account.tenant, spent, attempts=5)

    await _wa_sender(client).run_once(account.tenant)

    row = _row("whatsapp_outbox", account.tenant, item)
    expected = ("sent", None) if ago == OPEN else ("failed", "window_closed")
    assert (row.status, row.error_code) == expected
    assert _row("whatsapp_outbox", account.tenant, spent).status == "dead"


async def test_whatsapp_one_tenants_claim_leaves_the_other_tenant_alone() -> None:
    mine, other = _account("whatsapp"), _account("whatsapp")
    theirs = _wa_enqueue(other, other.thread(inbound_ago=CLOSED))
    other.set_status("degraded")
    await _wa_sender(_Client()).run_once(mine.tenant)
    assert _row("whatsapp_outbox", other.tenant, theirs).status == "pending"


# --- Instagram ------------------------------------------------------------------------


def _ig_sender(account: Account, sender: MemoryConversationSender) -> ConversationOutboxSender:
    registry = ChannelRegistry()
    registry.register(source=MemoryConversationSource(), sender=sender)
    return ConversationOutboxSender(
        outbox=PostgresConversationOutboxRepository(),
        repository=PostgresConversationRepository(),
        registry=registry,
        connections=lambda tenant, connection: SourceConnection(
            tenant_id=tenant,
            connection_id=connection,
            external_account_id="ig-1",
            linked_page_id="page-1",
        ),
        private_replies=True,
        worker_id="test:off",
    )


def _ig_enqueue(account: Account, thread: UUID, *, deadline: datetime | None = None) -> UUID:
    comment = f"cm-{uuid4().hex}"
    recipient = {"comment_id": comment} if deadline else {"id": "igsid-x"}
    return PostgresConversationOutboxRepository().enqueue(
        tenant_id=account.tenant,
        connection_id=account.connection,
        thread_id=thread,
        channel=CHANNEL_DM,
        payload={"recipient": recipient, "message": {"text": "hola"}},
        approval=HumanApproval(user_id=account.user, approved_at=datetime.now(UTC)),
        private_reply=PrivateReplyTarget(comment, deadline) if deadline else None,
    )


@pytest.mark.parametrize("status", DOWN)
async def test_instagram_reply_of_a_disconnected_account_fails_after_the_window(
    status: str,
) -> None:
    account, sender = _account("instagram"), MemoryConversationSender()
    item = _ig_enqueue(account, account.thread(inbound_ago=CLOSED))
    silent = _ig_enqueue(account, account.thread(inbound_ago=None))
    account.set_status(status)

    await _ig_sender(account, sender).run_once(account.tenant)

    for item_id in (item, silent):
        row = _row("conversation_outbox", account.tenant, item_id)
        assert (row.status, row.error_code) == ("failed", "account_disconnected")
        assert (row.attempts, row.locked_at, row.locked_by) == (0, None, None)


@pytest.mark.parametrize("status", DOWN)
async def test_instagram_waits_inside_the_window_and_sends_once_when_the_account_returns(
    status: str,
) -> None:
    account, sender = _account("instagram"), MemoryConversationSender()
    item = _ig_enqueue(account, account.thread(inbound_ago=OPEN))
    account.set_status(status)
    loop = _ig_sender(account, sender)

    await loop.run_once(account.tenant)
    assert _row("conversation_outbox", account.tenant, item).status == "pending"

    account.set_status("active")
    first = await loop.run_once(account.tenant)
    second = await loop.run_once(account.tenant)
    assert (first.sent, second.claimed) == (1, 0)
    assert _row("conversation_outbox", account.tenant, item).status == "sent"


@pytest.mark.parametrize("status", DOWN)
async def test_instagram_private_reply_goes_by_its_own_deadline(status: str) -> None:
    account = _account("instagram")
    now = datetime.now(UTC)
    # The window of the chat is closed for both: only the private reply's deadline counts.
    late = _ig_enqueue(
        account, account.thread(inbound_ago=None), deadline=now - timedelta(minutes=1)
    )
    early = _ig_enqueue(account, account.thread(inbound_ago=None), deadline=now + timedelta(days=1))
    account.set_status(status)

    await _ig_sender(account, MemoryConversationSender()).run_once(account.tenant)

    row = _row("conversation_outbox", account.tenant, late)
    assert (row.status, row.error_code, row.attempts) == ("failed", "private_reply_expired", 0)
    assert _row("conversation_outbox", account.tenant, early).status == "pending"


async def test_instagram_a_stale_lock_and_an_active_account() -> None:
    off, on = _account("instagram"), _account("instagram")
    stale = _ig_enqueue(off, off.thread(inbound_ago=CLOSED))
    _stale_sending("conversation_outbox", off.tenant, stale, attempts=2)
    off.set_status("degraded")
    closed = _ig_enqueue(on, on.thread(inbound_ago=CLOSED))
    spent = _ig_enqueue(on, on.thread(inbound_ago=CLOSED))
    _stale_sending("conversation_outbox", on.tenant, spent, attempts=5)

    await _ig_sender(on, MemoryConversationSender()).run_once(on.tenant)
    assert _row("conversation_outbox", off.tenant, stale).status == "sending"  # other tenant
    await _ig_sender(off, MemoryConversationSender()).run_once(off.tenant)

    row = _row("conversation_outbox", off.tenant, stale)
    assert (row.status, row.error_code, row.attempts) == ("failed", "send_ambiguous", 2)
    assert _row("conversation_outbox", on.tenant, closed).error_code == "window_closed"
    assert _row("conversation_outbox", on.tenant, spent).status == "dead"


async def test_instagram_a_stale_private_reply_may_have_gone_out() -> None:
    account = _account("instagram")
    past = datetime.now(UTC) - timedelta(minutes=1)
    item = _ig_enqueue(account, account.thread(inbound_ago=None), deadline=past)
    _stale_sending("conversation_outbox", account.tenant, item, attempts=1)
    account.set_status("revoked")

    await _ig_sender(account, MemoryConversationSender()).run_once(account.tenant)

    row = _row("conversation_outbox", account.tenant, item)
    assert (row.status, row.error_code, row.attempts) == ("failed", "send_ambiguous", 1)


async def test_instagram_a_connection_being_erased_does_not_break_the_claim() -> None:
    """The purge fence (0106) rejects writes to its rows: the claim must leave them."""
    account = _account("instagram")
    item = _ig_enqueue(account, account.thread(inbound_ago=CLOSED))
    account.set_status("revoked")
    with tenant_session(account.tenant) as session:
        session.execute(
            text("UPDATE social_connections SET purge_started_at = now() WHERE id = :id"),
            {"id": account.connection},
        )

    await _ig_sender(account, MemoryConversationSender()).run_once(account.tenant)

    assert _row("conversation_outbox", account.tenant, item).status == "pending"


# --- the server refuses to queue ------------------------------------------------------


@pytest.mark.parametrize("status", DOWN)
def test_whatsapp_send_is_refused_and_queues_nothing(status: str) -> None:
    account = _account("whatsapp")
    thread = account.thread(inbound_ago=OPEN)
    service = ChatService(PostgresChatRepository(), PostgresOutboxRepository())
    queued = service.send(
        account.tenant, thread, account.user, TextSend(text="hola"), request_key="k1"
    )
    account.set_status(status)

    assert not service.get_thread_summary(account.tenant, thread).connection_active
    # A thread with no message is left out of the list: read the repository's row by id.
    listed = PostgresChatRepository().list_threads(
        tenant_id=account.tenant,
        connection_id=None,
        status=None,
        limit=10,
        before=None,
        thread_id=thread,
    )
    assert [t.connection_active for t in listed] == [False]
    with pytest.raises(AccountDisconnected):
        service.send(account.tenant, thread, account.user, TextSend(text="otra"))
    # A double tap of what is already queued still answers with its row.
    again = service.send(
        account.tenant, thread, account.user, TextSend(text="hola"), request_key="k1"
    )
    assert again == queued
    with tenant_session(account.tenant) as session:
        count = session.execute(text("SELECT count(*) FROM whatsapp_outbox")).scalar_one()
    assert count == 1


# --- discovery ------------------------------------------------------------------------


@pytest.mark.parametrize("status", DOWN)
def test_instagram_discovery_visits_a_tenant_whose_account_is_disconnected(status: str) -> None:
    account, connected = _account("instagram"), _account("instagram")
    account.set_status(status)
    discovery = DiscoveredTenants()
    tenants = discovery.tenants(now=datetime.now(UTC))
    assert {account.tenant, connected.tenant} <= set(tenants)
    assert account.tenant in discovery.dormant and connected.tenant not in discovery.dormant
