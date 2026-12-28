"""/brand — «Tu marca» in five steps (m-24848529, MARCA-4).

The founder's decision 6 (2026-10-23): the mandatory Brand Kit is five named steps —
① Tus redes (with «No tengo redes») ② Tu negocio y rubro ③ Tu logo ④ Tus colores
⑤ Cómo hablas — and finishing them unlocks the app (`brand_finish.save_brand_kit`
marks the kit finished and sets `AuthState.brand_kit_complete`). Typography, banned
words, the recorded voice and the referentes are «Mejora tu marca (opcional)»: they
live in the Brand Kit editor (/brand/kit) and in the old flows, still routable.

This page replaces the old «¿Tienes redes sociales?» fork. Every control is the old
wizards' own renderer on the same `CreativeState` / `BrandWizardState` /
`BrandConnectState` fields, so a draft started in either old flow is read back as it was
(`BrandWizardState.load_saved_assets`, `BrandConnectState.load_saved_details`), and the
step it resumes on is mapped by name (`brand_minimal_vm.step_from_progress`). Only the
cursor and the one example phrase are this module's (`BrandMinimalState`).

Architect review (2026-10-23): Tus redes first; `persist_brand_kit(adopt_voice=True)`
after step 5 (what `save_brand_kit` does); progress by step name; no ADR.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator
from typing import Any
from uuid import UUID

import reflex as rx
from qualify_api.creative.brand_prefill_review import (
    Notice,
    PrefillReview,
    owner_started,
    review_of,
)
from sqlalchemy.exc import SQLAlchemyError

from . import brand_answers_vm as answers_vm
from . import brand_documents, brand_upload_vm
from . import brand_logo_vm as logo_vm
from . import brand_minimal_vm as vm
from .auth_state import AuthState, brand_tenant_id
from .brand_answers import BrandAnswersState, answers_body, answers_header
from .brand_logo_card import (
    LogoCardState,
    account_of,
    logo_card_body,
    look,
    network_text,
    upload_instead,
)
from .brand_proposal import BrandProposalState, approved_notice, proposal_review, read_notice
from .creative_state import CreativeState
from .creative_wizard_pages import (  # the wizards' own controls, shared on purpose
    _BRANDBOARD_CARD_MAX,
    _BRANDBOARD_COLUMN_MAX,
    _CONTROL_RADIUS,
    _FINISH_DRAFT_LABEL,
    _FINISH_LABEL,
    _LOGO_VERSION_ACCEPT,
    _PALETTE_VERSION_ORDER,
    COUNTRY_OPTIONS,
    HAS_LOGO_PROFILE,
    BrandConnectState,
    BrandWizardState,
    _asset_src,
    _brand_extras,
    _brand_ready_card,
    _change_email_button,
    _choice_card,
    _connect_loading,
    _connect_step_account,
    _connect_step_profile,
    _explain_finish_failure,
    _finish_navigation,
    _labeled_area,
    _labeled_input,
    _logo_step_complete,
    _logo_versions,
    _progress_trigger,
    _remove_button,
    _select_field,
    _step_body,
    _step_logo,
    _step_palette,
    _tone_sliders,
    _wizard_shell,
    exit_label,
    kit_load_failed_card,
    leave_flow,
    step_param,
)
from .tenant import tenant_uuid
from .ui import (
    callout,
    card,
    dropzone,
    loading_spinner,
    page_body,
    page_header,
    signal_pill,
    skeleton_card,
    step_foot,
    step_frame,
    step_head,
    step_sync,
)
from .ui import tokens as T
from .ui.steps import step_entry_script
from .ui.steps_vm import DIR_NEXT, NEXT_LABEL, guard_step, parse_step_param, step_direction

logger = logging.getLogger(__name__)

#: Where a finished kit goes from /brand: the editor, as before (m-24848529 keeps it).
_EDITOR_ROUTE = "/brand/kit"

#: Tu logo's answers (value, title, blurb) — one screen: answering opens the upload or
#: the three questions right below, without a «siguiente paso».
_LOGO_ANSWERS: tuple[tuple[str, str, str], ...] = (
    ("si", "Sí, ya tengo logo", "Súbelo aquí y lo usamos tal cual."),
    ("no", "Todavía no tengo", "Cuéntanos en tres preguntas cómo te lo imaginas."),
)
_LOGO_FROM_PROFILE = (
    HAS_LOGO_PROFILE,
    "Usar mi foto de perfil",
    "Usa la imagen de tu perfil como logo.",
)

#: Cómo hablas' one example (the ticket's exact question): it fills `do_examples`, so
#: the kit can be read for its voice (`readiness`: at least one example).
_PHRASE_LABEL = "¿Cómo le dirías a un cliente que llegó el combo nuevo?"
_PHRASE_PLACEHOLDER = "Ej.: ¡Llegó el combo nuevo! Pásate hoy y pruébalo."

#: Tu logo on «Sí» (UX review): ONE upload. It fills the version the palette reads
#: first (`_PALETTE_VERSION_ORDER`); the four versions and «Otros elementos» wait
#: behind «Tengo otras versiones de mi logo (opcional)».
_MAIN_LOGO_VERSION = _PALETTE_VERSION_ORDER[0]
_MAIN_LOGO_UPLOAD_ID = "brand_minimal_logo"

#: Countries Tu negocio y rubro can name (`account_country`).
_KNOWN_COUNTRIES = frozenset(code for code, _name in COUNTRY_OPTIONS)


class BrandMinimalState(rx.State):
    """The five steps' cursor (a step NAME, `brand_minimal_vm.STEP_NAMES`) and the one
    example phrase. Every kit field stays where it was (`CreativeState`), with the logo
    files in `BrandWizardState` and the social account and rubro in `BrandConnectState`."""

    step: str = vm.FIRST_STEP
    #: Cómo hablas' phrase, mirrored into `CreativeState.kit_do_examples` on every change.
    phrase: str = ""
    #: `enter` finished deciding the step: until then the page shows its loading card,
    #: so an owner coming back never sees Tus redes flash before their own step.
    entered: bool = False
    #: Tu logo: the four versions and «Otros elementos» are open (behind a soft button).
    more_logo_versions: bool = False
    #: Tu negocio y rubro: país and ciudad are open (behind «Más opciones»).
    show_place: bool = False
    #: The account's country (a session only), put back when a read profile is forgotten.
    account_country: str = ""
    #: `data-dir` of the step frame's body (PASOS-4): the side the next step comes from.
    direction: str = DIR_NEXT
    #: `enter` decided the step on THIS visit: only then may `step_sync` write the
    #: address (cleared when the frame unmounts, `leave_frame`).
    synced: bool = False
    steps_epoch: int = 0
    _entry_hydrated: bool = False
    #: Why the owner is here when another page sent them (`?desde=`, N1): «Para usar
    #: Por responder, primero termina tu marca…». Cleared on the first step change.
    gate_notice: str = ""
    #: m-24973636: the Alta is still reading the owner's account (its prefill job is
    #: queued, retrying or running): «Tu marca todavía se está preparando» instead of
    #: empty steps the proposal would later be refused over (`owner_started`).
    preparing: bool = False
    #: m-25249767: `enter` could not read what is saved — «Reintentar», never Tus redes
    #: as if the owner had nothing (save-as-you-go would then write over the real kit).
    entry_failed: bool = False
    preparing_network: str = ""
    #: «Empezar sin esperar»: this session no longer waits on the proposal.
    _skip_preparing: bool = False
    #: A `wait_for_prefill` loop is running for this session (one at a time).
    _waiting: bool = False

    @rx.var
    def preparing_text(self) -> str:
        return vm.preparing_text(self.preparing_network)

    @rx.var
    def step_number(self) -> int:
        """0-based position."""
        return vm.step_index(self.step)

    @rx.var
    def n(self) -> int:
        """«Paso N de 5» and `?paso=N`: the 1-based position (every step is visible)."""
        return vm.step_index(self.step) + 1

    @rx.var
    def is_last(self) -> bool:
        return self.step == vm.LAST_STEP

    async def _live_facts(self) -> vm.KitFacts:
        """What the session holds now, as `KitFacts` (the browser's «atrás» decides on
        it, not on the database)."""
        connect = await self.get_state(BrandConnectState)
        wizard = await self.get_state(BrandWizardState)
        creative = await self.get_state(CreativeState)
        return vm.KitFacts(
            socials_answered=bool(connect.profile_username) or connect.started_without_socials,
            rubro=connect.rubro_text,
            positioning=creative.kit_positioning,
            audience=creative.kit_audience,
            has_logo_answer=vm.logo_answered(
                wizard.has_logo,
                has_files=bool(wizard.logo_versions or wizard.brand_extras),
                brief=wizard.logo_brief_1,
                from_profile=HAS_LOGO_PROFILE,
            ),
            palette=creative.kit_palette,
            example=self.phrase,
        )

    def _go(self, name: str) -> None:
        if name != self.step:
            self.gate_notice = ""
        self.direction = step_direction(
            vm.step_index(self.step) + 1, vm.step_index(name) + 1, self.direction
        )
        self.step = name

    @rx.event
    def leave_frame(self) -> None:
        """The frame unmounted — the owner left /brand (the page's other faces never
        unmount it, m-24973636): the next visit's first render must not write this
        visit's step into the address (`step_sync`), and nobody waits on the Alta here."""
        self.synced = False
        self.preparing = False
        self._waiting = False  # a loop the server lost (restart) never blocks the next one

    @rx.event
    def skip_preparing(self) -> None:
        """«Empezar sin esperar»: the five steps now; the proposal is not waited for."""
        self._skip_preparing = True
        self.preparing = False

    @rx.event(background=True)
    async def wait_for_prefill(self) -> AsyncIterator[rx.event.EventSpec | None]:
        """While «todavía se está preparando» shows, look again every few seconds; once
        the Alta's job settled (proposal written, or the account could not be read),
        `enter` decides the page again. Never holds the lock while it waits."""
        async with self:
            if self._waiting:  # one loop per session
                return
            self._waiting = True
        try:
            for _round in range(_WAIT_ROUNDS):
                await asyncio.sleep(_WAIT_EVERY_SECONDS)
                async with self:
                    if not self.preparing:
                        return
                    tenant = brand_tenant_id(await self.get_state(AuthState))
                tenant_id = tenant_uuid(tenant) if tenant else None
                if tenant_id is None:
                    return
                try:
                    network = await asyncio.to_thread(_prefill_waiting, tenant_id)
                except SQLAlchemyError as exc:
                    logger.warning("brand minimal: prefill unreadable: %s", type(exc).__name__)
                    continue
                if network is None:
                    yield BrandMinimalState.enter
                    return
        finally:
            async with self:
                self._waiting = False

    @rx.event
    async def pop_step(self) -> None:
        """The browser's «atrás»/«adelante» (`step_frame(on_pop=...)`): the step in
        `?paso=`, never past the first step still unanswered (`steps_vm.guard_step`).
        Idempotent: `enter` may answer the same «atrás» too."""
        raw = step_param(self)
        if raw is None or not self.entered:
            return
        requested = parse_step_param(raw, vm.TOTAL_STEPS)
        target = guard_step(requested, vm.step_completes(await self._live_facts()))
        self._go(vm.STEP_NAMES[target - 1])

    @rx.event(background=True)
    async def persist_progress(self) -> None:
        """Fired on every step change (`_progress_trigger`): the half-written kit and the
        step's NAME go to the database (`brand_finish.save_progress`)."""
        from .brand_finish import MINIMAL_FLOW, save_progress

        await save_progress(self, MINIMAL_FLOW)

    @rx.event(background=True)
    async def enter(self) -> AsyncIterator[rx.event.EventSpec | None]:
        """On page load: a finished kit goes to the editor; a draft (of this flow, or of
        either old one) opens on the step that holds its data, never past the first gap
        (`brand_minimal_vm.resume_step`); nothing saved opens on Tus redes. Read from the
        database itself, so it does not depend on the order the page's loads land in."""
        async with self:
            self.synced = False
            # the browser's «atrás» inside the flow (`?paso=` already there) keeps the
            # step on screen while the entry is read: no «Cargando» flash per step
            if not (self.entered and step_param(self) is not None):
                self.entered = False
            auth = await self.get_state(AuthState)
            tenant = brand_tenant_id(auth)
            in_session = auth.session_tenant_id != ""
        tenant_id = tenant_uuid(tenant) if tenant else None
        entry: _Entry | None = None
        account_country = ""
        if tenant_id is not None:
            try:
                entry = await asyncio.to_thread(_read_entry, tenant_id)
                if in_session:
                    account_country = await asyncio.to_thread(_read_account_country, tenant_id)
            except SQLAlchemyError as exc:
                logger.warning("brand minimal: entry unreadable: %s", type(exc).__name__)
                async with self:
                    self.entry_failed = True
                    self.entered = True
                return
        async with self:
            self.entry_failed = False
        if entry is not None and entry.finished:
            async with self:
                self.entered = True
            yield rx.redirect(_EDITOR_ROUTE)
            return
        async with self:
            # m-24852199: a proposal from the Alta, or why there is none
            (await self.get_state(BrandProposalState)).show(
                entry.review if entry is not None else PrefillReview(),
                owner=(tenant_id, entry.brand_id)
                if tenant_id is not None and entry is not None and entry.brand_id is not None
                else None,
            )
            self.account_country = vm.account_country("", account_country, _KNOWN_COUNTRIES)
            self.more_logo_versions = False
            self.show_place = False
            raw = step_param(self)
            label = entry_label(self.router.url.query_parameters.get(vm.GATE_PARAM, ""))
            facts = entry.facts if entry is not None else vm.KitFacts()
            self.gate_notice = vm.gate_notice(label, len(vm.missing_steps(facts))) if label else ""
            if entry is not None and not self._entry_hydrated:
                self.phrase = entry.facts.example
                connect = await self.get_state(BrandConnectState)
                progress = entry.progress
                if progress.get("started_without_socials"):
                    connect.started_without_socials = True
                if progress.get("profile_pic_is_real"):
                    connect.profile_pic_is_real = True
                if progress.get("logo_from_profile"):
                    connect.logo_from_profile = True
                self._entry_hydrated = True
            if entry is None:
                self.step = vm.FIRST_STEP
            elif raw is not None:
                requested = parse_step_param(raw, vm.TOTAL_STEPS)
                self.step = vm.STEP_NAMES[guard_step(requested, vm.step_completes(entry.facts)) - 1]
            else:
                self.step = vm.resume_step(entry.saved_step, entry.facts)
            connect = await self.get_state(BrandConnectState)
            connect.country_code = vm.account_country(
                connect.country_code, self.account_country, _KNOWN_COUNTRIES
            )
            proposal = await self.get_state(BrandProposalState)
            if proposal.approved:  # «Listo…» stands on the step the approval opened
                proposal.approved_step = self.step
            # m-24854331 (OL2-6): an approval that left rubro, logo and colours filled
            # opens «Te faltan 3 cosas que solo tú sabes» instead of the five steps
            answers = await self.get_state(BrandAnswersState)
            if entry is not None and entry.answers_path:
                creative = await self.get_state(CreativeState)
                answers.open(
                    active=True,
                    answers=answers_vm.Answers(
                        entry.facts.positioning or creative.kit_positioning,
                        entry.facts.audience or creative.kit_audience,
                        self.phrase,
                    ),
                    hints=entry.hints,
                    drafts=entry.drafts,
                    has_tags=entry.has_tags,
                    tone_draft=entry.tone_draft,
                )
            else:
                answers.open(
                    active=False, answers=answers_vm.Answers(), hints={}, drafts={}, has_tags=False
                )
            self.preparing = (
                bool(entry is not None and entry.preparing_network is not None)
                and not self._skip_preparing
            )
            self.preparing_network = (
                entry.preparing_network or "" if entry is not None and self.preparing else ""
            )
            start_waiting = self.preparing
            self.entered = True
            self.steps_epoch += 1
            self.synced = True
            canonical = step_entry_script("/brand", self.n, self.steps_epoch, raw)
        yield rx.call_script(canonical)
        if start_waiting:
            yield BrandMinimalState.wait_for_prefill

    # -- moving ------------------------------------------------------------------

    @rx.event
    async def next_step(self) -> rx.event.EventSpec | None:
        """Continuar. Leaving Tu negocio y rubro (re)starts the search for businesses like
        the owner's in the background when its answers changed — it is read later, in
        «Mejora tu marca», never waited for here."""
        leaving = self.step
        self._go(vm.next_step(self.step))
        (await self.get_state(BrandProposalState)).approved = False
        if leaving == vm.STEP_BUSINESS:
            connect = await self.get_state(BrandConnectState)
            if connect.rubro_text.strip() and connect._answers() != connect.discovery_answers:
                return BrandConnectState.run_discovery
        return None

    @rx.event
    def prev_step(self) -> None:
        """Atrás: the step before, with everything written kept (it lives in the states)."""
        self._go(vm.previous_step(self.step))

    @rx.event
    def primary(self) -> rx.event.EventSpec:
        """The frame's primary button: «Siguiente», or «Terminar mi marca» on the last
        step (`finish`, label and behaviour as before)."""
        if self.step == vm.LAST_STEP:
            return BrandMinimalState.finish
        return BrandMinimalState.next_step

    @rx.event
    async def skip_socials(self) -> None:
        """«No tengo redes»: straight to Tu negocio y rubro, with nothing prefilled — a
        profile read before is forgotten, with what it had filled in (rubro, place and
        the colours of its picture)."""
        connect = await self.get_state(BrandConnectState)
        if connect.profile_username:
            await self._forget_profile(connect)
        connect.started_without_socials = True
        self._go(vm.STEP_BUSINESS)
        (await self.get_state(BrandProposalState)).approved = False

    @rx.event
    async def not_my_profile(self) -> None:
        """«No es mi cuenta»: back to the user field to write another one."""
        connect = await self.get_state(BrandConnectState)
        await self._forget_profile(connect)

    async def _forget_profile(self, connect: BrandConnectState) -> None:
        wizard = await self.get_state(BrandWizardState)
        if wizard.has_logo == HAS_LOGO_PROFILE:
            wizard.has_logo = ""
        await wizard.drop_photo_logo()
        connect.profile_username = ""
        connect.profile_fullname = ""
        connect.profile_bio = ""
        connect.profile_category = ""
        connect.profile_followers = ""
        connect.profile_followers_count = 0
        connect.profile_pic = ""
        connect.forget_kept_picture()
        connect.profile_pic_is_real = False
        connect.logo_from_profile = False
        connect.sector = ""
        # the profile's country goes; the account's own (chosen at signup) comes back
        connect.country_code = self.account_country
        connect.city = ""
        connect.error = ""

    # -- Tu logo -------------------------------------------------------------------

    @rx.event
    async def answer_logo(self, value: str) -> None:
        """Tu logo's question. Unlike the old flows it does not move on: the upload or
        the three questions open right below it, on the same step. «Usar mi foto de
        perfil» only opens the card that asks «¿Es tu logo?» (m-25195038)."""
        connect = await self.get_state(BrandConnectState)
        wizard = await self.get_state(BrandWizardState)
        if value == HAS_LOGO_PROFILE:
            card_state = await self.get_state(LogoCardState)
            turned_down = logo_vm.photo_id(connect.network, connect.profile_username)
            if (
                not connect.profile_pic_is_real
                or card_state.declined == turned_down
                or wizard.has_uploaded_logo
            ):
                return
            wizard.has_logo = value
            _data, card_state.problem = await look(await account_of(self))
            return
        if value not in {key for key, _t, _b in _LOGO_ANSWERS}:
            return
        wizard.has_logo = value
        connect.logo_from_profile = False
        await wizard.drop_photo_logo()

    @rx.event
    def show_more_logo_versions(self) -> None:
        """«Tengo otras versiones de mi logo (opcional)»: the four versions and «Otros
        elementos», as in the editor."""
        self.more_logo_versions = True

    @rx.event
    def open_place(self) -> None:
        """«Más opciones: país y ciudad», or «Cambiar» next to a read profile's place."""
        self.show_place = True

    @rx.event
    async def change_logo_answer(self) -> None:
        """«Cambiar mi respuesta»: the question again — files and answers stay staged."""
        wizard = await self.get_state(BrandWizardState)
        wizard.has_logo = ""

    # -- Cómo hablas --------------------------------------------------------------------

    @rx.event
    async def set_phrase(self, value: str) -> None:
        creative = await self.get_state(CreativeState)
        creative.kit_do_examples = vm.with_example_phrase(
            creative.kit_do_examples, self.phrase, value
        )
        self.phrase = value

    # -- leaving ------------------------------------------------------------------------

    @rx.event(background=True)
    async def save_for_later(self) -> AsyncIterator[rx.event.EventSpec | None]:
        """«Seguir después» (N6, N2): what is written is saved now; an account goes to
        Inicio, a guest is told how to come back (`creative_wizard_pages.leave_flow`)."""
        from .brand_finish import MINIMAL_FLOW

        async for event in leave_flow(self, MINIMAL_FLOW, later=True):
            yield event

    @rx.event(background=True)
    async def leave(self) -> AsyncIterator[rx.event.EventSpec | None]:
        """The head's «‹ Inicio» (or «‹ Tu correo» for a guest), on every step: save,
        then go (`leave_flow`)."""
        from .brand_finish import MINIMAL_FLOW

        async for event in leave_flow(self, MINIMAL_FLOW, later=False):
            yield event

    @rx.event(background=True)
    async def finish(self) -> AsyncIterator[rx.event.EventSpec]:
        """«Terminar mi marca» on Cómo hablas: save everything with the voice adopted
        (`save_brand_kit` → `persist_brand_kit(adopt_voice=True)`), which marks the kit
        finished and unlocks the app; then «Tu marca está lista» for an account, or the
        signup for a draft. The tone was set on this step, so the editor no longer opens
        on «Voz y tono» and /create no longer flags it."""
        from .brand_finish import MINIMAL_FLOW, save_brand_kit

        async with self:
            (await self.get_state(BrandConnectState)).voice_configured = True
        if not await save_brand_kit(self, MINIMAL_FLOW):
            await _explain_finish_failure(self)
            return
        async with self:
            self.step = vm.FIRST_STEP
            self.direction = DIR_NEXT
            self.phrase = ""
            self.more_logo_versions = False
            self.show_place = False
            navigation = await _finish_navigation(self)
        yield brand_documents.BrandDocumentState.reset_documents
        if navigation is not None:
            yield navigation


