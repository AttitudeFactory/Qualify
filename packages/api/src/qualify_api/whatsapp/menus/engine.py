"""Deterministic menu engine (WA-14, pure half).

`step()` takes a validated `MenuDefinition`, the thread's current `ThreadMenuState`
and one `Inbound` event, and returns the outbound actions plus the next state. It is
**synchronous and pure**: no network, no DB, no clock, no randomness — the webhook
handler (WA-07) persists the returned state to `whatsapp_thread_state` and enqueues
the returned actions in `whatsapp_outbox`. Re-running `step` with the same inputs
yields the same outputs, which is what makes a replayed webhook delivery harmless.

Rules (backlog WA-14/WA-15, plan §5.3):

- A **paused** state (a person took the thread over, or a handoff happened) is inert:
  no actions, state returned unchanged. Resuming is the handler's decision.
- Global entries — a `/command`, an ice-breaker tap (arrives as its text), a keyword —
  route from **any** node. On a thread's first message (or Meta's `request_welcome`)
  with `entry.on_first_message` enabled, `entry.welcome` is sent before the node.
- An idle thread (`node_id is None`) that says something unrecognized re-enters at
  `start_node`, unless it is the first message and `on_first_message` is off.
- A `products` node renders the catalog as a list: one section per category, at most
  `page_size` rows per message, one row spent on "Ver más" when the catalog overflows.
  Picking a product adds it to `context["order"]` (qty 1, a repeat pick increments)
  and continues to `next_after_pick`.
- **Categories first** (founder, 2026-11-06, m-24955838): when the catalog has more
  than `page_size` products (the direct list would need «Ver más») AND two or more
  categories, the node first sends a
  list of the categories (`categories_body`: neutral default «¿Qué quieres ver?»; the
  AI proposal for food sets «¿Qué se te antoja?»), one row
  each in the catalog's order (`whatsapp.catalog.to_catalog_items` already applied the
  owner's order — the engine keeps first appearance; a row with no category at all
  joins «Otros», last), described «N productos»; more than `MAX_LIST_ROWS` categories
  page as 9 + «Ver más categorías». Choosing one shows only that category, with the
  body «{Categoría}: ¿cuál quieres?»: its products, then «Ver más» when they do not
  fit with the back row (more than `page_size - 1`; pages of `page_size - 2`), and
  last a «Ver otras categorías» row back to the list (the order is kept). A catalog
  that fits one list, or has a single category, keeps the direct list above.
  **The categories list is the hub** (lead's decision, 2026-11-06): after a pick,
  «Agregar más» reopens the categories list, not the category the customer was in —
  after a combo the customer usually wants another category (a drink, a dessert).
  **Any `prod:<id>` tap is honoured** when the product is in the catalog, even from
  an older message (another category, or a direct list sent before this mode
  existed): the catalog holds only active products, so a tap on one that is gone is
  still unknown input.
  Row ids: `cat:<category_key>` — the case-, accent- and space-insensitive key of
  `catalog.order.category_key`, so «Café» renamed «cafe» keeps its id, as product ids
  survive a renamed product; `catmore:<page>`; `cats:back`. The current view lives in
  `context`: `products_category` (the key, absent on the categories list),
  `products_page` (page inside the category / the direct list) and
  `products_categories_page`. A key no longer in the catalog (category removed or
  emptied meanwhile) shows the categories list — never an error.
- `order_summary` renders the order lines, `{total}`, and the three fixed buttons.
  `confirm` marks `context["order_confirmed"]` and follows `confirm_next` (a handoff,
  possibly through `collect`/`text` nodes); `cancel` clears the order. Changing the
  cart afterwards (a product, a quantity, a note) drops the confirmation and the payment
  step, and re-reads the live prices: nothing is recorded until «Confirmar» is pressed
  again.
- `collect` validates (`text` / `phone` / `yes_no`) and stores under
  `context["collected"][field]`; an invalid answer counts as unknown input.
- Unknown input re-renders the current node prefixed with a short help line, at most
  `MAX_UNKNOWN_ATTEMPTS` times in a row; the next one hands off (to
  `entry.fallback_node` when declared, otherwise with a built-in message).
- `flow` (m-25362556, «Formulario de pedido») emits `SendFlow` — the handler turns it
  into the business's published WhatsApp Flow with a `flow_token` bound to the tenant
  and the thread — and waits there. With an order open it shows the order summary
  instead, when the menu has one: that order is confirmed or cancelled first
  (m-25396782). It has no edge: the form's answer is handled outside the engine
  (m-25362555: order recorded, chat to a person). Typed text at it
  is unknown input (`FLOW_HELP_LINE`, the form again).
- `handoff` sends its message, emits `Handoff(reason, summary)` with the structured
  order and collected fields, and sets `paused=True`.

- **The payment step** (m-24955648, UX spec `docs/ux-paso-de-pago.md` §3). When the
  business has at least one active payment method (`payment_methods`, loaded by the
  handler the way it loads the catalog) and a step is about to hand over a CONFIRMED
  order through a `handoff` node with no payment chosen yet, the handoff is held back
  and the customer is asked «¿Cómo quieres pagar? Total: …» instead — after the address
  (or right after «Confirmar» when no address is asked), for delivery and pickup alike.
  The step is inserted at runtime: no stored definition changes, and with no active
  method the flow is byte-for-byte today's. The thread waits at the reserved node id
  `PAYMENT_NODE_ID` (never a key of `definition.nodes`), the held handoff's id under
  `context["payment_handoff"]`. ≤ 3 methods → reply buttons (1–2 add «Otra forma»);
  4–10 → a list «Elegir» (≤ 9 add «Otra forma de pago»). A pick emits ONE
  `SendPaymentCard` (the QR with its caption, or the caption alone) and then renders
  the held handoff as before, with the choice in `context["payment"]` and in the
  `Handoff.summary`. «Otra forma» hands over at once («quiere otra»). Anything else —
  free text, a stale or unknown option — asks again once («Elige una de las opciones
  para seguir.»), then hands over («no eligió»). If no method is active any more, it
  hands over. The amount in another currency is not converted: the card says «Te
  confirmamos el monto en …».
- **The «Formas de pago» answer is live** (spec §6): the starter's answer
  (`starter.PAYMENT_ANSWER_NODE_ID`, identified by id, never by title) is composed from
  the methods offered at that moment (`starter.composed_payment_text`); with none, the
  owner's stored text is sent as before.

Everything a person can type is matched after `normalize_keyword` (case/accents
insensitive); a typed option label or its 1-based position counts as a pick, so the
menu also works for people who type instead of tapping.
"""

from __future__ import annotations

import copy
import re
from collections.abc import Callable, Sequence
from contextvars import ContextVar
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any, Final, Literal

from qualify_shared.money import (
    CURRENCIES,
    add_by_currency,
    clean_code,
    currency_words,
    format_price,
    format_totals,
)
from qualify_shared.social.wa_shapes import WAMessage

from qualify_api.catalog.order import FALLBACK_CATEGORY, category_key
from qualify_api.whatsapp.closed_texts import ClosedNow
from qualify_api.whatsapp.menus.phrases import (
    MAX_LINE_QTY,
    MAX_NOTE_CHARS,
    asks_for_payment,
    asks_for_person,
    is_address_field,
    is_reference_number,
    note_text,
    picks_up,
    quantity,
    says_paid,
)
from qualify_api.whatsapp.menus.schema import (
    BODY_MAX_LEN,
    LIST_ROW_TITLE_MAX_LEN,
    LIST_SECTION_TITLE_MAX_LEN,
    MAX_LIST_ROWS,
    NO_ID,
    ORDER_ADD_MORE_ID,
    ORDER_CANCEL_ID,
    ORDER_CONFIRM_ID,
    YES_ID,
    ButtonsNode,
    CollectNode,
    FlowNode,
    HandoffNode,
    ListNode,
    MenuDefinition,
    Node,
    OrderSummaryNode,
    ProductsNode,
    TextNode,
    normalize_keyword,
)
from qualify_api.whatsapp.menus.starter import (
    ADDED_BODY,
    ADDED_BODY_V1,
    CONFIRMED_MESSAGE,
    PAYMENT_ANSWER_UNSET,
    PERSON_TEXT,
    PICKUP_CONFIRMED_MESSAGE,
    composed_payment_text,
    find_gaps,
    gives_payment_data,
    is_payment_answer,
)

# Recorded in every `Handoff.summary` so a stored order says which engine built it.
ENGINE_VERSION: Final = "wa-menu-engine-0.1.0"

MAX_UNKNOWN_ATTEMPTS: Final = 2
HELP_LINE: Final = "No entendí tu respuesta. Elige una de las opciones:"
FLOW_HELP_LINE: Final = "Perdona, no entendí. Para hacer tu pedido, toca el botón de abajo:"
UNKNOWN_INPUT_REASON: Final = "unknown_input"
UNKNOWN_HANDOFF_MESSAGE: Final = "Te paso con una persona del equipo para ayudarte."

PRODUCT_ROW_PREFIX: Final = "prod:"
MORE_ROW_PREFIX: Final = "more:"
MORE_SECTION_TITLE: Final = "Más"
DEFAULT_CATEGORY: Final = "Productos"

# Categories first (m-24955838).
CATEGORY_ROW_PREFIX: Final = "cat:"
CATEGORIES_MORE_ROW_PREFIX: Final = "catmore:"
CATEGORIES_BACK_ROW_ID: Final = "cats:back"
CATEGORIES_SECTION_TITLE: Final = "Categorías"
CATEGORIES_MORE_LABEL: Final = "Ver más categorías"
CATEGORIES_BACK_LABEL: Final = "Ver otras categorías"
CATEGORY_BODY_SUFFIX: Final = "¿cuál quieres?"
# Meta caps a row id at 200 characters; a category key never gets near it, but clip.
_CATEGORY_ID_MAX_LEN: Final = 190

# Context keys the engine owns. Everything under `context` must stay JSON-serializable:
# the handler stores it as jsonb and the preview UI reads it back.
CTX_ORDER: Final = "order"
CTX_COLLECTED: Final = "collected"
CTX_ORDER_CONFIRMED: Final = "order_confirmed"
CTX_PRODUCTS_PAGE: Final = "products_page"
CTX_PRODUCTS_CATEGORY: Final = "products_category"
CTX_CATEGORIES_PAGE: Final = "products_categories_page"
# m-24955648: the payment step.
CTX_PAYMENT: Final = "payment"
CTX_PAYMENT_HANDOFF: Final = "payment_handoff"
#: m-25389784: a method's data went out with no order, so a receipt may follow. Dropped
#: when a person gets the chat; the handler expires it.
CTX_PAYMENT_INFO: Final = "payment_info"
_PRODUCTS_VIEW_KEYS: Final = (CTX_PRODUCTS_PAGE, CTX_PRODUCTS_CATEGORY, CTX_CATEGORIES_PAGE)
# The cart's lifecycle (Bianki, 2026-11-30): the last customer step that found a cart
# (ISO instant, stamped by `touch_order`) and the notice about lines the live catalog
# dropped or repriced, shown once.
CTX_ORDER_TOUCHED_AT: Final = "order_touched_at"
CTX_ORDER_NOTICE: Final = "order_notice"
#: Set by `start_over`: another version was published and the open order is shown for
#: review, once, before anything else is read as an answer (m-25396782).
CTX_MENU_CHANGED: Final = "menu_changed"
MENU_CHANGED_NOTICE: Final = (
    "Actualizamos el menú y tu pedido sigue guardado. Revísalo antes de confirmar."
)
#: The same when the new menu has no summary; the lines go under it for the person.
MENU_CHANGED_NO_SUMMARY: Final = "Actualizamos el menú y tu pedido sigue guardado:"
#: Over the summary shown in place of the form (m-25396782).
OPEN_ORDER_NOTICE: Final = "Ya tienes un pedido empezado. Confírmalo o cancélalo para hacer otro."
#: Told once when a change to a confirmed cart drops the confirmation (m-25397971).
CART_CHANGED_NOTICE: Final = "Cambiaste tu pedido. Confírmalo otra vez para enviarlo."
CART_CHANGED_TAP_NOTICE: Final = (
    "Cambiaste tu pedido. Para enviarlo, toca «{label}» y confírmalo otra vez."
)
#: Set by `expire_stale_order`; `step` tells the customer once and drops it.
CTX_ORDER_EXPIRED: Final = "order_expired"
#: An unfinished cart is dropped after this long without a customer message.
CART_IDLE_TTL: Final = timedelta(hours=6)
ORDER_DROPPED_NOTICE: Final = "Quitamos de tu pedido {names} porque ya no está disponible."
ORDER_DROPPED_NOTICE_MANY: Final = "Quitamos de tu pedido {names} porque ya no están disponibles."
ORDER_REPRICED_NOTICE: Final = "El precio de {names} cambió."
ORDER_REPRICED_NOTICE_MANY: Final = "Los precios de {names} cambiaron."
#: Appended only where the message under the notice lists the prices (the summary).
ORDER_REPRICED_BELOW: Final = "Abajo va el precio de hoy."
ORDER_REPRICED_BELOW_MANY: Final = "Abajo van los precios de hoy."
ORDER_EXPIRED_NOTICE: Final = (
    "Tu pedido anterior se cerró porque pasaron varias horas. Ármalo de nuevo aquí cuando quieras."
)
#: m-25460500: the same while closed and no orders are taken. The opening was already said.
ORDER_EXPIRED_CLOSED_NOTICE: Final = (
    "Tu pedido anterior se borró porque pasaron varias horas. Puedes armarlo de nuevo cuando "
    "abramos."
)
# m-25192038: the product a customer just added (a typed number sets its quantity) and
# the note they wrote on the order.
CTX_LAST_ADDED: Final = "last_added"
CTX_ORDER_NOTE: Final = "order_note"
QTY_SET: Final = "Listo, ahora tienes {qty} x {name} en tu pedido."
QTY_OUT_OF_RANGE: Final = "Puedo anotar de 1 a {most} por producto. Escribe cuántos quieres."
NOTE_TAKEN: Final = "Anoté esta nota para tu pedido: «{note}»."
NOTE_ADD_MORE: Final = "Para sumar productos, toca «{label}»."
NOTE_LINE: Final = "Nota: {note}"
#: The address step offers picking it up instead (m-25192038).
PICKUP_ID: Final = "pickup"
PICKUP_LABEL: Final = "Paso a buscarlo"
DELIVERY_FIELD: Final = "entrega"
DELIVERY_PICKUP: Final = "Pasa a buscarlo"
DELIVERY_HOME: Final = "A domicilio"
# m-25192040: a typed request for a person, when the menu has no handoff of its own.
PERSON_REQUEST_MESSAGE: Final = "Te paso con una persona del equipo; en un momento te responden."
PERSON_REQUEST_REASON: Final = "customer_request"
#: Option ids that cancel the order wherever they sit (the starter's `cancelar`).
_CANCEL_OPTION_IDS: Final = frozenset({"cancel", "cancelar", "cancelar_pedido", "cancel_order"})

