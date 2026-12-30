"""«¿Qué quieres cambiar?» by the map (m-25434965): the field, its button and what came of it."""

from __future__ import annotations

import reflex as rx

from . import whatsapp_menu_ask_vm as vm
from .ui import card, loading_spinner
from .ui import tokens as T
from .whatsapp_menu_ask_state import (
    ASK_CANCEL_ID,
    ASK_CARD_ID,
    ASK_FIELD_ID,
    ASK_NO_ID,
    ASK_UNDO_ID,
)
from .whatsapp_menu_state import WhatsAppMenuState as S

_HELP_ID = "whatsapp-menu-ask-help"
_QUIET = {"variant": "soft", **T.tone_scheme("neutral")}
#: What came of it scrolls by itself: a long list does not push the step out of sight.
_LIST_MAX_HEIGHT = "11rem"

_ROW_ICONS = {
    vm.ROW_CHANGED: "pencil",
    vm.ROW_ADDED: "plus",
    vm.ROW_REMOVED: "trash-2",
    vm.ROW_START: "flag",
}


def _button(text: str, on_click: object, **props: object) -> rx.Component:
    return rx.button(text, on_click=on_click, type="button", size="2", min_height=T.TAP, **props)


def _row(row: rx.Var) -> rx.Component:
    return rx.el.li(
        rx.box(
            rx.match(
                row.kind,
                *[(kind, rx.icon(icon, size=T.ICON_SM)) for kind, icon in _ROW_ICONS.items()],
                rx.icon("triangle-alert", size=T.ICON_SM),
            ),
            aria_hidden="true",
            flex="none",
            padding_top="0.125rem",
        ),
        rx.text(
            rx.text.strong(row.word, ": "),
            row.text,
            size="2",
            overflow_wrap="anywhere",
            min_width="0",
        ),
        display="flex",
        gap="0.5rem",
    )


def _answer() -> rx.Component:
    """Said once, whole: the buttons stay out of it."""
    answer = S.ask_answer
    return rx.box(
        rx.cond(
            S.ask_busy,
            rx.flex(
                loading_spinner("sm", decorative=True),
                rx.text(rx.cond(S.ask_slow, vm.WORKING_SLOW, vm.WORKING), size="2"),
                gap="0.5rem",
                align="center",
            ),
            rx.cond(
                answer.state != "",
                rx.vstack(
                    rx.text(answer.text, size="2", weight="medium"),
                    rx.cond(answer.summary != "", rx.text(answer.summary, size="2"), None),
                    rx.cond(
                        answer.rows.length() > 0,
                        rx.el.ul(
                            rx.foreach(answer.rows, _row),
                            role="list",
                            display="grid",
                            gap="0.25rem",
                            list_style="none",
                            padding="0",
                            margin="0",
                        ),
                        None,
                    ),
                    spacing="2",
                    width="100%",
                ),
                None,
            ),
        ),
        role="status",
        aria_atomic="true",
        width="100%",
        max_height=rx.breakpoints(initial="none", lg=_LIST_MAX_HEIGHT),
        overflow_y="auto",
    )


def ask_card() -> rx.Component:
    answer = S.ask_answer
    return card(
        rx.vstack(
            rx.vstack(
                rx.el.label(
                    rx.text(vm.TITLE, as_="span", size="3", weight="bold"), html_for=ASK_FIELD_ID
                ),
                rx.text(vm.HELP, size="1", color=T.TEXT_MUTED, id=_HELP_ID),
                spacing="0",
            ),
            rx.text_area(
                id=ASK_FIELD_ID,
                value=S.ask_text,
                on_change=S.set_ask_text,
                read_only=S.ask_busy,
                placeholder=vm.EXAMPLE,
                rows="2",
                size="3",
                width="100%",
                aria_describedby=_HELP_ID,
            ),
            _answer(),
            rx.flex(
                rx.cond(
                    S.ask_busy,
                    _button(vm.CANCEL, S.cancel_ask, id=ASK_CANCEL_ID, **_QUIET),
                    rx.cond(
                        answer.state == "ask",
                        rx.fragment(
                            _button(
                                vm.NO,
                                S.answer_ask(answer.turn, False),
                                id=ASK_NO_ID,
                                **_QUIET,
                            ),
                            _button(
                                vm.YES,
                                S.answer_ask(answer.turn, True),
                                **T.tone_scheme("error"),
                            ),
                        ),
                        rx.fragment(
                            rx.cond(
                                S.can_undo_ask,
                                _button(vm.UNDO, S.undo_ask, id=ASK_UNDO_ID, **_QUIET),
                                None,
                            ),
                            _button(vm.SEND, S.ask_change),
                        ),
                    ),
                ),
                gap="0.5rem",
                wrap="wrap",
                justify="end",
                width="100%",
            ),
            spacing="2",
            width="100%",
        ),
        id=ASK_CARD_ID,
        padding="0.75rem",
        flex="none",
    )


__all__ = ["ask_card"]
