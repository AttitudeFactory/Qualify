"""«Descubrir cuentas nuevas» on «Ideas para tus reels» (RF-07a m-25119467, RF-07b
m-25119482; epic m-24872324, `docs/epica-filtrado-reels.md`).

Deivid's flow of 2026-11-27:

1. The entry — the bar's `telescope` (`bar_button`), the narrow bar's «Filtros» panel and
   the «Aún no elegiste a tus competidores» notice (`entry_button`) — opens a drawer of the
   system (`ui.drawer`, fixed head and foot, §5.8) with the filters only: «Canal»,
   «Seguidores», «Lugar» (Todas / Tu país / Locales), «Vistas por video» and «Interacción»
   (the same `q-reels-option` radio rows as the «Filtros» sheet), a line with how many
   reads it may use, and «Listo».
2. «Listo» turns the screen's list into `new_accounts_view`: one reel card per account the
   business does not follow (`creators.discover_accounts`, ordered by views), with
   «Seguir como inspiración» / «Seguir como competidor» — the owner's press, the only
   write; the account leaves the view. A line over the cards says what is on screen and
   «Volver a tus inspiraciones» goes back.
3. The reels Qualify keeps (`public_reels`) show for free. For the first
   `vm.BRING_LIMIT` accounts with none, «Listo» brings them — 1 read each, paid once per
   account for every business, inside the business's 150/600 (`creators.account_reels`)
   — painting each card as it arrives, under a `progress_panel`. A cap reached stops it:
   what is on screen stays and the cap says so. An account whose read fails is not shown.
4. Under 8 accounts (`FEW_RESULTS`), RF-07b's «Buscar más cuentas en TikTok».

Kept apart from `discover_reels.py`: this module owns its state; the screen mounts
`discover_accounts_drawers` once, places the entries, and shows `new_accounts_view` in
place of its list while `DiscoverAccountsState.showing`.
"""

from __future__ import annotations

import asyncio
import logging
import time
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

import reflex as rx
from qualify_api.referentes import competitors as competitors_state

from . import discover_accounts_provider as provider
from . import discover_accounts_vm as vm
from .auth_state import AuthState
from .creative_provider import default_brand_id
from .fresh_mark import fresh_mark, mark_field
from .tenant import tenant_uuid
from .ui import callout, drawer, loading_spinner, progress_panel, skeleton_card
from .ui import card as ui_card
from .ui import tokens as T

logger = logging.getLogger(__name__)

#: The entry buttons; the drawer gives the focus back to the one that opened it.
ENTRY_ID = "discover-accounts"
ENTRY_EMPTY_ID = "discover-accounts-empty"
ENTRY_CHIP_ID = "discover-accounts-chip"
#: The entry's icon (lucide): not used elsewhere in the app, and apart from the search's
#: `radar` and «Quitar filtros»' `rotate-ccw` — it looks further, it does not search.
ENTRY_ICON = "telescope"
#: The wide bar's words: shown from `discover_reels.DISCOVER_WORDS_FROM_PX` of bar.
BAR_WORDS_CLASS = "q-reels-bar__discover-words"
#: The drawer's own break (assets/qualify.css, `.q-drawer` at 640 px): a phone gets the
#: sheet from the bottom.
PHONE_QUERY = "window.matchMedia('(max-width: 640px)').matches"
_TARGET = "44px"
#: Two buttons side by side from 2 × 12 rem, else stacked (a grid, never a wrapped row).
_PAIR_COLUMNS = "repeat(auto-fit, minmax(min(100%, 12rem), 1fr))"
#: The view's line and its way back: side by side when they fit, else stacked.
_NOTICE_COLUMNS = "repeat(auto-fit, minmax(min(100%, 16rem), 1fr))"


