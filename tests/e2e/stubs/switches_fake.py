"""E2E-only: switches a test flips for ONE business of the running app, by writing a file
`<name>-<tenant id>` in `QUALIFY_E2E_SWITCHES` (m-25434924).

- `session-ended`: the states that parse the session's business id read it as gone, so
  what is on screen stays and the next read says the session ended.
- `whatsapp-graph`: without a credential and without a call to Meta, the number's profile
  reads as empty and «Publicar en mi WhatsApp» succeeds, so both screens can be seen.
  Every other Graph call still fails: flip it only around those two.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any
from uuid import UUID


def _on(name: str, tenant_id: object) -> bool:
    return (Path(os.environ["QUALIFY_E2E_SWITCHES"]) / f"{name}-{tenant_id}").exists()


class _NoMeta:
    """Stands for an authenticated Graph client: it can do nothing."""


def install() -> None:
    from qualify_api.connections.resolver import InjectingCredentialResolver
    from qualify_api.whatsapp.client import BusinessProfile, HttpWhatsAppClient

    client_for = InjectingCredentialResolver.client_for
    set_automation = HttpWhatsAppClient.set_conversational_automation
    get_profile = HttpWhatsAppClient.get_business_profile

    async def _client_for(self: Any, connection_id: UUID, *, scheme: str) -> Any:
        if _on("whatsapp-graph", getattr(self._reader, "_tenant_id", "")):
            return _NoMeta()
        return await client_for(self, connection_id, scheme=scheme)

    async def _set_automation(self: Any, automation: Any) -> None:
        if not isinstance(self._graph, _NoMeta):
            await set_automation(self, automation)

    async def _get_profile(self: Any) -> Any:
        if not isinstance(self._graph, _NoMeta):
            return await get_profile(self)
        return BusinessProfile(None, None, None, None, None, (), None)

    InjectingCredentialResolver.client_for = _client_for
    HttpWhatsAppClient.get_business_profile = _get_profile
    HttpWhatsAppClient.set_conversational_automation = _set_automation

    # `Qualify` is not on the path yet at start-up; `tenant.py` imports only `uuid`.
    sys.path.append(str(Path(__file__).resolve().parents[3]))
    from Qualify import tenant

    tenant_uuid = tenant.tenant_uuid

    def _tenant_uuid(tenant_id: str) -> UUID | None:
        return None if _on("session-ended", tenant_id) else tenant_uuid(tenant_id)

    tenant.tenant_uuid = _tenant_uuid
