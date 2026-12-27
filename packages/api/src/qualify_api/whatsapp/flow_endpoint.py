"""The data endpoint of a live order Flow: products, prices and stock (m-25362560, E-3).

Served by `POST /api/whatsapp/flows/data/{tenant_id}/{phone_row_id}`
(`qualify_api.http.whatsapp_routes`). It only READS: the order still arrives through the
`nfm_reply` webhook. Design: `docs/diseno-whatsapp-flows-produccion.md` §3.

**The contract the live Flow JSON is compiled against** (`flow_builder.compile_live_spec`,
`wa-flow-live-0.3.0`). Flow JSON 7.3, `data_api_version` 4.0, sent with
`flow_action: data_exchange` (so that opening it asks for `INIT`). Every value below is a string.

1. `PRODUCTO` («Elige tus productos»), the entry screen: products are added one at a time, up
   to `MAX_ORDER_LINES` (15) different ones.
   - data: `mensaje` (a text to show, never empty: how to add, or what the last «Agregar otro»
     did), `productos`, 1 to 200 items
     `{"id", "title", "description"}` (`description` is the price with its currency, after the
     whole name when `title` cut it; a product without a price and with its whole name in
     `title` carries none), `pedido` (the order so far with its total, never empty) and
     `carrito` (the same lines as in 2, `""` when empty).
   - One Dropdown `producto` on `productos` and one `cantidad` with static options `"0"`
     («Quitar») and 1 to 199, neither required.
   - An EmbeddedLink «Agregar otro» and the footer «Continuar», both `data_exchange` with
     `{"accion": "agregar" | "continuar", "producto", "cantidad", "carrito"}`. Absent, null and
     `""` are the same empty field. The quantity SETS that product's quantity (0 removes it),
     never adds to it: Meta does not say whether the inputs are kept after the same screen is
     answered, so tapping again must not double it. «Agregar otro» answers `PRODUCTO` again;
     «Continuar» goes on with a non-empty order. Only the ids and quantities of the echoed
     `carrito` are read; names and prices are the offer's. `RELOAD_ID` asks for the list again.
     A product takes up to 199 (the list's top) or its stock.
   - Accepted limitation: what «Continuar» picks is only in the next screen's `carrito`, so Back
     plus another product without «Agregar otro» loses that pick (or brings back one removed
     with it). The summary shows the real order; fixing it would cost a tap in every order.
2. The spec's own screens without the product and quantity fields (one left empty is dropped;
   one that lost a field is titled «Datos de tu pedido»), joined by `navigate`. **There is
   always at least one** (a confirmation when the form has nothing else). The first one
   declares the only `data`, both never empty: `pedido` (each line and the total, from the
   prices just shown) and `carrito` (`id|quantity|price|currency` per line, joined by `;`,
   price and currency empty without a price). With `entrega` and `direccion` in the form,
   `entrega` is required; an address on its screen is visible and required only when the choice
   is `envio` (a Flow JSON expression), one on another screen is never required and says it is
   only for delivery (the last step refuses `envio` without it). With `retiro` none is sent.
   The last one is terminal, shows `pedido` and its footer, **labelled «Enviar pedido»** (the error
   message names that button), is a `data_exchange` with `{"carrito": <the first screen's>,
   "<key>": <every other field of the spec>}`.

`SUCCESS` closes it. The `nfm_reply` then carries `flow_token`, the spec's other keys and the
lines. One line: `producto` (the NAME, what the order parser reads), `product_id`, `cantidad`,
`unit_price` + `currency` (absent without a price). Two or more: the same five with a `_1`,
`_2`… suffix and no bare `producto`, so code that knows only one line shows a person the raw
answer instead of losing lines. `carrito` is unsigned, so prices are what the phone says the
customer SAW: it is bounded and every part checked, product and stock again, and the webhook
checks `product_id` (of the number's brand), `unit_price` and `currency` against the Galería
(`orders`, m-25379654). Nothing in an `nfm_reply` is trusted.

**Older forms** keep working, and their `PRODUCTO` is never sent `pedido` or `carrito` (except
by a database failure on INIT or BACK, where the version is unknown).
0.2.0 sends `producto_1`..`producto_5` and `cantidad_1`..`cantidad_5` (no `accion`): all the rows
at once, gaps allowed, the same product twice added up, and stock and the 200 cap apply to the
sum; then the screens of 2.
0.1.0: a request without `accion`, `producto_1` or `carrito`. `PRODUCTO` sends `producto` and
gets `CANTIDAD` (`refresh_on_back`; data `resumen`, `precio`, `moneda`, `cantidades`), which only
navigates; their last screen sends `producto`, `cantidad`, `precio`, `moneda` and the other
fields.

**When something is wrong** the same screen comes back with `error_message`, alone for a
quantity problem or a database failure so what was chosen is not replaced; a product gone
brings the fresh list (and leaves the order), as does a line over its stock that is not the one
just chosen, when that choice changed the order. The last step refuses `envio` without
`direccion` when the form asks for it, wherever its screen is. Without a list to
show (no products, or the database failed) `productos` is the single item `RELOAD_ID`: choosing
it asks for the list again, because a Dropdown cannot be empty.

**Limits.** Meta allows 200 options per Dropdown and 30 characters per title: with more
products the first 200 in the catalog's order are offered and `mensaje` says so; a long name is
cut and its price kept (a price too long to fit is only in `resumen`). The quantity goes up to
the stock, or without stock control to 200 (199 from 0.3.0 on).

From Meta's docs, not checked live (E-0): the claim of `flow_token_signature` that holds the
token (read as `flow_token`; a valid signature without it is accepted and logged, since the
whole body is signed anyway), which requests carry it (verified when present), and that a
screen may be answered with `error_message` alone. Also unverified on a phone: what an
untouched optional Dropdown sends, that the choices survive an error, line breaks in a
TextBody, the `required` expression, that a `data_exchange` may answer the same screen without
an error, and whether the inputs are kept then.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from decimal import Decimal, InvalidOperation
from typing import Any, Final
from uuid import UUID

from qualify_shared.db.session import tenant_session
from sqlalchemy import and_, or_, select, text
from sqlalchemy.orm import Session

from qualify_api.catalog.models import BrandProduct, BrandProductCategory
from qualify_api.catalog.order import order_catalog
from qualify_api.catalog.read import price_label
from qualify_api.connections.fsm import ConnectionStatus
from qualify_api.connections.models import SocialConnection
from qualify_api.whatsapp.flow_builder import (
    CHOOSE_AND_ADD,
    CHOOSE_PRODUCT,
    MAX_OPTION_TITLE_CHARS,
    MAX_ORDER_LINES,
    MAX_PRODUCT_CHARS,
    MAX_QUANTITY,
    MAX_ROW_QUANTITY,
    REMOVE_QUANTITY,
    SCREEN_PRODUCT,
    SCREEN_QUANTITY,
    TITLE_ORDER,
    TITLE_PRODUCT,
    TITLE_QUANTITY,
    FormScreen,
    live_screens,
    load_unstored_spec,
    parse_spec,
)
from qualify_api.whatsapp.flow_token import FlowTokenClaims, verify_flow_token
from qualify_api.whatsapp.models import WhatsAppFlow, WhatsAppPhoneNumber

logger = logging.getLogger(__name__)

RELOAD_ID: Final = "recargar"
#: https://developers.facebook.com/docs/whatsapp/flows/reference/components (Dropdown).
MAX_DROPDOWN_OPTIONS: Final = MAX_QUANTITY
MAX_DESCRIPTION_CHARS: Final = 300
#: Least room for a product's name next to its price: any price of the catalog leaves 9.
_MIN_NAME_CHARS: Final = 8
#: Above any price the Galería holds: an echoed one beyond it is refused.
_MAX_SEEN_PRICE: Final = Decimal("1e10")
_MAX_CART_CHARS: Final = 2000
#: The product rows of a form made with 0.2.0.
_ROWS_0_2: Final = 5
#: The forms that pick the whole order without `pedido` and `carrito` on `PRODUCTO`.
_ALL_AT_ONCE_VERSIONS: Final = frozenset({"wa-flow-live-0.1.0", "wa-flow-live-0.2.0"})
#: Under the route's own budget, so an abandoned read does not hold its connection.
_STATEMENT_TIMEOUT_MS: Final = "1500"

LOAD_FAILED: Final = "No pudimos cargar los productos, intenta de nuevo en un momento"
NOT_SENT: Final = (
    "Tu pedido todavía no se envió. Espera un momento y toca «Enviar pedido» otra vez."
)
#: Before the form is sent the bot reads the chat, so these name words every menu takes
#: as a request for a person (`phrases.PERSON_PHRASES`), not just «escríbenos».
_ASK_FOR_A_PERSON: Final = "escribe «hablar con una persona» en el chat."
FORM_CLOSED: Final = (
    f"Este formulario ya no está disponible. Para hacer tu pedido, {_ASK_FOR_A_PERSON}"
)
_NO_PRODUCTS: Final = (
    f"Por ahora no hay productos disponibles. Cierra el formulario y {_ASK_FOR_A_PERSON}"
)
_GONE: Final = "Ese producto ya no está disponible. Elige otro."
_GONE_OR_GO: Final = (
    "Ese producto ya no está disponible. Elige otro, o «Quitar» en la cantidad y toca «Continuar»."
)
_GONE_LAST: Final = (
    f"Ese producto ya no está disponible. Vuelve hasta «{TITLE_PRODUCT}» y elige otro."
)
_BAD_QUANTITY: Final = f"Vuelve hasta «{TITLE_QUANTITY}» y elige cuántos quieres."
CONTINUE_FAILED: Final = (
    "No pudimos continuar con tu pedido. Espera un momento y toca «Continuar» otra vez."
)
ORDER_CHANGED: Final = (
    "Un producto ya no está disponible o no alcanza. "
    f"Vuelve a «{TITLE_ORDER}», revisa tu pedido y toca «Continuar»."
)
NO_TOTAL: Final = "Total: te lo confirmamos por el chat."
NOTHING_YET: Final = "No hay productos en tu pedido."
_CHOOSE_BOTH: Final = "Elige un producto y su cantidad."
_CHOOSE_OR_GO: Final = "Elige un producto y su cantidad, o toca «Continuar» si ya terminaste."
_NOW_EMPTY: Final = f"Tu pedido quedó vacío. {_CHOOSE_BOTH}"
_EMPTY_ON_CONTINUE: Final = "Tu pedido quedó vacío. Elige un producto y su cantidad para continuar."
_ADD_OR_GO: Final = "Elige otro producto o toca «Continuar»."
_NOT_IN_ORDER: Final = "Ese producto no está en tu pedido."
_CHOOSE_WHICH: Final = "Elige el producto, o «Quitar» en la cantidad si no quieres otro."
_CART_UNREADABLE: Final = "No pudimos leer tu pedido. Agrega tus productos otra vez."
_CART_GONE: Final = (
    "Sacamos de tu pedido lo que ya no está disponible. "
    "Mira cómo quedó en «Tu pedido» antes de continuar."
)
ADD_FAILED: Final = (
    "No pudimos agregar el producto. Espera un momento y toca «Agregar otro» otra vez."
)


class FlowTokenRejected(Exception):
    """The endpoint answers 427: the token, its signature or its Flow is not valid here."""


class UnknownFlowAction(Exception):
    """A request Meta does not document: 400."""


@dataclass(frozen=True)
class OfferedProduct:
    id: str
    name: str
    price: Decimal | None
    currency: str
    stock: int | None
    category: str = ""
    position: int = 0

    @property
    def max_quantity(self) -> int:
        if self.stock is None:
            return MAX_DROPDOWN_OPTIONS
        return min(self.stock, MAX_DROPDOWN_OPTIONS)


@dataclass(frozen=True)
class Offer:
    """What the database says now: the products on sale, in the catalog's order, the spec's
    keys the customer may answer and the form's screens after `PRODUCTO`."""

    products: Sequence[OfferedProduct]
    keys: frozenset[str]
    screens: tuple[FormScreen, ...]
    #: The form adds products one at a time (0.3.0 on).
    one_at_a_time: bool = False


