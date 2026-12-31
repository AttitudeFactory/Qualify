"""View model of «Cuando estás cerrado» (m-25460500): the message a WhatsApp customer reads
when they write outside the business's hours.

Copy rules: Qualify never «answers by itself» here — it says what the owner wrote, once per
closing, and the chat waits in «Por responder» for a person.

Pure: no Reflex, no database; `test_whatsapp_closed.py` pins it.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final
from uuid import UUID

from qualify_api.whatsapp.closed_hours import (
    MAX_NOTICE_CHARS,
    ClosedNoticeError,
    clean_notice,
    default_notice,
)

from .business_info_vm import VIEW_HOURS, address_for
from .chat_settings_vm import ACCOUNT_PARAM, SETTINGS_CLOSED_ROUTE, SETTINGS_WHATSAPP_ROUTE
from .nav_url import with_query

#: What the service swaps for the next opening («mañana a las 8 a. m.»).
OPENING: Final = "{apertura}"
EXAMPLE_OPENING: Final = "mañana a las 8 a. m."

SUBTITLE: Final = "Lo que lee tu cliente si te escribe por WhatsApp fuera de tu horario."
SWITCH_LABEL: Final = "Avisar que estoy cerrado"
SWITCH_HELP: Final = (
    "Tu cliente lee el mensaje una sola vez por cada cierre. Su chat queda en Por responder, "
    "para que le contestes tú."
)
HOURS_LABEL: Final = "Tu horario"
CHANGE_HOURS_NAME: Final = "tu horario"
ADD_HOURS: Final = "Agregar mi horario"
CHANGE_HOURS: Final = "Cambiar mi horario"
NOT_SENT: Final = "Tus clientes no están recibiendo este mensaje."
NO_BRAND: Final = (
    "Este número no está unido a tu negocio, así que no sabemos tu horario. Escríbenos y lo "
    "arreglamos."
)

ORDERS_TITLE: Final = "¿Te pueden dejar pedidos mientras estás cerrado?"
ORDERS_YES: Final = "Sí, y los confirmo cuando abra"
ORDERS_YES_HELP: Final = "Tus clientes pueden elegir sus productos y dejar el pedido listo."
ORDERS_NO: Final = "No, solo cuando esté abierto"
ORDERS_NO_HELP: Final = (
    "Mientras tanto no ven tus productos ni precios: leen que no estás tomando pedidos y cuándo "
    "abres."
)
ORDERS_IDLE: Final = (
    "Esto funciona solo con el aviso encendido y tu horario guardado. Mientras tanto, tus "
    "clientes pueden hacer pedidos a cualquier hora."
)
ORDERS_OWN_TEXT: Final = "Tu mensaje lo escribiste tú: revisa que diga lo mismo que eliges aquí."

MESSAGE_LABEL: Final = "Tu mensaje"
INSERT_OPENING: Final = "Agregar cuándo abres"
NO_OPENING_HELP: Final = f"Tu mensaje no dice cuándo abres. Toca «{INSERT_OPENING}»."
RESTORE: Final = "Volver al texto sugerido"
PREVIEW_LABEL: Final = "Así lo lee tu cliente"
PREVIEW_NO_HOURS: Final = "Cuando tu horario esté listo, aquí ves el mensaje como le llega."
PREVIEW_INVALID: Final = "Corrige tu mensaje para ver cómo queda."
PREVIEW_FAILED: Final = "No pudimos mostrar cómo queda. Tu mensaje sigue aquí."

SAVE: Final = "Guardar"
SAVED_ON: Final = "Listo. Tus clientes leerán este mensaje cuando estés cerrado."
SAVED_OFF: Final = "Guardado. El mensaje está apagado: tus clientes no lo reciben."
SAVE_FAILED: Final = "No pudimos guardar tu mensaje. Revisa tu internet y toca «Guardar» otra vez."
LOAD_FAILED: Final = "No pudimos cargar tu mensaje. Toca «Reintentar» en un momento."
NO_SESSION: Final = "No hay ninguna sesión de negocio activa. Vuelve a iniciar sesión."

MENU_TIP: Final = (
    "Revisa los textos de tu menú. Si dicen «haces tu pedido» o «te respondemos en un momento», "
    "cámbialos si no se cumplen cuando estás cerrado."
)
MENU_TIP_ACTION: Final = "Ver mi menú"

UNSAVED: Final = "Tienes cambios sin guardar."
CHANGED_ELSEWHERE: Final = "Alguien cambió estos ajustes. Si guardas, quedará lo que ves aquí."
SHOW_SAVED: Final = "Ver lo guardado"

LEAVE_TITLE: Final = "¿Salir sin guardar?"
LEAVE_TEXT: Final = "Tienes cambios sin guardar en tu mensaje de cuando estás cerrado."
LEAVE_STAY: Final = "Seguir editando"
LEAVE_DISCARD: Final = "Salir sin guardar"
LEAVE_SAVE: Final = "Guardar y salir"

#: Why the message cannot be sent now.
BLOCK_HOURS: Final = "hours"
BLOCK_ALWAYS_OPEN: Final = "always"
BLOCK_ZONE: Final = "zone"
BLOCK_BRAND: Final = "brand"


@dataclass(frozen=True)
class ClosedView:
    """Everything the screen shows for one number, as read."""

    enabled: bool = False
    takes_orders: bool = True
    #: What the box shows: the owner's text or the suggested one.
    text: str = ""
    hours: str = ""
    #: «mañana a las 8 a. m.», from the same rule the customer's message uses.
    opening: str = ""
    preview: str = ""
    #: `BLOCK_*` or "", and its Spanish sentence.
    blocker: str = ""
    blocker_text: str = ""
    has_menu: bool = False


def text_problem(text: str) -> str:
    """The service's refusal of this text, or ""."""
    try:
        clean_notice(text)
    except ClosedNoticeError as exc:
        return exc.message
    return ""


