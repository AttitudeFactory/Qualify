"""The seam between the Chats tab of `/whatsapp` (WA-11, QUA-210) and the real backend.

**In process, not over HTTP** — same posture as `connections_provider.py` and
`inbox_provider.py`: the Reflex app calls `qualify_api.whatsapp.chats.ChatService` (the
very service `http/whatsapp_routes.py` wraps, WA-10) with the session's tenant, and RLS
(`tenant_session`, the `qualify_app` role) scopes every statement. Nothing here talks to
Meta: a send is a `whatsapp_outbox` row that the WA-08 sender drains, and the service
refuses it BEFORE writing when the 24 h window is closed (`WindowClosed`).

What this module adds on top of the service — four small reads the service does not
expose, all through `tenant_session` (`PostgresChatsStore`):

- the tenant's **team** (`users`, RLS-scoped: 1 login = 1 tenant, migration 0008) for
  «Asignar» and the row initials;
- the **acting user**: `AuthState` carries the login email, not a user id, so it is
  resolved here against `users (tenant_id, email)` (`uq_users_tenant_email`) — the id the
  service records as `paused_by_user_id` / `created_by_user_id`;
- the thread's **`whatsapp_thread_state.context`**, from which `orders.read_order` builds
  the order card and `orders.order_ready_text` the «Pedido listo» reply (WA-15) — and,
  from that same read, `read_previous_orders` / `cart_message_ids` (m-25018684);
- the thread's **unsent `whatsapp_outbox` rows** (pending / sending / failed / dead): a
  person's reply is not a `messages` row until the sender delivers it, and a refused one
  (`window_closed`, Meta `131047`) never becomes one — the backend docs say «WA-11 shows
  it», and this is where it comes from;
- the tenant's **IANA zone**, so every time on screen is local (same rule as the
  Planificador's `tenant_timezone`).

**Inbound media (0061)** goes through the very `MediaLocator` the HTTP route
`GET /api/whatsapp/media/{message_id}` uses (`whatsapp.media.production_media_locator`:
download from Meta on the first request, copy to R2, answer a 15-minute public-media
URL), called in process: `media_url` returns that URL or raises the locator's own
`MediaMessageNotFound` / `MediaNotCaptured` / `MediaExpired` / `MediaUnavailable`. The
locator is built lazily, once; a build failure (R2 / Redis / public base URL / Meta env
missing) surfaces as `MediaUnavailable` and is retried on the next request instead of
being cached. Number scoping is the state's: it only asks for message ids of the
conversation it loaded through `conversation` (which `_owned` already scoped to the
number); RLS bounds the read to the tenant either way.

**Number scoping.** A chat opens on its number (the `cuenta` of its address in «Por
responder», checked to be one of the business's). Since m-25029799 there is no number
list here: the single list of «Por responder» (`inbox.unified`) lists the chats.
Every thread-level call re-reads the thread and refuses (`ThreadNotFound`) one that
belongs to another number of the same tenant, so a stale or forged thread id from the
browser can never act across numbers — RLS already stops it across tenants.

**Approved messages from an expired chat (m-24848535).** `template_options` and
`send_template` go through `qualify_api.whatsapp.template_reply.TemplateReplyService`,
scoped to the number like every other thread call: the service decides which approved
templates this person may receive (follow-ups after a chat, promotions only with an
explicit opt-in) and refuses the rest server-side; the send is a `template_reply` outbox
row keyed by the screen's `request_key`, so a double tap queues once.

**The send panel — the composer's «+» (m-24945888, m-24955785).**
`list_products_for_chat`, `list_pieces_for_chat`, `menu_preview` and
the four sends (`send_product`, `send_piece`, `send_menu_list`, `send_photo`) are thin
wrappers over `qualify_api.whatsapp.attachments.ChatAttachmentService`, scoped to the
number like every other thread call. The service owns every rule (window, takeover, R2
copy, size/type, caption length, provenance); a refusal is its `AttachmentRefused`
(`reason`), `ProductNotFound` / `PieceNotFound`, or the chat's `WindowClosed`. A
product photo's `thumb_url` is "" when it lives in the local upload store — the page
resolves `thumb_key` with `rx.get_upload_url`, like the catalog screen.

All functions are blocking (SQLAlchemy is synchronous): the state runs them through
`asyncio.to_thread`. `ChatsGateway` takes the service and the store by injection so
`test_whatsapp_chats_provider.py` drives it with the in-memory repositories.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol
from uuid import UUID

from qualify_api.assisted.approval import HumanApproval
from qualify_api.inbox.dispatch import ChatDispatcher
from qualify_api.tenancy.models import Tenant, User
from qualify_api.whatsapp.attachments import (
    ChatAttachmentService,
    MenuPreview,
    PaymentPick,
    PiecePick,
    ProductPick,
)
from qualify_api.whatsapp.chats import (
    ButtonsSend,
    ChatService,
    KeyState,
    MediaLocator,
    MediaUnavailable,
    MessageRecord,
    ReplyButton,
    TextSend,
    ThreadNotFound,
    ThreadSummary,
)
from qualify_api.whatsapp.models import WhatsAppOutboxItem, WhatsAppThreadState
from qualify_api.whatsapp.order_confirm import StockCheck, check_stock, confirm_order
from qualify_api.whatsapp.orders import (
    OrderSummary,
    PreviousOrder,
    cart_message_ids,
    order_ready_request_key,
    order_ready_text,
    read_order,
    read_previous_orders,
)
from qualify_api.whatsapp.payment_status import PaymentStatus, PaymentStatusService
from qualify_api.whatsapp.template_reply import TemplateReplyOptions, TemplateReplyService
from qualify_shared.db.session import tenant_session
from sqlalchemy import func, select

from . import chat_sent_media
from .chat_sent_preview_vm import MediaRef, SentMedia, sent_preview
from .whatsapp_chats_vm import (
    MESSAGES_PAGE,
    AgentVM,
    DirectionsVM,
    SeasonalPickVM,
    UnsentItem,
    build_agent_vm,
    build_seasonal_picks,
    clean_titles,
    map_href,
    outbox_text,
    unsent_vm_id,
)

logger = logging.getLogger(__name__)

DEFAULT_TIMEZONE = "America/Bogota"
UNSENT_STATUSES = ("pending", "sending", "failed", "dead")
#: A refused reply stays visible this long; older failures are history, not a to-do.
FAILED_VISIBLE_FOR = timedelta(days=7)
UNSENT_LIMIT = 20


class NoOrder(LookupError):
    """«Pedido listo» on a thread whose state holds no confirmed order."""


# ======================================================================================
# Store: the reads the ChatService does not expose
# ======================================================================================


class ChatsStore(Protocol):
    def agents(self, tenant_id: UUID) -> list[AgentVM]: ...

    def user_id_for_email(self, tenant_id: UUID, email: str) -> UUID | None: ...

    def thread_context(self, tenant_id: UUID, thread_id: UUID) -> dict[str, Any]: ...

    def unsent(self, tenant_id: UUID, thread_id: UUID, now: datetime) -> list[UnsentItem]: ...

    def timezone(self, tenant_id: UUID) -> str: ...

    def stock_checks(self, tenant_id: UUID, orders: Sequence[OrderSummary]) -> list[StockCheck]: ...


class PostgresChatsStore:
    """`tenant_session(tenant_id)` per call — the only sanctioned door."""

    def agents(self, tenant_id: UUID) -> list[AgentVM]:
        with tenant_session(tenant_id) as session:
            rows = session.execute(
                select(User.id, User.display_name, User.email).order_by(
                    func.lower(User.display_name), User.id
                )
            ).all()
        return [build_agent_vm(str(r.id), r.display_name, r.email) for r in rows]

    def user_id_for_email(self, tenant_id: UUID, email: str) -> UUID | None:
        if not email.strip():
            return None
        with tenant_session(tenant_id) as session:
            return session.execute(
                select(User.id).where(func.lower(User.email) == email.strip().lower())
            ).scalar_one_or_none()

    def thread_context(self, tenant_id: UUID, thread_id: UUID) -> dict[str, Any]:
        with tenant_session(tenant_id) as session:
            context = session.execute(
                select(WhatsAppThreadState.context).where(
                    WhatsAppThreadState.thread_id == thread_id
                )
            ).scalar_one_or_none()
        return dict(context) if isinstance(context, dict) else {}

    def unsent(self, tenant_id: UUID, thread_id: UUID, now: datetime) -> list[UnsentItem]:
        with tenant_session(tenant_id) as session:
            rows = session.execute(
                select(
                    WhatsAppOutboxItem.id,
                    WhatsAppOutboxItem.status,
                    WhatsAppOutboxItem.payload,
                    WhatsAppOutboxItem.created_at,
                    WhatsAppOutboxItem.error_code,
                    WhatsAppOutboxItem.preview_text,
                    WhatsAppOutboxItem.attachment,
                )
                .where(
                    WhatsAppOutboxItem.thread_id == thread_id,
                    WhatsAppOutboxItem.status.in_(UNSENT_STATUSES),
                    WhatsAppOutboxItem.created_at >= now - FAILED_VISIBLE_FOR,
                )
                .order_by(WhatsAppOutboxItem.created_at.desc())
                .limit(UNSENT_LIMIT)
            ).all()
        return [
            UnsentItem(
                id=str(r.id),
                status=r.status,
                # 0087: a template reply carries the text the person reads.
                text=r.preview_text or outbox_text(r.payload or {}),
                created_at=r.created_at,
                error_code=r.error_code,
                payload=dict(r.payload) if isinstance(r.payload, dict) else None,
                attachment=dict(r.attachment) if isinstance(r.attachment, dict) else None,
            )
            for r in reversed(rows)
        ]

    def timezone(self, tenant_id: UUID) -> str:
        with tenant_session(tenant_id) as session:
            zone = session.execute(
                select(Tenant.timezone).where(Tenant.id == tenant_id)
            ).scalar_one_or_none()
        return zone or DEFAULT_TIMEZONE

    def stock_checks(self, tenant_id: UUID, orders: Sequence[OrderSummary]) -> list[StockCheck]:
        return check_stock(tenant_id, orders)


# ======================================================================================
# Read shapes
# ======================================================================================


@dataclass(frozen=True)
class Conversation:
    """One thread's newest page, plus what decorates it."""

    summary: ThreadSummary
    messages: list[MessageRecord]
    unsent: list[UnsentItem]
    order: OrderSummary | None
    has_more: bool
    #: m-25018684: the archived orders (newest first) and the wamids of the carts still
    #: on record — from the same `thread_context` read as `order`.
    previous_orders: tuple[PreviousOrder, ...] = ()
    cart_ids: frozenset[str] = frozenset()
    #: Founder's report 2026-11-30: the business's sent stickers, photos and videos of
    #: this page (and of `unsent`), keyed by bubble id (`chat_sent_media.resolve`).
    sent_media: dict[str, SentMedia] = field(default_factory=dict)
    #: m-25192038: «Pedido listo» already went out for the current `order`.
    order_ready_sent: bool = False
    #: m-25379654: `source_message_id` → what confirming would find (or would have found),
    #: for each order on record that still awaits the owner.
    stock_checks: dict[str | None, StockCheck] = field(default_factory=dict)


