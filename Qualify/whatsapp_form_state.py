"""State of the owner's order-form editor (m-25379649): the drawer of the menu's
«Formulario de pedido» step.

- **Draft:** `_draft` is what the owner sees; `revision` the stored one it started from.
  Only «Guardar borrador», «Guardar y salir» and going on to try it write (`_store`). Someone
  else saved first → `DraftConflict`: the owner's edits stay and they choose.
- **Try it:** `polling` mounts a browser-side `rx.moment`; it unmounts when the state settles,
  `MAX_POLLS` pass or the owner leaves that view.
- **Publish:** only the `publish` event, only from its own view.

Every backend call goes through `_call`: the session's login, tenant and number, read when the
owner tapped. `Context.token` names one opening: an answer to another one (a second opening, a
business switch, a logout) is dropped (`_current`).

A tap that arrives late (a double tap) acts on a screen that already changed: every change of
shape carries the `shape` it was drawn with, and is refused when it is not the current one.
What is typed carries it too, with its position: the input can send it after its view is gone.

A deploy kills what runs but not this state: a `busy` older than `BUSY_STALE_S` is lost, and
`_reload` shows what is stored without touching the owner's edits.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from collections.abc import AsyncIterator, Callable, Mapping
from typing import Any, NamedTuple
from uuid import uuid4

import reflex as rx
from qualify_api.auth import NotAMember
from qualify_api.tenancy.acting import acting_login
from qualify_api.whatsapp.flow_errors import FlowProblem
from qualify_api.whatsapp.flows import SENDABLE_FLOW_STATUSES
from qualify_api.whatsapp.order_form import (
    DraftConflict,
    FormTestStatus,
    OrderForm,
    validate_draft,
)

from . import whatsapp_form_vm as vm
from .auth_state import AuthState
from .nav_url import close_flow_script, flow_param
from .tenant import tenant_uuid
from .whatsapp_form_provider import load_form, publish_form, save_form, tried_state, try_form
from .whatsapp_menu_propose_vm import FORM_EXISTS, PROPOSAL_UNSAVED, PROPOSAL_WAITS
from .whatsapp_menu_state import WhatsAppMenuState
from .whatsapp_state import WhatsAppState

logger = logging.getLogger(__name__)

TITLE_ID = "wa-form-title"

#: A publish is a chain of Meta calls of at most a few seconds each; older than this is lost.
BUSY_STALE_S = 180.0


class Context(NamedTuple):
    tenant: str
    connection: str
    email: str
    login: str
    token: str


def _settle() -> rx.event.EventSpec:
    """A new view: its title takes the focus and the drawer's body goes back to the top."""
    return rx.call_script(
        "requestAnimationFrame(() => requestAnimationFrame(() => {"
        " document.querySelector('.q-drawer .q-drawer-body')?.scrollTo(0, 0);"
        f" document.getElementById({json.dumps(TITLE_ID)})?.focus(); }}));"
    )


def _follow_row(prefix: str, index: int, by: int) -> rx.event.EventSpec:
    """The focus goes with the row that moved (its other arrow when it reached the end)."""
    ids = [f"{prefix}-{way}-{index + by}" for way in (("up", "down") if by < 0 else ("down", "up"))]
    return rx.call_script(
        "requestAnimationFrame(() => requestAnimationFrame(() => {"
        f" for (const id of {json.dumps(ids)}) {{ const b = document.getElementById(id);"
        " if (b && !b.disabled) { b.focus(); return; } } }));"
    )


