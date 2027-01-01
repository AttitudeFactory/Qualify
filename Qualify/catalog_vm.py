"""View models of the product catalog screen (/catalog) — pure, no Reflex, no DB.

Same custody rule as `creative_vm`: the state holds only these frozen dataclasses of
plain strings and ints, never `ProductRecord`/`MediaRecord` (whose `UUID`/`Decimal`
fields a Reflex var cannot carry). Everything the screen prints is pre-formatted here,
so the page has no formatting logic of its own and the formatting is unit-tested.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Protocol
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from uuid import UUID

from qualify_shared import money

from .chat_settings_vm import CLOSED_TITLE, SETTINGS_CLOSED_ROUTE
from .nav_url import WHATSAPP_CHATS_HREF

#: What the upload zone accepts: photos of any type the normalizer reads, and the two
#: phone video containers (`qualify_creative.video.normalize` transcodes both to H.264).
MEDIA_ACCEPT: dict[str, list[str]] = {
    "image/*": [".png", ".jpg", ".jpeg", ".webp", ".heic", ".heif"],
    "video/mp4": [".mp4", ".m4v"],
    "video/quicktime": [".mov"],
}


# -- the optional price (m-24803289) ---------------------------------------------------
#: What the select shows when the product carries no currency. A real choice, not a
#: placeholder: a price with no currency prints as the bare number, never as a guessed
#: one. Radix refuses an empty option value, hence a word instead of "".
NO_CURRENCY = "Sin moneda"
#: The ISO codes the catalog offers. The first five are the ones `price_label` knows a
#: symbol for; the rest print as "89990 CLP", which is still exact.
CURRENCY_CODES: tuple[str, ...] = ("USD", "UYU", "COP", "VES", "EUR", "CLP", "ARS", "MXN", "PEN")
CURRENCY_OPTIONS: tuple[str, ...] = (NO_CURRENCY, *CURRENCY_CODES)

#: m-24842974: a currency reads by its name, the code only in brackets. The four of the
#: markets Qualify serves come first; the rest wait under «Otra moneda».
MAIN_CURRENCIES: tuple[tuple[str, str], ...] = tuple(
    (code, money.currency_name(code)) for code in ("COP", "VES", "USD", "UYU")
)
OTHER_CURRENCIES: tuple[tuple[str, str], ...] = tuple(
    (code, money.currency_name(code)) for code in ("EUR", "CLP", "ARS", "MXN", "PEN")
)
OTHER_CURRENCY_GROUP = "Otra moneda"
_CURRENCY_NAMES: dict[str, str] = dict(MAIN_CURRENCIES + OTHER_CURRENCIES)


def currency_choice(code: str) -> str:
    """The stored code as the select shows it."""
    return code or NO_CURRENCY


def currency_name(code: str) -> str:
    """«Pesos colombianos (COP)» for "COP"; «Sin moneda» for none; an unknown code as-is."""
    clean = (code or "").strip().upper()
    if not clean:
        return NO_CURRENCY
    return _CURRENCY_NAMES.get(clean, clean)


def business_default_currency(code: str | None) -> str:
    """The business's own currency (`tenants.currency`, set at signup) as the form's
    starting choice — "" when it is one the catalog does not offer."""
    clean = (code or "").strip().upper()
    return clean if clean in CURRENCY_CODES else ""


def currency_from_choice(choice: str) -> str:
    """What the select chose, as the code to store ("" for «Sin moneda»)."""
    clean = (choice or "").strip()
    if not clean or clean == NO_CURRENCY:
        return ""
    return clean.upper() if clean.upper() in CURRENCY_CODES else ""


#: What `Numeric(12, 2)` holds: ten digits before the decimal point.
_MAX_PRICE = Decimal("9999999999.99")
_PLAIN = re.compile(r"^\d+$")
_DECIMAL = re.compile(r"^\d+[.,]\d{1,2}$")
_GROUPED = re.compile(r"^\d{1,3}(?P<sep>[.,])\d{3}(?:(?P=sep)\d{3})*$")
_MIXED = re.compile(r"^\d{1,3}([.,])\d{3}(?:\1\d{3})*([.,])\d{1,2}$")

PRICE_NOT_A_NUMBER = (
    "El precio no se entiende. Escríbelo solo con dígitos, por ejemplo 89990 o 1999,90."
)
PRICE_NOT_POSITIVE = "El precio debe ser mayor que cero."
PRICE_TOO_BIG = "Ese precio es demasiado grande."


def _amount_text(amount: Decimal | None) -> str:
    """The stored amount as the form shows it: "89990", "1999.9", "" when there is none."""
    if amount is None:
        return ""
    return f"{amount:.2f}".rstrip("0").rstrip(".")


def parse_price_input(text: str) -> Decimal | None:
    """What the operator typed, as an exact amount — or `None` when the field is empty.

    The whole point of the field is that the piece prints the catalog's price and never
    an invented one, so anything this cannot read EXACTLY is refused with a message
    instead of guessed: a three-digit group after the separator is thousands ("89.990"
    is 89990), one or two digits are decimals ("1999,90"), and a mixed form must use
    two different separators ("1.234,56"). Raises `ValueError` with the operator's
    sentence.
    """
    clean = (text or "").strip()
    for symbol in ("$", "€", "Bs.", "Bs"):
        if clean.startswith(symbol):
            clean = clean[len(symbol) :].strip()
    clean = clean.replace(" ", "")
    if not clean:
        return None
    if _PLAIN.match(clean):
        raw = clean
    elif _DECIMAL.match(clean):
        raw = clean.replace(",", ".")
    elif _MIXED.match(clean) and "," in clean and "." in clean:
        # "1.234,56" and "1,234.56": the LAST separator is the decimal point, and the
        # two must differ — "1.234.56" stays ambiguous and is refused below.
        decimal_sep = "," if clean.rfind(",") > clean.rfind(".") else "."
        thousands = "." if decimal_sep == "," else ","
        raw = clean.replace(thousands, "").replace(decimal_sep, ".")
    elif _GROUPED.match(clean):
        raw = clean.replace(".", "").replace(",", "")
    else:
        raise ValueError(PRICE_NOT_A_NUMBER)
    try:
        amount = Decimal(raw)
    except InvalidOperation:
        raise ValueError(PRICE_NOT_A_NUMBER) from None
    if amount <= 0:
        raise ValueError(PRICE_NOT_POSITIVE)
    if amount > _MAX_PRICE:
        raise ValueError(PRICE_TOO_BIG)
    return amount.quantize(Decimal("0.01"))


# -- the optional stock (m-25379651) ------------------------------------------------------
STOCK_NEGATIVE = "Escribe un número igual o mayor que cero."
STOCK_NOT_WHOLE = "Escribe un número entero, sin decimales. Ej.: 12."
STOCK_TOO_BIG = "Ese número es muy grande. Revísalo."
_MAX_STOCK = 2_147_483_647  # what the `integer` column holds


def parse_stock_input(text: str) -> int | None:
    """«Disponibles» as a whole number, or `None` when the field is empty (the business
    does not track it). Raises `ValueError` with the owner's sentence."""
    clean = (text or "").strip()
    if not clean:
        return None
    if clean.startswith("-") and clean[1:].replace(",", "").replace(".", "").isdigit():
        raise ValueError(STOCK_NEGATIVE)
    if not _PLAIN.match(clean):
        raise ValueError(STOCK_NOT_WHOLE)
    if int(clean) > _MAX_STOCK:
        raise ValueError(STOCK_TOO_BIG)
    return int(clean)


