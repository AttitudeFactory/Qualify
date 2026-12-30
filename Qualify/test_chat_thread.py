"""m-25027371 (BU-A5): one chat thread for WhatsApp and Instagram — the shared view model,
the one rule set in `assets/qualify-inbox.css`, and both pages drawing the same pieces."""

from __future__ import annotations

import re
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from uuid import UUID
from zoneinfo import ZoneInfo

import pytest
from qualify_api.whatsapp.chats import WindowView

from . import chat_thread, conversations_page, whatsapp_tab_chats
from .chat_thread_vm import (
    BUBBLE_LINK_HIGH_CONTRAST,
    CLOSE_LABEL,
    MORE_ACTIONS_LABEL,
    REOPEN_LABEL,
    SETTINGS_LABEL,
    clock_12h,
    day_label,
    mark_days,
    order_strip_label,
    show_assign,
    thread_style,
    window_line,
)
from .test_whatsapp_chats_payments import gw  # noqa: F401 — the fake gateway fixture
from .whatsapp_chats_state import WhatsAppChatsState
from .whatsapp_chats_vm import (
    WINDOW_CLOSED_LINE,
    AgentVM,
    OrderCardVM,
    UnsentItem,
    build_conversation,
)

_CSS = Path(__file__).resolve().parent.parent / "assets" / "qualify-inbox.css"
ZONE = ZoneInfo("America/Bogota")
# 2026-11-14 12:00 in Bogotá
NOW = datetime(2026, 11, 14, 17, 0, tzinfo=UTC)


# --- «⋯»: «Asignar» only with a team ------------------------------------------------------


@pytest.mark.parametrize(("people", "shown"), [(0, False), (1, False), (2, True), (5, True)])
def test_assign_shows_only_when_more_than_one_person_has_access(people: int, shown: bool) -> None:
    assert show_assign(people) is shown


def test_the_state_counts_the_people_with_access() -> None:
    state = WhatsAppChatsState()
    state.agents = [AgentVM(user_id="u1", name="Ana", initials="A")]
    assert state.show_assign is False
    state.agents = [*state.agents, AgentVM(user_id="u2", name="Luis", initials="L")]
    assert state.show_assign is True


def test_the_menu_keeps_todays_words() -> None:
    """m-25026457 chose «Cerrar» / «Reabrir»; the ticket's «Cerrar chat» is not applied.
    Both menus draw them, and «Ajustes de este canal»."""
    assert (CLOSE_LABEL, REOPEN_LABEL) == ("Cerrar", "Reabrir")
    for menu in (whatsapp_tab_chats._more_menu(), conversations_page._more_menu()):
        rendered = str(menu)
        assert '"Cerrar"' in rendered and '"Reabrir"' in rendered
        assert "Cerrar chat" not in rendered
        assert SETTINGS_LABEL in rendered


def test_channel_settings_go_to_ajustes_de_chats() -> None:
    """m-25017861 (D1): «⋯» › «Ajustes de este canal» opens «Ajustes de chats» — on
    WhatsApp «Tu menú de bienvenida», on Instagram the hub with that account's
    «Preguntas iniciales» open (the page appends the account id)."""
    from .chat_settings_vm import instagram_settings_href
    from .chat_thread_vm import INSTAGRAM_SETTINGS_PREFIX, WHATSAPP_SETTINGS_HREF

    assert WHATSAPP_SETTINGS_HREF == "/chats/ajustes/whatsapp"
    assert INSTAGRAM_SETTINGS_PREFIX == "/chats/ajustes/instagram?cuenta="
    account = "00000000-0000-4000-8000-0000000000aa"
    assert instagram_settings_href(account) == INSTAGRAM_SETTINGS_PREFIX + account
    page = (Path(__file__).parent / "conversations_page.py").read_text(encoding="utf-8")
    assert 'rx.redirect(f"{INSTAGRAM_SETTINGS_PREFIX}{S.selected_connection_id}")' in page
    chats = (Path(__file__).parent / "whatsapp_tab_chats.py").read_text(encoding="utf-8")
    assert "rx.redirect(WHATSAPP_SETTINGS_HREF)" in chats


# --- the open chat's 12 h clock (m-25131413) -------------------------------------------------


