"""The outbound side of WhatsApp (WA-08, QUA-208): the `whatsapp_outbox` queue and the
sender that drains it.

Backlog: `docs/backlog-modulo-whatsapp.md` §2 WA-08. Plan: `docs/plan-modulo-whatsapp-
cloud-api.md` §2.4 (pair rate limit 1 msg / 6 s, retry `4^X` s) and §5.2 (window as
policy). Schema: migration 0057 / `whatsapp/models.py`.

## Who writes the queue, who drains it

- **Producers** `enqueue` an already-built `/messages` body (one of `client.build_*_body`):
  the HTTP API for a person's reply (WA-10, `kind='reply'`), the inbound handler for what
  the menu engine answers (WA-07/WA-14, `kind='automation'`, running as
  `qualify_webhook_worker`, which holds INSERT only) and, later, campaigns (WA-18,
  `kind='campaign_send'`). Nothing sends inline: a send is a row.
- **The sender** (`OutboxSender`, this module, run by `whatsapp/worker.py` as `qualify_app`
  under `tenant_session`) claims due rows with `FOR UPDATE SKIP LOCKED`, applies the two
  policies that must hold for EVERY producer — the 24 h window (`window.py`) and the
  per-recipient pacing — sends, and records the outcome on the row AND as the outbound
  `messages` row the `statuses[]` webhook (WA-07) later updates by `wamid`.

## Outcomes, one per claimed row

- **sent** — Meta accepted (`wamid`): `status='sent'`, `wamid`, `sent_at`; plus the
  outbound `messages` row and `threads.last_message_at`.
- **deferred** — another message went to the same recipient < 6 s ago: back to
  `pending`, `next_attempt_at = last + 6 s`, **no attempt counted**.
- **failed** (terminal; a person decides, WA-11 shows it) — window closed for a
  free-form kind (`window_closed`), Meta's window codes `131047`/`131026`, any other 4xx,
  or a `campaign_send` — or a promotion sent from a chat (`template_reply` with category
  `marketing`, 0087) — whose recipient's opt-in is no longer active (`opted_out`): a STOP
  that arrives AFTER the campaign queued the row must still stop it. The opt-in is read
  at send time, through `opt_ins` (`OptInService` in production — `qualify_app` reads
  `whatsapp_opt_ins` under RLS), and migration 0060's `wa_outbox_campaign_mirror` trigger
  copies the `failed`/`opted_out` onto the campaign send in the same transaction. A
  failure to READ the opt-in is not a "no": the row is retried, never sent unchecked.
- **retry** — transport failure (ambiguous: the message MAY have gone out), HTTP
  429/5xx, Meta's throttling codes: `pending`, `attempts+1`,
  `next_attempt_at = now + 4**attempts s`.
- **dead** (terminal; needs an operator) — auth failure (401 / code 190: the connection
  is degraded first, QUA-90), or the fifth failed attempt.

The backoff is Meta's own recommendation (`4^X` seconds, cloud-api/overview): 4 s, 16 s,
64 s, 256 s, then dead after the fifth failure (`MAX_ATTEMPTS`).

## Disconnected accounts (m-25407368)

`claim` sends only for an `active` connection. A queued free-form row of any other one waits
while the 24 h window is open (it goes out if the account comes back) and is then `failed`
with `account_disconnected`. Templates have no window: they wait for the account.

## Idempotency and crashes

A row is claimed by moving it to `sending` with a lock; a worker that dies mid-send leaves
it there and the next claim reclaims it after `STALE_AFTER` **counting an attempt**, so a
crash loop cannot resend forever. A reclaimed row MAY produce a duplicate on the
recipient's phone (the send might have gone through before the crash) — the same
ambiguity the transport retry accepts; `messages` cannot duplicate (`uq_message_external_
id` on `wamid`, insert is `ON CONFLICT DO NOTHING`). Two workers at once are safe: the
claim is `SKIP LOCKED`, every settle is guarded by `status = 'sending'`.

## Attachments (0123, m-24945888)

A product / piece / photo sent from a chat is enqueued as an image body WITHOUT a media
reference plus `attachment.object_key`, an R2 copy of the bytes made when the owner
pressed «Enviar» (`whatsapp.attachments`). Right before the send the sender uploads
those bytes (`client.upload_media`) and records the returned id on the row
(`record_media_id`: `payload.image.id` + `attachment.media_id`) BEFORE posting the
message, so a retry of the row — transport failure, 5xx, a crash after the upload —
finds the id and never uploads twice. Only a crash between Meta's upload answer and that
UPDATE re-uploads (an orphan media object on Meta's side, which Meta expires after 30
days; never a second message). An upload error settles like a send error.

## Seasonal stickers and videos (m-24976894)

An attachment of kind `seasonal_media` is NOT a copy: its `object_key` is the library
file itself (`seasonal/{tenant}/{brand}/…`). On every try the sender asks the
`SeasonalGuard` first — a key outside the business, another attempt than the row's
current one (`attachment_refused`), a medium no longer approved or an archived season
(`seasonal_withdrawn`) fail the row before any upload — then reads the file through the
business-bound gate read and uploads it once, like any other attachment.

## No user text in logs

Log lines carry ids, kinds, status codes and Meta error codes — never `payload`
(backlog §1, the `CommentsReadError` / `WAChangeSummary` pattern).
"""

from __future__ import annotations

import copy
import logging
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from itertools import count
from typing import Any, Final, Literal, Protocol
from uuid import UUID, uuid4

from qualify_shared.db.session import tenant_session
from qualify_shared.social.wa_shapes import SHAPE_VERSION, is_business_user_id
from sqlalchemy import bindparam, null, select, text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert

from qualify_api.inbox.models import Message, Thread
from qualify_api.tenancy.acting import require_acting_member
from qualify_api.whatsapp.client import (
    WhatsAppApiError,
    WhatsAppClient,
    fill_template_flow_token,
)
from qualify_api.whatsapp.flow_token import FlowTokenUnavailable, sign_flow_token
from qualify_api.whatsapp.models import (
    OUTBOX_KINDS,
    TEMPLATE_REPLY_CATEGORIES,
    WhatsAppOutboxItem,
)
from qualify_api.whatsapp.window import (
    ERROR_ACCOUNT_DISCONNECTED,
    ERROR_SEND_AMBIGUOUS,
    FREE_FORM_KINDS,
    WINDOW,
    WINDOW_CLOSED_ERROR_CODES,
    is_free_form_allowed,
    window_state,
)

logger = logging.getLogger("qualify_api.whatsapp.outbox")

MAX_ATTEMPTS: Final = 5
BACKOFF_BASE_SECONDS: Final = 4
# cloud-api/overview: one message every 6 s to the same (number, user) pair (~600/h).
PACING: Final = timedelta(seconds=6)
# A `sending` row whose lock is older than this belongs to a dead worker.
STALE_AFTER: Final = timedelta(minutes=10)
# m-25407367: what `release_unsent_request_key` may free: a person's reply no longer retried.
_RELEASABLE_KIND: Final = "reply"
_UNSENT_STATUSES: Final = ("failed", "dead")
#: m-25453522: what became of a request key (`request_key_state`).
KeyState = Literal["none", "unsent", "queued"]


def _key_state(status: str | None) -> KeyState:
    if status is None:
        return "none"
    return "unsent" if status in _UNSENT_STATUSES else "queued"


DEFAULT_BATCH: Final = 50

ERROR_WINDOW_CLOSED: Final = "window_closed"
ERROR_AUTH: Final = "auth"
ERROR_TRANSPORT: Final = "transport"
ERROR_NO_RECIPIENT: Final = "no_recipient"
ERROR_STALE_EXHAUSTED: Final = "stale_lock_attempts_exhausted"
ERROR_OPTED_OUT: Final = "opted_out"
# 0123: the row needs its attachment uploaded but no attachment source was wired, or its
# bytes are gone from R2 — retried, then dead (an operator's problem, not the owner's).
ERROR_ATTACHMENT_UNAVAILABLE: Final = "attachment_unavailable"
# m-24955648: a payment card whose key is not under its business's payments folder.
ERROR_ATTACHMENT_REFUSED: Final = "attachment_refused"
ATTACHMENT_KIND_PAYMENT_METHOD: Final = "payment_method"
# m-24976894: a seasonal sticker / video the owner sent from the chat (`seasonal_send`).
#: m-25362558: a campaign row whose chat + Flow token are bound right before the send.
ATTACHMENT_KIND_FLOW_TOKEN: Final = "flow_token"
ERROR_FLOW_TOKEN_UNAVAILABLE: Final = "flow_token_unavailable"
ATTACHMENT_KIND_SEASONAL: Final = "seasonal_media"
# m-24976894: the seasonal medium is no longer approved, or its season was archived.
ERROR_SEASONAL_WITHDRAWN: Final = "seasonal_withdrawn"
# The outbox kinds whose recipient must hold an ACTIVE opt-in at send time (WA-19/20).
# Replies and automation answer a person inside their own 24 h window — no opt-in.
OPT_IN_REQUIRED_KINDS: Final = frozenset({"campaign_send"})
# m-24848535 (0087): a template sent from a chat. A follow-up (`utility`) rides on the
# person having written before; anything else — a promotion — needs the ACTIVE opt-in at
# send time too, like a campaign (founder decision 2026-10-23, epic §2b-4).
KIND_TEMPLATE_REPLY: Final = "template_reply"
CHAT_PERMISSION_CATEGORIES: Final = frozenset({"utility"})

