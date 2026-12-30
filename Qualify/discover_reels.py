"""«Ideas para tus reels» in /create («Descubrir reels» in the code, § request 2026-10-15):
the reels that work best among the accounts the brand follows — only the ones of its own
product or category — as cards the owner can watch, read and replicate.

ADR 42 R7 (m-24854854): opening the view ONLY READS WHAT IS STORED. The weekly run (R8)
and the owner's search (R9) are what pay; the view brings their latest `ok` run from
Postgres (`reels_discovery.load_ideas`) and shows it at once, dated in the business's
zone (`reels_ideas_vm`). Nothing here reads ScrapeCreators or asks the model: the old
on-mount read, «Actualizar», the 90-day tab and the on-demand «Ver transcripción» —
all four paid inline — are gone; a card shows the transcript the run stored.

Two writes ride on opening, both through `reels_discovery` (decisions of 2026-11-04):
the brand's «last opened» mark (the worker's 14-day rule) and, for a brand that never had
a run, its first run queued (option A, confirmed by the founder) — the view then says it is
being prepared and, from the browser (`_ticker`), reads the view again — free — every
`POLL_SECONDS` until that run ends or has been in line too long.

RF-02 (m-25119460): a filter bar over the ideas — «Canal», «Cuenta» (one or several),
«Duración», «País» (RF-02b) and «Restablecer filtros», plus the side button that switches
the inspiring accounts' reels and the competitors' (`reels_filters_vm`); desktop dropdowns
in the bar, phone chips that open a sheet from the bottom. Changing a filter is one
more read of what is stored (RF-01's `reviewed_reels`): it never queues a run, never marks
the brand, never pays.

RF-13 (m-25120327, Deivid 2026-11-25): the bar is drawn with the system's pieces only —
Radix buttons, popovers and `drawer` under the global Liquid Glass skin, no box behind
it — and under it there is ONE list with no heading: the ideas first, then the other
reels the check kept (RF-01's second list), `LIST_PAGE` at a time; «Ver más» brings the
next `LIST_PAGE`. Only the ideas offer «Hacer uno parecido».

RF-05 (m-25119465), option A chosen by Deivid on 2026-11-25: «Tus competidores» at the end
of the bar opens a drawer (`reels_competitors_vm`) — ticking a competitor saves the
brand's labels — with «Ver sus reels ahora» for the others, which only QUEUES the read
inside the daily cap (the reels-worker pays). While one is in flight a clock outside the
drawer reads the rows again every `POLL_SECONDS` (free) and, when it ends, the lists too;
with the drawer closed a toast says how it ended.

RF-14 (m-25129383): «Buscar reels nuevos», last on the bar's line, only QUEUES the brand's
search of the day (`manual_search`, inside the cap; the reels-worker pays). While it runs
the button is busy, a «preparando» line sits over the list and a clock reads the search
again every `POLL_SECONDS` (free); when it ends the list is read again with no message.
Already searched today, or the cap spent: a press reads the list again and says so once
(`reels_search_vm`).
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from collections.abc import AsyncIterator
from typing import Any
from uuid import UUID

import reflex as rx
from qualify_api.referentes import reels_ai
from qualify_api.referentes.manual_search import SearchNow
from qualify_api.referentes.reel_reference import ReelReferenceUnavailable
from qualify_api.referentes.reviewed_reels import KIND_COMPETENCIA, KIND_REFERENTE

from . import account_compare_view as compare_view
from . import (
    account_compare_vm,
    reel_wait_vm,
    reels_badges_view,
    reels_badges_vm,
    reels_competitors_vm,
    reels_discovery,
    reels_filters_vm,
    reels_ideas_vm,
    reels_search_vm,
)
from . import discover_accounts_view as accounts_view
from .auth_state import AuthState
from .catalog_vm import IDEAS_RETURN_PATH, brand_referentes_href
from .creative_provider import default_brand_id
from .creative_state import CreativeState
from .fresh_mark import fresh_mark, mark_field
from .r2_media import BACKEND_BASE
from .reel_replication import import_reference
from .reels_filters_vm import (
    AXIS_ACCOUNT,
    AXIS_DURATION,
    AXIS_LABELS,
    AXIS_NETWORK,
    AXIS_REGION,
    EMPTY_COMPETITORS,
    EMPTY_FILTERS,
    EMPTY_NO_COMPETITORS,
    EMPTY_NO_IDEAS,
    LIST_PAGE,
    FilterChoice,
)
from .reels_ideas_vm import (
    SCREEN_CHECK_FAILED,
    SCREEN_IDEAS,
    SCREEN_NO_ACCOUNTS,
    SCREEN_NO_BRIEF,
    SCREEN_NO_IDEAS,
    SCREEN_PREPARING,
    SCREEN_SLOW,
    SCREEN_UNAVAILABLE,
)
from .tenant import tenant_uuid
from .ui import (
    button_link,
    callout,
    card,
    drawer,
    empty_state,
    loading_spinner,
    signal_pill,
    skeleton_card,
    tone_badge,
)
from .ui import tokens as T
from .ui.steps import go_to_step

#: «Hacer uno parecido»'s help (UI-1), always visible on phones too; opening the form
#: never generates a paid piece.
REPLICATE_HELP = reels_ideas_vm.SIMILAR_HELP
#: The reel's video could not be prepared for the piece (no «referencia»: UX §2).
PREPARE_FAILED = "No pudimos preparar este video. Inténtalo de nuevo."

#: Where the empty states' buttons lead (UX review 4): «Negocios parecidos al tuyo» on the
#: brand page, open — choosing the accounts and the search that says what the business
#: sells (the check's brief) both live there — with «‹ Ideas de videos» to come back.
ACCOUNTS_HREF = brand_referentes_href(IDEAS_RETURN_PATH)

#: m-25142823 (Deivid, 2026-11-27): «Cambiar competidores» on the reels' competitors side
#: leads to «Negocios parecidos al tuyo» with «Tus competidores» open (`?abrir=…`), and its
#: way back returns to the reels on the competitors' side (`?lado=…`, read by `load`).
SIDE_PARAM = "lado"
COMPETITORS_SIDE = "competidores"
OPEN_PARAM = "abrir"
OPEN_COMPETITORS = "competidores"
CHANGE_COMPETITORS_HREF = (
    brand_referentes_href(f"{IDEAS_RETURN_PATH}&{SIDE_PARAM}={COMPETITORS_SIDE}")
    + f"&{OPEN_PARAM}={OPEN_COMPETITORS}"
)

#: The «preparando» screen's browser clock asks for a new read (a database read, free)
#: this often, only while that screen is on screen. How long it may spin is the data's
#: (`reels_ideas_vm.PREPARING_LIMIT`, from the run's `queued_at`): a reload or a deploy
#: never leaves it spinning.
POLL_SECONDS = 12.0

#: The phone's one «Filtros» sheet is open (`DiscoverReelsState.sheet`).
SHEET_ALL = "all"

logger = logging.getLogger(__name__)


class DiscoverReelsState(rx.State):
    """What «Ideas para tus reels» shows: one `reels_ideas_vm.SCREEN_*` and its words,
    and the stored ideas as cards (`reels.reel_card`). The cards stay on the backend
    (`_cards`) — only a server-held card can open a replica — and the browser receives
    `reels`, the ones the check kept for the product or its category."""

    replicating: str = ""
    replicate_error: str = ""
    _cards_tenant_id: str = ""

    #: Which `reels_ideas_vm.SCREEN_*` is on screen; "" until the first read lands.
    screen: str = ""
    #: The header over the ideas, or the empty state's title, body and button.
    title: str = ""
    body: str = ""
    action: str = ""
    #: What that button does (`reels_ideas_vm.ACTION_*`).
    action_to: str = ""
    #: A notice above stored ideas that are still true (a newer run failed its check).
    notice_title: str = ""
    notice_body: str = ""
    #: The browser clock re-reads the view (`reels_ideas_vm.IdeasScreen.waiting`): the first
    #: run in flight, or a failed run the worker will try again.
    waiting: bool = False
    #: Why the stored ideas could not be read (`reels_ideas_vm.LOAD_ERROR`), "" none.
    load_error: str = ""
    #: RF-13: «Eso es todo por ahora…» under the list once nothing is left to page
    #: (`reels_ideas_vm.END_OF_LIST`), "" when there is no Monday to give.
    end_note: str = ""
    #: RF-02: the bar's values ("" = «Todos»; `accounts` are `account_key`s). Held in
    #: memory only — never in the browser's storage — and cleared with another business.
    filter_network: str = ""
    #: The side on screen (Deivid, 2026-11-27): `referente` — what the screen always
    #: opens on — or `competencia`, switched by the bar's side button; never both.
    filter_kind: str = KIND_REFERENTE
    filter_duration: str = ""
    filter_accounts: list[str] = []
    #: RF-02b (m-25119463): «País» (axis `region`: `REGION_COUNTRY`, `REGION_LOCAL` or ""
    #: = «Todas»).
    filter_region: str = ""
    #: «País»'s options (`reels_filters_vm.region_options`): «Todas», then «Tu país» and
    #: «Locales» when the business has a country / a city; and those two, resolved for the
    #: read (`tenants.country`, the Brand Kit's `connect.city`).
    region_options: list[dict[str, str]] = reels_filters_vm.region_options()
    _home_country: str = ""
    _home_city: str = ""
    #: Every account «Cuenta» can offer, both sides (`reels_filters_vm.account_options`,
    #: each row with its `kind`); the bar offers the side on screen (`account_options`).
    all_account_options: list[dict[str, str]] = []
    _accounts: dict[str, str] = {}
    #: The narrow bar's «Filtros» panel: `SHEET_ALL` while open, "" closed (RF-13, Deivid
    #: 2026-11-26: one sheet with every axis).
    sheet: str = ""
    #: Where it opens (RF-02b, option C, Deivid 2026-11-26): from the bottom on a phone
    #: (a window of `PHONE_MAX_PX` or less), from the right on a wider window — as «Tus
    #: competidores» does from the desktop bar.
    sheet_bottom: bool = True
    #: A filtered read is in flight (the lists dim until it lands).
    filtering: bool = False
    #: The reviewed reels after the ideas (RF-01's second list, RF-13's one list): the
    #: ones shown so far, whether more exist, the offset «Ver más» reads from next, and
    #: that read in flight / its error.
    more_reels: list[dict[str, str]] = []
    has_more: bool = False
    more_loading: bool = False
    more_error: str = ""
    _more_next: int = 0
    #: The reel playing inside its own card (its `key`), "" when none — one at a time,
    #: so starting another stops the previous (its iframe unmounts).
    playing_key: str = ""
    #: RF-05: the competitors panel (`reels_competitors_vm.rows`), the row being saved or
    #: asked to read now ("" none) and the panel's last refusal or error.
    competitor_rows: list[dict[str, str]] = []
    competitor_busy: str = ""
    competitor_error: str = ""
    #: Option A (Deivid, 2026-11-25): the panel lives in a drawer opened from the bar —
    #: open or not, and whether it rises from the bottom (the phone's chip) or slides from
    #: the right (the desktop button).
    competitors_open: bool = False
    competitors_bottom: bool = False
    #: The brand page URL whose `?abrir=competidores` already opened the panel (once), and
    #: the reels URL whose `?lado=competidores` already set the side (once).
    _arrival_opened: str = ""
    _side_arrival: str = ""
    #: RF-14: today's «Buscar reels nuevos» is queued or running (the button busy, the
    #: «preparando» line, the clock that reloads the list when it ends), and a press in
    #: flight (a double click is one press).
    searching: bool = False
    search_pressing: bool = False

    #: The stored ideas, best first (backend only).
    _cards: list[dict[str, str]] = []
    #: Which read is the live one: a new mount, or leaving the view, supersedes the
    #: others — a stale read never paints.
    _load_id: int = mark_field()
    #: The brand the cards are of, and when the screen was last painted from a read
    #: (epoch seconds): the «preparando» clock re-reads the same brand, and not twice at
    #: once nor right after a read.
    _brand_id: str = ""
    _read_at: float = 0.0
    _ticking: bool = False

    @rx.var
    def reels(self) -> list[dict[str, str]]:
        """The ideas the check kept for the brand's product or category — never another
        product's reel, even from a card stored under another rule."""
        return [c for c in self._cards if c.get("affinity") in reels_ai.FITS]

    def _claim_cards(self, tenant_id: str) -> None:
        if self._cards_tenant_id != tenant_id:
            self._cards = []
            self.playing_key = ""
            self.failed_videos = []
            self.failed_covers = []
            self.expanded = []
            # another business: its filters, accounts and reels are not this one's
            self._set_choice(reels_filters_vm.NO_CHOICE)
            self.region_options = reels_filters_vm.region_options()
            self._home_country = ""
            self._home_city = ""
            self.all_account_options = []
            self._accounts = {}
            self.more_reels = []
            self.has_more = False
            self._more_next = 0
            self.sheet = ""
            self.competitor_rows = []
            self.competitor_busy = ""
            self.competitor_error = ""
            self.competitors_open = False
            self.competitors_bottom = False
            self._cards_tenant_id = tenant_id

    # -- RF-02: the filter bar ------------------------------------------------------------

    def _choice(self) -> FilterChoice:
        return FilterChoice.of(
            network=self.filter_network,
            kind=self.filter_kind,
            duration=self.filter_duration,
            accounts=self.filter_accounts,
            region=self.filter_region,
        )

    def _set_choice(self, choice: FilterChoice) -> None:
        self.filter_network = choice.network
        self.filter_kind = choice.kind
        self.filter_duration = choice.duration
        self.filter_accounts = list(choice.accounts)
        self.filter_region = choice.region

    def _filters(self) -> Any:
        """RF-01's filters for the bar's values and the side on screen, with «Tu país» /
        «Locales» resolved to the business's country and city."""
        return self._choice().to_filters(country=self._home_country, city=self._home_city)

    @rx.var
    def filters_on(self) -> bool:
        """Some filter narrows the lists («Restablecer filtros» is offered). The side on
        screen is not a filter."""
        return bool(
            self.filter_network
            or self.filter_duration
            or self.filter_accounts
            or self.filter_region
        )

    @rx.var
    def account_options(self) -> list[dict[str, str]]:
        """The accounts «Cuenta» offers: only the side on screen (Deivid, 2026-11-27)."""
        return reels_filters_vm.side_options(self.all_account_options, self.filter_kind)

    @rx.var
    def side_texts(self) -> dict[str, str]:
        """The side button's words (`reels_filters_vm.side_button`): where it goes, its
        accessible name, and the other face (kept invisible for an equal width)."""
        return reels_filters_vm.side_button(FilterChoice.of(kind=self.filter_kind))

    @rx.var
    def on_competitors(self) -> bool:
        return self.filter_kind == KIND_COMPETENCIA

    @rx.var
    def has_competitors(self) -> bool:
        """The brand marked some account «Compite contigo» (with none, the empty state's
        «Elegir competidores» is the one way in — never two buttons; ux-designer)."""
        return any(o.get("kind") == KIND_COMPETENCIA for o in self.all_account_options)

    @rx.var
    def has_places(self) -> bool:
        """«País» has something to offer besides «Todas» (a country or a city)."""
        return len(self.region_options) > 1

    @rx.var
    def compare_line(self) -> str:
        """RF-10: the line under «Cuenta»'s list — the ticket's words, or why «Comparar
        cuentas» is off (`account_compare_vm.picker`)."""
        return account_compare_vm.picker(len(self.filter_accounts)).line

    @rx.var
    def shortcut_line(self) -> str:
        """RF-10: «Estás viendo N cuentas.» over the list while «Cuenta» holds 2 or 3
        ("" otherwise)."""
        return account_compare_vm.shortcut(len(self.filter_accounts))

    @rx.var
    def weekly_keys(self) -> list[str]:
        """RF-05's competitors the Monday run reads (for «Comparar cuentas»' close)."""
        return account_compare_vm.weekly_keys(self.competitor_rows)

    @rx.var
    def weekly_full(self) -> bool:
        """The Monday run already reads 6: one more is refused (`TOO_MANY`)."""
        from qualify_api.referentes.competitors import MAX_WEEKLY

        return sum(1 for row in self.competitor_rows if row.get("weekly")) >= MAX_WEEKLY

    @rx.var
    def filter_values(self) -> dict[str, str]:
        """axis → what it is set to, in words («Todos», «Instagram», «2 cuentas»).
        The vars are read here, not through `_choice()`: a computed var only tracks the
        attributes it reads itself, so a helper would leave it stale."""
        choice = FilterChoice.of(
            network=self.filter_network,
            kind=self.filter_kind,
            duration=self.filter_duration,
            accounts=self.filter_accounts,
            region=self.filter_region,
        )
        options = reels_filters_vm.side_options(self.all_account_options, self.filter_kind)
        return {
            chip["axis"]: chip["value"]
            for chip in reels_filters_vm.chips(choice, options, self.region_options)
        }

    @rx.var
    def chip_texts(self) -> dict[str, str]:
        """The phone chips' words (`reels_filters_vm.phone_chip`): `axis` → its face
        («Canal», «Instagram», «< 15 s»), `axis + "_name"` → its accessible name and
        `title` («Duración: < 15 s (menos de 15 segundos)»). Vars read here, as above."""
        choice = FilterChoice.of(
            network=self.filter_network,
            kind=self.filter_kind,
            duration=self.filter_duration,
            accounts=self.filter_accounts,
            region=self.filter_region,
        )
        options = reels_filters_vm.side_options(self.all_account_options, self.filter_kind)
        out: dict[str, str] = {}
        for axis in reels_filters_vm.AXES:
            face, name = reels_filters_vm.phone_chip(axis, choice, options, self.region_options)
            out[axis] = face
            out[f"{axis}_name"] = name
        return out

    @rx.var
    def filters_texts(self) -> dict[str, str]:
        """The phone's «Filtros» button (`reels_filters_vm.filters_button`): `face` —
        «Filtros» or «Filtros · 2» — and `name`, «Filtros: 2 activos»."""
        choice = FilterChoice.of(
            network=self.filter_network,
            kind=self.filter_kind,
            duration=self.filter_duration,
            accounts=self.filter_accounts,
            region=self.filter_region,
        )
        face, name = reels_filters_vm.filters_button(choice)
        return {"face": face, "name": name}

    @rx.var
    def filters_count(self) -> str:
        """RF-07a: how many filters narrow the list, beside the phone's «Filtros» icon
        where its words do not fit ("" with none)."""
        # the attributes read here, not through `_choice`: Reflex tracks what a var reads
        count = reels_filters_vm.active_count(
            FilterChoice.of(
                network=self.filter_network,
                kind=self.filter_kind,
                duration=self.filter_duration,
                accounts=self.filter_accounts,
                region=self.filter_region,
            )
        )
        return str(count) if count else ""

    @rx.var
    def empty_kind(self) -> str:
        """Which `reels_filters_vm.EMPTY_*` replaces both lists when they are empty —
        none while a filtered read is in flight: the old lists stay, dimmed, until the
        new ones land (never a flash of an empty state)."""
        if self.screen != SCREEN_IDEAS or self.filtering:
            return ""
        choice = FilterChoice.of(
            network=self.filter_network,
            kind=self.filter_kind,
            duration=self.filter_duration,
            accounts=self.filter_accounts,
            region=self.filter_region,
        )
        shown = [c for c in self._cards if c.get("affinity") in reels_ai.FITS]
        return reels_filters_vm.empty_message(
            choice, self._accounts, ideas=len(shown), more=len(self.more_reels)
        ).kind

    @rx.var
    def no_ideas_left(self) -> bool:
        """RF-13: with no filter on, the run's ideas are all gone (their accounts now «No
        va contigo») but reviewed reels are left: the list says so over them, with
        «Elegir cuentas» (`NO_IDEAS_LEFT`). The vars are read here, not via helpers."""
        if self.screen != SCREEN_IDEAS or self.filtering or not self.more_reels:
            return False
        # the competitors' side never had the run's ideas: nothing went missing there
        if self.filter_kind != KIND_REFERENTE:
            return False
        if self.filter_network or self.filter_duration:
            return False
        if self.filter_accounts or self.filter_region:
            return False
        return not any(c.get("affinity") in reels_ai.FITS for c in self._cards)

    @rx.var
    def no_ideas_filtered(self) -> bool:
        """RF-13 (ux-designer, Deivid 2026-11-26): with a filter on, no idea left (so none
        to make again with «Hacer uno parecido»): the list says so over what it shows
        (`NO_IDEAS_FILTERED`); «Quitar filtros» is in the bar or the sheet's foot. None
        while a filtered read is in flight."""
        if self.screen != SCREEN_IDEAS or self.filtering:
            return False
        if self.filter_kind != KIND_REFERENTE:
            return False  # the competitors' side: each card already says it is to look at
        filtered = bool(
            self.filter_network
            or self.filter_duration
            or self.filter_accounts
            or self.filter_region
        )
        if not filtered:
            return False
        # the same count as `no_ideas_left`: an idea whose video was not kept says so on
        # its own card (`CANNOT_REPLICATE`), so it is no reason to ask to drop a filter
        return not any(c.get("affinity") in reels_ai.FITS for c in self._cards)

    @rx.event
    def open_filters(self, phone: bool = True) -> None:
        """The narrow bar's «Filtros»: open the panel with every axis — a sheet from the
        bottom on a phone (`phone`, the browser's own `PHONE_MEDIA` answer), from the
        right on a wider window."""
        self.sheet_bottom = bool(phone)
        self.sheet = SHEET_ALL

    @rx.event
    def sheet_changed(self, is_open: bool) -> None:
        """The sheet closed (Esc, the backdrop, «Cerrar»)."""
        if not is_open:
            self.sheet = ""

    @rx.event
    def close_sheet(self) -> None:
        self.sheet = ""

    @rx.event
    def set_filter(self, axis: str, value: str) -> Any:
        """One single-choice axis to `value` ("" = «Todos»): the lists are read again —
        what is stored, free. The phone's sheet stays open (every axis is in it, RF-13);
        a desktop dropdown closes by itself."""
        before = self._choice()
        choice = reels_filters_vm.set_axis(before, axis, value)
        if choice == before:
            return None
        self._set_choice(choice)
        return self._start_refilter()

    @rx.event
    def toggle_account(self, key: str) -> Any:
        """«Cuenta»: add or remove one account of the side on screen (several may be
        chosen; the sheet stays)."""
        if self._accounts.get(key) != self.filter_kind and key not in self.filter_accounts:
            return None
        self._set_choice(reels_filters_vm.toggle_account(self._choice(), key))
        return self._start_refilter()

    @rx.event
    def all_accounts(self) -> Any:
        """«Cuenta: Todas»."""
        if not self.filter_accounts:
            return None
        self._set_choice(reels_filters_vm.clear_accounts(self._choice()))
        return self._start_refilter()

    @rx.event
    def toggle_side(self) -> Any:
        """The bar's side button (Deivid, 2026-11-27): the inspiring accounts' reels ⇄
        the competitors' — never both. The filters stay; the accounts chosen on the side
        being left go («Cuenta» offers the side on screen). What is stored, free."""
        self.sheet = ""
        self._set_choice(reels_filters_vm.switch_side(self._choice(), self._accounts))
        return self._start_refilter()

    @rx.event
    def show_followed(self, key: str, kind: str) -> Any:
        """RF-07a (Deivid, 2026-11-27): the owner just followed `key` as `kind` from
        «Descubrir cuentas nuevas»: its side and «Cuenta» = that account alone — the other
        filters back to «Todos», so another channel or place never hides it. What is
        stored, free (`refilter`)."""
        if kind not in (KIND_REFERENTE, KIND_COMPETENCIA) or not key:
            return None
        self.sheet = ""
        self._set_choice(
            self._choice().but(kind=kind, accounts=(key,), network="", duration="", region="")
        )
        return self._start_refilter()

    @rx.event
    def show_all_accounts(self) -> Any:
        """«Ver todas tus inspiraciones» / «Ver todos tus competidores» under the notice
        of a review that left nothing to show: «Cuenta» back to «Todas», on the same side,
        and the review's notice goes. What is stored, free."""
        self.sheet = ""
        self._set_choice(self._choice().but(accounts=()))
        events = self._start_refilter()
        return [accounts_view.DiscoverAccountsState.forget_followed, *events]

    @rx.event
    def show_side(self, kind: str) -> Any:
        """«Descubrir cuentas nuevas»'s «Volver a tus …»: back to the side the view was
        opened from (`referente` by default); nothing to read when already on it."""
        self.sheet = ""
        target = kind if kind in (KIND_REFERENTE, KIND_COMPETENCIA) else KIND_REFERENTE
        if self.filter_kind == target:
            return None
        self._set_choice(reels_filters_vm.switch_side(self._choice(), self._accounts))
        return self._start_refilter()

    @rx.event
    def show_inspiring(self) -> Any:
        """«Ver cuentas que te inspiran» (competitors not read yet): back to the inspiring
        side."""
        self.sheet = ""
        if self.filter_kind == KIND_REFERENTE:
            return None
        self._set_choice(reels_filters_vm.switch_side(self._choice(), self._accounts))
        return self._start_refilter()

    @rx.event
    def reset_filters(self) -> Any:
        """«Restablecer filtros»: every filter back to «Todos», on the same side."""
        self.sheet = ""
        if not self._choice().active:
            return None
        self._set_choice(reels_filters_vm.cleared(self._choice()))
        return self._start_refilter()

    def _start_refilter(self) -> Any:
        """A filter changed: the lists are being read again. `filtering` goes up in the
        same state change as the bar's new values — otherwise, for a moment, the new
        filters would be judged against the old lists and an empty state (e.g. «Elegir
        cuentas» when going back to «Todas») would flash (Deivid, 2026-11-26)."""
        self.filtering = True
        # and any read already in flight (a tick, a load) can no longer paint the old
        # filters over the new ones — `refilter` bumps it again, harmlessly (review)
        self._load_id = fresh_mark()
        # RF-07a: a bar control used over «Descubrir cuentas nuevas» closes that view
        # first, and the list comes back with the change applied; RF-10: the same for
        # «Comparar cuentas»
        return [
            accounts_view.DiscoverAccountsState.hide,
            compare_view.AccountCompareState.hide,
            DiscoverReelsState.refilter,
        ]

    @rx.event(background=True)
    async def refilter(self) -> None:
        """Read the lists again with the bar's values (RF-01's read): Postgres only — it
        never queues a run, never marks the brand, never reads the vendor nor asks the
        model. A newer read supersedes it (`_load_id`)."""
        async with self:
            if not self._brand_id or not self._cards_tenant_id:
                self.filtering = False
                return
            self._load_id = fresh_mark()
            load_id = self._load_id
            self.filtering = True
            filters = self._filters()
            tenant_id = tenant_uuid(self._cards_tenant_id)
            brand_id = UUID(self._brand_id)
        shown: reels_ideas_vm.IdeasScreen | None = None
        try:
            if tenant_id is not None:
                shown = await asyncio.to_thread(
                    reels_discovery.load_ideas,
                    tenant_id,
                    brand_id,
                    first_run=False,
                    filters=filters,
                )
        except Exception as exc:  # noqa: BLE001 — the view says it, the log keeps why
            logger.warning("filtered reel ideas unreadable: %s: %s", type(exc).__name__, exc)
            async with self:
                if self._load_id == load_id:
                    self.filtering = False
                    self.load_error = reels_ideas_vm.LOAD_ERROR
            return
        async with self:
            if self._load_id != load_id:
                return
            self.filtering = False
            if (
                shown is not None
                and tenant_id is not None
                and await _still_mine(self, load_id, tenant_id)
            ):
                self._show(shown)

    @rx.event(background=True)
    async def load_more(self) -> None:
        """«Ver más»: the next `LIST_PAGE` reviewed reels of the one list, same filters —
        what is stored, free."""
        async with self:
            # never while a filtered read is in flight: its list restarts the paging
            if self.more_loading or self.filtering or not self.has_more or not self._brand_id:
                return
            self.more_loading = True
            self.more_error = ""
            load_id = self._load_id
            filters = self._filters()
            offset = self._more_next
            tenant_id = tenant_uuid(self._cards_tenant_id)
            brand_id = UUID(self._brand_id)
        try:
            if tenant_id is None:
                raise LookupError("no tenant in this session")
            cards, has_more = await asyncio.to_thread(
                reels_discovery.more_reviewed,
                tenant_id,
                brand_id,
                filters=filters,
                offset=offset,
                limit=LIST_PAGE,
            )
        except Exception as exc:  # noqa: BLE001 — the button says it, the log keeps why
            logger.warning("more reviewed reels unreadable: %s: %s", type(exc).__name__, exc)
            async with self:
                self.more_loading = False
                if self._load_id == load_id:
                    self.more_error = reels_filters_vm.MORE_ERROR
            return
        async with self:
            self.more_loading = False
            if self._more_next != offset or not await _still_mine(self, load_id, tenant_id):
                return  # the filters changed (or the session) meanwhile: not this list
            seen = {c.get("key") for c in self.more_reels}
            self.more_reels = [*self.more_reels, *(c for c in cards if c.get("key") not in seen)]
            self.has_more = has_more
            self._more_next = offset + LIST_PAGE

    def _show(self, shown: reels_ideas_vm.IdeasScreen) -> None:
        # only the live read paints: whatever was in flight is over
        self.filtering = False
        self.screen = shown.screen
        self.title = shown.title
        self.body = shown.body
        self.action = shown.action
        self.action_to = shown.action_to
        self.notice_title = shown.notice_title
        self.notice_body = shown.notice_body
        self.waiting = shown.waiting
        self.end_note = shown.end_note
        self._read_at = time.time()
        self._cards = list(shown.cards)
        # RF-13: the one list's first `LIST_PAGE` — the ideas, then the reviewed reels
        # that fit after them; the rest waits for «Ver más». RF-02: the accounts
        # «Cuenta» offers — a chosen account the brand no longer offers is dropped
        ideas = sum(1 for c in self._cards if c.get("affinity") in reels_ai.FITS)
        page = reels_filters_vm.first_page(ideas, shown.more_cards, has_more=shown.has_more)
        self.more_reels = page.more
        self.has_more = page.has_more
        self.more_error = ""
        self._more_next = page.next_offset
        self._accounts = dict(shown.accounts)
        # `shown.accounts` is already keyed by `account_key` (`reels_ideas_vm`)
        self.all_account_options = reels_filters_vm.account_options(shown.accounts)
        if shown.screen == SCREEN_IDEAS:
            self._set_choice(reels_filters_vm.known_accounts(self._choice(), shown.accounts))
        keys = {c.get("key", "") for c in self._cards} | {c.get("key", "") for c in self.more_reels}
        if self.playing_key not in keys:
            self.playing_key = ""
        self.expanded = [k for k in self.expanded if k in keys]

    @rx.event(background=True)
    async def load(self) -> Any:
        """Bring what is stored (ADR 42 R7): Postgres only — opening never reads the
        vendor nor asks the model. Marks the brand as opened beside the read, without
        waiting for it. Also «Ver si ya están» and «Intentar de nuevo»: one more read,
        and the first run queued again if it never could be."""
        async with self:
            self._load_id = fresh_mark()
            load_id = self._load_id
            self.load_error = ""
            auth = await self.get_state(AuthState)
            # the logged-in tenant only: a pre-login Brand Kit draft never opens /create
            session_tenant_id = auth.session_tenant_id
            # RF-02: the bar's values of this business only (another one starts with none)
            choice = (
                self._choice()
                if self._cards_tenant_id == session_tenant_id
                else reels_filters_vm.NO_CHOICE
            )
            # m-25142823: back from «Cambiar competidores» (`?lado=competidores`), the
            # screen opens on the competitors' side — once per visit of that URL
            try:
                params = self.router.url.query_parameters
                here = str(self.router.url)
            except Exception:  # noqa: BLE001 — no router outside a request (tests)
                params, here = {}, ""
            # RF-10: `?comparar=` (a reload, a shared address) reopens the comparison
            compare_value = params.get(account_compare_vm.COMPARE_PARAM, "")
            if not isinstance(compare_value, str):
                compare_value = ""
            if params.get(SIDE_PARAM) == COMPETITORS_SIDE and here != self._side_arrival:
                self._side_arrival = here
                if choice.kind != KIND_COMPETENCIA:
                    choice = choice.but(kind=KIND_COMPETENCIA, accounts=())
        tenant_id = tenant_uuid(session_tenant_id) if session_tenant_id else None
        opened: asyncio.Task[None] | None = None
        try:
            brand_id = await asyncio.to_thread(default_brand_id, tenant_id) if tenant_id else None
            if tenant_id is None or brand_id is None:
                raise LookupError("no brand in this session")
            # the «last opened» mark (R8's 14-day rule) goes first, in its own thread —
            # the read never waits for it
            opened = asyncio.create_task(
                asyncio.to_thread(reels_discovery.mark_opened, tenant_id, brand_id)
            )
            # RF-02b «País»: the business's country (one PK read of `tenants`) and its city
            # (the Brand Kit's `connect.city`), read BEFORE the list so it is read with the
            # place the bar will show; neither raises — "" hides its option. A «País»
            # value the business no longer offers is «Todas» for this read and the bar
            home = await asyncio.to_thread(reels_discovery.business_country, tenant_id)
            city = await asyncio.to_thread(reels_discovery.business_city, tenant_id, brand_id)
            places = reels_filters_vm.region_options(reels_discovery.country_name(home), city)
            choice = reels_filters_vm.offered_region(choice, places)
            shown = await asyncio.to_thread(
                reels_discovery.load_ideas,
                tenant_id,
                brand_id,
                filters=choice.to_filters(country=home, city=city),
            )
            rivals = await _competitor_rows(tenant_id, brand_id)
            search = await _search_state(tenant_id, brand_id)
        except Exception as exc:  # noqa: BLE001 — the view says it, the log keeps why
            logger.warning("stored reel ideas unreadable: %s: %s", type(exc).__name__, exc)
            async with self:
                if self._load_id == load_id:
                    self.load_error = reels_ideas_vm.LOAD_ERROR
                    self.filtering = False
            await _settle(opened)
            return None
        painted = False
        async with self:
            if await _still_mine(self, load_id, tenant_id):
                painted = True
                # RF-14: another business (or brand) starts with no search on screen
                if self._cards_tenant_id != str(tenant_id) or self._brand_id != str(brand_id):
                    self.searching = False
                self._claim_cards(str(tenant_id))
                self._brand_id = str(brand_id)
                # the bar shows exactly what was read: «País» back to «Todas» when not
                # offered, the competitors' side when the URL asked for it
                self._set_choice(choice)
                self._show(shown)
                self._home_country = home
                self._home_city = city
                self.region_options = places
                if rivals is not None:
                    self.competitor_rows = rivals
                # RF-14: a search of today still running keeps the button busy. Only ever
                # raised here: this read may predate a press, and the end of a search is
                # `refresh_search`'s to see (it reloads the list then)
                if reels_search_vm.is_searching(search):
                    self.searching = True
            elif self._load_id == load_id:
                self.filtering = False  # another business logged in meanwhile
        await _settle(opened)
        # RF-10: what the address says of «Comparar cuentas» (only for the screen painted)
        return compare_view.AccountCompareState.from_value(compare_value) if painted else None

    # -- RF-05: the competitors panel -----------------------------------------------------

    @rx.var
    def competitors_count(self) -> str:
        """«3 de 6 marcados»: how many the Monday run reads."""
        return reels_competitors_vm.picked_count(self.competitor_rows)

    @rx.var
    def competitors_label(self) -> str:
        """The bar button's accessible name: the count, or that a read is in flight."""
        return reels_competitors_vm.button_label(self.competitor_rows)

    @rx.event
    def open_competitors(self, bottom: bool) -> Any:
        """«Tus competidores»: the drawer from the bottom when `bottom` (the browser's
        `PHONE_MEDIA` answer: a phone's window), from the right otherwise — its rows read
        again as it opens (the board in the same section may have marked or unmarked some). It
        opens with no competitor too: the panel offers the board's accounts to mark."""
        self.competitors_bottom = bool(bottom)
        self.competitors_open = True
        self.competitor_error = ""
        return DiscoverReelsState.load_competitors

    @rx.event
    def open_on_arrival(self, bottom: bool) -> Any:
        """«Cambiar competidores» from the reels (`CHANGE_COMPETITORS_HREF`): the brand page
        arrives with `?abrir=competidores`, and the section opens the panel once for that
        visit (`bottom`: the browser's `PHONE_MEDIA` answer)."""
        try:
            params = self.router.url.query_parameters
            here = str(self.router.url)
        except Exception:  # noqa: BLE001 — no router outside a request (tests)
            params, here = {}, ""
        if params.get(OPEN_PARAM) != OPEN_COMPETITORS or here == self._arrival_opened:
            return None
        self._arrival_opened = here
        self.competitors_bottom = bool(bottom)
        self.competitors_open = True
        self.competitor_error = ""
        return DiscoverReelsState.load_competitors

    @rx.event(background=True)
    async def load_competitors(self) -> None:
        """m-25142823: the panel's rows for the logged-in business's brand, read where the
        panel lives («Negocios parecidos al tuyo», `competitors_panel`) — Postgres only,
        free, never a run nor a paid read. Another business in the same tab starts clean
        (`_claim_cards`); a read for a business that logged out meanwhile never paints."""
        async with self:
            auth = await self.get_state(AuthState)
            session_tenant_id = auth.session_tenant_id
        tenant_id = tenant_uuid(session_tenant_id) if session_tenant_id else None
        if tenant_id is None:
            return
        try:
            brand_id = await asyncio.to_thread(default_brand_id, tenant_id)
        except Exception as exc:  # noqa: BLE001 — only the panel depends on it
            logger.warning("competitors panel brand unreadable: %s", type(exc).__name__)
            return
        if brand_id is None:
            return
        rivals = await _competitor_rows(tenant_id, brand_id)
        async with self:
            auth = await self.get_state(AuthState)
            if auth.session_tenant_id != session_tenant_id:
                return
            # another business (or brand) starts with no search on screen, as in `load`
            if self._cards_tenant_id != str(tenant_id) or self._brand_id != str(brand_id):
                self.searching = False
            if self._cards_tenant_id != str(tenant_id):
                self._claim_cards(str(tenant_id))
            self._brand_id = str(brand_id)
            if rivals is not None:
                # with none left the panel stays open: it offers the board's accounts
                self.competitor_rows = rivals

    @rx.event
    def competitors_changed(self, is_open: bool) -> None:
        """The drawer closed (Esc, the backdrop, «Cerrar»)."""
        if not is_open:
            self.competitors_open = False

    @rx.event
    def close_competitors(self) -> None:
        """«Listo»."""
        self.competitors_open = False

    @rx.var
    def competitors_reading(self) -> bool:
        """A manual read is queued or running: the panel asks again every `POLL_SECONDS`."""
        return reels_competitors_vm.reading(self.competitor_rows)

    def _session_brand(self) -> tuple[UUID, UUID] | None:
        tenant_id = tenant_uuid(self._cards_tenant_id) if self._cards_tenant_id else None
        if tenant_id is None or not self._brand_id:
            return None
        return tenant_id, UUID(self._brand_id)

    @rx.event(background=True)
    async def toggle_weekly(self, key: str) -> None:
        """Tick or untick a competitor for the Monday run (at most 6). Saves the brand's
        own labels — never a read, never a paid call."""
        async with self:
            if self.competitor_busy:
                return
            change = reels_competitors_vm.toggle(self.competitor_rows, key)
            if change is None:
                return
            if change.error:
                self.competitor_error = change.error
                return
            target = self._session_brand()
            if target is None:
                return
            self.competitor_busy = key
            self.competitor_error = ""
        tenant_id, brand_id = target
        try:
            await asyncio.to_thread(
                reels_discovery.choose_competitors, tenant_id, brand_id, list(change.picks)
            )
        except Exception as exc:  # noqa: BLE001 — the panel says it, the log keeps why
            logger.warning("competitor picks not saved: %s: %s", type(exc).__name__, exc)
            async with self:
                self.competitor_busy = ""
                self.competitor_error = reels_competitors_vm.SAVE_FAILED
            return
        rivals = await _competitor_rows(tenant_id, brand_id)
        async with self:
            self.competitor_busy = ""
            if rivals is not None and self._session_brand() == target:
                self.competitor_rows = rivals

    @rx.event(background=True)
    async def read_competitor(self, key: str) -> None:
        """«Ver sus reels ahora»: queue that competitor's read for today — once — inside
        the business's daily cap. It only QUEUES: the reels-worker pays (ADR 42 R4/R8)."""
        async with self:
            if self.competitor_busy or key not in {r["key"] for r in self.competitor_rows}:
                return
            target = self._session_brand()
            if target is None:
                return
            self.competitor_busy = key
            self.competitor_error = ""
        tenant_id, brand_id = target
        try:
            answer = await asyncio.to_thread(
                reels_discovery.read_competitor_now, tenant_id, brand_id, key
            )
        except Exception as exc:  # noqa: BLE001 — the panel says it, the log keeps why
            logger.warning("competitor read not queued: %s: %s", type(exc).__name__, exc)
            async with self:
                self.competitor_busy = ""
                self.competitor_error = reels_competitors_vm.READ_FAILED
            return
        rivals = await _competitor_rows(tenant_id, brand_id)
        async with self:
            self.competitor_busy = ""
            if self._session_brand() != target:
                return
            # a refused press (the daily cap) queues no read: its answer is the row's line
            self.competitor_rows = reels_competitors_vm.with_answer(
                rivals if rivals is not None else self.competitor_rows, key, answer
            )

    @rx.event(background=True)
    async def refresh_competitors(self, _shown: str = "") -> Any:
        """The panel's browser clock, while a manual read is in flight — mounted outside
        the drawer, so it keeps going with the drawer closed: read the rows again
        (Postgres, free). When a read has just ended, the lists are read again too, so its
        reels show under «Competidores»; with the drawer closed a toast says how it ended
        (open, the row's own line says it)."""
        async with self:
            target = self._session_brand()
            before = {r["key"]: r.get("state", "") for r in self.competitor_rows}
        if target is None:
            return None
        rivals = await _competitor_rows(*target)
        if rivals is None:
            return None
        async with self:
            if self._session_brand() != target:
                return None
            self.competitor_rows = rivals
            closed = not self.competitors_open
            # the lists only when the reels screen has painted them (not from the brand
            # page before the reels screen ever opened)
            lists = self.screen != ""
        finished = reels_competitors_vm.ended(before, rivals)
        if not finished:
            return None
        toasts = [
            rx.toast.success(text)
            if tone == "ok"
            else rx.toast.warning(text)
            if tone == "warn"
            else rx.toast.error(text)
            for tone, text in finished
        ]
        return [*([DiscoverReelsState.refilter] if lists else []), *(toasts if closed else [])]

    # -- RF-14: «Buscar reels nuevos» ----------------------------------------------------

    @rx.var
    def search_label(self) -> str:
        """The button's accessible name: what it does, or that it is searching."""
        return (
            reels_search_vm.BUSY_LABEL
            if self.searching or self.search_pressing
            else reels_search_vm.BUTTON_LABEL
        )

    @rx.event(background=True)
    async def search_reels(self) -> Any:
        """«Buscar reels nuevos»: queue the brand's search of today — once — inside the
        business's cap. It only QUEUES: the reels-worker pays (ADR 42 R4/R9). Once the day's
        search was made, or with the cap spent, it reads the list again (free) and says
        so once. A second press while the first is in flight is ignored."""
        async with self:
            if self.search_pressing or self.searching:
                return None
            target = self._session_brand()
            if target is None:
                return None
            # the search pays: only for the business logged in NOW, never the cards' one
            # while another session's read is still on its way
            auth = await self.get_state(AuthState)
            if str(target[0]) != auth.session_tenant_id:
                return None
            self.search_pressing = True
        answer: SearchNow | None = None
        try:
            answer = await asyncio.to_thread(reels_discovery.search_reels_now, *target)
        except Exception as exc:  # noqa: BLE001 — the toast says it, the log keeps why
            logger.warning("reels search not queued: %s: %s", type(exc).__name__, exc)
        outcome = reels_search_vm.after_press(answer)
        async with self:
            self.search_pressing = False
            if self._session_brand() != target:
                return None
            self.searching = outcome.searching
        reload = [DiscoverReelsState.refilter] if outcome.reload else []
        return [
            accounts_view.DiscoverAccountsState.hide,
            compare_view.AccountCompareState.hide,
            *reload,
            *_search_toast(outcome),
        ]

    @rx.event(background=True)
    async def refresh_search(self, _shown: str = "") -> Any:
        """The search's browser clock, while it runs (`_ticker`, every `POLL_SECONDS`): look
        at it again (Postgres, free). When it ended, the list is read again by itself — no
        message, even when nothing new came; the cap's sentence when the cap stopped it."""
        async with self:
            if not self.searching:
                return None
            target = self._session_brand()
        if target is None:
            return None
        outcome = reels_search_vm.after_look(await _search_state(*target))
        async with self:
            if self._session_brand() != target or not self.searching:
                return None
            self.searching = outcome.searching
        if outcome.searching:
            return None
        return [DiscoverReelsState.refilter, *_search_toast(outcome)]

    @rx.event(background=True)
    async def tick(self, _shown: str = "") -> None:
        """The browser clock (`_ticker`, every `POLL_SECONDS`, only while `waiting`: the
        first run in flight, or a failed run the worker will try again): read the view
        again — a database read, free; it never queues a run nor marks the brand — until
        the view model says the screen stops waiting (the clock is gone with it)."""
        async with self:
            if (
                not self.waiting
                or self._ticking
                or not self._brand_id
                or time.time() - self._read_at < POLL_SECONDS / 2
            ):
                return
            self._ticking = True
            load_id = self._load_id
            filters = self._filters()
            tenant_id = tenant_uuid(self._cards_tenant_id)
            brand_id = UUID(self._brand_id)
        shown: reels_ideas_vm.IdeasScreen | None = None
        try:
            if tenant_id is not None:
                shown = await asyncio.to_thread(
                    reels_discovery.load_ideas,
                    tenant_id,
                    brand_id,
                    first_run=False,
                    filters=filters,
                )
        except Exception as exc:  # noqa: BLE001 — the screen stays; the next tick retries
            logger.warning("reel ideas re-read failed: %s: %s", type(exc).__name__, exc)
        async with self:
            self._ticking = False
            if (
                shown is not None
                and tenant_id is not None
                and await _still_mine(self, load_id, tenant_id)
            ):
                self._show(shown)

    @rx.event
    def leave(self) -> Any:
        """The view left the page: a read still in flight never paints (and the
        «preparando» clock unmounts with the view). The next visit opens on the inspiring
        side (Deivid, 2026-11-27), whatever side was on screen when the owner left. The
        «once» markers of `?lado=` / `?abrir=` start over too: every new round trip through
        «Cambiar competidores» leaves this screen first, so it opens the panel there and
        comes back on the competitors' side again (independent review)."""
        self._load_id = fresh_mark()
        self._side_arrival = ""
        self._arrival_opened = ""
        if self.filter_kind != KIND_REFERENTE:
            self._set_choice(reels_filters_vm.switch_side(self._choice(), self._accounts))
        self.playing_key = ""
        self.sheet = ""
        self.filtering = False
        self.more_loading = False
        # RF-10: nothing of «Comparar cuentas» stays; a return to `?comparar=` reopens it
        return compare_view.AccountCompareState.forget

    @rx.event
    def play(self, key: str) -> None:
        """Play the reel `key` inside its card, in the network's own player."""
        self.playing_key = key

    @rx.event
    def stop(self) -> None:
        self.playing_key = ""

    #: Reels whose own MP4 would not play (the copy in R2 was purged, or the signed CDN
    #: URL died early): they play in the network's embed instead.
    failed_videos: list[str] = []

    @rx.event
    def video_failed(self, key: str) -> None:
        if key not in self.failed_videos:
            self.failed_videos = [*self.failed_videos, key]

    #: Reels whose cover would not load (no copy in R2 and a CDN link already dead, R12):
    #: their card shows the placeholder instead.
    failed_covers: list[str] = []

    @rx.event
    def cover_failed(self, key: str) -> None:
        if key not in self.failed_covers:
            self.failed_covers = [*self.failed_covers, key]

    #: Cards whose «Detalles» is open (an accordion under the figures).
    expanded: list[str] = []

    @rx.event
    def toggle_details(self, key: str) -> None:
        if key in self.expanded:
            self.expanded = [k for k in self.expanded if k != key]
        else:
            self.expanded = [*self.expanded, key]

    def _card(self, key: str) -> dict[str, str] | None:
        return next((c for c in self._cards if c.get("key") == key), None)

    @rx.event(background=True)
    async def replicate(self, key: str) -> AsyncIterator[rx.event.EventSpec]:
        """«Hacer uno parecido» (ADR 44 UI-1, m-24921075): only a server-held card of
        this session opens the create flow on «Qué mostrar» (`/create?paso=1`), with
        «‹ Ideas para tus reels» in its head. The business is sealed once, from the
        session (ADR 43 §2.4), and checked again before anything is applied.

        What it touches: the copy of the reel's video the run kept (or its CDN link
        while fresh) for the Clip's reference, and the reel's shared analysis — reused
        when it is `ok`, moved ahead or queued for the `reels-worker` otherwise
        (`reels_discovery.request_similar`). Never ScrapeCreators, never the model:
        Reflex never analyses a reel (F5)."""
        async with self:
            if self.replicating:
                return
            self.replicate_error = ""
            auth = await self.get_state(AuthState)
            tenant_id = tenant_uuid(auth.session_tenant_id)
            creative = await self.get_state(CreativeState)
            card = self._card(key)
            if tenant_id is None or self._cards_tenant_id != str(tenant_id):
                self.replicate_error = "Vuelve a abrir los reels de tu marca para continuar."
                return
            if card is None or card.get("affinity") not in reels_ai.FITS:
                self.replicate_error = "Este reel ya no está en la selección. Elige otro."
                return
            if card.get("can_replicate") != "1":
                # its video was not kept (R2): nothing to prepare the reference from
                self.replicate_error = reels_ideas_vm.CANNOT_REPLICATE
                return
            if creative.gen_generating or creative.gen_mode != "discover":
                return
            product = (creative.selected_product_id, creative.product_source)
            card = dict(card)
            self.replicating = key
        try:
            imported = await asyncio.to_thread(import_reference, tenant_id, card)
        except Exception as exc:
            logger.warning("reel reference failed: %s", type(exc).__name__)
            async with self:
                self.replicating = ""
                self.replicate_error = (
                    str(exc) if isinstance(exc, ReelReferenceUnavailable) else PREPARE_FAILED
                )
            return
        # after the reference is ready, so a failed one never spends the platform's
        # on-demand analysis quota; a failed request never costs the owner the flow
        asked = await asyncio.to_thread(reels_discovery.request_similar, tenant_id, card)
        analysis_id = str(asked.id) if asked is not None and asked.id is not None else ""
        # UI-2: what the request answered, kept even without an id (`no_video`,
        # `daily_limit`), so «Qué mostrar» (step 1) can say why it will not wait
        analysis_status = asked.status if asked is not None else reel_wait_vm.OUTCOME_UNASKED
        async with self:
            self.replicating = ""
            auth = await self.get_state(AuthState)
            creative = await self.get_state(CreativeState)
            if (
                auth.session_tenant_id != str(tenant_id)
                or creative.gen_mode != "discover"
                or creative.gen_generating
                or product != (creative.selected_product_id, creative.product_source)
            ):
                return
            creative._apply_reel_reference(card, imported, analysis_id, analysis_status)
            self.playing_key = ""
        # no `?analisis=`: the id rides in the server-side state only, and «Qué mostrar»'s wait
        # (UI-2) polls it from there (`CreativeState.poll_reel_analysis`); coming back
        # via the card asks again and gets the same id (`request_analysis`)
        yield go_to_step("/create", 1)


