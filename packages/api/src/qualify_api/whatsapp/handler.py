"""The WhatsApp inbound handler of the intake processor (WA-07, QUA-207).

Registered in `webhooks.processor.production_processor` under
`WHATSAPP_MESSAGES_HANDLER_KEY` (`whatsapp_business_account:messages`), so an Instagram
DM change — also `field = "messages"` — never reaches it. One claimed change = one
`WAMessagesValue` (`qualify_shared.social.wa_shapes`), which carries `messages[]` (a
person wrote to the number), `statuses[]` (a receipt for something Qualify sent), or both.

What one change does, in order (plan §6.2):

1. Parse `event.value` against the contract → `dead(contract_violation)` if it does not
   fit (retrying cannot fix a shape).
2. Resolve `metadata.phone_number_id` → `(tenant_id, connection_id, phone_row_id)` through
   `whatsapp/resolve.py`. `ORPHAN` → settled `orphan`, **nothing written**: a number nobody
   connected can never become a row of any tenant.
3. For each inbound message: settle the sender's one identity (below), upsert the thread
   (`channel = 'whatsapp'`, `external_thread_id = wa_id`), insert the message by `wamid`. A
   duplicate insert (a
   replayed delivery, a reclaimed change) **skips the menu step** — the reply committed
   with the message the first time (m-25017846, below). Otherwise, if the thread is
   not paused and `menu_loader` returns a published menu, run `menus.engine.step` and
   persist what it returns: the state to `whatsapp_thread_state`, the sends to
   `whatsapp_outbox` as already-built `POST /messages` bodies (`client.build_*_body`,
   `to = wa_id`, `kind = 'automation'`).
4. For each status: `apply_status` on the outbound row with that `wamid` (created by
   WA-08). A `wamid` with no row, or a status older than the stored one, is logged at
   debug and ignored — it is not an error of this change.
5. `processed`.

**A customer without a number (m-25418365).** Meta may send a business-scoped user id
(BSUID) instead of the phone, and the same customer may arrive either way.
`repo.resolve_identity` runs first in EVERY transaction of a message and the message goes
on with `from_` set to that one identity, so everything below (author, replies, opt-out,
tokens) sees the chat's `external_thread_id`. A message with no sender at all (the
`system` notice of a changed user id) is logged and skipped. A delivery receipt that names
both the phone and the BSUID links them on that chat (`repo.link_user_id`). While the phone
is unknown, a STOP or a form answered in another chat hands the chat to a person
(`_hand_to_person`).

**Marketing hooks (WA-19/20), both optional and wired in production.** Between 3's insert
and the menu step, a text that is exactly `STOP`/`BAJA`/`CANCELAR`
(`optins.is_stop_keyword`) revokes the sender's opt-in through `opt_outs` and the menu is
skipped for it. In 4, every delivery status is also offered to `campaign_receipts` by
`wamid` (with Meta's `pricing.category`): a campaign send has no `messages` row.

**What is stored as `text`.** The body of a `text` message, the reply title of an
`interactive` reply, the caption of a media message that has one; `None` otherwise.
**What is stored about media (0061).** `media_type` for every non-text message (the
WhatsApp type, `other` for one outside 0061's CHECKed list), plus `media_id`/`media_mime`
for image/audio/video/document/sticker (`message_media`). Only the id is kept here — the
bytes are downloaded lazily, on the first request, by `whatsapp.media.
CapturingMediaLocator` (Meta's id lives ~30 days; nothing downloads at webhook time, so
the intake never waits on Meta's media host). `raw_payload_r2_key` stays `None`: the raw
change is in `meta_webhook_deliveries`/`meta_webhook_events`.

**Reserved context keys.** A `Handoff` leaves its reason and structured summary under
`CTX_HANDOFF` in `context` (no new `messages` row is invented for it). When that handoff
carries a confirmed order (`summary["order_confirmed"] is True`), WA-15 also stores the
order a person prepares under `orders.CTX_ORDER_RECORD` (`_order`, keyed on the inbound
`wamid` that confirmed it) and clears the engine's working `order`/`order_confirmed`, so
a conversation resumed later starts a new order. Both keys start with `_` so they never
collide with the engine's own `order`/`collected`/…. The engine's unknown-input counter
is NOT in `context`: it is the `whatsapp_thread_state.attempts` column 0058 added
(`StoredThreadState.attempts`).
`CTX_ATTEMPTS` survives only as a read-once shim for rows a pre-0058 build of this
handler wrote; nothing writes it any more.

**The menu.** `menu_loader(phone_row_id)` is `menus.load_published_menu_for_phone` in
production (`tuple[MenuDefinition, UUID] | None` — the live definition and the
`whatsapp_menu_versions.id` recorded on the thread; `None` when the number has no
published menu or it is paused). A test may also return a `PublishedMenu` directly, e.g.
around `examples.BIANKI_DEMO_MENU` with no version row.

**Menu version change.** When the stored `menu_version_id` differs from the loaded one,
`node_id` is reset (the conversation re-enters the new menu at its start on the next
unrecognized input). With an order open (m-25396782) the step is kept when the new version
still asks the same thing there, or it is the payment step (`engine.keeps_step`):
`menu_version_loader` reads the version the customer was answering, only in that case.
Otherwise the order keeps its lines but not its «Confirmar», and the customer is told once
and shown the new menu's order summary, or handed to a person when it has none
(`engine.start_over`). An order too old to keep is dropped before any of this.

**Ordering, crashes and concurrency (m-25017846).** Each inbound message is ONE
transaction (`repo.transaction()`): thread upsert, the conversation's lock
(`repo.lock_thread`, the thread row `FOR NO KEY UPDATE`), the message insert, the state
read, the payment review, the state save and the outbox rows commit together or not at
all. A crash anywhere before the commit leaves nothing — not even the message — so the
webhook's retry is a first delivery and replies exactly once; a retry after the commit
finds the message (duplicate → skip) and writes nothing. A second message of the same
conversation, handled meanwhile by another worker, waits at the lock and then steps on
the state the first one saved. The ad attribution (`attribute_ad`) runs after the
commit: it reads the stored message through another connection and is idempotent on a
replay. The opt-out revoke (`optins.PostgresOptOutRepository`, its own
`webhook_worker_session`, i.e. a second connection) runs before the commit and is
idempotent too (`revoked_at IS NULL` guard). The loaders (`menu_loader`,
`menu_version_loader`, `catalog_loader`, `payment_loader`, `cart_product_loader`,
`closed_loader`) also run on a second connection while this transaction holds the
conversation's lock: they must stay READ-ONLY — a loader that wrote to `threads` (or to a
row this transaction holds) would wait on its own caller. The lock waits at most `LOCK_TIMEOUT_MS`
(`repository.PostgresWhatsAppInboxRepository`, `SET LOCAL lock_timeout`): a waiter that
times out fails into the webhook's normal retry instead of hanging the worker.

**A message is never lost to a failing automation (m-25017846).** While the change has
retries left, a failure anywhere in the message's transaction rolls it all back and the
change is retried (`webhooks.repository.MAX_ATTEMPTS`, backoff). On the LAST attempt
(`event.attempts >= MAX_ATTEMPTS` — `ClaimedEvent.attempts` counts this claim) a failure
does not drop the message: a second transaction stores it WITHOUT any automation and
hands the conversation to a person the way the menu's own handoff does —
`automation_paused_at` set and `_handoff` with reason `AUTOMATION_ERROR_REASON` — so it
is «Por responder» (`inbox/awaiting.py` 3a). Nothing is sent, no outbox row is written;
the error is logged as `whatsapp_automation_failed_handed_to_person`. A message already
stored (answered on an earlier attempt) is never re-handled, and a chat already with a
person keeps its handoff (`_store_for_a_person`).

**The payment step (m-24955648).** `payment_loader(phone_row_id)` gives the business's
active payment methods (`whatsapp.payments.load_payment_options_for_phone`, read as this
worker through the 0135 column grants) — lazily: only a step that reaches the payment
question or a held handoff reads them. A `SendPaymentCard` becomes ONE `automation`
outbox row: an image body WITHOUT a media id plus an `attachment`
(`{"kind": "payment_method", "method_id", "object_key": the QR, "content_type",
"filename", "media_id": None}`) that the sender uploads once and records before sending
(`outbox.OutboxSender`, the chat attachments' `record_media_id` path); a method without a
QR is a text row. When the confirmed order is handed over, the engine's choice becomes
the payment record `_payment` (`whatsapp.payment_status`) and the engine's working keys
go. A later text or media message of the thread (not a tap, not a menu keyword) moves
«Esperando el pago» to «Pago por revisar» (`repository.mark_payment_review`, guarded);
the automation never answers it. The handler's own state save never rewrites `_payment`
(`save_thread_state(preserve_payment=True)` keeps the stored one in the same statement)
unless this very handoff wrote a NEW record, so a review or an owner's «received»
written meanwhile is never undone.

**The catalog cart (m-25018684).** A `type = "order"` message (the customer sent the
cart of the business's WhatsApp catalog) is never menu input: no reply, no menu, ZERO
outbox rows. Its message row is stored as every other (`media_type = 'order'`, in
0061's list); then the cart becomes the thread's current order
(`orders.record_cart_order`, keyed on its `wamid`), its retailer ids looked up among
the receiving brand's Galería products by `cart_product_loader(phone_row_id, ids)`
(`whatsapp.catalog.load_cart_products_for_phone` in production, one query). The thread
is handed to a person exactly as a confirmed menu order is: `_handoff` (reason
`CART_HANDOFF_REASON`), automation paused, the engine's working order and payment keys
cleared. A cart with no readable line still goes to a person (no order is recorded;
`_handoff.summary.order_recorded` is false). The message insert and the state save were
two transactions before m-25017846 (one now), and a cart stored by such a run may still
be replayed, so a replayed cart (the message row already stored) is a REPAIR only
when `orders.cart_needs_repair` holds — at least one readable line, its `wamid` in
neither `_order` nor `_orders_previous`, and its timestamp after the current order's
`confirmed_at` (or no current order): then the first run died before its save (a
crash, a failing product lookup) and never paused the thread, so the replay records the
order and hands over exactly as a first delivery. Any other replay does nothing: it
never touches `_handoff` and never pauses again a thread a person resumed; a cart with
no readable line is never repaired, and a cart already out of the archive can never
come back as the current order.

**Replacing an order (m-25018684).** When a confirmation from another message (menu or
cart) replaces the current order, `orders` archives the previous record under
`_orders_previous`, and the save runs with `archive_payment=True` (a cart always uses it
when it writes an order): the current `_payment`
is only what this step wrote (a menu payment choice, or nothing — a cart never inherits
the previous order's payment), and the stored one is snapshotted into the archive entry
in the same statement when it was that order's. A proof the customer sends afterwards
for the OLD order finds no «Esperando el pago» to move, so it lands as a plain message a
person reads (the archive keeps that order's payment as it stood).

**A completed Flow (m-25362555).** `interactive.type = "nfm_reply"` is never menu input: no
menu step. Its `response_json` (a string) is parsed defensively; the
order is recorded only when the `flow_token` inside verifies (`flow_token.verify_flow_token`)
AND names the tenant resolved from `phone_number_id` and the thread of the sender
(`orders.record_flow_order`, keyed on the `wamid`; the thread is handed to a person exactly
as a cart does, reason `FLOW_HANDOFF_REASON`). The response is read with the spec of the
Flow the token names (`flow_spec_loader`, production `flows.load_flow_spec`, m-25379646),
never the latest one. A trusted response that is not an order (no product, a stored spec
broken) records none, shows its answers as text and goes to a person all the same.
Anything else — a foreign or tampered token, malformed JSON — stores the message and
nothing more. The message text is the readable order (`orders.flow_order_text`), never
the raw JSON.

**Paying a form order (m-25389303).** When the order was recorded and the business has
active payment methods, one `automation` row asks how to pay (the chat stays paused and
«Por responder»; no menu is needed), and `_payment_pending` names the order. The button
ids carry a hash of that order's `wamid`, so an old question never answers a newer order.
A tap on one is handled before the pause and the menu, and sends at most one row: the
method's card (with the total only while `order_payable` says Galería still sells the
order as shown; a method paid before delivery gets no card otherwise, just a note that a
person will confirm the total) or, for «Otra forma», a note. `_payment` is written by one
guarded statement (`record_tap_payment`), so a person's record written meanwhile wins.
Every reply to a valid tap promises a person, so the same statement pauses a chat the
owner had resumed (with `_handoff`), never changing one already paused. A
stale tap, a method turned off or anything typed instead is only stored.

**Payment data with no order (m-25389784).** In a menu whose «Formas de pago» answer has
`offers_payment_data`, a tap on a method there (`ipay:<method id>`) makes the engine emit
`SendPaymentCard` with no total: one row, no `_payment`, same step and cart. It leaves the
engine's `payment_info` mark in the context, so the next photo, PDF, video or voice note —
or a typed «ya pagué» or reference (`phrases.says_paid`) — hands the chat to a person
(`_handoff` reason `payment_proof`) instead of «No entendí». The mark holds the last card's
time and counts for `WINDOW` from it; giving a paused chat back to the menu drops it
(`chats._RESUME`, `_RESUME_AT`), whoever or whatever paused it.

**The order form step (m-25362556).** A menu's `flow` node makes the engine emit `SendFlow`;
it becomes ONE `automation` outbox row, an interactive `flow` message naming the number's
sendable Flow (`flow_loader`, production `flows.load_order_flow_for_phone`, read lazily,
only when a step sends the form or our own form-or-list question) with a `flow_token` signed
for this tenant, that Flow and
this thread — exactly what the completion branch above verifies. With no sendable Flow
(deprecated or blocked since the menu was published) or no signing secret, the customer is
told `FLOW_UNAVAILABLE_MESSAGE` and the chat goes to a person (`CTX_HANDOFF`, reason
`FLOW_UNAVAILABLE_REASON`, automation paused) — never a silent step.

**«Probar en mi teléfono» (m-25379649).** A text that is exactly the editor's test request
with a live code of THIS number (`flow_trial.requested_code`, `repo.claim_flow_test`) is
never menu input: the chat that sent it gets the form being tested, a DRAFT one in
`mode: draft`, as ONE `automation` row. Any other code (expired, used, unknown) is not menu
input either: the chat is told to ask for a new one (`TEST_EXPIRED`). Nothing else in this
module can send a DRAFT Flow. The form's token is a TEST token, so its
answer records no order and pauses nothing: the tester is only told it arrived.

**While the business is closed (m-25460500).** With the owner's notice on
(`whatsapp.closed_hours`, `closed_loader`, read once per change on its own connection), a
message written while closed AND handled while still closed gets the notice first, then
whatever it would have got: the menu, a form's payment question, nothing in a paused chat.
`repo.enqueue_closed_notice` queues it at most once per chat and closed period, in the
message's transaction, and not when a person of the team already wrote in that period. A
form test, an opt-out, a replay, a reaction and a system event never get it. A failure
reading the hours or queueing it is logged and costs only the notice.
With «no orders while closed» the engine starts, fills and confirms no order (`step(closed=…)`)
and the closed time does not count towards the expiry of a cart not confirmed yet
(`ClosedRules.orders_paused`). An order confirmed before closing can still be finished, within
the usual `CART_IDLE_TTL`: that chat gets `finish_order` in place of the owner's notice, under
the same mark. A catalog cart or a form that arrives anyway is
recorded and handed to a person as always, the customer is told it is not confirmed yet (or,
when nothing in it could be read, only that a person will answer), and the form's payment
question is not asked.

No `mark_read` here: the sender (WA-08) marks the inbound read when it answers.

Logging discipline is `wa_shapes.WAChangeSummary`'s: ids, types and enumerations only —
never a message body, never a contact name.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import Any, Final, Protocol
from uuid import UUID

from pydantic import ValidationError
from qualify_shared.social.wa_shapes import (
    FIELD_MESSAGES,
    OBJECT_WHATSAPP_BUSINESS_ACCOUNT,
    SHAPE_VERSION,
    WAMessage,
    WAMessagesValue,
    WAStatus,
    is_business_user_id,
)

from qualify_api.webhooks.processor import Handler, Outcome, handler_key
from qualify_api.webhooks.repository import (
    MAX_ATTEMPTS,
    STATUS_DEAD,
    STATUS_ORPHAN,
    STATUS_PROCESSED,
    ClaimedEvent,
)
from qualify_api.whatsapp.client import (
    ButtonSpec,
    ListRow,
    ListSection,
    build_buttons_body,
    build_flow_body,
    build_list_body,
    build_media_body,
    build_text_body,
)
from qualify_api.whatsapp.closed_hours import (
    ClosedRules,
    ClosedRulesLoader,
    Closure,
    no_closed_rules,
)
from qualify_api.whatsapp.closed_texts import ClosedNow, fill_opening
from qualify_api.whatsapp.flow_builder import (
    MAX_ORDER_LINES,
    FlowSpecError,
    FormSpec,
    parse_spec,
)
from qualify_api.whatsapp.flow_token import (
    FlowTokenClaims,
    FlowTokenUnavailable,
    sign_flow_token,
    verify_flow_token,
)
from qualify_api.whatsapp.flow_trial import (
    TEST_EXPIRED,
    TEST_RECEIVED,
    build_test_message,
    requested_code,
)
from qualify_api.whatsapp.flows import OrderFlowRef
from qualify_api.whatsapp.menus.engine import (
    CTX_LAST_ADDED,
    CTX_MENU_CHANGED,
    CTX_ORDER,
    CTX_ORDER_CONFIRMED,
    CTX_ORDER_NOTE,
    CTX_ORDER_NOTICE,
    CTX_ORDER_TOUCHED_AT,
    CTX_PAYMENT,
    CTX_PAYMENT_HANDOFF,
    CTX_PAYMENT_INFO,
    ENGINE_VERSION,
    PAYMENT_CHOICE_METHOD,
    PAYMENT_CHOICE_OTHER,
    PAYMENT_ON_DELIVERY_CLOSING,
    PROOF_MEDIA_TYPES,
    CatalogItem,
    Handoff,
    OutboundAction,
    PaymentOption,
    SendButtons,
    SendFlow,
    SendList,
    SendPaymentCard,
    SendText,
    SetContext,
    ThreadMenuState,
    expire_stale_order,
    inbound_from_message,
    is_menu_entry,
    keeps_step,
    payment_card,
    payment_question,
    start_over,
    step,
    touch_order,
)
from qualify_api.whatsapp.menus.order_form_upgrade import CHOICE_BODY, FORM_BODY
from qualify_api.whatsapp.menus.schema import MenuDefinition
from qualify_api.whatsapp.models import DELIVERY_STATUSES, MEDIA_TYPE_OTHER, MEDIA_TYPES
from qualify_api.whatsapp.optins import (
    REVOKE_REASON_STOP,
    OptOutRepository,
    is_stop_keyword,
    phone_from_wa_id,
)
from qualify_api.whatsapp.orders import (
    CART_ENGINE_VERSION,
    CTX_ORDER_RECORD,
    FLOW_ENGINE_VERSION,
    SOURCE_CART,
    SOURCE_FLOW,
    CartProduct,
    FlowOrder,
    OrderSummary,
    add_unfinished_cart,
    cart_needs_repair,
    cart_product_ids,
    flow_order_from_response,
    flow_order_text,
    flow_raw_text,
    order_total_label,
    order_totals,
    parse_flow_response,
    payment_belongs_to,
    read_order,
    record_cart_order,
    record_confirmed_order,
    record_flow_order,
    recorded_order_message_ids,
    unfinished_cart_text,
    with_sent_address,
)
from qualify_api.whatsapp.payment_status import (
    CTX_PAYMENT_RECORD,
    STATUS_AWAITING,
    payment_record,
)
from qualify_api.whatsapp.repository import (
    OUTBOX_KIND_AUTOMATION,
    StoredThreadState,
    ThreadUpsert,
    WhatsAppInboxRepository,
)
from qualify_api.whatsapp.resolve import PhoneResolution, PhoneResolutionOutcome
from qualify_api.whatsapp.window import WINDOW

logger = logging.getLogger("qualify_api.whatsapp.handler")

WHATSAPP_MESSAGES_HANDLER_KEY: Final = handler_key(OBJECT_WHATSAPP_BUSINESS_ACCOUNT, FIELD_MESSAGES)

# Reserved key inside `whatsapp_thread_state.context` (see the module docstring).
CTX_HANDOFF: Final = "_handoff"
# Pre-0058 shim: where this handler kept `attempts` before the column existed. Read once
# when the column is still 0, dropped on the next save, never written.
CTX_ATTEMPTS: Final = "_attempts"

#: m-25018684: the inbound type of a catalog cart, and the `_handoff` reason it leaves.
ORDER_MESSAGE_TYPE: Final = "order"
CART_HANDOFF_REASON: Final = "catalog_cart"
#: m-25362555: the inbound `interactive.type` of a completed Flow, and the `_handoff` reason.
FLOW_REPLY_TYPE: Final = "nfm_reply"
FLOW_HANDOFF_REASON: Final = "flow_order"
#: m-25389303: the thread-context key of the open «how do you want to pay?» question, the
#: prefix of its button ids, and what the customer reads.
CTX_PAYMENT_PENDING: Final = "_payment_pending"
FLOW_PAY_PREFIX: Final = "fpay:"
FLOW_PAYMENT_QUESTION: Final = "Recibimos tu pedido. ¿Cómo quieres pagar?"
FLOW_PAYMENT_TOTAL_QUESTION: Final = "Recibimos tu pedido. Total: {total}. ¿Cómo quieres pagar?"
FLOW_ON_DELIVERY_CONFIRM_CLOSING: Final = (
    "Pagas al recibir tu pedido. Una persona del equipo te confirma el total."
)
FLOW_PAYMENT_CONFIRM_MESSAGE: Final = (
    "Listo, anotamos que quieres pagar con {name}. Una persona del equipo te confirma el "
    "total y te manda los datos para pagar."
)
FLOW_PAYMENT_OTHER_MESSAGE: Final = "Listo. Una persona del equipo te escribe para acordar el pago."
#: m-25362556: the menu reached its order form and no Flow can be sent.
FLOW_UNAVAILABLE_REASON: Final = "flow_unavailable"
FLOW_UNAVAILABLE_MESSAGE: Final = (
    "Te paso con una persona del equipo para tomar tu pedido. Te responde lo antes posible."
)
FLOW_UNAVAILABLE_CLOSED_MESSAGE: Final = (
    "Ahora estamos cerrados. Abrimos {apertura}. Una persona del equipo toma tu pedido cuando "
    "abramos."
)
#: m-25460500: inbound types nobody wrote as a message, so they get no closed notice.
_NO_NOTICE_TYPES: Final = frozenset({"reaction", "system"})
#: Sent instead of the menu upgrade's own texts (`menus.order_form_upgrade`, saved inside the
#: menu) while the number's form is live: those say the form takes one product.
LIVE_FORM_BODY: Final = (
    "Elige tus productos en este formulario y mira el total antes de enviar tu pedido. "
    "Una persona del equipo te lo confirma."
)
LIVE_CHOICE_BODY: Final = (
    "¿Cómo quieres hacer tu pedido? En el formulario puedes pedir hasta "
    f"{MAX_ORDER_LINES} productos distintos."
)
#: The engine's working-cart keys a catalog cart closes (it supersedes the menu's cart).
_CART_KEYS: Final = (
    CTX_ORDER,
    CTX_ORDER_CONFIRMED,
    CTX_ORDER_NOTICE,
    CTX_ORDER_TOUCHED_AT,
    CTX_PAYMENT,
    CTX_PAYMENT_HANDOFF,
    CTX_PAYMENT_INFO,
    CTX_MENU_CHANGED,
)
#: m-25017846: the `_handoff` reason when the automation failed on the change's last
#: attempt and the message was stored without it (see the module docs).
AUTOMATION_ERROR_REASON: Final = "automation_error"
#: The log event an alert can match on.
AUTOMATION_FAILED_EVENT: Final = "whatsapp_automation_failed_handed_to_person"


@dataclass(frozen=True)
class PublishedMenu:
    """What `menu_loader` returns for a number that has a published menu: the validated
    definition and the `whatsapp_menu_versions.id` it came from (`None` only for a menu
    that lives nowhere, e.g. `examples.BIANKI_DEMO_MENU` in a test)."""

    definition: MenuDefinition
    version_id: UUID | None = None

    @classmethod
    def coerce(
        cls, loaded: tuple[MenuDefinition, UUID] | PublishedMenu | None
    ) -> PublishedMenu | None:
        """Accept what `menus.load_published_menu_for_phone` returns, or an instance."""
        if loaded is None or isinstance(loaded, PublishedMenu):
            return loaded
        definition, version_id = loaded
        return cls(definition=definition, version_id=version_id)


PhoneResolver = Callable[[str], PhoneResolution]
# By `phone_row_id`; the production implementation is `menus.load_published_menu_for_phone`.
MenuLoader = Callable[[UUID], "tuple[MenuDefinition, UUID] | PublishedMenu | None"]
# By `whatsapp_menu_versions.id`; production: `menus.load_menu_version`.
MenuVersionLoader = Callable[[UUID], MenuDefinition | None]
CatalogLoader = Callable[[UUID], Sequence[CatalogItem]]  # by `phone_row_id`
PaymentLoader = Callable[[UUID], Sequence[PaymentOption]]  # by `phone_row_id`
# By `phone_row_id`; production: `flows.load_order_flow_for_phone` (m-25362556).
FlowLoader = Callable[[UUID], OrderFlowRef | None]
# By `tenant_id`, `phone_row_id` and the order; production: `catalog.load_order_payable`.
OrderPayable = Callable[[UUID, UUID, OrderSummary], bool]
# By token `tenant_id` and `flow_id` → that Flow's stored `(spec, spec_hash)`, `None` when
# there is no such row; production: `flows.load_flow_spec` (m-25379646).
FlowSpecLoader = Callable[[UUID, UUID], "tuple[Any, str | None] | None"]
# By `phone_row_id` and product ids → products keyed by canonical UUID text.
CartProductLoader = Callable[[UUID, Collection[UUID]], Mapping[str, CartProduct]]
Clock = Callable[[], datetime]


class CampaignReceiptSink(Protocol):
    """WA-20: `campaigns.PostgresCampaignReceiptRepository` in production."""

    def apply_receipt(
        self,
        *,
        tenant_id: UUID,
        wamid: str,
        status: str,
        error_code: str | None,
        price_category: str | None,
    ) -> bool: ...


def no_menu(phone_row_id: UUID) -> tuple[MenuDefinition, UUID] | PublishedMenu | None:
    """The offline default: no number has a menu (production passes
    `menus.load_published_menu_for_phone`)."""
    return None


def no_menu_version(version_id: UUID) -> MenuDefinition | None:
    """The offline default: no older version can be read (production passes
    `menus.load_menu_version`)."""
    return None


def no_catalog(phone_row_id: UUID) -> Sequence[CatalogItem]:
    """The offline default: an empty catalog (production passes
    `whatsapp.catalog.load_catalog_for_phone`, WA-15)."""
    return ()


def no_cart_products(
    phone_row_id: UUID, product_ids: Collection[UUID]
) -> Mapping[str, CartProduct]:
    """The offline default: no cart line links to a Galería product (production passes
    `whatsapp.catalog.load_cart_products_for_phone`, m-25018684)."""
    return {}


def no_flow(phone_row_id: UUID) -> OrderFlowRef | None:
    """The offline default: no number has an order Flow (production passes
    `whatsapp.flows.load_order_flow_for_phone`, m-25362556)."""
    return None


def no_flow_spec(tenant_id: UUID, flow_id: UUID) -> tuple[Any, str | None] | None:
    """The offline default: every Flow is read with the default spec (production passes
    `whatsapp.flows.load_flow_spec`)."""
    return None


def never_payable(tenant_id: UUID, phone_row_id: UUID, order: OrderSummary) -> bool:
    """The offline default: no order's total is confirmed (production passes
    `whatsapp.catalog.load_order_payable`, m-25389303)."""
    return False


def no_payments(phone_row_id: UUID) -> Sequence[PaymentOption]:
    """The offline default: no payment methods, so no payment step (production passes
    `whatsapp.payments.load_payment_options_for_phone`, m-24955648)."""
    return ()


class _LazyOptions(Sequence[PaymentOption]):
    """The business's payment methods, read on first use: most steps never reach the
    payment question, so most inbound messages cost no extra query."""

    def __init__(self, load: Callable[[], Sequence[PaymentOption]]) -> None:
        self._load = load
        self._items: tuple[PaymentOption, ...] | None = None

    def _all(self) -> tuple[PaymentOption, ...]:
        if self._items is None:
            self._items = tuple(self._load())
        return self._items

    def __len__(self) -> int:
        return len(self._all())

    def __getitem__(self, index):  # type: ignore[no-untyped-def,override]
        return self._all()[index]

    def __iter__(self):  # type: ignore[no-untyped-def]
        return iter(self._all())

    def __bool__(self) -> bool:
        return bool(self._all())


def _utcnow() -> datetime:
    return datetime.now(UTC)


# --- engine state <-> stored row ----------------------------------------------------------


def menu_state_from_stored(stored: StoredThreadState | None) -> ThreadMenuState:
    """The engine's view of a stored row. `attempts` is the 0058 column; a row written
    by the pre-0058 shim (counter under `CTX_ATTEMPTS`, column still 0) is read once.
    The reserved keys stay in `context` — the engine ignores keys it does not own."""
    if stored is None:
        return ThreadMenuState()
    attempts = stored.attempts
    if attempts == 0:
        legacy = stored.context.get(CTX_ATTEMPTS, 0)
        attempts = legacy if isinstance(legacy, int) and legacy > 0 else 0
    return ThreadMenuState(
        node_id=stored.node_id,
        context=dict(stored.context),
        paused=stored.paused_at is not None,
        attempts=attempts,
    )


def _card_is_recent(sent_at: Any, now: datetime) -> bool:
    """`CTX_PAYMENT_INFO` holds when the last card with a method's data was sent."""
    try:
        return now - datetime.fromisoformat(sent_at) < WINDOW
    except (TypeError, ValueError):  # not a time: never a reason to hand the chat over
        return False