# Meta error codes that ride an HTTP 400 but mean "try later", from the Cloud API
# error-codes reference (support/error-codes, read 2026-10-14; not yet seen live):
# 4 / 80007 (Graph app-level throttling), 130429 (rate limit hit), 131056 (pair rate
# limit hit), 131016 (service unavailable), 131000 (something went wrong, generic).
RETRYABLE_ERROR_CODES: Final = frozenset({4, 80007, 130429, 131056, 131016, 131000})

_NON_DIGITS = re.compile(r"\D")


def backoff(attempts: int) -> timedelta:
    """Delay before the next try after `attempts` failures: `4^attempts` seconds."""
    return timedelta(seconds=BACKOFF_BASE_SECONDS**attempts)


def recipient_digits(to: str) -> str:
    """`to` may be stored as `+57300…` or `57300…` (Meta accepts both); the pair limit is
    about the same phone either way."""
    return _NON_DIGITS.sub("", to)


def payload_text(payload: dict[str, Any]) -> str | None:
    """The human-readable text of a stored body, for `messages.text`: a text message's
    body, or an interactive message's body text. Media captions and templates give
    `None` — WA-11 renders those from the payload kind, not from `text`."""
    kind = payload.get("type")
    if kind == "text":
        body = payload.get("text")
        value = body.get("body") if isinstance(body, dict) else None
    elif kind == "interactive":
        interactive = payload.get("interactive")
        body = interactive.get("body") if isinstance(interactive, dict) else None
        value = body.get("text") if isinstance(body, dict) else None
    else:
        value = None
    return value if isinstance(value, str) and value else None


def _utcnow() -> datetime:
    return datetime.now(UTC)


# ======================================================================================
# Repository seam
# ======================================================================================


@dataclass(frozen=True)
class ClaimedOutboxItem:
    """What the sender needs of a claimed row — never the lock columns, never `status`."""

    id: UUID
    tenant_id: UUID
    connection_id: UUID
    thread_id: UUID | None
    kind: str
    payload: dict[str, Any]
    attempts: int
    # 0087: the category of a `template_reply`'s template; `None` for the other kinds.
    template_category: str | None = None
    # 0123: what a chat send carries (`whatsapp.attachments`); `None` for the rest.
    attachment: dict[str, Any] | None = None

    @property
    def pending_upload(self) -> tuple[str, str, str] | None:
        """`(object_key, content_type, filename)` when this row's media must be uploaded
        before it can be sent: an attachment with bytes in R2 and no media id yet in the
        body. `None` otherwise (no attachment, a text fallback, or already uploaded)."""
        attachment = self.attachment or {}
        key = attachment.get("object_key")
        media_type = self.payload.get("type")
        media = self.payload.get(media_type) if isinstance(media_type, str) else None
        if not isinstance(key, str) or not key or not isinstance(media, dict):
            return None
        if media.get("id") or media.get("link"):
            return None
        return (
            key,
            str(attachment.get("content_type") or "image/jpeg"),
            str(attachment.get("filename") or "foto.jpg"),
        )

    @property
    def recipient(self) -> str | None:
        to = self.payload.get("to")
        return to if isinstance(to, str) and to else None

    @property
    def needs_opt_in(self) -> bool:
        """Must the recipient hold an ACTIVE opt-in when this row leaves? A campaign
        always; a template reply unless it is a follow-up (fail closed: an unknown
        category is treated as a promotion)."""
        if self.kind in OPT_IN_REQUIRED_KINDS:
            return True
        if self.kind == KIND_TEMPLATE_REPLY:
            return self.template_category not in CHAT_PERMISSION_CATEGORIES
        return False


class OutboxRepository(Protocol):
    """Every method is tenant-scoped by `tenant_id` (the Postgres implementation opens
    `tenant_session(tenant_id)` per call, so RLS bounds every statement). Writes are
    guarded by the row's current status, so a late or duplicate settle is a no-op."""

    def enqueue(
        self,
        *,
        tenant_id: UUID,
        connection_id: UUID,
        thread_id: UUID | None,
        kind: str,
        payload: dict[str, Any],
        created_by_user_id: UUID | None,
        request_key: str | None = None,
        template_id: UUID | None = None,
        template_category: str | None = None,
        preview_text: str | None = None,
        attachment: dict[str, Any] | None = None,
    ) -> UUID:
        """Queue an already-built `/messages` body. `kind` must be one of
        `models.OUTBOX_KINDS`; a free-form kind (`reply`, `automation`) needs `thread_id`
        — the window is decided from that thread. Returns the new row id.

        0087: a `template_reply` also needs `request_key`, `template_id` and
        `template_category`. With a `request_key` the enqueue is idempotent: a second
        call with the same `(tenant_id, request_key)` writes nothing and returns the id
        of the row already queued, whatever its status; only
        `release_unsent_request_key` frees the key of a row no longer retried.

        0123: `attachment` records what a chat send carries (provenance, the R2 copy of
        its bytes); the sender fills its `media_id`."""
        ...

    def find_by_request_key(self, *, tenant_id: UUID, request_key: str) -> UUID | None:
        """The row already queued with this idempotency key, if any (m-24945888: a
        double tap returns it before anything is prepared again)."""
        ...

    def request_key_state(self, *, tenant_id: UUID, request_key: str) -> KeyState:
        """m-25453522: `none` (no row has this key), `unsent` (its row is `failed`/`dead`:
        the worker will not send it) or `queued` (any other status). Sending a key that has a
        row only returns that row."""
        ...

    def release_unsent_request_key(self, *, tenant_id: UUID, request_key: str) -> None:
        """m-25407367: take the key off a `failed`/`dead` `reply` row, so a retry of the
        same send queues a new one. The old row stays as history; other kinds keep
        theirs."""
        ...

    def record_media_id(self, *, tenant_id: UUID, item_id: UUID, media_id: str) -> None:
        """0123: write the uploaded media id into `payload.<type>.id` and
        `attachment.media_id` of a `sending` row, so a retry sends without uploading."""
        ...

    def claim(
        self, *, tenant_id: UUID, worker_id: str, now: datetime, limit: int
    ) -> list[ClaimedOutboxItem]: ...

    def mark_sent(self, *, tenant_id: UUID, item_id: UUID, wamid: str, now: datetime) -> None:
        """`sending → sent`, plus the outbound `messages` row (when the item has a thread)
        and the thread's `last_message_at` bump."""
        ...

    def mark_retry(
        self,
        *,
        tenant_id: UUID,
        item_id: UUID,
        attempts: int,
        error_code: str | None,
        next_attempt_at: datetime,
    ) -> None:
        """`sending → pending`, due at `next_attempt_at`, with `attempts` set as given
        (the sender decides whether the try counted)."""
        ...

    def mark_failed(
        self, *, tenant_id: UUID, item_id: UUID, error_code: str, attempts: int | None = None
    ) -> None:
        """Terminal. `attempts`, when given, records the try that produced the verdict
        (a window refusal decided locally passes `None`: nothing was tried)."""
        ...

    def mark_dead(
        self, *, tenant_id: UUID, item_id: UUID, error_code: str, attempts: int | None = None
    ) -> None: ...

    def thread_last_inbound(self, *, tenant_id: UUID, thread_id: UUID) -> datetime | None: ...

    def bind_flow_thread(
        self, *, tenant_id: UUID, item_id: UUID, connection_id: UUID, wa_id: str
    ) -> UUID:
        """m-25362558: the WhatsApp chat of `wa_id` on this connection — found, else created
        empty (no `last_inbound_at`: no window is invented) on the natural key the inbound
        webhook upserts — written onto this `sending` row so `mark_sent` records the
        message in it. Returns the chat id."""
        ...

    def last_outbound_to_recipient(
        self, *, tenant_id: UUID, connection_id: UUID, recipient: str, since: datetime
    ) -> datetime | None:
        """When this number last sent anything to `recipient` (digits compared), looking
        back no further than `since`. `None` = nothing in that span."""
        ...


