"""Reflex state of the open WhatsApp chat (WA-11, QUA-210), beside the single list of
«Por responder» (m-25029798).

A separate `rx.State`: it never depends on `WhatsAppState` (that is the `/whatsapp`
screen's, which since m-25029799 holds only «Tu número»). It holds only the frozen VMs
of `whatsapp_chats_vm.py` in client vars; the raw message records the «cargar
anteriores» / refresh merge needs live in backend-only (`_`) vars and never reach the
browser.

**No list here (m-25029799).** WhatsApp's own chat list — its chips, its number's
threads, its payment marks — is gone: the single list of «Por responder»
(`inbox_list_state`) lists and counts every chat. What the open chat's header needs (its
name, number, window, who answers, closed or not) comes with the conversation itself
(`Conversation.summary`, `thread_row`), and the business's time zone and members are
read once with the first chat.

**Refresh.** A hidden `rx.moment` heartbeat mounted with the open chat (15 s,
client-side) calls `refresh`, which re-reads the conversation WITHOUT skeletons;
`_refreshing` makes overlapping ticks a no-op. Every action refreshes immediately after
it lands. Nothing blocks the UI: every Postgres call runs in a background event through
`asyncio.to_thread`.

**Sends** pause the menu automation server-side (WA-10); the header pill flips to
«Persona» immediately (`_mark_paused`), before the refresh confirms it. A send goes to the
chat it was written in, even if another one is opened while it is on its way; its banner,
composer reset and toast show only if that chat is still the open one. A refused send
with another chat on screen says so in an error toast naming the chat (m-25407368).

**Disconnected number (m-25407368).** `thread_row.account_ok` closes the composer and shows
`account_blocked_notice`; the service refuses the send too (`AccountDisconnected`). The
approved message of an expired chat follows the same rule (m-25418735).

**Where the open chat lives (m-25029798).** In «Por responder» › «Mensajes», beside the
single list, like an Instagram chat: `open_from_inbox` (a row of that list) and
`restore_inbox_address` (the page's entry and every «atrás»: its `cuenta` + `chat`) open
it through `_open_pending`, which first checks that the number is one of THIS business's
(`numbers_for`, RLS) — `_owned` still guards every read and act. «‹ Por responder»
(`back_to_inbox`) closes it in place and gives the list back its scroll.

**Inbound media (0061)** is fetched on click only (`request_media`): the id must be an
inbound `has_media` message of the conversation already loaded (`_records`), so a forged
id from the browser asks for nothing. The outcome — a URL with its expiry, or the
locator's failure — lives in the backend-only `_media` and is rendered into the
`MessageVM`s; an image opens in the lightbox (`lightbox_url`, looked up server-side by
message id, never taken from the browser), a video or document opens in a new tab.
"""

from __future__ import annotations

import asyncio
import base64
import dataclasses
import hashlib
import io
import json
import logging
import os
import tempfile
from collections.abc import AsyncIterator, Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import reflex as rx
from qualify_api.assisted.approval import ApprovalRequired
from qualify_api.auth.business import NotAMember
from qualify_api.inbox.channels import UnknownChannel as NotAnInboxChannel
from qualify_api.inbox.dispatch import AccountDisconnected as DispatchAccountDisconnected
from qualify_api.inbox.dispatch import ActionNotSupported, DraftNotSupported
from qualify_api.inbox.dispatch import ThreadNotFound as DispatchThreadNotFound
from qualify_api.inbox.dispatch import WindowClosed as DispatchWindowClosed
from qualify_api.tenancy.acting import acting_login
from qualify_api.whatsapp.attachments import (
    AttachmentRefused,
    PieceNotFound,
    ProductNotFound,
    product_text,
)
from qualify_api.whatsapp.chats import (
    AccountDisconnected,
    KeyState,
    MediaExpired,
    MediaMessageNotFound,
    MediaNotCaptured,
    MediaUnavailable,
    MessageRecord,
    ThreadNotFound,
    UnknownAgent,
    WindowClosed,
)
from qualify_api.whatsapp.order_confirm import OrderChanged
from qualify_api.whatsapp.payment_status import CONFIRM_TEXT, NOT_FOUND_TEXT, NoPendingPayment
from qualify_api.whatsapp.payments import PaymentMethodNotFound
from qualify_api.whatsapp.template_reply import (
    MissingValues,
    NoPermission,
    PromotionNeedsConsent,
    TemplateNotAvailable,
    TemplateOption,
    TemplateReplyOptions,
    render_preview,
    variable_examples,
)
from sqlalchemy.exc import SQLAlchemyError

from . import whatsapp_send_doubts as send_doubts
from .auth_state import AuthState
from .catalog_vm import new_product_href
from .chat_drafts import (
    SavedDraft,
    chat_key,
    preview_lines,
    with_draft,
    with_late_text,
    without_draft,
    without_sent,
)
from .chat_row_vm import unknown_contact
from .chat_sent_preview_vm import SentMedia
from .chat_thread_vm import order_strip_label, show_assign
from .fresh_mark import fresh_mark, mark_field
from .nav_url import (
    close_flow_script,
    flow_param,
    hand_over_flow_script,
    inbox_back_script,
    inbox_chat_href,
    list_view,
    push_url_script,
    replace_url_script,
    uuid_param,
)
from .pending_state import PendingState
from .reply_box_vm import (
    CHAT_GONE_UNSENT,
    SEND_FAILED_RETRY,
    UNCONFIRMED_NOTICE,
    WA_REPLY_FIELD_ID,
    enviar_refused,
    show_restored_script,
)
from .tenant import tenant_uuid
from .ui.primitives import ORBIT_FOCUS_SCRIPT
from .ui.steps import settle_step
from .whatsapp_chats_provider import NoOrder, gateway
from .whatsapp_chats_vm import (
    ACCOUNT_BLOCKED_NOTICE,
    ALREADY_QUEUED_NOTICE,
    COMPOSE_BUTTONS,
    COMPOSE_TEXT,
    CONFIRM_ORDER_CHANGED,
    CONFIRM_ORDER_TOAST,
    CONFIRM_ORDER_TOAST_STOCK,
    DIRECTIONS_FAILED,
    DISCONNECTED_LINE,
    EMPTY_DIRECTIONS,
    EMPTY_MENU,
    EMPTY_OFFER,
    EMPTY_ORDER,
    EMPTY_PAYMENT,
    EMPTY_PIECE,
    EMPTY_PRODUCT,
    EMPTY_SEASONAL,
    EMPTY_THREAD,
    LEGACY_PICK_FLOW,
    MAX_BUTTON_TITLE_CHARS,
    MAX_CAPTION_CHARS,
    MAX_PHOTO_BYTES,
    MAX_PHOTO_PIXELS,
    MEDIA_DOCUMENT,
    MEDIA_EXPIRED,
    MEDIA_IMAGE,
    MEDIA_NOT_CAPTURED_CODE,
    MEDIA_NOT_FOUND,
    MEDIA_SOURCES,
    MEDIA_UNAVAILABLE,
    MEDIA_VIDEO,
    MENU_EMPTY,
    MENU_FAILED,
    MENU_NOT_ACTIVE_VM,
    NO_PERMISSION_NOTICE,
    OFFER_FAILED,
    ORDER_WAITS,
    PAYMENT_ALREADY,
    PAYMENT_CONFIRM_FAILED,
    PAYMENT_DISCONNECTED_NOTICE,
    PAYMENT_GONE,
    PAYMENT_MESSAGE_EMPTY,
    PAYMENT_NOT_FOUND_NOTE,
    PAYMENT_PAID_DISCONNECTED_TOAST,
    PAYMENT_PAID_SILENT_TOAST,
    PAYMENT_PAID_TOAST,
    PAYMENT_UNCONFIRMED,
    PAYMENT_WINDOW_CLOSED,
    PAYMENTS_FAILED,
    PHOTO_REJECTED,
    PHOTO_TOO_LARGE,
    PHOTO_UNREADABLE,
    PICK_DIRECTIONS,
    PICK_FLOW,
    PICK_MEDIA,
    PICK_MENU,
    PICK_OFFER,
    PICK_ORBIT_SOURCES,
    PICK_PAYMENTS,
    PICK_PHOTO,
    PICK_PIECES,
    PICK_PRODUCTS,
    PICK_SEASONAL,
    PICK_WINDOW_CLOSED,
    PIECE_GONE,
    PIECE_TAB_KEYS,
    PIECES_APPROVED,
    PIECES_FAILED,
    PIECES_UNAPPROVED,
    PRODUCT_GONE,
    PRODUCT_SEARCH_FROM,
    PRODUCTS_FAILED,
    PROFILE_ROUTE,
    PROMOTIONS_NEED_CONSENT,
    SEASONAL_EMPTY_CARD,
    SEASONAL_EMPTY_LINE,
    SEASONAL_LINE,
    SEND_AGAIN_LABEL,
    SEND_LABEL,
    SEND_MENU_LABEL,
    SENDING_LABEL,
    TEMPLATE_FILL_HINT,
    TEMPLATE_PICK_HINT,
    WINDOW_CLOSED_LINE,
    WINDOW_CLOSED_NOTICE,
    WINDOW_CLOSED_PILL,
    AgentVM,
    DirectionsVM,
    MediaResolution,
    MenuPreviewVM,
    MessageVM,
    OfferVM,
    OrderCardVM,
    PaymentCardVM,
    PaymentVM,
    PieceCardVM,
    ProductCardVM,
    SeasonalPickVM,
    TemplateChoiceVM,
    TemplateFieldVM,
    ThreadRowVM,
    UnsentItem,
    already_queued_toast,
    build_conversation,
    build_menu_preview,
    build_offer,
    build_order_card,
    build_payment,
    build_payment_cards,
    build_piece_cards,
    build_product_cards,
    build_template_choice,
    build_template_fields,
    build_thread_row,
    caption_count,
    caption_error,
    cart_details,
    composer_enabled,
    filter_products,
    is_food_business,
    media_control_for,
    merge_pages,
    mode_pill,
    number_settings_href,
    payment_confirm_title,
    payments_href,
    photo_refusal,
    pick_step_help,
    pick_step_title,
    pick_total_steps,
    pieces_in,
    preview_values,
    product_caption,
    refusal_message,
    resolution_after,
    seasonal_card_title,
    seasonal_pending_title,
    send_failed_message,
    silent_payment_toast,
    strip_payment_part,
    switched_chat_toast,
    template_fields_complete,
    unsent_payment_toast,
    validate_compose,
)
from .whatsapp_provider import numbers_for

logger = logging.getLogger(__name__)

_NO_SESSION = "No hay ninguna sesión de negocio activa. Vuelve a iniciar sesión."
_CONV_FAILED = "No se pudo cargar esta conversación. Vuelve a intentarlo en un momento."
_THREAD_GONE = "Esa conversación ya no está disponible en este número."
_NO_USER = (
    "No encontramos tu usuario en este negocio, así que no podemos firmar la respuesta. "
    "Pide al equipo de Qualify que lo revise."
)
_REJECTED = (
    "WhatsApp no acepta ese mensaje tal como está. Revisa la longitud del texto o de los botones."
)
_ACTION_FAILED = "No se pudo completar la acción. Vuelve a intentarlo en un momento."
_NO_ORDER = "Esta conversación ya no tiene un pedido confirmado."
_UNKNOWN_AGENT = "Esa persona ya no forma parte del equipo."
_QUEUED = "Tu mensaje sale en unos segundos."
_TEMPLATES_FAILED = (
    "No se pudieron cargar tus mensajes aprobados. Vuelve a intentarlo en un momento."
)
_TEMPLATE_GONE = "Ese mensaje ya no está aprobado. Elige otro."
_DISCONNECTED_REASON = "ese WhatsApp está desconectado."
_NEEDS_APPROVAL = SEND_FAILED_RETRY  # U3: one wording on both channels
_TOAST_MS = 4000
#: The «Sin asignar» item of the «Asignar» select.
UNASSIGNED = "__none__"

_DB_ERRORS = (SQLAlchemyError,)


def _inbox_list_restore_scroll() -> rx.event.EventHandler:
    """m-25029798: the chat beside the single list closed — the list gets its scroll
    back (imported here: `inbox_list_state` imports this module)."""
    from .inbox_list_state import InboxListState

    return InboxListState.restore_scroll


def _inbox_list_refresh() -> rx.event.EventHandler:
    """m-25029798: after an act on the chat, the single list beside it re-reads (its
    pills and its «Por responder» rule) — as after an act on an Instagram chat."""
    from .inbox_list_state import InboxListState

    return InboxListState.refresh


class _NoSession(Exception):
    """No business, login or ids to act on. Never a `PermissionError`: two backend
    refusals are (`ApprovalRequired`, `CapabilityUnavailable`) and must not read as «no
    session» (m-25027374)."""


#: m-25027374: refusals of the chat dispatcher (`inbox.dispatch`) that are not about the
#: session — caught before the generic `ValueError` («texto rechazado»).
_DISPATCH_REFUSALS = (NotAnInboxChannel, ActionNotSupported, DraftNotSupported)


def _zone(name: str) -> ZoneInfo:
    try:
        return ZoneInfo(name or "UTC")
    except (ZoneInfoNotFoundError, ValueError):
        return ZoneInfo("UTC")


def _uuid(value: str) -> UUID | None:
    try:
        return UUID(value)
    except (ValueError, TypeError):
        return None


# ======================================================================================
# The send panel (the composer's «+», m-24945888 / m-24955785): what one «Enviar»
# carries, and the call it makes
# ======================================================================================


_Event = rx.event.EventSpec | rx.event.EventHandler


def _marked_offer(gw: Any, tenant_id: UUID, brand_id: UUID) -> Any:
    """The marked offer for the «Tu oferta» badge on «Tus piezas» (blocking). A failure
    only costs the badge, never the list."""
    try:
        return gw.weekly_promotion(tenant_id, brand_id)
    except Exception as exc:  # noqa: BLE001
        logger.warning("whatsapp chats offer badge failed: %s", type(exc).__name__)
        return None


def _payment_status(gw: Any, tenant_id: UUID, connection: UUID, thread: UUID) -> tuple[Any, bool]:
    """The open chat's payment (blocking) and whether it was read: `(None, True)` is «no
    payment», `(None, False)` is «could not read» (the card then offers no charge hint)."""
    try:
        return gw.payment_status(tenant_id, connection, thread), True
    except ThreadNotFound:
        raise
    except Exception as exc:  # noqa: BLE001
        logger.warning("whatsapp chats payment status failed: %s", type(exc).__name__)
        return None, False


@dataclass(frozen=True)
class PickSend:
    """One «Enviar» of the picker, frozen when it is tapped. `session` is the picker's
    generation: a result that comes back after the drawer closed or the chat changed is
    discarded. `request_key` is the intent's — a retry reuses it, so it queues once."""

    session: int
    source: str
    thread_id: str
    connection_id: str
    request_key: str
    item_id: str = ""
    caption: str = ""
    #: The phone photo's server-side temp file (`stage_photo`), never its bytes.
    photo_path: str = ""
    photo_type: str = ""
    photo_name: str = ""
    as_text: bool = False
    #: m-24976895: a seasonal video may carry a caption; a sticker never.
    caption_allowed: bool = True
    #: m-25453522: the phone photo's hash, made where it was staged (`pick_about`).
    photo_hash: str = ""


def call_pick(
    gw: Any, plan: PickSend, tenant: UUID, connection: UUID, thread: UUID, user: UUID
) -> UUID:
    """The gateway call for one `PickSend` (blocking: run it in a thread)."""
    caption = plan.caption.strip()
    key = plan.request_key
    if plan.source == PICK_PRODUCTS:
        return gw.send_product(
            tenant, connection, thread, user, UUID(plan.item_id), caption, request_key=key
        )
    if plan.source in (PICK_PIECES, PICK_OFFER):
        # «Tu oferta» is the marked piece through the same send (m-24945889 §2)
        return gw.send_piece(
            tenant, connection, thread, user, UUID(plan.item_id), caption, request_key=key
        )
    if plan.source == PICK_DIRECTIONS:
        return gw.send_directions(tenant, connection, thread, user, request_key=key)
    if plan.source == PICK_SEASONAL:
        # a sticker goes alone (no text); a video may carry the owner's caption
        return gw.send_seasonal_media(
            tenant,
            connection,
            thread,
            user,
            UUID(plan.item_id),
            # NEVER a caption with a sticker: the backend refuses it (it does not drop it)
            (caption or None) if plan.caption_allowed else None,
            request_key=key,
        )
    if plan.source == PICK_MENU:
        return gw.send_menu_list(tenant, connection, thread, user, request_key=key)
    if plan.source == PICK_PAYMENTS:
        return gw.send_payment_method(
            tenant, connection, thread, user, UUID(plan.item_id), request_key=key
        )
    try:
        content = Path(plan.photo_path).read_bytes() if plan.photo_path else b""
    except OSError as exc:  # the temp file went away: the owner picks it again
        raise AttachmentRefused("unreadable") from exc
    return gw.send_photo(
        tenant,
        connection,
        thread,
        user,
        content,
        plan.photo_type,
        plan.photo_name,
        caption,
        request_key=key,
    )


def pick_send_error(exc: BaseException, plan: PickSend) -> str:
    """The owner's words for a refused or failed send (never the exception's text)."""
    if isinstance(exc, WindowClosed):
        return PICK_WINDOW_CLOSED
    if isinstance(exc, AccountDisconnected):
        return ACCOUNT_BLOCKED_NOTICE
    if isinstance(exc, AttachmentRefused):
        return refusal_message(exc.reason, plan.source)
    if isinstance(exc, ProductNotFound):
        return PRODUCT_GONE
    if isinstance(exc, PieceNotFound):
        return PIECE_GONE
    if isinstance(exc, PaymentMethodNotFound):
        return PAYMENT_GONE
    if isinstance(exc, ThreadNotFound):
        return _THREAD_GONE
    if type(exc).__name__ == "SeasonalSendRefused":
        # the send module's own Spanish line (not found, archived, caption, weight…)
        return str(getattr(exc, "message", "")) or send_failed_message(plan.source)
    return send_failed_message(plan.source, as_text=plan.as_text)


#: A drawer's error as the reason said away from it (m-25422579).
_AWAY_REASONS = {
    _NO_SESSION: "tu sesión se cerró. Vuelve a iniciar sesión.",
    _NO_USER: (
        "no encontramos tu usuario en este negocio. Pide al equipo de Qualify que lo revise."
    ),
    _REJECTED: "WhatsApp no acepta ese mensaje tal como estaba.",
    PICK_WINDOW_CLOSED: (
        "pasaron más de 24 horas desde su último mensaje. "
        "Envíale un mensaje aprobado desde su chat."
    ),
    PAYMENT_WINDOW_CLOSED: "pasaron más de 24 horas desde su último mensaje.",
    ACCOUNT_BLOCKED_NOTICE: (
        "ese WhatsApp está desconectado. Avisa al equipo de Qualify desde Tus redes."
    ),
    MENU_EMPTY: "tu menú está vacío. Agrega productos para poder enviarlo.",
    PAYMENT_DISCONNECTED_NOTICE: "ese WhatsApp está desconectado.",
    NO_PERMISSION_NOTICE: ("esa persona todavía no te ha escrito ni aceptó recibir tus mensajes."),
    PROMOTIONS_NEED_CONSENT: (
        "para enviarle promociones, esa persona tiene que aceptar recibirlas."
    ),
    TEMPLATE_FILL_HINT: "faltan datos del mensaje. Complétalos desde su chat.",
}