class DiscoverAccountsState(rx.State):
    """The drawer's filters and the screen's view of new accounts. Held in memory only —
    never in the browser's storage — and reset on logout and on a business switch
    (`auth_state.business_state_classes`)."""

    drawer_open: bool = False
    bottom: bool = False
    f_network: str = ""
    f_followers: str = ""
    f_place: str = ""
    f_views: str = ""
    f_engagement: str = ""
    #: «Lugar»'s options for this business («Tu país» / «Locales» only when known).
    place_options: list[dict[str, str]] = [{"value": "", "label": "Todas"}]
    #: The screen shows the new accounts' cards instead of its list.
    showing: bool = False
    #: The reels screen's side when «Listo» opened the view (`referente` / `competencia`):
    #: «Volver a tus …» names it and goes back to it (ux-designer, 2026-11-30).
    opened_side: str = ""
    #: One card per account (`vm.new_account_card`), in the view's order.
    cards: list[dict[str, str]] = []
    #: How many accounts match the filters (RF-07b's offer reads it).
    total: int = 0
    #: The free read in flight (skeletons) and its failure.
    loading: bool = False
    load_error: str = ""
    #: The reels being brought: how many accounts so far, of how many.
    bringing: bool = False
    bring_done: int = 0
    bring_total: int = 0
    #: The business's cap, when it stopped the bringing.
    cap_text: str = ""
    #: The business has no rubro: the view shows nothing (never another rubro's reels).
    missing_rubro: bool = False
    #: The account being followed ("" none); a follow that failed says it in a toast.
    follow_busy: str = ""
    #: Under the cards (RF-07b): `vm.SEARCH_*`, its sentence and tone.
    search_mode: str = ""
    search_text: str = ""
    search_tone: str = "info"
    searching: bool = False
    answer_text: str = ""
    answer_tone: str = "info"

    _tenant: str = ""
    _brand: str = ""
    _load_id: int = mark_field()
    _order: list[str] = []
    _search_cap: str = ""
    _ctx_rubro: str = ""
    _ctx_city: str = ""
    _ctx_country: str = ""
    _ctx_brand: str = ""
    _keep_answer: bool = False
    #: RF-07a: the review of the account just followed — its key, where it stands
    #: (`competitors.STATE_*`, or "slow"), the sentence over the list and its tone.
    followed_key: str = ""
    followed_state: str = ""
    followed_text: str = ""
    followed_tone: str = "info"
    _followed_since: float = 0.0
    #: Its reels already kept (free), shown while the review runs (Deivid, 2026-11-27).
    followed_cards: list[dict[str, str]] = []

    @rx.var
    def followed_pending(self) -> bool:
        """The review of the account just followed is still in line or running."""
        return self.followed_state in (competitors_state.STATE_READING, "slow")

    @rx.var
    def followed_ended(self) -> bool:
        """The review ended with something to say (none fits, no reel, a limit, a
        failure): the notice stays over the list, never under an empty state."""
        return self.followed_state not in (
            "",
            competitors_state.STATE_READING,
            "slow",
        ) and bool(self.followed_text)

    @rx.event
    def forget_followed(self) -> None:
        """The owner left the account's own list: its review's notice goes too."""
        self.followed_key = self.followed_state = self.followed_text = ""
        self.followed_cards = []

    # -- the filters ----------------------------------------------------------------------

    def _choice(self) -> vm.AccountsChoice:
        return vm.AccountsChoice(
            network=self.f_network,
            followers=self.f_followers,
            place=self.f_place,
            views=self.f_views,
            engagement=self.f_engagement,
        )

    def _set_choice(self, choice: vm.AccountsChoice) -> None:
        self.f_network = choice.network
        self.f_followers = choice.followers
        self.f_place = choice.place
        self.f_views = choice.views
        self.f_engagement = choice.engagement

    def _context(self) -> vm.SearchContext:
        return vm.SearchContext(self._ctx_rubro, self._ctx_city, self._ctx_country)

    def _offer(self) -> None:
        offer = vm.search_offer(
            total=self.total,
            choice=self._choice(),
            context=self._context(),
            cap_text=self._search_cap,
        )
        self.search_mode, self.search_text, self.search_tone = offer.mode, offer.text, offer.tone

    @rx.var
    def filters_on(self) -> bool:
        return self._choice().active > 0

    @rx.var
    def bring_percent(self) -> int:
        return vm.bringing_percent(self.bring_done, self.bring_total)

    @rx.var
    def bring_title(self) -> str:
        return vm.bringing_title(self.bring_done, self.bring_total)

    @rx.var
    def search_label(self) -> str:
        return vm.SEARCH_BUSY if self.searching else vm.SEARCH_BUTTON

    # -- the drawer -----------------------------------------------------------------------

    @rx.event
    def open_drawer(self, bottom: Any = False) -> Any:
        """The entry: the filters' drawer from the right, or from the bottom on a phone
        (`bottom`, the answer of `PHONE_QUERY`). Opening reads what «Lugar» offers (free)."""
        self.bottom = bottom is True
        self.drawer_open = True
        return DiscoverAccountsState.prepare

    @rx.event
    def drawer_changed(self, is_open: bool) -> None:
        if not is_open:
            self.drawer_open = False

    @rx.event
    def set_filter(self, axis: str, value: str) -> None:
        """One choice in a group: it applies at «Listo»."""
        self._set_choice(vm.set_axis(self._choice(), axis, value))

    @rx.event
    def reset_filters(self) -> None:
        self._set_choice(vm.NO_CHOICE)

    @rx.event
    def done(self) -> Any:
        """«Listo»: the screen shows the new accounts' cards with these filters."""
        self.drawer_open = False
        self.showing = True
        self._load_id = fresh_mark()  # whatever was in flight no longer paints
        # RF-10: a bar control — this view takes the place of «Comparar cuentas» too
        from .account_compare_view import AccountCompareState  # it imports the screen

        return [AccountCompareState.hide, DiscoverAccountsState.show_new]

    @rx.event
    def hide(self) -> None:
        """A bar control was used over the view: it closes (a bringing in flight stops)
        and the screen's list comes back with the change applied."""
        if not self.showing:
            return
        self.showing = False
        self._load_id = fresh_mark()
        self._clear_view()

    @rx.event
    def leave(self) -> Any:
        """«Volver a tus inspiraciones / competidores»: the screen's list again, on the side
        the view was opened from. A bringing in flight stops at its next account (what it
        paid stays kept)."""
        self.showing = False
        self._load_id = fresh_mark()
        self._clear_view()
        from .discover_reels import DiscoverReelsState  # the screen imports this module

        return DiscoverReelsState.show_side(self.opened_side)

    def _clear_view(self) -> None:
        self.cards = []
        self._order = []
        self.total = 0
        self.loading = False
        self.load_error = ""
        self.bringing = False
        self.bring_done = 0
        self.bring_total = 0
        self.cap_text = ""
        self.missing_rubro = False
        self.search_mode = ""
        if not self._keep_answer:
            self.answer_text = ""
        self._keep_answer = False

    def _forget(self) -> None:
        self._set_choice(vm.NO_CHOICE)
        self._clear_view()
        self.showing = False
        self._tenant = ""
        self._brand = ""
        self._search_cap = ""
        self._ctx_brand = ""
        self.place_options = vm.place_options(vm.SearchContext())
        self.followed_key = self.followed_state = self.followed_text = ""
        self.followed_cards = []

    async def _context_for(
        self, tenant_id: UUID, brand_text: str, *, fresh: bool = False
    ) -> tuple[UUID, vm.SearchContext, bool]:
        """Outside the lock: the brand, and the business's place and rubro (read once per
        brand; `fresh` reads them again — «Listo» does, so a category just chosen in the
        Brand Kit filters at once). The bool says whether the context was read now."""
        brand_id = (
            UUID(brand_text) if brand_text else await asyncio.to_thread(default_brand_id, tenant_id)
        )
        if brand_id is None:
            raise LookupError("the business has no brand yet")
        if not fresh and self._ctx_brand == str(brand_id):
            return brand_id, self._context(), False
        context = await asyncio.to_thread(provider.search_context, tenant_id, brand_id)
        return brand_id, context, True

    def _keep_context(self, brand_id: UUID, context: vm.SearchContext) -> None:
        self._brand = str(brand_id)
        self._ctx_rubro, self._ctx_city, self._ctx_country = (
            context.rubro,
            context.city,
            context.country_code,
        )
        self._ctx_brand = str(brand_id)
        self.place_options = vm.place_options(context)
        # «Locales» of a business with no city (any more) filters nothing
        self.f_place = vm.sanitized(self._choice(), context).place

    @rx.event(background=True)
    async def prepare(self) -> None:
        """What «Lugar» offers this business (its country and city) — free."""
        async with self:
            target = await _target(self)
        if target is None:
            return
        tenant_id, brand_text = target
        try:
            # read again: a city or country changed in this session shows in «Lugar»
            brand_id, context, _ = await self._context_for(tenant_id, brand_text, fresh=True)
        except Exception as exc:  # noqa: BLE001 — «Lugar» keeps «Todas»; «Listo» says it
            logger.warning("business place unreadable: %s: %s", type(exc).__name__, exc)
            return
        async with self:
            auth = await self.get_state(AuthState)
            if str(tenant_id) == auth.session_tenant_id:
                self._keep_context(brand_id, context)

    # -- the view (free read, then the reels brought) -------------------------------------

    @rx.event(background=True)
    async def show_new(self) -> None:
        """The new accounts' cards: the list (`creators.discover_accounts`) and the reels
        Qualify keeps of them — free — then, for the first `vm.BRING_LIMIT` accounts with
        none, their latest page, one at a time, paid once per account inside the
        business's cap (`creators.account_reels`), each card painted as it arrives. Only
        for the business logged in now, with the owner's id; leaving stops it."""
        async with self:
            target = await _target(self)
            if target is None:
                return
            tenant_id, brand_text = target
            self._load_id = fresh_mark()
            load_id = self._load_id
            self._clear_view()
            self.loading = True
            choice = self._choice()
            auth = await self.get_state(AuthState)
            user_id = tenant_uuid(auth._session_user_id) if auth._session_user_id else None
            from .discover_reels import DiscoverReelsState  # the screen imports this module

            reels = await self.get_state(DiscoverReelsState)
            self.opened_side = str(getattr(reels, "filter_kind", "") or "")
        now = datetime.now(UTC)
        try:
            brand_id, context, _ = await self._context_for(tenant_id, brand_text, fresh=True)
            if context.rubro not in vm.RUBRO_KEYS:
                async with self:
                    if await _still_mine(self, load_id, tenant_id):
                        self._keep_context(brand_id, context)
                        self.loading = False
                        self.missing_rubro = True
                return
            shown = await asyncio.to_thread(
                provider.page, tenant_id, brand_id, choice.to_filters(context)
            )
            kept = await asyncio.to_thread(
                provider.kept_reels, tenant_id, [a.key for a in shown.accounts], now=now
            )
            search_cap = (
                await asyncio.to_thread(provider.budget_cap_text, tenant_id)
                if shown.few_results
                else ""
            )
        except Exception as exc:  # noqa: BLE001 — the view says it, the log keeps why
            logger.warning("new accounts unreadable: %s: %s", type(exc).__name__, exc)
            async with self:
                if self._load_id == load_id:
                    self.loading = False
                    self.load_error = vm.LOAD_ERROR
            return
        wanted = vm.to_bring(shown.accounts, kept) if user_id is not None else []
        # a candidate whose kept reels do not name the rubro never shows (round 10)
        cards = [
            card
            for a in shown.accounts
            if vm.shown_after_bring(a, kept.get(a.key, []), context.rubro, now=now)
            and (card := vm.new_account_card(a, kept.get(a.key, []), now=now)) is not None
        ]
        # m-25205412: a reel whose video is kept in R2 plays that copy (one free read)
        cards = await asyncio.to_thread(provider.with_stored_videos, tenant_id, cards)
        async with self:
            if not await _still_mine(self, load_id, tenant_id):
                return
            self._keep_context(brand_id, context)
            self._search_cap = search_cap
            self._order = [vm.account_key(*a.key) for a in shown.accounts]
            self.cards = cards
            self.total = shown.total
            self.loading = False
            self.bring_total = len(wanted)
            self.bring_done = 0
            self.bringing = bool(wanted)
            self._offer()
        for account in wanted:
            async with self:
                if not await _still_mine(self, load_id, tenant_id):
                    return
                # followed meanwhile: its card left the view, its read is not paid
                followed = vm.account_key(*account.key) not in self._order
            if followed:
                continue
            try:
                outcome, renewal = await asyncio.to_thread(
                    provider.bring_reels, tenant_id, brand_id, user_id, *account.key
                )
            except Exception as exc:  # noqa: BLE001 — that account is not shown
                logger.warning("account reels not brought: %s: %s", type(exc).__name__, exc)
                outcome, renewal = None, ""
            async with self:
                if not await _still_mine(self, load_id, tenant_id):
                    return
                self.bring_done += 1
                if outcome is None:
                    continue
                cap = vm.cap_notice(outcome.status, renewal=renewal)
                if cap:
                    self.cap_text = cap
                    break
                # round 10: a candidate only a search term named shows only if its reels
                # name the rubro — judged now that they are here
                if not vm.shown_after_bring(account, outcome.reels, context.rubro, now=now):
                    continue
                card = vm.new_account_card(account, outcome.reels, now=now)
            if card is None:
                continue
            # m-25205412: the cards that arrive late read the R2 copy like the first ones
            (card,) = await asyncio.to_thread(provider.with_stored_videos, tenant_id, [card])
            async with self:
                if not await _still_mine(self, load_id, tenant_id):
                    return
                if card["account_key"] in self._order:
                    order = {k: i for i, k in enumerate(self._order)}
                    self.cards = sorted(
                        [*self.cards, card], key=lambda c: order.get(c["account_key"], 0)
                    )
        async with self:
            if self._load_id == load_id:
                self.bringing = False

    # -- the owner's presses ---------------------------------------------------------------

    @rx.event(background=True)
    async def follow(self, key: str, label: str) -> Any:
        """«Seguir como inspiración» (`referente`) / «Seguir como competidor»
        (`competencia`) on a card: the owner's press, the only write — for the business
        logged in NOW, with the owner's id. Then the view closes and the screen shows the
        account's side with «Cuenta» = that account alone (free reads)."""
        async with self:
            if self.follow_busy or self.searching:
                return None
            auth = await self.get_state(AuthState)
            tenant_id = tenant_uuid(self._tenant) if self._tenant else None
            user_id = tenant_uuid(auth._session_user_id) if auth._session_user_id else None
            if tenant_id is None or not self._brand or str(tenant_id) != auth.session_tenant_id:
                return None
            if user_id is None:
                return rx.toast.error(vm.FOLLOW_FAILED)
            try:
                network, handle = vm.follow_target(key, label, self.cards)
            except ValueError:
                return None
            brand_id = UUID(self._brand)
            self.follow_busy = key
        try:
            result = await asyncio.to_thread(
                provider.follow, tenant_id, brand_id, user_id, network, handle, label
            )
        except Exception as exc:  # noqa: BLE001 — the toast says it, the log keeps why
            logger.warning("account not followed: %s: %s", type(exc).__name__, exc)
            async with self:
                self.follow_busy = ""
            return rx.toast.error(vm.FOLLOW_FAILED)
        async with self:
            self.follow_busy = ""
            if self._tenant != str(tenant_id) or self._brand != str(brand_id):
                return None
            # Deivid, 2026-11-27: the owner goes to the account's side, «Cuenta» = it alone;
            # the view of new accounts closes (a bringing in flight stops)
            self.showing = False
            self._load_id = fresh_mark()
            self._clear_view()
        text = vm.followed_text(label, f"@{handle}", created=result.created)
        return [
            rx.toast.success(text),
            *_screen_on(key, label),
            DiscoverAccountsState.review_followed(key),
        ]

    # -- the review of the account just followed (RF-07a) ----------------------------

    @rx.event(background=True)
    async def review_followed(self, key: str) -> Any:
        """Queue the review of the account just followed — the RF-05 read of one account
        (`competitors.read_now`), once a day, inside the business's cap; the reels-worker
        pays, reusing a read fresh under the runs' rule — and follow it on the screen."""
        pair = vm.parse_key(key)
        async with self:
            tenant_id = tenant_uuid(self._tenant) if self._tenant else None
            auth = await self.get_state(AuthState)
            if (
                pair is None
                or tenant_id is None
                or not self._brand
                or str(tenant_id) != auth.session_tenant_id
            ):
                return None
            brand_id = UUID(self._brand)
            self.followed_key = key
            self.followed_state = competitors_state.STATE_READING
            self.followed_text, self.followed_tone = vm.FOLLOWED_READING, "info"
            self._followed_since = time.time()
            self.followed_cards = []
        # its reels already kept show while it is reviewed (one Postgres read, free)
        try:
            kept = await asyncio.to_thread(provider.kept_reels, tenant_id, [pair])
            shown = vm.followed_cards(kept.get(pair, []), now=datetime.now(UTC))
            # m-25205412: a reel whose video is kept in R2 plays that copy
            shown = await asyncio.to_thread(provider.with_stored_videos, tenant_id, shown)
        except Exception as exc:  # noqa: BLE001 — only the notice shows then
            logger.warning("followed account reels unreadable: %s", type(exc).__name__)
            shown = []
        async with self:
            if self.followed_key != key:
                return None
            # a review already ended (its list read again) keeps no kept reels
            if self.followed_state in (competitors_state.STATE_READING, "slow"):
                self.followed_cards = shown
        try:
            answer = await asyncio.to_thread(provider.read_followed, tenant_id, brand_id, *pair)
        except Exception as exc:  # noqa: BLE001 — the notice says it, the log keeps why
            logger.warning("followed account not queued: %s: %s", type(exc).__name__, exc)
            answer = provider.FollowedRead(
                competitors_state.STATE_FAILED, competitors_state.FAILED_TEXT
            )
        async with self:
            if self.followed_key != key:
                return None
            return self._paint_followed(answer)

    def _paint_followed(self, answer: Any) -> Any:
        """The notice for where the review stands; when it ended, the list is read again."""
        state = answer.state
        if state == competitors_state.STATE_NOT_COMPETITOR:
            self.followed_key = self.followed_state = self.followed_text = ""
            self.followed_cards = []
            return None
        if state == competitors_state.STATE_READING:
            if time.time() - self._followed_since > vm.FOLLOWED_PATIENCE_SECONDS:
                self.followed_state = "slow"
                self.followed_text, self.followed_tone = vm.FOLLOWED_SLOW, "info"
            return None
        self.followed_state = state
        # the review ended: the list read again takes the kept reels' place
        self.followed_cards = []
        if state == competitors_state.STATE_DONE:
            reason = getattr(answer, "empty_reason", "")
            if answer.ideas:
                self.followed_text = ""
            elif reason == provider.READ_FAILED:
                self.followed_text = competitors_state.FAILED_TEXT
                self.followed_tone = "error"
            elif reason == provider.NO_REELS:
                self.followed_text, self.followed_tone = vm.FOLLOWED_NO_REELS, "info"
            else:
                self.followed_text, self.followed_tone = vm.FOLLOWED_NONE, "info"
        elif state == competitors_state.STATE_LIMIT:
            self.followed_text, self.followed_tone = answer.message, "warn"
        else:
            self.followed_text, self.followed_tone = answer.message, "error"
        from .discover_reels import DiscoverReelsState  # the screen imports this module

        return DiscoverReelsState.refilter

    @rx.event(background=True)
    async def watch_followed(self, _shown: str = "") -> Any:
        """The review's browser clock, while it is in line or running: look again (free)."""
        async with self:
            key = self.followed_key
            tenant_id = tenant_uuid(self._tenant) if self._tenant else None
            if not key or tenant_id is None or not self._brand:
                return None
            if self.followed_state not in (competitors_state.STATE_READING, "slow"):
                return None
            brand_id = UUID(self._brand)
        pair = vm.parse_key(key)
        if pair is None:
            return None
        try:
            answer = await asyncio.to_thread(
                provider.followed_read_state, tenant_id, brand_id, *pair
            )
        except Exception as exc:  # noqa: BLE001 — the next tick looks again
            logger.warning("followed account review unreadable: %s", type(exc).__name__)
            return None
        if answer is None:
            return None
        async with self:
            if self.followed_key != key:
                return None
            return self._paint_followed(answer)

    @rx.event(background=True)
    async def search_more(self) -> Any:
        """«Buscar más cuentas en TikTok» (RF-07b): the owner's press, paid through the
        metered gate inside the search's own 50/200 and the business's 150/600, and only
        while the view offers it (fewer than 8 accounts, TikTok, budget left). The view is
        read again after it."""
        async with self:
            if (
                self.searching
                or self.follow_busy
                or self.loading
                or self.bringing
                or self.search_mode != vm.SEARCH_OFFER
            ):
                return None
            auth = await self.get_state(AuthState)
            tenant_id = tenant_uuid(self._tenant) if self._tenant else None
            user_id = tenant_uuid(auth._session_user_id) if auth._session_user_id else None
            if (
                tenant_id is None
                or user_id is None
                or not self._brand
                or str(tenant_id) != auth.session_tenant_id
            ):
                return None
            brand_id = UUID(self._brand)
            choice = self._choice()
            context = self._context()
            before = self.total
            self.searching = True
            self.answer_text = ""
        try:
            outcome = await asyncio.to_thread(
                provider.search_more, tenant_id, brand_id, user_id, choice, context
            )
        except Exception as exc:  # noqa: BLE001 — the view says it, the log keeps why
            logger.warning("accounts search failed: %s: %s", type(exc).__name__, exc)
            async with self:
                self.searching = False
                self.answer_text, self.answer_tone = vm.UNAVAILABLE_TEXT, "error"
            return None
        after = outcome.page.total if outcome.page is not None else None
        answer = vm.after_search(
            outcome.status,
            outcome.message,
            before=before,
            after=after,
            place_chosen=bool(choice.place),
        )
        async with self:
            self.searching = False
            if outcome.status in ("daily_cap", "monthly_cap") and outcome.message:
                self._search_cap = outcome.message
                self._offer()
            text, tone = answer.text, answer.tone
        found = outcome.status in ("searched", "cached") and after is not None and after > before
        async with self:
            self.answer_text, self.answer_tone = text, tone
            if not found:
                return None
            # the accounts found join the view: read it again (and bring their reels),
            # keeping the search's sentence on it
            self._keep_answer = True
        return DiscoverAccountsState.show_new


