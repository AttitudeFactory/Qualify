"""The data endpoint of a live order Flow: products, prices and stock (m-25362560, E-3).

Served by `POST /api/whatsapp/flows/data/{tenant_id}/{phone_row_id}`
(`qualify_api.http.whatsapp_routes`). It only READS: the order still arrives through the
`nfm_reply` webhook. Design: `docs/diseno-whatsapp-flows-produccion.md` §3.

**The contract the live Flow JSON is compiled against** (`flow_builder.compile_live_spec`,
`wa-flow-live-0.2.0`). Flow JSON 7.3, `data_api_version` 4.0, sent with
`flow_action: data_exchange` (so that opening it asks for `INIT`). Every value below is a string.

1. `PRODUCTO` («Elige tus productos»), the entry screen: the whole order, up to
   `MAX_ORDER_LINES` (5) lines.
   - data: `mensaje` (a text to show, never empty) and `productos`, 1 to 200 items
     `{"id", "title", "description"}`; `description` is the price with its currency, after the
     whole name when `title` cut it; a product without a price and with its whole name in
     `title` carries none.
   - Dropdowns `producto_1`..`producto_5` on `productos` and `cantidad_1`..`cantidad_5` with
     static options 1 to 199; the rows after the first start with `"0"` («Quitar»). Only the
     first row is required.
   - footer: `data_exchange` with the ten `${form.…}` values. Absent, null and `""` are the same
     empty field; rows may leave gaps; the same product twice is added up, and stock and the 200
     cap apply to the sum. `RELOAD_ID` in any row asks for the list again.
2. The spec's own screens without the product and quantity fields (one left empty is dropped;
   one that lost a field is titled «Datos de tu pedido»), joined by `navigate`. **There is
   always at least one** (a confirmation when the form has nothing else). The first one
   declares the only `data`, both never empty: `pedido` (each line and the total, from the
   prices just shown) and `carrito` (`id|quantity|price|currency` per line, joined by `;`,
   price and currency empty without a price). An optional `direccion` on the screen of
   `entrega` is required there when the choice is `envio` (a Flow JSON expression). The last
   one is terminal, shows `pedido` and its footer, **labelled «Enviar pedido»** (the error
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

**Forms made with 0.1.0** keep working: a request without `producto_1` or `carrito` takes their
path. `PRODUCTO` sends `producto` and gets `CANTIDAD` (`refresh_on_back`; data `resumen`,
`precio`, `moneda`, `cantidades`), which only navigates; their last screen sends `producto`,
`cantidad`, `precio`, `moneda` and the other fields.

**When something is wrong** the same screen comes back with `error_message`, alone for a
quantity problem or a database failure so what was chosen is not replaced; a product gone
brings the fresh list. The last step refuses `envio` without `direccion` when the form asks for
it, wherever its screen is. Without a list to
show (no products, or the database failed) `productos` is the single item `RELOAD_ID`: choosing
it asks for the list again, because a Dropdown cannot be empty.

**Limits.** Meta allows 200 options per Dropdown and 30 characters per title: with more
products the first 200 in the catalog's order are offered and `mensaje` says so; a long name is
cut and its price kept (a price too long to fit is only in `resumen`). The quantity goes up to
the stock, or to 200 without stock control.

From Meta's docs, not checked live (E-0): the claim of `flow_token_signature` that holds the
token (read as `flow_token`; a valid signature without it is accepted and logged, since the
whole body is signed anyway), which requests carry it (verified when present), and that a
screen may be answered with `error_message` alone. Also unverified on a phone: what an
untouched optional Dropdown sends, that the choices survive an error, line breaks in a
TextBody, and the `required` expression.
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
    CHOOSE_PRODUCT,
    MAX_OPTION_TITLE_CHARS,
    MAX_ORDER_LINES,
    MAX_PRODUCT_CHARS,
    MAX_QUANTITY,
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
_MAX_CART_CHARS: Final = 1000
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
_GONE_LAST: Final = (
    f"Ese producto ya no está disponible. Vuelve hasta «{TITLE_PRODUCT}» y elige otro."
)
_BAD_QUANTITY: Final = f"Vuelve hasta «{TITLE_QUANTITY}» y elige cuántos quieres."
CONTINUE_FAILED: Final = (
    "No pudimos continuar con tu pedido. Espera un momento y toca «Continuar» otra vez."
)
ORDER_CHANGED: Final = (
    "Un producto ya no está disponible o no alcanza. "
    f"Vuelve a «{TITLE_ORDER}» y toca «Continuar» para ver cuál."
)
NO_TOTAL: Final = "Total: te lo confirmamos por el chat."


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
            select(WhatsAppFlow.spec, WhatsAppPhoneNumber.brand_id)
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
    return Offer(products, keys, live_screens(spec))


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


def _product_screen(products: Sequence[OfferedProduct], error: str | None = None) -> dict[str, Any]:
    offered = products[:MAX_DROPDOWN_OPTIONS]
    if not offered:
        return _reload_screen(_NO_PRODUCTS, error)
    message = CHOOSE_PRODUCT
    if len(offered) < len(products):
        message = (
            f"{CHOOSE_PRODUCT} Te mostramos {len(offered)} de {len(products)}: "
            f"si no ves el tuyo, cierra el formulario y {_ASK_FOR_A_PERSON}"
        )
    options = [{"id": p.id, "title": _title(p)} | _description(p) for p in offered]
    return _screen(SCREEN_PRODUCT, {"mensaje": message, "productos": options}, error)


def _reload_screen(message: str, error: str | None) -> dict[str, Any]:
    options = [
        {
            "id": RELOAD_ID,
            "title": "Volver a cargar",
            "description": "Pide la lista de productos otra vez",
        }
    ]
    return _screen(SCREEN_PRODUCT, {"mensaje": message, "productos": options}, error)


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
    if "producto_1" in data and RELOAD_ID not in _chosen(data):
        return _screen(SCREEN_PRODUCT, {}, CONTINUE_FAILED)
    return _reload_screen("Abre la lista, elige «Volver a cargar» y toca «Continuar».", LOAD_FAILED)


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
    return [data.get(f"producto_{n}") for n in range(1, MAX_ORDER_LINES + 1)]


def _quantity(value: Any) -> int:
    """0 when it is not a whole number."""
    raw = value if isinstance(value, str) else ""
    return int(raw) if raw.isascii() and raw.isdigit() and len(raw) <= 6 else 0


def _over_stock(product: OfferedProduct) -> str:
    if product.stock is None or product.stock > product.max_quantity:
        most = product.max_quantity
        return f"De «{product.name}» puedes pedir hasta {most}. Elige {most} o menos en total."
    if product.stock == 1:
        return f"De «{product.name}» solo queda 1. Elige 1 en total."
    left = product.stock
    return f"De «{product.name}» solo quedan {left}. Elige {left} o menos en total."


def _money(product: OfferedProduct, amount: Decimal, currency: str) -> str:
    priced = replace(product, price=amount, currency=currency)
    return _price_with_currency(priced).removeprefix(" — ")


def _order_text(lines: Sequence[_Line]) -> str:
    out: list[str] = []
    totals: dict[str, tuple[OfferedProduct, Decimal]] = {}
    for line in lines:
        text = f"{line.quantity} × {line.product.name}"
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


def _pick(data: Mapping[str, Any], offer: Offer) -> dict[str, Any]:
    """The rows of `PRODUCTO`, checked: the first screen after it, or what is wrong."""
    if RELOAD_ID in _chosen(data):
        return _product_screen(offer.products)

    def refuse(message: str) -> dict[str, Any]:  # alone: the choices stay
        return _screen(SCREEN_PRODUCT, {}, message)

    on_sale = {p.id: p for p in offer.products}
    wanted: dict[str, int] = {}
    for n in range(1, MAX_ORDER_LINES + 1):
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
            return _product_screen(offer.products, gone)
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
    carrito = ";".join(
        f"{line.product.id}|{line.quantity}|"
        + ("|" if line.price is None else f"{line.price}|{line.currency}")
        for line in lines
    )
    return _screen(offer.screens[0].id, {"pedido": _order_text(lines), "carrito": carrito})


def _read_cart(value: Any, products: Sequence[OfferedProduct]) -> list[_Line] | None:
    """`carrito` as the phone echoes it (unsigned): `None` when any part of it is not what
    `_pick` writes, or a product is gone or short of stock."""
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
    params = {k: v for k, v in data.items() if k in offer.keys}
    params["flow_token"] = payload["flow_token"]
    for n, line in enumerate(lines, 1):
        params |= _line_params(line, "" if len(lines) == 1 else f"_{n}")
    return _screen("SUCCESS", {"extension_message_response": {"params": params}})


def answer(payload: Mapping[str, Any], offer: Offer) -> dict[str, Any]:
    """The next screen, every choice checked again against `offer`."""
    data = _data(payload)
    if payload.get("action") != "data_exchange":
        return _product_screen(offer.products)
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
        return _product_screen(offer.products, None if chosen == RELOAD_ID else _GONE)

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
    params = {k: v for k, v in data.items() if k in offer.keys} | {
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