@pytest.mark.parametrize(
    ("hour", "minute", "said"),
    [
        (12, 5, "12:05\u00a0p.\u00a0m."),  # noon
        (0, 5, "12:05\u00a0a.\u00a0m."),  # midnight
        (17, 47, "5:47\u00a0p.\u00a0m."),
        (9, 3, "9:03\u00a0a.\u00a0m."),  # one-digit hour, no leading zero; minutes keep theirs
        (11, 59, "11:59\u00a0a.\u00a0m."),
        (13, 0, "1:00\u00a0p.\u00a0m."),
        (23, 59, "11:59\u00a0p.\u00a0m."),
    ],
)
def test_clock_12h_says_the_time_as_the_owner_does(hour: int, minute: int, said: str) -> None:
    clock = clock_12h(datetime(2026, 11, 14, hour, minute))
    assert clock == said
    # one unbreakable piece: U+00A0 at both joints, never a plain space
    assert " " not in clock and clock.count(" ") == 2


def test_bubbles_say_the_12h_clock_in_the_business_zone() -> None:
    from .whatsapp_chats_vm import bubble_clock, message_time

    # 17:05 UTC is 12:05 noon in Bogotá; 05:05 UTC is 12:05 midnight there.
    assert bubble_clock(datetime(2026, 11, 14, 17, 5, tzinfo=UTC), ZONE) == "12:05\u00a0p.\u00a0m."
    assert bubble_clock(datetime(2026, 11, 14, 5, 5, tzinfo=UTC), ZONE) == "12:05\u00a0a.\u00a0m."
    assert message_time(NOW - timedelta(days=1), NOW, ZONE) == "ayer 12:00\u00a0p.\u00a0m."


# --- the header's window line ---------------------------------------------------------------


def test_window_line_says_until_when_today() -> None:
    text, tone = window_line(True, NOW + timedelta(hours=5), NOW, ZONE)
    assert (text, tone) == ("Puedes escribirle hasta las 5:00\u00a0p.\u00a0m.", "ok")


def test_window_line_says_tomorrow_when_it_closes_another_day() -> None:
    text, tone = window_line(True, NOW + timedelta(hours=20), NOW, ZONE)
    assert text == "Puedes escribirle hasta mañana a las 8:00\u00a0a.\u00a0m." and tone == "ok"


def test_window_line_uses_the_rows_words_under_an_hour() -> None:
    assert window_line(True, NOW + timedelta(minutes=12, seconds=30), NOW, ZONE) == (
        "Quedan 12 min para responder",
        "warn",
    )


def test_window_line_closed_is_what_the_channel_says() -> None:
    assert window_line(False, None, NOW, ZONE) == ("", "neutral")
    assert window_line(True, NOW - timedelta(minutes=1), NOW, ZONE, closed_text="x") == (
        "x",
        "neutral",
    )


# --- day separators ------------------------------------------------------------------------


def test_day_labels_in_the_tenants_calendar() -> None:
    assert day_label(NOW, ZONE, NOW) == "Hoy"
    assert day_label(NOW - timedelta(days=1), ZONE, NOW) == "Ayer"
    assert day_label(NOW - timedelta(days=9), ZONE, NOW) == "5 nov"
    assert day_label(datetime(2025, 3, 2, 15, tzinfo=UTC), ZONE, NOW) == "2 mar 2025"


@dataclass(frozen=True)
class _Vm:
    n: int
    day: str = ""


def test_mark_days_labels_only_the_first_message_of_each_day() -> None:
    items = [
        (NOW - timedelta(days=1), _Vm(1)),
        (NOW - timedelta(days=1, minutes=-5), _Vm(2)),
        (NOW, _Vm(3)),
    ]
    out = mark_days(items, ZONE, NOW, lambda vm, label: replace(vm, day=label))
    assert [v.day for v in out] == ["Ayer", "", "Hoy"]


@dataclass
class _Msg:
    id: str
    direction: str
    text: str
    posted_at: datetime
    media_kind: str | None = None
    delivery_status: str | None = None
    delivery_error_code: str | None = None
    has_media: bool = False
    external_message_id: str = ""