async def _target(state: Any) -> tuple[UUID, str] | None:
    """Inside `async with state`: the business logged in now (another one: nothing of
    the previous stays) and the brand known for it ("" until read)."""
    auth = await state.get_state(AuthState)
    tenant_id = tenant_uuid(auth.session_tenant_id) if auth.session_tenant_id else None
    if tenant_id is None:
        state._forget()
        return None
    if state._tenant != str(tenant_id):
        state._forget()
        state._tenant = str(tenant_id)
    return tenant_id, state._brand


async def _still_mine(state: Any, load_id: int, tenant_id: UUID) -> bool:
    """Inside `async with state`: the read is the live one, for the business still logged
    in (the session's id on the right: `test_auth_state`'s writer guard)."""
    auth = await state.get_state(AuthState)
    return state._load_id == load_id and state.showing and str(tenant_id) == auth.session_tenant_id


def _screen_on(key: str, label: str) -> list[Any]:
    """The screen on the followed account (free reads): its competitors read again, and
    its list on the account's side with «Cuenta» = that account alone."""
    from .discover_reels import DiscoverReelsState  # the screen imports this module

    return [DiscoverReelsState.refresh_competitors, DiscoverReelsState.show_followed(key, label)]


# --------------------------------------------------------------------------------------
# view
# --------------------------------------------------------------------------------------

