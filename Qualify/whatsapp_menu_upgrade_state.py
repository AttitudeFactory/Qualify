"""The steps of «Usar mi formulario de pedido» (m-25362551): where customers order, how, and
the changes before they are saved. Part of `WhatsAppMenuState`, which owns the menu on screen
and the one way to save it (`_save_outside_lock`). Nothing here publishes.

The assistant works on `_upgrade_base`, the menu as it was when it opened. Saving checks that
the editor and the database still hold that menu; if not, nothing is written. Things can still
change while it waits: another number or menu on screen is left alone, and an edit is kept."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator
from dataclasses import replace
from typing import Any
from uuid import UUID

import reflex as rx
from pydantic import ValidationError
from qualify_api.whatsapp.menus import MenuNotFound, MenuVersionConflict
from qualify_api.whatsapp.menus.order_form_upgrade import find_doors
from qualify_api.whatsapp.menus.schema import MenuDefinition
from sqlalchemy.exc import SQLAlchemyError

from . import whatsapp_menu_upgrade_vm as vm
from .whatsapp_menu_draft_vm import OVER_DRAFT
from .whatsapp_menu_provider import MenuDetail, menu_detail
from .whatsapp_menu_vm import newest_number

logger = logging.getLogger(__name__)

HEADING_ID = "whatsapp-menu-upgrade-title"


def _focus(element_id: str) -> rx.event.EventSpec:
    return rx.call_script(
        "window.requestAnimationFrame(() => window.requestAnimationFrame(() => {"
        f"const el=document.getElementById('{element_id}');if(el)el.focus();}}));"
    )


class OrderFormUpgrade(rx.State, mixin=True):
    #: The menu on screen is valid and does not reach the form (set by `_apply`).
    takes_order_form: bool = False
    #: The number's form is the one with live products and prices (set by `_load`).
    order_form_live: bool = False

    upgrade_step: str = ""  # vm.STEP_*; "" = closed
    upgrade_steps: list[str] = []
    upgrade_doors: list[vm.DoorVM] = []
    upgrade_picked: list[int] = []
    upgrade_mode: str = vm.MODE_REPLACE
    upgrade_rows: list[vm.ChangeVM] = []
    upgrade_label_text: str = ""  # the proposal for the button's name; "" = none
    upgrade_rename: bool = False
    upgrade_error: str = ""
    _upgrade_base: dict[str, Any] = {}
    _upgrade_newest: str = ""  # the menu's newest saved version when it opened

    @rx.var
    def offers_order_form(self) -> bool:
        return self.has_menu and self.order_form_ready and self.takes_order_form

    @rx.var
    def upgrade_has_follower(self) -> bool:
        return any(d.follows for d in self.upgrade_doors)

    @rx.var
    def upgrade_number(self) -> int:
        steps = self.upgrade_steps
        return steps.index(self.upgrade_step) + 1 if self.upgrade_step in steps else 1

    def _drop_upgrade(self) -> None:
        self.upgrade_step = self.upgrade_error = self.upgrade_label_text = ""
        self.upgrade_steps, self.upgrade_doors, self.upgrade_rows = [], [], []
        self.upgrade_picked = []
        self.upgrade_rename = False
        self._upgrade_base = {}
        self._upgrade_newest = ""

    def _upgrade_busy(self) -> bool:
        return bool(
            self.saving
            or self.publishing
            or self.opening
            or self.pausing
            or self.card_busy
            or self.conflict_latest  # nothing is written until the owner chooses
            or self.suggest_busy  # its text would land in the menu being changed
        )

    def _upgrade_edited(self, base: dict[str, Any]) -> bool:
        """With the autosave, `base` may already hold changes that are in no version."""
        return self._valid_payload != base or (self.dirty and not self._saves_alone())

    def _stop_for_edit(self, text: str) -> None:
        """The menu was edited under the assistant: the edit stays on screen, unsaved."""
        self._drop_upgrade()
        self.banner, self.banner_tone = text, "warn"

    def _stop_changed_here(self) -> None:
        self._stop_for_edit(vm.CHANGED_HERE_ALONE if self._saves_alone() else vm.CHANGED_HERE)

    def _show_newer_than_upgrade(
        self, stored: MenuDetail, base: dict[str, Any]
    ) -> rx.event.EventSpec | None:
        """Another save came first: nothing is written; an edit made here wins the screen."""
        if focus := self._choose_over(stored):
            return focus
        if self._upgrade_edited(base):
            self._stop_changed_here()
            return None
        self._show_detail(stored, load_form=True)  # closes the assistant
        self.banner, self.banner_tone = vm.CHANGED_ELSEWHERE, "warn"
        return None

    def _take_landed(self, stored: MenuDetail, base: dict[str, Any]) -> MenuDetail:
        """A retry found that its version, the newest, was saved the first time. That save emptied
        the draft: one that is there now is another tab's, and an edit made here over `base` asks
        before it is replaced."""
        self.saving = False
        self._show_detail(stored, load_form=False)
        self._take_stored_draft(stored)
        newest = stored.versions[0].version_id
        number = newest_number(stored.versions)
        self.seen_version, self.conflict_latest = number, 0
        if self._saves_alone() and self._draft_held:
            self._draft_aside = True
            if self._upgrade_edited(base):
                self._ask_which(number, self._draft_revision, held=True, over=OVER_DRAFT)
        return replace(stored, saved_id=newest, saved_version=number)

    def _upgrade_menu(self) -> MenuDefinition:
        return MenuDefinition.model_validate(self._upgrade_base)

    def _show_upgrade_step(self, step: str) -> rx.event.EventSpec:
        if step == vm.STEP_REVIEW:
            menu = self._upgrade_menu()
            plan = vm.make_plan(menu, self.upgrade_mode, self.upgrade_picked)
            self.upgrade_rows = vm.change_rows(menu, plan)
            text = plan.label.text if plan.label else ""
            if text != self.upgrade_label_text:
                self.upgrade_label_text, self.upgrade_rename = text, False
        self.upgrade_error = ""
        self.upgrade_step = step
        return _focus(HEADING_ID)

    @rx.event
    def open_upgrade(self) -> rx.event.EventSpec | None:
        unsaved = self.dirty and not self._saves_alone()
        if not self.offers_order_form or unsaved or self._upgrade_busy():
            return None
        if focus := self._asked_over_own():
            return focus
        self._drop_upgrade()
        self._upgrade_base = dict(self._valid_payload)
        self._upgrade_newest = self.versions[0].version_id if self.versions else ""
        menu = self._upgrade_menu()
        found = find_doors(menu)
        self.upgrade_steps = vm.steps_for(found)
        self.upgrade_mode = vm.recommended_mode(found, live_form=self.order_form_live)
        self.upgrade_doors = vm.door_rows(menu, [])
        return self._show_upgrade_step(self.upgrade_steps[0])

    @rx.event
    def set_upgrade_open(self, value: bool) -> None:
        """«Cancelar» or Esc: nothing changes. Not while saving: it can no longer be undone."""
        if not value and not self.saving:
            self._drop_upgrade()

    @rx.event
    def toggle_upgrade_door(self, index: int) -> None:
        if self.upgrade_step != vm.STEP_DOORS or not 0 <= index < len(self.upgrade_doors):
            return
        if self.upgrade_doors[index].follows:
            return
        self.upgrade_picked = sorted(set(self.upgrade_picked) ^ {index})
        self.upgrade_doors = vm.door_rows(self._upgrade_menu(), self.upgrade_picked)

    @rx.event
    def set_upgrade_mode(self, mode: str) -> None:
        if self.upgrade_step == vm.STEP_MODE and mode in (vm.MODE_BOTH, vm.MODE_REPLACE):
            self.upgrade_mode = mode

    @rx.event
    def set_upgrade_rename(self, value: bool) -> None:
        self.upgrade_rename = bool(value)

    @rx.event
    def upgrade_next(self) -> rx.event.EventSpec | None:
        if self.upgrade_step not in self.upgrade_steps[:-1]:
            return None
        if self.upgrade_step == vm.STEP_DOORS and not self.upgrade_picked:
            return None
        return self._show_upgrade_step(self.upgrade_steps[self.upgrade_number])

    @rx.event
    def upgrade_back(self) -> rx.event.EventSpec | None:
        if self.saving or self.upgrade_step not in self.upgrade_steps[1:]:
            return None
        return self._show_upgrade_step(self.upgrade_steps[self.upgrade_number - 2])

    @rx.event
    def upgrade_add_answer(self) -> rx.event.EventSpec | None:
        """No button to order from: close and go to the menu's answers."""
        self._drop_upgrade()
        self._close_map()
        return self.guided_go(2)

    @rx.event(background=True)
    async def save_upgrade(self) -> AsyncIterator[rx.event.EventSpec]:
        """Save the reviewed menu as a new version, not published, and open it."""
        from .whatsapp_menu_state import MENUS_HEADING_ID  # noqa: PLC0415 — cycle

        async with self:
            ready = self.upgrade_step == vm.STEP_REVIEW and not self._upgrade_busy()
            focus = self._asked_over_own() if ready else None
        if focus:
            yield focus
            return
        async with self:
            # `saving` is taken before the lock is released: a second tap stops here.
            if self.upgrade_step != vm.STEP_REVIEW or self._upgrade_busy():
                return
            scope = self._scope_value()
            if scope is None:
                return
            if self._upgrade_edited(self._upgrade_base):
                self._stop_changed_here()
                return
            base, newest = self._upgrade_base, self._upgrade_newest
            plan = vm.make_plan(
                self._upgrade_menu(),
                self.upgrade_mode,
                self.upgrade_picked,
                rename=self.upgrade_rename,
            )
            payload = plan.definition.model_dump(mode="json")
            menu_id = self.menu.menu_id
            mark, expected = self._editor_mark, self.seen_version
            alone = self._saves_alone()
            ai = self._ai_source  # the plan starts from the version on screen
            _tenant, tenant_id, _email = await self._session()
            if tenant_id is None:
                self.upgrade_error = vm.NO_SESSION
                return
            self.saving = True
            self.upgrade_error = self.banner = ""
            self.just_published = False
        try:
            try:
                stored = await asyncio.to_thread(menu_detail, tenant_id, scope, UUID(menu_id))
            except (SQLAlchemyError, MenuNotFound, ValidationError) as exc:
                logger.error("whatsapp menu upgrade check failed: %s", type(exc).__name__)
                async with self:
                    self.saving = False
                    if mark == self._editor_mark:
                        self.upgrade_error = vm.GONE if isinstance(exc, MenuNotFound) else vm.FAILED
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
                    self._stop_changed_here()
                    return
                elif found != newest:
                    self.saving = False
                    focus = self._show_newer_than_upgrade(stored, base)
            if found != newest and not landed:
                yield focus or self._told_over_map() or _focus(MENUS_HEADING_ID)
                return
            detail: MenuDetail | None = stored
            if not landed:
                detail = await self._save_outside_lock(
                    tenant_id,
                    scope,
                    mark,
                    menu_id,
                    payload,
                    expected=expected,
                    editor=base,
                    ai=ai,
                )
                if isinstance(detail, MenuVersionConflict):  # saved between read and write
                    stored = await asyncio.to_thread(menu_detail, tenant_id, scope, UUID(menu_id))
                    async with self:
                        if mark != self._editor_mark:
                            return
                        focus = self._show_newer_than_upgrade(stored, base)
                    yield focus or self._told_over_map() or _focus(MENUS_HEADING_ID)
                    return
            async with self:
                if mark != self._editor_mark:
                    return
                if detail is None:
                    self.banner = ""  # said inside the assistant, which covers the banner
                    self.upgrade_error = vm.FAILED
                    return
                saved_id, number = detail.saved_id, detail.saved_version
                if self._upgrade_edited(base):  # the edit stays; the new version waits
                    self.editing_version_id = saved_id
                    self._rebuild_cards()
                    alone = self._saves_alone()
                    kept = vm.KEPT_ASIDE_ALONE if alone else vm.SAVED_WITHOUT_EDIT
                    self._stop_for_edit(kept.format(n=number))
                    if self.conflict_latest:
                        focus = self._show_conflict()
                elif self._open_version(saved_id):  # closes the assistant
                    self.seen_version = number  # never a version that landed after ours
                    self.banner, self.banner_tone = vm.SAVED.format(n=number), "ok"
            yield focus or self._told_over_map() or _focus(MENUS_HEADING_ID)
        except Exception as exc:  # noqa: BLE001 — a dialog that waits forever cannot be closed
            logger.error("whatsapp menu upgrade failed: %s", type(exc).__name__)
            async with self:
                self.saving = False
                if self.upgrade_step:
                    self.upgrade_error = vm.FAILED


__all__ = ["HEADING_ID", "OrderFormUpgrade"]
