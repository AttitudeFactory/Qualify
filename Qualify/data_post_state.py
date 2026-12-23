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
    #: the data of «Contacto» the owner answered about, and those to be answered again
    _answered: list[str] = []
    pending: list[str] = []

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
    def error_text(self) -> str:
        if not self.error_code:
            return ""
        return vm.error_text(self.error_code, self._error_name, one_category=not self.two_steps)

    @rx.var
    def error_actions(self) -> list[vm.Action]:
        if not self.error_code:
            return []
        return vm.error_actions(self.error_code, self.datum, one_category=not self.two_steps)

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

    async def _tenant(self) -> UUID | None:
        async with self:
            return await self._held_tenant()

    async def _brand(self, tenant_id: UUID) -> UUID | None:
        try:
            return await asyncio.to_thread(brand_of, tenant_id)
        except Exception as exc:  # noqa: BLE001 — the read that follows says so
            logger.warning("brand not read: %s", type(exc).__name__)
            return None

    async def _same_business(self, who: tuple[UUID, UUID | None], brand: UUID | None) -> bool:
        """With the state held, `brand` just read for `who`'s business."""
        return brand == who[1] and await self._held_tenant() == who[0]

    async def _read(self, who: tuple[UUID, UUID | None], visit: str) -> list[str] | None:
        """What was taken from the owner's marks, or None when nothing was applied: the read
        failed, or the visit or the business is another by now."""
        tenant_id = who[0]
        snap: vm.Snapshot | None = None
        try:
            snap = await asyncio.to_thread(load, tenant_id)
        except Exception as exc:  # noqa: BLE001 — a failed read is never an empty business
            logger.error("data publications load failed: %s", type(exc).__name__)
        brand = await self._brand(tenant_id)
        async with self:
            if visit != self._visit or not await self._same_business(who, brand):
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

    async def _read_stale(self, who: tuple[UUID, UUID | None], visit: str) -> None:
        try:
            stale = await asyncio.to_thread(load_stale, who[0])
        except Exception as exc:  # noqa: BLE001 — the list works without the notice
            logger.warning("outdated pieces not read: %s", type(exc).__name__)
            return
        brand = await self._brand(who[0])
        async with self:
            if visit == self._visit and await self._same_business(who, brand):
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
            self.allowed, self.datum = True, datum
            if not datum:  # from the list every datum starts with its own marks
                self._chosen_for = ""
            if same:  # a step of this screen
                self.step = self._reachable(asked)
                self.error_code = ""
            else:
                self._visit, self.step = uuid4().hex, 1
                self.loaded = self.creating = self.slow = False
                self.stories, self.error_code, self._snap = [], "", None
                self._stale = StalePieces()
            visit = self._visit
        if same:
            yield route_history_ready(path, lease)
            yield settle_step("page")
            return
        who = (tenant_id, await self._brand(tenant_id))
        taken = await self._read(who, visit)
        if taken is None:
            yield route_history_ready(path, lease)
            return
        async with self:
            self.step = 1 if taken else self._reachable(asked)
            back = bool(taken) and asked == 2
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
            await self._read_stale(who, visit)

    def _reachable(self, step: int) -> int:
        """Step 2 only with step 1 answered."""
        return 2 if step == 2 and self.two_steps and not self.reason else 1

    @rx.event(background=True)
    async def retry_load(self) -> AsyncIterator[rx.event.EventSpec]:
        """«Reintentar»: the current datum from its first step."""
        tenant_id = await self._tenant()
        if tenant_id is None or not brand_style_enabled(tenant_id):
            return
        async with self:
            self.step, visit, datum = 1, self._visit, self.datum
        yield rx.call_script(back_url_script(vm.screen_path(datum)))
        who = (tenant_id, await self._brand(tenant_id))
        if await self._read(who, visit) is not None and not datum:
            await self._read_stale(who, visit)

    @rx.event
    def leave_page(self) -> None:
        self._visit = uuid4().hex
        self.loaded = self.creating = self.slow = False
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

    @rx.event
    def mark_all(self) -> None:
        self.categories = vm.categories_of(self._snap.products) if self._snap else []
        self.error_code = ""

    @rx.event
    def clear_all(self) -> None:
        self.categories, self.error_code = [], ""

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
        """Going on with what is on screen answers for every datum that has something."""
        snap = self._snap
        if self.datum != vm.CONTACT or snap is None:
            return
        there = zip(vm.CONTACT_KINDS, (snap.phones, snap.accounts, snap.website), strict=True)
        self._answer(*(kind for kind, candidates in there if candidates))

    # -- steps -----------------------------------------------------------------------------

    @rx.event
    def next_step(self) -> list[rx.event.EventSpec] | None:
        if not self.two_steps or self.reason:
            return None
        self._accept_shown()
        self.step, self.error_code = 2, ""
        url = f"{vm.screen_path(self.datum)}?paso=2"
        return [rx.call_script(bvm.push_script(url)), settle_step("page")]

    @rx.event
    def back_step(self) -> list[rx.event.EventSpec]:
        self.error_code = ""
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
            datum, fmt, visit = self.datum, self.fmt, self._visit
            key = self._request_key(tenant_id)
            categories = list(self.categories) if datum == vm.MENU else []
            contact = vm.contact_choice(self._choice(), snap) if datum == vm.CONTACT else None
        who = (tenant_id, await self._brand(tenant_id))
        task = asyncio.ensure_future(
            asyncio.to_thread(create, tenant_id, vm.TEMPLATES[datum], fmt, key, categories, contact)
        )
        done, _ = await asyncio.wait({task}, timeout=vm.SLOW_AFTER_SECONDS)
        if not done:
            brand = await self._brand(tenant_id)
            async with self:
                if visit == self._visit and await self._same_business(who, brand):
                    self.slow = True
        try:
            result = await task
        except Exception as exc:  # noqa: BLE001 — what is not the owner's to fix
            logger.error("data publication failed: %s", type(exc).__name__)
            result = Unavailable(vm.NOT_DRAWN)
        brand = await self._brand(tenant_id)
        ids: list[str] = []
        async with self:
            if not await self._same_business(who, brand):
                return  # another session by now: nothing of this is its own
            if not isinstance(result, Unavailable):
                self._key = ""  # made: the next click is another publication
            if visit != self._visit:  # the owner left: it waits in «Por aprobar»
                return
            self.creating = self.slow = False
            if not isinstance(result, Unavailable):
                ids = [str(result.draft_id), *(str(i) for i in result.more)]
                if len(ids) > 1:
                    self.stories = ids[:MAX_PAGES]
        if isinstance(result, Unavailable):
            async for event in self._refused(who, visit, result):
                yield event
        elif len(ids) == 1:
            yield rx.redirect(f"/drafts/{ids[0]}")
            yield rx.toast.success(vm.READY)

    async def _refused(
        self, who: tuple[UUID, UUID | None], visit: str, result: Unavailable
    ) -> AsyncIterator[rx.event.EventSpec]:
        taken: list[str] = []
        if result.code in ("no_style", "contact_gone"):
            read = await self._read(who, visit)
            if read is None or result.code == "no_style":  # the block takes the screen's place
                return
            taken = read
        brand = await self._brand(who[0])
        async with self:
            if visit != self._visit or not await self._same_business(who, brand):
                return
            self.error_code, self._error_name = result.code, result.name
            back = bool(taken) or (result.code == "menu_too_long" and self.two_steps)
            events = self._to_first_step() if back else []
        for event in events:
            yield event

    @rx.event
    def error_event(self, name: str) -> list[rx.event.EventSpec] | rx.event.EventSpec | None:
        """The button under an error that is not a link."""
        if name == "retry":
            return DataPostState.submit
        if name == "choose":
            self.error_code = ""
            return self._to_first_step()
        return None

    @rx.event
    def choose_style(self) -> rx.event.EventSpec:
        return rx.redirect(screen_href(vm.ROUTE))
