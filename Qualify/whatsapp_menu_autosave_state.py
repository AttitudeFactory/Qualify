"""The autosave of the menu editor (`docs/whatsapp-menu-autoguardado.md`). Part of
`WhatsAppMenuState`, which owns the form and the one way to change it (`_apply`).

What is typed goes to the menu's draft, never to a version: customers get nothing from here.
`unstored` is what is not in the database yet; `dirty` still means «not the version it started
from». One saver per tab waits for a pause in the typing; whoever replaces the editor's content
stores first (`_store_draft`). Two writes of one tab never run at once: the second would meet the
revision of the first and take it for somebody else's.

With the switch off nothing is written from here, and a stored draft is still opened."""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable
from typing import Any, Final
from uuid import UUID

import reflex as rx
from pydantic import ValidationError
from qualify_api.whatsapp.menus import (
    MenuDraftNotSaved,
    MenuDraftRecord,
    MenuVersionConflict,
)
from sqlalchemy.exc import SQLAlchemyError

from . import whatsapp_menu_draft_vm as vm
from .fresh_mark import fresh_mark, mark_field
from .server_event import start_event
from .whatsapp_menu_provider import (
    DraftConflict,
    DraftWrite,
    MenuDetail,
    MenuNotFound,
    menu_detail,
    store_draft,
)
from .whatsapp_menu_vm import MenuForm, newest_number

logger = logging.getLogger(__name__)

#: A wait of another process is over: a restart killed who was waiting.
_PROCESS: Final = fresh_mark()
_POLL_S: Final = 0.05
#: How long leaving waits for a save that does not end.
_GIVE_UP_S: Final = 30.0
#: The most that logging out or changing business waits for what was just typed.
_LEAVING_S: Final = 3.0
#: A draft read from the database, with its form.
OpenDraft = tuple[MenuForm, MenuDraftRecord]


