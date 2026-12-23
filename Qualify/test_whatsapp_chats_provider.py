"""Network- and Postgres-free tests for `whatsapp_chats_provider` (WA-11).

The real `ChatService` runs over the backend's own in-memory repositories
(`MemoryChatRepository` / `MemoryOutboxRepository`) and a fake `ChatsStore`, so these
pin the gateway's behaviour, not a re-implementation of it:

- number scoping: a thread of another number of the same tenant reads as missing;
- every send pauses the automation server-side and lands in the outbox, never inline;
- a closed window refuses before anything is written;
- «Pedido listo» builds its text from the stored order, never from the browser;
- structural guarantee: Postgres only through `tenant_session`.
"""

from __future__ import annotations

import inspect
import io
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from PIL import Image
from qualify_api.inbox import dispatch
from qualify_api.whatsapp.attachments import (
    ChatAttachmentService,
    MemoryAttachmentReads,
    MemoryBlobStore,
)
from qualify_api.whatsapp.chats import (
    ChatService,
    MediaExpired,
    MediaNotCaptured,
    MediaUnavailable,
    MemoryChatRepository,
    ThreadNotFound,
    UnknownAgent,
)
from qualify_api.whatsapp.order_confirm import StockCheck
from qualify_api.whatsapp.orders import OrderSummary, order_ready_text, read_order
from qualify_api.whatsapp.outbox import MemoryOutboxRepository

from . import whatsapp_chats_provider
from .whatsapp_chats_provider import ChatsGateway, NoOrder
from .whatsapp_chats_vm import MESSAGES_PAGE, AgentVM, UnsentItem

NOW = datetime(2026, 10, 14, 17, 0, tzinfo=UTC)
TENANT = UUID("00000000-0000-0000-0000-0000000000aa")
OTHER_TENANT = UUID("00000000-0000-0000-0000-0000000000ab")
NUMBER = UUID("00000000-0000-0000-0000-0000000000bb")
OTHER_NUMBER = UUID("00000000-0000-0000-0000-0000000000bc")
USER = UUID("00000000-0000-0000-0000-0000000000cc")

ORDER_CONTEXT = {
    "_order": {
        "items": [
            {"product_id": "p1", "name": "Hamburguesa", "qty": 2, "unit_price": "12500"},
        ],
        "total": "25000",
        "currency": "COP",
        "confirmed_at": "2026-10-14T16:30:00+00:00",
        "collected": {"direccion": "Calle 10 # 5-20"},
    }
}


class FakeStore:
    def __init__(self) -> None:
        self.contexts: dict[UUID, dict[str, Any]] = {}
        self.unsent_rows: dict[UUID, list[UnsentItem]] = {}
        self.users = {"laura@bianki.co": USER}

    def agents(self, tenant_id: UUID) -> list[AgentVM]:
        return [AgentVM(user_id=str(USER), name="Laura", initials="L")]

    def user_id_for_email(self, tenant_id: UUID, email: str) -> UUID | None:
        return self.users.get(email.strip().lower())

    def thread_context(self, tenant_id: UUID, thread_id: UUID) -> dict[str, Any]:
        return self.contexts.get(thread_id, {})

    def unsent(self, tenant_id: UUID, thread_id: UUID, now: datetime) -> list[UnsentItem]:
        return self.unsent_rows.get(thread_id, [])

    def timezone(self, tenant_id: UUID) -> str:
        return "America/Bogota"

    def stock_checks(self, tenant_id: UUID, orders: Sequence[OrderSummary]) -> list[StockCheck]:
        return [StockCheck(tracked=1) for _ in orders]


class ServiceChannels:
    """m-25027374: the dispatcher's channel read, answered by the memory service."""

    def __init__(self, service: ChatService) -> None:
        self._service = service

    def channel_of(self, *, tenant_id: UUID, thread_id: UUID) -> str | None:
        try:
            self._service.get_thread_summary(tenant_id, thread_id)
        except ThreadNotFound:
            return None
        return "whatsapp"