# --- who is asking ----------------------------------------------------------------------


def _signed_claims(jwt: Any, app_secret: str) -> dict[str, Any] | None:
    """The claims of Meta's HS256 JWT, `None` when the JWT is not valid."""

    def part(value: str) -> bytes:
        return base64.b64decode(value + "=" * (-len(value) % 4), altchars=b"-_", validate=True)

    try:
        signed, _, signature = jwt.rpartition(".")
        header, claims = signed.split(".")
        expected = hmac.new(app_secret.encode(), signed.encode(), hashlib.sha256).digest()
        if not hmac.compare_digest(part(signature), expected):
            return None
        if json.loads(part(header))["alg"] != "HS256":
            return None
        decoded = json.loads(part(claims))
        return decoded if isinstance(decoded, dict) else None
    except (AttributeError, KeyError, TypeError, ValueError):
        return None


def check_token(payload: Mapping[str, Any], *, tenant_id: UUID, app_secret: str) -> FlowTokenClaims:
    """The claims of the request's `flow_token`, which must belong to the URL's tenant."""
    token = payload.get("flow_token")
    claims = verify_flow_token(token)
    if claims is None or claims.tenant_id != tenant_id:
        raise FlowTokenRejected
    jwt = payload.get("flow_token_signature")
    if jwt is not None:
        signed = _signed_claims(jwt, app_secret)
        if signed is None or signed.get("flow_token", token) != token:
            raise FlowTokenRejected
        if "flow_token" not in signed:
            logger.warning(
                "whatsapp flow data: flow_token_signature without flow_token; claims=%s",
                sorted(signed),
            )
    return claims


