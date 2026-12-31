"""The inbound handler's writes (WA-07) — `qualify_webhook_worker` only.

Everything here runs in the intake PROCESSOR, through `webhook_worker_session()`. That
door is tenant-blind (BYPASSRLS), so what bounds it is the GRANT set migration 0057 gave
the role, and this module uses exactly that set and nothing more:

| table | used as |
|---|---|
| `threads` | SELECT/INSERT/UPDATE — `resolve_identity`, `upsert_thread` |
| `messages` | SELECT/INSERT/UPDATE — `insert_inbound_message` (+ 0061 media), `apply_status` |
| `whatsapp_thread_state` | SELECT/INSERT/UPDATE — `get_thread_state`, `save_thread_state` |
| `whatsapp_outbox` | INSERT — `enqueue_outbox` (id minted in Python, no `RETURNING`) |
| `whatsapp_outbox` | SELECT on six columns (0220) — `enqueue_closed_notice` |

Every row written carries the `tenant_id` the resolver derived from `phone_number_id`
(`whatsapp/resolve.py`); the composite FKs of 0004/0057 make a row whose tenant disagrees
with its connection or thread unbuildable, which is the only tenant check a BYPASSRLS
role gets.

**Idempotency** rests on two natural keys, both enforced at INSERT time:

- `uq_thread_natural_key (connection_id, channel, external_thread_id)` — one thread per
  `(number, wa_id)`; a replay only moves `last_inbound_at`/`last_message_at` forward
  (`GREATEST`) and reopens a closed thread. A customer Meta sends without a number
  (BSUID) is mapped to one identity by `resolve_identity` before the upsert.
- `uq_message_external_id (connection_id, external_message_id)` — one row per `wamid`;
  `insert_inbound_message` returns `False` on the duplicate so the handler can skip the
  menu step for a message it already answered.

`apply_status` is monotonic: `sent < delivered < read`, with `failed` terminal, so the
`delivered` and `read` receipts Meta may deliver in either order never regress the row.
A status for a `wamid` this connection has no row for (the outbound row is WA-08's to
create) updates nothing and returns `False`.

`save_thread_state` never un-pauses: `automation_paused_at` is `COALESCE(stored, new)`,
so a person who took the thread over between the handler's read and its write keeps it.
`paused_by_user_id` is never written here — it is the UI's column (WA-10).

**One transaction per inbound message (m-25017846).** Each method is its own
transaction when called on the repository itself; `transaction()` yields a repository
bound to ONE session, so everything called on it commits together or not at all. The
handler runs a whole message through it — thread upsert, `lock_thread`, message insert,
state read, payment review, state save, outbox rows — so a crash anywhere leaves
nothing, and the retry is a first delivery: the duplicate-insert short-circuit only
ever sees a message whose state and reply rows committed with it. `lock_thread` takes
the thread row's `FOR NO KEY UPDATE` lock: one conversation at a time, never another.
Every `transaction()` starts with `SET LOCAL lock_timeout` (`LOCK_TIMEOUT_MS`), so a
waiter fails into the webhook's retry instead of waiting forever.

`MemoryWhatsAppInboxRepository` mirrors every rule above for offline tests.
"""

from __future__ import annotations

import copy
import json
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, contextmanager, nullcontext
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from typing import Any, Protocol
from uuid import UUID, uuid4

from qualify_shared.db.webhook import webhook_worker_session
from sqlalchemy import text
from sqlalchemy.orm import Session

from qualify_api.whatsapp.flow_trial import FlowTestRef
from qualify_api.whatsapp.models import DELIVERY_STATUSES, OUTBOX_KINDS

CHANNEL_WHATSAPP = "whatsapp"
DIRECTION_INBOUND = "inbound"
THREAD_OPEN = "open"
#: m-25362558: a WhatsApp chat the screens list — one with at least one message. A chat
#: created for a Flow-button campaign send that has not gone out yet has none. Over `t`.
HAS_MESSAGE_SQL = "EXISTS (SELECT 1 FROM messages hm WHERE hm.thread_id = t.id)"
OUTBOX_KIND_AUTOMATION = "automation"

# `sent < delivered < read`; `failed` is terminal. Equal rank re-applies (harmless).
_STATUS_RANK: dict[str, int] = {"sent": 1, "delivered": 2, "read": 3, "failed": 4}

SessionFactory = Callable[[], AbstractContextManager[Session]]


@dataclass(frozen=True)
class ThreadUpsert:
    thread_id: UUID
    created: bool  # True = this call inserted the thread (the first message ever)


@dataclass(frozen=True)
class StoredThreadState:
    """One `whatsapp_thread_state` row as the worker sees it. `context` is the engine's
    JSON-serializable context (plus the handler's reserved keys — see `handler.py`);
    `paused_at` non-`None` means automation is off for this thread, whoever paused it."""

    menu_version_id: UUID | None = None
    node_id: str | None = None
    context: dict[str, Any] = field(default_factory=dict)
    paused_at: datetime | None = None
    # 0058: the engine's consecutive-unknown-input counter, its own column.
    attempts: int = 0
    #: When the row was last saved (read only; every save sets it). Dates a cart stored
    #: before the engine stamped its own activity (`engine.expire_stale_order`).
    updated_at: datetime | None = field(default=None, compare=False)