def stored_context(state: ThreadMenuState) -> dict[str, Any]:
    """`state.context` as it is persisted: the pre-0058 shim key is dropped (the counter
    lives in `StoredThreadState.attempts` now)."""
    context = dict(state.context)
    context.pop(CTX_ATTEMPTS, None)
    return context


# --- projections -----------------------------------------------------------------------


def message_text(message: WAMessage) -> str | None:
    """What goes in `messages.text`: the body of a text, the title of an interactive reply,
    the caption of a media message that has one; `None` for everything else (the type is
    in `media_type` — `message_media`)."""
    if message.type == "text" and message.text is not None:
        return message.text.body
    if message.type == "interactive" and message.interactive is not None:
        reply = message.interactive.reply
        if reply is not None:
            return reply.title
        data = _flow_reply_data(message)
        if data is not None:
            # No spec in hand here (the last attempt loads nothing): every answer as
            # it came, never a guess with another form.
            return flow_raw_text(data)
    media = message.media
    if media is not None and media.caption:
        return media.caption
    return None


def _flow_reply_data(message: WAMessage) -> dict[str, Any] | None:
    """The parsed `response_json` of a completed Flow, `None` for any other message."""
    interactive = message.interactive
    if interactive is None or interactive.type != FLOW_REPLY_TYPE or interactive.nfm_reply is None:
        return None
    return parse_flow_response(interactive.nfm_reply.response_json)


