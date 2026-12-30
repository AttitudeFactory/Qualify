"""The person-facing side of WhatsApp chats (WA-10, QUA-209): list conversations, read a
thread, answer it, and the four thread actions (assign, close/reopen, takeover/resume).

Backlog: `docs/backlog-modulo-whatsapp.md` §3 WA-10. Plan: `docs/plan-modulo-whatsapp-
cloud-api.md` §5.2 (the bandeja reuses `threads`/`messages`; the window is a policy).
The HTTP surface is `http/whatsapp_routes.py`; the UI that consumes it is WA-11.

## What this module decides, and what it delegates

- **The 24 h window** is `window.window_state` / `window.is_free_form_allowed` — this
  module never re-derives "24 h". A send outside the window raises `WindowClosed`
  (the route's 409) BEFORE anything is written.
- **The wire body** is the client's `build_text_body` / `build_media_body` /
  `build_buttons_body`, so Meta's limits (3 buttons, 20-char titles, 4096-char text, …)
  are validated in exactly one place; a violation surfaces as `ValueError` (the route's
  422).
- **Sending** is `OutboxRepository.enqueue(kind='reply')` (WA-08). Nothing is sent
  inline: the sender worker drains the queue, applies the window again (it may have
  closed while the row waited) and the per-recipient pacing.
- **Takeover**: a person's send pauses the menu automation on that thread
  (`whatsapp_thread_state.automation_paused_at` / `paused_by_user_id`) BEFORE the reply
  is queued, so the engine can never answer over the person. `resume` clears the pause,
  resets the cursor (`node_id = NULL`, `attempts = 0`) and keeps `context` (the order in
  progress survives a human interlude). The inbound handler's own `save_thread_state`
  never un-pauses (`COALESCE`), so only `resume` does.
  m-24945888: the one send that does the opposite is «Tu menú» (`attachments.
  send_menu_list`): it un-pauses the thread with its cursor on the menu's products step
  (`resume_automation_at`), so the customer's pick continues the order flow.

## Tenancy

Every repository method takes `tenant_id`; the Postgres implementation runs each call in
`tenant_session(tenant_id)` (the `qualify_app` role), so RLS bounds every statement and
another tenant's thread reads as missing — the route answers 404, never 403, so a
caller cannot probe which ids exist. `assign` checks the agent is a `users` row visible
under the same RLS scope (1 login = 1 tenant, migration 0008), so a thread cannot be
assigned to another tenant's user.

## Media (0061)

- **Inbound**: WA-07 writes `messages.media_type` for every non-text message and
  `media_id`/`media_mime` for image/audio/video/document/sticker. `media_kind` of an
  inbound record is that `media_type`; `has_media` is "`media_id` is set" — the UI asks
  `GET /api/whatsapp/media/{message_id}` only then.
- **Outbound**: the sender's `messages` row carries the `wamid`, and the
  `whatsapp_outbox` row that produced it holds the body, whose `type` is the
  `media_kind`. An outbound row never `has_media` (we sent the link/id, we do not
  re-serve it here).
- **Previews** name the kind: «[imagen]», «[audio]», «[video]», «[documento]»,
  «[sticker]», «[ubicación]», «[contacto]»… (`MEDIA_PREVIEWS`); a caption is
  stored as `text`, so a captioned photo previews as its caption. A catalog cart
  (inbound `type = "order"`, stored as `media_type = 'order'` — it is in 0061's list)
  previews as «Pedido desde tu catálogo» (m-25018684).
- **The bytes** go through a `MediaLocator`; production's is
  `whatsapp.media.CapturingMediaLocator` (download from Meta on first request, copy to
  R2, serve through the public-media token). Its outcomes are the exceptions below,
  which the route maps to status codes.

## Known gaps (documented, not guessed)

- **Message paging** uses `before` = a timestamp (`posted_at`, falling back to
  `ingested_at` when Meta's timestamp was unparseable). Two messages with the exact same
  instant on a page boundary could be skipped; acceptable at a person's chat pace, and
  the fix (an `(instant, id)` cursor) does not change the response shape.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from typing import Annotated, Any, Final, Literal, Protocol
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field, HttpUrl
from qualify_shared.db.session import tenant_session
from sqlalchemy import text

from qualify_api.inbox.awaiting import (
    PAYMENT_PROOF_REASON,
    AutomationSend,
    MessageFact,
    ThreadSnapshot,
    awaiting_reply_sql,
    awaits_reply,
    payment_proof_sql,
)
from qualify_api.tenancy.acting import require_acting_member
from qualify_api.whatsapp.client import (
    MAX_BUTTONS,
    ButtonSpec,
    build_buttons_body,
    build_media_body,
    build_text_body,
)
from qualify_api.whatsapp.outbox import KeyState, OutboxRepository
from qualify_api.whatsapp.repository import HAS_MESSAGE_SQL
from qualify_api.whatsapp.window import WINDOW, is_free_form_allowed, window_state

CHANNEL_WHATSAPP: Final = "whatsapp"
THREAD_STATUSES: Final = ("open", "closed")
DEFAULT_LIMIT: Final = 50
MAX_LIMIT: Final = 200
OUTBOX_KIND_REPLY: Final = "reply"

# Preview text for a message whose `text` is NULL, keyed by its `media_kind`: the
# inbound `messages.media_type` (0061) or the body `type` of the outbound outbox row.
MEDIA_PREVIEWS: Final[dict[str, str]] = {
    "image": "[imagen]",
    "audio": "[audio]",
    "video": "[video]",
    "document": "[documento]",
    "sticker": "[sticker]",
    "location": "[ubicación]",
    "contacts": "[contacto]",
    "button": "[botón]",
    "interactive": "[respuesta]",
    "order": "Pedido desde tu catálogo",
    "template": "[plantilla]",
}
GENERIC_PREVIEW: Final = "[mensaje]"


def _utcnow() -> datetime:
    return datetime.now(UTC)


# ======================================================================================
# Errors
# ======================================================================================


class ThreadNotFound(LookupError):
    """No WhatsApp thread with this id for this tenant (another tenant's thread included:
    RLS makes the two indistinguishable, and the route keeps it that way)."""


class UnknownAgent(ValueError):
    """`assign` named a user that is not a member of the caller's tenant."""


class WindowClosed(Exception):
    """A free-form reply was refused because the 24 h window is closed. `closes_at` is
    the instant it closed (`last_inbound_at + 24 h`), or `None` if the user never wrote —
    only an approved template can reach them now (WA-18)."""

    def __init__(self, closes_at: datetime | None) -> None:
        super().__init__("whatsapp 24 h window is closed")
        self.closes_at = closes_at