async def _competitor_rows(tenant_id: UUID, brand_id: UUID) -> list[dict[str, str]] | None:
    """RF-05: the competitors panel's rows (Postgres only, free); None when they could not
    be read — the panel keeps what it showed and the rest of the screen goes on."""
    try:
        return await asyncio.to_thread(reels_discovery.competitor_rows, tenant_id, brand_id)
    except Exception as exc:  # noqa: BLE001 — the ideas must show whatever happens here
        logger.warning("competitors panel unreadable: %s: %s", type(exc).__name__, exc)
        return None


async def _search_state(tenant_id: UUID, brand_id: UUID) -> SearchNow | None:
    """RF-14: today's «Buscar reels nuevos» of the brand (Postgres only, free); None when
    it could not be read — the button keeps what it showed and the screen goes on."""
    try:
        return await asyncio.to_thread(reels_discovery.search_state, tenant_id, brand_id)
    except Exception as exc:  # noqa: BLE001 — the ideas must show whatever happens here
        logger.warning("reels search state unreadable: %s: %s", type(exc).__name__, exc)
        return None


def _search_toast(outcome: reels_search_vm.Outcome) -> list[Any]:
    """The search's one notice, as a toast that replaces any earlier one (`TOAST_ID`)."""
    if not outcome.notice:
        return []
    show = {
        reels_search_vm.TONE_INFO: rx.toast.info,
        reels_search_vm.TONE_WARN: rx.toast.warning,
    }.get(outcome.tone, rx.toast.error)
    return [show(outcome.notice, id=reels_search_vm.TOAST_ID)]


