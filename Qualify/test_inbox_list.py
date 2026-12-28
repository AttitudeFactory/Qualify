"""m-25017859 (BU-A3): the single chat list under «Por responder» › «Mensajes», offline.

Pins: the adapter (every field and pill of both channels, from `InboxRow`); the chips
and the channel filter (visibility, counts = what they list); paging with the cursor;
the expired notice (dismiss, return when the number grows, per business); opening a
chat (Instagram in this page, WhatsApp on its screen with the way back); the old
addresses.
"""

from __future__ import annotations

import asyncio
import dataclasses
import json
import threading
from datetime import UTC, datetime, timedelta
from types import MappingProxyType
from typing import Any
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

import pytest
from qualify_api.inbox.unified import (
    INBOX_FILTERS,
    InboxCounts,
    InboxCursor,
    InboxPage,
    InboxRow,
)

from . import inbox_list_state as state_module
from .auth_state import business_state_classes
from .chat_row_vm import (
    CHANNEL_INSTAGRAM,
    CHANNEL_WHATSAPP,
    EXPIRED_PILL,
    PAYMENT_REVIEW_PILL,
    ChatRowVM,
)
from .conversations_state import ConversationsState
from .inbox_list_provider import InboxContext
from .inbox_list_state import InboxListState
from .inbox_list_vm import (
    ALL_CHANNELS,
    FILTER_ALL,
    FILTER_AWAITING,
    FILTER_CLOSED,
    FILTER_EXPIRED,
    FILTER_PAYMENT,
    REFRESH_PAGES,
    as_chat_row,
    channel_chips,
    channel_from_params,
    channels_words,
    count_of,
    empty_for,
    filter_chips,
    filter_from_params,
    list_href,
    notice_text,
    remembered_dismissal,
    show_channel_filter,
    show_notice,
)
from .nav_url import conversation_href, inbox_chat_href, thread_param
from .whatsapp_chats_vm import AgentVM

NOW = datetime(2026, 11, 13, 17, 0, tzinfo=UTC)
ZONE = ZoneInfo("America/Bogota")
CONNECTION = UUID("00000000-0000-0000-0000-0000000000c1")


def inbox_row(**overrides: Any) -> InboxRow:
    """An `InboxRow` as `list_inbox` returns it (WhatsApp by default)."""
    values: dict[str, Any] = {
        "thread_id": uuid4(),
        "channel": "whatsapp",
        "connection_id": CONNECTION,
        "status": "open",
        "counterpart_name": "Laura Gómez",
        "counterpart_username": None,
        "counterpart_avatar_url": None,
        "counterpart_phone": "573001234567",
        "last_message_at": NOW - timedelta(minutes=5),
        "last_inbound_at": NOW - timedelta(minutes=5),
        "last_message_text": "¿Tienen domicilio?",
        "last_message_kind": None,
        "last_message_direction": "inbound",
        "awaiting_reply": True,
        "unread": None,
        "window_open": True,
        "window_closes_at": NOW + timedelta(hours=23, minutes=55),
        "automation_paused": False,
        "payment_status": None,
    }
    values.update(overrides)
    return InboxRow(**values)


def ig_row(**overrides: Any) -> InboxRow:
    base: dict[str, Any] = {
        "channel": "dm",
        "counterpart_name": None,
        "counterpart_username": "yesii_roa",
        "counterpart_phone": None,
        "unread": True,
        "automation_paused": None,
    }
    return inbox_row(**{**base, **overrides})


def build(row: InboxRow, agents: dict[str, AgentVM] | None = None) -> ChatRowVM:
    built = as_chat_row(row, now=NOW, zone=ZONE, agents=agents)
    assert built is not None
    return built


def counts(**by_channel: dict[str, int]) -> InboxCounts:
    full = {
        c: MappingProxyType({f: by_channel.get(c, {}).get(f, 0) for f in INBOX_FILTERS})
        for c in ("dm", "whatsapp")
    }
    return InboxCounts(by_channel=MappingProxyType(full))


# --- the adapter: WhatsApp ----------------------------------------------------------------


def test_a_whatsapp_row_in_the_shared_shape() -> None:
    row = build(inbox_row())
    assert (row.channel, row.connection_id) == (CHANNEL_WHATSAPP, str(CONNECTION))
    assert (row.title, row.initials) == ("Laura Gómez", "LG")
    assert row.preview == "¿Tienen domicilio?" and row.preview_icon == ""
    assert row.time_label == "hace 5 min"
    assert row.waiting and not row.closed
    assert row.pill_label == "" and row.agent_initials == ""
    assert row.aria_label == "Laura Gómez, por WhatsApp, por responder"


def test_a_whatsapp_row_without_name_shows_the_number_and_no_initials() -> None:
    row = build(inbox_row(counterpart_name=None))
    assert (row.title, row.initials) == ("+573001234567", "")
    nobody = build(inbox_row(counterpart_name=None, counterpart_phone=None))
    assert nobody.title == "Cliente de WhatsApp"


def test_a_whatsapp_outbound_media_preview() -> None:
    row = build(
        inbox_row(
            last_message_text=None,
            last_message_kind="image",
            last_message_direction="outbound",
            awaiting_reply=False,
        )
    )
    assert (row.preview, row.preview_icon) == ("Tú: Foto", "image")
    assert not row.waiting
    unknown = build(inbox_row(last_message_text="", last_message_kind="reaction"))
    assert unknown.preview == "[foto, audio o archivo]"
    empty = build(inbox_row(last_message_text=None))
    assert empty.preview == "Sin mensajes todavía"


@pytest.mark.parametrize(
    ("overrides", "pill", "tone"),
    [
        ({"payment_status": "review"}, PAYMENT_REVIEW_PILL, "warn"),
        ({"payment_status": "awaiting"}, "Esperando el pago", "neutral"),
        # m-25389784: a receipt with no order, while it waits for a person.
        ({"payment_proof": True}, "Mandó un comprobante", "warn"),
        ({"payment_proof": True, "payment_status": "review"}, PAYMENT_REVIEW_PILL, "warn"),
        ({"payment_proof": True, "awaiting_reply": False}, "", "neutral"),
        ({"payment_proof": True, "status": "closed"}, "", "neutral"),
        # m-25389303: a method with no status (data still to send) adds no list pill.
        ({"payment_status": None}, "", "neutral"),
        (
            {"window_closes_at": NOW + timedelta(minutes=30)},
            "Quedan 30 min para responder",
            "warn",
        ),
        (
            # A payment awaited AND the window closing → the window wins (BU-A2 order).
            {"payment_status": "awaiting", "window_closes_at": NOW + timedelta(minutes=9)},
            "Quedan 9 min para responder",
            "warn",
        ),
        (
            # Answered: no «para responder» countdown on a chat that waits for nobody.
            {"awaiting_reply": False, "window_closes_at": NOW + timedelta(minutes=9)},
            "",
            "neutral",
        ),
    ],
)
def test_the_whatsapp_pills(overrides: dict[str, Any], pill: str, tone: str) -> None:
    row = build(inbox_row(**overrides))
    assert (row.pill_label, row.pill_tone) == (pill, tone)


def test_the_agent_initials_ride_on_the_row() -> None:
    agent = uuid4()
    agents = {str(agent): AgentVM(user_id=str(agent), name="Yesika Roa", initials="YR")}
    row = build(inbox_row(assigned_agent_id=agent), agents)
    assert (row.agent_initials, row.agent_name) == ("YR", "Yesika Roa")
    stranger = build(inbox_row(assigned_agent_id=uuid4()), agents)
    assert (stranger.agent_initials, stranger.agent_name) == ("?", "Otra persona")


def test_a_closed_chat_is_muted_and_says_so() -> None:
    row = build(inbox_row(status="closed", awaiting_reply=False))
    assert row.closed and not row.waiting
    assert row.aria_label == "Laura Gómez, por WhatsApp, cerrado"


# --- the adapter: Instagram -----------------------------------------------------------------


def test_an_instagram_row_in_the_shared_shape() -> None:
    row = build(ig_row(counterpart_avatar_url=" https://cdn/pic.jpg "))
    assert row.channel == CHANNEL_INSTAGRAM
    assert (row.title, row.initials) == ("@yesii_roa", "YR")
    assert row.avatar_url == "https://cdn/pic.jpg"
    assert row.aria_label == "@yesii_roa, por Instagram, por responder"
    named = build(ig_row(counterpart_name="Yesika Roa"))
    assert (named.title, named.initials) == ("Yesika Roa", "YR")
    nobody = build(ig_row(counterpart_username=None))
    assert (nobody.title, nobody.initials) == ("Cliente de Instagram", "")


