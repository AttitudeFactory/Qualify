"""«¿Cómo se vería tu marca?» (m-25042557): the proposed styles, waiting for them, marking,
choosing one and asking for others. Also the card that leads here from Tu marca. With the
brand's visual system off (`brand_style_enabled`) nothing is read, no event writes and the page
goes back to Tu marca."""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import AsyncIterator
from dataclasses import replace
from uuid import UUID

import reflex as rx
from qualify_api.creative import brand_style_rounds as rounds
from qualify_api.creative.brand_style import StyleAssetGone
from qualify_api.creative.brand_style_samples import MISSING_LOGO

from . import brand_documents
from . import brand_style_choice_provider as provider
from . import brand_style_choice_vm as vm
from .auth_state import AuthState
from .brand_style_choice_vm import CatalogPhoto, OptionRow
from .brand_style_photo_state import StylePhotoSteps
from .brand_style_state import _session
from .brand_style_vm import UNCONFIRMED
from .fresh_mark import fresh_mark, mark_field
from .tenant import tenant_uuid
from .ui.route_history import visit_document
from .ui.steps import settle_step

logger = logging.getLogger(__name__)

OPTION_ID = "estilo-opcion-"
MORE_ID = "estilo-otras"
CHOOSE_ID = "estilo-elegir"
#: Where the focus goes when the option closes for good: the page's own title.
PAGE_TITLE = "h1"
FOCUS_NODE_ID = "estilo-foco"
#: A panel or a dialog closed. With the option still open, back to its button; else to
#: `focus_id`, read from the page: the state may have changed it in the same update.
FOCUS_SCRIPT = (
    "setTimeout(() => {"
    f" const to = document.getElementById('{FOCUS_NODE_ID}')?.dataset.target;"
    " const drawer = document.querySelector('.q-drawer[data-state=\"open\"]');"
    f" const t = drawer ? drawer.querySelector('#{CHOOSE_ID}')"
    f" : to === '{PAGE_TITLE}' ? document.querySelector('main.q-panel h1')"
    # an option of a list that is folded is not there: the page's title instead
    " : to && (document.getElementById(to) || document.querySelector('main.q-panel h1'));"
    " if (!t) return; if (t.tagName === 'H1') t.tabIndex = -1; t.focus(); }, 50)"
)

#: «Anterior» / «Siguiente»: the title says which option it is now, from its top.
_FOCUS_OPTION = (
    "setTimeout(() => { const d = document.querySelector('.q-drawer[data-state=\"open\"]');"
    " const t = d?.querySelector('h2'); if (!t) return; t.tabIndex = -1; t.focus();"
    " const b = d.querySelector('.q-drawer-body'); if (b) b.scrollTop = 0; }, 50)"
)


#: How long to wait before each new address asked for a picture that did not load; after the
#: last one it is left out. Failures this far apart are not the same trouble (links last an
#: hour): they start the count again.
PICTURE_WAITS_S = (0, 2, 5)
#: how often a round is read again while the owner is on another page
WATCH_EVERY_S = 10
PICTURE_WINDOW_S = 10 * 60
#: how long `watch_round` holds «Tus opciones están listas.» for an owner who stays in «Crear»
HOLD_S = 60 * 60


