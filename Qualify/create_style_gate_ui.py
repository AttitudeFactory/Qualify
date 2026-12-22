"""The block that takes the form's place in «Crear» and «Variaciones» (m-25195547)."""

from __future__ import annotations

import reflex as rx

from .create_style_gate import (
    CAROUSEL_NOTE,
    CHOOSE_LABEL,
    GATE_ID,
    KEPT,
    OTHER_LABEL,
    TITLE,
)
from .creative_state import CreativeState
from .ui import card, empty_state
from .ui import tokens as T

_SR_ONLY = {
    "position": "absolute",
    "width": "1px",
    "height": "1px",
    "overflow": "hidden",
    "clip": "rect(0 0 0 0)",
    "white_space": "nowrap",
}


def _button(label: str, **props: object) -> rx.Component:
    return rx.button(
        label,
        size="3",
        min_height=T.TAP,
        width=rx.breakpoints(initial="100%", sm="auto"),
        **props,
    )


def style_gate_block() -> rx.Component:
    """Never an error: one more step before creating."""
    note = {"size": "2", "color": T.TEXT_MUTED, "text_align": "center", "max_width": "440px"}
    return card(
        empty_state(
            "palette",
            TITLE,
            CreativeState.style_gate_text,
            rx.vstack(
                rx.cond(CreativeState.style_gate_kept, rx.text(KEPT, **note)),
                rx.cond(CreativeState.style_gate_carousel, rx.text(CAROUSEL_NOTE, **note)),
                _button(CHOOSE_LABEL, on_click=CreativeState.choose_style_first),
                _button(
                    OTHER_LABEL,
                    variant="soft",
                    on_click=CreativeState.open_create_options,
                ),
                spacing="3",
                align="center",
                width="100%",
            ),
        ),
        id=GATE_ID,
        width="100%",
    )


def style_gate_hooks() -> rx.Component:
    """Reads the state when it is needed, and says the block when «Crear» brings it up. Nothing
    with the switch off."""
    return rx.fragment(
        rx.cond(
            CreativeState.style_gate_view == "reading",
            rx.box(
                display="none",
                key=CreativeState.style_gate_token,
                on_mount=CreativeState.read_style_gate,
            ),
        ),
        rx.cond(
            CreativeState.style_gate_token != "",
            rx.box(
                CreativeState.style_gate_announce,
                role="status",
                aria_live="polite",
                style=_SR_ONLY,
            ),
        ),
    )
