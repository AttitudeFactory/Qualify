"""«¿Cómo se vería tu marca?» (`/brand/kit/estilo`, m-25042557): compare the proposed styles
and choose one."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import reflex as rx

from . import brand_style_choice_vm as vm
from .brand_style_choice_state import CHOOSE_ID, FOCUS_NODE_ID, FOCUS_SCRIPT, MORE_ID, OPTION_ID
from .brand_style_choice_state import StyleChoiceState as S
from .clip_wait_ui import _SR_ONLY
from .r2_media import BACKEND_BASE
from .ui import (
    app_shell,
    button_link,
    callout,
    card_grid,
    drawer,
    empty_state,
    media_thumb,
    page_body,
    page_header,
    progress_panel,
    retry_callout,
    skeleton_grid,
    tone_badge,
)
from .ui import tokens as T
from .ui.route_history import route_history

_POST = "4 / 5"
_STORY = "9 / 16"
_BIG: dict[str, Any] = {"size": "3", "min_height": T.TAP}


def _button(label: str | rx.Var, on_click: Any, *, soft: bool = False, **props: Any):
    if soft:
        props["variant"] = "soft"
    return rx.button(label, on_click=on_click, type="button", **_BIG, **props)


def _link(label: str | rx.Var, href: Any, *, soft: bool = False) -> rx.Component:
    return button_link(label, href=href, **({"variant": "soft"} if soft else {}), **_BIG)


def _actions(*buttons: rx.Component) -> rx.Component:
    return rx.flex(*buttons, spacing="3", wrap="wrap", justify="center")


def _help(message: str) -> rx.Component:
    """«Pedir ayuda», in the app's own help drawer (as `order_form_help`)."""
    from .connections_page import support_drawer  # noqa: PLC0415
    from .connections_state import SUPPORT_SCREEN_BRAND_STYLE, ConnectionsState  # noqa: PLC0415

    return rx.vstack(
        rx.button(
            rx.icon("life-buoy", size=T.ICON_SM),
            vm.HELP,
            on_click=ConnectionsState.open_support_for(SUPPORT_SCREEN_BRAND_STYLE, message),
            type="button",
            variant="soft",
            **_BIG,
        ),
        rx.cond(
            ConnectionsState.brand_style_support_notice != "",
            callout(ConnectionsState.brand_style_support_notice, "ok", icon="life-buoy"),
        ),
        support_drawer(),
        spacing="3",
        align_items="start",
    )


# --- the grid --------------------------------------------------------------------------------


def _picture(src: rx.Var[str], ratio: str, alt: str | rx.Var[str]) -> rx.Component:
    return rx.box(
        media_thumb(
            BACKEND_BASE + src,
            has=src != "",
            width="100%",
            height="100%",
            alt=alt,
            on_error=S.image_failed(src),
            loading="lazy",
        ),
        width="100%",
        aspect_ratio=ratio,
    )


def _heart(row: rx.Var, **props: Any) -> rx.Component:
    return rx.icon(
        "heart", size=T.ICON_MD, fill=rx.cond(row.favorite, "currentColor", "none"), **props
    )


def _option(row: rx.Var) -> rx.Component:
    """One proposal: the picture opens it, the heart marks it (two buttons, never nested)."""
    return rx.el.li(
        rx.el.button(
            _picture(row.hero, _POST, ""),
            type="button",
            id=OPTION_ID + row.id,
            aria_label=row.open_label,
            on_click=S.open_option(row.id),
            display="block",
            width="100%",
            padding="0",
            border="0",
            background="transparent",
            cursor="pointer",
            border_radius=T.RADIUS_CONTROL,
        ),
        rx.hstack(
            rx.vstack(
                rx.text(
                    row.name,
                    size="2",
                    weight="medium",
                    color=T.TEXT_STRONG,
                    overflow_wrap="anywhere",
                ),
                rx.cond(row.in_use, tone_badge(vm.IN_USE, "ok", icon="check")),
                spacing="1",
                align_items="start",
                min_width="0",
                flex="1",
                padding_top="0.75rem",
            ),
            rx.icon_button(
                _heart(row),
                type="button",
                variant="ghost",
                aria_label=row.like_label,
                aria_pressed=rx.cond(row.favorite, "true", "false"),
                on_click=S.toggle_favorite(row.id),
                width=T.TAP,
                height=T.TAP,
                margin="0",
                flex_shrink="0",
                **T.tone_scheme("accent"),
            ),
            spacing="1",
            align="start",
            width="100%",
        ),
        min_width="0",
    )