def _validate_enqueue(
    kind: str,
    payload: dict[str, Any],
    thread_id: UUID | None,
    *,
    request_key: str | None = None,
    template_id: UUID | None = None,
    template_category: str | None = None,
) -> None:
    if kind not in OUTBOX_KINDS:
        raise ValueError(f"unknown outbox kind {kind!r}")
    if not isinstance(payload, dict) or not payload:
        raise ValueError("payload must be a non-empty /messages body")
    to = payload.get("to")
    if not isinstance(to, str) or not to:
        raise ValueError("payload must carry a recipient in 'to'")
    if kind in FREE_FORM_KINDS and thread_id is None:
        raise ValueError(f"a {kind!r} needs a thread: the 24 h window is decided from it")
    if request_key is not None and not request_key.strip():
        raise ValueError("request_key must not be blank")
    if kind == KIND_TEMPLATE_REPLY:
        if thread_id is None or not request_key or template_id is None:
            raise ValueError("a 'template_reply' needs a thread, a request_key and a template")
        if template_category not in TEMPLATE_REPLY_CATEGORIES:
            raise ValueError(
                f"a 'template_reply' category must be one of {TEMPLATE_REPLY_CATEGORIES}"
            )


# --------------------------------------------------------------------------------------
# Postgres
# --------------------------------------------------------------------------------------

_CLAIM_DEAD_STALE = text(
    """
    UPDATE whatsapp_outbox
       SET status = 'dead', error_code = :error, locked_at = NULL, locked_by = NULL
     WHERE status = 'sending' AND locked_at < :stale AND attempts >= :max
    """
)

# m-25407368: `CLAIM_SQL` skips the rows of an account that is not `active`, so nothing would
# ever look at their 24 h window. Once it closes (no inbound later than `:closed_at`, or no
# thread) the free-form row is failed; before that it waits for the account. Approved
# templates (`campaign_send`, `template_reply`) have no window and are never touched. A
# stale `sending` row may already have reached the customer: it is failed as ambiguous.
_CLAIM_FAIL_DISCONNECTED = text(
    """
    UPDATE whatsapp_outbox AS o
       SET status = 'failed', locked_at = NULL, locked_by = NULL,
           error_code = CASE WHEN o.status = 'sending' THEN :ambiguous ELSE :error END
     WHERE (o.status = 'pending' OR (o.status = 'sending' AND o.locked_at < :stale))
       AND o.kind IN :kinds
       AND EXISTS (
           SELECT 1 FROM social_connections AS connection
            WHERE connection.id = o.connection_id
              AND connection.tenant_id = o.tenant_id
              AND connection.status <> 'active')
       AND NOT EXISTS (
           SELECT 1 FROM threads AS thread
            WHERE thread.id = o.thread_id
              AND thread.tenant_id = o.tenant_id
              AND thread.last_inbound_at > :closed_at)
    """
).bindparams(bindparam("kinds", expanding=True))

# A reclaimed stale row counts an attempt (see the module docstring); a fresh claim does
# not — the sender counts attempts on the outcome, so pacing can defer for free.
#
# The pick is a MATERIALIZED CTE, not `WHERE id IN (SELECT … LIMIT n FOR UPDATE SKIP
# LOCKED)`. Measured on Postgres 16 (CI run 38548295477 and locally): in the `IN (…)`
# form the planner may re-run the locking subplan per outer row, and once the statement's
# own updates have turned the first picks into `sending`, the re-run picks the NEXT due
# rows — a `LIMIT 2` claim returned 3. A materialized CTE is evaluated exactly once, so
# the lock set and the update set are the same rows.
CLAIM_SQL = text(
    """
    WITH due AS MATERIALIZED (
        SELECT id FROM whatsapp_outbox
         WHERE ((status = 'pending' AND next_attempt_at <= :now)
            OR (status = 'sending' AND locked_at < :stale))
           AND EXISTS (
               SELECT 1 FROM social_connections AS connection
                WHERE connection.id = whatsapp_outbox.connection_id
                  AND connection.tenant_id = whatsapp_outbox.tenant_id
                  AND connection.status = 'active')
           -- m-25192038: one chat's messages leave in the order they were queued. A row
           -- waits while an EARLIER row of the same thread is still pending or sending
           -- (deferred by pacing, backing off after a 429, in flight): before this, a
           -- retried greeting reached the phone after the menu question queued behind it.
           AND NOT EXISTS (
               SELECT 1 FROM whatsapp_outbox AS earlier
                WHERE whatsapp_outbox.thread_id IS NOT NULL
                  AND earlier.thread_id = whatsapp_outbox.thread_id
                  AND earlier.status IN ('pending', 'sending')
                  AND (earlier.created_at, earlier.seq)
                      < (whatsapp_outbox.created_at, whatsapp_outbox.seq))
         ORDER BY created_at, seq
         LIMIT :limit
         FOR UPDATE SKIP LOCKED)
    UPDATE whatsapp_outbox AS o
       SET status = 'sending', locked_by = :worker, locked_at = :now,
           attempts = CASE WHEN o.status = 'sending' THEN o.attempts + 1 ELSE o.attempts END
      FROM due
     WHERE o.id = due.id
    RETURNING o.id, o.tenant_id, o.connection_id, o.thread_id, o.kind, o.payload, o.attempts,
              o.created_at, o.seq, o.template_category, o.attachment
    """
)

_LAST_OUTBOUND = text(
    r"""
    SELECT max(sent_at) FROM whatsapp_outbox
     WHERE connection_id = :connection_id AND status = 'sent' AND sent_at >= :since
       AND regexp_replace(payload->>'to', '\D', '', 'g') = :digits
    """
)


# 0123: the body's media object is `payload -> payload->>'type'` (an image today). Guarded
# by `sending`: a row settled meanwhile is not rewritten.
_RECORD_MEDIA_ID = text(
    """
    UPDATE whatsapp_outbox
       SET payload = jsonb_set(payload, ARRAY[payload->>'type', 'id'],
                               to_jsonb(CAST(:media_id AS text))),
           attachment = jsonb_set(COALESCE(attachment, '{}'::jsonb), '{media_id}',
                                  to_jsonb(CAST(:media_id AS text)))
     WHERE id = :item_id AND status = 'sending' AND payload ? (payload->>'type')
    """
)


# The no-op DO UPDATE makes RETURNING answer the existing chat's id too.
_ENSURE_THREAD = text(
    """
    INSERT INTO threads (id, tenant_id, connection_id, channel, external_thread_id, status)
    VALUES (:id, :tenant_id, :connection_id, 'whatsapp', :wa_id, 'open')
    ON CONFLICT (connection_id, channel, external_thread_id) DO UPDATE
       SET external_thread_id = EXCLUDED.external_thread_id
    RETURNING id
    """
)


