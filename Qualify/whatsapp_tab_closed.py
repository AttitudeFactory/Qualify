"""«Cuando estás cerrado» (m-25460500, `/chats/ajustes/whatsapp/cuando-estas-cerrado`): the
panel drawn by `whatsapp_page.whatsapp_closed_index`.

One card per question — on or off (with the hours, which live on «Datos de tu negocio»),
orders while closed, the message and how the customer reads it — and one «Guardar» for all.
"""

from __future__ import annotations

import reflex as rx

from . import whatsapp_closed_vm as vm
from .close_guard import CLOSED_GUARD, close_guard, link_guard
from .ui import (
    button_link,
    callout,
    card,
    change_button,
    chat_bubble,
    choice_card,
    choice_card_check,
    field_error,
    form_field,
    retry_callout,
    signal_pill,
    skeleton_card,
    summary_row,
    unsaved_dialog,
)
from .ui import tokens as T
from .whatsapp_closed_state import MESSAGE_ID, WhatsAppClosedState
from .whatsapp_state import WhatsAppState

S = WhatsAppClosedState

_ORDERS_TITLE_ID = "q-closed-orders"
_SWITCH_HELP_ID = "q-closed-switch-help"
_BLOCKER_ID = "q-closed-blocker"


def _blocker() -> rx.Component:
    """Why it cannot be on (or, already on, why nobody gets it) and the way out."""
    return callout(
        rx.vstack(
            rx.cond(S.not_sent, rx.text(vm.NOT_SENT, weight="medium")),
            rx.text(S.blocker_text),
            rx.cond(
                (S.blocker == vm.BLOCK_HOURS) | (S.blocker == vm.BLOCK_ALWAYS_OPEN),
                button_link(
                    rx.icon("clock", size=T.ICON_SM, aria_hidden="true"),
                    rx.cond(S.blocker == vm.BLOCK_HOURS, vm.ADD_HOURS, vm.CHANGE_HOURS),
                    href=S.hours_href,
                    variant="soft",
                    size="3",
                    min_height=T.TAP,
                ),
            ),
            spacing="2",
            align_items="start",
        ),
        "warn",
        id=_BLOCKER_ID,
    )


def _switch_card() -> rx.Component:
    return card(
        rx.vstack(
            rx.el.label(
                rx.hstack(
                    rx.switch(
                        checked=S.enabled,
                        on_change=S.set_enabled,
                        disabled=S.switch_locked,
                        size="3",
                        custom_attrs={
                            "aria-describedby": rx.cond(
                                S.blocker != "",
                                f"{_BLOCKER_ID} {_SWITCH_HELP_ID}",
                                _SWITCH_HELP_ID,
                            )
                        },
                    ),
                    rx.text(vm.SWITCH_LABEL, size="3", weight="medium"),
                    align="center",
                    spacing="3",
                    min_height=T.TAP,
                ),
                display="block",
                cursor="pointer",
            ),
            rx.text(vm.SWITCH_HELP, id=_SWITCH_HELP_ID, size="2", color=T.TEXT_MUTED),
            rx.cond(
                S.hours != "",
                summary_row(
                    vm.HOURS_LABEL,
                    S.hours,
                    change_button(vm.CHANGE_HOURS_NAME, href=S.hours_href),
                    divider=False,
                ),
            ),
            rx.cond(S.blocker != "", _blocker()),
            spacing="3",
            width="100%",
            align_items="start",
        )
    )


def _orders_option(title: str, detail: str, value: bool) -> rx.Component:
    selected = S.takes_orders if value else ~S.takes_orders
    return choice_card(
        rx.hstack(
            rx.vstack(
                rx.text(title, size="3", weight="medium"),
                rx.text(detail, size="2", color=T.TEXT_MUTED),
                spacing="1",
                align_items="start",
                flex="1",
                min_width="0",
            ),
            rx.cond(selected, choice_card_check()),
            width="100%",
            align="start",
            spacing="2",
        ),
        selected=selected,
        on_select=S.set_takes_orders(value),
        width="100%",
        min_height=T.TAP,
        text_align="left",
    )


def _orders_card() -> rx.Component:
    return card(
        rx.vstack(
            rx.heading(vm.ORDERS_TITLE, size="3", as_="h2", id=_ORDERS_TITLE_ID),
            rx.box(
                _orders_option(vm.ORDERS_YES, vm.ORDERS_YES_HELP, True),
                _orders_option(vm.ORDERS_NO, vm.ORDERS_NO_HELP, False),
                role="radiogroup",
                aria_labelledby=_ORDERS_TITLE_ID,
                display="grid",
                grid_template_columns=rx.breakpoints(
                    initial="minmax(0, 1fr)", sm="repeat(2, minmax(0, 1fr))"
                ),
                gap="0.75rem",
                width="100%",
            ),
            rx.cond(S.orders_idle, rx.text(vm.ORDERS_IDLE, size="2", color=T.TEXT_MUTED)),
            rx.cond(S.own_text, rx.text(vm.ORDERS_OWN_TEXT, size="2", color=T.TEXT_MUTED)),
            spacing="3",
            width="100%",
            align_items="start",
        )
    )


