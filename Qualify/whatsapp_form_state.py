"""State of the owner's order-form editor (m-25379649): the drawer of the menu's
«Formulario de pedido» step.

- **Draft:** `_draft` is what the owner sees; `revision` the stored one it started from.
  Only «Guardar borrador», «Guardar y salir» and going on to try it write (`_store`). Someone
  else saved first → `DraftConflict`: the owner's edits stay and they choose.
- **Try it:** `polling` mounts a browser-side `rx.moment`; it unmounts when the state settles,
  `MAX_POLLS` pass or the owner leaves that view.
- **Publish:** only the `publish` event, only from its own view.

Every backend call goes through `_call`: the session's login, tenant and number, read when the
owner tapped. `_gen` drops an answer that lands after the editor was opened again.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from collections.abc import AsyncIterator, Callable, Mapping
from typing import Any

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
from .whatsapp_menu_state import WhatsAppMenuState
from .whatsapp_state import WhatsAppState

logger = logging.getLogger(__name__)

TITLE_ID = "wa-form-title"

#: (tenant, connection, email, login)
Context = tuple[str, str, str, str]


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

    problem: str = ""
    problem_lines: list[str] = []
    help_message: str = ""

    conflict: bool = False
    conflict_lines: list[str] = []

    test_link: str = ""
    test_state: str = "none"
    test_outdated: bool = False
    test_stalled: bool = False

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
    _gen: int = 0
    _polls: int = 0

    # --- what the screen reads --------------------------------------------------------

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
            vm.VIEW_STEP: self.current_step.number,
            vm.VIEW_PICK: vm.PICK_TITLE,
            vm.VIEW_FIELD: self.current_field.kind_name,
            vm.VIEW_TEST: vm.TEST_TITLE,
            vm.VIEW_PUBLISH: vm.PUBLISH_TITLE,
        }.get(self.view, vm.TITLE)

    @rx.var
    def polling(self) -> bool:
        return (
            self.is_open
            and self.view == vm.VIEW_TEST
            and self.test_state in vm.UNSETTLED
            and not self.test_stalled
        )

    # --- inside --------------------------------------------------------------------------

    def _plain(self) -> vm.Draft:
        return vm.readable(self._draft)  # plain dicts, never Reflex's proxies

    async def _session(self) -> Context:
        auth = await self.get_state(AuthState)
        shell = await self.get_state(WhatsAppState)
        return (
            auth.session_tenant_id,
            shell.selected_connection_id,
            auth.user_email,
            auth._auth_user_id,
        )

    async def _call(self, call: Callable[..., Any], context: Context, *args: Any, **kw: Any) -> Any:
        tenant, connection, login = (tenant_uuid(context[i]) for i in (0, 1, 3))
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
        """Inside the lock: claims `busy` for the number the editor was opened on."""
        context = await self._session()
        if self.busy or self.conflict or not self.is_open or context[:2] != self._owner:
            return None
        self.busy, self.error, self.notice = action, "", ""
        self._show_problems([])
        return context

    def _show_problems(self, problems: list[FlowProblem]) -> None:
        self.problem, self.problem_lines = vm.problem_lines(problems)
        self.help_message = vm.help_message(problems)
        self.steps = vm.build_steps(self._plain(), problems)

    def _edit(self, draft: vm.Draft | None) -> bool:
        """The one place the owner's edits land. `None`: the position does not exist."""
        if draft is None:
            return False
        self._draft = draft
        self.dirty = True
        self.same_as_published = False
        self.notice = self.error = self.announced = self.published = ""
        self._show_problems(validate_draft(draft) if self._checked else [])
        return True

    def _adopt(self, draft: dict[str, Any], revision: int, *, same: bool = False) -> None:
        """Show a stored draft. One we had to complete to show it counts as a change."""
        self._draft = vm.readable(draft)
        self.revision = revision
        self.dirty = self._draft != draft
        self.same_as_published = same and not self.dirty
        self.conflict, self.conflict_lines, self._theirs = False, [], {}
        self._checked = False
        self.view, self.step, self.item = vm.VIEW_STEPS, 0, 0
        self._show_problems([])

    def _on_conflict(self, current: OrderForm) -> None:
        self.busy = ""
        if not self.dirty:  # nothing of the owner's to lose
            self._adopt(current.draft, current.revision, same=current.same_as_published)
            self.notice = vm.CHANGED_ELSEWHERE
            return
        self._theirs, self._theirs_revision = vm.readable(current.draft), current.revision
        self.conflict, self.conflict_lines = True, vm.summary(self._theirs)

    def _clear(self) -> None:
        self._gen += 1
        self._adopt({"screens": []}, 0)
        self.loading, self.leaving, self.busy = False, False, ""
        self.load_error = self.notice = self.error = self.announced = self.published = ""
        self.test_link, self.test_state = "", "none"
        self.test_outdated = self.test_stalled = self.has_previous = self.replaced = False

    def _go(self, view: str) -> rx.event.EventSpec:
        self.view = view
        self.announced = ""
        return _settle()

    async def _store(self, context: Context) -> bool:
        """Write the draft; True when what is on screen is what is stored. Ends `busy` when
        it is not."""
        async with self:
            sent, revision, gen = self._plain(), self.revision, self._gen
        form, conflict, error = None, None, ""
        try:
            form = await self._call(save_form, context, sent, revision=revision, email=context[2])
        except DraftConflict as exc:
            conflict = exc.current
        except Exception as exc:  # noqa: BLE001 — worded, never shown
            error = self._words(exc, vm.SAVE_FAILED)
        async with self:
            if gen != self._gen:
                return False
            if conflict is not None:
                self._on_conflict(conflict)
                return False
            if form is None:
                self.busy, self.error = "", error
                return False
            self.revision = form.revision
            self.dirty = self._plain() != sent  # typed while it was being saved
            self.same_as_published = form.same_as_published and not self.dirty
            if self.dirty:
                self.busy = ""
            return not self.dirty

    # --- open and close ---------------------------------------------------------------

    @rx.event(background=True)
    async def open_editor(self) -> AsyncIterator[Any]:
        """The number's draft; edits not saved yet on this same number are still here."""
        async with self:
            context = await self._session()
            self.is_open = True
            if self.dirty and context[:2] == self._owner:
                self.busy, self.leaving = "", False
                return
            self._clear()
            self._owner, gen = context[:2], self._gen
            self.loading = True
        form, error = None, ""
        try:
            form = await self._call(load_form, context)
        except Exception as exc:  # noqa: BLE001
            error = self._words(exc, vm.LOAD_FAILED)
        async with self:
            if gen != self._gen:
                return
            self.loading = False
            if form is None:
                self.load_error = error
                return
            self._adopt(form.draft, form.revision, same=form.same_as_published)
            self.has_previous = form.published_status in SENDABLE_FLOW_STATUSES
        yield _settle()

    async def _close(self) -> rx.event.EventSpec:
        self.is_open = self.leaving = False
        (await self.get_state(WhatsAppMenuState))._form_left_at = time.time()
        return rx.call_script(close_flow_script(vm.FLOW_NAME))

    @rx.event
    async def set_open(self, value: bool) -> rx.event.EventSpec | None:
        """The drawer's own ✕, Esc and backdrop."""
        if value or not self.is_open:
            return None
        if self.dirty:
            self.leaving = True
            return None
        return await self._close()

    @rx.event
    def set_leaving(self, value: bool) -> None:
        self.leaving = bool(value) and self.dirty

    @rx.event
    async def leave_without_saving(self) -> rx.event.EventSpec:
        self._clear()
        return await self._close()

    @rx.event(background=True)
    async def leave_saving(self) -> AsyncIterator[Any]:
        async with self:
            self.leaving = False
            context = await self._start("save")
        if context is None:
            return
        if not await self._store(context):
            yield _settle()
            return
        async with self:
            self.busy = ""
            event = await self._close()
        yield event

    def follow_address(self, params: Mapping[str, object]) -> bool:
        """«atrás» of the phone or browser: one view back, then out (asking first when
        there are unsaved changes). True when the address left the editor."""
        if not self.is_open:
            return False
        wanted = flow_param(params, vm.FLOW_NAME, max(vm.DEPTH.values()))
        if not wanted:
            self.is_open = self.leaving = self.dirty
            return True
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
    def add_step(self) -> rx.event.EventSpec | None:
        if not self._edit(vm.add_step(self._plain())):
            return None
        self.step = len(self.steps) - 1
        return self._go(vm.VIEW_STEP)

    @rx.event
    def remove_step(self) -> rx.event.EventSpec | None:
        if not self._edit(vm.remove_step(self._plain(), self.step)):
            return None
        self.step = 0
        return self._go(vm.VIEW_STEPS)

    @rx.event
    def move_step(self, step: int, by: int) -> rx.event.EventSpec | None:
        if not self._edit(vm.move_step(self._plain(), step, by)):
            return None
        moved = self.steps[step + by]
        self.announced = f"«{moved.name}» ahora es el paso {step + by + 1} de {len(self.steps)}."
        return _follow_row("wa-form-step", step, by)

    @rx.event
    def set_title(self, value: str) -> None:
        self._edit(vm.set_title(self._plain(), self.step, value))

    @rx.event
    def add_question(self, kind: str) -> rx.event.EventSpec | None:
        if not self._edit(vm.add_field(self._plain(), self.step, kind)):
            return None
        self.item = len(self.current_step.fields) - 1
        return self._go(vm.VIEW_FIELD)

    @rx.event
    def remove_field(self) -> rx.event.EventSpec | None:
        if not self._edit(vm.remove_field(self._plain(), self.step, self.item)):
            return None
        self.item = 0
        return self._go(vm.VIEW_STEP)

    @rx.event
    def move_field(self, item: int, by: int) -> rx.event.EventSpec | None:
        if not self._edit(vm.move_field(self._plain(), self.step, item, by)):
            return None
        fields = self.steps[self.step].fields
        self.announced = (
            f"«{fields[item + by].name}» ahora es el dato {item + by + 1} de {len(fields)}."
        )
        return _follow_row("wa-form-field", item, by)

    @rx.event
    def set_label(self, value: str) -> None:
        self._edit(vm.set_label(self._plain(), self.step, self.item, value))

    @rx.event
    def set_required(self, value: bool) -> None:
        self._edit(vm.set_required(self._plain(), self.step, self.item, value))

    @rx.event
    def add_option(self) -> None:
        self._edit(vm.add_option(self._plain(), self.step, self.item))

    @rx.event
    def set_option(self, option: int, value: str) -> None:
        self._edit(vm.set_option(self._plain(), self.step, self.item, option, value))

    @rx.event
    def remove_option(self, option: int) -> None:
        self._edit(vm.remove_option(self._plain(), self.step, self.item, option))

    # --- save, and two tabs -----------------------------------------------------------

    @rx.event(background=True)
    async def save(self) -> AsyncIterator[Any]:
        async with self:
            context = await self._start("save") if self.dirty else None
        if context is None:
            return
        if await self._store(context):
            async with self:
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
        return _settle()

    # --- try it ---------------------------------------------------------------------------

    @rx.event(background=True)
    async def go_test(self) -> AsyncIterator[Any]:
        """«Siguiente: probarlo»: everything filled in, saved, and what the last try said."""
        async with self:
            context = await self._start("save")
            if context is None:
                return
            self._checked = True
            problems = validate_draft(self._plain())
            if problems:
                self.busy = ""
                self._show_problems(problems)
            must_save = self.dirty
        if problems or (must_save and not await self._store(context)):
            yield _settle()  # what is wrong is said at the top
            return
        async with self:
            self.busy = ""
            settle = self._go(vm.VIEW_TEST)
            self._polls, self.test_stalled = 0, False
        yield settle
        await self._read_test(context)

    async def _read_test(self, context: Context) -> None:
        async with self:
            gen, link = self._gen, self.test_link
        try:
            status: FormTestStatus = await self._call(tried_state, context)
        except Exception as exc:  # noqa: BLE001 — the next poll tries again
            logger.warning("whatsapp form test status failed: %s", type(exc).__name__)
            return
        async with self:
            # `busy`, or another link: a newer try started while this was read
            if gen != self._gen or self.busy or link != self.test_link:
                return
            self.test_state, self.test_outdated = status.state, status.outdated
            if status.state != "waiting" or status.outdated:
                self.test_link = ""
            if status.state == "waiting" and not self.test_link:
                self.test_state = "none"  # its link is not on this screen: ask for it again

    @rx.event(background=True)
    async def tick(self, _date: str = "") -> None:
        async with self:
            context = await self._session()
            if not self.polling or self.busy or context[:2] != self._owner:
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
            if not self.polling or context[:2] != self._owner:
                return
        await self._read_test(context)

    @rx.event(background=True)
    async def try_it(self, again: bool = False) -> None:
        """«Probar en mi teléfono» / «Mandarlo otra vez»."""
        async with self:
            context = await self._start("test") if self.view == vm.VIEW_TEST else None
            if context is None:
                return
            revision, gen = self.revision, self._gen
        result, conflict, error = None, None, ""
        try:
            result = await self._call(
                try_form, context, revision=revision, email=context[2], again=bool(again)
            )
        except DraftConflict as exc:
            conflict = exc.current
        except Exception as exc:  # noqa: BLE001
            error = self._words(exc, vm.TEST_ERROR)
        async with self:
            if gen != self._gen:
                return
            self.busy, self.error = "", error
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
                self.test_outdated = self.test_stalled = False
                self._polls = 0

    # --- publish ------------------------------------------------------------------------

    @rx.event
    def go_publish(self) -> rx.event.EventSpec | None:
        if self.view != vm.VIEW_TEST or self.busy:
            return None
        self.error = ""
        self._show_problems([])
        return self._go(vm.VIEW_PUBLISH)

    @rx.event(background=True)
    async def publish(self) -> AsyncIterator[Any]:
        """«Publicar mi formulario»: the only event that publishes."""
        async with self:
            ready = self.view == vm.VIEW_PUBLISH and not self.dirty and not self.same_as_published
            context = await self._start("publish") if ready else None
            if context is None:
                return
            revision, gen = self.revision, self._gen
        outcome, conflict, error = None, None, ""
        try:
            outcome = await self._call(publish_form, context, revision=revision, email=context[2])
        except DraftConflict as exc:
            conflict = exc.current
        except Exception as exc:  # noqa: BLE001
            error = self._words(exc, vm.PUBLISH_FAILED)
        async with self:
            if gen != self._gen:
                return
            self.busy, self.error = "", error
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
            self.published = vm.PUBLISHED_MESSAGE.get(outcome.menu_use, vm.PUBLISHED_ONLY)
            self.replaced, self.has_previous = self.has_previous, True
            self.same_as_published = True
        # The menu can be published now, and any warning about the old form is over.
        yield WhatsAppMenuState.reload
