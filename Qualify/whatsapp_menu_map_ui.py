"""The map view of «Pasos» (m-25434829): the switch between the two views, the drawing with its
fixed line, and the right column. The step editor and the preview are the ones of the list."""

from __future__ import annotations

import reflex as rx

from .menu_map import MenuMap
from .ui import callout, card
from .ui import tokens as T
from .whatsapp_menu_map_state import (
    ORIGIN_GUIDED,
    PANEL_PREVIEW,
    PANEL_STEP,
    STEP_PANEL_ID,
)
from .whatsapp_menu_state import TOOLBAR_ELEMENT_ID
from .whatsapp_menu_state import WhatsAppMenuState as S

MAP_TITLE = "El mapa de tu menú"
MAP_HELP = (
    "Mira cómo avanza la conversación con tu cliente. Elige un paso y toca «Editar» para cambiarlo."
    " Para acomodar el mapa a tu gusto, arrastra un paso o muévelo con Mayús y las flechas: tu menú"
    " no cambia."
)
ONE_STEP = "Agrega otro paso para ver el recorrido."
OPEN_AS_MAP = "Ver mi menú como mapa"
GO_PUBLISH = "Listo, ir a publicar"
TO_LIST = "Ir a la lista"

_NEUTRAL = {"min_height": T.TAP, **T.tone_scheme("neutral")}


def _from_lg(shown: str = "flex") -> rx.Component:
    return rx.breakpoints(initial="none", lg=shown)


def _segments(label: str, value: rx.Var, on_change: object, *items: tuple[str, str]):  # noqa: ANN202
    return rx.segmented_control.root(
        *[rx.segmented_control.item(text, value=key, min_height=T.TAP) for text, key in items],
        value=value,
        on_change=on_change,
        size="2",
        min_height=T.TAP,
        custom_attrs={"aria-label": label},
    )


def view_switch() -> rx.Component:
    """«Lista | Mapa», in the title of «Pasos»."""
    return rx.cond(
        S.map_on,
        rx.box(
            _segments(
                "Cómo ver los pasos",
                rx.cond(S.map_shown, "map", "list"),
                S.show_steps_as,
                ("Lista", "list"),
                ("Mapa", "map"),
            ),
            display=_from_lg("block"),
        ),
        rx.fragment(),
    )


def open_as_map(*, soft: bool = False) -> rx.Component:
    """The link of step 4, and the soft button at the end of the AI proposal."""
    return rx.cond(
        S.map_on & S.has_menu,
        rx.button(
            rx.icon("waypoints", size=T.ICON_SM),
            OPEN_AS_MAP,
            on_click=S.finish_proposal_on_map if soft else S.open_map(ORIGIN_GUIDED),
            type="button",
            variant="soft" if soft else "ghost",
            size="3",
            display=_from_lg("inline-flex"),
            **_NEUTRAL,
        ),
        rx.fragment(),
    )


def menu_map() -> rx.Component:
    return rx.vstack(
        rx.cond(
            S.map_broken,  # there is no map to look at, and the list is already below
            rx.fragment(),
            rx.text(
                rx.cond(S.nodes.length() == 1, ONE_STEP, MAP_HELP), size="2", color=T.TEXT_MUTED
            ),
        ),
        rx.hstack(
            rx.box(
                rx.match(
                    S.map_line[1],
                    *[
                        (tone, callout(S.map_line[0], tone, live=False))
                        for tone in ("error", "warn", "ok")
                    ],
                    callout(S.map_line[0], "info", live=False),
                ),
                role="status",
                flex="1 1 18rem",
                min_width="0",
            ),
            rx.cond(
                S.map_broken,
                rx.fragment(),
                rx.button(
                    TO_LIST, on_click=S.leave_map(True), variant="ghost", size="2", **_NEUTRAL
                ),
            ),
            rx.button(
                GO_PUBLISH,
                on_click=rx.cond(
                    S.map_origin == ORIGIN_GUIDED,
                    S.leave_map(False),
                    rx.scroll_to(TOOLBAR_ELEMENT_ID),
                ),
                variant="soft",
                size="2",
                min_height=T.TAP,
            ),
            spacing="3",
            align="center",
            wrap="wrap",
            width="100%",
        ),
        rx.box(
            MenuMap.create(
                picture=S.map_picture,
                texts=S.map_texts,
                patch=S.map_patch,
                selected=S.map_selected,
                editing=S.map_editing,
                moves=S.map_moves,
                on_select=S.map_select,
                on_edit=S.map_edit,
                on_entry=S.map_entry,
                on_move=S.map_move,
                on_tidy=S.map_tidy,
                on_fail=S.map_failed,
                on_ready=S.map_ready,
                on_narrow=S.map_too_narrow,
                key=S.map_key.to_string(),
            ),
            height=rx.cond(S.map_broken, "auto", T.MAP_HEIGHT),
            width="100%",
        ),
        spacing="3",
        width="100%",
    )


def map_side(step: rx.Component, preview: rx.Component) -> rx.Component:
    """The right column: «Cambiar paso» or «Vista previa», one at a time."""
    editing = (S.map_editing != "") & (S.map_panel == PANEL_STEP)
    return rx.vstack(
        card(
            _segments(
                "Qué ver al lado del mapa",
                rx.cond(editing, PANEL_STEP, PANEL_PREVIEW),
                S.set_map_panel,
                ("Cambiar paso", PANEL_STEP),
                ("Vista previa", PANEL_PREVIEW),
            ),
            padding="0.5rem",
        ),
        rx.cond(
            editing,
            rx.box(
                step,
                id=STEP_PANEL_ID,
                tab_index=-1,
                role="region",
                aria_label="Cambiar paso",
                width="100%",
                # A step can be taller than the window: it scrolls by itself.
                max_height=T.SIDE_PANEL_MAX_HEIGHT,
                overflow_y="auto",
                border_radius=T.RADIUS_CARD,
                outline="none",
            ),
            preview,
        ),
        spacing="3",
        width="100%",
    )