class PostgresOutboxRepository:
    """The real queue, through `tenant_session` (the `qualify_app` role: SELECT, INSERT,
    UPDATE on `whatsapp_outbox`, `messages` and `threads` — never DELETE).

    `last_outbound_to_recipient` scans the tenant's `sent` rows for the connection in the
    last `since` span; there is no `(connection_id, sent_at)` index yet, which is fine at
    one number's volume and is the index to add (architect call) when it is not."""

    def enqueue(
        self,
        *,
        tenant_id: UUID,
        connection_id: UUID,
        thread_id: UUID | None,
        kind: str,
        payload: dict[str, Any],
        created_by_user_id: UUID | None,
        request_key: str | None = None,
        template_id: UUID | None = None,
        template_category: str | None = None,
        preview_text: str | None = None,
        attachment: dict[str, Any] | None = None,
    ) -> UUID:
        _validate_enqueue(
            kind,
            payload,
            thread_id,
            request_key=request_key,
            template_id=template_id,
            template_category=template_category,
        )
        # S5 (m-24849192): every WhatsApp send a person queues goes through here; the
        # acting login must still be a member, checked fresh (no-op for system callers:
        # the menu engine, campaign fan-out by the worker).
        require_acting_member(tenant_id)
        values: dict[str, Any] = {
            "tenant_id": tenant_id,
            "connection_id": connection_id,
            "thread_id": thread_id,
            "kind": kind,
            "payload": payload,
            "created_by_user_id": created_by_user_id,
            "request_key": request_key,
            "template_id": template_id,
            "template_category": template_category,
            "preview_text": preview_text,
            # 0123: SQL NULL, never JSON `null` — `ck_wa_outbox_attachment_object` takes
            # only NULL or an object. The column maps `none_as_null`, and `null()` here
            # keeps both the ORM and the Core insert explicit.
            "attachment": attachment if attachment is not None else null(),
        }
        with tenant_session(tenant_id) as session:
            if request_key is None:
                row = WhatsAppOutboxItem(**values)
                session.add(row)
                session.flush()
                return row.id
            new_id = session.scalar(
                pg_insert(WhatsAppOutboxItem)
                .values(**values)
                .on_conflict_do_nothing(constraint="uq_wa_outbox_request_key")
                .returning(WhatsAppOutboxItem.id)
            )
            if new_id is not None:
                return new_id
            # The same key was queued before (a double tap, a retried request): that row.
            existing = session.scalar(
                select(WhatsAppOutboxItem.id).where(WhatsAppOutboxItem.request_key == request_key)
            )
            if existing is None:  # pragma: no cover — the conflict proves the row exists
                raise LookupError("request_key conflicted but no row carries it")
            return existing

    def claim(
        self, *, tenant_id: UUID, worker_id: str, now: datetime, limit: int
    ) -> list[ClaimedOutboxItem]:
        stale = now - STALE_AFTER
        with tenant_session(tenant_id) as session:
            session.execute(
                _CLAIM_DEAD_STALE,
                {"error": ERROR_STALE_EXHAUSTED, "stale": stale, "max": MAX_ATTEMPTS},
            )
            session.execute(
                _CLAIM_FAIL_DISCONNECTED,
                {
                    "error": ERROR_ACCOUNT_DISCONNECTED,
                    "ambiguous": ERROR_SEND_AMBIGUOUS,
                    "stale": stale,
                    "kinds": sorted(FREE_FORM_KINDS),
                    "closed_at": now - WINDOW,
                },
            )
            rows = session.execute(
                CLAIM_SQL, {"worker": worker_id, "now": now, "stale": stale, "limit": limit}
            ).all()
        # UPDATE … RETURNING has no order of its own: re-sort as the CTE picked. `seq`
        # (0172) breaks the created_at tie of rows queued in one transaction (m-25049598).
        rows = sorted(rows, key=lambda r: (r.created_at, r.seq))
        return [
            ClaimedOutboxItem(
                id=r.id,
                tenant_id=r.tenant_id,
                connection_id=r.connection_id,
                thread_id=r.thread_id,
                kind=r.kind,
                payload=dict(r.payload),
                attempts=int(r.attempts),
                template_category=r.template_category,
                attachment=dict(r.attachment) if r.attachment else None,
            )
            for r in rows
        ]

    def find_by_request_key(self, *, tenant_id: UUID, request_key: str) -> UUID | None:
        with tenant_session(tenant_id) as session:
            return session.scalar(
                select(WhatsAppOutboxItem.id).where(WhatsAppOutboxItem.request_key == request_key)
            )

    def request_key_state(self, *, tenant_id: UUID, request_key: str) -> KeyState:
        with tenant_session(tenant_id) as session:
            status = session.scalar(
                select(WhatsAppOutboxItem.status).where(
                    WhatsAppOutboxItem.request_key == request_key
                )
            )
        return _key_state(status)

    def release_unsent_request_key(self, *, tenant_id: UUID, request_key: str) -> None:
        require_acting_member(tenant_id)
        with tenant_session(tenant_id) as session:
            session.execute(
                update(WhatsAppOutboxItem)
                .where(
                    WhatsAppOutboxItem.request_key == request_key,
                    WhatsAppOutboxItem.kind == _RELEASABLE_KIND,
                    WhatsAppOutboxItem.status.in_(_UNSENT_STATUSES),
                )
                .values(request_key=None)
            )

    def record_media_id(self, *, tenant_id: UUID, item_id: UUID, media_id: str) -> None:
        with tenant_session(tenant_id) as session:
            session.execute(_RECORD_MEDIA_ID, {"item_id": item_id, "media_id": media_id})

    def mark_sent(self, *, tenant_id: UUID, item_id: UUID, wamid: str, now: datetime) -> None:
        with tenant_session(tenant_id) as session:
            item = session.get(WhatsAppOutboxItem, item_id)
            if item is None or item.status != "sending":
                logger.warning("whatsapp.outbox.settle_skipped item_id=%s outcome=sent", item_id)
                return
            item.status = "sent"
            item.wamid = wamid
            item.sent_at = now
            item.error_code = None
            item.locked_by = None
            item.locked_at = None
            if item.thread_id is None:
                return
            session.execute(
                pg_insert(Message)
                .values(
                    tenant_id=tenant_id,
                    thread_id=item.thread_id,
                    connection_id=item.connection_id,
                    external_message_id=wamid,
                    direction="outbound",
                    text=item.preview_text or payload_text(item.payload),
                    posted_at=now,
                    shape_version=SHAPE_VERSION,
                    delivery_status="sent",
                )
                .on_conflict_do_nothing(constraint="uq_message_external_id")
            )
            session.execute(
                update(Thread)
                .where(Thread.id == item.thread_id)
                .where((Thread.last_message_at.is_(None)) | (Thread.last_message_at < now))
                .values(last_message_at=now)
            )

    def _settle(self, tenant_id: UUID, item_id: UUID, outcome: str, **values: Any) -> None:
        with tenant_session(tenant_id) as session:
            result = session.execute(
                update(WhatsAppOutboxItem)
                .where(WhatsAppOutboxItem.id == item_id)
                .where(WhatsAppOutboxItem.status == "sending")
                .values(locked_by=None, locked_at=None, **values)
            )
            if result.rowcount == 0:
                logger.warning(
                    "whatsapp.outbox.settle_skipped item_id=%s outcome=%s", item_id, outcome
                )

    def mark_retry(
        self,
        *,
        tenant_id: UUID,
        item_id: UUID,
        attempts: int,
        error_code: str | None,
        next_attempt_at: datetime,
    ) -> None:
        self._settle(
            tenant_id,
            item_id,
            "retry",
            status="pending",
            attempts=attempts,
            error_code=error_code,
            next_attempt_at=next_attempt_at,
        )

    def mark_failed(
        self, *, tenant_id: UUID, item_id: UUID, error_code: str, attempts: int | None = None
    ) -> None:
        extra = {} if attempts is None else {"attempts": attempts}
        self._settle(tenant_id, item_id, "failed", status="failed", error_code=error_code, **extra)

    def mark_dead(
        self, *, tenant_id: UUID, item_id: UUID, error_code: str, attempts: int | None = None
    ) -> None:
        extra = {} if attempts is None else {"attempts": attempts}
        self._settle(tenant_id, item_id, "dead", status="dead", error_code=error_code, **extra)

    def bind_flow_thread(
        self, *, tenant_id: UUID, item_id: UUID, connection_id: UUID, wa_id: str
    ) -> UUID:
        with tenant_session(tenant_id) as session:
            thread_id = session.execute(
                _ENSURE_THREAD,
                {
                    "id": uuid4(),
                    "tenant_id": tenant_id,
                    "connection_id": connection_id,
                    "wa_id": wa_id,
                },
            ).scalar_one()
            session.execute(
                update(WhatsAppOutboxItem)
                .where(WhatsAppOutboxItem.id == item_id)
                .where(WhatsAppOutboxItem.status == "sending")
                .values(thread_id=thread_id)
            )
            return thread_id

    def thread_last_inbound(self, *, tenant_id: UUID, thread_id: UUID) -> datetime | None:
        with tenant_session(tenant_id) as session:
            return session.scalar(select(Thread.last_inbound_at).where(Thread.id == thread_id))

    def last_outbound_to_recipient(
        self, *, tenant_id: UUID, connection_id: UUID, recipient: str, since: datetime
    ) -> datetime | None:
        with tenant_session(tenant_id) as session:
            return session.scalar(
                _LAST_OUTBOUND,
                {
                    "connection_id": connection_id,
                    "since": since,
                    "digits": recipient_digits(recipient),
                },
            )


# --------------------------------------------------------------------------------------
# In-memory (tests)
# --------------------------------------------------------------------------------------


@dataclass
class MemoryOutboxRow:
    id: UUID
    tenant_id: UUID
    connection_id: UUID
    thread_id: UUID | None
    kind: str
    payload: dict[str, Any]
    created_at: datetime
    next_attempt_at: datetime
    status: str = "pending"
    attempts: int = 0
    locked_by: str | None = None
    locked_at: datetime | None = None
    wamid: str | None = None
    error_code: str | None = None
    created_by_user_id: UUID | None = None
    sent_at: datetime | None = None
    request_key: str | None = None
    template_id: UUID | None = None
    template_category: str | None = None
    preview_text: str | None = None
    attachment: dict[str, Any] | None = None
    # Insertion order — the mirror of the `whatsapp_outbox.seq` identity (0172,
    # m-25049598). Rows tie on created_at both here (a frozen test clock) and in Postgres
    # (the menu engine queues a whole step in ONE transaction, so its rows share now());
    # seq keeps them in the order they were queued instead of their random ids'.
    seq: int = 0


@dataclass(frozen=True)
class MemoryOutboundMessage:
    tenant_id: UUID
    thread_id: UUID
    connection_id: UUID
    wamid: str
    text: str | None
    posted_at: datetime
    delivery_status: str


