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
    DAILY_PROPOSALS,
    OWNER_TEXT,
    READ_FAILED,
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
    "Leemos los textos que ya publicaste y te proponemos cómo mover estos controles. Nada "
    "cambia en tu marca hasta que toques «Guardar». Puedes pedirlo "
    f"{DAILY_PROPOSALS} veces al día."
)
WORKING_TEXT = (
    "Leyendo tus publicaciones. Suele tardar unos segundos. Deja esta sección abierta para "
    "ver la propuesta."
)
READY_TEXT = "Lista la propuesta. Léela y decide si la usas."
ACCEPTED = "Listo, movimos tus controles. Revísalos y guarda para conservarlos."
_ASK_ID = "tono-pedir"
_TITLE_ID = "tono-propuesta"
_NO_BRAND = "No encontramos tu marca. Recarga la página en un momento."


def _focus(element_id: str) -> rx.event.EventSpec:
    """The focus to `element_id` once it is drawn and can take it, only when the control
    that had it is gone or locked: someone working in another control stays there."""
    return rx.call_script(
        "(() => { let left = 60; const go = () => {"
        f" const el = document.getElementById('{element_id}');"
        " if (!el || el.disabled) { if (left-- > 0) requestAnimationFrame(go); return; }"
        " const now = document.activeElement;"
        f" if (now && now !== document.body && now.id !== '{_ASK_ID}') return;"
        " el.focus({preventScroll: true}); el.scrollIntoView({block: 'nearest'});"
        " }; requestAnimationFrame(go); })()"
    )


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
    #: Tone of `note`: "ok" after accepting, "error" when something failed, "info" for the
    #: other reasons there is no proposal.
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
    async def propose(self) -> rx.event.EventSpec | None:
        async with self:
            if self.status == WORKING and self._process == PROCESS:
                return None
            tenant = (await self.get_state(AuthState)).session_tenant_id
            tenant_id = tenant_uuid(tenant) if tenant else None
            if tenant_id is None or not await _voice_is_open(self):
                return None
            self._clear()
            run = uuid4().hex
            self.status, self._run, self._process, self._tenant = WORKING, run, PROCESS, tenant
        proposal: ToneProposal | None = None
        note, tone = "", "info"
        try:
            brand_id = await asyncio.to_thread(default_brand_id, tenant_id)
            if brand_id is None:
                note, tone = _NO_BRAND, "error"
            else:
                proposal = await asyncio.to_thread(_propose, tenant_id, brand_id)
        except ToneRefused as refused:
            logger.info("tone proposal refused: code=%s %s", refused.code, refused)
            note = refused.owner_message
            tone = "error" if refused.code in (UNAVAILABLE, READ_FAILED) else "info"
        except Exception:  # noqa: BLE001 — the controls stay as they are, and the owner knows
            logger.exception("tone proposal failed")
            note, tone = OWNER_TEXT[UNAVAILABLE], "error"
        async with self:
            if self._run != run:
                return None  # opened again, or another business: this answer is nobody's
            if not await self._still_here():
                self._clear()
                return None
            if proposal is None:
                self._clear()
                self.note, self.note_tone = note, tone
                return _focus(_ASK_ID)
            self.status, self.axes = READY, rows(proposal)
            self._values = {axis.field: axis.value for axis in proposal.axes}
            return _focus(_TITLE_ID)

    async def _still_here(self) -> bool:
        """The section is open and the business is the one that asked."""
        tenant = (await self.get_state(AuthState)).session_tenant_id
        return bool(tenant) and tenant == self._tenant and await _voice_is_open(self)

    @rx.event
    async def accept(self) -> rx.event.EventSpec | None:
        """Move the controls that have a suggestion. Saving is still the owner's."""
        if self.status != READY:
            return None
        if not await self._still_here():
            self._clear()
            return None
        creative = await self.get_state(CreativeState)
        if creative.kit_saving:
            return None
        for field, value in self._values.items():
            setattr(creative, f"tone_{field}", value)
        self._clear()
        self.note, self.note_tone = ACCEPTED, "ok"
        return _focus(_ASK_ID)

    @rx.event
    def discard(self) -> rx.event.EventSpec:
        self._clear()
        return _focus(_ASK_ID)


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


def _status() -> rx.Component:
    """The one live region of the panel: always mounted, so each step is announced."""
    state = ToneProposalState
    note = rx.match(
        state.note_tone,
        ("ok", callout(state.note, "ok", live=False)),
        ("error", callout(state.note, "error", live=False)),
        callout(state.note, "info", live=False),
    )
    text = rx.match(state.status, (WORKING, WORKING_TEXT), (READY, READY_TEXT), ASK_HELP)
    return rx.box(
        rx.cond(state.note != "", note, rx.text(text, size="2", color=T.TEXT_MUTED)),
        role="status",
        width="100%",
    )


def tone_proposal_panel() -> rx.Component:
    """Between «Cómo suena tu marca» and its four controls. Only with a session: a draft
    before the login has no business to read nor to charge the call to."""
    state = ToneProposalState
    ask = rx.button(
        rx.icon("sparkles", size=T.ICON_SM),
        ASK_LABEL,
        id=_ASK_ID,
        variant="soft",
        size="2",
        min_height=T.TAP,
        on_click=state.propose,
        loading=state.status == WORKING,
        disabled=CreativeState.kit_saving,
    )
    proposal = suggestion_card(
        "Así suenan tus publicaciones",
        rx.vstack(
            rx.foreach(state.axes, _row),
            rx.text(
                "Si la usas, movemos los controles de abajo. Todavía puedes ajustarlos: nada "
                "se guarda hasta que toques «Guardar».",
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
        title_id=_TITLE_ID,
    )
    return rx.cond(
        AuthState.is_authenticated,
        rx.vstack(
            rx.cond(state.status != READY, ask),
            _status(),
            rx.cond(state.status == READY, proposal),
            on_mount=state.enter,
            spacing="2",
            width="100%",
            align_items="start",
        ),
    )
