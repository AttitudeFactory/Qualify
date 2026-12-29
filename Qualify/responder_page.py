"""«Por responder» (`/responder`, m-24842990, ATENDER-1): one place with everyone who
waits for the owner's answer (founder decision 3, 2026-10-23).

Layout (docs/design-system.md §9.1): `app_shell(page_header(...), page_body(...))`.

1. **Who is waiting** — four rows (Instagram messages, people who want to buy, comments
   with a reply ready, WhatsApp chats), each a figure + «Ver» to its list already
   filtered (N11). With nobody waiting, one empty state with the next step: create the
   next publication (N8). Loading is a skeleton; a failed count says so with «Reintentar».
   Before Instagram's first check nothing says «Al día» («Sin revisar», m-25418623);
   with nothing connected the block is not shown. The cards are a grid of 1, 2 or 4
   columns by the width available (`.q-count-grid`, assets/qualify-inbox.css).
2. **The tabs** Mensajes · Quieren comprar · Comentarios · Interesados, each at `?tab=`
   (N5). `ui.tab_strip`: segments where they fit, else a select, since N12 allows no
   sideways scroll for tabs.
3. **The open tab's list** — only that tab is in the tree, so only its state loads.
   «Mensajes» is the single list of every chat channel with the open chat of either
   channel beside it (`conversations_page.messages_tab`, m-25017859, m-25029798); the
   others are their screens' own content
   (`followups_page.followups_panel`, `inbox_page.comments_tab`, `leads_page.leads_tab`).
   The «WhatsApp» tab left: `?tab=whatsapp` redirects to «Mensajes» narrowed to WhatsApp.

Data: `ResponderState` (`responder_state.py`) over `responder_provider` → VMs from
`responder_vm.py`. The page imports neither the provider nor any backend module.
"""

from __future__ import annotations

import reflex as rx

from .conversations_page import (
    chat_is_open,
    messages_assist_count,
    messages_assist_idle,
    messages_assist_shown,
    messages_assistant,
    messages_tab,
)
from .followups_page import followups_panel
from .inbox_page import comments_tab
from .leads_page import leads_tab
from .leads_state import LeadsState
from .responder_state import ResponderState
from .responder_vm import (
    ALL_CLEAR_ACTION,
    ALL_CLEAR_BODY,
    ALL_CLEAR_HREF,
    ALL_CLEAR_TITLE,
    TAB_BUYERS,
    TAB_COMMENTS,
    TAB_HREF_PREFIX,
    TAB_LEADS,
    TAB_MESSAGES,
    CountRowVM,
)
from .ui import (
    app_shell,
    assistant_toggle,
    button_link,
    card,
    empty_state,
    page_body,
    page_header,
    retry_callout,
    section,
    skeleton_rows,
    tab_strip,
    tone_badge,
)
from .ui import tokens as T
from .ui.route_history import route_history

R = ResponderState

#: N12: every target a thumb hits is at least 44 px tall.
_TARGET = "44px"


# ======================================================================================
# Who is waiting
# ======================================================================================


def _badge(row: CountRowVM) -> rx.Component:
    return rx.match(
        row.badge_icon,
        ("bell", tone_badge(row.count_label, "warn", icon="bell")),
        ("check", tone_badge(row.count_label, "ok", icon="check")),
        ("clock", tone_badge(row.count_label, "neutral", icon="clock")),
        tone_badge(row.count_label, "neutral"),
    )


def _count_row(row: CountRowVM) -> rx.Component:
    """The whole card opens its list (N11: the figure itself is the way in); «Ver ›» is
    only the visual hint, not a second link."""
    return rx.link(
        card(
            rx.flex(
                rx.hstack(
                    rx.icon(row.icon, size=T.ICON_MD, color=T.TEXT_MUTED, flex_shrink="0"),
                    rx.text(
                        row.label,
                        size="2",
                        weight="medium",
                        color=T.tone_color("neutral", 12),
                        min_width="0",
                    ),
                    spacing="3",
                    align="start",
                    width="100%",
                ),
                rx.hstack(
                    _badge(row),
                    rx.hstack(
                        rx.text(row.action_label, size="2", weight="medium"),
                        rx.icon("chevron-right", size=T.ICON_SM),
                        spacing="1",
                        align="center",
                        color=T.tone_color("accent", 11),
                        flex_shrink="0",
                    ),
                    justify="between",
                    align="end",
                    width="100%",
                    spacing="2",
                ),
                direction="column",
                spacing="2",
                justify="between",
                width="100%",
                height="100%",
                min_height=_TARGET,
            ),
            padding="0.875rem 1rem",
            interactive=True,
            height="100%",
        ),
        href=row.href,
        aria_label=row.label + ": " + row.count_label,
        underline="none",
        display="block",
        width="100%",
        height="100%",
    )


def _count_grid(*children: rx.Component) -> rx.Component:
    """1, 2 or 4 columns by the width the block has (the help panel can be open)."""
    return rx.box(
        rx.box(*children, class_name="q-count-grid"),
        class_name="q-count-box",
    )


