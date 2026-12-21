"""Backend access of the «new message» sound (m-25192045): one read-only query through
`tenant_session` (`qualify_api.attention.latest_inbound`). Blocking — the state calls it
with `asyncio.to_thread`."""

from __future__ import annotations

from uuid import UUID

from qualify_api.attention.latest_inbound import InboundMark, latest_inbound


def read_latest_inbound(tenant_id: UUID) -> InboundMark | None:
    return latest_inbound(tenant_id)


__all__ = ["read_latest_inbound"]
