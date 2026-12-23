"""«Horario, menú y más» (m-25042561): the screens' texts and pure rules. No Reflex, no I/O.

What each screen says the image prints comes from `qualify_api.creative.data_templates`, the
functions the image is drawn with.
"""

from __future__ import annotations

from collections.abc import Collection, Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import NamedTuple
from uuid import UUID

from qualify_api.business_info.stale import StaleCounts, StalePieces
from qualify_api.catalog.read import price_label
from qualify_api.creative.data_templates import (
    MAX_PAGES,
    MENU_CAPACITIES,
    REFUSALS,
    ContactChoice,
    Dish,
    Template,
    menu_pages,
    payment_rows,
)

from . import business_info_vm as bvm
from .catalog_vm import new_product_href
from .nav_url import with_query

ROUTE = "/create/datos"
CREATE_ROUTE = "/create"
TITLE = "Horario, menú y más"
OPTION_BLURB = (
    "También tu dirección, tus formas de pago y tu contacto, con el estilo de tu marca. No "
    "usa creaciones."
)
OPTION_ICON = "store"
BACK_TO_CREATE = "Crear publicación"
SUBTITLE = "Elige qué quieres mostrar. No usa creaciones."
LOAD_FAILED = "No pudimos cargar los datos de tu negocio. Toca «Reintentar» en un momento."
NO_SESSION = bvm.NO_SESSION

# -- the data ------------------------------------------------------------------------------

HOURS = "horario"
LOCATION = "ubicacion"
PAYMENTS = "pagos"
CONTACT = "contacto"
MENU = "menu"
DATA = (HOURS, LOCATION, PAYMENTS, CONTACT, MENU)
TEMPLATES = {
    HOURS: Template.HOURS,
    LOCATION: Template.LOCATION,
    PAYMENTS: Template.PAYMENTS,
    CONTACT: Template.CONTACT,
    MENU: Template.MENU,
}
SCREEN_TITLES = {
    HOURS: "Tu horario",
    LOCATION: "Tu ubicación",
    PAYMENTS: "Tus formas de pago",
    CONTACT: "Contacto",
}
ROW_TITLES = {
    HOURS: "Horario",
    LOCATION: "Ubicación",
    PAYMENTS: "Formas de pago",
    CONTACT: "Contacto",
    MENU: "Menú",
}
PRODUCTS_ROW_TITLE = "Tus productos"
ICONS = {
    HOURS: "clock",
    LOCATION: "map-pin",
    PAYMENTS: "wallet",
    CONTACT: "phone",
    MENU: "book-open",
}
WEBSITE_VIEW = bvm.VIEW_WEBSITE
#: The «Datos de tu negocio» view that edits each datum, and its button here.
EDITORS = {HOURS: bvm.VIEW_HOURS, LOCATION: bvm.VIEW_ADDRESS, PAYMENTS: bvm.VIEW_PAYMENTS}
CHANGE_LABELS = {
    HOURS: "Cambiar mi horario",
    LOCATION: "Cambiar mi dirección",
    PAYMENTS: "Cambiar formas de pago",
}

# -- the screens ---------------------------------------------------------------------------

PRINTED = "Esto sale en la imagen"
ONLY_NAMES = "Salen solo los nombres, nunca tus números ni tus cuentas."
FORMAT_QUESTION = "¿Cómo la quieres publicar?"
FEED = "4:5"
STORY_FORMAT = "9:16"
FORMAT_OPTIONS = (
    (FEED, "Publicación", "Queda en tu perfil."),
    (STORY_FORMAT, "Historia", "Se ve durante 24 horas."),
)
FEED_PAGES = "Varias imágenes para deslizar."
STORY_PAGES = "Varias historias, una por imagen."
CREATE = "Crear publicación"
CREATE_STORY = "Crear historia"
CREATE_STORIES = "Crear historias"
AFTER_CREATE = "No usa creaciones. La revisas antes de publicarla."
CREATING = "Creando…"
CREATING_TEXT = "Estamos creando tu publicación."
CREATING_SLOW = "Sigue en marcha. Un menú largo tarda un poco más."
CREATING_SLOW_OTHER = "Sigue en marcha. Espera un momento más."
SLOW_AFTER_SECONDS = 10.0
#: past this, a creation that never answered (a restarted server) no longer holds the button
MAKING_MAX_SECONDS = 300.0
READY = "Listo. Revísala y apruébala cuando quieras."
STORIES_TITLE = "Listo: creamos {} historias"
STORIES_TEXT = "Apruébalas una por una, en orden."
FIRST_STORY = "Revisar la historia 1"
STORY = "Historia {}"

