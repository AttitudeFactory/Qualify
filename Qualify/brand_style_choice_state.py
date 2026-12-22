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
from uuid import UUID, uuid4

import reflex as rx
from qualify_api.creative import brand_style_rounds as rounds
from qualify_api.creative.brand_style import StyleAssetGone
from qualify_api.creative.brand_style_samples import MISSING_LOGO

from . import brand_documents
from . import brand_style_choice_provider as provider
from . import brand_style_choice_vm as vm
from .auth_state import AuthState
from .brand_style_choice_vm import OptionRow
from .brand_style_state import _session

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
    " : to && document.getElementById(to);"
    " if (!t) return; if (t.tagName === 'H1') t.tabIndex = -1; t.focus(); }, 50)"
)

#: «Anterior» / «Siguiente»: the title says which option it is now, from its top.
_FOCUS_OPTION = (
    "setTimeout(() => { const d = document.querySelector('.q-drawer[data-state=\"open\"]');"
    " const t = d?.querySelector('h2'); if (!t) return; t.tabIndex = -1; t.focus();"
    " const b = d.querySelector('.q-drawer-body'); if (b) b.scrollTop = 0; }, 50)"
)


class StyleChoiceState(rx.State):
    #: `vm.Screen.kind`; "" before the first reading and with the switch off.
    kind: str = ""
    loading: bool = False
    load_error: str = ""
    options: list[OptionRow] = []
    liked: list[OptionRow] = []
    active_id: str = ""
    count_note: str = ""
    extra: str = ""
    photo_note: str = ""
    footer: str = ""
    left_note: str = ""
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
    _reading: int = 0
    _since: float = 0.0
    #: The activation's `request_key` and the option it was made for; the round's own. A retry
    #: sends the same one, so nothing is recorded or asked for twice.
    _choice_key: str = ""
    _choice_for: str = ""
    _round_key: str = ""
    #: The open option has its own step in the browser's history. Until the browser says so, an
    #: address without it is only one read before the tap, never «atrás».
    _in_address: bool = False
    #: hearts being saved: version -> what the owner wants now
    _wanted: dict[str, bool] = {}
    #: pictures that could not be loaded, and whether new addresses were asked for already
    _broken: list[str] = []
    _renewed: bool = False

    # --- what the page reads ----------------------------------------------------------------

    def _rows(self) -> list[OptionRow]:
        return [*self.options, *self.liked]

    @rx.var
    def opened(self) -> OptionRow:
        return next((r for r in self._rows() if r.id == self.open_id), OptionRow())

    @rx.var
    def option_open(self) -> bool:
        return self.open_id != ""

    @rx.var
    def is_first(self) -> bool:
        rows = self._rows()
        return not rows or rows[0].id == self.open_id

    @rx.var
    def is_last(self) -> bool:
        rows = self._rows()
        return not rows or rows[-1].id == self.open_id

    @rx.var
    def polling(self) -> bool:
        return self.preparing and self.wait != vm.WAIT_STOPPED

    @rx.var
    def has_liked(self) -> bool:
        return bool(self.liked)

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

    # --- reading ----------------------------------------------------------------------------

    def _clear(self) -> None:
        self._reading += 1
        self.kind = self.load_error = self.active_id = self.count_note = self.extra = ""
        self.photo_note = self.footer = self.left_note = self.wait = self.announced = (
            self.notice
        ) = ""
        self.options, self.liked, self.chosen = [], [], OptionRow()
        self.loading = self.preparing = self.busy = self.done = False
        self._tenant = self._choice_key = self._choice_for = self._round_key = ""
        self._since, self._wanted, self._broken, self._renewed = 0.0, {}, [], False
        self._close_all()

    def _close_all(self) -> None:
        self.open_id = self.option_error = self.focus_id = ""
        self.change_open = self.ask_open = self._in_address = False

    def _show(self, screen: vm.Screen) -> None:
        arrived = self.preparing and not screen.preparing_since and screen.kind == vm.OPTIONS
        broken = set(self._broken)

        def drawn(rows: list[OptionRow]) -> list[OptionRow]:
            return [
                replace(vm.without(r, broken), favorite=self._wanted.get(r.id, r.favorite))
                for r in rows
            ]

        self.kind, self.active_id = screen.kind, screen.active_id
        self.options, self.liked = drawn(screen.options), drawn(screen.liked)
        self.count_note, self.extra = screen.count_note, screen.extra
        self.photo_note = screen.photo_note
        self.footer, self.left_note = screen.footer, screen.left_note
        self._since, self.preparing = screen.preparing_since, screen.preparing_since > 0
        self.wait = vm.waiting(self._since, time.time()) if self.preparing else ""
        if arrived:
            self.announced = vm.READY_ANNOUNCED
        elif self.preparing:
            self.announced = ""
        self.load_error = ""
        if self.open_id and not self.opened.id:
            self.notice = self.option_error or self.notice
            self._close_all()

    async def _reload(self, tenant_id: UUID) -> bool | None:
        """Read everything again and show it. False (what was shown stays) when it cannot be
        read; None (nothing written) when the session is no longer that business's, or a newer
        reading started."""
        async with self:
            self._reading += 1
            mine = self._reading
        try:
            screen = await asyncio.to_thread(provider.load_screen, tenant_id)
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

    async def _load(self) -> bool:
        """False when the switch is off for this business (or nobody is signed in)."""
        async with self:
            tenant_id, _login = await _session(self)
            if tenant_id is None:
                self._clear()
                return False
            if self._tenant != str(tenant_id) or not self.kind:
                self._clear()
                self._tenant, self.loading = str(tenant_id), True
            self.load_error = self.notice = ""
            self._broken, self._renewed = [], False
        read = await self._reload(tenant_id)
        async with self:
            if read is not None:
                self.loading = False
            if read is False and not self.kind:
                self.load_error = vm.LOAD_FAILED
            elif read:
                self._open_from_address()
        return True

    @rx.event(background=True)
    async def load(self) -> AsyncIterator[rx.event.EventSpec | None]:
        """The page: on arrival, and «Reintentar»."""
        async with self:
            signed_in = bool((await self.get_state(AuthState)).session_tenant_id)
            self.return_to = vm.return_path(self._query())
        if not await self._load() and signed_in:
            yield rx.redirect(vm.BRAND_ROUTE, replace=True)

    @rx.event(background=True)
    async def load_card(self) -> None:
        """The card of Tu marca. A failed reading leaves no card: the page still works."""
        async with self:
            self.return_to = ""
        await self._load()

    @rx.event(background=True)
    async def tick(self, _date: str = "") -> None:
        """Every `vm.POLL_MS` while a round is being prepared. What the owner is looking at up
        close, or saving, does not change under them: the next tick after that brings it."""
        async with self:
            tenant_id, _login = await _session(self)
            if tenant_id is None:
                self._clear()
                return
            if not self.preparing or self.busy or self.open_id or self.ask_open:
                return
            self.wait = vm.waiting(self._since, time.time())
        await self._reload(tenant_id)

    @rx.event(background=True)
    async def image_failed(self, address: str) -> None:
        """A picture did not load. Its link may be over (an hour): new ones are asked for once;
        one that still fails is left out."""
        async with self:
            if not address or address in self._broken:
                return
            self._broken = [*self._broken, address]
            tenant_id, _login = await _session(self)
            if tenant_id is None:
                return
            if self._renewed:
                broken = set(self._broken)
                self.options = [vm.without(r, broken) for r in self.options]
                self.liked = [vm.without(r, broken) for r in self.liked]
                return
            self._renewed = True
        await self._reload(tenant_id)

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
    def follow_history(self, _visit: dict | None = None) -> None:
        """The browser's «atrás» and «adelante»: the option in the address, or none."""
        if self.kind != vm.OPTIONS:
            return
        self._open_from_address()
        if not vm.style_param(self._query()) and self._in_address and not self.busy:
            self.open_id = self.option_error = ""
            self.change_open = self._in_address = False

    @rx.event
    def step_added(self, _result: str = "") -> None:
        """`vm.open_script` ran: from here on «atrás» closes the option."""
        self._in_address = self.open_id != ""

    @rx.event
    def leave(self) -> None:
        """The page is gone: the next visit starts on the options, not on «Listo»."""
        self.done, self.chosen, self.notice, self.announced = False, OptionRow(), "", ""
        self._close_all()

    # --- one option, up close ---------------------------------------------------------------

    def _open(self, version_id: str) -> None:
        self.open_id, self.option_error = version_id, ""
        self.focus_id = OPTION_ID + version_id
        if self._choice_for != version_id:
            self._choice_key, self._choice_for = uuid4().hex, version_id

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
        ids = [r.id for r in self._rows()]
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
        self.option_error = ""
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
            key, known = self._choice_key, self.active_id
        returned = changed = False
        try:
            await asyncio.to_thread(
                provider.choose,
                tenant_id,
                UUID(row.id),
                known_active=known,
                request_key=key,
                auth_user_id=login,
            )
            returned = True
        except StyleAssetGone:
            async with self:
                self.busy = self.change_open = False
                self.option_error = vm.ASSET_GONE
                self._choice_key = self._choice_for = ""
            return
        except provider.StyleChanged:
            changed = True
        except Exception as exc:  # noqa: BLE001 — what was stored decides what is said
            logger.warning("style not chosen: %s", type(exc).__name__)
        # whatever happened (a failure after the commit, another tab), the reload decides
        read = await self._reload(tenant_id)
        async with self:
            if self._tenant != str(tenant_id):
                return  # the session changed: everything was cleared
            self.busy = self.change_open = False
            done = bool(read) and self.active_id == row.id
            if done:
                self._close_all()
                self.done, self.chosen, self.focus_id = True, row, PAGE_TITLE
            elif changed and self.opened.id:
                # another tab chose meanwhile: the owner is asked, now knowing it
                self.change_open = True
            elif self.opened.id:
                self.option_error = vm.CHOOSE_FAILED
            elif self.kind == vm.OPTIONS:
                self.notice = vm.CHOOSE_FAILED
            # a key that returned without making its style the one in use is spent
            if done or (read and returned):
                self._choice_key = self._choice_for = ""
                if self.open_id:
                    self._choice_key, self._choice_for = uuid4().hex, self.open_id
        if done:
            yield rx.call_script(vm.CLOSE_SCRIPT)

    @rx.event
    def go_on(self, to_brand: bool) -> rx.event.EventSpec:
        """The buttons of «Listo»: they take its place, so «atrás» never offers to choose
        again."""
        keeps = vm.keeps_creating(self.return_to)
        create = self.return_to if keeps else "/create"
        return rx.redirect(vm.BRAND_ROUTE if to_brand else create, replace=True)

    # --- asking for a round -----------------------------------------------------------------

    @rx.event
    def open_ask(self) -> None:
        """«Ver otras opciones»: the rounds are few, so it is asked first."""
        if self.busy or self.preparing or self.footer != vm.MORE:
            return
        self.notice = ""
        self.focus_id = MORE_ID
        self._round_key = self._round_key or uuid4().hex
        self.ask_open = True

    @rx.event
    def set_ask_open(self, value: bool) -> None:
        if not value and not self.busy:
            self.ask_open = False

    @rx.event(background=True)
    async def ask_round(self) -> AsyncIterator[rx.event.EventSpec | None]:
        """«Preparar otras» in its dialog; «Preparar mis opciones» and «Intentar de nuevo» when
        there are none yet."""
        async with self:
            first = self.kind in vm.CAN_ASK
            if self.busy or self.preparing or not (first or self.ask_open):
                return
            tenant_id, login = await _session(self)
            if tenant_id is None:
                self._clear()
                return
            self._round_key = self._round_key or uuid4().hex
            self.busy, self.notice, key = True, "", self._round_key
        problem = missing = ""
        returned = refused = False
        try:
            await asyncio.to_thread(
                provider.ask_round, tenant_id, request_key=key, auth_user_id=login
            )
            returned = True
        except rounds.MissingMinimum as exc:
            missing = vm.NO_LOGO if MISSING_LOGO in exc.missing else vm.NO_PHOTO
        except (rounds.NoRoundsLeft, rounds.RoundsPaused, provider.StyleChanged):
            refused = True  # the reload says why
        except Exception as exc:  # noqa: BLE001 — what was stored decides what is said
            logger.warning("style round not asked for: %s", type(exc).__name__)
            problem = vm.FIRST_NOT_ASKED if first else vm.EXTRA_FAILED
        await self._reload(tenant_id)
        async with self:
            if self._tenant != str(tenant_id):
                return
            self.busy = self.ask_open = False
            asked = returned or self.preparing
            if asked:
                self._round_key = ""
                self.focus_id = PAGE_TITLE  # the button that asked is gone
            elif missing and self.kind == vm.OPTIONS:
                self.extra = vm.FAILED_LOGO if missing == vm.NO_LOGO else vm.FAILED_PHOTO
                self.photo_note = vm.PHOTO_TEXT if missing == vm.NO_PHOTO else ""
            elif missing:
                self.kind = missing
            elif not refused:
                self.notice = problem
        if asked and first:  # no dialog closes to move the focus
            yield rx.call_script(FOCUS_SCRIPT)
