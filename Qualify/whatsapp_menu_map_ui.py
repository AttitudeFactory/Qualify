"""«Más opciones» of the menu, drawn as a map (m-25434829): the drawing with its fixed line, and its
panel: the editor of a step or of a way in, and the preview. Without the drawing, a list to choose
from opens the same panel (m-25434833).

Under `lg` (m-25434831) the map, and over it the panel, take the whole view: the styles of
`MAP_VIEW_CLASS` and `STEP_VIEW_CLASS` in `assets/qualify.css`."""

from __future__ import annotations

import reflex as rx

from .menu_map import MenuMap
from .menu_map_vm import GO_PUBLISH
from .ui import back_link, callout, loading_spinner, retry_callout
from .ui import tokens as T
from .whatsapp_menu_ask_ui import ask_card
from .whatsapp_menu_autosave_ui import save_line
from .whatsapp_menu_map_state import (
    CHOOSE_ID,
    KEEP_STEP_ID,
    MAP_FAILED,
    MAP_OFF,
    OPEN_ASK_ID,
    OPEN_PREVIEW_ID,
    PANEL_EDIT,
    PANEL_PREVIEW,
    REMOVE_STEP_ID,
    STEP_PANEL_ID,
    STEP_TITLE_ID,
)
from .whatsapp_menu_state import WhatsAppMenuState as S
from .whatsapp_menu_vm import KIND_FLOW, NODE_KINDS, NodeChoiceVM

MAP_TITLE = "El mapa de tu menú"
PLAIN_TITLE = "Tu menú, paso a paso"
ONE_STEP = "Tu menú tiene un solo paso. Toca «Agregar paso» para que la conversación siga."
OPEN_AS_MAP = "Ver mi menú como mapa"
BACK_TO_MAP = "Mapa"

#: m-25362556: the order-form option of «Agregar paso» says when the business has no form yet.
ORDER_FORM_MISSING_SUFFIX = " (todavía no lo tienes)"

OPEN_PREVIEW = "Vista previa"
OPEN_ASK = "Pedir un cambio"
OPEN_ASK_BUSY = "Haciendo el cambio…"
CLOSE_PANEL = "Cerrar panel"
CHOOSE_LABEL = "Qué quieres cambiar"
CHOOSE_PLACEHOLDER = "Elige una entrada o un paso"
REMOVE_STEP = "Quitar este paso"
KEEP_STEP = "No quitar"
CHOOSE_ABOVE = "Elige arriba qué quieres cambiar."
CHOOSE_ONE = "O toca un paso o una entrada del mapa para cambiarlo tú."

MAP_PAGE_CLASS = "q-map-page"
MAP_VIEW_CLASS = "q-map-view"
STEP_VIEW_CLASS = "q-map-step"

_CLOSE_ID = "whatsapp-menu-close-panel"
# Escape closes the panel when nothing else is using it: a list or a dialog, a step or a line being
# moved, or a word half written with an accent. What is open is looked at first, because it closes
# before this runs. Leaving the field sends what was just typed.
_ESCAPE_DISARM = (
    "if (window.__qMapPanel) { "
    "document.removeEventListener('keydown', window.__qMapPanel.look, true); "
    "document.removeEventListener('keydown', window.__qMapPanel.close); "
    "window.__qMapPanel = null; }"
)
_ESCAPE_ARM = _ESCAPE_DISARM + (
    " window.__qMapPanel = { busy: false, "
    "look: function (e) { window.__qMapPanel.busy = !!document.querySelector("
    "'[role=dialog],[role=alertdialog],[role=menu],[role=listbox],.qm-canvas.is-linking'); }, "
    "close: function (e) { "
    "if (e.key !== 'Escape' || e.defaultPrevented || e.isComposing || e.keyCode === 229) return; "
    "if (window.__qMapPanel.busy) return; "
    f"var b = document.getElementById('{_CLOSE_ID}'); if (!b) return; "
    "if (document.activeElement) document.activeElement.blur(); b.click(); } }; "
    "document.addEventListener('keydown', window.__qMapPanel.look, true); "
    "document.addEventListener('keydown', window.__qMapPanel.close);"
)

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


def open_as_map(*, soft: bool = False) -> rx.Component:
    """The link of step 4, and the soft button at the end of the AI proposal."""
    return rx.cond(
        S.map_on & S.has_menu,
        rx.button(
            rx.icon("waypoints", size=T.ICON_SM),
            OPEN_AS_MAP,
            on_click=S.finish_proposal_on_map if soft else S.open_map(UNDER_LG_NOW),
            type="button",
            variant="soft" if soft else "ghost",
            size="3",
            **_NEUTRAL,
        ),
        rx.fragment(),
    )


def _go_publish(display: object, **props: object) -> rx.Component:
    return rx.button(
        GO_PUBLISH,
        on_click=S.publish_from_map,
        variant="soft",
        min_height=T.TAP,
        display=display,
        **props,
    )


def _opener(label: str, icon: str, on_click: object, **props: object) -> rx.Component:
    return rx.button(
        rx.icon(icon, size=T.ICON_SM),
        label,
        on_click=on_click,
        variant="outline",
        **{"size": "2", **_NEUTRAL, **props},
    )