class WhatsAppInboxRepository(Protocol):
    def transaction(self) -> AbstractContextManager[WhatsAppInboxRepository]:
        """A repository whose every call runs in ONE transaction, committed when the
        block exits cleanly and rolled back when it raises (m-25017846)."""
        ...

    def lock_thread(self, thread_id: UUID) -> None:
        """Hold this conversation until the transaction ends: a second message of the
        same thread, handled by another worker, waits here (m-25017846). Only
        meaningful inside `transaction()`."""
        ...

    def link_user_id(self, *, connection_id: UUID, phone: str, user_id: str) -> None:
        """m-25418365: a delivery receipt carried both ids: note the BSUID on the chat of
        `phone`, if there is one. Never creates a chat."""
        ...

    def resolve_identity(self, *, connection_id: UUID, sender: str, user_id: str | None) -> str:
        """m-25418365: the `external_thread_id` of the chat this sender writes to.
        `sender` is a phone or, when Meta omitted it, the BSUID `user_id`. With a
        `user_id`, concurrent messages of that customer are serialized until the
        transaction ends; call it inside `transaction()`, before `upsert_thread`.

        - a phone: a chat known only by the BSUID takes the phone, unless the phone
          already has its own chat (that one wins);
        - only a BSUID: the chat that remembers it (one with a phone first), else the
          BSUID itself."""
        ...

    def upsert_thread(
        self,
        *,
        tenant_id: UUID,
        connection_id: UUID,
        wa_id: str,
        inbound_at: datetime,
        user_id: str | None = None,
    ) -> ThreadUpsert: ...

    def is_first_inbound(self, *, thread_id: UUID, external_message_id: str) -> bool:
        """m-25362558: no inbound message in this chat but this one. Call it UNDER
        `lock_thread`, after the insert: a concurrent first message of the same chat
        waits on the lock and then sees this one, so only one of them is «first» — also
        in a chat created empty for a Flow-button campaign send (`created` is False there).
        """
        ...

    def insert_inbound_message(
        self,
        *,
        tenant_id: UUID,
        thread_id: UUID,
        connection_id: UUID,
        external_message_id: str,
        author_external_id: str,
        author_username: str | None,
        text: str | None,
        posted_at: datetime | None,
        shape_version: str,
        media_type: str | None = None,
        media_id: str | None = None,
        media_mime: str | None = None,
    ) -> bool: ...

    def apply_status(
        self,
        *,
        connection_id: UUID,
        external_message_id: str,
        status: str,
        error_code: str | None,
    ) -> bool: ...

    def get_thread_state(self, thread_id: UUID) -> StoredThreadState | None: ...

    def save_thread_state(
        self,
        *,
        thread_id: UUID,
        tenant_id: UUID,
        state: StoredThreadState,
        preserve_payment: bool = False,
        archive_payment: bool = False,
    ) -> None:
        """Upsert the row. With `preserve_payment` the payment record `_payment` is taken
        from the row AS STORED, in the same statement — never from `state.context` — so a
        review or a «received» written meanwhile is never undone (m-24955648).

        With `archive_payment` (m-25018684: this save wrote a new current order) the
        current `_payment` is exactly `state.context`'s (a new record, or none). When the
        save also archived the stored current order — `state.context["_orders_previous"]
        [0]` is the row's `_order` AS STORED, same `source_message_id` — the payment as
        STORED, in the same statement, becomes that entry's `payment` if it belonged to
        that order (`order_message_id` == its `source_message_id`), else `null`. The
        two flags are exclusive."""
        ...

    def enqueue_outbox(
        self,
        *,
        tenant_id: UUID,
        connection_id: UUID,
        thread_id: UUID | None,
        kind: str,
        payload: dict[str, Any],
        attachment: dict[str, Any] | None = None,
    ) -> UUID: ...

    def enqueue_closed_notice(
        self,
        *,
        tenant_id: UUID,
        connection_id: UUID,
        thread_id: UUID,
        payload: dict[str, Any],
        closed_since: datetime,
    ) -> bool:
        """m-25460500: queue the closed notice (an `automation` row marked with
        `closed_since`) unless this chat already had one, or a person of the team wrote in
        it, in the closed period that began then. False = nothing queued. A failure
        leaves the surrounding transaction usable."""
        ...

    def mark_payment_review(
        self, *, tenant_id: UUID, thread_id: UUID, message_id: str, at: datetime
    ) -> bool:
        """m-24955648: «Esperando el pago» → «Pago por revisar» on the customer's first
        message after the payment card — guarded on the stored status, so a replay, a
        second message or a payment already confirmed changes nothing. True if moved."""
        ...

    def record_tap_payment(
        self,
        *,
        tenant_id: UUID,
        thread_id: UUID,
        order_message_id: str,
        record: dict[str, Any],
        handoff: dict[str, Any],
        at: datetime,
    ) -> bool:
        """m-25389303: write `_payment` and consume `_payment_pending`, in ONE guarded
        statement: only while the question and the current order are still
        `order_message_id`'s and no payment record exists for it (a person's, written
        meanwhile, wins). A chat that is not paused is paused at `at` with `handoff` as
        `_handoff`; a paused one keeps both. True if written."""
        ...

    def touch_order_activity(self, *, tenant_id: UUID, thread_id: UUID, at: datetime) -> bool:
        """m-25192036: stamp the working cart's `order_touched_at` while a person has the
        chat (the engine does not step then), so the customer who keeps writing does not
        lose the cart on resume. Only that key; no cart, no change. True if stamped."""
        ...

    def claim_flow_test(
        self,
        *,
        tenant_id: UUID,
        phone_number_row_id: UUID,
        code: str,
        thread_id: UUID,
        at: datetime,
    ) -> FlowTestRef | None:
        """m-25379649: spend the number's «Probar en mi teléfono» code and bind the test to
        this chat. `None` (nothing changes) when the code is not this number's, was already
        spent or expired, or its Flow can no longer be sent."""
        ...


def _check_status(status: str) -> None:
    if status not in DELIVERY_STATUSES:
        raise ValueError(f"delivery status {status!r} is not one of {DELIVERY_STATUSES}")


def _check_payment_flags(preserve_payment: bool, archive_payment: bool) -> None:
    if preserve_payment and archive_payment:
        raise ValueError("preserve_payment and archive_payment are exclusive")