class World:
    def __init__(self) -> None:
        self.repo = MemoryChatRepository()
        self.outbox = MemoryOutboxRepository(clock=lambda: NOW)
        self.store = FakeStore()
        self.service = ChatService(self.repo, self.outbox, clock=lambda: NOW)
        self.gateway = ChatsGateway(
            service=self.service,
            store=self.store,
            clock=lambda: NOW,
            dispatcher=dispatch.ChatDispatcher(
                channels=ServiceChannels(self.service),
                instagram_service=None,  # type: ignore[arg-type] — no Instagram thread here
                whatsapp_service=self.service,
            ),
        )
        self.repo.add_user(tenant_id=TENANT, user_id=USER)

    def thread(
        self, *, number: UUID = NUMBER, tenant: UUID = TENANT, inbound_ago: timedelta
    ) -> UUID:
        thread_id = self.repo.add_thread(tenant_id=tenant, connection_id=number, wa_id="5730012")
        self.repo.add_message(
            thread_id=thread_id,
            direction="inbound",
            text_value="Hola, quiero pedir",
            posted_at=NOW - inbound_ago,
            author_username="Laura Gómez",
        )
        return thread_id


@pytest.fixture
def world() -> World:
    return World()


def _threads(gateway: object) -> list:
    """This number's chats as the service reads them (m-25029799: the gateway lost its
    number list — the single list of «Por responder» lists every chat)."""
    return gateway.service.list_threads(  # type: ignore[attr-defined]
        TENANT, connection_id=NUMBER, status=None, limit=200
    )


def test_the_gateway_has_no_number_list(world: World) -> None:
    assert not hasattr(world.gateway, "threads")
    assert not hasattr(world.gateway, "payment_statuses")


def test_conversation_of_another_number_reads_as_missing(world: World) -> None:
    foreign = world.thread(number=OTHER_NUMBER, inbound_ago=timedelta(minutes=5))
    with pytest.raises(ThreadNotFound):
        world.gateway.conversation(TENANT, NUMBER, foreign)
    with pytest.raises(ThreadNotFound):
        world.gateway.send_text(TENANT, NUMBER, foreign, USER, "hola")
    assert world.outbox.rows == {}


def test_conversation_carries_messages_unsent_and_order(world: World) -> None:
    thread_id = world.thread(inbound_ago=timedelta(minutes=5))
    world.store.contexts[thread_id] = ORDER_CONTEXT
    pending = UnsentItem(id="o1", status="pending", text="Ya va", created_at=NOW)
    world.store.unsent_rows[thread_id] = [pending]
    conv = world.gateway.conversation(TENANT, NUMBER, thread_id)
    assert [m.text for m in conv.messages] == ["Hola, quiero pedir"]
    assert conv.unsent == [pending]
    assert conv.order is not None and conv.order.total == 25000
    assert conv.stock_checks == {}  # the owner does not confirm a menu order
    assert conv.has_more is False


def test_conversation_reads_previous_orders_and_carts_from_one_context_read(
    world: World,
) -> None:
    """m-25018684: the archive and the cart ids come from the same `thread_context` read
    as the order — no extra read per message."""
    thread_id = world.thread(inbound_ago=timedelta(minutes=5))
    cart = {
        **ORDER_CONTEXT["_order"],
        "source": "cart",
        "source_message_id": "wamid.cart",
        "collected": {},
        "confirmable": True,
    }
    unconfirmed = {**cart, "source_message_id": "wamid.before"}
    world.store.contexts[thread_id] = {
        "_order": cart,
        "_orders_previous": [
            {"order": ORDER_CONTEXT["_order"], "archived_at": None, "payment": None},
            {"order": unconfirmed, "archived_at": None, "payment": None},
        ],
    }
    reads: list[UUID] = []
    original = world.store.thread_context

    def counting(tenant_id: UUID, thread: UUID) -> dict[str, Any]:
        reads.append(thread)
        return original(tenant_id, thread)

    world.store.thread_context = counting  # type: ignore[method-assign]
    conv = world.gateway.conversation(TENANT, NUMBER, thread_id)
    assert reads == [thread_id]
    assert conv.order is not None and conv.order.is_cart
    assert set(conv.stock_checks) == {"wamid.cart", "wamid.before"}
    assert [p.order.is_cart for p in conv.previous_orders] == [False, True]
    assert conv.cart_ids == frozenset({"wamid.cart", "wamid.before"})


def test_conversation_without_archive_has_no_previous_orders(world: World) -> None:
    thread_id = world.thread(inbound_ago=timedelta(minutes=5))
    world.store.contexts[thread_id] = ORDER_CONTEXT
    conv = world.gateway.conversation(TENANT, NUMBER, thread_id)
    assert (conv.previous_orders, conv.cart_ids) == ((), frozenset())


