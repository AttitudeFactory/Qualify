"""«Tu logo» proposed from the social profile picture (m-25195038), on «Tu marca»'s logo
step and on its editor. Nothing is saved as logo or palette until the owner says yes:
«Sí, es mi logo» stages the picture as the logo, «Usar estos colores» puts its colours in
the palette. No new paid call: the picture is the copy kept in R2, else the one the
avatar proxy already has or fetches from the network's CDN."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator
from typing import Any
from uuid import UUID

import reflex as rx
from qualify_api.creative import logo_palette

from . import avatar_proxy, brand_documents
from . import brand_logo_vm as vm
from . import brand_proposal_vm as proposal_vm
from .auth_state import AuthState, brand_tenant_id
from .brand_finish import save_brand_kit
from .brand_minimal_vm import NETWORK_LABELS
from .brand_style_choice_state import StyleChoiceState
from .creative_state import CreativeState
from .creative_wizard_pages import (
    LOGO_SOURCE_PROFILE,
    BrandConnectState,
    BrandWizardState,
    _profile_avatar,
)
from .tenant import tenant_uuid
from .ui import callout, card
from .ui import tokens as T

logger = logging.getLogger(__name__)


def _read_kept(tenant_id: UUID, key: str) -> bytes:
    from .brand_finish import _r2_gate

    stream = _r2_gate().open_object(tenant_id, key)
    try:
        return stream.read()
    finally:
        close = getattr(stream, "close", None)
        if callable(close):
            close()


async def photo_bytes(
    tenant_id: UUID | None, *, kept_key: str, network: str, handle: str, url: str
) -> bytes | None:
    """The profile picture's bytes, or None. Never a paid read (`refresh` is not passed)."""
    if kept_key and tenant_id is not None:
        try:
            return await asyncio.to_thread(_read_kept, tenant_id, kept_key)
        except Exception as exc:  # noqa: BLE001 — the proxy's copy stands in
            logger.warning("logo card: kept picture unreadable: %s", type(exc).__name__)
    if network not in NETWORK_LABELS or not handle:
        return None
    found = await avatar_proxy.resolve_avatar(network, handle, url)
    return None if found is None else found[0]


async def account_of(state: rx.State) -> dict[str, Any]:
    """What identifies the session's picture (caller holds the lock)."""
    connect = await state.get_state(BrandConnectState)
    tenant = brand_tenant_id(await state.get_state(AuthState))
    return {
        "tenant_id": tenant_uuid(tenant) if tenant else None,
        "kept_key": connect.profile_pic_key,
        "network": connect.network,
        "handle": connect.profile_username,
        "username": connect.username,
        "url": connect.profile_pic,
    }


async def look(account: dict[str, Any]) -> tuple[bytes | None, str]:
    """(the picture, what keeps it from being proposed)."""
    data = await photo_bytes(
        account["tenant_id"],
        kept_key=account["kept_key"],
        network=account["network"],
        handle=account["handle"],
        url=account["url"],
    )
    problem = vm.photo_problem(
        network=account["network"],
        handle=account["handle"],
        username=account["username"],
        url=account["url"],
        data=data,
    )
    return data, problem


async def _loaded(state: rx.State) -> bool:
    """The stored kit and brandboard are in the session (caller holds the lock). A save
    from anything less would delete stored files or write a blank kit over the stored
    one."""
    creative = await state.get_state(CreativeState)
    wizard = await state.get_state(BrandWizardState)
    return creative._kit_draft_loaded and wizard._assets_loaded


async def _ready(state: rx.State) -> bool:
    """`_loaded`, saying why on the card when it is not."""
    if await _loaded(state):
        return True
    (await state.get_state(BrandWizardState)).logo_error = vm.NOT_LOADED_TEXT
    return False


async def _saved(state: LogoCardState) -> bool:
    """Save from the card. The card says so itself, so the page's own notice goes."""
    if not await save_brand_kit(state):
        return False
    async with state:
        (await state.get_state(CreativeState)).kit_notice = ""
        state.logo_saved = True
    return True