# --- what is on sale --------------------------------------------------------------------


def products_on_sale(session: Session, brand_id: UUID | None) -> list[OfferedProduct]:
    """The brand's active products with stock or without stock control, in the catalog's order.
    A number without a brand matches nothing."""
    products = [
        OfferedProduct(
            id=str(p.id),
            name=p.name.strip(),
            price=p.price_amount,
            currency=p.price_currency,
            stock=p.stock_qty,
            category=p.category,
            position=p.position,
        )
        for p in session.execute(
            select(
                BrandProduct.id,
                BrandProduct.name,
                BrandProduct.price_amount,
                BrandProduct.price_currency,
                BrandProduct.stock_qty,
                BrandProduct.category,
                BrandProduct.position,
            ).where(
                BrandProduct.brand_id == brand_id,
                BrandProduct.is_active.is_(True),
                or_(BrandProduct.stock_qty.is_(None), BrandProduct.stock_qty > 0),
            )
        )
    ]
    categories = session.scalars(
        select(BrandProductCategory.name_key)
        .where(BrandProductCategory.brand_id == brand_id)
        .order_by(BrandProductCategory.position, BrandProductCategory.name_key)
    ).all()
    return order_catalog(products, categories)


def sells_anything(tenant_id: UUID, phone_row_id: UUID) -> bool:
    """For the operator's command: would the live form of this number offer a product now?"""
    with tenant_session(tenant_id) as session:
        brand_id = session.scalar(
            select(WhatsAppPhoneNumber.brand_id).where(WhatsAppPhoneNumber.id == phone_row_id)
        )
        return bool(products_on_sale(session, brand_id))