S = DiscoverAccountsState

_STATE_VALUE = {
    vm.AXIS_NETWORK: lambda: S.f_network,
    vm.AXIS_FOLLOWERS: lambda: S.f_followers,
    vm.AXIS_PLACE: lambda: S.f_place,
    vm.AXIS_VIEWS: lambda: S.f_views,
    vm.AXIS_ENGAGEMENT: lambda: S.f_engagement,
}


#: The browser remembers which control opened the drawer, so its focus goes back there.
_OPENER = "window.__qDiscoverOpener"


def open_event(return_to: str = "") -> list[Any]:
    """Open the drawer from the side that fits the screen (`PHONE_QUERY`); when it closes,
    the focus goes back to `return_to` (the button pressed, or the one that stays on
    screen when that button lived in a panel that closed)."""
    remember = rx.call_script(f"{_OPENER} = '{return_to}';")
    return [remember, rx.call_script(PHONE_QUERY, callback=S.open_drawer)]


def entry_button(
    *,
    id: str = ENTRY_ID,
    before: list[Any] | None = None,
    full: bool = False,
    return_to: str = "",
) -> rx.Component:
    """«Descubrir cuentas nuevas» with its words: a `soft` button of the skin, 44 px — in
    the no-competitors notice (the bar has `bar_button`). `before`: events of the place it
    sits in that run first (one drawer at a time, §5.8). `full`: the whole width of its
    cell. `return_to`: where the focus goes when the drawer closes (by default, this
    button)."""
    return rx.button(
        rx.icon(ENTRY_ICON, size=T.ICON_SM, aria_hidden="true"),
        vm.ENTRY_LABEL,
        type="button",
        id=id,
        variant="soft",
        size="2",
        min_height=_TARGET,
        margin="0",
        white_space="nowrap",
        flex_shrink="0",
        aria_haspopup="dialog",
        on_click=[*(before or []), *open_event(return_to or id)],
        **({"width": "100%"} if full else {}),
    )