async def _still_mine(state: Any, load_id: int, tenant_id: UUID) -> bool:
    """`state`'s read `load_id` is still the live one, for the tenant still logged in.
    Called inside `async with state`."""
    auth = await state.get_state(AuthState)
    # the session's tenant on the right: `test_auth_state`'s guard (only auth_state
    # writes it) reads an equality with it on the left as an assignment
    return state._load_id == load_id and str(tenant_id) == auth.session_tenant_id


async def _settle(task: asyncio.Task[None] | None) -> None:
    """Wait for the «last opened» mark after the screen was painted; it never raises
    (`reels_discovery.mark_opened`), and nothing it does may reach the owner."""
    if task is not None:
        with contextlib.suppress(Exception):
            await task


# --------------------------------------------------------------------------------------
# view
# --------------------------------------------------------------------------------------


class _ReelVideo(rx.el.Video):
    """The reel's own MP4. Reflex's `video` element declares no `error` trigger; this
    one does, so a signed CDN URL that already died hands the card over to the
    network's embed (`DiscoverReelsState.video_failed`)."""

    on_error: rx.EventHandler[rx.event.no_args_event_spec]


class _ReelCover(rx.el.Img):
    """The reel's cover. Reflex's `img` declares no `error` trigger either; this one
    does, so a CDN picture that expired shows the card's placeholder instead of a broken
    image (`DiscoverReelsState.cover_failed`)."""

    on_error: rx.EventHandler[rx.event.no_args_event_spec]


