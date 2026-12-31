"""The map view of «Pasos» (m-25434829): the switch between the two views, the drawing with its
fixed line, and the right column. The step editor and the preview are the ones of the list.

Under `lg` (m-25434831) the map, and over it the editor, take the whole view: the styles of
`MAP_VIEW_CLASS` and `STEP_VIEW_CLASS` in `assets/qualify.css`."""

from __future__ import annotations

import reflex as rx

from .menu_map import MenuMap
from .menu_map_vm import GO_PUBLISH
from .ui import back_link, callout, card
from .ui import tokens as T
from .whatsapp_menu_ask_ui import ask_card
from .whatsapp_menu_map_state import (
    ORIGIN_GUIDED,
    PANEL_PREVIEW,
    PANEL_STEP,
    STEP_PANEL_ID,
    STEP_TITLE_ID,
    TOOLBAR_ELEMENT_ID,
)
from .whatsapp_menu_state import WhatsAppMenuState as S
from .whatsapp_menu_vm import KIND_FLOW, NODE_KINDS

MAP_TITLE = "El mapa de tu menú"
MAP_HELP = (
    "Elige un paso y toca «Editar» para cambiarlo."
    " Arrástralo o usa Mayús y las flechas para acomodar el mapa: tu menú no cambia."
)
ONE_STEP = "Agrega otro paso para ver el recorrido."
#: On a phone «Agregar paso» is not on the map.
ONE_STEP_PHONE = "Tu menú tiene un solo paso. Para agregar otro, toca «Lista»."
OPEN_AS_MAP = "Ver mi menú como mapa"
TO_LIST = "Ir a la lista"
BACK_TO_MAP = "Mapa"

#: m-25362556: the order-form option of «Agregar paso» says when the business has no form yet.
ORDER_FORM_MISSING_SUFFIX = " (todavía no lo tienes)"

MAP_VIEW_CLASS = "q-map-view"
STEP_VIEW_CLASS = "q-map-step"

_NEUTRAL = {"min_height": T.TAP, **T.tone_scheme("neutral")}


#: Whether the window is under `lg`, read in the browser when the button is tapped: the first
#: picture is then already the one of that width.
UNDER_LG_NOW = rx.Var("!window.matchMedia('(min-width: 80em)').matches", _var_type=bool)

_UNDER_LG = rx.breakpoints(initial="flex", lg="none")


def kind_label(kind: str, label: str) -> rx.Var | str:
    if kind != KIND_FLOW:
        return label
    return rx.cond(S.order_form_ready, label, label + ORDER_FORM_MISSING_SUFFIX)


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
        _segments(
            "Cómo ver los pasos",
            rx.cond(S.map_shown, "map", "list"),
            lambda view: S.show_steps_as(view, UNDER_LG_NOW),
            ("Lista", "list"),
            ("Mapa", "map"),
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
            on_click=(
                S.finish_proposal_on_map(UNDER_LG_NOW)
                if soft
                else S.open_map(ORIGIN_GUIDED, UNDER_LG_NOW)
            ),
            type="button",
            variant="soft" if soft else "ghost",
            size="3",
            **_NEUTRAL,
        ),
        rx.fragment(),
    )


def _go_publish(on_click: object, display: object, **props: object) -> rx.Component:
    return rx.button(
        GO_PUBLISH,
        on_click=on_click,
        variant="soft",
        min_height=T.TAP,
        display=display,
        **props,
    )


