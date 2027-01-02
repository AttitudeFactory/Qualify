"""The steps of «Cuéntanos cómo vendes» (m-25414545): the owner's words, an optional price
list, the proposal, and saving it as a new version that is never published here. Part of
`WhatsAppMenuState`: it runs in the import's dialog (`import_phase`), with its picker, its
products and its one paid call at a time (`suggest_busy`).

`_drop_import` closes it from anywhere (another menu, version or number). What the owner wrote
(`propose_text`) outlives the dialog until it is saved or the number changes."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator
from typing import Any
from uuid import UUID

import reflex as rx
from pydantic import ValidationError
from qualify_api.menu_proposals import ProposalLimitReached
from qualify_api.whatsapp.menus import MenuNotFound, MenuVersionConflict
from qualify_api.whatsapp.menus.import_ai import ImportSource, SourceUnsupported
from qualify_api.whatsapp.menus.propose_ai import MAX_DESCRIPTION_CHARS, MenuProposal
from sqlalchemy.exc import SQLAlchemyError

from . import whatsapp_form_vm as form_vm
from . import whatsapp_menu_propose_vm as vm
from .whatsapp_menu_provider import MenuDetail, menu_detail, propose_whole_menu
from .whatsapp_menu_upgrade_state import _focus
from .whatsapp_menu_upgrade_vm import GONE, NO_SESSION
from .whatsapp_menu_vm import (
    IMPORT_FAILED,
    IMPORT_FAILED_PHASE,
    IMPORT_UPLOAD_FAILED,
    newest_number,
    product_rows,
    with_review_notes,
)

logger = logging.getLogger(__name__)

HEADING_ID = "whatsapp-menu-propose-title"

#: What a reviewed proposal is made of: loading a menu version drops it, saving needs it.
_KEPT = (
    "proposing",
    "propose_new",
    "import_kind",
    "propose_cards",
    "propose_notes",
    "propose_form_lines",
    "propose_form_notes",
    "_proposal",
    "_import_products",
    "_import_currency",
    "_import_label",
)


class MenuProposing(rx.State, mixin=True):
    proposing: bool = False  # the import's dialog is making a whole menu
    propose_new: bool = False  # for the menu that was just created
    propose_text: str = ""
    propose_error: str = ""  # said inside the dialog, on the step it is about
    propose_failure: str = ""  # vm.FAILED_*; "" = the photo, PDF or page
    propose_cards: list[vm.ProposalCardVM] = []
    propose_notes: list[str] = []
    propose_form_lines: list[str] = []
    propose_form_notes: list[str] = []
    propose_saved: str = ""
    #: Answer (option id) → what to check in it, until its «Listo». Of this session only.
    review_answers: dict[str, str] = {}
    _proposal: dict[str, Any] = {}
    #: A reviewed proposal (`_KEPT`) while the owner chooses on the page: it was paid.
    _proposal_waiting: dict[str, Any] = {}
    _propose_source: dict[str, str] = {}  # {} | {id, url} | {id, name} (the staged file)
    #: The owner asked for a proposal and has not left that step: only then is one paid.
    _propose_asked: bool = False
    #: The questions waiting for the form's editor, of one [tenant, connection].
    _form_proposal: dict[str, Any] = {}

    @rx.var
    def propose_letters(self) -> str:
        return vm.letters(self.propose_text)

    @rx.var
    def propose_number(self) -> int:
        return vm.STEP_OF.get(self.import_phase, 0) if self.proposing else 0

    def _drop_proposal(self) -> None:
        self.proposing = self.propose_new = False
        self.propose_error = self.propose_failure = self.propose_saved = ""
        self.propose_cards, self.propose_notes = [], []
        self.propose_form_lines, self.propose_form_notes = [], []
        self._proposal = {}
        self._propose_source = {}
        self._propose_asked = False

    def _forget_source(self) -> None:
        """Leaving the step: the list the owner gave, its file, and what was asked with it."""
        self._discard_staged()
        self._propose_source = {}
        self._propose_asked = False

    def _keeping_proposal(self) -> dict[str, Any]:
        return {name: getattr(self, name) for name in _KEPT}

    def _restore_proposal(self, kept: dict[str, Any], phase: str) -> None:
        for name, value in kept.items():
            setattr(self, name, value)
        self.import_phase = phase
        self._refresh_import()

    def _proposal_to_keep(self) -> dict[str, Any]:
        """Read before the dialog gives way to the choice card."""
        reviewed = self._proposal and self.import_phase in (vm.REVIEW, vm.UNSAVED)
        if reviewed and self._saves_alone():
            return self._keeping_proposal()
        return self._proposal_waiting

    def _proposal_back(self, waiting: dict[str, Any]) -> rx.event.EventSpec | None:
        """Once the owner chose: the proposal that waited, to be used over what was chosen."""
        self._proposal_waiting = {}
        if not waiting:
            return None
        self._restore_proposal(waiting, vm.REVIEW)
        return _focus(HEADING_ID)

    def _stop_proposal(self, text: str) -> None:
        """The menu was edited under the dialog: the edit stays on screen, unsaved."""
        self._drop_import()
        self.banner, self.banner_tone = text, "warn"

    def _stop_edited(self) -> None:
        alone = self._saves_alone()
        self._stop_proposal(vm.EDITED_MEANWHILE_ALONE if alone else vm.EDITED_MEANWHILE)

    def _show_newer_than_proposal(
        self, stored: MenuDetail, base: dict[str, Any]
    ) -> rx.event.EventSpec | None:
        """Another save came first: it is opened and the proposal stays, to be saved over it."""
        if focus := self._choose_over(stored):
            return focus
        if self._upgrade_edited(base):
            self._stop_edited()
            return None
        kept = self._keeping_proposal()
        self._show_detail(stored, load_form=True)
        self._restore_proposal(kept, vm.REVIEW)
        self.propose_error = vm.CHANGED_ELSEWHERE
        return None

    def _show_propose(self, phase: str) -> rx.event.EventSpec:
        self.import_phase = phase
        self.propose_error = self.propose_failure = self.import_error = ""
        return _focus(HEADING_ID)

    def _start_proposal(self, *, new: bool) -> rx.event.EventSpec:
        self._drop_import()
        self.proposing, self.propose_new = True, new
        return self._show_propose(vm.TELL)

    @rx.event
    def open_proposal(self) -> rx.event.EventSpec | None:
        """«Armar otra versión con mis palabras»."""
        if not self.has_menu or self.saving or self.publishing or self.opening:
            return None
        if self.conflict_latest:  # nothing to save over until the owner chooses
            return self._show_conflict()
        if focus := self._asked_over_own():
            return focus
        if focus := self._proposal_back(self._proposal_waiting):  # «Deshacer» ended the choice
            return focus
        start = self._start_proposal(new=False)
        # With the autosave, `save_proposal` keeps what is typed, or asks.
        ask = self.dirty and not self._saves_alone()
        return self._show_propose(vm.UNSAVED) if ask else start

    @rx.event(background=True)
    async def save_then_propose(self) -> AsyncIterator[rx.event.EventSpec]:
        async with self:
            if self.import_phase != vm.UNSAVED or self._proposal:
                return
        saved = await self._save_now()
        if not isinstance(saved, bool):  # the choice is on the page, not in this dialog
            yield saved
            return
        async with self:
            if self.import_phase != vm.UNSAVED:
                return
            if not saved:
                self.banner = ""  # the dialog covers it
                self.propose_error = vm.SAVE_FAILED
                return
            focus = self._start_proposal(new=False)
        yield focus

    @rx.event
    def set_propose_text(self, value: str) -> None:
        if isinstance(value, str):
            self.propose_text = value[:MAX_DESCRIPTION_CHARS]
            self.propose_error = ""

    @rx.event
    def propose_next(self) -> rx.event.EventSpec | None:
        return self._show_propose(vm.LIST) if self.import_phase == vm.TELL else None

    @rx.event
    def propose_back(self) -> rx.event.EventSpec | None:
        if self.import_phase == vm.UNSAVED and self._proposal and not self.saving:
            return self._show_propose(vm.REVIEW)
        before = {vm.LIST: vm.TELL, vm.REVIEW: vm.LIST, IMPORT_FAILED_PHASE: vm.LIST}
        if not self.proposing or self.saving or self.import_phase not in before:
            return None
        self._forget_source()
        return self._show_propose(before[self.import_phase])

    @rx.event
    def propose_without_list(self) -> Any:
        from .whatsapp_menu_state import WhatsAppMenuState  # noqa: PLC0415 — cycle

        if not self.proposing or self.import_phase not in (vm.LIST, IMPORT_FAILED_PHASE):
            return None
        self._forget_source()
        self.import_kind = ""
        if not self.propose_text.strip():
            focus = self._show_propose(vm.TELL)
            self.propose_error = vm.TELL_EMPTY
            return focus
        self._propose_asked = True
        return WhatsAppMenuState.build_proposal

    @rx.event
    def cancel_proposal_build(self) -> rx.event.EventSpec | None:
        """The call under way keeps the slot until it ends; its answer is dropped."""
        from .whatsapp_menu_state import fresh_mark  # noqa: PLC0415 — cycle

        if self.import_phase != vm.BUILDING:
            return None
        self._import_epoch = fresh_mark()
        self.import_slow = False
        self._forget_source()
        return self._show_propose(vm.LIST)

    @rx.event(background=True)
    async def build_proposal(self) -> AsyncIterator[rx.event.EventSpec]:
        """Also «Intentar otra vez»: the same words and the same list."""
        if await self._run_proposal():
            yield _focus(HEADING_ID)

    async def _run_proposal(self) -> bool:
        """Ask for the menu off-thread (paid, up to minutes), then show it or why there is
        none. True when another step is on screen."""
        from .whatsapp_menu_state import (  # noqa: PLC0415 — cycle
            IMPORT_SLOW_AFTER,
            SUGGEST_IMPORT,
            business_currency,
        )

        async with self:
            # «Atrás» between the upload and this event leaves nothing asked.
            asked, self._propose_asked = self._propose_asked, False
            again = (
                self.import_phase == IMPORT_FAILED_PHASE and self.propose_failure == vm.FAILED_AI
            )
            if not self.proposing or self.suggest_busy or not (asked or again):
                return False
            words, source = self.propose_text.strip(), dict(self._propose_source)
            key = [words, source.get("id", "")]
            if self._proposal and list(self._proposal["key"]) == key:
                self._discard_staged()
                self._show_propose(vm.REVIEW)  # nothing changed: not paid twice
                return True
            session = await self._session()
            connection = await self._connection_id()
            tenant_id, scope = session[1], self._scope_value()
            if tenant_id is None or scope is None:
                self.import_phase = IMPORT_FAILED_PHASE
                self.propose_failure, self.import_error = vm.FAILED_AI, NO_SESSION
                return True
            address = await self._profile_address()
            self.suggest_busy = SUGGEST_IMPORT
            self.import_slow = False
            self._show_propose(vm.BUILDING)
            epoch, ticket, path = self._suggest_epoch, self._import_epoch, self._import_staged

        def read_source() -> ImportSource | None:
            if source.get("url"):
                return ImportSource(url=source["url"])
            if not source:
                return None
            try:
                with open(path, "rb") as staged:
                    return ImportSource(filename=source["name"], data=staged.read())
            except OSError as exc:
                raise SourceUnsupported(IMPORT_UPLOAD_FAILED) from exc

        def build() -> tuple[MenuProposal, str]:
            made = propose_whole_menu(
                words, read_source(), tenant_id=tenant_id, scope=scope, address=address
            )
            own = ""
            if any(p.price_amount is not None and not p.price_currency for p in made.products):
                try:
                    own = business_currency(tenant_id)
                except Exception as exc:  # noqa: BLE001 — show the amount alone
                    logger.warning("whatsapp menu proposal currency: %s", type(exc).__name__)
            return made, own

        task = asyncio.ensure_future(asyncio.to_thread(build))
        done, _pending = await asyncio.wait({task}, timeout=IMPORT_SLOW_AFTER)
        if not done:
            async with self:
                if (epoch, ticket) == (self._suggest_epoch, self._import_epoch):
                    self.import_slow = True
        made: MenuProposal | None = None
        own = failure = error = ""
        try:
            made, own = await task
        except SourceUnsupported as exc:
            error = str(exc) or IMPORT_FAILED
        except ProposalLimitReached as exc:
            failure, error = vm.FAILED_LIMIT, str(exc)
        except Exception as exc:  # noqa: BLE001 — no key, a refusal, the network, the budget
            # Only the type: never the model's output nor the owner's words.
            logger.warning("whatsapp menu proposal failed: %s", type(exc).__name__)
            failure, error = vm.FAILED_AI, vm.BUILD_FAILED
        async with self:
            if not self._settle(epoch) or ticket != self._import_epoch:
                return False  # cancelled, or another menu / version / number is on screen
            if await self._session() != session or await self._connection_id() != connection:
                self._drop_import()
                return False
            self.import_slow = False
            if failure != vm.FAILED_AI:
                self._discard_staged()  # kept only for «Intentar otra vez»
            if made is None:
                self.import_phase = IMPORT_FAILED_PHASE
                self.propose_failure, self.import_error = failure, error
                return True
            self._show_proposal(made, own, key)
        return True

    def _show_proposal(self, made: MenuProposal, currency: str, key: list[str]) -> None:
        view = vm.review(
            made.definition,
            gaps=made.gaps,
            warnings=made.warnings,
            source_steps=made.source_steps,
            kind=self.import_kind,
        )
        self.propose_cards, self.propose_notes = view.cards, view.notes
        self.propose_form_notes = view.form_notes
        form = form_vm.readable(made.form_draft) if made.form_draft else None
        self.propose_form_lines = form_vm.summary(form) if form else []
        self._proposal = {
            "key": key,
            "payload": made.definition.model_dump(mode="json"),
            "form": form,
            "checks": view.checks,
        }
        # Nothing is ticked for the owner: how well this reads is not measured yet.
        self._import_products = [{**p, "checked": ""} for p in product_rows(made.products)]
        self._import_currency = currency
        self._import_added = []
        self._show_propose(vm.REVIEW)

    @rx.event(background=True)
    async def save_proposal(self, over: bool = False) -> AsyncIterator[rx.event.EventSpec]:
        """«Guardar sin publicar» / «Usar esta versión»: always a new version. `save_upgrade`'s
        checks; here a menu changed elsewhere is opened and the proposal stays, to be saved over
        it. With the autosave, what is typed becomes a version first; with something to fix it
        cannot, and is lost only after «Reemplazarlos» (`over`)."""

        async with self:
            asked = over is True and self.import_phase == vm.UNSAVED and bool(self._proposal)
            ready = (self.import_phase == vm.REVIEW or asked) and not self._upgrade_busy()
            focus = self._asked_over_own() if ready else None
            typed = ready and not focus and self.dirty and self._saves_alone()
            keep, drop = typed and self.error_count == 0, typed and asked
            if asked and ready and not focus:
                self._show_propose(vm.REVIEW)
            elif typed and not keep:
                focus = self._show_propose(vm.UNSAVED)
        if focus:
            yield focus
            return
        if keep:
            kept = await self._save_now()
            if not isinstance(kept, bool):  # the choice is on the page, not in this dialog
                yield kept
                return
            async with self:
                self.banner = ""  # the dialog covers it
                if not kept:
                    self.propose_error = vm.SAVE_FAILED
                    return
        async with self:
            if self.import_phase != vm.REVIEW or not self._proposal or self._upgrade_busy():
                return
            scope = self._scope_value()
            if scope is None:
                return
            if self.dirty and not drop:  # never lost: the proposal replaces what the editor holds
                self._stop_edited()
                return
            payload = dict(self._proposal["payload"])
            menu_id, mark, base = self.menu.menu_id, self._editor_mark, self._valid_payload
            expected = self.seen_version
            alone = self._saves_alone()
            newest = self.versions[0].version_id if self.versions else ""
            _tenant, tenant_id, _email = await self._session()
            if tenant_id is None:
                self.propose_error = NO_SESSION
                return
            self.saving = True
            self.propose_error = self.banner = ""
            self.just_published = False
        try:
            try:
                stored = await asyncio.to_thread(menu_detail, tenant_id, scope, UUID(menu_id))
            except (SQLAlchemyError, MenuNotFound, ValidationError) as exc:
                logger.error("whatsapp menu proposal check failed: %s", type(exc).__name__)
                async with self:
                    self.saving = False
                    if mark == self._editor_mark:
                        gone = isinstance(exc, MenuNotFound)
                        self.propose_error = GONE if gone else vm.SAVE_FAILED
                return
            found = stored.versions[0].version_id if stored.versions else ""
            if alone and newest_number(stored.versions) == expected:
                newest = found  # known only by its number since «Quedarme con lo mío»
            # A save that landed but could not be read back: this retry finds its own version.
            landed = found != newest and stored.payloads.get(found) == payload
            async with self:
                if mark != self._editor_mark:
                    self.saving = False
                    return
                if landed:
                    stored = self._take_landed(stored, base)
                elif self._upgrade_edited(base):
                    self.saving = False
                    self._stop_edited()
                    return
                elif found != newest:
                    self.saving = False
                    focus = self._show_newer_than_proposal(stored, base)
            if found != newest and not landed:
                if focus:
                    yield focus
                return
            detail: MenuDetail | None = stored
            if not landed:
                detail = await self._save_outside_lock(
                    tenant_id, scope, mark, menu_id, payload, expected=expected, editor=base
                )
                if isinstance(detail, MenuVersionConflict):  # saved between read and write
                    stored = await asyncio.to_thread(menu_detail, tenant_id, scope, UUID(menu_id))
                    async with self:
                        if mark == self._editor_mark:
                            focus = self._show_newer_than_proposal(stored, base)
                    if focus:
                        yield focus
                    return
            async with self:
                if mark != self._editor_mark:
                    return
                if detail is None:
                    self.banner = ""  # said inside the dialog, which covers the banner
                    self.propose_error = vm.SAVE_FAILED
                    return
                saved_id, number = detail.saved_id, detail.saved_version
                if self._upgrade_edited(base):  # the edit stays; the new version waits
                    self.editing_version_id = saved_id
                    self._rebuild_cards()
                    said = vm.EDIT_KEPT_ALONE if self._saves_alone() else vm.EDIT_KEPT
                    self._stop_proposal(said.format(n=number))
                    focus = self._show_conflict() if self.conflict_latest else None
                else:
                    kept = self._keeping_proposal()
                    self._open_version(saved_id)
                    self.seen_version = number  # never a version that landed after ours
                    self.review_answers = dict(kept["_proposal"]["checks"])
                    self.answers = with_review_notes(self.answers, self.review_answers)
                    self.propose_saved = vm.SAVED.format(n=number)
                    self.propose_text = ""
                    self._restore_proposal(kept, vm.PRODUCTS)
                    if not self.import_review.new_products:
                        self._after_products()
                    focus = _focus(HEADING_ID)
            if focus:
                yield focus
        except Exception as exc:  # noqa: BLE001 — a dialog that waits forever cannot be closed
            logger.error("whatsapp menu proposal save failed: %s", type(exc).__name__)
            async with self:
                self.saving = False
                if self.import_phase == vm.REVIEW:
                    self.propose_error = vm.SAVE_FAILED

    def _after_products(self) -> rx.event.EventSpec:
        return self._show_propose(vm.FORM if self.propose_form_lines else vm.DONE)

    @rx.event
    def leave_proposal_products(self) -> rx.event.EventSpec | None:
        if self.import_phase != vm.PRODUCTS or self.import_adding:
            return None
        return self._after_products()

    @rx.event
    def skip_proposal_form(self) -> rx.event.EventSpec | None:
        return self._show_propose(vm.DONE) if self.import_phase == vm.FORM else None

    @rx.event
    async def review_proposal_form(self) -> Any:
        """The questions go to the form's editor as unsaved changes: only its own «Guardar»
        writes them (there is one draft per number, with no history)."""
        from .whatsapp_form_state import WhatsAppFormState  # noqa: PLC0415 — cycle

        if self.import_phase != vm.FORM:
            return None
        tenant, _tenant_id, _email = await self._session()
        self._form_proposal = {
            "owner": [tenant, await self._connection_id()],
            "draft": self._proposal["form"],
        }
        self.banner, self.banner_tone = self.propose_saved, "ok"
        self._drop_import()
        return WhatsAppFormState.open_editor

    def _has_form_proposal(self, owner: tuple[str, str]) -> bool:
        return bool(self._form_proposal) and list(self._form_proposal["owner"]) == list(owner)

    def _take_form_proposal(self, owner: tuple[str, str]) -> dict[str, Any] | None:
        if not self._has_form_proposal(owner):
            return None
        draft, self._form_proposal = self._form_proposal["draft"], {}
        return draft

    @rx.event
    def finish_proposal(self) -> rx.event.EventSpec | None:
        """«Completar lo que falta» (step 2) or «Probar el menú» (step 4)."""
        if self.import_phase != vm.DONE:
            return None
        self.banner, self.banner_tone = self.propose_saved, "ok"
        self._drop_import()
        self._close_map()
        return self.guided_go(2 if self.gap_count else 4)

    @rx.event
    def finish_proposal_on_map(self) -> list[Any] | None:
        """«Ver mi menú como mapa»: closes the dialog on step 4, and from there to the map."""
        if self.import_phase != vm.DONE:
            return None
        self.finish_proposal()
        # The map waits for step 4's address: «atrás» and «‹ Paso 4» go back to it.
        return [
            self.guided_go(4),
            rx.call_script(
                "new Promise(done => { let n = 0; const look = () =>"
                " /flujo=menu&paso=4/.test(location.search) || n++ > 60"
                " ? done(!window.matchMedia('(min-width: 80em)').matches)"
                " : requestAnimationFrame(look); look(); })",
                callback=type(self).open_map,
            ),
        ]


__all__ = ["HEADING_ID", "MenuProposing"]