#: Inbound message types that can carry a payment proof (a photo or PDF of the receipt).
#: A sticker is not one: nothing in it to review.
PROOF_MEDIA_TYPES: Final = frozenset({"image", "document", "video", "audio"})

_YES_WORDS: Final = frozenset({"si", "s", "yes", "y", "claro", "dale", "ok", "confirmo"})
_NO_WORDS: Final = frozenset({"no", "n", "nop", "nope"})
_PHONE_CLEAN_RE = re.compile(r"[\s\-().]")
_PHONE_RE = re.compile(r"^\+?\d{7,15}$")

# --- Inputs ----------------------------------------------------------------------

InboundKind = Literal["text", "button_reply", "list_reply", "command", "welcome", "unsupported"]


@dataclass(frozen=True)
class Inbound:
    """One event the engine reacts to. `value` is the text body, the reply id, the
    command name or the unsupported message type depending on `kind`;
    `first_message` is the handler's knowledge that this thread is new."""

    kind: InboundKind
    value: str = ""
    first_message: bool = False

    @classmethod
    def text(cls, body: str, *, first_message: bool = False) -> Inbound:
        return cls("text", body, first_message)

    @classmethod
    def button_reply(cls, reply_id: str, *, first_message: bool = False) -> Inbound:
        return cls("button_reply", reply_id, first_message)

    @classmethod
    def list_reply(cls, reply_id: str, *, first_message: bool = False) -> Inbound:
        return cls("list_reply", reply_id, first_message)

    @classmethod
    def command(cls, name: str, *, first_message: bool = False) -> Inbound:
        return cls("command", name.lstrip("/"), first_message)

    @classmethod
    def welcome(cls) -> Inbound:
        """Meta's `request_welcome` message: the user opened the chat, nothing typed."""
        return cls("welcome", "", True)

    @classmethod
    def unsupported(cls, message_type: str, *, first_message: bool = False) -> Inbound:
        return cls("unsupported", message_type, first_message)

    @property
    def is_reply(self) -> bool:
        return self.kind in ("button_reply", "list_reply")


def inbound_from_message(message: WAMessage, *, first_message: bool = False) -> Inbound:
    """Project a parsed webhook message onto an `Inbound`. Anything the engine cannot
    route (image, audio, location, order, …) becomes `unsupported` with its type, which
    the engine treats as unknown input — it never raises on a message type."""
    if message.type == "text" and message.text is not None:
        return Inbound.text(message.text.body, first_message=first_message)
    if message.type == "interactive" and message.interactive is not None:
        reply = message.interactive.reply
        if reply is not None:
            if message.interactive.list_reply is not None:
                return Inbound.list_reply(reply.id, first_message=first_message)
            return Inbound.button_reply(reply.id, first_message=first_message)
    if message.type == "request_welcome":
        return Inbound.welcome()
    return Inbound.unsupported(message.type, first_message=first_message)


@dataclass(frozen=True)
class CatalogItem:
    """One sellable row injected into a `products` node. The adapter that builds these
    from `brand_products` is WA-15's; the engine only renders and picks."""

    product_id: str
    name: str
    price_amount: Decimal | None = None
    price_currency: str | None = None
    category: str | None = None


# --- State -----------------------------------------------------------------------


@dataclass(frozen=True)
class ThreadMenuState:
    """Per-thread engine state. `context` is JSON-serializable by construction:
    `order` is a list of `{product_id, name, qty, price, currency}` with `price` as a
    decimal string, `collected` a `{field: value}` dict."""

    node_id: str | None = None
    context: dict[str, Any] = field(default_factory=dict)
    paused: bool = False
    attempts: int = 0

    @property
    def order(self) -> list[dict[str, Any]]:
        return list(self.context.get(CTX_ORDER, []))

    @property
    def collected(self) -> dict[str, Any]:
        return dict(self.context.get(CTX_COLLECTED, {}))


# --- Outbound actions ------------------------------------------------------------


@dataclass(frozen=True)
class SendText:
    body: str


@dataclass(frozen=True)
class Button:
    id: str
    title: str


@dataclass(frozen=True)
class SendButtons:
    body: str
    buttons: tuple[Button, ...]
    header: str | None = None
    footer: str | None = None


@dataclass(frozen=True)
class ListRowOut:
    id: str
    title: str
    description: str | None = None


@dataclass(frozen=True)
class ListSectionOut:
    title: str
    rows: tuple[ListRowOut, ...]


@dataclass(frozen=True)
class SendList:
    body: str
    button_label: str
    sections: tuple[ListSectionOut, ...]
    header: str | None = None
    footer: str | None = None

    @property
    def rows(self) -> tuple[ListRowOut, ...]:
        return tuple(r for s in self.sections for r in s.rows)


@dataclass(frozen=True)
class Handoff:
    """Hand the thread to a person. `summary` is JSON-serializable and carries the
    structured order (`order`, `total`, `currency`), `collected`, `order_confirmed`
    and `engine_version` — what WA-15 posts as the internal order message."""

    reason: str
    summary: dict[str, Any]


@dataclass(frozen=True)
class SetContext:
    """Emitted (last) whenever the step changed `context`, carrying the new value, so
    a consumer that only looks at actions still sees the order/collected changes."""

    context: dict[str, Any]


@dataclass(frozen=True)
class PaymentOption:
    """An active payment method as the engine sees it (pure; built from
    `whatsapp.payments.PaymentMethod` by the handler or the chat)."""

    id: str
    name: str
    currency: str = ""
    instructions: str = ""
    qr_media_key: str | None = None
    pay_on_delivery: bool = False
    #: The business the method belongs to: the sender re-checks the QR's key is under
    #: ITS `whatsapp/payments/` folder.
    brand_id: str = ""


@dataclass(frozen=True)
class SendPaymentCard:
    """ONE message: the method's QR image with `caption`, or `caption` alone when it has
    no QR. The handler queues it with an `attachment` the sender uploads (0123)."""

    method_id: str
    caption: str
    qr_media_key: str | None = None
    brand_id: str = ""


@dataclass(frozen=True)
class SendFlow:
    """The order form (m-25362556). Pure: which Flow, and the signed `flow_token`, are
    the handler's (`flows.find_order_flow`, `flow_token.sign_flow_token`)."""

    body: str
    cta: str
    header: str | None = None
    footer: str | None = None


OutboundAction = (
    SendText | SendButtons | SendList | SendPaymentCard | SendFlow | Handoff | SetContext
)


@dataclass(frozen=True)
class RenderResult:
    actions: list[OutboundAction]
    state: ThreadMenuState


@dataclass(frozen=True)
class StepResult:
    actions: list[OutboundAction]
    state: ThreadMenuState
    handed_off: bool


# --- Money / order helpers -------------------------------------------------------


def _line_currency(line: dict[str, Any]) -> str:
    """The line's own currency code (`""` when it has none — never borrowed from
    another line: a COP line must never be labelled USD)."""
    code = line.get("currency")
    return clean_code(code) if isinstance(code, str) else ""


def order_totals(order: Sequence[dict[str, Any]]) -> dict[str, Decimal]:
    """One total per currency (`""` = lines without a currency), currencies sorted, over
    the lines that carry a readable price. Amounts in different currencies are NEVER
    added together and never converted (Bianki, 2026-11-30: «USD 58.007» was COP 58.000
    plus USD 7). An order with no priced line gives `{}`."""
    pairs: list[tuple[str, Decimal]] = []
    for line in order:
        if not isinstance(line, dict) or line.get("price") is None:
            continue
        try:
            amount = Decimal(str(line["price"])) * int(line.get("qty", 1))
        except (InvalidOperation, ValueError, TypeError):
            continue
        if not amount.is_finite():
            continue
        pairs.append((_line_currency(line), amount))
    return add_by_currency(pairs)


def order_total_label(order: Sequence[dict[str, Any]]) -> str:
    """The order's total as the customer reads it (`format_totals(order_totals(…))`)."""
    return format_totals(order_totals(order))


def order_total(order: Sequence[dict[str, Any]]) -> tuple[Decimal, str | None]:
    """`(total, currency)` of an order in ONE currency. An order in several currencies
    has no single total: `(Decimal("0"), None)` — use `order_totals` for it."""
    totals = order_totals(order)
    if len(totals) > 1:
        return Decimal("0"), None
    if not totals:
        return Decimal("0"), None
    ((code, amount),) = totals.items()
    return amount, code or None


def _order_lines(order: Sequence[dict[str, Any]]) -> list[str]:
    lines: list[str] = []
    for line in order:
        qty = int(line.get("qty", 1))
        text = f"{qty} x {line['name']}"
        if line.get("price") is not None:
            unit = Decimal(str(line["price"]))
            text += f" — {format_price(unit * qty, _line_currency(line) or None)}"
        lines.append(text)
    return lines


def _add_to_order(
    context: dict[str, Any], item: CatalogItem, catalog: Sequence[CatalogItem]
) -> None:
    _reopen(context, catalog)  # not what «Confirmar» showed any more
    order: list[dict[str, Any]] = context.setdefault(CTX_ORDER, [])
    context[CTX_LAST_ADDED] = item.product_id
    for line in order:
        if line["product_id"] == item.product_id:
            line["qty"] = int(line.get("qty", 1)) + 1
            return
    order.append(
        {
            "product_id": item.product_id,
            "name": item.name,
            "qty": 1,
            "price": str(item.price_amount) if item.price_amount is not None else None,
            "currency": item.price_currency,
        }
    )


# --- The cart's lifecycle (Bianki, 2026-11-30) -------------------------------------


def _clear_order(context: dict[str, Any]) -> None:
    """Empty the working cart: lines, «Confirmar», a payment step in progress, the
    activity stamp and any pending notice. The recorded order (`_order`) is not touched."""
    for key in (
        CTX_ORDER,
        CTX_ORDER_CONFIRMED,
        CTX_PAYMENT,
        CTX_PAYMENT_HANDOFF,
        CTX_ORDER_TOUCHED_AT,
        CTX_ORDER_NOTICE,
        CTX_LAST_ADDED,
        CTX_ORDER_NOTE,
        CTX_MENU_CHANGED,
    ):
        context.pop(key, None)


def _has_cart(context: dict[str, Any]) -> bool:
    return bool(context.get(CTX_ORDER)) or bool(context.get(CTX_ORDER_CONFIRMED))


def _question(definition: MenuDefinition, node_id: str) -> tuple[Any, ...] | None:
    """What decides how an answer at this step is read: two versions with the same value
    understand the customer the same way, whatever their texts and arrows say."""
    node = definition.nodes.get(node_id)
    asked: Any = None
    if isinstance(node, ButtonsNode):
        asked = [(o.id, o.label) for o in node.options]
    elif isinstance(node, ListNode):
        asked = [(r.id, r.title) for s in node.sections for r in s.rows]
    elif isinstance(node, ProductsNode):
        asked = (node.page_size, node.more_label)
    elif isinstance(node, OrderSummaryNode):
        asked = (node.confirm_label, node.add_more_label, node.cancel_label)
    elif isinstance(node, CollectNode):
        # The prompt too: an answer to a question the customer never saw is worse than
        # asking again.
        asked = (node.field, node.validation, node.yes_label, node.no_label, node.prompt)
    elif not isinstance(node, FlowNode):
        return None  # gone, or a step nobody waits at
    # After a pick a typed «2» is a quantity; elsewhere it is the second option.
    return type(node), asked, node_id in _after_pick_nodes(definition)


def keeps_step(
    definition: MenuDefinition,
    state: ThreadMenuState,
    previous: Callable[[], MenuDefinition | None],
) -> bool:
    """m-25396782: another version was published while this customer was at a step. With an
    order open they stay there when the step still asks the same thing (`_question`), or
    when it is the engine's own payment step. A question asked after «Confirmar» must also
    still be on the way to the handoff, or the order would never be recorded. `previous`
    reads the version they were answering; unknown (`None`) means it cannot be compared, so
    they start over."""
    if state.node_id is None or not _has_cart(state.context):
        return False
    if state.node_id == PAYMENT_NODE_ID:
        return True
    asked = _question(definition, state.node_id)
    if asked is None:
        return False
    if (
        isinstance(definition.nodes[state.node_id], CollectNode)
        and state.context.get(CTX_ORDER_CONFIRMED)
        and state.node_id not in _confirm_chain(definition)
    ):
        return False
    before = previous()
    return before is not None and _question(before, state.node_id) == asked


def _summary_node_id(definition: MenuDefinition) -> str | None:
    """The menu's order summary (the schema allows one)."""
    return next((i for i, n in definition.nodes.items() if isinstance(n, OrderSummaryNode)), None)


def _confirm_chain(definition: MenuDefinition) -> set[str]:
    """The steps between «Confirmar» and the handoff (`MenuDefinition` checks they get
    there)."""
    summary = definition.nodes.get(_summary_node_id(definition) or "")
    chain: set[str] = set()
    current = summary.confirm_next if isinstance(summary, OrderSummaryNode) else None
    while current is not None and current not in chain:
        chain.add(current)
        node = definition.nodes[current]
        current = node.next if isinstance(node, TextNode | CollectNode) else None
    return chain