# -- contact -------------------------------------------------------------------------------

WHAT_TO_SHOW = "¿Qué quieres mostrar?"
PUBLIC_NOTE = "Lo que marques lo verá todo el mundo."
WHATSAPP = "WhatsApp"
INSTAGRAM = "Instagram"
WEBSITE = "Página web"
NONE = "none"
NONE_LABEL = "Ninguno"
WHICH_WHATSAPP = "WhatsApp · ¿Cuál quieres mostrar?"
WHICH_INSTAGRAM = "Instagram · ¿Cuál quieres mostrar?"
CHOOSE_NUMBER = "Elige qué número mostrar."
CHOOSE_ACCOUNT = "Elige qué cuenta mostrar."
MARK_ONE = "Marca al menos uno."
#: how long «Crear» ignores presses after «Siguiente» painted step 2
ARM_MILLISECONDS = 600
WEBSITE_CHANGED = "Tu página web cambió. Elige de nuevo si quieres mostrarla."
CONNECT_WHATSAPP = "Conectar mi WhatsApp"
CONNECT_INSTAGRAM = "Conectar mi Instagram"
ADD_WEBSITE = "Agregar mi página web"
NO_CONTACT_TITLE = "Todavía no hay cómo contactarte"
NO_CONTACT_TEXT = "Conecta tu WhatsApp o tu Instagram, o agrega tu página web."
CONNECT_NETWORKS = "Conectar mis redes"
CHANGE_SHOWN = "Cambiar lo que sale"
NEXT = "Siguiente"

# -- the menu ------------------------------------------------------------------------------

AVAILABLE_NOTE = "Salen los productos disponibles, con su precio."
MARK_ALL = "Marcar todas"
CLEAR_ALL = "Quitar todas"
MARK_CATEGORY = "Marca al menos una categoría."
TOO_MANY = "Son demasiados productos para una sola publicación. Quita alguna categoría."
#: The only category marked, of several: choosing fewer is no way out.
TOO_MANY_IN_ONE = (
    "La categoría que marcaste tiene demasiados productos para una sola publicación. En "
    "«Galería», deja menos productos en ella o divídela en dos."
)
MENU_TOO_LONG = (
    "Son demasiados productos para una sola publicación. Elige menos categorías y vuelve a crearla."
)
MENU_TOO_LONG_ONE = (
    "Son demasiados productos para una sola publicación. Sepáralos en categorías en "
    "«Galería» y vuelve a crearla."
)
MENU_WARNING_FEED = (
    "La imagen muestra solo nombres y precios. Si un producto tiene una advertencia, "
    "agrégala al texto de la publicación con «Editar texto»."
)
MENU_WARNING_STORY = (
    "La imagen muestra solo nombres y precios. Si un producto tiene una advertencia, "
    "publícalo aparte."
)
NO_PRODUCTS_AVAILABLE = "No hay productos disponibles."

# -- missing data on the list --------------------------------------------------------------

MISSING_HOURS = "Falta. Agrégalo aquí."
MISSING_LOCATION = "Falta. Agrégala aquí."
REVIEW_WHATSAPP = "Revisa la de tu WhatsApp."
MISSING_PAYMENTS = "Faltan. Agrégalas aquí."
PAYMENTS_OFF = "Están apagadas. Actívalas aquí."
MISSING_CONTACT = "Falta. Agrégalo aquí."
MISSING_MENU = "Faltan. Agrégalos aquí."
MISSING_PARAM = "falta"