def is_own_text(text: str) -> bool:
    """Whether the owner wrote it: neither blank nor one of the two suggested texts."""
    try:
        return clean_notice(text) is not None
    except ClosedNoticeError:
        return True


def as_saved(enabled: bool, takes_orders: bool, text: str) -> tuple[bool, bool, str]:
    """The draft as the service would give it back, to compare it with what is saved."""
    return enabled, takes_orders, text.strip() if is_own_text(text) else suggested(takes_orders)


def suggested(takes_orders: bool) -> str:
    return default_notice(takes_orders=takes_orders)


def text_after_orders(text: str, takes_orders: bool) -> str:
    """The box after the orders choice changes: a suggested text follows it, the owner's
    own stays."""
    return text if is_own_text(text) else suggested(takes_orders)


def with_opening(text: str, position: int) -> str:
    """`{apertura}` at the cursor (the end when unknown), one space from its neighbours."""
    if not 0 <= position <= len(text):
        position = len(text)
    before, after = text[:position], text[position:]
    left = " " if before and not before[-1].isspace() else ""
    right = " " if after and after[0].isalnum() else ""
    return f"{before}{left}{OPENING}{right}{after}"


def counter(text: str) -> str:
    return f"{len(text.strip())}/{MAX_NOTICE_CHARS}"


def message_help(opening: str) -> str:
    return f"Donde dice {OPENING}, tu cliente lee cuándo abres: «{opening or EXAMPLE_OPENING}»."


def closed_href(connection_id: str) -> str:
    return with_query(SETTINGS_CLOSED_ROUTE, **{ACCOUNT_PARAM: connection_id})


def hours_href(connection_id: str) -> str:
    """The hours of «Datos de tu negocio», which come back here once saved."""
    return address_for(VIEW_HOURS, return_to=closed_href(connection_id))


def menu_href(connection_id: str) -> str:
    return with_query(SETTINGS_WHATSAPP_ROUTE, **{ACCOUNT_PARAM: connection_id})


def app_path(href: object) -> str:
    """A link of the app the owner tapped, or ""."""
    path = href if isinstance(href, str) else ""
    local = path.startswith("/") and not path.startswith("//") and "\\" not in path
    return path if local else ""


def parse_connection(value: str) -> UUID | None:
    try:
        return UUID(value)
    except ValueError:
        return None