def _detail(label: str, value: rx.Var[str] | str) -> rx.Component:
    return rx.fragment(
        rx.text(label, size="1", color=T.TEXT_MUTED),
        rx.text(value, size="1", weight="medium"),
    )


def _reel_media(reel: rx.Var[dict[str, str]]) -> rx.Component:
    """The card's picture, and its player (§ request 2026-10-15): the cover — or, when
    there is none or it would not load, the film placeholder — with its badges (RF-09),
    the network and the length over it (`reels_badges_view`); a click plays JUST the
    video in its place — the reel's own MP4 (`reel["play"]`: the copy kept in R2, else
    the network's CDN link while it is under 20 h old, m-25205412), no page around it —
    or, when there is neither or it would not play, the network's own embed. While it
    plays (RF-09, Deivid 2026-11-30): over our own MP4 the badges stay top-left, as on
    the cover; the network's embed gets nothing over it (it would cover TikTok's header),
    so there the badges, the network and the length sit on a line under the video
    (`reels_badges_view.playing_line`)."""
    key = reel["key"]
    has_cover = (reel["cover"] != "") & ~DiscoverReelsState.failed_covers.contains(key)
    cover = rx.box(
        rx.cond(
            has_cover,
            _ReelCover.create(
                src=BACKEND_BASE + reel["cover"],
                alt="",
                loading="lazy",
                class_name="q-dr-cover-img",
                on_error=DiscoverReelsState.cover_failed(key),
            ),
            # RF-02: a reviewed reel (not an idea) keeps no copy of its cover (its CDN link
            # lives ~4 days): the placeholder says so instead of looking broken
            rx.center(
                rx.vstack(
                    rx.icon("film", size=28, color=T.TEXT_FAINT, aria_hidden="true"),
                    rx.text(
                        reels_filters_vm.COVER_GONE,
                        size="1",
                        color=T.TEXT_MUTED,
                        text_align="center",
                    ),
                    spacing="2",
                    align="center",
                ),
                class_name="q-dr-cover-img q-dr-cover-empty",
            ),
        ),
        reels_badges_view.cover_badges(reel),
        reels_badges_view.cover_marks(reel),
        rx.center(rx.icon("play", size=22), class_name="q-dr-play", aria_hidden="true"),
        class_name="q-dr-cover",
    )
    # m-25205412: our own player plays `play` — the copy kept in R2 (a backend path, read
    # by `Range`), else the CDN link while it is under 20 h old; with neither, or when it
    # would not play, the network's embed is the last resort
    play = reel["play"].to(str)
    play_src = rx.cond(play.startswith("/"), BACKEND_BASE + play, play)
    embed_only = DiscoverReelsState.failed_videos.contains(key) | (play == "")
    player = rx.box(
        rx.cond(
            embed_only,
            rx.el.iframe(
                src=reel["embed"],
                title="Reproductor del reel",
                allow="autoplay; fullscreen; encrypted-media; picture-in-picture",
                allow_full_screen=True,
                class_name="q-dr-embed",
            ),
            _ReelVideo.create(
                src=play_src,
                auto_play=True,
                controls=True,
                loop=True,
                plays_inline=True,
                preload="auto",
                class_name="q-dr-video",
                on_error=DiscoverReelsState.video_failed(key),
            ),
        ),
        rx.icon_button(
            rx.icon("x", size=14),
            size="1",
            variant="solid",
            color_scheme="gray",
            high_contrast=True,
            radius="full",
            aria_label="Cerrar video",
            title="Cerrar video",
            on_click=DiscoverReelsState.stop,
            class_name="q-dr-close",
        ),
        # RF-09 (Deivid, 2026-11-30): our own `<video>` has no header of the network, and
        # its controls sit at the bottom — the badges stay top-left over it, as on the cover
        # (the close button is top-right)
        rx.cond(~embed_only, reels_badges_view.cover_badges(reel)),
        class_name=rx.cond(embed_only, "q-dr-cover q-dr-cover--embed", "q-dr-cover"),
    )
    return rx.cond(
        DiscoverReelsState.playing_key == key,
        # RF-09: nothing over the network's embed (it would cover TikTok's header) — there
        # the badges, the network and the length go to the line under the video
        rx.fragment(player, rx.cond(embed_only, reels_badges_view.playing_line(reel))),
        rx.el.button(
            cover,
            type="button",
            on_click=DiscoverReelsState.play(key),
            class_name="q-dr-cover-button",
            # RF-09: «Ver el reel aquí» plus its badges (the label hides what is painted)
            aria_label=reel["cover_label"],
        ),
    )