def bar_button(*, narrow: bool = False) -> rx.Component:
    """«Descubrir cuentas nuevas» on the reels bar, right after the side button, on both
    sides and at every width (Deivid, 2026-11-27): on the wide row a `surface` button of
    the skin, 44 px, like the search button — its icon only until the bar has room for its
    words (`BAR_WORDS_CLASS`); on the narrow row (`narrow`) the 44 px square of its icon,
    like the search icon beside it. Its words always in `aria-label` and `title`."""
    if narrow:
        return rx.icon_button(
            rx.icon(ENTRY_ICON, size=T.ICON_SM, aria_hidden="true"),
            type="button",
            id=ENTRY_CHIP_ID,
            variant="surface",
            size="2",
            min_height=_TARGET,
            min_width=_TARGET,
            margin="0",
            flex="0 0 auto",
            aria_label=vm.ENTRY_LABEL,
            title=vm.ENTRY_LABEL,
            aria_haspopup="dialog",
            on_click=open_event(ENTRY_CHIP_ID),
        )
    return rx.button(
        rx.icon(ENTRY_ICON, size=T.ICON_SM, aria_hidden="true"),
        rx.text(
            vm.ENTRY_LABEL,
            as_="span",
            class_name=BAR_WORDS_CLASS,
            min_width="0",
            white_space="nowrap",
            overflow="hidden",
            text_overflow="ellipsis",
        ),
        type="button",
        id=ENTRY_ID,
        variant="surface",
        size="2",
        min_height=_TARGET,
        min_width=_TARGET,
        max_width="100%",
        margin="0",
        flex_shrink="0",
        overflow="hidden",
        padding_left="0.625rem",
        padding_right="0.625rem",
        aria_label=vm.ENTRY_LABEL,
        title=vm.ENTRY_LABEL,
        aria_haspopup="dialog",
        on_click=open_event(ENTRY_ID),
    )


