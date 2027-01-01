"""«Por responder»: the ONE rule of when a chat waits for the business (m-25017843, BU-A1).

**Wired** (story m-25017859): every «Por responder» number the owner sees reads this
fragment — the menu counters and the «Quién te espera» cards (`attention.counts`, through
`count_awaiting_sql`), Inicio's `people_waiting` (`home.summary`, Instagram only), the
unified list (`inbox.unified`) and the per-channel lists' `awaiting_reply` column
(`whatsapp.chats`, `conversations.repository`). So the number the owner taps and the list
it opens cannot disagree (`test_inbox_counters_db.py`).

**Decided — old Instagram chats** (founder, 2026-11-13, «Ventana + cerrar chat»; story
m-25017859): an Instagram chat counts only while its reply window is open — condition 4
below. Instagram refuses a normal reply once the window has closed, so without the bound
a «gracias» or a story mention would count forever; the owner can also close an
Instagram chat («Cerrar chat», m-25026457), which ends the wait like on WhatsApp. Tested
by `test_instagram_*_window*` in `test_inbox_unified_db.py` and the offline twin tests.

**Expired without an answer** (UX condition for m-25017859). An Instagram chat that left
«Por responder» because its window closed while the customer still had the last word
would be lost unseen; `expired_unanswered_sql` / `expired_unanswered` name exactly those
chats — window-bound channel, open, the customer wrote after the last reply a person
sent, window closed — so the screen can tell the owner once. Conditions 1, 2 and the
complement of 4: for a window-bound channel a chat is either waiting, expired-unanswered,
or neither, never both.

**Open questions — founder's call, NOT decided here** (each pinned by a test in
`test_inbox_unified_db.py`, `test_pinned_*`, so changing it is a deliberate act):

- *A person's reply Meta later reports `failed`* still counts as an answer (only the
  menu's failed sends bring a chat back). Today: answered.
- *WhatsApp reactions and «STOP»* are inbound messages, so they count as «the customer
  wrote». Today: they do.

**The rule** — founder's decision (ii), 2026-11-13 («Solo si pasó a persona»). A chat
counts when the business owes a reply to a person:

1. the chat is not closed (`threads.status = 'open'`);
2. the customer wrote last as far as a PERSON is concerned — the newest visible inbound
   message is newer than the newest outbound message a person sent (the owner from Qualify
   or from the channel's own app: every outbound row that is not the automatic menu's);
3. and one of:
   a. the chat was handed to a person — the customer chose «Hablar con alguien» (the
      menu's `Handoff`) or the owner took it over; both leave
      `whatsapp_thread_state.automation_paused_at` set (a resumed chat clears it);
   b. an automatic send failed — a `kind = 'automation'` row of `whatsapp_outbox` created
      since that inbound ended `failed`/`dead`, or Meta reported its message `failed`;
   c. nobody answered — the newest visible inbound is newer than every outbound, and no
      menu reply created since it is still queued (`pending`/`sending`) and younger than
      the outbox's own `STALE_AFTER`: a fresh queued reply is the menu answering, a stuck
      one (worker down) no longer hides the chat. The notice «estamos cerrados»
      (`whatsapp_outbox.closed_since`, m-25460500) answers nothing: sent or queued, it is
      left out of both, so a chat that only got it still waits. (Its FAILURE counts in b.)
4. on a channel where nothing can be sent once the reply window has closed
   (`channels.ChannelCapabilities.after_window == 'none'`: Instagram Direct, `dm`), the
   window is still open. The window is `conversations.window` (= `whatsapp.window`, the
   ONE policy): open for `WINDOW` after `threads.last_inbound_at`, closed AT the boundary;
   in SQL `last_inbound_at > now - WINDOW`, the duration interpolated from `WINDOW`.
   The rule reads the COLUMN as ingestion keeps it, not the messages: it moves forward
   with each stored inbound that has an instant (the webhook path always gives one; the
   re-sync path only when Meta returns `created_time`), a message the owner hid
   («Eliminar para mí») included — the window is Meta's, and a hidden message still let
   the business reply — and is recomputed without a message the customer unsent
   (`conversations.repository._RECOMPUTE_THREAD`). A new inbound message reopens the
   window, so the chat counts again. The Human Agent tag
   (7 days) is not modelled — neither the Instagram sender nor `conversations.window`
   uses it — so the bound is the plain 24 h.
   WhatsApp is NOT bounded: after the window an approved message (`template_reply`) still
   reaches the customer, and the owner has «Cerrar chat» to end the wait.

So a chat only the menu answered, nobody handed to a person, does NOT count; a closed chat
never counts. Instagram Direct has no menu today, so for `dm` it reduces to «open, the
customer wrote after our last reply, and the window is open»; reading a chat does not
clear it. A `dm` chat that fell out by its window is still an open chat: it stays in the
`todos` list (`awaiting_reply = false`, `window_open = false`).

**«Now» is injectable.** The fragment compares against `now()` by default (the drop-in for
`attention.counts`); `now_param='now'` binds it to a `:now` parameter instead, which is
what `inbox.unified` does so the list, the count and the twin share one instant. Both the
window (condition 4) and the stuck-queue age (3c) read it.

**Hidden messages («Eliminar para mí», `messages.deleted_at`).** An outbound reply counts
as a reply whether or not the owner hid it — the customer received it, and Conversaciones
still shows the chat answered. A hidden INBOUND message is ignored: hiding a customer's
message is the owner saying it needs no answer, and a chat must never wait on a message
the owner can no longer see in it (the same reading `deleted_at` has for comments Meta
removed).

**Two forms, one rule.** `awaiting_reply_sql(alias)` is the canonical boolean SQL over a
`threads` row; `awaits_reply(snapshot, now)` is the same rule over the raw facts of one
chat, the executable specification the offline tests pin. `test_inbox_unified_db.py`
seeds each case on Postgres and checks that the SQL and this function agree.

**Cost.** The rule reads every message of a candidate chat (`ix_message_thread`): a
message's instant is `COALESCE(posted_at, ingested_at)`, which no index orders, so the
scan cannot be bounded to «after the last person's reply» without a denormalised column.
Proposed follow-up migration (not in this slice): `threads.last_person_reply_at`, kept by
both outbox senders and the echo/sync ingestion, which turns condition 2 into a column
comparison and lets the counters skip answered chats without touching `messages`.
The window bound (condition 4) is a column comparison on the `threads` row itself, placed
before the `EXISTS`, so an Instagram chat whose window has closed is pruned without
reading its messages; it adds no sort and no scan of its own.

Every statement using the fragment runs in `tenant_session`: RLS scopes `messages`,
`whatsapp_outbox` and `whatsapp_thread_state`; no tenant column is filtered by hand.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Final

from qualify_api.inbox.channels import CHANNEL_CAPABILITIES, capabilities_for
from qualify_api.whatsapp.outbox import STALE_AFTER

# `conversations.window` re-exports these same objects (the ONE window policy); they are
# imported from their home so `conversations.repository` can use this module without a
# cycle through `qualify_api.conversations`.
from qualify_api.whatsapp.window import WINDOW, window_state

# `whatsapp_outbox.kind` of what the automatic menu sends (`whatsapp.models.OUTBOX_KINDS`).
AUTOMATION_KIND: Final = "automation"
# Outbox statuses: still on its way, or terminal failure (`whatsapp.outbox`).
QUEUED_STATUSES: Final = ("pending", "sending")
FAILED_STATUSES: Final = ("failed", "dead")
# Channels whose chats count only while the reply window is open (condition 4): nothing
# can be sent once it closes. Today: Instagram Direct (`dm`).
WINDOW_BOUND_CHANNELS: Final[frozenset[str]] = frozenset(
    caps.channel for caps in CHANNEL_CAPABILITIES.values() if caps.after_window == "none"
)

_INSTANT: Final = "COALESCE({m}.posted_at, {m}.ingested_at)"
_NEVER: Final = "CAST('-infinity' AS timestamptz)"
_DB_NOW: Final = "now()"

# The facts of one chat both fragments read (conditions 2 and 3c): the newest visible
# inbound, the newest outbound a person sent, the newest outbound of any kind but the
# closed notice.
_FACTS: Final = """(
        SELECT max({m_instant}) FILTER (
                 WHERE aw_m.direction = 'inbound' AND aw_m.deleted_at IS NULL) AS last_in,
               max({m_instant}) FILTER (
                 WHERE aw_m.direction = 'outbound' AND aw_ob.id IS NULL) AS last_person_out,
               max({m_instant}) FILTER (
                 WHERE aw_m.direction = 'outbound'
                   AND aw_ob.closed_since IS NULL) AS last_out
          FROM messages aw_m
          LEFT JOIN whatsapp_outbox aw_ob
                 ON aw_m.direction = 'outbound'
                AND aw_ob.thread_id = aw_m.thread_id
                AND aw_ob.wamid = aw_m.external_message_id
                AND aw_ob.kind = '{automation}'
         WHERE aw_m.thread_id = {t}.id
      ) aw_f"""

_SQL: Final = """(
  {t}.status = 'open'
  AND {t}.last_inbound_at IS NOT NULL
  AND {window_open}
  AND EXISTS (
    SELECT 1
      FROM {facts}
     WHERE aw_f.last_in IS NOT NULL
       AND aw_f.last_in > COALESCE(aw_f.last_person_out, {never})
       AND (
             EXISTS (
               SELECT 1 FROM whatsapp_thread_state aw_s
                WHERE aw_s.thread_id = {t}.id AND aw_s.automation_paused_at IS NOT NULL)
          OR EXISTS (
               SELECT 1
                 FROM whatsapp_outbox aw_x
                 LEFT JOIN messages aw_xm
                        ON aw_xm.connection_id = aw_x.connection_id
                       AND aw_xm.external_message_id = aw_x.wamid
                WHERE aw_x.thread_id = {t}.id AND aw_x.kind = '{automation}'
                  AND aw_x.created_at >= aw_f.last_in
                  AND (aw_x.status IN ({failed}) OR aw_xm.delivery_status = 'failed'))
          OR (
               aw_f.last_in > COALESCE(aw_f.last_out, {never})
               AND NOT EXISTS (
                 SELECT 1 FROM whatsapp_outbox aw_q
                  WHERE aw_q.thread_id = {t}.id AND aw_q.kind = '{automation}'
                    AND aw_q.closed_since IS NULL
                    AND aw_q.status IN ({queued})
                    AND aw_q.created_at >= aw_f.last_in
                    AND aw_q.created_at > {now} - CAST('{stale_seconds} seconds' AS interval)))
       )
  )
)"""

# Expired without an answer: conditions 1 and 2 with the window CLOSED (the complement of
# condition 4), only on the window-bound channels. Column comparisons first, so a chat
# that is not a candidate never reads its messages.
_EXPIRED_SQL: Final = """(
  {t}.channel IN ({bound})
  AND {t}.status = 'open'
  AND {t}.last_inbound_at IS NOT NULL
  AND {t}.last_inbound_at <= {now} - CAST('{window_seconds} seconds' AS interval)
  AND EXISTS (
    SELECT 1
      FROM {facts}
     WHERE aw_f.last_in IS NOT NULL
       AND aw_f.last_in > COALESCE(aw_f.last_person_out, {never})
  )
)"""


def _facts_sql(t: str) -> str:
    return _FACTS.format(t=t, m_instant=_INSTANT.format(m="aw_m"), automation=AUTOMATION_KIND)


def _check_alias(alias: str) -> None:
    if not alias.isidentifier() or alias.startswith("aw_"):
        raise ValueError(f"alias must be a plain identifier not starting with 'aw_': {alias!r}")


def _sql_list(values: tuple[str, ...]) -> str:
    return ", ".join(f"'{v}'" for v in values)


def _now_sql(now_param: str | None) -> str:
    if now_param is None:
        return _DB_NOW
    if not now_param.isidentifier():
        raise ValueError(f"now_param must be a plain identifier: {now_param!r}")
    return f"CAST(:{now_param} AS timestamptz)"


def _window_open_sql(t: str, now: str) -> str:
    """Condition 4: `window_state(last_inbound_at, now).is_open` for the window-bound
    channels (open iff `now < last_inbound_at + WINDOW`), true elsewhere. A plain column
    comparison on `threads`, so it prunes before the `EXISTS` reads any message."""
    if not WINDOW_BOUND_CHANNELS:
        return "TRUE"
    bound = _sql_list(tuple(sorted(WINDOW_BOUND_CHANNELS)))
    seconds = int(WINDOW.total_seconds())
    return (
        f"({t}.channel NOT IN ({bound})\n"
        f"       OR {t}.last_inbound_at > {now} - CAST('{seconds} seconds' AS interval))"
    )


def awaiting_reply_sql(alias: str = "t", *, now_param: str | None = None) -> str:
    """The rule as a boolean SQL expression over the `threads` row aliased `alias`.

    Correlated subqueries only (no tenant filter: RLS scopes them), so it drops into a
    `WHERE`, a `count(*) … WHERE` or a `SELECT … AS awaiting_reply` as is. «Now» is the
    database's `now()`, or the bound parameter `:<now_param>` when given (the caller binds
    an aware `datetime`). Its own aliases all start with `aw_`; do not reuse that prefix
    around it."""
    _check_alias(alias)
    now = _now_sql(now_param)
    return _SQL.format(
        t=alias,
        now=now,
        window_open=_window_open_sql(alias, now),
        facts=_facts_sql(alias),
        never=_NEVER,
        automation=AUTOMATION_KIND,
        failed=_sql_list(FAILED_STATUSES),
        queued=_sql_list(QUEUED_STATUSES),
        stale_seconds=int(STALE_AFTER.total_seconds()),
    )


#: The `_handoff` reason the menu leaves when a receipt arrives with no order behind it
#: (`whatsapp.menus.engine.PAYMENT_PROOF_REASON`; a test pins them equal).
PAYMENT_PROOF_REASON: Final = "payment_proof"


def payment_proof_sql(state_alias: str) -> str:
    """m-25389784: the menu handed the chat over for a payment receipt and no person has
    taken it since (theirs is a pause with `paused_by_user_id`; a resume clears both), as
    a boolean over the `whatsapp_thread_state` row aliased `state_alias`."""
    _check_alias(state_alias)
    s = state_alias
    return (
        f"COALESCE({s}.automation_paused_at IS NOT NULL AND {s}.paused_by_user_id IS NULL "
        f"AND {s}.context->'_handoff'->>'reason' = '{PAYMENT_PROOF_REASON}', false)"
    )


def count_awaiting_sql(channel: str, *, now_param: str | None = None) -> str:
    """A scalar subquery: how many chats of `channel` wait for a reply.

    The drop-in for `attention.counts` (story m-25017859): `(… ) AS messages` with
    `channel='dm'`, `(… ) AS whatsapp` with `channel='whatsapp'`. `channel` must be an
    inbox channel (`UnknownChannel` otherwise), so the literal is never user text.
    `now_param` as in `awaiting_reply_sql` (default: the database's `now()`)."""
    allowed = capabilities_for(channel).channel
    return (
        f"(SELECT count(*) FROM threads t "
        f"WHERE t.channel = '{allowed}' AND {awaiting_reply_sql('t', now_param=now_param)})"
    )


def expired_unanswered_sql(alias: str = "t", *, now_param: str | None = None) -> str:
    """A boolean SQL expression: the chat aliased `alias` left «Por responder» only because
    its reply window closed — a window-bound channel (`WINDOW_BOUND_CHANNELS`), open, the
    customer wrote after the last reply a person sent, and the window closed at or before
    «now». FALSE on every other channel (WhatsApp is never flagged). Same aliases, «now»
    and RLS reading as `awaiting_reply_sql`. Note: no period here — the caller bounds how
    long ago the window closed (`inbox.unified`'s `expired_within`)."""
    _check_alias(alias)
    if not WINDOW_BOUND_CHANNELS:
        return "FALSE"
    return _EXPIRED_SQL.format(
        t=alias,
        bound=_sql_list(tuple(sorted(WINDOW_BOUND_CHANNELS))),
        now=_now_sql(now_param),
        window_seconds=int(WINDOW.total_seconds()),
        facts=_facts_sql(alias),
        never=_NEVER,
    )


# --------------------------------------------------------------------------------------
# The executable specification
# --------------------------------------------------------------------------------------


@dataclass(frozen=True)
class MessageFact:
    """One message of the chat. `at` is its instant (`COALESCE(posted_at, ingested_at)`);
    `hidden` = `deleted_at` set; `automatic` = an outbound the menu sent (it has a
    `kind='automation'` outbox row); `notice` = that row is the closed notice."""

    direction: str
    at: datetime
    hidden: bool = False
    automatic: bool = False
    notice: bool = False


@dataclass(frozen=True)
class AutomationSend:
    """One `kind='automation'` row of `whatsapp_outbox` for the chat; `delivery_failed` =
    Meta reported its message `failed`; `notice` = it is the closed notice."""

    status: str
    created_at: datetime
    delivery_failed: bool = False
    notice: bool = False


@dataclass(frozen=True)
class ThreadSnapshot:
    """What the rule reads of one chat (`threads.channel`, `threads.status`, …).

    `last_inbound_at` is the column `threads.last_inbound_at` exactly as stored —
    required, never derived from `messages`: ingestion does not always move it with a
    message (an unsent one is left out, one without `posted_at` from the re-sync is not
    bumped; see condition 4), so the twin reads the same fact the SQL reads. The SQL
    requires it as a pre-filter on every channel, and so does the twin."""

    status: str
    channel: str
    last_inbound_at: datetime | None
    messages: Sequence[MessageFact] = ()
    automation_sends: Sequence[AutomationSend] = ()
    handed_to_person: bool = False


def awaits_reply(chat: ThreadSnapshot, now: datetime) -> bool:
    """`awaiting_reply_sql`, over a snapshot already read. See the module docstring."""
    if chat.status != "open" or chat.last_inbound_at is None:
        return False
    if (
        chat.channel in WINDOW_BOUND_CHANNELS
        and not window_state(chat.last_inbound_at, now).is_open
    ):
        return False
    inbound = [m.at for m in chat.messages if m.direction == "inbound" and not m.hidden]
    if not inbound:
        return False
    last_in = max(inbound)
    outbound = [m for m in chat.messages if m.direction == "outbound"]
    if any(not m.automatic and m.at >= last_in for m in outbound):
        return False
    if chat.handed_to_person:
        return True
    since = [s for s in chat.automation_sends if s.created_at >= last_in]
    if any(s.status in FAILED_STATUSES or s.delivery_failed for s in since):
        return True
    if any(m.at >= last_in and not m.notice for m in outbound):
        return False
    return not any(
        s.status in QUEUED_STATUSES and s.created_at > now - STALE_AFTER and not s.notice
        for s in since
    )


def _customer_has_last_word(chat: ThreadSnapshot) -> datetime | None:
    """Condition 2: the newest visible inbound when it is newer than every outbound a
    person sent; `None` otherwise."""
    inbound = [m.at for m in chat.messages if m.direction == "inbound" and not m.hidden]
    if not inbound:
        return None
    last_in = max(inbound)
    if any(
        m.direction == "outbound" and not m.automatic and m.at >= last_in for m in chat.messages
    ):
        return None
    return last_in


def expired_unanswered(chat: ThreadSnapshot, now: datetime) -> bool:
    """`expired_unanswered_sql`, over a snapshot already read."""
    if chat.channel not in WINDOW_BOUND_CHANNELS:
        return False
    if chat.status != "open" or chat.last_inbound_at is None:
        return False
    if window_state(chat.last_inbound_at, now).is_open:
        return False
    return _customer_has_last_word(chat) is not None
