"""View-models for the `/whatsapp` screen (WA-12) — the security boundary.

Every Reflex var is serialized to the client, so `WhatsAppState` only ever holds the
frozen dataclasses below — never an ORM row of `social_connections`,
`whatsapp_phone_numbers` or `oauth_credentials`, and never a Graph client. None of them
has a field that could carry a token, a ciphertext or a key id
(`test_whatsapp_vm_has_no_credential_fields` pins it), and every date is PRE-FORMATTED
here, server-side: the frontend never receives a raw `datetime` var.

The Meta enums (`quality_rating`, `messaging_limit_tier`, `name_status`, `status`) are
stored verbatim in `whatsapp_phone_numbers` (WA-05). This module is the one place they
become Spanish copy plus a design-system TONE (`ok`/`warn`/`error`/`info`/`neutral`,
docs/design-system.md §3.2) — never a raw Radix colour. An unknown value is shown as
itself in the `neutral` tone rather than dropped: a renamed Meta enum must surface, not
disappear.

Keep this module free of Reflex, network and database imports so the whitelist and the
mappings can be asserted by plain unit tests (`test_whatsapp_page.py`).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Final

from .chat_settings_vm import (
    CHAT_SETTINGS_ROUTE as CHAT_SETTINGS_ROUTE,
)
from .chat_settings_vm import (
    CHAT_SETTINGS_TITLE as CHAT_SETTINGS_TITLE,
)
from .chat_settings_vm import CLOSED_TITLE as CLOSED_TITLE
from .chat_settings_vm import (
    MENU_TITLE as MENU_TITLE,
)
from .chat_settings_vm import SETTINGS_CLOSED_ROUTE as SETTINGS_CLOSED_ROUTE
from .chat_settings_vm import (
    SETTINGS_PAYMENTS_ROUTE as SETTINGS_PAYMENTS_ROUTE,
)
from .chat_settings_vm import (
    SETTINGS_PROFILE_ROUTE as SETTINGS_PROFILE_ROUTE,
)
from .chat_settings_vm import (
    SETTINGS_QR_ROUTE as SETTINGS_QR_ROUTE,
)
from .chat_settings_vm import (
    SETTINGS_WHATSAPP_ROUTE as SETTINGS_WHATSAPP_ROUTE,
)
from .chat_settings_vm import (
    STARTER_QUESTIONS_LINE as STARTER_QUESTIONS_LINE,
)
from .chat_settings_vm import (
    STARTER_QUESTIONS_TITLE as STARTER_QUESTIONS_TITLE,
)
from .connection_copy import (
    WHATSAPP_ACTION_DISCONNECTED,
    WHATSAPP_RECONNECT_HINT,
    WHATSAPP_SUPPORT_ACTION,
)
from .connection_copy import (
    connection_status_display as connection_status_display,
)
from .connections_vm import whatsapp_label
from .nav_url import INBOX_ROUTE, INBOX_TAB, uuid_param, whatsapp_chats_href, with_query

# --------------------------------------------------------------------------------------
# Tabs (m-24842998 WHATSAPP-7). Since m-25029799 (BU-A11, founder 2026-11-14: «el otro
# módulo solo sería … para configuración») one task is left, with its sub-tabs:
#
#   Tu número › Estado · Perfil · Formas de pago · Códigos QR · Actividad
#
# m-25027373 (BU-A10): «Tu número» left too, so `/whatsapp` draws nothing and leaves the
# menu. Each panel has its own page (`PANEL_PAGES`): Estado is the number's card in «Tus
# redes» (`CONNECTIONS_ROUTE`); Perfil, Códigos QR and Formas de pago are pages of
# «Ajustes de chats». m-25143230: Actividad is drawn in «Resultados › WhatsApp»
# (`ACTIVITY_HOME`), where the owner looks for how the business is doing; its old page
# (`ACTIVITY_ROUTE`) only redirects there (`legacy_activity_target`). Every address of
# `/whatsapp` that is not one of the redirects below lands there
# (`legacy_number_target`).
#
# m-25029799: the «Chats» tab is gone — WhatsApp's chats are attended only in «Por
# responder», beside Instagram's. Every old address of its list (`/whatsapp?tab=chats`,
# with any `filtro`, `cuenta`) redirects there (`legacy_chat_target`).
#
# m-25017861 (BU-A9, decision D1, founder 2026-11-12): the menu («Tu menú de
# bienvenida», decision vi) is a setting, so it left this screen for «Ajustes de chats ›
# WhatsApp» (`SETTINGS_WHATSAPP_ROUTE`); `/whatsapp?tab=respuesta` and `?tab=menu`
# redirect there (`legacy_settings_target`).
#
# m-25017862 (BU-A12, decision D3 of docs/ux-chats-unificados.md, founder 2026-11-12):
# «Promociones» is selling, not a setting, so it left that strip for its own menu entry
# next to «Anuncios». Same panels, own address (`PROMOTIONS_ROUTE`):
#
#   Promociones por WhatsApp › Enviadas · Mensajes aprobados · Clientes que aceptaron
#
# An old address of one of them (`/whatsapp?tab=promociones&sub=aprobados`,
# `/whatsapp?tab=plantillas`) redirects there (`legacy_promotions_target`).
#
# A PANEL is what the body renders (its own `whatsapp_tab_*.py` file, or a function in
# `whatsapp_page.py`). Its key is the old flat tab key, kept so every in-app jump
# (`WhatsAppState.select_tab(TAB_QR)`) and every address already shared or bookmarked
# (`/whatsapp?tab=plantillas`) keeps landing on the same content. A SECTION is a top
# tab; a SUB is the slug of a panel inside its section. The address carries both
# (`?tab=numero&sub=qr`, N5) and `resolve_panel` reads it back.
# --------------------------------------------------------------------------------------

TAB_CONNECTION = "conexion"
TAB_PROFILE = "perfil"
TAB_QR = "qr"
#: m-24955648 «Formas de pago». Registered ONLY in `SUBTABS` below (and drawn by
#: `whatsapp_tab_payments.payments_tab`); its page is «Ajustes de chats › Formas de
#: pago» since m-25027373 (`PANEL_PAGES`).
TAB_PAYMENTS = "pagos"
TAB_ACTIVITY = "actividad"
#: m-25460500: the message outside the business's hours (`whatsapp_tab_closed`).
TAB_CLOSED = "cerrado"
TAB_MENU = "menu"
# WA-18 (QUA-217/218/219): own files `whatsapp_tab_templates.py`, `_contacts.py`, `_campaigns.py`.
TAB_TEMPLATES = "plantillas"
TAB_CONTACTS = "contactos"
TAB_CAMPAIGNS = "campanas"
#: m-25029799: the retired «Chats» tab's key. Only an old address carries it (`?tab=chats`,
#: also `?tab=chats&sub=stickers` of m-24986801); it redirects to «Por responder».
LEGACY_CHATS_TAB: Final = "chats"

SECTION_AUTO_REPLY = "respuesta"
SECTION_PROMOTIONS = "promociones"
SECTION_NUMBER = "numero"

# «Promociones» left `/whatsapp` for `PROMOTIONS_ROUTE` (m-25017862), the menu for
# «Ajustes de chats › WhatsApp» (m-25017861, D1), the chats for «Por responder»
# (m-25029799), «Tu número» for «Tus redes» and «Ajustes de chats» (m-25027373). The
# section key `numero` stays only so its old addresses resolve, and then redirect.
#: The menu entry and page title of the promotions panels (D3's name).
PROMOTIONS_TITLE: Final = "Promociones por WhatsApp"
PROMOTIONS_SUBTITLE: Final = (
    "Envía promociones a los clientes que aceptaron recibirlas y mira cuántos las leyeron."
)
#: m-25027373 (BU-A10) — the pages of «Tu número»'s old panels: their titles are the
#: sub-tab labels they had; the subtitles are NEW TEXT, NOT DECIDED BY THE FOUNDER.
#: m-25131413 (founder, 2026-11-27): Perfil's h1 says the same as its browser tab
#: (`Qualify.py`); the hub row keeps the short name.
PROFILE_TITLE: Final = "Perfil"
PROFILE_PAGE_TITLE: Final = "Perfil de tu WhatsApp"
PROFILE_SUBTITLE: Final = (
    "Lo que tus clientes ven de tu negocio en WhatsApp: tu foto, tu descripción, tu "
    "dirección y tus datos de contacto."
)
QR_TITLE: Final = "Códigos QR"
QR_SUBTITLE: Final = (
    "Para que tus clientes te escriban a WhatsApp desde el mostrador, el empaque o tu Instagram."
)
#: The card's link to the number's activity (m-25143230: in «Resultados › WhatsApp»,
#: under its own block heading — the old page's title and subtitle left with the page).
ACTIVITY_TITLE: Final = "Actividad"
#: «‹ Tus redes» (N7): the way back from Actividad to the number's card.
CONNECTIONS_TITLE: Final = "Tus redes"

# section → ((panel, sub slug, label), …); the first one is the section's default. A
# section with a single panel has no sub-tab strip and no `?sub=`.
SUBTABS: dict[str, tuple[tuple[str, str, str], ...]] = {
    # Drawn on `SETTINGS_WHATSAPP_ROUTE` (m-25017861); kept here so `?tab=respuesta` and
    # `?tab=menu` still resolve, and then redirect.
    SECTION_AUTO_REPLY: ((TAB_MENU, "", MENU_TITLE),),
    SECTION_PROMOTIONS: (
        (TAB_CAMPAIGNS, "enviadas", "Enviadas"),
        (TAB_TEMPLATES, "aprobados", "Mensajes aprobados"),
        (TAB_CONTACTS, "clientes", "Clientes que aceptaron"),
    ),
    # m-25027373: no page draws this strip any more — each panel has its own page
    # (`PANEL_PAGES`); kept so `?tab=numero&sub=…` still resolves, and then redirects.
    SECTION_NUMBER: (
        (TAB_CONNECTION, "estado", "Estado"),
        (TAB_PROFILE, "perfil", "Perfil"),
        (TAB_PAYMENTS, "pagos", "Formas de pago"),
        (TAB_QR, "qr", "Códigos QR"),
        (TAB_ACTIVITY, "actividad", "Actividad"),
        (TAB_CLOSED, "cerrado", CLOSED_TITLE),
    ),
}

# The one sub-tab strip left (`PROMOTIONS_ROUTE`'s), as (sub slug, label): what the page
# builds its controls from.
PROMOTION_SUBS: tuple[tuple[str, str], ...] = tuple(
    (slug, label) for _panel, slug, label in SUBTABS[SECTION_PROMOTIONS]
)

#: Every section an address may name, «promociones» included (an old link to it still
#: resolves, and then redirects).
SECTION_KEYS: frozenset[str] = frozenset(SUBTABS)

_PANEL_PLACE: dict[str, tuple[str, str]] = {
    panel: (section, slug) for section, subs in SUBTABS.items() for panel, slug, _ in subs
}
TAB_KEYS: frozenset[str] = frozenset(_PANEL_PLACE)

# The panel an address lands on when it names nothing known: «Tu número › Estado»
# (m-25029799: the chats, the old default, are attended in «Por responder»), which is
# the number's card in «Tus redes» since m-25027373.
DEFAULT_TAB = TAB_CONNECTION

WHATSAPP_ROUTE: Final = "/whatsapp"
#: m-25027373 (BU-A10): «Tu número › Estado» is the number's card in «Tus redes».
CONNECTIONS_ROUTE: Final = "/connections"
#: m-25027373 gave «Actividad» (the number's metrics) this page under the card; since
#: m-25143230 it only redirects to `ACTIVITY_HOME` (`legacy_activity_target`).
ACTIVITY_ROUTE: Final = "/connections/whatsapp/actividad"
#: m-25143230 (the founder could not find it; UX: «Resultados › WhatsApp»): the number's
#: activity is drawn in Resultados' WhatsApp tab — `results_vm.tab_url("whatsapp")`,
#: spelled here so this module stays free of `results_vm`'s backend import (a test
#: checks both agree). `?cuenta=` names the number, like every page of the number.
RESULTS_PATH: Final = "/resultados"
ACTIVITY_HOME: Final = f"{RESULTS_PATH}?tab=whatsapp"
#: m-25143230 (UX review U2): the block's `id` there — the card's link and the old
#: addresses land ON the block, not at the top of the tab.
ACTIVITY_ANCHOR: Final = "actividad-numero"
#: m-25027373: every panel but the promotions' (`PROMOTIONS_ROUTE?sub=…`) and Actividad
#: (`ACTIVITY_HOME`, m-25143230) → its page, drawn by `WhatsAppState`.
PANEL_PAGES: Final[Mapping[str, str]] = {
    TAB_MENU: SETTINGS_WHATSAPP_ROUTE,
    TAB_CONNECTION: CONNECTIONS_ROUTE,
    TAB_PROFILE: SETTINGS_PROFILE_ROUTE,
    TAB_PAYMENTS: SETTINGS_PAYMENTS_ROUTE,
    TAB_QR: SETTINGS_QR_ROUTE,
    TAB_CLOSED: SETTINGS_CLOSED_ROUTE,
}
#: The pages `WhatsAppState` draws ONE panel on, by route (`/connections` is
#: `ConnectionsState`'s page: it only reads the numbers there).
PAGE_PANELS: Final[Mapping[str, str]] = {
    route: panel for panel, route in PANEL_PAGES.items() if route != CONNECTIONS_ROUTE
}
#: m-25017862: the promotions panels' own address (menu entry «Promociones por WhatsApp»).
#: Under `/whatsapp` so the shared `WhatsAppState` keeps serving it; the menu lights the
#: most specific entry, so «WhatsApp» stays dark here.
PROMOTIONS_ROUTE: Final = "/whatsapp/promociones"
TAB_PARAM: Final = "tab"
SUB_PARAM: Final = "sub"
ACCOUNT_PARAM: Final = "cuenta"
#: The retired chat list's chip (m-25029799: only read to redirect an old address).
FILTER_PARAM: Final = "filtro"
FLOW_PARAM: Final = "flujo"
STEP_PARAM: Final = "paso"
#: The `?flujo=` of the promotions panels' forms (`ui/flow_history.py`): the new
#: promotion and the new approved message.
PROMOTION_FLOWS: frozenset[str] = frozenset({"promocion", "mensaje-aprobado"})
#: m-25017861 (decision D1, founder 2026-11-12): what the owner prepares once lives in
#: «Ajustes de chats», apart from the messages. Its WhatsApp page draws the menu panel
#: («Tu menú de bienvenida», decision vi of 2026-11-14) — same `WhatsAppState`, like
#: `PROMOTIONS_ROUTE`. An old `/whatsapp?tab=respuesta` redirects there.
OBJECT_PARAM: Final = "objeto"
#: The `?flujo=` of the menu's guided editor (`ui/flow_history.py`).
MENU_FLOW: Final = "menu"
#: m-25029798: an open chat's `?chat=` and the `?flujo=` of its approved-message drawer
#: (`whatsapp_chats_state.restore_flow`), carried when an old chat address moves.
CHAT_PARAM: Final = "chat"
CHAT_TEMPLATE_FLOW: Final = "mensaje-chat"
MENU_SUBTITLE: Final = (
    "Lo que tu cliente ve al escribirte: tu bienvenida, tus productos y las preguntas de "
    "siempre. Tú sigues atendiendo en tus chats."
)


def resolve_tab(requested: str) -> str:
    """A panel key → itself; anything else → `DEFAULT_TAB`. For in-app jumps; the
    address goes through `resolve_panel`."""
    return requested if requested in TAB_KEYS else DEFAULT_TAB


def resolve_panel(tab: str, sub: str = "") -> str:
    """`?tab=…&sub=…` → the panel to show. A section picks its sub (its first one when
    `sub` is missing or junk); an old flat key (`?tab=plantillas`, `?tab=qr`) is still
    honoured; anything else is `DEFAULT_TAB`. Junk is ignored, never echoed."""
    if tab in SECTION_KEYS:
        found = sub_panel(tab, sub)
        return found or SUBTABS[tab][0][0]
    return resolve_tab(tab)


def panel_section(panel: str) -> str:
    """The top tab a panel belongs to (the default panel's for an unknown key)."""
    return _PANEL_PLACE.get(panel, _PANEL_PLACE[DEFAULT_TAB])[0]


def panel_sub(panel: str) -> str:
    """The sub slug of a panel ("" for a section without sub-tabs)."""
    return _PANEL_PLACE.get(panel, _PANEL_PLACE[DEFAULT_TAB])[1]


def sub_panel(section: str, sub: str) -> str:
    """The panel behind `sub` inside `section`, or "" when it is not one of its subs."""
    for panel, slug, _label in SUBTABS.get(section, ()):
        if (slug and slug == sub) or (not slug and sub == panel):
            return panel
    return ""


def is_promotions_panel(panel: str) -> bool:
    """Whether a panel is one of «Promociones por WhatsApp» (m-25017862)."""
    return panel in TAB_KEYS and panel_section(panel) == SECTION_PROMOTIONS


def is_settings_panel(panel: str) -> bool:
    """Whether a panel lives in «Ajustes de chats › WhatsApp» (m-25017861): the menu."""
    return panel in TAB_KEYS and panel_section(panel) == SECTION_AUTO_REPLY


def panel_route(panel: str) -> str:
    """The page a panel is drawn on: `PROMOTIONS_ROUTE`, «Resultados › WhatsApp» for
    Actividad (m-25143230) or its own (`PANEL_PAGES`); an unknown key is the default
    panel's, «Tus redes» (m-25027373)."""
    if is_promotions_panel(panel):
        return PROMOTIONS_ROUTE
    if panel == TAB_ACTIVITY:
        return ACTIVITY_HOME
    return PANEL_PAGES.get(panel, PANEL_PAGES[DEFAULT_TAB])


def promotions_panel(sub: str) -> str:
    """`PROMOTIONS_ROUTE?sub=…` → the panel to show (the first one, «Enviadas», when
    `sub` is missing or junk)."""
    return sub_panel(SECTION_PROMOTIONS, sub) or SUBTABS[SECTION_PROMOTIONS][0][0]


def tab_url(panel: str) -> str:
    """The address of a panel (N5): its page (`/chats/ajustes/whatsapp/codigos-qr`,
    m-25027373), or `/whatsapp/promociones?sub=aprobados` for a promotions panel
    (m-25017862). An unknown key is the default panel, the same rule `resolve_tab`
    applies."""
    known = resolve_tab(panel)
    if is_promotions_panel(known):
        return with_query(PROMOTIONS_ROUTE, **{SUB_PARAM: panel_sub(known)})
    return panel_route(known)


def legacy_promotions_target(params: Mapping[str, object]) -> str | None:
    """m-25017862: where an old `/whatsapp` address of a promotions panel lands now —
    `/whatsapp?tab=promociones&sub=aprobados&cuenta=…` →
    `/whatsapp/promociones?sub=aprobados&cuenta=…` — or None when the address is not
    one (it stays on `/whatsapp`). Only what those panels ever read rides along, each
    in its own shape: the number (`cuenta`, a canonical UUID) and an open form
    (`flujo` of a promotions form, `paso` a step number), so a bookmark or a half-filled
    promotion keeps its place. Anything else is dropped, never echoed."""
    panel = resolve_panel(_text(params.get(TAB_PARAM)), _text(params.get(SUB_PARAM)))
    if not is_promotions_panel(panel):
        return None
    flow = _text(params.get(FLOW_PARAM))
    step = _text(params.get(STEP_PARAM))
    kept = {
        ACCOUNT_PARAM: uuid_param(params, ACCOUNT_PARAM),
        FLOW_PARAM: flow if flow in PROMOTION_FLOWS else "",
        STEP_PARAM: step
        if flow in PROMOTION_FLOWS and step.isascii() and step.isdigit() and len(step) < 3
        else "",
    }
    return with_query(PROMOTIONS_ROUTE, **{SUB_PARAM: panel_sub(panel)}, **kept)


def legacy_settings_target(params: Mapping[str, object]) -> str | None:
    """m-25017861: where an old `/whatsapp` address of the menu lands now —
    `/whatsapp?tab=respuesta` or `/whatsapp?tab=menu&cuenta=…&flujo=menu&paso=2&objeto=…`
    → `/chats/ajustes/whatsapp?cuenta=…&flujo=menu&paso=2&objeto=…` — or None when the
    address is not one. Same whitelist rule as `legacy_promotions_target`: the number
    (`cuenta`), the menu's form (`flujo=menu`, `paso` a step number, `objeto` the menu,
    a canonical UUID); anything else is dropped, never echoed."""
    panel = resolve_panel(_text(params.get(TAB_PARAM)), _text(params.get(SUB_PARAM)))
    if not is_settings_panel(panel):
        return None
    flow = _text(params.get(FLOW_PARAM))
    step = _text(params.get(STEP_PARAM))
    in_flow = flow == MENU_FLOW
    kept = {
        ACCOUNT_PARAM: uuid_param(params, ACCOUNT_PARAM),
        FLOW_PARAM: MENU_FLOW if in_flow else "",
        STEP_PARAM: step if in_flow and step.isascii() and step.isdigit() and len(step) < 3 else "",
        OBJECT_PARAM: uuid_param(params, OBJECT_PARAM) if in_flow else "",
    }
    return with_query(SETTINGS_WHATSAPP_ROUTE, **kept)


#: m-25029799: the retired list's `?filtro=` → the single list's equivalent chip slug.
#: «Abiertos» (its default: no `filtro`, or one it did not know) is «Abiertos» there — the
#: same open chats, answered or not; `sin-leer` was «Por responder»'s old name.
_OLD_LIST_FILTERS: Final[Mapping[str, str]] = {
    "abiertos": "todos",
    "cerrados": "cerrados",
    "por-responder": "por-responder",
    "sin-leer": "por-responder",
    "pago-por-revisar": "pago-por-revisar",
}
_OLD_LIST_DEFAULT: Final = "todos"


def _is_old_chats_address(params: Mapping[str, object]) -> bool:
    """`?tab=chats` (with any `sub`), or — the chats were this screen's default tab — an
    address with no `tab` that still names a chat or a chip of that list."""
    tab = _text(params.get(TAB_PARAM))
    if tab == LEGACY_CHATS_TAB:
        return True
    return TAB_PARAM not in params and (CHAT_PARAM in params or FILTER_PARAM in params)


def legacy_chat_target(params: Mapping[str, object]) -> str | None:
    """Where an old address of WhatsApp's chats lands now, or None when the address is
    not one (it stays on `/whatsapp`).

    - m-25029798, an OPEN chat: `/whatsapp?tab=chats&cuenta=…&chat=…` (with or without
      `&filtro=…&desde=…`) → `/responder?tab=mensajes&cuenta=…&chat=…`, plus the
      approved-message drawer if it was open (`flujo=mensaje-chat`, `paso` a step
      number, `objeto` the message, a UUID).
    - m-25029799, the LIST: `/whatsapp?tab=chats[&filtro=…][&cuenta=…]` →
      `/responder?tab=mensajes&filtro=<equivalent>&canal=whatsapp[&numero=…]`: the chip
      the list showed (`_OLD_LIST_FILTERS`) and the number it showed.

    Same whitelist rule as `legacy_promotions_target`: only canonical UUIDs, a known
    chip and a step number travel; anything else is dropped, never echoed. The ids are
    only carried: «Por responder» checks they are this business's."""
    if not _is_old_chats_address(params):
        return None
    account, chat = uuid_param(params, ACCOUNT_PARAM), uuid_param(params, CHAT_PARAM)
    if not account or not chat:
        chip = _text(params.get(FILTER_PARAM)).strip().lower()
        return whatsapp_chats_href(account, _OLD_LIST_FILTERS.get(chip, _OLD_LIST_DEFAULT))
    flow = _text(params.get(FLOW_PARAM))
    step = _text(params.get(STEP_PARAM))
    in_flow = flow == CHAT_TEMPLATE_FLOW
    kept = {
        FLOW_PARAM: CHAT_TEMPLATE_FLOW if in_flow else "",
        STEP_PARAM: step if in_flow and step.isascii() and step.isdigit() and len(step) < 3 else "",
        OBJECT_PARAM: uuid_param(params, OBJECT_PARAM) if in_flow else "",
    }
    return with_query(INBOX_ROUTE, tab=INBOX_TAB, cuenta=account, chat=chat, **kept)


#: The way back to a chat (`?volver=`, m-24971198).
RETURN_PARAM: Final = "volver"
#: m-25027373: the panels of «Tu número» whose page shows «‹ Volver al chat» after a
#: chat's «Cambiar estos datos» / «Completar mi dirección» (`?volver=`).
_PANELS_WITH_WAY_BACK: Final = frozenset({TAB_PROFILE, TAB_PAYMENTS})


def activity_url(connection_id: str = "", *, anchor: bool = False) -> str:
    """m-25143230: «Resultados › WhatsApp» on one number (`cuenta`, only a canonical
    UUID; the page takes it only if it is this business's) — with `anchor`, landing on
    the activity block (`#actividad-numero`)."""
    number = uuid_param({ACCOUNT_PARAM: connection_id}, ACCOUNT_PARAM)
    url = f"{ACTIVITY_HOME}&{ACCOUNT_PARAM}={number}" if number else ACTIVITY_HOME
    return f"{url}#{ACTIVITY_ANCHOR}" if anchor else url


def legacy_activity_target(params: Mapping[str, object]) -> str:
    """m-25143230: where an old address of the number's activity lands now —
    `/connections/whatsapp/actividad[?cuenta=…]` or `/whatsapp?tab=numero&sub=actividad
    [&cuenta=…]` → `/resultados?tab=whatsapp[&cuenta=…]#actividad-numero` (on the
    block, UX review U2). Same whitelist rule as `legacy_promotions_target`: only the
    number (a canonical UUID) rides along."""
    return activity_url(uuid_param(params, ACCOUNT_PARAM), anchor=True)


def legacy_number_target(params: Mapping[str, object]) -> str:
    """m-25027373 (BU-A10): where any other `/whatsapp` address lands now — «Tu número»
    left the screen, so nothing is drawn there:

    - `?tab=numero&sub=perfil|pagos|qr` (or an old flat `?tab=perfil|qr|…`)
      → that panel's page (`PANEL_PAGES`), with the number (`cuenta`, a canonical UUID)
      and — Perfil and Formas de pago only — the way back to the chat that sent the
      owner there (`volver`, only an app's own chat address: `chat_return_path`);
    - `?tab=numero&sub=actividad` (or `?tab=actividad`) → «Resultados › WhatsApp»
      (m-25143230, `legacy_activity_target`);
    - `?tab=numero[&sub=estado]`, a bare `/whatsapp` or junk → «Tus redes», where the
      number's state is now.

    Same whitelist rule as `legacy_promotions_target`; the ids are only carried: the
    page checks they are this business's."""
    panel = resolve_panel(_text(params.get(TAB_PARAM)), _text(params.get(SUB_PARAM)))
    if panel == TAB_ACTIVITY:
        return legacy_activity_target(params)
    if panel not in PANEL_PAGES or panel == TAB_CONNECTION:
        return CONNECTIONS_ROUTE
    kept = {
        ACCOUNT_PARAM: uuid_param(params, ACCOUNT_PARAM),
        RETURN_PARAM: chat_return_path(params) if panel in _PANELS_WITH_WAY_BACK else "",
    }
    return with_query(PANEL_PAGES[panel], **kept)


def legacy_panel_target(params: Mapping[str, object]) -> str:
    """Where an address of `/whatsapp` lands now: every panel and chat that was there
    moved to another page (the last ones, «Tu número»'s, with m-25027373)."""
    return (
        legacy_promotions_target(params)
        or legacy_settings_target(params)
        or legacy_chat_target(params)
        or legacy_number_target(params)
    )


def chat_return_path(params: Mapping[str, object]) -> str:
    """`?volver=` only when it is one of the app's own chat addresses
    (`catalog_vm.safe_return_path`): an open chat in «Por responder»
    (`/responder?tab=mensajes&…&chat=…`, m-25029798) or an old `/whatsapp?tab=chats`
    address OF A CHAT (it redirects to that chat) — never WhatsApp's retired list
    (m-25029799), never a link off Qualify. Moved here from `whatsapp_payments_state` by
    m-25027373, so the redirects apply the same rule as the pages."""
    from urllib.parse import parse_qs, urlsplit  # noqa: PLC0415

    from .catalog_vm import return_path_from_query  # noqa: PLC0415

    path = return_path_from_query(params)  # safe_return_path first: same-origin only
    if not path:
        return ""
    parts = urlsplit(path)
    query = parse_qs(parts.query)
    tabs = query.get("tab", [])
    if parts.path == "/whatsapp" and tabs == ["chats"] and "chat" in query:
        return path
    inbox_chat = parts.path == "/responder" and tabs == ["mensajes"] and "chat" in query
    return path if inbox_chat else ""


def _text(value: object) -> str:
    """A query parameter as one string ("" for a missing or repeated one)."""
    return value if isinstance(value, str) else ""


# --------------------------------------------------------------------------------------
# Formatting
# --------------------------------------------------------------------------------------

NEVER_CHECKED = "Sin verificar"
NEVER_SYNCED = "Sin sincronizar"
NO_INBOUND = "Aún no llega ningún mensaje"
NO_VERIFIED_NAME = "Sin nombre verificado"
_NO_BRAND_LABEL = "Sin marca"


# The same names as `connections_provider._MONTHS_ES`; `strftime("%b")` would follow the
# server's locale, English in production.
_MONTHS_ES = ("ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sept", "oct", "nov", "dic")


def format_timestamp(value: datetime | None, fallback: str) -> str:
    """Same pre-format discipline (and format) as `connections_provider`."""
    if value is None:
        return fallback
    return f"{value.day:02d} {_MONTHS_ES[value.month - 1]} {value.year}, {value:%H:%M}"


# --------------------------------------------------------------------------------------
# Meta enums → (label, tone)
# --------------------------------------------------------------------------------------

# The connection FSM (C-03) — same words as the `/connections` card.


# `quality_rating`: GREEN/YELLOW/RED, UNKNOWN for a number without enough traffic.
_QUALITY: dict[str, tuple[str, str]] = {
    "GREEN": ("Alta", "ok"),
    "YELLOW": ("Media", "warn"),
    "RED": ("Baja", "error"),
    "UNKNOWN": ("Sin datos aún", "neutral"),
}

# `messaging_limit_tier`: business-initiated conversations per rolling 24 h.
_TIERS: dict[str, str] = {
    "TIER_50": "50 conversaciones al día",
    "TIER_250": "250 conversaciones al día",
    "TIER_1K": "1.000 conversaciones al día",
    "TIER_2K": "2.000 conversaciones al día",
    "TIER_10K": "10.000 conversaciones al día",
    "TIER_100K": "100.000 conversaciones al día",
    "TIER_UNLIMITED": "Sin límite",
}

# `name_status`: the review of the display name.
_NAME_STATUS: dict[str, tuple[str, str]] = {
    "APPROVED": ("Aprobado", "ok"),
    "AVAILABLE_WITHOUT_REVIEW": ("Disponible sin revisión", "info"),
    "PENDING_REVIEW": ("En revisión", "warn"),
    "NONE": ("Sin solicitud", "neutral"),
    "DECLINED": ("Rechazado", "error"),
    "EXPIRED": ("Vencido", "error"),
    "NON_EXISTS": ("Sin nombre", "neutral"),
}

# The number's own `status` on Meta's side (stored as `platform_status`).
_PLATFORM_STATUS: dict[str, tuple[str, str]] = {
    "CONNECTED": ("Conectado", "ok"),
    "PENDING": ("Pendiente", "info"),
    "MIGRATED": ("Migrado", "info"),
    "FLAGGED": ("Marcado por WhatsApp", "warn"),
    "RATE_LIMITED": ("Con límite temporal", "warn"),
    "RESTRICTED": ("Restringido", "error"),
    "BANNED": ("Bloqueado", "error"),
    "DISCONNECTED": ("Desconectado", "error"),
    "DELETED": ("Eliminado", "error"),
    "UNVERIFIED": ("Sin verificar", "warn"),
}

_UNKNOWN = "Sin dato"


def _lookup(table: dict[str, tuple[str, str]], value: str | None) -> tuple[str, str]:
    if not value:
        return _UNKNOWN, "neutral"
    return table.get(value.upper(), (value, "neutral"))


def quality_display(rating: str | None) -> tuple[str, str]:
    return _lookup(_QUALITY, rating)


def tier_display(tier: str | None) -> str:
    if not tier:
        return _UNKNOWN
    return _TIERS.get(tier.upper(), tier)


def name_status_display(status: str | None) -> tuple[str, str]:
    return _lookup(_NAME_STATUS, status)


def platform_status_display(status: str | None) -> tuple[str, str]:
    return _lookup(_PLATFORM_STATUS, status)


# --------------------------------------------------------------------------------------
# «Tu número» in one line (m-24842998). The ten Meta facts stay behind «Ver detalles»;
# the owner first reads whether the number works and, if not, what to do.
# --------------------------------------------------------------------------------------

HEALTH_OK = "Tu WhatsApp funciona bien"
HEALTH_PENDING = "Tu WhatsApp todavía se está conectando. Vuelve a mirar en un rato."
HEALTH_REVOKED = (
    "Tu WhatsApp está desconectado. Tus mensajes guardados siguen aquí. "
    + WHATSAPP_RECONNECT_HINT
    + "."
)
HEALTH_DEGRADED = (
    "Tu WhatsApp está desconectado. Tus mensajes guardados siguen aquí. "
    + WHATSAPP_RECONNECT_HINT
    + "."
)
HEALTH_BLOCKED = (
    "WhatsApp pausó tu número y por ahora no puede enviar "
    "mensajes. Pide que lo revisen y te ayudamos."
)
HEALTH_LOW_QUALITY = (
    "Varios clientes marcaron tus mensajes como no deseados. Envía menos promociones "
    "por unos días y escribe solo a quien aceptó recibirlas."
)


def health_display(
    *, status: str, quality_rating: str | None, platform_status: str | None
) -> tuple[str, str]:
    """(line, tone) for the number: the worst problem first, else «funciona bien»."""
    if status == "revoked":
        return HEALTH_REVOKED, "warn"
    if status == "degraded":
        return HEALTH_DEGRADED, "warn"
    if status == "pending":
        return HEALTH_PENDING, "info"
    if platform_status_display(platform_status)[1] == "error":
        return HEALTH_BLOCKED, "error"
    if (quality_rating or "").upper() == "RED":
        return HEALTH_LOW_QUALITY, "warn"
    return HEALTH_OK, "ok"


# The three lines the owner cannot fix alone: each one offers «Pedir que revisen mi
# WhatsApp» (N8), the same support request as the no-number state.
_HELP_LINES = frozenset({HEALTH_REVOKED, HEALTH_DEGRADED, HEALTH_BLOCKED})
REVIEW_ACTION = WHATSAPP_SUPPORT_ACTION
CONNECT_REVIEW_MESSAGE = "Mi WhatsApp tiene un problema en Qualify. Por favor revísenlo."


def needs_help(health_label: str) -> bool:
    """True when the number's line asks the owner to request help from the team."""
    return health_label in _HELP_LINES


# Without a connected number (N8): what the owner gains, and the next step, a request
# to the Qualify team (numbers are connected by an administrator, WA-05).
NO_NUMBER_TITLE = "Conecta tu WhatsApp para atender y vender desde aquí"
NO_NUMBER_GAINS: tuple[str, ...] = (
    "Responde los chats de tus clientes desde Qualify, en el celular o en el computador.",
    "Deja un menú de bienvenida para las preguntas de siempre: horario, precios, domicilios.",
    "Envía promociones a los clientes que aceptaron recibirlas y mira cuántos las leyeron.",
)
NO_NUMBER_NEXT = (
    "El equipo de Qualify conecta el número de tu negocio. Pídelo aquí y te escribimos "
    "para hacerlo juntos."
)
NO_NUMBER_ACTION = "Pedir que conecten mi WhatsApp"
CONNECT_REQUEST_MESSAGE = "Quiero conectar el WhatsApp de mi negocio en Qualify."
CONNECT_REQUEST_SENT = (
    "Recibimos tu pedido #{reference}. Una persona del equipo te escribirá a {email} "
    "en menos de un día hábil."
)
CONNECT_REQUEST_SAVED = (
    "Tu pedido #{reference} quedó registrado. Te escribiremos a {email} en cuanto una "
    "persona del equipo lo tome."
)
CONNECT_REQUEST_NO_EMAIL = (
    "No encontramos un correo en tu cuenta para responderte. Escríbenos a "
    "contacto@attitudefactory.co y conectamos tu número."
)
CONNECT_REQUEST_FAILED = (
    "No pudimos registrar tu pedido. Vuelve a intentarlo en un momento o escríbenos a "
    "contacto@attitudefactory.co."
)


# --------------------------------------------------------------------------------------
# The number (Tu número › Estado)
# --------------------------------------------------------------------------------------


@dataclass(frozen=True)
class WhatsAppNumberVM:
    """Display-ready projection of one WhatsApp connection + its `whatsapp_phone_numbers`
    row. Whitelisted: no field can carry credential material."""

    connection_id: str
    label: str  # «+57 300 1234567 · Bianki» — the selector item and card title
    display_phone_number: str
    verified_name: str
    brand: str
    status: str  # FSM value, for `rx.match` (banners)
    status_label: str
    status_tone: str
    quality_label: str
    quality_tone: str
    tier_label: str
    name_status_label: str
    name_status_tone: str
    platform_status_label: str
    platform_status_tone: str
    last_health_checked_at: str  # PRE-FORMATTED
    last_synced_at: str  # PRE-FORMATTED
    last_inbound_at: str  # PRE-FORMATTED — latest inbound `messages.ingested_at`
    # m-24842998: the one line «Tu número › Estado» opens with, and its tone.
    health_label: str
    health_tone: str


EMPTY_NUMBER = WhatsAppNumberVM(
    connection_id="",
    label="",
    display_phone_number="",
    verified_name="",
    brand="",
    status="",
    status_label="",
    status_tone="neutral",
    quality_label="",
    quality_tone="neutral",
    tier_label="",
    name_status_label="",
    name_status_tone="neutral",
    platform_status_label="",
    platform_status_tone="neutral",
    last_health_checked_at="",
    last_synced_at="",
    last_inbound_at="",
    health_label="",
    health_tone="neutral",
)


def build_number_vm(
    *,
    connection_id: str,
    status: str,
    display_phone_number: str,
    verified_name: str | None,
    brand: str | None,
    quality_rating: str | None,
    messaging_limit_tier: str | None,
    name_status: str | None,
    platform_status: str | None,
    last_health_checked_at: datetime | None,
    last_synced_at: datetime | None,
    last_inbound_at: datetime | None,
) -> WhatsAppNumberVM:
    """Assemble the VM from raw column values — the provider passes columns, never rows."""
    status_label, status_tone = connection_status_display(status)
    quality_label, quality_tone = quality_display(quality_rating)
    name_label, name_tone = name_status_display(name_status)
    platform_label, platform_tone = platform_status_display(platform_status)
    health_label, health_tone = health_display(
        status=status, quality_rating=quality_rating, platform_status=platform_status
    )
    return WhatsAppNumberVM(
        connection_id=connection_id,
        label=whatsapp_label(display_phone_number, verified_name),
        display_phone_number=display_phone_number,
        verified_name=(verified_name or "").strip() or NO_VERIFIED_NAME,
        brand=brand or _NO_BRAND_LABEL,
        status=status,
        status_label=status_label,
        status_tone=status_tone,
        quality_label=quality_label,
        quality_tone=quality_tone,
        tier_label=tier_display(messaging_limit_tier),
        name_status_label=name_label,
        name_status_tone=name_tone,
        platform_status_label=platform_label,
        platform_status_tone=platform_tone,
        last_health_checked_at=format_timestamp(last_health_checked_at, NEVER_CHECKED),
        last_synced_at=format_timestamp(last_synced_at, NEVER_SYNCED),
        last_inbound_at=format_timestamp(last_inbound_at, NO_INBOUND),
        health_label=health_label,
        health_tone=health_tone,
    )


# --------------------------------------------------------------------------------------
# Business profile (Perfil tab)
# --------------------------------------------------------------------------------------

# Meta's `vertical` enum (cloud-api/reference/business-profiles). Order = the select's.
VERTICALS: tuple[tuple[str, str], ...] = (
    ("RESTAURANT", "Restaurante"),
    ("GROCERY", "Alimentos y supermercado"),
    ("RETAIL", "Comercio y tiendas"),
    ("APPAREL", "Ropa y moda"),
    ("BEAUTY", "Belleza, spa y salón"),
    ("HEALTH", "Salud"),
    ("PROF_SERVICES", "Servicios profesionales"),
    ("EDU", "Educación"),
    ("EVENT_PLAN", "Eventos"),
    ("ENTERTAIN", "Entretenimiento"),
    ("HOTEL", "Hotelería"),
    ("TRAVEL", "Viajes"),
    ("AUTO", "Automotriz"),
    ("FINANCE", "Finanzas y banca"),
    ("NONPROFIT", "Sin ánimo de lucro"),
    ("GOVT", "Gobierno"),
    ("OTHER", "Otra"),
)
VERTICAL_KEYS: frozenset[str] = frozenset(key for key, _ in VERTICALS)


@dataclass(frozen=True)
class BusinessProfileVM:
    """The editable fields of `whatsapp_business_profile`, as the form shows them.
    `website_1/2` because Meta allows at most two websites; `vertical` is "" when Meta
    reports none (or `UNDEFINED`) so the select shows its placeholder."""

    about: str
    address: str
    description: str
    email: str
    website_1: str
    website_2: str
    vertical: str
    picture_url: str


EMPTY_PROFILE = BusinessProfileVM(
    about="",
    address="",
    description="",
    email="",
    website_1="",
    website_2="",
    vertical="",
    picture_url="",
)


def build_profile_vm(
    *,
    about: str | None,
    address: str | None,
    description: str | None,
    email: str | None,
    websites: tuple[str, ...],
    vertical: str | None,
    profile_picture_url: str | None,
) -> BusinessProfileVM:
    sites = [*websites, "", ""]
    vertical_key = (vertical or "").upper()
    return BusinessProfileVM(
        about=about or "",
        address=address or "",
        description=description or "",
        email=email or "",
        website_1=sites[0],
        website_2=sites[1],
        vertical=vertical_key if vertical_key in VERTICAL_KEYS else "",
        picture_url=profile_picture_url or "",
    )


@dataclass(frozen=True)
class ProfileForm:
    """What the Perfil form submits — plain strings, as typed."""

    about: str
    address: str
    description: str
    email: str
    website_1: str
    website_2: str
    vertical: str


# Meta-published limits (client.py pins them with their source); mirrored as `max_length`
# on the inputs, so the browser stops the operator before the client would raise.
MAX_ABOUT_CHARS = 139
MAX_ADDRESS_CHARS = 256
MAX_DESCRIPTION_CHARS = 512
MAX_EMAIL_CHARS = 128
MAX_WEBSITE_CHARS = 256


def validate_profile_form(form: ProfileForm) -> str:
    """Spanish copy for the first field Meta would refuse, "" when the form is sendable.
    Checked before the client's own `ValueError` (English, for engineers) can fire."""
    if len(form.about.strip()) > MAX_ABOUT_CHARS:
        return f"La descripción corta admite hasta {MAX_ABOUT_CHARS} caracteres."
    if len(form.address.strip()) > MAX_ADDRESS_CHARS:
        return f"La dirección admite hasta {MAX_ADDRESS_CHARS} caracteres."
    if len(form.description.strip()) > MAX_DESCRIPTION_CHARS:
        return f"La descripción admite hasta {MAX_DESCRIPTION_CHARS} caracteres."
    email = form.email.strip()
    if email and ("@" not in email or len(email) > MAX_EMAIL_CHARS):
        return "Escribe un correo válido o deja el campo vacío."
    for site in (form.website_1.strip(), form.website_2.strip()):
        if not site:
            continue
        if not site.startswith(("http://", "https://")):
            return "Las webs deben empezar por https:// (o http://)."
        if len(site) > MAX_WEBSITE_CHARS:
            return f"Cada web admite hasta {MAX_WEBSITE_CHARS} caracteres."
    if form.vertical and form.vertical not in VERTICAL_KEYS:
        return "Elige una categoría de la lista."
    return ""


# --------------------------------------------------------------------------------------
# QR codes (QR tab)
# --------------------------------------------------------------------------------------

# The «canal» picker: a client-side prefix on the prefilled message. The prefix IS the
# entry key WA-17 measures and maps to a menu entry — so these strings are a contract:
# change one and the codes already printed on a counter stop being attributed.
QR_CHANNEL_NONE = "ninguno"
QR_CHANNELS: tuple[tuple[str, str, str], ...] = (
    ("mostrador", "Mostrador", "Hola, vengo del mostrador"),
    ("empaque", "Empaque", "Hola, vengo del empaque"),
    ("instagram", "Bio de Instagram", "Hola, vengo de Instagram"),
    (QR_CHANNEL_NONE, "Sin canal", ""),
)
_QR_CHANNEL_PREFIX: dict[str, str] = {key: prefix for key, _label, prefix in QR_CHANNELS}
QR_DEFAULT_CHANNEL = "mostrador"
MAX_QR_MESSAGE_CHARS = 140  # mirrors `client.MAX_QR_PREFILLED_MESSAGE_CHARS`


def compose_qr_message(channel: str, text: str) -> str:
    """The prefilled message a new code carries: the channel's prefix, then whatever the
    operator typed. «Hola, vengo del mostrador» + «quiero ver el menú» →
    «Hola, vengo del mostrador. quiero ver el menú». Without a channel, the text alone."""
    prefix = _QR_CHANNEL_PREFIX.get(channel, "")
    body = text.strip()
    if prefix and body:
        return f"{prefix}. {body}"
    return prefix or body


def qr_channel_label(prefilled_message: str) -> str:
    """Which channel a code belongs to, read back from its prefix ("" for none)."""
    for _key, label, prefix in QR_CHANNELS:
        if prefix and prefilled_message.startswith(prefix):
            return label
    return ""


@dataclass(frozen=True)
class QrCodeVM:
    """One `message_qrdls` code. `image_url` is "" when Meta did not return one — the list
    endpoint omits it; only create returns it (see `whatsapp_provider.list_qr_codes`)."""

    code: str
    prefilled_message: str
    deep_link_url: str
    image_url: str
    channel_label: str


def build_qr_vm(
    *, code: str, prefilled_message: str, deep_link_url: str, image_url: str | None
) -> QrCodeVM:
    return QrCodeVM(
        code=code,
        prefilled_message=prefilled_message,
        deep_link_url=deep_link_url,
        image_url=image_url or "",
        channel_label=qr_channel_label(prefilled_message),
    )


# --------------------------------------------------------------------------------------
# Graph errors → banner copy. The Meta code only — never Meta's message, never a body.
# --------------------------------------------------------------------------------------

GRAPH_TRANSPORT_ERROR = (
    "No pudimos comunicarnos con WhatsApp. Revisa tu conexión y vuelve a intentarlo en un momento."
)
GRAPH_UNAVAILABLE = (
    "No pudimos preparar la conexión con WhatsApp para este "
    "número. Vuelve a intentarlo en un momento."
)


def graph_error_notice(
    *, code: int | None, is_auth_error: bool, is_transport: bool
) -> tuple[str, str]:
    """(message, tone) for a failed Graph call. An auth error (401 / code 190) means the
    stored token no longer works: the number is degraded and only an administrator can
    re-run the connection, so the banner is `WHATSAPP_ACTION_DISCONNECTED` (why it failed
    and who fixes it) in `warn`. Not `HEALTH_DEGRADED`: the page shows it at the top."""
    if is_auth_error:
        return WHATSAPP_ACTION_DISCONNECTED, "warn"
    if is_transport:
        return GRAPH_TRANSPORT_ERROR, "warn"
    return (
        "WhatsApp no pudo completar la operación. Revisa los datos y vuelve a intentarlo.",
        "warn",
    )