def start_over(state: ThreadMenuState) -> ThreadMenuState:
    """m-25396782: the version changed and the step is not kept. The thread is idle again;
    an open order keeps its lines, has to be confirmed again (it may still change), and
    `step` shows it first (`CTX_MENU_CHANGED`)."""
    context = copy.deepcopy(state.context)
    _unconfirm(context)
    if context.get(CTX_ORDER):
        context[CTX_MENU_CHANGED] = True
    return replace(state, node_id=None, context=context, attempts=0)


def _unconfirm(context: dict[str, Any]) -> None:
    for key in (CTX_ORDER_CONFIRMED, CTX_PAYMENT, CTX_PAYMENT_HANDOFF):
        context.pop(key, None)


def _reopen(context: dict[str, Any], catalog: Sequence[CatalogItem]) -> None:
    """Unconfirm and re-read the prices the confirmation had frozen, so none is shown stale."""
    confirmed = bool(context.get(CTX_ORDER_CONFIRMED))
    _unconfirm(context)
    if confirmed and _LIVE.get():
        refresh_order(context, catalog)


def _notice_names(raw: Any, key: str) -> list[str]:
    value = raw.get(key) if isinstance(raw, dict) else None
    return [str(n) for n in value if n] if isinstance(value, list) else []


def _pop_order_notice(context: dict[str, Any], *, prices_below: bool) -> str | None:
    """The pending notice as text (and gone from `context`). `prices_below`: the message
    under it lists the prices, so the reprice line may point at them."""
    raw = context.pop(CTX_ORDER_NOTICE, None)
    dropped = list(dict.fromkeys(_notice_names(raw, "dropped")))
    repriced = list(dict.fromkeys(_notice_names(raw, "repriced")))
    parts: list[str] = []
    if dropped:
        template = ORDER_DROPPED_NOTICE_MANY if len(dropped) > 1 else ORDER_DROPPED_NOTICE
        parts.append(template.format(names=_names(dropped)))
    if repriced:
        many = len(repriced) > 1
        template = ORDER_REPRICED_NOTICE_MANY if many else ORDER_REPRICED_NOTICE
        parts.append(template.format(names=_names(repriced)))
        if prices_below:
            parts.append(ORDER_REPRICED_BELOW_MANY if many else ORDER_REPRICED_BELOW)
    return " ".join(parts) or None


def _names(names: Sequence[str]) -> str:
    quoted = [f"«{n}»" for n in dict.fromkeys(n for n in names if n)]
    if len(quoted) <= 1:
        return "".join(quoted)
    return ", ".join(quoted[:-1]) + " y " + quoted[-1]


def _same_price(line: dict[str, Any], item: CatalogItem) -> bool:
    try:
        old = Decimal(str(line["price"])) if line.get("price") is not None else None
    except (InvalidOperation, ValueError):
        old = None
    return old == item.price_amount and _line_currency(line) == (item.price_currency or "")


def refresh_order(context: dict[str, Any], catalog: Sequence[CatalogItem]) -> None:
    """Re-read every cart line from the LIVE catalog (`context` mutated): name, price and
    currency come from the product as it is now; a product no longer offered (inactive
    or deleted — the catalog holds only active ones) leaves the cart. When a price
    changed or a product left, the names are kept under `CTX_ORDER_NOTICE`
    (`{"dropped": [...], "repriced": [...]}`) and told once, on top of the next order
    summary. A cart stored in an older shape is read the same way. Not called while the
    cart is confirmed (that is what gets recorded) unless a change reopens it."""
    order = context.get(CTX_ORDER)
    if not isinstance(order, list) or not order:
        return
    by_id = {item.product_id: item for item in catalog}
    kept: list[dict[str, Any]] = []
    dropped: list[str] = []
    repriced: list[str] = []
    for line in order:
        if not isinstance(line, dict):
            continue
        item = by_id.get(str(line.get("product_id")))
        if item is None:
            dropped.append(str(line.get("name") or "").strip())
            continue
        fresh = dict(line)
        if line.get("name") != item.name:
            fresh["name"] = item.name  # a rename is not news to the customer
        if not _same_price(line, item):
            repriced.append(item.name)
            fresh["price"] = str(item.price_amount) if item.price_amount is not None else None
            fresh["currency"] = item.price_currency or None
        kept.append(fresh)
    if kept == order:
        return
    if kept:
        context[CTX_ORDER] = kept
    else:
        context.pop(CTX_ORDER, None)
    if dropped or repriced:
        previous = context.get(CTX_ORDER_NOTICE)
        context[CTX_ORDER_NOTICE] = {
            "dropped": _notice_names(previous, "dropped") + [n for n in dropped if n],
            "repriced": _notice_names(previous, "repriced") + repriced,
        }