def load_offer(claims: FlowTokenClaims, phone_row_id: UUID) -> Offer:
    """Read as the token's tenant (RLS). `FlowTokenRejected` when the Flow is not one of the
    number's WABA or the number was disconnected."""
    with tenant_session(claims.tenant_id) as session:
        session.execute(
            text("SELECT set_config('statement_timeout', :ms, true)"),
            {"ms": _STATEMENT_TIMEOUT_MS},
        )
        row = session.execute(
            select(WhatsAppFlow.spec, WhatsAppFlow.pipeline_version, WhatsAppPhoneNumber.brand_id)
            .join(
                WhatsAppPhoneNumber,
                and_(
                    WhatsAppPhoneNumber.tenant_id == WhatsAppFlow.tenant_id,
                    WhatsAppPhoneNumber.waba_id == WhatsAppFlow.waba_id,
                ),
            )
            .join(SocialConnection, SocialConnection.id == WhatsAppPhoneNumber.connection_id)
            .where(
                WhatsAppFlow.id == claims.flow_id,
                WhatsAppPhoneNumber.id == phone_row_id,
                SocialConnection.status != ConnectionStatus.REVOKED,
            )
        ).first()
        if row is None:
            raise FlowTokenRejected
        products = products_on_sale(session, row.brand_id)
    spec = load_unstored_spec() if row.spec is None else parse_spec(row.spec)
    keys = frozenset(f.key for screen in spec.screens for f in screen.fields)
    one_at_a_time = row.pipeline_version not in _ALL_AT_ONCE_VERSIONS
    return Offer(products, keys, live_screens(spec), one_at_a_time)


# --- the screens ------------------------------------------------------------------------


def _price_suffix(product: OfferedProduct) -> str:
    label = price_label(product.price, product.currency)
    return f" — {label.replace('$', '$ ', 1)}" if label else ""


def _title(product: OfferedProduct) -> str:
    suffix = _price_suffix(product)
    room = MAX_OPTION_TITLE_CHARS - len(suffix)
    if room < _MIN_NAME_CHARS:  # a long currency code: never show a cut price
        suffix, room = "", MAX_OPTION_TITLE_CHARS
    name = product.name
    return (name if len(name) <= room else f"{name[: room - 1].rstrip()}…") + suffix


def _price_with_currency(product: OfferedProduct) -> str:
    price = _price_suffix(product)
    return price if not price or price.endswith(product.currency) else f"{price} {product.currency}"


def _description(product: OfferedProduct) -> dict[str, str]:
    price = _price_with_currency(product)
    if _title(product).startswith(product.name):
        text = price.removeprefix(" — ")
    else:  # the title cut the name
        text = product.name[: MAX_DESCRIPTION_CHARS - len(price)] + price
    return {"description": text} if text else {}


def _screen(name: str, data: dict[str, Any], error: str | None = None) -> dict[str, Any]:
    return {"screen": name, "data": data | ({"error_message": error} if error else {})}


def _product_screen(
    offer: Offer, error: str | None = None, lines: Sequence[_Line] = (), said: str | None = None
) -> dict[str, Any]:
    """`PRODUCTO` in full; `lines` is the order so far of a form that adds one at a time."""
    products = offer.products
    cart = _cart_data(lines) if offer.one_at_a_time else {}
    offered = products[:MAX_DROPDOWN_OPTIONS]
    if not offered:
        return _reload_screen(_NO_PRODUCTS, error, cart)
    message = said or (CHOOSE_AND_ADD if offer.one_at_a_time else CHOOSE_PRODUCT)
    if len(offered) < len(products):
        message = (
            f"{message} Te mostramos {len(offered)} de {len(products)}: "
            f"si no ves el tuyo, cierra el formulario y {_ASK_FOR_A_PERSON}"
        )
    options = [{"id": p.id, "title": _title(p)} | _description(p) for p in offered]
    return _screen(SCREEN_PRODUCT, {"mensaje": message, "productos": options} | cart, error)