class WhatsAppFormState(rx.State):
    is_open: bool = False
    loading: bool = False
    load_error: str = ""
    view: str = vm.VIEW_STEPS
    step: int = 0
    item: int = 0

    steps: list[vm.StepVM] = []
    revision: int = 0
    dirty: bool = False
    #: "" or the action running: save, test, publish.
    busy: str = ""
    notice: str = ""
    error: str = ""
    #: Read by screen readers after a row moved.
    announced: str = ""
    leaving: bool = False
    #: Asking whether to drop another number's form to open this one.
    switching: bool = False
    #: What is unsaved came from «Cuéntanos cómo vendes», and there is a form to lose.
    replaces: bool = False
    #: Asking whether to save it over that form.
    replacing: bool = False
    #: Grows with every step, question or option added, removed or moved.
    shape: int = 0

    problem: str = ""
    problem_lines: list[str] = []
    help_message: str = ""

    conflict: bool = False
    conflict_lines: list[str] = []

    test_link: str = ""
    test_state: str = "none"
    test_outdated: bool = False
    #: The last one tried was the live form.
    test_live: bool = False
    test_stalled: bool = False
    #: We know this version never got to the owner's phone.
    untested: bool = False

    same_as_published: bool = False
    #: Customers have a form that works: publishing another replaces it.
    has_previous: bool = False
    published: str = ""
    replaced: bool = False

    _draft: dict[str, Any] = {"screens": []}
    #: The owner asked to go on: from then on what is missing is marked as they edit.
    _checked: bool = False
    _theirs: dict[str, Any] = {}
    _theirs_revision: int = 0
    _owner: tuple[str, str] = ("", "")
    #: This opening of the editor; "" (also after `reset()`) is none.
    _token: str = ""
    _reached: bool = False
    #: A publish ended with the drawer closed: opening again shows how.
    _unseen: bool = False
    _polls: int = 0
    _busy_since: float = 0.0
    #: An action was lost: what is stored has to be read again.
    _lost: bool = False
    #: The last draft sent to be saved.
    _sent: dict[str, Any] = {}

    # --- what the screen reads --------------------------------------------------------

    @rx.var
    def number(self) -> str:
        """The connection whose form is being edited."""
        return self._owner[1]

    @rx.var
    def current_step(self) -> vm.StepVM:
        return self.steps[self.step] if 0 <= self.step < len(self.steps) else vm.StepVM()

    @rx.var
    def current_field(self) -> vm.FieldVM:
        fields = self.current_step.fields
        return fields[self.item] if 0 <= self.item < len(fields) else vm.FieldVM()

    @rx.var
    def palette(self) -> list[vm.PickVM]:
        return vm.palette_for(self._plain())

    @rx.var
    def review(self) -> list[str]:
        return vm.summary(self._plain())

    @rx.var
    def depth(self) -> int:
        return vm.DEPTH[self.view]

    @rx.var
    def title(self) -> str:
        return {
            vm.VIEW_STEP: f"{self.current_step.number} de tu formulario",
            vm.VIEW_PICK: vm.PICK_TITLE,
            vm.VIEW_FIELD: self.current_field.kind_name,
            vm.VIEW_TEST: vm.TEST_TITLE,
            vm.VIEW_PUBLISH: vm.PUBLISH_TITLE,
        }.get(self.view, vm.TITLE)

    @rx.var
    def polling(self) -> bool:
        return (
            self.is_open
            and self.view in (vm.VIEW_TEST, vm.VIEW_PUBLISH)
            and not self.published
            and self.test_state in vm.UNSETTLED
            and not self.test_stalled
        )

    # --- inside --------------------------------------------------------------------------

    def _plain(self) -> vm.Draft:
        return vm.readable(self._draft)  # plain dicts, never Reflex's proxies

    async def _session(self) -> Context:
        auth = await self.get_state(AuthState)
        shell = await self.get_state(WhatsAppState)
        return Context(
            auth.session_tenant_id,
            shell.selected_connection_id,
            auth.user_email,
            auth._auth_user_id,
            self._token,
        )

    def _current(self, context: Context) -> bool:
        """Is this still the opening, of the same number, that asked?"""
        return self._token == context.token != "" and self._owner == context[:2]

    async def _call(self, call: Callable[..., Any], context: Context, *args: Any, **kw: Any) -> Any:
        ids = (context.tenant, context.connection, context.login)
        tenant, connection, login = map(tenant_uuid, ids)
        if tenant is None or connection is None or login is None:
            raise PermissionError
        with acting_login(login):
            return await asyncio.to_thread(call, tenant, connection, *args, **kw)

    def _words(self, exc: Exception, otherwise: str) -> str:
        if isinstance(exc, NotAMember):
            return exc.message
        if isinstance(exc, PermissionError):
            return vm.NO_SESSION
        logger.error("whatsapp form action failed: %s", type(exc).__name__)
        return otherwise

    async def _start(self, action: str) -> Context | None:
        """Inside the lock: claims `busy` for the number the editor was opened on, or says
        why not (the caller scrolls to it)."""
        context = await self._session()
        refused = ""
        if self.busy:
            refused = vm.WAIT
        elif self.conflict:
            refused = vm.CHOOSE_FIRST
        elif not (context.tenant and context.login):
            refused = vm.NO_SESSION
        elif not self._current(context):
            refused = vm.OTHER_NUMBER
        if refused:
            self.notice = refused
            return None
        self._claim(action)
        self._show_problems([])
        return context

    def _claim(self, action: str) -> None:
        self.busy, self._busy_since = action, time.time()
        self.error = self.notice = ""

    def _forget_lost(self) -> None:
        """Inside the lock: an action too old to be running stops blocking the editor, and
        its answer, if it ever comes, is dropped."""
        if self.busy and time.time() - self._busy_since >= BUSY_STALE_S:
            self.busy, self._lost, self._token = "", True, uuid4().hex

    async def _reload(self, context: Context) -> AsyncIterator[Any]:
        """After a lost action (`busy` is claimed): what is really stored, with the owner's
        edits kept."""
        form = None
        try:
            form = await self._call(load_form, context)
        except Exception as exc:  # noqa: BLE001 — opening again retries
            logger.warning("whatsapp form reload failed: %s", type(exc).__name__)
        async with self:
            if not self._current(context):
                return
            self._end()
            self._unseen = not self.is_open
            if form is None:
                self.error = vm.INTERRUPTED
            else:
                self._lost = False
                self.has_previous = form.published_status in SENDABLE_FLOW_STATUSES
                ours = vm.readable(form.draft) in (self._plain(), self._sent)
                if form.revision != self.revision and not ours:
                    self._on_conflict(form)
                else:
                    if form.revision != self.revision:  # ours was saved: nothing left to lose
                        self.replaces = False
                    self.revision = form.revision
                    self.dirty = self._plain() != form.draft
                    self.same_as_published = form.same_as_published and not self.dirty
                    self.leaving = self.leaving and self.dirty
                    self.notice = vm.INTERRUPTED
        yield _settle()
        if form is not None and form.same_as_published:  # the lost one was a publish
            yield WhatsAppMenuState.reload

    @rx.event(background=True)
    async def recover(self, _date: str = "") -> AsyncIterator[Any]:
        """Ticks in the browser while something runs."""
        async with self:
            self._forget_lost()
            context = await self._session()
            if self.busy or not self._lost or not self._current(context):
                return  # another number on screen: read again when this one is opened
            self._claim("reload")
        async for event in self._reload(context):
            yield event

    def _show_problems(self, problems: list[FlowProblem]) -> None:
        self.problem, self.problem_lines = vm.problem_lines(problems)
        self.help_message = vm.help_message(problems)
        self.steps = vm.build_steps(self._plain(), problems)

    def _end(self) -> None:
        self.busy = self.notice = ""

    def _reshape(self, shape: int, view: str, draft: vm.Draft | None) -> bool:
        """`_edit` for what is added, removed or moved: only from the screen as it is now."""
        if shape != self.shape or view != self.view or not self._edit(draft):
            return False
        self.shape += 1
        return True

    def _typed(self, shape: int, draft: vm.Draft | None) -> None:
        """`_edit` for what is typed: whatever the view, while the positions are the same."""
        if shape == self.shape:
            self._edit(draft)

    def _edit(self, draft: vm.Draft | None) -> bool:
        """The one place the owner's edits land. `None`: the position does not exist."""
        if draft is None:
            return False
        self._draft = draft
        self.dirty = True
        self.same_as_published = False
        self.error = self.announced = self.published = ""
        self.notice = FORM_EXISTS if self.replaces else ""  # saving still replaces theirs
        self._show_problems(validate_draft(draft) if self._checked else [])
        return True

    def _adopt(self, draft: dict[str, Any], revision: int, *, same: bool = False) -> None:
        """Show a stored draft. One we had to complete to show it counts as a change."""
        self._draft = vm.readable(draft)
        self.revision = revision
        self.replaces = self.replacing = False
        self.dirty = self._draft != draft
        self.same_as_published = same and not self.dirty
        self.conflict, self.conflict_lines, self._theirs = False, [], {}
        self._checked = False
        self.published, self.replaced = "", False
        self._reached = self.untested = False
        self.shape += 1
        self.view, self.step, self.item = vm.VIEW_STEPS, 0, 0
        self._show_problems([])

    def _on_conflict(self, current: OrderForm) -> None:
        self._end()
        if not self.dirty:  # nothing of the owner's to lose
            self._adopt(current.draft, current.revision, same=current.same_as_published)
            self.notice = vm.CHANGED_ELSEWHERE
            return
        self._theirs, self._theirs_revision = vm.readable(current.draft), current.revision
        self.conflict, self.conflict_lines = True, vm.summary(self._theirs)

    def _clear(self) -> None:
        self._token = uuid4().hex
        self._adopt({"screens": []}, 0)
        self.loading = self.leaving = self.switching = self._unseen = self._lost = False
        self._sent = {}
        self.busy = self.load_error = self.notice = self.error = self.announced = ""
        self.test_link, self.test_state = "", "none"
        self.test_outdated = self.test_stalled = self.has_previous = self.test_live = False

    def _go(self, view: str) -> rx.event.EventSpec:
        self.view = view
        self.announced = ""
        return _settle()

    async def _store(self, context: Context) -> bool:
        """Write the draft; True when what is on screen is what is stored. Ends `busy` when
        it is not, and says why."""
        async with self:
            if not self._current(context):
                return False
            sent, revision = self._plain(), self.revision
            self._sent = sent
        form, conflict, error = None, None, ""
        try:
            form = await self._call(save_form, context, sent, revision=revision, email=context[2])
        except DraftConflict as exc:
            conflict = exc.current
        except Exception as exc:  # noqa: BLE001 — worded, never shown
            error = self._words(exc, vm.SAVE_FAILED)
        async with self:
            if not self._current(context):
                return False
            if conflict is not None:
                self._on_conflict(conflict)
                return False
            if form is None:
                self._end()
                self.error = error
                return False
            self.revision = form.revision
            self.replaces = False
            self.dirty = self._plain() != sent  # typed while it was being saved
            self.same_as_published = form.same_as_published and not self.dirty
            self._reached = self.untested = False
            if self.dirty:
                self.busy, self.notice = "", vm.SAVED_NOT_LAST
            else:
                self.leaving = False  # nothing left to ask about
            return not self.dirty

    # --- open and close ---------------------------------------------------------------

    @rx.event(background=True)
    async def open_editor(self) -> AsyncIterator[Any]:
        """The number's draft. What is not saved yet, or still running, on this same number
        is still here; on another number of the business, ask first."""
        async with self:
            self._forget_lost()
            context = await self._session()
            same = context[:2] == self._owner
            if context.tenant == self._owner[0] and not same and (self.dirty or self.busy):
                self.switching = True
                return
            menu = await self.get_state(WhatsAppMenuState)
            params = menu._flow_params()
            if params.get("flujo") != vm.FLOW_NAME:
                menu._form_from = dict(params)
            self.is_open = True
            lost = same and self._lost and not self.busy
            waiting = menu._has_form_proposal(context[:2])
            if lost:
                self._claim("reload")
            elif same and (self.dirty or self.busy or (self._unseen and not waiting)):
                self.leaving = self._unseen = False
                if waiting:  # what the owner typed here goes first
                    self.notice = PROPOSAL_WAITS
                return
            else:
                self._clear()
                self._owner = context[:2]
                context = context._replace(token=self._token)
                self.loading = True
        if lost:
            async for event in self._reload(context):
                yield event
            return
        form, error = None, ""
        try:
            form = await self._call(load_form, context)
        except Exception as exc:  # noqa: BLE001
            error = self._words(exc, vm.LOAD_FAILED)
        async with self:
            if not self._current(context):
                return
            self.loading = False
            if form is None:
                self.load_error = error
                return
            self._adopt(form.draft, form.revision, same=form.same_as_published)
            self.has_previous = form.published_status in SENDABLE_FLOW_STATUSES
            menu = await self.get_state(WhatsAppMenuState)
            proposed = menu._take_form_proposal(context[:2])
            if proposed and self._edit(vm.readable(proposed)):  # unsaved, as any edit
                self.replaces = form.revision > 0 or self.has_previous
                self.notice = FORM_EXISTS if self.replaces else PROPOSAL_UNSAVED
        yield _settle()

    @rx.event
    def set_switching(self, value: bool) -> None:
        self.switching = bool(value) and self.switching

    @rx.event
    async def drop_other(self) -> rx.event.EventSpec | None:
        """«Abrir este formulario»: the other number's unsaved changes are lost."""
        if self.busy or not self.switching:
            return None
        self.switching = False
        if (await self._session())[:2] != self._owner:  # else it is this number's own form
            self._clear()
        return WhatsAppFormState.open_editor

    async def _close(self) -> list[rx.event.EventSpec]:
        self.is_open = self.leaving = False
        # The menu's own address marker waits for the «atrás» below to land (`restore_flow`
        # turns it on again): written before, it would leave the form's address behind.
        (await self.get_state(WhatsAppMenuState)).flow_ready = False
        return [
            rx.call_script(close_flow_script(vm.FLOW_NAME)),
            WhatsAppMenuState.refresh_order_form(),  # saved here without publishing it too
        ]

    @rx.event
    async def set_open(self, value: bool) -> list[rx.event.EventSpec] | None:
        """The drawer's own ✕, Esc and backdrop. With another number on screen the changes
        just wait for theirs to come back (`open_editor`)."""
        if value or not self.is_open:
            return None
        if self.dirty and (await self._session())[:2] == self._owner:
            self.leaving = True
            return None
        return await self._close()

    @rx.event
    def set_leaving(self, value: bool) -> None:
        self.leaving = bool(value) and self.dirty

    @rx.event
    async def leave_without_saving(self) -> list[rx.event.EventSpec] | None:
        if self.busy:  # the save under way would store them anyway
            return None
        self._clear()
        return await self._close()

    @rx.event(background=True)
    async def leave_saving(self) -> AsyncIterator[Any]:
        async with self:
            self.leaving = False
            context = await self._start("save")
        if context is None or not await self._store(context):
            yield _settle()
            return
        async with self:
            if not self._current(context):
                return
            self._end()
            event = await self._close()
        yield event

    def follow_address(self, params: Mapping[str, object], number: str) -> bool:
        """«atrás» of the phone or browser: one view back, then out (asking first when
        there are unsaved changes, as `set_open`). `number`: the one of that address. True
        when that closed the editor."""
        self.switching = self.replacing = False
        if not self.is_open:
            return False
        wanted = flow_param(params, vm.FLOW_NAME, max(vm.DEPTH.values()))
        if not wanted:
            self.is_open = self.leaving = self.dirty and number == self._owner[1]
            return not self.is_open
        while vm.DEPTH[self.view] > wanted:
            self.view = vm.PARENT[self.view]
        return False

    # --- moving around ----------------------------------------------------------------

    @rx.event
    def back(self) -> rx.event.EventSpec | None:
        """«Atrás» and «Listo»."""
        return self._go(vm.PARENT[self.view]) if self.view in vm.PARENT else None

    @rx.event
    def open_step(self, step: int) -> rx.event.EventSpec | None:
        if type(step) is not int or not 0 <= step < len(self.steps):
            return None
        self.step = step
        return self._go(vm.VIEW_STEP)

    @rx.event
    def open_field(self, item: int) -> rx.event.EventSpec | None:
        if type(item) is not int or not 0 <= item < len(self.current_step.fields):
            return None
        self.item = item
        return self._go(vm.VIEW_FIELD)

    @rx.event
    def open_palette(self) -> rx.event.EventSpec | None:
        return self._go(vm.VIEW_PICK) if self.view == vm.VIEW_STEP else None

    # --- editing ------------------------------------------------------------------------

    @rx.event
    def add_step(self, shape: int) -> rx.event.EventSpec | None:
        if not self._reshape(shape, vm.VIEW_STEPS, vm.add_step(self._plain())):
            return None
        self.step = len(self.steps) - 1
        return self._go(vm.VIEW_STEP)

    @rx.event
    def remove_step(self, shape: int) -> rx.event.EventSpec | None:
        if not self._reshape(shape, vm.VIEW_STEP, vm.remove_step(self._plain(), self.step)):
            return None
        self.step = 0
        return self._go(vm.VIEW_STEPS)

    @rx.event
    def move_step(self, step: int, by: int, shape: int) -> rx.event.EventSpec | None:
        if not self._reshape(shape, vm.VIEW_STEPS, vm.move_step(self._plain(), step, by)):
            return None
        moved = self.steps[step + by]
        self.announced = f"«{moved.name}» ahora es el paso {step + by + 1} de {len(self.steps)}."
        return _follow_row("wa-form-step", step, by)

    @rx.event
    def set_title(self, value: str, step: int, shape: int) -> None:
        self._typed(shape, vm.set_title(self._plain(), step, value))

    @rx.event
    def add_question(self, kind: str, shape: int) -> rx.event.EventSpec | None:
        if not self._reshape(shape, vm.VIEW_PICK, vm.add_field(self._plain(), self.step, kind)):
            return None
        self.item = len(self.current_step.fields) - 1
        return self._go(vm.VIEW_FIELD)

    @rx.event
    def remove_field(self, shape: int) -> rx.event.EventSpec | None:
        draft = vm.remove_field(self._plain(), self.step, self.item)
        if not self._reshape(shape, vm.VIEW_FIELD, draft):
            return None
        self.item = 0
        return self._go(vm.VIEW_STEP)

    @rx.event
    def move_field(self, item: int, by: int, shape: int) -> rx.event.EventSpec | None:
        draft = vm.move_field(self._plain(), self.step, item, by)
        if not self._reshape(shape, vm.VIEW_STEP, draft):
            return None
        fields = self.steps[self.step].fields
        self.announced = (
            f"«{fields[item + by].name}» ahora es el dato {item + by + 1} de {len(fields)}."
        )
        return _follow_row("wa-form-field", item, by)

    @rx.event
    def set_label(self, value: str, step: int, item: int, shape: int) -> None:
        self._typed(shape, vm.set_label(self._plain(), step, item, value))

    @rx.event
    def set_required(self, value: bool, step: int, item: int, shape: int) -> None:
        self._typed(shape, vm.set_required(self._plain(), step, item, value))

    @rx.event
    def add_option(self, shape: int) -> None:
        self._reshape(shape, vm.VIEW_FIELD, vm.add_option(self._plain(), self.step, self.item))

    @rx.event
    def set_option(self, value: str, option: int, step: int, item: int, shape: int) -> None:
        self._typed(shape, vm.set_option(self._plain(), step, item, option, value))

    @rx.event
    def remove_option(self, option: int, shape: int) -> None:
        draft = vm.remove_option(self._plain(), self.step, self.item, option)
        self._reshape(shape, vm.VIEW_FIELD, draft)

    # --- save, and two tabs -----------------------------------------------------------

    @rx.event(background=True)
    async def save(self) -> AsyncIterator[Any]:
        async with self:
            if not self.dirty:
                return
            context = await self._start("save")
        if context is not None and await self._store(context):
            async with self:
                if self._current(context):
                    self.busy, self.notice = "", vm.SAVED
        yield _settle()  # what happened is said at the top

    @rx.event
    def keep_mine(self) -> rx.event.EventSpec | None:
        if not self.conflict:
            return None
        self.revision = self._theirs_revision
        self.conflict, self.conflict_lines, self._theirs = False, [], {}
        return WhatsAppFormState.save

    @rx.event
    def use_theirs(self) -> rx.event.EventSpec | None:
        if not self.conflict:
            return None
        self._adopt(self._theirs, self._theirs_revision)
        self.notice = ""
        return _settle()

    # --- try it ---------------------------------------------------------------------------

    @rx.event(background=True)
    async def go_test(self) -> AsyncIterator[Any]:
        """«Siguiente: probarlo»: everything filled in, saved, and what the last try said."""
        async with self:
            context = await self._start("save")
            problems, must_save = [], self.dirty
            if context is not None:
                self._checked = True
                problems = validate_draft(self._plain())
            if problems:
                self._end()
                self._show_problems(problems)
            elif context is not None and must_save and self.replaces:
                self._end()
                self.replacing = True  # nothing is saved until «Guardar y probar»
                return
        if context is None or problems or (must_save and not await self._store(context)):
            yield _settle()  # what is wrong is said at the top
            return
        async with self:
            if not self._current(context):
                return
            self._end()
            settle = self._go(vm.VIEW_TEST)
            self._polls, self.test_stalled = 0, False
        yield settle
        await self._read_test(context)

    @rx.event
    def set_replacing(self, value: bool) -> None:
        self.replacing = bool(value) and self.replacing

    @rx.event
    def replace_and_test(self) -> rx.event.EventSpec | None:
        """«Guardar y probar»."""
        if not self.replacing:
            return None
        self.replacing = self.replaces = False
        return WhatsAppFormState.go_test

    async def _read_test(self, context: Context) -> None:
        async with self:
            if not self._current(context):
                return
            link, revision = self.test_link, self.revision
        try:
            status: FormTestStatus = await self._call(tried_state, context)
        except Exception as exc:  # noqa: BLE001 — the next poll tries again
            logger.warning("whatsapp form test status failed: %s", type(exc).__name__)
            return
        async with self:
            # `busy`, or another link: a newer try started while this was read
            asked = (link, revision) == (self.test_link, self.revision)
            if not self._current(context) or self.busy or not asked:
                return
            self.test_state, self.test_outdated = status.state, status.outdated
            self.test_live = status.live
            # A live test is not a try of the form that gets published.
            sent = status.state == "sent" and not status.live
            self._reached = not status.outdated and (self._reached or sent)
            self.untested = not self._reached
            if status.state != "waiting" or status.outdated:
                self.test_link = ""
            if status.state == "waiting" and not self.test_link:
                self.test_state = "none"  # its link is not on this screen: ask for it again

    @rx.event(background=True)
    async def tick(self, _date: str = "") -> None:
        async with self:
            context = await self._session()
            if not self.polling or self.busy or not self._current(context):
                return
            self._polls += 1
            if self._polls > vm.MAX_POLLS:
                self.test_stalled = True
                return
        await self._read_test(context)

    @rx.event(background=True)
    async def check_again(self) -> None:
        async with self:
            self.test_stalled, self._polls = False, 0
            context = await self._session()
            if not self.polling or not self._current(context):
                return
        await self._read_test(context)

    async def _start_stored(self, action: str) -> Context | None:
        """`_start` for what uses the stored draft: not while the screen shows another."""
        context = await self._start(action)
        if context is not None and self.dirty:
            self.busy, self.notice = "", vm.SAVE_FIRST
            return None
        return context

    @rx.event(background=True)
    async def try_it(self, again: bool = False, live: bool = False) -> AsyncIterator[Any]:
        """«Probar en mi teléfono» / «Probar con mis precios de hoy» / «Mandarlo otra vez»."""
        async with self:
            if self.view != vm.VIEW_TEST:
                return
            action = "test_live" if live else "test"  # which button spins
            context, revision = await self._start_stored(action), self.revision
        if context is None:
            yield _settle()
            return
        result, conflict, error = None, None, ""
        try:
            result = await self._call(
                try_form,
                context,
                revision=revision,
                email=context[2],
                again=bool(again),
                live=bool(live),
            )
        except DraftConflict as exc:
            conflict = exc.current
        except Exception as exc:  # noqa: BLE001
            error = self._words(exc, vm.TEST_ERROR)
        async with self:
            if not self._current(context):
                return
            self._end()
            self.error = error
            if conflict is not None:
                self._on_conflict(conflict)
            elif result is None:
                return
            elif result.status == "problems":
                self._show_problems(list(result.problems))
            elif result.status == "pending":
                self.error = vm.TEST_PENDING
            else:
                self.test_link = result.link or ""
                self.test_state = "waiting" if result.status == "ready" else "sending"
                self.test_live = bool(live)
                self.test_outdated = self.test_stalled = False
                self._polls = 0

    # --- publish ------------------------------------------------------------------------

    @rx.event
    def go_publish(self) -> rx.event.EventSpec | None:
        if self.view != vm.VIEW_TEST or self.busy:
            return None
        self.error = self.notice = self.published = ""
        self.replaced = False
        self._show_problems([])
        return self._go(vm.VIEW_PUBLISH)

    @rx.event(background=True)
    async def publish(self) -> AsyncIterator[Any]:
        """«Publicar mi formulario»: the only event that publishes."""
        async with self:
            if self.view != vm.VIEW_PUBLISH or self.same_as_published:
                return
            context, revision = await self._start_stored("publish"), self.revision
        if context is None:
            yield _settle()
            return
        outcome, conflict, error = None, None, ""
        try:
            outcome = await self._call(publish_form, context, revision=revision, email=context[2])
        except DraftConflict as exc:
            conflict = exc.current
        except Exception as exc:  # noqa: BLE001
            error = self._words(exc, vm.PUBLISH_FAILED)
        async with self:
            if not self._current(context):
                return
            self._end()
            self.error = error
            self._unseen = not self.is_open
            if conflict is not None:
                self._on_conflict(conflict)
                return
            if outcome is None:
                return
            if outcome.result.status == "problems":
                self._show_problems(list(outcome.result.problems))
                return
            if outcome.result.status == "pending":
                self.error = vm.PUBLISH_PENDING
                return
            replaced, self.has_previous = self.has_previous, True
            if self.dirty or self.revision != revision:  # changed while it was published
                self.notice, self.same_as_published = vm.PUBLISHED_NOT_LAST, False
            else:
                self.published = vm.PUBLISHED_MESSAGE.get(outcome.menu_use, vm.PUBLISHED_ONLY)
                menu = await self.get_state(WhatsAppMenuState)
                if outcome.menu_use == "none" and (
                    menu.takes_order_form or any(line.is_loose_form for line in menu.step_lines)
                ):
                    self.published = vm.PUBLISHED_CONNECT
                self.replaced = replaced
                self.same_as_published = True
        # The menu can be published now, and any warning about the old form is over.
        yield WhatsAppMenuState.reload