@dataclass(frozen=True)
class OlderPage:
    messages: list[MessageRecord]
    has_more: bool
    sent_media: dict[str, SentMedia] = field(default_factory=dict)


@dataclass(frozen=True)
class PickerScope:
    """What the send panel needs about the number: the business whose products and pieces
    it lists (`None` when the number has none), and its rubro as «Tu marca» saved it —
    the niche key and the owner's own words — so the caption asks the right question."""

    brand_id: UUID | None
    sector: str = ""
    rubro: str = ""


def picker_scope(tenant_id: UUID, connection_id: UUID) -> PickerScope:
    """Postgres only, under RLS (`number_scope`, `BrandKitStore`): no Graph call."""
    from qualify_api.creative.brand_kit_store import BrandKitStore  # noqa: PLC0415

    from .whatsapp_menu_provider import number_scope  # noqa: PLC0415
    from .whatsapp_provider import UnknownWhatsAppNumber  # noqa: PLC0415

    try:
        scope = number_scope(tenant_id, connection_id)
    except UnknownWhatsAppNumber:
        return PickerScope(brand_id=None)
    if scope.brand_id is None:
        return PickerScope(brand_id=None)
    connect = BrandKitStore().load_details(tenant_id=tenant_id, brand_id=scope.brand_id).connect
    connect = connect if isinstance(connect, dict) else {}
    return PickerScope(
        brand_id=scope.brand_id,
        sector=str(connect.get("sector") or "").strip(),
        rubro=str(connect.get("rubro_text") or "").strip(),
    )


