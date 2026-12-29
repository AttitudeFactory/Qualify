"""What the open step says about the order form and about ordering (m-25434832), in the list
and beside the map. The words are in `whatsapp_order_form_vm.py`."""

from __future__ import annotations

import reflex as rx

from .ui import callout
from .ui import tokens as T
from .whatsapp_form_state import WhatsAppFormState as F
from .whatsapp_form_vm import UNSAVED_NOTE
from .whatsapp_marketing_ui import order_form_help
from .whatsapp_menu_state import WhatsAppMenuState as S
from .whatsapp_menu_vm import PAYMENTS_INVITE_BUTTON
from .whatsapp_order_form_vm import ACTION_RETRY
from .whatsapp_state import WhatsAppState
from .whatsapp_templates_vm import ORDER_FORM_REVIEW, ORDER_FORM_REVIEW_MESSAGE

_COLUMN = {"spacing": "2", "width": "100%", "align_items": "start"}


def note(text: rx.Var[str]) -> rx.Component:
    """A note of the step, nothing when empty."""
    return rx.cond(text != "", rx.text(text, size="2", color=T.TEXT_MUTED), rx.fragment())


def form_button() -> rx.Component:
    """One button for every state, so that «Intentar de nuevo» keeps the focus when it turns
    into another one."""
    status = S.order_form_status
    retry = status.action == ACTION_RETRY
    return rx.cond(
        status.button != "",
        rx.vstack(
            rx.button(
                rx.cond(
                    retry,
                    rx.icon("rotate-cw", size=T.ICON_SM),
                    rx.icon("clipboard-list", size=T.ICON_SM),
                ),
                status.button,
                on_click=rx.cond(retry, S.refresh_order_form(), F.open_editor()),
                loading=retry & S.order_form_reading,
                type="button",
                variant="soft",
                size="3",
                min_height=T.TAP,
            ),
            rx.cond(
                F.dirty & ~F.is_open & (F.number == WhatsAppState.selected_connection_id),
                note(UNSAVED_NOTE),
            ),
            **_COLUMN,
        ),
        rx.fragment(),
    )


def form_status() -> rx.Component:
    """How the number's form is, and what the owner can do about it."""
    status = S.order_form_status
    return rx.vstack(
        rx.box(
            rx.cond(
                status.warns,
                callout(status.text, "warn", live=False),
                note(status.text),
            ),
            role="status",
            width="100%",
        ),
        form_button(),
        rx.cond(
            # one help drawer at a time: the editor mounts its own
            status.asks_help & ~F.is_open,
            order_form_help(ORDER_FORM_REVIEW, ORDER_FORM_REVIEW_MESSAGE),
            rx.fragment(),
        ),
        **_COLUMN,
    )


def ordering_notes() -> rx.Component:
    """What happens when the customer orders: notes of the step, never steps."""
    orders = S.selected_orders
    return rx.vstack(
        note(orders.intro),
        rx.cond(
            orders.then.length() > 0,
            rx.el.ol(
                rx.foreach(
                    orders.then,
                    lambda text: rx.el.li(rx.text(text, size="2", color=T.TEXT_MUTED)),
                ),
                list_style_type="decimal",
                padding_left="1.25rem",
                margin="0",
                color=T.TEXT_MUTED,
                font_size="var(--font-size-2)",  # the numbers, as their text
            ),
            rx.fragment(),
        ),
        note(orders.payment),
        rx.cond(
            orders.adds_payments,
            rx.button(
                rx.icon("wallet", size=T.ICON_SM),
                PAYMENTS_INVITE_BUTTON,
                on_click=S.save_and_open_payments,
                disabled=S.saving | S.publishing,
                type="button",
                variant="soft",
                size="3",
                min_height=T.TAP,
            ),
            rx.fragment(),
        ),
        **_COLUMN,
    )


def exit_note(key: str | rx.Var[str]) -> rx.Component:
    """Under the way out where the customer is asked how to pay."""
    orders = S.selected_orders
    return rx.cond(orders.exit_keys.contains(key), note(orders.exit_note), rx.fragment())