def _transcript_block(reel: rx.Var[dict[str, str]]) -> rx.Component:
    """What is said in the reel, as the run stored it (ADR 42 R7: the screen never pays
    for a transcript) — «no tiene voz» when it was transcribed and says nothing, nothing
    at all when it never was."""
    return rx.cond(
        reel["transcript"] != "",
        rx.vstack(
            rx.hstack(
                rx.icon("captions", size=13, color=T.TEXT_MUTED),
                rx.text("Lo que se dice", size="1", weight="medium"),
                spacing="1",
                align="center",
            ),
            rx.text(reel["transcript"], size="1", color=T.TEXT_MUTED, class_name="q-dr-transcript"),
            spacing="1",
            align_items="start",
            width="100%",
        ),
        rx.cond(
            reel["transcript_state"] == "none",
            rx.text("Este video no tiene voz.", size="1", color=T.TEXT_MUTED),
        ),
    )


def _details_panel(reel: rx.Var[dict[str, str]]) -> rx.Component:
    """Everything else about the reel (§ request 2026-10-15): a «Detalles» bar that
    opens the card downwards — an accordion, by click, the same on a phone — with the
    other figures, the caption, the sound, why it is of the rubro and the transcript."""
    figures = rx.box(
        # RF-09: the «En ascenso» figure in full words (a phone has no tooltip)
        rx.cond(
            reel["lift_figure"] != "",
            _detail(reels_badges_vm.LIFT_DETAIL, reel["lift_figure"]),
        ),
        rx.cond(
            reel["top_rubro"] != "",
            _detail(reels_badges_vm.TOP_DETAIL, reels_badges_vm.TOP_WORDS),
        ),
        _detail("Me gusta", reel["likes"]),
        _detail("Comentarios", reel["comments"]),
        rx.cond(reel["saves"] != "", _detail("Guardados", reel["saves"])),
        rx.cond(reel["seconds"] != "", _detail("Duración", reel["seconds"])),
        _detail("Publicado", reel["age"]),
        class_name="q-dr-figures",
    )
    panel = rx.vstack(
        figures,
        rx.cond(
            reel["caption"] != "",
            rx.text(reel["caption"], size="1", color=T.TEXT_MUTED, class_name="q-dr-caption"),
        ),
        rx.cond(
            reel["sound"] != "",
            rx.hstack(
                rx.icon("music", size=12, color=T.TEXT_FAINT, flex_shrink="0"),
                rx.text(reel["sound"], size="1", color=T.TEXT_MUTED, class_name="q-dr-ellipsis"),
                spacing="1",
                align="center",
                width="100%",
            ),
        ),
        rx.cond(
            reel["reason"] != "",
            rx.hstack(
                rx.icon("sparkles", size=12, color=T.TEXT_FAINT, flex_shrink="0"),
                rx.text(reel["reason"], size="1", color=T.TEXT_MUTED),
                spacing="1",
                align="start",
                width="100%",
            ),
        ),
        _transcript_block(reel),
        rx.link(
            rx.hstack(
                rx.icon("external-link", size=13),
                rx.text("Abrir en ", reel["network_label"], size="1"),
                spacing="1",
                align="center",
            ),
            href=reel["url"],
            is_external=True,
        ),
        spacing="2",
        width="100%",
        align_items="start",
        class_name="q-dr-more-panel",
    )
    open_ = DiscoverReelsState.expanded.contains(reel["key"])
    return rx.box(
        rx.el.button(
            rx.text(rx.cond(open_, "Menos", "Detalles"), size="1", weight="medium"),
            rx.icon(rx.cond(open_, "chevron-up", "chevron-down"), size=14),
            type="button",
            class_name="q-dr-more-bar",
            aria_expanded=rx.cond(open_, "true", "false"),
            on_click=DiscoverReelsState.toggle_details(reel["key"]),
        ),
        rx.cond(open_, panel),
        class_name="q-dr-more",
    )


def _reel_tile(reel: rx.Var[dict[str, str]], *, more: bool = False) -> rx.Component:
    """One idea as the «C» card — see `_tile` (two parameters: `rx.foreach` takes it)."""
    return _tile(reel, more=more)


def _pending_tile(reel: rx.Var[dict[str, str]]) -> rx.Component:
    """RF-07a: a kept reel of the account just followed, under review — the reviewed
    reel's card, its grey line saying it is being checked with the products."""
    from .discover_accounts_vm import FOLLOWED_PENDING_NOTE

    return _tile(reel, more=True, note=FOLLOWED_PENDING_NOTE)


def _tile(reel: rx.Var[dict[str, str]], *, more: bool = False, note: str = "") -> rx.Component:
    """One idea as the «C» card (§ request 2026-10-15): the picture with how it does
    against its own account, who and how many views, what it is (format and hook), the
    rest folded into «Detalles», what its analysis saw, and «Hacer uno parecido».
    `more` (RF-02/RF-13): a reviewed reel after the ideas — the same card without «Hacer uno
    parecido» (its video was not kept); in its place, a grey line that says why
    (`MORE_ONLY_LOOK`, styled as `CANNOT_REPLICATE`) — or `note`, when given (RF-07a: a
    reel of the account just followed, not reviewed yet)."""
    if more:
        foot: rx.Component = rx.text(
            note or reels_filters_vm.MORE_ONLY_LOOK,
            size="2",
            color=T.TEXT_MUTED,
            class_name="q-dr-replicate-help",
        )
    else:
        # founder, 2026-11-04: only when the run kept the reel's video (R2) — the
        # reference is prepared from that copy, never from a link the browser holds
        foot = rx.cond(
            reel["can_replicate"] == "1",
            _replicate(reel),
            rx.text(
                reels_ideas_vm.CANNOT_REPLICATE,
                size="2",
                color=T.TEXT_MUTED,
                class_name="q-dr-replicate-help",
            ),
        )
    return card(
        rx.vstack(
            _reel_media(reel),
            rx.vstack(
                rx.hstack(
                    rx.text(reel["handle"], size="2", weight="bold", class_name="q-dr-ellipsis"),
                    rx.spacer(),
                    rx.text(reel["age"], size="1", color=T.TEXT_MUTED, white_space="nowrap"),
                    spacing="2",
                    align="center",
                    width="100%",
                ),
                # the three figures that rank a reel (§ 2026-10-15): «2.7M vistas ·
                # 92K/día · 15%» — views, views per day since it was published, and
                # interactions over views
                rx.hstack(
                    rx.text(reel["views"], " vistas", size="3", weight="medium"),
                    rx.cond(
                        reel["per_day"] != "",
                        rx.fragment(
                            rx.text("·", size="3", color=T.TEXT_FAINT),
                            rx.text(reel["per_day"], size="3", weight="medium"),
                        ),
                    ),
                    rx.cond(
                        reel["engagement"] != "",
                        rx.fragment(
                            rx.text("·", size="3", color=T.TEXT_FAINT),
                            rx.text(
                                reel["engagement"],
                                size="3",
                                weight="medium",
                                title="Interacciones sobre vistas",
                            ),
                        ),
                    ),
                    spacing="2",
                    align="center",
                    wrap="wrap",
                    class_name="q-dr-figures-line",
                ),
                # § 2026-10-20: the shown reels are the product OR its category again, so
                # the card says which (it had no pill while only the product was shown)
                rx.hstack(
                    rx.cond(
                        reel["affinity"] == "categoria",
                        rx.box(
                            rx.text("Tu categoría", size="1"),
                            class_name="q-dr-tag q-dr-tag--muted",
                            title="La misma clase de oferta que vendes, sin ser tu producto",
                        ),
                        rx.box(rx.text("Tu producto", size="1"), class_name="q-dr-tag"),
                    ),
                    rx.cond(
                        reel["format"] != "",
                        rx.box(
                            rx.text(reel["format"], size="1"),
                            class_name="q-dr-tag q-dr-tag--muted",
                        ),
                    ),
                    _analysis_pill(reel),
                    spacing="1",
                    wrap="wrap",
                    align="center",
                ),
                spacing="1",
                width="100%",
                align_items="start",
            ),
            _details_panel(reel),
            foot,
            spacing="2",
            width="100%",
            align_items="start",
        ),
        padding="0.6rem",
        width="100%",
        class_name="q-dr-card",
        role="listitem",
        # Keep each card tied to its reel when the list changes.
        key=reel["key"],
    )


def _analysis_pill(reel: rx.Var[dict[str, str]]) -> rx.Component:
    """What the reel's shared analysis says, as a pill by tone (UI-1, design §13.7):
    «Aparece una persona» (info) when a person or a face was seen in some part, «Aún no
    lo revisamos» (neutral) without an `ok` analysis, «Lo estamos revisando» in line.
    Nothing when nothing was seen or the analysis could not tell — never «sin personas»."""
    return rx.match(
        reel["analysis"],
        (reels_ideas_vm.BADGE_PERSON, signal_pill(reels_ideas_vm.BADGE_PERSON_TEXT, "info")),
        (
            reels_ideas_vm.BADGE_NOT_ANALYZED,
            signal_pill(reels_ideas_vm.BADGE_NOT_ANALYZED_TEXT, "neutral"),
        ),
        (
            reels_ideas_vm.BADGE_LOOKING,
            signal_pill(reels_ideas_vm.BADGE_LOOKING_TEXT, "neutral"),
        ),
        rx.fragment(),
    )


def _replicate(reel: rx.Var[dict[str, str]]) -> rx.Component:
    """«Hacer uno parecido» (UI-1) and what it does, always visible (a phone has no
    hover): a 44 px button, its help in `size="2"`."""
    busy = DiscoverReelsState.replicating == reel["key"]
    return rx.vstack(
        rx.button(
            rx.cond(busy, loading_spinner("sm"), rx.icon("sparkles", size=14)),
            rx.cond(busy, reels_ideas_vm.SIMILAR_BUSY, reels_ideas_vm.SIMILAR_LABEL),
            size="2",
            width="100%",
            min_height="44px",
            variant="soft",
            on_click=DiscoverReelsState.replicate(reel["key"]),
            disabled=(DiscoverReelsState.replicating != "") | CreativeState.gen_generating,
            class_name="q-dr-replicate",
        ),
        rx.text(
            REPLICATE_HELP,
            size="2",
            color=T.TEXT_MUTED,
            class_name="q-dr-replicate-help",
        ),
        spacing="1",
        width="100%",
        align_items="start",
    )


# --------------------------------------------------------------------------------------
# RF-02: the filter bar (m-25119460) — RF-13 (m-25120327): the system's pieces only
# --------------------------------------------------------------------------------------

#: Each single-choice axis → its state var.
_STATE_VALUE = {
    AXIS_NETWORK: lambda: DiscoverReelsState.filter_network,
    AXIS_DURATION: lambda: DiscoverReelsState.filter_duration,
    AXIS_REGION: lambda: DiscoverReelsState.filter_region,
}
#: Which row of the bar shows depends on the BAR's width, not the window's (Deivid's live
#: tests, 2026-11-26: at 1024 px the sidebar and «¿Qué creamos?» leave it ~376 px): the
#: bar is a CSS size container (`.q-reels-bar`, assets/qualify-creative.css) and from
#: `WIDE_FROM_PX` of it the chips row (`__wide`) shows, below it the three buttons
#: (`__narrow`). RF-02b (m-25119463, 2026-11-27): four chips, the side button and two
#: 44 px icons, with room kept for «Descubrir cuentas nuevas» — the sum is in the CSS rule.
BAR_CLASS = "q-reels-bar"
_WIDE_CLASS = "q-reels-bar__wide"
_NARROW_CLASS = "q-reels-bar__narrow"
WIDE_FROM_PX = 780
#: RF-14: the words of «Buscar reels nuevos» on the wide bar show only from
#: `SEARCH_WORDS_FROM_PX` of bar (`.q-reels-bar__search-words`, assets/qualify-creative.css):
#: below it the four chips, the side button and the «Quitar filtros» icon leave no room, and
#: the line must never wrap — the button keeps its icon, its accessible name and its `title`.
SEARCH_WORDS_FROM_PX = 920
_SEARCH_WORDS_CLASS = "q-reels-bar__search-words"
#: RF-07a: «Descubrir cuentas nuevas»'s words on the wide bar show from
#: `DISCOVER_WORDS_FROM_PX` of bar (`.q-reels-bar__discover-words`), after the search
#: button's; below it, its icon only (the sum is in the CSS rule).
DISCOVER_WORDS_FROM_PX = 1130
#: RF-07a: the narrow row is [Filtros · N | side | telescope | search]. «Filtros» shows its
#: words from `FILTERS_WORDS_FROM_PX` of bar (its icon and count only below); the side
#: button is its words only on this row (8e51a998). The sums are in the CSS rule.
FILTERS_WORDS_FROM_PX = 368
_FILTERS_CLASS = "q-reels-bar__filters"
_FILTERS_WORDS_CLASS = "q-reels-bar__filters-words"
_FILTERS_COUNT_CLASS = "q-reels-bar__filters-count"
#: An option row of the «Filtros» sheet, the desktop dropdowns and the competitors drawer:
#: `.q-reels-option.rt-Button` (assets/qualify-creative.css) puts its mark and words on the
#: left edge — Radix's `.rt-BaseButton` centres a button's content and beats an inline
#: `justify-content`.
_OPTION_CLASS = "q-reels-option"
SEARCH_BUTTON_ID = "reels-search"
SEARCH_CHIP_ID = "reels-search-chip"
#: The marks of an option (lucide, painted with the system's tokens): a radio is a ring
#: that fills, a checkbox an empty square that gets its check — never an empty gap.
_MARKS = {"radio": ("circle-dot", "circle"), "checkbox": ("square-check", "square")}
#: One line that ends in «…» when it has no room (Radix's `truncate` prop reaches Reflex
#: 0.10 as an invalid `truncate: true` CSS rule, so the three properties are written out).
_ELLIPSIS = {"white_space": "nowrap", "overflow": "hidden", "text_overflow": "ellipsis"}
#: The phone's chips: a little less side padding than Radix's size 2 (12 px), so the
#: lines hold 2 or 3 of them at 375 px; the height stays the 44 px target.
_CHIP_PAD = {"padding_left": "0.625rem", "padding_right": "0.625rem"}
#: The bar's buttons and the sheet's rows: the 44 px target (docs/design-system.md §8).
_TARGET = "44px"
#: The least width of a filter chip on the wide bar: it holds a short name with no filter
#: («Duración ▾»). The five grow from their content (`flex: 1 1 auto`), so a chosen value
#: takes more of the bar and only ends in «…» when there is no room; whole in `title`.
_CHIP_MIN = "5.5rem"