def _all_clear() -> rx.Component:
    return card(
        empty_state(
            "circle-check",
            ALL_CLEAR_TITLE,
            ALL_CLEAR_BODY,
            action=button_link(
                rx.icon("wand-sparkles", size=T.ICON_SM),
                ALL_CLEAR_ACTION,
                # Quiet only while «Interesados» draws its filled «Copiar enlace».
                variant=rx.cond(
                    (R.active_tab == TAB_LEADS)
                    & LeadsState.show_empty_state
                    & LeadsState.has_form_link,
                    "soft",
                    "solid",
                ),
                size="3",
                min_height=_TARGET,
                href=ALL_CLEAR_HREF,
            ),
        ),
    )


def _counts() -> rx.Component:
    return rx.cond(
        R.counts_error != "",
        retry_callout(R.counts_error, R.load_counts, loading=R.counts_loading),
        rx.cond(
            R.show_counts_skeleton,
            _count_grid(*[skeleton_rows(1, height="6rem") for _ in range(4)]),
            rx.cond(
                R.is_all_clear,
                _all_clear(),
                _count_grid(rx.foreach(R.rows, _count_row)),
            ),
        ),
    )


# ======================================================================================
# Tabs
# ======================================================================================


def _go_to_tab(tab: rx.Var) -> rx.event.EventSpec:
    """`on_change` of the tab strip (segments or, where they do not fit, a select): the
    browser goes to the tab's address by itself, with no round trip first. Each tab keeps
    its own step in the history; `ResponderState.enter_page` (on_load) decides which tab
    the address opens. A second tap before that lands adds no second step."""
    href = rx.Var.create(TAB_HREF_PREFIX) + tab.to(str)
    here = rx.Var(
        _js_expr=f"((window.location.pathname + window.location.search) === {href!s})",
        _var_type=bool,
        _var_data=href._get_all_var_data(),
    )
    return rx.redirect(href, replace=here)


def _tab_strip() -> rx.Component:
    """Each label carries its figure («Quieren comprar · 1») so what waits in another
    list shows without opening it."""
    return tab_strip(
        R.tabs,
        value=R.active_tab,
        on_change=_go_to_tab,
        label="Qué ver",
        select_id="responder-tab",
    )


def _tab_body() -> rx.Component:
    """Only the open tab is in the tree, so only its list loads and polls."""
    return rx.box(
        rx.match(
            R.active_tab,
            (TAB_MESSAGES, messages_tab()),
            (TAB_BUYERS, followups_panel()),
            (TAB_COMMENTS, comments_tab()),
            (TAB_LEADS, leads_tab()),
            messages_tab(),
        ),
        width="100%",
        key=R.active_tab,
        class_name="q-settle q-content-ready",
    )


# ======================================================================================
# Page
# ======================================================================================


def _assist_shown() -> rx.Var[bool]:
    """«Qualify te sugiere» (m-25249767, §11.12-d) only on «Mensajes», the one tab with
    AI help the owner can take into a field (Instagram's «Sugerir respuesta»)."""
    return (R.active_tab == TAB_MESSAGES) & messages_assist_shown()


def responder_header() -> rx.Component:
    """No back button of its own (m-25029798): the open chat's header carries the one
    «‹ Por responder», on every size and for both channels (it used to repeat here on a
    desk; on a phone the open chat already hid it)."""
    return page_header(
        "Por responder",
        "Las personas que te escribieron o comentaron y todavía esperan tu respuesta.",
        rx.cond(
            _assist_shown(),
            assistant_toggle(count=messages_assist_count(), idle=messages_assist_idle()),
        ),
    )


def _who_is_waiting() -> rx.Component:
    """On a phone, «Quién te espera» shows only on the way in (`/responder` with no
    `?tab=`): after a «Ver» the owner lands on the list, not on the figures again. The
    figures still travel in the tab labels. From md up it always shows — except while a
    chat is open in «Mensajes» (U4, UX review of m-25029798): then the tabs, the list
    and the chat move up; the figures come back when it closes. With nothing connected
    it is not shown: the list says so (m-25418623)."""
    return rx.cond(
        R.nothing_connected | ((R.active_tab == TAB_MESSAGES) & chat_is_open()),
        rx.fragment(),
        rx.cond(
            R.has_tab_param,
            # The full width: the cards measure this block (`.q-count-box`).
            rx.box(
                section("Quién te espera", _counts()),
                display=["none", "none", "block"],
                width="100%",
            ),
            section("Quién te espera", _counts()),
        ),
    )


def responder_index() -> rx.Component:
    return app_shell(
        route_history(
            ResponderState.enter_history,
            ack=ResponderState.history_ack,
            on_leave=ResponderState.leave_page_flows,
        ),
        responder_header(),
        page_body(
            _who_is_waiting(),
            rx.vstack(_tab_strip(), _tab_body(), spacing="4", width="100%"),
        ),
        assistant=rx.cond(_assist_shown(), messages_assistant()),
    )


def legacy_redirect() -> rx.Component:
    """The body of `/inbox`, `/conversations` and `/leads`: nothing — their `on_load`
    redirects to the tab (`ResponderState.redirect_legacy`)."""
    return rx.fragment()