class MenuAutosave(rx.State, mixin=True):
    autosave_on: bool = False
    unstored: bool = False  # something typed is not in the database yet
    save_note: str = ""  # a `NOTE_*`
    retry_step: str = ""  # a `RETRY_*`: since «Reintentar» was tapped, until the next edit
    conflict_over: str = ""  # an `OVER_*`: what the choice card (`conflict_latest`) is about

    _draft_revision: int = 0
    _draft_held: bool = False  # the menu has a stored draft
    _draft_locked: bool = False  # one this code cannot read: never written over
    _draft_aside: bool = False  # an older version is on screen, and the draft waits
    _draft_edit: int = mark_field()  # new on each edit
    _draft_first: float = 0.0  # when the oldest and the newest unstored edit were made
    _draft_last: float = 0.0
    _draft_sent: tuple[tuple[bytes, ...], ...] = ()  # the saves whose answer never came
    _saver: int = 0
    _saver_until: tuple[int, float] = (0, 0.0)
    _write_until: tuple[int, float] = (0, 0.0)
    _conflict_empty: bool = False  # the menu of the conflict has no version
    _conflict_revision: int = 0
    _conflict_held: bool = False
    _switch_told: int = 0  # the edit (`_draft_edit`) that could not go with another business

    @rx.var
    def save_text(self) -> str:
        return vm.save_line(self.save_note, errors=self.error_count > 0)

    @rx.var
    def unkept(self) -> bool:
        """Closing the tab now would lose something."""
        return self.unstored if self._saves_alone() else self.dirty

    @rx.var
    def conflict_words(self) -> list[str]:
        alone = self._saves_alone()
        return vm.conflict_words(self.conflict_over, autosave=alone, typed=self.dirty)

    def _saves_alone(self) -> bool:
        return self.autosave_on and not self._draft_locked

    def _note(self, note: str) -> None:
        if note != self.save_note:  # an assigned field is resent, equal or not
            self.save_note = note

    def _retry(self, step: str) -> None:
        if step != self.retry_step:
            self.retry_step = step

    # -- the form on screen ---------------------------------------------------------------

    def _read_autosave(self) -> None:
        on = vm.menu_autosave_on(self._scope.get("tenant_id"))
        if on != self.autosave_on:
            self.autosave_on = on
            if on and self.dirty and self.menu.menu_id:  # typed while it was off
                self._draft_edited()

    def _forget_draft(self) -> None:
        """No menu is open."""
        self.unstored = self._draft_held = self._draft_locked = self._draft_aside = False
        self._draft_revision = 0
        self._draft_sent = ()
        self.conflict_over = ""
        self._note("")
        self._retry("")

    def _take_stored_draft(self, detail: MenuDetail) -> OpenDraft | None:
        """The draft that came with a read of the menu, when there is one to open."""
        self._read_autosave()
        draft = detail.draft
        form = None
        if draft is not None and draft.form is not None:
            form = vm.read_form(draft.form, draft.form_version)
        self._draft_revision = draft.revision if draft is not None else 0
        self._draft_held = draft is not None and draft.form is not None
        self._draft_locked = draft is None or (self._draft_held and form is None)
        return (form, draft) if form is not None and draft is not None else None

    def _draft_loaded(self, opened: OpenDraft | None) -> None:
        """Called with a version on screen: nothing is typed over it, or `opened` is."""
        self.unstored = False
        self._draft_sent = ()
        self.conflict_over = ""
        self._note("")
        self._retry("")
        self._draft_aside = opened is None and self._draft_held and not self._draft_locked
        if opened is None:
            return
        form, draft = opened
        self._ai_source = draft.ai
        self._map_shape, self._map_auto = None, ()
        self._apply(form, edited=False)
        self._clear_undo()
        self.dirty = self._undo_last != self._stored[1]
        if not self.dirty:
            return
        self._note(vm.NOTE_BACK)
        if draft.base_version < self.seen_version:
            self._ask_which(self.seen_version, draft.revision, held=True)

    def _draft_edited(self) -> None:
        """Called by `_apply` on every change."""
        now = time.time()
        self._retry("")
        if self._draft_aside and not self.conflict_latest:
            self._ask_over_own()
        if not self._saves_alone():
            self._note(vm.NOTE_MANUAL if self.autosave_on else "")
            return
        if not self.unstored:
            self._draft_first = now
            self.unstored = True
        self._draft_last = now
        self._draft_edit = fresh_mark()
        if self.conflict_latest:
            self._note(vm.NOTE_CHOOSE)
            return
        if self.save_note != vm.NOTE_FAILED:  # said until something is saved
            self._note(vm.NOTE_SAVING)
        self._start_saver()

    def _draft_undone(self) -> None:
        """«Deshacer» went back to exactly the version."""
        if self.conflict_over == vm.OVER_OWN_DRAFT:  # nothing to replace the draft with
            self.conflict_latest = 0
            self.conflict_over = ""
            self.unstored = False
            self._note("")

    def _start_saver(self) -> None:
        from .whatsapp_menu_state import WhatsAppMenuState  # noqa: PLC0415 — cycle

        if not self._alive(self._saver_until):
            start_event(WhatsAppMenuState.autosave())

    def _store_soon(self) -> None:
        """A step was closed, or the map: no more waiting."""
        from .whatsapp_menu_state import WhatsAppMenuState  # noqa: PLC0415 — cycle

        if self.unstored and not self.conflict_latest:
            start_event(WhatsAppMenuState.store_now())

    @staticmethod
    def _alive(until: tuple[int, float]) -> bool:
        return until[0] == _PROCESS and until[1] > time.time()

    # -- two tabs, or an older version over the draft ---------------------------------------

    def _ask_which(
        self, latest: int, revision: int, *, held: bool, over: str = vm.OVER_VERSION
    ) -> None:
        """Nothing is saved until the owner chooses on the card."""
        self._conflict_empty = latest == 0
        self.conflict_latest = max(latest, 1)
        self.conflict_over = over
        self._conflict_revision, self._conflict_held = revision, held
        self._retry("")
        if self.autosave_on:
            self._note(vm.NOTE_CHOOSE)

    def _ask_over_own(self) -> None:
        revision = self._draft_revision
        self._ask_which(self.seen_version, revision, held=True, over=vm.OVER_OWN_DRAFT)

    def _asked_over_own(self) -> rx.event.EventSpec | None:
        """Before a new version is made from the older one on screen: it would empty the draft
        that waits. With something typed, whoever asks has its own notice."""
        if not self._draft_aside or self.dirty or self.conflict_latest:
            return None
        self._ask_over_own()
        return self._show_conflict()

    def _meet_conflict(self, conflict: MenuVersionConflict) -> None:
        if isinstance(conflict, DraftConflict):
            over = vm.OVER_DRAFT if conflict.over_draft else vm.OVER_VERSION
            self._ask_which(conflict.latest, conflict.revision, held=conflict.held, over=over)
        else:
            self._ask_which(conflict.latest, self._draft_revision, held=self._draft_held)

    def _write_over(self) -> None:
        """«Quedarme con lo mío»: what is stored now is what the next save replaces."""
        self.seen_version = 0 if self._conflict_empty else self.conflict_latest
        self.conflict_latest = 0
        self.conflict_over = ""
        self._draft_revision, self._draft_held = self._conflict_revision, self._conflict_held
        self._draft_aside = False
        self._draft_sent = ()
        self._note("")
        if self._saves_alone() and self.dirty:
            self._draft_edited()

    @rx.event
    def go_choose(self) -> rx.event.EventSpec | None:
        return self._show_conflict() if self.conflict_latest else None

    # -- saving ---------------------------------------------------------------------------

    def _draft_settled(self) -> None:
        self.unstored = False
        self._draft_sent = ()
        self._note(vm.NOTE_SAVED if self.dirty else "")
        if self.retry_step == vm.RETRY_GOING:  # also when a restart cut who was retrying
            self._retry(vm.RETRY_DONE if self.dirty else "")

    def _draft_stored(self, stored: MenuDraftRecord, edit: int, taken_at: float) -> bool:
        """The database has what was typed up to `edit`. True: nothing was typed since."""
        self._draft_revision = stored.revision
        self._draft_held = stored.form is not None
        self._draft_sent = ()
        if edit == self._draft_edit:
            self._draft_settled()
            return True
        self._draft_first = taken_at
        return False

    async def _take_write(self) -> tuple[Any, Any, str, DraftWrite] | None:
        """What to store, all read at once. None: nothing, or not now. Call under the lock."""
        if not self.unstored:
            return None
        self._read_autosave()
        if not self._saves_alone():
            self.unstored = False
            self._note("")
            return None
        _tenant, tenant_id, email = await self._session()
        scope = self._scope_value()
        if self.conflict_latest:
            return None
        mine = str(tenant_id) == self._scope.get("tenant_id")
        if not mine or scope is None or not self.menu.menu_id:
            self._note(vm.NOTE_FAILED)  # no session, or of another business: nowhere to store it
            return None
        if not self.dirty and not self._draft_held and not self._draft_sent:
            self._draft_settled()
            return None
        write = DraftWrite(
            menu_id=self.menu.menu_id,
            snapshot=tuple(self._undo_last) if self.dirty else (),
            revision=self._draft_revision,
            base_version=self.seen_version,
            from_version_id=self.editing_version_id,
            ai=self._ai_source,
            sent=self._draft_sent,
        )
        return tenant_id, scope, email, write

    async def _store_draft(self, *, everything: bool = True) -> bool:
        """Store what is typed, trying three times. True when nothing is left to store; with
        `everything` off, also when something was typed meanwhile. Also True once the editor holds
        something else: whoever acts after the wait compares `_editor_mark` with the one before."""
        waits = iter(vm.RETRY_AFTER_S)
        give_up = time.time() + _GIVE_UP_S
        mark = 0
        while True:
            async with self:
                if not mark:
                    mark, pending = self._editor_mark, self.unstored
                if mark != self._editor_mark:
                    return True  # what was typed there was stored, or dropped, by who replaced it
                busy = self.unstored and (self._alive(self._write_until) or self.saving)
                taken = None if busy else await self._take_write()
                if busy and time.time() > give_up:
                    self._note(vm.NOTE_FAILED)
                    return False
                if not busy and taken is None:  # turned off meanwhile: typed, and not stored
                    return not self.unstored and (self._saves_alone() or not pending)
                if taken is not None:
                    until = self._write_until = (_PROCESS, time.time() + vm.SAVER_LIFE_S)
                    edit, taken_at = self._draft_edit, time.time()
            if taken is None:
                await asyncio.sleep(_POLL_S)
                continue
            tenant_id, scope, email, write = taken
            stored: MenuDraftRecord | None = None
            problem: Exception | None = None
            try:
                stored = await asyncio.to_thread(store_draft, tenant_id, scope, write, email=email)
            except Exception as exc:  # noqa: BLE001 — a write left marked would stop the saver
                problem = exc
                if not isinstance(exc, DraftConflict):
                    logger.error("whatsapp menu draft not saved: %s", type(exc).__name__)
            async with self:
                if self._write_until == until:
                    self._write_until = (0, 0.0)
                if mark != self._editor_mark:
                    return True  # the editor holds something else, which is not this draft's
                if stored is not None:
                    if self._draft_stored(stored, edit, taken_at):
                        return True
                elif isinstance(problem, DraftConflict):
                    self._beaten(problem)
                    return False
                elif isinstance(problem, MenuDraftNotSaved | SQLAlchemyError):
                    self._draft_sent = (*self._draft_sent, write.snapshot)
                    pause = next(waits, None)
                    if pause is None:
                        self._note(vm.NOTE_FAILED)
                        return False
                else:
                    self._note(vm.NOTE_FAILED)
                    return False
            if stored is None:
                await asyncio.sleep(pause)
            elif not everything:
                return True

    def _beaten(self, conflict: DraftConflict) -> None:
        from .whatsapp_menu_state import WhatsAppMenuState  # noqa: PLC0415 — cycle

        if self.dirty:
            self._meet_conflict(conflict)
            return
        self.unstored = False  # nothing of ours to choose: what is new is shown
        start_event(WhatsAppMenuState.check_draft())

    @rx.event(background=True)
    async def autosave(self) -> None:
        """The saver of this tab: waits for a pause, stores, and again while there is more."""
        async with self:
            if not self.unstored or self._alive(self._saver_until):
                return
            mine = self._saver = fresh_mark()
            self._saver_until = (_PROCESS, time.time() + vm.SAVER_LIFE_S)
        going = True
        while going:
            async with self:
                if self._saver != mine:
                    return
                if not self.unstored or self.conflict_latest:
                    self._saver_until = (0, 0.0)
                    return
                self._saver_until = (_PROCESS, time.time() + vm.SAVER_LIFE_S)
                wait = vm.save_wait(time.time(), self._draft_first, self._draft_last)
            if wait > 0:
                await asyncio.sleep(wait)
            else:
                going = await self._store_draft(everything=False)
        async with self:
            if self._saver == mine:
                self._saver_until = (0, 0.0)

    @rx.event(background=True)
    async def store_now(self) -> None:
        await self._store_draft()

    @rx.event(background=True)
    async def retry_draft(self) -> None:
        """«Reintentar»."""
        async with self:
            if self.save_note != vm.NOTE_FAILED:
                return
            self._note(vm.NOTE_SAVING)
            self._retry(vm.RETRY_GOING)
        await self._store_draft()
        async with self:
            if self.retry_step == vm.RETRY_GOING:  # not stored
                self._retry("")

    @rx.event(background=True)
    async def check_draft(self) -> None:
        """On coming back to the screen: what another tab or phone saved meanwhile is shown, or
        asked about when something typed here is not stored."""
        if self.unstored:
            await self._store_draft()
            return
        async with self:
            self._read_autosave()
            scope = self._scope_value()
            _tenant, tenant_id, _email = await self._session()
            idle = not (self.saving or self.publishing or self.opening or self.card_busy)
            if not (self._saves_alone() and idle and scope and tenant_id and self.menu.menu_id):
                return
            if self.conflict_latest:
                return
            menu_id, mark, edit = self.menu.menu_id, self._editor_mark, self._draft_edit
        try:
            detail = await asyncio.to_thread(menu_detail, tenant_id, scope, UUID(menu_id))
        except (SQLAlchemyError, MenuNotFound, ValidationError) as exc:
            logger.warning("whatsapp menu draft not compared: %s", type(exc).__name__)
            return
        async with self:
            busy = self.saving or self.publishing or self.opening
            if mark != self._editor_mark or edit != self._draft_edit or busy:
                return
            newest = newest_number(detail.versions)
            behind = detail.draft.revision - self._draft_revision if detail.draft else 0
            if behind < 0:
                return  # read before our own last save
            same = behind == 0
            if same and newest <= self.seen_version:
                return
            self._keep_place(lambda: self._show_detail(detail, load_form=True))
            self.banner, self.banner_tone = vm.NEWER_SHOWN, "info"

    def _keep_place(self, load: Callable[[], None]) -> None:
        """`load` another content of the same menu: same step, same view."""
        kept = (self.guided_step, self.guided_direction, self.flow_ready)
        on_map = self.map_shown
        load()
        self.guided_step, self.guided_direction, self.flow_ready = kept
        if on_map and not self.map_shown:
            self._show_map()

    # -- versions ---------------------------------------------------------------------------

    async def _draft_of_version(self, mark: int) -> int | None:
        """The draft that saving a version empties, once no write of it is on its way. With
        `saving` on, no other starts."""
        while True:
            async with self:
                if mark != self._editor_mark or self._draft_locked:
                    return None
                if not self._alive(self._write_until):
                    return self._draft_revision if self._draft_held or self.autosave_on else None
            await asyncio.sleep(_POLL_S)

    def _draft_in_version(self, revision: int | None, left: int | None) -> None:
        """A version took the draft at `revision`; `dirty` is already what is not in it.
        `left`: `MenuDetail.draft_left`."""
        if revision is not None:
            after = revision + 1 if self._draft_held else revision
            self._draft_revision = after if left is None else left
            self._draft_held = self._draft_aside = False
            self._draft_sent = ()
        self.conflict_over = ""
        if not self.dirty:
            self.unstored = False
            self._note("")
        elif self._saves_alone():
            self._draft_edited()  # also when the draft just emptied already held it