def _preview_button(**props: object) -> rx.Component:
    return _opener(OPEN_PREVIEW, "message-circle", S.map_open_preview, id=OPEN_PREVIEW_ID, **props)


def _ask_button() -> rx.Component:
    """A change goes on with the panel closed: here is where it is seen."""
    return rx.button(
        rx.cond(
            S.ask_busy,
            rx.fragment(loading_spinner("sm", decorative=True), OPEN_ASK_BUSY),
            rx.fragment(rx.icon("sparkles", size=T.ICON_SM), OPEN_ASK),
        ),
        on_click=S.map_open_ask,
        id=OPEN_ASK_ID,
        variant="outline",
        size="2",
        **_NEUTRAL,
    )


def _drawing() -> rx.Component:
    """While it cannot be drawn in the browser, the notice of `menu_map.jsx` is here."""
    return rx.box(
        MenuMap.create(
            picture=S.map_picture,
            texts=S.map_texts,
            patch=S.map_patch,
            selected=S.map_selected,
            editing=rx.cond(S.map_panel == PANEL_EDIT, S.map_editing, ""),
            entry=rx.cond(S.map_panel == PANEL_EDIT, S.map_entry_kind, ""),
            entry_key=S.map_entry_key,
            testing=S.map_panel == PANEL_PREVIEW,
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
        width="100%",
        class_name="q-map-box",
        scroll_margin_top=T.SCROLL_MARGIN_TOP,
    )


def _no_drawing() -> rx.Component:
    """Off, or not drawn by the server. The map is what measures the window: here, this."""
    return rx.box(
        rx.cond(
            S.map_undrawn & S.map_on,
            retry_callout(MAP_FAILED, S.map_retry),
            callout(MAP_OFF, "info", live=False),
        ),
        width="100%",
        on_mount=rx.call_script(
            "!window.matchMedia('(min-width: 80em)').matches", callback=S.map_width
        ),
    )


def _choose() -> rx.Component:
    """In place of the drawing: every way in and every step, each one opens in the same panel."""

    def group(title: str, choices: rx.Var[list[NodeChoiceVM]]) -> rx.Component:
        return rx.select.group(
            rx.select.label(title),
            rx.foreach(choices, lambda c: rx.select.item(c.label, value=c.node_id)),
        )

    return rx.vstack(
        rx.el.label(
            CHOOSE_LABEL, html_for=CHOOSE_ID, class_name="rt-Text rt-r-size-2 rt-r-weight-medium"
        ),
        rx.select.root(
            rx.select.trigger(
                placeholder=CHOOSE_PLACEHOLDER,
                id=CHOOSE_ID,
                aria_label=CHOOSE_LABEL,
                width="100%",
                min_height=T.TAP,
            ),
            rx.select.content(
                group("Entrada", S.map_entry_choices),
                group("Pasos", S.map_choices),
                class_name="q-tap-phone",
                position="popper",
            ),
            value=S.map_chosen,
            on_change=S.map_choose,
            size="3",
        ),
        # On the map their lane and their cards say it.
        rx.cond(
            S.unused_steps_notice != "",
            rx.text(S.unused_steps_notice, size="2", color=T.TEXT_MUTED),
            rx.fragment(),
        ),
        spacing="2",
        width="100%",
        max_width=T.READ_MAX,
    )


def menu_map() -> rx.Component:
    return rx.vstack(
        save_line(),
        rx.cond(
            S.nodes.length() == 1,
            rx.text(ONE_STEP, size="2", color=T.TEXT_MUTED),
            rx.fragment(),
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
                role=rx.cond(S.ask_heard, "none", "status"),
                flex="1 1 18rem",
                min_width="0",
            ),
            # The buttons go down together: beside the panel none is left in a row of its own.
            rx.flex(
                rx.cond(
                    S.map_fix[2] != "",
                    rx.button(
                        S.map_fix[2],
                        on_click=S.map_to_fix,
                        variant="soft",
                        size="2",
                        min_height=T.TAP,
                    ),
                    rx.fragment(),
                ),
                rx.cond(
                    S.map_panel != "",
                    rx.fragment(),
                    rx.flex(
                        rx.cond(S.map_ai_on & ~S.map_plain, _ask_button(), rx.fragment()),
                        rx.cond(S.map_phone, rx.fragment(), _preview_button()),
                        gap="0.5rem",
                        display=rx.breakpoints(initial="none", lg="flex"),
                    ),
                ),
                _go_publish(rx.breakpoints(initial="none", lg="flex"), size="2"),
                gap="0.75rem",
                align="center",
                wrap="wrap",
                margin_left="auto",
                display=rx.breakpoints(initial="contents", lg="flex"),
            ),
            spacing="3",
            align="center",
            wrap="wrap",
            width="100%",
        ),
        rx.cond(S.map_on & ~S.map_undrawn, _drawing(), _no_drawing()),
        rx.cond(S.map_plain, _choose(), rx.fragment()),
        rx.cond(S.map_ai_on & S.map_phone & ~S.map_plain, ask_card(), rx.fragment()),
        # Side by side, as tall as the one there was.
        rx.flex(
            rx.cond(S.map_phone, _preview_button(size="3"), rx.fragment()),
            _go_publish("flex", size="3", flex="1 0 auto"),
            gap="0.5rem",
            wrap="wrap",
            width="100%",
            display=_UNDER_LG,
        ),
        spacing="3",
        width="100%",
    )