def test_older_pages_with_before(world: World) -> None:
    thread_id = world.thread(inbound_ago=timedelta(hours=10))
    for i in range(MESSAGES_PAGE + 5):
        world.repo.add_message(
            thread_id=thread_id,
            direction="inbound",
            text_value=f"m{i}",
            posted_at=NOW - timedelta(hours=9) + timedelta(minutes=i),
        )
    conv = world.gateway.conversation(TENANT, NUMBER, thread_id)
    assert conv.has_more
    older = world.gateway.older(TENANT, NUMBER, thread_id, conv.messages[0].posted_at)
    assert [m.text for m in older.messages][-1] == "m4"
    assert older.has_more is False


def test_send_text_pauses_automation_and_queues(world: World) -> None:
    thread_id = world.thread(inbound_ago=timedelta(minutes=5))
    outbox_id = world.gateway.send_text(TENANT, NUMBER, thread_id, USER, "  Hola Laura  ")
    row = world.outbox.rows[outbox_id]
    assert (row.kind, row.payload["text"]["body"]) == ("reply", "Hola Laura")
    assert row.created_by_user_id == USER
    assert _threads(world.gateway)[0].automation_paused is True


def test_send_buttons_body(world: World) -> None:
    thread_id = world.thread(inbound_ago=timedelta(minutes=5))
    b = world.gateway.send_buttons(TENANT, NUMBER, thread_id, USER, "¿Confirmas?", ["Sí", "", "No"])
    buttons = world.outbox.rows[b].payload["interactive"]["action"]["buttons"]
    assert [x["reply"]["title"] for x in buttons] == ["Sí", "No"]
    assert [x["reply"]["id"] for x in buttons] == ["btn_1", "btn_2"]


def test_meta_limits_surface_as_value_error(world: World) -> None:
    thread_id = world.thread(inbound_ago=timedelta(minutes=5))
    with pytest.raises(ValueError):
        world.gateway.send_buttons(TENANT, NUMBER, thread_id, USER, "x", ["y" * 21])
    assert world.outbox.rows == {}


def test_closed_window_refuses_before_writing(world: World) -> None:
    thread_id = world.thread(inbound_ago=timedelta(hours=25))
    with pytest.raises(dispatch.WindowClosed):  # m-25027374: the dispatcher's, one per channel
        world.gateway.send_text(TENANT, NUMBER, thread_id, USER, "hola")
    assert world.outbox.rows == {}
    assert _threads(world.gateway)[0].automation_paused is False


def test_order_ready_uses_the_stored_order(world: World) -> None:
    thread_id = world.thread(inbound_ago=timedelta(minutes=5))
    with pytest.raises(NoOrder):
        world.gateway.send_order_ready(TENANT, NUMBER, thread_id, USER)
    world.store.contexts[thread_id] = ORDER_CONTEXT
    outbox_id = world.gateway.send_order_ready(TENANT, NUMBER, thread_id, USER)
    expected = order_ready_text(read_order(ORDER_CONTEXT))  # type: ignore[arg-type]
    assert world.outbox.rows[outbox_id].payload["text"]["body"] == expected


def test_order_ready_goes_once_per_order_unless_resent_on_purpose(world: World) -> None:
    # Bianki, 2026-11-30: «¡Tu pedido está listo!» three times in 20 s.
    thread_id = world.thread(inbound_ago=timedelta(minutes=5))
    world.store.contexts[thread_id] = ORDER_CONTEXT
    conv = world.gateway.conversation(TENANT, NUMBER, thread_id)
    assert conv.order_ready_sent is False
    first = world.gateway.send_order_ready(TENANT, NUMBER, thread_id, USER)
    again = world.gateway.send_order_ready(TENANT, NUMBER, thread_id, USER)
    assert again == first and len(world.outbox.rows) == 1
    assert world.gateway.conversation(TENANT, NUMBER, thread_id).order_ready_sent is True
    resent = world.gateway.send_order_ready(TENANT, NUMBER, thread_id, USER, resend=True)
    assert resent != first and len(world.outbox.rows) == 2


def test_actions_assign_close_reopen_takeover_resume(world: World) -> None:
    thread_id = world.thread(inbound_ago=timedelta(minutes=5))
    gw = world.gateway
    gw.assign(TENANT, NUMBER, thread_id, USER)
    assert _threads(gw)[0].assigned_agent_id == USER
    with pytest.raises(UnknownAgent):
        gw.assign(TENANT, NUMBER, thread_id, uuid4())
    gw.assign(TENANT, NUMBER, thread_id, None)
    assert _threads(gw)[0].assigned_agent_id is None
    gw.close(TENANT, NUMBER, thread_id)
    assert _threads(gw)[0].status == "closed"
    gw.reopen(TENANT, NUMBER, thread_id)
    assert _threads(gw)[0].status == "open"
    gw.takeover(TENANT, NUMBER, thread_id, USER)
    assert _threads(gw)[0].automation_paused is True
    gw.resume(TENANT, NUMBER, thread_id)
    assert _threads(gw)[0].automation_paused is False


