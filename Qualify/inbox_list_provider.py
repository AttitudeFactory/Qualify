"""Backend access of the single chat list (m-25017859, BU-A3), in process.

The list and its counts come from `qualify_api.inbox.unified` (one `tenant_session`
round trip each, RLS-scoped); the once-per-entry context (the tenant's time zone, the
members a chat can be assigned to, which chat channels are connected) from the
channels' existing gateways. Nothing here reads per row. Blocking — the state calls
every function through `asyncio.to_thread`.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from qualify_api.inbox.unified import InboxCounts, InboxPage, inbox_counts, list_inbox

from .chat_row_vm import CHANNEL_INSTAGRAM, CHANNEL_WHATSAPP
from .conversations_provider import gateway as conversations_gateway
from .conversations_vm import (
    ACCESS_AUTH_EXPIRED,
    ACCESS_DISABLED,
    ACCESS_PERMISSION_MISSING,
    AccountVM,
)
from .inbox_list_vm import (
    CHECK_BLOCKED,
    CHECK_CHECKED,
    CHECK_NONE,
    CHECK_UNCHECKED,
    PAGE_SIZE,
    UI_TO_BACKEND,
    NumberVM,
)
from .whatsapp_chats_provider import gateway as whatsapp_gateway
from .whatsapp_chats_vm import AgentVM
from .whatsapp_provider import numbers_for

#: A sync row's `access_status` with which Instagram gives no messages.
_NO_MESSAGES = frozenset({ACCESS_DISABLED, ACCESS_PERMISSION_MISSING, ACCESS_AUTH_EXPIRED})


@dataclass(frozen=True)
class InboxContext:
    zone_name: str
    agents: tuple[AgentVM, ...]
    #: The UI channels with a connected account (the empty state names only these).
    connected: tuple[str, ...]
    #: m-25029799: the business's WhatsApp numbers (RLS-scoped read), newest first — the
    #: number choice, and the check that a `?numero=` is one of them.
    numbers: tuple[NumberVM, ...] = ()
    #: m-25418623: `check_state`.
    check: str = CHECK_CHECKED


def _check_of(tenant_id: UUID, accounts: Sequence[AccountVM], has_whatsapp: bool) -> str:
    if not accounts:
        return CHECK_CHECKED if has_whatsapp else CHECK_NONE
    rows = conversations_gateway().sync_checks(tenant_id)
    found = [(a, rows.get(UUID(a.connection_id))) for a in accounts]
    usable = [
        (account, row)
        for account, row in found
        if not account.is_degraded
        and account.can_manage_dms
        and (row is None or row.access_status not in _NO_MESSAGES)
    ]
    if all(row is not None and row.checked for _account, row in usable or found):
        return CHECK_CHECKED
    return CHECK_UNCHECKED if usable else CHECK_BLOCKED


def check_state(tenant_id: UUID) -> str:
    """NONE (nothing connected), UNCHECKED (some Instagram account that can read
    messages is not checked yet), BLOCKED (none can, and some is not checked) or CHECKED
    (the rest: WhatsApp arrives by webhook)."""
    accounts = conversations_gateway().accounts(tenant_id)
    return _check_of(tenant_id, accounts, bool(accounts) or bool(numbers(tenant_id)))


def page(
    tenant_id: UUID,
    *,
    filter_key: str,
    channel: str,
    cursor: str | None,
    now: datetime,
    limit: int = PAGE_SIZE,
    number: str = "",
) -> InboxPage:
    """One page; `number` (a connection id the state already checked is the business's)
    narrows it to that WhatsApp number."""
    return list_inbox(
        tenant_id,
        filter=filter_key,  # type: ignore[arg-type]
        channel=UI_TO_BACKEND.get(channel),
        cursor=cursor or None,
        limit=limit,
        now=now,
        connection_id=UUID(number) if number else None,
    )


def counts(tenant_id: UUID, *, now: datetime) -> InboxCounts:
    return inbox_counts(tenant_id, now=now)


def numbers(tenant_id: UUID) -> tuple[NumberVM, ...]:
    """The business's WhatsApp numbers, newest first (one RLS-scoped read): re-read on
    every entry of the list (m-25029799 review), so a number connected meanwhile is
    offered without closing the tab."""
    return tuple(
        NumberVM(connection_id=n.connection_id, label=n.label) for n in numbers_for(tenant_id)
    )


def context(tenant_id: UUID) -> InboxContext:
    wa = whatsapp_gateway()
    connected: list[str] = []
    accounts = conversations_gateway().accounts(tenant_id)
    if accounts:
        connected.append(CHANNEL_INSTAGRAM)
    found = numbers(tenant_id)
    if found:
        connected.append(CHANNEL_WHATSAPP)
    return InboxContext(
        zone_name=wa.timezone(tenant_id),
        agents=tuple(wa.agents(tenant_id)),
        connected=tuple(connected),
        numbers=found,
        check=_check_of(tenant_id, accounts, bool(found)),
    )