def remove_step() -> rx.Component:
    """At the foot of the step in the panel, where the strip of the map does not do it: on a phone,
    and without the drawing."""
    small = {"size": "3", "min_height": T.TAP}
    return rx.cond(
        (S.map_phone | S.map_plain) & (S.nodes.length() > 1),
        rx.cond(
            S.map_asks_remove != "",
            rx.vstack(
                callout(S.map_asks_remove, "warn"),
                rx.flex(
                    rx.button(
                        "Quitar",
                        on_click=S.map_remove(S.map_editing, True),
                        **small,
                        **T.tone_scheme("error"),
                    ),
                    rx.button(
                        KEEP_STEP,
                        on_click=S.map_keep,
                        id=KEEP_STEP_ID,
                        variant="soft",
                        **small,
                        **T.tone_scheme("neutral"),
                    ),
                    gap="0.75rem",
                    wrap="wrap",
                ),
                spacing="3",
                width="100%",
            ),
            rx.button(
                rx.icon("trash-2", size=T.ICON_SM),
                REMOVE_STEP,
                on_click=S.map_remove(S.map_editing, False),
                id=REMOVE_STEP_ID,
                variant="outline",
                width="100%",
                **small,
                **T.tone_scheme("neutral"),
            ),
        ),
        rx.fragment(),
    )


def _panel_title() -> rx.Component:
    """The focus lands here: it is read, and the fields come next."""
    return rx.heading(
        S.map_step_name,
        size="3",
        as_="h3",
        id=STEP_TITLE_ID,
        tab_index=-1,
        outline="none",
        overflow_wrap="anywhere",
    )


def _panel_head() -> rx.Component:
    return rx.hstack(
        rx.cond(
            S.map_phone,
            rx.fragment(
                back_link(
                    rx.cond(S.map_plain, "Volver", BACK_TO_MAP),
                    on_click=S.map_close_step,
                    aria_label=rx.cond(S.map_plain, "Volver a tu menú", "Volver al mapa"),
                    id=_CLOSE_ID,
                ),
                rx.cond(S.map_panel == PANEL_EDIT, _panel_title(), rx.fragment()),
            ),
            rx.fragment(
                _segments(
                    "Qué ver junto al mapa",
                    S.map_panel,
                    S.set_map_panel,
                    ("Editar", PANEL_EDIT),
                    (OPEN_PREVIEW, PANEL_PREVIEW),
                ),
                rx.spacer(),
                rx.icon_button(
                    rx.icon("x", size=T.ICON_SM),
                    on_click=S.map_close_step,
                    id=_CLOSE_ID,
                    variant="ghost",
                    size="3",
                    margin="0",
                    min_width=T.TAP,
                    aria_label=CLOSE_PANEL,
                    title=CLOSE_PANEL,
                    **_NEUTRAL,
                ),
            ),
        ),
        align="center",
        spacing="3",
        width="100%",
        padding="0.25rem 0.25rem 0.75rem",
        class_name="q-map-step-head",
    )


def map_side(step: rx.Component, entry: rx.Component, preview: rx.Component) -> rx.Component:
    """The panel of the map: at its right on a computer, over it on a phone. Closed it is not in
    the page: what was typed, asked and chatted lives in the state."""
    nothing = (S.map_editing == "") & (S.map_entry_kind == "")
    editor = rx.vstack(
        rx.cond(S.map_ai_on & ~S.map_phone & ~S.map_plain, ask_card(), rx.fragment()),
        rx.cond(S.map_phone | nothing, rx.fragment(), _panel_title()),
        rx.cond(
            nothing,
            rx.text(rx.cond(S.map_plain, CHOOSE_ABOVE, CHOOSE_ONE), size="2", color=T.TEXT_MUTED),
            rx.cond(S.map_entry_kind != "", entry, step),
        ),
        spacing="3",
        width="100%",
        align_items="stretch",
    )
    return rx.cond(
        S.map_panel != "",
        rx.box(
            _panel_head(),
            rx.cond(S.map_phone, save_line(), rx.fragment()),  # over the line of the map
            rx.cond(S.map_panel == PANEL_PREVIEW, preview, editor),
            id=STEP_PANEL_ID,
            class_name=rx.cond(
                S.map_panel == PANEL_PREVIEW, f"{STEP_VIEW_CLASS} is-preview", STEP_VIEW_CLASS
            ),
            role="region",
            aria_label=rx.cond(S.map_panel == PANEL_PREVIEW, OPEN_PREVIEW, "Editar"),
            tab_index=-1,
            outline="none",
            width="100%",
            on_mount=rx.call_script(_ESCAPE_ARM),
            on_unmount=rx.call_script(_ESCAPE_DISARM),
        ),
        rx.fragment(),
    )