def actions_pair(first: rx.Component, second: rx.Component) -> rx.Component:
    """Two buttons that share a line when it holds both, else one per line — each the
    full width of its cell, so neither is ever alone on a half-empty line."""
    return rx.box(
        first,
        second,
        display="grid",
        grid_template_columns=_PAIR_COLUMNS,
        gap="0.5rem",
        width="100%",
        max_width="30rem",
    )


def _option_row(*args: Any, **kwargs: Any) -> rx.Component:
    """The screen's option row (`q-reels-option`, a 44 px radio with its mark always
    drawn) — the very same one as the «Filtros» sheet."""
    from .discover_reels import _option_row as screen_row  # the screen imports this module

    return screen_row(*args, **kwargs)


def _group(axis: str) -> rx.Component:
    """One filter in the drawer: its name (and a hint where the word alone does not say
    it) over its radio rows."""
    current = _STATE_VALUE[axis]()
    rows: list[rx.Component] = (
        # «Lugar» depends on the business (its country, its city): a state list
        [
            rx.foreach(
                S.place_options,
                lambda option: _option_row(
                    option["label"].to(str),
                    current == option["value"].to(str),
                    S.set_filter(axis, option["value"].to(str)),
                    role="radio",
                ),
            )
        ]
        if axis == vm.AXIS_PLACE
        else [
            _option_row(
                option["label"],
                current == option["value"],
                S.set_filter(axis, option["value"]),
                role="radio",
            )
            for option in vm.group_options(axis)
        ]
    )
    hint = vm.AXIS_HINTS.get(axis)
    return rx.vstack(
        rx.text(vm.AXIS_LABELS[axis], size="2", weight="medium", as_="div", padding_x="0.75rem"),
        *(
            [rx.text(hint, size="1", color=T.TEXT_MUTED, as_="div", padding_x="0.75rem")]
            if hint
            else []
        ),
        rx.flex(
            *rows,
            direction="column",
            spacing="1",
            width="100%",
            role="radiogroup",
            aria_label=vm.AXIS_LABELS[axis],
        ),
        spacing="1",
        width="100%",
        align_items="stretch",
    )


def _body() -> rx.Component:
    """The drawer's body: the filters only."""
    return rx.vstack(
        *(_group(axis) for axis in vm.AXES),
        spacing="5",
        width="100%",
        align_items="stretch",
    )


def _foot() -> rx.Component:
    """What «Listo» may use, on one line, over «Quitar filtros» (while one is on) and
    «Listo» — the «Filtros» sheet's foot."""
    reset = rx.cond(
        S.filters_on,
        rx.button(
            rx.icon("rotate-ccw", size=T.ICON_SM, aria_hidden="true"),
            vm.RESET_LABEL,
            type="button",
            variant="ghost",
            size="3",
            min_height=_TARGET,
            margin="0",
            on_click=S.reset_filters,
        ),
    )
    return rx.vstack(
        rx.text(vm.READS_NOTE, size="2", color=T.TEXT_MUTED),
        rx.hstack(
            reset,
            rx.spacer(),
            rx.button(
                vm.DONE_LABEL,
                type="button",
                size="3",
                min_height=_TARGET,
                on_click=S.done,
            ),
            width="100%",
            align="center",
        ),
        spacing="2",
        width="100%",
    )


def _focus_script(ids: tuple[str, ...]) -> str:
    """Focus the control that opened the drawer (`_OPENER`), else the first of `ids` on
    screen."""
    listed = ", ".join(f"'{i}'" for i in ids)
    return (
        "window.setTimeout(function () {"
        f" var ids = [{_OPENER} || '', {listed}];"
        " for (var i = 0; i < ids.length; i++) {"
        "  var b = document.getElementById(ids[i]);"
        "  if (b && b.offsetParent !== null) { b.focus(); return; }"
        " }"
        "}, 0);"
    )