# -- «Agregar producto» in three steps (m-24842974) --------------------------------------
#: The photo first, then the name, then what to do with it. Indexes of `NEW_PRODUCT_STEPS`.
STEP_PHOTO, STEP_NAME, STEP_DONE = 0, 1, 2
NEW_PRODUCT_STEPS: tuple[str, ...] = ("La foto", "El nombre", "Listo")
NEW_PRODUCT_STEP_ICONS: tuple[str, ...] = ("camera", "pencil-line", "check")
NEW_PRODUCT_STEP_TITLES: tuple[str, ...] = (
    "Muestra cómo se ve tu producto",
    "¿Cómo se llama?",
    "Listo",
)
MISSING_PHOTO = "Falta la foto"


def step_counter(step: int) -> str:
    """«Paso 2 de 3» — the step clamped into range."""
    total = len(NEW_PRODUCT_STEPS)
    return f"Paso {min(max(int(step), 0), total - 1) + 1} de {total}"


def steps_done(step: int) -> list[bool]:
    """What the stepper draws as checked: every step before the current one."""
    return [index < int(step) for index in range(len(NEW_PRODUCT_STEPS))]


#: The formats only show up when a file is refused (m-24842974: never on the main path).
MEDIA_NOT_ACCEPTED = "Ese archivo no es una foto ni un video. Prueba con otra foto de tu galería."
MEDIA_TOO_MANY = "Puedes subir hasta 12 fotos o videos por producto. Elige menos."
MEDIA_TOO_BIG = "Ese archivo es demasiado pesado. Prueba con otra foto o un video más corto."