class _Entry:
    """What `enter` reads from the database (off the event loop)."""

    def __init__(
        self,
        finished: bool,
        saved_step: str | None,
        facts: vm.KitFacts,
        progress: dict[str, Any],
        review: PrefillReview | None = None,
        *,
        answers_path: bool = False,
        hints: dict[str, str] | None = None,
        drafts: dict[str, str] | None = None,
        has_tags: bool = False,
        brand_id: UUID | None = None,
        tone_draft: dict[str, int] | None = None,
        preparing_network: str | None = None,
    ) -> None:
        self.finished = finished
        self.saved_step = saved_step
        self.facts = facts
        self.progress = progress
        #: The Alta's proposal (m-24852199): pending, or why the account was not read.
        self.review = review or PrefillReview()
        #: m-24854331: «Te faltan 3 cosas…» instead of the five steps, with the rubro's
        #: examples, the B1 drafts and whether the approval brought tags.
        self.answers_path = answers_path
        self.hints = hints or {}
        self.drafts = drafts or {}
        self.has_tags = has_tags
        self.brand_id = brand_id
        self.tone_draft = tone_draft or {}
        #: m-24973636: the network the Alta is still reading (its job is queued,
        #: retrying or running) on a kit the owner has not started; None otherwise.
        self.preparing_network = preparing_network


