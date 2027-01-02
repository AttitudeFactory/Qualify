"""E2E-only: switches a test flips for ONE business of the running app, by writing a file
`<name>-<tenant id>` in `QUALIFY_E2E_SWITCHES` (m-25434924).

- `session-ended`: the states that parse the session's business id read it as gone, so
  what is on screen stays and the next read says the session ended.
- `whatsapp-graph`: without a credential and without a call to Meta, the number's profile
  reads as empty, and «Publicar en mi WhatsApp» and «Publicar mi formulario» (m-25434832)
  succeed, so those screens can be seen. Every other Graph call still fails: flip it only
  around those.
- `menu-autosave-fails`: the database refuses the drafts of its menus.
- `menu-publish-fails`: and to publish them.

And the ones of `_FILES` for the whole app: each file holds its variable of the moment, so
that the files of one session can ask for different modes and businesses (m-25434835,
m-25434965, m-25434833). A file that says `<unset>` takes its variable away.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4


def _on(name: str, tenant_id: object) -> bool:
    return (Path(os.environ["QUALIFY_E2E_SWITCHES"]) / f"{name}-{tenant_id}").exists()


_FILES = {
    "QUALIFY_MENU_MAP": "menu-map",
    "QUALIFY_MENU_MAP_AI": "menu-map-ai",
    "QUALIFY_MENU_MAP_TENANTS": "menu-map-tenants",
    "QUALIFY_MENU_AUTOSAVE": "menu-autosave",
    "QUALIFY_MENU_AUTOSAVE_TENANTS": "menu-autosave-tenants",
}


class _Environ(type(os.environ)):  # type: ignore[misc]
    """The switches of the menu read their variables on every call."""

    def __getitem__(self, key: str) -> str:
        if key in _FILES:
            asked = Path(super().__getitem__("QUALIFY_E2E_SWITCHES")) / _FILES[key]
            if asked.exists():
                value = asked.read_text(encoding="utf-8")
                if value == "<unset>":
                    raise KeyError(key)
                return value
        return super().__getitem__(key)


class _NoMeta:
    """Stands for an authenticated Graph client: it can do nothing."""

    async def aclose(self) -> None:
        return None


#: Publishing an order form: Meta has none yet, takes the new one and finds nothing wrong.
_FLOWS = {
    "list_flows": lambda *_: [],
    "get_flow_status": lambda *_: "DRAFT",
    "upload_flow_json": lambda *_: [],
    "publish_flow": lambda *_: None,
}


def install() -> None:
    os.environ.__class__ = _Environ

    from qualify_api.connections.resolver import InjectingCredentialResolver
    from qualify_api.whatsapp.client import BusinessProfile, FlowCreateResult, HttpWhatsAppClient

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

    def _without_meta(name: str, answer: Any) -> None:
        real = getattr(HttpWhatsAppClient, name)

        async def call(self: Any, *args: Any, **kwargs: Any) -> Any:
            if isinstance(self._graph, _NoMeta):
                return answer(*args)
            return await real(self, *args, **kwargs)

        setattr(HttpWhatsAppClient, name, call)

    _without_meta("create_flow", lambda *_: FlowCreateResult(f"e2e-{uuid4().hex}"))
    for name, answer in _FLOWS.items():
        _without_meta(name, answer)
    InjectingCredentialResolver.client_for = _client_for
    HttpWhatsAppClient.get_business_profile = _get_profile
    HttpWhatsAppClient.set_conversational_automation = _set_automation

    from qualify_api.whatsapp.menus import MenuDraftNotSaved, PostgresMenuRepository
    from sqlalchemy.exc import OperationalError

    save_draft = PostgresMenuRepository.save_draft
    publish_version = PostgresMenuRepository.publish_version

    def _save_draft(self: Any, *, tenant_id: UUID, **kwargs: Any) -> Any:
        if _on("menu-autosave-fails", tenant_id):
            raise MenuDraftNotSaved("08006")
        return save_draft(self, tenant_id=tenant_id, **kwargs)

    def _publish_version(self: Any, *, tenant_id: UUID, **kwargs: Any) -> Any:
        if _on("menu-publish-fails", tenant_id):
            raise OperationalError("", {}, Exception())
        return publish_version(self, tenant_id=tenant_id, **kwargs)

    PostgresMenuRepository.save_draft = _save_draft
    PostgresMenuRepository.publish_version = _publish_version

    # `Qualify` is not on the path yet at start-up; `tenant.py` imports only `uuid`.
    sys.path.append(str(Path(__file__).resolve().parents[3]))
    from Qualify import tenant

    tenant_uuid = tenant.tenant_uuid

    def _tenant_uuid(tenant_id: str) -> UUID | None:
        return None if _on("session-ended", tenant_id) else tenant_uuid(tenant_id)

    tenant.tenant_uuid = _tenant_uuid