def _option_row(
    label: str | rx.Var[str],
    chosen: rx.Var[bool],
    on_click: Any,
    *,
    role: str,
    detail: str | rx.Var[str] | None = None,
) -> rx.Component:
    """One option of a filter (and one competitor of RF-05's drawer): a 44 px `ghost`
    Radix button (the skin's row button, §5.5) — a radio for the single-choice axes, a
    checkbox for «Cuenta» and the competitors, read as such by a screen reader — with
    its mark always drawn: the empty ring or square when it is not chosen (RF-13). Its
    mark and words sit on the left edge, under the group's name, with the second line too
    (`_OPTION_CLASS`; Deivid, 2026-11-26: Radix's base button centred them)."""
    on, off = _MARKS[role]
    return rx.button(
        # two static icons, not one named at run time: the mark paints with the row
        rx.cond(
            chosen,
            rx.icon(
                on,
                size=T.ICON_MD,
                color=T.tone_color("accent", 11),
                flex_shrink="0",
                aria_hidden="true",
            ),
            rx.icon(off, size=T.ICON_MD, color=T.TEXT_MUTED, flex_shrink="0", aria_hidden="true"),
        ),
        rx.vstack(
            rx.text(
                label,
                size="2",
                weight=rx.cond(chosen, "medium", "regular"),
                color=T.TEXT_STRONG,
            ),
            *([rx.text(detail, size="1", color=T.TEXT_MUTED)] if detail is not None else []),
            spacing="0",
            align_items="start",
            min_width="0",
        ),
        type="button",
        variant="ghost",
        color_scheme="gray",
        size="2",
        role=role,
        aria_checked=rx.cond(chosen, "true", "false"),
        on_click=on_click,
        width="100%",
        min_height=_TARGET,
        height="auto",
        margin="0",
        padding="0.35rem 0.75rem",
        box_sizing="border-box",
        class_name=_OPTION_CLASS,
        text_align="start",
        gap="0.6rem",
    )


def _options(*rows: rx.Component, role: str, label: str) -> rx.Component:
    return rx.flex(
        *rows, direction="column", spacing="1", width="100%", role=role, aria_label=label
    )


def _region_row(
    option: rx.Var[dict[str, str]], current: rx.Var[str], *, close: bool
) -> rx.Component:
    """One «País» option (a state row): «Todas», «Tu país» over the country's name,
    «Locales» over the city's name — the same two-line row as an account of «Cuenta»."""
    value = option["value"].to(str)
    row = _option_row(
        option["label"].to(str),
        current == value,
        DiscoverReelsState.set_filter(AXIS_REGION, value),
        role="radio",
        detail=option["detail"].to(str),
    )
    return rx.popover.close(row) if close else row


def _single_options(axis: str, *, close: bool) -> rx.Component:
    """«Todos» and the axis' options. `close`: each option also closes the desktop
    dropdown it sits in (the phone's sheet closes from the state)."""
    current = _STATE_VALUE[axis]()
    if axis == AXIS_REGION:
        # «País»: what it offers depends on the business (its country, its city): state
        return _options(
            rx.foreach(
                DiscoverReelsState.region_options,
                lambda option: _region_row(option, current, close=close),
            ),
            role="radiogroup",
            label=AXIS_LABELS[axis],
        )
    rows = []
    for option in reels_filters_vm.single_options(axis):
        row = _option_row(
            option["label"],
            current == option["value"],
            DiscoverReelsState.set_filter(axis, option["value"]),
            role="radio",
        )
        rows.append(rx.popover.close(row) if close else row)
    return _options(*rows, role="radiogroup", label=AXIS_LABELS[axis])


def _account_options(*, close: bool = False) -> rx.Component:
    """«Todas» and every account the brand labelled (one or several, checkboxes) and, under
    them, RF-10's line and «Comparar cuentas» (live with 2 or 3 ticked). `close`: in the
    desktop dropdown, a live press also closes it; in the phone's sheet, the sheet."""
    S = DiscoverReelsState
    picker = compare_view.picker_block(
        S.filter_accounts.length(),
        S.filter_accounts,
        S.filter_kind,
        S.compare_line,
    )
    if close:
        ready = (S.filter_accounts.length() >= 2) & (S.filter_accounts.length() <= 3)
        picker = rx.cond(ready, rx.popover.close(rx.box(picker, width="100%")), picker)
    rows = _options(
        _option_row(
            reels_filters_vm.ALL_LABELS[AXIS_ACCOUNT],
            S.filter_accounts.length() == 0,
            S.all_accounts,
            role="checkbox",
        ),
        rx.foreach(
            S.account_options,
            lambda option: _option_row(
                option["label"],
                S.filter_accounts.contains(option["key"]),
                S.toggle_account(option["key"]),
                role="checkbox",
                detail=option["detail"],
            ),
        ),
        rx.cond(
            S.account_options.length() == 0,
            rx.text(
                reels_filters_vm.NO_ACCOUNTS_OPTION,
                size="2",
                color=T.TEXT_MUTED,
                padding="0.5rem 0.75rem",
            ),
        ),
        role="group",
        label=AXIS_LABELS[AXIS_ACCOUNT],
    )
    # with no account to offer there is nothing to compare: no line, no button
    return rx.vstack(
        rows,
        rx.cond(S.account_options.length() > 0, picker),
        spacing="2",
        width="100%",
        align_items="stretch",
    )


def _axis_options(axis: str, *, close: bool) -> rx.Component:
    """An axis' options, in its desktop dropdown (`close`) or its group of the sheet:
    «Cuenta» picks several (of the side on screen)."""
    if axis == AXIS_ACCOUNT:
        return _account_options(close=close)
    return _single_options(axis, close=close)


def _only_with_places(axis: str, piece: rx.Component) -> rx.Component:
    """«País» shows only when the business has a country or a city to offer: a chip or a
    group with «Todas» alone would choose nothing."""
    if axis != AXIS_REGION:
        return piece
    return rx.cond(DiscoverReelsState.has_places, piece)


def _axis_value(axis: str) -> rx.Var[str]:
    return DiscoverReelsState.filter_values[axis].to(str)


def _axis_on(axis: str) -> rx.Var[bool]:
    S = DiscoverReelsState
    if axis == AXIS_ACCOUNT:
        return S.filter_accounts.length() > 0
    return _STATE_VALUE[axis]() != ""


def _chip_text(axis: str, *, name: bool = False) -> rx.Var[str]:
    """A filter chip's face, or (`name`) its accessible name (`DiscoverReelsState.chip_texts`)."""
    key = f"{axis}_name" if name else axis
    return DiscoverReelsState.chip_texts[key].to(str)


def _chip_face(axis: str) -> list[rx.Component]:
    """A filter chip's face, on a phone and on a desktop alike (RF-13, option A, Deivid
    2026-11-26): ONE word — the short name («Canal», «Cuenta», «Duración», «País») while
    the axis narrows nothing, its value («Instagram», «2 cuentas», and the shorter «Te
    inspiran», «< 15 s» of `reels_filters_vm.CHIP_VALUES`) once it does — so the bar
    holds on one line on a desktop and 2 or 3 chips share a line on a phone. The full
    name, which contains that word, is the button's `aria_label` and `title`."""
    on = _axis_on(axis)
    return [
        rx.text(
            _chip_text(axis),
            size="2",
            weight=rx.cond(on, "medium", "regular"),
            as_="span",
            min_width="0",
            color=rx.cond(on, T.tone_color("accent", 11), T.TEXT_STRONG),
            **_ELLIPSIS,
        ),
    ]


def _filter_button(axis: str) -> rx.Component:
    """A filter's chip on the wide bar — «Canal ▾», «Instagram ▾» (`_chip_face`) — as a
    Radix button with the skin: `soft` (the accent wash) while the axis narrows the list,
    `surface` otherwise; `size="2"`, the target stays 44 px. Like a select (Deivid,
    2026-11-26: the chips looked crammed in the middle): the five filters fill the
    bar, growing from their content (`flex: 1 1 auto`: a long value takes more), the
    word on the left and the chevron on the right. Below its content only the word ends
    in «…», the whole name in `title`."""
    on = _axis_on(axis)
    return rx.button(
        *_chip_face(axis),
        rx.icon("chevron-down", size=T.ICON_SM, flex_shrink="0", aria_hidden="true"),
        type="button",
        variant=rx.cond(on, "soft", "surface"),
        size="2",
        min_height=_TARGET,
        flex="1 1 auto",
        min_width=_CHIP_MIN,
        justify_content="space-between",
        overflow="hidden",
        aria_label=_chip_text(axis, name=True),
        title=_chip_text(axis, name=True),
        **_CHIP_PAD,
    )


def _dropdown(axis: str) -> rx.Component:
    """A desktop filter: its chip opens the options under it (Radix popover, the skin's
    glass; Escape gives the focus back to the chip). The options keep the long words."""
    options = _axis_options(axis, close=True)
    return rx.popover.root(
        rx.popover.trigger(_filter_button(axis)),
        rx.popover.content(
            options,
            side="bottom",
            align="start",
            size="1",
            min_width="15rem",
            max_height="22rem",
            overflow_y="auto",
        ),
    )


#: The narrow bar's «Filtros» button: its panel (from the bottom or the right) gives the
#: focus back to it however it closes (Escape, the backdrop, «Cerrar», «Listo»).
FILTERS_BUTTON_ID = "reels-filters"
SHEET_FOCUS_SCRIPT = (
    "window.setTimeout(function () {"
    f"  var b = document.getElementById('{FILTERS_BUTTON_ID}');"
    "  if (b && b.offsetParent !== null) { b.focus(); }"
    "}, 0);"
)
#: «Quitar filtros» on the wide bar disappears once pressed: the focus goes to the search
#: button, the next one on the line.
RESET_FOCUS_SCRIPT = (
    "window.setTimeout(function () {"
    f"  var b = document.getElementById('{SEARCH_BUTTON_ID}');"
    "  if (b && b.offsetParent !== null) { b.focus(); }"
    "}, 0);"
)
#: RF-02b, option C (Deivid 2026-11-26): the window width up to which «Filtros» opens a
#: sheet from the bottom — the app's phone width (the sidebar becomes a drawer there too,
#: assets/qualify.css); wider, its panel slides in from the right. Asked to the browser
#: at the press (`matchMedia`), so it is the window's width, not the bar's.
PHONE_MAX_PX = 640
PHONE_MEDIA = f"window.matchMedia('(max-width: {PHONE_MAX_PX}px)').matches"
#: The phone's line: «Filtros» and «Competidores» share it in equal parts (`flex: 1 1 0`);
#: RF-14's «Buscar reels nuevos» is a third button of only its icon, 44 px, at the end.
_PHONE_SLOT = {"flex": "1 1 0", "min_width": "0", "max_width": "100%", **_CHIP_PAD}


def _filters_button() -> rx.Component:
    """The narrow bar's «Filtros» (RF-13, Deivid 2026-11-26): one button for every axis,
    with « · N» while N of them narrow the list (`soft` then, as a filtered chip); it
    opens the one panel — from the bottom on a phone, from the right on a wider window
    (RF-02b, option C). Its accessible name says it in words: «Filtros: 2 activos»."""
    S = DiscoverReelsState
    return rx.button(
        rx.icon("sliders-horizontal", size=T.ICON_SM, flex_shrink="0", aria_hidden="true"),
        # RF-07a: its words go on a bar too narrow for them and the telescope
        # (`.q-reels-bar__filters-words`); its name keeps them, and it stays `soft` filtering
        rx.text(
            S.filters_texts["face"].to(str),
            as_="span",
            min_width="0",
            class_name=_FILTERS_WORDS_CLASS,
            **_ELLIPSIS,
        ),
        # with the icon alone, how many filters narrow the list, small, beside it
        rx.cond(
            S.filters_count != "",
            rx.box(
                tone_badge(S.filters_count, "accent"),
                class_name=_FILTERS_COUNT_CLASS,
                aria_hidden="true",
            ),
        ),
        type="button",
        id=FILTERS_BUTTON_ID,
        variant=rx.cond(S.filters_on, "soft", "surface"),
        size="2",
        min_height=_TARGET,
        overflow="hidden",
        # option C: the browser says whether the window is a phone's, and the panel opens
        # from the bottom (phone) or from the right (wider window)
        on_click=rx.call_script(PHONE_MEDIA, callback=S.open_filters),
        aria_label=S.filters_texts["name"].to(str),
        title=S.filters_texts["name"].to(str),
        aria_haspopup="dialog",
        aria_expanded=rx.cond(S.sheet != "", "true", "false"),
        class_name=_FILTERS_CLASS,
        **_PHONE_SLOT,
    )