class AccountDisconnected(Exception):
    """A reply was refused because the thread's connection is not `active` (m-25407368;
    approved templates too, m-25418735): queueing it would leave it unsent until somebody
    reconnects. A free-form one is checked after the window, so a closed one still answers
    `WindowClosed`."""

    def __init__(self) -> None:
        super().__init__("whatsapp account is disconnected")


# ======================================================================================
# Send bodies (also the HTTP request body — one definition, discriminated by `type`)
# ======================================================================================


class _SendBase(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class TextSend(_SendBase):
    type: Literal["text"] = "text"
    text: str = Field(min_length=1)


class ImageSend(_SendBase):
    """An image by public URL (Meta fetches it). Uploading a file first (`media_id`) is
    WA-11's composer concern; this API accepts the link form only."""

    type: Literal["image"] = "image"
    link: HttpUrl
    caption: str | None = None


class ReplyButton(_SendBase):
    id: str = Field(min_length=1)
    title: str = Field(min_length=1)


class ButtonsSend(_SendBase):
    type: Literal["buttons"] = "buttons"
    text: str = Field(min_length=1)
    buttons: list[ReplyButton] = Field(min_length=1, max_length=MAX_BUTTONS)


SendBody = Annotated[TextSend | ImageSend | ButtonsSend, Field(discriminator="type")]


def build_send_payload(body: TextSend | ImageSend | ButtonsSend, *, to: str) -> dict[str, Any]:
    """The `/messages` body for a person's send. Meta's limits are the client builders'
    to enforce (`ValueError`); Pydantic above only guarantees the shape."""
    if isinstance(body, TextSend):
        return build_text_body(to, body.text, False)
    if isinstance(body, ImageSend):
        return build_media_body(
            to, "image", media_id=None, link=str(body.link), caption=body.caption, filename=None
        )
    return build_buttons_body(
        to,
        body.text,
        [ButtonSpec(id=b.id, title=b.title) for b in body.buttons],
        None,
        None,
    )


@dataclass(frozen=True)
class MenuCursor:
    """Where a resumed thread's menu automation picks up (m-24945888, «Tu menú»): the
    published version, the node whose answer is expected next, and keys merged into the
    thread's `context` (the products page). The order in progress is kept."""

    menu_version_id: UUID
    node_id: str
    context_patch: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class PreparedSend:
    """What `ChatService.send_prepared` queues (m-24945888): the `/messages` body, plus —
    for a product / piece / menu / photo — its provenance and R2 copy (`attachment`,
    0123), the text the conversation shows (`preview_text`, written as `messages.text`)
    and an idempotency key (a double tap queues once)."""

    payload: dict[str, Any]
    attachment: dict[str, Any] | None = None
    preview_text: str | None = None
    request_key: str | None = None
    #: Set only by «Tu menú»: instead of pausing the automation (a takeover), the send
    #: hands the thread back to the menu at this node — the customer's pick from the
    #: list continues the order flow (founder decision 2026-11-04).
    resume_at: MenuCursor | None = None


# ======================================================================================
# Records (what the repository returns) and views (what the service returns)
# ======================================================================================


@dataclass(frozen=True)
class ThreadRef:
    """The minimum the service needs to act on a thread."""

    id: UUID
    connection_id: UUID
    wa_id: str
    status: str
    last_inbound_at: datetime | None
    #: m-25407368: whether the thread's connection is `active`.
    connection_active: bool = True


@dataclass(frozen=True)
class ThreadRecord:
    id: UUID
    connection_id: UUID
    wa_id: str
    status: str
    assigned_agent_id: UUID | None
    last_message_at: datetime | None
    last_inbound_at: datetime | None
    contact_name: str | None
    last_message_text: str | None
    last_message_media_kind: str | None
    last_message_direction: str | None
    unread_count: int
    automation_paused_at: datetime | None
    # m-25017859: the «Por responder» rule's verdict (`inbox.awaiting`), computed in the
    # list statement — what «Sin leer» must list so it matches the menu counter.
    awaiting_reply: bool = False
    # m-25389784: `inbox.awaiting.payment_proof_sql` — «Mandó un comprobante».
    payment_proof: bool = False
    connection_active: bool = True


@dataclass(frozen=True)
class MessageRecord:
    id: UUID
    direction: str
    text: str | None
    posted_at: datetime | None
    delivery_status: str | None
    delivery_error_code: str | None
    external_message_id: str
    # Outbound: body `type` of the outbox row that produced it (`image`, `text`,
    # `interactive`, …). Inbound: `messages.media_type` (0061; `None` for a text).
    media_kind: str | None = None
    # Inbound only: Meta gave a media id, so `GET /api/whatsapp/media/{id}` can serve it.
    has_media: bool = False
    media_mime: str | None = None
    ad_promotion_id: UUID | None = None
    ad_origin_label: str | None = None
    ad_origin_at: datetime | None = None
    # Outbound only: the outbox row's `/messages` body and its `attachment` provenance
    # (0123) — what the customer actually received, so the chat can preview it (the
    # sticker, the photo with its caption, the buttons or list). `None` for inbound or
    # for an outbound row with no outbox row behind it.
    outbound_payload: dict[str, Any] | None = None
    outbound_attachment: dict[str, Any] | None = None


@dataclass(frozen=True)
class WindowView:
    open: bool
    closes_at: datetime | None


@dataclass(frozen=True)
class ThreadSummary:
    id: UUID
    connection_id: UUID
    wa_id: str
    contact_name: str | None
    last_message_preview: str | None
    last_message_direction: str | None
    last_message_at: datetime | None
    last_inbound_at: datetime | None
    unread_count: int
    status: str
    assigned_agent_id: UUID | None
    automation_paused: bool
    window: WindowView
    # m-25017859: `ThreadRecord.awaiting_reply` — the rule the menu counter counts.
    awaiting_reply: bool = False
    payment_proof: bool = False
    connection_active: bool = True


def message_preview(text_value: str | None, media_kind: str | None) -> str:
    """The one-line preview of a message: its text, else a bracketed type label."""
    if text_value:
        return text_value
    if media_kind is not None:
        return MEDIA_PREVIEWS.get(media_kind, GENERIC_PREVIEW)
    return GENERIC_PREVIEW


def _summarize(record: ThreadRecord, now: datetime) -> ThreadSummary:
    window = window_state(record.last_inbound_at, now)
    has_message = record.last_message_direction is not None
    return ThreadSummary(
        id=record.id,
        connection_id=record.connection_id,
        wa_id=record.wa_id,
        contact_name=record.contact_name,
        last_message_preview=(
            message_preview(record.last_message_text, record.last_message_media_kind)
            if has_message
            else None
        ),
        last_message_direction=record.last_message_direction,
        last_message_at=record.last_message_at,
        last_inbound_at=record.last_inbound_at,
        unread_count=record.unread_count,
        status=record.status,
        assigned_agent_id=record.assigned_agent_id,
        automation_paused=record.automation_paused_at is not None,
        window=WindowView(open=window.is_open, closes_at=window.closes_at),
        awaiting_reply=record.awaiting_reply,
        payment_proof=record.payment_proof,
        connection_active=record.connection_active,
    )


# ======================================================================================
# Repository seam
# ======================================================================================


class ChatRepository(Protocol):
    """Tenant-scoped reads and writes over `threads`/`messages`/`whatsapp_thread_state`
    (+ a read of `whatsapp_outbox` for outbound previews). Only `channel = 'whatsapp'`
    threads exist for this repository; an id of another channel reads as missing."""

    def list_threads(
        self,
        *,
        tenant_id: UUID,
        connection_id: UUID | None,
        status: str | None,
        limit: int,
        before: datetime | None,
        thread_id: UUID | None = None,
    ) -> list[ThreadRecord]:
        """Newest activity first (`last_message_at DESC NULLS LAST`); `before` pages on
        `last_message_at < before`; `thread_id` narrows to one (the action responses).
        m-25362558: a chat with no message at all (created for a Flow-button campaign
        send that has not gone out yet) is left out of the list, but not of `thread_id`."""
        ...

    def get_thread(self, *, tenant_id: UUID, thread_id: UUID) -> ThreadRef | None: ...

    def list_messages(
        self, *, tenant_id: UUID, thread_id: UUID, before: datetime | None, limit: int
    ) -> list[MessageRecord]:
        """The newest `limit` messages strictly older than `before`, returned OLDEST
        first (chronological, the order a chat renders)."""
        ...

    def user_in_tenant(self, *, tenant_id: UUID, user_id: UUID) -> bool: ...

    def set_assignee(self, *, tenant_id: UUID, thread_id: UUID, agent_id: UUID | None) -> None: ...

    def set_status(self, *, tenant_id: UUID, thread_id: UUID, status: str) -> None: ...

    def pause_automation(
        self, *, tenant_id: UUID, thread_id: UUID, user_id: UUID, at: datetime
    ) -> None:
        """Upsert the thread state with `automation_paused_at = at`,
        `paused_by_user_id = user_id` (the latest person to take over owns the pause)."""
        ...

    def resume_automation(self, *, tenant_id: UUID, thread_id: UUID) -> None:
        """Clear the pause and the cursor (`node_id`, `attempts`); keep `context`."""
        ...

    def resume_automation_at(self, *, tenant_id: UUID, thread_id: UUID, cursor: MenuCursor) -> None:
        """m-24945888: upsert the thread state un-paused with its cursor at
        `cursor.node_id` of `cursor.menu_version_id`, `attempts = 0`, and
        `cursor.context_patch` merged into `context` (the order in progress survives)."""
        ...


# --------------------------------------------------------------------------------------
# Postgres
# --------------------------------------------------------------------------------------

# A message's instant: Meta's timestamp, else when we stored it (WA-07 keeps `posted_at`
# NULL for an unparseable timestamp).
_INSTANT = "COALESCE({m}.posted_at, {m}.ingested_at)"

# Whether the thread's number can send now (`social_connections.status`, RLS-scoped).
_CONNECTION_ACTIVE = """EXISTS (
           SELECT 1 FROM social_connections c
            WHERE c.id = {t}.connection_id AND c.status = 'active')"""

_LIST_THREADS = """
SELECT t.id, t.connection_id, t.external_thread_id AS wa_id, t.status, t.assigned_agent_id,
       t.last_message_at, t.last_inbound_at,
       s.automation_paused_at,
       {payment_proof} AS payment_proof,
       {connection_active} AS connection_active,
       (SELECT n.author_username
          FROM messages n
         WHERE n.thread_id = t.id AND n.direction = 'inbound'
           AND n.author_username IS NOT NULL AND n.deleted_at IS NULL
         ORDER BY left(n.author_username, 1) = '@', {n_instant} DESC, n.id DESC
         LIMIT 1) AS contact_name,
       lm.text AS last_text, lm.direction AS last_direction, lm.media_kind AS last_media_kind,
       (SELECT count(*)
          FROM messages u
         WHERE u.thread_id = t.id AND u.direction = 'inbound' AND u.deleted_at IS NULL
           AND {u_instant} > COALESCE(
                 (SELECT max({o_instant})
                    FROM messages o
                   WHERE o.thread_id = t.id AND o.direction = 'outbound'
                     AND o.deleted_at IS NULL),
                 CAST('-infinity' AS timestamptz))) AS unread_count,
       {awaiting} AS awaiting_reply
  FROM threads t
  LEFT JOIN whatsapp_thread_state s ON s.thread_id = t.id
  LEFT JOIN LATERAL (
        SELECT m.text, m.direction,
               CASE WHEN m.direction = 'outbound' THEN ob.payload->>'type'
                    ELSE m.media_type END AS media_kind
          FROM messages m
          LEFT JOIN whatsapp_outbox ob
                 ON m.direction = 'outbound'
                AND ob.connection_id = m.connection_id
                AND ob.wamid = m.external_message_id
         WHERE m.thread_id = t.id AND m.deleted_at IS NULL
         ORDER BY {m_instant} DESC, m.id DESC
         LIMIT 1) lm ON true
 WHERE t.channel = 'whatsapp' {filters}
 ORDER BY t.last_message_at DESC NULLS LAST, t.id DESC
 LIMIT :limit
""".format(
    n_instant=_INSTANT.format(m="n"),
    u_instant=_INSTANT.format(m="u"),
    o_instant=_INSTANT.format(m="o"),
    m_instant=_INSTANT.format(m="m"),
    # m-25017859: the ONE «Por responder» rule, as a column (judged at the database's
    # `now()`); like the other per-row subqueries, Postgres evaluates it after the LIMIT.
    awaiting=awaiting_reply_sql("t"),
    connection_active=_CONNECTION_ACTIVE.format(t="t"),
    payment_proof=payment_proof_sql("s"),
    filters="{filters}",
)

_GET_THREAD = text(
    """
    SELECT id, connection_id, external_thread_id AS wa_id, status, last_inbound_at,
           {connection_active} AS connection_active
      FROM threads
     WHERE id = :thread_id AND channel = 'whatsapp'
    """.format(connection_active=_CONNECTION_ACTIVE.format(t="threads"))
)

_LIST_MESSAGES = """
SELECT * FROM (
    SELECT m.id, m.direction, m.text, {instant} AS posted_at, m.delivery_status,
           m.delivery_error_code, m.external_message_id,
           CASE WHEN m.direction = 'outbound' THEN ob.payload->>'type'
                ELSE m.media_type END AS media_kind,
           (m.direction = 'inbound' AND m.media_id IS NOT NULL) AS has_media,
           CASE WHEN m.direction = 'inbound' THEN m.media_mime END AS media_mime,
           ob.payload AS outbound_payload, ob.attachment AS outbound_attachment
      FROM messages m
      LEFT JOIN whatsapp_outbox ob
             ON m.direction = 'outbound'
            AND ob.connection_id = m.connection_id
            AND ob.wamid = m.external_message_id
     WHERE m.thread_id = :thread_id AND m.deleted_at IS NULL {before}
     ORDER BY {instant} DESC, m.id DESC
     LIMIT :limit
) page
ORDER BY posted_at ASC, id ASC
"""

_USER_IN_TENANT = text("SELECT 1 FROM users WHERE id = :user_id")

_SET_ASSIGNEE = text(
    "UPDATE threads SET assigned_agent_id = :agent_id "
    "WHERE id = :thread_id AND channel = 'whatsapp'"
)

_SET_STATUS = text(
    "UPDATE threads SET status = :status WHERE id = :thread_id AND channel = 'whatsapp'"
)

_PAUSE = text(
    """
    INSERT INTO whatsapp_thread_state (thread_id, tenant_id, automation_paused_at,
                                       paused_by_user_id, updated_at)
    VALUES (:thread_id, :tenant_id, :at, :user_id, now())
    ON CONFLICT (thread_id) DO UPDATE
       SET automation_paused_at = EXCLUDED.automation_paused_at,
           paused_by_user_id = EXCLUDED.paused_by_user_id,
           updated_at = now()
    """
)

# m-25389784: both resumes drop `payment_info` (`menus.engine.CTX_PAYMENT_INFO`): once the
# chat was in a person's hands, a photo is no longer the receipt of a card sent before.
_RESUME_AT = text(
    """
    INSERT INTO whatsapp_thread_state (thread_id, tenant_id, menu_version_id, node_id,
                                       context, attempts, automation_paused_at,
                                       paused_by_user_id, updated_at)
    VALUES (:thread_id, :tenant_id, :menu_version_id, :node_id, CAST(:patch AS jsonb), 0,
            NULL, NULL, now())
    ON CONFLICT (thread_id) DO UPDATE
       SET automation_paused_at = NULL,
           paused_by_user_id = NULL,
           menu_version_id = EXCLUDED.menu_version_id,
           node_id = EXCLUDED.node_id,
           attempts = 0,
           context = (whatsapp_thread_state.context - 'payment_info') || EXCLUDED.context,
           updated_at = now()
    """
)

_RESUME = text(
    """
    UPDATE whatsapp_thread_state
       SET automation_paused_at = NULL, paused_by_user_id = NULL, node_id = NULL,
           attempts = 0, context = context - 'payment_info', updated_at = now()
     WHERE thread_id = :thread_id
    """
)


class PostgresChatRepository:
    """`tenant_session(tenant_id)` per call (`qualify_app`: SELECT/INSERT/UPDATE on
    `threads`, `messages`, `whatsapp_thread_state`, `whatsapp_outbox`; SELECT on `users`).

    The outbound-preview join `whatsapp_outbox (connection_id, wamid)` has no index of its
    own; at one number's volume the per-thread lateral is cheap, and that index is the
    one to add (architect call) when it is not."""

    def list_threads(
        self,
        *,
        tenant_id: UUID,
        connection_id: UUID | None,
        status: str | None,
        limit: int,
        before: datetime | None,
        thread_id: UUID | None = None,
    ) -> list[ThreadRecord]:
        filters: list[str] = []
        params: dict[str, Any] = {"limit": limit}
        if connection_id is not None:
            filters.append("AND t.connection_id = :connection_id")
            params["connection_id"] = connection_id
        if status is not None:
            filters.append("AND t.status = :status")
            params["status"] = status
        if before is not None:
            filters.append("AND t.last_message_at < :before")
            params["before"] = before
        if thread_id is not None:
            filters.append("AND t.id = :thread_id")
            params["thread_id"] = thread_id
        else:
            filters.append(f"AND {HAS_MESSAGE_SQL}")
        sql = text(_LIST_THREADS.replace("{filters}", " ".join(filters)))
        with tenant_session(tenant_id) as session:
            rows = session.execute(sql, params).all()
        return [
            ThreadRecord(
                id=r.id,
                connection_id=r.connection_id,
                wa_id=r.wa_id,
                status=r.status,
                assigned_agent_id=r.assigned_agent_id,
                last_message_at=r.last_message_at,
                last_inbound_at=r.last_inbound_at,
                contact_name=r.contact_name,
                last_message_text=r.last_text,
                last_message_media_kind=r.last_media_kind,
                last_message_direction=r.last_direction,
                unread_count=int(r.unread_count),
                automation_paused_at=r.automation_paused_at,
                awaiting_reply=bool(r.awaiting_reply),
                payment_proof=bool(r.payment_proof),
                connection_active=bool(r.connection_active),
            )
            for r in rows
        ]

    def get_thread(self, *, tenant_id: UUID, thread_id: UUID) -> ThreadRef | None:
        with tenant_session(tenant_id) as session:
            row = session.execute(_GET_THREAD, {"thread_id": thread_id}).one_or_none()
        if row is None:
            return None
        return ThreadRef(
            id=row.id,
            connection_id=row.connection_id,
            wa_id=row.wa_id,
            status=row.status,
            last_inbound_at=row.last_inbound_at,
            connection_active=row.connection_active,
        )

    def list_messages(
        self, *, tenant_id: UUID, thread_id: UUID, before: datetime | None, limit: int
    ) -> list[MessageRecord]:
        instant = _INSTANT.format(m="m")
        params: dict[str, Any] = {"thread_id": thread_id, "limit": limit}
        before_sql = ""
        if before is not None:
            before_sql = f"AND {instant} < :before"
            params["before"] = before
        sql = text(_LIST_MESSAGES.format(instant=instant, before=before_sql))
        with tenant_session(tenant_id) as session:
            rows = session.execute(sql, params).all()
        records = [
            MessageRecord(
                id=r.id,
                direction=r.direction,
                text=r.text,
                posted_at=r.posted_at,
                delivery_status=r.delivery_status,
                delivery_error_code=r.delivery_error_code,
                external_message_id=r.external_message_id,
                media_kind=r.media_kind,
                has_media=bool(r.has_media),
                media_mime=r.media_mime,
                outbound_payload=_json_object(r.outbound_payload),
                outbound_attachment=_json_object(r.outbound_attachment),
            )
            for r in rows
        ]
        from qualify_api.ads.messaging_attribution import attach_ad_origins

        return attach_ad_origins(tenant_id, records)

    def user_in_tenant(self, *, tenant_id: UUID, user_id: UUID) -> bool:
        with tenant_session(tenant_id) as session:
            return session.execute(_USER_IN_TENANT, {"user_id": user_id}).first() is not None

    def set_assignee(self, *, tenant_id: UUID, thread_id: UUID, agent_id: UUID | None) -> None:
        with tenant_session(tenant_id) as session:
            session.execute(_SET_ASSIGNEE, {"thread_id": thread_id, "agent_id": agent_id})

    def set_status(self, *, tenant_id: UUID, thread_id: UUID, status: str) -> None:
        with tenant_session(tenant_id) as session:
            session.execute(_SET_STATUS, {"thread_id": thread_id, "status": status})

    def pause_automation(
        self, *, tenant_id: UUID, thread_id: UUID, user_id: UUID, at: datetime
    ) -> None:
        with tenant_session(tenant_id) as session:
            session.execute(
                _PAUSE,
                {"thread_id": thread_id, "tenant_id": tenant_id, "at": at, "user_id": user_id},
            )

    def resume_automation(self, *, tenant_id: UUID, thread_id: UUID) -> None:
        with tenant_session(tenant_id) as session:
            session.execute(_RESUME, {"thread_id": thread_id})

    def resume_automation_at(self, *, tenant_id: UUID, thread_id: UUID, cursor: MenuCursor) -> None:
        with tenant_session(tenant_id) as session:
            session.execute(
                _RESUME_AT,
                {
                    "thread_id": thread_id,
                    "tenant_id": tenant_id,
                    "menu_version_id": cursor.menu_version_id,
                    "node_id": cursor.node_id,
                    "patch": json.dumps(cursor.context_patch),
                },
            )


# --------------------------------------------------------------------------------------
# In memory (tests)
# --------------------------------------------------------------------------------------


@dataclass
class MemoryThread:
    id: UUID
    tenant_id: UUID
    connection_id: UUID
    wa_id: str
    status: str = "open"
    assigned_agent_id: UUID | None = None
    last_message_at: datetime | None = None
    last_inbound_at: datetime | None = None
    channel: str = CHANNEL_WHATSAPP


@dataclass
class MemoryMessage:
    id: UUID
    tenant_id: UUID
    thread_id: UUID
    direction: str
    text: str | None
    posted_at: datetime
    external_message_id: str
    author_username: str | None = None
    delivery_status: str | None = None
    delivery_error_code: str | None = None
    # Outbound: the outbox body type. Inbound: `messages.media_type`.
    media_kind: str | None = None
    connection_id: UUID | None = None
    media_id: str | None = None
    media_mime: str | None = None
    media_object_key: str | None = None
    deleted: bool = False
    # Outbound: the outbox row's body and `attachment` (`MessageRecord.outbound_*`).
    outbound_payload: dict[str, Any] | None = None
    outbound_attachment: dict[str, Any] | None = None


@dataclass
class MemoryThreadState:
    tenant_id: UUID
    node_id: str | None = None
    context: dict[str, Any] = field(default_factory=dict)
    attempts: int = 0
    automation_paused_at: datetime | None = None
    paused_by_user_id: UUID | None = None
    menu_version_id: UUID | None = None


def _without_payment_info(context: Mapping[str, Any]) -> dict[str, Any]:
    """What `context - 'payment_info'` does in `_RESUME` and `_RESUME_AT`."""
    return {k: v for k, v in context.items() if k != "payment_info"}


class MemoryChatRepository:
    """Same contract in dicts, tenant-scoped the way RLS scopes Postgres: a row of another
    tenant is invisible, not forbidden. `add_thread` / `add_message` / `add_user` seed."""

    def __init__(self) -> None:
        self.threads: dict[UUID, MemoryThread] = {}
        self.messages: list[MemoryMessage] = []
        self.states: dict[UUID, MemoryThreadState] = {}
        self.users: set[tuple[UUID, UUID]] = set()  # (tenant_id, user_id)
        self.inactive_connections: set[UUID] = set()  # degraded / revoked numbers

    # --- seeding ---------------------------------------------------------------------

    def add_user(self, *, tenant_id: UUID, user_id: UUID) -> None:
        self.users.add((tenant_id, user_id))

    def add_thread(
        self,
        *,
        tenant_id: UUID,
        connection_id: UUID,
        wa_id: str,
        last_inbound_at: datetime | None = None,
        status: str = "open",
        channel: str = CHANNEL_WHATSAPP,
    ) -> UUID:
        thread = MemoryThread(
            id=uuid4(),
            tenant_id=tenant_id,
            connection_id=connection_id,
            wa_id=wa_id,
            status=status,
            last_inbound_at=last_inbound_at,
            last_message_at=last_inbound_at,
            channel=channel,
        )
        self.threads[thread.id] = thread
        return thread.id

    def add_message(
        self,
        *,
        thread_id: UUID,
        direction: str,
        text_value: str | None,
        posted_at: datetime,
        author_username: str | None = None,
        media_kind: str | None = None,
        delivery_status: str | None = None,
        media_id: str | None = None,
        media_mime: str | None = None,
        outbound_payload: dict[str, Any] | None = None,
        outbound_attachment: dict[str, Any] | None = None,
    ) -> UUID:
        thread = self.threads[thread_id]
        message = MemoryMessage(
            id=uuid4(),
            tenant_id=thread.tenant_id,
            thread_id=thread_id,
            direction=direction,
            text=text_value,
            posted_at=posted_at,
            external_message_id=f"wamid.{uuid4().hex}",
            author_username=author_username,
            media_kind=media_kind,
            delivery_status=delivery_status,
            connection_id=thread.connection_id,
            media_id=media_id,
            media_mime=media_mime,
            outbound_payload=outbound_payload,
            outbound_attachment=outbound_attachment,
        )
        self.messages.append(message)
        if thread.last_message_at is None or posted_at > thread.last_message_at:
            thread.last_message_at = posted_at
        if direction == "inbound" and (
            thread.last_inbound_at is None or posted_at > thread.last_inbound_at
        ):
            thread.last_inbound_at = posted_at
        return message.id

    # --- contract --------------------------------------------------------------------

    def _visible(self, tenant_id: UUID, thread_id: UUID) -> MemoryThread | None:
        thread = self.threads.get(thread_id)
        if thread is None or thread.tenant_id != tenant_id or thread.channel != CHANNEL_WHATSAPP:
            return None
        return thread

    def _thread_messages(self, thread_id: UUID) -> list[MemoryMessage]:
        rows = [m for m in self.messages if m.thread_id == thread_id and not m.deleted]
        return sorted(rows, key=lambda m: (m.posted_at, str(m.id)))

    def _record(self, thread: MemoryThread) -> ThreadRecord:
        rows = self._thread_messages(thread.id)
        last = rows[-1] if rows else None
        names = [m.author_username for m in rows if m.direction == "inbound" and m.author_username]
        # A «@username» never replaces a real name.
        names.sort(key=lambda name: not name.startswith("@"))
        last_out = max((m.posted_at for m in rows if m.direction == "outbound"), default=None)
        unread = sum(
            1
            for m in rows
            if m.direction == "inbound" and (last_out is None or m.posted_at > last_out)
        )
        state = self.states.get(thread.id)
        return ThreadRecord(
            id=thread.id,
            connection_id=thread.connection_id,
            wa_id=thread.wa_id,
            status=thread.status,
            assigned_agent_id=thread.assigned_agent_id,
            last_message_at=thread.last_message_at,
            last_inbound_at=thread.last_inbound_at,
            contact_name=names[-1] if names else None,
            last_message_text=last.text if last else None,
            last_message_media_kind=last.media_kind if last else None,
            last_message_direction=last.direction if last else None,
            unread_count=unread,
            automation_paused_at=state.automation_paused_at if state else None,
            awaiting_reply=awaits_reply(self._snapshot(thread, state), datetime.now(UTC)),
            payment_proof=(
                state is not None
                and state.automation_paused_at is not None
                and state.paused_by_user_id is None
                and (state.context.get("_handoff") or {}).get("reason") == PAYMENT_PROOF_REASON
            ),
            connection_active=thread.connection_id not in self.inactive_connections,
        )

    def _snapshot(self, thread: MemoryThread, state: MemoryThreadState | None) -> ThreadSnapshot:
        """The rule's facts in memory. No outbox here: every outbound reads as a person's
        reply, and there are no automatic sends — enough for the fakes' callers."""
        rows = [m for m in self.messages if m.thread_id == thread.id]
        no_sends: tuple[AutomationSend, ...] = ()
        return ThreadSnapshot(
            status=thread.status,
            channel=thread.channel,
            last_inbound_at=thread.last_inbound_at,
            messages=tuple(MessageFact(m.direction, m.posted_at, hidden=m.deleted) for m in rows),
            automation_sends=no_sends,
            handed_to_person=bool(state and state.automation_paused_at),
        )

    def list_threads(
        self,
        *,
        tenant_id: UUID,
        connection_id: UUID | None,
        status: str | None,
        limit: int,
        before: datetime | None,
        thread_id: UUID | None = None,
    ) -> list[ThreadRecord]:
        threads = [
            t
            for t in self.threads.values()
            if t.tenant_id == tenant_id
            and t.channel == CHANNEL_WHATSAPP
            and (connection_id is None or t.connection_id == connection_id)
            and (status is None or t.status == status)
            and (
                t.id == thread_id
                if thread_id is not None
                else any(m.thread_id == t.id for m in self.messages)
            )
            and (before is None or (t.last_message_at is not None and t.last_message_at < before))
        ]
        threads.sort(key=lambda t: str(t.id), reverse=True)
        threads.sort(
            key=lambda t: (t.last_message_at is not None, t.last_message_at or datetime.min),
            reverse=True,
        )
        return [self._record(t) for t in threads[:limit]]

    def get_thread(self, *, tenant_id: UUID, thread_id: UUID) -> ThreadRef | None:
        thread = self._visible(tenant_id, thread_id)
        if thread is None:
            return None
        return ThreadRef(
            id=thread.id,
            connection_id=thread.connection_id,
            wa_id=thread.wa_id,
            status=thread.status,
            last_inbound_at=thread.last_inbound_at,
            connection_active=thread.connection_id not in self.inactive_connections,
        )

    def list_messages(
        self, *, tenant_id: UUID, thread_id: UUID, before: datetime | None, limit: int
    ) -> list[MessageRecord]:
        if self._visible(tenant_id, thread_id) is None:
            return []
        rows = [
            m for m in self._thread_messages(thread_id) if before is None or m.posted_at < before
        ]
        return [
            MessageRecord(
                id=m.id,
                direction=m.direction,
                text=m.text,
                posted_at=m.posted_at,
                delivery_status=m.delivery_status,
                delivery_error_code=m.delivery_error_code,
                external_message_id=m.external_message_id,
                media_kind=m.media_kind,
                has_media=m.direction == "inbound" and m.media_id is not None,
                media_mime=m.media_mime if m.direction == "inbound" else None,
                outbound_payload=m.outbound_payload if m.direction == "outbound" else None,
                outbound_attachment=(m.outbound_attachment if m.direction == "outbound" else None),
            )
            for m in rows[-limit:]
        ]

    # --- the media-record seam (`whatsapp.media.MediaRecordRepository`) --------------

    def get_media(self, *, tenant_id: UUID, message_id: UUID) -> MediaRecord | None:
        for m in self.messages:
            if m.id != message_id or m.tenant_id != tenant_id or m.deleted:
                continue
            thread = self.threads.get(m.thread_id)
            if thread is None or thread.channel != CHANNEL_WHATSAPP:
                return None
            return MediaRecord(
                message_id=m.id,
                connection_id=thread.connection_id,
                direction=m.direction,
                media_type=m.media_kind if m.direction == "inbound" else None,
                media_id=m.media_id,
                media_mime=m.media_mime,
                media_object_key=m.media_object_key,
            )
        return None

    def set_media_object_key(self, *, tenant_id: UUID, message_id: UUID, object_key: str) -> None:
        for m in self.messages:
            if m.id == message_id and m.tenant_id == tenant_id and m.media_object_key is None:
                m.media_object_key = object_key

    def user_in_tenant(self, *, tenant_id: UUID, user_id: UUID) -> bool:
        return (tenant_id, user_id) in self.users

    def set_assignee(self, *, tenant_id: UUID, thread_id: UUID, agent_id: UUID | None) -> None:
        thread = self._visible(tenant_id, thread_id)
        if thread is not None:
            thread.assigned_agent_id = agent_id

    def set_status(self, *, tenant_id: UUID, thread_id: UUID, status: str) -> None:
        thread = self._visible(tenant_id, thread_id)
        if thread is not None:
            thread.status = status

    def pause_automation(
        self, *, tenant_id: UUID, thread_id: UUID, user_id: UUID, at: datetime
    ) -> None:
        if self._visible(tenant_id, thread_id) is None:
            return
        state = self.states.setdefault(thread_id, MemoryThreadState(tenant_id=tenant_id))
        state.automation_paused_at = at
        state.paused_by_user_id = user_id

    def resume_automation(self, *, tenant_id: UUID, thread_id: UUID) -> None:
        if self._visible(tenant_id, thread_id) is None:
            return
        state = self.states.get(thread_id)
        if state is None:
            return
        self.states[thread_id] = replace(
            state,
            automation_paused_at=None,
            paused_by_user_id=None,
            node_id=None,
            attempts=0,
            context=_without_payment_info(state.context),
        )

    def resume_automation_at(self, *, tenant_id: UUID, thread_id: UUID, cursor: MenuCursor) -> None:
        if self._visible(tenant_id, thread_id) is None:
            return
        state = self.states.get(thread_id) or MemoryThreadState(tenant_id=tenant_id)
        self.states[thread_id] = replace(
            state,
            automation_paused_at=None,
            paused_by_user_id=None,
            menu_version_id=cursor.menu_version_id,
            node_id=cursor.node_id,
            attempts=0,
            context={**_without_payment_info(state.context), **cursor.context_patch},
        )


# ======================================================================================
# Service
# ======================================================================================


def _json_object(value: Any) -> dict[str, Any] | None:
    """A jsonb column as a dict (psycopg already decodes it; a text driver may not)."""
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            return None
    return dict(value) if isinstance(value, dict) else None


def _clamp_limit(limit: int) -> int:
    return max(1, min(limit, MAX_LIMIT))


class ChatService:
    """Every method takes the caller's `tenant_id` explicitly (from the `Principal`) and
    raises `ThreadNotFound` for a thread that tenant cannot see."""

    def __init__(
        self,
        repo: ChatRepository,
        outbox: OutboxRepository,
        clock: Callable[[], datetime] = _utcnow,
    ) -> None:
        self._repo = repo
        self._outbox = outbox
        self._clock = clock

    # --- reads -----------------------------------------------------------------------

    def list_threads(
        self,
        tenant_id: UUID,
        connection_id: UUID | None = None,
        status: str | None = None,
        limit: int = DEFAULT_LIMIT,
        before: datetime | None = None,
    ) -> list[ThreadSummary]:
        if status is not None and status not in THREAD_STATUSES:
            raise ValueError(f"status must be one of {THREAD_STATUSES}")
        now = self._clock()
        records = self._repo.list_threads(
            tenant_id=tenant_id,
            connection_id=connection_id,
            status=status,
            limit=_clamp_limit(limit),
            before=before,
        )
        return [_summarize(r, now) for r in records]

    def get_thread_summary(self, tenant_id: UUID, thread_id: UUID) -> ThreadSummary:
        records = self._repo.list_threads(
            tenant_id=tenant_id,
            connection_id=None,
            status=None,
            limit=1,
            before=None,
            thread_id=thread_id,
        )
        if not records:
            raise ThreadNotFound(str(thread_id))
        return _summarize(records[0], self._clock())

    def list_messages(
        self,
        tenant_id: UUID,
        thread_id: UUID,
        before: datetime | None = None,
        limit: int = DEFAULT_LIMIT,
    ) -> Sequence[MessageRecord]:
        self._thread(tenant_id, thread_id)
        return self._repo.list_messages(
            tenant_id=tenant_id, thread_id=thread_id, before=before, limit=_clamp_limit(limit)
        )

    # --- send ------------------------------------------------------------------------

    def send(
        self,
        tenant_id: UUID,
        thread_id: UUID,
        user_id: UUID,
        body: TextSend | ImageSend | ButtonsSend,
        *,
        request_key: str | None = None,
        requeue_failed: bool = False,
    ) -> UUID:
        """Queue a person's reply (see `send_prepared`); returns the outbox id. A
        `request_key` already queued returns that row instead (one message per key),
        unless `requeue_failed` and the worker no longer retries that row."""
        require_acting_member(tenant_id)  # also in send_prepared; kept for the static guard
        return self.send_prepared(
            tenant_id,
            thread_id,
            user_id,
            lambda thread: PreparedSend(payload=build_send_payload(body, to=thread.wa_id)),
            request_key=request_key,
            requeue_failed=requeue_failed,
        )

    def was_queued(self, tenant_id: UUID, request_key: str) -> bool:
        """Whether a send with this `request_key` is already in the outbox (m-25192038:
        the chat words «Pedido listo» as «Reenviar» once it went out)."""
        return (
            self._outbox.find_by_request_key(tenant_id=tenant_id, request_key=request_key)
            is not None
        )

    def request_key_state(self, tenant_id: UUID, request_key: str) -> KeyState:
        """What became of a send with this `request_key` (m-25453522): never queued, queued
        and never going out, or queued."""
        return self._outbox.request_key_state(tenant_id=tenant_id, request_key=request_key)

    def send_prepared(
        self,
        tenant_id: UUID,
        thread_id: UUID,
        user_id: UUID,
        prepare: Callable[[ThreadRef], PreparedSend],
        *,
        request_key: str | None = None,
        requeue_failed: bool = False,
    ) -> UUID:
        """Queue a person's reply; returns the `whatsapp_outbox` id. Order matters: the
        window and then the connection are checked and the body built (all may refuse)
        before anything is written; then automation is paused, THEN the reply is queued — so
        the menu engine cannot answer over a person whose message is already in the queue.
        S5 (m-24849192): first of all, the acting login's membership, fresh — so a
        removed seat neither pauses automation nor queues anything."""
        require_acting_member(tenant_id)
        thread = self._thread(tenant_id, thread_id)
        if request_key is not None:
            # A double tap: the row already queued, before `prepare` runs again — no
            # second R2 copy, no second pause/resume. The enqueue's ON CONFLICT still
            # covers two taps racing past this read.
            if requeue_failed:
                # m-25407367: a `failed`/`dead` row is not retried by the worker; queue anew.
                self._outbox.release_unsent_request_key(
                    tenant_id=tenant_id, request_key=request_key
                )
            existing = self._outbox.find_by_request_key(
                tenant_id=tenant_id, request_key=request_key
            )
            if existing is not None:
                return existing
        now = self._clock()
        window = window_state(thread.last_inbound_at, now)
        if not is_free_form_allowed(OUTBOX_KIND_REPLY, window):
            closed_at = thread.last_inbound_at + WINDOW if thread.last_inbound_at else None
            raise WindowClosed(closed_at)
        if not thread.connection_active:
            raise AccountDisconnected
        # m-24945888: `prepare` builds the body (and, for an attachment, copies its
        # bytes to R2) only once the window is known to be open — a refused send writes
        # nothing anywhere.
        prepared = prepare(thread)
        if prepared.resume_at is not None:
            # «Tu menú» (founder decision 2026-11-04): an invitation to order through the
            # menu, so the thread goes BACK to the automation at the products step.
            self._repo.resume_automation_at(
                tenant_id=tenant_id, thread_id=thread_id, cursor=prepared.resume_at
            )
        else:
            self._repo.pause_automation(
                tenant_id=tenant_id, thread_id=thread_id, user_id=user_id, at=now
            )
        return self._outbox.enqueue(
            tenant_id=tenant_id,
            connection_id=thread.connection_id,
            thread_id=thread_id,
            kind=OUTBOX_KIND_REPLY,
            payload=prepared.payload,
            created_by_user_id=user_id,
            request_key=prepared.request_key or request_key,
            preview_text=prepared.preview_text,
            attachment=prepared.attachment,
        )

    # --- actions ---------------------------------------------------------------------

    def assign(self, tenant_id: UUID, thread_id: UUID, agent_user_id: UUID | None) -> None:
        self._thread(tenant_id, thread_id)
        if agent_user_id is not None and not self._repo.user_in_tenant(
            tenant_id=tenant_id, user_id=agent_user_id
        ):
            raise UnknownAgent(str(agent_user_id))
        self._repo.set_assignee(tenant_id=tenant_id, thread_id=thread_id, agent_id=agent_user_id)

    def close(self, tenant_id: UUID, thread_id: UUID) -> None:
        self._thread(tenant_id, thread_id)
        self._repo.set_status(tenant_id=tenant_id, thread_id=thread_id, status="closed")

    def reopen(self, tenant_id: UUID, thread_id: UUID) -> None:
        self._thread(tenant_id, thread_id)
        self._repo.set_status(tenant_id=tenant_id, thread_id=thread_id, status="open")

    def takeover(self, tenant_id: UUID, thread_id: UUID, user_id: UUID) -> None:
        self._thread(tenant_id, thread_id)
        self._repo.pause_automation(
            tenant_id=tenant_id, thread_id=thread_id, user_id=user_id, at=self._clock()
        )

    def resume(self, tenant_id: UUID, thread_id: UUID) -> None:
        self._thread(tenant_id, thread_id)
        self._repo.resume_automation(tenant_id=tenant_id, thread_id=thread_id)

    def _thread(self, tenant_id: UUID, thread_id: UUID) -> ThreadRef:
        thread = self._repo.get_thread(tenant_id=tenant_id, thread_id=thread_id)
        if thread is None:
            raise ThreadNotFound(str(thread_id))
        return thread


# ======================================================================================
# Media (module docstring, "Media (0061)") — the seam; the implementation is media.py
# ======================================================================================


@dataclass(frozen=True)
class MediaRecord:
    """What the media locator needs of one `messages` row (0061 columns)."""

    message_id: UUID
    connection_id: UUID
    direction: str
    media_type: str | None
    media_id: str | None
    media_mime: str | None
    media_object_key: str | None


class MediaMessageNotFound(LookupError):
    """No WhatsApp message with this id for this tenant (route: 404)."""


class MediaNotCaptured(LookupError):
    """The message exists but carries no downloadable media: a text, a location, an
    outbound message, or an inbound row stored before 0061 (route: 501
    `media_not_captured`)."""


class MediaExpired(Exception):
    """Meta no longer holds the media (its id lives ~30 days) and it was never copied to
    R2 (route: 410 `media_expired`)."""


class MediaUnavailable(Exception):
    """Meta or R2 failed for a reason a retry may fix (transport, 5xx, throttling) or that
    an operator must fix (an auth failure on the connection) (route: 502
    `media_unavailable`). Carries no body, no token."""


class MediaLocator(Protocol):
    """Where the bytes of an inbound media message can be fetched from: the URL the route
    redirects to (307). Raises one of the four exceptions above otherwise."""

    async def locate(self, *, tenant_id: UUID, message_id: UUID) -> str: ...


class NotCapturedMediaLocator:
    """A locator with no media plane (no R2, no Meta): everything is "not captured".
    Kept for tests and for an app booted without the media dependencies."""

    async def locate(self, *, tenant_id: UUID, message_id: UUID) -> str:
        raise MediaNotCaptured(str(message_id))


def production_chat_service() -> ChatService:
    """Postgres repositories under `tenant_session` (the `qualify_app` role)."""
    from qualify_api.whatsapp.outbox import PostgresOutboxRepository  # noqa: PLC0415

    return ChatService(PostgresChatRepository(), PostgresOutboxRepository())


__all__ = [
    "AccountDisconnected",
    "ButtonsSend",
    "ChatRepository",
    "ChatService",
    "ImageSend",
    "MediaExpired",
    "MediaLocator",
    "MediaMessageNotFound",
    "MediaNotCaptured",
    "MediaRecord",
    "MediaUnavailable",
    "MemoryChatRepository",
    "MenuCursor",
    "MessageRecord",
    "NotCapturedMediaLocator",
    "PostgresChatRepository",
    "PreparedSend",
    "ReplyButton",
    "SendBody",
    "TextSend",
    "ThreadNotFound",
    "ThreadRecord",
    "ThreadRef",
    "ThreadSummary",
    "UnknownAgent",
    "WindowClosed",
    "WindowView",
    "build_send_payload",
    "message_preview",
    "production_chat_service",
]