def test_whatsapp_gets_day_separators_and_clock_only_bubbles() -> None:
    yesterday = NOW - timedelta(days=1)
    vms = build_conversation(
        [
            _Msg("a", "inbound", "Hola", yesterday),
            _Msg("b", "outbound", "Buenas", yesterday + timedelta(minutes=2), None, "read"),
        ],
        [UnsentItem(id="q1", text="¿Algo más?", status="pending", created_at=NOW, error_code=None)],
        now=NOW,
        zone=ZONE,
    )
    assert [v.day_label for v in vms] == ["Ayer", "", "Hoy"]
    assert (
        vms[0].time_label == "12:00\u00a0p.\u00a0m."
        and vms[1].time_label == "12:02\u00a0p.\u00a0m."
    )
    assert vms[1].tick == "read" and vms[2].tick == "queued"


# --- the order strip -----------------------------------------------------------------------


def test_order_strip_label_reads_items_total_and_what_the_channel_adds() -> None:
    assert (
        order_strip_label("1 producto", "$9.000\u00a0COP")
        == "Pedido · 1 producto · $9.000\u00a0COP"
    )
    assert (
        order_strip_label("2 productos", "$20.000\u00a0COP", "Forma de pago: quiere otra")
        == "Pedido · 2 productos · $20.000\u00a0COP · Forma de pago: quiere otra"
    )


_EARLIER = NOW - timedelta(days=2)
_NO_METHOD = {"method_id": None, "method_name": None}


@pytest.mark.parametrize(
    ("status", "kw", "header", "strip"),
    [
        # a pill in the header right above: the strip does not repeat it
        ("review", {}, "Pago por revisar", ""),
        ("awaiting", {}, "Esperando el pago", ""),
        ("on_delivery", {"pay_on_delivery": True}, "Paga al recibir", ""),
        ("received", {"confirmed_at": NOW - timedelta(hours=1)}, "Pago recibido", ""),
        # received on an earlier day: information only, nothing waits behind the fold
        ("received", {"confirmed_at": _EARLIER}, "", ""),
        # no status yet: «Pago recibido» / «No lo encuentro» wait behind the fold and
        # the header has no pill, so the strip says the card's own line
        (None, {"choice": "other", **_NO_METHOD}, "", "Forma de pago: quiere otra"),
        (None, {"choice": "none", **_NO_METHOD}, "", "Forma de pago: no eligió"),
    ],
)
def test_the_strip_names_the_payment_only_when_the_header_does_not(
    status: str | None, kw: dict, header: str, strip: str
) -> None:
    from .test_whatsapp_chats_payments import _status
    from .whatsapp_chats_vm import build_payment, strip_payment_part

    payment = build_payment(_status(status, **kw), now=NOW, zone=ZONE)
    assert payment.label == header
    assert strip_payment_part(payment) == strip
    state = WhatsAppChatsState()
    state.order = OrderCardVM(
        present=True, items_label="2 productos", total_label="$20.000\u00a0COP"
    )
    state.payment = payment
    expected = "Pedido · 2 productos · $20.000\u00a0COP" + (f" · {strip}" if strip else "")
    assert state.order_strip_label == expected


def test_no_payment_no_payment_part() -> None:
    from .whatsapp_chats_vm import EMPTY_PAYMENT, strip_payment_part

    assert strip_payment_part(EMPTY_PAYMENT) == ""


def test_the_order_card_opens_inside_the_strip_unchanged() -> None:
    rendered = str(whatsapp_tab_chats._order_card())
    assert "q-chat-order" in rendered and "order_strip_label" in rendered
    for text in ("Pedido listo", "total_caption", "send_order_ready", "LucideShoppingBag"):
        assert text in rendered, text


# --- the colour: one rule set from the channel's scale ------------------------------------------


def test_the_channel_colour_comes_from_the_platform_scale() -> None:
    assert thread_style("whatsapp")["--q-chat-tint-4"] == "var(--green-a4)"
    assert thread_style("instagram")["--q-chat-tint-4"] == "var(--pink-a4)"
    assert thread_style("instagram")["--q-chat-tint-5"] == "var(--pink-a5)"


def test_no_channel_specific_bubble_rules_remain() -> None:
    css = re.sub(r"/\*.*?\*/", "", _CSS.read_text(), flags=re.S)  # rules, not comments
    assert not re.search(r"purple-9.*pink-9.*orange-9", css, flags=re.S)
    assert ".q-wa-msg--glass" not in css and ".q-wa-card" not in css
    assert "q-conv-card" not in css and "white" not in css.replace("white-space", "")
    assert "rgb(" not in css and "hsl(" not in css