def _reset_button() -> rx.Component:
    """«Quitar filtros» on the wide bar (`RESET_SHORT`): shown while some filter narrows
    the lists, last on the line, after the search button. RF-02b, option B (Deivid
    2026-11-26): only its icon, the 44 px square like the search button beside it, with
    «Quitar filtros» as its accessible name and `title`; the skin's focus ring shows on
    the keyboard. On the narrow bar it lives in the «Filtros» panel's foot (`_sheet`)."""
    return rx.cond(
        DiscoverReelsState.filters_on,
        rx.icon_button(
            rx.icon("rotate-ccw", size=T.ICON_SM, aria_hidden="true"),
            type="button",
            variant="surface",
            size="2",
            min_height=_TARGET,
            min_width=_TARGET,
            margin="0",
            # the button goes away with the filters: the keyboard focus moves to the
            # search button beside it, never lost on the page (independent review)
            on_click=[DiscoverReelsState.reset_filters, rx.call_script(RESET_FOCUS_SCRIPT)],
            flex="0 0 auto",
            aria_label=reels_filters_vm.RESET_SHORT,
            title=reels_filters_vm.RESET_SHORT,
        ),
    )


def _search_button(*, icon_only: bool) -> rx.Component:
    """RF-14's «Buscar reels nuevos», right after «Competidores» on the bar's line (before
    «Quitar filtros», so it never moves when that one shows): on the wide bar with its
    words (only its icon while the bar is under `SEARCH_WORDS_FROM_PX`, so the line never
    wraps); on the
    narrow bar a third button of only its icon, the 44 px square, with the words as its
    accessible name and `title`. The icon is `radar` (Deivid, 2026-11-26: it looks for new
    reels, and a magnifier read as a field to type in; ux-designer before that: `refresh-cw`
    read as «Intentar de nuevo»). While the search runs it is busy — the spinner in place of its
    icon, hidden from screen readers (the screen's one `role="status"` says it), «Buscando…»
    as its words and its name, a press ignored — and never dead otherwise: once the day's
    search was made, a press reads the list again and says so (`reels_search_vm`)."""
    S = DiscoverReelsState
    busy = S.searching | S.search_pressing
    icon = rx.cond(
        busy,
        # the spinner's own `role="status"` hidden: one live region on screen, not two
        rx.box(loading_spinner("sm"), aria_hidden="true", display="inline-flex"),
        rx.icon("radar", size=T.ICON_SM, aria_hidden="true"),
    )
    common: dict[str, Any] = {
        "type": "button",
        "id": SEARCH_CHIP_ID if icon_only else SEARCH_BUTTON_ID,
        "on_click": S.search_reels,
        # aria-disabled, not disabled: the focus stays on the button while it is busy
        "aria_disabled": rx.cond(busy, "true", "false"),
        "aria_busy": rx.cond(busy, "true", "false"),
        "aria_label": S.search_label,
        "title": S.search_label,
        "variant": "surface",
        "size": "2",
        "min_height": _TARGET,
    }
    if icon_only:
        return rx.icon_button(icon, min_width=_TARGET, flex="0 0 auto", **common)
    return rx.button(
        icon,
        rx.text(
            S.search_label,
            as_="span",
            class_name=_SEARCH_WORDS_CLASS,
            min_width="0",
            **_ELLIPSIS,
        ),
        flex_shrink="0",
        overflow="hidden",
        min_width=_TARGET,
        max_width="100%",
        **_CHIP_PAD,
        **common,
    )


def _sheet_group(axis: str) -> rx.Component:
    """One axis in the «Filtros» sheet: its full name over its options (the same rows as
    the desktop dropdowns; «Cuenta» picks several; «País» ends with «Tu rubro: …»)."""
    options = _axis_options(axis, close=False)
    return rx.vstack(
        rx.text(AXIS_LABELS[axis], size="2", weight="medium", as_="div", padding_x="0.75rem"),
        options,
        spacing="1",
        width="100%",
        align_items="stretch",
    )


def _sheet(*, bottom: bool) -> rx.Component:
    """The «Filtros» panel of the narrow bar (RF-13, Deivid 2026-11-26): every axis —
    Canal, Cuenta (several, of the side on screen), Duración and País (RF-02b, only when
    the business has a place to offer) — each under its name, with the long words; each
    choice applies at once and the panel stays open. Its foot: «Quitar filtros» while a
    filter is on, and «Listo». The body scrolls when it is long. However it closes, the
    focus goes back to «Filtros». RF-02b, option C: two of them, as «Tus competidores»
    has — the sheet from the bottom on a phone (`bottom`), the drawer from the right on a
    wider window; `DiscoverReelsState.sheet_bottom` says which one is open."""
    S = DiscoverReelsState
    foot = rx.hstack(
        rx.cond(
            S.filters_on,
            rx.button(
                rx.icon("rotate-ccw", size=T.ICON_SM, aria_hidden="true"),
                reels_filters_vm.RESET_SHORT,
                variant="ghost",
                size="3",
                min_height=_TARGET,
                margin="0",
                on_click=S.reset_filters,
            ),
        ),
        rx.spacer(),
        rx.button(
            reels_filters_vm.DONE_LABEL,
            size="3",
            min_height=_TARGET,
            on_click=S.close_sheet,
        ),
        width="100%",
        align="center",
    )
    return drawer(
        rx.vstack(
            *(_only_with_places(axis, _sheet_group(axis)) for axis in reels_filters_vm.AXES),
            spacing="5",
            width="100%",
            align_items="stretch",
        ),
        open=(S.sheet != "") & (S.sheet_bottom if bottom else ~S.sheet_bottom),
        on_open_change=S.sheet_changed,
        title=reels_filters_vm.FILTERS_LABEL,
        footer=foot,
        side="bottom" if bottom else "right",
        on_close_auto_focus=rx.call_script(SHEET_FOCUS_SCRIPT).prevent_default,
    )


def _filter_bar() -> rx.Component:
    """RF-02's bar, as TikTok Creative Center's Top Ads: «Canal», «Cuenta», «Duración»,
    «País» (RF-02b; only when the business has a country or a city) and «Quitar filtros»,
    plus the side button (inspiring ⇄ competitors, Deivid 2026-11-27). On a wide bar,
    chips that open a dropdown; on a narrow bar (under `WIDE_FROM_PX`), «Filtros» + the
    side button + the search icon, «Filtros» opening one panel with every axis (from the
    bottom on a phone, from the right on a wider window). Every change is one more read
    of what is stored — never a paid call.

    RF-13: only the system's pieces (Radix buttons, popovers, `drawer`) on a soft panel
    of the system (`T.CARD_BG`, the card radius; Deivid 2026-11-26 — never the dark box
    he took away). Every chip shows one word (`_chip_face`). On a wide bar, ONE line that
    never wraps: the chips, the side button, «Descubrir cuentas nuevas» (RF-07a: its icon
    until `DISCOVER_WORDS_FROM_PX` of bar), the search button and the «Quitar filtros»
    icon. On a narrow bar, ONE line of equal buttons: «Filtros» and the side button;
    no text broken, no sideways scroll (Deivid, 2026-11-26). Which row shows is a container
    query on the bar's own width (`BAR_CLASS`): below `WIDE_FROM_PX` of bar — phones,
    tablets, narrow panels — the buttons; from there, the chips. The «Tus competidores»
    panel lives in «Negocios parecidos al tuyo» now (m-25142823, `competitors_panel`)."""
    return rx.box(
        # the wide bar: ONE line that fills the bar — the filters share what is left, then
        # the side button at its natural width, the search button and the 44 px «Quitar
        # filtros» icon; it never wraps, so no chip is ever alone on a line
        rx.flex(
            *(_only_with_places(axis, _dropdown(axis)) for axis in reels_filters_vm.AXES),
            _side_button(chip=False),
            # RF-07a: «Descubrir cuentas nuevas», its icon until the bar has room for its words
            accounts_view.bar_button(),
            _search_button(icon_only=False),
            _reset_button(),
            class_name=_WIDE_CLASS,
            wrap="nowrap",
            align="center",
            spacing="3",
            width="100%",
            min_width="0",
        ),
        # a bar under `WIDE_FROM_PX` (phones, tablets, narrow panels; Deivid 2026-11-26): one
        # line, equal parts — «Filtros» and «Competidores» — and RF-14's «Buscar reels
        # nuevos» as a third button of only its icon, at the end of the same line
        rx.flex(
            _filters_button(),
            _side_button(chip=True),
            # RF-07a (Deivid, 2026-11-27): «Descubrir cuentas nuevas» always on the bar,
            # its 44 px telescope between the side button and the search
            accounts_view.bar_button(narrow=True),
            _search_button(icon_only=True),
            class_name=_NARROW_CLASS,
            wrap="nowrap",
            align="center",
            spacing="2",
            width="100%",
            min_width="0",
        ),
        _sheet(bottom=True),
        _sheet(bottom=False),
        role="search",
        aria_label=reels_filters_vm.BAR_LABEL,
        class_name=BAR_CLASS,
        width="100%",
        background=T.CARD_BG,
        border_radius=T.RADIUS_CARD,
        padding="0.5rem",
        box_sizing="border-box",
    )


def _empty_lists() -> rx.Component:
    """Nothing left with these filters — never a mute list: competitors before any of
    their reels is read (RF-05), a brand that marked none, or the ticket's «No hay reels con estos
    filtros», each with the way out."""
    S = DiscoverReelsState
    reset = rx.button(
        rx.icon("rotate-ccw", size=14, aria_hidden="true"),
        reels_filters_vm.RESET_LABEL,
        variant="soft",
        size="3",
        on_click=S.reset_filters,
    )
    return rx.match(
        S.empty_kind,
        (
            EMPTY_COMPETITORS,
            empty_state(
                "users",
                reels_filters_vm.COMPETITORS_EMPTY_TITLE,
                reels_filters_vm.COMPETITORS_EMPTY_BODY,
                rx.button(
                    reels_filters_vm.COMPETITORS_EMPTY_ACTION,
                    variant="soft",
                    size="3",
                    on_click=S.show_inspiring,
                ),
            ),
        ),
        (
            EMPTY_NO_COMPETITORS,
            empty_state(
                "users",
                reels_filters_vm.NO_COMPETITORS_TITLE,
                reels_filters_vm.NO_COMPETITORS_BODY,
                # the same way in as «Cambiar competidores» (the panel open, back on this
                # side) and, RF-07a, «Descubrir cuentas nuevas» beside it — side by side
                # when they fit, else one per line, each the full width
                accounts_view.actions_pair(
                    _button_link(
                        reels_filters_vm.NO_COMPETITORS_ACTION, CHANGE_COMPETITORS_HREF, full=True
                    ),
                    accounts_view.entry_button(id=accounts_view.ENTRY_EMPTY_ID, full=True),
                ),
            ),
        ),
        (
            EMPTY_FILTERS,
            rx.center(
                rx.vstack(
                    rx.icon("search-x", size=T.ICON_LG, color=T.TEXT_FAINT, aria_hidden="true"),
                    rx.text(reels_filters_vm.EMPTY_FILTERED, size="3", text_align="center"),
                    reset,
                    spacing="3",
                    align="center",
                ),
                padding=T.PAD_EMPTY,
                width="100%",
                class_name="q-empty",
            ),
        ),
        (EMPTY_NO_IDEAS, _no_ideas_left()),
        rx.fragment(),
    )


def _no_ideas_left() -> rx.Component:
    """No idea of the run is left with no filter on (their accounts are now «No va
    contigo»): says so with the way on, «Elegir cuentas» — never a dead end (UX review 2).
    Alone when nothing else is left; over the reviewed reels when some are (RF-13)."""
    return rx.vstack(
        rx.text(reels_filters_vm.NO_IDEAS_LEFT, size="2", color=T.TEXT_MUTED),
        button_link(
            reels_filters_vm.NO_IDEAS_LEFT_ACTION,
            variant="soft",
            size="3",
            href=ACCOUNTS_HREF,
        ),
        spacing="3",
        align_items="start",
        width="100%",
    )


def _pager() -> rx.Component:
    """«Ver más» under the one list (RF-13): the next `LIST_PAGE` reviewed reels, while
    more exist; its error, when the read failed, above it."""
    S = DiscoverReelsState
    return rx.vstack(
        rx.cond(S.more_error != "", callout(S.more_error, "error")),
        rx.cond(
            S.has_more,
            rx.button(
                rx.cond(S.more_loading, loading_spinner("sm"), rx.icon("chevron-down", size=14)),
                rx.cond(S.more_loading, reels_filters_vm.MORE_BUSY, reels_filters_vm.MORE_BUTTON),
                variant="soft",
                size="3",
                min_height="44px",
                on_click=S.load_more,
                disabled=S.more_loading,
                aria_busy=rx.cond(S.more_loading, "true", "false"),
            ),
            # nothing left to page: the list ends saying when the next ideas come (RF-13;
            # the list has no heading any more) — only when there is a Monday to give
            rx.cond(
                S.end_note != "",
                rx.text(S.end_note, size="2", color=T.TEXT_MUTED, text_align="center"),
            ),
        ),
        spacing="2",
        width="100%",
        align="center",
    )


def _button_link(
    label: str, href: str, *, size: str = "2", icon: str = "", full: bool = False
) -> rx.Component:
    """A link that looks like a button — ONE tappable element (Radix `as_child`), never a
    button inside a link: a keyboard or a screen reader stops once. The child is `rx.link`
    — the app's own navigation, no full page load — so the reels screen unmounts and
    `leave` runs on the way out (a plain `<a>` reloads the page: no unmount, and the
    «once» markers of `?abrir=` / `?lado=` would never start over; independent review).
    `color`/`underline` keep Radix Link from painting its own text colour on the button.
    `full`: the whole width of its cell (RF-07a: beside «Descubrir cuentas nuevas»)."""
    parts: list[Any] = [rx.icon(icon, size=T.ICON_SM, aria_hidden="true")] if icon else []
    width: dict[str, Any] = {"width": "100%"} if full else {}
    return rx.button(
        rx.link(
            *parts,
            label,
            href=href,
            color="inherit",
            underline="none",
            class_name="q-link-inherit",
        ),
        as_child=True,
        variant="soft",
        size=size,
        min_height=_TARGET,
        **width,
    )