# -- without a style -----------------------------------------------------------------------

NO_STYLE_TITLE = "Primero, el estilo de tu marca"
NO_STYLE_TEXT = (
    "Estas publicaciones salen con tu logo, tus colores y tu letra. Lo eliges una vez y sirve "
    "para todas."
)
SEE_STYLE = "Ver cómo se vería mi marca"

# -- errors --------------------------------------------------------------------------------

RETRY = "Intentar de nuevo"
NOT_DRAWN = "not_drawn"
OFF = "off"
OFF_TEXT = "Esto no está disponible por ahora."
GO_TO_CREATE = "Ir a Crear publicación"
ADD_HOURS = "Agregar mi horario"
ADD_ADDRESS = "Agregar mi dirección"
ADD_PAYMENT = "Agregar forma de pago"
ADD_PRODUCT = "Agregar un producto"
CHANGE_WEBSITE = "Cambiar mi página web"
GO_TO_GALLERY = "Ir a Galería"
CHOOSE_CATEGORIES = "Elegir categorías"
PAYMENTS_TOO_LONG = (
    "Tus formas de pago no caben en una sola imagen. Apaga las que menos usas o escríbelas en "
    "el texto de una publicación."
)


@dataclass(frozen=True)
class Product:
    category: str
    name: str
    price: Decimal | None
    currency: str


class Method(NamedTuple):
    name: str
    currency: str
    pay_on_delivery: bool


@dataclass(frozen=True)
class Snapshot:
    """What was read for the business on screen."""

    styled: bool
    #: styles ready to be chosen (only read without one)
    options: int = 0
    food: bool = False
    #: the hours in one line, as the images write them
    hours: str = ""
    #: and as this publication lists them
    hours_lines: tuple[str, ...] = ()
    address: str = ""
    whatsapp_address: str = ""
    has_payments: bool = False
    offered: tuple[Method, ...] = ()
    home_currency: str = ""
    phones: tuple[tuple[str, str], ...] = ()  # (id, number)
    accounts: tuple[tuple[str, str], ...] = ()  # (id, user)
    website: str = ""
    products: tuple[Product, ...] = ()  # the ones offered today
    has_products: bool = False  # any, even off or sold out


@dataclass(frozen=True)
class Choice:
    """What the owner chose to show. A network: "" = not answered yet, `NONE` or its id."""

    categories: tuple[str, ...] = ()
    whatsapp: str = ""
    instagram: str = ""
    website: bool = False


def categories_of(products: Sequence[Product]) -> list[str]:
    """In Galería's order (`load_menu` already brings them so)."""
    return list(dict.fromkeys(p.category for p in products))


def _single(candidates: Sequence[tuple[str, str]]) -> str:
    """Marked on entry only when there is one candidate."""
    return candidates[0][0] if len(candidates) == 1 else ""


#: The data of «Contacto» the owner answers about, as `Choice` names them.
CONTACT_KINDS = ("whatsapp", "instagram", "website")


def reconcile(
    choice: Choice, before: Snapshot | None, now: Snapshot, answered: Collection[str] = ()
) -> Choice:
    """The choice after reading again: everything marked on a first read; later, what the
    owner chose stays. What they have not answered takes its default when it changes; what
    they have is never marked for them: what is no longer there is left without answer."""
    categories = categories_of(now.products)
    if before is None:
        return Choice(
            tuple(categories),
            _single(now.phones),
            _single(now.accounts),
            bool(now.website),
        )
    known = categories_of(before.products)
    marked = tuple(
        c
        for c in categories
        if c in choice.categories or (c not in known and "categories" not in answered)
    )

    def network(kind: str, value: str, old: Sequence, new: Sequence) -> str:
        if kind in answered:
            return value if value == NONE or value in dict(new) else ""
        return value if old == new else _single(new)

    if before.website == now.website:
        website = choice.website
    else:
        website = bool(now.website) and "website" not in answered
    return Choice(
        # one category leaves nothing to choose: it is always marked
        tuple(categories) if len(categories) == 1 else marked,
        network("whatsapp", choice.whatsapp, before.phones, now.phones),
        network("instagram", choice.instagram, before.accounts, now.accounts),
        website,
    )