#: `wait_for_prefill`: a look every 10 s for as long as `prefill_jobs.WAIT_AT_MOST` lets
#: a job count as still running (30 min), plus a margin.
_WAIT_EVERY_SECONDS = 10
_WAIT_ROUNDS = 35 * 6


def _prefill_waiting(tenant_id: UUID) -> str | None:
    """The network the Alta is still reading for this tenant, or None (m-24973636)."""
    from datetime import UTC, datetime

    from qualify_api.meegle.prefill_jobs import PostgresPrefillJobs

    return PostgresPrefillJobs().waiting_network(tenant_id, now=datetime.now(UTC))


def _optional_prefill_waiting(tenant_id: UUID) -> str | None:
    """`_prefill_waiting`, where an unreadable job only means «not waiting»: an extra,
    optional read must never cost the owner their draft or their proposal."""
    try:
        return _prefill_waiting(tenant_id)
    except SQLAlchemyError as exc:
        logger.warning("brand minimal: prefill job unreadable: %s", type(exc).__name__)
        return None


def _read_account_country(tenant_id: UUID) -> str:
    """The country the owner chose at signup (m-24842967), or "" when unreadable."""
    from .settings_provider import read_locale

    locale = read_locale(tenant_id)
    return locale.country if locale is not None else ""