def _check_kind(kind: str) -> None:
    if kind not in OUTBOX_KINDS:
        raise ValueError(f"outbox kind {kind!r} is not one of {OUTBOX_KINDS}")


# --- Postgres --------------------------------------------------------------------------

# `xmax = 0` is true only for a row this statement inserted — the standard way to tell an
# INSERT from the DO UPDATE branch without a second round trip.
_UPSERT_THREAD = text(
    """
    INSERT INTO threads (id, tenant_id, connection_id, channel, external_thread_id, status,
                         last_message_at, last_inbound_at, counterpart_user_id)
    VALUES (:id, :tenant_id, :connection_id, :channel, :wa_id, :open, :at, :at, :user_id)
    ON CONFLICT (connection_id, channel, external_thread_id) DO UPDATE
       SET status = :open,
           counterpart_user_id = COALESCE(EXCLUDED.counterpart_user_id,
                                          threads.counterpart_user_id),
           last_inbound_at = GREATEST(threads.last_inbound_at, EXCLUDED.last_inbound_at),
           last_message_at = GREATEST(threads.last_message_at, EXCLUDED.last_message_at)
    RETURNING id, (xmax = 0) AS created
    """
)

# m-25418365: identity of a customer Meta may send with or without a number.
_LOCK_USER = text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))")

_LINK_USER = text(
    "UPDATE threads SET counterpart_user_id = :user_id "
    "WHERE connection_id = :connection_id AND channel = :channel "
    "AND external_thread_id = :phone AND counterpart_user_id IS DISTINCT FROM :user_id"
)

# shortcut: a customer who already has both a phone chat and a BSUID chat keeps the two
# (no merge); merge them if owners report the duplicate.
_RENAME_TO_PHONE = text(
    """
    UPDATE threads SET external_thread_id = :phone
     WHERE connection_id = :connection_id AND channel = :channel
       AND external_thread_id = :user_id
       AND NOT EXISTS (
           SELECT 1 FROM threads
            WHERE connection_id = :connection_id AND channel = :channel
              AND external_thread_id = :phone)
    """
)

_THREAD_OF_USER = text(
    r"""
    SELECT external_thread_id FROM threads
     WHERE connection_id = :connection_id AND channel = :channel
       AND counterpart_user_id = :user_id
     ORDER BY (external_thread_id ~ '^\d+$') DESC, last_inbound_at DESC NULLS LAST
     LIMIT 1
    """
)

_INSERT_MESSAGE = text(
    """
    INSERT INTO messages (id, tenant_id, thread_id, connection_id, external_message_id,
                          direction, author_external_id, author_username, text, posted_at,
                          shape_version, media_type, media_id, media_mime)
    VALUES (:id, :tenant_id, :thread_id, :connection_id, :external_message_id, :direction,
            :author_external_id, :author_username, :text, :posted_at, :shape_version,
            :media_type, :media_id, :media_mime)
    ON CONFLICT (connection_id, external_message_id) DO NOTHING
    """
)

_APPLY_STATUS = text(
    """
    UPDATE messages
       SET delivery_status = :status,
           delivery_error_code = COALESCE(:error_code, delivery_error_code)
     WHERE connection_id = :connection_id
       AND external_message_id = :external_message_id
       AND (delivery_status IS NULL
            OR CASE delivery_status
                   WHEN 'sent' THEN 1 WHEN 'delivered' THEN 2
                   WHEN 'read' THEN 3 WHEN 'failed' THEN 4
               END <= :rank)
    """
)

_GET_STATE = text(
    """
    SELECT menu_version_id, node_id, context, attempts, automation_paused_at, updated_at
      FROM whatsapp_thread_state
     WHERE thread_id = :thread_id
    """
)

_SAVE_STATE = text(
    """
    INSERT INTO whatsapp_thread_state (thread_id, tenant_id, menu_version_id, node_id,
                                       context, attempts, automation_paused_at, updated_at)
    VALUES (:thread_id, :tenant_id, :menu_version_id, :node_id, CAST(:context AS jsonb),
            :attempts, :paused_at, now())
    ON CONFLICT (thread_id) DO UPDATE
       SET menu_version_id = EXCLUDED.menu_version_id,
           node_id = EXCLUDED.node_id,
           context = CASE
               WHEN CAST(:archive_payment AS boolean) THEN
                   CASE
                       -- this save did not archive the stored order: nothing to snapshot
                       WHEN jsonb_typeof(EXCLUDED.context->'_orders_previous'->0)
                            IS DISTINCT FROM 'object'
                         OR (EXCLUDED.context->'_orders_previous'->0->'order'
                                ->>'source_message_id')
                            IS DISTINCT FROM
                            (whatsapp_thread_state.context->'_order'->>'source_message_id')
                         OR whatsapp_thread_state.context->'_order'->>'source_message_id'
                            IS NULL
                       THEN EXCLUDED.context
                       WHEN jsonb_typeof(whatsapp_thread_state.context->'_payment') = 'object'
                        AND whatsapp_thread_state.context->'_payment'->>'order_message_id'
                            = whatsapp_thread_state.context->'_order'->>'source_message_id'
                       THEN jsonb_set(EXCLUDED.context, '{_orders_previous,0,payment}',
                                      whatsapp_thread_state.context->'_payment')
                       ELSE jsonb_set(EXCLUDED.context, '{_orders_previous,0,payment}',
                                      'null'::jsonb)
                   END
               WHEN NOT CAST(:preserve_payment AS boolean) THEN EXCLUDED.context
               WHEN whatsapp_thread_state.context ? '_payment' THEN
                   (EXCLUDED.context - '_payment')
                   || jsonb_build_object('_payment', whatsapp_thread_state.context->'_payment')
               ELSE EXCLUDED.context - '_payment'
           END,
           attempts = EXCLUDED.attempts,
           automation_paused_at = COALESCE(whatsapp_thread_state.automation_paused_at,
                                           EXCLUDED.automation_paused_at),
           updated_at = now()
    """
)