class LogoCardState(rx.State):
    """The card's own state. What it saves lives where the logo and palette always have
    (`BrandWizardState`, `CreativeState`)."""

    #: `brand_logo_vm.PROBLEM_*`, "" when the picture can be proposed.
    problem: str = ""
    #: The picture's colours, waiting for «Usar estos colores».
    colours: list[str] = []
    #: `brand_logo_vm.photo_id` the owner turned down: not offered again this session.
    declined: str = ""
    #: The editor's card is shown on this visit (the brand had no logo).
    offered: bool = False
    busy: bool = False
    #: The editor stored the confirmed picture: only then does «Elegir otros» say «Listo».
    logo_saved: bool = False

    @rx.var
    def colours_label(self) -> str:
        return proposal_vm.colours_label(len(self.colours))

    @rx.event(background=True)
    async def check_editor(self) -> None:
        """«Tu marca» once loaded: a brand without a logo gets the card."""
        async with self:
            self.offered, self.problem, self.colours = False, "", []
            wizard = await self.get_state(BrandWizardState)
            if not await _loaded(self) or wizard.logo_key or wizard.logo_versions:
                return
            account = await account_of(self)
            if self.declined == vm.photo_id(account["network"], account["handle"]):
                return
        _data, problem = await look(account)
        async with self:
            self.problem, self.offered = problem, True

    @rx.event(background=True)
    async def confirm(self, in_editor: bool) -> list[Any] | rx.event.EventSpec | None:
        """«Sí, es mi logo»: the picture becomes the logo; its colours are only shown.
        In the editor, with no colours the card leaves once saved, so a toast says so."""
        async with self:
            if self.busy or not await _ready(self):
                return
            self.busy = True
            account = await account_of(self)
        try:
            data, problem = await look(account)
            if problem or data is None:
                async with self:
                    self.problem = problem
                return
            colours = await asyncio.to_thread(logo_palette.extract_palette, data)
            async with self:
                wizard = await self.get_state(BrandWizardState)
                if not await wizard.stage_photo_logo(data):
                    return
                (await self.get_state(BrandConnectState)).logo_from_profile = True
                self.problem, self.colours, self.logo_saved = "", colours, False
            if not in_editor:
                return
            if await _saved(self):
                if colours:
                    return StyleChoiceState.load_card  # m-25042552: its card
                toast = brand_documents.notify(vm.DONE_TEXT, "info")
                return [toast, StyleChoiceState.load_card]
            if not colours:  # nothing else to answer: the question comes back, to retry
                async with self:
                    await (await self.get_state(BrandWizardState)).drop_photo_logo()
                    (await self.get_state(BrandConnectState)).logo_from_profile = False
        finally:
            async with self:
                self.busy = False

    @rx.event(background=True)
    async def use_colours(self, in_editor: bool) -> rx.event.EventSpec | None:
        """«Usar estos colores»: into the palette, next to the ones picked by hand."""
        async with self:
            if self.busy or not self.colours or not await _ready(self):
                return
            self.busy = True
            wizard = await self.get_state(BrandWizardState)
            await wizard.use_logo_colours(list(self.colours), LOGO_SOURCE_PROFILE)
            if not in_editor:
                self.colours = []
        try:
            if in_editor and await _saved(self):
                async with self:
                    self.colours = []  # only now does the card leave: a failed save keeps it
                return brand_documents.notify(vm.DONE_TEXT, "info")
            if in_editor:
                async with self:  # not taken yet: «Elegir otros» must find them out
                    await (await self.get_state(BrandWizardState)).retire_logo_colours()
        finally:
            async with self:
                self.busy = False

    @rx.event(background=True)
    async def choose_colours(self, in_editor: bool) -> AsyncIterator[rx.event.EventSpec]:
        """«Elegir otros»: nothing from the picture; the owner picks in the palette."""
        async with self:
            if self.busy:
                return
            self.colours = []
            done = self.logo_saved or not in_editor
        if done:
            yield brand_documents.notify(vm.DONE_TEXT, "info")
        if in_editor:
            from .brand_kit_editor import BrandEditState

            yield BrandEditState.open_and_show("paleta")
        else:
            from .brand_minimal import BrandMinimalState

            yield BrandMinimalState.next_step

    @rx.event(background=True)
    async def upload_other(self, in_editor: bool) -> AsyncIterator[rx.event.EventSpec]:
        """«Subir otro logo» / «Subir logo»: the upload opens, the picture's colours go
        and this picture is not offered again."""
        async with self:
            if self.busy:
                return
            connect = await self.get_state(BrandConnectState)
            self.declined = vm.photo_id(connect.network, connect.profile_username)
            self.problem, self.colours, self.offered = "", [], False
            connect.logo_from_profile = False
            wizard = await self.get_state(BrandWizardState)
            await wizard.drop_photo_logo()
            if not in_editor:
                wizard.has_logo = "si"
        if in_editor:
            from .brand_kit_editor import BrandEditState

            yield BrandEditState.open_and_show("brandboard")


def network_text(template: str, network: rx.Var[str], **props: Any) -> rx.Component:
    """`template`'s «{network}» as the network's name."""
    before, after = template.split("{network}")
    name = rx.match(network, *NETWORK_LABELS.items(), "")
    return rx.text(before, name, after, **props)


def colour_dot(colour: rx.Var[str]) -> rx.Component:
    """Decorative: the group says how many colours there are, not their codes."""
    return rx.box(
        width="2.25rem",
        height="2.25rem",
        border_radius="9999px",
        background=colour,
        border=T.BORDER,
        aria_hidden="true",
    )


def card_button(label: str, on_click: Any, **props: Any) -> rx.Component:
    """At least 44 px tall (N12)."""
    return rx.button(
        label,
        type="button",
        size="3",
        min_height="44px",
        width="100%",
        on_click=on_click,
        **props,
    )


