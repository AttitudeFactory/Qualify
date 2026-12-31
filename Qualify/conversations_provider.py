"""The seam between `/conversations` (QUA-226, E2) and the real backend.

**In process, not over HTTP** — same posture as `whatsapp_chats_provider.py` and
`connections_provider.py`: the Reflex app calls `qualify_api.conversations.
ConversationService` with the session's tenant, and RLS (`tenant_session`, the
`qualify_app` role) scopes every statement. Nothing here sends a message: a reply is a
`conversation_outbox` row the sender (`conversations.worker`) drains, and the service
refuses it BEFORE writing when the 24 h window is closed (`WindowClosed`) or the channel
has no sender (`UnknownChannel`).

What this module adds on top of the service — small reads it does not expose, all
through `tenant_session` (`PostgresConversationsStore`):

- the **accounts** the inbox can show: `connections_provider.connections_for` (the same
  credential-free `ConnectionVM` the Conexiones screen renders), narrowed to Instagram and
  carrying the C-05 verdict on the messages scope;
- the **access and sync state** of one account (`conversation_sync_state`, E1's repo);
- per thread, the counterpart's **handle** and the last message's **preview** (from
  `messages`, with the tap it came from — `choice_kind`/`choice_payload`, m-24789472;
  the profile — name, picture — travels on `ThreadRecord` itself since the sync
  fetches it);
- the thread's **unsent outbox rows** (pending / sending / failed / dead) so a person sees
  what they queued and why it did not go out — through E1's `list_for_thread`;
- the **acting user** (`AuthState` carries the login email, not a user id) and the
  tenant's **IANA zone**.

**Media.** An attachment the person adds is staged in R2 FIRST (`stage_attachment`,
through `ObjectGate.put_connection_media` under the tenant's own prefix) and only its
object key
travels to the outbox (`reply_media`); the sender mints the public URL Meta fetches at
send time. What the screen renders comes from `media_sources`: an inbound attachment by
the channel's CDN URL the message row carries, an outbound one by the `/r2media/<token>`
path `r2_media.issue_view_path` issues for THIS tenant — never a raw R2 URL. A sticker
(`reply_sticker`) has no object: it is the channel's own.

**Text of any length.** `reply` goes through `ConversationService.reply_text`, which cuts
the text into consecutive messages of at most 1000 characters (Instagram's limit), each
queued with the same approval. The screen says in how many before the person sends.

**Presence.** `signal` is the one call that touches the channel inline: `mark_seen` when
a person opens the thread, `typing_on` while they write. Best-effort (the service swallows
channel errors), ephemeral, never queued — it carries no content, so ADR 21c's approval
does not apply to it.

**Assisted replies (E4).** `suggest` asks `ConversationDraftService` for ONE draft of the
thread's last inbound (gate → Claude → grounding verdict), `decide_draft` records the
person's verdict, and `reply(..., draft_id=…)` carries it into the outbox's approval.
Nothing here sends a draft: the approval is still the person pressing «Enviar».

**Message templates (m-24789472, PR 1).** The account's library of text templates
(`ReplyTemplateService`): `templates` lists it (seeding the four defaults on first use),
`create_template` / `update_template` / `delete_template` / `reorder_templates` manage it,
and `render_template` turns one into text for THIS thread (`{nombre}`, `{marca}`). Nothing
here sends a template: the rendered text lands in the box and leaves, if the person wants,
through `reply` like any other text. A template id from the browser is accepted only if it
belongs to the account on screen (`_owned_template`).

**Account scoping.** The screen shows ONE account at a time. Every thread-level call
re-reads the thread and refuses (`ThreadNotFound`) one that belongs to another account of
the same tenant, so a stale or forged thread id from the browser can never act across
accounts — RLS already stops it across tenants.

**The «+» (m-25143229).** «Formas de pago» and «Cómo llegar» read the business behind
the account (`ig_plus_provider.PostgresPlusReader`, `tenant_session`) and queue through
the SAME service doors as the box: `send_payment_method` is the method's QR as an image
reply (when it has one) and then its text; `send_directions` is one text with the
address and a maps link. Both are the owner's «Enviar» only, with the same approval.

**Approval.** `reply` / `reply_media` / `reply_sticker` build the `HumanApproval` from
the resolved user id and the gateway's clock, and hand it to the service — the only way
into the outbox.

All functions but `signal` are blocking (SQLAlchemy is synchronous): the state runs them
through `asyncio.to_thread`. `ConversationsGateway` takes every dependency by injection so
`test_conversations_provider.py` drives it with the in-memory repositories.
"""

from __future__ import annotations

import io
import logging
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol
from uuid import UUID, uuid4

from qualify_api.conversations.contracts import CHANNEL_DM, STICKER_LIKE_HEART, SourceConnection
from qualify_api.conversations.drafts import ConversationDraft, DraftStatus
from qualify_api.conversations.interactive import QuickReply, TemplateButton
from qualify_api.conversations.outbox import (
    ConversationOutboxRepository,
    HumanApproval,
    OutboxMedia,
)
from qualify_api.conversations.repository import (
    ConversationRepository,
    MessageRecord,
    SyncCheck,
    SyncStateRecord,
)
from qualify_api.conversations.service import ConversationService, ThreadNotFound, ThreadView
from qualify_api.conversations.suggest import ConversationDraftService
from qualify_api.conversations.templates import (
    ERR_TEMPLATE_NOT_FOUND,
    RenderedTemplate,
    ReplyTemplate,
    ReplyTemplateNotFound,
    ReplyTemplateService,
)
from qualify_api.conversations.text_limits import MAX_REPLY_BYTES, utf8_len
from qualify_api.inbox.dispatch import ChatDispatcher
from qualify_api.inbox.models import Message
from qualify_api.tenancy.models import Tenant, User
from qualify_api.whatsapp.attachments import (
    AttachmentReads,
    PaymentPick,
    PieceNotFound,
    PiecePick,
    ProductNotFound,
    ProductPick,
    product_price_label,
    product_text,
)
from qualify_shared.db.session import tenant_session
from qualify_shared.money import currency_words
from qualify_shared.objects.keys import media_key
from sqlalchemy import func, select