def test_acting_user_and_agents_come_from_the_store(world: World) -> None:
    assert world.gateway.acting_user(TENANT, " Laura@Bianki.co ") == USER
    assert world.gateway.acting_user(TENANT, "nadie@x.co") is None
    assert [a.name for a in world.gateway.agents(TENANT)] == ["Laura"]
    assert world.gateway.timezone(TENANT) == "America/Bogota"


class FakeLocator:
    def __init__(self, outcome: str | Exception) -> None:
        self.outcome = outcome
        self.calls: list[tuple[UUID, UUID]] = []

    async def locate(self, *, tenant_id: UUID, message_id: UUID) -> str:
        self.calls.append((tenant_id, message_id))
        if isinstance(self.outcome, Exception):
            raise self.outcome
        return self.outcome


async def test_media_url_goes_through_the_injected_locator() -> None:
    message = uuid4()
    locator = FakeLocator("https://app.qualify.la/public/media/abc")
    gateway = ChatsGateway(store=FakeStore(), media_locator=locator)
    assert await gateway.media_url(TENANT, message) == "https://app.qualify.la/public/media/abc"
    assert locator.calls == [(TENANT, message)]


@pytest.mark.parametrize("error", [MediaExpired("m"), MediaUnavailable("m"), MediaNotCaptured("m")])
async def test_media_url_lets_the_locator_outcomes_through(error: Exception) -> None:
    gateway = ChatsGateway(store=FakeStore(), media_locator=FakeLocator(error))
    with pytest.raises(type(error)):
        await gateway.media_url(TENANT, uuid4())