def _flow_reply_text(
    order: FlowOrder | None, data: Mapping[str, Any], spec: FormSpec | None
) -> str | None:
    return flow_order_text(order) if order is not None else flow_raw_text(data, spec)


@dataclass(frozen=True)
class FlowReply:
    """A completed Flow, read with the spec of the Flow its token names."""

    text: str | None
    order: FlowOrder | None = None
    #: Set only when the token verifies AND names this tenant.
    claims: FlowTokenClaims | None = None


def read_flow_reply(
    data: Mapping[str, Any], *, tenant_id: UUID, spec_loader: FlowSpecLoader
) -> FlowReply:
    claims = verify_flow_token(data.get("flow_token"))
    if claims is not None and claims.tenant_id != tenant_id:
        claims = None
    stored = spec_loader(claims.tenant_id, claims.flow_id) if claims is not None else None
    spec: FormSpec | None = None
    broken = False
    if stored is not None and stored[0] is not None:
        try:
            spec = parse_spec(stored[0], limits=False)
        except FlowSpecError as exc:
            # A spec we cannot read: never guess with another one; a person reads it.
            logger.error(
                "whatsapp webhook: tenant=%s flow=%s stored spec invalid code=%s",
                tenant_id,
                claims.flow_id,
                exc.code,
            )
            broken = True
    order = None if broken else flow_order_from_response(data, spec)
    if order is not None and spec is not None and stored is not None and stored[1]:
        order = replace(order, spec_hash=stored[1])  # as stored with the Flow
    shown = order
    if order is not None and stored is None:  # unknown Flow: the text only, never the order
        shown = with_sent_address(order, data)
    return FlowReply(_flow_reply_text(shown, data, spec), order, claims)