async def store_before_leaving(auth: Any) -> bool:
    """Store what this tab has typed and not stored, once, for a few seconds at most. `auth` is
    `AuthState` in its background event, before its session ends. False: it was not confirmed."""
    from .whatsapp_menu_state import WhatsAppMenuState  # noqa: PLC0415 — cycle

    give_up = time.time() + _LEAVING_S
    try:
        while time.time() < give_up:
            async with auth:
                menu = await auth.get_state(WhatsAppMenuState)
                busy = menu.unstored and (menu._alive(menu._write_until) or menu.saving)
                taken = None if busy else await menu._take_write()
                if not busy and taken is None:
                    return not menu.unstored
                if taken is not None:  # the saver of the tab waits, as for any other write
                    until = menu._write_until = (_PROCESS, time.time() + vm.SAVER_LIFE_S)
                    mark, edit, taken_at = menu._editor_mark, menu._draft_edit, time.time()
            if taken is None:
                await asyncio.sleep(_POLL_S)
                continue
            tenant_id, scope, email, write = taken
            stored: MenuDraftRecord | None = None
            problem: Exception | None = None
            try:
                saved = asyncio.to_thread(store_draft, tenant_id, scope, write, email=email)
                stored = await asyncio.wait_for(saved, max(0.0, give_up - time.time()))
            except Exception as exc:  # noqa: BLE001 — a write left marked would stop the saver
                problem = exc
                logger.error("whatsapp menu draft not saved on leaving: %s", type(exc).__name__)
            async with auth:
                menu = await auth.get_state(WhatsAppMenuState)
                if menu._write_until == until:
                    menu._write_until = (0, 0.0)
                if mark != menu._editor_mark:
                    return stored is not None
                if stored is not None:
                    return menu._draft_stored(stored, edit, taken_at)
                if isinstance(problem, DraftConflict):
                    menu._beaten(problem)
                    return not menu.unstored
                menu._draft_sent = (*menu._draft_sent, write.snapshot)
                menu._note(vm.NOTE_FAILED)
                return False
    except Exception as exc:  # noqa: BLE001 — nobody is kept inside by a draft
        logger.error("whatsapp menu not stored on leaving: %s", type(exc).__name__)
    return False


async def store_before_switch(auth: Any) -> str:
    """Before «Cambiar de negocio», which leaves this state behind: why to stay, or "" to go on.
    The same changes stop it once: after being told, the owner may leave them."""
    from .whatsapp_menu_state import WhatsAppMenuState  # noqa: PLC0415 — cycle

    if await store_before_leaving(auth):
        return ""
    try:
        async with auth:
            menu = await auth.get_state(WhatsAppMenuState)
            if not menu.unstored or menu._switch_told == menu._draft_edit:
                return ""
            menu._switch_told = menu._draft_edit
            return vm.FAILED_SWITCH.format(name=menu.menu.name)
    except Exception as exc:  # noqa: BLE001 — nobody is kept inside by a draft
        logger.error("whatsapp menu not read on leaving: %s", type(exc).__name__)
        return ""