def _change_competitors_line() -> rx.Component:
    """m-25142823 (Deivid, 2026-11-27): on the competitors' side, one line over the list —
    «Estás viendo los reels de tus competidores.» and «Cambiar competidores», which leads
    to «Negocios parecidos al tuyo» with «Tus competidores» open, and back here on this
    side (`CHANGE_COMPETITORS_HREF`). Text and button share the line (it wraps under the
    words on a phone), so the button is never alone; the bar keeps its chips only. With no
    competitor marked the button is not drawn: the empty state's «Elegir competidores»
    leads to the same place, and two buttons for one thing would compete (ux-designer)."""
    return rx.flex(
        rx.text(reels_filters_vm.COMPETITORS_NOTE, size="2", color=T.TEXT_MUTED),
        rx.cond(
            DiscoverReelsState.has_competitors,
            _button_link(
                reels_filters_vm.CHANGE_COMPETITORS, CHANGE_COMPETITORS_HREF, icon="swords"
            ),
        ),
        wrap="wrap",
        align="center",
        justify="between",
        gap="0.5rem",
        width="100%",
    )


def _show_all_accounts() -> rx.Component:
    """Under the notice of a review that left nothing (RF-07a, Deivid 2026-11-27): one
    soft button, the full width, back to every account of the side on screen."""
    S = DiscoverReelsState
    return rx.button(
        rx.icon("users", size=T.ICON_SM, aria_hidden="true"),
        rx.cond(
            S.on_competitors,
            accounts_view.vm.SHOW_ALL_COMPETITORS,
            accounts_view.vm.SHOW_ALL_INSPIRING,
        ),
        type="button",
        variant="soft",
        size="2",
        width="100%",
        min_height=_TARGET,
        on_click=S.show_all_accounts,
    )


def _ideas() -> rx.Component:
    """The notice of a newer run that failed — «No pudimos traer ideas nuevas», in the info
    tone (founder, 2026-11-04): the ideas below are still true and there is nothing to
    fix — then the filter bar and, under it, ONE list (RF-13, Deivid 2026-11-25): no
    heading, the ideas first (with «Hacer uno parecido») and then the other reels the
    check kept (without it), `LIST_PAGE` at a time with «Ver más» — or, when the filters
    leave nothing, the message that says why and how to go back."""
    S = DiscoverReelsState
    grid = rx.box(
        rx.foreach(S.reels, _reel_tile),
        rx.foreach(S.more_reels, lambda reel: _reel_tile(reel, more=True)),
        class_name="q-dr-grid",
        role="list",
        aria_label="Ideas para tus reels",
    )
    lists = rx.cond(
        S.empty_kind != "",
        _empty_lists(),
        rx.vstack(
            # no idea left, but reviewed reels are: they show, and the owner is told why
            # none offers «Hacer uno parecido» and how to get ideas again
            # with filters on and no idea left that can be made again, the same place
            # says so; «Restablecer filtros» is in the bar (ux-designer, Deivid 2026-11-26)
            rx.cond(
                S.no_ideas_left,
                _no_ideas_left(),
                rx.cond(
                    S.no_ideas_filtered,
                    rx.text(reels_filters_vm.NO_IDEAS_FILTERED, size="2", color=T.TEXT_MUTED),
                ),
            ),
            grid,
            _pager(),
            spacing="4",
            width="100%",
        ),
    )
    # «Cuenta» is exactly the account just followed (never hides other accounts' reels)
    only_followed = (S.filter_accounts.length() == 1) & S.filter_accounts.contains(
        accounts_view.DiscoverAccountsState.followed_key
    )
    return rx.vstack(
        rx.cond(
            S.notice_title != "",
            callout(
                rx.fragment(rx.text.strong(S.notice_title), rx.el.br(), S.notice_body),
                "info",
            ),
        ),
        _filter_bar(),
        # RF-05: the competitors' clock, outside their drawer — it keeps following a
        # manual read with the drawer closed (and says how it ended in a toast)
        rx.cond(S.competitors_reading, _ticker(S.refresh_competitors)),
        # RF-14: the screen's one live region for the owner's search — always mounted,
        # only its notice comes and goes (ux-designer) — and, while it runs, the clock that
        # reads the list again when it ends (free)
        rx.box(
            rx.cond(
                S.searching,
                callout(reels_search_vm.SEARCHING_NOTICE, "info", live=False),
            ),
            role="status",
            width="100%",
        ),
        rx.cond(S.searching, _ticker(S.refresh_search)),
        # RF-07a: the review of the account just followed from «Descubrir cuentas nuevas»
        # — reading, too slow, a limit, none fits — and its clock (free reads)
        accounts_view.followed_status(),
        # m-25142823: on the competitors' side, what is on screen and the way to change
        # who the competitors are — one line under the bar, never a chip of the bar
        # RF-07a (Deivid, 2026-11-27): after «Descubrir cuentas nuevas» › «Listo», the reel
        # cards of accounts not followed yet take the list's place, with the way back
        rx.cond(
            accounts_view.DiscoverAccountsState.showing,
            accounts_view.new_accounts_view(),
            rx.cond(
                # RF-10: «Comparar cuentas» takes the list's place, as RF-07a's view does
                compare_view.AccountCompareState.showing,
                compare_view.compare_view(),
                rx.fragment(
                    rx.cond(S.on_competitors, _change_competitors_line()),
                    # RF-10: «Cuenta» holds 2 or 3 accounts — the way to compare them
                    rx.cond(
                        S.shortcut_line != "",
                        compare_view.shortcut_panel(
                            S.shortcut_line, S.filter_accounts, S.filter_kind
                        ),
                    ),
                    rx.box(
                        # RF-07a (Deivid, 2026-11-27): while the account just followed is
                        # reviewed and «Cuenta» shows it, its kept reels — never the empty
                        # «No hay reels con estos filtros» that contradicts the notice
                        rx.cond(
                            accounts_view.DiscoverAccountsState.followed_pending & only_followed,
                            accounts_view.followed_reels_view(),
                            # an ended review with nothing to show: its notice and the way
                            # to every account of the side — never the empty state under it
                            rx.cond(
                                accounts_view.DiscoverAccountsState.followed_ended
                                & only_followed
                                & (S.empty_kind != ""),
                                _show_all_accounts(),
                                lists,
                            ),
                        ),
                        # a filtered read in flight: the list dims and takes no clicks until
                        # it lands
                        opacity=rx.cond(S.filtering, "0.55", "1"),
                        pointer_events=rx.cond(S.filtering, "none", "auto"),
                        transition=f"opacity {T.DUR} {T.EASE}",
                        aria_busy=rx.cond(S.filtering, "true", "false"),
                        width="100%",
                    ),
                ),
            ),
        ),
        spacing="4",
        width="100%",
    )


#: The bar's side button (wide bar) and its narrow-bar twin.
RIVALS_BUTTON_ID = "reels-rivals"
RIVALS_CHIP_ID = "reels-rivals-chip"
#: The side button keeps the width of its longer face in both states: both words sit in
#: the same grid cell, the other one invisible (`.q-reels-side`, assets/qualify-creative.css)
#: — so the bar never jumps when it switches (Deivid, 2026-11-27).
_SIDE_CLASS = "q-reels-side"
_SIDE_GHOST_CLASS = "q-reels-side__ghost"


def _side_button(*, chip: bool) -> rx.Component:
    """The bar's side switch (Deivid, 2026-11-27): the screen always opens on the reels of
    the accounts that inspire the owner; this button shows the competitors' reels instead,
    and back — never both, no «Todos». Its face says where it goes: «Competidores» (icon
    `swords`, the board's «Compite contigo») on the inspiring side, «Inspiraciones» (icon
    `sparkles`) on the competitors' side, where it is `soft` like a chip that narrows.
    Its accessible name and `title` say the action in full and contain the face (WCAG
    2.5.3); not `aria-pressed`, since its words change with the side (a toggle whose name
    changes would be read twice). The same width in both states (`_SIDE_CLASS`). On the
    narrow bar it is the second of the equal slots, beside «Filtros». It no longer opens
    «Tus competidores» (m-25142823: that panel is in «Negocios parecidos al tuyo»)."""
    S = DiscoverReelsState
    on = S.on_competitors
    # ux-designer (2026-11-27): on the narrow bar a slot is ~133 px at 375 px and
    # «Inspiraciones» with its icon ~140 — there the words only, never cut
    icon = rx.cond(
        on,
        rx.icon("sparkles", size=T.ICON_SM, flex_shrink="0", aria_hidden="true"),
        rx.icon("swords", size=T.ICON_SM, flex_shrink="0", aria_hidden="true"),
    )
    return rx.button(
        # main's 8e51a998: on the narrow bar the side button is its words only
        *([] if chip else [icon]),
        rx.el.span(
            rx.el.span(S.side_texts["face"].to(str)),
            rx.el.span(
                S.side_texts["other"].to(str),
                class_name=_SIDE_GHOST_CLASS,
                aria_hidden="true",
            ),
            class_name=_SIDE_CLASS,
        ),
        type="button",
        id=RIVALS_CHIP_ID if chip else RIVALS_BUTTON_ID,
        on_click=S.toggle_side,
        variant=rx.cond(on, "soft", "surface"),
        size="2",
        min_height=_TARGET,
        overflow="hidden",
        aria_label=S.side_texts["name"].to(str),
        title=S.side_texts["name"].to(str),
        **(
            _PHONE_SLOT
            if chip
            else {"flex_shrink": "0", "min_width": "0", "max_width": "100%", **_CHIP_PAD}
        ),
    )


def _action() -> rx.Component:
    """The empty state's one button, doing what the view model says (`action_to`):
    - «Elegir cuentas», «Completar tu marca», «Sumar cuentas»: «Negocios parecidos al tuyo»
      on the brand page, open, with «‹ Ideas de videos» to come back (UX review 4) — its
      search is also what tells Qualify what the business sells;
    - «Ver si ya están»: one more read of what is stored — free;
    - «Crear una publicación»: back to the create flow (UX re-check 1)."""
    S = DiscoverReelsState
    label = S.action
    return rx.match(
        S.action_to,
        (
            reels_ideas_vm.ACTION_ACCOUNTS,
            button_link(label, variant="soft", size="3", href=ACCOUNTS_HREF),
        ),
        (
            reels_ideas_vm.ACTION_REREAD,
            rx.button(label, variant="soft", size="3", on_click=S.load),
        ),
        (
            reels_ideas_vm.ACTION_CREATE,
            rx.button(
                label,
                variant="soft",
                size="3",
                on_click=CreativeState.open_create_options,
                disabled=CreativeState.gen_generating,
            ),
        ),
        rx.fragment(),
    )


def _empty(icon: str) -> rx.Component:
    """The empty state on screen: its words, and its one button when it has one."""
    S = DiscoverReelsState
    return empty_state(icon, S.title, S.body, rx.cond(S.action != "", _action()))


def _ticker(on_change: Any = None) -> rx.Component:
    """The browser clock: every `POLL_SECONDS` it asks for one more read
    (`DiscoverReelsState.tick`). It lives only while the screen waits — leaving it, or the
    end of the wait, unmounts it — and it is the browser's, so a deploy that restarts the
    server never leaves a screen without it. Nothing of it is seen or read. RF-05's panel
    mounts the same clock on `refresh_competitors` while a manual read is in flight."""
    return rx.moment(
        interval=int(POLL_SECONDS * 1000),
        on_change=on_change if on_change is not None else DiscoverReelsState.tick,
        display="none",
        aria_hidden="true",
    )


def _preparing() -> rx.Component:
    """The first run is being prepared (option A): work in progress, so a spinner over
    the sentence that says it (`docs/design-system.md` §5.4), centred like
    `empty_state`."""
    S = DiscoverReelsState
    return rx.center(
        rx.vstack(
            loading_spinner("md"),
            rx.heading(S.title, size="5", as_="h2", text_align="center"),
            rx.text(S.body, size="2", color=T.TEXT_MUTED, text_align="center", max_width="440px"),
            spacing="3",
            align="center",
        ),
        padding=T.PAD_EMPTY,
        width="100%",
        flex="1",
    )


def _loading() -> rx.Component:
    """The stored ideas are being read: content loading, so skeletons in the shape of
    the cards (`docs/design-system.md` §5.4), never a spinner."""
    return rx.box(
        *(skeleton_card(lines=4) for _ in range(3)),
        class_name="q-dr-grid",
    )


def _load_failed() -> rx.Component:
    """The stored ideas could not be read: the error replaces the list, with the button
    that reads them again (a database read — it never searches nor pays)."""
    return rx.vstack(
        callout(DiscoverReelsState.load_error, "error"),
        rx.button(
            rx.icon("refresh-cw", size=14),
            reels_ideas_vm.RETRY,
            variant="soft",
            on_click=DiscoverReelsState.load,
        ),
        spacing="3",
        width="100%",
        align_items="start",
    )


def _body() -> rx.Component:
    S = DiscoverReelsState
    return rx.cond(
        S.load_error != "",
        _load_failed(),
        rx.match(
            S.screen,
            ("", _loading()),
            (SCREEN_IDEAS, _ideas()),
            (SCREEN_NO_ACCOUNTS, _empty("users")),
            (SCREEN_NO_BRIEF, _empty("store")),
            (SCREEN_CHECK_FAILED, _empty("clock")),
            (SCREEN_NO_IDEAS, _empty("film")),
            (SCREEN_UNAVAILABLE, _empty("calendar-clock")),
            (SCREEN_PREPARING, _preparing()),
            (SCREEN_SLOW, _empty("hourglass")),
            _loading(),
        ),
    )


def discover_view() -> rx.Component:
    """The centre of /create when «Descubrir reels» is chosen. Opening it reads only what
    is stored (ADR 42 R7): the ideas show at once, nothing is searched or paid; leaving it
    stops the browser clock with it."""
    return card(
        rx.vstack(
            rx.cond(
                DiscoverReelsState.replicate_error != "",
                callout(DiscoverReelsState.replicate_error, "error"),
            ),
            _body(),
            # the one browser clock, while the screen waits (`DiscoverReelsState.waiting`)
            rx.cond(DiscoverReelsState.waiting & (DiscoverReelsState.load_error == ""), _ticker()),
            # RF-07a / RF-07b: «Descubrir cuentas nuevas» (its entries: `entry_button`)
            accounts_view.discover_accounts_drawers(),
            # RF-10: the browser's «atrás» / «adelante» over `?comparar=`
            compare_view.history_listener(),
            spacing="4",
            width="100%",
            flex="1",
        ),
        padding="1.25rem",
        width="100%",
        flex="1",
        display="flex",
        on_mount=DiscoverReelsState.load,
        on_unmount=DiscoverReelsState.leave,
    )