def test_instagram_media_previews_use_its_own_words() -> None:
    row = build(ig_row(last_message_text=None, last_message_kind="image"))
    assert (row.preview, row.preview_icon) == ("Foto", "image")
    voice = build(ig_row(last_message_text=None, last_message_kind="other"))
    assert voice.preview == "Nota de voz u otro contenido"


def test_an_expired_instagram_chat_says_it_in_words() -> None:
    row = build(
        ig_row(
            awaiting_reply=False,
            window_open=False,
            window_closes_at=None,
            window_expired_unanswered=True,
            window_expired_at=NOW - timedelta(hours=2),
        )
    )
    assert (row.pill_label, row.pill_tone) == (EXPIRED_PILL, "neutral")
    assert EXPIRED_PILL == "Respóndele desde Instagram"  # founder, 2026-11-14
    assert EXPIRED_PILL in row.aria_label and not row.waiting


def test_a_tiktok_row_is_not_drawn() -> None:
    assert as_chat_row(inbox_row(channel="tiktok"), now=NOW, zone=ZONE) is None


# --- chips, counts and the channel filter ---------------------------------------------------


def test_the_chips_and_their_counts() -> None:
    tally = counts(
        dm={"por_responder": 2, "todos": 3, "cerrados": 1, "ventana_vencida": 1},
        whatsapp={"por_responder": 1, "todos": 4, "cerrados": 2},
    )
    chips = filter_chips(tally, FILTER_AWAITING, ALL_CHANNELS)
    assert [(c.key, c.label, c.count, c.pressed) for c in chips] == [
        (FILTER_AWAITING, "Por responder", 3, True),
        (FILTER_ALL, "Abiertos", 7, False),
        (FILTER_CLOSED, "Cerrados", 3, False),
    ]
    on_whatsapp = filter_chips(tally, FILTER_ALL, CHANNEL_WHATSAPP)
    assert [c.count for c in on_whatsapp] == [1, 4, 2]
    assert count_of(tally, FILTER_AWAITING, CHANNEL_INSTAGRAM) == 2


def test_pago_por_revisar_only_with_one_or_more() -> None:
    none = counts(whatsapp={"todos": 2})
    assert FILTER_PAYMENT not in [c.key for c in filter_chips(none, FILTER_AWAITING, "")]
    some = counts(whatsapp={"todos": 2, "pago_por_revisar": 1})
    assert filter_chips(some, FILTER_AWAITING, "")[-1].count == 1
    # While it is the chip on screen it stays, even once it reaches 0 (no dead end).
    assert filter_chips(none, FILTER_PAYMENT, "")[-1].key == FILTER_PAYMENT
    # The expired filter is a chip only while it is on screen (opened from the notice).
    expired = filter_chips(counts(dm={"ventana_vencida": 2}), FILTER_EXPIRED, "")
    assert (expired[-1].label, expired[-1].count, expired[-1].pressed) == (
        "Sin responder a tiempo",
        2,
        True,
    )


def test_the_channel_filter_needs_chats_on_two_channels_and_has_no_tiktok() -> None:
    assert not show_channel_filter(None)
    assert not show_channel_filter(counts(whatsapp={"todos": 3}))
    assert not show_channel_filter(counts(dm={"cerrados": 1}))
    assert show_channel_filter(counts(whatsapp={"todos": 3}, dm={"cerrados": 1}))
    assert [c.label for c in channel_chips("")] == ["Todos", "Instagram", "WhatsApp"]
    assert [c.pressed for c in channel_chips(CHANNEL_WHATSAPP)] == [False, False, True]


def test_a_closed_chat_with_a_payment_to_check_reads_right() -> None:
    """The backend's «Pago por revisar» includes closed chats (as WhatsApp › Chats): the
    chip shows with N ≥ 1 and the closed row is muted, says «cerrado» and keeps the
    payment pill, without the waiting dot."""
    tally = counts(whatsapp={"pago_por_revisar": 1, "cerrados": 1})
    assert filter_chips(tally, FILTER_AWAITING, "")[-1].count == 1
    row = build(inbox_row(status="closed", awaiting_reply=False, payment_status="review"))
    assert row.closed and not row.waiting
    assert (row.pill_label, row.pill_tone) == (PAYMENT_REVIEW_PILL, "warn")
    assert row.aria_label == "Laura Gómez, por WhatsApp, cerrado, Pago por revisar"


# --- addresses ------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("slug", "key"),
    [
        ("por-responder", FILTER_AWAITING),
        ("todos", FILTER_ALL),
        ("cerrados", FILTER_CLOSED),
        ("pago-por-revisar", FILTER_PAYMENT),
        ("sin-responder-a-tiempo", FILTER_EXPIRED),
        # The Instagram-only chips' old links (Inicio's old card, saved addresses).
        ("pendientes", FILTER_AWAITING),
        ("Leidas", FILTER_AWAITING),
        ("abiertas", FILTER_ALL),
        ("todas", FILTER_ALL),
        ("respondidas", FILTER_ALL),
        ("cerradas", FILTER_CLOSED),
    ],
)
def test_filter_slugs(slug: str, key: str) -> None:
    assert filter_from_params({"filtro": slug}) == key


def test_unknown_or_missing_values_keep_what_is_on_screen() -> None:
    assert filter_from_params({}) is None and filter_from_params({"filtro": "xx"}) is None
    assert filter_from_params({"filtro": ["a", "b"]}) is None
    assert channel_from_params({}) is None
    assert channel_from_params({"canal": "whatsapp"}) == CHANNEL_WHATSAPP
    assert channel_from_params({"canal": "tiktok"}) == ALL_CHANNELS


def test_list_href_round_trips() -> None:
    href = list_href(FILTER_CLOSED, CHANNEL_INSTAGRAM)
    assert href == "/responder?tab=mensajes&filtro=cerrados&canal=instagram"
    assert list_href() == "/responder?tab=mensajes&filtro=por-responder"


def test_a_chat_of_either_channel_has_one_address_in_por_responder() -> None:
    """m-25029798: the open chat's address is the list's own view plus `cuenta` + `chat`,
    whatever its channel; only canonical ids travel."""
    thread = str(uuid4())
    view = {"filtro": "todos", "canal": CHANNEL_WHATSAPP}
    href = inbox_chat_href(str(CONNECTION), thread, view=view)
    assert href == (
        f"/responder?tab=mensajes&filtro=todos&canal=whatsapp&cuenta={CONNECTION}&chat={thread}"
    )
    params = dict(p.split("=", 1) for p in href.split("?", 1)[1].split("&"))
    assert thread_param(params, str(CONNECTION)) == thread
    assert inbox_chat_href("x", "<script>") == "/responder?tab=mensajes"
    # WhatsApp's own addresses of a chat now land in «Por responder» too.
    assert conversation_href("whatsapp", str(CONNECTION), thread) == (
        f"/responder?tab=mensajes&cuenta={CONNECTION}&chat={thread}"
    )
    # m-25029799: WhatsApp's own list is gone — no address of a chat leads there.
    assert "/whatsapp" not in conversation_href("whatsapp", str(CONNECTION))


# --- the expired notice ---------------------------------------------------------------------


def test_the_notice_words() -> None:
    assert notice_text(1) == "1 chat de Instagram ya no se puede responder aquí"
    assert notice_text(3) == "3 chats de Instagram ya no se pueden responder aquí"


def test_the_notice_shows_inside_por_responder_until_dismissed_and_again_when_it_grows() -> None:
    def shown(**kw: Any) -> bool:
        base = {"filter_key": FILTER_AWAITING, "channel": "", "expired": 2, "dismissed": 0}
        return show_notice(**{**base, **kw})

    assert shown()
    assert not shown(expired=0)
    assert not shown(filter_key=FILTER_ALL)
    assert not shown(channel=CHANNEL_WHATSAPP) and shown(channel=CHANNEL_INSTAGRAM)
    assert not shown(dismissed=2)  # told once
    assert shown(expired=3, dismissed=2)  # the number grew
    # The memory never stays above the current number: 3 → 1 → 2 is growth again.
    assert remembered_dismissal(3, 1) == 1 and shown(expired=2, dismissed=1)