from .connections_provider import connections_for
from .conversations_vm import (
    MESSAGES_PAGE,
    THREADS_LIMIT,
    AccountVM,
    AttachmentVM,
    ButtonVM,
    FeatureVM,
    ThreadExtra,
    UnsentItem,
    build_feature_vm,
    inbox_accounts,
    outbox_media_type,
    outbox_text,
)
from .ig_plus_provider import (
    IG_MAX_VIDEO_BYTES,
    DirectionsUnavailable,
    PlusReader,
    PlusScope,
    PostgresPlusReader,
    directions_text,
    fit_text,
    payment_text,
    qr_content_type,
    sendable_media,
)
from .whatsapp_chats_vm import DirectionsVM

logger = logging.getLogger(__name__)

DEFAULT_TIMEZONE = "America/Bogota"
UNSENT_STATUSES = frozenset({"pending", "sending", "failed", "dead"})
#: A refused reply stays visible this long; older failures are history, not a to-do.
FAILED_VISIBLE_FOR = timedelta(days=7)
UNSENT_LIMIT = 20


# ======================================================================================
# Store: the reads the ConversationService does not expose
# ======================================================================================


class ConversationsStore(Protocol):
    def thread_extras(
        self, tenant_id: UUID, thread_ids: Iterable[UUID]
    ) -> dict[str, ThreadExtra]: ...

    def user_id_for_email(self, tenant_id: UUID, email: str) -> UUID | None: ...

    def timezone(self, tenant_id: UUID) -> str: ...


class PostgresConversationsStore:
    """`tenant_session(tenant_id)` per call — the only sanctioned door."""

    def thread_extras(self, tenant_id: UUID, thread_ids: Iterable[UUID]) -> dict[str, ThreadExtra]:
        ids = list(thread_ids)
        if not ids:
            return {}
        posted = func.coalesce(Message.posted_at, Message.ingested_at)
        with tenant_session(tenant_id) as session:
            latest = session.execute(
                select(
                    Message.thread_id,
                    Message.direction,
                    Message.text,
                    Message.media_type,
                    Message.choice_kind,
                    Message.choice_payload,
                    Message.story_mention,
                    Message.story_reply_id.is_not(None).label("is_story_reply"),
                )
                .distinct(Message.thread_id)
                .where(Message.thread_id.in_(ids), Message.deleted_at.is_(None))
                .order_by(Message.thread_id, posted.desc(), Message.id.desc())
            ).all()
            handles = session.execute(
                select(Message.thread_id, Message.author_username)
                .distinct(Message.thread_id)
                .where(
                    Message.thread_id.in_(ids),
                    Message.direction == "inbound",
                    Message.author_username.is_not(None),
                )
                .order_by(Message.thread_id, posted.desc(), Message.id.desc())
            ).all()
        by_thread = {str(r.thread_id): r.author_username for r in handles}
        extras: dict[str, ThreadExtra] = {}
        for r in latest:
            key = str(r.thread_id)
            extras[key] = ThreadExtra(
                username=by_thread.get(key),
                preview=r.text,
                preview_direction=r.direction,
                preview_media_type=r.media_type,
                preview_choice_kind=r.choice_kind,
                preview_choice_payload=r.choice_payload,
                preview_story_mention=bool(r.story_mention),
                preview_story_reply=bool(r.is_story_reply),
            )
        for key, username in by_thread.items():
            extras.setdefault(key, ThreadExtra(username=username))
        return extras

    def user_id_for_email(self, tenant_id: UUID, email: str) -> UUID | None:
        if not email.strip():
            return None
        with tenant_session(tenant_id) as session:
            return session.execute(
                select(User.id).where(func.lower(User.email) == email.strip().lower())
            ).scalar_one_or_none()

    def timezone(self, tenant_id: UUID) -> str:
        with tenant_session(tenant_id) as session:
            zone = session.execute(
                select(Tenant.timezone).where(Tenant.id == tenant_id)
            ).scalar_one_or_none()
        return zone or DEFAULT_TIMEZONE


# ======================================================================================
# Media doors (R2 in, /r2media out), injectable
# ======================================================================================


class MediaSink(Protocol):
    def put_connection_media(
        self,
        tenant_id: UUID,
        connection_id: UUID,
        object_key: str,
        fileobj: Any,
        content_type: str,
    ) -> None: ...


#: `(tenant_id, object_key, media_type, content_type) -> "/r2media/<token>"` or "".
MediaViewer = Callable[[UUID, str, str, str | None], str]
ConnectionResolver = Callable[[UUID, UUID], SourceConnection | None]


def _production_sink() -> MediaSink:
    from qualify_api.conversations.composition import production_media_gate  # noqa: PLC0415

    return production_media_gate()


def _production_viewer(
    tenant_id: UUID, object_key: str, media_type: str, content_type: str | None
) -> str:
    from .r2_media import issue_view_path  # noqa: PLC0415

    try:
        return issue_view_path(tenant_id, object_key, media_type, content_type)
    except Exception as exc:  # noqa: BLE001 — a missing token store hides the media, not the thread
        logger.warning("conversations media view path unavailable: %s", type(exc).__name__)
        return ""


def _production_connection(tenant_id: UUID, connection_id: UUID) -> SourceConnection | None:
    from qualify_api.conversations.composition import source_connection_for  # noqa: PLC0415

    return source_connection_for(tenant_id, connection_id)


# ======================================================================================
# Read shapes
# ======================================================================================


@dataclass(frozen=True)
class ThreadListing:
    view: ThreadView
    extra: ThreadExtra


@dataclass(frozen=True)
class Conversation:
    view: ThreadView
    messages: list[MessageRecord]
    unsent: list[UnsentItem]
    # message id → the URL the screen may render its media from ("" = not shown).
    media_sources: dict[str, str]
    # A model's suggestion still waiting for the person's verdict, if any (E4).
    pending_draft: ConversationDraft | None = None