def discover_accounts_drawers(*, return_focus: tuple[str, ...] = ()) -> rx.Component:
    """The filters' drawer, mounted once on the screen: from the right on a desktop, from
    the bottom on a phone. When it closes the focus goes back to the control that opened
    it (else the first of the entries and `return_focus` on screen)."""
    script = _focus_script((ENTRY_ID, ENTRY_CHIP_ID, ENTRY_EMPTY_ID, *return_focus))

    def one(bottom: bool) -> rx.Component:
        return drawer(
            _body(),
            open=S.drawer_open & (S.bottom if bottom else ~S.bottom),
            on_open_change=S.drawer_changed,
            title=vm.ENTRY_LABEL,
            description=vm.DESCRIPTION,
            footer=_foot(),
            side="bottom" if bottom else "right",
            on_close_auto_focus=rx.call_script(script).prevent_default,
        )

    return rx.fragment(one(False), one(True))


# -- the screen's view of new accounts ----------------------------------------------------


def _follow_button(card: rx.Var[dict[str, str]], label: str) -> rx.Component:
    key = card["account_key"].to(str)
    busy = S.follow_busy == key
    words = vm.FOLLOW_COMPETITOR if label == "competencia" else vm.FOLLOW_INSPIRATION
    name = card["competitor_label" if label == "competencia" else "inspiration_label"].to(str)
    return rx.button(
        rx.cond(busy, rx.box(loading_spinner("sm"), aria_hidden="true", display="inline-flex")),
        words,
        type="button",
        variant="soft" if label == "referente" else "surface",
        size="2",
        width="100%",
        min_height=_TARGET,
        height="auto",
        margin="0",
        white_space="normal",
        on_click=S.follow(key, label),
        disabled=(S.follow_busy != "") | S.searching,
        aria_busy=rx.cond(busy, "true", "false"),
        aria_label=name,
    )


def _card(card: rx.Var[dict[str, str]]) -> rx.Component:
    """One new account: its most viewed reel in the screen's own media block (cover,
    playing in place — `discover_reels._reel_media`), who and how many views, what is
    known of the account in plain lines, and the two follow buttons (side by side when
    they fit, else one per line, each the full width)."""
    from .discover_reels import _reel_media  # the screen imports this module

    facts = card["facts"].to(str)
    reach = card["reach"].to(str)
    return ui_card(
        rx.vstack(
            _reel_media(card),
            rx.hstack(
                rx.text(card["handle"], size="2", weight="bold", class_name="q-dr-ellipsis"),
                rx.spacer(),
                rx.text(card["age"], size="1", color=T.TEXT_MUTED, white_space="nowrap"),
                spacing="2",
                align="center",
                width="100%",
            ),
            rx.text(card["views"], " vistas", size="3", weight="medium"),
            rx.cond(facts != "", rx.text(facts, size="2", color=T.TEXT_MUTED)),
            rx.cond(reach != "", rx.text(reach, size="2", color=T.TEXT_MUTED)),
            rx.box(
                _follow_button(card, "referente"),
                _follow_button(card, "competencia"),
                display="grid",
                grid_template_columns=_PAIR_COLUMNS,
                gap="0.5rem",
                width="100%",
                padding_top="0.25rem",
            ),
            spacing="2",
            width="100%",
            align_items="stretch",
        ),
        padding="0.6rem",
        width="100%",
        class_name="q-dr-card",
        role="listitem",
        key=card["key"],
    )


def _notice_line() -> rx.Component:
    """What is on screen, and the way back — side by side when they fit, else the
    button under the sentence, the full width (never a lone chip of the bar)."""
    return rx.box(
        # centred in its column: under the full-width button on a phone, beside it on a
        # wide screen — the two halves read as one balanced line (Deivid, 2026-11-27)
        rx.text(vm.VIEW_NOTICE, size="2", align_self="center", text_align="center"),
        rx.button(
            rx.icon("arrow-left", size=T.ICON_SM, aria_hidden="true"),
            rx.cond(S.opened_side == "competencia", vm.BACK_TO_COMPETITORS, vm.BACK_LABEL),
            type="button",
            variant="soft",
            size="2",
            width="100%",
            min_height=_TARGET,
            margin="0",
            on_click=S.leave,
        ),
        display="grid",
        grid_template_columns=_NOTICE_COLUMNS,
        gap="0.5rem",
        align_items="center",
        width="100%",
        background=T.CARD_BG,
        border_radius=T.RADIUS_CARD,
        padding="0.5rem 0.75rem",
        box_sizing="border-box",
    )


def _search_block() -> rx.Component:
    """RF-07b under the cards: with fewer than 8 accounts, the question over the button,
    the full width; or why there is none (Instagram, the budget spent, no rubro)."""
    offer = rx.vstack(
        rx.text(S.search_text, size="2"),
        rx.text(vm.SEARCH_READS_NOTE, size="2", color=T.TEXT_MUTED),
        rx.button(
            rx.cond(
                S.searching,
                rx.box(loading_spinner("sm"), aria_hidden="true", display="inline-flex"),
                rx.icon("search", size=T.ICON_SM, aria_hidden="true"),
            ),
            S.search_label,
            type="button",
            variant="solid",
            size="2",
            width="100%",
            min_height=_TARGET,
            margin="0",
            on_click=S.search_more,
            aria_disabled=rx.cond(S.searching, "true", "false"),
            aria_busy=rx.cond(S.searching, "true", "false"),
            disabled=(S.follow_busy != "") | S.loading,
        ),
        spacing="2",
        width="100%",
        align_items="stretch",
        background=T.CARD_BG,
        border_radius=T.RADIUS_CARD,
        padding="0.75rem",
        box_sizing="border-box",
    )
    return rx.match(
        S.search_mode,
        # hidden, not greyed out, while the cards' reels are brought (ux-designer, 2026-11-30)
        (vm.SEARCH_OFFER, rx.cond(S.bringing, rx.fragment(), offer)),
        (vm.SEARCH_CAPPED, callout(S.search_text, "warn")),
        (vm.SEARCH_INSTAGRAM, callout(S.search_text, "info")),
        (vm.SEARCH_NO_RUBRO, callout(S.search_text, "info")),
        rx.fragment(),
    )