def entry_label(slug: object) -> str:
    """The menu entry (its name, N1) whose page sent the owner here (`?desde=`), or ""
    for anything that is not a page of the menu."""
    from .ui.layout import NAV_ITEMS
    from .ui.nav_vm import ROUTE_ALIASES

    if isinstance(slug, list | tuple):
        slug = slug[0] if slug else ""
    path = "/" + str(slug or "").strip().strip("/")
    if path == "/":
        return ""
    best = ("", 0)
    for label, _icon, route, enabled in NAV_ITEMS:
        if not enabled or route == "/":
            continue
        for prefix in (route, *ROUTE_ALIASES.get(route, ())):
            if (path == prefix or path.startswith(f"{prefix}/")) and len(prefix) > best[1]:
                best = (label, len(prefix))
    return best[0]


def read_brand_facts(tenant_id: UUID) -> vm.KitFacts:
    """What the saved kit holds (Inicio's «Termina tu marca: te faltan …»)."""
    entry = _read_entry(tenant_id, with_preparing=False)
    return entry.facts if entry is not None else vm.KitFacts()


def _read_entry(tenant_id: UUID, *, with_preparing: bool = True) -> _Entry | None:
    """The brand's kit, answers and brandboard → where /brand opens. None without a
    brand (nothing to resume)."""
    from qualify_api.creative.brand_kit_store import BrandKitStore

    from .creative_provider import default_brand_id, load_kit_form

    brand_id = default_brand_id(tenant_id)
    if brand_id is None:
        return None
    form = load_kit_form(tenant_id, brand_id)
    store = BrandKitStore()
    details = store.load_details(tenant_id=tenant_id, brand_id=brand_id)
    progress = vm.progress_of(details.connect)
    if vm.kit_finished(form is not None, progress):
        return _Entry(True, None, vm.KitFacts(), progress)
    kinds = [asset.kind for asset in store.list_assets(tenant_id=tenant_id, brand_id=brand_id)]
    facts = vm.facts_from_saved(
        positioning=form.positioning if form else "",
        audience=form.audience if form else "",
        palette=form.palette_rgb if form else "",
        do_examples=form.do_examples if form else "",
        connect=details.connect,
        profile=details.profile,
        logo_brief=details.logo_brief,
        file_kinds=kinds,
        progress=progress,
    )
    started = owner_started(  # m-24852199: a proposal never goes over the owner's own
        details.connect,
        details.profile,
        details.logo_brief,
        kit_answers=(
            [form.positioning, form.audience, form.palette_rgb, form.do_examples] if form else []
        ),
        has_files=bool(kinds),
    )
    review = review_of(details.connect, has_kit=form is not None, started=started)
    # m-24973636: a first attempt that failed leaves its status in `connect` while the
    # job retries — the job, not the document, says whether the proposal is coming
    preparing_network = (
        _optional_prefill_waiting(tenant_id)
        if with_preparing and not started and not review.pending
        else None
    )
    if preparing_network is not None:
        review = PrefillReview()
    connect = details.connect or {}
    answers_path = answers_vm.applies(
        state=answers_vm.prefill_state(connect),
        rubro=facts.rubro,
        has_logo=facts.logo_confirmed,
        palette=facts.palette,
    )
    return _Entry(
        False,
        vm.step_from_progress(progress),
        facts,
        progress,
        review,
        answers_path=answers_path,
        hints=answers_vm.example_hints(
            answers_vm.example_set(
                sector=str(connect.get("sector") or ""),
                rubro=str(connect.get("rubro_text") or ""),
            )
        )
        if answers_path
        else {},
        drafts=answers_vm.drafts_from(connect) if answers_path else {},
        has_tags=bool(connect.get("hashtags")),
        brand_id=brand_id,
        tone_draft=answers_vm.tone_draft_from(connect) if answers_path else {},
        preparing_network=preparing_network,
    )


