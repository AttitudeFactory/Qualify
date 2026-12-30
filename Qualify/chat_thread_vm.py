"""The open chat both channels draw (m-25027371, BU-A5) — pure decisions, no Reflex.

WhatsApp → Chats (`whatsapp_tab_chats.py`) and Conversaciones (`conversations_page.py`)
draw ONE thread: the same header (back to «Por responder», name, channel, until when the
owner can write), the same «⋯» with the actions used seldom, the same bubbles, day
separators and status marks. This module words what both share; `chat_thread.py` draws
it. Each channel's VM still decides what only it knows (the 24 h window's closing time,
its own state words) and hands the result here.

Words fixed elsewhere and kept: «Cerrar» / «Reabrir» and the «Cerrado» tag
(m-25026457), «Quedan {N} min para responder» (`chat_row_vm`, founder 2026-11-13).
«Puedes escribirle hasta las {hora}» (WhatsApp's header since m-24842994) says the hour
in the bubbles' clock: 12 h, «5:47 p. m.» (founder, 2026-11-27, m-25131413; `clock_12h`).
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from datetime import datetime, tzinfo
from typing import Final

from .chat_row_vm import (
    CHANNEL_INSTAGRAM,
    CHANNEL_WHATSAPP,
    channel_label,
    minutes_left,
    reply_soon_pill,
)
from .chat_settings_vm import ACCOUNT_PARAM, SETTINGS_INSTAGRAM_ROUTE
from .ui.tokens import platform_scale
from .whatsapp_vm import TAB_MENU, tab_url

# ======================================================================================
# Words
# ======================================================================================

#: The «⋯» button's accessible name (it has no visible text).
MORE_ACTIONS_LABEL: Final = "Más acciones de este chat"
#: m-25029798: the desk's «✕» of an open chat (the back row hides there; founder-approved
#: 2026-11-27, m-25131413).
CLOSE_CHAT_LABEL: Final = "Volver a Por responder"
#: The menu's group of people the chat can be given to (ticket «Asignar»).
ASSIGN_LABEL: Final = "Asignar"
UNASSIGNED_LABEL: Final = "Sin asignar"
#: m-25026457: the founder chose these words for both channels; the ticket's «Cerrar
#: chat» is NOT applied (reported to the lead).
CLOSE_LABEL: Final = "Cerrar"
REOPEN_LABEL: Final = "Reabrir"
CLOSED_TAG: Final = "Cerrado"
#: Ticket m-25027371 «Texto para el cliente».
SETTINGS_LABEL: Final = "Ajustes de este canal"
#: The order strip's first word (ticket: «Pedido · {N} productos · {total} · …»).
ORDER_STRIP_WORD: Final = "Pedido"
#: The thread with no message yet (both channels already said this).
NO_MESSAGES: Final = "Aún no hay mensajes en esta conversación."
#: m-25027374 (UX review 2026-11-15): Instagram's closed window, in the header's window
#: line (WhatsApp's is `whatsapp_chats_vm.WINDOW_CLOSED_LINE`). Awaiting the founder.
INSTAGRAM_WINDOW_CLOSED_LINE: Final = "Pasaron 24 h: Instagram no deja responder desde aquí"
#: The day separators.
TODAY: Final = "Hoy"
YESTERDAY: Final = "Ayer"
_MONTHS: Final = (
    "ene",
    "feb",
    "mar",
    "abr",
    "may",
    "jun",
    "jul",
    "ago",
    "sep",
    "oct",
    "nov",
    "dic",
)

#: UX PROPOSAL (m-25017860 «D2 medido» (c), awaiting the founder): links inside a bubble
#: in `--accent-12` (`rx.link(high_contrast=True)`) instead of Radix's default
#: `--accent-a11`, which measured under 4.5:1 on the tinted bubble. One line to flip.
BUBBLE_LINK_HIGH_CONTRAST: Final = True

#: Where «Ajustes de este canal» goes: «Ajustes de chats» (m-25017861, D1). On WhatsApp,
#: «Tu menú de bienvenida» — what the owner wants to fix when the menu answered wrong
#: (D1's reason). On Instagram, the hub with that account's «Preguntas iniciales» open
#: (`chat_settings_vm.instagram_settings_href`; the account id is appended by the page).
WHATSAPP_SETTINGS_HREF: Final = tab_url(TAB_MENU)
INSTAGRAM_SETTINGS_PREFIX: Final = f"{SETTINGS_INSTAGRAM_ROUTE}?{ACCOUNT_PARAM}="


# ======================================================================================
# The «⋯» menu
# ======================================================================================


def show_assign(people_with_access: int) -> bool:
    """«Asignar» only when the business has more than one person with access (ticket
    m-25027371; UX §6 1: a one-person shop has nobody to give the chat to)."""
    return people_with_access > 1


# ======================================================================================
# The header's window line
# ======================================================================================


def window_line(
    is_open: bool,
    closes_at: datetime | None,
    now: datetime,
    zone: tzinfo,
    *,
    closed_text: str = "",
) -> tuple[str, str]:
    """(text, tone) of the header line that says until when the owner can write.

    Open with more than an hour left → «Puedes escribirle hasta las 5:47 p. m.» (`ok`),
    or «… hasta mañana a las 1:18 a. m.» when it closes on another day of the tenant's
    calendar — the bubbles' 12 h clock (`clock_12h`), and the clock of Instagram's
    composer line;
    under an hour → the row's own «Quedan 12 min para responder» (`warn`), the same
    count (`chat_row_vm.minutes_left`); closed → `closed_text` (each channel says what
    the owner can still do) with the `neutral` tone, "" for no line."""
    minutes = minutes_left(is_open, closes_at, now)
    if not is_open or closes_at is None or closes_at <= now:
        return closed_text, "neutral"
    if minutes:
        return reply_soon_pill(minutes), "warn"
    local_close = _local(closes_at, zone)
    # The bubbles' clock (12 h, «5:47 p. m.»): one fact, one way of saying the time.
    clock = clock_12h(local_close)
    if local_close.date() == _local(now, zone).date():
        return f"Puedes escribirle hasta las {clock}", "ok"
    return f"Puedes escribirle hasta mañana a las {clock}", "ok"


def _local(value: datetime, zone: tzinfo) -> datetime:
    return value.astimezone(zone) if value.tzinfo is not None else value


#: The 12 h clock's joints are non-breaking spaces (U+00A0), so «5:47 p. m.» never
#: wraps into «5:47 p.» / «m.» on a phone.
NBSP: Final = " "
AM: Final = f"a.{NBSP}m."
PM: Final = f"p.{NBSP}m."


def clock_12h(local: datetime) -> str:
    """The open chat's clock (founder, 2026-11-27, m-25131413): 12 h Spanish, no leading
    zero — «5:47 p. m.», «12:05 p. m.» at noon, «12:05 a. m.» at midnight — in one
    unbreakable piece (`NBSP`). `local` is already in the business's time zone. Used by
    the header, the bubbles and the cards of an open chat (both channels), nothing else
    (the planner's and the reels' 12 h clocks keep their own, breakable, output)."""
    hour = local.hour % 12 or 12
    return f"{hour}:{local.minute:02d}{NBSP}{AM if local.hour < 12 else PM}"


# ======================================================================================
# Day separators
# ======================================================================================


def day_label(value: datetime, zone: tzinfo, now: datetime) -> str:
    """«Hoy» · «Ayer» · «12 oct» (same year) · «12 oct 2025», in the tenant's calendar."""
    local, today = _local(value, zone), _local(now, zone)
    days = (today.date() - local.date()).days
    if days == 0:
        return TODAY
    if days == 1:
        return YESTERDAY
    label = f"{local.day} {_MONTHS[local.month - 1]}"
    if local.year != today.year:
        label += f" {local.year}"
    return label