@dataclass(frozen=True)
class InboundMedia:
    """What 0061 persists about a message's type and media. All `None` for a text."""

    media_type: str | None = None
    media_id: str | None = None
    media_mime: str | None = None


def message_media(message: WAMessage) -> InboundMedia:
    """`messages.media_type` / `media_id` / `media_mime` for one inbound message.

    `media_type` is set for EVERY non-text message — a type outside 0061's CHECKed list
    (`reaction`, `system`, `unsupported`, whatever Meta adds next) becomes `other`, never
    an INSERT failure that Meta would retry for 7 days. `media_id`/`media_mime` only for
    the five downloadable types, and only when Meta sent the object."""
    if message.type == "text":
        return InboundMedia()
    media_type = message.type if message.type in MEDIA_TYPES else MEDIA_TYPE_OTHER
    media = message.media
    if media is None:
        return InboundMedia(media_type=media_type)
    return InboundMedia(media_type=media_type, media_id=media.id, media_mime=media.mime_type)


def epoch_to_datetime(timestamp: str) -> datetime | None:
    """Meta's `timestamp` is a string of epoch seconds; anything else yields `None`
    rather than failing the whole change."""
    try:
        return datetime.fromtimestamp(int(timestamp), UTC)
    except (TypeError, ValueError, OverflowError, OSError):
        return None


def outbox_payload(action: OutboundAction, *, to: str) -> dict[str, Any] | None:
    """The `POST /messages` body for a send action; `None` for the non-send ones
    (`Handoff`, `SetContext`). Raises `ValueError` if the body breaks a Cloud API limit —
    a published menu cannot (the schema validates them), so that is a bug worth a retry
    trail, not a silent skip."""
    if isinstance(action, SendText):
        return build_text_body(to, action.body, False)
    if isinstance(action, SendButtons):
        return build_buttons_body(
            to,
            action.body,
            [ButtonSpec(b.id, b.title) for b in action.buttons],
            action.header,
            action.footer,
        )
    if isinstance(action, SendPaymentCard):
        return payment_card_outbox(action, to=to)[0]
    if isinstance(action, SendList):
        return build_list_body(
            to,
            action.body,
            action.button_label,
            [
                ListSection(
                    rows=[ListRow(r.id, r.title, r.description) for r in s.rows], title=s.title
                )
                for s in action.sections
            ],
            action.header,
            action.footer,
        )
    return None


def _image_type(key: str) -> tuple[str, str]:
    return ("image/png", "qr.png") if key.lower().endswith(".png") else ("image/jpeg", "qr.jpg")


def payment_card_outbox(
    action: SendPaymentCard, *, to: str
) -> tuple[dict[str, Any], dict[str, Any] | None]:
    """The card as an outbox row: an image body without a media id plus the attachment
    the sender uploads (0123), or a text body when the method has no QR."""
    if not action.qr_media_key:
        return build_text_body(to, action.caption, False), None
    body = build_media_body(
        to, "image", media_id="pending-upload", link=None, caption=action.caption, filename=None
    )
    del body["image"]["id"]  # the sender fills it after `upload_media` (outbox.py)
    content_type, filename = _image_type(action.qr_media_key)
    return body, {
        "kind": "payment_method",
        "method_id": action.method_id,
        "brand_id": action.brand_id,
        "object_key": action.qr_media_key,
        "content_type": content_type,
        "filename": filename,
        "media_id": None,
        "pipeline": "wa-payment-card-1",
    }


def flow_payment_prefix(order_message_id: str) -> str:
    """The id prefix of one order's payment question (short: a list row id holds 200)."""
    return f"{FLOW_PAY_PREFIX}{hashlib.sha256(order_message_id.encode()).hexdigest()[:16]}:"


# --- the handler -----------------------------------------------------------------------


def _awaited_payment(stored: StoredThreadState | None, message: WAMessage) -> OrderSummary | None:
    """The current order when this tap answers its form's payment question, still unanswered
    (m-25389303)."""
    reply = message.interactive.reply if message.interactive is not None else None
    context = stored.context if stored is not None else {}
    order = read_order(context)
    pending = context.get(CTX_PAYMENT_PENDING)
    if (
        reply is None
        or order is None
        or order.source_message_id is None
        or not isinstance(pending, Mapping)
        or pending.get("source_message_id") != order.source_message_id
        or not reply.id.startswith(flow_payment_prefix(order.source_message_id))
        or payment_belongs_to(context.get(CTX_PAYMENT_RECORD), context[CTX_ORDER_RECORD])
    ):
        return None
    return order


class _ChangeContext:
    """Per-change scratch: the resolution plus the menu and catalog, loaded at most once."""

    def __init__(
        self,
        *,
        resolution: PhoneResolution,
        menu_loader: MenuLoader,
        catalog_loader: CatalogLoader,
        payment_loader: PaymentLoader = no_payments,
        flow_loader: FlowLoader = no_flow,
        order_payable: OrderPayable = never_payable,
        closed_loader: ClosedRulesLoader = no_closed_rules,
    ) -> None:
        assert resolution.tenant_id is not None
        assert resolution.connection_id is not None
        assert resolution.phone_row_id is not None
        self.tenant_id: UUID = resolution.tenant_id
        self.connection_id: UUID = resolution.connection_id
        self.phone_row_id: UUID = resolution.phone_row_id
        self._menu_loader = menu_loader
        self._catalog_loader = catalog_loader
        self._menu: PublishedMenu | None = None
        self._menu_loaded = False
        self._catalog: Sequence[CatalogItem] | None = None
        self._payments = _LazyOptions(lambda: payment_loader(self.phone_row_id))
        self._flow_loader = flow_loader
        self._order_payable = order_payable
        self._closed_loader = closed_loader
        self._closed_rules: ClosedRules | None = None
        self._closed_loaded = False

    def closure(self, *, sent_at: datetime | None, now: datetime) -> Closure | None:
        """The closed period a message falls in, or None. Never raises: without the hours the
        message is answered as when open."""
        return self._from_closed_rules(lambda rules: rules.closure(sent_at=sent_at, now=now))

    def orders_paused(self, *, now: datetime) -> tuple[datetime, datetime] | None:
        """What `expire_stale_order` does not count as idle time. Never raises either."""
        return self._from_closed_rules(lambda rules: rules.orders_paused(now))

    def _from_closed_rules[T](self, read: Callable[[ClosedRules], T | None]) -> T | None:
        try:
            if not self._closed_loaded:
                self._closed_loaded = True  # a failing read is not repeated for each message
                self._closed_rules = self._closed_loader(self.phone_row_id)
            return None if self._closed_rules is None else read(self._closed_rules)
        except Exception as exc:
            logger.error(
                "whatsapp webhook: tenant=%s closed hours skipped error=%s",
                self.tenant_id,
                type(exc).__name__,
            )
            return None

    def order_payable(self, order: OrderSummary) -> bool:
        return self._order_payable(self.tenant_id, self.phone_row_id, order)

    def order_flow(self) -> OrderFlowRef | None:
        return self._flow_loader(self.phone_row_id)

    def menu(self) -> PublishedMenu | None:
        if not self._menu_loaded:
            self._menu = PublishedMenu.coerce(self._menu_loader(self.phone_row_id))
            self._menu_loaded = True
        return self._menu

    def catalog(self) -> Sequence[CatalogItem]:
        if self._catalog is None:
            self._catalog = tuple(self._catalog_loader(self.phone_row_id))
        return self._catalog

    def payment_methods(self) -> Sequence[PaymentOption]:
        return self._payments