#: Caddy refuses any request to `/_upload*` past this many bytes (`request_body
#: max_size 520MB`, PR #495, decimal like Caddy's `MB`). One drop is ONE request with
#: every file in it, so the whole choice must fit — a 413 from Caddy would reach no
#: handler and the owner would read nothing.
MAX_UPLOAD_REQUEST_BYTES = 520_000_000
#: What the files themselves may add up to: the cap less room for the multipart
#: envelope (boundaries, headers, the bound arguments).
UPLOAD_REQUEST_BUDGET = MAX_UPLOAD_REQUEST_BYTES - 5_000_000
TOO_MUCH_AT_ONCE = "Esos videos pesan mucho para subirlos juntos. Súbelos uno por uno."
#: One file alone over the cap: the together-upload sentence would be a dead end.
ONE_TOO_HEAVY = "Ese video es muy pesado. Prueba con uno más corto."


def picked_bytes(picked: Sequence[object]) -> int:
    """The total size of the files just chosen (`[{name, size}]` from the browser)."""
    total = 0
    for row in picked or ():
        if isinstance(row, dict):
            try:
                total += max(0, int(row.get("size") or 0))
            except (TypeError, ValueError):
                continue
    return total


def too_much_at_once(picked: Sequence[object]) -> bool:
    """The choice would not fit in one upload request (Caddy's 520 MB): refuse it
    BEFORE sending, with `TOO_MUCH_AT_ONCE`."""
    return picked_bytes(picked) > UPLOAD_REQUEST_BUDGET


def too_much_text(picked: Sequence[object]) -> str:
    """The sentence for a choice over the cap: «uno por uno» for several files, «muy
    pesado» for one (uploading it alone would not help)."""
    files = [row for row in picked or () if isinstance(row, dict)]
    return ONE_TOO_HEAVY if len(files) <= 1 else TOO_MUCH_AT_ONCE


def rejection_message(rejected: Sequence[object]) -> str:
    """The owner's sentence for files the upload zone refused (react-dropzone's
    `fileRejections`: `{"file": …, "errors": [{"code": …}]}` each)."""
    codes: set[str] = set()
    for row in rejected or ():
        errors = row.get("errors", []) if isinstance(row, dict) else []
        for error in errors or ():
            if isinstance(error, dict):
                codes.add(str(error.get("code", "")))
    if "too-many-files" in codes:
        return MEDIA_TOO_MANY
    if "file-too-large" in codes:
        return MEDIA_TOO_BIG
    return MEDIA_NOT_ACCEPTED


class _MediaLike(Protocol):
    id: object
    media_type: str
    object_key: str
    filename: str
    width: int | None
    height: int | None
    duration_sec: float | None
    is_primary: bool
    position: int


class _ProductLike(Protocol):
    id: object
    name: str
    slug: str
    description: str
    price_amount: Decimal | None
    price_currency: str
    price_label: str
    category: str
    stock_qty: int | None
    media: Sequence[_MediaLike]

    @property
    def primary_photo_key(self) -> str | None: ...

    @property
    def photo_count(self) -> int: ...

    @property
    def video_count(self) -> int: ...


