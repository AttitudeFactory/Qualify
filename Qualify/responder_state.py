"""Reflex state of «Por responder» (`/responder`, m-24842990, ATENDER-1).

It owns two things: which tab is open (from `?tab=`, so the URL is the truth — N5) and
the four pending counts. Each tab's list keeps its own state (`ConversationsState`,
`FollowupsState`, `InboxState`, `LeadsState`); entering a tab hands over to that state's
own load. Changing tab is a navigation (`rx.redirect`, pushed to the history): Reflex
runs `on_load` again on every location change, so «atrás» returns to the previous tab
and a reload keeps the current one.

The old addresses (`/inbox`, `/conversations`, `/leads`) redirect here with
`replace=True` through `redirect_legacy`, keeping their query.
"""

from __future__ import annotations

import asyncio
import dataclasses
import logging

import reflex as rx
from qualify_api.attention import PendingCounts
from sqlalchemy.exc import SQLAlchemyError

from .auth_state import AuthState
from .conversations_pick_state import InstagramPickState
from .conversations_state import ConversationsState
from .followups_state import FollowupsState
from .inbox_list_state import InboxListState
from .inbox_state import InboxState
from .leads_state import LeadsState
from .responder_provider import counts_for
from .responder_vm import (
    COUNTS_FAILED,
    DEFAULT_TAB,
    TAB_BUYERS,
    TAB_COMMENTS,
    TAB_KEYS,
    TAB_LEADS,
    TAB_MESSAGES,
    CountRowVM,
    TabVM,
    all_clear,
    count_rows,
    legacy_tab_target,
    legacy_target,
    resolve_tab,
    tab_href,
    tab_vms,
)
from .tenant import tenant_uuid
from .ui.route_history import history_ack_value, route_history_ready
from .whatsapp_chats_state import WhatsAppChatsState

logger = logging.getLogger(__name__)

_NO_SESSION = "No hay ninguna sesión de negocio activa. Vuelve a iniciar sesión."