def whatsapp_messages_handler(
    *,
    resolve: PhoneResolver,
    repo: WhatsAppInboxRepository,
    menu_loader: MenuLoader = no_menu,
    menu_version_loader: MenuVersionLoader = no_menu_version,
    catalog_loader: CatalogLoader = no_catalog,
    payment_loader: PaymentLoader = no_payments,
    cart_product_loader: CartProductLoader = no_cart_products,
    flow_loader: FlowLoader = no_flow,
    flow_spec_loader: FlowSpecLoader = no_flow_spec,
    order_payable: OrderPayable = never_payable,
    closed_loader: ClosedRulesLoader = no_closed_rules,
    clock: Clock = _utcnow,
    attribute_ad: Callable[..., bool] | None = None,
    opt_outs: OptOutRepository | None = None,
    campaign_receipts: CampaignReceiptSink | None = None,
) -> Handler:
    """Build the handler. Everything that touches the database runs in a worker thread
    (`asyncio.to_thread`), as `mentions_handler` does for its sync reads.

    `opt_outs` (WA-19): when given, an inbound text that `optins.is_stop_keyword` matches
    revokes that phone's opt-in and the menu is NOT stepped for it (an opt-out is not a
    menu input). `campaign_receipts` (WA-20): when given, every delivery status is also
    offered to it, keyed by `wamid` — campaign sends have no `messages` row, so
    `apply_status` alone never sees them. Both default to off (production wires both)."""

    def _state_to_answer(
        ctx: _ChangeContext,
        stored: StoredThreadState | None,
        menu: PublishedMenu,
        *,
        now: datetime,
    ) -> ThreadMenuState:
        """The state the menu reads this message with. Bianki, 2026-11-30: a cart left
        unfinished for `CART_IDLE_TTL` is dropped, and what is left is re-read from the live
        catalog (`live_catalog`) by the step."""
        state = expire_stale_order(
            menu_state_from_stored(stored),
            now=now,
            last_activity=stored.updated_at if stored is not None else None,
            paused=ctx.orders_paused(now=now),
        )
        if stored is not None and stored.menu_version_id != menu.version_id:
            answering = stored.menu_version_id
            if not keeps_step(
                menu.definition,
                state,
                lambda: menu_version_loader(answering) if answering is not None else None,
            ):
                state = start_over(state)
        return state

    def _finishing_order(
        ctx: _ChangeContext, stored: StoredThreadState | None, message: WAMessage
    ) -> bool:
        """m-25460500: the menu goes on with an order confirmed before closing, or this tap
        answers the payment question of a form sent before closing."""
        if stored is None:
            return False
        if _awaited_payment(stored, message) is not None:
            return True
        menu = ctx.menu() if stored.paused_at is None else None
        if menu is None:
            return False
        state = _state_to_answer(ctx, stored, menu, now=clock())
        return bool(state.context.get(CTX_ORDER_CONFIRMED))

    def _automate(
        tx: WhatsAppInboxRepository,
        ctx: _ChangeContext,
        *,
        thread_id: UUID,
        message: WAMessage,
        first: bool,
        closure: Closure | None = None,
        noticed: bool = False,
    ) -> None:
        """One menu step, every write on `tx` — the message's own transaction, with the
        conversation locked (m-25017846). `noticed`: the closed notice goes out before it."""
        closed = closure.now if closure is not None else None
        if closure is not None and noticed and closure.says_no_orders:
            closed = replace(closure.now, refusal_said=True)
        stored = tx.get_thread_state(thread_id)
        if stored is not None:
            record = stored.context.get(CTX_PAYMENT_RECORD)
            if (
                isinstance(record, dict)
                and record.get("status") == STATUS_AWAITING
                and _may_be_a_payment_proof(ctx, message, first=first)
            ):
                # m-24955648: what the customer writes or sends after the card (a
                # receipt, a reference, a question) is for a person: «Pago por revisar».
                # A tap or a menu keyword is not (the review would have nothing in it).
                at = clock()
                moved = tx.mark_payment_review(
                    tenant_id=ctx.tenant_id, thread_id=thread_id, message_id=message.id, at=at
                )
                if moved:  # the engine below steps on what is now stored
                    stored.context[CTX_PAYMENT_RECORD] = {
                        **record,
                        "status": "review",
                        "review_message_id": message.id,
                        "review_at": at.isoformat(),
                    }
        reply = message.interactive.reply if message.interactive is not None else None
        tapped = reply is not None and reply.id.startswith(FLOW_PAY_PREFIX)
        if tapped:
            # m-25389303: the form order's payment answer — before the pause and the menu.
            _payment_tap(
                tx, ctx, thread_id=thread_id, message=message, stored=stored, closed=closed
            )
        if tapped or (stored is not None and stored.paused_at is not None):
            # A person has the chat; the customer still writes: the cart stays alive.
            tx.touch_order_activity(tenant_id=ctx.tenant_id, thread_id=thread_id, at=clock())
            return
        menu = ctx.menu()
        if menu is None:
            return
        stepped_at = clock()
        state = _state_to_answer(ctx, stored, menu, now=stepped_at)
        if CTX_PAYMENT_INFO in state.context and not _card_is_recent(
            state.context[CTX_PAYMENT_INFO], stepped_at
        ):
            # m-25389784: a photo sent a day after the payment data is not its receipt.
            state = replace(
                state, context={k: v for k, v in state.context.items() if k != CTX_PAYMENT_INFO}
            )
        inbound = inbound_from_message(message, first_message=first)
        result = step(
            menu.definition,
            state,
            inbound,
            catalog=ctx.catalog(),
            payment_methods=ctx.payment_methods(),
            live_catalog=True,
            closed=closed,
        )

        context = stored_context(result.state)
        if context.get(CTX_PAYMENT_INFO) is True:  # a card goes out in this step
            context[CTX_PAYMENT_INFO] = stepped_at.isoformat()
        new_payment_record = False
        archived = False
        flow_unavailable = False
        payloads: list[tuple[dict[str, Any], dict[str, Any] | None]] = []
        for action in result.actions:
            if isinstance(action, Handoff):
                at = clock()
                context[CTX_HANDOFF] = {
                    "reason": action.reason,
                    "summary": action.summary,
                    "at": at.isoformat(),
                }
                if action.summary.get("order_confirmed") is True:
                    # WA-15: the confirmed order becomes the record a person reads; the
                    # engine's working order is closed so a resumed chat starts anew.
                    had_order = isinstance(context.get(CTX_ORDER_RECORD), Mapping)
                    written = record_confirmed_order(
                        context,
                        action.summary,
                        confirmed_at=at,
                        source_message_id=message.id,
                        payment=context.get(CTX_PAYMENT_RECORD),
                    )
                    # m-25018684: the replaced order went to `_orders_previous`.
                    archived = archived or (written and had_order)
                    context.pop(CTX_ORDER, None)
                    context.pop(CTX_ORDER_CONFIRMED, None)
                    context.pop(CTX_ORDER_NOTICE, None)
                choice = action.summary.get("payment")
                if isinstance(choice, dict):
                    # m-24955648: the choice becomes the payment record a person follows.
                    context[CTX_PAYMENT_RECORD] = payment_record(
                        choice, order_message_id=message.id, at=at, source="menu"
                    )
                    new_payment_record = True
                    context.pop(CTX_PAYMENT, None)
                    context.pop(CTX_PAYMENT_HANDOFF, None)
                continue
            if isinstance(action, SetContext):
                continue
            if isinstance(action, SendPaymentCard):
                payloads.append(payment_card_outbox(action, to=message.from_))
                continue
            if isinstance(action, SendFlow):
                flow_payload = _flow_outbox(ctx, action, thread_id=thread_id, to=message.from_)
                if flow_payload is None:
                    flow_unavailable = True
                    said = (
                        FLOW_UNAVAILABLE_MESSAGE
                        if closed is None
                        else fill_opening(FLOW_UNAVAILABLE_CLOSED_MESSAGE, closed.opening)
                    )
                    flow_payload = build_text_body(message.from_, said, False)
                    context[CTX_HANDOFF] = {
                        "reason": FLOW_UNAVAILABLE_REASON,
                        "summary": {"engine_version": ENGINE_VERSION},
                        "at": clock().isoformat(),
                    }
                payloads.append((flow_payload, None))
                continue
            # The text first: the flow is only read for our own question.
            if isinstance(action, SendButtons) and CHOICE_BODY in action.body:
                flow = ctx.order_flow()
                if flow is not None and flow.live:
                    action = replace(
                        action, body=action.body.replace(CHOICE_BODY, LIVE_CHOICE_BODY)
                    )
            payload = outbox_payload(action, to=message.from_)
            if payload is not None:
                payloads.append((payload, None))

        if archived and not new_payment_record:
            # The previous order's payment is archived with it, never carried over.
            context.pop(CTX_PAYMENT_RECORD, None)
        touch_order(context, stepped_at)  # after the handoff closed (or kept) the cart
        tx.save_thread_state(
            thread_id=thread_id,
            tenant_id=ctx.tenant_id,
            state=StoredThreadState(
                menu_version_id=menu.version_id,
                node_id=None if flow_unavailable else result.state.node_id,
                context=context,
                paused_at=clock() if result.state.paused or flow_unavailable else None,
                attempts=result.state.attempts,
            ),
            # The payment record is written by guarded updates (review, «received»);
            # only a NEW record from this handoff may replace it (m-24955648); a
            # replaced order archives the stored one (m-25018684).
            preserve_payment=not new_payment_record and not archived,
            archive_payment=archived,
        )
        for payload, attachment in payloads:
            tx.enqueue_outbox(
                tenant_id=ctx.tenant_id,
                connection_id=ctx.connection_id,
                thread_id=thread_id,
                kind=OUTBOX_KIND_AUTOMATION,
                payload=payload,
                attachment=attachment,
            )
        logger.info(
            "whatsapp webhook: tenant=%s thread=%s message_type=%s menu node=%s sends=%d "
            "handed_off=%s",
            ctx.tenant_id,
            thread_id,
            message.type,
            result.state.node_id,
            len(payloads),
            result.handed_off,
        )

    def _payment_tap(
        tx: WhatsAppInboxRepository,
        ctx: _ChangeContext,
        *,
        thread_id: UUID,
        message: WAMessage,
        stored: StoredThreadState | None,
        closed: ClosedNow | None,
    ) -> None:
        """m-25389303: answer a tap on a form order's payment question. Silent unless
        the question is the current order's, unanswered, and the method still offered."""
        order = _awaited_payment(stored, message)
        if order is None:
            return
        reply_id = message.interactive.reply.id
        picked = reply_id.removeprefix(flow_payment_prefix(order.source_message_id))
        option = next((o for o in ctx.payment_methods() if o.id == picked), None)
        if option is None and picked != PAYMENT_CHOICE_OTHER:
            return
        choice: dict[str, Any] = {"choice": PAYMENT_CHOICE_OTHER}
        if option is not None:
            choice = {
                "choice": PAYMENT_CHOICE_METHOD,
                "method_id": option.id,
                "name": option.name,
                "currency": option.currency,
                "pay_on_delivery": option.pay_on_delivery,
            }
        now = clock()
        record = payment_record(
            choice, order_message_id=order.source_message_id, at=now, source=SOURCE_FLOW
        )
        attachment: dict[str, Any] | None = None
        if option is None:
            payload = build_text_body(message.from_, FLOW_PAYMENT_OTHER_MESSAGE, False)
        else:
            payable = ctx.order_payable(order)
            if payable or option.pay_on_delivery:
                card = payment_card(
                    option,
                    totals=order_totals(order) if payable else None,
                    closed=closed if payable else None,  # the closing below promises no time
                )
                if not payable:  # paid on delivery, and the person says how much
                    caption = card.caption.replace(
                        PAYMENT_ON_DELIVERY_CLOSING, FLOW_ON_DELIVERY_CONFIRM_CLOSING
                    )
                    card = replace(card, caption=caption)
                payload, attachment = payment_card_outbox(card, to=message.from_)
            else:
                # Nothing to pay yet: no data sent, so nothing is «awaiting».
                record["status"] = None
                text = FLOW_PAYMENT_CONFIRM_MESSAGE.format(name=option.name)
                payload = build_text_body(message.from_, text, False)
        if not tx.record_tap_payment(
            tenant_id=ctx.tenant_id,
            thread_id=thread_id,
            order_message_id=order.source_message_id,
            record=record,
            # Every reply here promises a person: a resumed chat goes back to one.
            handoff={
                "reason": FLOW_HANDOFF_REASON,
                "summary": {
                    "source": SOURCE_FLOW,
                    "order_recorded": True,
                    "engine_version": FLOW_ENGINE_VERSION,
                },
                "at": now.isoformat(),
            },
            at=now,
        ):
            return
        tx.enqueue_outbox(
            tenant_id=ctx.tenant_id,
            connection_id=ctx.connection_id,
            thread_id=thread_id,
            kind=OUTBOX_KIND_AUTOMATION,
            payload=payload,
            attachment=attachment,
        )
        logger.info(
            "whatsapp webhook: tenant=%s thread=%s wamid=%s form payment answered sends=1",
            ctx.tenant_id,
            thread_id,
            message.id,
        )

    def _payment_ask(ctx: _ChangeContext, order: OrderSummary, *, to: str) -> dict[str, Any] | None:
        """m-25389303: «how do you want to pay?», or None with no active method. An extra
        on top of the order: its failure is logged and never costs the order."""
        try:
            options = ctx.payment_methods()
            if not options or order.source_message_id is None:
                return None
            body = (
                FLOW_PAYMENT_TOTAL_QUESTION.format(total=order_total_label(order))
                if ctx.order_payable(order)
                else FLOW_PAYMENT_QUESTION
            )
            prefix = flow_payment_prefix(order.source_message_id)
            return outbox_payload(payment_question(body, options, prefix=prefix), to=to)
        except Exception as exc:  # the loaders read on their own connection
            logger.error(
                "whatsapp webhook: tenant=%s payment question skipped error=%s",
                ctx.tenant_id,
                type(exc).__name__,
            )
            return None

    def _flow_outbox(
        ctx: _ChangeContext, action: SendFlow, *, thread_id: UUID, to: str
    ) -> dict[str, Any] | None:
        """The order form for this thread, or None when no Flow can be sent now."""
        flow = ctx.order_flow()
        if flow is None:
            return None
        try:
            token = sign_flow_token(tenant_id=ctx.tenant_id, flow_id=flow.id, thread_id=thread_id)
        except FlowTokenUnavailable:
            logger.error("whatsapp webhook: tenant=%s flow token secret missing", ctx.tenant_id)
            return None
        return build_flow_body(
            to,
            action.body.replace(FORM_BODY, LIVE_FORM_BODY) if flow.live else action.body,
            flow_id=flow.meta_flow_id,
            flow_cta=action.cta,
            flow_token=token,
            mode="published",
            header=action.header,
            footer=action.footer,
            live=flow.live,
        )

    def _flow_test(
        tx: WhatsAppInboxRepository,
        ctx: _ChangeContext,
        *,
        thread_id: UUID,
        message: WAMessage,
    ) -> bool:
        """m-25379649: answer the owner's test request with the form being tested, or with
        `TEST_EXPIRED` when its code is not live. False when the message is not a test
        request: the menu handles it."""
        code = requested_code(message_text(message)) if message.type == "text" else None
        if code is None:
            return False
        flow = tx.claim_flow_test(
            tenant_id=ctx.tenant_id,
            phone_number_row_id=ctx.phone_row_id,
            code=code,
            thread_id=thread_id,
            at=clock(),
        )
        if flow is None:
            tx.enqueue_outbox(
                tenant_id=ctx.tenant_id,
                connection_id=ctx.connection_id,
                thread_id=thread_id,
                kind=OUTBOX_KIND_AUTOMATION,
                payload=build_text_body(message.from_, TEST_EXPIRED, False),
            )
            logger.info(
                "whatsapp webhook: tenant=%s thread=%s wamid=%s form test code not live",
                ctx.tenant_id,
                thread_id,
                message.id,
            )
            return True
        try:
            payload, attachment = build_test_message(
                flow, tenant_id=ctx.tenant_id, thread_id=thread_id, to=message.from_, code=code
            )
        except FlowTokenUnavailable:
            # The code is spent with no row queued: the editor shows the test as failed.
            logger.error("whatsapp webhook: tenant=%s flow token secret missing", ctx.tenant_id)
            return True
        tx.enqueue_outbox(
            tenant_id=ctx.tenant_id,
            connection_id=ctx.connection_id,
            thread_id=thread_id,
            kind=OUTBOX_KIND_AUTOMATION,
            payload=payload,
            attachment=attachment,
        )
        logger.info(
            "whatsapp webhook: tenant=%s thread=%s form test sent flow=%s status=%s",
            ctx.tenant_id,
            thread_id,
            flow.flow_id,
            flow.status,
        )
        return True

    def _cart(
        tx: WhatsAppInboxRepository,
        ctx: _ChangeContext,
        *,
        thread_id: UUID,
        message: WAMessage,
        replay: bool = False,
        closed: ClosedNow | None = None,
    ) -> None:
        """m-25018684: the catalog cart becomes the current order and the thread goes
        to a person. Never a menu step, never an outbox row (see the module docs), but for
        the answer while no orders are taken (m-25460500)."""
        order = message.order
        items = [item.model_dump() for item in order.product_items] if order else []
        stored = tx.get_thread_state(thread_id)
        context = dict(stored.context) if stored is not None else {}
        if replay and not cart_needs_repair(
            context,
            items=items,
            source_message_id=message.id,
            message_at=epoch_to_datetime(message.timestamp),
        ):
            logger.debug(
                "whatsapp webhook: tenant=%s thread=%s wamid=%s cart replay — nothing to repair",
                ctx.tenant_id,
                thread_id,
                message.id,
            )
            return
        if message.id in recorded_order_message_ids(context):
            logger.info(
                "whatsapp webhook: tenant=%s thread=%s wamid=%s cart already recorded",
                ctx.tenant_id,
                thread_id,
                message.id,
            )
            return
        ids = cart_product_ids(items)
        products = cart_product_loader(ctx.phone_row_id, ids) if ids else {}
        now = clock()
        had_order = isinstance(context.get(CTX_ORDER_RECORD), Mapping)
        written = record_cart_order(
            context,
            items=items,
            products=products,
            confirmed_at=epoch_to_datetime(message.timestamp) or now,
            source_message_id=message.id,
            archived_at=now,
            catalog_id=order.catalog_id if order is not None else None,
            note=order.text if order is not None else None,
            payment=context.get(CTX_PAYMENT_RECORD),
        )
        archived = written and had_order
        if written:
            # The cart has no payment yet: the previous one never shows as its own.
            context.pop(CTX_PAYMENT_RECORD, None)
        context[CTX_HANDOFF] = {
            "reason": CART_HANDOFF_REASON,
            "summary": {
                "source": SOURCE_CART,
                "order_recorded": written,
                "engine_version": CART_ENGINE_VERSION,
            },
            "at": now.isoformat(),
        }
        for key in (*_CART_KEYS, CTX_ATTEMPTS):
            context.pop(key, None)
        tx.save_thread_state(
            thread_id=thread_id,
            tenant_id=ctx.tenant_id,
            state=StoredThreadState(
                menu_version_id=stored.menu_version_id if stored is not None else None,
                node_id=None,
                context=context,
                paused_at=now,
                attempts=0,
            ),
            # Whenever the cart wrote an order, `_payment` goes through the guarded
            # archiving save (snapshotted if it was the replaced order's, never current).
            preserve_payment=not written,
            archive_payment=written,
        )
        orders_off = closed is not None and not closed.takes_orders
        if orders_off:
            _say_order_arrived(
                tx, ctx, thread_id=thread_id, message=message, closed=closed, recorded=written
            )
        record = context.get(CTX_ORDER_RECORD)
        lines = record.get("items", []) if written and isinstance(record, Mapping) else []
        logger.info(
            "whatsapp webhook: tenant=%s thread=%s wamid=%s cart items=%d lines=%d "
            "linked=%d recorded=%s archived=%s sends=%d handed_off=True",
            ctx.tenant_id,
            thread_id,
            message.id,
            len(items),
            len(lines),
            sum(1 for line in lines if line.get("linked")),
            written,
            archived,
            int(orders_off),
        )

    def _flow(
        tx: WhatsAppInboxRepository,
        ctx: _ChangeContext,
        *,
        thread_id: UUID,
        message: WAMessage,
        reply: FlowReply | None,
        closed: ClosedNow | None = None,
    ) -> None:
        """m-25362555: a completed Flow becomes the current order and the thread goes to
        a person (m-25389303: with the payment question on top) — only when its signed token names
        this tenant and this thread. One that cannot be read as an order goes to the person too
        (m-25379646)."""
        order = reply.order if reply is not None else None
        claims = reply.claims if reply is not None else None
        if claims is not None and claims.test:
            if claims.thread_id == thread_id:
                tx.enqueue_outbox(
                    tenant_id=ctx.tenant_id,
                    connection_id=ctx.connection_id,
                    thread_id=thread_id,
                    kind=OUTBOX_KIND_AUTOMATION,
                    payload=build_text_body(message.from_, TEST_RECEIVED, False),
                )
            logger.info(
                "whatsapp webhook: tenant=%s thread=%s wamid=%s form test answered, no order",
                ctx.tenant_id,
                thread_id,
                message.id,
            )
            return
        if claims is None or claims.thread_id != thread_id:
            logger.warning(
                "whatsapp webhook: tenant=%s thread=%s wamid=%s flow reply stored, no order "
                "(readable=%s token_valid=%s)",
                ctx.tenant_id,
                thread_id,
                message.id,
                order is not None,
                claims is not None,
            )
            if claims is not None and message.from_user_id:
                # m-25418365: most likely the form went to this person's other chat (one by
                # phone, one by BSUID).
                _hand_to_person(tx, ctx, thread_id=thread_id, message=message)
            return
        stored = tx.get_thread_state(thread_id)
        context = dict(stored.context) if stored is not None else {}
        now = clock()
        had_order = isinstance(context.get(CTX_ORDER_RECORD), Mapping)
        # m-25396782: an order still being built in the menu (not one already expired).
        cart = expire_stale_order(
            menu_state_from_stored(stored),
            now=now,
            last_activity=stored.updated_at if stored is not None else None,
            paused=ctx.orders_paused(now=now),
        ).context
        unfinished = unfinished_cart_text(cart.get(CTX_ORDER), cart.get(CTX_ORDER_NOTE))
        ids = tuple(
            dict.fromkeys(
                line.product_id
                for line in (order.lines if order is not None else ())
                if line.product_id is not None
            )
        )
        products = cart_product_loader(ctx.phone_row_id, ids) if ids else {}
        written = order is not None and record_flow_order(
            context,
            order,
            confirmed_at=epoch_to_datetime(message.timestamp) or now,
            source_message_id=message.id,
            archived_at=now,
            flow_id=claims.flow_id,
            products=products,
            payment=context.get(CTX_PAYMENT_RECORD),
        )
        if written:
            # The Flow order has no payment yet: the previous one never shows as its own.
            context.pop(CTX_PAYMENT_RECORD, None)
            if unfinished:
                add_unfinished_cart(context[CTX_ORDER_RECORD], unfinished)
        context[CTX_HANDOFF] = {
            "reason": FLOW_HANDOFF_REASON,
            "summary": {
                "source": SOURCE_FLOW,
                "order_recorded": written,
                "engine_version": FLOW_ENGINE_VERSION,
                **({"unfinished_cart": unfinished} if unfinished else {}),
            },
            "at": now.isoformat(),
        }
        # With no order card to show it on, the cart stays open for when the menu resumes.
        keep = {CTX_ORDER, CTX_ORDER_TOUCHED_AT} if unfinished and not written else set()
        for key in {*_CART_KEYS, CTX_LAST_ADDED, CTX_ATTEMPTS} - keep:
            context.pop(key, None)
        if not keep:
            context.pop(CTX_ORDER_NOTE, None)
        summary = read_order(context) if written else None
        orders_off = closed is not None and not closed.takes_orders
        question = (
            _payment_ask(ctx, summary, to=message.from_)
            if summary is not None and not orders_off
            else None
        )
        if question is not None:
            context[CTX_PAYMENT_PENDING] = {"source_message_id": message.id, "at": now.isoformat()}
        tx.save_thread_state(
            thread_id=thread_id,
            tenant_id=ctx.tenant_id,
            state=StoredThreadState(
                menu_version_id=stored.menu_version_id if stored is not None else None,
                node_id=None,
                context=context,
                paused_at=now,
                attempts=0,
            ),
            preserve_payment=not written,
            archive_payment=written,
        )
        if question is not None:
            tx.enqueue_outbox(
                tenant_id=ctx.tenant_id,
                connection_id=ctx.connection_id,
                thread_id=thread_id,
                kind=OUTBOX_KIND_AUTOMATION,
                payload=question,
            )
        elif orders_off:
            _say_order_arrived(
                tx, ctx, thread_id=thread_id, message=message, closed=closed, recorded=written
            )
        logger.info(
            "whatsapp webhook: tenant=%s thread=%s wamid=%s flow order recorded=%s linked=%s "
            "archived=%s sends=%d handed_off=True",
            ctx.tenant_id,
            thread_id,
            message.id,
            written,
            bool(products),
            written and had_order,
            int(question is not None),
        )

    def _say_order_arrived(
        tx: WhatsAppInboxRepository,
        ctx: _ChangeContext,
        *,
        thread_id: UUID,
        message: WAMessage,
        closed: ClosedNow,
        recorded: bool,
    ) -> None:
        """m-25460500: an order that arrived while none are taken: it is with a person."""
        tx.enqueue_outbox(
            tenant_id=ctx.tenant_id,
            connection_id=ctx.connection_id,
            thread_id=thread_id,
            kind=OUTBOX_KIND_AUTOMATION,
            payload=build_text_body(message.from_, closed.order_arrived(recorded=recorded), False),
        )

    def _closed_notice(
        tx: WhatsAppInboxRepository,
        ctx: _ChangeContext,
        *,
        thread_id: UUID,
        message: WAMessage,
        closure: Closure | None,
    ) -> bool:
        """m-25460500: queue the owner's notice when it is due. True when it was. An extra
        before the answer: its failure is logged and never costs the message."""
        if closure is None or message.type in _NO_NOTICE_TYPES:
            return False
        try:
            sent = tx.enqueue_closed_notice(
                tenant_id=ctx.tenant_id,
                connection_id=ctx.connection_id,
                thread_id=thread_id,
                payload=build_text_body(message.from_, closure.notice, False),
                closed_since=closure.since,
            )
        except Exception as exc:
            logger.error(
                "whatsapp webhook: tenant=%s thread=%s wamid=%s closed notice skipped error=%s",
                ctx.tenant_id,
                thread_id,
                message.id,
                type(exc).__name__,
            )
            return False
        if sent:
            logger.info(
                "whatsapp webhook: tenant=%s thread=%s wamid=%s closed notice queued",
                ctx.tenant_id,
                thread_id,
                message.id,
            )
        return sent

    def _may_be_a_payment_proof(ctx: _ChangeContext, message: WAMessage, *, first: bool) -> bool:
        """A text or a media message — not a button or list tap, not a menu keyword or
        command (m-24955648: only something a person can review moves the status)."""
        if message.type in PROOF_MEDIA_TYPES:
            return True
        if message.type != "text":
            return False
        menu = ctx.menu()
        if menu is None:
            return True
        return not is_menu_entry(
            menu.definition, inbound_from_message(message, first_message=first)
        )

    def _is_opt_out(message: WAMessage) -> bool:
        return message.type == "text" and is_stop_keyword(message_text(message))

    def _revoke(ctx: _ChangeContext, message: WAMessage) -> bool:
        """False when the sender has no phone to revoke."""
        assert opt_outs is not None
        try:
            phone = phone_from_wa_id(message.from_)
        except ValueError:
            logger.warning(
                "whatsapp webhook: tenant=%s wamid=%s opt-out from a non-E.164 sender ignored",
                ctx.tenant_id,
                message.id,
            )
            return False
        revoked = opt_outs.revoke(
            tenant_id=ctx.tenant_id,
            phone_e164=phone,
            at=epoch_to_datetime(message.timestamp) or clock(),
            reason=REVOKE_REASON_STOP,
        )
        logger.info(
            "whatsapp webhook: tenant=%s wamid=%s stop keyword — opt-in revoked=%s, menu skipped",
            ctx.tenant_id,
            message.id,
            revoked,
        )
        return True

    def _inbound(ctx: _ChangeContext, value: WAMessagesValue, event: ClaimedEvent) -> None:
        names: dict[str, str] = {}
        for c in value.contacts:
            profile = c.profile
            if profile is None:
                continue
            username = (profile.username or "").lstrip("@")
            label = profile.name or (f"@{username}" if username else "")
            if label:
                names.update({key: label for key in (c.wa_id, c.user_id) if key})
        last_attempt = event.attempts >= MAX_ATTEMPTS
        for message in value.messages:
            if not message.from_:
                logger.warning(
                    "whatsapp webhook: tenant=%s wamid=%s message_type=%s has no sender — skipped",
                    ctx.tenant_id,
                    message.id,
                    message.type,
                )
                continue
            # m-25017846: one transaction per message — the message, the conversation's
            # lock, the menu state and its reply rows commit together or not at all.
            try:
                with repo.transaction() as tx:
                    thread_id = _one_message(tx, ctx, _identified(tx, ctx, message), names)
            except Exception as exc:
                if not last_attempt:
                    raise  # rolled back; the change is retried with backoff
                # The last attempt: never lose the message. Store it without the
                # automation and hand the conversation to a person.
                logger.error(
                    "%s: event=%s tenant=%s wamid=%s message_type=%s attempts=%d error=%s",
                    AUTOMATION_FAILED_EVENT,
                    event.id,
                    ctx.tenant_id,
                    message.id,
                    message.type,
                    event.attempts,
                    type(exc).__name__,
                )
                with repo.transaction() as tx:
                    thread_id = _store_for_a_person(tx, ctx, _identified(tx, ctx, message), names)
            if attribute_ad is not None:
                # After the commit: the attribution reads the message through another
                # door (it must be visible) and is idempotent on a replay.
                from qualify_api.ads.messaging_attribution import raw_whatsapp_referral

                attribute_ad(
                    event=event,
                    tenant_id=ctx.tenant_id,
                    connection_id=ctx.connection_id,
                    thread_id=thread_id,
                    external_message_id=message.id,
                    channel="whatsapp",
                    referral=raw_whatsapp_referral(event, message.id),
                )

    def _identified(
        tx: WhatsAppInboxRepository, ctx: _ChangeContext, message: WAMessage
    ) -> WAMessage:
        """m-25418365: the message with `from_` set to its chat's identity."""
        identity = tx.resolve_identity(
            connection_id=ctx.connection_id,
            sender=message.from_,
            user_id=message.from_user_id,
        )
        return message.model_copy(update={"from_": identity})

    def _closure(ctx: _ChangeContext, message: WAMessage) -> Closure | None:
        return ctx.closure(sent_at=epoch_to_datetime(message.timestamp), now=clock())

    def _one_message(
        tx: WhatsAppInboxRepository,
        ctx: _ChangeContext,
        message: WAMessage,
        names: Mapping[str, str],
    ) -> UUID:
        data = _flow_reply_data(message)
        reply = (
            read_flow_reply(data, tenant_id=ctx.tenant_id, spec_loader=flow_spec_loader)
            if data is not None
            else None
        )
        upsert, inserted = _store_message(
            tx, ctx, message, names, text=reply.text if reply else message_text(message)
        )
        if message.type == ORDER_MESSAGE_TYPE:
            closure = _closure(ctx, message) if inserted else None
            _closed_notice(tx, ctx, thread_id=upsert.thread_id, message=message, closure=closure)
            # m-25018684: a cart is never menu input. A replay only repairs a first
            # run that died before its save (`orders.cart_needs_repair`).
            _cart(
                tx,
                ctx,
                thread_id=upsert.thread_id,
                message=message,
                replay=not inserted,
                closed=closure.now if closure is not None else None,
            )
            return upsert.thread_id
        if message.interactive is not None and message.interactive.type == FLOW_REPLY_TYPE:
            # m-25362555: a Flow reply is never menu input. One transaction now, so a
            # replay (the message already stored) has nothing left to repair.
            if inserted:
                testing = reply is not None and reply.claims is not None and reply.claims.test
                closure = None if testing else _closure(ctx, message)
                _closed_notice(
                    tx, ctx, thread_id=upsert.thread_id, message=message, closure=closure
                )
                _flow(
                    tx,
                    ctx,
                    thread_id=upsert.thread_id,
                    message=message,
                    reply=reply,
                    closed=closure.now if closure is not None else None,
                )
            return upsert.thread_id
        if not inserted:
            logger.debug(
                "whatsapp webhook: tenant=%s thread=%s wamid=%s already stored — menu skipped",
                ctx.tenant_id,
                upsert.thread_id,
                message.id,
            )
            return upsert.thread_id
        if _flow_test(tx, ctx, thread_id=upsert.thread_id, message=message):
            return upsert.thread_id
        if opt_outs is not None and _is_opt_out(message):
            if not _revoke(ctx, message) and is_business_user_id(message.from_):
                # shortcut: the opt-in of the unknown phone stays active until the owner
                # acts; upgrade: store the opt-out per BSUID.
                _hand_to_person(tx, ctx, thread_id=upsert.thread_id, message=message)
            return upsert.thread_id
        closure = _closure(ctx, message)
        if (
            closure is not None
            and not closure.now.takes_orders
            and _finishing_order(ctx, tx.get_thread_state(upsert.thread_id), message)
        ):
            closure = replace(closure, notice=closure.now.finish_order, says_no_orders=False)
        noticed = not _is_opt_out(message) and _closed_notice(
            tx, ctx, thread_id=upsert.thread_id, message=message, closure=closure
        )
        # Under the chat's lock (taken in `_store_message`), after this message's insert.
        first = tx.is_first_inbound(thread_id=upsert.thread_id, external_message_id=message.id)
        _automate(
            tx,
            ctx,
            thread_id=upsert.thread_id,
            message=message,
            first=first,
            closure=closure,
            noticed=noticed,
        )
        return upsert.thread_id

    def _store_for_a_person(
        tx: WhatsAppInboxRepository,
        ctx: _ChangeContext,
        message: WAMessage,
        names: Mapping[str, str],
    ) -> UUID:
        """m-25017846, the last attempt after a failure: the message is stored with no
        automation at all (no loader, no engine, no outbox row) and the conversation
        goes to a person exactly as a menu handoff leaves it — paused, `_handoff` set.
        The rest of the stored state (order, payment record, menu version) is kept.

        - A message ALREADY stored (a change whose earlier message committed with its
          reply on a previous attempt, replayed now) is left alone: the menu answered
          it, so the conversation is not paused nor its state touched.
        - A conversation already paused (handed to a person, or taken over by the
          owner) keeps its `_handoff`: only the message is stored.
        - A payment proof: a MEDIA message (`PROOF_MEDIA_TYPES`) moves «Esperando el
          pago» to «Pago por revisar» as the normal path does (the guarded
          `mark_payment_review`, no loader). A TEXT proof is not re-marked here — telling
          it from a menu keyword needs the published menu (`_may_be_a_payment_proof`),
          a loader this path must not call; the chat is still «Por responder» through
          the pause, and a person reads the text."""
        upsert, inserted = _store_message(tx, ctx, message, names, text=message_text(message))
        if not inserted:
            return upsert.thread_id
        stored = tx.get_thread_state(upsert.thread_id)
        now = clock()
        if stored is not None and message.type in PROOF_MEDIA_TYPES:
            record = stored.context.get(CTX_PAYMENT_RECORD)
            if isinstance(record, dict) and record.get("status") == STATUS_AWAITING:
                tx.mark_payment_review(
                    tenant_id=ctx.tenant_id,
                    thread_id=upsert.thread_id,
                    message_id=message.id,
                    at=now,
                )
        _hand_to_person(tx, ctx, thread_id=upsert.thread_id, message=message)
        return upsert.thread_id

    def _hand_to_person(
        tx: WhatsAppInboxRepository,
        ctx: _ChangeContext,
        *,
        thread_id: UUID,
        message: WAMessage,
    ) -> None:
        """Pause the automation and set `_handoff` (reason `AUTOMATION_ERROR_REASON`); an
        already paused conversation keeps its own."""
        stored = tx.get_thread_state(thread_id)
        now = clock()
        if stored is not None and stored.paused_at is not None:
            tx.touch_order_activity(tenant_id=ctx.tenant_id, thread_id=thread_id, at=now)
            return
        context = dict(stored.context) if stored is not None else {}
        context[CTX_HANDOFF] = {
            "reason": AUTOMATION_ERROR_REASON,
            "summary": {"message_type": message.type},
            "at": now.isoformat(),
        }
        tx.save_thread_state(
            thread_id=thread_id,
            tenant_id=ctx.tenant_id,
            state=StoredThreadState(
                menu_version_id=stored.menu_version_id if stored is not None else None,
                node_id=None,
                context=context,
                paused_at=now,
                attempts=0,
            ),
            # Never rewrites a payment record a guarded update wrote meanwhile.
            preserve_payment=True,
        )

    def _store_message(
        tx: WhatsAppInboxRepository,
        ctx: _ChangeContext,
        message: WAMessage,
        names: Mapping[str, str],
        *,
        text: str | None,
    ) -> tuple[ThreadUpsert, bool]:
        """Upsert the thread, take the conversation's lock, insert the message by
        `wamid`. Returns the upsert and whether the message is new."""
        posted_at = epoch_to_datetime(message.timestamp)
        media = message_media(message)
        upsert = tx.upsert_thread(
            tenant_id=ctx.tenant_id,
            connection_id=ctx.connection_id,
            wa_id=message.from_,
            inbound_at=posted_at or clock(),
            user_id=message.from_user_id,
        )
        # Held until the commit: a second message of this conversation, handled by
        # another worker, waits here and then steps on the state this one saved.
        tx.lock_thread(upsert.thread_id)
        inserted = tx.insert_inbound_message(
            tenant_id=ctx.tenant_id,
            thread_id=upsert.thread_id,
            connection_id=ctx.connection_id,
            external_message_id=message.id,
            author_external_id=message.from_,
            author_username=names.get(message.from_) or names.get(message.from_user_id or ""),
            text=text,
            posted_at=posted_at,
            shape_version=SHAPE_VERSION,
            media_type=media.media_type,
            media_id=media.media_id,
            media_mime=media.media_mime,
        )
        return upsert, inserted

    def _receipts(ctx: _ChangeContext, statuses: Sequence[WAStatus]) -> None:
        for status in statuses:
            if status.status not in DELIVERY_STATUSES:
                logger.debug(
                    "whatsapp webhook: tenant=%s wamid=%s status=%s is not a delivery status",
                    ctx.tenant_id,
                    status.id,
                    status.status,
                )
                continue
            # m-25418365: a receipt of a message sent to a phone names both ids.
            phone, user_id = status.recipient_id, status.recipient_user_id
            if phone and user_id and not is_business_user_id(phone):
                repo.link_user_id(connection_id=ctx.connection_id, phone=phone, user_id=user_id)
            error_code = next((str(e.code) for e in status.errors if e.code is not None), None)
            if campaign_receipts is not None:
                campaign_receipts.apply_receipt(
                    tenant_id=ctx.tenant_id,
                    wamid=status.id,
                    status=status.status,
                    error_code=error_code,
                    price_category=status.pricing.category if status.pricing else None,
                )
            applied = repo.apply_status(
                connection_id=ctx.connection_id,
                external_message_id=status.id,
                status=status.status,
                error_code=error_code,
            )
            if not applied:
                logger.debug(
                    "whatsapp webhook: tenant=%s wamid=%s status=%s not applied "
                    "(no outbound row yet, or an older receipt)",
                    ctx.tenant_id,
                    status.id,
                    status.status,
                )

    def _process(event: ClaimedEvent, value: WAMessagesValue) -> Outcome:
        resolution = resolve(value.metadata.phone_number_id)
        if resolution.outcome is not PhoneResolutionOutcome.RESOLVED:
            logger.warning(
                "whatsapp webhook: event=%s orphan change, no connected number for "
                "phone_number_id=%s — not persisted",
                event.id,
                value.metadata.phone_number_id,
            )
            return Outcome(STATUS_ORPHAN)
        ctx = _ChangeContext(
            resolution=resolution,
            menu_loader=menu_loader,
            catalog_loader=catalog_loader,
            payment_loader=payment_loader,
            flow_loader=flow_loader,
            order_payable=order_payable,
            closed_loader=closed_loader,
        )
        _inbound(ctx, value, event)
        _receipts(ctx, value.statuses)
        return Outcome(STATUS_PROCESSED)

    async def handle(event: ClaimedEvent) -> Outcome:
        try:
            value = WAMessagesValue.model_validate(event.value or {})
        except ValidationError:
            logger.error("whatsapp webhook: event=%s messages value off-contract", event.id)
            return Outcome(STATUS_DEAD, "contract_violation")
        return await asyncio.to_thread(_process, event, value)

    return handle