def test_the_business_bubble_is_the_measured_tint() -> None:
    css = _CSS.read_text()
    rule = css[css.index(".q-chat-msg--out .q-bubble--out {") :]
    rule = rule[: rule.index("}")]
    assert "linear-gradient(160deg, var(--q-chat-tint-4), var(--q-chat-tint-3))" in rule
    assert "var(--q-control-fill)" in rule and "inset 0 0 0 1px var(--q-chat-tint-5)" in rule
    assert "color: var(--gray-12)" in rule


def test_the_wash_lives_in_the_header_and_the_ux_proposals_flip_in_one_line() -> None:
    css = _CSS.read_text()
    # m-25027374: the header is two blocks (the top one pins on a phone); both wear it.
    head = css[css.index(".q-chat-head__top,\n.q-chat-head__rest {") :]
    assert "var(--q-chat-tint-3)" in head[: head.index("}")]
    thread = css[css.index(".q-chat-thread {") :]
    thread = thread[: thread.index("}")]
    for var in (
        "--q-chat-scroll-wash: none",
        "--q-chat-out-meta: var(--gray-12)",
        "--q-chat-out-error: var(--tomato-12)",
        "--q-chat-in-meta: var(--gray-11)",
    ):
        assert var in thread, var
    assert BUBBLE_LINK_HIGH_CONTRAST is True


def test_the_phone_fixes_of_m24984052_still_hold() -> None:
    css = _CSS.read_text()
    assert "padding-bottom: max(0.25rem, env(safe-area-inset-bottom))" in css
    # m-25027374: both channels' reply box; its controls are ≥ 44 px by `.q-reply-box`
    assert ".q-chat-thread .q-chat-scroll .rt-Button" in css
    assert ".q-reply-box .rt-BaseButton" in css
    wrap = css[css.index(".q-chat-msg .q-bubble {") :]
    assert "overflow-wrap: anywhere" in wrap[: wrap.index("}")]
    motion = css[css.rindex("@media (prefers-reduced-motion: reduce)") :]
    assert ".q-chat-msg" in motion and "animation: none" in motion


# --- both pages draw the same thread ---------------------------------------------------------


def test_both_chats_use_the_shared_thread() -> None:
    wa = str(whatsapp_tab_chats._conversation())
    ig = str(conversations_page._conversation())
    for page in (wa, ig):
        for piece in ("q-chat-thread", "q-chat-head", "q-chat-scroll", "q-chat-more"):
            assert piece in page, piece
    assert "--green-a4" in wa and "--pink-a4" in ig
    assert "Asignar" in wa and "show_assign" in wa
    assert "Asignar" not in ig  # Instagram chats cannot be assigned
    assert "change_chat_status" in ig  # the compare-and-set close stays
    assert "Tomar el control" in wa


def _with_class(component: object, name: str) -> list:
    found = [component] if name in str(getattr(component, "class_name", "")) else []
    for child in getattr(component, "children", []):
        found += _with_class(child, name)
    return found


@pytest.mark.parametrize("page", [whatsapp_tab_chats, conversations_page])
def test_the_messages_and_the_reply_box_are_one_column(page) -> None:  # noqa: ANN001
    """m-25414414: what lets the messages give up the height the box gains."""
    (talk,) = _with_class(page._conversation(), "q-chat-talk")
    rendered = str(talk)
    assert "q-chat-scroll" in rendered and "q-reply-box" in rendered
    assert "q-chat-order" not in rendered  # the order sits above the column


def test_the_whatsapp_order_card_sits_above_the_column() -> None:
    """m-25414414: the order is outside the column, drawn only once the chat is."""
    (frame,) = _with_class(whatsapp_tab_chats._conversation(), "q-chat-thread")
    (column,) = frame.children
    pieces = [str(child) for child in column.children]
    (order,) = [i for i, piece in enumerate(pieces) if "q-chat-order" in piece]
    (talk,) = [i for i, piece in enumerate(pieces) if "q-chat-talk" in piece]
    assert order < talk
    (cond,) = column.children[order].children
    assert "conv_error" in str(cond.cond) and "conv_ready" in str(cond.cond)
    assert "q-chat-order" in str(cond.children[0])


def _style_rules(css: str) -> list[tuple[str, str]]:
    """Every innermost rule as (selector, body), comments out: a selector is read together
    with the body it governs."""
    bare = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    return [
        (" ".join(sel.split()), body) for sel, body in re.findall(r"([^{};]+)\{([^{}]*)\}", bare)
    ]