class TextNotQueued(Exception):
    """A «+» send of two messages: the image (the QR, the product's photo, the offer's
    picture or video) was queued, its text was not (`cause` says why). `qr_key` is the
    object queued: the retry skips THAT object only."""

    qr_queued = True

    def __init__(self, cause: BaseException, qr_key: str = "") -> None:
        super().__init__(type(cause).__name__)
        self.cause = cause
        self.qr_key = qr_key


#: The name slice (a) shipped with (`Formas de pago`).
PaymentTextNotQueued = TextNotQueued


class TextTooLong(ValueError):
    """The «+» text is over one Instagram message (`MAX_REPLY_BYTES`): refused, never split."""


class NothingToSend(LookupError):
    """No medium Instagram takes and no text: the send would queue nothing (C5)."""


class MediaSizeUnknown(LookupError):
    """The offer's video size could not be read: Instagram's limit cannot be checked,
    so nothing is sent (the existing failure words, no guess)."""


class MediaTooLarge(ValueError):
    """The offer's video is over Instagram's limit (`IG_MAX_VIDEO_BYTES`)."""


@dataclass(frozen=True)
class OfferRead:
    """«Tu oferta» on Instagram: the marked piece (None when nothing is marked) and the
    business's pieces as WhatsApp's picker reads them (thumbs through `/r2media`)."""

    promotion: Any
    pieces: list[PiecePick]
    #: The marked piece's medium can go to Instagram (else its text alone).
    sendable: bool = False
    #: The marked piece is a video over Instagram's limit: nothing goes (C1).
    too_large: bool = False
    #: The marked piece is a video whose size could not be read: nothing goes.
    size_unknown: bool = False


@dataclass(frozen=True)
class PaymentPreview:
    """«Formas de pago» › «Revisa y envía» on Instagram: the QR's `/r2media` path ("" =
    no QR) and the text, as they arrive."""

    text: str
    qr_src: str = ""


def _utcnow() -> datetime:
    return datetime.now(UTC)


class _SizeOnly:
    """The one blob call WhatsApp's picker listing makes (a video's size), answered by
    the gateway's own reader — no warning per video, never a read or a write."""

    def __init__(self, size: Callable[[UUID, str], int | None]) -> None:
        self.size = size


AccountsReader = Callable[[UUID], list[AccountVM]]


def _production_accounts(tenant_id: UUID) -> list[AccountVM]:
    return inbox_accounts(connections_for(tenant_id))