def taken_away(before: Choice, after: Choice, answered: Collection[str]) -> list[str]:
    """What the owner had marked and no longer is."""
    return [
        kind
        for kind in CONTACT_KINDS
        if kind in answered
        and getattr(before, kind) not in ("", NONE, False)
        and getattr(after, kind) in ("", False)
    ]


def contact_choice(choice: Choice, snap: Snapshot) -> ContactChoice:
    def chosen(value: str, candidates: Sequence[tuple[str, str]]) -> UUID | None:
        return UUID(value) if value in dict(candidates) else None

    return ContactChoice(
        chosen(choice.whatsapp, snap.phones),
        chosen(choice.instagram, snap.accounts),
        bool(choice.website and snap.website),
    )


def contact_reason(choice: Choice, snap: Snapshot, pending: Collection[str] = ()) -> str:
    """Why «Siguiente» waits ("" = it does not). `pending`: what was taken away and the owner
    has not answered again."""
    if not choice.whatsapp and (len(snap.phones) > 1 or (snap.phones and "whatsapp" in pending)):
        return CHOOSE_NUMBER
    if not choice.instagram and (
        len(snap.accounts) > 1 or (snap.accounts and "instagram" in pending)
    ):
        return CHOOSE_ACCOUNT
    return "" if contact_choice(choice, snap) else MARK_ONE


def chosen_contacts(choice: Choice, snap: Snapshot) -> list[str]:
    """The values marked, for the summary of step 2."""
    picked = []
    if number := dict(snap.phones).get(choice.whatsapp):
        picked.append(f"{WHATSAPP}: {number}")
    if user := dict(snap.accounts).get(choice.instagram):
        picked.append(f"{INSTAGRAM}: @{user}")
    if choice.website and snap.website:
        picked.append(f"{WEBSITE}: {snap.website}")
    return picked


def chosen_products(choice: Choice, snap: Snapshot) -> list[Product]:
    return [p for p in snap.products if p.category in choice.categories]


def products_count(n: int) -> str:
    return "1 producto" if n == 1 else f"{n} productos"


def unpriced_notice(products: Sequence[Product]) -> str:
    n = sum(1 for p in products if p.price is None)
    if not n:
        return ""
    if n == 1:
        return "1 producto no tiene precio: sale solo con su nombre."
    return f"{n} productos no tienen precio: salen solo con su nombre."


def pages_of(products: Sequence[Product], home: str) -> int:
    """About how many images the menu takes, at the most lines a page holds."""
    dishes = [Dish(p.category, p.name, price_label(p.price, p.currency or home)) for p in products]
    return len(menu_pages(dishes, MENU_CAPACITIES[0]))


def menu_reason(choice: Choice, snap: Snapshot) -> str:
    products = chosen_products(choice, snap)
    if not products:
        return MARK_CATEGORY
    if pages_of(products, snap.home_currency) <= MAX_PAGES:
        return ""
    alone = len(choice.categories) == 1 and len(categories_of(snap.products)) > 1
    return TOO_MANY_IN_ONE if alone else TOO_MANY


def _plain_spaces(text: str) -> str:
    return text.replace("\u00a0", " ")


def payment_names(snap: Snapshot) -> list[str]:
    """What the publication lists: the names, or one line per currency."""
    out: list[str] = []
    for row in payment_rows(snap.offered, snap.home_currency):
        out.extend([f"{row.label}: {', '.join(row.lines)}"] if row.label else row.lines)
    return [_plain_spaces(line) for line in out]


def printed_lines(datum: str, snap: Snapshot) -> list[str]:
    """«Esto sale en la imagen», for the one-screen data."""
    if datum == HOURS:
        return [_plain_spaces(line) for line in snap.hours_lines]
    if datum == LOCATION:
        return [snap.address] if snap.address else []
    if datum == PAYMENTS:
        return payment_names(snap)
    return []