def test_the_phone_column_has_a_min_height_and_tool_names_do_not_wrap() -> None:
    css = _CSS.read_text()
    phone = css[css.index("The open chat on a phone (m-25027374)") :]

    def rule(selector: str) -> str:
        body = phone[phone.index(selector + " {") :]
        return body[: body.index("}")]

    # m-25434918: the page's column fills what the panel shows (a MIN height: a tall box
    # scrolls the page, nothing is clipped) and only messages + box stretch in it
    column = rule(".q-panel:has(.q-wa-chats--open .q-chat-thread) > .rx-Stack")
    assert "min-height: calc(100dvh - var(--q-chat-chrome));" in column
    assert "max-height" not in column and " height:" not in column.replace("min-height:", "")
    talk = rule(".q-wa-chats--open .q-chat-thread > .rx-Stack > .q-chat-talk:has(> .q-chat-scroll)")
    assert "flex: 1 1 0;" in talk and "min-height: min-content;" in talk
    # the column's height never depends on the focus: «Enviar» would move on its own tap
    names = ("--q-chat-under", "--q-chat-strip", "--q-chat-chrome")
    rules = _style_rules(phone)
    heights = [(sel, body) for sel, body in rules if any(f"{n}:" in body for n in names)]
    assert len(heights) >= 4  # the zeros, the bar, the strip, the sum
    assert not [sel for sel, _ in heights if ":focus" in sel]
    columns = [sel for sel, body in rules if "min-height:" in body and sel.endswith("> .rx-Stack")]
    assert columns and not [sel for sel in columns if ":focus" in sel]
    tool = css[css.index(".q-reply-tool {") :]
    assert "white-space: nowrap;" in tool[: tool.index("}")]


def test_the_status_mark_has_its_word_and_no_inline_colour() -> None:
    import reflex as rx

    rendered = str(chat_thread.status_mark(rx.Var.create("read"), rx.Var.create("Seen")))
    assert '"aria-label":"Seen"' in rendered or 'ariaLabel:"Seen"' in rendered
    assert 'role:"img"' in rendered and "q-chat-tick" in rendered
    assert "color" not in rendered  # the sheet colours it (measured tokens)
    assert MORE_ACTIONS_LABEL == "Más acciones de este chat"


def test_the_header_window_line_once_closed() -> None:
    """WhatsApp's header says what is left (an approved message, by WhatsApp) — its
    composer callout says it too, until the composer story removes that duplicate;
    Instagram's header line says nothing — its pill and its composer already do."""
    from .conversations_vm import build_thread_row as ig_build
    from .test_conversations_vm import NOW as IG_NOW
    from .test_conversations_vm import ZONE as IG_ZONE
    from .test_conversations_vm import _thread as ig_thread
    from .test_conversations_vm import _view as ig_view
    from .test_whatsapp_chats import _thread as wa_thread
    from .whatsapp_chats_vm import build_thread_row as wa_build

    closed = WindowView(open=False, closes_at=None)
    wa = wa_build(wa_thread(window=closed), now=NOW, zone=ZONE)
    assert (wa.window_line, wa.window_line_tone) == (WINDOW_CLOSED_LINE, "neutral")
    assert WINDOW_CLOSED_LINE.endswith("aprobado por WhatsApp")
    old = ig_thread(inbound=IG_NOW - timedelta(days=2), outbound=None)
    ig = ig_build(ig_view(old), None, now=IG_NOW, zone=IG_ZONE)
    # m-25027374: Instagram's closed window is said in the header (no box below it)
    from .chat_thread_vm import INSTAGRAM_WINDOW_CLOSED_LINE

    assert not ig.window_open and ig.window_line == INSTAGRAM_WINDOW_CLOSED_LINE
    # no message of the person left (m-25018661): no window to state either
    gone = ig_thread(inbound=None, outbound=IG_NOW - timedelta(hours=1))
    assert ig_build(ig_view(gone), None, now=IG_NOW, zone=IG_ZONE).window_line == ""


# --- the business's zone reaches a chat opened by its address ------------------------------