class ConversationsGateway:
    """Everything the screen does, scoped to (tenant, account)."""

    def __init__(
        self,
        service: ConversationService | None = None,
        repository: ConversationRepository | None = None,
        outbox: ConversationOutboxRepository | None = None,
        store: ConversationsStore | None = None,
        accounts: AccountsReader | None = None,
        sink: MediaSink | None = None,
        viewer: MediaViewer | None = None,
        connections: ConnectionResolver | None = None,
        drafts: ConversationDraftService | None = None,
        clock: Callable[[], datetime] = _utcnow,
        templates: ReplyTemplateService | None = None,
        dispatcher: ChatDispatcher | None = None,
        plus: PlusReader | None = None,
        catalog_reads: AttachmentReads | None = None,
        promotions: Callable[[UUID, UUID], Any] | None = None,
        sizes: Callable[[UUID, str], int | None] | None = None,
    ) -> None:
        self._sizes = sizes
        self._catalog_reads = catalog_reads
        self._promotions = promotions
        self._dispatcher = dispatcher
        self._plus: PlusReader = plus or PostgresPlusReader()
        self._service = service
        self._repository = repository
        self._outbox = outbox
        self._store: ConversationsStore = store or PostgresConversationsStore()
        self._accounts: AccountsReader = accounts or _production_accounts
        self._sink = sink
        self._viewer: MediaViewer = viewer or _production_viewer
        self._connections: ConnectionResolver = connections or _production_connection
        self._drafts = drafts
        self._clock = clock
        self._templates = templates

    # --- lazy production wiring --------------------------------------------------------

    @property
    def service(self) -> ConversationService:
        if self._service is None:
            from qualify_api.conversations.composition import (  # noqa: PLC0415
                production_conversation_service,
            )

            self._service = production_conversation_service()
        return self._service

    @property
    def dispatcher(self) -> ChatDispatcher:
        """m-25027374 (BU-A6's dispatcher): text sends, «Cerrar» and «Reabrir» go by the
        thread's STORED channel; this screen still checks the account first (`_owned`)."""
        if self._dispatcher is None:
            from qualify_api.inbox.dispatch import PostgresThreadChannels  # noqa: PLC0415
            from qualify_api.whatsapp.chats import production_chat_service  # noqa: PLC0415

            self._dispatcher = ChatDispatcher(
                channels=PostgresThreadChannels(),
                instagram_service=self.service,
                whatsapp_service=production_chat_service(),
            )
        return self._dispatcher

    @property
    def repository(self) -> ConversationRepository:
        if self._repository is None:
            from qualify_api.conversations.composition import (  # noqa: PLC0415
                production_repository,
            )

            self._repository = production_repository()
        return self._repository

    @property
    def outbox(self) -> ConversationOutboxRepository:
        if self._outbox is None:
            from qualify_api.conversations.composition import production_outbox  # noqa: PLC0415

            self._outbox = production_outbox()
        return self._outbox

    @property
    def sink(self) -> MediaSink:
        if self._sink is None:
            self._sink = _production_sink()
        return self._sink

    @property
    def drafts(self) -> ConversationDraftService:
        if self._drafts is None:
            from qualify_api.conversations.composition import (  # noqa: PLC0415
                production_draft_service,
            )

            self._drafts = production_draft_service()
        return self._drafts

    @property
    def template_service(self) -> ReplyTemplateService:
        if self._templates is None:
            from qualify_api.conversations.composition import (  # noqa: PLC0415
                production_template_service,
            )

            self._templates = production_template_service()
        return self._templates

    # --- context -----------------------------------------------------------------------

    def timezone(self, tenant_id: UUID) -> str:
        return self._store.timezone(tenant_id)

    def acting_user(self, tenant_id: UUID, email: str) -> UUID | None:
        return self._store.user_id_for_email(tenant_id, email)

    def accounts(self, tenant_id: UUID) -> list[AccountVM]:
        """The tenant's Instagram connections that are not revoked (degraded ones stay:
        their threads are still readable, and the banner says what to do)."""
        return self._accounts(tenant_id)

    def access(self, tenant_id: UUID, connection_id: UUID) -> SyncStateRecord | None:
        return self.repository.get_sync_state(
            tenant_id=tenant_id, connection_id=connection_id, channel=CHANNEL_DM
        )

    def sync_checks(self, tenant_id: UUID) -> dict[UUID, SyncCheck]:
        """What every connection's sync row says, all in one read (m-25418623)."""
        return self.repository.sync_checks(tenant_id=tenant_id, channel=CHANNEL_DM)

    # --- reads -------------------------------------------------------------------------

    def threads(self, tenant_id: UUID, connection_id: UUID) -> list[ThreadListing]:
        views = self.service.list_threads(
            tenant_id=tenant_id,
            channels=[CHANNEL_DM],
            connection_id=connection_id,
            limit=THREADS_LIMIT,
            status=None,  # m-25026457: open and closed alike — the filters are local
        )
        extras = self._store.thread_extras(tenant_id, [v.thread.id for v in views])
        return [
            ThreadListing(view=v, extra=extras.get(str(v.thread.id), ThreadExtra())) for v in views
        ]

    def listing(self, tenant_id: UUID, view: ThreadView) -> ThreadListing:
        """One row of `threads` for a view the service just returned (m-25026457: a
        refused «Cerrar» puts the new message's preview on screen at once)."""
        extras = self._store.thread_extras(tenant_id, [view.thread.id])
        return ThreadListing(view=view, extra=extras.get(str(view.thread.id), ThreadExtra()))

    def thread_listing(
        self, tenant_id: UUID, connection_id: UUID, thread_id: UUID
    ) -> ThreadListing:
        """m-25017859: ONE chat of this account as `threads` lists it, by id — a row of
        the single list that is not among this account's newest `THREADS_LIMIT`.
        `ThreadNotFound` for another tenant, channel or account, or an all-unsent chat."""
        view = self.service.get_dm_thread(
            tenant_id=tenant_id, thread_id=thread_id, connection_id=connection_id
        )
        return self.listing(tenant_id, view)

    def _owned(self, tenant_id: UUID, connection_id: UUID, thread_id: UUID) -> ThreadView:
        view = self.service.get_thread(tenant_id=tenant_id, thread_id=thread_id)
        if view.thread.connection_id != connection_id or view.thread.channel != CHANNEL_DM:
            raise ThreadNotFound(str(thread_id))
        return view

    def _media_source(self, tenant_id: UUID, record: MessageRecord) -> str:
        if not record.media_type:
            return ""
        if record.media_object_key:
            return self._viewer(tenant_id, record.media_object_key, record.media_type, None)
        # Inbound, or an outbound ECHO the sync ingested (sent from the Instagram app or a
        # retry Meta accepted): the channel's own CDN URL is all there is.
        return record.media_url or ""

    def _unsent(self, tenant_id: UUID, thread_id: UUID) -> list[UnsentItem]:
        horizon = self._clock() - FAILED_VISIBLE_FOR
        rows = [
            r
            for r in self.outbox.list_for_thread(tenant_id=tenant_id, thread_id=thread_id)
            if r.status in UNSENT_STATUSES and r.created_at >= horizon
        ]
        return [
            UnsentItem(
                id=str(r.id),
                status=r.status,
                text=outbox_text(r.payload),
                created_at=r.created_at,
                error_code=r.error_code,
                media_type=outbox_media_type(r.media_type, r.payload),
                media_src=(
                    self._viewer(tenant_id, r.media_object_key, r.media_type, None)
                    if r.media_object_key and r.media_type
                    else ""
                ),
            )
            for r in rows[-UNSENT_LIMIT:]
        ]

    def conversation(self, tenant_id: UUID, connection_id: UUID, thread_id: UUID) -> Conversation:
        view = self._owned(tenant_id, connection_id, thread_id)
        messages = list(
            self.service.list_messages(
                tenant_id=tenant_id, thread_id=thread_id, limit=MESSAGES_PAGE
            )
        )
        return Conversation(
            view=view,
            messages=messages,
            unsent=self._unsent(tenant_id, thread_id),
            media_sources={str(m.id): self._media_source(tenant_id, m) for m in messages},
            pending_draft=self.drafts.pending_for(tenant_id=tenant_id, thread_id=thread_id),
        )

    # --- writes ------------------------------------------------------------------------

    def mark_read(self, tenant_id: UUID, connection_id: UUID, thread_id: UUID) -> ThreadView:
        self._owned(tenant_id, connection_id, thread_id)
        return self.service.mark_read(tenant_id=tenant_id, thread_id=thread_id)

    def close(
        self,
        tenant_id: UUID,
        connection_id: UUID,
        thread_id: UUID,
        seen_last_inbound_at: datetime | None,
    ) -> ThreadView:
        """«Cerrar» (m-25026457): the chat leaves «Por responder» and the default list
        until the person writes again. `seen_last_inbound_at` is the person's last message
        as the owner's SCREEN showed it (never a fresh read): a newer one refuses with
        `ThreadChangedSinceSeen`. Another account's thread is `ThreadNotFound`."""
        self._owned(tenant_id, connection_id, thread_id)
        self.dispatcher.close(
            tenant_id=tenant_id, thread_id=thread_id, seen_last_inbound_at=seen_last_inbound_at
        )
        return self.service.get_thread(tenant_id=tenant_id, thread_id=thread_id)

    def reopen(self, tenant_id: UUID, connection_id: UUID, thread_id: UUID) -> ThreadView:
        """«Reabrir»: the inverse of `close`, same guarantees."""
        self._owned(tenant_id, connection_id, thread_id)
        self.dispatcher.reopen(tenant_id=tenant_id, thread_id=thread_id)
        return self.service.get_thread(tenant_id=tenant_id, thread_id=thread_id)

    def hide_message(
        self, tenant_id: UUID, connection_id: UUID, thread_id: UUID, message_id: UUID
    ) -> bool:
        """«Eliminar para mí» — local only; Instagram's API has no unsend and no edit."""
        self._owned(tenant_id, connection_id, thread_id)
        return self.service.hide_message(
            tenant_id=tenant_id, thread_id=thread_id, message_id=message_id
        )

    def _approval(self, user_id: UUID, draft_id: UUID | None = None) -> HumanApproval:
        return HumanApproval(user_id=user_id, approved_at=self._clock(), draft_id=draft_id)

    def reply(
        self,
        tenant_id: UUID,
        connection_id: UUID,
        thread_id: UUID,
        user_id: UUID,
        text: str,
        draft_id: UUID | None = None,
        quick_replies: Sequence[str] = (),
        request_key: str | None = None,
    ) -> list[UUID]:
        """Queue a human-approved reply — one outbox row per ≤ 1000-char part. The
        approval is THIS user, NOW, carrying the draft it came from when it did.
        `quick_replies` (m-24789472) are titles; the service hangs them under the last
        part, after checking their capability and limits.

        m-25027374: a plain text goes through the dispatcher (`inbox.dispatch`, same
        `reply_text` behind it, same approval); one with quick replies keeps the
        service's own door — the dispatcher routes text only."""
        self._owned(tenant_id, connection_id, thread_id)
        if not quick_replies:
            return self.dispatcher.send_text(
                tenant_id=tenant_id,
                thread_id=thread_id,
                text=text,
                approval=self._approval(user_id, draft_id),
                request_key=request_key,
            )
        return self.service.reply_text(
            tenant_id=tenant_id,
            thread_id=thread_id,
            quick_replies=[QuickReply(title=t) for t in quick_replies] or None,
            text=text,
            approval=self._approval(user_id, draft_id),
            request_key=request_key,
        )

    def reply_sticker(
        self, tenant_id: UUID, connection_id: UUID, thread_id: UUID, user_id: UUID
    ) -> UUID:
        """Queue a human-approved heart (`like_heart`): the one sticker Instagram sends."""
        self._owned(tenant_id, connection_id, thread_id)
        return self.service.reply_sticker(
            tenant_id=tenant_id,
            thread_id=thread_id,
            sticker=STICKER_LIKE_HEART,
            approval=self._approval(user_id),
        )

    def stage_attachment(
        self,
        tenant_id: UUID,
        connection_id: UUID,
        *,
        name: str,
        content_type: str,
        media_type: str,
        data: bytes,
    ) -> AttachmentVM:
        """Put the file in R2 under this tenant's prefix (`media_key`, keyed by the
        account it will be sent from). Nothing is queued yet: the person still has to
        press «Enviar»."""
        key = media_key(tenant_id, connection_id, f"dm-{uuid4().hex}")
        self.sink.put_connection_media(
            tenant_id, connection_id, key, io.BytesIO(data), content_type
        )
        return AttachmentVM(
            object_key=key,
            media_type=media_type,
            content_type=content_type,
            name=name,
            preview_src=self._viewer(tenant_id, key, media_type, content_type),
        )

    def reply_media(
        self,
        tenant_id: UUID,
        connection_id: UUID,
        thread_id: UUID,
        user_id: UUID,
        attachment: AttachmentVM,
        *,
        request_key: str | None = None,
    ) -> UUID:
        """Queue a human-approved media reply (the attachment already staged in R2)."""
        self._owned(tenant_id, connection_id, thread_id)
        media = OutboxMedia(
            object_key=attachment.object_key,
            media_type=attachment.media_type,
            content_type=attachment.content_type,
        )
        return self.service.reply_media(
            tenant_id=tenant_id,
            thread_id=thread_id,
            media=media,
            approval=self._approval(user_id),
            request_key=request_key,
        )

    def reply_buttons(
        self,
        tenant_id: UUID,
        connection_id: UUID,
        thread_id: UUID,
        user_id: UUID,
        text: str,
        buttons: Sequence[ButtonVM],
        *,
        request_key: str | None = None,
    ) -> UUID:
        """Queue a human-approved message with buttons (m-24789472): ONE outbox row,
        never split. Raises `CapabilityUnavailable` while `structured_templates` is off,
        `InteractiveMessageError` (640 characters, 1–3 buttons) and `WindowClosed`."""
        self._owned(tenant_id, connection_id, thread_id)
        return self.service.reply_buttons(
            tenant_id=tenant_id,
            thread_id=thread_id,
            text=text,
            buttons=template_buttons(buttons),
            approval=self._approval(user_id),
            request_key=request_key,
        )

    # --- the «+» (m-25143229): Formas de pago, Cómo llegar ----------------------------

    def plus_scope(self, tenant_id: UUID, connection_id: UUID) -> PlusScope:
        """The business behind this account and its WhatsApp number (for the links to
        «Formas de pago» and «Perfil»). Empty for an account of another tenant."""
        return self._plus.scope(tenant_id, connection_id)

    def _methods(self, tenant_id: UUID, connection_id: UUID) -> Sequence[Any]:
        brand = self._plus.scope(tenant_id, connection_id).brand_id
        return () if brand is None else tuple(self._plus.payment_methods(tenant_id, brand))

    def list_payment_methods_for_chat(
        self, tenant_id: UUID, connection_id: UUID
    ) -> list[PaymentPick]:
        """The business's active methods, by position — WhatsApp's own list and card
        shape (`whatsapp.attachments.PaymentPick`), the QR shown through `/r2media`."""

        return [
            PaymentPick(
                id=str(m.id),
                name=m.name,
                currency=m.currency,
                currency_label=(
                    "Al recibir"
                    if m.pay_on_delivery
                    else (f"En {currency_words(m.currency)}" if m.currency else "")
                ),
                pay_on_delivery=m.pay_on_delivery,
                has_qr=bool(m.qr_media_key),
                thumb_url=self._qr_src(tenant_id, m.qr_media_key),
                updated_at=m.updated_at,
            )
            for m in self._methods(tenant_id, connection_id)
        ]

    def _qr_src(self, tenant_id: UUID, key: str | None) -> str:
        if not key:
            return ""
        return self._viewer(tenant_id, key, "image", qr_content_type(key))

    def _method(self, tenant_id: UUID, connection_id: UUID, method_id: UUID) -> Any:
        from qualify_api.whatsapp.payments import PaymentMethodNotFound  # noqa: PLC0415

        for method in self._methods(tenant_id, connection_id):
            if method.id == method_id:
                return method
        raise PaymentMethodNotFound(str(method_id))

    def payment_preview(
        self, tenant_id: UUID, connection_id: UUID, thread_id: UUID, method_id: UUID
    ) -> PaymentPreview:
        """«Revisa y envía»: exactly what will arrive — the QR (when there is one) and
        the text. `PaymentMethodNotFound` when it is no longer offered."""
        self._owned(tenant_id, connection_id, thread_id)
        method = self._method(tenant_id, connection_id, method_id)
        return PaymentPreview(
            text=payment_text(method), qr_src=self._qr_src(tenant_id, method.qr_media_key)
        )

    def _media_then_text(
        self,
        tenant_id: UUID,
        thread_id: UUID,
        approval: HumanApproval,
        *,
        key: str | None,
        media_type: str,
        content_type: str,
        text: str,
        skip_key: str,
    ) -> list[UUID]:
        """The «+» pattern on Instagram (its image message carries no text): the medium
        as one reply, then the text as the next. Two outbox writes — the service has no
        batch door — so a text that fails AFTER the medium was queued raises
        `TextNotQueued` with the object's key, and the retry passes it as `skip_key`:
        the same object is never queued twice; a REPLACED one (another key) still goes
        (m-25143229, review C2). `WindowClosed` refuses before anything is written."""
        if utf8_len(text.strip()) > MAX_REPLY_BYTES:
            raise TextTooLong(str(utf8_len(text.strip())))  # before anything is written
        sends_media = bool(key and content_type and key != skip_key)
        if not sends_media and not text.strip() and not (key and key == skip_key):
            raise NothingToSend(key or "")  # C5: never «sale en unos segundos» for nothing
        queued: list[UUID] = []
        if sends_media:
            queued.append(
                self.service.reply_media(
                    tenant_id=tenant_id,
                    thread_id=thread_id,
                    media=OutboxMedia(
                        object_key=key, media_type=media_type, content_type=content_type
                    ),
                    approval=approval,
                )
            )
        if not text.strip():
            return queued
        try:
            queued.extend(
                self.service.reply_text(
                    tenant_id=tenant_id, thread_id=thread_id, text=text, approval=approval
                )
            )
        except Exception as exc:
            if queued:
                raise TextNotQueued(exc, key or "") from exc
            raise
        return queued

    def send_payment_method(
        self,
        tenant_id: UUID,
        connection_id: UUID,
        thread_id: UUID,
        user_id: UUID,
        method_id: UUID,
        *,
        skip_qr_key: str = "",
    ) -> list[UUID]:
        """«Formas de pago» › «Enviar» — only ever the owner's tap: the QR as an image
        reply, then the text (`_media_then_text`). The method is re-read now: one turned
        off meanwhile is `PaymentMethodNotFound`."""
        self._owned(tenant_id, connection_id, thread_id)
        method = self._method(tenant_id, connection_id, method_id)
        key = method.qr_media_key or ""
        return self._media_then_text(
            tenant_id,
            thread_id,
            self._approval(user_id),
            key=key,
            media_type="image",
            content_type=qr_content_type(key) if key else "",
            text=payment_text(method),
            skip_key=skip_qr_key,
        )

    # --- «Tus productos» and «Tu oferta» (m-25143229, slice b) ---------------------------

    @property
    def catalog_reads(self) -> AttachmentReads:
        """WhatsApp's own reads of the catalog and the pieces (`tenant_session`, RLS)."""
        if self._catalog_reads is None:
            from qualify_api.whatsapp.attachments import (  # noqa: PLC0415
                PostgresAttachmentReads,
            )

            self._catalog_reads = PostgresAttachmentReads()
        return self._catalog_reads

    def _weekly_promotion(self, tenant_id: UUID, brand_id: UUID) -> Any:
        if self._promotions is None:
            from qualify_api.whatsapp.promotions import (  # noqa: PLC0415
                production_weekly_promotion_service,
            )

            service = production_weekly_promotion_service()
            self._promotions = lambda t, b: service.get_weekly_promotion(tenant_id=t, brand_id=b)
        return self._promotions(tenant_id, brand_id)

    def _size(self, tenant_id: UUID, key: str) -> int | None:
        """An object's size (a HEAD, read-only); None when it cannot be told."""
        if self._sizes is None:
            from qualify_api.whatsapp.attachments import ProductionBlobStore  # noqa: PLC0415

            store = ProductionBlobStore()
            self._sizes = store.size
        try:
            return self._sizes(tenant_id, key)
        except Exception as exc:  # noqa: BLE001 — unknown, like WhatsApp's listing
            logger.warning("instagram plus size failed: %s", type(exc).__name__)
            return None

    def _video_size(self, tenant_id: UUID, piece: Any) -> tuple[bool, bool]:
        """(too large, size unknown) for a video piece; (False, False) otherwise."""
        if piece.media_type != "video":
            return False, False
        size = self._size(tenant_id, piece.image_key)
        if size is None:
            return False, True
        return size > IG_MAX_VIDEO_BYTES, False

    def _brand(self, tenant_id: UUID, connection_id: UUID) -> UUID | None:
        return self._plus.scope(tenant_id, connection_id).brand_id

    def _picks_service(self) -> Any:
        """WhatsApp's picker reads (`ChatAttachmentService.list_*_for_chat`) over the
        same reads, with no sender and no linker: the thumbnails are ours (`/r2media`)."""
        from qualify_api.whatsapp.attachments import ChatAttachmentService  # noqa: PLC0415

        return ChatAttachmentService(
            None,  # type: ignore[arg-type] — reads only, never a send
            self.catalog_reads,
            _SizeOnly(self._size),  # type: ignore[arg-type] — the listing's video sizes
        )

    def _thumb(self, tenant_id: UUID, key: str | None) -> str:
        content_type = sendable_media(tenant_id, key)
        return self._viewer(tenant_id, key or "", "image", content_type) if content_type else ""

    def list_products_for_chat(self, tenant_id: UUID, connection_id: UUID) -> list[ProductPick]:
        """The business's active products in WhatsApp's order. A photo Instagram cannot
        take (not under the tenant's prefix, or not JPEG/PNG) counts as no photo: the
        card says «Sin foto» and the product goes as its text."""
        brand = self._brand(tenant_id, connection_id)
        if brand is None:
            return []
        picks = self._picks_service().list_products_for_chat(tenant_id, brand)
        out: list[ProductPick] = []
        for pick in picks:
            usable = bool(sendable_media(tenant_id, pick.thumb_key))
            out.append(
                replace(
                    pick,
                    has_photo=usable,
                    thumb_key=pick.thumb_key if usable else "",
                    thumb_url=self._thumb(tenant_id, pick.thumb_key) if usable else "",
                )
            )
        return [p for p in out if p.has_photo] + [p for p in out if not p.has_photo]

    def offer_for_chat(self, tenant_id: UUID, connection_id: UUID) -> OfferRead:
        """The marked offer and the pieces (None / [] without a business)."""
        brand = self._brand(tenant_id, connection_id)
        if brand is None:
            return OfferRead(promotion=None, pieces=[])
        promotion = self._weekly_promotion(tenant_id, brand)
        if promotion is None:
            return OfferRead(promotion=None, pieces=[])
        picks = self._picks_service().list_pieces_for_chat(tenant_id, brand)
        piece = self.catalog_reads.piece(tenant_id, promotion.draft_id)
        too_large, unknown = (
            self._video_size(tenant_id, piece) if piece is not None else (False, False)
        )
        sendable = (
            piece is not None
            and not too_large
            and not unknown
            and bool(sendable_media(tenant_id, piece.image_key, piece.media_type))
        )
        marked = str(promotion.draft_id)
        return OfferRead(
            promotion=promotion,
            pieces=[
                replace(
                    p,
                    thumb_url=self._thumb(tenant_id, p.thumb_key),
                    # Instagram's own limit, not WhatsApp's 16 MB (C1)
                    too_large=too_large if p.id == marked else False,
                )
                for p in picks
            ],
            sendable=sendable,
            too_large=too_large,
            size_unknown=unknown,
        )

    def send_product(
        self,
        tenant_id: UUID,
        connection_id: UUID,
        thread_id: UUID,
        user_id: UUID,
        product_id: UUID,
        caption: str,
        *,
        skip_media_key: str = "",
    ) -> list[UUID]:
        """«Tus productos» › «Enviar» — the owner's tap. The product is read again under
        `tenant_session`; one of another business (or gone) is `ProductNotFound`. Its
        photo as an image reply, then the owner's text; without a usable photo, WhatsApp's
        own text of a product without photo (name — price, the text or description)."""
        self._owned(tenant_id, connection_id, thread_id)
        product = self.catalog_reads.product(tenant_id, product_id)
        brand = self._brand(tenant_id, connection_id)
        if product is None or brand is None or product.brand_id != brand:
            raise ProductNotFound(str(product_id))
        content_type = sendable_media(tenant_id, product.photo_key)
        if content_type:
            text = caption.strip()
        else:
            # WhatsApp's own text, within one Instagram message (C2)
            text = fit_text(
                product_text(
                    product.name.strip(),
                    product_price_label(product.price_amount, product.price_currency),
                    product.description,
                    caption,
                )
            )
        return self._media_then_text(
            tenant_id,
            thread_id,
            self._approval(user_id),
            key=product.photo_key if content_type else None,
            media_type="image",
            content_type=content_type,
            text=text,
            skip_key=skip_media_key,
        )

    def send_offer(
        self,
        tenant_id: UUID,
        connection_id: UUID,
        thread_id: UUID,
        user_id: UUID,
        draft_id: UUID,
        caption: str,
        *,
        skip_media_key: str = "",
    ) -> list[UUID]:
        """«Tu oferta» › «Enviar» — the owner's tap. Only the business's CURRENTLY marked
        piece goes (another id, or an offer unmarked meanwhile: `PieceNotFound`). Its first
        picture (or its MP4) as one reply, then the owner's text."""
        self._owned(tenant_id, connection_id, thread_id)
        brand = self._brand(tenant_id, connection_id)
        promotion = self._weekly_promotion(tenant_id, brand) if brand else None
        piece = self.catalog_reads.piece(tenant_id, draft_id)
        if (
            promotion is None
            or promotion.draft_id != draft_id
            or piece is None
            or piece.brand_id != brand
        ):
            raise PieceNotFound(str(draft_id))
        too_large, unknown = self._video_size(tenant_id, piece)
        if too_large:
            raise MediaTooLarge(str(draft_id))  # C1: nothing is queued
        if unknown:
            raise MediaSizeUnknown(str(draft_id))  # the limit cannot be checked
        content_type = sendable_media(tenant_id, piece.image_key, piece.media_type)
        return self._media_then_text(
            tenant_id,
            thread_id,
            self._approval(user_id),
            key=piece.image_key if content_type else None,
            media_type=piece.media_type if content_type else "image",
            content_type=content_type,
            text=caption,
            skip_key=skip_media_key,
        )

    def directions_preview(self, tenant_id: UUID, connection_id: UUID) -> DirectionsVM:
        """What «Cómo llegar» would send: the text, or the empty state."""
        text = directions_text(self._plus.scope(tenant_id, connection_id).location)
        if not text:
            return DirectionsVM(present=True)
        return DirectionsVM(present=True, empty=False, text=text)

    def send_directions(
        self, tenant_id: UUID, connection_id: UUID, thread_id: UUID, user_id: UUID
    ) -> list[UUID]:
        """«Cómo llegar» › «Enviar» — the owner's tap. Read again now:
        `DirectionsUnavailable` when the address was removed meanwhile."""
        self._owned(tenant_id, connection_id, thread_id)
        text = directions_text(self._plus.scope(tenant_id, connection_id).location)
        if not text:
            raise DirectionsUnavailable(str(connection_id))
        return self.service.reply_text(
            tenant_id=tenant_id, thread_id=thread_id, text=text, approval=self._approval(user_id)
        )

    def features(self) -> tuple[FeatureVM, FeatureVM]:
        """(quick replies, messages with buttons): whether this deployment sends them,
        and the plain words when it does not. No database read."""
        from qualify_api.followups.capabilities import Capability  # noqa: PLC0415

        return (
            build_feature_vm(self.service.availability(Capability.QUICK_REPLIES)),
            build_feature_vm(self.service.availability(Capability.STRUCTURED_TEMPLATES)),
        )

    # --- assisted replies (E4) ---------------------------------------------------------

    def suggest(self, tenant_id: UUID, connection_id: UUID, thread_id: UUID) -> ConversationDraft:
        """One model-written draft for the thread's last inbound (or the one already
        pending). Raises `ThreadNotFound`, `SuggestionRefused`, `ClaudeToolError`."""
        self._owned(tenant_id, connection_id, thread_id)
        return self.drafts.suggest(tenant_id=tenant_id, thread_id=thread_id)

    def decide_draft(
        self,
        tenant_id: UUID,
        draft_id: UUID,
        *,
        status: DraftStatus,
        final_text: str | None,
        user_id: UUID,
    ) -> ConversationDraft:
        return self.drafts.decide(
            tenant_id=tenant_id,
            draft_id=draft_id,
            status=status,
            final_text=final_text,
            user_id=user_id,
        )

    # --- message templates (m-24789472) ------------------------------------------------

    def templates(self, tenant_id: UUID, connection_id: UUID) -> list[ReplyTemplate]:
        """The account's library in picker order (the four defaults on first use)."""
        return self.template_service.list_for_connection(
            tenant_id=tenant_id, connection_id=connection_id
        )

    def _owned_template(self, tenant_id: UUID, connection_id: UUID, template_id: UUID) -> None:
        """Refuse a template of another account (RLS already stops another tenant's)."""
        library = self.templates(tenant_id, connection_id)
        if template_id not in {t.id for t in library}:
            raise ReplyTemplateNotFound(ERR_TEMPLATE_NOT_FOUND)

    def create_template(
        self,
        tenant_id: UUID,
        connection_id: UUID,
        user_id: UUID | None,
        title: str,
        body: str,
        buttons: Sequence[ButtonVM] = (),
    ) -> ReplyTemplate:
        """A new template at the end, with 0–3 buttons. Raises `ReplyTemplateError`
        (Spanish message; a button's carries its `index`)."""
        return self.template_service.create(
            tenant_id=tenant_id,
            connection_id=connection_id,
            title=title,
            body=body,
            user_id=user_id,
            buttons=template_buttons(buttons),
        )

    def update_template(
        self,
        tenant_id: UUID,
        connection_id: UUID,
        template_id: UUID,
        user_id: UUID | None,
        title: str,
        body: str,
        buttons: Sequence[ButtonVM] | None = None,
    ) -> ReplyTemplate:
        """`buttons=None` keeps the template's buttons; `()` removes them."""
        self._owned_template(tenant_id, connection_id, template_id)
        return self.template_service.update(
            tenant_id=tenant_id,
            template_id=template_id,
            title=title,
            body=body,
            buttons=None if buttons is None else template_buttons(buttons),
            user_id=user_id,
        )

    def delete_template(self, tenant_id: UUID, connection_id: UUID, template_id: UUID) -> bool:
        self._owned_template(tenant_id, connection_id, template_id)
        return self.template_service.delete(tenant_id=tenant_id, template_id=template_id)

    def reorder_templates(
        self, tenant_id: UUID, connection_id: UUID, template_ids: list[UUID]
    ) -> list[ReplyTemplate]:
        """`template_ids` is the whole library in its new order (`order_stale` else)."""
        return self.template_service.reorder(
            tenant_id=tenant_id, connection_id=connection_id, template_ids=template_ids
        )

    def render_template(
        self, tenant_id: UUID, connection_id: UUID, thread_id: UUID, template_id: UUID
    ) -> RenderedTemplate:
        """The template's text for this thread. Reads only: nothing is queued."""
        self._owned(tenant_id, connection_id, thread_id)
        return self.template_service.render(
            tenant_id=tenant_id, template_id=template_id, thread_id=thread_id
        )

    # --- presence ----------------------------------------------------------------------

    async def signal(
        self, tenant_id: UUID, connection_id: UUID, thread_id: UUID, action: str
    ) -> bool:
        """`mark_seen` / `typing_on` / `typing_off` to the counterpart. Best-effort."""
        import asyncio  # noqa: PLC0415

        connection = await asyncio.to_thread(self._connections, tenant_id, connection_id)
        if connection is None:
            return False
        return await self.service.signal(
            tenant_id=tenant_id, thread_id=thread_id, connection=connection, action=action
        )


def template_buttons(buttons: Sequence[ButtonVM]) -> tuple[TemplateButton, ...]:
    """The screen's buttons as the backend's records (a postback keeps its stored
    payload; a new one gets `QFB_<title>` from the service)."""
    return tuple(
        TemplateButton.web_url(b.title, b.url)
        if b.kind == "web_url"
        else TemplateButton.postback(b.title, b.payload or None)
        for b in buttons
    )


_GATEWAY: ConversationsGateway | None = None


def gateway() -> ConversationsGateway:
    """The production gateway (Postgres repositories), built once per process."""
    global _GATEWAY  # noqa: PLW0603
    if _GATEWAY is None:
        _GATEWAY = ConversationsGateway()
    return _GATEWAY