class StyleChoiceState(StylePhotoSteps, rx.State):
    #: `vm.Screen.kind`; "" before the first reading and with the switch off.
    kind: str = ""
    loading: bool = False
    load_error: str = ""
    options: list[OptionRow] = []
    liked: list[OptionRow] = []
    #: the other earlier ones, in their own list (`vm.EARLIER_TITLE`)
    earlier: list[OptionRow] = []
    active_id: str = ""
    #: the style in use is a loaded one (`vm.Screen.own`)
    own: bool = False
    count_note: str = ""
    extra: str = ""
    photo_note: str = ""
    footer: str = ""
    left_note: str = ""
    #: the newest round this screen knows (`vm.Screen.seen`): asking for one carries it
    seen: str = ""
    logo_changed: bool = False
    preparing: bool = False
    #: `vm.waiting`
    wait: str = ""
    #: read out when the options arrive while the owner waits
    announced: str = ""
    #: said over the page: what an action could not do
    notice: str = ""
    #: where the owner came from (`?volver=`)
    return_to: str = ""

    open_id: str = ""
    option_error: str = ""
    #: why «¿Cambiar a este estilo?» came up on its own
    change_note: str = ""
    change_open: bool = False
    ask_open: bool = False
    #: a choice or a request is being saved
    busy: bool = False
    #: the owner chose on this visit: the page says so instead of offering
    done: bool = False
    chosen: OptionRow = OptionRow()
    #: where the focus goes when a panel or a dialog closes (an element id, or `PAGE_TITLE`)
    focus_id: str = ""

    #: the business whose options are on screen
    _tenant: str = ""
    #: one per reading: only the newest one is shown
    _reading: int = mark_field()
    _since: float = 0.0
    #: the options that arrived were on screen in their own page, or announced elsewhere
    _told: bool = False
    #: one per `watch_round`: only the newest one goes on
    _watch: int = mark_field()
    #: one per visit: what is saved after leaving does not change the next one
    _visit: int = mark_field()
    #: The open option has its own step in the browser's history. Until the browser says so, an
    #: address without it is only one read before the tap, never «atrás».
    _in_address: bool = False
    #: hearts being saved: version -> what the owner wants now
    _wanted: dict[str, bool] = {}
    #: addresses that failed -> the ones asked for since (`vm.relinked`)
    _links: dict[str, str] = {}
    #: when each picture failed of late
    _failures: dict[str, list[float]] = {}

    # --- what the page reads ----------------------------------------------------------------

    def _rows(self) -> list[OptionRow]:
        return [*self.options, *self.liked, *self.earlier]

    def _list_of(self, version_id: str) -> list[OptionRow]:
        """What «Anterior» and «Siguiente» go through from this option."""
        if any(r.id == version_id for r in self.earlier):
            return self.earlier
        return [*self.options, *self.liked]

    @rx.var
    def opened(self) -> OptionRow:
        return next((r for r in self._rows() if r.id == self.open_id), OptionRow())

    @rx.var
    def option_open(self) -> bool:
        return self.open_id != ""

    @rx.var
    def is_first(self) -> bool:
        rows = self._list_of(self.open_id)
        return not rows or rows[0].id == self.open_id

    @rx.var
    def is_last(self) -> bool:
        rows = self._list_of(self.open_id)
        return not rows or rows[-1].id == self.open_id

    @rx.var
    def polling(self) -> bool:
        return self.preparing and self.wait != vm.WAIT_STOPPED

    @rx.var
    def inviting(self) -> bool:
        """A brand with a loaded style that never asked for options: nothing is asked of it."""
        return self.own and not self.wants and self.kind in vm.NOTHING_ASKED

    @rx.var
    def only_one(self) -> bool:
        return len(self.options) + len(self.liked) == 1

    @rx.var
    def has_liked(self) -> bool:
        return bool(self.liked)

    @rx.var
    def has_earlier(self) -> bool:
        return bool(self.earlier)

    @rx.var
    def has_more(self) -> bool:
        """Other lists follow the newest options."""
        return bool(self.liked or self.earlier)

    @rx.var
    def in_use_elsewhere(self) -> bool:
        """The style in use is not among the options on view: a loaded one, or one of the
        earlier ones, listed in its fold or not at all."""
        shown = {r.id for r in [*self.options, *self.liked]}
        return self.active_id != "" and self.active_id not in shown

    @rx.var
    def earlier_title(self) -> str:
        return f"{vm.EARLIER_TITLE} ({len(self.earlier)})"

    @rx.var
    def nothing_marked(self) -> bool:
        return not any(r.favorite for r in self._rows())

    @rx.var
    def back_href(self) -> str:
        return self.return_to or vm.BRAND_ROUTE

    @rx.var
    def back_label(self) -> str:
        return vm.back_label(self.return_to)

    @rx.var
    def logo_href(self) -> str:
        return vm.logo_href(self.return_to)

    @rx.var
    def next_label(self) -> str:
        if self.return_to == vm.WEEK_ROUTE:
            return vm.BACK_TO_WEEK
        return vm.KEEP_CREATING if vm.keeps_creating(self.return_to) else vm.CREATE

    @rx.var
    def card_text(self) -> str:
        """The card of Tu marca; "" when there is none (a style in use has its own card)."""
        return "" if self.active_id else vm.CARDS.get(self.kind, ("", "", False))[0]

    @rx.var
    def card_button(self) -> str:
        return vm.CARDS.get(self.kind, ("", "", False))[1]

    @rx.var
    def card_soft(self) -> bool:
        return vm.CARDS.get(self.kind, ("", "", False))[2]

    @rx.var
    def card_href(self) -> str:
        return vm.logo_href() if self.kind == vm.NO_LOGO else vm.ROUTE

    @rx.var
    def create_text(self) -> str:
        """The notice in «Crear»; "" when there is none (a style in use, or nothing to say)."""
        return "" if self.active_id else vm.CREATE_NOTICES.get(self.kind, ("", ""))[0]

    @rx.var
    def create_place(self) -> int:
        return vm.create_place(self.kind) if self.create_text else 0

    @rx.var
    def create_read(self) -> bool:
        """Whether it is known if there is a notice; a failed reading leaves none."""
        return self.kind != "" or self.load_error != ""

    @rx.var
    def create_button(self) -> str:
        return vm.CREATE_NOTICES.get(self.kind, ("", ""))[1]

    @rx.var
    def create_href(self) -> str:
        """With the way back to the publication."""
        back = vm.CREATE_RETURN_PATH
        return vm.logo_href(back) if self.kind == vm.NO_LOGO else vm.screen_href(back)

    # --- reading ----------------------------------------------------------------------------

    def _clear(self) -> None:
        self._reading = fresh_mark()
        self.kind = self.load_error = self.active_id = self.count_note = self.extra = ""
        self.photo_note = self.footer = self.left_note = self.wait = self.announced = ""
        self.notice = self.seen = self._tenant = ""
        self.options, self.liked, self.earlier, self.chosen = [], [], [], OptionRow()
        self.logo_changed = self.own = self._told = False
        self.loading = self.preparing = self.busy = self.done = False
        self._since, self._wanted, self._links, self._failures = 0.0, {}, {}, {}
        self._close_all()
        self._clear_steps()
        self._show_needs(None)
        self.photo, self.products, self.loaded = CatalogPhoto(), [], []
        self.whatsapp, self.currency, self._had_no_logo = False, "", False

    def _close_all(self) -> None:
        self.open_id = self.option_error = self.focus_id = self.change_note = ""
        self.change_open = self.ask_open = self._in_address = False

    def _show(self, screen: vm.Screen) -> None:
        # new ones, not the earlier ones left on view when the round failed
        new = {r.id for r in screen.options} - {r.id for r in self.options}
        arrived = self.preparing and not screen.preparing_since and bool(new)
        if screen.seen != self.seen and not self.busy:
            self.ask_open = False  # asked about a page that is no longer this one

        def drawn(rows: list[OptionRow]) -> list[OptionRow]:
            return [
                replace(vm.relinked(r, self._links), favorite=self._wanted.get(r.id, r.favorite))
                for r in rows
            ]

        self.kind, self.active_id, self.own = screen.kind, screen.active_id, screen.own
        self.options, self.liked = drawn(screen.options), drawn(screen.liked)
        self.earlier = drawn(screen.earlier)
        self.count_note, self.extra = screen.count_note, screen.extra
        self.photo_note, self.seen = screen.photo_note, screen.seen
        self.logo_changed = screen.logo_changed
        self.footer, self.left_note = screen.footer, screen.left_note
        self._since, self.preparing = screen.preparing_since, screen.preparing_since > 0
        self.wait = vm.waiting(self._since, time.time()) if self.preparing else ""
        if arrived:
            self.announced, self._told = vm.READY_ANNOUNCED, False
        elif self.preparing:
            self.announced = ""
        self._told = self._told or self._on_page()
        self.load_error = ""
        self._had_no_logo = self._had_no_logo or screen.kind == vm.NO_LOGO
        if screen.kind not in (vm.OPTIONS, vm.NO_LOGO, *vm.ASKS_PHOTO):
            self.asking = self.naming = self.checking = False
        if screen.kind not in vm.NOTHING_ASKED:
            self.wants = False
        if screen.kind != vm.OPTIONS:
            self._show_needs(screen.needs)
        if self.open_id and not self.opened.id:
            self.notice = self.option_error or self.notice
            self._close_all()

    async def _reload(
        self, tenant_id: UUID, *, card: bool = False, arriving: bool = False
    ) -> bool | None:
        """Read everything again and show it; unless the owner is `arriving`, each earlier
        option stays in the list it is in, marked or not. False (what was shown stays) when it
        cannot be read; None (nothing written) when the session is no longer that business's, or
        a newer reading started."""
        async with self:
            self._reading = fresh_mark()
            mine = self._reading
            # the photo being asked about stays the one asked about
            first = self.photo.media_id if self.checking else ""
            seen = [(r.id, True) for r in self.liked] + [(r.id, False) for r in self.earlier]
            places = {} if card or arriving else dict(seen)
        try:
            screen = await asyncio.to_thread(
                provider.load_screen, tenant_id, card=card, first=first, places=places
            )
        except Exception as exc:  # noqa: BLE001 — the page says so and offers to retry
            logger.warning("style options not read: %s", type(exc).__name__)
            screen = None
        async with self:
            if (await _session(self))[0] != tenant_id:
                self._clear()
                return None
            if mine != self._reading:
                return None
            if screen is None:
                return False
            self._show(screen)
        return True

    async def _load(self, *, card: bool = False) -> bool:
        """False when the switch is off for this business (or nobody is signed in)."""
        async with self:
            tenant_id, _login = await _session(self)
            if tenant_id is None:
                self._clear()
                return False
            if self._tenant != str(tenant_id) or not self.kind:
                self._clear()
                self._tenant, self.loading = str(tenant_id), True
            unread = self.load_error != ""  # «Reintentar»: what is behind may be out of date
            asks = self.kind == vm.NO_LOGO or self.kind in vm.ASKS_PHOTO
            self.loading = self.loading or unread or (asks and not self.needs_known)
            self.load_error = self.notice = ""
            self._links, self._failures = {}, {}
        read = await self._reload(tenant_id, card=card, arriving=not unread)
        async with self:
            if read is not None:
                self.loading = False
            if read is False and (unread or not self.kind or (asks and not self.needs_known)):
                self.load_error = vm.LOAD_FAILED
            elif read:
                self._open_from_address()
        return True

    @rx.event(background=True)
    async def load(self) -> AsyncIterator[rx.event.EventSpec | None]:
        """The page: on arrival, and «Reintentar»."""
        async with self:
            auth = await self.get_state(AuthState)
            tenant_id = tenant_uuid(auth.session_tenant_id)
            signed_in = tenant_id is not None
            brand_done = auth.brand_kit_complete
            self.return_to = vm.return_path(self._query())
            self._close_gallery()  # left open by a page that was closed
        if not await self._load() and signed_in:
            yield rx.redirect(vm.BRAND_ROUTE, replace=True)
            return
        async with self:
            # m-25042560, m-25389777: only really reaching the styles answers Inicio's message;
            # an unfinished brand is sent away, and without a logo the page only asks for it
            reached = signed_in and brand_done and self.kind not in ("", vm.NO_LOGO)
            reached = reached and not self.load_error  # only an error on screen: still due
        if reached:
            await asyncio.to_thread(provider.close_invite, tenant_id)
        async with self:
            step = self._resume() if self.kind and not self.loading else None
            preparing = self.preparing
        if step is not None:
            yield step
        if preparing:
            yield StyleChoiceState.watch_round

    @rx.event(background=True)
    async def load_card(self) -> AsyncIterator[rx.event.EventSpec | None]:
        """The card of Tu marca and the notice in «Crear». A failed reading leaves none: the page
        still works."""
        async with self:
            self.return_to = ""
        await self._load(card=True)
        async with self:
            follow = self.preparing or self._held()
        if follow:
            yield StyleChoiceState.watch_round

    def _path(self) -> str:
        try:
            return self.router.url.path.rstrip("/")
        except Exception:  # noqa: BLE001 — no router outside a page (tests)
            return ""

    def _on_page(self) -> bool:
        return self._path() == vm.ROUTE

    def _held(self) -> bool:
        """The options of a brand with a loaded style arrived; its owner neither saw them nor
        was told."""
        return self.own and self.announced == vm.READY_ANNOUNCED and not self._told

    @rx.event(background=True)
    async def watch_round(self) -> AsyncIterator[rx.event.EventSpec | None]:
        """While a round is being prepared and the owner is on another page: the notice there
        follows it, and «Tus opciones de estilo están listas.» comes up wherever they are; to a
        brand with a loaded style never in «Crear», but on the next page. On its own page, `tick`
        reads it."""
        async with self:
            tenant_id, _login = await _session(self)
            if tenant_id is None or not (self.preparing or self._held()):
                return
            self._watch = fresh_mark()
            mine, began = self._watch, time.time()

        def over() -> bool:
            if self._watch != mine or self._tenant != str(tenant_id):
                return True
            if self._held():
                return self._on_page() or time.time() - began >= HOLD_S
            return time.time() - self._since >= vm.STOP_AFTER_S or not self.preparing

        while True:
            await asyncio.sleep(WATCH_EVERY_S)
            async with self:
                if over():
                    return
                wait = self._on_page() or self.loading or self.busy
                arrived = self._held()
            if wait:
                continue
            if not arrived:
                await self._reload(tenant_id, card=True)
            async with self:
                if self.preparing or (self._held() and self._path() == vm.CREATE_RETURN_PATH):
                    continue
                ready = self.announced == vm.READY_ANNOUNCED and not self._on_page()
                message = vm.OWN_READY if self.own else vm.READY_ANNOUNCED
                if ready:
                    self.announced = ""  # said here
            if ready:
                yield rx.toast.success(message, duration=8000)
            return

    @rx.event(background=True)
    async def tick(self, _date: str = "") -> None:
        """Every `vm.POLL_MS` while a round is being prepared. What the owner is looking at up
        close, or saving, does not change under them: the next tick after that brings it. Nor
        does it overtake the reading the page is waiting for, which alone ends `loading`."""
        async with self:
            tenant_id, _login = await _session(self)
            if tenant_id is None:
                self._clear()
                return
            if not self.preparing or self.loading:
                return
            if self.busy or self.open_id or self.ask_open:
                return
            self.wait = vm.waiting(self._since, time.time())
        await self._reload(tenant_id)

    @rx.event(background=True)
    async def image_failed(self, address: str) -> None:
        """A picture did not load: its link was over, or the network failed. It gets a new
        address, `PICTURE_WAITS_S` times, and then it is left out. The rest stays as it is."""
        async with self:
            tenant_id, _login = await _session(self)
            found = vm.picture_at([*self._rows(), self.chosen], address)
            if tenant_id is None or found is None or address in self._links:
                return
            self._links = {**self._links, address: address}
        (version_id, name), after = found, None
        picture = f"{version_id}:{name}"
        while after is None:
            async with self:
                if self._tenant != str(tenant_id):
                    return
                now = time.time()
                lately = self._failures.get(picture, [])
                lately = [at for at in lately if now - at < PICTURE_WINDOW_S]
                self._failures = {**self._failures, picture: [*lately, now]}
            if len(lately) >= len(PICTURE_WAITS_S):
                after = ""
                break
            await asyncio.sleep(PICTURE_WAITS_S[len(lately)])
            try:
                after = await asyncio.to_thread(
                    provider.fresh_link, tenant_id, UUID(version_id), vm.SAMPLES[name]
                )
            except Exception as exc:  # noqa: BLE001 — one more failure of this picture
                logger.warning("style picture not linked: %s", type(exc).__name__)
        async with self:
            if self._tenant != str(tenant_id):
                return
            self._links = {**self._links, address: after}
            self.options = [vm.relinked(r, self._links) for r in self.options]
            self.liked = [vm.relinked(r, self._links) for r in self.liked]
            self.earlier = [vm.relinked(r, self._links) for r in self.earlier]
            self.chosen = vm.relinked(self.chosen, self._links)

    # --- the address ------------------------------------------------------------------------

    def _query(self) -> dict[str, str]:
        try:
            return dict(self.router.url.query_parameters)
        except Exception:  # noqa: BLE001 — no router outside a page (tests)
            return {}

    def _open_from_address(self) -> None:
        wanted = vm.style_param(self._query())
        if self.done or self.busy or wanted == self.open_id:
            return
        if any(r.id == wanted for r in self._rows()):
            self._open(wanted)
            self._in_address = True

    @rx.event
    def follow_history(self, visit: dict | None = None) -> rx.event.EventSpec | None:
        """The browser's «atrás» and «adelante»: the step or the option in the address, or
        none."""
        if self.photo_step or self.inviting:
            return self._follow_steps(visit_document(visit))
        if self.kind != vm.OPTIONS:
            return None
        self._open_from_address()
        if not vm.style_param(self._query()) and self._in_address and not self.busy:
            self.open_id = self.option_error = ""
            self.change_open = self._in_address = False
        return None

    @rx.event
    def step_added(self, _result: str = "") -> None:
        """`vm.open_script` ran: from here on «atrás» closes the option."""
        self._in_address = self.open_id != ""

    @rx.event
    def leave(self) -> None:
        """The page is gone: the next visit starts on the options, not on «Listo»."""
        self._visit = fresh_mark()
        self.done, self.chosen, self.notice, self.announced = False, OptionRow(), "", ""
        self.loaded, self._step_in = [], ""
        self._close_gallery()
        self._close_all()

    # --- one option, up close ---------------------------------------------------------------

    def _open(self, version_id: str) -> None:
        self.open_id, self.option_error = version_id, ""
        self.focus_id = OPTION_ID + version_id

    @rx.event
    def open_option(self, version_id: str) -> rx.event.EventSpec | None:
        if self.busy or self.done or not any(r.id == version_id for r in self._rows()):
            return None
        self.notice, self._in_address = "", False
        self._open(version_id)
        return rx.call_script(
            vm.open_script(UUID(version_id)), callback=StyleChoiceState.step_added
        )

    @rx.event
    def move(self, by: int) -> list[rx.event.EventSpec] | None:
        """«Anterior» (-1) and «Siguiente» (1)."""
        ids = [r.id for r in self._list_of(self.open_id)]
        if self.busy or self.open_id not in ids:
            return None
        to = ids.index(self.open_id) + by
        if not 0 <= to < len(ids):
            return None
        self._open(ids[to])
        return [rx.call_script(vm.move_script(UUID(ids[to]))), rx.call_script(_FOCUS_OPTION)]

    @rx.event
    def set_option_open(self, value: bool) -> rx.event.EventSpec | None:
        """✕, Esc and a tap outside; ignored while the choice is being saved."""
        if value or self.busy or not self.open_id:
            return None
        self.open_id = self.option_error = ""
        self._in_address = False
        return rx.call_script(vm.CLOSE_SCRIPT)

    # --- «Me gusta» -------------------------------------------------------------------------

    def _mark(self, version_id: str, favorite: bool) -> None:
        def marked(rows: list[OptionRow]) -> list[OptionRow]:
            return [replace(r, favorite=favorite) if r.id == version_id else r for r in rows]

        self.options, self.liked = marked(self.options), marked(self.liked)
        self.earlier = marked(self.earlier)

    @rx.event(background=True)
    async def toggle_favorite(self, version_id: str) -> AsyncIterator[rx.event.EventSpec | None]:
        """Changes at once; the last tap wins, one saving at a time. One that is not saved goes
        back and says so."""
        async with self:
            row = next((r for r in self._rows() if r.id == version_id), None)
            tenant_id, login = await _session(self)
            if row is None or tenant_id is None:
                return
            before, wanted = row.favorite, not row.favorite
            self._mark(version_id, wanted)
            saving = version_id in self._wanted
            self._wanted = {**self._wanted, version_id: wanted}
            if saving:
                return
        saved = before
        failed = False
        while wanted != saved and not failed:
            try:
                await asyncio.to_thread(
                    provider.set_favorite,
                    tenant_id,
                    UUID(version_id),
                    favorite=wanted,
                    auth_user_id=login,
                )
                saved = wanted
            except Exception as exc:  # noqa: BLE001 — said below
                logger.warning("style favourite not saved: %s", type(exc).__name__)
                failed = True
            async with self:
                if self._tenant != str(tenant_id):
                    return
                wanted = self._wanted.get(version_id, saved)
                if failed or wanted == saved:
                    self._wanted = {k: v for k, v in self._wanted.items() if k != version_id}
                    self._mark(version_id, saved)
        if failed:
            yield brand_documents.notify(vm.LIKE_FAILED, "error")

    # --- choosing ---------------------------------------------------------------------------

    @rx.event
    def choose(self) -> rx.event.EventSpec | None:
        """«Elegir este estilo»: at once the first time; with a style in use, asked first."""
        if self.busy or self.done or not self.opened.id or self.opened.in_use:
            return None
        self.option_error = self.change_note = ""
        if self.active_id:
            self.change_open = True
            return None
        return StyleChoiceState.save_choice

    @rx.event
    def set_change_open(self, value: bool) -> None:
        if not value and not self.busy:
            self.change_open = False

    @rx.event(background=True)
    async def save_choice(self) -> AsyncIterator[rx.event.EventSpec | None]:
        async with self:
            row = self.opened
            if self.busy or self.done or not row.id or row.in_use:
                return
            if self.active_id and not self.change_open:
                return
            tenant_id, login = await _session(self)
            if tenant_id is None:
                self._clear()
                return
            self.busy, self.option_error = True, ""
            visit, known = self._visit, self.active_id
        saved = changed = False
        try:
            await asyncio.to_thread(
                provider.choose,
                tenant_id,
                UUID(row.id),
                known_active=known,
                auth_user_id=login,
            )
            saved = True
        except StyleAssetGone:
            async with self:
                self.busy = self.change_open = False
                self.option_error = vm.ASSET_GONE
            return
        except provider.StyleChanged:
            changed = True
        except Exception as exc:  # noqa: BLE001 — what was stored decides what is said
            logger.warning("style not chosen: %s", type(exc).__name__)
        # what is stored now decides (a failure after the commit, another tab); when it cannot
        # be read, a choice that was saved is still saved
        read = await self._reload(tenant_id)
        async with self:
            if self._tenant != str(tenant_id):
                return  # the session changed: everything was cleared
            self.busy = self.change_open = False
            if saved and not read:
                self.active_id = row.id
            in_use = self.active_id == row.id
            here = visit == self._visit
            done, unknown = in_use and here, not (in_use or read)
            if done:
                self._close_all()
                self.done, self.chosen, self.focus_id = True, row, PAGE_TITLE
            elif in_use:
                pass  # the owner left while it was saved: the page they are on now says it
            elif unknown:
                # nobody knows whether it was saved: «Reintentar» reads it and shows it
                self._close_all()
                self.load_error, self.focus_id = UNCONFIRMED, PAGE_TITLE
            elif (changed or saved) and self.opened.id:
                # another tab chose meanwhile: the owner is asked, now knowing it
                self.change_open, self.change_note = True, vm.CHOSEN_ELSEWHERE
            elif self.opened.id:
                self.option_error = vm.CHOOSE_FAILED
            elif self.kind == vm.OPTIONS:
                self.notice = vm.CHOOSE_FAILED
        if done or (unknown and here):
            yield rx.call_script(vm.CLOSE_SCRIPT)

    @rx.event
    def go_on(self, to_brand: bool) -> rx.event.EventSpec:
        """The buttons of «Listo»: they take its place, so «atrás» never offers to choose
        again."""
        keeps = vm.keeps_creating(self.return_to) or self.return_to == vm.WEEK_ROUTE
        create = self.return_to if keeps else "/create"
        return rx.redirect(vm.BRAND_ROUTE if to_brand else create, replace=True)

    # --- asking for a round -----------------------------------------------------------------

    @rx.event
    def open_ask(self) -> rx.event.EventSpec | None:
        """«Preparar otras opciones»: the rounds are few, so it is asked first; after a round
        that failed for its photo, what is asked is another photo."""
        if self.busy or self.preparing or self.footer != vm.MORE:
            return None
        if self.extra == vm.FAILED_PHOTO:
            return StyleChoiceState.ask_photo
        self.notice = ""
        self.focus_id = MORE_ID
        self.ask_open = True
        return None

    @rx.event
    def set_ask_open(self, value: bool) -> None:
        if not value and not self.busy:
            self.ask_open = False

    @rx.event(background=True)
    async def ask_round(self, seen: str) -> AsyncIterator[rx.event.EventSpec | None]:
        """«Preparar otras» in its dialog; «Intentar de nuevo» when there are none yet (the first
        round is asked for with its photo: `StylePhotoSteps`). `seen`: the newest round of the
        page that was tapped. If there is another one since (a tab left open), nothing is asked
        for and the page shows it."""
        async with self:
            if self.busy or self.preparing or not (self.kind in vm.CAN_ASK or self.ask_open):
                return
            tenant_id, login = await _session(self)
            if tenant_id is None:
                self._clear()
                return
            self.busy, self.notice = True, ""
        for event in await self._ask(tenant_id, login, seen):
            yield event

    async def _ask(
        self, tenant_id: UUID, login: str, seen: str, *, photo: tuple[str, str] | None = None
    ) -> list[rx.event.EventSpec]:
        """The request itself, with `busy` already on: what was stored decides what is said.
        `photo`: the one the owner just confirmed and the cutout it was shown with."""
        async with self:
            first, was_open = self.kind != vm.OPTIONS, self.ask_open
            step = self.photo_step
        problem = missing = photo_problem = changed = ""
        returned = refused = False
        try:
            await asyncio.to_thread(
                provider.ask_round, tenant_id, seen=seen, auth_user_id=login, photo=photo
            )
            returned = True
        except (rounds.PhotoChanged, rounds.PhotoRefused) as exc:
            photo_problem = exc.message
            changed = getattr(exc, "photo_id", "")
        except rounds.MissingMinimum as exc:
            missing = vm.NO_LOGO if MISSING_LOGO in exc.missing else vm.NO_PHOTO
        except (rounds.NoRoundsLeft, rounds.RoundsPaused, rounds.RoundsMoved):
            refused = True  # the reload says why
        except Exception as exc:  # noqa: BLE001 — what was stored decides what is said
            logger.warning("style round not asked for: %s", type(exc).__name__)
            problem = vm.FIRST_NOT_ASKED if first else vm.EXTRA_FAILED
        read = await self._reload(tenant_id)
        # a page that was not asking for anything did not read what its steps show; a photo that
        # changed is the one to look at again, whatever others there are
        known = not ((missing or photo_problem) and read) or await self._read_needs(
            tenant_id, first=changed
        )
        async with self:
            if self._tenant != str(tenant_id):
                return []
            self.busy = self.ask_open = False
            moved = returned or refused or self.preparing
            stepped = photo is not None
            if moved:
                self.focus_id = PAGE_TITLE  # the button that asked is gone
                if read is False:
                    self.notice = vm.LOAD_FAILED
                self._clear_steps()
            elif photo_problem and not (read and known):
                self._clear_steps()
                self.notice = vm.LOAD_FAILED
            elif photo_problem:
                # back to «¿Se ve bien tu producto?», whatever was tapped. A picked photo is in
                # the catalogue with its product by now: nothing of it is asked for, or saved, twice
                self._clear_steps()
                self.checking, self.wants = True, self.own
                # what is said of a photo that is not offered again is not said of another
                same = changed in ("", self.photo.media_id)
                self.photo_error = photo_problem if same else ""
                if self.kind == vm.OPTIONS:
                    self.asking = True
                elif self.kind not in vm.ASKS_PHOTO:
                    self.kind = vm.NO_PHOTO
            elif missing and self.kind == vm.OPTIONS:
                self.naming = self.checking = False
                # another photo is asked for at once; the logo is on another page
                self.asking = missing == vm.NO_PHOTO and known
                self.extra = vm.FAILED_LOGO if missing == vm.NO_LOGO else vm.FAILED_PHOTO
                self.photo_note = vm.PHOTO_MISSING if missing == vm.NO_PHOTO else ""
            elif missing:
                self.kind, self.wants = missing, self.own
                if not known:
                    self.load_error = vm.LOAD_FAILED
                self._had_no_logo = self._had_no_logo or missing == vm.NO_LOGO
            else:
                # with the page unread nobody knows whether it was asked for
                self.notice = vm.LOAD_FAILED if read is False else problem
            left = stepped and self.photo_step == ""
            asks_again = (photo_problem != "" or (missing != "" and self.asking)) and (
                self.photo_step not in ("", step)
            )
            number = self._address_no()
        events = [rx.call_script(vm.STEPS_DONE_SCRIPT)] if left else []
        if asks_again:
            if step == vm.STEP_PRODUCT:
                events.append(self._to_address(vm.step_back_script(number)))
            elif number:
                events.append(self._to_address(vm.step_push_script(number)))
            events.append(settle_step())
        if moved and not was_open:  # no dialog closes to move the focus
            events.append(rx.call_script(FOCUS_SCRIPT))
        if returned:
            events.append(StyleChoiceState.watch_round)
        return events