class MemoryOutboxRepository:
    """Same contract, in dictionaries. `threads` maps `thread_id -> last_inbound_at`
    (set it to open/close a window); `messages` is what `mark_sent` wrote."""

    def __init__(self, *, clock: Callable[[], datetime] = _utcnow) -> None:
        self._clock = clock
        self._seq = count()
        self.rows: dict[UUID, MemoryOutboxRow] = {}
        self.threads: dict[UUID, datetime | None] = {}
        # m-25362558: (tenant, connection, wa_id) -> chat id, what `bind_flow_thread` finds.
        self.chats: dict[tuple[UUID, UUID, str], UUID] = {}
        self.thread_last_message_at: dict[UUID, datetime] = {}
        self.messages: list[MemoryOutboundMessage] = []

    def enqueue(
        self,
        *,
        tenant_id: UUID,
        connection_id: UUID,
        thread_id: UUID | None,
        kind: str,
        payload: dict[str, Any],
        created_by_user_id: UUID | None,
        request_key: str | None = None,
        template_id: UUID | None = None,
        template_category: str | None = None,
        preview_text: str | None = None,
        attachment: dict[str, Any] | None = None,
    ) -> UUID:
        _validate_enqueue(
            kind,
            payload,
            thread_id,
            request_key=request_key,
            template_id=template_id,
            template_category=template_category,
        )
        if request_key is not None:
            for existing in self.rows.values():
                if existing.tenant_id == tenant_id and existing.request_key == request_key:
                    return existing.id
        now = self._clock()
        row = MemoryOutboxRow(
            id=uuid4(),
            tenant_id=tenant_id,
            connection_id=connection_id,
            thread_id=thread_id,
            kind=kind,
            payload=dict(payload),
            created_at=now,
            next_attempt_at=now,
            created_by_user_id=created_by_user_id,
            request_key=request_key,
            template_id=template_id,
            template_category=template_category,
            preview_text=preview_text,
            attachment=copy.deepcopy(attachment) if attachment is not None else None,
            seq=next(self._seq),
        )
        self.rows[row.id] = row
        return row.id

    def claim(
        self, *, tenant_id: UUID, worker_id: str, now: datetime, limit: int
    ) -> list[ClaimedOutboxItem]:
        stale = now - STALE_AFTER
        claimed: list[ClaimedOutboxItem] = []
        # Threads with an earlier pending/sending row, as CLAIM_SQL's NOT EXISTS sees them
        # (the statement's snapshot: rows claimed in this pass still count as pending).
        ahead: set[UUID] = set()
        for row in sorted(self.rows.values(), key=lambda r: (r.created_at, r.seq)):
            if row.tenant_id != tenant_id:
                continue
            waits = row.thread_id is not None and row.thread_id in ahead
            exhausted = (
                row.status == "sending"
                and row.locked_at is not None
                and row.locked_at < stale
                and row.attempts >= MAX_ATTEMPTS
            )  # goes dead first, as `_CLAIM_DEAD_STALE` runs before the claim
            if row.thread_id is not None and row.status in ("pending", "sending") and not exhausted:
                ahead.add(row.thread_id)
            if waits or len(claimed) >= limit:
                continue
            is_stale = (
                row.status == "sending" and row.locked_at is not None and row.locked_at < stale
            )
            if is_stale and row.attempts >= MAX_ATTEMPTS:
                row.status, row.error_code = "dead", ERROR_STALE_EXHAUSTED
                row.locked_by = row.locked_at = None
                continue
            due = row.status == "pending" and row.next_attempt_at <= now
            if not (due or is_stale):
                continue
            if is_stale:
                row.attempts += 1
            row.status, row.locked_by, row.locked_at = "sending", worker_id, now
            claimed.append(
                ClaimedOutboxItem(
                    id=row.id,
                    tenant_id=row.tenant_id,
                    connection_id=row.connection_id,
                    thread_id=row.thread_id,
                    kind=row.kind,
                    payload=copy.deepcopy(row.payload),
                    attempts=row.attempts,
                    template_category=row.template_category,
                    attachment=copy.deepcopy(row.attachment) if row.attachment else None,
                )
            )
        return claimed

    def find_by_request_key(self, *, tenant_id: UUID, request_key: str) -> UUID | None:
        for row in self.rows.values():
            if row.tenant_id == tenant_id and row.request_key == request_key:
                return row.id
        return None

    def request_key_state(self, *, tenant_id: UUID, request_key: str) -> KeyState:
        status = next(
            (
                row.status
                for row in self.rows.values()
                if row.tenant_id == tenant_id and row.request_key == request_key
            ),
            None,
        )
        return _key_state(status)

    def release_unsent_request_key(self, *, tenant_id: UUID, request_key: str) -> None:
        require_acting_member(tenant_id)
        for row in self.rows.values():
            if (
                row.tenant_id == tenant_id
                and row.request_key == request_key
                and row.kind == _RELEASABLE_KIND
                and row.status in _UNSENT_STATUSES
            ):
                row.request_key = None

    def record_media_id(self, *, tenant_id: UUID, item_id: UUID, media_id: str) -> None:
        row = self._sending(tenant_id, item_id)
        if row is None:
            return
        media_type = row.payload.get("type")
        media = row.payload.get(media_type) if isinstance(media_type, str) else None
        if not isinstance(media, dict):
            return
        media["id"] = media_id
        row.attachment = {**(row.attachment or {}), "media_id": media_id}

    def _sending(self, tenant_id: UUID, item_id: UUID) -> MemoryOutboxRow | None:
        row = self.rows.get(item_id)
        if row is None or row.tenant_id != tenant_id or row.status != "sending":
            return None
        row.locked_by = row.locked_at = None
        return row

    def mark_sent(self, *, tenant_id: UUID, item_id: UUID, wamid: str, now: datetime) -> None:
        row = self._sending(tenant_id, item_id)
        if row is None:
            return
        row.status, row.wamid, row.sent_at, row.error_code = "sent", wamid, now, None
        if row.thread_id is None:
            return
        if any(m.connection_id == row.connection_id and m.wamid == wamid for m in self.messages):
            return
        self.messages.append(
            MemoryOutboundMessage(
                tenant_id=tenant_id,
                thread_id=row.thread_id,
                connection_id=row.connection_id,
                wamid=wamid,
                text=row.preview_text or payload_text(row.payload),
                posted_at=now,
                delivery_status="sent",
            )
        )
        previous = self.thread_last_message_at.get(row.thread_id)
        if previous is None or previous < now:
            self.thread_last_message_at[row.thread_id] = now

    def mark_retry(
        self,
        *,
        tenant_id: UUID,
        item_id: UUID,
        attempts: int,
        error_code: str | None,
        next_attempt_at: datetime,
    ) -> None:
        row = self._sending(tenant_id, item_id)
        if row is not None:
            row.status, row.attempts = "pending", attempts
            row.error_code, row.next_attempt_at = error_code, next_attempt_at

    def mark_failed(
        self, *, tenant_id: UUID, item_id: UUID, error_code: str, attempts: int | None = None
    ) -> None:
        row = self._sending(tenant_id, item_id)
        if row is not None:
            row.status, row.error_code = "failed", error_code
            row.attempts = row.attempts if attempts is None else attempts

    def mark_dead(
        self, *, tenant_id: UUID, item_id: UUID, error_code: str, attempts: int | None = None
    ) -> None:
        row = self._sending(tenant_id, item_id)
        if row is not None:
            row.status, row.error_code = "dead", error_code
            row.attempts = row.attempts if attempts is None else attempts

    def thread_last_inbound(self, *, tenant_id: UUID, thread_id: UUID) -> datetime | None:
        return self.threads.get(thread_id)

    def bind_flow_thread(
        self, *, tenant_id: UUID, item_id: UUID, connection_id: UUID, wa_id: str
    ) -> UUID:
        thread_id = self.chats.setdefault((tenant_id, connection_id, wa_id), uuid4())
        self.threads.setdefault(thread_id, None)
        row = self.rows.get(item_id)
        if row is not None and row.tenant_id == tenant_id and row.status == "sending":
            row.thread_id = thread_id
        return thread_id

    def last_outbound_to_recipient(
        self, *, tenant_id: UUID, connection_id: UUID, recipient: str, since: datetime
    ) -> datetime | None:
        digits = recipient_digits(recipient)
        candidates = [
            row.sent_at
            for row in self.rows.values()
            if row.tenant_id == tenant_id
            and row.connection_id == connection_id
            and row.status == "sent"
            and row.sent_at is not None
            and row.sent_at >= since
            and recipient_digits(str(row.payload.get("to", ""))) == digits
        ]
        return max(candidates) if candidates else None


# ======================================================================================
# Sender
# ======================================================================================


class ClientFactory(Protocol):
    """Builds the client that sends from THIS connection's number. Production: the
    credential resolver (`ResolverClientFactory` below). Tests: a fake."""

    async def __call__(self, *, tenant_id: UUID, connection_id: UUID) -> WhatsAppClient: ...


class OptInChecker(Protocol):
    """`optins.OptInService.is_opted_in`'s shape. `phone` is E.164; a value that does not
    normalize answers `False` (fail closed)."""

    def is_opted_in(self, *, tenant_id: UUID, phone: str) -> bool: ...


def recipient_e164(to: str) -> str:
    """The opt-in key of an outbox `to`: campaigns store E.164 (`+57…`), but Meta also
    accepts bare digits, so a digits-only `to` is read as `+<digits>`. A BSUID stays as is:
    no opt-in matches it (m-25418365)."""
    if to.startswith("+") or is_business_user_id(to):
        return to
    return f"+{recipient_digits(to)}"