async def test_the_dismissal_lasts_until_it_grows_and_a_business_switch_forgets_it(
    fake: _Fake,
) -> None:
    """What really happens: the memory is session state of this business. It survives
    the 15 s refreshes; it is forgotten when the number grows; a logout or a business
    switch resets the whole state (`auth_state.business_state_classes`, ADR 43: the
    switch also lands in a new Reflex state), so back in the business it shows once."""
    fake.expired = 2
    state = InboxListState()
    await _drain(InboxListState.load.fn(state))  # type: ignore[attr-defined]
    assert (
        state.notice_visible
        and state.notice_label == "2 chats de Instagram ya no se pueden responder aquí"
    )
    InboxListState.dismiss_notice.fn(state)  # type: ignore[attr-defined]
    assert not state.notice_visible
    await _drain(InboxListState.refresh.fn(state))  # type: ignore[attr-defined]
    assert not state.notice_visible  # same number: not told twice
    fake.expired = 3
    await _drain(InboxListState.refresh.fn(state))  # type: ignore[attr-defined]
    assert state.notice_visible  # it grew
    InboxListState.dismiss_notice.fn(state)  # type: ignore[attr-defined]
    assert InboxListState in business_state_classes()
    state.reset()  # what logout and a business switch do
    await _drain(InboxListState.load.fn(state))  # type: ignore[attr-defined]
    assert state.notice_visible


# --- empty states ---------------------------------------------------------------------------


def test_the_empty_por_responder_names_only_the_connected_channels() -> None:
    both = empty_for(FILTER_AWAITING, [CHANNEL_INSTAGRAM, CHANNEL_WHATSAPP])
    assert (both.title, both.body) == (
        "Ya respondiste a todos",
        "Aquí verás a quien te escriba por WhatsApp o Instagram.",
    )
    only_wa = empty_for(FILTER_AWAITING, [CHANNEL_WHATSAPP])
    assert only_wa.body == "Aquí verás a quien te escriba por WhatsApp."
    assert channels_words([CHANNEL_INSTAGRAM]) == "Instagram"
    assert empty_for(FILTER_CLOSED, []).action == "awaiting"


# --- the state: pages, refresh, opening -----------------------------------------------------


class _Fake:
    """`inbox_list_provider` in memory: `rows` in list order, pages of `size`."""

    def __init__(self, rows: list[InboxRow], size: int = 2) -> None:
        self.rows, self.size, self.reads = rows, size, 0
        self.expired, self.channels_with_chats = 0, ("whatsapp",)
        self.asked: list[tuple[str, str]] = []
        #: m-25029799: the number each page was read for, and the business's numbers.
        self.asked_numbers: list[str] = []
        self.numbers: list[Any] = []
        self.context_reads = 0
        #: Set to hold the NEXT page read until `release` is set (a read in flight).
        self.hold_next = False
        self.entered = threading.Event()
        self.release = threading.Event()

    def page(
        self,
        tenant_id: UUID,
        *,
        filter_key: str,
        channel: str,
        cursor: Any,
        now: Any,
        number: str = "",
    ):
        if self.hold_next:
            self.hold_next = False
            self.entered.set()
            self.release.wait(5)
        self.reads += 1
        self.asked.append((filter_key, channel))
        self.asked_numbers.append(number)
        # m-25029799: one number narrows to that number's chats (as `list_inbox` does).
        mine = [r for r in self.rows if not number or str(r.connection_id) == number]
        start = 0
        if cursor:
            after = InboxCursor.decode(cursor)
            start = next(i for i, r in enumerate(mine) if r.thread_id == after.thread_id) + 1
        rows = [
            dataclasses.replace(r, counterpart_name=f"{filter_key}:{r.counterpart_name}")
            for r in mine
        ]
        chunk = tuple(rows[start : start + self.size])
        more = start + self.size < len(rows)
        return InboxPage(rows=chunk, next_cursor=chunk[-1].cursor if more and chunk else None)

    def counts(self, tenant_id: UUID, *, now: Any) -> InboxCounts:
        n = len(self.rows)
        by = {c: {"por_responder": n, "todos": n} for c in self.channels_with_chats}
        by.setdefault("dm", {})["ventana_vencida"] = self.expired
        tally = counts(**by)
        per: dict[str, dict[str, int]] = {}
        for r in self.rows:
            one = per.setdefault(str(r.connection_id), {"por_responder": 0, "todos": 0})
            one["por_responder"] += 1
            one["todos"] += 1
        return InboxCounts(
            by_channel=tally.by_channel,
            by_connection=per,
            connection_channels={a: "whatsapp" for a in per},
        )

    def context(self, tenant_id: UUID) -> InboxContext:
        self.context_reads += 1
        return InboxContext(
            zone_name="America/Bogota",
            agents=(),
            connected=(CHANNEL_WHATSAPP,),
            numbers=tuple(self.numbers),
        )


@pytest.fixture
def fake(monkeypatch: pytest.MonkeyPatch) -> _Fake:
    rows = [
        inbox_row(last_message_at=NOW - timedelta(minutes=i), counterpart_name=f"C{i}")
        for i in range(5)
    ]
    fake = _Fake(rows)
    monkeypatch.setattr(state_module, "page", fake.page)
    monkeypatch.setattr(state_module, "counts", fake.counts)
    monkeypatch.setattr(state_module, "context", fake.context)

    async def session(self: InboxListState) -> tuple[str, UUID]:
        return "tenant-a", UUID(int=1)

    monkeypatch.setattr(InboxListState, "_session", session)
    from .responder_state import ResponderState

    fake.responder = ResponderState()

    async def get_state(self: Any, cls: Any) -> Any:
        assert cls is ResponderState
        return fake.responder

    monkeypatch.setattr(InboxListState, "get_state", get_state)
    return fake


async def _drain(gen: Any) -> list[Any]:
    out: list[Any] = []
    if hasattr(gen, "__aiter__"):
        async for item in gen:
            out.append(item)
    else:
        result = await gen
        if result is not None:
            out.append(result)
    return out


async def test_ver_mas_pages_without_repeating_or_skipping(fake: _Fake) -> None:
    state = InboxListState()
    state._tenant_key = "tenant-a"
    await _drain(InboxListState.load.fn(state))  # type: ignore[attr-defined]
    assert [r.title for r in state.rows] == ["por_responder:C0", "por_responder:C1"]
    assert state.has_more
    await _drain(InboxListState.load_more.fn(state))  # type: ignore[attr-defined]
    await _drain(InboxListState.load_more.fn(state))  # type: ignore[attr-defined]
    assert [r.title.split(":")[1] for r in state.rows] == ["C0", "C1", "C2", "C3", "C4"]
    assert not state.has_more


async def test_the_heartbeat_rereads_the_pages_on_screen_in_place(fake: _Fake) -> None:
    state = InboxListState()
    state._tenant_key = "tenant-a"
    await _drain(InboxListState.load.fn(state))  # type: ignore[attr-defined]
    await _drain(InboxListState.load_more.fn(state))  # type: ignore[attr-defined]
    fake.rows[1] = dataclasses.replace(fake.rows[1], last_message_text="¿Ya salió?")
    reads = fake.reads
    await _drain(InboxListState.refresh.fn(state))  # type: ignore[attr-defined]
    assert fake.reads - reads == 2  # both pages on screen, one round trip each
    assert len(state.rows) == 4 and state.rows[1].preview == "¿Ya salió?"
    assert state.loaded and state.error == ""


def _two_panes(fake: _Fake, monkeypatch: pytest.MonkeyPatch) -> tuple[Any, Any]:
    """The two chat states the list hands a row to, as `get_state` returns them."""
    from .responder_state import ResponderState
    from .whatsapp_chats_state import WhatsAppChatsState

    conv, wa = ConversationsState(), WhatsAppChatsState()

    async def get_state(self: Any, cls: Any) -> Any:
        return {ConversationsState: conv, WhatsAppChatsState: wa, ResponderState: fake.responder}[
            cls
        ]

    monkeypatch.setattr(InboxListState, "get_state", get_state)
    return conv, wa


