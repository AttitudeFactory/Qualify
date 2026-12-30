"""«Proponer desde mis publicaciones», in Voz y tono of /brand/kit (m-25446178): the owner
asks, Qualify reads what the business already published and proposes the four controls, each
with a reason and a fragment of a publication. «Usar esta propuesta» moves the controls of
the open section and nothing else: the owner still adjusts them and saves as always, and
«Cancelar» puts back what was there.

A thin adapter over `qualify_api.creative.tone_proposal`: this state holds only what the
panel shows and which press it is waiting for (`_run`). An answer whose press is no longer
that one — the section was closed or opened again, the page reloaded, the business changed
— is dropped."""

from __future__ import annotations

import asyncio
import logging
from uuid import UUID, uuid4

import reflex as rx
from qualify_api.creative.tone_proposal import (
    OWNER_TEXT,
    UNAVAILABLE,
    ToneProposal,
    ToneProposalService,
    ToneRefused,
)

from .auth_state import AuthState
from .creative_provider import default_brand_id
from .creative_state import CreativeState
from .process_token import PROCESS
from .tenant import tenant_uuid
from .tone_proposal_vm import ToneRow, rows
from .ui import callout, suggestion_card
from .ui import tokens as T

logger = logging.getLogger(__name__)

IDLE = ""
WORKING = "working"
READY = "ready"

ASK_LABEL = "Proponer desde mis publicaciones"
ASK_HELP = (
    "Leemos lo que ya publicaste y te decimos cómo suenas. Tú decides si lo usas: "
    "tus controles no se mueven solos."
)
WORKING_TEXT = "Leyendo tus publicaciones. Puede tardar hasta un minuto."
ACCEPTED = "Listo, movimos tus controles. Revísalos y guarda para conservarlos."
_NO_BRAND = "No encontramos tu marca. Recarga la página en un momento."


def _propose(tenant_id: UUID, brand_id: UUID) -> ToneProposal:
    """Blocking: the service. A name of its own so the tests answer for it."""
    return ToneProposalService.production().propose(tenant_id=tenant_id, brand_id=brand_id)


async def _voice_is_open(state: rx.State) -> bool:
    # the editor's module draws this panel, so it cannot be imported at the top
    from .brand_kit_editor import VOICE_SECTION, BrandEditState  # noqa: PLC0415

    return (await state.get_state(BrandEditState)).open_section == VOICE_SECTION


class ToneProposalState(rx.State):
    status: str = IDLE
    axes: list[ToneRow] = []
    note: str = ""
    #: Tone of `note`: "ok" after accepting, "info" when there is no proposal.
    note_tone: str = "info"

    #: The press the panel waits for; "" = none, and any answer that arrives is dropped.
    _run: str = ""
    #: The process that is working on it (`process_token`).
    _process: str = ""
    #: The business the proposal was made for, and its values by field.
    _tenant: str = ""
    _values: dict[str, int] = {}

    def _clear(self) -> None:
        self.status, self.axes, self.note, self.note_tone = IDLE, [], "", "info"
        self._run, self._process, self._tenant, self._values = "", "", "", {}

    @rx.event
    def enter(self) -> None:
        """The section was opened: whatever an earlier opening asked for is not its own."""
        self._clear()

    @rx.event(background=True)
    async def propose(self) -> None:
        async with self:
            if self.status == WORKING and self._process == PROCESS:
                return
            tenant = (await self.get_state(AuthState)).session_tenant_id
            tenant_id = tenant_uuid(tenant) if tenant else None
            if tenant_id is None or not await _voice_is_open(self):
                return
            self._clear()
            run = uuid4().hex
            self.status, self._run, self._process, self._tenant = WORKING, run, PROCESS, tenant
        proposal: ToneProposal | None = None
        try:
            brand_id = await asyncio.to_thread(default_brand_id, tenant_id)
            if brand_id is None:
                note = _NO_BRAND
            else:
                proposal = await asyncio.to_thread(_propose, tenant_id, brand_id)
                note = ""
        except ToneRefused as refused:
            logger.info("tone proposal refused: code=%s %s", refused.code, refused)
            note = refused.owner_message
        except Exception:  # noqa: BLE001 — the controls stay as they are, and the owner knows
            logger.exception("tone proposal failed")
            note = OWNER_TEXT[UNAVAILABLE]
        async with self:
            if self._run != run:
                return  # opened again, or another business: this answer is nobody's
            if not await self._still_here():
                self._clear()
                return
            if proposal is None:
                self._clear()
                self.note = note
                return
            self.status, self.axes = READY, rows(proposal)
            self._values = {axis.field: axis.value for axis in proposal.axes}

    async def _still_here(self) -> bool:
        """The section is open and the business is the one that asked."""
        tenant = (await self.get_state(AuthState)).session_tenant_id
        return bool(tenant) and tenant == self._tenant and await _voice_is_open(self)

    @rx.event
    async def accept(self) -> None:
        """Move the controls that have a suggestion. Saving is still the owner's."""
        if self.status != READY:
            return
        if not await self._still_here():
            self._clear()
            return
        creative = await self.get_state(CreativeState)
        if creative.kit_saving:
            return
        for field, value in self._values.items():
            setattr(creative, f"tone_{field}", value)
        self._clear()
        self.note, self.note_tone = ACCEPTED, "ok"

    @rx.event
    def discard(self) -> None:
        self._clear()


def _row(row: rx.Var[ToneRow]) -> rx.Component:
    return rx.vstack(
        rx.text(
            row.title,
            size="2",
            weight="medium",
            color=rx.cond(row.found, T.TEXT_STRONG, T.TEXT_MUTED),
        ),
        rx.text(row.reason, size="2", color=T.TEXT_MUTED),
        rx.cond(
            row.found,
            rx.text(row.quote, size="2", overflow_wrap="anywhere"),
        ),
        spacing="1",
        width="100%",
        align_items="start",
    )


def tone_proposal_panel() -> rx.Component:
    """Between «Cómo suena tu marca» and its four controls."""
    state = ToneProposalState
    ask = rx.vstack(
        rx.button(
            rx.icon("sparkles", size=T.ICON_SM),
            ASK_LABEL,
            variant="soft",
            size="2",
            min_height=T.TAP,
            on_click=state.propose,
            loading=state.status == WORKING,
            disabled=CreativeState.kit_saving,
        ),
        # one live region for the press and its outcome, always drawn so it is announced
        rx.box(
            rx.cond(
                state.status == WORKING,
                rx.text(WORKING_TEXT, size="2", color=T.TEXT_MUTED),
                rx.cond(
                    state.note != "",
                    rx.cond(
                        state.note_tone == "ok",
                        callout(state.note, "ok", live=False),
                        callout(state.note, "info", live=False),
                    ),
                    rx.text(ASK_HELP, size="2", color=T.TEXT_MUTED),
                ),
            ),
            role="status",
            width="100%",
        ),
        spacing="2",
        width="100%",
        align_items="start",
    )
    proposal = suggestion_card(
        "Así suenan tus publicaciones",
        rx.vstack(
            rx.foreach(state.axes, _row),
            rx.text(
                "Si la usas, movemos los controles de abajo. Se conserva cuando guardes.",
                size="2",
                color=T.TEXT_MUTED,
            ),
            spacing="4",
            width="100%",
            align_items="start",
        ),
        use_label="Usar esta propuesta",
        on_use=state.accept,
        other_label="Descartar",
        on_other=state.discard,
        disabled=CreativeState.kit_saving,
    )
    return rx.box(
        rx.cond(state.status == READY, proposal, ask),
        on_mount=state.enter,
        width="100%",
    )