def _preview() -> rx.Component:
    def note(text: str | rx.Var) -> rx.Component:
        return rx.text(text, size="2", color=T.TEXT_MUTED)

    return rx.vstack(
        rx.heading(vm.PREVIEW_LABEL, size="2", as_="h3", weight="medium"),
        rx.cond(
            S.blocker != "",
            note(vm.PREVIEW_NO_HOURS),
            rx.cond(
                S.text_error != "",
                note(vm.PREVIEW_INVALID),
                rx.cond(
                    S.preview_error != "",
                    note(S.preview_error),
                    chat_bubble(
                        rx.text(
                            S.preview, size="2", white_space="pre-wrap", overflow_wrap="anywhere"
                        ),
                        custom_attrs={"data-closed-preview": "true"},
                    ),
                ),
            ),
        ),
        spacing="2",
        width="100%",
        align_items="start",
    )


def _message_card() -> rx.Component:
    quiet = {"variant": "soft", "size": "2", "min_height": T.TAP, "type": "button"}
    return card(
        rx.vstack(
            form_field(
                vm.MESSAGE_LABEL,
                rx.text_area(
                    id=MESSAGE_ID,
                    value=S.text,
                    on_change=S.set_text,
                    rows="4",
                    size="3",
                    width="100%",
                    custom_attrs={"aria-invalid": rx.cond(S.text_error != "", "true", "false")},
                ),
                S.help_text,
                error=S.text_error,
                counter=S.count,
                html_for=MESSAGE_ID,
            ),
            rx.cond(
                ~S.has_opening | S.own_text,
                rx.flex(
                    rx.cond(
                        ~S.has_opening,
                        rx.button(
                            rx.icon("clock", size=T.ICON_SM, aria_hidden="true"),
                            vm.INSERT_OPENING,
                            on_click=S.ask_insert_opening,
                            **quiet,
                        ),
                    ),
                    rx.cond(
                        S.own_text,
                        rx.button(
                            rx.icon("rotate-ccw", size=T.ICON_SM, aria_hidden="true"),
                            vm.RESTORE,
                            on_click=S.restore_text,
                            **quiet,
                            **T.tone_scheme("neutral"),
                        ),
                    ),
                    wrap="wrap",
                    gap="0.5rem",
                ),
            ),
            _preview(),
            spacing="4",
            width="100%",
            align_items="start",
        )
    )


def _save_row() -> rx.Component:
    return rx.vstack(
        field_error(S.save_error),
        rx.cond(
            S.changed_elsewhere,
            callout(
                rx.vstack(
                    rx.text(vm.CHANGED_ELSEWHERE),
                    rx.button(
                        vm.SHOW_SAVED,
                        on_click=S.show_saved,
                        type="button",
                        variant="soft",
                        size="3",
                        min_height=T.TAP,
                    ),
                    spacing="2",
                    align_items="start",
                ),
                "warn",
            ),
        ),
        rx.button(
            rx.icon("save", size=T.ICON_SM, aria_hidden="true"),
            vm.SAVE,
            on_click=S.save_notice,
            loading=S.saving,
            disabled=~S.dirty,
            type="button",
            size="3",
            min_height=T.TAP,
            width=rx.breakpoints(initial="100%", sm="auto"),
        ),
        # Always there: a live region has to exist before its text, and nothing below moves.
        rx.box(
            rx.cond(S.dirty & ~S.changed_elsewhere, signal_pill(vm.UNSAVED, "warn", "2")),
            role="status",
            aria_live="polite",
            min_height=T.TAP,
        ),
        spacing="2",
        width="100%",
        align_items="start",
    )


def _menu_tip() -> rx.Component:
    return callout(
        rx.vstack(
            rx.text(vm.MENU_TIP),
            button_link(
                vm.MENU_TIP_ACTION, href=S.menu_href, variant="soft", size="2", min_height=T.TAP
            ),
            spacing="2",
            align_items="start",
        ),
        "info",
        live=False,
    )


def _leave_dialog() -> rx.Component:
    return unsaved_dialog(
        vm.LEAVE_TITLE,
        vm.LEAVE_TEXT,
        stay=vm.LEAVE_STAY,
        discard=vm.LEAVE_DISCARD,
        save=vm.LEAVE_SAVE,
        open=S.leave_open,
        on_open_change=S.set_leave_open,
        on_discard=S.discard_and_leave,
        on_save=S.save_notice,
    )


def closed_tab() -> rx.Component:
    ready = S.loaded_for == WhatsAppState.selected_connection_id
    return rx.vstack(
        rx.cond(
            S.load_error != "",
            retry_callout(
                S.load_error, S.ensure_loaded, session_lost=S.load_error == vm.NO_SESSION
            ),
            rx.cond(
                ready,
                rx.fragment(
                    _switch_card(),
                    _orders_card(),
                    _message_card(),
                    _save_row(),
                    rx.cond(S.has_menu, _menu_tip()),
                ),
                rx.vstack(skeleton_card(2), skeleton_card(3), skeleton_card(4), width="100%"),
            ),
        ),
        _leave_dialog(),
        close_guard(S.dirty, CLOSED_GUARD),
        link_guard(S.dirty, CLOSED_GUARD, S.leave_to),
        spacing="4",
        width="100%",
        align_items="start",
        on_mount=S.ensure_loaded,
    )