async def test_the_first_chat_reads_the_zone_and_draws_in_it(gw, monkeypatch) -> None:  # noqa: ANN001, F811
    """Seen in the browser (m-25027371): a chat opened from «Por responder» drew the UTC
    clock until the business's zone was known. m-25029799: no number list reads it any
    more — the first conversation read does, before it draws: bubbles, separators, the
    order and the payment lines, and the header's row (`thread_row`) from the chat."""
    from types import SimpleNamespace

    from qualify_api.whatsapp.orders import OrderLine, OrderSummary

    from .test_whatsapp_chats import _message, _thread
    from .test_whatsapp_chats_payments import CONN, THREAD, _status

    noon = datetime(2026, 11, 14, 12, 0, tzinfo=UTC)
    at = datetime(2026, 11, 14, 3, 30, tzinfo=UTC)  # 2026-11-13 22:30 in Bogotá
    reads: list[str] = []

    def zone(_tenant: object) -> str:
        reads.append("zone")
        return "America/Bogota"

    order = OrderSummary(
        lines=(OrderLine(product_id="p", name="Shawarma", qty=1),),
        total=Decimal("25000"),
        currency="COP",
        confirmed_at=at,
    )
    conv = SimpleNamespace(
        summary=_thread(id=UUID(THREAD), contact_name="Laura Gómez"),
        messages=[_message(posted_at=at)],
        has_more=False,
        unsent=[],
        order=order,
        previous_orders=(),
        cart_ids=frozenset(),
        order_ready_sent=False,
    )
    monkeypatch.setattr(WhatsAppChatsState, "_now", lambda self: noon)
    monkeypatch.setattr(gw, "timezone", zone, raising=False)
    owner = AgentVM(user_id=str(UUID(int=7)), name="Ana", initials="A")
    monkeypatch.setattr(gw, "agents", lambda t: [owner], raising=False)
    monkeypatch.setattr(gw, "conversation", lambda t, c, th: conv, raising=False)
    monkeypatch.setattr(
        gw,
        "payment_status",
        lambda t, c, th: _status("received", confirmed_at=at + timedelta(minutes=10)),
        raising=False,
    )
    state = WhatsAppChatsState()
    state._connection_id = CONN
    state.open_thread_id = THREAD
    await state._read_conversation(silent=False)
    assert state.messages[0].time_label == "10:30\u00a0p.\u00a0m."
    assert state.messages[0].day_label == "Ayer"
    assert "10:30\u00a0p.\u00a0m." in state.order.confirmed_label
    assert "10:40\u00a0p.\u00a0m." in state.payment.confirmed_line
    assert state.open_thread.title == "Laura Gómez"  # the header's row came with the chat
    await state._read_conversation(silent=True)  # a refresh
    assert reads == ["zone"]  # read once, not on every refresh


def test_a_chat_drawn_before_its_row_states_no_window() -> None:
    """A chat opened by its address draws its header before its first read brings its
    row: no window line, never a false «Pasaron 24 h»."""
    from .conversations_state import ConversationsState

    wa = WhatsAppChatsState()
    wa.open_thread_id = "not-in-rows"
    assert wa.open_thread.window_line == ""
    ig = ConversationsState()
    ig.open_thread_id = "not-in-rows"
    assert ig.open_thread.window_line == ""


async def test_another_business_in_the_same_session_reads_its_own_zone_and_members(
    gw,  # noqa: ANN001, F811
    monkeypatch,  # noqa: ANN001
) -> None:
    """m-25029799 review (C1): a business switch keeps this state, so the zone and the
    members are re-read for the new business — «Asignar» never lists A's members on a
    chat of B, and B's clock is B's own."""
    from types import SimpleNamespace

    from . import whatsapp_chats_state as state_module
    from .test_whatsapp_chats import _message, _thread
    from .test_whatsapp_chats_payments import CONN, THREAD

    business = {"tenant": UUID(int=1)}
    zones = {UUID(int=1): "America/Bogota", UUID(int=2): "America/Caracas"}
    members = {
        UUID(int=1): [AgentVM(user_id="a", name="Ana (A)", initials="A")],
        UUID(int=2): [AgentVM(user_id="b", name="Beto (B)", initials="B")],
    }
    conv = SimpleNamespace(
        summary=_thread(id=UUID(THREAD)),
        messages=[_message()],
        has_more=False,
        unsent=[],
        order=None,
        previous_orders=(),
        cart_ids=frozenset(),
        order_ready_sent=False,
    )

    async def tenant(self: object) -> UUID:
        return business["tenant"]

    monkeypatch.setattr(WhatsAppChatsState, "_tenant", tenant)
    monkeypatch.setattr(gw, "timezone", lambda t: zones[t], raising=False)
    monkeypatch.setattr(gw, "agents", lambda t: members[t], raising=False)
    monkeypatch.setattr(gw, "conversation", lambda t, c, th: conv, raising=False)
    monkeypatch.setattr(gw, "payment_status", lambda t, c, th: None, raising=False)
    assert state_module.gateway() is gw
    state = WhatsAppChatsState()
    state._connection_id = CONN
    state.open_thread_id = THREAD
    await state._read_conversation(silent=False)
    assert [a.name for a in state.agents] == ["Ana (A)"]
    assert state._zone_name == "America/Bogota"
    business["tenant"] = UUID(int=2)  # the owner switched business in this session
    state.conv_loaded_for = ""
    await state._read_conversation(silent=False)
    assert [a.name for a in state.agents] == ["Beto (B)"]
    assert state._zone_name == "America/Caracas"