class AttachmentSource(Protocol):
    """0123: reads the R2 copy of a chat attachment — `ObjectGate.open_object`'s shape
    (tenant prefix re-checked) in production."""

    def read(self, tenant_id: UUID, object_key: str) -> bytes: ...


class SeasonalGuard(Protocol):
    """m-24976894: `seasonal_send.SeasonalSendGuard` — the send-time re-check of a queued
    seasonal medium against its library row, and its business-bound read."""

    def refusal(self, tenant_id: UUID, attachment: dict[str, Any]) -> str | None: ...

    def read(self, tenant_id: UUID, attachment: dict[str, Any]) -> bytes: ...


class ConnectionDegrader(Protocol):
    """`connections.composition.degrade_connection_on_auth_error`'s shape (QUA-90)."""

    def __call__(self, *, tenant_id: UUID, connection_id: UUID) -> object: ...


@dataclass
class SendReport:
    """One tenant's pass. Counters only — no payloads, no recipients."""

    tenant_id: UUID
    claimed: int = 0
    sent: int = 0
    deferred: int = 0
    retried: int = 0
    failed: int = 0
    dead: int = 0
    errors: list[str] = field(default_factory=list)

    @property
    def settled(self) -> int:
        return self.sent + self.deferred + self.retried + self.failed + self.dead


#: The pipeline stamp of a card the MENU queued (`handler.payment_card_outbox`): it sends
#: the method's QR straight from its payments folder. A card a PERSON sent from the chat
#: (`attachments.send_payment_method`, `wa-attach-1`) sends its chat outbound copy.
AUTOMATION_CARD_PIPELINE: Final = "wa-payment-card-1"
#: `attachments.ATTACHMENT_PIPELINE` (not imported: attachments imports this module).
CHAT_CARD_PIPELINE: Final = "wa-attach-1"


def _is_automation_card(item: ClaimedOutboxItem) -> bool:
    return (item.attachment or {}).get("pipeline") == AUTOMATION_CARD_PIPELINE


def _card_key_ok(item: ClaimedOutboxItem, key: str) -> bool:
    """What a payment card may upload, by where it came from (m-24955648):
    - the menu's card: its business's QR, under `t/{tenant}/whatsapp/payments/{brand}/`;
    - a chat-sent card: its copy under the tenant's chat outbound folder, like every chat
      attachment, and — when it names one — a `source_key` under that business's
      payments folder."""
    attachment = item.attachment or {}
    brand = str(attachment.get("brand_id") or "")
    payments = f"t/{item.tenant_id}/whatsapp/payments/{brand}/"
    if _is_automation_card(item):
        return bool(brand) and key.startswith(payments)
    if attachment.get("pipeline") != CHAT_CARD_PIPELINE:
        return False  # a card nobody we know of built: refused, never «chat by default»
    if not key.startswith(f"t/{item.tenant_id}/whatsapp/outbound/"):
        return False
    source = attachment.get("source_key")
    return not source or (bool(brand) and str(source).startswith(payments))


def _is_missing(exc: Exception) -> bool:
    from qualify_shared.objects.gate import ObjectNotFound  # noqa: PLC0415

    return isinstance(exc, ObjectNotFound | KeyError | FileNotFoundError)


def _qr_type(key: str) -> tuple[str, str]:
    return ("image/png", "qr.png") if key.lower().endswith(".png") else ("image/jpeg", "qr.jpg")


def _card_as_text(payload: dict[str, Any]) -> dict[str, Any]:
    """The card without its image: the same caption as a text message."""
    from qualify_api.whatsapp.client import build_text_body  # noqa: PLC0415

    caption = str((payload.get("image") or {}).get("caption") or "")
    return build_text_body(str(payload["to"]), caption, False)


def _error_code(exc: WhatsAppApiError) -> str:
    if exc.code is not None:
        return str(exc.code)
    if exc.status is not None:
        return f"http_{exc.status}"
    return ERROR_TRANSPORT if exc.is_transport else "unknown"


def _is_retryable(exc: WhatsAppApiError) -> bool:
    if exc.status == 429 or (exc.status is not None and exc.status >= 500):
        return True
    return exc.code in RETRYABLE_ERROR_CODES