def _when(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        return value
    if not isinstance(value, str):
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None


def expire_stale_order(
    state: ThreadMenuState,
    *,
    now: datetime,
    last_activity: datetime | None = None,
    idle: timedelta = CART_IDLE_TTL,
    paused: tuple[datetime, datetime] | None = None,
) -> ThreadMenuState:
    """An unfinished cart (lines, or «Confirmar» pressed and the address never sent) is
    dropped after `idle` without a customer message: the state comes back with the cart
    emptied and the thread idle (`node_id=None`), so the next message starts from the
    menu. The activity instant is `CTX_ORDER_TOUCHED_AT` (stamped by `touch_order` on
    every customer step); a cart stored before that stamp existed uses `last_activity`
    (the row's `updated_at`, written by every save — in production always set). With
    neither the cart is kept: nothing is dropped that cannot be dated. A recorded order
    (`_order`) is never touched. `CTX_ORDER_EXPIRED` is set so `step` tells the customer,
    once, before answering (`ORDER_EXPIRED_NOTICE`).

    `paused` (m-25460500): the latest period in which no orders were taken (start, end). For a
    cart not confirmed yet, the part of it after the last activity is not idle time, and
    nothing else is discounted: one already stale when it began, or left through several of
    them, still expires. A confirmed order could be finished meanwhile, so it gets no
    discount: days later, a greeting would be saved as its address."""
    if not _has_cart(state.context):
        return state
    touched = _when(state.context.get(CTX_ORDER_TOUCHED_AT)) or last_activity
    confirmed = bool(state.context.get(CTX_ORDER_CONFIRMED))
    try:
        waited = timedelta(0)
        if touched is not None and paused is not None and not confirmed:
            waited = max(waited, paused[1] - max(paused[0], touched))
        fresh = touched is None or now - touched - waited < idle
    except TypeError:  # a naive stored instant: not comparable, treat as stale
        fresh = False
    if fresh:
        return state
    context = copy.deepcopy(state.context)
    _clear_order(context)
    _clear_view(context)
    context[CTX_ORDER_EXPIRED] = True
    return replace(state, node_id=None, context=context, attempts=0)


def touch_order(context: dict[str, Any], now: datetime) -> None:
    """Stamp the cart's last customer activity (`context` mutated); no cart, no stamp."""
    if _has_cart(context):
        context[CTX_ORDER_TOUCHED_AT] = now.isoformat()
    else:
        context.pop(CTX_ORDER_TOUCHED_AT, None)


def _cancel_targets(definition: MenuDefinition) -> frozenset[str]:
    """The nodes an `order_summary` sends «Cancelar» to — whatever the owner named them —
    that cannot be ordinary navigation: a dead end (a `text` or `handoff` node), not the
    start node, and not where any summary sends «Confirmar» or «Agregar más». An owner
    who points «Cancelar» at the products list (the editor allows it) does not make
    «Agregar más» empty the cart (review of m-25192036)."""
    summaries = [n for n in definition.nodes.values() if isinstance(n, OrderSummaryNode)]
    navigation = {definition.start_node}
    for summary in summaries:
        navigation.update((summary.confirm_next, summary.add_more_next))
    return frozenset(
        s.cancel_next
        for s in summaries
        if s.cancel_next not in navigation
        and isinstance(definition.nodes.get(s.cancel_next), TextNode | HandoffNode)
    )


def cancels_order(definition: MenuDefinition, option_id: str, target: str) -> bool:
    """A button/list option cancels the order when it leads where an order summary's
    «Cancelar» leads, or its id says so (`cancel`, `cancelar`, `cancelar_pedido`…)."""
    norm = normalize_keyword(option_id).replace(" ", "_")
    return target in _cancel_targets(definition) or norm in _CANCEL_OPTION_IDS


def _summary(state: ThreadMenuState, node_id: str) -> dict[str, Any]:
    order = state.order
    totals = order_totals(order)
    total, currency = order_total(order)
    return {
        "order": order,
        # One currency: `total` + `currency`, as always. Several: `total` "0", `currency`
        # None and one decimal string per currency under `totals` — the shape of a
        # catalog cart's record (`orders.cart_record`).
        "total": str(total),
        "currency": currency,
        **({"totals": {c: str(a) for c, a in totals.items()}} if len(totals) > 1 else {}),
        "order_confirmed": bool(state.context.get(CTX_ORDER_CONFIRMED, False)),
        **(
            {"note": state.context[CTX_ORDER_NOTE]}
            if isinstance(state.context.get(CTX_ORDER_NOTE), str)
            else {}
        ),
        "collected": state.collected,
        "node_id": node_id,
        "engine_version": ENGINE_VERSION,
        **(
            {"payment": copy.deepcopy(state.context[CTX_PAYMENT])}
            if isinstance(state.context.get(CTX_PAYMENT), dict)
            else {}
        ),
    }


# --- Catalog pagination ----------------------------------------------------------


def _ordered_by_category(catalog: Sequence[CatalogItem]) -> list[CatalogItem]:
    """Stable: categories in order of first appearance, items in catalog order inside."""
    order: dict[str, list[CatalogItem]] = {}
    for item in catalog:
        order.setdefault(item.category or DEFAULT_CATEGORY, []).append(item)
    return [item for items in order.values() for item in items]


def _pages(catalog: Sequence[CatalogItem], page_size: int) -> list[list[CatalogItem]]:
    items = _ordered_by_category(catalog)
    if len(items) <= page_size:
        return [items]
    per_page = page_size - 1  # one row goes to "Ver más"
    return [items[i : i + per_page] for i in range(0, len(items), per_page)]


def _clip(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _products_list(
    node: ProductsNode, catalog: Sequence[CatalogItem], page: int, body: str
) -> tuple[SendList, int]:
    pages = _pages(catalog, node.page_size)
    page = max(0, min(page, len(pages) - 1))
    sections: list[ListSectionOut] = []
    current_title: str | None = None
    current_rows: list[ListRowOut] = []
    for item in pages[page]:
        category = item.category or DEFAULT_CATEGORY
        if category != current_title:
            if current_rows and current_title is not None:
                sections.append(
                    ListSectionOut(
                        _clip(current_title, LIST_SECTION_TITLE_MAX_LEN), tuple(current_rows)
                    )
                )
            current_title, current_rows = category, []
        description = (
            format_price(item.price_amount, item.price_currency)
            if item.price_amount is not None
            else None
        )
        current_rows.append(
            ListRowOut(
                id=f"{PRODUCT_ROW_PREFIX}{item.product_id}",
                title=_clip(item.name, LIST_ROW_TITLE_MAX_LEN),
                description=description,
            )
        )
    if current_rows and current_title is not None:
        sections.append(
            ListSectionOut(_clip(current_title, LIST_SECTION_TITLE_MAX_LEN), tuple(current_rows))
        )
    if page < len(pages) - 1:
        sections.append(
            ListSectionOut(
                MORE_SECTION_TITLE,
                (
                    ListRowOut(
                        id=f"{MORE_ROW_PREFIX}{page + 1}",
                        title=node.more_label,
                        description=f"Página {page + 2} de {len(pages)}",
                    ),
                ),
            )
        )
    return (
        SendList(
            body=body,
            button_label=node.button_label,
            sections=tuple(sections),
            header=node.header,
            footer=node.footer,
        ),
        page,
    )


# --- Categories first (m-24955838) --------------------------------------------------


@dataclass(frozen=True)
class _CategoryGroup:
    key: str
    label: str
    items: tuple[CatalogItem, ...]


@dataclass(frozen=True)
class _ProductsView:
    """Where the customer is inside a `products` node. `category` is a category key
    (`None` = the categories list, or the direct list when the catalog is not in
    categories mode); `page` pages the products shown, `categories_page` the list of
    categories."""

    category: str | None = None
    page: int = 0
    categories_page: int = 0


def _category_id_key(name: str | None) -> str:
    return category_key(name)[:_CATEGORY_ID_MAX_LEN]


def _category_groups(catalog: Sequence[CatalogItem]) -> list[_CategoryGroup]:
    """Categories in order of first appearance (the catalog's order); a row with no
    category at all joins «Otros», after every named category's first appearance."""
    labels: dict[str, str] = {}
    members: dict[str, list[CatalogItem]] = {}
    named = [i for i in catalog if i.category is not None]
    unnamed = [i for i in catalog if i.category is None]
    for item in [*named, *unnamed]:
        key = _category_id_key(item.category)
        labels.setdefault(key, " ".join((item.category or "").split()) or FALLBACK_CATEGORY)
        members.setdefault(key, []).append(item)
    return [_CategoryGroup(k, labels[k], tuple(v)) for k, v in members.items()]


def _categories_mode(node: ProductsNode, catalog: Sequence[CatalogItem]) -> bool:
    """The founder's rule: the direct list would need «Ver más» (more than `page_size`
    products) and the catalog has 2+ categories."""
    if len(catalog) <= node.page_size:  # fits one direct list, no «Ver más»
        return False
    return len({_category_id_key(i.category) for i in catalog}) >= 2


def _chunks[T](items: Sequence[T], fits: int, per_page: int) -> list[list[T]]:
    if len(items) <= fits:
        return [list(items)]
    return [list(items[i : i + per_page]) for i in range(0, len(items), per_page)]


def _count_label(count: int) -> str:
    return "1 producto" if count == 1 else f"{count} productos"


def _page_label(page: int, pages: int) -> str:
    return f"Página {page + 1} de {pages}"


def _categories_list(
    node: ProductsNode, groups: Sequence[_CategoryGroup], categories_page: int, body: str
) -> tuple[SendList, int]:
    pages = _chunks(groups, MAX_LIST_ROWS, MAX_LIST_ROWS - 1)
    categories_page = max(0, min(categories_page, len(pages) - 1))
    rows = tuple(
        ListRowOut(
            id=f"{CATEGORY_ROW_PREFIX}{g.key}",
            title=_clip(g.label, LIST_ROW_TITLE_MAX_LEN),
            description=_count_label(len(g.items)),
        )
        for g in pages[categories_page]
    )
    sections = [ListSectionOut(CATEGORIES_SECTION_TITLE, rows)]
    if categories_page < len(pages) - 1:
        sections.append(
            ListSectionOut(
                MORE_SECTION_TITLE,
                (
                    ListRowOut(
                        id=f"{CATEGORIES_MORE_ROW_PREFIX}{categories_page + 1}",
                        title=CATEGORIES_MORE_LABEL,
                        description=_page_label(categories_page + 1, len(pages)),
                    ),
                ),
            )
        )
    send = SendList(
        body=body,
        button_label=node.button_label,
        sections=tuple(sections),
        header=node.header,
        footer=node.footer,
    )
    return send, categories_page


def _category_products_list(
    node: ProductsNode, group: _CategoryGroup, page: int, body: str
) -> tuple[SendList, int]:
    # «Ver otras categorías» always takes a row; «Ver más» a second one only when the
    # items do not fit next to it.
    pages = _chunks(group.items, node.page_size - 1, max(1, node.page_size - 2))
    page = max(0, min(page, len(pages) - 1))
    rows = tuple(
        ListRowOut(
            id=f"{PRODUCT_ROW_PREFIX}{item.product_id}",
            title=_clip(item.name, LIST_ROW_TITLE_MAX_LEN),
            description=(
                format_price(item.price_amount, item.price_currency)
                if item.price_amount is not None
                else None
            ),
        )
        for item in pages[page]
    )
    nav: list[ListRowOut] = []
    if page < len(pages) - 1:
        nav.append(
            ListRowOut(
                id=f"{MORE_ROW_PREFIX}{page + 1}",
                title=node.more_label,
                description=_page_label(page + 1, len(pages)),
            )
        )
    nav.append(ListRowOut(id=CATEGORIES_BACK_ROW_ID, title=CATEGORIES_BACK_LABEL))
    send = SendList(
        body=body,
        button_label=node.button_label,
        sections=(
            ListSectionOut(_clip(group.label, LIST_SECTION_TITLE_MAX_LEN), rows),
            ListSectionOut(MORE_SECTION_TITLE, tuple(nav)),
        ),
        header=node.header,
        footer=node.footer,
    )
    return send, page


def _products_view(
    node: ProductsNode,
    catalog: Sequence[CatalogItem],
    view: _ProductsView,
    help_line: str | None = None,
) -> tuple[SendList, _ProductsView, bool]:
    """The list for `view` (clamped), the view actually shown, and whether the catalog
    is in categories mode. A category key that is gone shows the categories list."""
    if not _categories_mode(node, catalog):
        send, page = _products_list(node, catalog, view.page, _with_help(node.body, help_line))
        return send, _ProductsView(page=page), False
    groups = _category_groups(catalog)
    group = next((g for g in groups if g.key == view.category), None)
    if group is not None:
        body = _clip(f"{group.label}: {CATEGORY_BODY_SUFFIX}", BODY_MAX_LEN)
        send, page = _category_products_list(node, group, view.page, _with_help(body, help_line))
        return send, _ProductsView(group.key, page, view.categories_page), True
    send, categories_page = _categories_list(
        node, groups, view.categories_page, _with_help(node.categories_body, help_line)
    )
    return send, _ProductsView(categories_page=categories_page), True


def _as_int(value: Any) -> int:
    try:
        return max(0, int(value))
    except (TypeError, ValueError):
        return 0


def _view_from_context(context: dict[str, Any]) -> _ProductsView:
    category = context.get(CTX_PRODUCTS_CATEGORY)
    return _ProductsView(
        category=category if isinstance(category, str) and category else None,
        page=_as_int(context.get(CTX_PRODUCTS_PAGE, 0)),
        categories_page=_as_int(context.get(CTX_CATEGORIES_PAGE, 0)),
    )


def _store_view(context: dict[str, Any], view: _ProductsView, categories: bool) -> None:
    """Write the shown view into `context`. The direct list keeps today's single key."""
    _clear_view(context)
    if not categories:
        context[CTX_PRODUCTS_PAGE] = view.page
        return
    context[CTX_CATEGORIES_PAGE] = view.categories_page
    if view.category is not None:
        context[CTX_PRODUCTS_CATEGORY] = view.category
        context[CTX_PRODUCTS_PAGE] = view.page


def _clear_view(context: dict[str, Any]) -> None:
    for key in _PRODUCTS_VIEW_KEYS:
        context.pop(key, None)


def _is_category_nav(reply_id: str) -> bool:
    return reply_id == CATEGORIES_BACK_ROW_ID or reply_id.startswith(
        (CATEGORY_ROW_PREFIX, CATEGORIES_MORE_ROW_PREFIX)
    )


def products_list(node: ProductsNode, catalog: Sequence[CatalogItem], page: int = 0) -> SendList:
    """The list a `products` node sends on entry (`page` pages the direct list) — the
    very message the customer gets from «Ver menú y pedir»: the categories list when the
    catalog is in categories mode. Public for the chat's «Tu menú» (m-24945888), so the
    owner's send and the automation's can never render the catalog two ways."""
    return _products_view(node, catalog, _ProductsView(page=page))[0]


def is_categories_mode(node: ProductsNode, catalog: Sequence[CatalogItem]) -> bool:
    """Whether `products_list` opens on the categories list (m-24955838)."""
    return _categories_mode(node, catalog)


# --- Rendering -------------------------------------------------------------------


def _with_help(body: str, help_line: str | None) -> str:
    if not help_line:
        return body
    return _clip(f"{help_line}\n\n{body}", BODY_MAX_LEN)


def render_node(
    definition: MenuDefinition,
    node_id: str,
    state: ThreadMenuState,
    catalog: Sequence[CatalogItem] = (),
    *,
    help_line: str | None = None,
    page: int = 0,
    view: _ProductsView | None = None,
    payment_methods: Sequence[PaymentOption] | None = None,
    adding_more: bool = False,
) -> RenderResult:
    """Render `node_id` for `state`: the outbound actions and the state the thread is
    left in (`node_id` where the next answer is expected, `None` when the node ended
    the session, `paused=True` after a handoff). A `text` node chains into its `next`
    within the same call. Shared by `step` and the WA-16 phone-style preview. A
    `products` node opens on `view` (default: the first page — the categories list in
    categories mode, page `page` of the direct list otherwise). `adding_more`: the summary's
    «Agregar más» was tapped, so a form there is sent instead of that same summary."""
    context = copy.deepcopy(state.context)
    actions: list[OutboundAction] = []
    current = node_id
    while True:
        node: Node = definition.node(current)
        if (rendered := _RENDERED.get()) is not None:
            rendered.append(current)
        if isinstance(node, TextNode):
            body = node.body
            offered: Sequence[PaymentOption] = ()
            if is_payment_answer(current, node):
                # m-24955648 §6: the starter's «Formas de pago» reads the methods offered
                # NOW; the owner's stored text only when there are none. Read lazily:
                # only rendering this answer touches the methods.
                offered = payment_methods if payment_methods is not None else _OFFERED.get()
                if offered:
                    body = composed_payment_text(offered)
                elif find_gaps(body):  # published while offered; none offered now
                    body = PAYMENT_ANSWER_UNSET
            actions.append(
                payment_info_question(offered, help_line)
                if offered and node.offers_payment_data
                else SendText(_with_help(body, help_line))
            )
            help_line = None
            if node.next is None:
                _clear_view(context)
                return RenderResult(actions, replace(state, node_id=None, context=context))
            current = node.next
            continue
        if isinstance(node, ButtonsNode):
            body = node.body
            if body == ADDED_BODY_V1 and current in _after_pick_nodes(definition):
                body = ADDED_BODY  # the starter's old default, never the owner's text
            actions.append(
                SendButtons(
                    body=_with_help(body, help_line),
                    buttons=tuple(Button(o.id, o.label) for o in node.options),
                    header=node.header,
                    footer=node.footer,
                )
            )
        elif isinstance(node, ListNode):
            actions.append(
                SendList(
                    body=_with_help(node.body, help_line),
                    button_label=node.button_label,
                    sections=tuple(
                        ListSectionOut(
                            s.title, tuple(ListRowOut(r.id, r.title, r.description) for r in s.rows)
                        )
                        for s in node.sections
                    ),
                    header=node.header,
                    footer=node.footer,
                )
            )
        elif isinstance(node, _ORDER_STEPS) and _orders_off():
            refused = _refuse_order(definition, replace(state, context=context))
            return replace(refused, actions=[*actions, *refused.actions])
        elif isinstance(node, ProductsNode):
            if not catalog:
                actions.append(SendText(_with_help(node.empty_body, help_line)))
                _clear_view(context)
                return RenderResult(actions, replace(state, node_id=None, context=context))
            send, shown, categories = _products_view(
                node, catalog, view or _ProductsView(page=page), help_line
            )
            _store_view(context, shown, categories)
            actions.append(send)
        elif isinstance(node, OrderSummaryNode):
            order = context.get(CTX_ORDER, [])
            lines = _order_lines(order) or [node.empty_line]
            note = context.get(CTX_ORDER_NOTE)
            if order and isinstance(note, str) and note:
                lines.append(NOTE_LINE.format(note=note))
            body = "\n".join(lines) + "\n\n" + node.body.format(total=order_total_label(order))
            priced = any(isinstance(ln, dict) and ln.get("price") is not None for ln in order)
            notice = _pop_order_notice(context, prices_below=priced)
            if notice:
                body = f"{notice}\n\n{body}"
            actions.append(
                SendButtons(
                    body=_with_help(_clip(body, BODY_MAX_LEN), help_line),
                    buttons=(
                        Button(ORDER_CONFIRM_ID, node.confirm_label),
                        Button(ORDER_ADD_MORE_ID, node.add_more_label),
                        Button(ORDER_CANCEL_ID, node.cancel_label),
                    ),
                )
            )
        elif isinstance(node, CollectNode):
            prompt = _with_help(node.prompt, help_line)
            if node.validation == "yes_no":
                actions.append(
                    SendButtons(
                        body=prompt,
                        buttons=(Button(YES_ID, node.yes_label), Button(NO_ID, node.no_label)),
                    )
                )
            elif node.validation == "text" and is_address_field(node.field):
                # m-25192038: «Paso a buscarlo» instead of typing an address.
                actions.append(SendButtons(body=prompt, buttons=(Button(PICKUP_ID, PICKUP_LABEL),)))
            else:
                actions.append(SendText(prompt))
        elif isinstance(node, FlowNode):
            summary = _summary_node_id(definition)
            if summary is not None and context.get(CTX_ORDER) and not adding_more:
                _reopen(context, catalog)  # the summary asks for it again
                told = bool(context.get(CTX_ORDER_NOTICE))  # the summary has its own notice
                result = render_node(definition, summary, replace(state, context=context), catalog)
                shown = (
                    result.actions if told else _merge_welcome(OPEN_ORDER_NOTICE, result.actions)
                )
                return replace(result, actions=[*actions, *shown])
            actions.append(
                SendFlow(
                    body=_with_help(node.body, help_line),
                    cta=node.cta,
                    header=node.header,
                    footer=node.footer,
                )
            )
        elif isinstance(node, HandoffNode):
            message = node.message
            collected = context.get(CTX_COLLECTED)
            if (
                message == CONFIRMED_MESSAGE
                and isinstance(collected, dict)
                and collected.get(DELIVERY_FIELD) == DELIVERY_PICKUP
            ):
                message = PICKUP_CONFIRMED_MESSAGE  # the default text, said for pickup
            message = _said(message)
            actions.append(SendText(_with_help(message, help_line)))
            paused = replace(state, node_id=None, context=context, paused=True)
            actions.append(Handoff(node.reason, _summary(paused, current)))
            return RenderResult(actions, paused)
        else:  # pragma: no cover - the discriminated union is closed
            raise TypeError(f"unknown node kind {type(node).__name__}")
        return RenderResult(actions, replace(state, node_id=current, context=context))


# --- The payment step (m-24955648) -----------------------------------------------

#: The methods offered during ONE `step` call, for the «Formas de pago» answer rendered
#: deep inside `render_node` (set and reset by `step`; a preview passes them explicitly).
_OFFERED: ContextVar[Sequence[PaymentOption]] = ContextVar("wa_payment_offered", default=())
#: `step`'s `live_catalog`, for `_reopen`, the same way.
_LIVE: ContextVar[bool] = ContextVar("wa_live_catalog", default=False)
#: The steps rendered during one `step_with_place` call, in order. `None` in a real chat.
_RENDERED: ContextVar[list[str] | None] = ContextVar("wa_rendered_steps", default=None)
#: `step`'s `closed` (m-25460500), the same way. `None`: open, or the owner does not use it.
_CLOSED: ContextVar[ClosedNow | None] = ContextVar("wa_closed_now", default=None)

PAYMENT_NODE_ID: Final = "__payment__"
PAYMENT_ROW_PREFIX: Final = "pay:"
PAYMENT_OTHER_ID: Final = "pay:other"
PAYMENT_QUESTION: Final = "¿Cómo quieres pagar? Total: {total}"
PAYMENT_OTHER_BUTTON: Final = "Otra forma"
PAYMENT_OTHER_ROW: Final = "Otra forma de pago"
PAYMENT_OTHER_ROW_DESCRIPTION: Final = "Te escribe una persona del equipo"
PAYMENT_LIST_BUTTON: Final = "Elegir"
PAYMENT_SECTION_TITLE: Final = "Formas de pago"
PAYMENT_HELP_LINE: Final = "Elige una de las opciones para seguir."
PAYMENT_TOTAL_LINE: Final = "Total: {total}"
PAYMENT_CURRENCY_LINE: Final = "Te confirmamos el monto en {currency}."
PAYMENT_CLOSING: Final = (
    "Cuando pagues, envíanos el comprobante o el número de referencia por aquí. Una persona "
    "del equipo lo revisa y te confirma."
)
PAYMENT_ON_DELIVERY_CLOSING: Final = (
    "Pagas al recibir tu pedido. Una persona del equipo te confirma en un momento."
)
_CLOSED_BY: Final = "Ahora estamos cerrados. Abrimos {apertura}. "
#: m-25460500: Qualify's own texts that promise an answer soon, said while closed. Matched
#: whole: a text the owner changed is not in here, so it is never touched.
_CLOSED_VARIANTS: Final[dict[str, str]] = {
    PERSON_REQUEST_MESSAGE: _CLOSED_BY + "Una persona del equipo te responde cuando abramos.",
    PERSON_TEXT: _CLOSED_BY + "Una persona del equipo te responde cuando abramos.",
    UNKNOWN_HANDOFF_MESSAGE: _CLOSED_BY + "Una persona del equipo te ayuda cuando abramos.",
    CONFIRMED_MESSAGE: "¡Gracias! Recibimos tu pedido. "
    + _CLOSED_BY
    + "Una persona del equipo te confirma el pedido y el tiempo de entrega cuando abramos.",
    PICKUP_CONFIRMED_MESSAGE: "¡Gracias! Recibimos tu pedido. "
    + _CLOSED_BY
    + "Una persona del equipo te confirma a qué hora puedes pasar a buscarlo cuando abramos.",
}
#: The closing of a card whose order is in more than one currency (UX review).
PAYMENT_MIXED_CLOSING: Final = (
    "Antes de pagar, espera un momento: una persona del equipo te confirma cuánto pagar en "
    "{currency}."
)
_CLOSED_VARIANTS[PAYMENT_ON_DELIVERY_CLOSING] = (
    "Pagas al recibir tu pedido. "
    + _CLOSED_BY
    + "Una persona del equipo te confirma cuando abramos."
)
_CLOSED_VARIANTS[PAYMENT_MIXED_CLOSING] = (
    "No pagues todavía. "
    + _CLOSED_BY
    + "Una persona del equipo te confirma cuánto pagar en {currency} cuando abramos."
)
PAYMENT_CHOSEN_CURRENCY: Final = "la moneda que elegiste"
#: The choice recorded when the customer did not pick a method.
PAYMENT_CHOICE_METHOD: Final = "method"
PAYMENT_CHOICE_OTHER: Final = "other"
PAYMENT_CHOICE_NONE: Final = "none"
MAX_PAYMENT_BUTTONS: Final = 3

# A method's data with no order (m-25389784). Ids of their own: `pay:` answers the order's
# payment step and `fpay:` a form order's question (`handler.FLOW_PAY_PREFIX`).
PAYMENT_INFO_PREFIX: Final = "ipay:"
PAYMENT_INFO_CLOSING: Final = (
    "Si aún no sabes cuánto pagar, no pagues todavía: escribe *hablar con alguien*. Cuando "
    "pagues, envíanos el comprobante o el número de referencia por aquí. Una persona del "
    "equipo lo revisa."
)
#: With long instructions: `payments.MAX_INSTRUCTIONS_CHARS` + this fit in a caption.
PAYMENT_INFO_SHORT_CLOSING: Final = (
    "Si no sabes cuánto pagar, escribe *hablar con alguien*. Luego envíanos el comprobante por "
    "aquí."
)
PAYMENT_INFO_ON_DELIVERY_CLOSING: Final = "Pagas al recibir tu pedido."
#: Added to either closing only where typing «menú» really opens this menu.
PAYMENT_INFO_ORDER_HINT: Final = " Para pedir, escribe *menú*."
PAYMENT_INFO_GONE: Final = "Esa forma de pago ya no está disponible."
PAYMENT_PROOF_REASON: Final = "payment_proof"
PAYMENT_PROOF_MESSAGE: Final = (
    "Gracias, lo recibimos. Una persona del equipo lo revisa y te responde por aquí."
)
MAX_CAPTION_LEN: Final = 1024


_ORDER_STEPS: Final = (ProductsNode, OrderSummaryNode, FlowNode)


def _said(text: str) -> str:
    """One of Qualify's own texts as it is said now: another while closed."""
    return said_while(text, _CLOSED.get())


def said_while(text: str, closed: ClosedNow | None) -> str:
    """`_said` for a text sent outside a `step`."""
    return text if closed is None else closed.instead_of(text, _CLOSED_VARIANTS)


def _orders_off() -> bool:
    """m-25460500: closed, and the owner takes no orders meanwhile."""
    closed = _CLOSED.get()
    return closed is not None and not closed.takes_orders


def _builds_order(definition: MenuDefinition, node_id: str | None) -> bool:
    """The steps where a cart is started, filled or confirmed."""
    node = definition.nodes.get(node_id) if node_id else None
    return isinstance(node, _ORDER_STEPS) or node_id in _after_pick_nodes(definition)


def _refuse_order(definition: MenuDefinition, state: ThreadMenuState) -> RenderResult:
    """The closed text in place of an order step. The cart is untouched; the customer stays
    where they were, unless that was a step of the order: then the next message opens the
    menu, so their questions are not read as an order."""
    closed = _CLOSED.get()
    assert closed is not None
    if _builds_order(definition, state.node_id):
        state = replace(state, node_id=None)
    return RenderResult([] if closed.refusal_said else [SendText(closed.no_orders)], state)


def payment_card_caption(
    option: PaymentOption,
    *,
    total: Decimal | None = None,
    order_currency: str | None = None,
    totals: dict[str, Decimal] | None = None,
    limit: int = MAX_CAPTION_LEN,
    closing: str | None = None,
    closed: ClosedNow | None = None,
) -> str:
    """The card's text (spec §3): instructions, «Total: …» (when there is an order),
    «Te confirmamos el monto en …» when the method's currency is not the order's (never
    converted here), then what to do now. Within a caption's 1024 characters: only the
    instructions are ever shortened. `limit`: another channel's budget in characters
    (Instagram's caller lowers it until the text fits its 1000 bytes, m-25143229) — the
    ending is kept, the instructions clipped.

    `totals` (one amount per currency, `order_totals`) wins over `total` +
    `order_currency`. An order in several currencies shows every amount («Total: $58.000
    COP + $7 USD») — the customer sees what they ordered, never a made-up sum — and
    the closing becomes «Antes de pagar, espera un momento: …» (UX review of m-25192036):
    one method cannot take two currencies at once, so a person tells the customer how
    much to pay before they pay (nothing is converted). `closing` replaces the default
    ending of a card with no total. `closed` (m-25460500) is for a card built outside a
    `step`, which has its own."""
    closed = closed or _CLOSED.get()
    if totals is None and total is not None:
        totals = {(order_currency or "").strip().upper(): total}
    tail: list[str] = []
    method_currency = (option.currency or "").strip().upper()
    if closing is None:
        closing = (
            said_while(PAYMENT_ON_DELIVERY_CLOSING, closed)
            if option.pay_on_delivery
            else PAYMENT_CLOSING
        )
    if totals:
        tail.append(PAYMENT_TOTAL_LINE.format(total=format_totals(totals)))
        if len(totals) > 1:
            currency = (
                currency_words(method_currency) if method_currency else PAYMENT_CHOSEN_CURRENCY
            )
            closing = said_while(PAYMENT_MIXED_CLOSING, closed).format(currency=currency)
        elif method_currency and method_currency != next(iter(totals)):
            tail.append(PAYMENT_CURRENCY_LINE.format(currency=currency_words(method_currency)))
    tail_text = "\n".join(tail)
    end = f"{tail_text}\n\n{closing}" if tail_text else closing
    head = option.instructions.strip()
    if not head:
        return end
    room = limit - len(end) - 2
    return f"{_clip(head, max(room, 1))}\n\n{end}"


def payment_card(
    option: PaymentOption,
    *,
    total: Decimal | None = None,
    order_currency: str | None = None,
    totals: dict[str, Decimal] | None = None,
    closing: str | None = None,
    closed: ClosedNow | None = None,
) -> SendPaymentCard:
    return SendPaymentCard(
        method_id=option.id,
        caption=payment_card_caption(
            option,
            total=total,
            order_currency=order_currency,
            totals=totals,
            closing=closing,
            closed=closed,
        ),
        qr_media_key=option.qr_media_key,
        brand_id=option.brand_id,
    )


def _payment_description(option: PaymentOption) -> str | None:
    if option.pay_on_delivery:
        return "Al recibir"
    known = CURRENCIES.get(clean_code(option.currency))
    return f"En {known.short}" if known else None


def _payment_question(
    state: ThreadMenuState, options: Sequence[PaymentOption], help_line: str | None = None
) -> SendButtons | SendList:
    body = _with_help(PAYMENT_QUESTION.format(total=order_total_label(state.order)), help_line)
    return payment_question(body, options)


def payment_question(
    body: str, options: Sequence[PaymentOption], *, prefix: str = PAYMENT_ROW_PREFIX
) -> SendButtons | SendList:
    """Buttons (≤ 3 methods) or a list; ids are `{prefix}{method id}` and `{prefix}other`."""
    other_id = f"{prefix}other"
    if len(options) <= MAX_PAYMENT_BUTTONS:
        buttons = [Button(f"{prefix}{o.id}", _clip(o.name, 20)) for o in options]
        if len(options) < MAX_PAYMENT_BUTTONS:
            buttons.append(Button(other_id, PAYMENT_OTHER_BUTTON))
        return SendButtons(body=body, buttons=tuple(buttons))
    rows = [
        ListRowOut(
            id=f"{prefix}{o.id}",
            title=_clip(o.name, LIST_ROW_TITLE_MAX_LEN),
            description=_payment_description(o),
        )
        for o in options[:MAX_LIST_ROWS]
    ]
    if len(rows) < MAX_LIST_ROWS:
        rows.append(ListRowOut(other_id, PAYMENT_OTHER_ROW, PAYMENT_OTHER_ROW_DESCRIPTION))
    return SendList(
        body=body,
        button_label=PAYMENT_LIST_BUTTON,
        sections=(ListSectionOut(PAYMENT_SECTION_TITLE, tuple(rows)),),
    )


def payment_info_question(
    options: Sequence[PaymentOption], help_line: str | None = None
) -> SendButtons | SendList:
    """«Formas de pago» with the methods to pick from (m-25389784)."""
    body = _with_help(composed_payment_text(options, gives_data=True), help_line)
    return payment_question(body, options, prefix=PAYMENT_INFO_PREFIX)


def _payment_info_tap(
    definition: MenuDefinition,
    state: ThreadMenuState,
    inbound: Inbound,
    catalog: Sequence[CatalogItem],
    options: Sequence[PaymentOption],
) -> RenderResult | None:
    """m-25389784: a tap on «Formas de pago» sends that method's card, with no total. The
    customer stays where they were, cart included; the order's own payment step is never
    answered by it. `None` when it is not such a tap or this menu does not offer it."""
    if not inbound.is_reply or not inbound.value.startswith(PAYMENT_INFO_PREFIX):
        return None
    if not gives_payment_data(definition):
        return None
    at_payment = state.node_id == PAYMENT_NODE_ID
    if not options:
        return None if at_payment else _person_handoff(definition, state, catalog)
    picked = inbound.value.removeprefix(PAYMENT_INFO_PREFIX)
    option = next((o for o in options if o.id == picked), None)
    if option is not None:
        closings = [PAYMENT_INFO_CLOSING, PAYMENT_INFO_SHORT_CLOSING]
        if option.pay_on_delivery:
            closings = [PAYMENT_INFO_ON_DELIVERY_CLOSING]
        else:
            # The handler, which has the clock, replaces `True` with the card's time.
            state = replace(state, context={**state.context, CTX_PAYMENT_INFO: True})
        if is_menu_entry(definition, Inbound.text("menú")):
            closings.insert(0, closings[0] + PAYMENT_INFO_ORDER_HINT)
        # The first that leaves the owner's instructions whole: an account number may end them.
        room = MAX_CAPTION_LEN - len(option.instructions.strip()) - 2
        closing = next((c for c in closings if len(c) <= room), closings[-1])
        return RenderResult([payment_card(option, closing=closing)], state)
    if at_payment:
        return RenderResult([_payment_question(state, options, PAYMENT_HELP_LINE)], state)
    if picked == PAYMENT_CHOICE_OTHER:
        return _person_handoff(definition, state, catalog)
    return RenderResult([payment_info_question(options, PAYMENT_INFO_GONE)], state)


def _says_paid(state: ThreadMenuState, inbound: Inbound, *, number_alone: bool) -> bool:
    """A typed receipt, only after a method's data was sent. `number_alone`: a message
    that is just a number counts too."""
    if CTX_PAYMENT_INFO not in state.context or inbound.kind != "text":
        return False
    return says_paid(inbound.value) or (number_alone and is_reference_number(inbound.value))


def _proof_handoff(state: ThreadMenuState) -> RenderResult:
    """A receipt or a reference after a method's data: a person reviews it. Nothing is
    marked as paid. A cart not confirmed yet is kept; an order already confirmed is recorded
    as it stands (at the address step, with no address: the person asks for it)."""
    paused = replace(state, node_id=None, paused=True, attempts=0)
    return RenderResult(
        [
            SendText(PAYMENT_PROOF_MESSAGE),
            Handoff(PAYMENT_PROOF_REASON, _summary(paused, state.node_id or "")),
        ],
        paused,
    )


def _payment_choices(options: Sequence[PaymentOption]) -> list[tuple[str, str]]:
    choices = [(f"{PAYMENT_ROW_PREFIX}{o.id}", o.name) for o in options[:MAX_LIST_ROWS]]
    if len(options) < MAX_LIST_ROWS:
        label = PAYMENT_OTHER_BUTTON if len(options) < MAX_PAYMENT_BUTTONS else PAYMENT_OTHER_ROW
        choices.append((PAYMENT_OTHER_ID, label))
    return choices


def _hold_for_payment(
    result: RenderResult, options: Sequence[PaymentOption]
) -> RenderResult | None:
    """When `result` just handed over a confirmed order through a `handoff` node and no
    payment was chosen, hold that handoff back and ask how to pay instead."""
    if len(result.actions) < 2:
        return None
    handoff = result.actions[-1]
    message = result.actions[-2]
    if not isinstance(handoff, Handoff) or not isinstance(message, SendText):
        return None
    if handoff.reason == UNKNOWN_INPUT_REASON or handoff.summary.get("order_confirmed") is not True:
        return None
    context = copy.deepcopy(result.state.context)
    # The methods are read last: most steps never get here (the handler loads lazily).
    if isinstance(context.get(CTX_PAYMENT), dict) or not options:
        return None
    context[CTX_PAYMENT_HANDOFF] = handoff.summary.get("node_id")
    waiting = replace(
        result.state, node_id=PAYMENT_NODE_ID, paused=False, context=context, attempts=0
    )
    question = _payment_question(waiting, options)
    return RenderResult([*result.actions[:-2], question], waiting)


def _payment_handoff(
    definition: MenuDefinition,
    state: ThreadMenuState,
    catalog: Sequence[CatalogItem],
    choice: dict[str, Any],
    before: Sequence[OutboundAction] = (),
) -> RenderResult:
    context = copy.deepcopy(state.context)
    held = context.pop(CTX_PAYMENT_HANDOFF, None)
    context[CTX_PAYMENT] = choice
    resumed = replace(state, node_id=None, context=context, attempts=0)
    if isinstance(held, str) and isinstance(definition.nodes.get(held), HandoffNode):
        result = render_node(definition, held, resumed, catalog)
    else:  # the held handoff is gone (menu edited meanwhile): the built-in one
        paused = replace(resumed, paused=True)
        result = RenderResult(
            [SendText(_said(UNKNOWN_HANDOFF_MESSAGE)), Handoff("payment", _summary(paused, ""))],
            paused,
        )
    actions = list(result.actions)
    if before:
        # UX review: after the card, «envíanos el comprobante» must be the last thing the
        # customer reads — the held handoff's text is dropped, the handoff itself (the
        # thread goes to the owner, the summary intact) is kept.
        actions = [a for a in actions if not isinstance(a, SendText)]
    return RenderResult([*before, *actions], result.state)


def _at_payment(
    definition: MenuDefinition,
    state: ThreadMenuState,
    inbound: Inbound,
    catalog: Sequence[CatalogItem],
    options: Sequence[PaymentOption],
) -> RenderResult:
    if not options:  # every method was turned off while the customer chose
        return _payment_handoff(definition, state, catalog, {"choice": PAYMENT_CHOICE_NONE})
    picked = _pick(inbound, _payment_choices(options))
    if picked == PAYMENT_OTHER_ID:
        return _payment_handoff(definition, state, catalog, {"choice": PAYMENT_CHOICE_OTHER})
    option = next((o for o in options if f"{PAYMENT_ROW_PREFIX}{o.id}" == picked), None)
    if option is None:  # free text, a stale button, a method no longer offered
        if state.attempts >= 1:
            return _payment_handoff(definition, state, catalog, {"choice": PAYMENT_CHOICE_NONE})
        question = _payment_question(state, options, PAYMENT_HELP_LINE)
        return RenderResult([question], replace(state, attempts=state.attempts + 1))
    choice = {
        "choice": PAYMENT_CHOICE_METHOD,
        "method_id": option.id,
        "name": option.name,
        "currency": option.currency,
        "pay_on_delivery": option.pay_on_delivery,
    }
    card = payment_card(option, totals=order_totals(state.order))
    return _payment_handoff(definition, state, catalog, choice, before=(card,))


# --- Routing ---------------------------------------------------------------------


def global_route(definition: MenuDefinition, inbound: Inbound) -> str | None:
    """Commands, ice breakers and keywords, in that order. Commands arrive either as
    `Inbound.command` or as text starting with `/`."""
    entry = definition.entry
    if inbound.kind == "command":
        name = normalize_keyword(inbound.value)
        for cmd in entry.commands:
            if normalize_keyword(cmd.name) == name:
                return cmd.node
        return None
    if inbound.kind != "text":
        return None
    text = inbound.value.strip()
    if text.startswith("/"):
        name = normalize_keyword(text[1:].split(maxsplit=1)[0]) if len(text) > 1 else ""
        for cmd in entry.commands:
            if normalize_keyword(cmd.name) == name:
                return cmd.node
    norm = normalize_keyword(text)
    if not norm:
        return None
    for ib in entry.ice_breakers:
        if normalize_keyword(ib.text) == norm:
            return ib.node
    return entry.keywords.get(norm)


def is_menu_entry(definition: MenuDefinition, inbound: Inbound) -> bool:
    """Whether `inbound` is a command, an ice breaker or a keyword of the menu."""
    return global_route(definition, inbound) is not None


def _pick(inbound: Inbound, choices: Sequence[tuple[str, str]]) -> str | None:
    """Resolve an answer to one of `choices` (`(id, label)`): a reply id exactly, or a
    typed label / 1-based position after normalization. `None` when nothing matches."""
    if inbound.is_reply:
        return next((cid for cid, _ in choices if cid == inbound.value), None)
    if inbound.kind != "text":
        return None
    norm = normalize_keyword(inbound.value)
    if not norm:
        return None
    for cid, label in choices:
        if normalize_keyword(label) == norm:
            return cid
    if norm.isdigit():
        index = int(norm)
        if 1 <= index <= len(choices):
            return choices[index - 1][0]
    return None


def _validate_collect(node: CollectNode, inbound: Inbound) -> tuple[bool, Any]:
    if node.validation == "yes_no":
        if inbound.is_reply:
            if inbound.value == YES_ID:
                return True, True
            if inbound.value == NO_ID:
                return True, False
            return False, None
        if inbound.kind == "text":
            norm = normalize_keyword(inbound.value)
            if norm in _YES_WORDS:
                return True, True
            if norm in _NO_WORDS:
                return True, False
        return False, None
    if inbound.kind != "text":
        return False, None
    answer = inbound.value.strip()
    if node.validation == "phone":
        cleaned = _PHONE_CLEAN_RE.sub("", answer)
        if _PHONE_RE.match(cleaned):
            return True, cleaned
        return False, None
    return (True, answer) if answer else (False, None)


def _maybe_cancel(
    definition: MenuDefinition, state: ThreadMenuState, option_id: str, target: str
) -> ThreadMenuState:
    """«Cancelar pedido» empties the cart on EVERY route, not only from the order
    summary: the starter's «Producto agregado» buttons lead to the same «Pedido
    cancelado» text, and menus already published keep that shape (Bianki, 2026-11-30)."""
    if not cancels_order(definition, option_id, target) or not _has_cart(state.context):
        return state
    context = copy.deepcopy(state.context)
    _clear_order(context)
    return replace(state, context=context)


def _handle_at_node(
    definition: MenuDefinition,
    state: ThreadMenuState,
    node: Node,
    inbound: Inbound,
    catalog: Sequence[CatalogItem],
) -> RenderResult | None:
    """Node-local interpretation of `inbound`; `None` means unknown input."""
    if isinstance(node, ButtonsNode):
        picked = _pick(inbound, [(o.id, o.label) for o in node.options])
        if picked is None:
            return None
        target = next(o.next for o in node.options if o.id == picked)
        state = _maybe_cancel(definition, state, picked, target)
        return render_node(definition, target, state, catalog)

    if isinstance(node, ListNode):
        rows = [r for s in node.sections for r in s.rows]
        picked = _pick(inbound, [(r.id, r.title) for r in rows])
        if picked is None:
            return None
        target = next(r.next for r in rows if r.id == picked)
        state = _maybe_cancel(definition, state, picked, target)
        return render_node(definition, target, state, catalog)

    if isinstance(node, ProductsNode):
        assert state.node_id is not None
        if _orders_off():
            return _refuse_order(definition, state)
        if not catalog:
            return None
        current, shown, _ = _products_view(node, catalog, _view_from_context(state.context))
        picked = _pick(inbound, [(r.id, r.title) for r in current.rows])
        if picked is None and inbound.is_reply and _is_category_nav(inbound.value):
            # A tap on an older list's category row: honoured; a stale key resolves to
            # the categories list in `_products_view`, never to an error.
            picked = inbound.value
        if (
            picked is None
            and inbound.is_reply
            and inbound.value.startswith(PRODUCT_ROW_PREFIX)
            and any(i.product_id == inbound.value[len(PRODUCT_ROW_PREFIX) :] for i in catalog)
        ):
            # A product from an older message (another category, or a direct list sent
            # before categories mode): the catalog has it, so it goes into the order.
            picked = inbound.value
        if picked is None:
            return None
        if picked == CATEGORIES_BACK_ROW_ID:
            target = _ProductsView(categories_page=shown.categories_page)
        elif picked.startswith(CATEGORIES_MORE_ROW_PREFIX):
            target = _ProductsView(
                categories_page=_as_int(picked[len(CATEGORIES_MORE_ROW_PREFIX) :])
            )
        elif picked.startswith(CATEGORY_ROW_PREFIX):
            target = _ProductsView(
                category=picked[len(CATEGORY_ROW_PREFIX) :],
                categories_page=shown.categories_page,
            )
        elif picked.startswith(MORE_ROW_PREFIX):
            target = replace(shown, page=_as_int(picked[len(MORE_ROW_PREFIX) :]))
        else:
            target = None
        if target is not None:
            return render_node(definition, state.node_id, state, catalog, view=target)
        product_id = picked[len(PRODUCT_ROW_PREFIX) :]
        item = next((i for i in catalog if i.product_id == product_id), None)
        if item is None:
            return None
        context = copy.deepcopy(state.context)
        _add_to_order(context, item, catalog)
        _clear_view(context)
        return render_node(
            definition, node.next_after_pick, replace(state, context=context), catalog
        )

    if isinstance(node, OrderSummaryNode):
        picked = _pick(
            inbound,
            [
                (ORDER_CONFIRM_ID, node.confirm_label),
                (ORDER_ADD_MORE_ID, node.add_more_label),
                (ORDER_CANCEL_ID, node.cancel_label),
            ],
        )
        if picked is None:
            return None
        if picked != ORDER_CANCEL_ID and _orders_off():
            return _refuse_order(definition, state)
        context = copy.deepcopy(state.context)
        if picked == ORDER_CONFIRM_ID:
            context[CTX_ORDER_CONFIRMED] = True
            target = node.confirm_next
        elif picked == ORDER_ADD_MORE_ID:
            target = node.add_more_next
        else:
            _clear_order(context)
            target = node.cancel_next
        return render_node(
            definition,
            target,
            replace(state, context=context),
            catalog,
            adding_more=picked == ORDER_ADD_MORE_ID,
        )

    if isinstance(node, CollectNode):
        address = node.validation == "text" and is_address_field(node.field)
        if address and (
            (inbound.is_reply and inbound.value == PICKUP_ID)
            or (inbound.kind == "text" and picks_up(inbound.value))
        ):
            context = copy.deepcopy(state.context)
            context.setdefault(CTX_COLLECTED, {})[DELIVERY_FIELD] = DELIVERY_PICKUP
            return render_node(definition, node.next, replace(state, context=context), catalog)
        ok, value = _validate_collect(node, inbound)
        if not ok:
            return None
        context = copy.deepcopy(state.context)
        collected = context.setdefault(CTX_COLLECTED, {})
        collected[node.field] = value
        if address:
            collected[DELIVERY_FIELD] = DELIVERY_HOME
        return render_node(definition, node.next, replace(state, context=context), catalog)

    # `text` and `handoff` never remain current (render_node leaves `None`), so an
    # inbound at one of them is a stale state: fall through to the idle rule. At a `flow`
    # node only the form's answer moves on, and it never reaches the engine: unknown.
    return None


def _unknown(
    definition: MenuDefinition,
    state: ThreadMenuState,
    node: Node | None,
    catalog: Sequence[CatalogItem],
) -> RenderResult:
    if state.attempts >= MAX_UNKNOWN_ATTEMPTS:
        fallback = definition.entry.fallback_node
        if fallback is not None:
            result = render_node(definition, fallback, state, catalog)
            return RenderResult(result.actions, replace(result.state, attempts=0))
        paused = replace(state, node_id=None, paused=True, attempts=0)
        return RenderResult(
            [
                SendText(_said(UNKNOWN_HANDOFF_MESSAGE)),
                Handoff(UNKNOWN_INPUT_REASON, _summary(paused, state.node_id or "")),
            ],
            paused,
        )
    if isinstance(node, CollectNode):
        help_line = node.error_message
    else:
        help_line = FLOW_HELP_LINE if isinstance(node, FlowNode) else HELP_LINE
    assert state.node_id is not None
    result = render_node(
        definition,
        state.node_id,
        state,
        catalog,
        help_line=help_line,
        view=_view_from_context(state.context),
    )
    return RenderResult(result.actions, replace(result.state, attempts=state.attempts + 1))


def _enter(
    definition: MenuDefinition,
    state: ThreadMenuState,
    target: str,
    inbound: Inbound,
    catalog: Sequence[CatalogItem],
) -> RenderResult:
    """Fresh entry into `target`: welcome first when this is a first message and the
    menu greets, unknown-input counter reset."""
    entry = definition.entry
    result = render_node(definition, target, state, catalog)
    actions = list(result.actions)
    if inbound.first_message and entry.on_first_message and entry.welcome:
        actions = _merge_welcome(entry.welcome, actions)
    return RenderResult(actions, replace(result.state, attempts=0))


# --- What customers type and tap out of turn (m-25192038, m-25192040) --------------


def _after_pick_nodes(definition: MenuDefinition) -> frozenset[str]:
    return frozenset(
        n.next_after_pick for n in definition.nodes.values() if isinstance(n, ProductsNode)
    )


def _order_nodes(definition: MenuDefinition) -> frozenset[str]:
    """Where a short free text is a note on the order: «Producto agregado» and the
    summary — the steps of a cart that is being built."""
    summaries = {k for k, n in definition.nodes.items() if isinstance(n, OrderSummaryNode)}
    return _after_pick_nodes(definition) | summaries


def _free_text_expected(definition: MenuDefinition, node_id: str | None) -> bool:
    node = definition.nodes.get(node_id) if node_id else None
    if isinstance(node, CollectNode):
        return node.validation != "yes_no"
    return node_id in _order_nodes(definition)


def person_step(definition: MenuDefinition) -> str | None:
    """The menu's own «Hablar con alguien»: the starter's `persona`, else the declared
    fallback when it is a handoff."""
    for target in ("persona", definition.entry.fallback_node):
        if target is not None and isinstance(definition.nodes.get(target), HandoffNode):
            return target
    return None


def _person_handoff(
    definition: MenuDefinition, state: ThreadMenuState, catalog: Sequence[CatalogItem]
) -> RenderResult:
    """`person_step`, else a built-in handoff. Pauses the menu."""
    target = person_step(definition)
    if target is not None:
        return render_node(definition, target, replace(state, attempts=0), catalog)
    paused = replace(state, node_id=None, paused=True, attempts=0)
    return RenderResult(
        [
            SendText(_said(PERSON_REQUEST_MESSAGE)),
            Handoff(PERSON_REQUEST_REASON, _summary(paused, "")),
        ],
        paused,
    )


def _assisted(
    definition: MenuDefinition,
    state: ThreadMenuState,
    inbound: Inbound,
    catalog: Sequence[CatalogItem],
    payment_methods: Sequence[PaymentOption],
) -> RenderResult | None:
    """m-25192040: a typed request for a person hands the chat to the team; a request for
    the payment data answers with the methods offered now (or hands over when none is).
    Where free text is the expected answer (an address, a note) only a short message
    counts. m-25389784: so does a tap on a «Formas de pago» method, and the receipt that
    follows it. `None` when it is none of these."""
    info = _payment_info_tap(definition, state, inbound, catalog, payment_methods)
    if info is not None:
        return info
    if (
        CTX_PAYMENT_INFO in state.context
        and inbound.kind == "unsupported"
        and inbound.value in PROOF_MEDIA_TYPES
    ):
        return _proof_handoff(state)
    if inbound.kind != "text":
        return None
    at_payment = state.node_id == PAYMENT_NODE_ID
    free = at_payment or _free_text_expected(definition, state.node_id)
    if asks_for_person(inbound.value, free_text_expected=free):
        return _person_handoff(definition, state, catalog)
    if at_payment:
        return None
    # Before the step takes the text as its answer. No address is just a number of four
    # digits or more, but another question's answer (an ID card, a phone) may be.
    node = definition.nodes.get(state.node_id) if state.node_id else None
    at_address = isinstance(node, CollectNode) and is_address_field(node.field)
    if _says_paid(state, inbound, number_alone=at_address):
        return _proof_handoff(state)
    if not asks_for_payment(inbound.value, free_text_expected=free):
        return None
    if not payment_methods:
        return _person_handoff(definition, state, catalog)
    # The answer only: the customer stays where they were (their buttons still work).
    answer = (
        payment_info_question(payment_methods)
        if gives_payment_data(definition)
        else SendText(composed_payment_text(payment_methods))
    )
    return RenderResult([answer], replace(state, attempts=0))


def _typed_quantity(
    definition: MenuDefinition, state: ThreadMenuState, inbound: Inbound
) -> int | None:
    """«How many» of the product just added, when that is what the typed text is."""
    if inbound.kind != "text" or state.node_id not in _after_pick_nodes(definition):
        return None
    if not isinstance(state.context.get(CTX_LAST_ADDED), str):
        return None
    return quantity(inbound.value)


def _set_quantity(
    definition: MenuDefinition,
    state: ThreadMenuState,
    inbound: Inbound,
    catalog: Sequence[CatalogItem],
) -> RenderResult | None:
    """m-25192038: a number typed right after a product was added («2») is how many of
    it, confirmed back on top of the same step. Bounded to `MAX_LINE_QTY`."""
    qty = _typed_quantity(definition, state, inbound)
    if qty is None:
        return None
    if _orders_off():  # not None, or «3» would be read as the third button («Cancelar»)
        return _refuse_order(definition, state)
    product_id = state.context[CTX_LAST_ADDED]
    context = copy.deepcopy(state.context)
    in_range = 1 <= qty <= MAX_LINE_QTY
    if in_range:
        _reopen(context, catalog)  # before `line`: a refresh replaces the dicts
    line = next(
        (
            ln
            for ln in context.get(CTX_ORDER, [])
            if isinstance(ln, dict) and ln.get("product_id") == product_id
        ),
        None,
    )
    if line is None:
        # Withdrawn: not None, or «3» would be read as the third button («Cancelar»).
        summary = _summary_node_id(definition)
        if summary is None:
            return None
        return render_node(definition, summary, replace(state, context=context), catalog)
    if not in_range:
        said = QTY_OUT_OF_RANGE.format(most=MAX_LINE_QTY)
    else:
        line["qty"] = qty  # sets how many (it does not add): the message says the total
        said = QTY_SET.format(qty=qty, name=line.get("name", ""))
    return _say_on_step(definition, replace(state, context=context), catalog, said)


def _say_on_step(
    definition: MenuDefinition,
    state: ThreadMenuState,
    catalog: Sequence[CatalogItem],
    said: str,
) -> RenderResult:
    """The current step again, saying `said`; a summary keeps its lines, so no price is hidden."""
    assert state.node_id is not None
    if isinstance(definition.nodes.get(state.node_id), OrderSummaryNode):
        return render_node(definition, state.node_id, state, catalog, help_line=said)
    return _say_instead(render_node(definition, state.node_id, state, catalog), said)


def _say_instead(result: RenderResult, said: str) -> RenderResult:
    """The step's buttons with `said` as their text: after «2» or a note the customer
    reads what happened, not «Listo, lo agregué…» a second time."""
    if result.actions and isinstance(result.actions[0], SendButtons | SendList):
        return replace(result, actions=[replace(result.actions[0], body=said), *result.actions[1:]])
    return result


def _add_more_label(definition: MenuDefinition, node_id: str) -> str | None:
    """The label of the button that goes back to the products on this step, as the
    customer sees it (an owner may have renamed it), or `None` when there is none."""
    node = definition.nodes.get(node_id)
    if isinstance(node, OrderSummaryNode):
        return node.add_more_label
    if isinstance(node, ButtonsNode):
        return next(
            (
                o.label
                for o in node.options
                if isinstance(definition.nodes.get(o.next), ProductsNode)
            ),
            None,
        )
    return None


def _take_note(
    definition: MenuDefinition,
    state: ThreadMenuState,
    inbound: Inbound,
    catalog: Sequence[CatalogItem],
) -> RenderResult | None:
    """m-25192038: free text while the cart is being built («Sin cebolla») is a note on
    the order: kept, confirmed on top of the same step, shown in the summary, recorded
    with the order for the owner."""
    if inbound.kind != "text" or state.node_id not in _order_nodes(definition):
        return None
    if _orders_off():
        return None
    if not state.context.get(CTX_ORDER):
        return None
    note = note_text(inbound.value)
    if note is None:
        return None
    context = copy.deepcopy(state.context)
    previous = context.get(CTX_ORDER_NOTE)
    joined = f"{previous}; {note}" if isinstance(previous, str) and previous else note
    _reopen(context, catalog)
    if context.get(CTX_ORDER):
        context[CTX_ORDER_NOTE] = joined[:MAX_NOTE_CHARS]
    else:  # nothing left to note: it must not join the next order
        context.pop(CTX_ORDER_NOTE, None)
        summary = _summary_node_id(definition)
        if summary is not None:
            return render_node(definition, summary, replace(state, context=context), catalog)
    assert state.node_id is not None
    said = NOTE_TAKEN.format(note=note)
    label = _add_more_label(definition, state.node_id)
    if label:
        said = f"{said} {NOTE_ADD_MORE.format(label=label)}"
    return _say_on_step(definition, replace(state, context=context), catalog, said)


def _unique_option(definition: MenuDefinition, reply_id: str) -> str | None:
    """The `next` of the ONE button/list option with this id in the whole menu (an id
    used twice is ambiguous: not followed)."""
    targets = [
        o.next
        for n in definition.nodes.values()
        if isinstance(n, ButtonsNode)
        for o in n.options
        if o.id == reply_id
    ] + [
        r.next
        for n in definition.nodes.values()
        if isinstance(n, ListNode)
        for s in n.sections
        for r in s.rows
        if r.id == reply_id
    ]
    return targets[0] if len(targets) == 1 else None


def _stale_reply(
    definition: MenuDefinition,
    state: ThreadMenuState,
    inbound: Inbound,
    catalog: Sequence[CatalogItem],
) -> RenderResult | None:
    """m-25192038: a tap on an EARLIER message whose option is still valid works, instead
    of «No entendí» (replies take seconds to arrive; customers tap again, or tap the
    previous list). A product goes into the order; a category opens; a menu button leads
    where it always leads. «Confirmar» from an old summary shows the summary as it is
    now (never confirms what the customer did not see)."""
    if not inbound.is_reply:
        return None
    value = inbound.value
    summaries = [k for k, n in definition.nodes.items() if isinstance(n, OrderSummaryNode)]
    if state.context.get(CTX_ORDER_CONFIRMED):
        # Review of m-25192038: once «Confirmar» was pressed nothing old changes the
        # order or moves the customer back (an old list, an old «Agregar más»): only a
        # cancellation is honoured; anything else is unknown input at the current step.
        if value == ORDER_CANCEL_ID and len(summaries) == 1:
            summary = definition.nodes[summaries[0]]
            assert isinstance(summary, OrderSummaryNode)
            context = copy.deepcopy(state.context)
            _clear_order(context)
            return render_node(
                definition, summary.cancel_next, replace(state, context=context), catalog
            )
        target = _unique_option(definition, value)
        if target is not None and cancels_order(definition, value, target):
            return render_node(
                definition, target, _maybe_cancel(definition, state, value, target), catalog
            )
        return None
    if _orders_off() and (
        value.startswith(PRODUCT_ROW_PREFIX)
        or (value in (ORDER_CONFIRM_ID, ORDER_ADD_MORE_ID) and summaries)
    ):
        return _refuse_order(definition, state)
    products = [n for n in definition.nodes.items() if isinstance(n[1], ProductsNode)]
    if len(products) == 1:
        products_id, products_node = products[0]
        assert isinstance(products_node, ProductsNode)
        if value.startswith(PRODUCT_ROW_PREFIX):
            item = next(
                (i for i in catalog if i.product_id == value[len(PRODUCT_ROW_PREFIX) :]), None
            )
            if item is None:
                return None
            context = copy.deepcopy(state.context)
            _add_to_order(context, item, catalog)
            _clear_view(context)
            return render_node(
                definition, products_node.next_after_pick, replace(state, context=context), catalog
            )
        if catalog and _is_category_nav(value):
            if value == CATEGORIES_BACK_ROW_ID:
                view = _ProductsView()
            elif value.startswith(CATEGORIES_MORE_ROW_PREFIX):
                view = _ProductsView(
                    categories_page=_as_int(value[len(CATEGORIES_MORE_ROW_PREFIX) :])
                )
            else:
                view = _ProductsView(category=value[len(CATEGORY_ROW_PREFIX) :])
            return render_node(definition, products_id, state, catalog, view=view)
    if value in (ORDER_CONFIRM_ID, ORDER_ADD_MORE_ID, ORDER_CANCEL_ID) and len(summaries) == 1:
        summary = definition.nodes[summaries[0]]
        assert isinstance(summary, OrderSummaryNode)
        if value == ORDER_ADD_MORE_ID:
            return render_node(definition, summary.add_more_next, state, catalog, adding_more=True)
        if value == ORDER_CANCEL_ID:
            context = copy.deepcopy(state.context)
            _clear_order(context)
            return render_node(
                definition, summary.cancel_next, replace(state, context=context), catalog
            )
        return render_node(definition, summaries[0], state, catalog)
    target = _unique_option(definition, value)
    if target is None:
        return None
    state = _maybe_cancel(definition, state, value, target)
    return render_node(definition, target, state, catalog)


def _asks_for_handoff(definition: MenuDefinition, target: str | None, inbound: Inbound) -> bool:
    """A keyword, or a tap on an earlier message, that leads straight to a person."""
    if target is None and inbound.is_reply:
        target = _unique_option(definition, inbound.value)
    return target is not None and isinstance(definition.nodes.get(target), HandoffNode)


def _review_order(
    definition: MenuDefinition, state: ThreadMenuState, catalog: Sequence[CatalogItem]
) -> RenderResult:
    """After `start_over`: the open order in the new menu's summary, or a person when it has
    none (the message lists the order: that is where the person reads it)."""
    summary = _summary_node_id(definition)
    if summary is not None:
        notice = MENU_CHANGED_NOTICE
        result = render_node(definition, summary, state, catalog)
    else:
        lines = _order_lines(state.order)
        note = state.context.get(CTX_ORDER_NOTE)
        if isinstance(note, str) and note:
            lines.append(NOTE_LINE.format(note=note))
        notice = _clip("\n".join([MENU_CHANGED_NO_SUMMARY, *lines]), BODY_MAX_LEN)
        result = _person_handoff(definition, state, catalog)
    return replace(result, actions=_merge_welcome(notice, result.actions))


def _merge_welcome(welcome: str, actions: list[OutboundAction]) -> list[OutboundAction]:
    """m-25192038: the greeting rides on the first message of the node (one message, so
    it can never arrive after «¿En qué te ayudamos?»); sent apart only when it would not
    fit."""
    if not actions:
        return [SendText(welcome)]
    first = actions[0]
    if isinstance(first, SendText | SendButtons | SendList):
        body = f"{welcome}\n\n{first.body}"
        if len(body) <= BODY_MAX_LEN:
            return [replace(first, body=body), *actions[1:]]
    return [SendText(welcome), *actions]


def _picks(context: dict[str, Any]) -> set[tuple[Any, Any]]:
    return {(ln.get("product_id"), ln.get("qty")) for ln in context.get(CTX_ORDER, [])}


def _cart_changed_notice(definition: MenuDefinition, node_id: str | None) -> str:
    """Names the button on this step that opens the summary, when it has one."""
    node = definition.nodes.get(node_id) if node_id else None
    options: list[tuple[str, str]] = []
    if isinstance(node, ButtonsNode):
        options = [(o.label, o.next) for o in node.options]
    elif isinstance(node, ListNode):
        options = [(r.title, r.next) for s in node.sections for r in s.rows]
    for label, target in options:
        if isinstance(definition.nodes.get(target), OrderSummaryNode):
            return CART_CHANGED_TAP_NOTICE.format(label=label)
    return CART_CHANGED_NOTICE


def step(
    definition: MenuDefinition,
    state: ThreadMenuState,
    inbound: Inbound,
    *,
    catalog: Sequence[CatalogItem] = (),
    payment_methods: Sequence[PaymentOption] = (),
    live_catalog: bool = False,
    closed: ClosedNow | None = None,
) -> StepResult:
    """Advance one thread by one inbound event. See the module docstring for the rules.
    `payment_methods` are the business's active methods (m-24955648); empty keeps the
    flow exactly as before the payment step existed. They reach the «Formas de pago»
    answer's rendering through `_OFFERED` for this call only (no global state left).

    `live_catalog=True` says `catalog` is the business's catalog as it is NOW (the
    handler's): the cart is re-read from it first (`refresh_order`), so a changed price
    or a product no longer offered is never shown stale. Left `False` (a test, a
    preview with a partial catalog) the cart is kept as stored.

    `closed` (m-25460500; the caller has the clock) says the business is closed now and its
    owner answers for it: Qualify's own texts stop promising an answer soon, and with
    `takes_orders` False no order is started, filled or confirmed. Questions, a person and a
    cancellation work as always. An order confirmed BEFORE closing still finishes (address,
    payment), so it reaches a person instead of being lost."""
    token = _OFFERED.set(payment_methods)
    live_token = _LIVE.set(live_catalog)
    closed_token = _CLOSED.set(closed)
    try:
        return _step(
            definition,
            state,
            inbound,
            catalog=catalog,
            payment_methods=payment_methods,
            live_catalog=live_catalog,
        )
    finally:
        _OFFERED.reset(token)
        _LIVE.reset(live_token)
        _CLOSED.reset(closed_token)


@dataclass(frozen=True)
class MenuPlace:
    """Where a conversation is, for whoever draws the menu: always a step of it."""

    step_id: str
    #: How to pay is being asked, after `step_id` and before its handoff.
    asks_payment: bool = False


def step_with_place(
    definition: MenuDefinition,
    state: ThreadMenuState,
    inbound: Inbound,
    *,
    previous: MenuPlace | None = None,
    catalog: Sequence[CatalogItem] = (),
    payment_methods: Sequence[PaymentOption] = (),
) -> tuple[StepResult, MenuPlace | None]:
    """`step`, unchanged, and where it leaves the conversation (m-25434837). The thread's state
    does not always say it: a final step leaves no `node_id`, and the payment question is not a
    step. `previous` is the place of the answer before: one that shows no step (a built-in
    handoff, the payment data) stays there."""
    rendered: list[str] = []
    token = _RENDERED.set(rendered)
    try:
        result = step(definition, state, inbound, catalog=catalog, payment_methods=payment_methods)
    finally:
        _RENDERED.reset(token)
    return result, _place(definition, state, result.state, rendered, previous)


def _place(
    definition: MenuDefinition,
    before: ThreadMenuState,
    after: ThreadMenuState,
    rendered: Sequence[str],
    previous: MenuPlace | None,
) -> MenuPlace | None:
    if after.node_id == PAYMENT_NODE_ID:
        if before.node_id == PAYMENT_NODE_ID and previous is not None:
            return replace(previous, asks_payment=True)  # asked again
        # The handoff was rendered and held back: the question comes after the step before it.
        held = after.context.get(CTX_PAYMENT_HANDOFF)
        steps = [i for i in (before.node_id, *rendered) if i in definition.nodes and i != held]
        at = steps[-1] if steps else held
        return MenuPlace(at, asks_payment=True) if isinstance(at, str) else previous
    if after.node_id in definition.nodes:
        return MenuPlace(after.node_id)
    if rendered:
        return MenuPlace(rendered[-1])
    return replace(previous, asks_payment=False) if previous is not None else None


def _confirming(definition: MenuDefinition, state: ThreadMenuState, inbound: Inbound) -> bool:
    """The cart is frozen once «Confirmar» is pressed — and from the very tap that
    presses it: what the customer saw and confirmed is what is recorded and charged."""
    if state.context.get(CTX_ORDER_CONFIRMED):
        return True
    if _typed_quantity(definition, state, inbound) is not None:
        return False  # «1» is how many, not the first button
    node = definition.nodes.get(state.node_id) if state.node_id else None
    if not isinstance(node, OrderSummaryNode):
        return False
    choices = [
        (ORDER_CONFIRM_ID, node.confirm_label),
        (ORDER_ADD_MORE_ID, node.add_more_label),
        (ORDER_CANCEL_ID, node.cancel_label),
    ]
    return _pick(inbound, choices) == ORDER_CONFIRM_ID


def _step(
    definition: MenuDefinition,
    state: ThreadMenuState,
    inbound: Inbound,
    *,
    catalog: Sequence[CatalogItem],
    payment_methods: Sequence[PaymentOption],
    live_catalog: bool,
) -> StepResult:
    if state.paused:
        return StepResult([], state, False)
    before = state.context
    expired = bool(state.context.get(CTX_ORDER_EXPIRED))
    if expired:
        context = copy.deepcopy(state.context)
        context.pop(CTX_ORDER_EXPIRED, None)
        state = replace(state, context=context)
    frozen = _confirming(definition, state, inbound)
    if live_catalog and state.context.get(CTX_ORDER) and not frozen:
        context = copy.deepcopy(state.context)
        refresh_order(context, catalog)
        state = replace(state, context=context)

    entry = definition.entry
    result: RenderResult
    hold = True
    # Not for an order the live catalog just emptied: there is nothing left to review.
    pending_review = bool(state.context.get(CTX_MENU_CHANGED))
    # While no orders are taken the review waits, still pending, for the opening.
    waits = pending_review and _orders_off() and bool(state.context.get(CTX_ORDER))
    review = pending_review and bool(state.context.get(CTX_ORDER)) and not waits
    reviewed = False
    if inbound.kind == "welcome":
        if not entry.on_first_message:
            return StepResult([], state, False)
        result = _enter(definition, state, definition.start_node, inbound, catalog)
    else:
        target = global_route(definition, inbound)
        assisted = (
            None
            if target is not None
            else _assisted(definition, state, inbound, catalog, payment_methods)
        )
        if review and assisted is None and not _asks_for_handoff(definition, target, inbound):
            result = _review_order(definition, state, catalog)
            reviewed = True
        elif target is not None:
            result = _enter(definition, state, target, inbound, catalog)
        elif assisted is not None:
            result = assisted
            hold = False  # a request for a person is never held for the payment step
        elif (
            state.node_id == PAYMENT_NODE_ID
            and _says_paid(state, inbound, number_alone=True)
            and _pick(inbound, _payment_choices(payment_methods)) is None
        ):
            result = _proof_handoff(state)
            hold = False
        elif state.node_id == PAYMENT_NODE_ID:
            result = _at_payment(definition, state, inbound, catalog, payment_methods)
        else:
            node = definition.nodes.get(state.node_id) if state.node_id else None
            local = _set_quantity(definition, state, inbound, catalog)
            if local is None and node is not None:
                local = _handle_at_node(definition, state, node, inbound, catalog)
            if local is None:
                local = _stale_reply(definition, state, inbound, catalog)
            # A question that refused the number («123456» as a phone) shows its own error.
            number_alone = not isinstance(node, CollectNode)
            if local is None and _says_paid(state, inbound, number_alone=number_alone):
                local = _proof_handoff(state)
                hold = False
            if local is None and node is not None:
                local = _take_note(definition, state, inbound, catalog)
            if local is not None:
                result = RenderResult(local.actions, replace(local.state, attempts=0))
            elif _orders_off() and _builds_order(definition, state.node_id):
                result = _refuse_order(definition, state)
            elif node is not None and not isinstance(node, TextNode | HandoffNode):
                result = _unknown(definition, state, node, catalog)
            elif inbound.first_message and not entry.on_first_message:
                return StepResult([], replace(state, node_id=None), False)
            else:
                result = _enter(
                    definition,
                    replace(state, node_id=None),
                    definition.start_node,
                    inbound,
                    catalog,
                )

    held = _hold_for_payment(result, payment_methods) if hold else None
    if held is not None:
        result = held
    if result.state.node_id not in _after_pick_nodes(definition) and (
        CTX_LAST_ADDED in result.state.context
    ):
        # A number counts as a quantity only right after the pick.
        context = copy.deepcopy(result.state.context)
        context.pop(CTX_LAST_ADDED, None)
        result = replace(result, state=replace(result.state, context=context))
    if result.state.paused and CTX_PAYMENT_INFO in result.state.context:
        context = copy.deepcopy(result.state.context)
        context.pop(CTX_PAYMENT_INFO)
        result = replace(result, state=replace(result.state, context=context))
    if CTX_MENU_CHANGED in result.state.context and (
        reviewed or not (review or waits) or result.state.paused
    ):
        context = copy.deepcopy(result.state.context)
        context.pop(CTX_MENU_CHANGED)
        result = replace(result, state=replace(result.state, context=context))
    actions = list(result.actions)
    context = result.state.context
    if (
        before.get(CTX_ORDER_CONFIRMED)
        and not context.get(CTX_ORDER_CONFIRMED)
        and context.get(CTX_ORDER)
        # The customer's change, not a reprice, rename or drop by the live catalog.
        and (
            context.get(CTX_ORDER_NOTE) != before.get(CTX_ORDER_NOTE)
            or _picks(context) - _picks(before)
        )
        and not result.state.paused
        and not any(isinstance(a, Handoff) for a in actions)
    ):
        actions = _merge_welcome(_cart_changed_notice(definition, result.state.node_id), actions)
    if expired:  # told once, before the answer (review of m-25192036)
        gone = ORDER_EXPIRED_CLOSED_NOTICE if _orders_off() else ORDER_EXPIRED_NOTICE
        actions.insert(0, SendText(gone))
    if result.state.context != before:
        actions.append(SetContext(copy.deepcopy(result.state.context)))
    handed_off = any(isinstance(a, Handoff) for a in actions)
    return StepResult(actions, result.state, handed_off)


__all__ = [
    "cancels_order",
    "global_route",
    "person_step",
    "CART_IDLE_TTL",
    "CATEGORIES_BACK_LABEL",
    "CTX_ORDER_EXPIRED",
    "CTX_ORDER_NOTICE",
    "ORDER_EXPIRED_CLOSED_NOTICE",
    "ORDER_EXPIRED_NOTICE",
    "PAYMENT_MIXED_CLOSING",
    "CTX_ORDER_TOUCHED_AT",
    "ORDER_DROPPED_NOTICE",
    "ORDER_REPRICED_NOTICE",
    "expire_stale_order",
    "order_total_label",
    "order_totals",
    "refresh_order",
    "touch_order",
    "CATEGORIES_BACK_ROW_ID",
    "CATEGORIES_MORE_LABEL",
    "CATEGORIES_MORE_ROW_PREFIX",
    "CATEGORY_ROW_PREFIX",
    "CTX_CATEGORIES_PAGE",
    "CTX_COLLECTED",
    "CTX_PRODUCTS_CATEGORY",
    "CTX_ORDER",
    "CTX_ORDER_CONFIRMED",
    "CTX_PRODUCTS_PAGE",
    "ENGINE_VERSION",
    "FLOW_HELP_LINE",
    "HELP_LINE",
    "MAX_UNKNOWN_ATTEMPTS",
    "MORE_ROW_PREFIX",
    "PRODUCT_ROW_PREFIX",
    "UNKNOWN_HANDOFF_MESSAGE",
    "UNKNOWN_INPUT_REASON",
    "CTX_PAYMENT",
    "CTX_PAYMENT_HANDOFF",
    "CTX_PAYMENT_INFO",
    "PAYMENT_INFO_PREFIX",
    "PAYMENT_PROOF_REASON",
    "PROOF_MEDIA_TYPES",
    "PAYMENT_NODE_ID",
    "PAYMENT_OTHER_ID",
    "PAYMENT_ROW_PREFIX",
    "PaymentOption",
    "SendFlow",
    "SendPaymentCard",
    "is_menu_entry",
    "keeps_step",
    "start_over",
    "CTX_LAST_ADDED",
    "CTX_MENU_CHANGED",
    "CTX_ORDER_NOTE",
    "MENU_CHANGED_NOTICE",
    "payment_card",
    "payment_card_caption",
    "Button",
    "CatalogItem",
    "Handoff",
    "Inbound",
    "InboundKind",
    "MenuPlace",
    "ListRowOut",
    "ListSectionOut",
    "OutboundAction",
    "RenderResult",
    "SendButtons",
    "SendList",
    "SendText",
    "SetContext",
    "StepResult",
    "ThreadMenuState",
    "inbound_from_message",
    "is_categories_mode",
    "order_total",
    "products_list",
    "render_node",
    "step",
    "step_with_place",
]