async def test_a_business_with_no_members_is_not_read_on_every_refresh(
    gw,  # noqa: ANN001, F811
    monkeypatch,  # noqa: ANN001
) -> None:
    """Re-check of C1: the read is remembered per business, so an empty members list is
    not re-read on every 15 s refresh."""
    from types import SimpleNamespace

    from .test_whatsapp_chats import _message, _thread
    from .test_whatsapp_chats_payments import CONN, THREAD

    reads: list[str] = []

    def zone(_tenant: object) -> str:
        reads.append("zone")
        return "America/Bogota"

    conv = SimpleNamespace(
        summary=_thread(id=UUID(THREAD)),
        messages=[_message()],
        has_more=False,
        unsent=[],
        order=None,
        previous_orders=(),
        cart_ids=frozenset(),
        order_ready_sent=False,
    )
    monkeypatch.setattr(gw, "timezone", zone, raising=False)
    monkeypatch.setattr(gw, "agents", lambda t: [], raising=False)
    monkeypatch.setattr(gw, "conversation", lambda t, c, th: conv, raising=False)
    monkeypatch.setattr(gw, "payment_status", lambda t, c, th: None, raising=False)
    state = WhatsAppChatsState()
    state._connection_id = CONN
    state.open_thread_id = THREAD
    await state._read_conversation(silent=False)
    for _ in range(3):
        await state._read_conversation(silent=True)  # the heartbeat
    assert reads == ["zone"] and state.agents == []


@pytest.mark.parametrize("page", [whatsapp_tab_chats, conversations_page])
def test_the_reply_box_names_who_the_reply_goes_to(page) -> None:  # noqa: ANN001
    """m-25418729: one line with the open thread's title, first in the box, so that what
    appears on focus moves neither the tools nor the row."""
    box = str(page._live_composer())
    at = box.index('"Para "')
    assert "q-reply-to" in box
    assert at < box.index("q-reply-tools") < box.index("q-reply-row")
    assert "open_thread" in box[at : box.index("q-reply-tools")]
    assert 'aria-hidden":"true"' in box or 'ariaHidden:"true"' in box


# --- m-25418630: the short head on a phone, the tools in order, the tap sizes ----------------


def _rules(sheet: Path, start: str) -> str:
    text = sheet.read_text()
    return re.sub(r"/\*.*?\*/", "", text[text.index(start) :], flags=re.S)


def _rule(css: str, selector: str) -> str:
    return css[css.index(selector) :].split("}", 1)[0]


def test_the_phone_menu_offers_what_the_short_head_hides() -> None:
    wa = str(whatsapp_tab_chats._more_menu())
    ig = str(conversations_page._more_menu())
    for menu in (wa, ig):
        assert chat_thread.PHONE_ONLY_CLASS in menu and "q-chat-menu__sub" in menu
    for text in ("Tomar el control", "take_over", "resume_menu"):
        assert text in wa, text
    assert "open_thread" in ig and "handle" in ig
    # the entry comes first and keeps the button's disabled rule
    assert wa.index("take_over") < wa.index("assign_to")
    entry = str(
        whatsapp_tab_chats._mode_menu_item("x", "hand", whatsapp_tab_chats.S.take_over, "takeover")
    )
    assert "acting" in entry and chat_thread.PHONE_ONLY_CLASS in entry