async def test_a_whatsapp_row_keeps_the_scroll_and_opens_beside_the_list(
    fake: _Fake, monkeypatch: pytest.MonkeyPatch
) -> None:
    """m-25029798: no navigation to `/whatsapp` — the WhatsApp chat opens in this page's
    pane, the Instagram one gives way; the scroll is the PANEL's (the page's scroll
    container), put back once when the chat closes. One event does it all."""
    state = InboxListState()
    state._tenant_key = "tenant-a"
    await _drain(InboxListState.load.fn(state))  # type: ignore[attr-defined]
    row = state.rows[0]
    conv, wa = _two_panes(fake, monkeypatch)
    conv.open_thread_id = conv._pending_open = str(uuid4())
    events = await InboxListState.open_row.fn(state, row.thread_id, 7, [640, 120])  # type: ignore[attr-defined]
    assert state._scroll == [640, 120] and state.tap_ack == 7
    # In the same update: the other chat gave way and this one is being fetched.
    assert conv.open_thread_id == "" and conv.opening_thread_id == ""
    assert wa.opening_thread_id == row.thread_id and wa._replace_url is True
    assert [e.fn.__qualname__ for e in events] == ["WhatsAppChatsState.open_pending"]
    # A refresh of the list does not spend the scroll; the chat's closing does, once.
    await _drain(InboxListState.load.fn(state))  # type: ignore[attr-defined]
    assert state._scroll == [640, 120]
    restore = InboxListState.restore_scroll.fn(state)  # type: ignore[attr-defined]
    assert "scrollTop = 640" in str(restore) and "scrollTop = 120" in str(restore)
    assert "main.q-panel" in str(restore)
    assert InboxListState.restore_scroll.fn(state) is None  # type: ignore[attr-defined]