def _reload_screen(message: str, error: str | None, cart: dict[str, str]) -> dict[str, Any]:
    options = [
        {
            "id": RELOAD_ID,
            "title": "Volver a cargar",
            "description": "Pide la lista de productos otra vez",
        }
    ]
    return _screen(SCREEN_PRODUCT, {"mensaje": message, "productos": options} | cart, error)


def _quantity_screen(product: OfferedProduct) -> dict[str, Any]:
    price = _price_with_currency(product)
    return _screen(
        SCREEN_QUANTITY,
        {
            "resumen": product.name + (f"{price} c/u" if price else ""),
            "precio": "" if product.price is None else str(product.price),
            "moneda": product.currency,
            "cantidades": [
                {"id": str(n), "title": str(n)} for n in range(1, product.max_quantity + 1)
            ],
        },
    )


def _data(payload: Mapping[str, Any]) -> dict[str, Any]:
    data = payload.get("data")
    return data if isinstance(data, dict) else {}


def static_answer(payload: Mapping[str, Any]) -> dict[str, Any] | None:
    """The answer to Meta's notice about an error of an earlier one; `None` for a request
    that needs the products. `UnknownFlowAction` for anything else."""
    if "error" in _data(payload):
        return {"data": {"acknowledged": True}}
    action = payload.get("action")
    if action in ("INIT", "BACK"):
        return None
    screen = payload.get("screen")
    # CANTIDAD never submits: it navigates.
    if action == "data_exchange" and isinstance(screen, str) and screen != SCREEN_QUANTITY:
        return None
    raise UnknownFlowAction


def failure_answer(payload: Mapping[str, Any]) -> dict[str, Any]:
    """The products could not be read: the customer stays where they are and may retry."""
    if _is_last(payload):
        return _screen(payload["screen"], {}, NOT_SENT)
    data = _data(payload)
    if "accion" in data:
        message = CONTINUE_FAILED if data["accion"] == "continuar" else ADD_FAILED
        return _screen(SCREEN_PRODUCT, {}, message)
    if "producto_1" in data and RELOAD_ID not in _chosen(data):
        return _screen(SCREEN_PRODUCT, {}, CONTINUE_FAILED)
    # INIT and BACK do not say the form's version: a 0.3.0 one needs every declared value.
    opening = payload.get("action") != "data_exchange"
    return _reload_screen(
        "Abre la lista, elige «Volver a cargar» y toca «Continuar».",
        LOAD_FAILED,
        _cart_data(()) if opening else {},
    )


def _is_last(payload: Mapping[str, Any]) -> bool:
    return payload.get("action") == "data_exchange" and payload.get("screen") != SCREEN_PRODUCT


def _seen_price(value: Any) -> str | None:
    try:
        price = Decimal(value) if isinstance(value, str) and len(value) <= 20 else None
    except InvalidOperation:
        return None
    return None if price is None or not price.is_finite() else str(price)


# --- an order of several lines ----------------------------------------------------------


@dataclass(frozen=True)
class _Line:
    product: OfferedProduct
    quantity: int
    #: What the customer saw, `None` without a price.
    price: Decimal | None
    currency: str


def _chosen(data: Mapping[str, Any]) -> list[Any]:
    return [data.get(f"producto_{n}") for n in range(1, _ROWS_0_2 + 1)]


def _quantity(value: Any) -> int:
    """0 when it is not a whole number."""
    raw = value if isinstance(value, str) else ""
    return int(raw) if raw.isascii() and raw.isdigit() and len(raw) <= 6 else 0


def _most_at_once(product: OfferedProduct) -> int:
    """The cap where one choice is the whole quantity: the list stops at `MAX_ROW_QUANTITY`."""
    return min(product.max_quantity, MAX_ROW_QUANTITY)


def _over_stock(product: OfferedProduct, sets: bool = False) -> str:
    """`sets`: the chosen quantity replaces the product's (0.3.0), it is not one row of a sum."""
    most = _most_at_once(product) if sets else product.max_quantity
    again = "Elige ese producto y"
    if product.stock is None or product.stock > most:
        pick = (
            f"{again} una cantidad de {most} o menos."
            if sets
            else f"Elige {most} o menos en total."
        )
        return f"De «{product.name}» puedes pedir hasta {most}. {pick}"
    if product.stock == 1:
        pick = f"{again} cantidad 1." if sets else "Elige 1 en total."
        return f"De «{product.name}» solo queda 1. {pick}"
    left = product.stock
    pick = f"{again} una cantidad de {left} o menos." if sets else f"Elige {left} o menos en total."
    return f"De «{product.name}» solo quedan {left}. {pick}"