class ResponderState(rx.State):
    history_ack: str = ""
    active_tab: str = DEFAULT_TAB
    rows: list[CountRowVM] = []
    counts_loading: bool = False
    counts_loaded: bool = False
    counts_error: str = ""
    is_all_clear: bool = False
    #: The four tabs, each label with its figure once the counts are in («Mensajes · 3»).
    tabs: list[TabVM] = tab_vms()
    #: The address carried `?tab=` (the owner came from a «Ver» or picked a tab): on a
    #: phone the list goes first and «Quién te espera» stays out of the way.
    has_tab_param: bool = False
    #: The figures on screen (backend only): `merge_counts` replaces some of them.
    _counts: PendingCounts = PendingCounts()

    @rx.var
    def show_counts_skeleton(self) -> bool:
        return not self.counts_loaded and self.counts_error == ""

    # ==================================================================================
    # Entry
    # ==================================================================================

    @rx.event
    async def enter_page(self) -> list[rx.event.EventSpec]:
        """`/responder` on_load, after `AuthState.require_login`: pick the tab from
        `?tab=`, refresh the counts and load only the open tab's list."""
        params = self.router.url.query_parameters
        requested_tab = str(params.get("tab", "") or "")
        moved = legacy_tab_target(requested_tab)
        if moved is not None:
            # m-25017859: the «WhatsApp» tab left; its address lands on the single list.
            return [rx.redirect(moved, replace=True)]
        # m-25408095: decided in this first response, before any read, so the list never
        # paints around a chat this address does not ask for.
        (await self.get_state(ConversationsState)).follow_address(params)
        (await self.get_state(WhatsAppChatsState)).follow_address(params)
        self.active_tab = resolve_tab(requested_tab)
        self.has_tab_param = requested_tab.strip() != ""
        events: list[rx.event.EventSpec] = [ResponderState.load_counts]
        if self.active_tab == TAB_MESSAGES:
            # m-25017859: the single list (its `?filtro=` / `?canal=`) and the Instagram
            # pane beside it (accounts + the chat in the address); m-25029798: the
            # WhatsApp chat in the address, in the same pane.
            events.append(InboxListState.enter)
            events.append(ConversationsState.enter_page)
            events.append(WhatsAppChatsState.restore_inbox_address)
            # m-25143229 U2: the Instagram «+» panel follows the address too (on «atrás»
            # it is restored inline first, in `enter_history`).
            events.append(InstagramPickState.restore_picker)
        elif self.active_tab == TAB_BUYERS:
            events.append(FollowupsState.enter_page)
        elif self.active_tab == TAB_COMMENTS:
            # m-24842960: `enter_screen` honours `?publicacion=<id>` (one publication's
            # comments) and the browser's «atrás» from it, then loads the list.
            events.append(InboxState.enter_screen)
        elif self.active_tab == TAB_LEADS:
            events.append(LeadsState.load_leads)
        return events

    @rx.event
    async def enter_history(self, lease: dict) -> list[rx.event.EventSpec]:
        (await self.get_state(FollowupsState)).flow_card_id = ""
        # m-25143229 U2: the Instagram «+» panel's step lands in the SAME update as the
        # history ack below — a chained event would let its old step write the address
        # back (`flow_sync` runs on the ack).
        restored = (await self.get_state(InstagramPickState)).restore_picker()
        events = await self.enter_page()
        if restored is not None:
            events = [*events, restored]
        self.history_ack = history_ack_value(lease)
        return [*events, route_history_ready("/responder", lease)]

    @rx.event
    async def leave_page_flows(self) -> None:
        followups = await self.get_state(FollowupsState)
        followups.flow_card_id = ""
        # m-25029798: the WhatsApp chat's drawers never reopen by themselves elsewhere.
        chats = await self.get_state(WhatsAppChatsState)
        chats.tpl_open = False
        chats.flow_ready = False
        # m-25408095: an open chat leaves the screen with the page, so coming back through
        # the menu paints the list in its final place. Hidden, not closed: what was being
        # written is still there when the owner returns to its address.
        chats.leave_screen()
        (await self.get_state(ConversationsState)).leave_screen()
        # …and the list's scroll saved when a chat opened is not put back on a later
        # visit (it belonged to that open chat).
        inbox = await self.get_state(InboxListState)
        inbox._scroll = []
        inbox._opening = ""  # a tap still waiting for the browser's scroll opens nothing

    @rx.event
    def select_tab(self, tab: str | list[str]) -> rx.event.EventSpec | None:
        """`on_change` of the tab strip (segmented control or, on a phone, the select).
        A navigation, not a state flip, so the tab has its own address in the history."""
        if not isinstance(tab, str) or tab not in TAB_KEYS or tab == self.active_tab:
            return None
        return rx.redirect(tab_href(tab))

    @rx.event
    def redirect_legacy(self) -> rx.event.EventSpec:
        """on_load of `/inbox`, `/conversations` and `/leads`: to their tab, same query."""
        url = self.router.url
        return rx.redirect(legacy_target(url.path, url.query_parameters), replace=True)

    # ==================================================================================
    # Counts
    # ==================================================================================

    @rx.event(background=True)
    async def load_counts(self) -> None:
        async with self:
            if self.counts_loading:
                return
            self.counts_loading = True
            self.counts_error = ""
            auth = await self.get_state(AuthState)
            session_tenant_id = auth.session_tenant_id
        tenant_id = tenant_uuid(session_tenant_id) if session_tenant_id else None
        if tenant_id is None:
            async with self:
                self.counts_loading = False
                self.counts_error = _NO_SESSION
            return
        try:
            counts = await asyncio.to_thread(counts_for, tenant_id)
        except SQLAlchemyError as exc:
            logger.error("responder counts failed: %s", type(exc).__name__)
            async with self:
                self.counts_loading = False
                self.counts_error = COUNTS_FAILED
            return
        async with self:
            auth = await self.get_state(AuthState)
            self.counts_loading = False
            if session_tenant_id != auth.session_tenant_id:
                return  # a logout/login raced this read: never show another session's
            self.apply_counts(counts)

    def apply_counts(self, counts: PendingCounts) -> None:
        """The cards, the tab labels and the all-clear from one set of figures. Also fed
        by the single list's `inbox_counts` (the chat figures, every 15 s) and by the
        sidebar's poll (`PendingState`, the other two) — m-25017859: no read of its own
        after the entry."""
        self._counts = counts
        self.rows = count_rows(counts)
        self.is_all_clear = all_clear(counts)
        self.tabs = tab_vms(counts)
        self.counts_loaded = True

    def merge_counts(self, **figures: int) -> None:
        """Replace some figures, keep the others (only once the entry read landed)."""
        if not self.counts_loaded:
            return
        self.apply_counts(dataclasses.replace(self._counts, **figures))