#: «Productos» and its «Ya no se ofrecen» button: the page draws them, the state moves
#: the focus there once the card or editor that had it is gone.
PRODUCTS_ID = "q-catalog-products"
RETIRED_FILTER_ID = "q-catalog-retired"
#: m-25418627: the blocks «Más opciones» scrolls to, and its words.
GALLERY_SECTION_ID = "q-catalog-media"
WHATSAPP_BLOCK_ID = "q-catalog-whatsapp"
MORE_OPTIONS = "Más opciones"
GO_TO_MEDIA = "Ir a fotos y videos de tu negocio"
GO_TO_WHATSAPP = "Ir a tus productos en WhatsApp"
WHATSAPP_REGION_LABEL = "Tus productos en WhatsApp"


@dataclass(frozen=True)
class ProductMediaVM:
    media_id: str
    media_type: str  # "image" | "video"
    key: str  # upload-store key, resolved by the page with `rx.get_upload_url`
    filename: str
    is_primary: bool
    position: int
    #: "7 s" for a clip; "" for a photo (pixel sizes mean nothing to the owner,
    #: m-24842971) or when unknown.
    meta_label: str
    #: A clip's length in ms (0 for a photo or unknown): «Elegir para una publicación»
    #: says it to screen readers (CM-5).
    duration_ms: int = 0


@dataclass(frozen=True)
class ProductVM:
    product_id: str
    name: str
    slug: str
    description: str
    # The price came back as an OPTIONAL field (m-24803289): «Variaciones» prints the
    # catalog's exact price on the piece, and a product with none shows none. It was
    # dropped from this screen on 2026-10-19 while stored prices stayed in the DB, so a
    # product that kept one shows it again here instead of staying invisible.
    #: Formatted for reading ("$89990", "89990 CLP") — "" when the product has no price.
    price_label: str
    #: The raw amount for the edit form ("89990") — "" when there is none.
    price_amount: str
    #: ISO code as stored ("CLP"); "" when the product carries no currency.
    price_currency: str
    category: str
    primary_photo_key: str  # "" when the product has no photo yet
    photo_count: int
    video_count: int
    counts_label: str  # "3 fotos · 1 video"
    media: tuple[ProductMediaVM, ...] = ()
    #: «Disponibles» for the edit form ("12"); "" when the business does not track it.
    stock_qty: str = ""
    #: False = «Ya no se ofrece» (m-25420210).
    is_active: bool = True


def counts_label(photo_count: int, video_count: int) -> str:
    """ "3 fotos · 1 video"; the zero side is dropped; «Falta la foto» when both are zero
    (m-24842974: the product exists, and the words say what it still needs)."""
    parts: list[str] = []
    if photo_count:
        parts.append("1 foto" if photo_count == 1 else f"{photo_count} fotos")
    if video_count:
        parts.append("1 video" if video_count == 1 else f"{video_count} videos")
    return " · ".join(parts) if parts else MISSING_PHOTO


def media_meta_label(
    media_type: str, width: int | None, height: int | None, duration_sec: float | None
) -> str:
    """The note after «Video ·»: its length. Photos carry none — «Foto · 1080×1350» read
    as jargon (m-24842971); `width`/`height` stay in the signature for a future «se verá
    borrosa» warning."""
    if media_type == "video" and duration_sec is not None:
        return f"{round(duration_sec)} s"
    return ""


def build_media_vm(media: _MediaLike) -> ProductMediaVM:
    return ProductMediaVM(
        media_id=str(media.id),
        media_type=media.media_type,
        key=media.object_key,
        filename=media.filename,
        is_primary=media.is_primary,
        position=media.position,
        meta_label=media_meta_label(
            media.media_type, media.width, media.height, media.duration_sec
        ),
        duration_ms=int(round((media.duration_sec or 0) * 1000))
        if media.media_type == "video"
        else 0,
    )


