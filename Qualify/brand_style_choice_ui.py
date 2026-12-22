"""The card «¿Cómo se vería tu marca?» of Tu marca (m-25042557), while the brand has no style."""

from __future__ import annotations

import reflex as rx

from . import brand_style_choice_vm as vm
from .brand_style_choice_state import StyleChoiceState as S
from .ui import button_link, card
from .ui import tokens as T

CARD_ID = "opciones-estilo"
#: Reached by scrolling, its title stays clear of the pinned header, on a phone too.
_UNDER_HEADER = f"calc({T.SCROLL_MARGIN_TOP} + 1rem)"


def _go(variant: str) -> rx.Component:
    return button_link(
        S.card_button,
        href=S.card_href,
        variant=variant,
        size="3",
        min_height=T.TAP,
        width=rx.breakpoints(initial="100%", sm="auto"),
    )


def style_choice_card(icon: rx.Component, *, logo_known: rx.Var[bool]) -> rx.Component:
    """Nothing with the switch off or once the brand has a style (its own card says it).
    `logo_known`: the page offers the logo itself, or just received it; asking for it here too
    would say it twice, or say something that is no longer true."""
    return rx.fragment(
        rx.box(display="none", on_mount=S.load_card),
        rx.cond(
            (S.card_text != "") & ~((S.kind == vm.NO_LOGO) & logo_known),
            card(
                rx.vstack(
                    rx.hstack(
                        icon,
                        rx.vstack(
                            rx.heading(vm.TITLE, size="3", as_="h2"),
                            rx.text(S.card_text, size="2", color=T.TEXT_MUTED),
                            spacing="1",
                            align_items="start",
                            min_width="0",
                        ),
                        spacing="3",
                        align="center",
                        width="100%",
                    ),
                    rx.cond(S.card_soft, _go("soft"), _go("solid")),
                    spacing="4",
                    width="100%",
                    align_items="start",
                ),
                id=CARD_ID,
                scroll_margin_top=_UNDER_HEADER,
            ),
        ),
    )
