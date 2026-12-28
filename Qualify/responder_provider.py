"""Backend access of «Por responder» (m-24842990): the pending counts per channel, read
in process through `qualify_api.attention` (`tenant_session`, RLS). Blocking — the state
calls it through `asyncio.to_thread`."""

from __future__ import annotations

from uuid import UUID

from qualify_api.attention import PendingCounts, pending_counts

from .inbox_list_provider import check_state


def counts_for(tenant_id: UUID) -> PendingCounts:
    return pending_counts(tenant_id)


def entry_for(tenant_id: UUID) -> tuple[PendingCounts, str]:
    """The entry read: the figures and what is known about who waits (m-25418623). The
    check goes first, so the figures are never older than it."""
    check = check_state(tenant_id)
    return counts_for(tenant_id), check