#: m-25017846: how long a message's transaction waits for any lock (the conversation's,
#: a state row) before it fails into the webhook's retry (`SET LOCAL lock_timeout`).
LOCK_TIMEOUT_MS = 5_000

# m-25017846: the conversation's own row is the lock — one row per (number, wa_id), so it
# can never block or reveal another conversation, let alone another tenant's. `NO KEY`
# so the FK checks of other writers (`messages`, `whatsapp_outbox` rows of this thread)
# are not blocked; two handlers of the same thread still exclude each other.
_FIRST_INBOUND = text(
    """
    SELECT NOT EXISTS (
        SELECT 1 FROM messages
         WHERE thread_id = :thread_id AND direction = 'inbound'
           AND external_message_id <> :wamid)
    """
)

_LOCK_THREAD = text(
    """
    SELECT id FROM threads WHERE id = :thread_id FOR NO KEY UPDATE
    """
)

_ENQUEUE_OUTBOX = text(
    """
    INSERT INTO whatsapp_outbox (id, tenant_id, connection_id, thread_id, kind, payload,
                                 attachment)
    VALUES (:id, :tenant_id, :connection_id, :thread_id, :kind, CAST(:payload AS jsonb),
            CAST(:attachment AS jsonb))
    """
)

# m-25460500: hours edited mid-period do not send a second notice: a closing moved earlier is
# caught by `closed_since >=`, one moved later by the notice's own `created_at`. A
# person's message is an outbound one no automatic row sent (typed in Qualify, or on the
# phone), or a reply still queued. Concurrency: the handler holds the conversation's lock,
# and `uq_wa_outbox_closed_notice` is behind it.
_ENQUEUE_CLOSED_NOTICE = text(
    """
    INSERT INTO whatsapp_outbox (id, tenant_id, connection_id, thread_id, kind, payload,
                                 closed_since)
    SELECT :id, :tenant_id, :connection_id, :thread_id, 'automation',
           CAST(:payload AS jsonb), :closed_since
     WHERE NOT EXISTS (
               SELECT 1 FROM whatsapp_outbox AS notice
                WHERE notice.thread_id = :thread_id AND notice.closed_since IS NOT NULL
                  AND (notice.closed_since >= :closed_since
                       OR notice.created_at >= :closed_since))
       AND NOT EXISTS (
               SELECT 1 FROM messages AS m
                WHERE m.thread_id = :thread_id AND m.direction = 'outbound'
                  AND COALESCE(m.posted_at, m.ingested_at) >= :closed_since
                  AND NOT EXISTS (
                      SELECT 1 FROM whatsapp_outbox AS sent
                       WHERE sent.thread_id = m.thread_id
                         AND sent.wamid = m.external_message_id
                         AND sent.kind IN ('automation', 'campaign_send')))
       AND NOT EXISTS (
               SELECT 1 FROM whatsapp_outbox AS queued
                WHERE queued.thread_id = :thread_id
                  AND queued.kind IN ('reply', 'template_reply')
                  AND queued.status IN ('pending', 'sending')
                  AND queued.created_at >= :closed_since)
    ON CONFLICT DO NOTHING
    """
)

# m-24955648: the payment record (`_payment`, see `whatsapp.payment_status`) moves from
# «awaiting» to «review» only from «awaiting»; the rest of `context` is untouched.
_MARK_PAYMENT_REVIEW = text(
    """
    UPDATE whatsapp_thread_state
       SET context = jsonb_set(
               context, '{_payment}',
               (context->'_payment') || jsonb_build_object(
                   'status', 'review',
                   'review_message_id', CAST(:message_id AS text),
                   'review_at', CAST(:at AS text))),
           updated_at = now()
     WHERE thread_id = :thread_id AND tenant_id = :tenant_id
       AND context->'_payment'->>'status' = 'awaiting'
    """
)

# m-25389303: the WHERE is re-checked on the row's newest version if a person's write
# commits first (READ COMMITTED), so their record is never overwritten.
_RECORD_TAP_PAYMENT = text(
    """
    UPDATE whatsapp_thread_state
       SET context = jsonb_set(
               context - '_payment_pending', '{_payment}', CAST(:record AS jsonb))
               || CASE WHEN automation_paused_at IS NULL
                       THEN jsonb_build_object('_handoff', CAST(:handoff AS jsonb))
                       ELSE CAST('{}' AS jsonb) END,
           node_id = CASE WHEN automation_paused_at IS NULL THEN NULL ELSE node_id END,
           automation_paused_at = COALESCE(automation_paused_at, :at),
           updated_at = now()
     WHERE thread_id = :thread_id AND tenant_id = :tenant_id
       AND context->'_payment_pending'->>'source_message_id' = :order_message_id
       AND context->'_order'->>'source_message_id' = :order_message_id
       AND context->'_payment'->>'order_message_id'
           IS DISTINCT FROM CAST(:order_message_id AS text)
    """
)

# m-25192036: only the cart's activity stamp, and only when there is a working cart.
_TOUCH_ORDER_ACTIVITY = text(
    """
    UPDATE whatsapp_thread_state
       SET context = jsonb_set(context, '{order_touched_at}', to_jsonb(CAST(:at AS text)))
     WHERE thread_id = :thread_id AND tenant_id = :tenant_id
       AND (jsonb_typeof(context->'order') = 'array'
            AND jsonb_array_length(context->'order') > 0
            OR context->'order_confirmed' = 'true'::jsonb)
    """
)