# ======================================================================================
# Gateway
# ======================================================================================


def _utcnow() -> datetime:
    return datetime.now(UTC)


class ChatsGateway:
    """Everything the Chats tab does, scoped to (tenant, number)."""

    def __init__(
        self,
        service: ChatService | None = None,
        store: ChatsStore | None = None,
        clock: Callable[[], datetime] = _utcnow,
        media_locator: MediaLocator | None = None,
        template_replies: TemplateReplyService | None = None,
        attachments: ChatAttachmentService | None = None,
        payments: PaymentStatusService | None = None,
        promotions: Any = None,
        directions: Any = None,
        seasonal: Any = None,
        seasonal_library: Any = None,
        dispatcher: ChatDispatcher | None = None,
        sent_media: Callable[[UUID, dict[str, MediaRef]], dict[str, SentMedia]] | None = None,
    ) -> None:
        self._dispatcher = dispatcher
        self._sent_media = sent_media
        self._seasonal = seasonal
        self._seasonal_library = seasonal_library
        self._attachments = attachments
        self._payments = payments
        self._promotions = promotions
        self._directions = directions
        self._service = service
        self._store: ChatsStore = store or PostgresChatsStore()
        self._clock = clock
        self._media_locator = media_locator
        self._template_replies = template_replies

    @property
    def template_replies(self) -> TemplateReplyService:
        if self._template_replies is None:
            from qualify_api.whatsapp.template_reply import (  # noqa: PLC0415
                production_template_reply_service,
            )

            self._template_replies = production_template_reply_service()
        return self._template_replies

    @property
    def service(self) -> ChatService:
        if self._service is None:
            from qualify_api.whatsapp.chats import production_chat_service  # noqa: PLC0415

            self._service = production_chat_service()
        return self._service

    @property
    def dispatcher(self) -> ChatDispatcher:
        """m-25027374 (BU-A6's dispatcher): text sends, «Cerrar», «Reabrir» and «Asignar»
        go by the thread's STORED channel; this screen still checks the number first
        (`_owned`). Photos, buttons, products and the rest keep their own doors."""
        if self._dispatcher is None:
            from qualify_api.conversations.composition import (  # noqa: PLC0415
                production_conversation_service,
            )
            from qualify_api.inbox.dispatch import PostgresThreadChannels  # noqa: PLC0415

            self._dispatcher = ChatDispatcher(
                channels=PostgresThreadChannels(),
                instagram_service=production_conversation_service(),
                whatsapp_service=self.service,
            )
        return self._dispatcher

    @property
    def attachments(self) -> ChatAttachmentService:
        if self._attachments is None:
            from qualify_api.whatsapp.attachments import (  # noqa: PLC0415
                production_attachment_service,
            )

            self._attachments = production_attachment_service(self.service)
        return self._attachments

    @property
    def seasonal(self) -> Any:
        """m-24976894: `whatsapp.seasonal_send.SeasonalSendService`."""
        if self._seasonal is None:
            from qualify_api.whatsapp.seasonal_send import (  # noqa: PLC0415
                production_seasonal_send_service,
            )

            self._seasonal = production_seasonal_send_service(self.service)
        return self._seasonal

    @property
    def seasonal_library(self) -> Any:
        """m-24986801 §4: `whatsapp.seasonal.SeasonalMediaService` (Tu marca's library),
        only for reading how many wait for approval — never a write from the chat."""
        if self._seasonal_library is None:
            from qualify_api.whatsapp.seasonal import (  # noqa: PLC0415
                production_seasonal_service,
            )

            self._seasonal_library = production_seasonal_service()
        return self._seasonal_library

    @property
    def payments(self) -> PaymentStatusService:
        if self._payments is None:
            from qualify_api.whatsapp.payment_status import (  # noqa: PLC0415
                production_payment_status_service,
            )

            self._payments = production_payment_status_service(self.service)
        return self._payments

    def _locator(self) -> MediaLocator:
        if self._media_locator is None:
            from qualify_api.whatsapp.media import production_media_locator  # noqa: PLC0415

            try:
                self._media_locator = production_media_locator()
            except Exception as exc:  # missing R2/Redis/public-URL/Meta env: retry next time
                logger.error("whatsapp media locator unavailable: %s", type(exc).__name__)
                raise MediaUnavailable("media locator is not configured") from exc
        return self._media_locator

    async def media_url(self, tenant_id: UUID, message_id: UUID) -> str:
        """A short-lived URL for an inbound media message's bytes (module docstring,
        "Inbound media"). Async: the locator is; it runs its own blocking steps off the
        event loop."""
        return await self._locator().locate(tenant_id=tenant_id, message_id=message_id)

    # --- context -----------------------------------------------------------------------

    def timezone(self, tenant_id: UUID) -> str:
        return self._store.timezone(tenant_id)

    def agents(self, tenant_id: UUID) -> list[AgentVM]:
        return self._store.agents(tenant_id)

    def acting_user(self, tenant_id: UUID, email: str) -> UUID | None:
        return self._store.user_id_for_email(tenant_id, email)

    # --- reads -------------------------------------------------------------------------

    def _owned(self, tenant_id: UUID, connection_id: UUID, thread_id: UUID) -> ThreadSummary:
        summary = self.service.get_thread_summary(tenant_id, thread_id)
        if summary.connection_id != connection_id:
            raise ThreadNotFound(str(thread_id))
        return summary

    def conversation(self, tenant_id: UUID, connection_id: UUID, thread_id: UUID) -> Conversation:
        summary = self._owned(tenant_id, connection_id, thread_id)
        messages = list(
            self.service.list_messages(tenant_id, thread_id, before=None, limit=MESSAGES_PAGE)
        )
        context = self._store.thread_context(tenant_id, thread_id)
        unsent = self._store.unsent(tenant_id, thread_id, self._clock())
        order = read_order(context)
        previous = read_previous_orders(context)
        waiting = [o for o in (order, *(p.order for p in previous)) if o and o.awaits_owner]
        checks = self._store.stock_checks(tenant_id, waiting) if waiting else []
        return Conversation(
            summary=summary,
            messages=messages,
            unsent=unsent,
            order=order,
            has_more=len(messages) >= MESSAGES_PAGE,
            previous_orders=previous,
            cart_ids=cart_message_ids(context),
            sent_media=self.resolve_sent_media(tenant_id, messages, unsent),
            order_ready_sent=order is not None
            and self.service.was_queued(tenant_id, order_ready_request_key(thread_id, order)),
            stock_checks={
                o.source_message_id: check for o, check in zip(waiting, checks, strict=True)
            },
        )

    def confirm_order(
        self,
        tenant_id: UUID,
        connection_id: UUID,
        thread_id: UUID,
        user_id: UUID,
        source_message_id: str | None,
        seen: StockCheck,
    ) -> bool:
        """«Confirmar pedido» (m-25379654): lowers the stock once, sends nothing. Whether
        units were taken."""
        self._owned(tenant_id, connection_id, thread_id)
        return confirm_order(
            tenant_id,
            thread_id,
            user_id,
            source_message_id=source_message_id,
            seen=seen,
            at=self._clock(),
        )

    def resolve_sent_media(
        self,
        tenant_id: UUID,
        messages: Sequence[MessageRecord],
        unsent: Sequence[UnsentItem] = (),
    ) -> dict[str, SentMedia]:
        """Bubble id → the viewing path of each sent sticker / photo / video on the page
        (`chat_sent_media.resolve_many`: cached, parallel, under one short time budget,
        and nothing at all while R2 is failing — the text never waits on R2). The rows
        were read under RLS, and the paths are minted only for keys of THIS tenant
        (`chat_sent_media`)."""
        resolve = self._sent_media or chat_sent_media.resolve_many
        wanted: dict[str, MediaRef] = {}
        for m in messages:
            if m.direction != "outbound" or not m.outbound_payload:
                continue
            ref = sent_preview(m.outbound_payload, m.outbound_attachment).media
            if ref is not None:
                wanted[str(m.id)] = ref
        for item in unsent:
            ref = sent_preview(item.payload, item.attachment).media if item.payload else None
            if ref is not None:
                wanted[unsent_vm_id(item.id)] = ref
        return resolve(tenant_id, wanted) if wanted else {}

    def older(
        self, tenant_id: UUID, connection_id: UUID, thread_id: UUID, before: datetime
    ) -> OlderPage:
        self._owned(tenant_id, connection_id, thread_id)
        messages = list(
            self.service.list_messages(tenant_id, thread_id, before=before, limit=MESSAGES_PAGE)
        )
        return OlderPage(
            messages=messages,
            has_more=len(messages) >= MESSAGES_PAGE,
            sent_media=self.resolve_sent_media(tenant_id, messages),
        )

    # --- sends (each pauses the automation server-side, WA-10) ------------------------

    def send_text(
        self,
        tenant_id: UUID,
        connection_id: UUID,
        thread_id: UUID,
        user_id: UUID,
        text: str,
        *,
        request_key: str | None = None,
    ) -> UUID:
        self._owned(tenant_id, connection_id, thread_id)
        # The dispatcher calls the same `ChatService.send(TextSend)` (which pauses the
        # menu, WA-10) with only the approver's id, as WhatsApp's outbox stores it.
        (item_id,) = self.dispatcher.send_text(
            tenant_id=tenant_id,
            thread_id=thread_id,
            text=text,
            approval=HumanApproval(user_id=user_id, approved_at=self._clock()),
            request_key=request_key,
        )
        return item_id

    def send_buttons(
        self,
        tenant_id: UUID,
        connection_id: UUID,
        thread_id: UUID,
        user_id: UUID,
        text: str,
        titles: Sequence[str],
        *,
        request_key: str | None = None,
    ) -> UUID:
        self._owned(tenant_id, connection_id, thread_id)
        buttons = [
            ReplyButton(id=f"btn_{i}", title=title)
            for i, title in enumerate(clean_titles(titles), start=1)
        ]
        body = ButtonsSend(text=text.strip(), buttons=buttons)
        return self.service.send(
            tenant_id, thread_id, user_id, body, request_key=request_key, requeue_failed=True
        )

    def send_order_ready(
        self,
        tenant_id: UUID,
        connection_id: UUID,
        thread_id: UUID,
        user_id: UUID,
        *,
        resend: bool = False,
    ) -> UUID:
        """«Pedido listo»: the text is built server-side from the stored order, never
        taken from the browser. Once per order (m-25192038): a repeated tap returns the
        row already queued; `resend` («Reenviar», a deliberate choice) sends again."""
        self._owned(tenant_id, connection_id, thread_id)
        order = read_order(self._store.thread_context(tenant_id, thread_id))
        if order is None:
            raise NoOrder(str(thread_id))
        key = None if resend else order_ready_request_key(thread_id, order)
        return self.service.send(
            tenant_id, thread_id, user_id, TextSend(text=order_ready_text(order)), request_key=key
        )

    # --- the send panel («+», m-24945888 / m-24955785) -------------------------------

    @property
    def promotions(self) -> Any:
        """`WeeklyPromotionService` (m-24945889): the business's marked offer."""
        if self._promotions is None:
            from qualify_api.whatsapp.promotions import (  # noqa: PLC0415
                production_weekly_promotion_service,
            )

            self._promotions = production_weekly_promotion_service()
        return self._promotions

    @property
    def directions(self) -> Any:
        """`DirectionsService` (m-24945889): the number's map point and «Cómo llegar»."""
        if self._directions is None:
            from qualify_api.whatsapp.directions import (  # noqa: PLC0415
                production_directions_service,
            )

            self._directions = production_directions_service(self.service)
        return self._directions

    def picker_scope(self, tenant_id: UUID, connection_id: UUID) -> PickerScope:
        return picker_scope(tenant_id, connection_id)

    # --- stickers and videos of the brand (m-24976895, `docs/ux-stickers-videos.md` §3) ---

    def approved_seasonal(
        self, tenant_id: UUID, connection_id: UUID, brand_id: UUID
    ) -> list[SeasonalPickVM]:
        """The number's business's APPROVED stickers and videos (the send module's
        `list_for_chat`: current season first, stickers first), each with a preview token
        bound to that business (`seasonal_media`)."""
        from .seasonal_media import issue_seasonal_view_path  # noqa: PLC0415

        rows = self.list_seasonal_media_for_chat(tenant_id, connection_id)

        def src(row: Any) -> str:
            try:
                return issue_seasonal_view_path(tenant_id, brand_id, row.object_key)
            except Exception as exc:  # noqa: BLE001 — a preview is not worth the list
                logger.warning("seasonal chat preview not issued: %s", type(exc).__name__)
                return ""

        return build_seasonal_picks(rows, src)

    def seasonal_waiting(self, tenant_id: UUID, brand_id: UUID) -> int:
        """How many of the business's stickers and videos wait for the owner's approval
        (`ready`, in an unarchived season) — what «Tienes {n} esperando tu aprobación»
        counts in the chat's empty step (m-24986801 §4). A read under `tenant_session`
        (the service's repository, RLS)."""
        from qualify_api.whatsapp.seasonal import STATUS_READY  # noqa: PLC0415

        seasons = self.seasonal_library.list_seasons(tenant_id=tenant_id, brand_id=brand_id)
        return sum(
            int(season.counts.get(STATUS_READY, 0)) for season in seasons if not season.archived
        )

    # --- Tu oferta and Cómo llegar (m-24945889, `docs/ux-whatsapp-atajos.md`) ----------

    def weekly_promotion(self, tenant_id: UUID, brand_id: UUID) -> Any:
        """The business's marked offer (`WeeklyPromotion`: draft_id, marked_at) or None."""
        return self.promotions.get_weekly_promotion(tenant_id=tenant_id, brand_id=brand_id)

    def directions_preview(self, tenant_id: UUID, connection_id: UUID) -> DirectionsVM:
        """What «Cómo llegar» would send: the pin, or the backend's own address text."""
        from qualify_api.whatsapp.directions import (  # noqa: PLC0415
            NumberNotFound,
            directions_sentence,
            maps_link,
        )

        try:
            found = self.directions.get_location(tenant_id=tenant_id, connection_id=connection_id)
        except NumberNotFound:
            return DirectionsVM(present=True)
        address = found.address or ""
        if found.has_point:
            return DirectionsVM(
                present=True,
                empty=False,
                has_point=True,
                name=found.name or "",
                address=address,
                map_href=map_href(found.latitude, found.longitude),
            )
        if not address:
            return DirectionsVM(present=True)
        return DirectionsVM(
            present=True,
            empty=False,
            name=found.name or "",
            address=address,
            text=directions_sentence(address, maps_link(address)),
        )

    def send_directions(
        self,
        tenant_id: UUID,
        connection_id: UUID,
        thread_id: UUID,
        user_id: UUID,
        request_key: str | None = None,
    ) -> UUID:
        """«Cómo llegar» › «Enviar» — only ever the owner's tap."""
        self._owned(tenant_id, connection_id, thread_id)
        return self.directions.send_directions(
            tenant_id, thread_id, user_id, request_key=request_key
        )

    def list_products_for_chat(self, tenant_id: UUID, brand_id: UUID) -> list[ProductPick]:
        return self.attachments.list_products_for_chat(tenant_id, brand_id)

    def list_pieces_for_chat(self, tenant_id: UUID, brand_id: UUID) -> list[PiecePick]:
        return self.attachments.list_pieces_for_chat(tenant_id, brand_id)

    def menu_preview(self, tenant_id: UUID, connection_id: UUID) -> MenuPreview:
        return self.attachments.menu_preview(tenant_id, connection_id)

    def send_product(
        self,
        tenant_id: UUID,
        connection_id: UUID,
        thread_id: UUID,
        user_id: UUID,
        product_id: UUID,
        caption: str,
        request_key: str | None = None,
    ) -> UUID:
        self._owned(tenant_id, connection_id, thread_id)
        return self.attachments.send_product(
            tenant_id, thread_id, user_id, product_id, caption, request_key=request_key
        )

    def send_piece(
        self,
        tenant_id: UUID,
        connection_id: UUID,
        thread_id: UUID,
        user_id: UUID,
        draft_id: UUID,
        caption: str,
        request_key: str | None = None,
    ) -> UUID:
        self._owned(tenant_id, connection_id, thread_id)
        return self.attachments.send_piece(
            tenant_id, thread_id, user_id, draft_id, caption, request_key=request_key
        )

    def send_menu_list(
        self,
        tenant_id: UUID,
        connection_id: UUID,
        thread_id: UUID,
        user_id: UUID,
        request_key: str | None = None,
    ) -> UUID:
        self._owned(tenant_id, connection_id, thread_id)
        return self.attachments.send_menu_list(
            tenant_id, thread_id, user_id, request_key=request_key
        )

    def send_photo(
        self,
        tenant_id: UUID,
        connection_id: UUID,
        thread_id: UUID,
        user_id: UUID,
        content: bytes,
        content_type: str,
        filename: str,
        caption: str,
        request_key: str | None = None,
    ) -> UUID:
        self._owned(tenant_id, connection_id, thread_id)
        return self.attachments.send_photo(
            tenant_id,
            thread_id,
            user_id,
            content,
            content_type,
            filename,
            caption,
            request_key=request_key,
        )

    # --- seasonal stickers and videos (m-24976894, `docs/ux-stickers-videos.md` §3) -----

    def list_seasonal_media_for_chat(self, tenant_id: UUID, connection_id: UUID) -> list[Any]:
        """The number's business's approved stickers and videos (`SeasonalMedia`),
        current season first, stickers first; `[]` without a business."""
        return self.seasonal.list_for_chat(tenant_id, connection_id)

    def seasonal_media_preview(self, tenant_id: UUID, connection_id: UUID, media_id: UUID) -> Any:
        """`SeasonalPreview` for the review step; `SeasonalSendRefused` when it cannot go."""
        return self.seasonal.preview(tenant_id, connection_id, media_id)

    def send_seasonal_media(
        self,
        tenant_id: UUID,
        connection_id: UUID,
        thread_id: UUID,
        user_id: UUID,
        media_id: UUID,
        caption: str | None = None,
        *,
        request_key: str | None = None,
    ) -> UUID:
        """Queue it; `SeasonalSendRefused` / `WindowClosed` refuse, nothing written."""
        self._owned(tenant_id, connection_id, thread_id)
        return self.seasonal.send(
            tenant_id, thread_id, user_id, media_id, caption, request_key=request_key
        )

    # --- payment (m-24955648, spec `docs/ux-paso-de-pago.md` §4–§5) --------------------

    def list_payment_methods_for_chat(self, tenant_id: UUID, brand_id: UUID) -> list[PaymentPick]:
        return self.attachments.list_payment_methods_for_chat(tenant_id, brand_id)

    def payment_card_preview(
        self, tenant_id: UUID, connection_id: UUID, thread_id: UUID, method_id: UUID
    ) -> str:
        self._owned(tenant_id, connection_id, thread_id)
        return self.attachments.payment_card_preview(tenant_id, connection_id, thread_id, method_id)

    def send_payment_method(
        self,
        tenant_id: UUID,
        connection_id: UUID,
        thread_id: UUID,
        user_id: UUID,
        method_id: UUID,
        request_key: str | None = None,
    ) -> UUID:
        self._owned(tenant_id, connection_id, thread_id)
        return self.attachments.send_payment_method(
            tenant_id, thread_id, user_id, method_id, request_key=request_key
        )

    def payment_status(
        self, tenant_id: UUID, connection_id: UUID, thread_id: UUID
    ) -> PaymentStatus | None:
        self._owned(tenant_id, connection_id, thread_id)
        return self.payments.payment_for(tenant_id, thread_id)

    def confirm_payment(
        self,
        tenant_id: UUID,
        connection_id: UUID,
        thread_id: UUID,
        user_id: UUID,
        message: str,
        request_key: str | None = None,
    ) -> UUID:
        """«Enviar y marcar pagado» — only ever the owner's tap."""
        self._owned(tenant_id, connection_id, thread_id)
        return self.payments.confirm_payment(
            tenant_id, thread_id, user_id, message, request_key=request_key
        )

    def mark_paid_without_message(
        self, tenant_id: UUID, connection_id: UUID, thread_id: UUID, user_id: UUID
    ) -> None:
        """«Marcar pagado sin avisar» (the 24 h window is closed)."""
        self._owned(tenant_id, connection_id, thread_id)
        self.payments.mark_paid_without_message(tenant_id, thread_id, user_id)

    # --- approved messages from an expired chat (m-24848535) ---------------------------

    def template_options(
        self, tenant_id: UUID, connection_id: UUID, thread_id: UUID
    ) -> TemplateReplyOptions:
        self._owned(tenant_id, connection_id, thread_id)
        return self.template_replies.options(tenant_id, thread_id)

    def send_template(
        self,
        tenant_id: UUID,
        connection_id: UUID,
        thread_id: UUID,
        user_id: UUID,
        template_id: UUID,
        values: dict[str, str],
        request_key: str,
    ) -> UUID:
        """Only ever called from the owner's «Enviar» (N13). The service re-checks the
        template and the permission; nothing the browser sends becomes the body."""
        self._owned(tenant_id, connection_id, thread_id)
        return self.template_replies.send(
            tenant_id,
            thread_id,
            user_id,
            template_id=template_id,
            values=values,
            request_key=request_key,
        )

    def request_key_state(self, tenant_id: UUID, request_key: str) -> KeyState:
        """m-25453522: asked before a drawer send repeats the key of an earlier try."""
        return self.service.request_key_state(tenant_id, request_key)

    # --- actions -----------------------------------------------------------------------

    def assign(
        self, tenant_id: UUID, connection_id: UUID, thread_id: UUID, agent_id: UUID | None
    ) -> None:
        self._owned(tenant_id, connection_id, thread_id)
        self.dispatcher.assign(tenant_id=tenant_id, thread_id=thread_id, agent_user_id=agent_id)

    def close(self, tenant_id: UUID, connection_id: UUID, thread_id: UUID) -> None:
        self._owned(tenant_id, connection_id, thread_id)
        self.dispatcher.close(tenant_id=tenant_id, thread_id=thread_id, seen_last_inbound_at=None)

    def reopen(self, tenant_id: UUID, connection_id: UUID, thread_id: UUID) -> None:
        self._owned(tenant_id, connection_id, thread_id)
        self.dispatcher.reopen(tenant_id=tenant_id, thread_id=thread_id)

    def takeover(
        self, tenant_id: UUID, connection_id: UUID, thread_id: UUID, user_id: UUID
    ) -> None:
        self._owned(tenant_id, connection_id, thread_id)
        self.service.takeover(tenant_id, thread_id, user_id)

    def resume(self, tenant_id: UUID, connection_id: UUID, thread_id: UUID) -> None:
        self._owned(tenant_id, connection_id, thread_id)
        self.service.resume(tenant_id, thread_id)


_GATEWAY: ChatsGateway | None = None


def gateway() -> ChatsGateway:
    """The production gateway (Postgres repositories), built once per process."""
    global _GATEWAY  # noqa: PLW0603
    if _GATEWAY is None:
        _GATEWAY = ChatsGateway()
    return _GATEWAY