def _grid(rows: rx.Var, label: str) -> rx.Component:
    # a real list; `card_grid` lays the options out, two columns on a phone
    return rx.el.ul(
        card_grid(rx.foreach(rows, _option), min_col="9rem", display="grid"),
        list_style="none",
        padding="0",
        margin="0",
        width="100%",
        aria_label=label,
    )


def _wait_line() -> rx.Component:
    """Other options on their way while the earlier ones stay on view."""
    return rx.vstack(
        callout(rx.cond(S.wait != "", vm.WAIT_SLOW_TEXT, vm.WAIT_LINE), "info", icon="clock"),
        rx.cond(S.wait == vm.WAIT_STOPPED, _button(vm.REFRESH, S.load, soft=True)),
        spacing="3",
        align_items="start",
        width="100%",
    )


def _extra_failed() -> rx.Component:
    return rx.vstack(
        callout(
            rx.match(
                S.extra,
                (vm.FAILED_LOGO, f"{vm.EXTRA_FAILED} {vm.FAILED_LOGO_TEXT}"),
                (vm.FAILED_PHOTO, vm.EXTRA_FAILED + " " + S.photo_note),
                vm.EXTRA_FAILED,
            ),
            "warn",
        ),
        rx.match(
            S.extra,
            (vm.FAILED_LOGO, _link(vm.UPLOAD_LOGO, S.logo_href, soft=True)),
            (vm.FAILED_PHOTO, _link(vm.GO_TO_GALLERY, vm.GALLERY_ROUTE, soft=True)),
            rx.fragment(),
        ),
        spacing="3",
        align_items="start",
        width="100%",
    )


def _footer() -> rx.Component:
    return rx.match(
        S.footer,
        (
            vm.MORE,
            rx.vstack(
                rx.heading(vm.MORE_TITLE, size="3", as_="h2"),
                _button(vm.MORE_LABEL, S.open_ask, soft=True, id=MORE_ID),
                rx.text(S.left_note, size="2", color=T.TEXT_STRONG),
                spacing="2",
                align_items="start",
            ),
        ),
        (
            vm.NONE_LEFT,
            rx.vstack(
                rx.text(vm.NONE_LEFT_TEXT, size="2", color=T.TEXT_STRONG),
                _help(vm.HELP_NONE_LEFT),
                spacing="3",
                align_items="start",
            ),
        ),
        (
            vm.PAUSED,
            rx.vstack(
                rx.text(vm.HELP_TEXT, size="2", color=T.TEXT_STRONG),
                _help(vm.HELP_PAUSED),
                spacing="3",
                align_items="start",
            ),
        ),
        rx.fragment(),
    )


def _options() -> rx.Component:
    return rx.vstack(
        rx.text(vm.SUBTITLE, size="2", color=T.TEXT_STRONG),
        rx.cond(S.preparing, _wait_line()),
        rx.cond(S.extra != "", _extra_failed()),
        rx.cond(S.count_note != "", rx.text(S.count_note, size="2", color=T.TEXT_STRONG)),
        _grid(S.options, vm.TITLE),
        rx.cond(
            S.has_liked,
            rx.vstack(
                rx.heading(vm.LIKED_TITLE, size="3", as_="h2"),
                _grid(S.liked, vm.LIKED_TITLE),
                spacing="3",
                width="100%",
            ),
        ),
        _footer(),
        spacing="5",
        width="100%",
        align_items="start",
    )


# --- one option, up close --------------------------------------------------------------------


def _sample(src: rx.Var[str], caption: str, ratio: str) -> rx.Component:
    """Left out, without a gap, when that drawing is not there."""
    return rx.cond(
        src != "",
        rx.vstack(
            rx.text(caption, size="2", weight="medium", color=T.TEXT_STRONG),
            _picture(src, ratio, S.opened.picture_label),
            spacing="2",
            width="100%",
        ),
    )


