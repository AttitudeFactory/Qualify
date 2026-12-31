"""m-25460500: the closed notice against Postgres (0220) — the settings through
`qualify_app`, the rules through `qualify_webhook_worker`, and the once-per-period mark when
two messages arrive at once. Seeds and helpers: `test_whatsapp_menu_atomic_db.py`."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, time, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from packages.api.tests.test_whatsapp_menu_atomic_db import (
    MENU,
    OTHER_TENANT,
    TENANT,
    _awaits_reply,
    _event,
    _outbox,
    _seed,
    _state,
    _thread_id,
    _wa_id,
)
from qualify_shared.db.admin import admin_session
from qualify_shared.db.session import tenant_session
from sqlalchemy import select, text, update
from sqlalchemy.exc import IntegrityError

from qualify_api.business_info import (
    BusinessInfoService,
    PostgresBusinessInfoRepository,
    Shift,
)
from qualify_api.inbox.models import Message
from qualify_api.tenancy.models import Brand, User
from qualify_api.whatsapp.closed_hours import (
    ClosedHoursService,
    ClosedNoticeSettings,
    NoticeNeedsBusiness,
    NoticeNumberNotFound,
    PostgresClosedNoticeStore,
    load_closed_rules,
)
from qualify_api.whatsapp.handler import whatsapp_messages_handler
from qualify_api.whatsapp.models import WhatsAppOutboxItem, WhatsAppPhoneNumber
from qualify_api.whatsapp.repository import PostgresWhatsAppInboxRepository
from qualify_api.whatsapp.resolve import resolve_phone_number

pytestmark = pytest.mark.db

SINCE = datetime(2026, 11, 13, 3, 0, tzinfo=UTC)


def _closed_now() -> list[Shift]:
    """A week that is closed at the real «now» in Caracas, whatever it is: one hour a day,
    twelve hours away."""
    local = datetime.now(UTC) - timedelta(hours=4)
    opens = (local.hour + 12) % 23  # never 23, whose end would be the next day
    return [Shift(day, time(opens), time(opens + 1)) for day in range(1, 8)]


def _service() -> ClosedHoursService:
    return ClosedHoursService(PostgresClosedNoticeStore())


@pytest.fixture
def business() -> dict[str, Any]:
    """A number with a brand, its hours (closed now) and the notice on."""
    seeded = _seed(TENANT)
    with admin_session() as session:
        brand = Brand(tenant_id=TENANT, name=f"closed-{uuid4().hex[:8]}")
        session.add(brand)
        session.flush()
        seeded["brand"] = brand.id
        seeded["user"] = session.scalar(select(User.id).where(User.tenant_id == TENANT).limit(1))
    with tenant_session(TENANT) as session:
        session.execute(
            update(WhatsAppPhoneNumber)
            .where(WhatsAppPhoneNumber.connection_id == seeded["connection"])
            .values(brand_id=seeded["brand"])
        )
        seeded["phone_row"] = session.scalar(
            select(WhatsAppPhoneNumber.id).where(
                WhatsAppPhoneNumber.connection_id == seeded["connection"]
            )
        )
    BusinessInfoService(PostgresBusinessInfoRepository()).save_hours(
        tenant_id=TENANT, brand_id=seeded["brand"], user_id=None, shifts=_closed_now()
    )
    _save(seeded)
    return seeded


def _save(business: dict[str, Any], **changes: Any) -> ClosedNoticeSettings:
    values = {"enabled": True, "message": None, "takes_orders": True, **changes}
    return _service().save(
        tenant_id=TENANT,
        connection_id=business["connection"],
        user_id=business["user"],
        **values,
    )


def _handler(menu: Any = MENU) -> Callable[..., Any]:
    return whatsapp_messages_handler(
        resolve=resolve_phone_number,
        repo=PostgresWhatsAppInboxRepository(),
        menu_loader=lambda row: menu,
        closed_loader=load_closed_rules,
    )


def _notices(thread_id: UUID) -> int:
    with tenant_session(TENANT) as session:
        return session.execute(
            text(
                "SELECT count(*) FROM whatsapp_outbox "
                "WHERE thread_id = :t AND closed_since IS NOT NULL"
            ),
            {"t": thread_id},
        ).scalar_one()


# --- Settings and rules --------------------------------------------------------------------


def test_the_settings_are_read_back_and_reach_the_worker(business) -> None:
    saved = _save(business, message="Volvemos {apertura}", takes_orders=False)
    got = _service().get(tenant_id=TENANT, connection_id=business["connection"])
    assert got == saved and got.updated_by == business["user"]

    rules = load_closed_rules(business["phone_row"])
    assert rules is not None
    assert (rules.settings.message, rules.settings.takes_orders) == ("Volvemos {apertura}", False)
    assert (rules.clock.timezone, rules.clock.country) == ("America/Caracas", "VE")
    assert len(rules.clock.shifts) == 7
    assert rules.closure(sent_at=None, now=datetime.now(UTC)) is not None

    _save(business, enabled=False)
    assert load_closed_rules(business["phone_row"]) is None


def test_another_business_cannot_read_or_save_it(business) -> None:
    _seed(OTHER_TENANT)
    keys = {"tenant_id": OTHER_TENANT, "connection_id": business["connection"]}
    with pytest.raises(NoticeNumberNotFound):
        _service().get(**keys)
    assert not PostgresClosedNoticeStore().save(**keys, settings=ClosedNoticeSettings(False))
    assert _service().get(tenant_id=TENANT, connection_id=business["connection"]).enabled


def test_a_number_without_a_business_says_so(business) -> None:
    with tenant_session(TENANT) as session:
        session.execute(
            update(WhatsAppPhoneNumber)
            .where(WhatsAppPhoneNumber.connection_id == business["connection"])
            .values(brand_id=None)
        )
    with pytest.raises(NoticeNeedsBusiness):
        _save(business)


@pytest.mark.parametrize("bad", ["", "   ", "x" * 501])
def test_the_database_refuses_a_bad_text(business, bad: str) -> None:
    with pytest.raises(IntegrityError), tenant_session(TENANT) as session:
        session.execute(
            update(WhatsAppPhoneNumber)
            .where(WhatsAppPhoneNumber.connection_id == business["connection"])
            .values(closed_notice_text=bad)
        )


# --- Once per period -----------------------------------------------------------------------


async def test_the_notice_goes_first_and_once(business) -> None:
    wa_id = _wa_id()
    handle = _handler()
    for body in ("Hola", "horario", "Hola"):
        await handle(_event(business, wa_id, body))

    thread_id = _thread_id(business, wa_id)
    sent = _outbox(business, thread_id)
    assert "Ahora estamos cerrados" in sent[0]["text"]["body"]
    assert len(sent) > 1 and _notices(thread_id) == 1


async def test_first_messages_at_once_get_one_notice(business) -> None:
    wa_id = _wa_id()
    handle = _handler()
    done = await asyncio.gather(*(handle(_event(business, wa_id, f"m{i}")) for i in range(4)))
    assert {d.status for d in done} == {"processed"}
    assert _notices(_thread_id(business, wa_id)) == 1


async def test_the_index_holds_without_the_lock(business) -> None:
    """Straight at the repository, with no conversation lock taken."""
    wa_id = _wa_id()
    await _handler(None)(_event(business, wa_id, "Hola"))
    thread_id = _thread_id(business, wa_id)
    later = datetime.now(UTC) + timedelta(days=1)

    def send(_: int) -> bool:
        return PostgresWhatsAppInboxRepository().enqueue_closed_notice(
            tenant_id=TENANT,
            connection_id=business["connection"],
            thread_id=thread_id,
            payload={"type": "text"},
            closed_since=later,
        )

    with ThreadPoolExecutor(6) as pool:
        assert sorted(pool.map(send, range(6))) == [False] * 5 + [True]


async def test_a_closing_moved_mid_period_sends_no_second_notice(business) -> None:
    wa_id = _wa_id()
    await _handler(None)(_event(business, wa_id, "Hola"))
    thread_id = _thread_id(business, wa_id)
    with tenant_session(TENANT) as session:
        since, created = session.execute(
            text(
                "SELECT closed_since, created_at FROM whatsapp_outbox "
                "WHERE thread_id = :t AND closed_since IS NOT NULL"
            ),
            {"t": thread_id},
        ).one()

    def notice(closed_since: datetime) -> bool:
        return PostgresWhatsAppInboxRepository().enqueue_closed_notice(
            tenant_id=TENANT,
            connection_id=business["connection"],
            thread_id=thread_id,
            payload={"type": "text"},
            closed_since=closed_since,
        )

    assert not notice(since - timedelta(hours=1))  # moved earlier
    assert not notice(created - timedelta(seconds=1))  # moved later, before the notice went
    assert notice(created + timedelta(seconds=1))  # open in between: another period


@pytest.mark.parametrize("how", ["sent", "from_the_phone", "queued"])
async def test_not_when_a_person_wrote_in_the_period(business, how: str) -> None:
    wa_id = _wa_id()
    _save(business, enabled=False)
    await _handler(None)(_event(business, wa_id, "Hola"))
    thread_id = _thread_id(business, wa_id)
    common = {"tenant_id": TENANT, "connection_id": business["connection"], "thread_id": thread_id}
    wamid = f"wamid.{uuid4().hex}"
    with tenant_session(TENANT) as session:
        if how != "queued":
            session.add(
                Message(
                    **common,
                    external_message_id=wamid,
                    direction="outbound",
                    text="Ya te ayudo",
                    posted_at=SINCE + timedelta(hours=1),
                    shape_version="test",
                )
            )
        if how != "from_the_phone":
            session.add(
                WhatsAppOutboxItem(
                    **common,
                    kind="reply",
                    payload={"type": "text"},
                    status="sent" if how == "sent" else "pending",
                    wamid=wamid if how == "sent" else None,
                    created_at=SINCE + timedelta(hours=1),
                )
            )

    def notice(since: datetime) -> bool:
        return PostgresWhatsAppInboxRepository().enqueue_closed_notice(
            **common, payload={"type": "text"}, closed_since=since
        )

    assert notice(SINCE) is False
    assert notice(SINCE + timedelta(days=1)) is True  # the next period
    assert notice(SINCE + timedelta(days=1)) is False


async def test_a_refused_insert_keeps_the_message_and_the_menu(business, monkeypatch) -> None:
    """The savepoint: a failed notice does not abort the message's transaction."""
    from qualify_api.whatsapp import repository

    monkeypatch.setattr(repository, "_ENQUEUE_CLOSED_NOTICE", text("SELECT 1 / 0"))
    wa_id = _wa_id()
    await _handler()(_event(business, wa_id, "Hola"))
    thread_id = _thread_id(business, wa_id)
    assert _outbox(business, thread_id) and _notices(thread_id) == 0


# --- «Por responder» -----------------------------------------------------------------------


async def test_a_chat_with_only_the_notice_still_waits(business) -> None:
    alone, answered = _wa_id(), _wa_id()
    await _handler(None)(_event(business, alone, "Hola"))  # no menu published
    await _handler()(_event(business, answered, "Hola"))

    thread_id = _thread_id(business, alone)
    assert len(_outbox(business, thread_id)) == 1
    assert _state(business, thread_id) is None  # not paused
    assert _awaits_reply(business, thread_id)
    assert not _awaits_reply(business, _thread_id(business, answered))
