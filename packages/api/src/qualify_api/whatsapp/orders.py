"""The structured order a person receives: a confirmed menu order (WA-15, QUA-214) or a
cart the customer sent from the WhatsApp catalog (m-25018684).

## One current order per thread

A thread has at most ONE current order, under the reserved key `CTX_ORDER_RECORD`
(`"_order"`) of `whatsapp_thread_state.context`. Two paths write it:

- **The menu.** The engine builds the order in `context["order"]` and, on «Confirmar»,
  ends in a `handoff` whose `Handoff.summary` carries `{order, total, currency,
  order_confirmed, collected, node_id, engine_version}`; the WA-07 handler turns it into
  the record with `record_confirmed_order`.
- **The catalog cart.** A `messages[].type = "order"` webhook (the customer tapped
  «Enviar al negocio» in WhatsApp's own cart) becomes the record with
  `record_cart_order`. The automation answers nothing: the thread is handed to a person.

The record (a menu record has no `source` key and none of the cart-only keys):

    {"items": [{"product_id", "name", "qty", "unit_price", "currency",
                # cart only:
                "retailer_id", "linked", "price_mismatch",
                "gallery_unit_price", "gallery_currency"}],      # the last two on a mismatch
     "total": "35000.00", "currency": "COP",
     "confirmed_at": "2026-10-14T12:00:00+00:00",
     "collected": {"direccion": "Calle 10 # 5-20"},
     "source_message_id": "wamid....", "engine_version": "wa-menu-engine-0.1.0",
     # cart only:
     "source": "cart", "catalog_id": "1948…", "note": "the customer's text" | None,
     "totals": {"COP": "…", "USD": "…"},          # only when the cart mixes currencies
     "lines_truncated": true, "note_truncated": true}   # only when something was cut

Money is stored as decimal strings (the context is jsonb) and read back as `Decimal`.
`source_message_id` (the inbound `wamid` that confirmed, or the cart message itself) and
`engine_version` (`ENGINE_VERSION` of the menu, `CART_ENGINE_VERSION` for a cart) are the
record's provenance. No `messages` row is written for it: the chat UI reads the record
with `read_order`, renders the order card, and offers `order_ready_text` as the «Pedido
listo» quick reply (free-form text, so only inside the 24 h window).

**A cart line.** Meta sends `product_retailer_id`, `quantity`, `item_price`, `currency`
— never a product name. In the catalog Qualify uploads (ADR 48) the retailer id is the
`brand_products.id`, so the handler looks the ids that parse as UUIDs up among the
products of the brand the receiving number belongs to (`whatsapp.catalog.
load_cart_products_for_phone`) and passes what it found here. A found product is
`linked`: `product_id` is its id, `name` its Galería name, and `price_mismatch` says the
cart's price or currency differs from Galería's at the moment of recording (a Galería
price or currency that is not set is never a difference); a flagged line also stores
the Galería price it was compared to (`gallery_unit_price`, `gallery_currency`).
Anything else is not linked: `product_id` is the raw retailer id, `name` is empty (the
UI words it), `retailer_id` keeps the raw value either way. The cart's own prices are
the truth (`item_price × quantity`, never Galería's). A line is skipped unless its
quantity is an integer in 1–`MAX_CART_QTY` and its price is finite, above zero and at
most `MAX_CART_PRICE` (rounded to the cent). At most `MAX_CART_LINES` lines and
`MAX_NOTE_CHARS` of note are kept; the record then says `lines_truncated` /
`note_truncated`. Readers skip a stored value beyond sane bounds instead of raising.
**Mixed currencies** are never added together: `total` is `"0"`, `currency` is `None`
and `totals` carries one decimal string per currency (`""` for a line without one);
`OrderSummary.totals_by_currency` / `mixed_currency` expose it.

**Idempotent per message.** Both writers key on `source_message_id`: the same
confirmation (or the same cart delivered twice) keeps the first record and its
`confirmed_at` (for a cart: the message's timestamp). `recorded_order_message_ids` also
covers the archive, so a late replay of an older cart never displaces a newer order.

**A replayed cart is a repair, or nothing.** The handler stores the message and the
state in two transactions; when Meta retries a cart whose message row already exists,
`cart_needs_repair` decides: at least one readable line, the `wamid` in neither the
current order nor the archive, and the message timestamp strictly after the current
order's `confirmed_at` (or no current order). Only then did the first run die before
its save, and the replay records the order as a first delivery would. Anything else is
a no-op (a cart already on record, an old cart pushed out of the archive, a cart with
no readable line).

**No order is overwritten without a trace.** When a confirmation from a different
message replaces the current order, the previous record first moves to the reserved
key `CTX_PREVIOUS_ORDERS` (`"_orders_previous"`): a list, newest first, capped at
`MAX_PREVIOUS_ORDERS`, each entry `{"order": <record>, "archived_at": iso, "payment":
<the `_payment` record as it stood, or null>}`. The payment snapshot is kept only when
that `_payment` belonged to the archived order (`order_message_id` ==
`source_message_id`); the handler's save re-takes it from the row as stored, in the
same statement (`repository.save_thread_state(archive_payment=True)`), and the current
`_payment` is never carried over to the new order. `read_previous_orders` reads the
archive; `cart_message_ids` names the inbound messages whose cart is still on record
(current or archived), so the chat can tie a cart bubble to its order.

After a confirmed handoff the handler also clears the engine's working order (`order`,
`order_confirmed`), so a conversation resumed later starts a new order instead of
appending to — or silently re-confirming — the one already handed over.

**A Flow order (m-25362555).** The «Hacer pedido» WhatsApp Flow completes with an `nfm_reply`
whose `response_json` carries `{producto, cantidad, entrega, direccion, notas}`;
`flow_order_from_response` reads it and `record_flow_order` stores it in the same
`_order` slot (`source = "flow"`, one
unlinked line with the customer's own words as the name, no price: `total` "0"; the
customer's note is the record's `note`, the delivery choice `collected["entrega"]` with the
values the menu engine uses, so the order card words it as for a menu order). Same
idempotency on `source_message_id`. The thread goes to a person; with active payment
methods the handler also asks how to pay (m-25389303).

The response is read with the `FormSpec` of the Flow that was answered (m-25379646); every
other field lands in `collected[key]` as `{"key", "label", "value"}`, and the record keeps
`spec_version` / `spec_hash`. A Flow with no stored spec is read leniently with
`load_unstored_spec` (only product and quantity can fail it); with a stored spec, a missing required
field or a value of the wrong type makes the response unreadable (except the address of a live
order that is picked up).

**A live Flow order is linked (m-25379654).** The live form also answers `product_id`,
`unit_price` and `currency`, all untrusted: the handler looks the id up among the products of
the receiving number's brand, as for a cart. A found product gives the line its Galería name
and `linked`; the price stays the one the customer saw and `price_mismatch` says it is not
Galería's now (here a price missing on one side IS a difference: the form only ever shows
Galería's). An id that is not found leaves the unlinked, unpriced line of a fixed form.

**Several products (live forms from 0.2.0 on).** With two or more, the answer carries `producto_1`,
`product_id_1`, `cantidad_1`, `unit_price_1`, `currency_1`, `producto_2`… and no bare
`producto`: each is a line, read and checked like the single one. A numbered line without a
product or a whole quantity (or a number out of sequence) makes the whole answer unreadable,
never a shorter order. A total that leaves out an unpriced line is never shown as the total
(`OrderSummary.partial_prices`).

**A menu cart left behind (m-25396782).** A form sent while an order was still being built in
the menu does not take that order in: `add_unfinished_cart` writes its lines as one more
labelled answer in `collected`, which the order card in Chats shows. They are text there, never
`items`, so no total, payment card or stock check counts them.

**The owner's confirmation.** `owner_confirmed` (`{at, by, stock}`) is written on the current
record by `order_confirm.confirm_order`, for a `confirmable` order only: a cart or a Flow
order with a linked line, marked `"confirmable": true` when it is recorded. A cart stored
before that mark existed is never confirmable (its goods may have left weeks ago), and a menu
order is not confirmed by the owner.

Pure: no I/O, no clock (the caller passes every instant).
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any, Final
from uuid import UUID

from qualify_api.whatsapp.flow_builder import (
    MAX_ORDER_LINES,
    NOTES_KEY,
    FormField,
    FormSpec,
    load_default_spec,
    load_unstored_spec,
    spec_hash,
)
from qualify_api.whatsapp.menus.engine import format_money

# Reserved keys inside `whatsapp_thread_state.context` (leading `_`: never an engine key).
CTX_ORDER_RECORD: Final = "_order"
CTX_PREVIOUS_ORDERS: Final = "_orders_previous"
#: The `collected` answer that names a menu cart the customer left unfinished.
UNFINISHED_CART_KEY: Final = "carrito_sin_confirmar"
UNFINISHED_CART_LABEL: Final = "Pregúntale si también quiere esto, que dejó pendiente"
MAX_PREVIOUS_ORDERS: Final = 5

SOURCE_MENU: Final = "menu"
SOURCE_CART: Final = "cart"
#: Provenance of a cart record (the pipeline that built it).
CART_ENGINE_VERSION: Final = "wa-native-cart-0.1.0"

ORDER_READY_HEADLINE: Final = "¡Tu pedido está listo!"
ORDER_READY_CLOSING: Final = "Gracias por tu pedido."
#: Bounds of a cart (m-25018684 review): anything outside is not a line we can trust.
MAX_CART_LINES: Final = 100
MAX_NOTE_CHARS: Final = 1000
MAX_CART_QTY: Final = 10_000
MAX_CART_PRICE: Final = Decimal("1E12")
#: Readers skip a stored amount or quantity beyond these (an old or hand-made record),
#: so a card, a caption or «Pedido listo» never raises on it.
_MAX_READ_AMOUNT: Final = Decimal("1E15")
_MAX_READ_QTY: Final = 1_000_000
_CENT: Final = Decimal("0.01")

#: m-25362555: provenance of an order a customer placed through a WhatsApp Flow.
SOURCE_FLOW: Final = "flow"
FLOW_ENGINE_VERSION: Final = "wa-flow-order-0.3.0"
#: The Flow's `entrega` ids → what the thread reads, and → the `collected["entrega"]` value
#: the menu engine uses (`menus.engine.DELIVERY_PICKUP` / `DELIVERY_HOME`).
FLOW_DELIVERY_LABELS: Final = {"retiro": "Paso a recogerlo", "envio": "Envío a domicilio"}
_FLOW_DELIVERY_COLLECTED: Final = {"retiro": "Pasa a buscarlo", "envio": "A domicilio"}
MAX_FLOW_PRODUCT_CHARS: Final = 200
MAX_FLOW_CURRENCY_CHARS: Final = 10
#: `response_json` comes from outside: anything longer is not parsed at all.
MAX_FLOW_RESPONSE_CHARS: Final = 50_000
#: The chat text of an unreadable response: WhatsApp's own text body limit.
MAX_RAW_TEXT_CHARS: Final = 4096
#: Names of the keys Qualify assigns, for a response read without its spec.
_FLOW_KEY_NAMES: Final = {
    "producto": "Producto",
    "cantidad": "Cantidad",
    "entrega": "Entrega",
    "direccion": "Dirección",
    "fecha": "Fecha",
    "nombre": "Nombre",
    "telefono": "Teléfono",
    "notas": "Notas",
}

#: «Pedido listo» line for a cart product that is not in Galería: its catalog code.
UNLINKED_PRODUCT_LABEL: Final = "Producto (código {code})"
#: What a total that leaves unpriced lines out of a form order is called.
PARTIAL_TOTAL_LABEL: Final = "Total de los productos con precio"


@dataclass(frozen=True)
class OrderLine:
    product_id: str
    name: str
    qty: int
    unit_price: Decimal | None = None
    currency: str | None = None
    #: Cart only: the raw `product_retailer_id` Meta sent (`None` on a menu line).
    retailer_id: str | None = None
    #: A Galería product (always for a menu line; a cart line whose id was found).
    linked: bool = True
    #: Cart or live Flow: the price the customer saw was not Galería's when recorded.
    price_mismatch: bool = False
    #: Set only with `price_mismatch`: the Galería price it was compared to.
    gallery_unit_price: Decimal | None = None
    gallery_currency: str | None = None

    @property
    def line_total(self) -> Decimal | None:
        return None if self.unit_price is None else self.unit_price * self.qty


@dataclass(frozen=True)
class OrderSummary:
    lines: tuple[OrderLine, ...]
    #: `Decimal("0")` when the order mixes currencies (see `totals_by_currency`).
    total: Decimal
    currency: str | None = None
    confirmed_at: datetime | None = None
    collected: dict[str, Any] = field(default_factory=dict)
    source_message_id: str | None = None
    #: `SOURCE_MENU` (a record without `source`), `SOURCE_CART` or `SOURCE_FLOW`.
    source: str = SOURCE_MENU
    #: Cart only: the WhatsApp catalog id and the customer's note.
    catalog_id: str | None = None
    note: str | None = None
    #: Only for an order that mixes currencies: one total per currency (`""` = none).
    totals_by_currency: dict[str, Decimal] = field(default_factory=dict)
    #: Cart only: more than `MAX_CART_LINES` lines / a note over `MAX_NOTE_CHARS` were cut.
    lines_truncated: bool = False
    note_truncated: bool = False
    #: The owner confirms it: marked when recorded (a cart or a Flow order with a Galería
    #: product), so an older record never is.
    confirmable: bool = False
    #: When a person of the business confirmed it (`order_confirm`), `None` = not yet.
    owner_confirmed_at: datetime | None = None

    @property
    def awaits_owner(self) -> bool:
        return self.confirmable and self.owner_confirmed_at is None

    @property
    def item_count(self) -> int:
        return sum(line.qty for line in self.lines)

    @property
    def is_cart(self) -> bool:
        return self.source == SOURCE_CART

    @property
    def is_flow(self) -> bool:
        return self.source == SOURCE_FLOW

    @property
    def has_prices(self) -> bool:
        """Some line has a unit price (a Flow order has none: no total to show or send)."""
        return any(line.unit_price is not None for line in self.lines)

    @property
    def partial_prices(self) -> bool:
        """A form order where the total leaves some line out."""
        return (
            self.is_flow and self.has_prices and any(line.unit_price is None for line in self.lines)
        )

    @property
    def mixed_currency(self) -> bool:
        return len(self.totals_by_currency) > 1


@dataclass(frozen=True)
class CartProduct:
    """A Galería product a cart line points at, as the handler's lookup returned it."""

    product_id: str
    name: str
    price_amount: Decimal | None = None
    price_currency: str | None = None