def _button(label: str, on_click: Any, **props: Any) -> rx.Component:
    return card_button(label, on_click, disabled=LogoCardState.busy, **props)


def _column(*children: rx.Component) -> rx.Component:
    return rx.vstack(*children, spacing="3", align="center", width="100%")


_TEXT: dict[str, Any] = {"size": "3", "text_align": "center"}


def upload_instead(message: rx.Component, on_click: Any) -> rx.Component:
    """An edge state: why there is no proposal, and «Subir logo»."""
    return _column(message, card_button(vm.UPLOAD_LABEL, on_click))


def logo_card_body(*, in_editor: bool) -> rx.Component:
    """The card's one face: ¿Es tu logo? → its colours → listo; or why not. In the editor
    the card leaves instead of saying «listo», and keeps the question while it saves."""
    upload = LogoCardState.upload_other(in_editor)
    view = rx.cond(
        BrandWizardState.photo_logo_key != "",
        rx.cond(LogoCardState.colours.length() > 0, "colours", "ask" if in_editor else "done"),
        rx.cond(LogoCardState.problem != "", LogoCardState.problem, "ask"),
    )
    return _column(
        rx.match(
            view,
            (
                "ask",
                _column(
                    _profile_avatar("5.5rem", 28),
                    network_text(vm.ASK, BrandConnectState.network, **_TEXT),
                    _button(
                        vm.YES_LABEL,
                        LogoCardState.confirm(in_editor),
                        variant="soft",
                        loading=LogoCardState.busy,
                    ),
                    _button(vm.OTHER_LABEL, upload, variant="soft"),
                ),
            ),
            (
                "colours",
                _column(
                    rx.text(vm.COLOURS_TEXT, **_TEXT),
                    rx.hstack(
                        rx.foreach(LogoCardState.colours, colour_dot),
                        spacing="2",
                        flex_wrap="wrap",
                        justify="center",
                        width="100%",
                        role="group",
                        aria_label=LogoCardState.colours_label,
                    ),
                    _button(vm.USE_COLOURS_LABEL, LogoCardState.use_colours(in_editor)),
                    _button(
                        vm.OTHER_COLOURS_LABEL,
                        LogoCardState.choose_colours(in_editor),
                        variant="soft",
                    ),
                ),
            ),
            ("done", _column(_profile_avatar("5.5rem", 28), rx.text(vm.DONE_TEXT, **_TEXT))),
            (vm.PROBLEM_SMALL, upload_instead(rx.text(vm.SMALL_TEXT, **_TEXT), upload)),
            (
                vm.PROBLEM_UNSEEN,
                upload_instead(
                    network_text(vm.UNSEEN_TEXT, BrandConnectState.network, **_TEXT), upload
                ),
            ),
            upload_instead(rx.text(vm.NO_PICTURE_TEXT, **_TEXT), upload),
        ),
        rx.cond(BrandWizardState.logo_error != "", callout(BrandWizardState.logo_error, "error")),
    )


def editor_card_shown(closed: rx.Var[bool]) -> rx.Var[bool]:
    """`brand_logo_vm.editor_card_shown` on the page's vars."""
    return vm.editor_card_shown(
        offered=LogoCardState.offered,
        closed=closed,
        missing=(BrandWizardState.logo_key == "") & (BrandWizardState.logo_versions.length() == 0),
        from_photo=BrandWizardState.photo_logo_key != "",
        waiting=(LogoCardState.colours.length() > 0) | LogoCardState.busy,
    )


def logo_section_hidden(closed: rx.Var[bool]) -> rx.Var[bool]:
    """`brand_logo_vm.logo_section_hidden` on the page's vars."""
    return vm.logo_section_hidden(
        card_shown=editor_card_shown(closed),
        no_extras=BrandWizardState.brand_extras.length() == 0,
    )


def editor_card_fills(closed: rx.Var[bool]) -> rx.Var[bool]:
    """Whether the card on «Tu marca» is showing a filled button («Usar estos colores» or
    «Subir logo»): no other card of the page may show one then (§10.20-3)."""
    filled = rx.cond(
        BrandWizardState.photo_logo_key != "",
        LogoCardState.colours.length() > 0,
        LogoCardState.problem != "",
    )
    return editor_card_shown(closed) & filled.bool()


def editor_logo_card(*, closed: rx.Var[bool]) -> rx.Component:
    """The same card on «Tu marca», until the logo is saved. `closed`: no
    section is open (its unsaved changes must not ride on the card's save)."""
    shown = editor_card_shown(closed)
    return rx.fragment(
        rx.box(display="none", on_mount=LogoCardState.check_editor),
        rx.cond(
            shown,
            card(
                rx.vstack(
                    rx.heading(vm.TITLE, size="4", as_="h2"),
                    logo_card_body(in_editor=True),
                    spacing="3",
                    width="100%",
                    align="center",
                ),
                width="100%",
            ),
        ),
    )
