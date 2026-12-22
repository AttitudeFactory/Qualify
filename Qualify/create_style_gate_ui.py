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
from .ui import card
from .ui import tokens as T


def _button(label: str, **props: object) -> rx.Component:
    return rx.button(
        label,
        size="3",
        min_height=T.TAP,
        width=rx.breakpoints(initial="100%", sm="auto"),
        **props,
    )


def style_gate_block() -> rx.Component:
    """Never an error: one more step before creating. Tight on a phone, where «Elegir mi
    estilo» has to fit above the foot."""
    note = {"size": "2", "color": T.TEXT_MUTED, "text_align": "center", "max_width": "440px"}
    return card(
        rx.vstack(
            rx.icon(
                "palette",
                size=T.ICON_LG,
                color=T.TEXT_MUTED,
                display=rx.breakpoints({"0px": "none", "900px": "block"}),
            ),
            rx.heading(TITLE, size="5", as_="h2", text_align="center"),
            rx.text(CreativeState.style_gate_text, **{**note, "size": "3"}),
            rx.cond(
                CreativeState.style_gate_kept,
                # on a very low phone it goes after the buttons
                rx.text(KEPT, class_name="q-low-screen-last", **note),
            ),
            _button(CHOOSE_LABEL, on_click=CreativeState.choose_style_first),
            _button(OTHER_LABEL, variant="soft", on_click=CreativeState.open_other_formats),
            rx.cond(
                CreativeState.style_gate_carousel,
                rx.text(CAROUSEL_NOTE, class_name="q-low-screen-last", **note),
            ),
            spacing="3",
            align="center",
            width="100%",
            padding_y=rx.breakpoints({"0px": "0", "900px": "3rem"}),
        ),
        id=GATE_ID,
        padding="1rem",
        width="100%",
    )


def style_gate_hooks() -> rx.Component:
    """Reads the state when it is needed. Nothing with the switch off."""
    return rx.cond(
        CreativeState.style_gate_view == "reading",
        rx.box(
            display="none",
            key=CreativeState.style_gate_token,
            on_mount=CreativeState.read_style_gate,
        ),
    )
