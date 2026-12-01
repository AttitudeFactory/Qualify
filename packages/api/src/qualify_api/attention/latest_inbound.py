"""The instant of the newest customer message in a chat (m-25192045, sonido de mensaje nuevo).

The browser's «new message» sound needs one fact per poll: when did a customer last
write in any WhatsApp or Instagram Direct chat of this business? `threads.last_inbound_at`
is exactly that, kept by both ingestions (`whatsapp.repository._UPSERT_THREAD` and
`conversations.repository._BUMP_THREAD`, both `GREATEST`, inbound rows only), so:

- outbound messages — the owner's, the automatic menu's, the bot's — never move it;
- comments (`channel = 'comment'`) are not chats and are left out.

**Cost.** Only chats with activity in the last `FRESH_WINDOW` are looked at:
`last_message_at >= :since` is a range on `ix_thread_inbox_order (tenant_id,
last_message_at)` — RLS supplies the `tenant_id` equality — so the query reads the few
threads touched in the last minutes, never the tenant's whole history.
`last_message_at` moves with every inbound too, so it is never older than
`last_inbound_at`, and the bound loses nothing a sound would need: a message older than
the window is not «new» for the sound (`Qualify/message_sound_vm.py`).

Read-only, one statement, through `tenant_session` (the only sanctioned door): RLS scopes
`threads`; nothing filters `tenant_id` by hand.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Final
from uuid import UUID

from qualify_shared.db.session import tenant_session
from sqlalchemy import bindparam, text

from qualify_api.inbox.channels import CHANNEL_INSTAGRAM_DM, CHANNEL_WHATSAPP

#: How far back a customer message still counts as «new» for the sound. Three times the
#: browser heartbeat (30 s) plus a background tab's throttled timer (about 1 min): a read
#: always lands inside it, and a tab that comes back after a long disconnection never
#: replays old messages.
FRESH_WINDOW: Final = timedelta(minutes=3)

#: The chat channels whose customer messages sound.
SOUND_CHANNELS: Final = (CHANNEL_WHATSAPP, CHANNEL_INSTAGRAM_DM)

LATEST_INBOUND_SQL: Final = """
SELECT max(t.last_inbound_at) AS latest
  FROM threads t
 WHERE t.last_message_at >= :since
   AND t.channel IN :channels
"""

_LATEST_INBOUND = text(LATEST_INBOUND_SQL).bindparams(bindparam("channels", expanding=True))


def _utcnow() -> datetime:
    return datetime.now(UTC)


def latest_inbound_at(
    tenant_id: UUID, *, clock: Callable[[], datetime] = _utcnow
) -> datetime | None:
    """The newest `last_inbound_at` among the tenant's chats active in the last
    `FRESH_WINDOW`, or None when no customer wrote in that time. Blocking (one round
    trip): call it off the event loop."""
    since = clock() - FRESH_WINDOW
    with tenant_session(tenant_id) as session:
        latest = session.execute(
            _LATEST_INBOUND, {"since": since, "channels": list(SOUND_CHANNELS)}
        ).scalar()
    if latest is None:
        return None
    if latest.tzinfo is None:  # defensive: the column is timestamptz
        latest = latest.replace(tzinfo=UTC)
    return latest


__all__ = ["FRESH_WINDOW", "LATEST_INBOUND_SQL", "SOUND_CHANNELS", "latest_inbound_at"]