@dataclass(frozen=True)
class PreviousPayment:
    """How the payment of an archived order stood when it was replaced."""

    status: str | None
    choice: str
    method_name: str | None = None
    currency: str | None = None
    pay_on_delivery: bool = False
    order_message_id: str | None = None
    confirmed_at: datetime | None = None


@dataclass(frozen=True)
class PreviousOrder:
    order: OrderSummary
    archived_at: datetime | None = None
    payment: PreviousPayment | None = None


def _decimal(value: Any) -> Decimal | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        out = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
    return out if out.is_finite() else None


def _qty(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    try:
        qty = int(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return qty if qty > 0 else None


def _amount(value: Any) -> Decimal | None:
    """A stored money value as the readers take it: `None` beyond `_MAX_READ_AMOUNT`."""
    out = _decimal(value)
    return out if out is not None and abs(out) <= _MAX_READ_AMOUNT else None


def _read_qty(value: Any) -> int | None:
    qty = _qty(value)
    return qty if qty is not None and qty <= _MAX_READ_QTY else None


def _cart_qty(value: Any) -> int | None:
    """A cart quantity: an integer value (`2`, `"2"`, `2.0`) in 1–`MAX_CART_QTY`; `2.9`,
    `"dos"`, `True` are not one."""
    if isinstance(value, bool):
        return None
    number = _decimal(value)
    # The range first: `int()` of a huge exponent («1e99999») would stall the worker.
    if number is None or not 1 <= number <= MAX_CART_QTY:
        return None
    return int(number) if number == number.to_integral_value() else None


def _cart_price(value: Any) -> Decimal | None:
    """A cart unit price: finite, above zero, at most `MAX_CART_PRICE`, to the cent."""
    price = _decimal(value)
    if price is None or price <= 0 or price > MAX_CART_PRICE:
        return None
    return price.quantize(_CENT, rounding=ROUND_HALF_UP)


def _when(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None


def _currency(value: Any) -> str | None:
    return (value.strip().upper() or None) if isinstance(value, str) else None


def _uuid_text(value: str) -> str | None:
    try:
        return str(UUID(value.strip()))
    except (ValueError, AttributeError):
        return None


def _line_totals(items: Sequence[Mapping[str, Any]]) -> dict[str, Decimal]:
    """One total per currency (`""` = lines without one) over the priced lines."""
    totals: dict[str, Decimal] = {}
    for item in items:
        price = _amount(item.get("unit_price"))
        qty = _read_qty(item.get("qty"))
        if price is None or qty is None:
            continue
        code = _currency(item.get("currency")) or ""
        totals[code] = totals.get(code, Decimal("0")) + price * qty
    return dict(sorted(totals.items()))


def _totals_fields(totals: Mapping[str, Decimal]) -> dict[str, Any]:
    """`total` + `currency` for one currency (or none); `total` "0", `currency` None and
    `totals` (one decimal string per currency, sorted) for several."""
    if len(totals) > 1:
        return {
            "total": "0",
            "currency": None,
            "totals": {code: str(amount) for code, amount in sorted(totals.items())},
        }
    if not totals:
        return {"total": "0", "currency": None}
    ((code, amount),) = totals.items()
    return {"total": str(amount), "currency": code or None}


def order_totals(order: OrderSummary) -> dict[str, Decimal]:
    """The order's total per currency (`""` = none): `totals_by_currency` when it mixes
    currencies, else its single `{currency: total}`. What a payment card prints."""
    if order.mixed_currency:
        return dict(order.totals_by_currency)
    return {order.currency or "": order.total}


def order_total_label(order: OrderSummary) -> str:
    """«COP 58.000 + USD 7» for an order in several currencies, «USD 7» for one."""
    return " + ".join(
        format_money(amount, code or None) for code, amount in order_totals(order).items()
    )


# --- the menu record -------------------------------------------------------------------


def order_record_from_handoff(
    summary: Mapping[str, Any],
    *,
    confirmed_at: datetime,
    source_message_id: str | None = None,
) -> dict[str, Any] | None:
    """The `_order` record for a handoff summary, or `None` when the handoff does not
    carry a confirmed, non-empty order (a «hablar con una persona» handoff, an
    unknown-input handoff, an order confirmed with nothing in it). `source_message_id`
    is the `wamid` of the inbound message whose step produced the handoff."""
    if summary.get("order_confirmed") is not True:
        return None
    items: list[dict[str, Any]] = []
    for line in summary.get("order") or []:
        if not isinstance(line, Mapping):
            continue
        qty = _qty(line.get("qty", 1))
        product_id = line.get("product_id")
        if qty is None or not product_id:
            continue
        price = _decimal(line.get("price"))
        items.append(
            {
                "product_id": str(product_id),
                "name": str(line.get("name") or ""),
                "qty": qty,
                "unit_price": str(price) if price is not None else None,
                "currency": _currency(line.get("currency")),
            }
        )
    if not items:
        return None
    # The totals come from the lines (never from the summary's single `total`): an order
    # in several currencies is never added up (Bianki, 2026-11-30) — same shape as a cart.
    totals = _line_totals(items)
    collected = summary.get("collected")
    return {
        "items": items,
        **_totals_fields(totals),
        "confirmed_at": confirmed_at.isoformat(),
        "collected": dict(collected) if isinstance(collected, Mapping) else {},
        "source_message_id": source_message_id,
        "engine_version": summary.get("engine_version"),
        # m-25192038: the customer's note on the order («Sin cebolla»), for the owner.
        **(
            {"note": note[:MAX_NOTE_CHARS]}
            if isinstance(note := summary.get("note"), str) and note.strip()
            else {}
        ),
    }


# --- the cart record -------------------------------------------------------------------


def cart_product_ids(items: Sequence[Mapping[str, Any]]) -> tuple[UUID, ...]:
    """The distinct retailer ids of a cart that parse as UUIDs — the only ones that can
    be Galería products (ADR 48 uploads `brand_products.id` as the retailer id)."""
    out: dict[str, UUID] = {}
    for item in items:
        if not isinstance(item, Mapping):
            continue
        raw = item.get("product_retailer_id")
        text = _uuid_text(raw) if isinstance(raw, str) else None
        if text is not None:
            out.setdefault(text, UUID(text))
    return tuple(out.values())


def cart_record(
    *,
    items: Sequence[Mapping[str, Any]],
    products: Mapping[str, CartProduct],
    confirmed_at: datetime,
    source_message_id: str,
    catalog_id: str | None = None,
    note: str | None = None,
) -> dict[str, Any] | None:
    """The `_order` record for a catalog cart, or `None` when no line survives.

    `items` are Meta's `order.product_items` as mappings; `products` is what the
    handler's lookup returned, keyed by the product id as canonical UUID text (only the
    receiving brand's products: an id of another brand or tenant is simply absent)."""
    lines: list[dict[str, Any]] = []
    totals: dict[str, Decimal] = {}
    lines_truncated = False
    for item in items:
        if not isinstance(item, Mapping):
            continue
        raw_id = item.get("product_retailer_id")
        retailer_id = (
            str(raw_id).strip()
            if isinstance(raw_id, str | int) and not isinstance(raw_id, bool)
            else ""
        )
        qty = _cart_qty(item.get("quantity"))
        price = _cart_price(item.get("item_price"))
        if not retailer_id or qty is None or price is None:
            continue
        if len(lines) >= MAX_CART_LINES:
            lines_truncated = True
            break
        currency = _currency(item.get("currency"))
        key = _uuid_text(retailer_id)
        product = products.get(key) if key is not None else None
        if product is not None:
            galeria_price = _amount(product.price_amount)
            galeria_currency = _currency(product.price_currency)
            # A Galería price or currency that is not set is never a difference.
            mismatch = (galeria_price is not None and galeria_price != price) or (
                galeria_currency is not None and galeria_currency != currency
            )
            line = {
                "product_id": product.product_id,
                "name": product.name,
                "linked": True,
                "price_mismatch": mismatch,
            }
            if mismatch:
                line["gallery_unit_price"] = (
                    str(galeria_price) if galeria_price is not None else None
                )
                line["gallery_currency"] = galeria_currency
        else:
            line = {
                "product_id": retailer_id,
                "name": "",
                "linked": False,
                "price_mismatch": False,
            }
        lines.append(
            {
                **line,
                "qty": qty,
                "unit_price": str(price),
                "currency": currency,
                "retailer_id": retailer_id,
            }
        )
        totals[currency or ""] = totals.get(currency or "", Decimal("0")) + price * qty
    if not lines:
        return None
    note_text = (note or "").strip()
    note_truncated = len(note_text) > MAX_NOTE_CHARS
    record: dict[str, Any] = {
        "items": lines,
        "confirmed_at": confirmed_at.isoformat(),
        "collected": {},
        "source_message_id": source_message_id,
        "engine_version": CART_ENGINE_VERSION,
        "source": SOURCE_CART,
        "catalog_id": catalog_id or None,
        "confirmable": any(line["linked"] for line in lines),
        "note": note_text[:MAX_NOTE_CHARS] or None,
    }
    if lines_truncated:
        record["lines_truncated"] = True
    if note_truncated:
        record["note_truncated"] = True
    if len(totals) == 1:
        ((currency_key, total),) = totals.items()
        record.update(total=str(total), currency=currency_key or None)
    else:
        record.update(
            total="0",
            currency=None,
            totals={code: str(amount) for code, amount in sorted(totals.items())},
        )
    return record


# --- the Flow record (m-25362555) -------------------------------------------------------


@dataclass(frozen=True)
class FlowField:
    """A form field beyond product, quantity, delivery and notes, as the owner labelled it."""

    key: str
    label: str
    value: str


@dataclass(frozen=True)
class FlowLine:
    """One product of a form's answer. All but the name and quantity: live form only."""

    product: str
    qty: int
    product_id: UUID | None = None
    unit_price: Decimal | None = None
    currency: str | None = None


@dataclass(frozen=True)
class FlowOrder:
    """What the «Hacer pedido» Flow's form carried, validated against its spec. The first
    product is on the order itself, the others in `more`."""

    product: str
    qty: int
    #: `"retiro"` / `"envio"`, or `None` when the form sent anything else.
    delivery: str | None = None
    #: The owner's label for it; `None` when the Flow stores no spec.
    delivery_label: str | None = None
    notes: str | None = None
    notes_label: str = "Notas"
    fields: tuple[FlowField, ...] = ()
    #: Provenance: the spec it was read with.
    spec_version: int | None = None
    spec_hash: str | None = None
    #: Live form only, as the phone sent them (untrusted): the product and what it cost.
    product_id: UUID | None = None
    unit_price: Decimal | None = None
    currency: str | None = None
    more: tuple[FlowLine, ...] = ()

    @property
    def lines(self) -> tuple[FlowLine, ...]:
        first = FlowLine(self.product, self.qty, self.product_id, self.unit_price, self.currency)
        return (first, *self.more)


def parse_flow_response(raw: Any) -> dict[str, Any] | None:
    """`nfm_reply.response_json` (a JSON string) as an object; `None` for anything that is
    not one (malformed JSON, a list, a number, far too long) — never raises."""
    if isinstance(raw, str):
        if len(raw) > MAX_FLOW_RESPONSE_CHARS:
            return None
        try:
            raw = json.loads(raw)
        except (ValueError, RecursionError):
            return None
    return raw if isinstance(raw, dict) else None


def _clean(text: str) -> str:
    """Postgres takes neither NUL nor a lone surrogate, and both can arrive escaped."""
    return text.encode("utf-8", "ignore").decode("utf-8").replace("\x00", "").strip()


def _empty(raw: Any) -> bool:
    return raw is None or (isinstance(raw, str) and not _clean(raw))


def _pair(label: str, value: str) -> str:
    """«Label: value»; a label that asks takes no colon."""
    return f"{label} {value}" if label.endswith("?") else f"{label}: {value}"


def _raw_value(key: str, kind: str | None, raw: Any) -> str:
    """An answer of an unreadable response as a person reads it; what is not
    recognised stays as it came."""
    if isinstance(raw, bool):
        return "Sí" if raw else "No"
    text = str(raw)
    word = text.strip().lower()
    if kind == "delivery" or key == "entrega":
        return FLOW_DELIVERY_LABELS.get(word, text)
    if kind == "checkbox":
        return {"true": "Sí", "false": "No"}.get(word, text)
    if kind == "datetime" or key == "fecha":
        try:
            return date.fromisoformat(word).strftime("%d/%m/%Y")
        except ValueError:
            return text
    return text


def _field_value(item: FormField, raw: Any) -> str | None:
    """A field's answer as a person reads it (`delivery`: its id); `None` when it is
    empty or not a value of this kind."""
    if item.kind == "checkbox":
        if isinstance(raw, str):
            raw = {"true": True, "false": False}.get(raw.strip().lower())
        if not isinstance(raw, bool) or (item.required and not raw):
            return None
        return "Sí" if raw else "No"
    if item.kind == "quantity":
        qty = _cart_qty(raw)
        return None if qty is None else str(qty)
    if not isinstance(raw, str | int) or isinstance(raw, bool):
        return None
    text = _clean(str(raw))
    if item.kind == "product":
        return text[:MAX_FLOW_PRODUCT_CHARS] or None
    if item.kind == "delivery":
        return text.lower() if text.lower() in FLOW_DELIVERY_LABELS else None
    if item.kind == "choice":
        return text if text in (item.options or ()) else None
    if item.kind == "datetime":
        try:
            return date.fromisoformat(text).strftime("%d/%m/%Y")
        except ValueError:
            return None
    return text[:MAX_NOTE_CHARS] or None


def _flow_prices(data: Mapping[str, Any], suffix: str) -> dict[str, Any]:
    """A live line's `product_id`, `unit_price` and `currency`, each `None` when unreadable."""
    product_id = data.get(f"product_id{suffix}")
    currency = data.get(f"currency{suffix}")
    product_key = _uuid_text(product_id) if isinstance(product_id, str) else None
    return {
        "product_id": UUID(product_key) if product_key else None,
        # 0 after rounding: none
        "unit_price": _cart_price(data.get(f"unit_price{suffix}")) or None,
        "currency": (
            _currency(_clean(currency)[:MAX_FLOW_CURRENCY_CHARS])
            if isinstance(currency, str)
            else None
        ),
    }


_LINE_KEYS: Final = ("producto", "cantidad", "product_id", "unit_price", "currency")


def _line_numbers(data: Mapping[str, Any]) -> set[str]:
    """The `<n>` of every `<line key>_<n>` in an answer: any of them makes it a numbered one."""
    parts = (key.rpartition("_") for key in data)
    return {n for name, _, n in parts if name in _LINE_KEYS and n.isdigit()}


def _numbered_lines(data: Mapping[str, Any]) -> list[FlowLine] | None:
    """The lines of an answer with several products; `None` when any of them is broken."""
    numbers = _line_numbers(data)
    if len(numbers) > MAX_ORDER_LINES or numbers != {str(n) for n in range(1, len(numbers) + 1)}:
        return None
    lines: list[FlowLine] = []
    for n in range(1, len(numbers) + 1):
        raw = data.get(f"producto_{n}")
        name = _clean(raw)[:MAX_FLOW_PRODUCT_CHARS] if isinstance(raw, str) else ""
        qty = _cart_qty(data.get(f"cantidad_{n}"))
        if not name or qty is None:
            return None
        lines.append(FlowLine(name, qty, **_flow_prices(data, f"_{n}")))
    return lines


def flow_order_from_response(
    data: Mapping[str, Any], spec: FormSpec | None = None
) -> FlowOrder | None:
    """The order of a Flow response, read with the answered Flow's `spec` (`None`: the
    Flow stores none, see the module docs). `None` when it has no product or no whole,
    positive quantity, or breaks a stored spec. Keys the spec does not name are ignored."""
    strict = spec is not None
    spec = spec or load_unstored_spec()
    values: dict[str, str] = {}
    fields: list[FlowField] = []
    notes_label = "Notas"
    delivery_label: str | None = None
    numbered: list[FlowLine] | None = None
    if _line_numbers(data):
        if "producto" in data or "cantidad" in data:  # two shapes at once: neither is trusted
            return None
        numbered = _numbered_lines(data)
        if numbered is None:
            return None
    # The live endpoint (the only sender of a `product_id`) drops the address of a pickup.
    live_pickup = (numbered is not None or "product_id" in data) and data.get("entrega") == "retiro"
    for item in (f for screen in spec.screens for f in screen.fields):
        if numbered and item.kind in ("product", "quantity"):
            continue
        raw = data.get(item.key)
        value = _field_value(item, raw)
        if value is None:
            answered = not _empty(raw)
            if live_pickup and item.kind == "address" and not answered:
                continue
            if item.kind in ("product", "quantity") or (strict and (item.required or answered)):
                return None
            continue
        values[item.kind if item.kind in ("product", "quantity", "delivery") else item.key] = value
        if strict and item.kind == "delivery":
            delivery_label = item.label
        if item.key == NOTES_KEY:
            notes_label = item.label
        elif item.kind not in ("product", "quantity", "delivery"):
            fields.append(FlowField(item.key, item.label, value))
    first, *more = numbered or [
        FlowLine(values["product"], int(values["quantity"]), **_flow_prices(data, ""))
    ]
    return FlowOrder(
        product=first.product,
        qty=first.qty,
        delivery=values.get("delivery"),
        delivery_label=delivery_label,
        notes=values.get(NOTES_KEY),
        notes_label=notes_label,
        fields=tuple(fields),
        spec_version=spec.spec_version,
        spec_hash=spec_hash(spec),
        product_id=first.product_id,
        unit_price=first.unit_price,
        currency=first.currency,
        more=tuple(more),
    )


def with_sent_address(order: FlowOrder, data: Mapping[str, Any]) -> FlowOrder:
    """For the chat text of a reply whose Flow is unknown: it may be the current standard
    form, and the unstored spec it was read with would drop the address."""
    item = next(f for s in load_default_spec().screens for f in s.fields if f.kind == "address")
    value = _field_value(item, data.get(item.key))
    if value is None:
        return order
    return replace(order, fields=(*order.fields, FlowField(item.key, item.label, value)))


def flow_order_text(order: FlowOrder) -> str:
    """What the chat shows for the customer's reply:
    «Pedido: 2 × Arepa · Envío a domicilio · Notas: sin queso»."""
    parts = ["Pedido: " + ", ".join(f"{line.qty} × {line.product}" for line in order.lines)]
    if order.delivery is not None:
        parts.append(FLOW_DELIVERY_LABELS[order.delivery])
    parts += [_pair(f.label, f.value) for f in order.fields]
    if order.notes:
        parts.append(_pair(order.notes_label, order.notes))
    return " · ".join(parts)


def flow_raw_text(data: Mapping[str, Any], spec: FormSpec | None = None) -> str | None:
    """What the chat shows for a response that is not an order: every answer as it came
    (never the token), so a person can read it. `None` when there is nothing to show."""
    known = {f.key: f for screen in spec.screens for f in screen.fields} if spec else {}
    # The form's own order (else the usual one), so a cut never takes the product first.
    order = [*known] if spec else [*_FLOW_KEY_NAMES]
    numbered = {
        f"{key}_{n}": f"{_FLOW_KEY_NAMES[key]} {n}"
        for n in range(1, MAX_ORDER_LINES + 1)
        for key in ("producto", "cantidad")
    }
    order = [*numbered, *order]
    keys = [k for k in order if k in data] + [k for k in data if k not in order]
    parts: list[str] = []
    for key in keys:
        raw = data[key]
        if key == "flow_token" or _empty(raw):
            continue
        item = known.get(key)
        label = item.label if item else (_FLOW_KEY_NAMES | numbered).get(key, "Otro dato")
        value = _clean(_raw_value(key, item.kind if item else None, raw))
        if len(value) > MAX_NOTE_CHARS:
            value = value[: MAX_NOTE_CHARS - 1] + "…"
        parts.append(_pair(label, value))
    if not parts:
        return None
    text = "Respuesta del formulario: " + " · ".join(parts)
    return text if len(text) <= MAX_RAW_TEXT_CHARS else text[: MAX_RAW_TEXT_CHARS - 1] + "…"


def _collected_delivery(order: FlowOrder) -> dict[str, Any]:
    """`collected["entrega"]`: the menu engine's value, with the owner's label when the
    Flow stores a spec."""
    if order.delivery is None:
        return {}
    value: Any = _FLOW_DELIVERY_COLLECTED[order.delivery]
    if order.delivery_label:
        value = {"key": "entrega", "label": order.delivery_label, "value": value}
    return {"entrega": value}


def _flow_line(order: FlowLine, product: CartProduct | None) -> dict[str, Any]:
    if product is None:
        return {
            "product_id": order.product,
            "name": order.product,
            "qty": order.qty,
            "unit_price": None,
            "currency": None,
            "linked": False,
        }
    price = order.unit_price
    now = _amount(product.price_amount) or None
    now_currency = _currency(product.price_currency)
    mismatch = price != now or (price is not None and order.currency != now_currency)
    line = {
        "product_id": product.product_id,
        "name": product.name,
        "qty": order.qty,
        "unit_price": None if price is None else str(price),
        "currency": None if price is None else order.currency,
        "linked": True,
        "price_mismatch": mismatch,
    }
    if mismatch:
        line |= {
            "gallery_unit_price": None if now is None else str(now),
            "gallery_currency": now_currency,
        }
    return line


def flow_order_record(
    order: FlowOrder,
    *,
    confirmed_at: datetime,
    source_message_id: str,
    flow_id: UUID,
    products: Mapping[str, CartProduct] | None = None,
) -> dict[str, Any]:
    """`products` are the lines' `product_id`s as found among the receiving brand's
    products, by canonical UUID text."""
    lines = [_flow_line(line, (products or {}).get(str(line.product_id))) for line in order.lines]
    return {
        "items": lines,
        **_totals_fields(_line_totals(lines)),
        "confirmed_at": confirmed_at.isoformat(),
        "collected": {
            **_collected_delivery(order),
            **{f.key: {"key": f.key, "label": f.label, "value": f.value} for f in order.fields},
        },
        "source_message_id": source_message_id,
        "engine_version": FLOW_ENGINE_VERSION,
        "source": SOURCE_FLOW,
        "flow_id": str(flow_id),
        "confirmable": any(line["linked"] for line in lines),
        "spec_version": order.spec_version,
        "spec_hash": order.spec_hash,
        **({"note": order.notes} if order.notes else {}),
    }


def unfinished_cart_text(lines: Any, note: Any = None) -> str:
    """«2 × Pizza, 1 × Jugo · Nota: sin queso» of the engine's working cart; "" when it is
    empty. No prices: the order was never placed."""
    if not isinstance(lines, list):
        return ""
    names = [
        f"{line.get('qty', 1)} × {line.get('name') or line.get('product_id')}"
        for line in lines
        if isinstance(line, Mapping)
    ]
    text = ", ".join(names)
    if text and isinstance(note, str) and note.strip():
        text += f" · Nota: {note.strip()}"
    return text


def add_unfinished_cart(record: dict[str, Any], text: str) -> None:
    record["collected"][UNFINISHED_CART_KEY] = {
        "key": UNFINISHED_CART_KEY,
        "label": UNFINISHED_CART_LABEL,
        "value": text,
    }


def record_flow_order(
    context: dict[str, Any],
    order: FlowOrder,
    *,
    confirmed_at: datetime,
    source_message_id: str,
    archived_at: datetime,
    flow_id: UUID,
    products: Mapping[str, CartProduct] | None = None,
    payment: Any = None,
) -> bool:
    """Store a Flow response as the thread's current order (`context` mutated). `False`
    when this message is already recorded (current or archived); otherwise archives the
    current order as every writer does."""
    if source_message_id in recorded_order_message_ids(context):
        return False
    record = flow_order_record(
        order,
        confirmed_at=confirmed_at,
        source_message_id=source_message_id,
        flow_id=flow_id,
        products=products,
    )
    return _store(context, record, archived_at=archived_at, payment=payment)


# --- writing: idempotency and the archive ----------------------------------------------


def recorded_order_message_ids(context: Mapping[str, Any] | None) -> frozenset[str]:
    """Every `source_message_id` of the current order and of the archived ones."""
    out: set[str] = set()
    for record in _records(context):
        source = record.get("source_message_id")
        if isinstance(source, str) and source:
            out.add(source)
    return frozenset(out)


def cart_message_ids(context: Mapping[str, Any] | None) -> frozenset[str]:
    """The inbound `wamid`s of the carts on record (current order + archive), so the chat
    can tie a cart message (`media_type = 'order'`) to its order card."""
    out: set[str] = set()
    for record in _records(context):
        source = record.get("source_message_id")
        if record.get("source") == SOURCE_CART and isinstance(source, str) and source:
            out.add(source)
    return frozenset(out)


def _records(context: Mapping[str, Any] | None) -> list[Mapping[str, Any]]:
    if not context:
        return []
    out: list[Mapping[str, Any]] = []
    current = context.get(CTX_ORDER_RECORD)
    if isinstance(current, Mapping):
        out.append(current)
    previous = context.get(CTX_PREVIOUS_ORDERS)
    if isinstance(previous, list):
        for entry in previous:
            if isinstance(entry, Mapping) and isinstance(entry.get("order"), Mapping):
                out.append(entry["order"])
    return out


def cart_needs_repair(
    context: Mapping[str, Any] | None,
    *,
    items: Sequence[Mapping[str, Any]],
    source_message_id: str,
    message_at: datetime | None,
) -> bool:
    """A replayed cart must be recorded now: its first run died before the state save.
    True only when it has a readable line, its `wamid` is not on record (current or
    archived) and it is newer than the current order (or there is none)."""
    if message_at is None or source_message_id in recorded_order_message_ids(context):
        return False
    if (
        cart_record(
            items=items, products={}, confirmed_at=message_at, source_message_id=source_message_id
        )
        is None
    ):
        return False
    current = (context or {}).get(CTX_ORDER_RECORD)
    if not isinstance(current, Mapping):
        return True
    confirmed_at = _when(current.get("confirmed_at"))
    if confirmed_at is None:
        return False
    try:
        return message_at > confirmed_at
    except TypeError:  # a naive stored instant: cannot be compared, so never repaired
        return False


def payment_belongs_to(payment: Any, order: Mapping[str, Any]) -> bool:
    """`_payment` was written for this order (`order_message_id` == its source)."""
    if not isinstance(payment, Mapping):
        return False
    source = order.get("source_message_id")
    return bool(source) and payment.get("order_message_id") == source


def archive_entry(
    order: Mapping[str, Any], *, archived_at: datetime, payment: Any = None
) -> dict[str, Any]:
    """One `_orders_previous` entry; the payment snapshot only if it was this order's."""
    return {
        "order": dict(order),
        "archived_at": archived_at.isoformat(),
        "payment": dict(payment) if payment_belongs_to(payment, order) else None,
    }


# Compared when no `source_message_id` is known: the same content is the same record.
_CONTENT_KEYS: Final = ("items", "total", "currency", "collected")


def _store(
    context: dict[str, Any],
    record: dict[str, Any],
    *,
    archived_at: datetime,
    payment: Any,
) -> bool:
    existing = context.get(CTX_ORDER_RECORD)
    if isinstance(existing, Mapping):
        source = record.get("source_message_id")
        if source is not None:
            same = existing.get("source_message_id") == source
        else:
            same = all(existing.get(k) == record.get(k) for k in _CONTENT_KEYS)
        if same:
            return False
        previous = context.get(CTX_PREVIOUS_ORDERS)
        kept = [e for e in previous if isinstance(e, Mapping)] if isinstance(previous, list) else []
        entry = archive_entry(existing, archived_at=archived_at, payment=payment)
        context[CTX_PREVIOUS_ORDERS] = [entry, *kept][:MAX_PREVIOUS_ORDERS]
    context[CTX_ORDER_RECORD] = record
    return True


def record_confirmed_order(
    context: dict[str, Any],
    summary: Mapping[str, Any],
    *,
    confirmed_at: datetime,
    source_message_id: str | None = None,
    archived_at: datetime | None = None,
    payment: Any = None,
) -> bool:
    """Store the order of a confirmed handoff under `CTX_ORDER_RECORD` in `context`
    (mutated). Returns `True` when the record was written; `False` when there was nothing
    to record, or this very confirmation is already recorded — same `source_message_id`,
    or, without one, the same content — in which case the stored record (and its
    `confirmed_at`) is kept. A different confirmation replaces the record after moving
    the previous one to `CTX_PREVIOUS_ORDERS` (with `payment`, the thread's `_payment`
    as read, when it was that order's)."""
    record = order_record_from_handoff(
        summary, confirmed_at=confirmed_at, source_message_id=source_message_id
    )
    if record is None:
        return False
    return _store(context, record, archived_at=archived_at or confirmed_at, payment=payment)


def record_cart_order(
    context: dict[str, Any],
    *,
    items: Sequence[Mapping[str, Any]],
    products: Mapping[str, CartProduct],
    confirmed_at: datetime,
    source_message_id: str,
    archived_at: datetime,
    catalog_id: str | None = None,
    note: str | None = None,
    payment: Any = None,
) -> bool:
    """Store a catalog cart as the thread's current order (`context` mutated). `False`
    when no line survives, or this cart (`source_message_id`) is already recorded —
    current or archived. Otherwise archives the current order (see the module docs)."""
    if source_message_id in recorded_order_message_ids(context):
        return False
    record = cart_record(
        items=items,
        products=products,
        confirmed_at=confirmed_at,
        source_message_id=source_message_id,
        catalog_id=catalog_id,
        note=note,
    )
    if record is None:
        return False
    return _store(context, record, archived_at=archived_at, payment=payment)


# --- reading ---------------------------------------------------------------------------


def _summary_from_record(record: Any) -> OrderSummary | None:
    if not isinstance(record, Mapping):
        return None
    lines: list[OrderLine] = []
    for item in record.get("items") or []:
        if not isinstance(item, Mapping):
            continue
        qty = _read_qty(item.get("qty"))
        product_id = item.get("product_id")
        if qty is None or not product_id:
            continue
        retailer_id = item.get("retailer_id")
        linked = item.get("linked")
        mismatch = item.get("price_mismatch") is True
        gallery_currency = item.get("gallery_currency") if mismatch else None
        lines.append(
            OrderLine(
                product_id=str(product_id),
                name=str(item.get("name") or ""),
                qty=qty,
                unit_price=_amount(item.get("unit_price")),
                currency=item.get("currency") or None,
                retailer_id=str(retailer_id) if retailer_id else None,
                linked=linked if isinstance(linked, bool) else True,
                price_mismatch=mismatch,
                gallery_unit_price=_amount(item.get("gallery_unit_price")) if mismatch else None,
                gallery_currency=(
                    gallery_currency
                    if isinstance(gallery_currency, str) and gallery_currency
                    else None
                ),
            )
        )
    if not lines:
        return None
    collected = record.get("collected")
    source_id = record.get("source_message_id")
    source = record.get("source")
    totals: dict[str, Decimal] = {}
    raw_totals = record.get("totals")
    if isinstance(raw_totals, Mapping):
        for code, amount in raw_totals.items():
            value = _amount(amount)
            if isinstance(code, str) and value is not None:
                totals[code] = value
    total = _amount(record.get("total")) or Decimal("0")
    currency = record.get("currency") or None
    if source != SOURCE_CART and not totals:
        # A menu record written before 2026-11-30 summed every line into one amount
        # labelled with the first currency («USD 58.007»). Its lines are the truth: when
        # they carry two or more currencies it reads with one total per currency. The
        # stored record itself is never rewritten.
        by_line = _line_totals([i for i in record.get("items") or [] if isinstance(i, Mapping)])
        if len([code for code in by_line if code]) > 1:
            totals, total, currency = by_line, Decimal("0"), None
    catalog_id = record.get("catalog_id")
    note = record.get("note")
    owner = record.get("owner_confirmed")
    return OrderSummary(
        lines=tuple(lines),
        total=total,
        currency=currency,
        confirmed_at=_when(record.get("confirmed_at")),
        collected=dict(collected) if isinstance(collected, Mapping) else {},
        source_message_id=source_id if isinstance(source_id, str) else None,
        source=source if source in (SOURCE_CART, SOURCE_FLOW) else SOURCE_MENU,
        catalog_id=catalog_id if isinstance(catalog_id, str) and catalog_id else None,
        note=note if isinstance(note, str) and note else None,
        totals_by_currency=totals if len(totals) > 1 else {},
        lines_truncated=record.get("lines_truncated") is True,
        note_truncated=record.get("note_truncated") is True,
        confirmable=record.get("confirmable") is True,
        owner_confirmed_at=_when(owner.get("at")) if isinstance(owner, Mapping) else None,
    )


def read_order(context: Mapping[str, Any] | None) -> OrderSummary | None:
    """The thread's current order, or `None` when there is none (or the stored value is
    not an order record). Tolerant: a malformed line is skipped, never raised on — this
    feeds a UI card. A record written before carts existed reads exactly as before."""
    if not context:
        return None
    return _summary_from_record(context.get(CTX_ORDER_RECORD))


def _previous_payment(raw: Any) -> PreviousPayment | None:
    if not isinstance(raw, Mapping):
        return None
    status = raw.get("status")
    name = raw.get("name")
    currency = raw.get("currency")
    order_message_id = raw.get("order_message_id")
    return PreviousPayment(
        status=status if isinstance(status, str) and status else None,
        choice=str(raw.get("choice") or "none"),
        method_name=name if isinstance(name, str) and name else None,
        currency=currency if isinstance(currency, str) and currency else None,
        pay_on_delivery=raw.get("pay_on_delivery") is True,
        order_message_id=order_message_id if isinstance(order_message_id, str) else None,
        confirmed_at=_when(raw.get("confirmed_at")),
    )


def read_previous_orders(context: Mapping[str, Any] | None) -> tuple[PreviousOrder, ...]:
    """The archived orders, newest first (at most `MAX_PREVIOUS_ORDERS`). Tolerant: an
    entry that does not read as an order is skipped."""
    raw = (context or {}).get(CTX_PREVIOUS_ORDERS)
    if not isinstance(raw, list):
        return ()
    out: list[PreviousOrder] = []
    for entry in raw:
        if not isinstance(entry, Mapping):
            continue
        order = _summary_from_record(entry.get("order"))
        if order is None:
            continue
        out.append(
            PreviousOrder(
                order=order,
                archived_at=_when(entry.get("archived_at")),
                payment=_previous_payment(entry.get("payment")),
            )
        )
    return tuple(out)


def order_ready_request_key(thread_id: UUID, order: OrderSummary) -> str:
    """The outbox `request_key` of «Pedido listo» for THIS order of THIS chat
    (m-25192038): repeated taps of the owner queue one message (Bianki, 2026-11-30: three
    in 20 s). A deliberate «Reenviar» sends without it. The order is named by its
    provenance (`source_message_id`, else when it was confirmed), hashed to fit."""
    identity = order.source_message_id or (
        order.confirmed_at.isoformat() if order.confirmed_at is not None else ""
    )
    digest = hashlib.sha256(f"{thread_id}:{identity}".encode()).hexdigest()[:40]
    return f"order-ready:{digest}"


def order_ready_text(order: OrderSummary) -> str:
    """The «Pedido listo» quick reply: headline, one line per product, the total (when
    the order has prices). A cart
    product not in Galería is named by its catalog code; an order in several currencies
    gets one amount per currency."""
    out = [ORDER_READY_HEADLINE, ""]
    for line in order.lines:
        name = line.name
        if not line.linked and not name:
            name = UNLINKED_PRODUCT_LABEL.format(code=line.retailer_id or line.product_id)
        text = f"{line.qty} x {name}"
        if line.line_total is not None:
            # The line's own currency only: never borrowed from the order (a COP line
            # must not read USD).
            text += f" — {format_money(line.line_total, line.currency)}"
        out.append(text)
    # An order with no price at all (a Flow order) has no total to send.
    heading = PARTIAL_TOTAL_LABEL if order.partial_prices else "Total"
    out += ["", f"{heading}: {order_total_label(order)}"] if order.has_prices else [""]
    if order.partial_prices:
        out.append("Falta sumar los productos sin precio.")
    out.append(ORDER_READY_CLOSING)
    return "\n".join(out)


__all__ = [
    "CART_ENGINE_VERSION",
    "CTX_ORDER_RECORD",
    "CTX_PREVIOUS_ORDERS",
    "MAX_PREVIOUS_ORDERS",
    "ORDER_READY_CLOSING",
    "ORDER_READY_HEADLINE",
    "PARTIAL_TOTAL_LABEL",
    "SOURCE_CART",
    "SOURCE_FLOW",
    "SOURCE_MENU",
    "UNLINKED_PRODUCT_LABEL",
    "CartProduct",
    "FLOW_DELIVERY_LABELS",
    "FLOW_ENGINE_VERSION",
    "FlowField",
    "FlowLine",
    "FlowOrder",
    "OrderLine",
    "OrderSummary",
    "PreviousOrder",
    "PreviousPayment",
    "archive_entry",
    "cart_message_ids",
    "cart_needs_repair",
    "cart_product_ids",
    "cart_record",
    "flow_order_from_response",
    "flow_order_record",
    "flow_order_text",
    "add_unfinished_cart",
    "unfinished_cart_text",
    "flow_raw_text",
    "order_ready_request_key",
    "order_ready_text",
    "order_total_label",
    "order_totals",
    "order_record_from_handoff",
    "parse_flow_response",
    "payment_belongs_to",
    "read_order",
    "read_previous_orders",
    "record_cart_order",
    "record_confirmed_order",
    "record_flow_order",
    "recorded_order_message_ids",
]