async def test_a_tap_on_a_chat_the_list_does_not_hold_is_answered_and_opens_nothing(
    fake: _Fake, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The answer is what takes the browser's mark off, so an ignored tap needs it too."""
    state = InboxListState()
    state._tenant_key = "tenant-a"
    await _drain(InboxListState.load.fn(state))  # type: ignore[attr-defined]
    conv, wa = _two_panes(fake, monkeypatch)
    conv.open_thread_id = still = str(uuid4())
    for unknown in (str(uuid4()), "", None, ["x"]):
        state.tap_ack = 0
        assert await InboxListState.open_row.fn(state, unknown, 9, [5, 5]) is None  # type: ignore[attr-defined]
        assert state.tap_ack == 9 and state._scroll == []
    assert conv.open_thread_id == still  # nothing gave way
    assert wa.opening_thread_id == ""


@pytest.mark.parametrize(
    ("scroll", "kept"),
    [
        ([640.6, 0], [640, 0]),
        ([-5, 12], [0, 12]),
        ([1, 2, "x"], [1, 2]),
        ([float("inf"), 10**30], [10_000_000, 10_000_000]),
        ([float("nan"), 1], []),
        (["640", "1); alert(1)"], []),
        ([True, 1], []),
        ([None, 1], []),
        ([640], []),
        ({"0": 1, "1": 2}, []),
        ("640", []),
        (None, []),
    ],
)
async def test_a_bad_scroll_still_opens_the_chat_and_restores_nothing(
    fake: _Fake, monkeypatch: pytest.MonkeyPatch, scroll: object, kept: list[int]
) -> None:
    state = InboxListState()
    state._tenant_key = "tenant-a"
    await _drain(InboxListState.load.fn(state))  # type: ignore[attr-defined]
    _conv, wa = _two_panes(fake, monkeypatch)
    state._scroll = [9, 9]  # an earlier chat's
    row = state.rows[0]
    await InboxListState.open_row.fn(state, row.thread_id, 1, scroll)  # type: ignore[attr-defined]
    assert state._scroll == kept and wa.opening_thread_id == row.thread_id


@pytest.mark.parametrize("tap", [None, "7", True, -1, 1.5, 10**30, [7]])
async def test_a_tap_number_that_is_not_one_is_never_stored(tap: object) -> None:
    state = InboxListState()
    await InboxListState.open_row.fn(state, "nobody", tap, [0, 0])  # type: ignore[attr-defined]
    assert state.tap_ack == 0


async def test_an_instagram_row_opens_the_thread_pane_of_this_page(
    fake: _Fake, monkeypatch: pytest.MonkeyPatch
) -> None:
    from .conversations_vm import EMPTY_THREAD
    from .test_conversations_provider import _account

    state = InboxListState()
    state._tenant_key = "tenant-a"
    fake.rows[0] = ig_row(last_message_at=NOW)
    await _drain(InboxListState.load.fn(state))  # type: ignore[attr-defined]
    row = state.rows[0]
    conv, wa = _two_panes(fake, monkeypatch)
    conv.accounts = [_account(UUID(row.connection_id))]
    conv.selected_connection_id = row.connection_id
    conv.rows = [dataclasses.replace(EMPTY_THREAD, thread_id=row.thread_id)]
    wa.open_thread_id = wa._pending_thread = str(uuid4())
    events = await InboxListState.open_row.fn(state, row.thread_id, 3, [0, 0])  # type: ignore[attr-defined]
    assert wa.open_thread_id == "" and wa.opening_thread_id == ""  # gives way
    assert conv.open_thread_id == row.thread_id and conv.opening_thread_id == ""
    address, load = events
    assert "replaceState" in str(address)  # the WhatsApp chat's address is replaced
    assert load.fn.__qualname__ == "ConversationsState.load_conversation"


def test_open_from_inbox_switches_account_then_opens() -> None:
    from .conversations_vm import EMPTY_THREAD
    from .test_conversations_provider import OTHER_CONNECTION, _account

    conv = ConversationsState()
    other = str(OTHER_CONNECTION)
    conv.accounts = [_account(OTHER_CONNECTION, label="@otra")]
    thread = str(uuid4())
    # Another account than the selected one: switch, re-read, then open.
    events = ConversationsState.open_from_inbox.fn(conv, other, thread)  # type: ignore[attr-defined]
    assert conv.selected_connection_id == other and conv._pending_open == thread
    assert ConversationsState.load_list in events
    # Once the account's read holds it, the pending open opens it.
    conv.rows = [dataclasses.replace(EMPTY_THREAD, thread_id=thread)]
    opened = ConversationsState.open_pending.fn(conv)  # type: ignore[attr-defined]
    assert conv.open_thread_id == thread and opened
    # An account of another business (not in `accounts`) is refused.
    assert ConversationsState.open_from_inbox.fn(conv, str(uuid4()), thread) is None  # type: ignore[attr-defined]


def test_a_refused_account_still_cancels_the_tap_before_it() -> None:
    from .test_conversations_provider import OTHER_CONNECTION, _account

    conv = ConversationsState()
    conv.accounts = [_account(OTHER_CONNECTION, label="@otra")]
    conv.accounts_loaded = True
    ConversationsState.open_from_inbox.fn(conv, str(OTHER_CONNECTION), str(uuid4()), True)  # type: ignore[attr-defined]
    assert conv._pending_open and conv._replace_url
    assert ConversationsState.open_from_inbox.fn(conv, str(uuid4()), str(uuid4())) is None  # type: ignore[attr-defined]
    assert conv._pending_open == conv._pending_connection == "" and not conv._replace_url


def _inbox_at(wa: Any, query: str) -> None:
    from reflex.istate.data import ReflexURL, RouterData

    wa.router = RouterData(url=ReflexURL(f"http://localhost/responder?{query}"))


def test_back_to_inbox_closes_in_place_and_gives_the_scroll_back() -> None:
    """m-25029798: «‹ Por responder» closes the WhatsApp chat beside the list (no
    navigation): the list's step of the history when it is the one before, else its
    address in place; then the list's scroll."""
    from .whatsapp_chats_state import WhatsAppChatsState

    wa = WhatsAppChatsState()
    _inbox_at(wa, f"tab=mensajes&filtro=todos&canal=whatsapp&cuenta={CONNECTION}&chat={uuid4()}")
    wa.open_thread_id = str(uuid4())
    events = WhatsAppChatsState.back_to_inbox.fn(wa)  # type: ignore[attr-defined]
    text = str(events)
    assert wa.open_thread_id == ""
    assert "history.back()" in text and "qPrevHref" in text
    assert "/responder?tab=mensajes&filtro=todos&canal=whatsapp" in text
    assert "restore_scroll" in text and "redirect" not in text


def test_both_back_buttons_say_por_responder_and_go_to_the_single_list() -> None:
    from .conversations_page import _back_button as instagram_back
    from .whatsapp_tab_chats import _back_button as whatsapp_back

    instagram = str(instagram_back())
    assert '"Por responder"' in instagram and "close_conversation" in instagram
    whatsapp = str(whatsapp_back())
    assert '"Por responder"' in whatsapp and "back_to_inbox" in whatsapp
    assert '"Chats"' not in whatsapp  # m-25029798: the chat opens only in «Por responder»


def test_instagram_close_goes_back_to_the_list_and_its_scroll() -> None:
    conv = ConversationsState()
    conv.open_thread_id = str(uuid4())
    events = ConversationsState.close_conversation.fn(conv)  # type: ignore[attr-defined]
    text = str(events)
    assert conv.open_thread_id == "" and "history.back()" in text and "restore_scroll" in text


# --- the address is the truth (sticky filter / channel) -------------------------------------


def _at(state: InboxListState, query: str) -> None:
    from reflex.istate.data import ReflexURL, RouterData

    state.router = RouterData(url=ReflexURL(f"http://localhost/responder?{query}"))


async def test_enter_without_canal_or_filtro_means_every_channel_and_por_responder(
    fake: _Fake,
) -> None:
    state = InboxListState()
    _at(state, "tab=mensajes&filtro=cerrados&canal=instagram")
    await _drain(InboxListState.enter.fn(state))  # type: ignore[attr-defined]
    assert (state.filter_key, state.channel) == (FILTER_CLOSED, CHANNEL_INSTAGRAM)
    _at(state, "tab=mensajes")  # the sidebar, the tab «Mensajes · N»
    await _drain(InboxListState.enter.fn(state))  # type: ignore[attr-defined]
    assert (state.filter_key, state.channel) == (FILTER_AWAITING, ALL_CHANNELS)


async def test_a_hidden_channel_filter_is_never_the_active_one(fake: _Fake) -> None:
    """A WhatsApp-only business taps the Instagram card («Al día»): the list is every
    channel, not «Ya respondiste a todos» with the channel chips hidden."""
    state = InboxListState()
    _at(state, "tab=mensajes&filtro=por-responder&canal=instagram")
    await _drain(InboxListState.enter.fn(state))  # type: ignore[attr-defined]
    await _drain(InboxListState.load.fn(state))  # type: ignore[attr-defined]
    assert not state.show_channels and state.channel == ALL_CHANNELS
    assert len(state.rows) == 2 and fake.asked[-1] == (FILTER_AWAITING, ALL_CHANNELS)
    # With chats on two channels the requested channel stands.
    fake.channels_with_chats = ("whatsapp", "dm")
    _at(state, "tab=mensajes&filtro=por-responder&canal=instagram")
    await _drain(InboxListState.enter.fn(state))  # type: ignore[attr-defined]
    await _drain(InboxListState.load.fn(state))  # type: ignore[attr-defined]
    assert state.show_channels and state.channel == CHANNEL_INSTAGRAM


# --- races ----------------------------------------------------------------------------------


async def test_a_chip_tapped_while_the_first_load_reads_wins(fake: _Fake) -> None:
    state = InboxListState()
    fake.hold_next = True
    first = asyncio.create_task(_drain(InboxListState.load.fn(state)))  # type: ignore[attr-defined]
    await asyncio.to_thread(fake.entered.wait, 5)
    InboxListState.set_filter.fn(state, FILTER_CLOSED)  # type: ignore[attr-defined]
    await _drain(InboxListState.load.fn(state))  # type: ignore[attr-defined]
    fake.release.set()
    await first
    assert state.filter_key == FILTER_CLOSED and state.loaded
    assert {r.title.split(":")[0] for r in state.rows} == {FILTER_CLOSED}
    assert not state.loading
    assert [c.key for c in state.chips if c.pressed] == [FILTER_CLOSED]


async def test_ver_mas_during_a_refresh_is_never_shrunk(fake: _Fake) -> None:
    state = InboxListState()
    await _drain(InboxListState.load.fn(state))  # type: ignore[attr-defined]
    fake.hold_next = True
    tick = asyncio.create_task(_drain(InboxListState.refresh.fn(state)))  # type: ignore[attr-defined]
    await asyncio.to_thread(fake.entered.wait, 5)
    await _drain(InboxListState.load_more.fn(state))  # type: ignore[attr-defined]
    assert len(state.rows) == 4
    fake.release.set()
    await tick
    assert len(state.rows) == 4 and state._pages == 2 and state.has_more


async def test_a_refresh_asked_while_one_runs_runs_again(fake: _Fake) -> None:
    """The post-reply re-read is never dropped because a heartbeat tick was running."""
    state = InboxListState()
    await _drain(InboxListState.load.fn(state))  # type: ignore[attr-defined]
    fake.hold_next = True
    tick = asyncio.create_task(_drain(InboxListState.refresh.fn(state)))  # type: ignore[attr-defined]
    await asyncio.to_thread(fake.entered.wait, 5)
    assert await _drain(InboxListState.refresh.fn(state)) == []  # type: ignore[attr-defined]
    assert state._refresh_again
    fake.rows[0] = dataclasses.replace(fake.rows[0], last_message_text="Ya respondí")
    fake.release.set()
    await tick
    assert state.rows[0].preview == "Ya respondí"  # the second pass read it
    assert not state._refreshing and not state._refresh_again


async def test_the_cards_take_the_chips_figures_with_no_read_of_their_own(fake: _Fake) -> None:
    """The Instagram and WhatsApp cards and «Mensajes · N» come from the same
    `inbox_counts` as the chips; comments and «Quieren comprar» stay as the sidebar's
    poll left them. No attention statement runs on a tick."""
    from qualify_api.attention import PendingCounts

    fake.responder.apply_counts(PendingCounts(messages=9, buyers=2, comments=1, whatsapp=9))
    fake.channels_with_chats = ("whatsapp", "dm")
    state = InboxListState()
    await _drain(InboxListState.load.fn(state))  # type: ignore[attr-defined]
    cards = {r.key: r.count for r in fake.responder.rows}
    assert cards == {"mensajes": 5, "comprar": 2, "comentarios": 1, "whatsapp": 5}
    assert fake.responder.tabs[0].label == "Mensajes · 10"
    fake.rows = fake.rows[:3]
    events = await _drain(InboxListState.refresh.fn(state))  # type: ignore[attr-defined]
    assert events == []  # no `load_counts` yielded: no second statement
    assert {r.key: r.count for r in fake.responder.rows}["whatsapp"] == 3


async def test_the_heartbeat_re_reads_the_check_only_while_unchecked(
    fake: _Fake, monkeypatch: pytest.MonkeyPatch
) -> None:
    """m-25418623: the screen changes by itself after Instagram's first check."""
    from qualify_api.attention import PendingCounts

    reads: list[str] = []
    answer = ["unchecked"]
    original = fake.context
    monkeypatch.setattr(
        state_module, "context", lambda t: dataclasses.replace(original(t), check="unchecked")
    )
    monkeypatch.setattr(state_module, "check_state", lambda _t: reads.append("x") or answer[0])
    fake.rows = []
    fake.responder.apply_counts(PendingCounts())
    state = InboxListState()
    await _drain(InboxListState.load.fn(state))  # type: ignore[attr-defined]
    assert state.check == "unchecked" and state.unchecked_empty
    assert fake.responder.rows[0].count_label == "Sin revisar"
    await _drain(InboxListState.refresh.fn(state))  # type: ignore[attr-defined]
    assert len(reads) == 1 and state.check == "unchecked"
    answer[0] = "checked"
    await _drain(InboxListState.refresh.fn(state))  # type: ignore[attr-defined]
    assert state.check == "checked" and not state.unchecked_empty
    assert fake.responder.rows[0].count_label == "Al día"
    await _drain(InboxListState.refresh.fn(state))  # type: ignore[attr-defined]
    assert len(reads) == 2


async def test_a_new_entry_does_not_keep_a_stale_unchecked(
    fake: _Fake, monkeypatch: pytest.MonkeyPatch
) -> None:
    original = fake.context
    monkeypatch.setattr(
        state_module, "context", lambda t: dataclasses.replace(original(t), check="unchecked")
    )
    state = InboxListState()
    await _drain(InboxListState.load.fn(state))  # type: ignore[attr-defined]
    assert state.check == "unchecked" and state.context_loaded
    monkeypatch.setattr(state_module, "context", original)
    state._context_fresh = False  # what `enter` does
    await _drain(InboxListState.load.fn(state))  # type: ignore[attr-defined]
    assert state.check == "checked"


@pytest.mark.parametrize("after", ["unchecked", "none"])
async def test_every_new_entry_reads_the_context_again(
    fake: _Fake, monkeypatch: pytest.MonkeyPatch, after: str
) -> None:
    """m-25418623: CHECKED is not kept either (Instagram connected or everything
    disconnected meanwhile); a tap on a filter and the tick read nothing of it."""
    state = InboxListState()
    await _drain(InboxListState.load.fn(state))  # type: ignore[attr-defined]
    assert state.check == "checked" and not state.nothing_connected
    await _drain(InboxListState.refresh.fn(state))  # type: ignore[attr-defined]
    state._clear_list()  # a filter tap
    await _drain(InboxListState.load.fn(state))  # type: ignore[attr-defined]
    assert fake.context_reads == 1
    original = fake.context
    connected = () if after == "none" else original(UUID(int=1)).connected
    monkeypatch.setattr(
        state_module,
        "context",
        lambda t: dataclasses.replace(original(t), check=after, connected=connected),
    )
    state._context_fresh = False  # what `enter` does
    await _drain(InboxListState.load.fn(state))  # type: ignore[attr-defined]
    assert state.check == after and state.nothing_connected == (after == "none")


async def test_a_tick_reads_at_most_two_pages_after_five_ver_mas(
    fake: _Fake, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake.rows = [
        inbox_row(last_message_at=NOW - timedelta(minutes=i), counterpart_name=f"C{i}")
        for i in range(14)
    ]
    state = InboxListState()
    await _drain(InboxListState.load.fn(state))  # type: ignore[attr-defined]
    for _ in range(5):
        await _drain(InboxListState.load_more.fn(state))  # type: ignore[attr-defined]
    assert state._pages == 6 and len(state.rows) == 12
    cursor = state.next_cursor
    reads = fake.reads
    # The first chat is answered (leaves «Por responder»); a chat of page 3 is untouched.
    fake.rows = fake.rows[1:]
    await _drain(InboxListState.refresh.fn(state))  # type: ignore[attr-defined]
    assert fake.reads - reads == REFRESH_PAGES == 2
    titles = [r.title.split(":")[1] for r in state.rows]
    # No duplicate and no gap at the seam: C1…C4 re-read, C5…C11 kept.
    assert titles == [f"C{i}" for i in range(1, 12)]
    assert len(set(titles)) == len(titles) and state.next_cursor == cursor
    # A row beyond the window that went stale still opens (its chat exists).
    _two_panes(fake, monkeypatch)
    assert await InboxListState.open_row.fn(state, state.rows[-1].thread_id) is not None  # type: ignore[attr-defined]


def test_the_sort_key_is_the_lists_order() -> None:
    from .inbox_list_vm import sort_key

    a = UUID(int=2)
    b = UUID(int=1)
    newer = sort_key(NOW, str(b))
    older = sort_key(NOW - timedelta(seconds=1), str(a))
    tie_high, tie_low = sort_key(NOW, str(a)), sort_key(NOW, str(b))
    undated = sort_key(None, str(a))
    assert newer > older > undated  # DESC, NULLS LAST
    assert tie_high > tie_low  # same instant: id DESC
    assert build(inbox_row(thread_id=a, last_message_at=NOW)).sort_key == tie_high


# --- the capped refresh's seam: nothing vanishes, nothing repeats ----------------------------


def _chat(name: str, minutes_ago: float) -> InboxRow:
    return inbox_row(last_message_at=NOW - timedelta(minutes=minutes_ago), counterpart_name=name)


async def _loaded_to(fake: _Fake, rows: int, pages: int) -> InboxListState:
    fake.rows = [_chat(f"C{i}", i) for i in range(rows)]
    state = InboxListState()
    await _drain(InboxListState.load.fn(state))  # type: ignore[attr-defined]
    for _ in range(pages - 1):
        await _drain(InboxListState.load_more.fn(state))  # type: ignore[attr-defined]
    assert state._pages == pages
    return state


def _names(state: InboxListState) -> list[str]:
    return [r.title.split(":")[1] for r in state.rows]


async def _to_the_end(state: InboxListState) -> None:
    while state.has_more:
        await _drain(InboxListState.load_more.fn(state))  # type: ignore[attr-defined]


async def _tick(state: InboxListState) -> None:
    await _drain(InboxListState.refresh.fn(state))  # type: ignore[attr-defined]


def _chip_count(state: InboxListState) -> int:
    return count_of(state_module._Counts(state.counts_by, {}), FILTER_AWAITING)


async def test_a_new_chat_at_the_top_keeps_the_row_pushed_across_the_seam(fake: _Fake) -> None:
    """The reviewer's case: C0…C5 on three pages, a new chat arrives — C3 (pushed out of
    the re-read head) stays; the list equals the chip."""
    state = await _loaded_to(fake, rows=6, pages=3)
    fake.rows.insert(0, _chat("NEW", -1))
    await _tick(state)
    assert _names(state) == ["NEW", "C0", "C1", "C2", "C3", "C4", "C5"]
    await _to_the_end(state)
    assert len(state.rows) == _chip_count(state) == 7


async def test_a_tail_chat_that_jumps_to_the_top_appears_once(fake: _Fake) -> None:
    state = await _loaded_to(fake, rows=6, pages=3)
    c4 = fake.rows.pop(4)
    fake.rows.insert(0, dataclasses.replace(c4, last_message_at=NOW + timedelta(minutes=1)))
    await _tick(state)
    assert _names(state) == ["C4", "C0", "C1", "C2", "C3", "C5"]
    assert len(state.rows) == _chip_count(state) == 6


async def test_several_new_chats_push_several_rows_across_the_seam(fake: _Fake) -> None:
    state = await _loaded_to(fake, rows=6, pages=3)
    for i in range(3):
        fake.rows.insert(0, _chat(f"N{i}", -1 - i))
    await _tick(state)
    assert _names(state) == ["N2", "N1", "N0", "C0", "C1", "C2", "C3", "C4", "C5"]
    assert len(state.rows) == _chip_count(state) == 9


async def test_a_chat_leaving_the_filter_from_the_head_leaves_the_list(fake: _Fake) -> None:
    state = await _loaded_to(fake, rows=6, pages=3)
    fake.rows.pop(1)  # C1 answered: out of «Por responder»
    await _tick(state)
    assert _names(state) == ["C0", "C2", "C3", "C4", "C5"]
    assert len(state.rows) == _chip_count(state) == 5


async def test_ver_mas_after_a_capped_tick_neither_skips_nor_repeats(fake: _Fake) -> None:
    state = await _loaded_to(fake, rows=10, pages=3)
    assert _names(state) == [f"C{i}" for i in range(6)] and state.has_more
    fake.rows.insert(0, _chat("NEW", -1))
    await _tick(state)
    assert _names(state) == ["NEW", *[f"C{i}" for i in range(6)]]
    await _to_the_end(state)
    names = _names(state)
    assert names == ["NEW", *[f"C{i}" for i in range(10)]]
    assert len(set(names)) == len(names) == _chip_count(state) == 11


async def test_a_failed_load_never_leaves_the_list_spinning(
    fake: _Fake, monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom(*args: Any, **kwargs: Any) -> Any:
        raise RuntimeError("bug")

    monkeypatch.setattr(state_module, "page", boom)
    state = InboxListState()
    with pytest.raises(RuntimeError):
        await _drain(InboxListState.load.fn(state))  # type: ignore[attr-defined]
    assert not state.loading and state._loading_for == -1
    monkeypatch.setattr(state_module, "page", fake.page)
    await _drain(InboxListState.load.fn(state))  # type: ignore[attr-defined]
    assert state.loaded and len(state.rows) == 2


# --- Instagram: a chat beyond the account's newest, and its header -------------------------


async def test_an_instagram_chat_not_in_the_loaded_list_opens_by_id(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from .test_conversations_provider import CONNECTION, World, _account
    from .test_conversations_templates_state import _install

    world = _install(monkeypatch, World())
    old = world.inbound()
    conv = ConversationsState()
    conv.accounts = [_account(CONNECTION)]
    conv.selected_connection_id = str(CONNECTION)
    conv.rows = []  # the account's newest did not include it
    events = ConversationsState.open_from_inbox.fn(conv, str(CONNECTION), str(old))  # type: ignore[attr-defined]
    assert events == [ConversationsState.open_by_id]
    out = await _drain(ConversationsState.open_by_id.fn(conv))  # type: ignore[attr-defined]
    assert conv.open_thread_id == str(old) and conv._pending_open == ""
    assert [r.thread_id for r in conv.rows] == [str(old)]
    assert ConversationsState.load_conversation in out


def _tap_before_the_read_lands(
    monkeypatch: pytest.MonkeyPatch, then: Any, *, on_screen: bool = False
) -> tuple[Any, str, str]:
    """One Instagram account with chat A (not in its loaded rows: read by id) and chat B
    (in them, open already when `on_screen`). `then(conv, b)` is what the owner does
    while A is being read. Returns the pane, A and B; tap A with `_tap`."""
    from .conversations_vm import EMPTY_THREAD
    from .test_conversations_provider import CONNECTION, World, _account
    from .test_conversations_templates_state import _install

    world = _install(monkeypatch, World())
    a, b = str(world.inbound()), str(uuid4())
    conv = ConversationsState()
    conv.accounts = [_account(CONNECTION)]
    conv.selected_connection_id = str(CONNECTION)
    conv.rows = [dataclasses.replace(EMPTY_THREAD, thread_id=b)]
    _inbox_at(conv, "tab=mensajes&filtro=todos")
    if on_screen:
        _tap(conv, b)
        _inbox_at(conv, f"tab=mensajes&filtro=todos&cuenta={CONNECTION}&chat={b}")
    read = world.gateway.thread_listing

    def listing(*args: Any) -> Any:
        then(conv, b)
        return read(*args)

    monkeypatch.setattr(world.gateway, "thread_listing", listing, raising=False)
    return conv, a, b


def _tap(conv: Any, thread: str) -> Any:
    return ConversationsState.open_from_inbox.fn(conv, conv.selected_connection_id, thread)  # type: ignore[attr-defined]


@pytest.mark.parametrize("on_screen", [False, True])
@pytest.mark.parametrize("by", ["open_from_inbox", "open_conversation"])
async def test_the_last_of_two_instagram_taps_wins_over_a_late_read(
    monkeypatch: pytest.MonkeyPatch, by: str, on_screen: bool
) -> None:
    """A is read by id; B, tapped meanwhile, opens at once (or is on screen already):
    A's read lands later and opens nothing."""

    def tap_b(conv: Any, b: str) -> None:
        if by == "open_from_inbox":
            _tap(conv, b)
        else:
            ConversationsState.open_conversation.fn(conv, b)  # type: ignore[attr-defined]
        assert conv.open_thread_id == b

    conv, a, b = _tap_before_the_read_lands(monkeypatch, tap_b, on_screen=on_screen)
    assert _tap(conv, a) == [ConversationsState.open_by_id]
    assert await _drain(ConversationsState.open_by_id.fn(conv)) == []  # type: ignore[attr-defined]
    assert conv.open_thread_id == b and conv.opening_thread_id == ""


@pytest.mark.parametrize("on_screen", [False, True])
async def test_back_cancels_an_instagram_chat_still_being_fetched(
    monkeypatch: pytest.MonkeyPatch, on_screen: bool
) -> None:
    def back(conv: Any, b: str) -> None:
        query = "tab=mensajes&filtro=todos" if on_screen else "tab=mensajes&filtro=cerrados"
        _inbox_at(conv, query)
        conv.follow_address(conv.router.url.query_parameters)  # the entry at that address
        ConversationsState.enter_page.fn(conv)  # type: ignore[attr-defined]
        assert conv.opening_thread_id == ""
        ConversationsState.restore_address.fn(conv)  # type: ignore[attr-defined]

    conv, a, _b = _tap_before_the_read_lands(monkeypatch, back, on_screen=on_screen)
    _tap(conv, a)
    assert await _drain(ConversationsState.open_by_id.fn(conv)) == []  # type: ignore[attr-defined]
    assert conv.open_thread_id == "" and conv.opening_thread_id == ""


@pytest.mark.parametrize("handler", ["enter_page", "restore_address"])
async def test_the_pages_own_entry_never_cancels_a_tap_made_at_its_address(
    monkeypatch: pytest.MonkeyPatch, handler: str
) -> None:
    """The entry's events and its reads (`load_accounts` ends in `restore_address`) can
    land after a tap on the list they belong to: that tap still opens its chat."""

    def entry_lands(conv: Any, b: str) -> None:
        getattr(ConversationsState, handler).fn(conv)

    conv, a, _b = _tap_before_the_read_lands(monkeypatch, entry_lands)
    _tap(conv, a)
    out = await _drain(ConversationsState.open_by_id.fn(conv))  # type: ignore[attr-defined]
    assert conv.open_thread_id == a and ConversationsState.load_conversation in out


async def test_a_chat_opened_by_id_survives_the_accounts_next_read(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import dataclasses as dc

    from .conversations_vm import EMPTY_THREAD
    from .test_conversations_provider import CONNECTION, World, _account
    from .test_conversations_templates_state import _install

    world = _install(monkeypatch, World())
    world.inbound()  # the account's newest read holds another chat only
    conv = ConversationsState()
    conv.accounts = [_account(CONNECTION)]
    conv.selected_connection_id = str(CONNECTION)
    pinned = str(uuid4())
    conv.rows = [dc.replace(EMPTY_THREAD, thread_id=pinned)]
    conv.open_thread_id = conv._pinned_thread = pinned
    await conv._read_list(silent=True)
    assert conv.open_thread_id == pinned and pinned in {r.thread_id for r in conv.rows}


async def test_a_gone_instagram_chat_says_so_and_refreshes_the_list(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from qualify_api.conversations.service import ThreadNotFound

    from . import conversations_state as conv_module
    from .test_conversations_provider import CONNECTION, World, _account
    from .test_conversations_templates_state import _install

    world = _install(monkeypatch, World())

    def gone(*args: Any) -> Any:
        raise ThreadNotFound("x")

    monkeypatch.setattr(world.gateway, "thread_listing", gone, raising=False)
    conv = ConversationsState()
    conv.accounts = [_account(CONNECTION)]
    conv.selected_connection_id = str(CONNECTION)
    conv._pending_open = str(uuid4())
    out = await _drain(ConversationsState.open_by_id.fn(conv))  # type: ignore[attr-defined]
    assert conv.banner == conv_module._THREAD_GONE and conv.open_thread_id == ""
    assert InboxListState.refresh in out


def test_the_open_instagram_chat_says_what_its_row_says() -> None:
    """The header pill reads `ThreadView.awaiting_reply` (the rule), like the row."""
    from types import SimpleNamespace

    from .conversations_vm import header_pill

    def view(awaiting: Any, attention: str, window_open: bool = True, status: str = "open"):
        return SimpleNamespace(
            thread=SimpleNamespace(awaiting_reply=awaiting, status=status),
            attention=attention,
            window=SimpleNamespace(is_open=window_open),
        )

    assert header_pill(view(True, "read")) == ("Por responder", "warn")  # read, unanswered
    assert header_pill(view(False, "answered")) == ("Respondida", "ok")
    assert header_pill(view(False, "pending", window_open=False)) == (EXPIRED_PILL, "neutral")
    assert header_pill(view(False, "pending", status="closed")) == ("", "neutral")
    # A read that did not compute the rule keeps the old read-based pill.
    assert header_pill(view(None, "pending")) == ("Pendiente", "warn")


def test_the_chips_are_44_px_pressed_and_wrap() -> None:
    from .inbox_list_page import inbox_list_pane

    rendered = str(inbox_list_pane().render())
    assert "44px" in rendered
    assert "aria-pressed" in rendered or "ariaPressed" in rendered
    assert "wrap" in rendered
    for text in ("Qué chats ver", "De qué red", "Ocultar este aviso", "Ver más"):
        escaped = json.dumps(text)[1:-1].replace("\\", "\\\\")
        assert text in rendered or escaped in rendered, text


def test_no_whatsapp_entry_and_no_chats_badge() -> None:
    """m-25029799: WhatsApp's chats are attended (and counted) only in «Por responder».
    m-25027373: the «WhatsApp» entry is gone with «Tu número»."""
    from .ui.layout import NAV_COUNTERS, NAV_ZONES, sidebar

    assert "WhatsApp" not in NAV_COUNTERS and "Por responder" in NAV_COUNTERS
    atiende = {zone: items for zone, _t, items in NAV_ZONES}["listen"]
    assert [label for label, *_ in atiende] == ["Por responder", "Ajustes de chats"]
    rendered = str(sidebar())
    assert "tab=chats" not in rendered and "filtro=por-responder" not in rendered
    assert "whatsapp_badge" not in rendered


def test_opening_a_waiting_chat_keeps_its_rule_pill() -> None:
    """Reading a chat does not answer it: the header still says «Por responder»."""
    from .conversations_vm import EMPTY_THREAD

    conv = ConversationsState()
    waiting = dataclasses.replace(
        EMPTY_THREAD,
        thread_id="t",
        attention="pending",
        attention_label="Por responder",
        attention_tone="warn",
    )
    legacy = dataclasses.replace(
        waiting, thread_id="u", attention_label="Pendiente", attention_tone="warn"
    )
    conv.rows = [waiting, legacy]
    conv._mark_row_read("t")
    conv._mark_row_read("u")
    assert (conv.rows[0].attention_label, conv.rows[0].attention) == ("Por responder", "read")
    assert conv.rows[1].attention_label == "Leída"  # a read that did not compute the rule


async def test_a_gone_chat_over_another_open_one_is_only_a_toast(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from qualify_api.conversations.service import ThreadNotFound

    from .test_conversations_provider import CONNECTION, World, _account
    from .test_conversations_templates_state import _install

    world = _install(monkeypatch, World())

    def gone(*args: Any) -> Any:
        raise ThreadNotFound("x")

    monkeypatch.setattr(world.gateway, "thread_listing", gone, raising=False)
    conv = ConversationsState()
    conv.accounts = [_account(CONNECTION)]
    conv.selected_connection_id = str(CONNECTION)
    conv.open_thread_id = str(uuid4())  # another chat is on screen
    conv._pending_open = str(uuid4())
    out = await _drain(ConversationsState.open_by_id.fn(conv))  # type: ignore[attr-defined]
    assert conv.banner == ""
    assert any("toast" in str(e).lower() for e in out)


def test_off_mensajes_the_sidebar_poll_refreshes_the_chat_cards_too() -> None:
    import inspect

    from .pending_state import PendingState

    source = inspect.getsource(PendingState._refresh)
    assert "responder.active_tab != TAB_MESSAGES" in source
    assert 'figures["messages"]' in source and 'figures["whatsapp"]' in source


# --- the one-time explanation (founder, 2026-11-14: «Solo dos semanas») --------------------


def _clock(monkeypatch: pytest.MonkeyPatch, instant: datetime) -> None:
    monkeypatch.setattr(InboxListState, "_now", lambda self: instant)


def test_the_explainer_words_and_end_date() -> None:
    from datetime import date

    from .inbox_list_vm import EXPLAINER_ACTION, EXPLAINER_TEXT, EXPLAINER_UNTIL

    assert EXPLAINER_TEXT == (
        'Ahora "Por responder" muestra solo a quien espera que una persona le conteste. '
        "Los chats que ya resolvió tu menú no cuentan."
    )
    assert EXPLAINER_ACTION == "Entendido" and EXPLAINER_UNTIL == date(2026, 11, 28)


async def test_the_explainer_shows_before_the_end_date_and_not_after(
    fake: _Fake, monkeypatch: pytest.MonkeyPatch
) -> None:
    _clock(monkeypatch, datetime(2026, 11, 28, 4, 59, tzinfo=UTC))  # 27 Nov 23:59 Bogotá
    state = InboxListState()
    await _drain(InboxListState.load.fn(state))  # type: ignore[attr-defined]
    assert state.explainer_open
    _clock(monkeypatch, datetime(2026, 11, 28, 5, 0, tzinfo=UTC))  # 28 Nov 00:00 Bogotá
    await _tick(state)
    assert not state.explainer_open


async def test_entendido_hides_it_through_refreshes_without_touching_the_list(
    fake: _Fake, monkeypatch: pytest.MonkeyPatch
) -> None:
    _clock(monkeypatch, datetime(2026, 11, 15, 12, 0, tzinfo=UTC))
    state = InboxListState()
    await _drain(InboxListState.load.fn(state))  # type: ignore[attr-defined]
    before = (list(state.rows), state.next_cursor, state.filter_key, state.channel, state.chips)
    reads = fake.reads
    spec = InboxListState.dismiss_explainer.fn(state)  # type: ignore[attr-defined]
    assert not state.explainer_open
    assert "q-inbox-chips button" in str(spec) and "preventScroll" in str(spec)
    assert fake.reads == reads  # no reload
    assert (state.rows, state.next_cursor, state.filter_key, state.channel, state.chips) == before
    await _tick(state)
    assert not state.explainer_open  # stays hidden


async def test_a_new_session_or_business_shows_it_again_before_the_end_date(
    fake: _Fake, monkeypatch: pytest.MonkeyPatch
) -> None:
    _clock(monkeypatch, datetime(2026, 11, 15, 12, 0, tzinfo=UTC))
    state = InboxListState()
    await _drain(InboxListState.load.fn(state))  # type: ignore[attr-defined]
    InboxListState.dismiss_explainer.fn(state)  # type: ignore[attr-defined]
    assert InboxListState in business_state_classes()
    state.reset()  # logout, or a business switch (ADR 43)
    await _drain(InboxListState.load.fn(state))  # type: ignore[attr-defined]
    assert state.explainer_open
    # Another business arriving in the same state (enter with another tenant) too.
    InboxListState.dismiss_explainer.fn(state)  # type: ignore[attr-defined]
    state._tenant_key = "tenant-a"

    async def other(self: InboxListState) -> tuple[str, UUID]:
        return "tenant-b", UUID(int=2)

    monkeypatch.setattr(InboxListState, "_session", other)
    _at(state, "tab=mensajes")
    await _drain(InboxListState.enter.fn(state))  # type: ignore[attr-defined]
    await _drain(InboxListState.load.fn(state))  # type: ignore[attr-defined]
    assert state.explainer_open


def test_the_explainer_is_the_info_callout_above_the_chips() -> None:
    from .inbox_list_page import inbox_list_pane

    rendered = str(inbox_list_pane())
    assert "explainer_open" in rendered and "dismiss_explainer" in rendered
    assert rendered.index("dismiss_explainer") < rendered.index("q-inbox-chips")
    start = rendered.index("explainer_open")
    block = rendered[start : rendered.index("q-inbox-chips")]
    assert 'role:"status"' in block and '"polite"' in block  # announced politely
    assert '"44px"' in block  # «Entendido» is a thumb target


def test_the_expired_filter_s_words_and_address() -> None:
    from .inbox_list_vm import EMPTY_EXPIRED

    assert empty_for(FILTER_EXPIRED, []).body == EMPTY_EXPIRED
    assert EMPTY_EXPIRED == (
        "Ningún chat de Instagram se quedó sin responder a tiempo en la última semana."
    )
    assert list_href(FILTER_EXPIRED) == "/responder?tab=mensajes&filtro=sin-responder-a-tiempo"
    assert filter_from_params({"filtro": "se-te-pasaron"}) is None  # never deployed
    assert filter_from_params({"filtro": "x<y"}) is None  # unknown: the default stays


async def test_the_explainer_waits_for_chats_the_owner_can_see(
    fake: _Fake, monkeypatch: pytest.MonkeyPatch
) -> None:
    _clock(monkeypatch, datetime(2026, 11, 15, 12, 0, tzinfo=UTC))
    original = fake.context
    nothing = InboxContext(zone_name="America/Bogota", agents=(), connected=())
    monkeypatch.setattr(state_module, "context", lambda tenant_id: nothing)
    fake.rows = []
    fake.channels_with_chats = ()
    state = InboxListState()
    assert not state.explainer_open  # first paint, before any load: no space for it
    await _drain(InboxListState.load.fn(state))  # type: ignore[attr-defined]
    assert state.nothing_connected and not state.explainer_open
    # Connected, but no chat in any filter yet: still nothing to explain.
    monkeypatch.setattr(state_module, "context", original)
    state.reset()
    await _drain(InboxListState.load.fn(state))  # type: ignore[attr-defined]
    assert not state.explainer_open
    # With chats: it paints in the same update as the loaded list and its chips.
    fake.rows = [_chat("C0", 0)]
    fake.channels_with_chats = ("whatsapp",)
    state.reset()
    await _drain(InboxListState.load.fn(state))  # type: ignore[attr-defined]
    assert state.explainer_open and state.counts_loaded and state.loaded


def test_the_chips_paint_with_the_first_loaded_counts() -> None:
    from .inbox_list_page import inbox_list_pane

    rendered = str(inbox_list_pane())
    assert rendered.index("counts_loaded") < rendered.index("q-inbox-chips")


def test_a_whatsapp_customer_without_a_number_never_shows_the_user_id() -> None:
    """m-25418365."""
    row = build(inbox_row(counterpart_name=None, counterpart_phone="CO.13491208655302741918"))
    assert (row.title, row.initials) == ("Cliente de WhatsApp", "")