def menu_map() -> rx.Component:
    # A phone has room for one text: that a menu of one step needs another.
    one_step = S.nodes.length() == 1
    # Connecting on a computer, the strip of the map says how: that height is for the drawing.
    no_help = S.map_edits & ~one_step
    return rx.vstack(
        rx.cond(
            S.map_broken | no_help,  # broken: no map to look at, and the list is already below
            rx.fragment(),
            rx.text(
                rx.cond(one_step, rx.cond(S.map_phone, ONE_STEP_PHONE, ONE_STEP), MAP_HELP),
                size="2",
                color=T.TEXT_MUTED,
                display=rx.breakpoints(initial=rx.cond(one_step, "block", "none"), lg="block"),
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
                # One voice at a time: with an answer of «¿Qué quieres cambiar?», that one tells it.
                role=rx.cond(S.ask_busy | (S.ask_answer.state != ""), "none", "status"),
                flex="1 1 18rem",
                min_width="0",
            ),
            rx.cond(
                S.map_broken,
                rx.fragment(),
                # On a phone «Lista» is right above: this one shows when the keyboard gets to it.
                rx.button(
                    TO_LIST,
                    on_click=S.leave_map(True),
                    variant="ghost",
                    size="2",
                    class_name="q-map-skip",
                    **_NEUTRAL,
                ),
            ),
            _go_publish(
                rx.cond(
                    S.map_origin == ORIGIN_GUIDED,
                    S.leave_map(False),
                    rx.scroll_to(TOOLBAR_ELEMENT_ID),
                ),
                rx.breakpoints(initial=rx.cond(S.map_broken, "flex", "none"), lg="flex"),
                size="2",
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
                edits=S.map_edits,
                said=S.map_said,
                place=S.map_place,
                kinds=[[kind, kind_label(kind, label)] for kind, label in NODE_KINDS],
                on_select=S.map_select,
                on_edit=S.map_edit,
                on_entry=S.map_entry,
                on_move=S.map_move,
                on_tidy=S.map_tidy,
                on_connect=S.map_connect,
                on_disconnect=S.map_disconnect,
                on_start=S.map_start,
                on_add=S.map_add,
                on_remove=S.map_remove,
                on_undo=S.map_undo,
                on_fail=S.map_failed,
                on_ready=S.map_ready,
                on_width=S.map_width,
                key=S.map_key.to_string(),
            ),
            height=rx.cond(
                S.map_broken, "auto", rx.cond(no_help, T.MAP_HEIGHT_NO_HELP, T.MAP_HEIGHT)
            ),
            width="100%",
            class_name="q-map-box",
            scroll_margin_top=T.SCROLL_MARGIN_TOP,
        ),
        rx.cond(S.map_ai_on & S.map_phone & ~S.map_broken, ask_card(), rx.fragment()),
        rx.cond(
            S.map_broken,
            rx.fragment(),
            _go_publish(S.publish_from_map, _UNDER_LG, size="3", width="100%"),
        ),
        spacing="3",
        width="100%",
    )


def map_side(step: rx.Component, preview: rx.Component) -> rx.Component:
    """The right column: «Cambiar paso» or «Vista previa», one at a time."""
    editing = (S.map_editing != "") & (S.map_panel == PANEL_STEP)
    # With the field of the changes or the preview in it, the column is as tall as the window and
    # scrolls: the field of the chat and the map are in sight at once. A step alone does it itself.
    asks = S.map_ai_on & ~S.map_phone
    return rx.vstack(
        rx.cond(asks, ask_card(), rx.fragment()),
        card(
            _segments(
                "Qué ver al lado del mapa",
                rx.cond(editing, PANEL_STEP, PANEL_PREVIEW),
                S.set_map_panel,
                ("Cambiar paso", PANEL_STEP),
                ("Vista previa", PANEL_PREVIEW),
            ),
            padding="0.5rem",
            flex="none",
        ),
        rx.cond(
            editing,
            rx.box(
                rx.hstack(
                    rx.box(
                        back_link(
                            BACK_TO_MAP, on_click=S.map_close_step, aria_label="Volver al mapa"
                        ),
                        display=_UNDER_LG,
                    ),
                    # The focus lands here: it is read, and the fields come next.
                    rx.heading(
                        S.map_step_name,
                        size="3",
                        as_="h3",
                        id=STEP_TITLE_ID,
                        tab_index=-1,
                        outline="none",
                        overflow_wrap="anywhere",
                    ),
                    align="center",
                    spacing="3",
                    padding="0.25rem 0.25rem 0.75rem",
                    class_name="q-map-step-head",
                ),
                step,
                id=STEP_PANEL_ID,
                class_name=STEP_VIEW_CLASS,
                role="region",
                aria_label="Cambiar paso",
                width="100%",
                # A step can be taller than the window: it scrolls by itself.
                max_height=T.SIDE_PANEL_MAX_HEIGHT,
                overflow_y="auto",
                border_radius=T.RADIUS_CARD,
            ),
            preview,
        ),
        spacing="3",
        width="100%",
        class_name=rx.cond(~S.map_phone & (S.map_ai_on | ~editing), "q-map-asks", ""),
    )