def _status() -> rx.Component:
    """The view's one live region: the cap that stopped the bringing, what the last
    search said."""
    return rx.box(
        rx.cond(S.cap_text != "", callout(S.cap_text, "warn", live=False)),
        rx.cond(
            S.answer_text != "",
            rx.match(
                S.answer_tone,
                ("ok", callout(S.answer_text, "ok", live=False)),
                ("warn", callout(S.answer_text, "warn", live=False)),
                ("error", callout(S.answer_text, "error", live=False)),
                callout(S.answer_text, "info", live=False),
            ),
        ),
        role="status",
        width="100%",
    )


def _empty() -> rx.Component:
    """The ticket's sentence when nothing matches (no card at all), with «Cambiar
    filtros» — the drawer again."""
    return rx.center(
        rx.vstack(
            rx.icon("search-x", size=T.ICON_LG, color=T.TEXT_FAINT, aria_hidden="true"),
            rx.text(vm.EMPTY, size="3", text_align="center"),
            rx.button(
                rx.icon("sliders-horizontal", size=T.ICON_SM, aria_hidden="true"),
                vm.CHANGE_FILTERS,
                variant="soft",
                size="2",
                min_height=_TARGET,
                on_click=open_event(ENTRY_ID),
            ),
            spacing="3",
            align="center",
        ),
        padding="1.5rem 0.5rem",
        width="100%",
    )


#: How often the screen looks at the review of the account just followed (RF-14's clock).
_WATCH_MS = 12_000


def followed_status() -> rx.Component:
    """Over the list: where the review of the account just followed stands — in the
    screen's search region style, a `callout` by tone — and, while it is in line or
    running, the browser clock that looks again (free) and reads the list when it ends."""
    return rx.fragment(
        rx.box(
            rx.cond(
                S.followed_text != "",
                rx.match(
                    S.followed_tone,
                    ("warn", callout(S.followed_text, "warn", live=False)),
                    ("error", callout(S.followed_text, "error", live=False)),
                    callout(S.followed_text, "info", live=False),
                ),
            ),
            role="status",
            width="100%",
        ),
        rx.cond(
            S.followed_state == competitors_state.STATE_READING,
            rx.moment(
                interval=_WATCH_MS,
                on_change=S.watch_followed,
                display="none",
                aria_hidden="true",
            ),
        ),
        # «tardando»: still looked at, once a minute, so the list comes back when it ends
        rx.cond(
            S.followed_state == "slow",
            rx.moment(
                interval=vm.FOLLOWED_SLOW_WATCH_MS,
                on_change=S.watch_followed,
                display="none",
                aria_hidden="true",
            ),
        ),
    )


def followed_reels_view() -> rx.Component:
    """In place of the list while the account just followed is reviewed (Deivid,
    2026-11-27): its reels Qualify already keeps, in the screen's card without «Hacer uno
    parecido» — a grey line says it is being checked with the products. Nothing when none
    is kept: the review's notice above is enough (never «No hay reels con estos filtros»)."""
    from .discover_reels import _pending_tile  # the screen imports this module

    return rx.cond(
        S.followed_cards.length() > 0,
        rx.box(
            rx.foreach(S.followed_cards, _pending_tile),
            class_name="q-dr-grid",
            role="list",
            aria_label=vm.FOLLOWED_LIST_LABEL,
        ),
    )


def new_accounts_view() -> rx.Component:
    """In place of the screen's list while `showing`: the line and the way back, the
    bringing's progress, the cards (painted as their reels arrive), the empty sentence,
    and RF-07b's offer."""
    from .discover_reels import _button_link  # the screen imports this module

    cards = rx.box(
        rx.foreach(S.cards, _card),
        class_name="q-dr-grid",
        role="list",
        aria_label=vm.LIST_LABEL,
    )
    body = rx.cond(
        S.load_error != "",
        rx.vstack(
            callout(S.load_error, "error"),
            rx.button(
                rx.icon("refresh-cw", size=T.ICON_SM, aria_hidden="true"),
                vm.RETRY,
                variant="soft",
                size="2",
                min_height=_TARGET,
                on_click=S.show_new,
            ),
            spacing="3",
            width="100%",
            align_items="start",
        ),
        rx.cond(
            S.missing_rubro,
            rx.vstack(
                callout(vm.NO_RUBRO_VIEW, "info"),
                # one tappable element, the screen's own link-button (ux-designer)
                _button_link(vm.NO_RUBRO_ACTION, vm.NO_RUBRO_HREF, icon="tag", full=True),
                spacing="3",
                width="100%",
            ),
            rx.cond(
                S.loading,
                rx.box(*(skeleton_card(lines=4) for _ in range(3)), class_name="q-dr-grid"),
                rx.vstack(
                    rx.cond(
                        S.bringing,
                        progress_panel(S.bring_title, value=S.bring_percent),
                    ),
                    _status(),
                    rx.cond(
                        S.cards.length() > 0,
                        cards,
                        rx.cond(~S.bringing, _empty()),
                    ),
                    _search_block(),
                    spacing="4",
                    width="100%",
                ),
            ),
        ),
    )
    return rx.vstack(_notice_line(), body, spacing="4", width="100%")


__all__ = [
    "ENTRY_EMPTY_ID",
    "ENTRY_ICON",
    "ENTRY_ID",
    "ENTRY_CHIP_ID",
    "DiscoverAccountsState",
    "actions_pair",
    "followed_reels_view",
    "bar_button",
    "discover_accounts_drawers",
    "entry_button",
    "followed_status",
    "new_accounts_view",
    "open_event",
]