def mark_days[T](
    items: Sequence[tuple[datetime, T]],
    zone: tzinfo,
    now: datetime,
    with_day: Callable[[T, str], T],
) -> list[T]:
    """Chronological `(instant, vm)` pairs → the vms, the first of each day carrying its
    separator (`with_day(vm, label)`); the rest unchanged."""
    out: list[T] = []
    last = ""
    for instant, vm in items:
        label = day_label(instant, zone, now)
        if label != last:
            vm = with_day(vm, label)
            last = label
        out.append(vm)
    return out


# ======================================================================================
# The order strip (WhatsApp)
# ======================================================================================


def order_strip_label(
    items_label: str, total_label: str, payment_part: str = "", waiting_part: str = ""
) -> str:
    """«Pedido · 3 productos · $45.000 COP» (+ «· Forma de pago: quiere otra») — the
    folded order. `payment_part` is the channel's decision of what the strip must say
    about the payment (WhatsApp: `whatsapp_chats_vm.strip_payment_part`);
    `waiting_part` is what the order waits for («Por confirmar»). Empty parts are left out."""
    parts = [ORDER_STRIP_WORD, items_label, total_label, payment_part, waiting_part]
    return " · ".join(p.strip() for p in parts if p and p.strip())


# ======================================================================================
# The channel's colour (D2 measured, m-25017860)
# ======================================================================================


def thread_style(channel: str) -> dict[str, str]:
    """The CSS custom properties `.q-chat-thread` paints with: the channel's scale from
    `T.PLATFORM_SCALE` (whatsapp green, instagram pink) at the measured alpha steps —
    the business bubble `a4 → a3` with an `a5` ring, the header's wash `a3`. One rule
    set in `assets/qualify-inbox.css` reads them; no channel has its own rules."""
    scale = platform_scale(channel)
    return {
        "--q-chat-tint-2": f"var(--{scale}-a2)",
        "--q-chat-tint-3": f"var(--{scale}-a3)",
        "--q-chat-tint-4": f"var(--{scale}-a4)",
        "--q-chat-tint-5": f"var(--{scale}-a5)",
        "--q-chat-solid": f"var(--{scale}-9)",
        "--q-chat-contrast": f"var(--{scale}-contrast)",
    }


def channel_name(channel: str) -> str:
    """«WhatsApp» / «Instagram» — the header's channel word."""
    return channel_label(channel)


__all__ = [
    "ASSIGN_LABEL",
    "CHANNEL_INSTAGRAM",
    "CHANNEL_WHATSAPP",
    "CLOSED_TAG",
    "CLOSE_LABEL",
    "MORE_ACTIONS_LABEL",
    "NO_MESSAGES",
    "ORDER_STRIP_WORD",
    "REOPEN_LABEL",
    "SETTINGS_LABEL",
    "TODAY",
    "UNASSIGNED_LABEL",
    "WHATSAPP_SETTINGS_HREF",
    "YESTERDAY",
    "channel_name",
    "day_label",
    "mark_days",
    "order_strip_label",
    "show_assign",
    "thread_style",
    "window_line",
]