def build_product_vm(product: _ProductLike) -> ProductVM:
    """A `ProductRecord` (or anything with its shape) as the screen's row."""
    return ProductVM(
        product_id=str(product.id),
        name=product.name,
        slug=product.slug,
        description=product.description,
        price_label=product.price_label,
        price_amount=_amount_text(product.price_amount),
        price_currency=product.price_currency or "",
        stock_qty="" if product.stock_qty is None else str(product.stock_qty),
        category=product.category,
        primary_photo_key=product.primary_photo_key or "",
        photo_count=product.photo_count,
        video_count=product.video_count,
        counts_label=counts_label(product.photo_count, product.video_count),
        is_active=product.is_active,
        media=tuple(build_media_vm(m) for m in sorted(product.media, key=lambda m: m.position)),
    )


# -- leaving the editor (m-24842976) ----------------------------------------------------

#: The query parameter that gives an open product its own address (N5):
#: `/catalog?producto=<id>`. The phone's «atrás» drops it and closes the editor.
PRODUCT_QUERY = "producto"
LEAVE_TITLE = "¿Salir sin guardar?"
LEAVE_STAY = "Seguir editando"
LEAVE_SAVE = "Guardar y salir"
LEAVE_DISCARD = "Salir sin guardar"


def leave_description(product_name: str) -> str:
    """«Los cambios de «Shawarma mixto» se van a perder.»"""
    return f"Los cambios de «{product_name.strip()}» se van a perder."


def _same_price(typed: str, stored: str) -> bool:
    """«12,5» and «12.50» are the same price: compare the parsed amounts when both
    parse, the trimmed text otherwise (a half-typed price IS a change)."""
    typed, stored = (typed or "").strip(), (stored or "").strip()
    if typed == stored:
        return True
    try:
        return parse_price_input(typed) == parse_price_input(stored)
    except ValueError:
        return False


def editor_is_dirty(
    product: ProductVM | None,
    *,
    name: str,
    description: str,
    category: str,
    price: str,
    currency: str,
    stock: str,
) -> bool:
    """True when the editor holds something the stored product does not: closing it
    now would lose it. Whitespace at the ends never counts (the save strips it)."""
    if product is None:
        return False
    return (
        name.strip() != product.name.strip()
        or description.strip() != product.description.strip()
        or category.strip() != product.category.strip()
        or not _same_price(price, product.price_amount)
        or (currency or "") != (product.price_currency or "")
        or stock.strip() != product.stock_qty
    )


# -- the main photo and removing media (m-24842977) -----------------------------------

#: The two tile actions, as words on the button (never only an icon).
MAKE_PRIMARY = "Hacer principal"
REMOVE_MEDIA = "Quitar"
REMOVE_CONFIRM = "Sí, quitar"
REMOVE_STAY = "Cancelar"


def remove_media_title(media_type: str) -> str:
    """«¿Quitar esta foto?» / «¿Quitar este video?»."""
    return "¿Quitar este video?" if media_type == "video" else "¿Quitar esta foto?"


def remove_media_description(
    media_type: str, *, is_primary: bool, has_other_photo: bool = False
) -> str:
    """What happens after «Sí, quitar», in the owner's words. When the main photo goes,
    the next photo takes its place (`CatalogService.remove_media` promotes it); when it
    was the only photo, the product is left without one, and we say so plainly."""
    what = "Este video" if media_type == "video" else "Esta foto"
    text = f"{what} ya no se usará para crear publicaciones. Las que ya hiciste no cambian."
    if is_primary and media_type != "video":
        if has_other_photo:
            text += " La siguiente foto pasa a ser la principal."
        else:
            text += " Tu producto quedará sin foto hasta que subas otra."
    return text


def product_count_label(total: int, missing_photo: int) -> str:
    """«3 productos · 1 sin foto»; the second half only when some product has no photo."""
    label = "1 producto" if total == 1 else f"{total} productos"
    if missing_photo > 0:
        label += f" · {missing_photo} sin foto"
    return label