class OutboxSender:
    """Drains one tenant's due outbox rows: claim → window → pacing → send → settle.

    `clock` is injected so the window boundary, the pacing and the backoff are testable
    to the second; `worker_id` names the lock holder (`hostname:pid` in production).
    `opt_ins` is required, not defaulted: a sender that could be built without it could
    send a campaign to someone who already said STOP."""

    def __init__(
        self,
        repository: OutboxRepository,
        client_factory: ClientFactory,
        degrade: ConnectionDegrader,
        *,
        worker_id: str,
        opt_ins: OptInChecker,
        clock: Callable[[], datetime] = _utcnow,
        connection_available: Callable[..., bool] | None = None,
        connection_version: Callable[..., int | None] | None = None,
        unavailable: Callable[..., object] | None = None,
        temporary_failure: Callable[..., object] | None = None,
        success: Callable[..., object] | None = None,
        attachments: AttachmentSource | None = None,
        payment_qr: Callable[..., str | None] | None = None,
        seasonal: SeasonalGuard | None = None,
    ) -> None:
        self._repo = repository
        self._seasonal = seasonal
        self._attachments = attachments
        # m-24955648: `(tenant_id=, method_id=, brand_id=) -> the OFFERED method's current
        # qr_media_key | None` (`payments.current_qr_key`).
        self._payment_qr = payment_qr
        self._clients = client_factory
        self._degrade = degrade
        self._worker_id = worker_id
        self._opt_ins = opt_ins
        self._clock = clock
        self._connection_available = connection_available
        self._connection_version = connection_version
        self._client_versions: dict[UUID, int | None] = {}
        self._unavailable = unavailable
        self._temporary_failure = temporary_failure
        self._success = success

    def _observe(
        self, callback: Callable[..., object] | None, item: ClaimedOutboxItem, **extra: str
    ) -> None:
        if callback is None:
            return
        try:
            callback(tenant_id=item.tenant_id, connection_id=item.connection_id, **extra)
        except Exception as exc:  # noqa: BLE001 - retain the original send outcome
            logger.warning("whatsapp.outbox.health_failed error=%s", type(exc).__name__)

    async def run_once(self, tenant_id: UUID, *, limit: int = DEFAULT_BATCH) -> SendReport:
        now = self._clock()
        items = self._repo.claim(
            tenant_id=tenant_id, worker_id=self._worker_id, now=now, limit=limit
        )
        report = SendReport(tenant_id=tenant_id, claimed=len(items))
        clients: dict[UUID, WhatsAppClient] = {}
        degraded: set[UUID] = set()
        for item in items:
            try:
                await self._process(item, clients=clients, degraded=degraded, report=report)
            except Exception as exc:  # noqa: BLE001 — one bad row must not stop the batch
                logger.exception(
                    "whatsapp.outbox.item_error item_id=%s kind=%s", item.id, item.kind
                )
                report.errors.append(f"{item.id}:{type(exc).__name__}")
                self._retry(item, type(exc).__name__, report)
        if report.claimed:
            logger.info(
                "whatsapp.outbox.batch tenant_id=%s claimed=%d sent=%d deferred=%d retried=%d "
                "failed=%d dead=%d errors=%d",
                tenant_id,
                report.claimed,
                report.sent,
                report.deferred,
                report.retried,
                report.failed,
                report.dead,
                len(report.errors),
            )
        return report

    async def _process(
        self,
        item: ClaimedOutboxItem,
        *,
        clients: dict[UUID, WhatsAppClient],
        degraded: set[UUID],
        report: SendReport,
    ) -> None:
        tenant_id = item.tenant_id
        if self._connection_available is not None and not self._connection_available(
            tenant_id=tenant_id, connection_id=item.connection_id
        ):
            self._repo.mark_retry(
                tenant_id=tenant_id,
                item_id=item.id,
                attempts=item.attempts,
                error_code="connection_unavailable",
                next_attempt_at=self._clock() + timedelta(seconds=60),
            )
            report.deferred += 1
            return
        if item.connection_id in degraded:
            # An earlier row of this batch already proved the credential dead.
            self._repo.mark_dead(tenant_id=tenant_id, item_id=item.id, error_code=ERROR_AUTH)
            report.dead += 1
            return

        now = self._clock()
        last_inbound = (
            self._repo.thread_last_inbound(tenant_id=tenant_id, thread_id=item.thread_id)
            if item.thread_id is not None
            else None
        )
        if not is_free_form_allowed(item.kind, window_state(last_inbound, now)):
            self._repo.mark_failed(
                tenant_id=tenant_id, item_id=item.id, error_code=ERROR_WINDOW_CLOSED
            )
            report.failed += 1
            return

        recipient = item.recipient
        if recipient is None:
            self._repo.mark_failed(
                tenant_id=tenant_id, item_id=item.id, error_code=ERROR_NO_RECIPIENT
            )
            report.failed += 1
            return
        if item.needs_opt_in and not self._opt_ins.is_opted_in(
            tenant_id=tenant_id, phone=recipient_e164(recipient)
        ):
            logger.info(
                "whatsapp.outbox.opted_out item_id=%s kind=%s — not sent", item.id, item.kind
            )
            self._repo.mark_failed(tenant_id=tenant_id, item_id=item.id, error_code=ERROR_OPTED_OUT)
            report.failed += 1
            return
        last_sent = self._repo.last_outbound_to_recipient(
            tenant_id=tenant_id,
            connection_id=item.connection_id,
            recipient=recipient,
            since=now - PACING,
        )
        if last_sent is not None and now - last_sent < PACING:
            self._repo.mark_retry(
                tenant_id=tenant_id,
                item_id=item.id,
                attempts=item.attempts,  # pacing is not a failure
                error_code=None,
                next_attempt_at=last_sent + PACING,
            )
            report.deferred += 1
            return

        attachment = item.attachment or {}
        seasonal = attachment.get("kind") == ATTACHMENT_KIND_SEASONAL
        if seasonal:
            # m-24976894: re-checked on EVERY try, uploaded or not — the medium must still
            # be approved, unarchived, of this business and at its current attempt.
            if self._seasonal is None:
                self._retry(item, ERROR_ATTACHMENT_UNAVAILABLE, report)
                return
            try:
                refusal = self._seasonal.refusal(tenant_id, attachment)
            except Exception as exc:  # noqa: BLE001 — a failed read is not a "yes"
                logger.warning(
                    "whatsapp.outbox.seasonal_check_failed item_id=%s error=%s",
                    item.id,
                    type(exc).__name__,
                )
                self._retry(item, ERROR_ATTACHMENT_UNAVAILABLE, report)
                return
            if refusal is not None:
                logger.info("whatsapp.outbox.seasonal_refused item_id=%s code=%s", item.id, refusal)
                self._repo.mark_failed(tenant_id=tenant_id, item_id=item.id, error_code=refusal)
                report.failed += 1
                return

        client = clients.get(item.connection_id)
        if self._connection_version is not None:
            version = self._connection_version(
                tenant_id=tenant_id, connection_id=item.connection_id
            )
            if self._client_versions.get(item.connection_id) != version:
                client = None
            self._client_versions[item.connection_id] = version
        if client is None:
            from qualify_api.connections.credential_reader import CredentialNotFound  # noqa: PLC0415

            try:
                client = await self._clients(tenant_id=tenant_id, connection_id=item.connection_id)
            except CredentialNotFound:
                if self._unavailable is not None:
                    self._observe(self._unavailable, item, cause="missing_credential")
                degraded.add(item.connection_id)
                self._repo.mark_dead(
                    tenant_id=tenant_id, item_id=item.id, error_code="missing_credential"
                )
                report.dead += 1
                return
            clients[item.connection_id] = client
        payload = item.payload
        if (item.attachment or {}).get("kind") == ATTACHMENT_KIND_FLOW_TOKEN:
            payload = self._with_flow_token(item, recipient, report)
            if payload is None:
                return
        upload = item.pending_upload
        if upload is not None and seasonal:
            assert self._seasonal is not None
            try:
                content = self._seasonal.read(tenant_id, attachment)
            except Exception as exc:  # noqa: BLE001 — R2 down: retry, then dead
                refused = getattr(exc, "outbox_error_code", None)
                if isinstance(refused, str) and refused:
                    # A file WhatsApp would refuse (size, shape): terminal, shown unsent.
                    logger.info(
                        "whatsapp.outbox.seasonal_file_refused item_id=%s code=%s",
                        item.id,
                        refused,
                    )
                    self._repo.mark_failed(tenant_id=tenant_id, item_id=item.id, error_code=refused)
                    report.failed += 1
                    return
                logger.warning(
                    "whatsapp.outbox.attachment_unreadable item_id=%s error=%s",
                    item.id,
                    type(exc).__name__,
                )
                self._retry(item, ERROR_ATTACHMENT_UNAVAILABLE, report)
                return
            _, content_type, filename = upload
        elif upload is not None:
            if self._attachments is None:
                self._retry(item, ERROR_ATTACHMENT_UNAVAILABLE, report)
                return
            object_key, content_type, filename = upload
            card = (item.attachment or {}).get("kind") == ATTACHMENT_KIND_PAYMENT_METHOD
            if card and not _card_key_ok(item, object_key):
                # m-24955648: a payment card only ever sends its business's QR.
                logger.warning("whatsapp.outbox.card_key_refused item_id=%s", item.id)
                self._repo.mark_failed(
                    tenant_id=tenant_id, item_id=item.id, error_code=ERROR_ATTACHMENT_REFUSED
                )
                report.failed += 1
                return
            content: bytes | None
            try:
                content = self._attachments.read(tenant_id, object_key)
            except Exception as exc:  # noqa: BLE001 — R2 down or the copy is gone
                logger.warning(
                    "whatsapp.outbox.attachment_unreadable item_id=%s error=%s",
                    item.id,
                    type(exc).__name__,
                )
                if not (card and _is_automation_card(item) and _is_missing(exc)):
                    self._retry(item, ERROR_ATTACHMENT_UNAVAILABLE, report)
                    return
                # The QR was replaced or removed after the card was queued: the method's
                # CURRENT QR, or the instructions alone — never a retry loop to dead.
                object_key, content = self._current_card_qr(item, object_key)
                if object_key is None:
                    payload = _card_as_text(payload)
                else:
                    content_type, filename = _qr_type(object_key)
        if upload is not None and payload.get("type") != "text":
            assert content is not None
            try:
                media_id = await client.upload_media(content, content_type, filename)
            except WhatsAppApiError as exc:
                self._settle_api_error(item, exc, degraded=degraded, report=report)
                return
            # Recorded BEFORE the send: a retry of this row finds it and skips the upload.
            self._repo.record_media_id(tenant_id=tenant_id, item_id=item.id, media_id=media_id)
            payload = copy.deepcopy(payload)
            payload[str(payload["type"])]["id"] = media_id
            logger.info("whatsapp.outbox.media_uploaded item_id=%s bytes=%d", item.id, len(content))
        try:
            wamid = await client.send_payload(payload)
        except WhatsAppApiError as exc:
            self._settle_api_error(item, exc, degraded=degraded, report=report)
            return
        self._repo.mark_sent(tenant_id=tenant_id, item_id=item.id, wamid=wamid, now=self._clock())
        report.sent += 1
        if self._success is not None:
            self._observe(self._success, item)

    def _current_card_qr(
        self, item: ClaimedOutboxItem, gone: str
    ) -> tuple[str | None, bytes | None]:
        """(key, bytes) of the card method's current QR, or (None, None) when it has none
        (or it cannot be read): the card then goes as text."""
        method_id = str((item.attachment or {}).get("method_id") or "")
        if self._payment_qr is None or not method_id or self._attachments is None:
            return None, None
        try:
            current = self._payment_qr(
                tenant_id=item.tenant_id,
                method_id=method_id,
                brand_id=str((item.attachment or {}).get("brand_id") or ""),
            )
        except Exception as exc:  # noqa: BLE001 — a lookup failure must not loop
            logger.warning("whatsapp.outbox.card_qr_lookup_failed error=%s", type(exc).__name__)
            return None, None
        if not current or current == gone or not _card_key_ok(item, current):
            return None, None
        try:
            return current, self._attachments.read(item.tenant_id, current)
        except Exception as exc:  # noqa: BLE001
            logger.warning("whatsapp.outbox.card_qr_unreadable error=%s", type(exc).__name__)
            return None, None

    def _settle_api_error(
        self,
        item: ClaimedOutboxItem,
        exc: WhatsAppApiError,
        *,
        degraded: set[UUID],
        report: SendReport,
    ) -> None:
        code = _error_code(exc)
        logger.warning(
            "whatsapp.outbox.send_failed item_id=%s kind=%s status=%s code=%s transport=%s",
            item.id,
            item.kind,
            exc.status,
            exc.code,
            exc.is_transport,
        )
        if exc.is_auth_error:
            degraded.add(item.connection_id)
            try:
                if self._unavailable is not None:
                    self._observe(self._unavailable, item, cause="auth_expired")
                else:
                    self._degrade(tenant_id=item.tenant_id, connection_id=item.connection_id)
            except Exception:  # noqa: BLE001 — the row must still settle
                logger.exception(
                    "whatsapp.outbox.degrade_failed connection_id=%s", item.connection_id
                )
            self._repo.mark_dead(
                tenant_id=item.tenant_id,
                item_id=item.id,
                error_code=ERROR_AUTH,
                attempts=item.attempts + 1,
            )
            report.dead += 1
        elif exc.code == 10 or (exc.code is not None and 200 <= exc.code < 300):
            # Graph permission family, matching inbox/InstagramDirectError. A bare
            # HTTP 403 can be policy/rate limiting and does not prove lost permission.
            if self._unavailable is not None:
                self._observe(self._unavailable, item, cause="permission_missing")
            degraded.add(item.connection_id)
            self._repo.mark_failed(
                tenant_id=item.tenant_id, item_id=item.id, error_code="permission_missing"
            )
            report.failed += 1
        elif exc.is_transport:
            self._retry(item, ERROR_TRANSPORT, report)
        elif exc.code in WINDOW_CLOSED_ERROR_CODES:
            self._repo.mark_failed(tenant_id=item.tenant_id, item_id=item.id, error_code=code)
            report.failed += 1
        elif _is_retryable(exc):
            self._retry(item, code, report)
        else:
            self._repo.mark_failed(tenant_id=item.tenant_id, item_id=item.id, error_code=code)
            report.failed += 1

    def _with_flow_token(
        self, item: ClaimedOutboxItem, recipient: str, report: SendReport
    ) -> dict[str, Any] | None:
        """m-25362558: bind the recipient's chat to the row and sign a fresh `flow_token`
        for (tenant, our Flow, that chat) — the claims the Flow reply handler checks. Done
        here, not at enqueue, so a not-yet-due campaign row never holds its chat's queue."""
        try:
            flow_id = UUID(str((item.attachment or {}).get("flow_id")))
        except ValueError:
            self._repo.mark_failed(
                tenant_id=item.tenant_id, item_id=item.id, error_code=ERROR_FLOW_TOKEN_UNAVAILABLE
            )
            report.failed += 1
            return None
        # shortcut: the chat key is the queued phone's digits, which equals Meta's wa_id for
        # CO/VE/UY; MX (52 vs 521) and AR (54 vs 549) can differ — then the reply lands in
        # another chat and records no order. Upgrade: key on the contact's inbound wa_id.
        try:
            # Probed BEFORE the chat is bound: a missing secret never leaves a retried row
            # holding its chat's queue.
            sign_flow_token(tenant_id=item.tenant_id, flow_id=flow_id, thread_id=uuid4())
        except FlowTokenUnavailable:
            self._retry(item, ERROR_FLOW_TOKEN_UNAVAILABLE, report)
            return None
        thread_id = item.thread_id or self._repo.bind_flow_thread(
            tenant_id=item.tenant_id,
            item_id=item.id,
            connection_id=item.connection_id,
            wa_id=recipient_digits(recipient),
        )
        token = sign_flow_token(tenant_id=item.tenant_id, flow_id=flow_id, thread_id=thread_id)
        return fill_template_flow_token(item.payload, token)

    def _retry(self, item: ClaimedOutboxItem, code: str, report: SendReport) -> None:
        if self._temporary_failure is not None:
            self._observe(self._temporary_failure, item)
        attempts = item.attempts + 1
        if attempts >= MAX_ATTEMPTS:
            self._repo.mark_dead(
                tenant_id=item.tenant_id, item_id=item.id, error_code=code, attempts=attempts
            )
            report.dead += 1
            return
        self._repo.mark_retry(
            tenant_id=item.tenant_id,
            item_id=item.id,
            attempts=attempts,
            error_code=code,
            next_attempt_at=self._clock() + backoff(attempts),
        )
        report.retried += 1


