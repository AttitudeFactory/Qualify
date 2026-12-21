"""The «Pedir más a Qualify» block (m-24852129), shared by Crear (a counter at 0) and
Configuración (always, next to the plan): the button (solid in Crear, soft in Configuración),
«Pedido enviado» while the team has not answered, and the confirmation that says how the
payment link will arrive.
Design-system primitives only; fits a 360 px screen (the button wraps to full width)."""

from __future__ import annotations

import reflex as rx

from .ask_more_state import AskMoreState
from .ask_more_vm import ASK_MORE_CARD_LABEL, ASK_MORE_CARD_TEXT
from .ui import callout, suggestion_card
from .ui import tokens as T


def ask_more_block(exhausted: str | rx.Var[str]) -> rx.Component:
    """`exhausted`: what ran out (`creations`, `videos`, `previews`) or `settings`."""
    return rx.vstack(
        rx.cond(AskMoreState.error != "", callout(AskMoreState.error, "error")),
        rx.cond(AskMoreState.notice != "", callout(AskMoreState.notice, "ok")),
        rx.button(
            rx.cond(AskMoreState.sent, rx.icon("check", size=15), rx.icon("send", size=15)),
            AskMoreState.button_label,
            on_click=AskMoreState.request(exhausted),
            loading=AskMoreState.requesting,
            disabled=AskMoreState.sent,
            # Configuración's block is secondary there; Crear's stays the one solid action.
            variant=rx.cond(exhausted == "settings", "soft", "solid"),
            size="3",
            min_height=T.TAP,
            max_width="100%",
            white_space="normal",
            class_name="q-ask-more",
        ),
        spacing="2",
        width="100%",
        align_items="start",
        on_mount=AskMoreState.load,
    )


def ask_more_card(exhausted: rx.Var[str]) -> rx.Component:
    """Crear's «Pedir más a Qualify» (m-25249767): the LAST card of «Qualify te sugiere»
    when a counter is at 0, without ✦ — a request to the team, not an idea of the AI
    (founder, 2026-12-06, decision 2). Same state and handler as `ask_more_block`; the
    request is refused twice by the state itself (`requesting` / `sent`)."""
    return rx.box(
        suggestion_card(
            ASK_MORE_CARD_LABEL,
            rx.vstack(
                rx.text(ASK_MORE_CARD_TEXT),
                rx.cond(AskMoreState.error != "", callout(AskMoreState.error, "error")),
                rx.cond(AskMoreState.notice != "", callout(AskMoreState.notice, "ok")),
                spacing="2",
                width="100%",
                align_items="start",
            ),
            use_label=AskMoreState.button_label,
            on_use=AskMoreState.request(exhausted),
            ai=False,
            loading=AskMoreState.requesting,
            disabled=AskMoreState.sent,
        ),
        width="100%",
    )


__all__ = ["ask_more_block", "ask_more_card"]