# ---------------------------------------------------------------------------------------
# The page


def _heading_for(index: int) -> rx.Var[str]:
    return rx.match(
        BrandMinimalState.step,
        *((name, (title, subtitle)[index]) for name, title, subtitle in vm.STEPS),
        (vm.STEPS[0][1], vm.STEPS[0][2])[index],
    )


def _wide_button(label: str, icon: str, on_click: Any, *, variant: str = "soft") -> rx.Component:
    """A secondary choice inside a step: the column's width, at least 44 px tall (N12)."""
    return rx.button(
        rx.icon(icon, size=T.ICON_SM),
        label,
        type="button",
        variant=variant,
        color_scheme="gray",
        size="3",
        radius=_CONTROL_RADIUS,
        width="100%",
        min_height="44px",
        on_click=on_click,
    )


def _step_socials() -> rx.Component:
    """① Tus redes: the user and the network (reading it prefills the rest), the profile
    read to confirm, or «No tengo redes». While the profile is read, the footer stays:
    «Seguir después» is always there (no wait without a control)."""
    return rx.cond(
        BrandConnectState.analyzing,
        _connect_loading(),
        rx.cond(
            BrandConnectState.profile_username != "",
            rx.vstack(
                _connect_step_profile(),
                rx.text(f"¿Es tu cuenta? Toca «{NEXT_LABEL}».", size="2", color=T.TEXT_MUTED),
                _wide_button("No es mi cuenta", "rotate-ccw", BrandMinimalState.not_my_profile),
                spacing="3",
                width="100%",
                align="center",
            ),
            rx.vstack(
                _connect_step_account(),
                rx.text(vm.PUBLIC_READ_NOTE, size="2", color=T.TEXT_MUTED, text_align="center"),
                rx.text("¿Todavía no tienes redes?", size="2", color=T.TEXT_MUTED),
                _wide_button("No tengo redes", "arrow-right", BrandMinimalState.skip_socials),
                spacing="3",
                width="100%",
                align="center",
            ),
        ),
    )


def _step_business() -> rx.Component:
    """② Tu negocio y rubro: the rubro (what the search for similar businesses starts
    from), Posicionamiento and Audiencia — what the kit needs to be read for its voice.
    País and ciudad are optional; a read profile prefills them."""
    return _step_body(
        _labeled_input(
            "¿A qué se dedica tu negocio?",
            BrandConnectState.rubro_text,
            BrandConnectState.set_rubro_text,
            "Ej.: Shawarmas y ensaladas",
        ),
        _labeled_area(
            "¿Qué te hace distinto?",
            CreativeState.kit_positioning,
            CreativeState.set_kit_positioning,
            "Ej.: Shawarma hecho al momento, con salsas de la casa y porciones grandes.",
        ),
        _labeled_area(
            "¿Quién te compra?",
            CreativeState.kit_audience,
            CreativeState.set_kit_audience,
            "Ej.: Estudiantes y oficinistas de la zona que almuerzan rápido.",
        ),
        _place(),
        icon="store",
    )


def _place_fields() -> rx.Component:
    return rx.grid(
        _select_field(
            "País (opcional)",
            BrandConnectState.country_code,
            BrandConnectState.set_country_code,
            COUNTRY_OPTIONS,
            "Elige tu país",
        ),
        _labeled_input(
            "Ciudad (opcional)",
            BrandConnectState.city,
            BrandConnectState.set_city,
            "Ej.: San Cristóbal",
        ),
        # one column on a phone (N12), two from the small breakpoint up
        columns=rx.breakpoints(initial="1", sm="2"),
        spacing="3",
        width="100%",
    )


