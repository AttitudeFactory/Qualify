"""Reflex state of «Cuando estás cerrado» (m-25460500): one draft (on/off, orders, text) per
WhatsApp number, saved together.

- The number is the one selected in `WhatsAppState` and must be in its list; the provider's
  tenant door refuses any other. A result that lands after the owner changed number or
  business is dropped.
- Entering always reads again: the hours may have just changed on «Datos de tu negocio».
- With unsaved changes, a link of the app or another number asks first (`leave_open`). The
  browser's «atrás» cannot ask: the draft waits in `_drafts`, one per number, and comes back
  with it. It lives as long as the session's state (logout and another business drop it).
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator
from uuid import UUID

import reflex as rx

from . import whatsapp_closed_vm as vm
from .auth_state import AuthState
from .fresh_mark import fresh_mark, mark_field
from .tenant import tenant_uuid
from .whatsapp_closed_provider import ClosedNoticeError, blocker_of, load, preview, save
from .whatsapp_state import WhatsAppState

#: (enabled, takes_orders, text)
Settings = tuple[bool, bool, str]

logger = logging.getLogger(__name__)

MESSAGE_ID = "q-closed-text"
_TOAST_MS = 6000
#: A pause in the typing before the preview is read again.
_PREVIEW_PAUSE_S = 0.35
_TO_NUMBER = "numero:"
_CURSOR_JS = f"(document.getElementById('{MESSAGE_ID}') || {{}}).selectionStart ?? -1"
_FOCUS_JS = f"document.getElementById('{MESSAGE_ID}')?.focus()"


class WhatsAppClosedState(rx.State):
    loaded_for: str = ""
    loading: bool = False
    load_error: str = ""
    saving: bool = False
    save_error: str = ""

    enabled: bool = False
    takes_orders: bool = True
    text: str = ""
    saved_enabled: bool = False
    _saved_takes_orders: bool = True
    _saved_text: str = ""
    #: The saved values the draft on screen started from.
    _base: Settings = (False, True, "")
    #: What was not saved, by `_draft_key`: (the draft, its `_base`).
    _drafts: dict[str, tuple[Settings, Settings]] = {}
    #: business:number of what is on screen.
    _draft_key: str = ""

    hours: str = ""
    opening: str = ""
    preview: str = ""
    preview_error: str = ""
    blocker: str = ""
    blocker_text: str = ""
    has_menu: bool = False

    leave_open: bool = False
    _leave_target: str = ""
    #: «Guardar y salir» tapped while a save was running: where to go when it succeeds.
    _after_save: str = ""
    _read_mark: int = mark_field()
    _preview_mark: int = mark_field()

    # -- derived --------------------------------------------------------------------------

    @rx.var
    def dirty(self) -> bool:
        return self.loaded_for != "" and (
            (self.enabled, self.takes_orders, self.text)
            != (self.saved_enabled, self._saved_takes_orders, self._saved_text)
        )

    @rx.var
    def changed_elsewhere(self) -> bool:
        """What is saved is no longer what this draft started from."""
        return self.dirty and self._base != self._saved()

    @rx.var
    def text_error(self) -> str:
        return vm.text_problem(self.text)

    @rx.var
    def own_text(self) -> bool:
        return vm.is_own_text(self.text)

    @rx.var
    def has_opening(self) -> bool:
        return vm.OPENING in self.text

    @rx.var
    def count(self) -> str:
        return vm.counter(self.text)

    @rx.var
    def help_text(self) -> str:
        return vm.message_help(self.opening) if self.has_opening else vm.NO_OPENING_HELP

    @rx.var
    def hours_href(self) -> str:
        return vm.hours_href(self.loaded_for)

    @rx.var
    def menu_href(self) -> str:
        return vm.menu_href(self.loaded_for)

    @rx.var
    def switch_locked(self) -> bool:
        """Cannot be turned on; what is already on can always be turned off."""
        return self.blocker != "" and not self.enabled

    @rx.var
    def orders_idle(self) -> bool:
        """The orders choice changes nothing: the message is off or cannot be sent."""
        return not self.enabled or self.blocker != ""

    @rx.var
    def not_sent(self) -> bool:
        return self.saved_enabled and self.blocker != ""

    # -- session --------------------------------------------------------------------------

    async def _ids(self) -> tuple[UUID | None, str]:
        """(the session's business, the selected number, "" when it is not in its list)."""
        auth = await self.get_state(AuthState)
        wa = await self.get_state(WhatsAppState)
        tenant = tenant_uuid(auth.session_tenant_id) if auth.session_tenant_id else None
        selected = wa.selected_connection_id
        known = selected in {n.connection_id for n in wa.numbers}
        return tenant, selected if known and vm.parse_connection(selected) else ""

    def _saved(self) -> Settings:
        return self.saved_enabled, self._saved_takes_orders, self._saved_text

    def _set_saved(self, saved: Settings) -> None:
        self.saved_enabled, self._saved_takes_orders, self._saved_text = self._base = saved

    def _late_save(self, key: str, saved: Settings) -> None:
        """A save ended after the owner left its number, or came back to it."""
        if key == self._draft_key and self.loaded_for:
            clean = not self.dirty
            self._set_saved(saved)
            if clean or vm.as_saved(self.enabled, self.takes_orders, self.text) == saved:
                self._reset_draft()
        elif key in self._drafts:
            draft, _ = self._drafts[key]
            others = {k: v for k, v in self._drafts.items() if k != key}
            same = vm.as_saved(*draft) == saved
            self._drafts = others if same else {**others, key: (draft, saved)}

    def _reset_draft(self) -> None:
        self._base = self._saved()
        self.enabled = self.saved_enabled
        self.takes_orders = self._saved_takes_orders
        self.text = self._saved_text
        self.save_error = ""

    def _block(self, blocker: str, text: str) -> None:
        """The hours changed elsewhere while this screen was open: say it, with its way out."""
        self.blocker, self.blocker_text = blocker, text
        self.preview = self.opening = ""
        if blocker == vm.BLOCK_HOURS:
            self.hours = ""

    # -- load -----------------------------------------------------------------------------

    @rx.event(background=True)
    async def ensure_loaded(self) -> AsyncIterator[rx.event.EventHandler]:
        """The panel mounted, the number changed, or «Reintentar»."""
        async with self:
            self._preview_mark = fresh_mark()
            read_mark = self._read_mark = fresh_mark()
            tenant_id, connection_id = await self._ids()
            if self.dirty:
                draft = (self.enabled, self.takes_orders, self.text)
                self._drafts = {**self._drafts, self._draft_key: (draft, self._base)}
            self.loaded_for = ""
            self.load_error = self.save_error = self.preview_error = ""
            self.leave_open = False
            self._leave_target = self._after_save = ""
            self.saving = False
            self.loading = True
        view, error = None, ""
        if tenant_id is None:
            error = vm.NO_SESSION
        elif not connection_id:
            error = vm.LOAD_FAILED
        else:
            try:
                view = await asyncio.to_thread(load, tenant_id, UUID(connection_id))
            except ClosedNoticeError as exc:
                error = exc.message
            except Exception as exc:  # noqa: BLE001 — worded, never shown
                logger.warning("closed notice load failed: %s", type(exc).__name__)
                error = vm.LOAD_FAILED
        async with self:
            if read_mark != self._read_mark:
                return  # a newer read owns the screen
            self.loading = False
            if (tenant_id, connection_id) != await self._ids():
                return
            if view is None:
                self.load_error = error
                return
            self._set_saved((view.enabled, view.takes_orders, view.text))
            self._reset_draft()
            self.hours, self.opening, self.preview = view.hours, view.opening, view.preview
            self.blocker, self.blocker_text = view.blocker, view.blocker_text
            self.has_menu = view.has_menu
            self.loaded_for = connection_id
            self._draft_key = f"{tenant_id}:{connection_id}"
            kept = self._drafts.get(self._draft_key)
            if kept is None:
                return
            self._drafts = {k: v for k, v in self._drafts.items() if k != self._draft_key}
            draft, base = kept
            if vm.as_saved(*draft) == self._saved():
                return
            self.enabled, self.takes_orders, self.text = draft
            self._base = base
        yield WhatsAppClosedState.refresh_preview

    # -- the draft ------------------------------------------------------------------------

    @rx.event
    def set_enabled(self, value: bool) -> None:
        if value and self.blocker:
            return
        self.enabled = bool(value)
        self.save_error = ""

    @rx.event
    def set_takes_orders(self, value: bool) -> rx.event.EventHandler:
        self.takes_orders = bool(value)
        self.text = vm.text_after_orders(self.text, self.takes_orders)
        self.save_error = ""
        return WhatsAppClosedState.refresh_preview

    @rx.event
    def set_text(self, value: str) -> rx.event.EventHandler:
        self.text = value if isinstance(value, str) else ""
        self.save_error = ""
        return WhatsAppClosedState.refresh_preview

    @rx.event
    def restore_text(self) -> list[rx.event.EventSpec | rx.event.EventHandler]:
        self.text = vm.suggested(self.takes_orders)
        self.save_error = ""
        # Its button goes away with the owner's text: the focus would be lost.
        return [WhatsAppClosedState.refresh_preview, rx.call_script(_FOCUS_JS)]

    @rx.event
    def show_saved(self) -> list[rx.event.EventSpec | rx.event.EventHandler]:
        """«Ver lo guardado»: the draft goes, what someone else saved stays."""
        self._reset_draft()
        return [WhatsAppClosedState.refresh_preview, rx.call_script(_FOCUS_JS)]

    @rx.event
    def ask_insert_opening(self) -> rx.event.EventSpec:
        return rx.call_script(_CURSOR_JS, callback=WhatsAppClosedState.insert_opening)

    @rx.event
    def insert_opening(self, position: int) -> list[rx.event.EventSpec | rx.event.EventHandler]:
        if vm.OPENING not in self.text:
            at = position if isinstance(position, int) else -1
            self.text = vm.with_opening(self.text, at)
            self.save_error = ""
        return [WhatsAppClosedState.refresh_preview, rx.call_script(_FOCUS_JS)]

    @rx.event(background=True)
    async def refresh_preview(self) -> None:
        """What the customer reads for the draft, from the service. Only the last one asked
        is shown."""
        async with self:
            preview_mark = self._preview_mark = fresh_mark()
        await asyncio.sleep(_PREVIEW_PAUSE_S)
        async with self:
            if preview_mark != self._preview_mark or self.blocker or vm.text_problem(self.text):
                return
            tenant_id, connection_id = await self._ids()
            if tenant_id is None or not connection_id or connection_id != self.loaded_for:
                return
            text, takes_orders = self.text, self.takes_orders
        shown = error = blocker = ""
        try:
            shown = await asyncio.to_thread(
                preview, tenant_id, UUID(connection_id), text, takes_orders
            )
        except ClosedNoticeError as exc:
            error, blocker = exc.message, blocker_of(exc)
        except Exception as exc:  # noqa: BLE001
            logger.warning("closed notice preview failed: %s", type(exc).__name__)
            error = vm.PREVIEW_FAILED
        async with self:
            if (
                preview_mark != self._preview_mark
                or (tenant_id, connection_id) != await self._ids()
            ):
                return
            self.preview, self.preview_error = shown, error
            if blocker:
                self._block(blocker, error)

    # -- save -----------------------------------------------------------------------------

    @rx.event(background=True)
    async def save_notice(self) -> AsyncIterator[rx.event.EventSpec | rx.event.EventHandler]:
        async with self:
            target, self._leave_target = self._leave_target, ""
            self.leave_open = False
            tenant_id, connection_id = await self._ids()
            if self.saving:
                self._after_save = target or self._after_save
                return
            if not self.loaded_for or connection_id != self.loaded_for:
                return
            draft = (self.enabled, self.takes_orders, self.text)
            self.save_error = vm.text_problem(self.text)
            if tenant_id is None:
                self.save_error = vm.NO_SESSION
            if self.save_error:
                return
            self.saving, self._after_save = True, target
            read_mark, key = self._read_mark, self._draft_key
        enabled, takes_orders, text = draft
        stored, error, blocker = None, "", ""
        try:
            stored = await asyncio.to_thread(
                save,
                tenant_id,
                UUID(connection_id),
                enabled=enabled,
                text=text,
                takes_orders=takes_orders,
            )
        except ClosedNoticeError as exc:
            error, blocker = exc.message, blocker_of(exc)
        except PermissionError:
            error = vm.NO_SESSION
        except Exception as exc:  # noqa: BLE001
            logger.error("closed notice save failed: %s", type(exc).__name__)
            error = vm.SAVE_FAILED
        async with self:
            if read_mark != self._read_mark or (tenant_id, connection_id) != await self._ids():
                if stored is not None:
                    self._late_save(key, (stored.enabled, stored.takes_orders, stored.template))
                return  # another number or business is on screen
            self.saving = False
            target, self._after_save = self._after_save, ""
            if stored is None:
                self.save_error = error
                if blocker:
                    self._block(blocker, error)
                return
            self._set_saved((stored.enabled, stored.takes_orders, stored.template))
            if self.text == text:  # typed nothing meanwhile
                self.text = stored.template
            if again := target != "" and self.dirty:
                self._leave_target = target  # typed meanwhile: saved too, then it leaves
        yield rx.toast.success(vm.SAVED_ON if stored.enabled else vm.SAVED_OFF, duration=_TOAST_MS)
        if again:
            yield WhatsAppClosedState.save_notice
        elif target:
            yield _go(target)

    # -- leaving --------------------------------------------------------------------------

    def _ask_leave(self, target: str) -> rx.event.EventSpec | rx.event.EventHandler | None:
        if not self.dirty:
            return _go(target)
        self._leave_target, self._after_save = target, ""
        self.leave_open = True
        return None

    @rx.event
    def leave_to(self, href: str) -> rx.event.EventSpec | rx.event.EventHandler | None:
        """A link of the app was tapped with unsaved changes (`close_guard.link_guard`)."""
        path = vm.app_path(href)
        return self._ask_leave(path) if path else None

    @rx.event
    def choose_number(
        self, connection_id: str
    ) -> rx.event.EventSpec | rx.event.EventHandler | None:
        """The page's number selector."""
        return self._ask_leave(_TO_NUMBER + str(connection_id))

    @rx.event
    def set_leave_open(self, value: bool) -> None:
        self.leave_open = bool(value) and self._leave_target != ""
        if not self.leave_open:
            self._leave_target = ""

    @rx.event
    def discard_and_leave(self) -> list[rx.event.EventSpec | rx.event.EventHandler]:
        target, self._leave_target = self._leave_target, ""
        self.leave_open = False
        if not target:
            return []
        self._reset_draft()
        self._read_mark = fresh_mark()  # a save still running no longer answers here
        self.saving, self.loaded_for = False, ""
        # Read again: a link to this same page does not mount it anew.
        return [_go(target), WhatsAppClosedState.ensure_loaded]


def _go(target: str) -> rx.event.EventSpec | rx.event.EventHandler:
    if target.startswith(_TO_NUMBER):
        return WhatsAppState.select_connection(target.removeprefix(_TO_NUMBER))
    return rx.redirect(target)