def missing_code(datum: str, snap: Snapshot) -> str:
    """The service's reason when the datum is not there ("" = it is)."""
    present = {
        HOURS: ("no_hours", bool(snap.hours_lines)),
        LOCATION: ("no_address", bool(snap.address)),
        PAYMENTS: ("no_payments", bool(snap.offered)),
        CONTACT: ("no_contact", bool(snap.phones or snap.accounts or snap.website)),
        MENU: ("no_products", bool(snap.products)),
    }
    code, there = present[datum]
    return "" if there else code


def screen_path(datum: str = "") -> str:
    return f"{ROUTE}/{datum}" if datum else ROUTE


def editor_href(view: str, datum: str) -> str:
    return with_query(bvm.ROUTE, dato=view, volver=screen_path(datum))


def connections_href(datum: str = CONTACT) -> str:
    return with_query("/connections", volver=screen_path(datum))


def catalog_href() -> str:
    return with_query("/catalog", volver=screen_path(MENU))


@dataclass(frozen=True)
class Row:
    key: str
    title: str
    icon: str
    line: str
    href: str
    name: str  # what a screen reader says of the whole link
    stale: bvm.StaleNotice
    web_stale: bvm.StaleNotice


def _missing_row(datum: str, snap: Snapshot) -> tuple[str, str]:
    """(line, where it leads)."""
    asked = with_query(screen_path(datum), **{MISSING_PARAM: "1"})
    if datum == HOURS:
        return MISSING_HOURS, asked
    if datum == LOCATION:
        return REVIEW_WHATSAPP if snap.whatsapp_address else MISSING_LOCATION, asked
    if datum == PAYMENTS:
        return PAYMENTS_OFF if snap.has_payments else MISSING_PAYMENTS, asked
    if datum == CONTACT:
        return MISSING_CONTACT, screen_path(datum)
    if snap.has_products:
        return NO_PRODUCTS_AVAILABLE, catalog_href()
    return MISSING_MENU, new_product_href(screen_path(MENU))


def _present_line(datum: str, snap: Snapshot) -> str:
    if datum == HOURS:
        return snap.hours or "; ".join(printed_lines(HOURS, snap))
    if datum == LOCATION:
        return snap.address
    if datum == PAYMENTS:
        return " · ".join(method.name for method in snap.offered)
    if datum == CONTACT:
        kinds = ((WHATSAPP, snap.phones), (INSTAGRAM, snap.accounts), (WEBSITE, snap.website))
        return " · ".join(label for label, there in kinds if there)
    return products_count(len(snap.products))


#: How each kind of old data (`business_info.stale`) is named, on every warning.
OLD_DATA = {
    "hours": "tu horario anterior",
    "location": "tu dirección anterior",
    "payment": "tus formas de pago anteriores",
    "contact": "un contacto que ya cambiaste",
    "website": "tu página web anterior",
    "products": "nombres o precios que ya cambiaste",
    "price": "un precio que ya no es el de hoy",
}
SEVERAL_OLD = "datos que ya cambiaste"
#: and the screen that makes a new publication with today's
DATUM_OF_KIND = {
    "hours": HOURS,
    "location": LOCATION,
    "payment": PAYMENTS,
    "contact": CONTACT,
    "website": CONTACT,
    "products": MENU,
}


def old_notice(shown: str, counts: StaleCounts) -> bvm.StaleNotice:
    """Under a row: unpublished posts that show the old datum, with their links."""
    total = counts.total
    if not total:
        return bvm.StaleNotice()
    one = total == 1
    text = (
        f"{total} {'publicación' if one else 'publicaciones'} sin publicar "
        f"{'muestra' if one else 'muestran'} {shown}. "
        f"{'Revísala antes de que salga' if one else 'Revísalas antes de que salgan'}. "
        "Crear una nueva no quita la anterior."
    )
    links = bvm.stale_notice(
        "", week=counts.week, pending=counts.pending, approved=counts.approved
    ).links
    return bvm.StaleNotice(text, links)