def _place_summary() -> rx.Component:
    """«San Cristóbal, Venezuela · Cambiar»: the place a read profile brought."""
    country_name = rx.match(BrandConnectState.country_code, *COUNTRY_OPTIONS, "")
    return rx.hstack(
        rx.icon("map-pin", size=T.ICON_SM, color=T.TEXT_MUTED),
        rx.text(
            BrandConnectState.city,
            rx.cond(country_name != "", rx.fragment(", ", country_name)),
            size="2",
            color=T.TEXT_MUTED,
        ),
        rx.button(
            "Cambiar",
            type="button",
            variant="ghost",
            size="3",
            radius=_CONTROL_RADIUS,
            min_height="44px",
            on_click=BrandMinimalState.open_place,
        ),
        align="center",
        spacing="2",
        width="100%",
        flex_wrap="wrap",
    )


def _place() -> rx.Component:
    """País and ciudad (N6: three questions on the step, the rest optional): the fields
    once opened; a read profile's place as one line; otherwise a soft button. The
    account's country is already chosen (`BrandMinimalState.enter`)."""
    return rx.cond(
        BrandMinimalState.show_place,
        _place_fields(),
        rx.cond(
            BrandConnectState.city != "",
            _place_summary(),
            _wide_button(
                "Más opciones: país y ciudad",
                "map-pin",
                BrandMinimalState.open_place,
                variant="ghost",
            ),
        ),
    )


def _logo_question() -> rx.Component:
    """The answers. Without a picture to propose, «Sí» is «Subir logo» under the reason
    (m-25195038): the account could not be seen, or there is no network or picture."""
    photo = (
        BrandConnectState.network + "/" + BrandConnectState.profile_username
    )  # `brand_logo_vm.photo_id`, as Vars
    declined = LogoCardState.declined == photo
    offered = BrandConnectState.profile_pic_is_real & ~declined
    uploaded = BrandWizardState.has_uploaded_logo  # their own file is never replaced
    unread = (
        (BrandConnectState.username != "")
        & (BrandConnectState.profile_username == "")
        & ~BrandConnectState.started_without_socials
    )
    failed = (BrandProposalState.notice == Notice.PRIVATE.value) | (
        BrandProposalState.notice == Notice.UNREADABLE.value
    )
    network = rx.cond(failed, BrandProposalState.network, BrandConnectState.network)
    upload = BrandMinimalState.answer_logo("si")
    text: dict[str, Any] = {"size": "3", "text_align": "center"}
    answers = [
        _choice_card(title, blurb, False, BrandMinimalState.answer_logo(value))
        for value, title, blurb in _LOGO_ANSWERS
    ]
    return _step_body(
        rx.cond(
            offered | declined | uploaded,
            answers[0],
            upload_instead(
                rx.cond(
                    (unread | failed) & (network != ""),
                    network_text(logo_vm.UNSEEN_TEXT, network, **text),
                    rx.text(logo_vm.NO_PICTURE_TEXT, **text),
                ),
                upload,
            ),
        ),
        *answers[1:],
        rx.cond(
            offered & ~uploaded,
            _choice_card(
                _LOGO_FROM_PROFILE[1],
                _LOGO_FROM_PROFILE[2],
                False,
                BrandMinimalState.answer_logo(_LOGO_FROM_PROFILE[0]),
            ),
        ),
        icon="image",
    )


def _main_logo_upload() -> rx.Component:
    """«Sube tu logo»: one dropzone, saved as the version the palette reads first."""
    staged = BrandWizardState.logo_versions.contains(_MAIN_LOGO_VERSION)
    return rx.vstack(
        dropzone(
            rx.vstack(
                rx.cond(
                    staged,
                    rx.image(
                        src=_asset_src(BrandWizardState.logo_versions[_MAIN_LOGO_VERSION].to(str)),
                        alt="Tu logo",
                        height="5.5rem",
                        width="100%",
                        object_fit="contain",
                    ),
                    rx.icon("image-plus", size=28, color=T.TEXT_MUTED),
                ),
                rx.text(
                    rx.cond(staged, "Toca para cambiarlo", "Sube tu logo"),
                    size="3",
                    weight="medium",
                ),
                rx.text(
                    "Una foto o imagen de tu logo. Con una basta.",
                    size="2",
                    color=T.TEXT_MUTED,
                    text_align="center",
                ),
                spacing="2",
                align="center",
                width="100%",
            ),
            upload_id=_MAIN_LOGO_UPLOAD_ID,
            accept=_LOGO_VERSION_ACCEPT,
            max_files=1,
            max_size=brand_upload_vm.MAX_BRAND_IMAGE_BYTES,
            on_drop=BrandWizardState.handle_logo_version_upload(
                rx.upload_files(upload_id=_MAIN_LOGO_UPLOAD_ID), _MAIN_LOGO_VERSION
            ),
            on_drop_rejected=BrandWizardState.brand_image_rejected,
            width="100%",
        ),
        rx.cond(
            staged,
            rx.hstack(
                rx.text("Quitar este logo", size="2", color=T.TEXT_MUTED),
                _remove_button(
                    "Quitar tu logo", BrandWizardState.clear_logo_version(_MAIN_LOGO_VERSION)
                ),
                align="center",
                spacing="1",
            ),
        ),
        spacing="2",
        align="center",
        width="100%",
    )


def _logo_upload_minimal() -> rx.Component:
    """Tu logo on «Sí, ya tengo logo»: one upload, and the versions only if asked for."""
    return rx.vstack(
        rx.cond(
            BrandWizardState.logo_error != "",
            callout(BrandWizardState.logo_error, "error"),
        ),
        rx.cond(
            BrandMinimalState.more_logo_versions,
            rx.vstack(_logo_versions(), _brand_extras(), spacing="4", width="100%"),
            rx.vstack(
                _main_logo_upload(),
                _wide_button(
                    "Tengo otras versiones de mi logo (opcional)",
                    "chevron-right",
                    BrandMinimalState.show_more_logo_versions,
                    variant="ghost",
                ),
                spacing="3",
                width="100%",
            ),
        ),
        spacing="4",
        width="100%",
    )


def _step_logo_answered() -> rx.Component:
    return rx.vstack(
        rx.cond(
            BrandWizardState.has_logo == HAS_LOGO_PROFILE,
            _step_body(logo_card_body(in_editor=False)),
            rx.cond(
                BrandWizardState.has_logo == "si",
                _logo_upload_minimal(),
                _step_logo(BrandMinimalState.next_step),
            ),
        ),
        _wide_button(
            "Cambiar mi respuesta",
            "rotate-ccw",
            BrandMinimalState.change_logo_answer,
            variant="ghost",
        ),
        spacing="4",
        width="100%",
        align="center",
    )


def _step_logo_view() -> rx.Component:
    """③ Tu logo: the question and its answer on one step."""
    return rx.cond(BrandWizardState.has_logo == "", _logo_question(), _step_logo_answered())