def missing_photo_filter_label(missing_photo: int, *, active: bool) -> str:
    """The button that narrows the list to the products still without a photo."""
    if active:
        return "Ver todos los productos"
    return "Ver el que no tiene foto" if missing_photo == 1 else f"Ver los {missing_photo} sin foto"


def missing_photo_suggestion_text(missing_photo: int) -> str:
    """The «Fotos que faltan» card of «Qualify te sugiere»: how many, and why it matters."""
    if missing_photo == 1:
        return "1 producto no tiene foto. Súbele una para poder crear publicaciones con él."
    return (
        f"{missing_photo} productos no tienen foto. Súbeles una para poder crear "
        "publicaciones con ellos."
    )


def products_to_show(products: Sequence[ProductVM], *, only_missing_photo: bool) -> list[ProductVM]:
    """The grid's rows: all of them, or only those with no photo yet."""
    if not only_missing_photo:
        return list(products)
    return [p for p in products if p.photo_count == 0]


# -- «Crear publicación con este producto» (m-24842972, PRODUCTOS-1) --------------------
#: The query parameter `/create` reads to open with a catalog product already chosen.
CREATE_PRODUCT_PARAM = "producto"
#: Why the button is off on a product with no photo: said under it, never hover-only.
NEEDS_PHOTO_REASON = "Primero súbele una foto"
#: What the editor says under the button while the product's photos are still saving.
SAVING_PHOTOS_REASON = "Guardando sus fotos…"


def can_create_with_product(photo_count: int) -> bool:
    """Whether the button is on (also takes the screen's var): a product needs a photo."""
    return photo_count > 0


def create_with_product_href(product_id: str) -> str:
    """`/create?producto=<id>` — the generator opens with this product chosen (N3)."""
    return f"/create?{CREATE_PRODUCT_PARAM}={product_id}"


def product_id_from_query(params: object) -> str:
    """The product `?producto=` names, as a canonical UUID string — or "" when it is
    missing or not a UUID. Whether it is THIS business's product is not decided here:
    the generator only picks it if the tenant's own catalog (read under RLS) lists it,
    so another tenant's id or a deleted one is ignored without an error."""
    getter = getattr(params, "get", None)
    raw = getter(CREATE_PRODUCT_PARAM, "") if callable(getter) else ""
    if isinstance(raw, list | tuple):
        raw = raw[0] if raw else ""
    text = str(raw or "").strip()
    if not text:
        return ""
    try:
        return str(UUID(text))
    except ValueError:
        return ""


