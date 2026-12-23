"""«El estilo de tu marca» in Tu marca (m-25042545): the style in use, the previous ones and
going back to one. With the brand's visual system off (`brand_style_enabled`) nothing is read
and no event writes."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator
from uuid import UUID, uuid4

import reflex as rx
from qualify_api.creative.brand_style import StyleAssetGone
from qualify_api.creative.brand_style_switch import brand_style_enabled

from . import brand_documents
from . import brand_style_provider as provider
from . import brand_style_vm as vm
from .auth_state import AuthState
from .catalog_gallery_vm import StyleImageVM
from .tenant import tenant_uuid

logger = logging.getLogger(__name__)

HEADING_ID = "estilo-titulo"
WARNING_ID = "estilo-aviso"
BACK_ID = "estilo-volver-"


async def _session(state: rx.State) -> tuple[UUID | None, str]:
    """(the business, the login) when the switch is on for it, else (None, "")."""
    auth = await state.get_state(AuthState)
    # a signed-in business only: a pre-login draft has no style to go back to
    tenant_id = tenant_uuid(auth.session_tenant_id) if auth.session_tenant_id else None
    if tenant_id is None or not brand_style_enabled(tenant_id):
        return None, ""
    return tenant_id, auth._auth_user_id


class BrandStyleState(rx.State):
    enabled: bool = False
    loading: bool = False
    load_error: str = ""
    #: The style in use ({} when the brand has none: no card).
    current: dict[str, str] = {}
    previous: list[dict[str, str]] = []
    more: list[dict[str, str]] = []
    #: m-25389266: the images the style in use draws ([] also when they cannot be read).
    images: list[StyleImageVM] = []
    warning: str = ""
    dialog_open: bool = False
    chosen_id: str = ""
    chosen_name: str = ""
    busy: bool = False
    #: Where the focus goes when the dialog closes (an element id).
    focus_id: str = ""
    #: The activation's `request_key` and the style it was made for: a retry of the same
    #: style sends the same key, so it can never be recorded twice.
    _key: str = ""
    _key_for: str = ""

    @rx.var
    def has_style(self) -> bool:
        return bool(self.current)

    @rx.var
    def has_previous(self) -> bool:
        return bool(self.previous)

    @rx.var
    def images_title(self) -> str:
        return vm.images_title(len(self.images))

    @rx.var
    def more_label(self) -> str:
        return f"{vm.MORE_LABEL} ({len(self.more)})"

    def _clear(self) -> None:
        self.enabled = self.loading = self.busy = self.dialog_open = False
        self.load_error = self.warning = self.chosen_id = self.chosen_name = ""
        self.focus_id = self._key = self._key_for = ""
        self.current, self.previous, self.more = {}, [], []
        self.images = []

    def _show(self, current: dict[str, str], previous: list[dict[str, str]]) -> None:
        self.current = current
        self.previous, self.more = previous[: vm.SHOWN], previous[vm.SHOWN :]
        self.load_error = ""

    async def _reload(self, tenant_id: UUID) -> bool | None:
        """Read the history again and show it. False (the rows stay) when it cannot be read;
        None (nothing written) when the session is no longer that business's."""
        try:
            read = await asyncio.to_thread(provider.load_styles, tenant_id)
        except Exception as exc:  # noqa: BLE001 — the section says so, the page still works
            logger.warning("brand style not read: %s", type(exc).__name__)
            read = None
        images: list[StyleImageVM] = []
        if read is not None and read[0]:
            try:
                images = await asyncio.to_thread(
                    provider.load_style_images, tenant_id, UUID(read[0]["id"])
                )
            except Exception as exc:  # noqa: BLE001 — the card shows without them
                logger.warning("brand style images not read: %s", type(exc).__name__)
        async with self:
            if (await _session(self))[0] != tenant_id:
                self._clear()
                return None
            if read is None:
                return False
            self._show(*read)
            self.images = images
        return True

    @rx.event(background=True)
    async def load(self) -> None:
        """On mount, and «Reintentar»."""
        async with self:
            tenant_id, _login = await _session(self)
            self._clear()
            if tenant_id is None:
                return
            self.enabled = self.loading = True
        read = await self._reload(tenant_id)
        if read is None:
            return
        async with self:
            self.loading = False
            if not read:
                self.load_error = vm.LOAD_FAILED

    @rx.event
    async def ask(self, version_id: str) -> None:
        """«Volver a este»: the confirmation."""
        tenant_id, _login = await _session(self)
        if tenant_id is None:
            self._clear()
            return
        row = next((r for r in self.previous + self.more if r["id"] == version_id), None)
        if row is None or self.busy:
            return
        if self._key_for != version_id:
            self._key, self._key_for = uuid4().hex, version_id
        self.chosen_id, self.chosen_name = version_id, row["name"]
        self.focus_id = BACK_ID + version_id
        self.warning = ""
        self.dialog_open = True

    @rx.event
    def set_dialog_open(self, value: bool) -> None:
        """Esc and «Cancelar»; ignored while the change is being saved."""
        if not value and not self.busy:
            self.dialog_open = False

    @rx.event(background=True)
    async def confirm(self) -> AsyncIterator[rx.event.EventSpec | None]:
        async with self:
            if self.busy or not self.dialog_open:
                return
            tenant_id, login = await _session(self)
            if tenant_id is None:
                self._clear()
                return
            self.busy = True
            chosen, name, key = self.chosen_id, self.chosen_name, self._key
        returned = False
        try:
            await asyncio.to_thread(
                provider.go_back,
                tenant_id,
                UUID(chosen),
                request_key=key,
                auth_user_id=login,
            )
            returned = True
        except StyleAssetGone:
            async with self:
                self.busy = self.dialog_open = False
                self.warning, self.focus_id = vm.asset_gone(name), WARNING_ID
                self._key = self._key_for = ""
            return
        except Exception as exc:  # noqa: BLE001 — what was stored decides what is said
            logger.warning("brand style not restored: %s", type(exc).__name__)
        # whatever happened (a failure after the commit, another tab), the reload decides
        read = await self._reload(tenant_id)
        if read is None:
            return
        async with self:
            self.busy = self.dialog_open = False
            done = read and self.current.get("id") == chosen
            if done:
                self.focus_id = HEADING_ID
            else:
                self.focus_id = WARNING_ID
                if read:
                    self.warning = vm.FAILED
                else:
                    self.load_error = vm.UNCONFIRMED
            # a key that returned without making its style the one in use is spent (it was
            # recorded before and replaced since): the next try needs a new one
            if done or (read and returned):
                self._key = self._key_for = ""
        if done:
            yield brand_documents.notify(vm.done(name), "ok")
