"""«¿Qué quieres cambiar?» by the map (m-25434965): the field, its button and what came of it."""

from __future__ import annotations

import reflex as rx

from . import whatsapp_menu_ask_vm as vm
from .ui import card, loading_spinner
from .ui import tokens as T
from .whatsapp_menu_ask_state import (
    ASK_ANSWER_ID,
    ASK_CANCEL_ID,
    ASK_CARD_ID,
    ASK_FIELD_ID,
    ASK_NO_ID,
    ASK_UNDO_ID,
)
from .whatsapp_menu_state import WhatsAppMenuState as S

_HELP_ID = "whatsapp-menu-ask-help"
_QUIET = {"variant": "soft", **T.tone_scheme("neutral")}
#: Brought into view on a phone, it does not touch the edge of the window.
_AT_FOOT = {**_QUIET, "scroll_margin_bottom": "0.75rem"}

_ROW_ICONS = {
    vm.ROW_CHANGED: "pencil",
    vm.ROW_ADDED: "plus",
    vm.ROW_REMOVED: "trash-2",
    vm.ROW_START: "flag",
}
_WARN = {"color": T.tone_color("warn", 11)}


def _button(text: str, on_click: object, **props: object) -> rx.Component:
    return rx.button(text, on_click=on_click, type="button", size="2", min_height=T.TAP, **props)


def _row(row: rx.Var) -> rx.Component:
    return rx.el.li(
        rx.box(
            rx.match(
                row.kind,
                *[(kind, rx.icon(icon, size=T.ICON_SM)) for kind, icon in _ROW_ICONS.items()],
                rx.icon("triangle-alert", size=T.ICON_SM, **_WARN),
            ),
            aria_hidden="true",
            flex="none",
            padding_top="0.125rem",
        ),
        rx.text(
            rx.cond(row.word != "", rx.text.strong(row.word, ": "), None),
            row.text,
            size="2",
            overflow_wrap="anywhere",
            min_width="0",
        ),
        display="flex",
        gap="0.5rem",
    )


def _rows(rows: rx.Var) -> rx.Component:
    return rx.el.ul(
        rx.foreach(rows, _row),
        role="list",
        display="grid",
        gap="0.25rem",
        list_style="none",
        padding="0",
        margin="0",
    )


def _answer() -> rx.Component:
    """What came of it: what is left to do first. Not a live region: `ask_spoken` is."""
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
                    rx.flex(
                        rx.match(
                            answer.state,
                            ("no", rx.icon("triangle-alert", size=T.ICON_SM, flex="none", **_WARN)),
                            (
                                "done",
                                rx.icon(
                                    "circle-check",
                                    size=T.ICON_SM,
                                    flex="none",
                                    color=T.tone_color("ok", 11),
                                ),
                            ),
                            rx.fragment(),
                        ),
                        rx.text(answer.text, size="2", weight="medium"),
                        gap="0.5rem",
                    ),
                    rx.cond(
                        answer.pending.length() > 0,
                        rx.box(
                            rx.text(vm.TO_DO, size="2", weight="medium"),
                            _rows(answer.pending),
                            width="100%",
                        ),
                        None,
                    ),
                    rx.cond(answer.summary != "", rx.text(answer.summary, size="2"), None),
                    rx.cond(answer.rows.length() > 0, _rows(answer.rows), None),
                    spacing="2",
                    width="100%",
                ),
                None,
            ),
        ),
        id=ASK_ANSWER_ID,
        tab_index=-1,  # a question that opens the panel is read from here
        scroll_margin_top="0.5rem",
        width="100%",
    )


def ask_card() -> rx.Component:
    answer = S.ask_answer
    return card(
        rx.vstack(
            rx.vstack(
                rx.el.label(
                    rx.text(vm.TITLE, as_="span", size="3", weight="bold"), html_for=ASK_FIELD_ID
                ),
                rx.text(
                    rx.cond(S.saves_alone, vm.HELP_ALONE, vm.HELP),
                    size="1",
                    color=T.TEXT_MUTED,
                    id=_HELP_ID,
                ),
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
            rx.text(S.ask_spoken, class_name="q-order-live q-ask-spoken", role="status"),
            rx.flex(
                rx.cond(
                    S.ask_busy,
                    _button(vm.CANCEL, S.cancel_ask, id=ASK_CANCEL_ID, **_AT_FOOT),
                    rx.cond(
                        answer.state == "ask",
                        rx.fragment(
                            _button(
                                vm.NO,
                                S.answer_ask(answer.turn, False),
                                id=ASK_NO_ID,
                                **_AT_FOOT,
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