# m-25379649: one statement, so two deliveries cannot both spend the code.
_CLAIM_FLOW_TEST = text(
    """
    UPDATE whatsapp_flow_tests AS t
       SET used_at = :at, thread_id = :thread_id
      FROM whatsapp_flows AS f
     WHERE t.phone_number_row_id = :phone_number_row_id AND t.tenant_id = :tenant_id
       AND t.code = :code AND t.used_at IS NULL AND t.expires_at > :at
       AND f.id = t.flow_id AND f.tenant_id = t.tenant_id
       AND f.status IN ('DRAFT', 'PUBLISHED', 'THROTTLED')
    RETURNING f.id, f.meta_flow_id, f.status, f.endpoint_mode
    """
)


class PostgresWhatsAppInboxRepository:
    """The real thing. `session_factory` defaults to the `qualify_webhook_worker` door;
    tests may pass it explicitly."""

    def __init__(
        self,
        session_factory: SessionFactory = webhook_worker_session,
        *,
        lock_timeout_ms: int = LOCK_TIMEOUT_MS,
    ) -> None:
        self._session = session_factory
        self._lock_timeout_ms = int(lock_timeout_ms)

    @contextmanager
    def transaction(self) -> Iterator[PostgresWhatsAppInboxRepository]:
        with self._session() as session:
            # A waiter on a held conversation fails (LockNotAvailable) into the
            # webhook's normal retry instead of blocking the worker forever. `SET LOCAL`
            # takes no bind parameter: the value is an int built here.
            session.execute(text(f"SET LOCAL lock_timeout = {self._lock_timeout_ms}"))
            # The same repository on this one open session: its calls neither commit
            # nor close it; the door commits (or rolls back) when the block ends.
            yield PostgresWhatsAppInboxRepository(
                lambda: nullcontext(session), lock_timeout_ms=self._lock_timeout_ms
            )

    def lock_thread(self, thread_id: UUID) -> None:
        with self._session() as session:
            session.execute(_LOCK_THREAD, {"thread_id": thread_id}).one()

    def link_user_id(self, *, connection_id: UUID, phone: str, user_id: str) -> None:
        with self._session() as session:
            session.execute(
                _LINK_USER,
                {
                    "connection_id": connection_id,
                    "channel": CHANNEL_WHATSAPP,
                    "phone": phone,
                    "user_id": user_id,
                },
            )

    def resolve_identity(self, *, connection_id: UUID, sender: str, user_id: str | None) -> str:
        if not user_id:
            return sender
        params = {"connection_id": connection_id, "channel": CHANNEL_WHATSAPP, "user_id": user_id}
        with self._session() as session:
            session.execute(_LOCK_USER, {"key": f"wa-user:{connection_id}:{user_id}"})
            if sender != user_id:
                session.execute(_RENAME_TO_PHONE, {**params, "phone": sender})
                return sender
            return session.execute(_THREAD_OF_USER, params).scalar() or sender

    def upsert_thread(
        self,
        *,
        tenant_id: UUID,
        connection_id: UUID,
        wa_id: str,
        inbound_at: datetime,
        user_id: str | None = None,
    ) -> ThreadUpsert:
        with self._session() as session:
            row = session.execute(
                _UPSERT_THREAD,
                {
                    "id": uuid4(),
                    "tenant_id": tenant_id,
                    "connection_id": connection_id,
                    "channel": CHANNEL_WHATSAPP,
                    "wa_id": wa_id,
                    "open": THREAD_OPEN,
                    "at": inbound_at,
                    "user_id": user_id,
                },
            ).one()
        return ThreadUpsert(thread_id=row.id, created=bool(row.created))

    def is_first_inbound(self, *, thread_id: UUID, external_message_id: str) -> bool:
        with self._session() as session:
            return bool(
                session.execute(
                    _FIRST_INBOUND, {"thread_id": thread_id, "wamid": external_message_id}
                ).scalar_one()
            )

    def insert_inbound_message(
        self,
        *,
        tenant_id: UUID,
        thread_id: UUID,
        connection_id: UUID,
        external_message_id: str,
        author_external_id: str,
        author_username: str | None,
        text: str | None,
        posted_at: datetime | None,
        shape_version: str,
        media_type: str | None = None,
        media_id: str | None = None,
        media_mime: str | None = None,
    ) -> bool:
        with self._session() as session:
            inserted = session.execute(
                _INSERT_MESSAGE,
                {
                    "id": uuid4(),
                    "tenant_id": tenant_id,
                    "thread_id": thread_id,
                    "connection_id": connection_id,
                    "external_message_id": external_message_id,
                    "direction": DIRECTION_INBOUND,
                    "author_external_id": author_external_id,
                    "author_username": author_username,
                    "text": text,
                    "posted_at": posted_at,
                    "shape_version": shape_version,
                    "media_type": media_type,
                    "media_id": media_id,
                    "media_mime": media_mime,
                },
            ).rowcount
        return inserted == 1

    def apply_status(
        self,
        *,
        connection_id: UUID,
        external_message_id: str,
        status: str,
        error_code: str | None,
    ) -> bool:
        _check_status(status)
        with self._session() as session:
            updated = session.execute(
                _APPLY_STATUS,
                {
                    "status": status,
                    "error_code": error_code,
                    "connection_id": connection_id,
                    "external_message_id": external_message_id,
                    "rank": _STATUS_RANK[status],
                },
            ).rowcount
        return updated == 1

    def get_thread_state(self, thread_id: UUID) -> StoredThreadState | None:
        with self._session() as session:
            row = session.execute(_GET_STATE, {"thread_id": thread_id}).one_or_none()
        if row is None:
            return None
        return StoredThreadState(
            menu_version_id=row.menu_version_id,
            node_id=row.node_id,
            context=dict(row.context or {}),
            paused_at=row.automation_paused_at,
            attempts=int(row.attempts),
            updated_at=row.updated_at,
        )

    def save_thread_state(
        self,
        *,
        thread_id: UUID,
        tenant_id: UUID,
        state: StoredThreadState,
        preserve_payment: bool = False,
        archive_payment: bool = False,
    ) -> None:
        _check_payment_flags(preserve_payment, archive_payment)
        with self._session() as session:
            session.execute(
                _SAVE_STATE,
                {
                    "thread_id": thread_id,
                    "tenant_id": tenant_id,
                    "menu_version_id": state.menu_version_id,
                    "node_id": state.node_id,
                    "context": json.dumps(state.context, ensure_ascii=False),
                    "attempts": state.attempts,
                    "paused_at": state.paused_at,
                    "preserve_payment": preserve_payment,
                    "archive_payment": archive_payment,
                },
            )

    def enqueue_outbox(
        self,
        *,
        tenant_id: UUID,
        connection_id: UUID,
        thread_id: UUID | None,
        kind: str,
        payload: dict[str, Any],
        attachment: dict[str, Any] | None = None,
    ) -> UUID:
        _check_kind(kind)
        outbox_id = uuid4()
        with self._session() as session:
            session.execute(
                _ENQUEUE_OUTBOX,
                {
                    "id": outbox_id,
                    "tenant_id": tenant_id,
                    "connection_id": connection_id,
                    "thread_id": thread_id,
                    "kind": kind,
                    "payload": json.dumps(payload, ensure_ascii=False),
                    # SQL NULL when there is none — never JSON `null` (0123's CHECK).
                    "attachment": (
                        json.dumps(attachment, ensure_ascii=False)
                        if attachment is not None
                        else None
                    ),
                },
            )
        return outbox_id

    def enqueue_closed_notice(
        self,
        *,
        tenant_id: UUID,
        connection_id: UUID,
        thread_id: UUID,
        payload: dict[str, Any],
        closed_since: datetime,
    ) -> bool:
        with self._session() as session, session.begin_nested():
            result = session.execute(
                _ENQUEUE_CLOSED_NOTICE,
                {
                    "id": uuid4(),
                    "tenant_id": tenant_id,
                    "connection_id": connection_id,
                    "thread_id": thread_id,
                    "payload": json.dumps(payload, ensure_ascii=False),
                    "closed_since": closed_since,
                },
            )
            return result.rowcount == 1

    def mark_payment_review(
        self, *, tenant_id: UUID, thread_id: UUID, message_id: str, at: datetime
    ) -> bool:
        with self._session() as session:
            result = session.execute(
                _MARK_PAYMENT_REVIEW,
                {
                    "thread_id": thread_id,
                    "tenant_id": tenant_id,
                    "message_id": message_id,
                    "at": at.isoformat(),
                },
            )
        return bool(result.rowcount)

    def record_tap_payment(
        self,
        *,
        tenant_id: UUID,
        thread_id: UUID,
        order_message_id: str,
        record: dict[str, Any],
        handoff: dict[str, Any],
        at: datetime,
    ) -> bool:
        with self._session() as session:
            result = session.execute(
                _RECORD_TAP_PAYMENT,
                {
                    "thread_id": thread_id,
                    "tenant_id": tenant_id,
                    "order_message_id": order_message_id,
                    "record": json.dumps(record, ensure_ascii=False),
                    "handoff": json.dumps(handoff, ensure_ascii=False),
                    "at": at,
                },
            )
        return bool(result.rowcount)

    def touch_order_activity(self, *, tenant_id: UUID, thread_id: UUID, at: datetime) -> bool:
        with self._session() as session:
            result = session.execute(
                _TOUCH_ORDER_ACTIVITY,
                {"thread_id": thread_id, "tenant_id": tenant_id, "at": at.isoformat()},
            )
        return bool(result.rowcount)

    def claim_flow_test(
        self,
        *,
        tenant_id: UUID,
        phone_number_row_id: UUID,
        code: str,
        thread_id: UUID,
        at: datetime,
    ) -> FlowTestRef | None:
        with self._session() as session:
            row = session.execute(
                _CLAIM_FLOW_TEST,
                {
                    "tenant_id": tenant_id,
                    "phone_number_row_id": phone_number_row_id,
                    "code": code,
                    "thread_id": thread_id,
                    "at": at,
                },
            ).one_or_none()
        if row is None:
            return None
        live = row.endpoint_mode == "live"
        return FlowTestRef(row.id, row.meta_flow_id, row.status, live)


