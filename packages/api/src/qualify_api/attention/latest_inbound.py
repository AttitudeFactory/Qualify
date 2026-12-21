"""The newest customer message STORED in a chat (m-25192045, sonido de mensaje nuevo).

The browser's «new message» sound needs one fact per poll: which customer message did
Qualify store last in any WhatsApp or Instagram Direct chat of this business? It is read
by **when Qualify stored it** (`messages.ingested_at`, the database clock at insert), not
by when the customer sent it: an Instagram message that only arrives through the
fallback sync, a worker backlog or a Meta retry after a deploy is stored minutes after it
was sent, and it is still news to the owner. Ties are broken by the message id, so the
marker `(ingested_at, id)` is a total order and two chats stored in the same instant are
told apart.

What counts:

- `direction = 'inbound'` only — the owner's, the team's and the automatic menu's
  messages are outbound and never sound;
- chats only (`threads.channel` in `SOUND_CHANNELS`), never public comments;
- stored in the last `FRESH_WINDOW` (a tab back from a long disconnection does not
  replay), and **sent** in the last `SENT_WINDOW`: a history backfill or a first
  connection stores old conversations «now», and those never sound. A message with no
  send instant (`posted_at` NULL: only when Meta's `created_time` fails to parse — the
  Instagram reads always ask for it, WhatsApp always sends a timestamp) does not sound:
  with the send bound inside the index condition the query stays on
  `ix_message_thread`.

**Cost.** The send bound is what makes it cheap: a chat that got a message sent in the
last hour has `threads.last_message_at` inside that hour too (both ingestions keep it
with `GREATEST`), so the query starts from the range `last_message_at >= :sent_since` on
`ix_thread_inbox_order (tenant_id, last_message_at)` (RLS supplies the tenant) and reads
only those chats' recent messages through `ix_message_thread (thread_id, posted_at)`.
Measured plan: `docs/epica-avisos-escalonados.md`.

Read-only, one statement, through `tenant_session` (the only sanctioned door): RLS scopes
`threads` and `messages`; nothing filters `tenant_id` by hand.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Final
from uuid import UUID

from qualify_shared.db.session import tenant_session
from sqlalchemy import bindparam, text

from qualify_api.inbox.channels import CHANNEL_INSTAGRAM_DM, CHANNEL_WHATSAPP

#: How long after Qualify stored it a customer message is still «new» for the sound:
#: several beats of the 30 s heartbeat plus a background tab's throttled timer (~1 min).
FRESH_WINDOW: Final = timedelta(minutes=3)
#: A message SENT longer ago than this never sounds, however late it was stored
#: (history backfills, first connections).
SENT_WINDOW: Final = timedelta(hours=1)

#: The chat channels whose customer messages sound.
SOUND_CHANNELS: Final = (CHANNEL_WHATSAPP, CHANNEL_INSTAGRAM_DM)

LATEST_INBOUND_SQL: Final = """
SELECT m.ingested_at AS stored_at, m.id AS message_id
  FROM threads t
  JOIN messages m ON m.thread_id = t.id
 WHERE t.last_message_at >= :sent_since
   AND t.channel IN :channels
   AND m.direction = 'inbound'
   AND m.ingested_at >= :stored_since
   AND m.posted_at >= :sent_since
 ORDER BY m.ingested_at DESC, m.id DESC
 LIMIT 1
"""

_LATEST_INBOUND = text(LATEST_INBOUND_SQL).bindparams(bindparam("channels", expanding=True))


@dataclass(frozen=True, order=True)
class InboundMark:
    """Where the newest stored customer message sits: compare marks with `<`."""

    stored_at: datetime
    message_id: UUID


def _utcnow() -> datetime:
    return datetime.now(UTC)


def latest_inbound(
    tenant_id: UUID, *, clock: Callable[[], datetime] = _utcnow
) -> InboundMark | None:
    """The tenant's newest customer chat message stored in the last `FRESH_WINDOW` and
    sent in the last `SENT_WINDOW`, or None. Blocking (one round trip): call it off the
    event loop."""
    now = clock()
    with tenant_session(tenant_id) as session:
        row = session.execute(
            _LATEST_INBOUND,
            {
                "sent_since": now - SENT_WINDOW,
                "stored_since": now - FRESH_WINDOW,
                "channels": list(SOUND_CHANNELS),
            },
        ).first()
    if row is None:
        return None
    stored_at = row.stored_at
    if stored_at.tzinfo is None:  # defensive: the column is timestamptz
        stored_at = stored_at.replace(tzinfo=UTC)
    return InboundMark(stored_at=stored_at, message_id=row.message_id)


__all__ = [
    "FRESH_WINDOW",
    "LATEST_INBOUND_SQL",
    "SENT_WINDOW",
    "SOUND_CHANNELS",
    "InboundMark",
    "latest_inbound",
]