__all__ = [
    "AUTOMATION_ERROR_REASON",
    "AUTOMATION_FAILED_EVENT",
    "CART_HANDOFF_REASON",
    "CTX_ATTEMPTS",
    "CTX_PAYMENT_PENDING",
    "FLOW_HANDOFF_REASON",
    "FLOW_REPLY_TYPE",
    "CampaignReceiptSink",
    "CartProductLoader",
    "ORDER_MESSAGE_TYPE",
    "CTX_HANDOFF",
    "WHATSAPP_MESSAGES_HANDLER_KEY",
    "CatalogLoader",
    "Clock",
    "FLOW_UNAVAILABLE_CLOSED_MESSAGE",
    "FLOW_UNAVAILABLE_MESSAGE",
    "FLOW_UNAVAILABLE_REASON",
    "FlowLoader",
    "FlowReply",
    "FlowSpecLoader",
    "no_flow_spec",
    "OrderPayable",
    "never_payable",
    "flow_payment_prefix",
    "FLOW_PAYMENT_CONFIRM_MESSAGE",
    "FLOW_PAYMENT_OTHER_MESSAGE",
    "FLOW_PAYMENT_QUESTION",
    "FLOW_PAYMENT_TOTAL_QUESTION",
    "FLOW_ON_DELIVERY_CONFIRM_CLOSING",
    "read_flow_reply",
    "MenuLoader",
    "MenuVersionLoader",
    "PhoneResolver",
    "PublishedMenu",
    "InboundMedia",
    "epoch_to_datetime",
    "menu_state_from_stored",
    "message_media",
    "message_text",
    "PaymentLoader",
    "no_catalog",
    "no_cart_products",
    "no_flow",
    "no_menu",
    "no_payments",
    "outbox_payload",
    "payment_card_outbox",
    "stored_context",
    "whatsapp_messages_handler",
]