# --- In memory -------------------------------------------------------------------------


def _later(a: datetime | None, b: datetime | None) -> datetime | None:
    if a is None:
        return b
    if b is None:
        return a
    return max(a, b)


class MemoryWhatsAppInboxRepository:
    """Same contract, in dicts. Rows are plain dicts keyed the way the UNIQUE constraints
    key them, so a test reads them back as `repo.threads` / `repo.messages` /
    `repo.states` / `repo.outbox`."""

    def __init__(self) -> None:
        self.threads: dict[tuple[UUID, str, str], dict[str, Any]] = {}
        self.messages: dict[tuple[UUID, str], dict[str, Any]] = {}
        self.states: dict[UUID, tuple[UUID, StoredThreadState]] = {}
        self.outbox: list[dict[str, Any]] = []
        self.locked_threads: list[UUID] = []
        self.first_checks: list[UUID] = []  # m-25362558: threads `is_first_inbound` judged
        #: m-25379649: unspent `(tenant_id, phone_number_row_id, code)` → its Flow.
        self.flow_tests: dict[tuple[UUID, UUID, str], FlowTestRef] = {}
        #: m-25460500: the closed notice's `created_at` (Postgres: `now()`).
        self.clock: Callable[[], datetime] = lambda: datetime.now(UTC)

    @contextmanager
    def transaction(self) -> Iterator[MemoryWhatsAppInboxRepository]:
        """All-or-nothing like the Postgres one: a block that raises restores every
        table as it stood when the block started."""
        snapshot = copy.deepcopy((self.threads, self.messages, self.states, self.outbox))
        try:
            yield self
        except BaseException:
            self.threads, self.messages, self.states, self.outbox = snapshot
            raise

    def lock_thread(self, thread_id: UUID) -> None:
        self.locked_threads.append(thread_id)

    def link_user_id(self, *, connection_id: UUID, phone: str, user_id: str) -> None:
        row = self.threads.get((connection_id, CHANNEL_WHATSAPP, phone))
        if row is not None:
            row["counterpart_user_id"] = user_id

    def resolve_identity(self, *, connection_id: UUID, sender: str, user_id: str | None) -> str:
        if not user_id:
            return sender
        if sender != user_id:
            old = (connection_id, CHANNEL_WHATSAPP, user_id)
            new = (connection_id, CHANNEL_WHATSAPP, sender)
            if old in self.threads and new not in self.threads:
                self.threads[new] = self.threads.pop(old)
                self.threads[new]["external_thread_id"] = sender
            return sender
        rows = [
            r
            for r in self.threads.values()
            if r["connection_id"] == connection_id and r.get("counterpart_user_id") == user_id
        ]
        if not rows:
            return sender
        best = max(rows, key=lambda r: (r["external_thread_id"].isdigit(), r["last_inbound_at"]))
        return best["external_thread_id"]

    def upsert_thread(
        self,
        *,
        tenant_id: UUID,
        connection_id: UUID,
        wa_id: str,
        inbound_at: datetime,
        user_id: str | None = None,
    ) -> ThreadUpsert:
        key = (connection_id, CHANNEL_WHATSAPP, wa_id)
        row = self.threads.get(key)
        if row is None:
            row = {
                "id": uuid4(),
                "tenant_id": tenant_id,
                "connection_id": connection_id,
                "channel": CHANNEL_WHATSAPP,
                "external_thread_id": wa_id,
                "status": THREAD_OPEN,
                "last_message_at": inbound_at,
                "last_inbound_at": inbound_at,
                "counterpart_user_id": user_id,
            }
            self.threads[key] = row
            return ThreadUpsert(thread_id=row["id"], created=True)
        row["status"] = THREAD_OPEN
        row["counterpart_user_id"] = user_id or row.get("counterpart_user_id")
        row["last_inbound_at"] = _later(row["last_inbound_at"], inbound_at)
        row["last_message_at"] = _later(row["last_message_at"], inbound_at)
        return ThreadUpsert(thread_id=row["id"], created=False)

    def is_first_inbound(self, *, thread_id: UUID, external_message_id: str) -> bool:
        self.first_checks.append(thread_id)
        return not any(
            m["thread_id"] == thread_id
            and m["direction"] == DIRECTION_INBOUND
            and m["external_message_id"] != external_message_id
            for m in self.messages.values()
        )

    def insert_inbound_message(
        self,
        *,
        tenant_id: UUID,
        thread_id: UUID,
        connection_id: UUID,
        external_message_id: str,
        author_external_id: str,
        author_username: str | None,
        text: str | None,
        posted_at: datetime | None,
        shape_version: str,
        media_type: str | None = None,
        media_id: str | None = None,
        media_mime: str | None = None,
    ) -> bool:
        key = (connection_id, external_message_id)
        if key in self.messages:
            return False
        self.messages[key] = {
            "id": uuid4(),
            "tenant_id": tenant_id,
            "thread_id": thread_id,
            "connection_id": connection_id,
            "external_message_id": external_message_id,
            "direction": DIRECTION_INBOUND,
            "author_external_id": author_external_id,
            "author_username": author_username,
            "text": text,
            "posted_at": posted_at,
            "shape_version": shape_version,
            "delivery_status": None,
            "delivery_error_code": None,
            "media_type": media_type,
            "media_id": media_id,
            "media_mime": media_mime,
        }
        return True

    def seed_outbound_message(
        self,
        *,
        tenant_id: UUID,
        thread_id: UUID,
        connection_id: UUID,
        wamid: str,
        posted_at: datetime | None = None,
    ) -> None:
        """What WA-08 will write once Meta accepts a send — so a test can watch a
        receipt land on it."""
        self.messages[(connection_id, wamid)] = {
            "id": uuid4(),
            "tenant_id": tenant_id,
            "thread_id": thread_id,
            "connection_id": connection_id,
            "external_message_id": wamid,
            "direction": "outbound",
            "author_external_id": None,
            "author_username": None,
            "text": None,
            "posted_at": posted_at,
            "shape_version": "test",
            "delivery_status": None,
            "delivery_error_code": None,
        }

    def apply_status(
        self,
        *,
        connection_id: UUID,
        external_message_id: str,
        status: str,
        error_code: str | None,
    ) -> bool:
        _check_status(status)
        row = self.messages.get((connection_id, external_message_id))
        if row is None:
            return False
        current = row["delivery_status"]
        if current is not None and _STATUS_RANK[current] > _STATUS_RANK[status]:
            return False
        row["delivery_status"] = status
        if error_code is not None:
            row["delivery_error_code"] = error_code
        return True

    def get_thread_state(self, thread_id: UUID) -> StoredThreadState | None:
        entry = self.states.get(thread_id)
        if entry is None:
            return None
        _, state = entry
        return StoredThreadState(
            menu_version_id=state.menu_version_id,
            node_id=state.node_id,
            context=copy.deepcopy(state.context),
            paused_at=state.paused_at,
            attempts=state.attempts,
            updated_at=state.updated_at,
        )

    def save_thread_state(
        self,
        *,
        thread_id: UUID,
        tenant_id: UUID,
        state: StoredThreadState,
        preserve_payment: bool = False,
        archive_payment: bool = False,
    ) -> None:
        _check_payment_flags(preserve_payment, archive_payment)
        previous = self.states.get(thread_id)
        paused_at = state.paused_at
        if previous is not None and previous[1].paused_at is not None:
            paused_at = previous[1].paused_at
        context = copy.deepcopy(state.context)
        archive = context.get("_orders_previous")
        stored_order = previous[1].context.get("_order") if previous is not None else None
        stored_source = (
            stored_order.get("source_message_id") if isinstance(stored_order, dict) else None
        )
        if (
            archive_payment
            and previous is not None
            and stored_source is not None
            and isinstance(archive, list)
            and archive
            and isinstance(archive[0], dict)
            and isinstance(archive[0].get("order"), dict)
            and archive[0]["order"].get("source_message_id") == stored_source
        ):
            stored = previous[1].context.get("_payment")
            belongs = isinstance(stored, dict) and stored.get("order_message_id") == stored_source
            archive[0]["payment"] = copy.deepcopy(stored) if belongs else None
        if preserve_payment:
            context.pop("_payment", None)
            if previous is not None and "_payment" in previous[1].context:
                context["_payment"] = copy.deepcopy(previous[1].context["_payment"])
        self.states[thread_id] = (
            tenant_id,
            StoredThreadState(
                menu_version_id=state.menu_version_id,
                node_id=state.node_id,
                context=context,
                paused_at=paused_at,
                attempts=state.attempts,
            ),
        )

    def enqueue_outbox(
        self,
        *,
        tenant_id: UUID,
        connection_id: UUID,
        thread_id: UUID | None,
        kind: str,
        payload: dict[str, Any],
        attachment: dict[str, Any] | None = None,
    ) -> UUID:
        _check_kind(kind)
        outbox_id = uuid4()
        self.outbox.append(
            {
                "id": outbox_id,
                "tenant_id": tenant_id,
                "connection_id": connection_id,
                "thread_id": thread_id,
                "kind": kind,
                "payload": copy.deepcopy(payload),
                "attachment": copy.deepcopy(attachment),
                "status": "pending",
            }
        )
        return outbox_id

    def enqueue_closed_notice(
        self,
        *,
        tenant_id: UUID,
        connection_id: UUID,
        thread_id: UUID,
        payload: dict[str, Any],
        closed_since: datetime,
    ) -> bool:
        rows = [r for r in self.outbox if r["thread_id"] == thread_id]
        automatic = {
            r["wamid"]
            for r in rows
            if r["kind"] in ("automation", "campaign_send") and r.get("wamid")
        }
        noticed = any(
            r.get("closed_since")
            and (r["closed_since"] >= closed_since or r["created_at"] >= closed_since)
            for r in rows
        )
        # Only a message a test dated counts: `seed_outbound_message` leaves None.
        written = any(
            m["thread_id"] == thread_id
            and m["direction"] == "outbound"
            and m["posted_at"] is not None
            and m["posted_at"] >= closed_since
            and m["external_message_id"] not in automatic
            for m in self.messages.values()
        )
        queued = any(
            r["kind"] in ("reply", "template_reply")
            and r["status"] in ("pending", "sending")
            and r.get("created_at") is not None
            and r["created_at"] >= closed_since
            for r in rows
        )
        if noticed or written or queued:
            return False
        self.enqueue_outbox(
            tenant_id=tenant_id,
            connection_id=connection_id,
            thread_id=thread_id,
            kind="automation",
            payload=payload,
        )
        self.outbox[-1].update(closed_since=closed_since, created_at=self.clock())
        return True

    def mark_payment_review(
        self, *, tenant_id: UUID, thread_id: UUID, message_id: str, at: datetime
    ) -> bool:
        entry = self.states.get(thread_id)
        if entry is None or entry[0] != tenant_id:
            return False
        payment = entry[1].context.get("_payment")
        if not isinstance(payment, dict) or payment.get("status") != "awaiting":
            return False
        payment.update(status="review", review_message_id=message_id, review_at=at.isoformat())
        return True

    def record_tap_payment(
        self,
        *,
        tenant_id: UUID,
        thread_id: UUID,
        order_message_id: str,
        record: dict[str, Any],
        handoff: dict[str, Any],
        at: datetime,
    ) -> bool:
        entry = self.states.get(thread_id)
        if entry is None or entry[0] != tenant_id:
            return False
        context = entry[1].context
        pending = context.get("_payment_pending") or {}
        order = context.get("_order") or {}
        if (
            pending.get("source_message_id") != order_message_id
            or order.get("source_message_id") != order_message_id
            or (context.get("_payment") or {}).get("order_message_id") == order_message_id
        ):
            return False
        del context["_payment_pending"]
        context["_payment"] = copy.deepcopy(record)
        if entry[1].paused_at is None:
            context["_handoff"] = copy.deepcopy(handoff)
            self.states[thread_id] = (tenant_id, replace(entry[1], node_id=None, paused_at=at))
        return True

    def touch_order_activity(self, *, tenant_id: UUID, thread_id: UUID, at: datetime) -> bool:
        entry = self.states.get(thread_id)
        if entry is None or entry[0] != tenant_id:
            return False
        context = entry[1].context
        if not (context.get("order") or context.get("order_confirmed") is True):
            return False
        context["order_touched_at"] = at.isoformat()
        return True

    def claim_flow_test(
        self,
        *,
        tenant_id: UUID,
        phone_number_row_id: UUID,
        code: str,
        thread_id: UUID,
        at: datetime,
    ) -> FlowTestRef | None:
        return self.flow_tests.pop((tenant_id, phone_number_row_id, code), None)


__all__ = [
    "CHANNEL_WHATSAPP",
    "LOCK_TIMEOUT_MS",
    "DIRECTION_INBOUND",
    "OUTBOX_KIND_AUTOMATION",
    "MemoryWhatsAppInboxRepository",
    "PostgresWhatsAppInboxRepository",
    "StoredThreadState",
    "ThreadUpsert",
    "WhatsAppInboxRepository",
]