# -- «Agregar producto» from Crear / Variaciones, and back (m-24842973, PRODUCTOS-2, N4) --
#: `/catalog?nuevo=1` opens with the «Agregar producto» form already open.
NEW_PRODUCT_PARAM = "nuevo"
#: `/catalog?volver=<ruta>`: where the owner came from, to go back with the product.
RETURN_PARAM = "volver"
#: Where the generator's «Agregar producto» comes back to.
CREATE_RETURN_PATH = "/create"
#: The query parameter `/create` reads to reopen on one of its modes.
CREATE_MODE_PARAM = "modo"
#: `?modo=` value that reopens Variaciones (a mode of the generator, not a route).
VARIATIONS_MODE = "variaciones"
#: Where Variaciones' «Agregar producto» comes back to.
VARIATIONS_RETURN_PATH = f"{CREATE_RETURN_PATH}?{CREATE_MODE_PARAM}={VARIATIONS_MODE}"
#: `?modo=` value that reopens «Ideas de videos» (R7, m-24854854: UX review 4).
IDEAS_MODE = "ideas"
#: Where the brand page sends the owner back to after choosing accounts for the ideas.
IDEAS_RETURN_PATH = f"{CREATE_RETURN_PATH}?{CREATE_MODE_PARAM}={IDEAS_MODE}"
#: The way back to the ideas says where it leads (N7), after a «‹».
IDEAS_RETURN_LABEL = "Ideas de videos"
#: m-25017173: a WhatsApp chat's «Crear para esta temporada» sends the owner to Tu marca
#: with this way back; it says where it leads (N7). m-25029799: the chats are attended in
#: «Por responder», narrowed to WhatsApp (WhatsApp's own list is gone).
CHATS_RETURN_PATH = WHATSAPP_CHATS_HREF
#: The retired list's path (`/whatsapp?tab=chats`), which redirects to `CHATS_RETURN_PATH`.
_OLD_CHATS_PATH = "/whatsapp"
CHATS_RETURN_LABEL = "Volver a Por responder"
#: The brand page's `?seccion=` value that opens «Negocios parecidos al tuyo»: where the
#: owner chooses the accounts that inspire them and runs the search that tells Qualify
#: what the business sells (the reels check's brief).
BRAND_SECTION_PARAM = "seccion"
REFERENTES_SECTION = "referentes"
#: The brand page's route.
BRAND_KIT_PATH = "/brand/kit"
#: «¿Cómo se vería tu marca?» (m-25042557), and the way back to it from Tu marca's logo.
BRAND_STYLE_PATH = "/brand/kit/estilo"
STYLE_RETURN_LABEL = "Volver a tu estilo"
#: What «Agregar producto» says from Crear and Variaciones.
ADD_PRODUCT_LABEL = "Agregar producto"
#: The «Listo» button (and the editor's) when the owner came from a publication.
RETURN_LABEL = "Volver a tu publicación"
#: Said above the form while the owner is adding a product for a publication.
RETURN_HINT = "Guárdalo con su foto y vuelve a tu publicación con él ya elegido."
#: The form's only way out while returning (it replaces «Cancelar»): names where it
#: leads (N7) and that nothing is added.
RETURN_WITHOUT_LABEL = "Volver a tu publicación sin agregar"
#: `/catalog` itself is never a way back: the round trip would never end.
_NO_RETURN_TO = "/catalog"
_MAX_RETURN_LENGTH = 300


def _first_param(params: object, name: str) -> str:
    getter = getattr(params, "get", None)
    raw = getter(name, "") if callable(getter) else ""
    if isinstance(raw, list | tuple):
        raw = raw[0] if raw else ""
    return str(raw or "").strip()


def safe_return_path(raw: object) -> str:
    """The `?volver=` route when it is one of the app's own — a path that starts with
    ONE «/», with no scheme, no host, no backslash and no control character — else "".
    That keeps «Volver a tu publicación» from ever leading off Qualify (an open
    redirect): `https://…`, `//otro.sitio`, `/\\otro.sitio` and `javascript:` are all
    refused, and so is `/catalog` itself."""
    text = str(raw or "").strip()
    if not text or len(text) > _MAX_RETURN_LENGTH:
        return ""
    if not text.startswith("/") or text.startswith("//") or "\\" in text:
        return ""
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in text):
        return ""
    parts = urlsplit(text)
    if parts.scheme or parts.netloc or parts.fragment:
        return ""
    path = parts.path.rstrip("/")
    if path == _NO_RETURN_TO or path.startswith(f"{_NO_RETURN_TO}/"):
        return ""
    return text


def return_path_from_query(params: object) -> str:
    """`?volver=` read from the router's query parameters, already made safe."""
    return safe_return_path(_first_param(params, RETURN_PARAM))


def opens_new_product_form(params: object) -> bool:
    """`?nuevo=1`: the catalog opens with the «Agregar producto» form open."""
    return _first_param(params, NEW_PRODUCT_PARAM) == "1"


def new_product_href(return_to: str) -> str:
    """`/catalog?nuevo=1&volver=<ruta>` — «Agregar producto» from another screen (N4)."""
    query = {NEW_PRODUCT_PARAM: "1"}
    safe = safe_return_path(return_to)
    if safe:
        query[RETURN_PARAM] = safe
    return f"/catalog?{urlencode(query)}"


def return_with_product_href(return_to: str, product_id: str) -> str:
    """The way back with the new product chosen: `<ruta>` plus `producto=<id>`, any
    query the route already had (`modo=variaciones`) kept. "" when the route is not
    one of the app's own."""
    safe = safe_return_path(return_to)
    if not safe or not product_id:
        return safe
    parts = urlsplit(safe)
    query = [(k, v) for k, v in parse_qsl(parts.query) if k != CREATE_PRODUCT_PARAM]
    query.append((CREATE_PRODUCT_PARAM, product_id))
    return urlunsplit(("", "", parts.path, urlencode(query), ""))


