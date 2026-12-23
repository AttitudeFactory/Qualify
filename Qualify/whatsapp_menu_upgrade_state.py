"""The steps of «Usar mi formulario de pedido» (m-25362551): where customers order, how, and
the changes before they are saved. Part of `WhatsAppMenuState`, which owns the menu on screen
and the one way to save it (`_save_outside_lock`). Nothing here publishes.

The assistant works on `_upgrade_base`, the menu as it was when it opened. Saving checks that
the editor and the database still hold that menu; if not, nothing is written."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator
from typing import Any
from uuid import UUID

import reflex as rx
from pydantic import ValidationError
from qualify_api.whatsapp.menus import MenuNotFound
from qualify_api.whatsapp.menus.order_form_upgrade import find_doors
from qualify_api.whatsapp.menus.schema import MenuDefinition
from sqlalchemy.exc import SQLAlchemyError

from . import whatsapp_menu_upgrade_vm as vm
from .whatsapp_menu_provider import menu_detail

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
            self.saving or self.publishing or self.opening or self.pausing or self.card_busy
        )

    def _upgrade_menu(self) -> MenuDefinition:
        return MenuDefinition.model_validate(self._upgrade_base)

    def _show_upgrade_step(self, step: str) -> rx.event.EventSpec:
        if step == vm.STEP_REVIEW:
            menu = self._upgrade_menu()
            plan = vm.make_plan(menu, self.upgrade_mode, self.upgrade_picked)
            self.upgrade_rows = vm.change_rows(menu, plan)
            self.upgrade_label_text = plan.label.text if plan.label else ""
            self.upgrade_rename = False
        self.upgrade_error = ""
        self.upgrade_step = step
        return _focus(HEADING_ID)

    @rx.event
    def open_upgrade(self) -> rx.event.EventSpec | None:
        if not self.offers_order_form or self.dirty or self._upgrade_busy():
            return None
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
        self.advanced_open = False
        return self.guided_go(2)

    @rx.event(background=True)
    async def save_upgrade(self) -> AsyncIterator[rx.event.EventSpec]:
        """Save the reviewed menu as a new version, not published, and open it."""
        from .whatsapp_menu_state import MENUS_HEADING_ID  # noqa: PLC0415 — cycle

        async with self:
            # `saving` is taken before anything is awaited: a second tap stops here.
            if self.upgrade_step != vm.STEP_REVIEW or self._upgrade_busy():
                return
            scope = self._scope_value()
            if scope is None:
                return
            if self.dirty or self._valid_payload != self._upgrade_base:
                self._drop_upgrade()
                self.banner, self.banner_tone = vm.CHANGED_HERE, "warn"
                return
            self.saving = True
            self.upgrade_error = self.banner = ""
            self.just_published = False
            plan = vm.make_plan(
                self._upgrade_menu(),
                self.upgrade_mode,
                self.upgrade_picked,
                rename=self.upgrade_rename,
            )
            menu_id, newest = self.menu.menu_id, self._upgrade_newest
            _tenant, tenant_id, _email = await self._session()
            if tenant_id is None:
                self.saving = False
                self.upgrade_error = vm.NO_SESSION
                return
        # shortcut: read, then write — two saves within the same instant both land (as two
        # versions, nothing lost); pass the expected version to `save_version` if it matters.
        try:
            stored = await asyncio.to_thread(menu_detail, tenant_id, scope, UUID(menu_id))
        except (SQLAlchemyError, MenuNotFound, ValidationError) as exc:
            logger.error("whatsapp menu upgrade check failed: %s", type(exc).__name__)
            async with self:
                self.saving = False
                self.upgrade_error = vm.GONE if isinstance(exc, MenuNotFound) else vm.FAILED
            return
        if (stored.versions[0].version_id if stored.versions else "") != newest:
            async with self:
                self.saving = False
                self._show_detail(stored, load_form=True)  # closes the assistant
                self.banner, self.banner_tone = vm.CHANGED_ELSEWHERE, "warn"
            yield _focus(MENUS_HEADING_ID)
            return
        payload = plan.definition.model_dump(mode="json")
        detail = await self._save_outside_lock(tenant_id, scope, menu_id, payload)
        async with self:
            if detail is None:
                self.banner = ""  # said inside the assistant, which covers the banner
                self.upgrade_error = vm.FAILED
                return
            saved = detail.versions[0]
            if self._open_version(saved.version_id):  # closes the assistant
                number = saved.label.lower().removeprefix("versión ").strip()
                self.banner, self.banner_tone = vm.SAVED.format(n=number), "ok"
        yield _focus(MENUS_HEADING_ID)


__all__ = ["HEADING_ID", "OrderFormUpgrade"]