async def test_an_unbuildable_locator_is_unavailable_and_retried(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Missing R2/Redis/Meta env must not crash the tab: it reads as `media_unavailable`
    (a retry), and the failed build is not cached."""
    from qualify_api.whatsapp import media

    builds: list[int] = []

    def broken() -> object:
        builds.append(1)
        raise KeyError("QUALIFY_R2_BUCKET")

    monkeypatch.setattr(media, "production_media_locator", broken)
    gateway = ChatsGateway(store=FakeStore())
    for _ in range(2):
        with pytest.raises(MediaUnavailable):
            await gateway.media_url(TENANT, uuid4())
    assert len(builds) == 2


def test_postgres_only_through_tenant_session() -> None:
    source = inspect.getsource(whatsapp_chats_provider)
    assert "create_engine" not in source
    assert "admin_session" not in source
    assert "credential_session" not in source
    for name in ("agents", "user_id_for_email", "thread_context", "unsent", "timezone"):
        method = getattr(whatsapp_chats_provider.PostgresChatsStore, name)
        assert "tenant_session(tenant_id)" in inspect.getsource(method), name


# --- m-24848535: an approved message from an expired chat ---------------------------


def _template_world(world: World) -> Any:
    from qualify_api.whatsapp.optins import MemoryOptInRepository, OptInService
    from qualify_api.whatsapp.template_reply import TemplateReplyService
    from qualify_api.whatsapp.templates import MemoryTemplateRepository, TemplateRecord

    templates = MemoryTemplateRepository(clock=lambda: NOW)
    templates.add_number(tenant_id=TENANT, connection_id=NUMBER, waba_id="w1", phone_row_id=uuid4())
    optins = OptInService(MemoryOptInRepository(), clock=lambda: NOW)
    world.gateway = ChatsGateway(
        service=world.service,
        store=world.store,
        clock=lambda: NOW,
        template_replies=TemplateReplyService(
            world.service, templates, optins, world.outbox, clock=lambda: NOW
        ),
    )

    def add(name: str, category: str, body: str) -> UUID:
        record = TemplateRecord(
            id=uuid4(),
            tenant_id=TENANT,
            waba_id="w1",
            name=name,
            language="es",
            category=category,
            status="APPROVED",
            components=[{"type": "BODY", "text": body}],
        )
        templates.insert(record)
        return record.id

    return add


def test_expired_chat_lists_followups_and_sends_once_per_key(world: World) -> None:
    add = _template_world(world)
    followup = add("seguimiento_pedido", "utility", "Hola {{1}}, ¿seguimos con tu pedido?")
    add("promo_octubre", "marketing", "2x1 este fin de semana")
    thread_id = world.thread(inbound_ago=timedelta(days=2))

    options = world.gateway.template_options(TENANT, NUMBER, thread_id)
    assert [o.template_id for o in options.options] == [followup]
    assert options.promotions_blocked
    assert options.options[0].preview == "Hola Laura, ¿seguimos con tu pedido?"

    first = world.gateway.send_template(
        TENANT, NUMBER, thread_id, USER, followup, {"body:1": "Laura"}, "key-1"
    )
    again = world.gateway.send_template(
        TENANT, NUMBER, thread_id, USER, followup, {"body:1": "Laura"}, "key-1"
    )
    assert first == again
    assert len(world.outbox.rows) == 1
    assert world.outbox.rows[first].kind == "template_reply"


def test_expired_chat_refuses_a_promotion_without_consent(world: World) -> None:
    from qualify_api.whatsapp.template_reply import PromotionNeedsConsent

    add = _template_world(world)
    promo = add("promo_octubre", "marketing", "2x1 este fin de semana")
    thread_id = world.thread(inbound_ago=timedelta(days=2))

    with pytest.raises(PromotionNeedsConsent):
        world.gateway.send_template(TENANT, NUMBER, thread_id, USER, promo, {}, "key-1")
    assert world.outbox.rows == {}


def test_template_calls_are_scoped_to_the_number(world: World) -> None:
    add = _template_world(world)
    followup = add("seguimiento_pedido", "utility", "Hola")
    foreign = world.thread(number=OTHER_NUMBER, inbound_ago=timedelta(days=2))
    with pytest.raises(ThreadNotFound):
        world.gateway.template_options(TENANT, NUMBER, foreign)
    with pytest.raises(ThreadNotFound):
        world.gateway.send_template(TENANT, NUMBER, foreign, USER, followup, {}, "k")
    assert world.outbox.rows == {}


def test_attachment_sends_are_scoped_to_the_number(world: World) -> None:
    """m-24945888: «Foto o menú» goes through `_owned` like every thread call."""
    reads = MemoryAttachmentReads()
    world.gateway._attachments = ChatAttachmentService(world.service, reads, MemoryBlobStore())
    other_number = world.thread(number=OTHER_NUMBER, inbound_ago=timedelta(minutes=5))
    out = io.BytesIO()
    Image.new("RGB", (8, 8)).save(out, format="JPEG")
    jpeg = out.getvalue()
    with pytest.raises(ThreadNotFound):
        world.gateway.send_photo(TENANT, NUMBER, other_number, USER, jpeg, "image/jpeg", "a", "")
    with pytest.raises(ThreadNotFound):
        world.gateway.send_menu_list(TENANT, NUMBER, other_number, USER)
    assert world.outbox.rows == {}

    mine = world.thread(inbound_ago=timedelta(minutes=5))
    world.gateway.send_photo(TENANT, NUMBER, mine, USER, jpeg, "image/jpeg", "a.jpg", "Hola")
    (row,) = world.outbox.rows.values()
    assert row.thread_id == mine and row.attachment["kind"] == "photo"


class FakeSeasonal:
    def __init__(self) -> None:
        self.sent: list[tuple[Any, ...]] = []

    def list_for_chat(self, tenant_id: UUID, connection_id: UUID) -> list[Any]:
        return [("listed", tenant_id, connection_id)]

    def preview(self, tenant_id: UUID, connection_id: UUID, media_id: UUID) -> Any:
        return ("preview", media_id)

    def send(self, tenant_id, thread_id, user_id, media_id, caption, *, request_key=None) -> UUID:
        self.sent.append((tenant_id, thread_id, user_id, media_id, caption, request_key))
        return media_id


def test_seasonal_media_is_sent_only_on_the_numbers_own_thread(world: World) -> None:
    """m-24976894: the gateway checks the thread is this number's before delegating."""
    fake = FakeSeasonal()
    gateway = ChatsGateway(service=world.service, store=world.store, seasonal=fake)
    thread_id = world.thread(inbound_ago=timedelta(minutes=5))
    media = uuid4()
    assert gateway.list_seasonal_media_for_chat(TENANT, NUMBER) == [("listed", TENANT, NUMBER)]
    assert gateway.seasonal_media_preview(TENANT, NUMBER, media) == ("preview", media)
    assert (
        gateway.send_seasonal_media(TENANT, NUMBER, thread_id, USER, media, "Hola", request_key="k")
        == media
    )
    assert fake.sent == [(TENANT, thread_id, USER, media, "Hola", "k")]
    with pytest.raises(ThreadNotFound):
        gateway.send_seasonal_media(TENANT, OTHER_NUMBER, thread_id, USER, media)
    assert len(fake.sent) == 1
