"""The card «El estilo de tu marca» of Tu marca (m-25042545)."""

from __future__ import annotations

import reflex as rx

from . import brand_style_vm as vm
from .brand_style_state import BACK_ID, HEADING_ID, WARNING_ID, BrandStyleState
from .catalog_gallery_page import style_fold, style_image_grid
from .catalog_vm import BRAND_STYLE_PATH
from .ui import button_link, callout, card, fold, retry_callout, skeleton_card, tone_badge
from .ui import tokens as T

S = BrandStyleState
_FOCUS_ID = "estilo-foco"
_FOCUS_SCRIPT = (
    "setTimeout(() => {"
    f" const t = document.getElementById('{_FOCUS_ID}')?.dataset.target;"
    " if (t) { document.getElementById(t)?.focus(); }"
    " }, 50)"
)


def _thumbnail(row: rx.Var[dict[str, str]]) -> rx.Component:
    """The style drawn from its own colours: no request, no cost."""
    return rx.box(
        rx.box(
            position="absolute",
            top="12px",
            left="14px",
            width="28px",
            height="28px",
            border_radius="9999px",
            background=row["surface"],
        ),
        rx.box(
            position="absolute",
            bottom="0",
            left="0",
            width="100%",
            height="14px",
            background=row["accent"],
        ),
        position="relative",
        overflow="hidden",
        width="56px",
        height="70px",
        flex_shrink="0",
        border=T.BORDER,
        border_radius=T.RADIUS_CONTROL,
        background=row["background"],
        aria_hidden="true",
    )


def _name(row: rx.Var[dict[str, str]]) -> rx.Component:
    return rx.text(
        row["name"], size="3", weight="bold", color=T.TEXT_STRONG, overflow_wrap="anywhere"
    )


def _date(row: rx.Var[dict[str, str]]) -> rx.Component:
    return rx.text(row["date"], size="2", color=T.TEXT_STRONG)


def _row(row: rx.Var[dict[str, str]], *text: rx.Component) -> rx.Component:
    return rx.hstack(
        _thumbnail(row),
        rx.vstack(*text, spacing="1", align_items="start", min_width="0"),
        spacing="3",
        align="center",
        flex="1",
        min_width="0",
    )


def _previous_row(row: rx.Var[dict[str, str]]) -> rx.Component:
    return rx.el.li(
        rx.flex(
            _row(row, _name(row), _date(row)),
            rx.button(
                rx.icon("rotate-ccw", size=T.ICON_SM),
                vm.BACK_LABEL,
                id=BACK_ID + row["id"],
                variant="soft",
                size="3",
                min_height=T.TAP,
                width=rx.breakpoints(initial="100%", sm="auto"),
                aria_label=row["label"],
                on_click=S.ask(row["id"]),
            ),
            direction={"initial": "column", "sm": "row"},
            align={"initial": "stretch", "sm": "center"},
            spacing="3",
            width="100%",
        ),
        width="100%",
    )


def _list(rows: rx.Var[list[dict[str, str]]]) -> rx.Component:
    return rx.el.ul(
        rx.foreach(rows, _previous_row),
        display="flex",
        flex_direction="column",
        gap="1rem",
        list_style="none",
        padding="0",
        margin="0",
        width="100%",
    )


def _dialog() -> rx.Component:
    return rx.alert_dialog.root(
        rx.alert_dialog.content(
            rx.alert_dialog.title(vm.DIALOG_TITLE),
            rx.alert_dialog.description(
                vm.DIALOG_BODY_START + S.chosen_name + vm.DIALOG_BODY_END, size="2"
            ),
            rx.flex(
                rx.alert_dialog.cancel(
                    rx.button(
                        vm.CANCEL_LABEL,
                        variant="soft",
                        color_scheme="gray",
                        size="3",
                        min_height=T.TAP,
                        disabled=S.busy,
                    ),
                ),
                # not `alert_dialog.action`: it would close before the change is saved
                rx.button(
                    vm.CONFIRM_LABEL,
                    size="3",
                    min_height=T.TAP,
                    loading=S.busy,
                    on_click=S.confirm,
                ),
                justify="end",
                gap="0.75rem",
                margin_top="1.25rem",
                wrap="wrap",
            ),
            max_width="28rem",
            on_close_auto_focus=rx.call_script(_FOCUS_SCRIPT).prevent_default,
        ),
        open=S.dialog_open,
        on_open_change=S.set_dialog_open,
    )


def _card(icon: rx.Component) -> rx.Component:
    return card(
        rx.vstack(
            rx.hstack(
                icon,
                rx.vstack(
                    rx.heading(vm.TITLE, size="3", as_="h2", id=HEADING_ID, tab_index=-1),
                    rx.text(vm.SUBTITLE, size="2", color=T.TEXT_MUTED),
                    spacing="1",
                    align_items="start",
                    min_width="0",
                ),
                spacing="3",
                align="center",
                width="100%",
            ),
            _row(
                S.current,
                _name(S.current),
                tone_badge(vm.IN_USE, "ok", icon="check"),
                _date(S.current),
            ),
            rx.cond(
                S.images.length() > 0,
                style_fold(
                    S.images_title,
                    rx.vstack(
                        rx.text(vm.IMAGES_NOTE, size="2", color=T.TEXT_MUTED),
                        style_image_grid(S.images),
                        spacing="3",
                        width="100%",
                        align_items="stretch",
                    ),
                ),
            ),
            # it only opens the page: nothing is asked for from here
            button_link(
                vm.OTHERS_LABEL,
                href=BRAND_STYLE_PATH,
                variant="soft",
                size="3",
                min_height=T.TAP,
                align_self=rx.breakpoints(initial="stretch", sm="start"),
            ),
            rx.cond(
                S.warning != "",
                callout(S.warning, "warn", id=WARNING_ID, tab_index=-1),
            ),
            rx.cond(
                S.has_previous,
                rx.vstack(
                    rx.heading(vm.PREVIOUS_TITLE, size="2", as_="h3"),
                    _list(S.previous),
                    rx.cond(S.more.length() > 0, fold(S.more_label, _list(S.more))),
                    spacing="3",
                    width="100%",
                ),
                rx.text(vm.ONLY_ONE, size="2", color=T.TEXT_MUTED),
            ),
            spacing="4",
            width="100%",
            align_items="stretch",
        ),
        id="seccion-estilo",
        scroll_margin_top=T.SCROLL_MARGIN_TOP,
    )


def brand_style_section(icon: rx.Component) -> rx.Component:
    """Nothing with the switch off or while the brand has no style."""
    return rx.fragment(
        rx.box(display="none", on_mount=S.load),
        rx.el.span(id=_FOCUS_ID, custom_attrs={"data-target": S.focus_id}, hidden=True),
        _dialog(),
        rx.cond(
            S.enabled,
            rx.cond(
                S.loading,
                skeleton_card(2),
                rx.cond(
                    S.load_error != "",
                    rx.box(
                        retry_callout(S.load_error, S.load),
                        id=WARNING_ID,
                        tab_index=-1,
                        width="100%",
                    ),
                    rx.cond(S.has_style, _card(icon)),
                ),
            ),
        ),
    )