def _option_drawer() -> rx.Component:
    def step(label: str, by: int, off: rx.Var[bool]) -> rx.Component:
        icon = rx.icon("chevron-left" if by < 0 else "chevron-right", size=T.ICON_SM)
        return rx.button(
            *((icon, label) if by < 0 else (label, icon)),
            on_click=S.move(by),
            disabled=off | S.busy,
            type="button",
            variant="soft",
            flex="1",
            **_BIG,
            **T.tone_scheme("neutral"),
        )

    return drawer(
        rx.vstack(
            rx.hstack(step(vm.PREVIOUS, -1, S.is_first), step(vm.NEXT, 1, S.is_last), width="100%"),
            _sample(S.opened.hero, vm.HERO_CAPTION, _POST),
            _sample(S.opened.alt, vm.ALT_CAPTION, _POST),
            _sample(S.opened.story, vm.STORY_CAPTION, _STORY),
            spacing="4",
            width="100%",
        ),
        open=S.option_open,
        on_open_change=S.set_option_open,
        title=S.opened.name,
        description=S.opened.position,
        close_disabled=S.busy,
        on_close_auto_focus=rx.call_script(FOCUS_SCRIPT).prevent_default,
        footer=rx.vstack(
            rx.cond(S.option_error != "", callout(S.option_error, "error")),
            rx.cond(
                S.opened.in_use,
                tone_badge(vm.IN_USE, "ok", icon="check"),
                rx.text(vm.CHOOSE_NOTE, size="2", color=T.TEXT_STRONG),
            ),
            rx.flex(
                rx.button(
                    _heart(S.opened),
                    vm.LIKE,
                    type="button",
                    variant="soft",
                    aria_label=S.opened.like_label,
                    aria_pressed=rx.cond(S.opened.favorite, "true", "false"),
                    on_click=S.toggle_favorite(S.opened.id),
                    flex="1 1 auto",
                    **_BIG,
                ),
                rx.cond(
                    S.opened.in_use,
                    rx.fragment(),
                    _button(vm.CHOOSE, S.choose, loading=S.busy, id=CHOOSE_ID, flex="1 1 auto"),
                ),
                spacing="3",
                wrap="wrap",
                width="100%",
            ),
            spacing="3",
            width="100%",
        ),
    )


# --- dialogs ---------------------------------------------------------------------------------


def _dialog(
    title: str,
    body: rx.Var | rx.Component,
    confirm: str,
    on_confirm: Any,
    *,
    open: rx.Var[bool],
    on_open_change: Callable[..., Any],
) -> rx.Component:
    return rx.alert_dialog.root(
        rx.alert_dialog.content(
            rx.alert_dialog.title(title),
            rx.alert_dialog.description(body, size="2"),
            rx.flex(
                rx.alert_dialog.cancel(
                    rx.button(
                        vm.CANCEL, variant="soft", color_scheme="gray", disabled=S.busy, **_BIG
                    ),
                ),
                # not `alert_dialog.action`: it would close before it is saved
                _button(confirm, on_confirm, loading=S.busy),
                justify="end",
                gap="0.75rem",
                margin_top="1.25rem",
                wrap="wrap",
            ),
            max_width="28rem",
            on_close_auto_focus=rx.call_script(FOCUS_SCRIPT).prevent_default,
        ),
        open=open,
        on_open_change=on_open_change,
    )


def _change_dialog() -> rx.Component:
    return _dialog(
        vm.CHANGE_TITLE,
        vm.CHANGE_START + S.opened.name + vm.CHANGE_END,
        vm.CHANGE,
        S.save_choice,
        open=S.change_open,
        on_open_change=S.set_change_open,
    )


def _ask_dialog() -> rx.Component:
    return _dialog(
        vm.ASK_TITLE,
        rx.cond(S.nothing_marked, f"{vm.ASK_NO_FAVORITE} {vm.ASK_BODY}", vm.ASK_BODY),
        vm.ASK,
        S.ask_round(S.seen),
        open=S.ask_open,
        on_open_change=S.set_ask_open,
    )


# --- the other states ------------------------------------------------------------------------


def _waiting() -> rx.Component:
    return rx.vstack(
        progress_panel(vm.WAIT_TITLE, vm.WAIT_DETAIL, creep_seconds=120),
        rx.cond(S.wait != "", callout(vm.WAIT_SLOW_TEXT, "info", icon="clock")),
        rx.flex(
            rx.cond(S.wait == vm.WAIT_STOPPED, _button(vm.REFRESH, S.load)),
            _link(vm.ELSEWHERE, vm.HOME_ROUTE, soft=True),
            spacing="3",
            wrap="wrap",
            justify="center",
        ),
        spacing="4",
        width="100%",
        align="center",
    )


def _own() -> rx.Component:
    return empty_state(
        "circle-check", vm.OWN_TITLE, vm.OWN_TEXT, _link(vm.GO_TO_BRAND, vm.BRAND_ROUTE)
    )


