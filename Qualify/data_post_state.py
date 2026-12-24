"""State of «Horario, menú y más» (m-25042561): the list, what the owner chooses to show and the
publication it makes.

The datum and the step live in the address (`/create/datos/<datum>?paso=2`). One click, one
publication: the key is kept while nothing chosen changes, so a retry finds what was made.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import time
from collections.abc import AsyncIterator
from urllib.parse import urlsplit
from uuid import UUID, uuid4

import reflex as rx
from qualify_api.business_info.stale import StalePieces
from qualify_api.creative.brand_style_switch import brand_style_enabled
from qualify_api.creative.data_templates import MAX_PAGES, Unavailable

from . import business_info_vm as bvm
from . import data_post_vm as vm
from .auth_state import AuthState
from .brand_style_choice_vm import screen_href
from .create_style_gate import READY_MANY, READY_ONE, WHAT_FOLLOWS
from .data_post_provider import brand_of, create, load, load_stale
from .nav_url import back_url_script
from .tenant import tenant_uuid
from .ui.route_history import history_ack_value, route_history_ready, visit_document
from .ui.steps import settle_step

logger = logging.getLogger(__name__)

#: Refusals that say the screen shows what is no longer so: it is read again.
_STALE_SCREEN = (
    "no_style",
    "no_hours",
    "no_address",
    "no_payments",
    "no_contact",
    "no_products",
    "contact_gone",
    "menu_too_long",  # the count on screen must be today's
)
#: Those, and the one the owner settles by choosing again, are answered in step 1.
_STEP_ONE = ("contact_gone", "no_products", "menu_too_long")


class DataPostState(rx.State):
    #: False until the switch was checked: nothing of the screen is drawn before.
    allowed: bool = False
    datum: str = ""  # "" = the list
    step: int = 1
    history_ack: str = ""
    #: the page load on screen: a new one reads again
    _document: str = ""
    loaded: bool = False
    load_error: str = ""
    fmt: str = vm.FEED
    categories: list[str] = []
    whatsapp: str = ""
    instagram: str = ""
    website: bool = False
    creating: bool = False
    slow: bool = False
    stories: list[str] = []
    error_code: str = ""
    _error_name: str = ""
    _snap: vm.Snapshot | None = None
    #: what the choices were last made over, and for which datum of which business
    _chosen_over: vm.Snapshot | None = None
    _chosen_for: str = ""
    _stale: StalePieces = StalePieces()
    _key: str = ""
    _key_of: str = ""
    #: a new value on every visit, never repeated (a reset leaves ""): what ends later than
    #: its visit is dropped
    _visit: str = ""
    #: what the owner answered about (a mark by default is no answer): the data of «Contacto»
    #: and the menu's "categories"; `pending`: what was taken away, to be answered again
    _answered: list[str] = []
    pending: list[str] = []
    #: step 2 has just appeared under the finger: «Crear» does not take presses yet
    arming: bool = False
    #: publications being drawn now, «tenant/datum» → when it was asked: a reload or a later
    #: visit of that screen shows «Creando…» again and takes no second press
    _making: dict[str, float] = {}
    #: the page is up (a reload does not take it down, leaving does)
    _mounted: bool = False

    # -- what is shown -------------------------------------------------------------------

    @rx.var
    def session_lost(self) -> bool:
        return self.load_error == vm.NO_SESSION

    @rx.var
    def styled(self) -> bool:
        return bool(self._snap and self._snap.styled)

    @rx.var
    def style_text(self) -> str:
        """The options that are ready, in Crear's words ("" = none yet)."""
        count = self._snap.options if self._snap else 0
        if not count:
            return ""
        ready = READY_ONE if count == 1 else READY_MANY.format(count)
        return f"{ready} {WHAT_FOLLOWS}"

    @rx.var
    def rows(self) -> list[vm.Row]:
        if self._snap is None or not self._snap.styled:
            return []
        return vm.rows(self._snap, self._stale)

    @rx.var
    def title(self) -> str:
        if self.datum == vm.MENU:
            return (
                vm.ROW_TITLES[vm.MENU]
                if self._snap and self._snap.food
                else (vm.PRODUCTS_ROW_TITLE)
            )
        return vm.SCREEN_TITLES.get(self.datum, vm.TITLE)

    @rx.var
    def missing(self) -> str:
        """The reason's code when this datum is not there."""
        if self._snap is None or not self.datum:
            return ""
        return vm.missing_code(self.datum, self._snap)

    @rx.var
    def missing_text(self) -> str:
        if not self.missing:
            return ""
        if self.missing == "no_products" and self._snap and self._snap.has_products:
            return vm.NO_PRODUCTS_AVAILABLE
        return vm.error_text(self.missing)

    @rx.var
    def missing_actions(self) -> list[vm.Action]:
        if not self.missing:
            return []
        if self.missing == "no_products" and self._snap and self._snap.has_products:
            return [vm.Action(vm.GO_TO_GALLERY, href=vm.catalog_href())]
        return vm.error_actions(self.missing, self.datum)

    @rx.var
    def printed(self) -> list[str]:
        return vm.printed_lines(self.datum, self._snap) if self._snap else []

    @rx.var
    def edit_label(self) -> str:
        return vm.CHANGE_LABELS.get(self.datum, "")

    @rx.var
    def edit_href(self) -> str:
        view = vm.EDITORS.get(self.datum)
        return vm.editor_href(view, self.datum) if view else ""

    @rx.var
    def phones(self) -> list[tuple[str, str]]:
        return list(self._snap.phones) if self._snap else []

    @rx.var
    def accounts(self) -> list[tuple[str, str]]:
        return [(key, f"@{user}") for key, user in self._snap.accounts] if self._snap else []

    @rx.var
    def web_changed(self) -> bool:
        """The page the owner had marked is another one now."""
        return "website" in self.pending and bool(self._snap and self._snap.website)

    @rx.var
    def web_address(self) -> str:
        return self._snap.website if self._snap else ""

    @rx.var
    def category_rows(self) -> list[tuple[str, str, bool]]:
        """(name, «8 productos», marked)."""
        if self._snap is None:
            return []
        return [
            (
                name,
                vm.products_count(sum(p.category == name for p in self._snap.products)),
                name in self.categories,
            )
            for name in vm.categories_of(self._snap.products)
        ]

    def _choice(self) -> vm.Choice:
        return vm.Choice(tuple(self.categories), self.whatsapp, self.instagram, self.website)

    @rx.var
    def two_steps(self) -> bool:
        if self.datum == vm.CONTACT:
            return True
        return self.datum == vm.MENU and bool(
            self._snap and len(vm.categories_of(self._snap.products)) > 1
        )

    @rx.var
    def reason(self) -> str:
        """Why the step cannot go on."""
        if self._snap is None:
            return ""
        if self.datum == vm.CONTACT:
            return vm.contact_reason(self._choice(), self._snap, self.pending)
        if self.datum == vm.MENU:
            return vm.menu_reason(self._choice(), self._snap)
        return ""

    @rx.var
    def one_category_too_long(self) -> bool:
        return self.datum == vm.MENU and not self.two_steps and self.reason == vm.TOO_MANY

    @rx.var
    def total_text(self) -> str:
        if self._snap is None:
            return ""
        return vm.products_count(len(vm.chosen_products(self._choice(), self._snap)))

    @rx.var
    def unpriced(self) -> str:
        if self._snap is None or self.datum != vm.MENU:
            return ""
        return vm.unpriced_notice(vm.chosen_products(self._choice(), self._snap))

    @rx.var
    def several_pages(self) -> bool:
        if self._snap is None or self.datum != vm.MENU:
            return False
        products = vm.chosen_products(self._choice(), self._snap)
        return vm.pages_of(products, self._snap.home_currency) > 1

    @rx.var
    def summary(self) -> list[str]:
        """Step 2: what was marked."""
        if self._snap is None:
            return []
        if self.datum == vm.CONTACT:
            return vm.chosen_contacts(self._choice(), self._snap)
        if self.datum == vm.MENU:
            names = ", ".join(self.categories)
            return [f"{self.total_text}: {names}"]
        return []

    @rx.var
    def create_label(self) -> str:
        if self.fmt == vm.FEED:
            return vm.CREATE
        return vm.CREATE_STORIES if self.several_pages else vm.CREATE_STORY

    @rx.var
    def primary_label(self) -> str:
        """The two steps' button: «Creando…» on either while it draws."""
        if self.creating:
            return vm.CREATING
        return vm.NEXT if self.step == 1 else self.create_label

    @rx.var
    def error_text(self) -> str:
        if not self.error_code:
            return ""
        if self._one_marked_too_long():
            return vm.TOO_MANY_IN_ONE
        return vm.error_text(self.error_code, self._error_name, one_category=not self.two_steps)

    def _one_marked_too_long(self) -> bool:
        return self.error_code == "menu_too_long" and self.two_steps and len(self.categories) == 1

    @rx.var
    def gallery_needed(self) -> bool:
        """The reason under «Siguiente» is settled in Galería, and no message offers it."""
        return self.reason == vm.TOO_MANY_IN_ONE and not self.error_code

    @rx.var
    def error_actions(self) -> list[vm.Action]:
        if not self.error_code:
            return []
        if self._one_marked_too_long():
            return [vm.Action(vm.GO_TO_GALLERY, href=vm.catalog_href())]
        actions = vm.error_actions(self.error_code, self.datum, one_category=not self.two_steps)
        if self.two_steps and self.step == 1:  # there already
            return [a for a in actions if a.event != "choose"]
        return actions

    @rx.var
    def stories_title(self) -> str:
        return vm.STORIES_TITLE.format(len(self.stories))

    @rx.var
    def other_stories(self) -> list[tuple[str, str]]:
        """(address, label) of the second story on."""
        return [
            (f"/drafts/{draft_id}", vm.STORY.format(n))
            for n, draft_id in enumerate(self.stories[1:], start=2)
        ]

    @rx.var
    def first_story(self) -> str:
        return f"/drafts/{self.stories[0]}" if self.stories else ""

    # -- reading ---------------------------------------------------------------------------

    async def _held_tenant(self) -> UUID | None:
        """The session's business, with the state already held."""
        auth = await self.get_state(AuthState)
        session_tenant_id = auth.session_tenant_id
        return tenant_uuid(session_tenant_id) if session_tenant_id else None

    def _making_since(self, tenant_id: UUID | None) -> float | None:
        since = self._making.get(f"{tenant_id}/{self.datum}")
        fresh = since is not None and time.time() - since < vm.MAKING_MAX_SECONDS
        return since if fresh else None

    async def _tenant(self) -> UUID | None:
        async with self:
            return await self._held_tenant()

    async def _business(self, tenant_id: UUID) -> tuple[UUID, UUID | None] | None:
        """(tenant, brand) as they are now; None when the brand could not be read."""
        try:
            return tenant_id, await asyncio.to_thread(brand_of, tenant_id)
        except Exception as exc:  # noqa: BLE001 — every caller ends in something shown
            logger.warning("brand not read: %s", type(exc).__name__)
            return None

    async def _read(self, tenant_id: UUID, visit: str) -> list[str] | None:
        """What was taken from the owner's marks, or None when nothing was applied: the read
        failed (the screen offers «Reintentar»), or the visit or the session is another."""
        who = await self._business(tenant_id)
        snap: vm.Snapshot | None = None
        if who is not None:
            try:
                snap = await asyncio.to_thread(load, tenant_id)
            except Exception as exc:  # noqa: BLE001 — a failed read is never an empty business
                logger.error("data publications load failed: %s", type(exc).__name__)
            if await self._business(tenant_id) != who:  # not read, or another brand
                snap = None
        async with self:
            if visit != self._visit or await self._held_tenant() != tenant_id:
                return None
            if snap is None:
                self.load_error, self.loaded, self._snap = vm.LOAD_FAILED, False, None
                return None
            self._snap, self.loaded, self.load_error = snap, True, ""
            return self._choose(str(tenant_id), snap) if snap.styled else []

    def _choose(self, tenant: str, snap: vm.Snapshot) -> list[str]:
        """The marks on screen over what was just read."""
        of = f"{tenant}/{self.datum}"
        before = self._chosen_over if self._chosen_for == of else None
        if before is None:
            self.fmt, self._answered, self.pending = vm.FEED, [], []
        had = self._choice()
        choice = vm.reconcile(had, before, snap, self._answered)
        self.categories = list(choice.categories)
        self.whatsapp, self.instagram = choice.whatsapp, choice.instagram
        self.website = choice.website
        self._chosen_over, self._chosen_for = snap, of
        taken = vm.taken_away(had, choice, self._answered) if before is not None else []
        self.pending = sorted({*self.pending, *taken})
        return taken

    async def _read_stale(self, tenant_id: UUID, visit: str) -> None:
        who = await self._business(tenant_id)
        if who is None:
            return
        try:
            stale = await asyncio.to_thread(load_stale, tenant_id)
        except Exception as exc:  # noqa: BLE001 — the list works without the notice
            logger.warning("outdated pieces not read: %s", type(exc).__name__)
            return
        now = await self._business(tenant_id)
        async with self:
            if visit == self._visit and await self._held_tenant() == tenant_id and now == who:
                self._stale = stale

    @rx.event(background=True)
    async def enter_history(self, lease: dict) -> AsyncIterator[rx.event.EventSpec]:
        """The page mounted, or «atrás»/«adelante»: show what the address says."""
        href = lease.get("href", "") if isinstance(lease, dict) else ""
        path = urlsplit(href).path.rstrip("/")
        params = bvm.params_of(href)
        datum = path.removeprefix(vm.ROUTE).lstrip("/")
        tenant_id = await self._tenant()
        if tenant_id is None:
            async with self:
                self.allowed, self.load_error = True, vm.NO_SESSION
            return
        if not brand_style_enabled(tenant_id):
            async with self:
                self.allowed = False
            yield rx.redirect(vm.CREATE_ROUTE, replace=True)
            return
        if datum and datum not in vm.DATA:
            yield rx.redirect(vm.ROUTE, replace=True)
            return
        asked = 2 if params.get("paso") == "2" else 1
        async with self:
            self.history_ack = history_ack_value(lease)
            document = visit_document(lease)
            same = self.loaded and self.datum == datum and document == self._document
            self._document = document
            self.allowed, self.datum, self._mounted = True, datum, True
            if not datum:  # from the list every datum starts with its own marks
                self._chosen_for = ""
            if same:  # a step of this screen
                self.step = self._reachable(asked)
                back = asked == 2 and self.step == 1
            else:
                self._visit, self.step = uuid4().hex, 1
                self.loaded = self.arming = False
                since = self._making_since(tenant_id)
                self.creating = since is not None
                self.slow = since is not None and time.time() - since >= vm.SLOW_AFTER_SECONDS
                self.stories, self.error_code, self._snap = [], "", None
                self._stale = StalePieces()
            visit = self._visit
        if same:
            yield route_history_ready(path, lease)
            if back:
                yield rx.call_script(back_url_script(path))
            yield settle_step("page")
            return
        taken = await self._read(tenant_id, visit)
        if taken is None:
            yield route_history_ready(path, lease)
            return
        async with self:
            self.step = 1 if taken else self._reachable(asked)
            if self.creating and self.two_steps:  # «Creando…» lives there
                self.step = 2
            back = asked == 2 and self.step == 1
            missing = self._snap is not None and self._snap.styled and bool(self.missing)
        if params.get(vm.MISSING_PARAM) and datum in vm.EDITORS:
            # the list asked to add it: this screen stays behind, so saving lands here
            yield rx.call_script(
                f"window.history.replaceState(window.history.state, '', {json.dumps(path)});"
            )
            if missing:
                yield rx.redirect(vm.editor_href(vm.EDITORS[datum], datum))
                return
        yield route_history_ready(path, lease)
        if back:
            yield rx.call_script(back_url_script(path))
        if not datum and self.styled:
            await self._read_stale(tenant_id, visit)

    def _reachable(self, step: int) -> int:
        """Step 2 only with everything in step 1 answered by the owner."""
        open_ = step == 2 and self.two_steps and not self.reason and self._all_answered()
        return 2 if open_ else 1

    def _on_screen(self) -> list[str]:
        """What step 1 asks about."""
        snap = self._snap
        if snap is None:
            return []
        if self.datum == vm.MENU:
            return ["categories"]
        if self.datum != vm.CONTACT:
            return []
        there = zip(vm.CONTACT_KINDS, (snap.phones, snap.accounts, snap.website), strict=True)
        return [kind for kind, candidates in there if candidates]

    def _all_answered(self) -> bool:
        return all(k in self._answered and k not in self.pending for k in self._on_screen())

    @rx.event(background=True)
    async def retry_load(self) -> AsyncIterator[rx.event.EventSpec]:
        """«Reintentar»: the current datum from its first step."""
        tenant_id = await self._tenant()
        if tenant_id is None or not brand_style_enabled(tenant_id):
            return
        async with self:
            self.step, visit, datum, self.error_code = 1, self._visit, self.datum, ""
        yield rx.call_script(back_url_script(vm.screen_path(datum)))
        if await self._read(tenant_id, visit) is not None and not datum:
            await self._read_stale(tenant_id, visit)

    @rx.event
    def leave_page(self) -> None:
        self._visit, self._mounted = uuid4().hex, False
        self.loaded = self.creating = self.slow = self.arming = False
        self._snap = None
        self.stories, self.error_code = [], ""

    # -- choosing --------------------------------------------------------------------------

    @rx.event
    def set_format(self, fmt: str) -> None:
        if fmt in (vm.FEED, vm.STORY_FORMAT) and not self.creating:
            self.fmt, self.error_code = fmt, ""

    @rx.event
    def toggle_category(self, name: str) -> None:
        chosen = set(self.categories) ^ {name}
        order = vm.categories_of(self._snap.products) if self._snap else []
        self.categories = [c for c in order if c in chosen]
        self.error_code = ""
        self._answer("categories")

    @rx.event
    def mark_all(self) -> None:
        self.categories = vm.categories_of(self._snap.products) if self._snap else []
        self.error_code = ""
        self._answer("categories")

    @rx.event
    def clear_all(self) -> None:
        self.categories, self.error_code = [], ""
        self._answer("categories")

    @rx.event
    def pick_whatsapp(self, value: str) -> None:
        self.whatsapp, self.error_code = value, ""
        self._answer("whatsapp")

    @rx.event
    def toggle_whatsapp(self, value: str) -> None:
        self.whatsapp, self.error_code = vm.NONE if self.whatsapp == value else value, ""
        self._answer("whatsapp")

    @rx.event
    def pick_instagram(self, value: str) -> None:
        self.instagram, self.error_code = value, ""
        self._answer("instagram")

    @rx.event
    def toggle_instagram(self, value: str) -> None:
        self.instagram, self.error_code = vm.NONE if self.instagram == value else value, ""
        self._answer("instagram")

    @rx.event
    def toggle_website(self) -> None:
        self.website, self.error_code = not self.website, ""
        self._answer("website")

    def _answer(self, *kinds: str) -> None:
        self._answered = sorted({*self._answered, *kinds})
        self.pending = [kind for kind in self.pending if kind not in kinds]

    def _accept_shown(self) -> None:
        """Going on with what is on screen answers for all of it."""
        self._answer(*self._on_screen())

    # -- steps -----------------------------------------------------------------------------

    @rx.event
    def next_step(self) -> list[rx.event.EventSpec] | None:
        if not self.two_steps or self.reason:
            return None
        forward = self._to_second_step()
        self.arming = True
        # counted from when the phone has painted step 2, whatever the connection
        wait = f"new Promise(done => setTimeout(() => done(1), {vm.ARM_MILLISECONDS}))"
        return [*forward, rx.call_script(wait, callback=DataPostState.arm_create)]

    @rx.event
    def arm_create(self, _done: int = 1) -> None:
        self.arming = False

    def _to_second_step(self) -> list[rx.event.EventSpec]:
        self._accept_shown()
        self.step = 2
        url = f"{vm.screen_path(self.datum)}?paso=2"
        return [rx.call_script(bvm.push_script(url)), settle_step("page")]

    @rx.event
    def back_step(self) -> list[rx.event.EventSpec]:
        return self._to_first_step()

    def _to_first_step(self) -> list[rx.event.EventSpec]:
        self.step = 1
        url = vm.screen_path(self.datum)
        return [rx.call_script(back_url_script(url)), settle_step("page")]

    # -- creating --------------------------------------------------------------------------

    def _request_key(self, tenant_id: UUID) -> UUID:
        """The same while nothing chosen or printed changes; a new one otherwise."""
        of = hashlib.sha256(
            repr((str(tenant_id), self.datum, self.fmt, self._choice(), self._snap)).encode()
        ).hexdigest()
        if not self._key or of != self._key_of:
            self._key, self._key_of = str(uuid4()), of
        return UUID(self._key)

    @rx.event(background=True)
    async def submit(self) -> AsyncIterator[rx.event.EventSpec]:
        tenant_id = await self._tenant()
        if tenant_id is None:
            return
        if not brand_style_enabled(tenant_id):
            yield rx.redirect(vm.CREATE_ROUTE, replace=True)
            return
        async with self:
            snap = self._snap
            # what is on screen must be this business's
            if (
                self.creating
                or self._making_since(tenant_id) is not None
                or self.arming
                or snap is None
                or not snap.styled
                or self._chosen_for != f"{tenant_id}/{self.datum}"
                or self.missing
                or self.reason
                or (self.two_steps and self.step != 2)
            ):
                return
            self.creating, self.slow, self.error_code = True, False, ""
            self._accept_shown()
            datum, fmt, of = self.datum, self.fmt, f"{tenant_id}/{self.datum}"
            self._making = {**self._making, of: time.time()}
            key = self._request_key(tenant_id)
            categories = list(self.categories) if datum == vm.MENU else []
            contact = vm.contact_choice(self._choice(), snap) if datum == vm.CONTACT else None
        who = await self._business(tenant_id)
        if who is None:  # nothing asked for yet
            async with self:
                self._making = {k: v for k, v in self._making.items() if k != of}
                if self._mounted and self.datum == datum:
                    self.creating = False
                    if await self._held_tenant() == tenant_id:
                        self.error_code, self._error_name = vm.NOT_DRAWN, ""
            return
        task = asyncio.ensure_future(
            asyncio.to_thread(create, tenant_id, vm.TEMPLATES[datum], fmt, key, categories, contact)
        )
        done, _ = await asyncio.wait({task}, timeout=vm.SLOW_AFTER_SECONDS)
        if not done:
            now = await self._business(tenant_id)
            async with self:
                shown = self._mounted and self.datum == datum
                if shown and await self._held_tenant() == tenant_id and now == who:
                    self.slow = True
        try:
            result = await task
        except Exception as exc:  # noqa: BLE001 — what is not the owner's to fix
            logger.error("data publication failed: %s", type(exc).__name__)
            result = Unavailable(vm.NOT_DRAWN)
        made = not isinstance(result, Unavailable)
        now = await self._business(tenant_id)
        ids: list[str] = []
        async with self:
            tenant = await self._held_tenant()
            same_tenant = tenant == tenant_id
            self._making = {k: v for k, v in self._making.items() if k != of}
            if made and same_tenant and now == who:
                self._key = ""  # made: the next click is another publication
            if not (self._mounted and self.datum == datum):
                return  # the owner left: it waits in «Por aprobar»
            self.creating = self.slow = self._making_since(tenant) is not None
            visit = self._visit  # the one on screen now: a reload is another
            if not same_tenant or (now is not None and now != who):
                return  # another business by now: nothing of this is its own
            if now is None:  # «Reintentar» asks with the same key: it finds what was made
                self.error_code, self._error_name = vm.NOT_DRAWN, ""
                return
            if made:
                ids = [str(result.draft_id), *(str(i) for i in result.more)]
                if len(ids) > 1:
                    self.stories = ids[:MAX_PAGES]
        if not made:
            async for event in self._refused(tenant_id, visit, result):
                yield event
        elif len(ids) == 1:
            yield rx.redirect(f"/drafts/{ids[0]}")
            yield rx.toast.success(vm.READY)

    async def _refused(
        self, tenant_id: UUID, visit: str, result: Unavailable
    ) -> AsyncIterator[rx.event.EventSpec]:
        if result.code in _STALE_SCREEN:
            read = await self._read(tenant_id, visit)
            if read is None or result.code == "no_style":  # the block takes the screen's place
                return
        async with self:
            if visit != self._visit or await self._held_tenant() != tenant_id:
                return
            self.error_code, self._error_name = result.code, result.name
            back = result.code in _STEP_ONE and self.two_steps
            events = self._to_first_step() if back else []
            if result.code == "menu_too_long" and not back:  # its message is up there
                events = [settle_step("page")]
        for event in events:
            yield event

    @rx.event
    def error_event(self, name: str) -> list[rx.event.EventSpec] | rx.event.EventSpec | None:
        """The button under an error that is not a link."""
        if name == "retry":
            if self.two_steps and self.step == 1:  # «Crear» lives in step 2
                if self.reason:
                    return None
                return [*self._to_second_step(), DataPostState.submit]
            return DataPostState.submit
        if name == "choose":
            return self._to_first_step()
        return None

    @rx.event
    def choose_style(self) -> rx.event.EventSpec:
        return rx.redirect(screen_href(vm.ROUTE))