def _money(product: OfferedProduct, amount: Decimal, currency: str) -> str:
    priced = replace(product, price=amount, currency=currency)
    return _price_with_currency(priced).removeprefix(" — ")


def _order_text(lines: Sequence[_Line]) -> str:
    out: list[str] = []
    totals: dict[str, tuple[OfferedProduct, Decimal]] = {}
    for line in lines:
        # Cut so that a full order stays within a TextBody's 4096 characters.
        text = f"{line.quantity} × {line.product.name[:MAX_PRODUCT_CHARS]}"
        if line.price is None:
            text += " — precio por confirmar"
        else:
            amount = line.price * line.quantity
            text += f" — {_money(line.product, amount, line.currency)}"
            before = totals.get(line.currency, (line.product, Decimal(0)))[1]
            totals[line.currency] = (line.product, before + amount)
        out.append(text)
    # One total per currency, never added together.
    total = " + ".join(_money(p, amount, code) for code, (p, amount) in sorted(totals.items()))
    if not totals:
        out.append(NO_TOTAL)
    elif any(line.price is None for line in lines):
        out.append(
            f"Total de los productos con precio: {total}. "
            "Lo que falta por sumar te lo confirmamos por el chat."
        )
    else:
        out.append(f"Total de los productos: {total}")
    return "\n".join(out)


def _carrito(lines: Sequence[_Line]) -> str:
    return ";".join(
        f"{line.product.id}|{line.quantity}|"
        + ("|" if line.price is None else f"{line.price}|{line.currency}")
        for line in lines
    )


def _cart_data(lines: Sequence[_Line]) -> dict[str, str]:
    return {"pedido": _order_text(lines) if lines else NOTHING_YET, "carrito": _carrito(lines)}


def _continue(lines: Sequence[_Line], offer: Offer) -> dict[str, Any]:
    return _screen(offer.screens[0].id, _cart_data(lines))


def _quantities(carrito: Any) -> dict[str, int] | None:
    """The ids and quantities of an echoed `carrito` (untrusted), `None` when it is not one."""
    if carrito == "":
        return {}
    if not isinstance(carrito, str) or len(carrito) > _MAX_CART_CHARS:
        return None
    rows = [row.split("|") for row in carrito.split(";")]
    if len(rows) > MAX_ORDER_LINES or any(len(row) != 4 for row in rows):
        return None
    wanted: dict[str, int] = {}
    for product_id, raw_quantity, *_ in rows:
        quantity = _quantity(raw_quantity)
        if product_id in wanted or quantity < 1:
            return None
        wanted[product_id] = quantity
    return wanted