def _done() -> rx.Component:
    """It takes the page's place: choosing is over."""
    return rx.vstack(
        rx.hstack(
            rx.cond(
                S.chosen.hero != "",
                rx.box(
                    _picture(S.chosen.hero, _POST, S.chosen.picture_label),
                    width=rx.breakpoints(initial="8rem", sm="12rem"),
                    flex_shrink="0",
                ),
            ),
            rx.text(
                S.chosen.name,
                size="4",
                weight="bold",
                color=T.TEXT_STRONG,
                overflow_wrap="anywhere",
                min_width="0",
            ),
            spacing="4",
            align="center",
            width="100%",
        ),
        rx.text(vm.DONE_TEXT, size="3", color=T.TEXT_STRONG),
        rx.flex(
            _button(S.next_label, S.go_on(False)),
            _button(vm.GO_TO_BRAND, S.go_on(True), soft=True),
            spacing="3",
            direction={"initial": "column", "sm": "row"},
            align="stretch",
            width=rx.breakpoints(initial="100%", sm="auto"),
        ),
        spacing="5",
        width="100%",
        align_items="start",
    )


def _ask_button(label: str, *, soft: bool = False) -> rx.Component:
    return _button(label, S.ask_round(S.seen), soft=soft, loading=S.busy)


def _content() -> rx.Component:
    return rx.match(
        S.kind,
        (vm.OPTIONS, _options()),
        (vm.PREPARING, _waiting()),
        (vm.OWN, _own()),
        (
            vm.NO_LOGO,
            empty_state(
                "image-up", vm.LOGO_TITLE, vm.LOGO_TEXT, _link(vm.UPLOAD_LOGO, S.logo_href)
            ),
        ),
        (
            vm.NO_PHOTO,
            empty_state(
                "camera",
                vm.PHOTO_TITLE,
                vm.PHOTO_TEXT,
                _link(vm.GO_TO_GALLERY, vm.GALLERY_ROUTE),
            ),
        ),
        (
            vm.START,
            empty_state("sparkles", vm.START_TITLE, vm.START_TEXT, _ask_button(vm.PREPARE)),
        ),
        (
            vm.FAILED,
            empty_state("triangle-alert", vm.FAILED_TITLE, vm.FAILED_TEXT, _ask_button(vm.RETRY)),
        ),
        (
            vm.FAILED_LOGO,
            empty_state(
                "triangle-alert",
                vm.FAILED_TITLE,
                vm.FAILED_LOGO_TEXT,
                _actions(_link(vm.UPLOAD_LOGO, S.logo_href), _ask_button(vm.RETRY, soft=True)),
            ),
        ),
        (
            vm.FAILED_PHOTO,
            empty_state(
                "triangle-alert",
                vm.FAILED_TITLE,
                S.photo_note,
                _actions(
                    _link(vm.GO_TO_GALLERY, vm.GALLERY_ROUTE), _ask_button(vm.RETRY, soft=True)
                ),
            ),
        ),
        (
            vm.PAUSED,
            empty_state("life-buoy", vm.FAILED_TITLE, vm.NONE_HELP_TEXT, _help(vm.HELP_NONE_READY)),
        ),
        rx.fragment(),
    )


def style_choice_index() -> rx.Component:
    return app_shell(
        page_header(
            rx.cond(S.done, vm.DONE_TITLE, vm.TITLE),
            kicker=button_link(
                rx.icon("chevron-left", size=T.ICON_SM),
                S.back_label,
                href=S.back_href,
                variant="ghost",
                size="3",
                min_height=T.TAP,
                **T.tone_scheme("neutral"),
            ),
        ),
        page_body(
            route_history(S.follow_history, on_leave=S.leave),
            rx.el.span(id=FOCUS_NODE_ID, custom_attrs={"data-target": S.focus_id}, hidden=True),
            # always there: a live region only reads what changes inside it
            rx.box(S.announced, role="status", aria_live="polite", style=_SR_ONLY),
            rx.cond(
                S.polling,
                rx.moment(interval=vm.POLL_MS, on_change=lambda date: S.tick(date), display="none"),
            ),
            _option_drawer(),
            _change_dialog(),
            _ask_dialog(),
            rx.cond(S.notice != "", callout(S.notice, "error")),
            rx.cond(
                S.loading,
                skeleton_grid(4, lines=2, columns="2"),
                rx.cond(
                    S.load_error != "",
                    retry_callout(S.load_error, S.load),
                    rx.cond(S.done, _done(), _content()),
                ),
            ),
        ),
    )