def _step_voice() -> rx.Component:
    """⑤ Cómo hablas: the tone and one phrase the owner would say. The rest is
    «Mejora tu marca (opcional)», named here so the owner knows it is not lost."""
    return _step_body(
        *_tone_sliders(),
        _labeled_input(
            _PHRASE_LABEL,
            BrandMinimalState.phrase,
            BrandMinimalState.set_phrase,
            _PHRASE_PLACEHOLDER,
        ),
        rx.text(
            rx.text.strong("Mejora tu marca (opcional). "),
            "Tu tipografía, las palabras que nunca usas, tu voz grabada y los negocios "
            "parecidos al tuyo los sumas cuando quieras desde Tu marca.",
            size="2",
            color=T.TEXT_MUTED,
        ),
        icon="message-circle",
    )


def _steps() -> rx.Component:
    return rx.fragment(
        _progress_trigger(BrandMinimalState),
        rx.match(
            BrandMinimalState.step,
            (vm.STEP_SOCIALS, _step_socials()),
            (vm.STEP_BUSINESS, _step_business()),
            (vm.STEP_LOGO, _step_logo_view()),
            (vm.STEP_COLOURS, _step_palette()),
            (vm.STEP_VOICE, _step_voice()),
            _step_socials(),
        ),
    )


def _can_continue() -> rx.Var[bool]:
    """What Continuar needs on each step (`brand_minimal_vm.step_complete`, as Vars)."""
    return rx.match(
        BrandMinimalState.step,
        (
            vm.STEP_SOCIALS,
            (BrandConnectState.profile_username != "") & ~BrandConnectState.analyzing,
        ),
        (
            vm.STEP_BUSINESS,
            (BrandConnectState.rubro_text != "")
            & (CreativeState.kit_positioning != "")
            & (CreativeState.kit_audience != ""),
        ),
        (
            vm.STEP_LOGO,
            rx.cond(
                BrandWizardState.has_logo == HAS_LOGO_PROFILE,
                BrandWizardState.photo_logo_key != "",
                (BrandWizardState.has_logo != "") & _logo_step_complete(),
            ),
        ),
        (vm.STEP_COLOURS, CreativeState.kit_palette != ""),
        (vm.STEP_VOICE, BrandMinimalState.phrase != ""),
        False,
    )


def _reason() -> rx.Var[str]:
    """While «Siguiente» (or «Terminar mi marca») is off, what the step still needs —
    read next to the button (§5.8), so an off button never reads as «se trabó»."""
    return rx.cond(
        ~_can_continue(),
        rx.match(BrandMinimalState.step, *vm.MISSING_HINTS.items(), ""),
        "",
    )


def _primary_label() -> rx.Var[str]:
    """«Siguiente», and on Cómo hablas the finish (`_finish_button`'s label: an account
    finishes its brand, a draft finishes it and creates the account)."""
    return rx.cond(
        BrandMinimalState.is_last,
        rx.cond(AuthState.session_tenant_id != "", _FINISH_LABEL, _FINISH_DRAFT_LABEL),
        NEXT_LABEL,
    )


def _foot() -> rx.Component:
    """Atrás · Seguir después · Siguiente (the step frame's foot, PASOS-4). Tus redes
    has no primary until a profile is read: its network buttons and «No tengo redes» are
    its ways forward."""
    common: dict[str, Any] = {
        "step": BrandMinimalState.n,
        "on_back": BrandMinimalState.prev_step,
        "on_later": BrandMinimalState.save_for_later,
    }
    return rx.cond(
        (BrandMinimalState.step == vm.STEP_SOCIALS) & (BrandConnectState.profile_username == ""),
        step_foot(None, on_primary=None, **common),
        step_foot(
            _primary_label(),
            on_primary=BrandMinimalState.primary,
            primary_disabled=~_can_continue(),
            primary_loading=BrandMinimalState.is_last & CreativeState.kit_saving,
            reason=_reason(),
            **common,
        ),
    )


def _wide_step() -> rx.Var[bool]:
    """The logo versions need more than the reading column: the frame goes full."""
    return (
        (BrandMinimalState.step == vm.STEP_LOGO)
        & (BrandWizardState.has_logo == "si")
        & BrandMinimalState.more_logo_versions
    )


def _head(title: str | rx.Var[str]) -> rx.Component:
    """«‹ Inicio» (a guest: «‹ Tu correo») on every step — the way out saves first
    (`BrandMinimalState.leave`) — «Paso N de 5» and the step's name as the h1."""
    return step_head(
        title,
        step=BrandMinimalState.n,
        total=vm.TOTAL_STEPS,
        back_label=exit_label(),
        on_exit=BrandMinimalState.leave,
        show_progress=BrandMinimalState.synced & ~CreativeState.kit_loading,
    )


def _notices() -> rx.Component:
    return rx.vstack(
        rx.cond(
            BrandMinimalState.gate_notice != "",
            callout(BrandMinimalState.gate_notice, "info"),
        ),
        rx.cond(
            (CreativeState.kit_error != "") & ~CreativeState.kit_load_failed,
            callout(CreativeState.kit_error, "error"),
        ),
        approved_notice(BrandMinimalState.step),
        read_notice(BrandMinimalState.step == vm.FIRST_STEP),
        spacing="3",
        width="100%",
        max_width=T.READ_MAX,  # also on a wide step (§12.8)
        align_items="center",
    )


def _step_card() -> rx.Component:
    return card(
        rx.vstack(
            _steps(),
            # a guest's other way out on the first step, as before: another email
            rx.cond(BrandMinimalState.step == vm.FIRST_STEP, _change_email_button()),
            width="100%",
            max_width=rx.cond(_wide_step(), _BRANDBOARD_COLUMN_MAX, "100%"),
            align_items="center",
            spacing="4",
        ),
        padding=rx.breakpoints(initial="1rem", sm="1.75rem"),
        width="100%",
        max_width=rx.cond(_wide_step(), _BRANDBOARD_CARD_MAX, "100%"),
    )


def _slow_hint() -> rx.Component:
    """m-24973636: after a while the loading card says it is taking too long and offers
    a reload. Shown by CSS alone (`.q-slow-hint`, a delayed animation), so it appears
    even when the connection to the server is gone; the reload runs in the browser."""
    return rx.vstack(
        rx.text(vm.SLOW_HINT, size="2", color=T.TEXT_MUTED, text_align="center"),
        rx.button(
            rx.icon("refresh-cw", size=T.ICON_SM),
            vm.SLOW_RELOAD,
            type="button",
            variant="soft",
            color_scheme="gray",
            size="3",
            min_height="44px",
            on_click=rx.call_script("window.location.reload()"),
        ),
        class_name="q-slow-hint",
        role="status",
        spacing="3",
        align_items="center",
        width="100%",
    )