def _add(data: Mapping[str, Any], offer: Offer) -> dict[str, Any]:
    """`PRODUCTO` of a form that adds one product at a time: «Agregar otro» and «Continuar».
    The quantity sets the product's (never adds), so a repeated tap changes nothing."""
    action = data["accion"]
    if action not in ("agregar", "continuar"):
        raise UnknownFlowAction
    wanted = _quantities(data.get("carrito"))
    if wanted is None:
        return _product_screen(offer, _CART_UNREADABLE)
    on_sale = {p.id: p for p in offer.products}
    dropped = any(product_id not in on_sale for product_id in wanted)
    wanted = {i: q for i, q in wanted.items() if i in on_sale}

    def lines() -> list[_Line]:
        return [
            _Line(on_sale[i], q, on_sale[i].price, on_sale[i].currency) for i, q in wanted.items()
        ]

    def refuse(message: str) -> dict[str, Any]:  # alone: the choices stay
        if dropped:  # the phone must get the order without what is gone
            return _product_screen(offer, f"{_CART_GONE} {message}", lines())
        return _screen(SCREEN_PRODUCT, {}, message)

    chosen, raw = data.get("producto"), data.get("cantidad")
    changed, removed, said = False, False, None
    if chosen == RELOAD_ID:
        return _product_screen(offer, _CART_GONE if dropped else None, lines())
    if chosen in (None, ""):
        if raw not in (None, "", REMOVE_QUANTITY):
            return refuse(_CHOOSE_WHICH)
        if action == "agregar" or not wanted:
            return refuse(_CHOOSE_OR_GO if wanted and action == "agregar" else _CHOOSE_BOTH)
    elif raw == REMOVE_QUANTITY:  # before looking it up: «Quitar» works on a product gone too
        if isinstance(chosen, str) and wanted.pop(chosen, None) is not None:
            changed = removed = True
            said = (
                f"Sacamos «{on_sale[chosen].name}» de tu pedido. {_ADD_OR_GO}"
                if wanted
                else _NOW_EMPTY
            )
        else:
            said = f"{_NOT_IN_ORDER} {_ADD_OR_GO if wanted else _CHOOSE_BOTH}"
    else:
        product = on_sale.get(chosen) if isinstance(chosen, str) else None
        if product is None:
            gone = _GONE_OR_GO if wanted else _GONE
            return _product_screen(offer, f"{_CART_GONE} {gone}" if dropped else gone, lines())
        quantity = _quantity(raw)
        if quantity < 1:
            return refuse(
                f"Elige cuántos quieres de «{product.name}», o «Quitar» si no lo quieres."
            )
        if product.id not in wanted and len(wanted) >= MAX_ORDER_LINES:
            return refuse(
                f"Tu pedido ya tiene {MAX_ORDER_LINES} productos distintos, el máximo. Para "
                f"seguir sin «{product.name}», elige «Quitar» en la cantidad y toca "
                "«Continuar»."
            )
        if quantity > _most_at_once(product):
            return refuse(_over_stock(product, sets=True))
        changed = wanted.get(product.id) != quantity
        wanted[product.id] = quantity
        then = _ADD_OR_GO
        if len(wanted) == MAX_ORDER_LINES:
            then = f"Ya tienes {MAX_ORDER_LINES} productos distintos, el máximo. Toca «Continuar»."
        said = f"Listo: {quantity} × {product.name} en tu pedido. {then}"

    if dropped:
        return _product_screen(offer, _CART_GONE, lines())
    for product_id, quantity in wanted.items():
        product = on_sale[product_id]
        if quantity > _most_at_once(product):
            message = _over_stock(product, sets=True)
            # With the new order when it changed, or two short lines could never both be fixed.
            return _product_screen(offer, message, lines()) if changed else refuse(message)
    if action == "agregar":
        return _product_screen(offer, lines=lines(), said=said)
    if wanted:
        return _continue(lines(), offer)
    return _product_screen(offer, _EMPTY_ON_CONTINUE if removed else _CHOOSE_BOTH, lines())


def _pick(data: Mapping[str, Any], offer: Offer) -> dict[str, Any]:
    """The rows of a 0.2.0 `PRODUCTO`, checked: the first screen after it, or what is wrong."""
    if RELOAD_ID in _chosen(data):
        return _product_screen(offer)

    def refuse(message: str) -> dict[str, Any]:  # alone: the choices stay
        return _screen(SCREEN_PRODUCT, {}, message)

    on_sale = {p.id: p for p in offer.products}
    wanted: dict[str, int] = {}
    for n in range(1, _ROWS_0_2 + 1):
        chosen, raw = data.get(f"producto_{n}"), data.get(f"cantidad_{n}")
        if raw == REMOVE_QUANTITY or (chosen in (None, "") and raw in (None, "")):
            continue
        if chosen in (None, ""):
            if n == 1:
                return refuse("Falta elegir el primer producto.")
            return refuse(
                f"Falta elegir «Producto {n}». Si no lo quieres, elige «Quitar» en «Cantidad {n}»."
            )
        product = on_sale.get(chosen) if isinstance(chosen, str) else None
        if product is None:
            gone = "El primer producto ya no está disponible. Elige otro."
            if n > 1:
                gone = (
                    f"Lo que elegiste en «Producto {n}» ya no está disponible. Elige otro, o "
                    f"«Quitar» en «Cantidad {n}»."
                )
            return _product_screen(offer, gone)
        quantity = _quantity(raw)
        if quantity < 1:
            if n == 1:
                return refuse(f"Elige cuántos quieres de «{product.name}».")
            return refuse(
                f"Elige en «Cantidad {n}» cuántos quieres de «{product.name}», o «Quitar» si "
                "ya no lo quieres."
            )
        wanted[product.id] = wanted.get(product.id, 0) + quantity
    if not wanted:
        return refuse(CHOOSE_PRODUCT)

    lines: list[_Line] = []
    for product_id, quantity in wanted.items():
        product = on_sale[product_id]
        if quantity > product.max_quantity:
            return refuse(_over_stock(product))
        lines.append(_Line(product, quantity, product.price, product.currency))
    return _continue(lines, offer)