def _away_reason(error: str) -> str:
    """A drawer's error as the reason inside an off-screen toast."""
    reason = _AWAY_REASONS.get(error, "")
    if not reason:
        reason = f"Ese {error[5:]}" if error.startswith("Este ") else error
        if not reason.startswith("WhatsApp"):
            reason = reason[:1].lower() + reason[1:]
    return reason


def drawer_lost_toast(chat: str, subject: str, error: str, *, unknown: bool) -> str:
    """What did not go from a drawer whose chat is off screen, or which is gone."""
    if unknown:
        return switched_chat_toast(chat, typed=False, subject=subject, unconfirmed=True)
    return switched_chat_toast(chat, typed=False, subject=subject, reason=_away_reason(error))


#: The phone photo's preview: a small JPEG in a data URL, so the browser never needs a
#: public address for a photo that is not sent yet. The photo itself waits in a private
#: temp file (`stage_photo`): up to 15 MB would otherwise ride in the state on every event.
_PREVIEW_SIDE = 640
_PHOTO_DIR = Path(tempfile.gettempdir()) / "qualify-wa-photos"


def send_about(*parts: object) -> str:
    """What a drawer's send is about, to know a later one is the same thing: a hash, as the
    parts are the owner's text."""
    return hashlib.sha256(json.dumps(parts, sort_keys=True).encode()).hexdigest()


def pick_about(plan: PickSend) -> str:
    """`send_about` of one «+» send, with the caption that goes with it. A photo is its
    bytes (`photo_hash`): each pick of it gets a new temp file."""
    caption = plan.caption.strip() if plan.caption_allowed else ""
    return send_about(plan.source, plan.item_id, plan.photo_hash, caption, plan.as_text)


class _KeyUnread(RuntimeError):
    """What became of an earlier try's key could not be read: nothing is sent (m-25453522)."""


class PhotoTooLarge(ValueError):
    """More pixels than `MAX_PHOTO_PIXELS`: refused from the header, before decoding."""


def photo_preview(content: bytes) -> str:
    """The preview, with the backend's decompression-bomb guard: the header's size is
    checked before any pixel is decoded, and `draft`/`thumbnail` shrink before `convert`."""
    from PIL import Image  # noqa: PLC0415 — Pillow is the catalog's dependency already

    with Image.open(io.BytesIO(content)) as image:
        width, height = image.size
        if width * height > MAX_PHOTO_PIXELS:
            raise PhotoTooLarge(f"{width}x{height}")
        image.draft("RGB", (_PREVIEW_SIDE, _PREVIEW_SIDE))
        image.thumbnail((_PREVIEW_SIDE, _PREVIEW_SIDE))
        small = image.convert("RGB")
        out = io.BytesIO()
        small.save(out, format="JPEG", quality=80)
    return "data:image/jpeg;base64," + base64.b64encode(out.getvalue()).decode("ascii")


def stage_photo(content: bytes) -> tuple[str, str]:
    """(temp file path, preview). The file is the owner's only (0600, in a 0700 dir)."""
    preview = photo_preview(content)
    _PHOTO_DIR.mkdir(mode=0o700, exist_ok=True)
    _PHOTO_DIR.chmod(0o700)  # `mkdir` leaves an existing folder's mode as it was
    fd, path = tempfile.mkstemp(dir=_PHOTO_DIR, suffix=".img")
    with os.fdopen(fd, "wb") as handle:
        handle.write(content)
    return path, preview


def stage_pick_photo(content: bytes) -> tuple[str, str, str]:
    """`stage_photo`, plus the photo's hash for `pick_about` (blocking: run it in a thread)."""
    path, preview = stage_photo(content)
    return path, preview, hashlib.sha256(content).hexdigest()


def discard_photo(path: str) -> None:
    if path:
        Path(path).unlink(missing_ok=True)


