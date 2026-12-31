"""m-25460500: the notice sent while the business is closed — its settings and the inbound
handler, offline."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime, time, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

import pytest
from packages.api.tests.test_whatsapp_cart_handler import _value as _cart_value
from packages.api.tests.test_whatsapp_flow_payment import MOVIL, _body
from packages.api.tests.test_whatsapp_flow_reply import (
    AREPA,
    CONN,
    LIVE,
    PHONE_ROW,
    RESOLVED,
    TENANT,
    WA_ID,
    _token,
    _value,
)

from qualify_api.open_hours import Shift
from qualify_api.webhooks.repository import ClaimedEvent
from qualify_api.whatsapp.closed_hours import (
    MAX_NOTICE_CHARS,
    BusinessClock,
    ClosedHoursService,
    ClosedNoticeSettings,
    ClosedRules,
    MemoryClosedNoticeStore,
    NoticeNeedsBusiness,
    NoticeNeedsHours,
    NoticeNeedsZone,
    NoticeNeverCloses,
    NoticeNumberNotFound,
    NoticeTooLong,
    NoticeUnknownPlaceholder,
)
from qualify_api.whatsapp.closed_texts import DEFAULT_NOTICE, DEFAULT_NOTICE_NO_ORDERS
from qualify_api.whatsapp.flow_token import SECRET_ENV, sign_flow_token
from qualify_api.whatsapp.handler import CTX_HANDOFF, PublishedMenu, whatsapp_messages_handler
from qualify_api.whatsapp.menus.engine import (
    CTX_ORDER,
    CTX_ORDER_CONFIRMED,
    ORDER_CONFIRM_ID,
    ORDER_EXPIRED_NOTICE,
    CatalogItem,
)
from qualify_api.whatsapp.menus.examples import BIANKI_DEMO_MENU
from qualify_api.whatsapp.orders import CTX_ORDER_RECORD, CartProduct
from qualify_api.whatsapp.repository import MemoryWhatsAppInboxRepository, StoredThreadState

# Bianki: every day 16:00-23:00 in Caracas (UTC-4).
BIANKI = tuple(Shift(day, time(16), time(23)) for day in range(1, 8))
CLOCK = BusinessClock(BIANKI, "America/Caracas", "VE")
CLOSED_AT = datetime(2026, 11, 13, 14, 0, tzinfo=UTC)  # Friday, 10:00 there
OPEN_AT = datetime(2026, 11, 13, 21, 0, tzinfo=UTC)  # 17:00 there
NOTICE = (
    "¡Hola! Ahora estamos cerrados. Abrimos hoy a las 4 p. m. "
    "Puedes dejar tu pedido y te lo confirmamos cuando abramos."
)
NO_ORDERS = "Ahora estamos cerrados y no estamos tomando pedidos. Abrimos hoy a las 4 p. m."


@pytest.fixture(autouse=True)
def _secret(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(SECRET_ENV, "x" * 48)


class Chat:
    def __init__(
        self,
        *,
        enabled: bool = True,
        message: str | None = None,
        takes_orders: bool = True,
        clock: BusinessClock = CLOCK,
        menu: bool = True,
        repo: MemoryWhatsAppInboxRepository | None = None,
        loader: Callable[[UUID], ClosedRules | None] | None = None,
    ) -> None:
        self.now = CLOSED_AT
        self.repo = repo or MemoryWhatsAppInboxRepository()
        self.repo.clock = lambda: self.now
        rules = ClosedRules(ClosedNoticeSettings(enabled, message, takes_orders), clock)
        self.loads = 0

        def load(phone_row_id: UUID) -> ClosedRules | None:
            assert phone_row_id == PHONE_ROW
            self.loads += 1
            return rules

        published = PublishedMenu(BIANKI_DEMO_MENU, version_id=None) if menu else None
        products = {AREPA: CartProduct(AREPA, "Arepa", Decimal("6000"), "COP")}
        self.handle = whatsapp_messages_handler(
            resolve=lambda pn: RESOLVED,
            repo=self.repo,
            menu_loader=lambda row: published,
            catalog_loader=lambda row: [
                CatalogItem("p1", "Arepa", Decimal("1000"), "COP", "Arepas")
            ],
            cart_product_loader=lambda row, ids: {
                str(i): products[str(i)] for i in ids if str(i) in products
            },
            payment_loader=lambda row: (MOVIL,),
            order_payable=lambda tenant, row, order: True,
            closed_loader=loader or load,
            clock=lambda: self.now,
        )

    async def deliver(self, *messages: dict[str, Any]) -> str:
        value = _value()
        value["messages"] = list(messages)
        outcome = await self.handle(
            ClaimedEvent(
                id=uuid4(),
                delivery_id=uuid4(),
                object="whatsapp_business_account",
                entry_id="1",
                field="messages",
                value=value,
                attempts=1,
            )
        )
        return outcome.status

    def message(self, body: dict[str, Any], *, sent_at: datetime | None = None) -> dict[str, Any]:
        at = sent_at or self.now
        return {
            "from": WA_ID,
            "id": f"wamid.{uuid4().hex}",
            "timestamp": str(int(at.timestamp())),
            **body,
        }

    async def say(self, text: str = "hola", *, sent_at: datetime | None = None) -> None:
        await self.deliver(self.message(_text(text), sent_at=sent_at))

    async def tap(self, option: str) -> None:
        kind = "button_reply"
        reply = {"type": kind, kind: {"id": option, "title": "x"}}
        await self.deliver(self.message({"type": "interactive", "interactive": reply}))

    async def cart(self) -> None:
        source = _cart_value()["messages"][0]
        await self.deliver(self.message({"type": "order", "order": source["order"]}))

    async def flow(
        self, *, token: str | None = None, response: dict[str, Any] | None = None
    ) -> None:
        answer = LIVE if response is None else response
        source = _value(token=token or _token(self.thread_id), response=answer)["messages"][0]
        await self.deliver(
            self.message({"type": "interactive", "interactive": source["interactive"]})
        )

    @property
    def thread_id(self) -> UUID:
        return next(iter(self.repo.threads.values()))["id"]

    @property
    def said(self) -> list[str]:
        return [_body(row) for row in self.repo.outbox]

    @property
    def notices(self) -> list[dict[str, Any]]:
        return [row for row in self.repo.outbox if row.get("closed_since")]

    def context(self) -> dict[str, Any]:
        state = self.repo.get_thread_state(self.thread_id)
        assert state is not None
        return state.context

    def pause(self) -> None:
        self.repo.save_thread_state(
            tenant_id=TENANT,
            thread_id=self.thread_id,
            state=StoredThreadState(paused_at=self.now),
        )

    def person_writes(self, at: datetime) -> None:
        self.repo.seed_outbound_message(
            tenant_id=TENANT,
            thread_id=self.thread_id,
            connection_id=CONN,
            wamid=f"wamid.{uuid4().hex}",
            posted_at=at,
        )


def _text(body: str) -> dict[str, Any]:
    return {"type": "text", "text": {"body": body}}


# --- The notice ----------------------------------------------------------------------------


async def test_the_notice_goes_first_then_the_menu_and_once_per_period() -> None:
    chat = Chat()

    await chat.say()
    assert chat.said[0] == NOTICE and len(chat.said) > 1
    assert chat.notices[0]["kind"] == "automation"

    await chat.say("horario")
    assert len(chat.notices) == 1

    chat.now += timedelta(days=1)  # closed again, after opening in between
    await chat.say()
    assert len(chat.notices) == 2


async def test_two_messages_in_one_delivery_get_one_notice_and_one_read() -> None:
    chat = Chat()
    await chat.deliver(chat.message(_text("hola")), chat.message(_text("horario")))
    assert len(chat.notices) == 1
    assert chat.loads == 1


async def test_a_replayed_message_gets_nothing() -> None:
    chat = Chat()
    message = chat.message(_text("hola"))
    await chat.deliver(message)
    before = list(chat.said)
    chat.now += timedelta(days=1)
    await chat.deliver(message)
    assert chat.said == before


async def test_without_a_menu_the_notice_still_goes() -> None:
    chat = Chat(menu=False)
    await chat.say()
    assert chat.said == [NOTICE]
    assert chat.repo.get_thread_state(chat.thread_id) is None  # not paused, no cursor


async def test_a_paused_chat_gets_only_the_notice_and_stays_paused() -> None:
    chat = Chat(enabled=True)
    chat.now = OPEN_AT
    await chat.say()
    chat.pause()
    chat.repo.outbox.clear()

    chat.now = CLOSED_AT + timedelta(days=1)
    await chat.say()

    assert chat.said == [NOTICE]
    state = chat.repo.get_thread_state(chat.thread_id)
    assert state is not None and state.paused_at is not None


async def test_media_and_taps_get_it_too() -> None:
    photo = Chat()
    await photo.deliver(
        photo.message({"type": "image", "image": {"id": "1", "mime_type": "image/jpeg"}})
    )
    assert photo.said[0] == NOTICE

    tap = Chat()
    await tap.tap("info")
    assert tap.said[0] == NOTICE


async def test_a_reaction_and_an_opt_out_do_not() -> None:
    chat = Chat()
    await chat.deliver(
        chat.message({"type": "reaction", "reaction": {"message_id": "wamid.x", "emoji": "x"}})
    )
    await chat.say("STOP")
    assert chat.notices == []


@pytest.mark.parametrize(
    "chat",
    [
        Chat(enabled=False),
        Chat(clock=BusinessClock((), "America/Caracas", "VE")),
        Chat(clock=BusinessClock(BIANKI, "", "VE")),
        Chat(clock=BusinessClock(BIANKI, "Marte/Base", "VE")),
        Chat(loader=lambda row: None),
    ],
    ids=["off", "no-hours", "no-zone", "bad-zone", "no-rules"],
)
async def test_unknown_is_never_closed(chat: Chat) -> None:
    await chat.say()
    today = Chat(loader=lambda row: None)
    await today.say()
    assert chat.said == today.said and chat.notices == []


async def test_closed_when_written_and_closed_now() -> None:
    late = Chat()  # written while closed, processed when open
    late.now = OPEN_AT
    await late.say(sent_at=CLOSED_AT)
    assert late.notices == []

    early = Chat()  # written last night while open, processed when closed
    await early.say(sent_at=OPEN_AT - timedelta(days=1))
    assert early.notices == []


async def test_not_after_a_person_wrote_in_this_period() -> None:
    chat = Chat()
    chat.now = OPEN_AT
    await chat.say()
    chat.now = CLOSED_AT + timedelta(days=1)
    closed_since = datetime(2026, 11, 14, 3, 0, tzinfo=UTC)

    chat.person_writes(closed_since + timedelta(hours=1))
    await chat.say()
    assert chat.notices == []


async def test_a_person_who_wrote_before_closing_does_not_silence_it() -> None:
    chat = Chat()
    chat.now = OPEN_AT
    await chat.say()
    chat.person_writes(OPEN_AT)
    chat.now = CLOSED_AT + timedelta(days=1)
    await chat.say()
    assert len(chat.notices) == 1


async def test_the_owners_text_is_sent_as_written() -> None:
    chat = Chat(message="Cerrado, ¡vuelve {apertura}!")
    await chat.say()
    assert chat.said[0] == "Cerrado, ¡vuelve hoy a las 4 p. m.!"


async def test_a_failure_costs_only_the_notice() -> None:
    def broken(row: UUID) -> ClosedRules | None:
        raise ConnectionError("hours")

    class NoNotice(MemoryWhatsAppInboxRepository):
        def enqueue_closed_notice(self, **kwargs: Any) -> bool:
            raise RuntimeError("insert")

    expected = Chat(enabled=False)
    await expected.say()
    for chat in (Chat(loader=broken), Chat(repo=NoNotice())):
        await chat.say()
        assert chat.said == expected.said
        assert len(chat.repo.messages) == 1


# --- Orders while closed -------------------------------------------------------------------


async def test_a_cart_gets_the_notice_and_is_recorded_as_always() -> None:
    chat = Chat()
    await chat.cart()
    assert chat.said == [NOTICE]
    assert chat.context()[CTX_ORDER_RECORD] and chat.context()[CTX_HANDOFF]


async def test_a_cart_that_arrives_anyway_is_kept_for_a_person() -> None:
    chat = Chat(takes_orders=False)
    await chat.cart()

    assert len(chat.said) == 2
    assert "no está confirmado" in chat.said[1]
    assert chat.context()[CTX_ORDER_RECORD]
    state = chat.repo.get_thread_state(chat.thread_id)
    assert state is not None and state.paused_at is not None


async def test_a_form_order_that_arrives_anyway_is_kept_and_asks_no_payment() -> None:
    chat = Chat(takes_orders=False)
    chat.now = OPEN_AT
    await chat.say()
    chat.repo.outbox.clear()
    chat.now = CLOSED_AT + timedelta(days=1)
    await chat.flow()

    assert len(chat.said) == 2 and chat.notices
    assert "no está confirmado" in chat.said[1]
    assert chat.context()[CTX_ORDER_RECORD]


async def test_a_form_order_with_orders_on_still_asks_how_to_pay() -> None:
    chat = Chat()
    chat.now = OPEN_AT
    await chat.say()
    chat.repo.outbox.clear()
    chat.now = CLOSED_AT + timedelta(days=1)
    await chat.flow()

    assert chat.said[0] == NOTICE
    assert chat.repo.outbox[1]["payload"]["type"] == "interactive"


async def test_the_owners_form_test_gets_no_notice() -> None:
    chat = Chat()
    chat.now = OPEN_AT
    await chat.say()
    chat.repo.outbox.clear()
    chat.now = CLOSED_AT + timedelta(days=1)
    token = sign_flow_token(tenant_id=TENANT, flow_id=uuid4(), thread_id=chat.thread_id, test=True)
    await chat.flow(token=token)
    assert chat.notices == []


async def test_no_orders_is_said_once_when_the_notice_already_says_it() -> None:
    default = Chat(takes_orders=False)
    await default.say("menú")
    assert sum("no estamos tomando pedidos" in text for text in default.said) == 1

    await default.say("menú")
    assert default.said[-1] == NO_ORDERS

    own = Chat(takes_orders=False, message="Volvemos {apertura}")
    await own.say("menú")
    assert own.said[0] == "Volvemos hoy a las 4 p. m." and own.said[-1].endswith(NO_ORDERS)


LATE = OPEN_AT + timedelta(hours=5)  # 22:00 there, an hour before closing
REOPENED = OPEN_AT + timedelta(days=1)
IN_PROGRESS = (
    "Ahora estamos cerrados. Abrimos hoy a las 4 p. m. Puedes terminar el pedido que ya "
    "empezaste y te lo confirmamos cuando abramos."
)


async def _ordering(at: datetime, *, confirm: bool = False, **settings: Any) -> Chat:
    """A chat with a cart (confirmed: waiting for its address), last written to at `at`."""
    chat = Chat(**{"takes_orders": False, **settings})
    chat.now = at
    await chat.tap("prod:p1")
    if confirm:
        await chat.tap(ORDER_CONFIRM_ID)  # shows the summary
        await chat.tap(ORDER_CONFIRM_ID)
        assert chat.context()[CTX_ORDER_CONFIRMED]
    chat.repo.outbox.clear()
    return chat


async def test_an_open_cart_waits_for_the_opening_however_long() -> None:
    chat = await _ordering(LATE)
    order = chat.context()[CTX_ORDER]
    chat.now = REOPENED
    await chat.say("menú")
    assert chat.context()[CTX_ORDER] == order

    chat = await _ordering(LATE)
    chat.now = CLOSED_AT + timedelta(days=1)
    await chat.say("menú")
    assert chat.context()[CTX_ORDER] == order
    chat.now = REOPENED + timedelta(hours=1)
    await chat.say("menú")
    assert chat.context()[CTX_ORDER] == order


@pytest.mark.parametrize("confirm", [False, True])
@pytest.mark.parametrize(
    "now",
    [CLOSED_AT + timedelta(days=5), REOPENED + timedelta(days=4), CLOSED_AT + timedelta(days=1)],
    ids=["closed", "open", "stale-when-it-closed"],
)
async def test_an_order_left_long_ago_expires(confirm: bool, now: datetime) -> None:
    chat = await _ordering(OPEN_AT, confirm=confirm)
    chat.now = now
    await chat.say("Buenas, a que hora abren hoy")

    context = chat.context()
    assert CTX_ORDER not in context and CTX_ORDER_RECORD not in context
    assert not context.get("collected")
    assert IN_PROGRESS not in chat.said


@pytest.mark.parametrize("settings", [{"takes_orders": True}, {"enabled": False}])
@pytest.mark.parametrize("now", [CLOSED_AT + timedelta(days=1), REOPENED])
async def test_with_orders_on_the_cart_expires_as_always(
    settings: dict[str, bool], now: datetime
) -> None:
    chat = await _ordering(LATE, **settings)
    chat.now = now
    await chat.say("menú")
    assert CTX_ORDER not in chat.context()


async def test_a_confirmed_order_is_told_it_can_finish() -> None:
    chat = await _ordering(LATE, confirm=True, message="Volvemos {apertura}")
    chat.now = LATE + timedelta(hours=3)
    await chat.say("Calle 5, casa 10")

    assert chat.said[0] == IN_PROGRESS and len(chat.notices) == 1
    assert not any("no estamos tomando pedidos" in text for text in chat.said)
    assert "¿Cómo quieres pagar?" in chat.said[-1]

    await chat.say("menú")
    assert len(chat.notices) == 1


OFFICE = BusinessClock(
    tuple(Shift(day, time(8), time(18)) for day in range(1, 6)), "America/Caracas", "VE"
)
FRIDAY = datetime(2026, 11, 13, 17, 50, tzinfo=ZoneInfo("America/Caracas"))


@pytest.mark.parametrize(
    ("now", "opens"),
    [
        (FRIDAY + timedelta(days=2), "mañana a las 8 a. m."),  # Sunday
        (FRIDAY.replace(day=16, hour=9, minute=0), None),  # Monday, open
    ],
    ids=["sunday-closed", "monday-open"],
)
async def test_a_confirmed_order_does_not_wait_for_the_opening(
    now: datetime, opens: str | None
) -> None:
    chat = await _ordering(FRIDAY, confirm=True, clock=OFFICE)
    chat.now = now
    await chat.say("Buenas, abren hoy?")

    context = chat.context()
    assert not context.get("collected") and CTX_ORDER_RECORD not in context
    assert CTX_ORDER not in context and CTX_ORDER_CONFIRMED not in context
    if opens is None:
        assert chat.said[0] == ORDER_EXPIRED_NOTICE and not chat.notices
        return
    assert chat.said[:2] == [
        f"¡Hola! Ahora estamos cerrados y no estamos tomando pedidos. Abrimos {opens}",
        "Tu pedido anterior se borró porque pasaron varias horas. Puedes armarlo de nuevo "
        "cuando abramos.",
    ]


async def test_a_confirmed_order_finishes_the_same_evening() -> None:
    chat = await _ordering(FRIDAY, confirm=True, clock=OFFICE)
    chat.now = FRIDAY.replace(hour=19, minute=0)
    await chat.say("Calle 5, casa 10")
    assert "Puedes terminar el pedido" in chat.said[0]
    assert "¿Cómo quieres pagar?" in chat.said[-1]


async def test_with_orders_on_an_expired_cart_is_told_as_always() -> None:
    chat = await _ordering(FRIDAY, clock=OFFICE, takes_orders=True)
    chat.now = FRIDAY + timedelta(days=2)
    await chat.say()
    assert chat.notices and chat.said[1] == ORDER_EXPIRED_NOTICE


async def test_an_order_not_confirmed_gets_the_owners_notice() -> None:
    chat = await _ordering(LATE, message="Volvemos {apertura}")
    chat.now = LATE + timedelta(hours=3)
    await chat.say()
    assert chat.said[0] == "Volvemos hoy a las 4 p. m."


async def test_a_paused_chat_is_not_told_it_can_finish() -> None:
    chat = await _ordering(LATE, confirm=True)
    state = chat.repo.get_thread_state(chat.thread_id)
    assert state is not None
    chat.repo.save_thread_state(
        tenant_id=TENANT, thread_id=chat.thread_id, state=replace(state, paused_at=LATE)
    )
    chat.now = LATE + timedelta(hours=3)
    await chat.say()
    assert chat.said == ["¡Hola! " + NO_ORDERS]


async def test_paying_a_form_order_sent_before_closing_is_not_refused() -> None:
    chat = Chat(takes_orders=False)
    chat.now = LATE
    await chat.say()
    chat.repo.outbox.clear()
    await chat.flow()
    question = chat.repo.outbox[0]["payload"]["interactive"]["action"]
    rows = question.get("buttons") or question["sections"][0]["rows"]
    option = rows[0].get("reply", rows[0])["id"]
    chat.repo.outbox.clear()

    chat.now = LATE + timedelta(hours=3)
    await chat.tap(option)
    assert chat.said[0] == IN_PROGRESS and len(chat.said) == 2


async def test_an_unreadable_order_is_not_called_received() -> None:
    cart = Chat(takes_orders=False)
    await cart.deliver(
        cart.message({"type": "order", "order": {"catalog_id": "1", "product_items": []}})
    )
    form = Chat(takes_orders=False)
    form.now = LATE
    await form.say()
    form.repo.outbox.clear()
    form.now = LATE + timedelta(hours=3)
    await form.flow(response={"cantidad": "0"})

    for chat in (cart, form):
        assert CTX_ORDER_RECORD not in chat.context()
        assert chat.said[1] == (
            "Ahora estamos cerrados. Abrimos hoy a las 4 p. m. "
            "Una persona del equipo te responde cuando abramos."
        )
        state = chat.repo.get_thread_state(chat.thread_id)
        assert state is not None and state.paused_at is not None


async def test_the_hours_are_not_read_for_a_replay_or_an_opt_out() -> None:
    chat = Chat()
    message = chat.message(_text("hola"))
    await chat.deliver(message)
    await chat.deliver(message)
    assert chat.loads == 1


@pytest.mark.parametrize(
    ("closes", "wrote", "moved_to", "again"),
    [
        (time(22), time(23, 30), time(23), time(23, 35)),
        (time(23), time(23, 30), time(22), time(23, 35)),
    ],
    ids=["later", "earlier"],
)
async def test_moving_the_closing_time_sends_no_second_notice(
    closes: time, wrote: time, moved_to: time, again: time
) -> None:
    def clock(at: time) -> BusinessClock:
        week = tuple(Shift(day, time(16), at) for day in range(1, 8))
        return BusinessClock(week, "America/Caracas", "VE")

    def there(at: time) -> datetime:
        return datetime(2026, 11, 13, at.hour, at.minute, tzinfo=ZoneInfo("America/Caracas"))

    chat = Chat(clock=clock(closes))
    chat.now = there(wrote)
    await chat.say()
    moved = Chat(clock=clock(moved_to), repo=chat.repo)
    moved.now = there(again)
    await moved.say()
    assert len(chat.notices) == 1

    moved.now += timedelta(days=1)
    await moved.say()
    assert len(chat.notices) == 2


# --- Settings ------------------------------------------------------------------------------

USER = uuid4()


def _service(
    clock: BusinessClock = CLOCK, now: datetime = CLOSED_AT
) -> tuple[ClosedHoursService, MemoryClosedNoticeStore]:
    store = MemoryClosedNoticeStore()
    store.add_number(tenant_id=TENANT, connection_id=CONN, clock=clock)
    return ClosedHoursService(store, lambda: now), store


def _save(service: ClosedHoursService, **changes: Any) -> ClosedNoticeSettings:
    values = {"enabled": True, "message": None, "takes_orders": True, **changes}
    return service.save(tenant_id=TENANT, connection_id=CONN, user_id=USER, **values)


def _preview(service: ClosedHoursService, message: str | None, takes_orders: bool = True) -> str:
    return service.preview(
        tenant_id=TENANT, connection_id=CONN, message=message, takes_orders=takes_orders
    )


def test_off_by_default_and_saved_with_who_and_when() -> None:
    service, _ = _service()
    assert service.get(tenant_id=TENANT, connection_id=CONN) == ClosedNoticeSettings()

    saved = _save(service, message="  Volvemos {apertura}  ", takes_orders=False)

    assert saved == ClosedNoticeSettings(True, "Volvemos {apertura}", False, CLOSED_AT, USER)
    assert service.get(tenant_id=TENANT, connection_id=CONN) == saved


@pytest.mark.parametrize("text", [None, "", "   ", DEFAULT_NOTICE, DEFAULT_NOTICE_NO_ORDERS])
def test_the_default_text_is_not_stored(text: str | None) -> None:
    service, _ = _service()
    assert _save(service, message=text).message is None


@pytest.mark.parametrize(
    ("changes", "error"),
    [
        ({"message": "x" * (MAX_NOTICE_CHARS + 1)}, NoticeTooLong),
        ({"message": "Abrimos {hora}"}, NoticeUnknownPlaceholder),
        ({"message": "Abrimos {apertura"}, NoticeUnknownPlaceholder),
        ({"message": "Abrimos {{apertura}}"}, NoticeUnknownPlaceholder),
    ],
)
def test_a_bad_text_is_refused_and_nothing_saved(
    changes: dict[str, Any], error: type[Exception]
) -> None:
    service, _ = _service()
    with pytest.raises(error):
        _save(service, **changes)
    assert service.get(tenant_id=TENANT, connection_id=CONN) == ClosedNoticeSettings()


ALWAYS = tuple(Shift(day, time(0), time(0)) for day in range(1, 8))


@pytest.mark.parametrize(
    ("clock", "error"),
    [
        (BusinessClock((), "America/Caracas", "VE"), NoticeNeedsHours),
        (BusinessClock(BIANKI, "", "VE"), NoticeNeedsZone),
        (BusinessClock(ALWAYS, "America/Caracas", "VE"), NoticeNeverCloses),
    ],
)
def test_turning_it_on_needs_hours_that_close(clock: BusinessClock, error: type[Exception]) -> None:
    service, _ = _service(clock)
    with pytest.raises(error):
        _save(service)
    assert _save(service, enabled=False).enabled is False


def test_a_number_without_a_business_is_not_told_to_save_its_hours() -> None:
    service, store = _service()
    store.add_number(tenant_id=TENANT, connection_id=CONN, has_business=False)
    with pytest.raises(NoticeNeedsBusiness):
        _save(service)
    with pytest.raises(NoticeNeedsBusiness):
        _preview(service, None)
    assert _save(service, enabled=False).enabled is False


def test_another_tenant_does_not_see_the_number() -> None:
    service, _ = _service()
    with pytest.raises(NoticeNumberNotFound):
        service.get(tenant_id=uuid4(), connection_id=CONN)


async def test_the_preview_is_what_the_customer_gets() -> None:
    for message, takes in ((None, True), (None, False), ("Volvemos {apertura}.", True)):
        chat = Chat(message=message, takes_orders=takes)
        await chat.say()
        assert _preview(_service()[0], message, takes) == chat.said[0]


def test_the_preview_while_open_is_tonights_and_uruguay_reads_24_hours() -> None:
    assert "mañana a las 4 p. m." in _preview(_service(now=OPEN_AT)[0], None)
    uruguay = BusinessClock(BIANKI, "America/Montevideo", "UY")
    assert "16:00" in _preview(_service(uruguay)[0], None)