def _read_cart(value: Any, products: Sequence[OfferedProduct]) -> list[_Line] | None:
    """`carrito` as the phone echoes it (unsigned): `None` when any part of it is not what
    `_carrito` writes, or a product is gone or short of stock."""
    if not isinstance(value, str) or len(value) > _MAX_CART_CHARS:
        return None
    rows = [row.split("|") for row in value.split(";")]
    if len(rows) > MAX_ORDER_LINES or any(len(row) != 4 for row in rows):
        return None
    on_sale = {p.id: p for p in products}
    lines: dict[str, _Line] = {}
    for product_id, raw_quantity, raw_price, currency in rows:
        product = on_sale.get(product_id)
        quantity = _quantity(raw_quantity)
        if product is None or product_id in lines or not 1 <= quantity <= product.max_quantity:
            return None
        price = None
        if raw_price:
            seen = _seen_price(raw_price)
            if seen is None or not 0 <= Decimal(seen) < _MAX_SEEN_PRICE or len(currency) > 10:
                return None
            price = Decimal(seen)
        lines[product_id] = _Line(product, quantity, price, currency)
    return list(lines.values())


def _missing_address(data: Mapping[str, Any], offer: Offer, screen: str) -> str | None:
    if data.get("entrega") != "envio" or "direccion" not in offer.keys:
        return None
    address = data.get("direccion")
    if isinstance(address, str) and address.strip():
        return None
    asked = next(s for s in offer.screens if any(f.key == "direccion" for f in s.fields))
    if asked.id != screen:
        return f"Vuelve a «{asked.title}» y escribe tu dirección para el envío a domicilio."
    return f"Para el envío a domicilio, escribe tu dirección en «{asked.title}»."


def _answers(data: Mapping[str, Any], offer: Offer) -> dict[str, Any]:
    """The owner's fields as they are sent: an order picked up carries no address, whatever
    the phone still holds in the hidden field."""
    skip = "direccion" if data.get("entrega") == "retiro" else None
    return {k: v for k, v in data.items() if k in offer.keys and k != skip}


def _line_params(line: _Line, suffix: str) -> dict[str, str]:
    params = {
        f"producto{suffix}": line.product.name[:MAX_PRODUCT_CHARS],
        f"product_id{suffix}": line.product.id,
        f"cantidad{suffix}": str(line.quantity),
    }
    if line.price is not None:
        params |= {f"unit_price{suffix}": str(line.price), f"currency{suffix}": line.currency}
    return params


def _send_order(payload: Mapping[str, Any], offer: Offer) -> dict[str, Any]:
    data, screen = _data(payload), payload["screen"]
    lines = _read_cart(data["carrito"], offer.products)
    if lines is None:
        return _screen(screen, {}, ORDER_CHANGED)
    missing = _missing_address(data, offer, screen)
    if missing:
        return _screen(screen, {}, missing)
    params = _answers(data, offer) | {"flow_token": payload["flow_token"]}
    for n, line in enumerate(lines, 1):
        params |= _line_params(line, "" if len(lines) == 1 else f"_{n}")
    return _screen("SUCCESS", {"extension_message_response": {"params": params}})


def answer(payload: Mapping[str, Any], offer: Offer) -> dict[str, Any]:
    """The next screen, every choice checked again against `offer`."""
    data = _data(payload)
    if payload.get("action") != "data_exchange":
        return _product_screen(offer)
    if "accion" in data and payload.get("screen") == SCREEN_PRODUCT:
        return _add(data, offer)
    if "carrito" in data:
        return _send_order(payload, offer)
    if "producto_1" in data:
        return _pick(data, offer)
    # From here: a form made with 0.1.0.
    chosen = data.get("producto")
    product = next((p for p in offer.products if p.id == chosen), None)
    if not _is_last(payload):
        if product is not None:
            return _quantity_screen(product)
        return _product_screen(offer, None if chosen == RELOAD_ID else _GONE)

    screen = payload["screen"]
    if product is None:
        return _screen(screen, {}, _GONE_LAST)
    raw = str(data.get("cantidad"))
    quantity = int(raw) if raw.isascii() and raw.isdigit() and len(raw) <= 6 else 0
    if quantity < 1:
        return _screen(screen, {}, _BAD_QUANTITY)
    if quantity > product.max_quantity:
        if product.stock is None or product.stock > product.max_quantity:
            return _screen(screen, {}, _BAD_QUANTITY)
        left, pick = f"solo quedan {product.stock}", f"{product.stock} o menos"
        if product.stock == 1:
            left, pick = "solo queda 1", "1"
        return _screen(
            screen,
            {},
            f"De «{product.name}» {left}. Vuelve hasta «{TITLE_QUANTITY}» y elige {pick}.",
        )
    params = _answers(data, offer) | {
        "flow_token": payload["flow_token"],
        "producto": product.name[:MAX_PRODUCT_CHARS],
        "product_id": product.id,
        "cantidad": str(quantity),
    }
    seen = _seen_price(data.get("precio"))
    if seen is not None:
        currency = data.get("moneda")
        known = isinstance(currency, str) and len(currency) <= 10
        params |= {"unit_price": seen, "currency": currency if known else ""}
    return _screen("SUCCESS", {"extension_message_response": {"params": params}})