def create_mode_from_query(params: object) -> str:
    """`?modo=` on `/create`: VARIATIONS_MODE, IDEAS_MODE or "" (anything else is ignored)."""
    mode = _first_param(params, CREATE_MODE_PARAM)
    return mode if mode in (VARIATIONS_MODE, IDEAS_MODE) else ""


def brand_referentes_href(return_to: str) -> str:
    """`/brand/kit?seccion=referentes&volver=<ruta>` — «Negocios parecidos al tuyo» opened
    from another screen, with the way back (N4, N7)."""
    query = {BRAND_SECTION_PARAM: REFERENTES_SECTION}
    safe = safe_return_path(return_to)
    if safe:
        query[RETURN_PARAM] = safe
    return f"{BRAND_KIT_PATH}?{urlencode(query)}"


def return_label_for(return_to: str) -> str:
    """What the way back says: «Ideas de videos» when it leads to the ideas, «Volver a
    tus chats» when it leads to the chats of «Por responder» (m-25017173, m-25029799),
    «Volver a tu estilo» to the brand's proposed styles (m-25042557), else the
    publication's «Volver a tu publicación»."""
    parts = urlsplit(return_to)
    if parts.path == BRAND_STYLE_PATH:
        return STYLE_RETURN_LABEL
    chats = urlsplit(CHATS_RETURN_PATH)
    tabs = [v for k, v in parse_qsl(parts.query) if k == "tab"]
    if parts.path == chats.path and tabs == [v for k, v in parse_qsl(chats.query) if k == "tab"]:
        return CHATS_RETURN_LABEL
    if parts.path == _OLD_CHATS_PATH and tabs == ["chats"]:
        return CHATS_RETURN_LABEL  # an old `?volver=` to WhatsApp's list: it redirects there
    modes = [v for k, v in parse_qsl(parts.query) if k == CREATE_MODE_PARAM]
    if parts.path == CREATE_RETURN_PATH and modes == [IDEAS_MODE]:
        return IDEAS_RETURN_LABEL
    return RETURN_LABEL


_PLACE_BY_LABEL = {
    STYLE_RETURN_LABEL: "Tu estilo",
    CHATS_RETURN_LABEL: "Por responder",
    IDEAS_RETURN_LABEL: "Ideas de videos",
    RETURN_LABEL: "Tu publicación",
}


#: `data_post_vm.ROUTE` and `TITLE`, repeated because that module imports this one
#: (`test_back_link.py` keeps them equal).
_DATA_POST_PATH = "/create/datos"
_DATA_POST_PLACE = "Horario, menú y más"


def return_place_for(return_to: str) -> str:
    """The name of the place a `?volver=` leads to, for a `ui.back_link` (§12.2): the one
    of `return_label_for`, plus the two places it would call a publication."""
    path = urlsplit(return_to).path
    if path == _DATA_POST_PATH or path.startswith(f"{_DATA_POST_PATH}/"):
        return _DATA_POST_PLACE
    if path == SETTINGS_CLOSED_ROUTE:
        return CLOSED_TITLE
    return _PLACE_BY_LABEL[return_label_for(return_to)]


def scroll_to(element_id: str, *, focus: bool = False) -> str:
    """Scroll to ``element_id``. With ``focus`` it also takes the focus there, after a
    delay: a menu that closes hands the focus back to its trigger first."""
    move = (
        f"const el = document.getElementById('{element_id}'); if (!el) return;"
        " const calm = window.matchMedia('(prefers-reduced-motion: reduce)').matches;"
        " el.scrollIntoView({behavior: calm ? 'auto' : 'smooth', block: 'start'});"
    )
    if not focus:
        return f"(() => {{ {move} }})()"
    take = "el.tabIndex = -1; el.focus({preventScroll: true});"
    return f"setTimeout(() => {{ {move} {take} }}, 350)"