def _loading_card() -> rx.Component:
    return card(
        rx.vstack(
            skeleton_card(3),
            skeleton_card(2),
            _slow_hint(),
            spacing="4",
            width="100%",
            aria_label="Cargando tu marca",
            aria_busy=True,
        ),
        padding="1.75rem",
        width="100%",
        display="flex",
        align_items="center",
        justify_content="center",
    )


def _frame(loading: rx.Var[bool]) -> rx.Component:
    """The five steps in the step frame (PASOS-4, m-24852243; §4.5): the head with the
    way out on every step, the step in the body that scrolls, the foot fixed. While the
    kit loads the head stays (the way out is never missing) and the foot waits. The
    address (`?paso=N`) and the settle (top + focus) follow every step change
    (`step_sync`), only once `enter` has decided the step."""
    return step_frame(
        _notices(),
        rx.cond(
            loading,
            _loading_card(),
            rx.fragment(
                rx.cond(
                    BrandMinimalState.synced,
                    step_sync(
                        BrandMinimalState.n,
                        BrandMinimalState.direction,
                        epoch=BrandMinimalState.steps_epoch,
                    ),
                ),
                rx.text(_heading_for(1), size="3", color=T.TEXT_MUTED, width="100%"),
                rx.box(_step_card(), class_name="q-content-ready", width="100%"),
            ),
        ),
        head=_head(rx.cond(loading, "Tu marca", _heading_for(0))),
        foot=rx.cond(loading, rx.fragment(), _foot()),
        step=BrandMinimalState.n,
        direction=BrandMinimalState.direction,
        on_pop=BrandMinimalState.pop_step,
        on_leave=BrandMinimalState.leave_frame,
        width=rx.cond(_wide_step(), "full", "read"),
    )


def page_faces() -> dict[str, rx.Var[bool]]:
    """Which face /brand shows, decided by `enter` and the loads — never by the frame's
    own `synced` (m-24973636: the frame's unmount cleared it, which hid the review card
    and froze the page on its loading card). Exactly one is true once decided."""
    decided = BrandMinimalState.entered & ~CreativeState.kit_loading
    # m-25249767: a failed read is its own face, never empty steps or a stale «lista»
    failed = decided & (BrandMinimalState.entry_failed | CreativeState.kit_load_failed)
    ready = ~failed & BrandWizardState.brand_ready & (CreativeState.kit_error == "")
    # m-24854331: after «Aprobar», the three questions only the owner can answer
    answers = ~failed & ~ready & BrandAnswersState.active & decided & ~BrandProposalState.pending
    # m-24852199: a pending proposal is reviewed before any step is shown
    review = ~failed & ~ready & BrandProposalState.pending & decided
    preparing = ~failed & ~ready & ~answers & ~review & BrandMinimalState.preparing & decided
    steps = ~failed & ~ready & ~answers & ~review & ~preparing
    return {
        "failed": failed,
        "ready": ready,
        "answers": answers,
        "review": review,
        "preparing": preparing,
        "steps": steps,
    }


def _preparing_face() -> rx.Component:
    """m-24973636: the Alta is still reading the account. Says what is happening, that
    the page updates itself, and offers to start without waiting."""
    return rx.fragment(
        page_header("Tu marca", title_size="8"),
        page_body(
            rx.vstack(
                _notices(),
                card(
                    rx.vstack(
                        signal_pill("Preparando", "info"),
                        rx.hstack(
                            loading_spinner(),
                            rx.heading(vm.PREPARING_TITLE, as_="h2", size="5"),
                            spacing="3",
                            align="center",
                        ),
                        rx.text(
                            BrandMinimalState.preparing_text,
                            size="3",
                            role="status",
                            aria_live="polite",
                        ),
                        rx.text(vm.PREPARING_HINT, size="2", color=T.TEXT_MUTED),
                        rx.flex(
                            rx.box(
                                _wide_button(
                                    vm.PREPARING_RECHECK,
                                    "refresh-cw",
                                    BrandMinimalState.enter,
                                    variant="ghost",
                                ),
                                flex="1",
                                width="100%",
                            ),
                            rx.box(
                                _wide_button(
                                    vm.PREPARING_SKIP,
                                    "pencil",
                                    BrandMinimalState.skip_preparing,
                                ),
                                flex="1",
                                width="100%",
                            ),
                            direction=rx.breakpoints(initial="column", sm="row"),
                            spacing="3",
                            width="100%",
                        ),
                        spacing="4",
                        width="100%",
                    ),
                    padding="1.75rem",
                    width="100%",
                ),
                spacing="4",
                width="100%",
            ),
            width="read",
        ),
    )


def brand_minimal_index() -> rx.Component:
    """«Tu marca» in five steps, in the step frame. Four other faces keep the page's
    usual header: «Tu marca está lista» after the finish, the Alta's proposal to review
    (m-24852199), «Te faltan 3 cosas» (m-24854331) and «Tu marca todavía se está
    preparando» (m-24973636) — none of them is one of the five steps.

    The frame is always mounted and only hidden under another face: unmounting it runs
    `leave_frame`, and that froze the page on its loading card (m-24973636). Hidden, it
    shows its loading card, so no step is mounted and the save-as-you-go writes nothing
    while the owner reviews a proposal."""
    faces = page_faces()
    loading = (
        ~BrandMinimalState.synced
        | ~BrandMinimalState.entered
        | CreativeState.kit_loading
        | ~faces["steps"]
    )
    return _wizard_shell(
        rx.box(
            _frame(loading),
            display=rx.cond(faces["steps"], "contents", "none"),
            # the phone CSS reads `:has(.q-step-frame)` to hide the bottom bar: a hidden
            # frame must not count as a wizard on screen
            class_name=rx.cond(faces["steps"], "", "q-step-frame-off"),
        ),
        rx.cond(
            faces["failed"],
            rx.fragment(
                page_header("Tu marca", title_size="8"),
                page_body(kit_load_failed_card(), width="read"),
            ),
            rx.cond(
                faces["ready"],
                rx.fragment(
                    page_header("Tu marca", title_size="8"),
                    page_body(_brand_ready_card(), width="read"),
                ),
                rx.cond(
                    faces["answers"],
                    rx.fragment(answers_header(), answers_body()),
                    rx.cond(
                        faces["review"],
                        rx.fragment(
                            page_header(BrandProposalState.review_title, title_size="8"),
                            page_body(
                                rx.vstack(_notices(), proposal_review(), spacing="4", width="100%"),
                                width="read",
                            ),
                        ),
                        rx.cond(faces["preparing"], _preparing_face()),
                    ),
                ),
            ),
        ),
    )