# ======================================================================================
# Production wiring
# ======================================================================================


def phone_number_id_for(*, tenant_id: UUID, connection_id: UUID) -> str:
    """The Meta `phone_number_id` a connection sends from: `whatsapp_phone_numbers` first
    (WA-05 writes it), else `social_connections.external_account_id` (0057: the same
    value, the key the webhook resolves by). Read through RLS — another tenant's
    connection reads as missing."""
    from qualify_api.connections.models import SocialConnection  # noqa: PLC0415
    from qualify_api.whatsapp.models import WhatsAppPhoneNumber  # noqa: PLC0415

    with tenant_session(tenant_id) as session:
        phone_number_id = session.scalar(
            select(WhatsAppPhoneNumber.phone_number_id).where(
                WhatsAppPhoneNumber.connection_id == connection_id
            )
        )
        if not phone_number_id:
            phone_number_id = session.scalar(
                select(SocialConnection.external_account_id).where(
                    (SocialConnection.id == connection_id)
                    & (SocialConnection.platform == "whatsapp")
                )
            )
    if not phone_number_id:
        raise LookupError(f"no WhatsApp phone number for connection {connection_id}")
    return phone_number_id


class ResolverClientFactory:
    """`CredentialResolver.client_for(connection_id, scheme=…)` → `HttpWhatsAppClient`
    bound to the connection's number. The token never reaches this module: the resolver
    injects it into the HTTP client it returns (R3). Built per connection, like
    `inbox.composition.production_inbox_service_for`."""

    def __init__(self, settings: Any, encryptor: Any) -> None:
        self._settings = settings
        self._encryptor = encryptor

    async def __call__(self, *, tenant_id: UUID, connection_id: UUID) -> WhatsAppClient:
        from qualify_api.connections.credential_reader import DbCredentialReader  # noqa: PLC0415
        from qualify_api.connections.resolver import InjectingCredentialResolver  # noqa: PLC0415
        from qualify_api.whatsapp.client import HttpWhatsAppClient  # noqa: PLC0415

        resolver = InjectingCredentialResolver(DbCredentialReader(tenant_id), self._encryptor)
        graph = await resolver.client_for(connection_id, scheme=self._settings.graph_auth_scheme)
        return HttpWhatsAppClient(
            graph,
            self._settings.graph_url,
            phone_number_id=phone_number_id_for(tenant_id=tenant_id, connection_id=connection_id),
        )


def production_outbox_sender(*, worker_id: str) -> OutboxSender:
    """The real sender: Postgres queue, resolver-built clients, QUA-90's degrader.
    Imports resolved here so importing this module needs no Meta settings."""
    from qualify_api.config import MetaOAuthSettings  # noqa: PLC0415
    from qualify_api.connections.composition import (  # noqa: PLC0415
        degrade_connection_on_auth_error,
    )
    from qualify_api.connections.crypto import DevEncryptor  # noqa: PLC0415
    from qualify_api.connections.runtime_health import (  # noqa: PLC0415
        get_connection_runtime_state,
        mark_connection_unavailable,
        record_connection_success,
        record_connection_temporary_failure,
    )
    from qualify_api.whatsapp.attachments import R2AttachmentSource  # noqa: PLC0415
    from qualify_api.whatsapp.optins import (  # noqa: PLC0415
        OptInService,
        PostgresOptInRepository,
    )
    from qualify_api.whatsapp.payments import current_qr_key  # noqa: PLC0415
    from qualify_api.whatsapp.seasonal_send import (  # noqa: PLC0415
        production_seasonal_send_guard,
    )

    versions: dict[tuple[UUID, UUID], int] = {}

    def available(*, tenant_id: UUID, connection_id: UUID) -> bool:
        state = get_connection_runtime_state(tenant_id=tenant_id, connection_id=connection_id)
        if state is not None:
            versions[(tenant_id, connection_id)] = state.credential_version
        return state is not None and state.can_poll

    def unavailable(*, tenant_id: UUID, connection_id: UUID, cause: str) -> bool:
        return mark_connection_unavailable(
            tenant_id=tenant_id,
            connection_id=connection_id,
            cause=cause,
            expected_credential_version=versions.get((tenant_id, connection_id)),
        )

    def connection_version(*, tenant_id: UUID, connection_id: UUID) -> int | None:
        return versions.get((tenant_id, connection_id))

    def temporary_failure(*, tenant_id: UUID, connection_id: UUID) -> int:
        return record_connection_temporary_failure(
            tenant_id=tenant_id,
            connection_id=connection_id,
            expected_credential_version=versions.get((tenant_id, connection_id)),
        )

    def success(*, tenant_id: UUID, connection_id: UUID) -> None:
        record_connection_success(
            tenant_id=tenant_id,
            connection_id=connection_id,
            expected_credential_version=versions.get((tenant_id, connection_id)),
        )

    return OutboxSender(
        PostgresOutboxRepository(),
        ResolverClientFactory(MetaOAuthSettings.from_env(), DevEncryptor()),
        degrade_connection_on_auth_error,
        worker_id=worker_id,
        opt_ins=OptInService(PostgresOptInRepository()),
        connection_available=available,
        connection_version=connection_version,
        unavailable=unavailable,
        temporary_failure=temporary_failure,
        success=success,
        # 0123 (m-24945888): the R2 copy of a chat attachment, uploaded at send time.
        attachments=R2AttachmentSource(),
        payment_qr=current_qr_key,
        # m-24976894: seasonal stickers / videos, re-checked and read in place.
        seasonal=production_seasonal_send_guard(),
    )