class WhatsAppChatsState(rx.State):
    """State of the open WhatsApp chat in «Por responder»."""

    #: The business's members a chat can be assigned to (read once, with the first chat).
    agents: list[AgentVM] = []

    # -- conversation (m-25029798: open beside the single list of «Por responder») -------
    open_thread_id: str = ""
    #: m-25029799: the open chat's own row (`Conversation.summary`, re-read with every
    #: conversation read) — what its header draws. WhatsApp's own list is gone.
    thread_row: ThreadRowVM = EMPTY_THREAD
    #: m-25029798: the open chat's own address in «Por responder» (with the list's view)
    #: and its number — the way back and the number of «Tu número» links from the chat.
    chat_return_href: str = ""
    chat_account: str = ""
    messages: list[MessageVM] = []
    order: OrderCardVM = EMPTY_ORDER
    has_more: bool = False
    conv_loaded_for: str = ""
    conv_loading_for: str = ""
    loading_older: bool = False
    conv_error: str = ""

    # -- composer and actions -----------------------------------------------------------
    compose_mode: str = COMPOSE_TEXT
    draft_text: str = ""
    button_1: str = ""
    button_2: str = ""
    button_3: str = ""
    sending: bool = False
    acting: str = ""
    banner: str = ""
    banner_tone: str = "info"

    # -- media lightbox (an image's fresh URL; "" = closed) -----------------------------
    lightbox_url: str = ""
    #: Whether the picture in the lightbox is one the business sent (its title says so).
    lightbox_sent: bool = False
    #: The menu messages whose options are all shown («Ver las N opciones más»).
    expanded_options: list[str] = []

    # -- approved message from an expired chat (m-24848535) -----------------------------
    tpl_open: bool = False
    flow_ready: bool = False
    tpl_loading: bool = False
    tpl_error: str = ""
    tpl_choices: list[TemplateChoiceVM] = []
    tpl_selected: str = ""
    #: Step 2 of the drawer («Completa y revisa») is showing; «Atrás» goes back to the
    #: list keeping the choice and what was typed.
    tpl_reviewing: bool = False
    tpl_fields: list[TemplateFieldVM] = []
    tpl_preview: str = ""
    tpl_promotions_blocked: bool = False
    tpl_consent_id: str = ""
    tpl_has_followups: bool = True
    tpl_no_permission: bool = False
    tpl_sending: bool = False

    # -- the send panel («+», m-24945888 / m-24955785) -------------------------------
    pick_open: bool = False
    pick_step: int = 1
    pick_source: str = ""
    pick_loading: bool = False
    #: A list that could not be read (shown with «Reintentar»).
    pick_error: str = ""
    pick_products: list[ProductCardVM] = []
    pick_products_loaded: bool = False
    pick_query: str = ""
    pick_pieces: list[PieceCardVM] = []
    pick_pieces_loaded: bool = False
    pick_piece_tab: str = PIECES_APPROVED
    pick_menu: MenuPreviewVM = EMPTY_MENU
    #: m-24945889: «Tu oferta» (the marked piece) and «Cómo llegar» (pin or address).
    pick_offer: OfferVM = EMPTY_OFFER
    pick_directions: DirectionsVM = EMPTY_DIRECTIONS
    #: m-24976895: the brand's APPROVED stickers and videos (the third «¿De dónde?» card).
    pick_seasonal: list[SeasonalPickVM] = []
    pick_seasonal_loaded: bool = False
    #: m-24986801 §4: with nothing approved, how many wait for the owner's approval
    #: (0 = none, or it could not be read: the empty state then offers creating them).
    pick_seasonal_pending: int = 0
    #: The list (or the waiting count) could not be read: the step says so and offers
    #: «Reintentar» — never «Aún no tienes», which may be false and leads to paying.
    pick_seasonal_failed: bool = False
    pick_seasonal_tab: str = "sticker"
    #: m-24955648 — «Formas de pago»: the offered methods and the card's caption.
    pick_payments: list[PaymentCardVM] = []
    pick_payments_loaded: bool = False
    pick_payment_caption: str = ""
    pick_payment_loading: bool = False
    #: The open chat's payment (pill, «Paga con: …», «Pago recibido»).
    payment: PaymentVM = EMPTY_PAYMENT
    _payment_raw: Any = None
    #: m-25018684: the last payment read failed — «no payment» is not known.
    _payment_unread: bool = False
    pay_confirm_open: bool = False
    pay_message: str = ""
    pay_error: str = ""
    #: The message cannot go out (window closed, or the number disconnected): only
    #: «Marcar pagado sin avisar».
    pay_window_closed: bool = False
    _pay_disconnected: bool = False
    pay_busy: bool = False
    _pay_thread: str = ""
    _pay_request_key: str = ""
    pick_selected: str = ""
    pick_caption: str = ""
    pick_photo_preview: str = ""
    pick_photo_name: str = ""
    pick_photo_error: str = ""
    pick_sending: bool = False
    #: Why the last «Enviar» did not go (above the button; what was written is kept).
    pick_send_error: str = ""
    #: m-25453522: the notice above is this panel's send that just failed («Reintentar»).
    pick_send_failed: bool = False
    #: The 24 h closed while choosing: the drawer offers «Enviar un mensaje aprobado».
    pick_window_closed: bool = False

    # -- backend only -------------------------------------------------------------------
    _connection_id: str = ""
    #: m-25029798: the chat asked for (a row of the single list, or its address), until
    #: `_open_pending` has checked its number is this business's; whether opening it
    #: writes the address (a tap) or not (the address asked for it); whether that
    #: address replaces the one on screen (another chat was open beside the list).
    _pending_connection: str = ""
    _pending_thread: str = ""
    _pending_writes: bool = False
    _replace_url: bool = False
    _zone_name: str = ""
    #: The business `_zone_name` and `agents` were read for (m-25029799 review).
    _context_tenant: str = ""
    _user_id: str = ""
    _records: list[MessageRecord] = []
    _unsent: list[UnsentItem] = []
    _order_raw: Any = None
    _stock_checks: Any = None
    #: «Confirmar pedido» was refused: said next to the button (and on top of the chat).
    confirm_error: str = ""
    _confirm_error_order: str | None = None
    #: m-25192038: «Pedido listo» already went out for this order → the button resends.
    order_ready_sent: bool = False
    # m-25018684: the archived orders and the wamids of the carts still on record.
    _previous_orders_raw: Any = ()
    _cart_ids: Any = frozenset()
    _refreshing: bool = False
    # message id → what the media locator answered (URL + expiry, or the failure code).
    _media: dict[str, MediaResolution] = {}
    _media_loading: list[str] = []
    # Founder's report 2026-11-30: bubble id → the viewing path of a sent sticker /
    # photo / video (`ChatsGateway.resolve_sent_media`), never built in the browser.
    _sent_media: dict[str, SentMedia] = {}
    # The service's options (with each template's components) and the values typed so
    # far; the request key of the «Enviar» intent, reused by a retry so it queues once.
    _tpl_options: list[TemplateOption] = []
    _tpl_values: dict[str, str] = {}
    _tpl_request_key: str = ""
    #: Chats whose approved message went: until it is asked for again with its button, an
    #: address (the browser's «adelante», a reload) never reopens the panel on them.
    _tpl_sent_threads: set[str] = set()
    # The picker's generation (bumped on every open and close), the chat it opened on,
    # the «Enviar» intent's key, and what the number's business is (read once per number).
    _pick_session: int = mark_field()
    _pick_thread: str = ""
    _pick_request_key: str = ""
    #: m-25407367: the request key of the «Enviar» in the box, and what it was minted for.
    #: A retry after a failure reuses it, so it queues once.
    _send_key: str = ""
    _send_content: str = ""
    #: m-25419953: the unsent text of every chat that is not on screen (`chat_drafts`),
    #: the chats this tab has had open (a late keystroke may only name one of them) and
    #: what was last sent from each, until it is opened again.
    _drafts: dict[str, SavedDraft] = {}
    _opened_chats: set[str] = set()
    _sent_texts: dict[str, str] = {}
    #: m-25419953: chats to warn about when opened again (an unconfirmed send that carried
    #: buttons, or failed with its chat off screen); the chat whose restored text is still
    #: to be brought into view; a toast a read leaves for its caller.
    _unconfirmed: set[str] = set()
    #: m-25422579: the same for a drawer's send; apart, as a closed chat cannot clear the
    #: composer's with a send of its own. Said once.
    _unconfirmed_drawers: set[str] = set()
    #: Request keys of drawer sends that ended unknown, by chat: only a retry of that same
    #: send proves anything. True once the chat warns about it (off screen); False while
    #: only its drawer said it.
    _drawer_doubts: dict[str, dict[str, bool]] = {}
    #: The approved message behind each request key in doubt there.
    _doubt_templates: dict[str, str] = {}
    #: m-25453522: chat key → what a «+» or approved-message send in flight or unconfirmed
    #: was about → [its request key, source, when, doubt]. Trying the same again asks what
    #: became of that key, so closing the panel cannot make the customer get it twice
    #: (`whatsapp_send_doubts`).
    _send_doubts: dict[str, dict[str, list[str]]] = {}
    #: m-25453522: keys a second try saw queued (or queued itself): an earlier one still out
    #: has nothing left to warn of if its answer is lost.
    _queued_keys: frozenset[str] = frozenset()
    #: m-25422579: what the chat's «no se envió» banner from a drawer is about, and its
    #: text: it goes once every one of them has gone ("" is one that cannot be told apart).
    _refused: tuple[frozenset[str], str] = (frozenset(), "")
    _restored: str = ""
    _toast_due: str = ""
    #: The chat of the send that has `sending` taken.
    _sending_chat: str = ""
    #: m-25408095: the page was left with this chat open. It is not on screen (and keeps
    #: what was being written) until the address asks for it again or it is tapped.
    _away: bool = False
    #: The owner has opened, closed or left a chat since the newest entry (`follow_address`).
    _acted: bool = False
    _pick_scope_for: str = ""
    _pick_brand: str = ""
    _pick_food: bool = False
    # Where the phone photo waits (a temp file; the browser gets `pick_photo_preview`).
    _pick_photo_path: str = ""
    _pick_photo_type: str = ""
    _pick_photo_hash: str = ""

    # ==================================================================================
    # Computed vars
    # ==================================================================================

    @rx.var
    def payments_change_href(self) -> str:
        """«Cambiar estos datos» from the picker: Formas de pago, with the way back to
        this conversation (m-24971198)."""
        if not self.open_thread_id:
            return payments_href()
        back, account = self.chat_return_href, self.chat_account
        if not back:  # opened before the address was known: rebuilt from the ids
            back = inbox_chat_href(self._connection_id, self.open_thread_id)
            account = self._connection_id
        return payments_href(back, account=account)

    @rx.var
    def products_add_href(self) -> str:
        """«Agregar un producto» with the way back to this chat (`?volver=`, m-25143229
        U3; the catalog's «Volver a tus chats»)."""
        back = self.chat_return_href
        if not back and self.open_thread_id:
            back = inbox_chat_href(self._connection_id, self.open_thread_id)
        return new_product_href(back)

    @rx.var
    def opening_thread_id(self) -> str:
        """The chat asked for, while its number is being checked (`inbox_tap`)."""
        return self._pending_thread

    @rx.var
    def has_open_thread(self) -> bool:
        return self.open_thread_id != "" and not self._away

    @rx.var
    def open_thread(self) -> ThreadRowVM:
        """The open chat's row, once its conversation was read (else an empty one)."""
        if self.open_thread_id and self.thread_row.thread_id == self.open_thread_id:
            return self.thread_row
        return EMPTY_THREAD

    @rx.var
    def conv_ready(self) -> bool:
        return self.open_thread_id != "" and self.conv_loaded_for == self.open_thread_id

    @rx.var
    def show_assign(self) -> bool:
        """m-25027371: «Asignar» in «⋯» only with more than one person with access."""
        return show_assign(len(self.agents))

    @rx.var
    def order_strip_label(self) -> str:
        """m-25027371: the folded order — «Pedido · 3 productos · $45.000 COP», plus the
        payment only when the header shows none and something waits behind the fold."""
        return order_strip_label(
            self.order.items_label,
            self.order.total_label + self.order.total_suffix,
            strip_payment_part(self.payment),
            ORDER_WAITS if self.order.confirm_key else "",
        )

    @rx.var
    def can_compose(self) -> bool:
        return composer_enabled(
            self.open_thread.window_open,
            self.open_thread_id != "",
            self.open_thread.account_ok,
        )

    @rx.var
    def account_blocked_notice(self) -> str:
        """m-25407368: why nothing can be written when the number is disconnected."""
        if self.open_thread_id and not self.open_thread.account_ok:
            return ACCOUNT_BLOCKED_NOTICE
        return ""

    @rx.var
    def compose_error(self) -> str:
        return validate_compose(
            self.compose_mode, self.draft_text, [self.button_1, self.button_2, self.button_3]
        )

    @rx.var
    def compose_hint(self) -> str:
        """The validation message, shown only once the person started filling the
        Botones form (an empty text box needs no scolding: «Enviar» is off)."""
        if self.compose_mode == COMPOSE_TEXT:
            return ""
        touched = any(v.strip() for v in (self.button_1, self.button_2, self.button_3))
        return self.compose_error if touched else ""

    @rx.var
    def button_counts(self) -> list[str]:
        return [
            f"{len(b.strip())}/{MAX_BUTTON_TITLE_CHARS}"
            for b in (self.button_1, self.button_2, self.button_3)
        ]

    @rx.var
    def window_closed_notice(self) -> str:
        if self.open_thread_id and not self.open_thread.window_open:
            return WINDOW_CLOSED_NOTICE
        return ""

    @rx.var
    def show_send_approved(self) -> bool:
        """The expired chat's way out: «Enviar un mensaje aprobado» (m-24848535)."""
        return self.open_thread_id != "" and not self.open_thread.window_open

    @rx.var
    def tpl_hint(self) -> str:
        if self.tpl_no_permission or not self.open_thread.account_ok:
            return ""
        if not self.tpl_selected or not self.tpl_reviewing:
            return TEMPLATE_PICK_HINT if self.tpl_choices else ""
        return "" if template_fields_complete(self.tpl_fields) else TEMPLATE_FILL_HINT

    @rx.var
    def tpl_send_label(self) -> str:
        return SEND_AGAIN_LABEL if self.tpl_error == ALREADY_QUEUED_NOTICE else SEND_LABEL

    @rx.var
    def can_send_template(self) -> bool:
        return (
            self.tpl_selected != ""
            and self.tpl_reviewing
            and not self.tpl_sending
            and self.open_thread.account_ok
            and template_fields_complete(self.tpl_fields)
        )

    # ==================================================================================
    # Plumbing
    # ==================================================================================

    async def _tenant(self) -> UUID | None:
        auth = await self.get_state(AuthState)
        return tenant_uuid(auth.session_tenant_id) if auth.session_tenant_id else None

    async def _login(self) -> UUID | None:
        """The session's login (server-side, `AuthState._auth_user_id`), for
        `acting_login`: the send services then check, fresh, that this login is still a
        member of the business (ADR 43 S5) — as ads and connections do (m-25027374)."""
        auth = await self.get_state(AuthState)
        return _uuid(auth._auth_user_id) if auth._auth_user_id else None

    def _now(self) -> datetime:
        return datetime.now(UTC)

    def _reset_conversation(self) -> None:
        self._away = False
        self.messages = []
        self.order = EMPTY_ORDER
        self.has_more = False
        self.conv_loaded_for = ""
        self.conv_loading_for = ""
        self.loading_older = False
        self.conv_error = ""
        self._records = []
        self._unsent = []
        self._sent_media = {}
        self.expanded_options = []
        self._order_raw = None
        self._stock_checks = None
        self.confirm_error = ""
        self.order_ready_sent = False
        self._previous_orders_raw = ()
        self._cart_ids = frozenset()
        self._payment_raw = None
        self._payment_unread = False
        self.payment = EMPTY_PAYMENT
        self._reset_payment_confirm()
        self._media = {}
        self._media_loading = []
        self.lightbox_url = ""
        self._reset_composer()
        self._reset_templates()
        self._reset_picker()
        self.banner = ""
        self._refused = (frozenset(), "")

    def _reset_templates(self) -> None:
        self.tpl_open = False
        self.tpl_loading = False
        self.tpl_error = ""
        self.tpl_choices = []
        self.tpl_promotions_blocked = False
        self.tpl_consent_id = ""
        self.tpl_has_followups = True
        self.tpl_no_permission = False
        self.tpl_sending = False
        self._tpl_options = []
        self._clear_template_choice()

    def _clear_template_choice(self) -> None:
        self.tpl_selected = ""
        self.tpl_reviewing = False
        self.tpl_fields = []
        self.tpl_preview = ""
        self._tpl_values = {}
        self._tpl_request_key = ""

    def _tpl_option(self, template_id: str) -> TemplateOption | None:
        return next((o for o in self._tpl_options if str(o.template_id) == template_id), None)

    def _render_template_choice(self) -> None:
        option = self._tpl_option(self.tpl_selected)
        if option is None:
            self._clear_template_choice()
            return
        self.tpl_fields = build_template_fields(
            option.variables, self._tpl_values, variable_examples(option.components)
        )
        self.tpl_preview = render_preview(
            option.components, preview_values(option.variables, self._tpl_values)
        )

    def _apply_template_options(self, options: TemplateReplyOptions) -> None:
        self._tpl_options = list(options.options)
        self.tpl_choices = [
            build_template_choice(
                o, render_preview(o.components, preview_values(o.variables, o.prefill))
            )
            for o in options.options
        ]
        self.tpl_promotions_blocked = options.promotions_blocked
        consent = options.consent_request
        self.tpl_consent_id = str(consent.template_id) if consent is not None else ""
        self.tpl_has_followups = options.has_followups
        self.tpl_no_permission = options.permission.value == "none"
        if self._tpl_option(self.tpl_selected) is None:
            self._keep_template_doubt(self.draft_chat)
            self._clear_template_choice()
        else:
            self._render_template_choice()

    def _reset_composer(self) -> None:
        self.draft_text = ""
        self.button_1 = self.button_2 = self.button_3 = ""
        self._send_key = self._send_content = ""

    def _render_conversation(self) -> None:
        zone = _zone(self._zone_name)
        now = self._now()
        previous = tuple(self._previous_orders_raw or ())
        self.messages = build_conversation(
            self._records,
            self._unsent,
            now=now,
            zone=zone,
            media=self._media,
            loading=self._media_loading,
            carts=cart_details(self._order_raw, previous, self._cart_ids or ()),
            sent_media=self._sent_media,
            account_ok=self.open_thread.account_ok,
        )
        self.order = build_order_card(
            self._order_raw,
            now=now,
            zone=zone,
            previous=previous,
            has_payment=self._payment_raw is not None or self._payment_unread,
            stock=self._stock_checks,
        )
        # A refusal is about one order: gone once that order is replaced or confirmed.
        same = self._order_raw and self._order_raw.source_message_id == self._confirm_error_order
        if not (same and self.order.confirm_key):
            self.confirm_error = ""
        self.payment = build_payment(
            self._payment_raw, now=now, zone=zone, agents={a.user_id: a for a in self.agents}
        )

    def _change_row(self, thread_id: str, **changes: Any) -> None:
        """What an act changed, on the open chat's row before the refresh confirms it."""
        if self.thread_row.thread_id == thread_id:
            self.thread_row = dataclasses.replace(self.thread_row, **changes)

    def _mark_paused(self, thread_id: str, paused: bool) -> None:
        label, tone = mode_pill(paused)
        self._change_row(
            thread_id,
            automation_paused=paused,
            mode_label=label,
            mode_tone=tone,
            proof_label="",  # taken or given back: no longer waiting for a person
        )

    def _mark_disconnected(self, thread_id: str) -> None:
        """A refused send says so at once: the refresh may be skipped (one in flight) or
        fail in silence (m-25407368)."""
        self._change_row(
            thread_id,
            account_ok=False,
            window_line=DISCONNECTED_LINE,
            window_line_tone="warn",
        )

    def _set_banner(self, message: str, tone: str) -> None:
        self.banner, self.banner_tone = message, tone

    # ==================================================================================
    # Number and closing
    # ==================================================================================

    @rx.var
    def unsent_previews(self) -> dict[str, str]:
        """m-25419953: «Sin enviar: …» of each chat's row in «Por responder». Not for a
        send in flight or unconfirmed: that text may already have gone."""
        sending = self._sending_chat if self.sending else ""
        return preview_lines(self._drafts, hidden={*self._unconfirmed, sending})

    @rx.var
    def draft_chat(self) -> str:
        """The chat the reply box is typing in (m-25419953)."""
        return chat_key(self._connection_id, self.open_thread_id)

    def _change_chat(self, connection_id: str, thread_id: str) -> None:
        """The one place the open chat (or number) changes (m-25419953): what is in the
        box is saved under the chat it was typed in BEFORE the ids move, and the new
        chat gets its own back."""
        old = chat_key(self._connection_id, self.open_thread_id)
        self._keep_template_doubt(old)
        self._drafts = with_draft(
            self._drafts,
            old,
            SavedDraft(
                text=self.draft_text,
                send_key=self._send_key,
                send_content=self._send_content,
            ),
        )
        self._connection_id = connection_id
        self.open_thread_id = thread_id
        self._reset_conversation()
        key = chat_key(connection_id, thread_id)
        self._opened_chats = self._opened_chats | ({old, key} - {""})
        self._sent_texts = {k: v for k, v in self._sent_texts.items() if k != key}
        saved = self._drafts.get(key)
        self._restored = key if saved else ""
        if saved is None:
            return
        self._drafts = without_draft(self._drafts, key)
        self.draft_text = saved.text
        self._send_key, self._send_content = saved.send_key, saved.send_content

    def _keep_template_doubt(self, key: str) -> None:
        """The choice of an unconfirmed approved message is about to be dropped, and its
        request key with it: if only its panel has said so, the chat warns on return
        (m-25422579)."""
        doubts = self._drawer_doubts.get(key, {})
        if doubts.get(self._tpl_request_key) is False:
            doubts = {**doubts, self._tpl_request_key: True}
            self._drawer_doubts = {**self._drawer_doubts, key: doubts}
            self._unconfirmed_drawers = self._unconfirmed_drawers | {key}

    def _forget_chat(self, key: str) -> None:
        """A chat that no longer exists (m-25419953): its text goes with it."""
        self._drafts = without_draft(self._drafts, key)
        self._opened_chats = self._opened_chats - {key}
        self._unconfirmed = self._unconfirmed - {key}
        self._unconfirmed_drawers = self._unconfirmed_drawers - {key}
        self._drawer_doubts = {k: v for k, v in self._drawer_doubts.items() if k != key}
        self._send_doubts = send_doubts.forget_chat(self._send_doubts, key)

    def _knows(self, key: str) -> bool:
        """m-25419953: a chat this tab still has (not one from before a logout)."""
        return key in self._opened_chats or key == self.draft_chat

    def _mark_unconfirmed(self, key: str) -> None:
        if self._knows(key):
            self._unconfirmed = self._unconfirmed | {key}

    def _take_toast(self) -> rx.event.EventSpec | None:
        message, self._toast_due = self._toast_due, ""
        return rx.toast.warning(message, duration=_TOAST_MS) if message else None

    def _unhide(self) -> None:
        """The hidden chat is back on screen: its unconfirmed warning too, as
        `load_conversation` shows it."""
        if not self._away:
            return
        self._away = False
        busy = self.sending and self._sending_chat == self.draft_chat
        if self.draft_chat in self._unconfirmed and not busy and not self.banner:
            self._set_banner(UNCONFIRMED_NOTICE, "warn")
        self._warn_drawer_doubt()

    def _close_here(self) -> None:
        """The open chat closes, no address written (the caller says where to go)."""
        self._change_chat(self._connection_id, "")
        self.chat_return_href = self.chat_account = ""

    # ==================================================================================
    # Conversation
    # ==================================================================================

    def _view(self) -> dict[str, str]:
        """The single list's `?filtro=` / `?canal=` on screen, kept on the chat
        addresses this pane writes (as Instagram's), so «atrás» and a reload keep it."""
        try:
            return list_view(self.router.url.query_parameters)
        except AttributeError:
            return {}

    @rx.event
    def open_from_inbox(
        self, connection_id: str, thread_id: str, replace: bool = False
    ) -> rx.event.EventSpec | None:
        """m-25029798: a WhatsApp row of the single list of «Por responder» — its chat
        opens in the pane beside the list, at its own address (`replace`: another chat
        was open there, its address is replaced). The number is checked to be this
        business's before anything is read (`_open_pending`). The chat already open and
        loaded stays as it is, reply included (m-25407369); only its address is put back
        (a filter change leaves it out). A hidden one (m-25408095) comes back through the
        number check, as any other."""
        connection = uuid_param({"cuenta": connection_id}, "cuenta")
        thread = uuid_param({"chat": thread_id}, "chat")
        if not connection or not thread:
            return None
        self._acted = True
        if (
            not self._away
            and thread == self.open_thread_id == self.conv_loaded_for
            and connection == self._connection_id
            and not self.conv_error
        ):
            # The last tap wins: another chat's number check opens nothing.
            self._pending_connection = self._pending_thread = ""
            self._pending_writes = self._replace_url = False
            href = inbox_chat_href(connection, thread, view=self._view())
            self.chat_return_href, self.chat_account = href, connection
            return rx.call_script(replace_url_script(href))
        self._pending_connection, self._pending_thread = connection, thread
        self._pending_writes = True
        self._replace_url = replace is True
        return WhatsAppChatsState.open_pending

    @rx.event
    async def restore_inbox_address(
        self,
    ) -> list[rx.event.EventSpec | rx.event.EventHandler] | rx.event.EventHandler | None:
        """«Por responder» › «Mensajes» entry, a reload and every «atrás» (m-25029798):
        the address decides. Its chat open already → only its drawers follow the address;
        another `cuenta` + `chat` → checked and opened (an Instagram account's or another
        business's opens nothing here); none → the open chat closes and the list gets its
        scroll back. It runs after the entry, so once the owner has opened, closed or left a
        chat since `follow_address` it does nothing: that tap wins over the address."""
        if self._acted:
            return None
        params = self.router.url.query_parameters
        connection, thread = uuid_param(params, "cuenta"), uuid_param(params, "chat")
        if thread and thread == self.open_thread_id and connection == self._connection_id:
            self._unhide()
            return [WhatsAppChatsState.restore_flow, WhatsAppChatsState.restore_picker]
        was_open = self.open_thread_id != ""
        if was_open:
            self._close_here()
        if not connection or not thread:
            self._pending_connection = self._pending_thread = ""
            return _inbox_list_restore_scroll() if was_open else None
        if await self._instagram_owns(connection):
            # An Instagram chat's address (its pane opens it): no number to check.
            self._pending_connection = self._pending_thread = ""
            return None
        self._pending_connection, self._pending_thread = connection, thread
        self._pending_writes = False
        self._replace_url = False
        return WhatsAppChatsState.open_pending

    async def _instagram_owns(self, connection_id: str) -> bool:
        """`cuenta` is one of the business's Instagram accounts ALREADY read by the
        Instagram pane (a reload may not have read them yet: then the number check runs
        and finds nothing)."""
        from .conversations_state import ConversationsState

        instagram = await self.get_state(ConversationsState)
        return connection_id in {a.connection_id for a in instagram.accounts}

    def follow_address(self, params: Mapping[str, object]) -> None:
        """An entry of `/responder` (a tab change and the menu included, which unmount
        nothing): a chat its address does not ask for leaves the screen in that same
        response, and the one it asks for is back on it (m-25408095)."""
        self._acted = False
        self._pending_connection = self._pending_thread = ""  # a tap still being checked
        self._pending_writes = self._replace_url = False
        asked = (uuid_param(params, "cuenta"), uuid_param(params, "chat"))
        if self.open_thread_id != "" and asked != (self._connection_id, self.open_thread_id):
            self._away = True
            # Its drawer remounts on the way back: no history step until `restore_flow`.
            self.flow_ready = False
        else:
            self._unhide()
        if not flow_param(params, "mensaje-chat", 2):
            # Here, with the history ack: left to `restore_flow`, chained after it, the
            # panel's step marker wrote its address back and «atrás» took two presses.
            self.tpl_open = False
            self.flow_ready = False

    def leave_screen(self) -> None:
        """The page was left: the open chat is hidden and a tap still being checked is
        dropped, so it never opens (or writes its address) over another page."""
        self._away = self.open_thread_id != ""
        self.flow_ready = False
        self._acted = True
        self._pending_connection = self._pending_thread = ""
        self._pending_writes = self._replace_url = False

    @rx.event(background=True)
    async def open_pending(self) -> AsyncIterator[rx.event.EventSpec | rx.event.EventHandler]:
        """The chat asked for, once its number is one of this business's WhatsApp numbers
        (`numbers_for`, read under the session's tenant): anything else opens nothing.
        `_owned` then scopes the chat to that number on every read (a chat of another
        number or business is «ya no está disponible»)."""
        async with self:
            connection_id, thread_id = self._pending_connection, self._pending_thread
            tenant_id = await self._tenant()
            if not connection_id or not thread_id or tenant_id is None:
                self._pending_connection = self._pending_thread = ""
                return
        try:
            numbers = await asyncio.to_thread(numbers_for, tenant_id)
        except _DB_ERRORS as exc:
            logger.error("whatsapp chats numbers failed: %s", type(exc).__name__)
            async with self:
                if (self._pending_connection, self._pending_thread) != (connection_id, thread_id):
                    return
                self._pending_connection = self._pending_thread = ""
                self._set_banner(_CONV_FAILED, "error")
                tapped, self._pending_writes = self._pending_writes, False
                self._replace_url = False
                # A tap: the chat it replaced (Instagram's) already gave way — the address
                # says the list again, not a chat that is not on screen.
                back = inbox_chat_href(view=self._view()) if tapped else ""
            if back:
                yield rx.call_script(replace_url_script(back))
            return
        async with self:
            if (self._pending_connection, self._pending_thread) != (connection_id, thread_id):
                return  # another chat was asked for meanwhile
            self._pending_connection = self._pending_thread = ""
            if await self._tenant() != tenant_id:
                return  # another session meanwhile
            if connection_id not in {n.connection_id for n in numbers}:
                return  # not a number of this business: nothing opens
            events = self._open_here(connection_id, thread_id)
        for event in events:
            yield event

    def _open_here(
        self, connection_id: str, thread_id: str
    ) -> list[rx.event.EventSpec | rx.event.EventHandler]:
        writes, replace = self._pending_writes, self._replace_url or self.has_open_thread
        same = thread_id == self.open_thread_id and connection_id == self._connection_id
        again = same and self._away  # the hidden chat, tapped: its reply stays
        self._pending_writes = self._replace_url = False
        if again:
            self._away = False
        else:
            self._change_chat(connection_id, thread_id)
            self.compose_mode = COMPOSE_TEXT
        href = inbox_chat_href(connection_id, thread_id, view=self._view())
        self.chat_return_href, self.chat_account = href, connection_id
        events: list[rx.event.EventSpec | rx.event.EventHandler] = []
        if writes:
            writer = replace_url_script if replace else push_url_script
            events.append(rx.call_script(writer(href)))
        events.append(WhatsAppChatsState.load_conversation)
        return events

    @rx.event
    def leave_for_other_chat(self) -> None:
        """m-25029798: an Instagram row was tapped while this chat was open beside the
        list — it gives way without writing an address (the Instagram chat's replaces
        it)."""
        self._acted = True
        self._replace_url = self._pending_writes = False
        self._pending_connection = self._pending_thread = ""
        if self.open_thread_id:
            self._close_here()

    @rx.event
    def back_to_inbox(self) -> list[rx.event.EventSpec | rx.event.EventHandler]:
        """«‹ Por responder» (m-25029798, on every size, as Instagram's): the chat closes
        in place; the list comes back as it was — its address (the history step when it
        is the one before) and its scroll."""
        self._acted = True
        self._pending_connection = self._pending_thread = ""
        self._close_here()
        return [
            rx.call_script(inbox_back_script(inbox_chat_href(view=self._view()))),
            _inbox_list_restore_scroll(),
        ]

    @rx.event(background=True)
    async def load_conversation(self) -> AsyncIterator[rx.event.EventSpec]:
        await self._read_conversation(silent=False)
        async with self:
            gone = self._take_toast()
            restored = False
            if self.conv_ready:  # m-25419953: once the chat is on screen
                busy = self.sending and self._sending_chat == self.draft_chat
                if self.draft_chat in self._unconfirmed and not busy:
                    self._set_banner(UNCONFIRMED_NOTICE, "warn")
                self._warn_drawer_doubt()
                restored = self._restored == self.draft_chat
                self._restored = ""
        if gone:
            yield gone
        yield WhatsAppChatsState.restore_flow
        if restored:
            yield rx.call_script(show_restored_script(WA_REPLY_FIELD_ID))

    async def _read_conversation(self, *, silent: bool) -> None:
        async with self:
            thread_id = self.open_thread_id
            connection_id = self._connection_id
            if not thread_id or (not silent and self.conv_loading_for == thread_id):
                return
            if not silent:
                self.conv_loading_for = thread_id
                self.conv_error = ""
            tenant_id = await self._tenant()
            older = list(self._records)
            # The zone and the members, read together — again for another business
            # (a switch in the same session keeps this state): never A's members or
            # clock on B's chat.
            # Read once per business (`_context_tenant`): a business with no member
            # at all is not read again on every 15 s refresh.
            need_context = not self._zone_name or self._context_tenant != str(tenant_id or "")
        thread, connection = _uuid(thread_id), _uuid(connection_id)
        if tenant_id is None or thread is None or connection is None:
            async with self:
                self.conv_loading_for = ""
                self.conv_error = _NO_SESSION if tenant_id is None else _CONV_FAILED
            return
        gw = gateway()
        try:
            if need_context:
                # The business's time zone (the bubbles' clock) and its members («⋯ ›
                # Asignar»), once — m-25029799: read with the first chat, not a list.
                zone_name = await asyncio.to_thread(gw.timezone, tenant_id)
                agents = await asyncio.to_thread(gw.agents, tenant_id)
            conv = await asyncio.to_thread(gw.conversation, tenant_id, connection, thread)
            payment, payment_read = await asyncio.to_thread(
                _payment_status, gateway(), tenant_id, connection, thread
            )
        except ThreadNotFound:
            async with self:
                if (
                    self.open_thread_id == thread_id
                    and self._connection_id == connection_id
                    and await self._tenant() == tenant_id
                ):
                    key = chat_key(connection_id, thread_id)
                    unsent = bool(self.draft_text.strip()) or key in self._drafts
                    self._change_chat(connection_id, "")
                    self._forget_chat(key)
                    self._set_banner(CHAT_GONE_UNSENT if unsent else _THREAD_GONE, "warn")
                    if unsent:
                        self._toast_due = CHAT_GONE_UNSENT
            return
        except _DB_ERRORS as exc:
            logger.error("whatsapp chats conversation failed: %s", type(exc).__name__)
            async with self:
                if (
                    self.open_thread_id == thread_id
                    and self._connection_id == connection_id
                    and await self._tenant() == tenant_id
                ):
                    self.conv_loading_for = ""
                    if not silent or not self.conv_loaded_for:
                        self.conv_error = _CONV_FAILED
            return
        async with self:
            if (
                self.open_thread_id != thread_id
                or self._connection_id != connection_id
                or await self._tenant() != tenant_id
            ):
                return  # a different session, number or conversation is now open
            if need_context:
                self._zone_name = zone_name
                self.agents = agents
                self._context_tenant = str(tenant_id)
            self._records = merge_pages(older, conv.messages) if silent else conv.messages
            if not silent:
                self.has_more = conv.has_more
            self._unsent = conv.unsent
            fresh = getattr(conv, "sent_media", None) or {}
            self._sent_media = {**self._sent_media, **fresh} if silent else dict(fresh)
            self._order_raw = conv.order
            self._stock_checks = getattr(conv, "stock_checks", None)
            self.order_ready_sent = bool(getattr(conv, "order_ready_sent", False))
            self._previous_orders_raw = conv.previous_orders
            self._cart_ids = conv.cart_ids
            self._payment_raw = payment
            self._payment_unread = not payment_read
            # m-25029799: the header's row comes with the conversation, on every read
            # (there is no number list to take it from any more).
            by_id = {a.user_id: a for a in self.agents}
            self.thread_row = build_thread_row(
                conv.summary, now=self._now(), zone=_zone(self._zone_name), agents=by_id
            )
            self._render_conversation()
            self.conv_loaded_for = thread_id
            self.conv_loading_for = ""
            self.conv_error = ""

    @rx.event(background=True)
    async def load_older(self) -> None:
        async with self:
            thread_id = self.open_thread_id
            connection_id = self._connection_id
            if not thread_id or self.loading_older or not self._records:
                return
            before = self._records[0].posted_at
            self.loading_older = True
            tenant_id = await self._tenant()
        thread, connection = _uuid(thread_id), _uuid(connection_id)
        if tenant_id is None or thread is None or connection is None or before is None:
            async with self:
                self.loading_older = False
            return
        try:
            page = await asyncio.to_thread(gateway().older, tenant_id, connection, thread, before)
        except (ThreadNotFound, *_DB_ERRORS) as exc:
            logger.error("whatsapp chats older page failed: %s", type(exc).__name__)
            async with self:
                self.loading_older = False
                self._set_banner(_CONV_FAILED, "error")
            return
        async with self:
            self.loading_older = False
            if self.open_thread_id != thread_id:
                return
            seen = {m.id for m in self._records}
            self._records = [m for m in page.messages if m.id not in seen] + self._records
            self._sent_media = {**(getattr(page, "sent_media", None) or {}), **self._sent_media}
            self.has_more = page.has_more
            self._render_conversation()

    # ==================================================================================
    # Inbound media (0061)
    # ==================================================================================

    def _media_record(self, message_id: str) -> MessageRecord | None:
        """The loaded inbound `has_media` record with this id, else None."""
        for record in self._records:
            if str(record.id) == message_id:
                if record.direction == "inbound" and record.has_media:
                    return record
                return None
        return None

    def _open_media(self, control: str, url: str) -> rx.event.EventSpec | None:
        """Show a resolved URL: the lightbox for an image, a new tab for a video or a
        document; an audio needs nothing (its player renders in the bubble)."""
        if control == MEDIA_IMAGE:
            self.lightbox_sent = False
            self.lightbox_url = url
        elif control in (MEDIA_VIDEO, MEDIA_DOCUMENT):
            return rx.redirect(url, is_external=True)
        return None

    @rx.event(background=True)
    async def request_media(self, message_id: str) -> AsyncIterator[rx.event.EventSpec]:
        """«Ver imagen» / «Escuchar audio» / «Ver video» / «Descargar» / «Reintentar»."""
        if not isinstance(message_id, str):
            return
        async with self:
            record = self._media_record(message_id)
            if record is None or message_id in self._media_loading:
                return
            control = media_control_for(record.media_kind)
            cached = self._media.get(message_id, MediaResolution()).fresh_url(self._now())
            cached_event = self._open_media(control, cached) if cached else None
        if cached:
            if cached_event is not None:
                yield cached_event
            return
        async with self:
            if message_id in self._media_loading:
                return
            self._media_loading = [*self._media_loading, message_id]
            self._render_conversation()
            thread_id = self.open_thread_id
            tenant_id = await self._tenant()
        message = _uuid(message_id)
        outcome = MediaResolution(error=MEDIA_UNAVAILABLE)
        if tenant_id is not None and message is not None:
            try:
                url = await gateway().media_url(tenant_id, message)
                outcome = resolution_after(url, self._now())
            except MediaExpired:
                outcome = MediaResolution(error=MEDIA_EXPIRED)
            except MediaNotCaptured:
                outcome = MediaResolution(error=MEDIA_NOT_CAPTURED_CODE)
            except MediaMessageNotFound:
                outcome = MediaResolution(error=MEDIA_NOT_FOUND)
            except MediaUnavailable:
                pass
            except Exception as exc:  # the locator maps its own; anything else is transient
                logger.error("whatsapp chats media failed: %s", type(exc).__name__)
        event = None
        async with self:
            self._media_loading = [m for m in self._media_loading if m != message_id]
            if self.open_thread_id != thread_id:
                return  # another conversation was opened meanwhile
            self._media = {**self._media, message_id: outcome}
            self._render_conversation()
            if outcome.url:
                event = self._open_media(control, outcome.url)
        if event is not None:
            yield event

    @rx.event
    def open_lightbox(self, message_id: str) -> None:
        """Click on a thumbnail: the URL comes from the server-side cache, never from
        the browser."""
        if not isinstance(message_id, str):
            return
        sent = self._sent_media.get(message_id)
        self.lightbox_sent = sent is not None
        if sent is not None:  # a photo the business sent (its tenant-bound path)
            self.lightbox_url = sent.src
            return
        self.lightbox_url = self._media.get(message_id, MediaResolution()).fresh_url(self._now())

    @rx.event
    def toggle_options(self, message_id: str) -> None:
        """«Ver las N opciones más» / «Ver menos» of one sent menu (display only)."""
        if not isinstance(message_id, str):
            return
        if message_id in self.expanded_options:
            self.expanded_options = [i for i in self.expanded_options if i != message_id]
        else:
            self.expanded_options = [*self.expanded_options, message_id][-50:]

    @rx.event
    def set_lightbox_open(self, is_open: bool) -> None:
        if not is_open:
            self.lightbox_url = ""

    # ==================================================================================
    # Refresh (15 s heartbeat + after every action)
    # ==================================================================================

    @rx.event(background=True)
    async def refresh(self) -> AsyncIterator[rx.event.EventSpec]:
        """The open chat's 15 s heartbeat and the re-read after every act: the
        conversation and its row, without a skeleton."""
        async with self:
            if self._refreshing or not self.open_thread_id or self.conv_loading_for:
                return
            self._refreshing = True
        try:
            await self._read_conversation(silent=True)
        finally:
            async with self:
                self._refreshing = False
                gone = self._take_toast()
        if gone:
            yield gone

    # ==================================================================================
    # Composer
    # ==================================================================================

    @rx.event
    def toggle_buttons(self) -> None:
        """«Botones» in the reply box (m-25027374): the three titles ride with the text,
        or the box goes back to text only. What was typed in each stays."""
        buttons = self.compose_mode == COMPOSE_BUTTONS
        self.compose_mode = COMPOSE_TEXT if buttons else COMPOSE_BUTTONS

    @rx.event
    def set_draft_text(self, value: str, chat: str = "") -> None:
        """`chat`: the one the text was typed in (`draft_chat`). The box debounces, so
        this can arrive after another chat is on screen (m-25419953): the text is then
        filed under its own chat, and only under one this tab has had open."""
        text = value if isinstance(value, str) else ""
        if chat and chat != self.draft_chat:
            self._drafts = with_late_text(
                self._drafts, self._opened_chats, self._sent_texts, chat, text
            )
            return
        self.draft_text = text
        if not text.strip() and self.draft_chat in self._unconfirmed:
            self._unconfirmed = self._unconfirmed - {self.draft_chat}
            if self.banner == UNCONFIRMED_NOTICE:
                self.banner = ""

    @rx.event
    def set_button(self, index: int, value: str) -> None:
        if index in (1, 2, 3) and isinstance(value, str):
            setattr(self, f"button_{index}", value[: MAX_BUTTON_TITLE_CHARS + 10])

    @rx.event
    def dismiss_banner(self) -> None:
        if self.banner == UNCONFIRMED_NOTICE:  # seen: a drawer's doubt is not said again
            self._unconfirmed_drawers = self._unconfirmed_drawers - {self.draft_chat}
        self.banner = ""
        self._warn_drawer_doubt()

    async def _acting_user(self, tenant_id: UUID) -> UUID | None:
        """The logged-in person's `users.id`, resolved once per session."""
        async with self:
            cached = self._user_id
            auth = await self.get_state(AuthState)
            email = auth.user_email
        if cached:
            return _uuid(cached)
        user_id = await asyncio.to_thread(gateway().acting_user, tenant_id, email)
        if user_id is not None:
            async with self:
                self._user_id = str(user_id)
        return user_id

    @rx.event
    def press_send(self, chat: str = "") -> rx.event.EventSpec:
        """«Enviar» (m-25420730). Reflex runs a background event outside the tab's queue,
        so sent straight from the button it could read the text before the field's last
        `set_draft_text` landed. This one waits its turn and then starts the send."""
        return WhatsAppChatsState.send_message(chat)

    @rx.event(background=True)
    async def send_message(self, chat: str = "") -> AsyncIterator[rx.event.EventSpec]:
        """`chat`: the one «Enviar» was drawn for (`draft_chat`). A tap made while
        another chat was on its way sends nothing (m-25419953)."""
        refused: str | None = None  # not None: nothing is sent
        async with self:
            if chat and chat != self.draft_chat:
                # Silent if that message is going out or already went.
                went = chat in self._sent_texts and chat not in self._drafts
                quiet = went or self._sending_chat == chat
                refused = "" if quiet else enviar_refused(chat in self._drafts)
            elif self.sending or not self.open_thread_id or not self.can_compose:
                return
            else:
                if self.compose_error:
                    self._set_banner(self.compose_error, "warn")
                    return
                # m-25027374 (C2): taken in the same lock that checked it — two fast taps
                # cannot both pass.
                self.sending = True
                self._sending_chat = self.draft_chat
                mode = self.compose_mode
                text = self.draft_text
                titles = [self.button_1, self.button_2, self.button_3]
                # m-25407367: the same content in the same chat is the same intent.
                sent_titles = [t.strip() for t in titles] if mode == COMPOSE_BUTTONS else []
                content = repr((self.open_thread_id, mode, text.strip(), sent_titles))
                if not self._send_key or content != self._send_content:
                    self._send_key, self._send_content = str(uuid4()), content
                key = self._send_key
                # m-25407368: the chat the text was written in, read in the same lock.
                thread_id, connection_id = self.open_thread_id, self._connection_id
                chat_title = self.thread_row.title
        if refused is not None:
            if refused:
                yield rx.toast.warning(refused, duration=_TOAST_MS)
            return
        gw = gateway()

        def call(tenant: UUID, connection: UUID, thread: UUID, user: UUID) -> object:
            if mode == COMPOSE_BUTTONS:
                return gw.send_buttons(
                    tenant, connection, thread, user, text, titles, request_key=key
                )
            return gw.send_text(tenant, connection, thread, user, text, request_key=key)

        async for event in self._send(
            call,
            thread_id,
            connection_id,
            chat_title=chat_title,
            clear_composer=True,
            sent_text=text.strip(),
            parts=mode == COMPOSE_BUTTONS,
        ):
            yield event

    @rx.event(background=True)
    async def send_order_ready(self) -> AsyncIterator[rx.event.EventSpec]:
        async with self:
            if self.sending or not self.order.present or not self.can_compose:
                return
            self.sending = True  # C2: in the lock that checked it
            thread_id, connection_id = self.open_thread_id, self._connection_id
            chat_title = self.thread_row.title
        gw = gateway()

        resend = self.order_ready_sent  # «Reenviar»: a deliberate second send

        def call(tenant: UUID, connection: UUID, thread: UUID, user: UUID) -> object:
            return gw.send_order_ready(tenant, connection, thread, user, resend=resend)

        async for event in self._send(
            call, thread_id, connection_id, chat_title=chat_title, clear_composer=False
        ):
            yield event  # on success the refresh re-reads `order_ready_sent`

    async def _send(
        self,
        call: Callable[[UUID, UUID, UUID, UUID], object],
        thread_id: str,
        connection_id: str,
        *,
        chat_title: str,
        clear_composer: bool,
        sent_text: str = "",
        parts: bool = False,
    ) -> AsyncIterator[rx.event.EventSpec]:
        """The caller set `sending` under the lock that checked it (C2); this clears it
        on every way out, an unexpected error included (C1, m-25027374)."""
        try:
            async for event in self._send_once(
                call,
                thread_id,
                connection_id,
                chat_title=chat_title,
                clear_composer=clear_composer,
                sent_text=sent_text,
                parts=parts,
            ):
                yield event
        finally:
            async with self:
                self.sending = False
                self._sending_chat = ""

    def _send_refused(
        self, thread_id: str, message: str, tone: str, lost: str, hidden: str = ""
    ) -> rx.event.EventSpec | None:
        """A banner on the chat it was written in ("" → none); with that chat off screen,
        `lost` as the toast to yield, so the failure is not silent. A chat that is only
        hidden gets both: the banner waits there for the return. `hidden`: the warning
        that waits in a hidden chat instead of `message`, when it may have gone."""
        self.sending = False
        if self.open_thread_id != thread_id:
            return rx.toast.error(lost, duration=_TOAST_MS * 2)
        if self._away and hidden:
            message, tone = hidden, "warn"
        if message:
            self._set_banner(message, tone)
        return rx.toast.error(lost, duration=_TOAST_MS * 2) if self._away else None

    async def _send_once(
        self,
        call: Callable[[UUID, UUID, UUID, UUID], object],
        thread_id: str,
        connection_id: str,
        *,
        clear_composer: bool,
        chat_title: str,
        sent_text: str = "",
        parts: bool = False,
    ) -> AsyncIterator[rx.event.EventSpec]:
        """Sends to the chat the caller captured; the screen changes only while that chat
        is still the open one."""
        lost = partial(switched_chat_toast, chat_title, typed=clear_composer)
        async with self:
            if self.open_thread_id == thread_id:
                self.banner = ""
            tenant_id = await self._tenant()
            login = await self._login()
        thread, connection = _uuid(thread_id), _uuid(connection_id)
        try:
            if tenant_id is None or thread is None or connection is None:
                raise _NoSession
            user = await self._acting_user(tenant_id)
            if user is None:
                async with self:
                    toast = self._send_refused(
                        thread_id,
                        _NO_USER,
                        "error",
                        lost(reason="no encontramos tu usuario en este negocio."),
                    )
                if toast:
                    yield toast
                return
            with acting_login(login):
                await asyncio.to_thread(call, tenant_id, connection, thread, user)
        except _NoSession:
            async with self:
                toast = self._send_refused(
                    thread_id,
                    _NO_SESSION,
                    "error",
                    lost(reason="tu sesión se cerró. Vuelve a iniciar sesión."),
                )
            if toast:
                yield toast
            return
        except NotAMember as gone:
            async with self:
                toast = self._send_refused(
                    thread_id,
                    gone.message,
                    "error",
                    lost(reason=gone.message[0].lower() + gone.message[1:]),
                )
            if toast:
                yield toast
            return
        except ApprovalRequired:
            # Unreachable from here (the provider always builds the approval); worded so
            # a regression shows, and never as «no session» (it is a PermissionError).
            async with self:
                toast = self._send_refused(thread_id, _NEEDS_APPROVAL, "error", lost())
            if toast:
                yield toast
            return
        except (AccountDisconnected, DispatchAccountDisconnected):
            # No banner: after the refresh the notice above the box says it, once.
            async with self:
                self._mark_disconnected(thread_id)
                toast = self._send_refused(
                    thread_id, "", "warn", lost(reason=_DISCONNECTED_REASON, kept=True)
                )
            if toast:
                yield toast
            yield WhatsAppChatsState.refresh
            yield _inbox_list_refresh()
            return
        except (WindowClosed, DispatchWindowClosed):
            async with self:
                toast = self._send_refused(
                    thread_id,
                    WINDOW_CLOSED_NOTICE,
                    "warn",
                    lost(reason="pasaron más de 24 horas desde su último mensaje."),
                )
            if toast:
                yield toast
            yield WhatsAppChatsState.refresh
            yield _inbox_list_refresh()
            return
        except (ThreadNotFound, DispatchThreadNotFound, NoOrder) as exc:
            gone_text = _NO_ORDER if isinstance(exc, NoOrder) else _THREAD_GONE
            async with self:
                toast = self._send_refused(
                    thread_id, gone_text, "warn", lost(reason=gone_text[0].lower() + gone_text[1:])
                )
            if toast:
                yield toast
            yield WhatsAppChatsState.refresh
            yield _inbox_list_refresh()
            return
        except _DISPATCH_REFUSALS as exc:
            # Before `ValueError`: an unknown channel is one, and it is not a bad text.
            logger.error("whatsapp chats send refused: %s", type(exc).__name__)
            async with self:
                toast = self._send_refused(thread_id, _ACTION_FAILED, "error", lost())
            if toast:
                yield toast
            return
        except ValueError:
            # Meta's limits (client builders) or Pydantic's shape — never echo their text.
            async with self:
                toast = self._send_refused(
                    thread_id,
                    _REJECTED,
                    "error",
                    lost(reason="WhatsApp no acepta ese mensaje tal como estaba.", kept=True),
                )
            if toast:
                yield toast
            return
        except Exception as exc:  # noqa: BLE001 — C1: worded, never a spinning «Enviar»
            logger.error("whatsapp chats send failed: %s", type(exc).__name__)
            # It may have failed after queuing: never claim it did not go.
            async with self:
                chat = chat_key(connection_id, thread_id)
                # Buttons are not restored with the chat (m-25419953), and off screen
                # the banner may not survive (m-25421892): the mark warns on return.
                if parts or (clear_composer and (self.draft_chat != chat or self._away)):
                    self._mark_unconfirmed(chat)
                unsure = parts or (clear_composer and chat in self._unconfirmed)
                toast = self._send_refused(
                    thread_id,
                    UNCONFIRMED_NOTICE if unsure else _ACTION_FAILED,
                    "warn" if unsure else "error",
                    lost(unconfirmed=True),
                    # «Pedido listo» in doubt: never a banner saying it did not go.
                    hidden=""
                    if clear_composer
                    else switched_chat_toast("", typed=clear_composer, unconfirmed=True),
                )
            if toast:
                yield toast
            return
        async with self:
            self.sending = False
            current = self.open_thread_id == thread_id and self._connection_id == connection_id
            sent_key = chat_key(connection_id, thread_id)
            if clear_composer:
                self._unconfirmed = self._unconfirmed - {sent_key}
                if current and self.banner == UNCONFIRMED_NOTICE:
                    self.banner = ""
            elif current and sent_key in self._unconfirmed:
                # «Pedido listo» does not confirm the earlier message: warn again.
                self._set_banner(UNCONFIRMED_NOTICE, "warn")
            if sent_text and self._knows(sent_key):
                self._sent_texts = {**self._sent_texts, sent_key: sent_text}
            if clear_composer and current:
                # m-25419953: a text written after «Enviar» stays in the box.
                newer = self.draft_text if self.draft_text.strip() != sent_text else ""
                self._reset_composer()
                self.draft_text = newer
            elif clear_composer:
                self._drafts = without_sent(self._drafts, sent_key, sent_text)
            self._mark_paused(thread_id, True)
        if current:
            if flow_param(self.router.url.query_parameters, "mensaje-chat", 2):
                yield rx.call_script(close_flow_script("mensaje-chat"))
            yield rx.toast.success(_QUEUED, duration=_TOAST_MS)
        yield WhatsAppChatsState.refresh
        yield _inbox_list_refresh()
        yield PendingState.refresh_now  # m-24842963: the menu's count drops now

    # ==================================================================================
    # Approved message from an expired chat (m-24848535)
    # ==================================================================================

    def _apply_flow_step(self) -> None:
        params = self.router.url.query_parameters
        requested = flow_param(params, "mensaje-chat", 2)
        if not requested or self.open_thread_id in self._tpl_sent_threads:
            return
        chosen = uuid_param(params, "objeto")
        if chosen and self._tpl_option(chosen) is not None:
            self._choose(chosen)
        if requested == 1 and self.tpl_reviewing:
            self.back_to_templates()  # the phone's «atrás»
        self.tpl_reviewing = requested == 2 and bool(self.tpl_selected)
        self.tpl_open = True
        self.flow_ready = True

    @rx.event
    def restore_flow(self) -> rx.event.EventSpec | None:
        requested = flow_param(self.router.url.query_parameters, "mensaje-chat", 2)
        if not requested:
            self.tpl_open = False
            self.flow_ready = False
            return None
        if not self.open_thread_id:
            return None
        if self.open_thread_id in self._tpl_sent_threads:
            self.tpl_open = False
            self.flow_ready = False
            return rx.call_script(close_flow_script("mensaje-chat"))
        if not self._tpl_options:
            self.tpl_open = True
            return WhatsAppChatsState.load_templates
        self._apply_flow_step()
        return None

    @rx.event
    def open_templates(self) -> rx.event.EventSpec | None:
        """«Enviar un mensaje aprobado»: open the picker and (re)load what this person
        may receive. Nothing is sent here."""
        if not self.show_send_approved or not self.open_thread.account_ok:
            return None
        self._tpl_sent_threads = self._tpl_sent_threads - {self.open_thread_id}
        self.tpl_open = True
        self.flow_ready = True
        return WhatsAppChatsState.load_templates

    @rx.event
    def set_templates_open(self, is_open: bool) -> rx.event.EventSpec | None:
        if not is_open:
            self.tpl_open = False
            self.flow_ready = False
            return rx.call_script(close_flow_script("mensaje-chat"))
        return None

    @rx.event(background=True)
    async def load_templates(self) -> None:
        await self._read_templates(keep_error=False)

    async def _read_templates(self, *, keep_error: bool) -> None:
        async with self:
            thread_id, connection_id = self.open_thread_id, self._connection_id
            if not thread_id or self.tpl_loading:
                return
            self.tpl_loading = True
            if not keep_error:
                self.tpl_error = ""
            tenant_id = await self._tenant()
        thread, connection = _uuid(thread_id), _uuid(connection_id)
        if tenant_id is None or thread is None or connection is None:
            async with self:
                self.tpl_loading = False
                self.tpl_error = _NO_SESSION
            return
        try:
            options = await asyncio.to_thread(
                gateway().template_options, tenant_id, connection, thread
            )
        except ThreadNotFound:
            async with self:
                self.tpl_loading = False
                self.tpl_open = False
                self._set_banner(_THREAD_GONE, "warn")
            return
        except _DB_ERRORS as exc:
            logger.error("whatsapp chats templates failed: %s", type(exc).__name__)
            async with self:
                self.tpl_loading = False
                self.tpl_error = _TEMPLATES_FAILED
            return
        async with self:
            self.tpl_loading = False
            if self.open_thread_id != thread_id:
                return
            self._apply_template_options(options)
            if not keep_error:
                self._say_template_doubt(self.tpl_selected)  # reopened on the same message
            self._apply_flow_step()

    def _choose(self, template_id: str) -> None:
        """Pick one listed message (an id the list does not hold is ignored). A new pick
        starts a new «Enviar» intent, so it gets a new request key."""
        if not isinstance(template_id, str):
            return
        if template_id and template_id == self.tpl_selected:
            # The same message again (after «Atrás»): back to step 2, values intact.
            if not self.tpl_reviewing and self.tpl_error == UNCONFIRMED_NOTICE:  # the list's
                self.tpl_error = ""
            self.tpl_reviewing = True
            self._say_template_doubt(template_id)
            return
        option = self._tpl_option(template_id)
        if option is None:
            return
        self._keep_template_doubt(self.draft_chat)  # before its key goes
        self.tpl_selected = template_id
        self.tpl_reviewing = True
        self.tpl_error = ""
        self._say_template_doubt(template_id)
        self._tpl_values = dict(option.prefill)
        self._tpl_request_key = str(uuid4())
        self._render_template_choice()

    def _say_template_doubt(self, template_id: str) -> None:
        """This message may already have gone to this chat: its panel says so."""
        doubts = self._drawer_doubts.get(self.draft_chat, {})
        if any(self._doubt_templates.get(key) == template_id for key in doubts):
            self.tpl_error = UNCONFIRMED_NOTICE

    @rx.event
    def choose_template(self, template_id: str) -> None:
        self._choose(template_id)

    @rx.event
    def back_to_templates(self) -> None:
        """«Atrás»: step 1 again; the choice and what was typed are kept. The list says, as
        the «+» lists do, that an approved message may already have gone (m-25453522)."""
        self.tpl_reviewing = False
        doubted = send_doubts.has_source(
            self._send_doubts, self.draft_chat, ("template",), now=self._now()
        )
        self.tpl_error = UNCONFIRMED_NOTICE if doubted else ""

    @rx.event
    def ask_consent(self) -> None:
        """«Pedirle que acepte»: picks the approved message that asks; the owner still
        reads it and presses «Enviar» (N13)."""
        if self.tpl_consent_id:
            self._choose(self.tpl_consent_id)

    @rx.event
    def set_template_value(self, field_id: str, value: str) -> None:
        if not isinstance(field_id, str) or not isinstance(value, str):
            return
        if field_id not in {f.id for f in self.tpl_fields}:
            return
        self._tpl_values = {**self._tpl_values, field_id: value[:1024]}
        self._render_template_choice()

    def _drawer_refused(
        self,
        thread_id: str,
        connection_id: str,
        lost: str,
        *,
        ours: bool,
        doubt: bool,
        request_key: str,
        about: str = "",
        source: str = "",
    ) -> rx.event.EventSpec | None:
        """A drawer's send failed (m-25422579). `ours`: the drawer is still this send's and
        says it itself; otherwise the chat's banner does, unless that would take down
        UNCONFIRMED_NOTICE. With `source`, a doubt also keeps the key for what was sent
        (m-25453522). Returns the toast to yield, if any."""
        banner = "" if ours else UNCONFIRMED_NOTICE if doubt else lost
        keeps_notice = not (ours or doubt) and self._holds_unconfirmed(thread_id, connection_id)
        if keeps_notice:
            banner = ""
        showing = self.banner
        composing = self.sending  # `_send_refused` ends the composer's send, not a drawer's
        toast = self._send_refused(thread_id, banner, "warn", lost)
        self.sending = composing
        if banner == lost and self.open_thread_id == thread_id:
            self._note_refused(about, lost, showing)
        key = chat_key(connection_id, thread_id)
        if doubt and self._knows(key):
            doubts = self._drawer_doubts.get(key, {})
            warned = doubts.get(request_key, False) or bool(toast) or not ours
            self._drawer_doubts = {**self._drawer_doubts, key: {**doubts, request_key: warned}}
            if toast:
                self._unconfirmed_drawers = self._unconfirmed_drawers | {key}
            if source:
                self._send_doubts = send_doubts.remember(
                    self._send_doubts,
                    key,
                    about,
                    request_key=request_key,
                    source=source,
                    now=self._now(),
                )
        if keeps_notice:
            return rx.toast.error(lost, duration=_TOAST_MS * 2)
        return toast

    def _holds_unconfirmed(self, thread_id: str, connection_id: str) -> bool:
        """The open chat, hidden or not, warns that a message may have gone, or still has
        that warning to give."""
        key = chat_key(connection_id, thread_id)
        return self.open_thread_id == thread_id and (
            self.banner == UNCONFIRMED_NOTICE
            or key in self._unconfirmed_drawers
            or key in self._unconfirmed
        )

    def _note_refused(self, about: str, lost: str, showing: str) -> None:
        """`lost` is now the chat's banner, over `showing`: the same words still up are
        about this too."""
        things, text = self._refused
        kept = things if showing == text == lost else frozenset()
        self._refused = (kept | {about}, lost)

    def _drawer_went(self, thread_id: str, about: str) -> None:
        """A drawer's send was queued: «no se envió» about that same thing is stale, and
        left up it invites sending it twice."""
        things, text = self._refused
        if not about or self.open_thread_id != thread_id or about not in things:
            return
        self._refused = (things - {about}, text)
        if things == {about} and self.banner == text:
            self.banner = ""
            self._warn_drawer_doubt()

    def _drawer_unsure(
        self, thread_id: str, connection_id: str, request_key: str, *, ours: bool
    ) -> bool:
        """A refusal not said inside its own open drawer on screen cannot speak for an earlier
        try of the same key that ended unknown."""
        elsewhere = not ours or self.open_thread_id != thread_id or self._away
        key = chat_key(connection_id, thread_id)
        return elsewhere and request_key in self._drawer_doubts.get(key, {})

    def _drawer_settled(self, thread_id: str, connection_id: str, request_key: str) -> None:
        """A drawer's send went through, or a retry proved nothing was queued with its key:
        nothing left to check for it."""
        key = chat_key(connection_id, thread_id)
        self._send_doubts = send_doubts.forget(self._send_doubts, key, request_key)
        doubts = self._drawer_doubts.get(key, {})
        if request_key not in doubts:
            return
        others = {k: v for k, v in self._drawer_doubts.items() if k != key}
        left = {k: v for k, v in doubts.items() if k != request_key}
        self._drawer_doubts = {**others, key: left} if left else others
        if not doubts[request_key] or any(left.values()):
            return
        self._unconfirmed_drawers = self._unconfirmed_drawers - {key}
        shown = key == self.draft_chat and self.banner == UNCONFIRMED_NOTICE
        if shown and key not in self._unconfirmed:
            self.banner = ""

    def _claim_send_key(
        self, chat: str, about: str, source: str, request_key: str
    ) -> tuple[str, bool]:
        """The key a drawer send goes out with (m-25453522), noted as it starts so that a
        second try of the same content while it is in flight goes with it too, and never used
        for other content. True: an earlier try holds it, so `_earlier_try` asks first."""
        earlier = send_doubts.key_for(self._send_doubts, chat, about, now=self._now())
        if earlier:
            return earlier, True
        if send_doubts.used_for_other(self._send_doubts, chat, about, request_key):
            request_key = str(uuid4())
        self._send_doubts = send_doubts.remember(
            self._send_doubts,
            chat,
            about,
            request_key=request_key,
            source=source,
            now=self._now(),
            doubt=False,
        )
        return request_key, False

    def _was_told(self, request_key: str) -> bool:
        """Whether a second try saw this try's key queued (and said so). Read once."""
        told = request_key in self._queued_keys
        if told:
            self._queued_keys = self._queued_keys - {request_key}
        return told

    def _release_send_key(self, chat: str, request_key: str) -> None:
        """This try was refused before queuing: nothing to remember it by."""
        self._send_doubts = send_doubts.release(self._send_doubts, chat, request_key)

    async def _earlier_try(
        self,
        tenant_id: UUID,
        thread_id: str,
        connection_id: str,
        about: str,
        source: str,
        request_key: str,
    ) -> tuple[KeyState, str]:
        """What became of the earlier try of this content, and the key to go on with. «none»:
        nothing was queued, the same key goes. «unsent»: that row never goes, a new key does.
        «queued»: it is on its way, so nothing is sent; the new key is for the next tap.
        Raises `_KeyUnread` when it cannot be read."""
        try:
            found = await asyncio.to_thread(gateway().request_key_state, tenant_id, request_key)
        except Exception as exc:  # noqa: BLE001 — not knowing, nothing goes out
            logger.warning("whatsapp chats send key check failed: %s", type(exc).__name__)
            raise _KeyUnread from exc
        if found == "none":
            return found, request_key
        async with self:
            self._drawer_settled(thread_id, connection_id, request_key)
            if found == "queued":
                self._queued_keys = self._queued_keys | {request_key}
                self._drawer_went(thread_id, about)
                return found, str(uuid4())
            chat = chat_key(connection_id, thread_id)
            return found, self._claim_send_key(chat, about, source, str(uuid4()))[0]

    def _warn_drawer_doubt(self) -> None:
        """The chat of a drawer's unconfirmed send is back on screen: said once."""
        key = self.draft_chat
        if self._away or key not in self._unconfirmed_drawers:
            return
        things, text = self._refused
        refusal = bool(things) and self.banner == text  # the doubt takes its place
        if not refusal and self.banner not in ("", UNCONFIRMED_NOTICE):
            return  # another notice is up: next time
        if self.pay_confirm_open and self.pay_error == PAYMENT_UNCONFIRMED:
            return  # the open payment sheet says it itself: said here once it closes
        self._unconfirmed_drawers = self._unconfirmed_drawers - {key}
        if refusal:
            self._refused = (frozenset(), "")
        self._set_banner(UNCONFIRMED_NOTICE, "warn")

    @rx.event(background=True)
    async def send_template(self) -> AsyncIterator[rx.event.EventSpec]:
        """The owner's «Enviar» — the only path that queues an approved message."""
        async with self:
            if not self.can_send_template or not self.open_thread_id:
                return
            option = self._tpl_option(self.tpl_selected)
            if option is None:
                return
            if not self._tpl_request_key:
                self._tpl_request_key = str(uuid4())
            request_key = self._tpl_request_key
            values = dict(self._tpl_values)
            template_id = option.template_id
            about = send_about("template", str(template_id), values)
            self.tpl_sending = True
            self.tpl_error = ""
            thread_id, connection_id = self.open_thread_id, self._connection_id
            chat = chat_key(connection_id, thread_id)
            request_key, reused = self._claim_send_key(chat, about, "template", request_key)
            self._tpl_request_key = request_key
            chat_title = self.thread_row.title
            tenant_id = await self._tenant()
            login = await self._login()
        thread, connection = _uuid(thread_id), _uuid(connection_id)
        error, unknown, found, next_key = "", False, "none", request_key
        try:
            if tenant_id is None or thread is None or connection is None:
                raise _NoSession
            user = await self._acting_user(tenant_id)
            if user is None:
                error = _NO_USER
            else:
                if reused:
                    found, next_key = await self._earlier_try(
                        tenant_id, thread_id, connection_id, about, "template", request_key
                    )
                    if found == "unsent":
                        async with self:
                            if self._tpl_request_key == request_key:
                                self._tpl_request_key = next_key
                        request_key, reused = next_key, False
                if found != "queued":
                    with acting_login(login):
                        await asyncio.to_thread(
                            gateway().send_template,
                            tenant_id,
                            connection,
                            thread,
                            user,
                            template_id,
                            values,
                            request_key,
                        )
        except AccountDisconnected:
            # No `tpl_error`: the notice says it once, and the panel stays open.
            async with self:
                same_chat = self.open_thread_id == thread_id
                off_screen = not same_chat or self._away
                ours = same_chat and self._tpl_request_key == request_key and self.tpl_open
                if same_chat:
                    self.tpl_sending = False
                # The key is looked up before this refusal: nothing was queued with it. With
                # a fresh key, a doubt on it is another try's: only this one's note goes.
                if reused:
                    self._drawer_settled(thread_id, connection_id, request_key)
                else:
                    self._release_send_key(chat, request_key)
                self._mark_disconnected(thread_id)
                lost = drawer_lost_toast(
                    chat_title, "el mensaje aprobado", ACCOUNT_BLOCKED_NOTICE, unknown=False
                )
                holds = self._holds_unconfirmed(thread_id, connection_id)
                toasted = off_screen or (not ours and holds)
                if not (toasted or ours):
                    showing = self.banner
                    self._set_banner(lost, "warn")  # its drawer is gone: the chat says it
                    self._note_refused(about, lost, showing)
            if toasted:
                yield rx.toast.error(lost, duration=_TOAST_MS * 2)
            yield WhatsAppChatsState.refresh
            yield _inbox_list_refresh()
            return
        except _NoSession:
            error = _NO_SESSION
        except NotAMember as gone:
            error = gone.message
        except ThreadNotFound:
            error = _THREAD_GONE
        except PromotionNeedsConsent:
            error = PROMOTIONS_NEED_CONSENT
        except NoPermission:
            error = NO_PERMISSION_NOTICE
        except TemplateNotAvailable:
            error = _TEMPLATE_GONE
        except MissingValues:
            error = TEMPLATE_FILL_HINT
        except ValueError:
            error = _REJECTED
        except Exception as exc:  # noqa: BLE001 — C1: worded, never a spinning «Enviar»
            # The key is kept: «Enviar» again retries the SAME intent and queues once.
            logger.error("whatsapp chats template send failed: %s", type(exc).__name__)
            error, unknown = _ACTION_FAILED, True
        if found == "queued":
            async with self:
                same_chat = self.open_thread_id == thread_id
                same_intent = same_chat and self._tpl_request_key == request_key
                ours = same_intent and self.tpl_open
                if same_chat:
                    self.tpl_sending = False
                if same_intent:  # panel open or not: the used key never goes out as new
                    self._tpl_request_key = next_key
                if ours:
                    self.tpl_error = ALREADY_QUEUED_NOTICE
            if not ours:
                toast = already_queued_toast(chat_title, "el mensaje aprobado")
                yield rx.toast.warning(toast, duration=_TOAST_MS * 2)
            yield WhatsAppChatsState.refresh
            yield _inbox_list_refresh()
            return
        async with self:
            told = self._was_told(request_key) and unknown
            same_key = self.open_thread_id == thread_id and self._tpl_request_key == request_key
            if told and same_key:
                self.tpl_sending = False
        if told:  # a second try saw it queued and said so: nothing left to warn of
            yield WhatsAppChatsState.refresh
            yield _inbox_list_refresh()
            return
        async with self:
            same_chat = self.open_thread_id == thread_id
            same_intent = same_chat and self._tpl_request_key == request_key
            ours = same_intent and self.tpl_open
            if same_chat:
                self.tpl_sending = False
            if error:
                unknown = unknown or self._drawer_unsure(
                    thread_id, connection_id, request_key, ours=ours
                )
                lost = drawer_lost_toast(chat_title, "el mensaje aprobado", error, unknown=unknown)
                if unknown:
                    self._doubt_templates = {**self._doubt_templates, request_key: str(template_id)}
                toast = self._drawer_refused(
                    thread_id,
                    connection_id,
                    lost,
                    ours=ours,
                    doubt=unknown,
                    request_key=request_key,
                    about=about,
                    source="template",
                )
                if ours:
                    self.tpl_error = UNCONFIRMED_NOTICE if toast and unknown else error
                elif unknown and same_chat and self.tpl_selected == str(template_id):
                    # Closed or chosen again meanwhile, still this message: never silently.
                    self.tpl_error = UNCONFIRMED_NOTICE
                if not (unknown or reused):
                    self._release_send_key(chat, request_key)
            else:
                # Only a send known to be queued: a doubt leaves the panel reachable. Not
                # while it is open on another message: its «atrás» still needs step 1.
                picked = same_chat and self.tpl_selected == str(template_id)
                # Chosen again meanwhile with nothing new typed: the message that just went.
                again = (
                    not same_intent
                    and picked
                    and self._tpl_values in (values, dict(option.prefill))
                )
                closing = ours or (again and self.tpl_open)
                loading = not self.tpl_selected and self.tpl_loading
                if closing or not (same_chat and self.tpl_open and not loading):
                    self._tpl_sent_threads = self._tpl_sent_threads | {thread_id}
                if closing:
                    self.tpl_open = False
                    self.flow_ready = False
                if same_intent or again:  # it went: never left chosen, its panel open or not
                    self._clear_template_choice()
                if reused:
                    self._queued_keys = self._queued_keys | {request_key}
                self._drawer_settled(thread_id, connection_id, request_key)
                self._drawer_went(thread_id, about)
                self._mark_paused(thread_id, True)
        if error:
            if toast:
                yield toast
            if unknown:  # it may be in the chat already
                yield WhatsAppChatsState.refresh
                yield _inbox_list_refresh()
            stale = (PROMOTIONS_NEED_CONSENT, _TEMPLATE_GONE, NO_PERMISSION_NOTICE)
            if ours and error in stale:
                # The list on screen was stale: re-read it, keeping the reason visible.
                await self._read_templates(keep_error=True)
            return
        if closing:
            # Left in the address, a reload reopened the panel ready to send it again.
            yield rx.call_script(close_flow_script("mensaje-chat"))
        yield rx.toast.success(_QUEUED, duration=_TOAST_MS)
        yield WhatsAppChatsState.refresh
        yield _inbox_list_refresh()

    # ==================================================================================
    # The send panel (m-24945888; the «+» since m-24955785, docs/ux-whatsapp-menu-orbit.md)
    # ==================================================================================
    #
    # The composer's «+» (m-24955785) opens it at the option's first step: ① which one →
    # ② «Revisa y envía» (Tu menú, and one payment method: ① only). Nothing is
    # queued until `send_pick`; the lists are read in background events, scoped to the
    # number's business; a result that lands after the drawer closed or the chat changed
    # (`_pick_session`) is dropped.

    @rx.var
    def pick_single_payment(self) -> bool:
        return self.pick_source == PICK_PAYMENTS and len(self.pick_payments) == 1

    @rx.var
    def pick_total(self) -> int:
        return pick_total_steps(self.pick_source, single=self.pick_single_payment)

    @rx.var
    def pick_title(self) -> str:
        return pick_step_title(
            self.pick_step,
            self.pick_source,
            single=self.pick_single_payment,
            seasonal_empty=self.pick_seasonal_empty,
        )

    @rx.var
    def pick_help(self) -> str:
        return pick_step_help(
            self.pick_step,
            self.pick_source,
            single=self.pick_single_payment,
            seasonal_empty=self.pick_seasonal_empty,
        )

    @rx.var
    def pick_seasonal_empty(self) -> bool:
        """Read, and nothing approved: the card says so and its step is an empty state."""
        return (
            self.pick_seasonal_loaded and not self.pick_seasonal and not self.pick_seasonal_failed
        )

    @rx.var
    def pick_show_progress(self) -> bool:
        """«Paso N de M» only with more than one step, and not on the stickers' empty
        step (nothing to choose there: it only leads elsewhere)."""
        if self.pick_source == PICK_SEASONAL and self.pick_step > 1:
            if self.pick_seasonal_empty or not self.pick_seasonal_loaded:
                return False  # no bar that appears and vanishes while it loads
        return self.pick_total > 1

    @rx.var
    def pick_seasonal_pending_title(self) -> str:
        return seasonal_pending_title(self.pick_seasonal_pending)

    @rx.var
    def pick_reviewing(self) -> bool:
        """The step with «Enviar»: the last one (Tu menú and a single payment method have
        only that one)."""
        return self.pick_step >= self.pick_total and self.pick_source != ""

    @rx.var
    def pick_closing_soon(self) -> bool:
        """Less than an hour left: the chat's own pill goes under the title (spec §2)."""
        return self.open_thread.window_tone == "warn"

    @rx.var
    def pick_selected_product(self) -> ProductCardVM:
        if self.pick_source == PICK_PRODUCTS:
            for card in self.pick_products:
                if card.id == self.pick_selected:
                    return card
        return EMPTY_PRODUCT

    @rx.var
    def pay_confirm_title(self) -> str:
        name = self.open_thread.title
        # «Cliente de WhatsApp» is not a name: ask without it.
        return payment_confirm_title("" if name == unknown_contact("whatsapp") else name)

    @rx.var
    def pick_selected_payment(self) -> PaymentCardVM:
        if self.pick_source == PICK_PAYMENTS:
            for card in self.pick_payments:
                if card.id == self.pick_selected:
                    return card
        return PaymentCardVM()

    @rx.var
    def pick_selected_piece(self) -> PieceCardVM:
        if self.pick_source == PICK_OFFER:
            return self.pick_offer.piece if self.pick_offer.marked else EMPTY_PIECE
        if self.pick_source == PICK_PIECES:
            for card in self.pick_pieces:
                if card.id == self.pick_selected:
                    return card
        return EMPTY_PIECE

    @rx.var
    def pick_visible_products(self) -> list[ProductCardVM]:
        return filter_products(self.pick_products, self.pick_query)

    @rx.var
    def pick_show_search(self) -> bool:
        return len(self.pick_products) > PRODUCT_SEARCH_FROM

    @rx.var
    def pick_all_without_photo(self) -> bool:
        return bool(self.pick_products) and not any(c.has_photo for c in self.pick_products)

    @rx.var
    def pick_visible_pieces(self) -> list[PieceCardVM]:
        return pieces_in(self.pick_pieces, self.pick_piece_tab)

    @rx.var
    def pick_has_approved(self) -> bool:
        return bool(pieces_in(self.pick_pieces, PIECES_APPROVED))

    @rx.var
    def pick_has_unapproved(self) -> bool:
        return bool(pieces_in(self.pick_pieces, PIECES_UNAPPROVED))

    @rx.var
    def pick_as_text(self) -> bool:
        """A product without a photo goes as a text (name, price, the caption)."""
        card = self.pick_selected_product
        return self.pick_source == PICK_PRODUCTS and card.id != "" and not card.has_photo

    @rx.var
    def pick_preview_text(self) -> str:
        """The bubble's text exactly as it arrives (the backend's own text builder for a
        product without a photo)."""
        if self.pick_as_text:
            card = self.pick_selected_product
            return product_text(card.name, card.price_label, card.description, self.pick_caption)
        if self.pick_source == PICK_PAYMENTS:
            return self.pick_payment_caption
        return self.pick_caption.strip()

    @rx.var
    def pick_caption_count(self) -> str:
        return caption_count(self.pick_caption)

    @rx.var
    def pick_caption_error(self) -> str:
        return caption_error(self.pick_caption)

    @rx.var
    def pick_can_send(self) -> bool:
        if not self.pick_reviewing or self.pick_sending or self.pick_window_closed:
            return False
        if self.pick_source == PICK_MENU:
            return self.pick_menu.present and not self.pick_menu.empty
        if self.pick_source == PICK_DIRECTIONS:
            return self.pick_directions.present and not self.pick_directions.empty
        if self.pick_source == PICK_SEASONAL:
            chosen = self.pick_selected_seasonal
            # a video's optional caption still has WhatsApp's limit
            return chosen.id != "" and not (chosen.is_video and self.pick_caption_error)
        if self.pick_source == PICK_PAYMENTS:
            # the caption is the backend's (not editable here): only once it is read
            return (
                self.pick_selected_payment.id != ""
                and self.pick_payment_caption != ""
                and not self.pick_payment_loading
            )
        if self.pick_caption_error:
            return False
        if self.pick_source == PICK_PHOTO:
            return self.pick_photo_preview != ""
        if self.pick_source == PICK_PRODUCTS:
            return self.pick_selected_product.id != ""
        piece = self.pick_selected_piece
        # a video over 16 MB: WhatsApp would refuse it (m-24945889 §4)
        return piece.id != "" and not piece.too_large

    @rx.var
    def pick_send_label(self) -> str:
        if self.pick_sending:
            return SENDING_LABEL
        if self.pick_send_error == ALREADY_QUEUED_NOTICE:
            return SEND_AGAIN_LABEL
        return SEND_MENU_LABEL if self.pick_source == PICK_MENU else SEND_LABEL

    @rx.var
    def pick_seasonal_counts(self) -> list[int]:
        stickers = sum(1 for p in self.pick_seasonal if not p.is_video)
        return [stickers, len(self.pick_seasonal) - stickers]

    @rx.var
    def pick_seasonal_card(self) -> str:
        stickers, videos = self.pick_seasonal_counts
        if not self.pick_seasonal:
            return SEASONAL_EMPTY_CARD  # m-24986801 §4: the card is always there
        return seasonal_card_title(stickers, videos)

    @rx.var
    def pick_seasonal_line(self) -> str:
        return SEASONAL_EMPTY_LINE if self.pick_seasonal_empty else SEASONAL_LINE

    @rx.var
    def pick_seasonal_card_name(self) -> str:
        """The card's accessible name: its title and its line."""
        return f"{self.pick_seasonal_card}. {self.pick_seasonal_line}"

    @rx.var
    def pick_seasonal_both(self) -> bool:
        stickers, videos = self.pick_seasonal_counts
        return stickers > 0 and videos > 0

    @rx.var
    def pick_seasonal_shown(self) -> list[SeasonalPickVM]:
        """The open tab's kind (with both kinds), current season first."""
        if not self.pick_seasonal_both:
            return list(self.pick_seasonal)
        video = self.pick_seasonal_tab == "video"
        return [p for p in self.pick_seasonal if p.is_video == video]

    @rx.var
    def pick_seasonal_current(self) -> list[SeasonalPickVM]:
        return [p for p in self.pick_seasonal_shown if p.current]

    @rx.var
    def pick_seasonal_earlier(self) -> list[SeasonalPickVM]:
        return [p for p in self.pick_seasonal_shown if not p.current and not p.product]

    @rx.var
    def pick_seasonal_products(self) -> list[SeasonalPickVM]:
        """m-25017912: «De tus productos», after the seasons (founder 2026-11-12)."""
        return [p for p in self.pick_seasonal_shown if p.product]

    @rx.var
    def pick_selected_seasonal(self) -> SeasonalPickVM:
        if self.pick_source == PICK_SEASONAL:
            for card in self.pick_seasonal:
                if card.id == self.pick_selected:
                    return card
        return EMPTY_SEASONAL

    @rx.var
    def pick_profile_href(self) -> str:
        """«Ajustes de chats › Perfil» (the address and the map point), with the way back to this
        chat (`?volver=`, m-24945889 §1)."""
        back, account = self.chat_return_href, self.chat_account
        if not back and self.open_thread_id:  # opened before the address was known
            back = inbox_chat_href(self._connection_id, self.open_thread_id)
            account = self._connection_id
        return number_settings_href(PROFILE_ROUTE, back, account)

    @rx.var
    def pick_flow_object(self) -> str:
        """The address's `objeto`: the chosen product or piece (a UUID, else nothing)."""
        return self.pick_selected if _uuid(self.pick_selected) is not None else ""

    # --- plumbing ----------------------------------------------------------------------

    def _reset_picker(self) -> None:
        # A photo send in flight still needs its temp file: `_finish_pick_send` deletes it.
        in_flight = self.pick_sending
        self._pick_session = fresh_mark()
        self.pick_open = False
        self.pick_step = 1
        self.pick_source = ""
        self.pick_loading = False
        self.pick_error = ""
        self.pick_products = []
        self.pick_products_loaded = False
        self.pick_query = ""
        self.pick_pieces = []
        self.pick_pieces_loaded = False
        self.pick_piece_tab = PIECES_APPROVED
        self.pick_menu = EMPTY_MENU
        self.pick_offer = EMPTY_OFFER
        self.pick_directions = EMPTY_DIRECTIONS
        self.pick_seasonal = []
        self.pick_seasonal_loaded = False
        self.pick_seasonal_pending = 0
        self.pick_seasonal_failed = False
        self.pick_seasonal_tab = "sticker"
        self.pick_payments = []
        self.pick_payments_loaded = False
        self.pick_payment_caption = ""
        self.pick_payment_loading = False
        self.pick_sending = False
        self._set_pick_notice()
        self.pick_window_closed = False
        self._pick_thread = ""
        self._clear_pick_choice()
        self._clear_pick_photo(keep_file=in_flight)

    def _clear_pick_choice(self) -> None:
        self.pick_selected = ""
        self.pick_caption = ""
        self._pick_request_key = ""

    def _clear_pick_photo(self, *, keep_file: bool = False) -> None:
        self.pick_photo_preview = ""
        self.pick_photo_name = ""
        self.pick_photo_error = ""
        if not keep_file:
            discard_photo(self._pick_photo_path)
        self._pick_photo_path = ""
        self._pick_photo_type = ""
        self._pick_photo_hash = ""

    def _new_pick_intent(self) -> None:
        """A new thing to send is a new «Enviar» intent: a new request key."""
        self._pick_request_key = str(uuid4())
        self._say_chosen_doubt()

    def _set_pick_notice(self, text: str = "", *, failed: bool = False) -> None:
        self.pick_send_error, self.pick_send_failed = text, failed

    def _say_list_doubt(self) -> None:
        """m-25453522: on a list, or «¿De dónde?»: something sent from there may already have
        gone to this chat."""
        source = self.pick_source
        sources = MEDIA_SOURCES if source == PICK_MEDIA else (source,)
        if send_doubts.has_source(self._send_doubts, self.draft_chat, sources, now=self._now()):
            self._set_pick_notice(UNCONFIRMED_NOTICE)
        else:
            self._set_pick_notice()

    def _say_chosen_doubt(self) -> None:
        """The panel's notice for what is chosen now: whether that very thing may already
        have gone to this chat."""
        about, now = pick_about(self._pick_plan()), self._now()
        doubted = send_doubts.is_doubted(self._send_doubts, self.draft_chat, about, now=now)
        self._set_pick_notice(UNCONFIRMED_NOTICE if doubted else "")

    def _close_picker(self) -> list[rx.event.EventSpec]:
        """Closed (Volver al chat, ✕, Esc, the backdrop): the focus goes back to the «+»."""
        self._reset_picker()
        return [rx.call_script(close_flow_script(PICK_FLOW)), rx.call_script(ORBIT_FOCUS_SCRIPT)]

    # --- open, steps, close ------------------------------------------------------------

    @rx.event
    def open_pick(self, source: str) -> list[rx.event.EventSpec | rx.event.EventHandler] | None:
        """An option of the composer's «+» (m-24955785): the panel opens directly at that
        option's first step — no «¿Qué le quieres mandar?». Only while this chat may get a
        free-form message; choosing an option never sends anything."""
        if not self.can_compose or self.sending:
            return None
        if not isinstance(source, str) or source not in PICK_ORBIT_SOURCES:
            return None
        self._reset_picker()
        self.pick_open = True
        self._pick_thread = self.open_thread_id
        self.pick_source = source
        self.pick_step = 1
        events: list[rx.event.EventSpec | rx.event.EventHandler] = [settle_step("drawer")]
        if source == PICK_PRODUCTS:
            events.append(WhatsAppChatsState.load_pick_products)
        elif source == PICK_PIECES:
            events.append(WhatsAppChatsState.load_pick_pieces)
        elif source == PICK_MENU:
            self._new_pick_intent()
            events.append(WhatsAppChatsState.load_pick_menu)
        elif source == PICK_PAYMENTS:
            events.append(WhatsAppChatsState.load_pick_payments)
        elif source == PICK_OFFER:
            events.append(WhatsAppChatsState.load_pick_offer)
        elif source == PICK_DIRECTIONS:
            self._new_pick_intent()
            events.append(WhatsAppChatsState.load_pick_directions)
        elif source == PICK_MEDIA:
            # is anything approved? (the third «¿De dónde?» card says so)
            events.append(WhatsAppChatsState.load_pick_seasonal)
        self._say_list_doubt()
        return events

    @rx.event
    def choose_media_source(
        self, source: str
    ) -> list[rx.event.EventSpec | rx.event.EventHandler] | None:
        """«Fotos y videos» › «¿De dónde?» (m-24945889 §1): Tus piezas or De tu celular,
        then that source's own steps (2 and 3 of 3)."""
        if not isinstance(source, str) or source not in MEDIA_SOURCES:
            return None
        if not self.pick_open or self.pick_step != 1:
            return None
        if self.pick_source != PICK_MEDIA and self.pick_source not in MEDIA_SOURCES:
            return None
        if self.pick_source != source:
            self._clear_pick_choice()
            self._clear_pick_photo()
        self.pick_source = source
        self.pick_step = 2
        self.pick_error = ""
        self._say_list_doubt()
        events: list[rx.event.EventSpec | rx.event.EventHandler] = [settle_step("drawer")]
        if source == PICK_PIECES and not self.pick_pieces_loaded:
            events.append(WhatsAppChatsState.load_pick_pieces)
        if source == PICK_SEASONAL and not self.pick_seasonal_loaded:
            events.append(WhatsAppChatsState.load_pick_seasonal)
        return events

    @rx.event
    def set_picker_open(self, is_open: bool) -> list[rx.event.EventSpec] | None:
        """The drawer's ✕, Esc or the backdrop."""
        if not is_open and self.pick_open:
            return self._close_picker()
        return None

    @rx.event
    def close_picker(self) -> list[rx.event.EventSpec]:
        """«Volver al chat»."""
        return self._close_picker()

    @rx.event
    def choose_payment(
        self, method_id: str
    ) -> list[rx.event.EventSpec | rx.event.EventHandler] | None:
        """«¿Cuál forma de pago?» → «Revisa y envía»: the card's caption is read from the
        backend (the same text the menu sends, with the chat's order total)."""
        if not isinstance(method_id, str) or self.pick_source != PICK_PAYMENTS:
            return None
        if not any(c.id == method_id for c in self.pick_payments):
            return None
        if method_id != self.pick_selected:
            self.pick_selected = method_id
            self.pick_payment_caption = ""
            self._new_pick_intent()
        else:
            self._say_chosen_doubt()
        self.pick_step = 2
        return [settle_step("drawer"), WhatsAppChatsState.load_payment_preview]

    def _step_back_to(self, step: int) -> None:
        """Back keeps what was chosen and written (a step forward again finds it).
        Back to step 1 of «Fotos y videos» is «¿De dónde?» again."""
        self.pick_step = max(1, step)
        if self.pick_step == 1 and self.pick_source in MEDIA_SOURCES:
            self.pick_source = PICK_MEDIA
        self.pick_error = "" if self.pick_step == 1 else self.pick_error
        self._say_list_doubt()

    @rx.event
    def pick_back(self) -> rx.event.EventSpec | list[rx.event.EventSpec]:
        """«Atrás»; on step 1 it is «Volver al chat» and closes the panel (the «+» is not
        reopened: changing option is «+» again)."""
        if self.pick_step <= 1:
            return self._close_picker()
        self._step_back_to(self.pick_step - 1)
        return settle_step("drawer")

    @rx.event
    def restore_picker(self) -> rx.event.EventSpec | None:
        """The phone's «atrás» (the address moved under the drawer): one step back, or
        closed on step 1. An address that names the drawer while it is closed (a reload)
        is cleaned — nothing reopens by itself."""
        params = self.router.url.query_parameters
        if flow_param(params, LEGACY_PICK_FLOW, 3):
            # an address saved before m-24955785 (`?flujo=foto-menu`): tidied, never reopened
            return rx.call_script(close_flow_script(LEGACY_PICK_FLOW))
        requested = flow_param(params, PICK_FLOW, 3)
        if not self.pick_open:
            return rx.call_script(close_flow_script(PICK_FLOW)) if requested else None
        if not requested:
            self._reset_picker()
            return None
        if requested < self.pick_step:
            self._step_back_to(requested)
            return settle_step("drawer")
        return None

    @rx.event
    def clear_pick_query(self) -> None:
        """«Ver todos» after a search that found nothing."""
        self.pick_query = ""

    @rx.event
    def set_pick_query(self, value: str) -> None:
        self.pick_query = value[:80] if isinstance(value, str) else ""

    @rx.event
    def set_piece_tab(self, key: str | list[str]) -> None:
        if isinstance(key, str) and key in PIECE_TAB_KEYS:
            self.pick_piece_tab = key

    @rx.event
    def show_unapproved(self) -> None:
        self.pick_piece_tab = PIECES_UNAPPROVED

    @rx.event
    def choose_product(self, product_id: str) -> rx.event.EventSpec | None:
        if not isinstance(product_id, str) or self.pick_source != PICK_PRODUCTS:
            return None
        card = next((c for c in self.pick_products if c.id == product_id), None)
        if card is None:
            return None  # arrived over the wire; refuse an id the grid does not hold
        if product_id != self.pick_selected:
            self.pick_selected = product_id
            self.pick_caption = product_caption(
                card.name, card.price_label, food=self._pick_food, description=card.description
            )
            self._new_pick_intent()
        else:
            self._say_chosen_doubt()
        self.pick_step = 2
        return settle_step("drawer")

    @rx.event
    def set_seasonal_tab(self, key: str | list[str]) -> None:
        if key in ("sticker", "video"):
            self.pick_seasonal_tab = key  # type: ignore[assignment]

    @rx.event
    def choose_seasonal(self, media_id: str) -> rx.event.EventSpec | None:
        """«¿Qué le mandas?» → «Revisa y envía»: only an id the approved list holds."""
        if not isinstance(media_id, str) or self.pick_source != PICK_SEASONAL:
            return None
        if not any(p.id == media_id for p in self.pick_seasonal):
            return None
        if media_id != self.pick_selected:
            self.pick_selected = media_id
            self.pick_caption = ""  # a video's text is optional and starts empty
            self._new_pick_intent()
        else:
            self._say_chosen_doubt()
        self.pick_step = pick_total_steps(PICK_SEASONAL)
        return settle_step("drawer")

    @rx.event(background=True)
    async def load_pick_seasonal(self) -> None:
        """The brand's approved stickers and videos (the chat never sees anything else).
        A failure only hides the third card."""
        async with self:
            if not self.pick_open or self.pick_seasonal_loaded:
                return
            session, connection_id = self._pick_session, self._connection_id
            brand = self._pick_brand if self._pick_scope_for == connection_id else ""
            tenant_id = await self._tenant()
        connection = _uuid(connection_id)
        picks: list[SeasonalPickVM] = []
        pending = 0
        failed = False
        try:
            if tenant_id is None or connection is None:
                raise _NoSession
            gw = gateway()
            if not brand:
                scope = await asyncio.to_thread(gw.picker_scope, tenant_id, connection)
                brand = str(scope.brand_id) if scope.brand_id else ""
            brand_id = _uuid(brand)
            if brand_id is not None:
                picks = await asyncio.to_thread(
                    gw.approved_seasonal, tenant_id, connection, brand_id
                )
                if not picks:
                    # m-24986801 §4: the empty step says whether some wait for approval.
                    pending = await asyncio.to_thread(gw.seasonal_waiting, tenant_id, brand_id)
        except _NoSession:
            picks = []
        except Exception as exc:  # noqa: BLE001 — the step says so and offers a retry
            logger.warning("whatsapp chats seasonal list failed: %s", type(exc).__name__)
            picks, pending, failed = [], 0, True
        async with self:
            if self._pick_session != session or self._connection_id != connection_id:
                return  # the drawer closed or the chat changed meanwhile
            self.pick_seasonal = picks
            self.pick_seasonal_pending = pending
            self.pick_seasonal_failed = failed
            self.pick_seasonal_loaded = True
            stickers = sum(1 for p in picks if not p.is_video)
            self.pick_seasonal_tab = "sticker" if stickers else "video"

    @rx.event
    def choose_piece(self, piece_id: str) -> rx.event.EventSpec | None:
        if not isinstance(piece_id, str) or self.pick_source != PICK_PIECES:
            return None
        card = next((c for c in self.pick_pieces if c.id == piece_id), None)
        if card is None:
            return None
        if piece_id != self.pick_selected:
            self.pick_selected = piece_id
            self.pick_caption = card.caption
            self._new_pick_intent()
        else:
            self._say_chosen_doubt()
        self.pick_step = pick_total_steps(PICK_PIECES)
        return settle_step("drawer")

    @rx.event
    def set_pick_caption(self, value: str) -> None:
        # A little over the limit, so the count and «El texto admite…» can show it.
        self.pick_caption = value[: MAX_CAPTION_CHARS + 200] if isinstance(value, str) else ""

    @rx.event
    async def handle_pick_photo(self, files: list[rx.UploadFile]) -> rx.event.EventSpec | None:
        """A photo from the phone: checked here (type, 15 MB, 40 MP) and again by the
        backend; it waits in a private temp file, the browser gets a small preview."""
        if not self.pick_open or self.pick_source != PICK_PHOTO or self.pick_sending:
            return None
        if not files:
            return None
        upload = files[0]
        content_type = (upload.content_type or "").split(";", 1)[0].strip().lower()
        declared = getattr(upload, "size", None)
        if isinstance(declared, int) and declared > MAX_PHOTO_BYTES:
            self.pick_photo_error = PHOTO_TOO_LARGE  # refused before reading a byte
            return None
        try:
            data = await upload.read(MAX_PHOTO_BYTES + 1)  # one byte over says «too big»
        except Exception:  # noqa: BLE001 — the browser's stream, not ours
            self.pick_photo_error = PHOTO_UNREADABLE
            return None
        refusal = photo_refusal(content_type, len(data))
        if refusal:
            self.pick_photo_error = refusal
            return None
        try:
            path, preview, digest = await asyncio.to_thread(stage_pick_photo, data)
        except PhotoTooLarge:
            self.pick_photo_error = PHOTO_TOO_LARGE
            return None
        except Exception as exc:  # noqa: BLE001 — a corrupt file is the owner's to replace
            logger.warning("whatsapp chats photo preview failed: %s", type(exc).__name__)
            self.pick_photo_error = PHOTO_UNREADABLE
            return None
        name = (getattr(upload, "name", "") or "foto").split("/")[-1].split("\\")[-1]
        discard_photo(self._pick_photo_path)  # «Elegir otra foto»: the old one goes
        self._pick_photo_path = path
        self._pick_photo_type = content_type
        self._pick_photo_hash = digest
        self.pick_photo_preview = preview
        self.pick_photo_name = name[:120]
        self.pick_photo_error = ""
        self._new_pick_intent()
        self.pick_step = pick_total_steps(PICK_PHOTO)
        return settle_step("drawer")

    @rx.event
    def pick_photo_rejected(self, _files: Any = None) -> None:
        self.pick_photo_error = PHOTO_REJECTED

    @rx.event
    def pick_to_templates(self) -> list[rx.event.EventSpec | rx.event.EventHandler] | None:
        """The window closed while choosing: «Enviar un mensaje aprobado» closes the
        drawer and opens that list (one drawer at a time). A disconnected number keeps the
        panel, with the reason on it (m-25418735)."""
        if not self.pick_window_closed or not self.open_thread.account_ok:
            return None
        thread_id = self._pick_thread
        self._reset_picker()
        self._mark_window_closed(thread_id)
        handed = hand_over_flow_script(PICK_FLOW, "mensaje-chat")
        return [rx.call_script(handed), WhatsAppChatsState.open_templates]

    def _mark_window_closed(self, thread_id: str) -> None:
        self._change_row(
            thread_id,
            window_open=False,
            window_label=WINDOW_CLOSED_PILL,
            window_tone="neutral",
            # m-25027371: the header reads these — never «Quedan 5 min» on a closed chat
            window_line=WINDOW_CLOSED_LINE,
            window_line_tone="neutral",
        )

    @rx.event
    def retry_pick_list(self) -> rx.event.EventHandler | None:
        loaders = {
            PICK_PRODUCTS: WhatsAppChatsState.load_pick_products,
            PICK_PIECES: WhatsAppChatsState.load_pick_pieces,
            PICK_MENU: WhatsAppChatsState.load_pick_menu,
            PICK_PAYMENTS: WhatsAppChatsState.load_pick_payments,
            PICK_OFFER: WhatsAppChatsState.load_pick_offer,
            PICK_DIRECTIONS: WhatsAppChatsState.load_pick_directions,
        }
        if self.pick_source == PICK_PAYMENTS and self.pick_reviewing:
            return WhatsAppChatsState.load_payment_preview
        if self.pick_source == PICK_SEASONAL:
            self.pick_seasonal_loaded = False
            self.pick_seasonal_failed = False
            return WhatsAppChatsState.load_pick_seasonal
        return loaders.get(self.pick_source)

    # --- lists -------------------------------------------------------------------------

    @rx.event(background=True)
    async def load_pick_products(self) -> None:
        await self._load_pick(PICK_PRODUCTS)

    @rx.event(background=True)
    async def load_pick_pieces(self) -> None:
        await self._load_pick(PICK_PIECES)

    @rx.event(background=True)
    async def load_pick_menu(self) -> None:
        await self._load_pick(PICK_MENU)

    @rx.event(background=True)
    async def load_pick_offer(self) -> None:
        await self._load_pick(PICK_OFFER)
        async with self:
            offer = self.pick_offer
            if self.pick_source == PICK_OFFER and offer.marked and not offer.gone:
                # the one step IS the review: the piece and its caption, ready to edit
                if self.pick_selected != offer.piece.id:
                    self.pick_selected = offer.piece.id
                    self.pick_caption = offer.piece.caption
                    self._new_pick_intent()

    @rx.event(background=True)
    async def load_pick_directions(self) -> None:
        await self._load_pick(PICK_DIRECTIONS)

    @rx.event(background=True)
    async def load_pick_payments(self) -> AsyncIterator[rx.event.EventSpec | rx.event.EventHandler]:
        await self._load_pick(PICK_PAYMENTS)
        async with self:
            # one offered method: «Revisa y envía» IS the only step (spec §5; m-24955785 §4)
            only = (
                self.pick_open
                and self.pick_source == PICK_PAYMENTS
                and self.pick_step == 1
                and len(self.pick_payments) == 1
            )
            events = self.choose_payment(self.pick_payments[0].id) if only else None
            if only:
                self.pick_step = 1
        for event in events or []:
            yield event

    @rx.event(background=True)
    async def load_payment_preview(self) -> None:
        async with self:
            if self.pick_source != PICK_PAYMENTS or not self.pick_selected:
                return
            session, connection_id = self._pick_session, self._connection_id
            thread_id, method_id = self._pick_thread, self.pick_selected
            self.pick_payment_loading = True
            self.pick_error = ""
            tenant_id = await self._tenant()
        caption, error = "", ""
        try:
            tenant, connection = tenant_id, _uuid(connection_id)
            thread, method = _uuid(thread_id), _uuid(method_id)
            if tenant is None or connection is None or thread is None or method is None:
                raise _NoSession
            caption = await asyncio.to_thread(
                gateway().payment_card_preview, tenant, connection, thread, method
            )
        except _NoSession:
            error = _NO_SESSION
        except PaymentMethodNotFound:
            error = PAYMENT_GONE
        except Exception as exc:  # noqa: BLE001
            logger.error("whatsapp chats payment preview failed: %s", type(exc).__name__)
            error = PAYMENTS_FAILED
        async with self:
            if self._pick_session != session or self.pick_selected != method_id:
                return  # closed, another chat, or another method meanwhile
            self.pick_payment_loading = False
            self.pick_payment_caption = caption
            self.pick_error = error

    async def _load_pick(self, source: str) -> None:
        async with self:
            if not self.pick_open or self.pick_source != source or self.pick_loading:
                return
            session, connection_id = self._pick_session, self._connection_id
            need_scope = (
                source not in (PICK_MENU, PICK_DIRECTIONS) and self._pick_scope_for != connection_id
            )
            brand = self._pick_brand
            food = self._pick_food
            zone_name = self._zone_name
            self.pick_loading = True
            self.pick_error = ""
            tenant_id = await self._tenant()
        failed = {
            PICK_PRODUCTS: PRODUCTS_FAILED,
            PICK_PIECES: PIECES_FAILED,
            PICK_PAYMENTS: PAYMENTS_FAILED,
            PICK_OFFER: OFFER_FAILED,
            PICK_DIRECTIONS: DIRECTIONS_FAILED,
        }.get(source, MENU_FAILED)
        connection = _uuid(connection_id)
        gw = gateway()
        products: list[ProductCardVM] = []
        pieces: list[PieceCardVM] = []
        payments: list[PaymentCardVM] = []
        menu = EMPTY_MENU
        offer = EMPTY_OFFER
        directions = EMPTY_DIRECTIONS
        try:
            if tenant_id is None or connection is None:
                raise _NoSession
            if need_scope:
                scope = await asyncio.to_thread(gw.picker_scope, tenant_id, connection)
                brand = str(scope.brand_id) if scope.brand_id else ""
                food = is_food_business(scope.sector, scope.rubro)
            brand_id = _uuid(brand)
            if source == PICK_PRODUCTS and brand_id is not None:
                picks = await asyncio.to_thread(gw.list_products_for_chat, tenant_id, brand_id)
                products = build_product_cards(picks)
            elif source == PICK_PIECES and brand_id is not None:
                found = await asyncio.to_thread(gw.list_pieces_for_chat, tenant_id, brand_id)
                marked = await asyncio.to_thread(_marked_offer, gw, tenant_id, brand_id)
                offer_id = str(marked.draft_id) if marked is not None else ""
                pieces = build_piece_cards(found, _zone(zone_name), offer_id=offer_id)
            elif source == PICK_OFFER and brand_id is not None:
                promotion = await asyncio.to_thread(gw.weekly_promotion, tenant_id, brand_id)
                offer = OfferVM(present=True)
                if promotion is not None:
                    found = await asyncio.to_thread(gw.list_pieces_for_chat, tenant_id, brand_id)
                    zone = _zone(zone_name)
                    offer_id = str(promotion.draft_id)
                    offer = build_offer(
                        offer_id,
                        promotion.marked_at,
                        build_piece_cards(found, zone, offer_id=offer_id),
                        datetime.now(UTC),
                        zone,
                    )
            elif source == PICK_DIRECTIONS:
                directions = await asyncio.to_thread(gw.directions_preview, tenant_id, connection)
            elif source == PICK_PAYMENTS and brand_id is not None:
                offered = await asyncio.to_thread(
                    gw.list_payment_methods_for_chat, tenant_id, brand_id
                )
                payments = build_payment_cards(offered, _zone(zone_name), datetime.now(UTC))
            elif source == PICK_MENU:
                try:
                    preview = await asyncio.to_thread(gw.menu_preview, tenant_id, connection)
                except AttachmentRefused as refused:
                    if refused.reason != "no_menu":
                        raise
                    menu = MENU_NOT_ACTIVE_VM  # a state with its way out, not a failure
                else:
                    menu = build_menu_preview(preview)
        except _NoSession:
            failed = _NO_SESSION
            ok = False
        except Exception as exc:  # noqa: BLE001 — Postgres or R2 links: worded, never shown
            logger.error("whatsapp chats picker %s failed: %s", source, type(exc).__name__)
            ok = False
        else:
            ok = True
        async with self:
            if self._pick_session != session or self._connection_id != connection_id:
                return  # the drawer closed or the chat changed meanwhile
            self.pick_loading = False
            if not ok:
                self.pick_error = failed
                return
            if need_scope:
                self._pick_scope_for, self._pick_brand, self._pick_food = (
                    connection_id,
                    brand,
                    food,
                )
            if source == PICK_PRODUCTS:
                self.pick_products, self.pick_products_loaded = products, True
            elif source == PICK_PIECES:
                self.pick_pieces, self.pick_pieces_loaded = pieces, True
            elif source == PICK_PAYMENTS:
                self.pick_payments, self.pick_payments_loaded = payments, True
            elif source == PICK_OFFER:
                self.pick_offer = offer if offer.present else OfferVM(present=True)
            elif source == PICK_DIRECTIONS:
                self.pick_directions = directions
            else:
                self.pick_menu = menu

    # --- «Enviar» ------------------------------------------------------------------------

    def _begin_pick_send(self) -> PickSend | None:
        """Freeze one «Enviar» (None while another is in flight, or when nothing valid is
        on screen). Its request key is the intent's: a retry after a failure reuses it."""
        if not self.pick_can_send or not self.pick_open:
            return None
        if self.open_thread_id == "" or self.open_thread_id != self._pick_thread:
            return None
        if not self._pick_request_key:
            self._pick_request_key = str(uuid4())
        self.pick_sending = True
        self._set_pick_notice()
        return self._pick_plan()

    def _pick_plan(self) -> PickSend:
        """What the panel would send as it is now."""
        return PickSend(
            session=self._pick_session,
            source=self.pick_source,
            thread_id=self._pick_thread,
            connection_id=self._connection_id,
            request_key=self._pick_request_key,
            item_id=self.pick_selected,
            caption=self.pick_caption,
            photo_path=self._pick_photo_path,
            photo_type=self._pick_photo_type,
            photo_name=self.pick_photo_name,
            photo_hash=self._pick_photo_hash,
            as_text=self.pick_as_text,
            caption_allowed=not (
                self.pick_source == PICK_SEASONAL and not self.pick_selected_seasonal.is_video
            ),
        )

    def _finish_pick_send(self, plan: PickSend, error: str, *, failed: bool = True) -> bool:
        """Apply the outcome. False when it is stale (the drawer closed or the chat
        changed): nothing on screen moves, the refresh shows what really went."""
        if self._pick_session != plan.session or self.open_thread_id != plan.thread_id:
            # The drawer closed while it was sending: its photo is no one's now.
            if plan.photo_path and plan.photo_path != self._pick_photo_path:
                discard_photo(plan.photo_path)
            return False
        self.pick_sending = False
        if error:
            self._set_pick_notice(error, failed=failed)
            self.pick_window_closed = error == PICK_WINDOW_CLOSED
            if self.pick_window_closed:
                self._mark_window_closed(plan.thread_id)
            return True
        self._reset_picker()
        # «Tu menú» hands the chat back to the automation (backend, founder 2026-11-04);
        # everything else is a takeover.
        self._mark_paused(plan.thread_id, plan.source != PICK_MENU)
        return True

    @rx.event(background=True)
    async def send_pick(self) -> AsyncIterator[rx.event.EventSpec | rx.event.EventHandler]:
        """The owner's «Enviar» / «Enviar el menú» — the only path the picker queues by."""
        async for event in self._send_pick():
            yield event

    async def _send_pick(self) -> AsyncIterator[rx.event.EventSpec | rx.event.EventHandler]:
        async with self:
            plan = self._begin_pick_send()
            if plan is None:
                return
            about = pick_about(plan)
            chat = chat_key(plan.connection_id, plan.thread_id)
            key, reused = self._claim_send_key(chat, about, plan.source, plan.request_key)
            self._pick_request_key = key
            plan = dataclasses.replace(plan, request_key=key)
            chat_title = self.thread_row.title
            tenant_id = await self._tenant()
            login = await self._login()
        thread, connection = _uuid(plan.thread_id), _uuid(plan.connection_id)
        error, unknown, found, next_key = "", False, "none", plan.request_key
        try:
            if tenant_id is None or thread is None or connection is None:
                raise _NoSession
            user = await self._acting_user(tenant_id)
            if user is None:
                error = _NO_USER
            else:
                if reused:
                    found, next_key = await self._earlier_try(
                        tenant_id,
                        plan.thread_id,
                        plan.connection_id,
                        about,
                        plan.source,
                        plan.request_key,
                    )
                    if found == "unsent":
                        async with self:
                            intent = (self._pick_session, self._pick_request_key)
                            if intent == (plan.session, plan.request_key):
                                self._pick_request_key = next_key
                        plan = dataclasses.replace(plan, request_key=next_key)
                        reused = False
                if found != "queued":
                    with acting_login(login):
                        await asyncio.to_thread(
                            call_pick, gateway(), plan, tenant_id, connection, thread, user
                        )
        except _NoSession:
            error = _NO_SESSION
        except NotAMember as gone:
            error = gone.message
        except Exception as exc:  # noqa: BLE001 — every refusal is worded by `pick_send_error`
            refusals = (WindowClosed, AccountDisconnected, AttachmentRefused, LookupError)
            if not isinstance(exc, refusals):
                logger.error("whatsapp chats picker send failed: %s", type(exc).__name__)
            error = pick_send_error(exc, plan)
            # The fallback wording: no refusal `pick_send_error` knows.
            unknown = error == send_failed_message(plan.source, as_text=plan.as_text)
        if found == "queued":
            async with self:
                chosen_since = self._pick_request_key != plan.request_key
                ours = self._finish_pick_send(plan, ALREADY_QUEUED_NOTICE, failed=False)
                if ours and chosen_since:
                    self._say_chosen_doubt()  # «Atrás» and another thing: not about that one
                elif ours:
                    self._pick_request_key = next_key
            if chosen_since or not ours:
                toast = already_queued_toast(chat_title, "tu mensaje")
                yield rx.toast.warning(toast, duration=_TOAST_MS * 2)
            yield WhatsAppChatsState.refresh
            yield _inbox_list_refresh()
            return
        toast = None
        async with self:
            if self._was_told(plan.request_key) and unknown:
                error, unknown = "", False  # a second try saw it queued and said so
            if error:
                ours = self._pick_session == plan.session and self.open_thread_id == plan.thread_id
                # Both refusals come after the key is looked up: nothing was queued with it.
                # With a fresh key, a doubt on it is another try's: that one stays.
                if reused and error in (PICK_WINDOW_CLOSED, ACCOUNT_BLOCKED_NOTICE):
                    self._drawer_settled(plan.thread_id, plan.connection_id, plan.request_key)
                unknown = unknown or self._drawer_unsure(
                    plan.thread_id, plan.connection_id, plan.request_key, ours=ours
                )
                lost = drawer_lost_toast(chat_title, "tu mensaje", error, unknown=unknown)
                toast = self._drawer_refused(
                    plan.thread_id,
                    plan.connection_id,
                    lost,
                    ours=ours,
                    doubt=unknown,
                    request_key=plan.request_key,
                    about=about,
                    source=plan.source,
                )
                if error == PICK_WINDOW_CLOSED and not ours:
                    self._mark_window_closed(plan.thread_id)
                if not (unknown or reused):
                    self._release_send_key(chat, plan.request_key)
            else:
                if reused:
                    self._queued_keys = self._queued_keys | {plan.request_key}
                self._drawer_settled(plan.thread_id, plan.connection_id, plan.request_key)
                self._drawer_went(plan.thread_id, about)
            current = self._finish_pick_send(
                plan, UNCONFIRMED_NOTICE if toast and unknown else error
            )
        if error:
            if toast:
                yield toast
            # An unknown outcome too: it may be in the chat already.
            if unknown or error in (PICK_WINDOW_CLOSED, ACCOUNT_BLOCKED_NOTICE):
                yield WhatsAppChatsState.refresh
                yield _inbox_list_refresh()
            return
        if current:
            yield rx.call_script(close_flow_script(PICK_FLOW))
            yield rx.toast.success(_QUEUED, duration=_TOAST_MS)
        yield WhatsAppChatsState.refresh
        yield _inbox_list_refresh()
        yield PendingState.refresh_now

    # ==================================================================================
    # «Pago recibido» / «No lo encuentro» (m-24955648, spec §4) — only the owner's tap
    # ==================================================================================

    def _reset_payment_confirm(self) -> None:
        self.pay_confirm_open = False
        self.pay_message = ""
        self.pay_error = ""
        self.pay_window_closed = False
        self._pay_disconnected = False
        self.pay_busy = False
        self._pay_thread = ""
        self._pay_request_key = ""

    @rx.event
    def open_payment_confirm(self) -> None:
        """«Pago recibido»: the sheet with the exact message that would go out."""
        if not self.payment.can_confirm or not self.open_thread_id:
            return
        self._reset_payment_confirm()
        self.pay_confirm_open = True
        # the order's own text (pay on delivery has its own), the default otherwise
        self.pay_message = self.payment.confirm_text or CONFIRM_TEXT
        self.pay_window_closed = not self.can_compose
        self._pay_disconnected = not self.open_thread.account_ok
        if self.pay_window_closed:
            self.pay_error = (
                PAYMENT_DISCONNECTED_NOTICE if self._pay_disconnected else PAYMENT_WINDOW_CLOSED
            )
        self._pay_thread = self.open_thread_id
        self._pay_request_key = str(uuid4())

    @rx.event
    def set_payment_confirm_open(self, is_open: bool) -> None:
        if not is_open and not self.pay_busy:
            self._reset_payment_confirm()
            self._warn_drawer_doubt()

    @rx.event
    def set_pay_message(self, value: str) -> None:
        self.pay_message = value[:1000] if isinstance(value, str) else ""
        if not self.pay_window_closed:
            self.pay_error = ""

    @rx.event
    def payment_not_found(self) -> rx.event.EventSpec | None:
        """«No lo encuentro»: sends nothing — the text goes into the composer, and the
        owner sends it with «Enviar»."""
        if not self.can_compose or not self.open_thread_id:
            return None
        self.draft_text = NOT_FOUND_TEXT
        return rx.toast.info(PAYMENT_NOT_FOUND_NOTE, duration=_TOAST_MS)

    @rx.event(background=True)
    async def confirm_payment(self) -> AsyncIterator[rx.event.EventSpec | rx.event.EventHandler]:
        """«Enviar y marcar pagado»: the owner's message, then the mark (the backend
        marks nothing when the 24 h window refuses the message)."""
        async for event in self._pay(silent=False):
            yield event

    @rx.event(background=True)
    async def mark_paid_silent(self) -> AsyncIterator[rx.event.EventSpec | rx.event.EventHandler]:
        """«Marcar pagado sin avisar» — only offered once the window is closed."""
        async for event in self._pay(silent=True):
            yield event

    async def _pay(
        self, *, silent: bool
    ) -> AsyncIterator[rx.event.EventSpec | rx.event.EventHandler]:
        async with self:
            if self.pay_busy or not self.pay_confirm_open:
                return
            if self.open_thread_id != self._pay_thread or not self._pay_thread:
                return
            if silent != self.pay_window_closed:
                return  # the message only while it can go; «sin avisar» only once it cannot
            message = self.pay_message.strip()
            if not silent and not message:
                self.pay_error = PAYMENT_MESSAGE_EMPTY
                return
            self.pay_busy = True
            self.pay_error = ""
            thread_id, connection_id = self._pay_thread, self._connection_id
            request_key = self._pay_request_key
            chat_title = self.thread_row.title
            tenant_id = await self._tenant()
            login = await self._login()
        thread, connection = _uuid(thread_id), _uuid(connection_id)
        error, closed, disconnected, unknown = "", False, False, False
        try:
            if tenant_id is None or thread is None or connection is None:
                raise _NoSession
            user = await self._acting_user(tenant_id)
            if user is None:
                error = _NO_USER
            elif silent:
                with acting_login(login):
                    await asyncio.to_thread(
                        gateway().mark_paid_without_message, tenant_id, connection, thread, user
                    )
            else:
                with acting_login(login):
                    await asyncio.to_thread(
                        gateway().confirm_payment,
                        tenant_id,
                        connection,
                        thread,
                        user,
                        message,
                        request_key,
                    )
        except _NoSession:
            error = _NO_SESSION
        except NotAMember as gone:
            error = gone.message
        except WindowClosed:
            error, closed = PAYMENT_WINDOW_CLOSED, True
        except AccountDisconnected:
            error, disconnected = PAYMENT_DISCONNECTED_NOTICE, True
        except NoPendingPayment:
            error = PAYMENT_ALREADY
        except Exception as exc:  # noqa: BLE001 — worded, never shown
            logger.error("whatsapp chats payment confirm failed: %s", type(exc).__name__)
            error, unknown = PAYMENT_CONFIRM_FAILED, not silent
        toast = None
        async with self:
            ours = (
                self.open_thread_id == thread_id
                and self.pay_confirm_open
                and self._pay_request_key == request_key
            )
            if error:
                # Both refusals come after the key is looked up: nothing was queued with it.
                if closed or disconnected:
                    self._drawer_settled(thread_id, connection_id, request_key)
                # «Already paid» does not prove the notice did not go (an earlier try).
                if silent or error == PAYMENT_ALREADY:
                    lost = silent_payment_toast(chat_title, already=error == PAYMENT_ALREADY)
                else:
                    unknown = unknown or self._drawer_unsure(
                        thread_id, connection_id, request_key, ours=ours
                    )
                    if closed or disconnected:
                        lost = unsent_payment_toast(chat_title, _away_reason(error))
                    else:
                        lost = drawer_lost_toast(
                            chat_title, "el aviso de pago", error, unknown=unknown
                        )
                toast = self._drawer_refused(
                    thread_id,
                    connection_id,
                    lost,
                    ours=ours,
                    doubt=unknown,
                    request_key=request_key,
                )
                if ours:
                    self.pay_busy = False
                    self.pay_error = PAYMENT_UNCONFIRMED if toast and unknown else error
                    self.pay_window_closed = self.pay_window_closed or closed or disconnected
                    self._pay_disconnected = self._pay_disconnected or disconnected
                if closed:
                    self._mark_window_closed(thread_id)
                if disconnected:
                    self._mark_disconnected(thread_id)
            elif not ours:
                if not silent:
                    self._drawer_settled(thread_id, connection_id, request_key)
                return  # another chat is open now: the refresh shows what happened
            else:
                was_disconnected = self._pay_disconnected
                self._reset_payment_confirm()
                if not silent:
                    self._drawer_settled(thread_id, connection_id, request_key)
                    self._mark_paused(thread_id, True)
                self._warn_drawer_doubt()  # another drawer's, held back by this sheet
        if error:
            if toast:
                yield toast
            if closed or disconnected:
                yield WhatsAppChatsState.refresh
                yield _inbox_list_refresh()
            return
        toast = PAYMENT_PAID_SILENT_TOAST if silent else PAYMENT_PAID_TOAST
        if silent and was_disconnected:
            toast = PAYMENT_PAID_DISCONNECTED_TOAST
        yield rx.toast.success(toast, duration=_TOAST_MS)
        yield WhatsAppChatsState.refresh
        yield _inbox_list_refresh()

    # ==================================================================================
    # Header actions
    # ==================================================================================

    @rx.event(background=True)
    async def take_over(self) -> AsyncIterator[rx.event.EventSpec]:
        async for event in self._act("takeover"):
            yield event

    @rx.event(background=True)
    async def resume_menu(self) -> AsyncIterator[rx.event.EventSpec]:
        async for event in self._act("resume"):
            yield event

    @rx.event(background=True)
    async def close_conversation(self) -> AsyncIterator[rx.event.EventSpec]:
        async for event in self._act("close"):
            yield event

    @rx.event(background=True)
    async def reopen_conversation(self) -> AsyncIterator[rx.event.EventSpec]:
        async for event in self._act("reopen"):
            yield event

    @rx.event(background=True)
    async def assign_to(self, agent_id: str) -> AsyncIterator[rx.event.EventSpec]:
        """The «Asignar» select; `UNASSIGNED` (a Radix item cannot carry "") unassigns."""
        value = "" if agent_id == UNASSIGNED or not isinstance(agent_id, str) else agent_id
        async for event in self._act("assign", agent_id=value):
            yield event

    @rx.event(background=True)
    async def confirm_order(self, key: str) -> AsyncIterator[rx.event.EventSpec]:
        """«Confirmar pedido» (m-25379654): `key` is the card the owner tapped."""
        async with self:
            if not self.order.confirm_key:
                return
            self.confirm_error = ""
            if key != self.order.confirm_key:
                self._refuse_confirm()
                return
            order = self._order_raw
            seen = self._stock_checks[order.source_message_id]

        def call(tenant: UUID, connection: UUID, thread: UUID, user: UUID) -> object:
            return gateway().confirm_order(
                tenant, connection, thread, user, order.source_message_id, seen
            )

        async for event in self._act("confirm_order", call=call):
            yield event

    def _refuse_confirm(self) -> None:
        self.confirm_error = CONFIRM_ORDER_CHANGED
        self._confirm_error_order = self._order_raw.source_message_id if self._order_raw else None
        self._set_banner(CONFIRM_ORDER_CHANGED, "warn")

    async def _act(
        self,
        action: str,
        agent_id: str = "",
        call: Callable[[UUID, UUID, UUID, UUID], object] | None = None,
    ) -> AsyncIterator[rx.event.EventSpec]:
        async with self:
            if self.acting or not self.open_thread_id:
                return
            if action == "assign" and agent_id and agent_id not in {a.user_id for a in self.agents}:
                return  # arrived over the wire; refuse an id the team list does not hold
            self.acting = action
            self.banner = ""
            thread_id, connection_id = self.open_thread_id, self._connection_id
            tenant_id = await self._tenant()
            login = await self._login()
        thread, connection = _uuid(thread_id), _uuid(connection_id)
        gw = gateway()
        try:
            if tenant_id is None or thread is None or connection is None:
                raise _NoSession
            user = None
            if action == "takeover" or call is not None:
                user = await self._acting_user(tenant_id)
                if user is None:
                    async with self:
                        self.acting = ""
                        self._set_banner(_NO_USER, "error")
                    return
            # m-25027374: the login acts; the membership check runs where a service makes
            # it (today the sends: close/reopen/assign have none in either channel).
            with acting_login(login):
                if call is not None:
                    result = await asyncio.to_thread(call, tenant_id, connection, thread, user)
                elif action == "takeover":
                    await asyncio.to_thread(gw.takeover, tenant_id, connection, thread, user)
                elif action == "resume":
                    await asyncio.to_thread(gw.resume, tenant_id, connection, thread)
                elif action == "close":
                    await asyncio.to_thread(gw.close, tenant_id, connection, thread)
                elif action == "reopen":
                    await asyncio.to_thread(gw.reopen, tenant_id, connection, thread)
                elif action == "assign":
                    agent = _uuid(agent_id) if agent_id else None
                    await asyncio.to_thread(gw.assign, tenant_id, connection, thread, agent)
        except _NoSession:
            async with self:
                self.acting = ""
                self._set_banner(_NO_SESSION, "error")
            return
        except NotAMember as gone:
            async with self:
                self.acting = ""
                self._set_banner(gone.message, "error")
            return
        except (ThreadNotFound, DispatchThreadNotFound):
            async with self:
                self.acting = ""
                self._set_banner(_THREAD_GONE, "warn")
            yield WhatsAppChatsState.refresh
            yield _inbox_list_refresh()
            return
        except OrderChanged:
            async with self:
                self.acting = ""
                if self.open_thread_id == thread_id:
                    self._refuse_confirm()
            yield WhatsAppChatsState.refresh
            return
        except UnknownAgent:
            async with self:
                self.acting = ""
                self._set_banner(_UNKNOWN_AGENT, "warn")
            return
        except (*_DISPATCH_REFUSALS, ApprovalRequired) as exc:
            logger.error("whatsapp chats %s refused: %s", action, type(exc).__name__)
            async with self:
                self.acting = ""
                self._set_banner(_ACTION_FAILED, "error")
            return
        except Exception as exc:  # noqa: BLE001 — C1: worded, never a stuck header button
            logger.error("whatsapp chats %s failed: %s", action, type(exc).__name__)
            async with self:
                self.acting = ""
                self._set_banner(_ACTION_FAILED, "error")
            return
        async with self:
            self.acting = ""
            if action in ("takeover", "resume"):
                self._mark_paused(thread_id, action == "takeover")
            elif action in ("close", "reopen"):
                closed = action == "close"
                self._change_row(thread_id, status="closed" if closed else "open", is_closed=closed)
        if action == "confirm_order":
            text = CONFIRM_ORDER_TOAST_STOCK if result else CONFIRM_ORDER_TOAST
            yield rx.toast.success(text, duration=_TOAST_MS)
        yield WhatsAppChatsState.refresh
        yield _inbox_list_refresh()