def rows(snap: Snapshot, stale: StalePieces) -> list[Row]:
    old = {
        HOURS: old_notice(OLD_DATA["hours"], stale.hours),
        LOCATION: old_notice(OLD_DATA["location"], stale.location),
        PAYMENTS: old_notice(OLD_DATA["payment"], stale.payment),
        CONTACT: old_notice(OLD_DATA["contact"], stale.contact),
        MENU: old_notice(OLD_DATA["products"], stale.products),
    }
    out = []
    for datum in DATA:
        if missing_code(datum, snap):
            line, href = _missing_row(datum, snap)
        else:
            line, href = _present_line(datum, snap), screen_path(datum)
        title = ROW_TITLES[datum]
        if datum == MENU and not snap.food:
            title = PRODUCTS_ROW_TITLE
        out.append(
            Row(
                datum,
                title,
                ICONS[datum],
                line,
                href,
                f"{title}: {line}",
                old[datum],
                old_notice(OLD_DATA["website"], stale.website)
                if datum == CONTACT
                else bvm.StaleNotice(),
            )
        )
    return out


@dataclass(frozen=True)
class Action:
    """A button under an error: a link, or an event of the screen (`retry`, `choose`)."""

    label: str
    href: str = ""
    event: str = ""


def error_actions(code: str, datum: str, *, one_category: bool = False) -> list[Action]:
    address = editor_href(bvm.VIEW_ADDRESS, datum)
    hours = editor_href(bvm.VIEW_HOURS, datum)
    payments = editor_href(bvm.VIEW_PAYMENTS, datum)
    web = editor_href(bvm.VIEW_WEBSITE, datum)
    gallery = Action(GO_TO_GALLERY, href=catalog_href())
    choose = Action(CHANGE_SHOWN, event="choose")
    table = {
        NOT_DRAWN: [Action(RETRY, event="retry")],
        OFF: [Action(GO_TO_CREATE, href=CREATE_ROUTE)],
        "no_hours": [Action(ADD_HOURS, href=hours)],
        "no_address": [Action(ADD_ADDRESS, href=address)],
        "no_payments": [Action(ADD_PAYMENT, href=payments)],
        "no_contact": [
            Action(CONNECT_NETWORKS, href=connections_href(datum)),
            Action(ADD_WEBSITE, href=web),
        ],
        "no_products": [Action(ADD_PRODUCT, href=new_product_href(screen_path(MENU)))],
        "too_long": [Action(CHANGE_LABELS[LOCATION], href=address)],
        "missing_characters": [Action(CHANGE_LABELS[LOCATION], href=address)],
        "hours_too_long": [Action(CHANGE_LABELS[HOURS], href=hours)],
        "payment_name": [Action(CHANGE_LABELS[PAYMENTS], href=payments)],
        "payments_symbol": [Action(CHANGE_LABELS[PAYMENTS], href=payments)],
        "payments_too_long": [Action(CHANGE_LABELS[PAYMENTS], href=payments)],
        "contact_too_long": [Action(CHANGE_WEBSITE, href=web)],
        "contact_symbol_website": [choose],
        "contact_symbol_instagram": [choose],
        "contact_gone": [choose],
        "contact_choose": [choose],
        "menu_currency": [gallery],
        "menu_name": [gallery],
        "menu_category_symbol": [gallery],
        "menu_symbol": [gallery],
        "menu_too_long": [gallery if one_category else Action(CHOOSE_CATEGORIES, event="choose")],
    }
    return table.get(code, [Action(RETRY, event="retry")])


def error_text(code: str, name: str = "", *, one_category: bool = False) -> str:
    """What the owner reads: the screen's own words, else the service's."""
    if code == OFF:
        return OFF_TEXT
    if code == "payments_too_long":
        return PAYMENTS_TOO_LONG
    if code == "menu_too_long":
        return MENU_TOO_LONG_ONE if one_category else MENU_TOO_LONG
    return REFUSALS.get(code, REFUSALS[NOT_DRAWN]).format(name=name)