def test_the_phone_only_rows_and_the_actions_never_show_together() -> None:
    css = _rules(_CSS, "/* The «⋯» menu's entries")
    assert "display: none" in _rule(css, ".q-chat-menu .q-chat-phone-only {")
    phone = _rules(_CSS, "The open chat on a phone (m-25027374)")
    hidden = _rule(phone, ".q-wa-chats--open .q-chat-head__sub,")
    assert ".q-chat-head__actions" in hidden and "display: none" in hidden
    top = _rule(phone, ".q-wa-chats--open .q-chat-head__top {\n    position: sticky")
    assert "display: grid" in top and "grid-template-rows: 44px auto" in top
    word = _rule(phone, ".q-wa-chats--open .q-chat-channel-word {")
    assert "clip: rect(0 0 0 0)" in word and "display: none" not in word
    # m-25434918: the column no longer measures the head by hand; it gives what is left
    assert "4.875rem" not in phone and "+ 8rem +" not in phone


def test_the_instagram_tools_keep_the_signed_order() -> None:
    rendered = str(conversations_page._live_composer())
    marks = (
        "conversations_media",
        "toggle_quick_replies",
        "set_templates_menu_open",
        "conversations_file",
        "start_recording",
        "send_heart",
    )
    toolbar = rendered[rendered.index("Herramientas de la respuesta") :]
    found = [toolbar.index(mark) for mark in marks]
    assert found == sorted(found), dict(zip(marks, found, strict=True))


def test_the_heart_is_neutral_like_the_other_tools() -> None:
    rendered = str(conversations_page._heart_button())
    assert "tomato" not in rendered and "red" not in re.findall(r"color:\"(\w+)\"", rendered)


def test_the_chats_small_controls_are_thumb_sized() -> None:
    css = _rules(_CSS, "@media (max-width: 767px), (hover: none)")
    hide = _rule(css, ".q-wa-msg .rt-IconButton.q-conv-hide {")
    assert "width: 44px;" in hide and "height: 44px;" in hide
    # one tap hides the message: the target grows down, never up over its text
    assert "padding: 0 0 14px;" in hide and "margin: -7px -4px -21px -16px" in hide
    chip = str(conversations_page._attachment_chip())
    assert '["minWidth"] : "var(--q-tap)", ["minHeight"] : "var(--q-tap)"' in chip
    media = str(whatsapp_tab_chats._media_block(whatsapp_tab_chats.S.messages[0]))
    assert '["minHeight"] : "var(--q-tap)"' in media


def test_the_closed_drawer_is_neither_focusable_nor_read() -> None:
    sheet = _CSS.with_name("qualify.css")
    css = _rules(sheet, "Mobile drawer")
    closed = _rule(css, "  .q-sidebar {\n")
    assert "visibility: hidden;" in closed and "visibility 0s linear var(--q-dur)" in closed
    opened = _rule(css, "  .q-sidebar.q-mobile-open {")
    assert "visibility: visible;" in opened and "visibility 0s;" in opened


# --- the date stays at the top while scrolling -----------------------------------------------


@pytest.mark.parametrize("page", [whatsapp_tab_chats, conversations_page])
def test_the_day_separator_is_a_child_of_the_threads_column(page) -> None:  # noqa: ANN001
    """A sticky row stays only while its parent is on screen: the separator is a sibling of
    the message's box, never inside it. The message id keys the pair, and the box is its
    last child (the newest one is what plays the entrance)."""
    entry = page._message(page.S.messages[0])
    assert entry.tag == "Fragment" and "message_id" in str(entry.key)
    separator, message = entry.children
    assert "q-chat-day" in str(separator) and "q-chat-msg" not in str(separator)
    assert "q-chat-msg" in str(message) and "q-chat-day" not in str(message)


def test_the_stuck_date_is_solid_and_lets_taps_through() -> None:
    css = _rules(_CSS, "/* Day separators between messages")
    row = _rule(css, ".q-chat-scroll .q-chat-day {")
    for line in ("position: sticky;", "top: 0;", "pointer-events: none;"):
        assert line in row, line
    pill = _rule(css, ".q-conv-day {")
    # a later day covers the earlier one, stuck under it: as wide as any date, and opaque
    assert "min-width:" in pill and "var(--color-panel-solid)" in pill
