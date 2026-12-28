"""«¿Cómo se vería tu marca?» (`/brand/kit/estilo`, m-25042557): compare the proposed styles
and choose one."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import reflex as rx

from . import brand_style_choice_vm as vm
from .brand_style_choice_state import CHOOSE_ID, FOCUS_NODE_ID, FOCUS_SCRIPT, MORE_ID, OPTION_ID
from .brand_style_choice_state import StyleChoiceState as S
from .brand_style_photo_state import UPLOAD_ID
from .catalog_choose_page import choice_grid, product_choice_group
from .catalog_choose_vm import GROUP_BUSINESS, GROUP_PRODUCTS
from .clip_wait_ui import _SR_ONLY
from .photo_upload_vm import CUT_CONNECTION_HINT, PHOTO_ACCEPT
from .r2_media import BACKEND_BASE
from .ui import (
    app_shell,
    back_link,
    button_link,
    callout,
    card_grid,
    drawer,
    dropzone,
    empty_state,
    fold,
    form_field,
    loading_spinner,
    media_thumb,
    page_body,
    page_header,
    progress_panel,
    retry_callout,
    skeleton_grid,
    step_foot,
    step_frame,
    step_head,
    tone_badge,
)
from .ui import tokens as T
from .ui.route_history import route_history
from .upload_images import PHOTO_MAX_BYTES

_POST = "4 / 5"
_STORY = "9 / 16"
_BIG: dict[str, Any] = {"size": "3", "min_height": T.TAP}
# the two photos side by side: any wider, each box shows empty bands beside its photo
_PAIR_MAX = "32rem"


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


def _grid(rows: rx.Var, label: str | rx.Var[str]) -> rx.Component:
    # a real list; `card_grid` lays the options out, two columns on a phone, folded too
    return rx.el.ul(
        card_grid(rx.foreach(rows, _option), min_col="min(9rem, 45%)", display="grid"),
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
            (vm.FAILED_PHOTO, _button(vm.CHOOSE_PHOTO, S.ask_photo, soft=True)),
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
                rx.heading(
                    rx.cond(S.only_one, vm.MORE_TITLE_ONE, vm.MORE_TITLE), size="3", as_="h2"
                ),
                _button(vm.MORE_LABEL, S.open_ask, soft=True, id=MORE_ID),
                rx.text(S.left_note, size="2", color=T.TEXT_STRONG),
                spacing="2",
                align_items="start",
            ),
        ),
        (
            vm.NONE_LEFT,
            rx.vstack(
                rx.text(
                    rx.cond(S.has_earlier, vm.NONE_LEFT_EARLIER, vm.NONE_LEFT_TEXT),
                    size="2",
                    color=T.TEXT_STRONG,
                ),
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


def _logo_changed(text: str = vm.LOGO_CHANGED) -> rx.Component:
    return rx.cond(S.logo_changed, callout(text, "info"))


def _subtitle() -> rx.Var[str]:
    return rx.cond(
        S.logo_changed,
        rx.cond(S.only_one, vm.SUBTITLE_OPEN_ONE, vm.SUBTITLE_OPEN),
        rx.cond(S.only_one, vm.SUBTITLE_ONE, vm.SUBTITLE),
    )


def _options() -> rx.Component:
    return rx.vstack(
        rx.text(_subtitle(), size="2", color=T.TEXT_STRONG),
        rx.cond(S.preparing, _wait_line()),
        rx.cond(S.extra != "", _extra_failed()),
        rx.cond(S.count_note != "", rx.text(S.count_note, size="2", color=T.TEXT_STRONG)),
        _logo_changed(),
        rx.cond(S.in_use_elsewhere, callout(vm.IN_USE_ELSEWHERE, "info")),
        rx.vstack(
            rx.cond(S.has_more, rx.heading(vm.NEWEST_TITLE, size="3", as_="h2")),
            _grid(S.options, rx.cond(S.has_more, vm.NEWEST_TITLE, vm.TITLE)),
            spacing="3",
            width="100%",
        ),
        rx.cond(
            S.has_liked,
            rx.vstack(
                rx.heading(vm.LIKED_TITLE, size="3", as_="h2"),
                _grid(S.liked, vm.LIKED_TITLE),
                spacing="3",
                width="100%",
            ),
        ),
        rx.cond(S.has_earlier, fold(S.earlier_title, _grid(S.earlier, vm.EARLIER_TITLE))),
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
        rx.cond(S.change_note != "", S.change_note + " ", "")
        + vm.CHANGE_START
        + S.opened.name
        + vm.CHANGE_END,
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
        rx.cond(
            S.own,
            progress_panel(vm.WAIT_TITLE, vm.OWN_WAIT_DETAIL, creep_seconds=120),
            progress_panel(vm.WAIT_TITLE, vm.WAIT_DETAIL, creep_seconds=120),
        ),
        rx.cond(S.wait != "", callout(vm.WAIT_SLOW_TEXT, "info", icon="clock")),
        _logo_changed(vm.LOGO_CHANGED_PREPARING),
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
    """A brand whose style was loaded: options are prepared only if its owner wants them."""
    return empty_state(
        "circle-check",
        vm.OWN_TITLE,
        rx.text.span(vm.OWN_TEXT, color=T.TEXT_STRONG),
        rx.vstack(
            _button(vm.MORE_LABEL, S.want_options),
            rx.text(vm.OWN_NOTE, size="2", color=T.TEXT_STRONG, text_align="center"),
            spacing="3",
            align="center",
        ),
        card=True,
    )


def _still(text: str) -> rx.Var[str]:
    """What failed changed nothing: a brand with a loaded style goes on with it."""
    return rx.cond(S.own, f"{text} {vm.OWN_KEPT}", text)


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
    return rx.cond(S.inviting, _own(), _by_kind())


def _by_kind() -> rx.Component:
    return rx.match(
        S.kind,
        (vm.OPTIONS, _options()),
        (vm.PREPARING, _waiting()),
        (
            vm.FAILED,
            empty_state(
                "triangle-alert",
                vm.FAILED_TITLE,
                _still(vm.FAILED_TEXT),
                _ask_button(vm.RETRY),
                card=True,
            ),
        ),
        (
            vm.FAILED_LOGO,
            empty_state(
                "triangle-alert",
                vm.FAILED_TITLE,
                _still(vm.FAILED_LOGO_TEXT),
                _actions(_link(vm.UPLOAD_LOGO, S.logo_href), _ask_button(vm.RETRY, soft=True)),
                card=True,
            ),
        ),
        (
            vm.PAUSED,
            empty_state(
                "life-buoy",
                vm.FAILED_TITLE,
                _still(vm.NONE_HELP_TEXT),
                _help(vm.HELP_NONE_READY),
                card=True,
            ),
        ),
        rx.fragment(),
    )


# --- asking for what is missing (`StylePhotoSteps`) ------------------------------------------

_PRODUCT_ID, _NAME_ID, _PRICE_ID = "estilo-producto", "estilo-nombre", "estilo-precio"
_GALLERY_ID = "estilo-galeria"


def _line(text: str | rx.Var, **props: Any) -> rx.Component:
    return rx.text(text, size="3", color=T.TEXT_STRONG, **props)


def _list(title: str, items: tuple[str, ...]) -> tuple[rx.Component, rx.Component]:
    """What the owner looks for in the photo, before or after picking it."""
    return rx.text(title, size="3", weight="medium", color=T.TEXT_STRONG), rx.el.ul(
        *(
            rx.el.li(
                rx.text("•", as_="span", aria_hidden="true"),
                rx.text(one, as_="span", size="3"),
                display="flex",
                align_items="center",
                gap="0.5rem",
                color=T.TEXT_STRONG,
            )
            for one in items
        ),
        list_style="none",
        padding="0",
        margin="0",
        display="grid",
        gap="0.375rem",
    )


def _room(most: str, least: str, rest: str) -> rx.Var[str]:
    """How high the photo is: what the window leaves once everything the owner reads before
    saying yes (`rest`, plus the notice when there is one) is above the foot."""

    def height(taken: str) -> str:
        left = f"calc(100dvh - {taken} - env(safe-area-inset-bottom, 0px))"
        return f"max({least}, min({most}, {left}))"

    return rx.cond(S.photo_error != "", height(f"{rest} - 5.25rem"), height(rest))


def _whole(
    src: rx.Var, key: rx.Var[str], alt: str | rx.Var[str], *, height: rx.Var[str] | None = None
) -> rx.Component:
    """A photo, never cropped: what is outside the frame is what the owner has to see."""
    if height is None:
        height = _room("24rem", "8.75rem", "33.5rem")
    picture = media_thumb(
        src,
        has=key != "",
        width="100%",
        height="100%",
        fit="contain",
        alt=alt,
        on_load=S.photo_loaded(key),
        on_error=S.photo_failed(key),
    )
    return rx.box(picture, width="100%", height=height)


def _catalog_picture() -> rx.Component:
    """The photo as a round would use it: with an approved cutout, a round draws with that one
    and with the whole photo, so both are looked at."""
    photo = S.photo
    side = _room("min(30vh, 16rem)", "7rem", "35.25rem")  # two in a row: narrower, so lower

    def labelled(label: str, picture: rx.Component) -> rx.Component:
        return rx.vstack(
            rx.text(label, size="2", weight="medium", color=T.TEXT_STRONG),
            picture,
            spacing="2",
            width="100%",
            min_width="0",
        )

    return rx.cond(
        photo.cut_url != "",
        rx.grid(
            labelled(
                vm.CUT_LABEL,
                _whole(
                    BACKEND_BASE + photo.cut_url,
                    photo.cut_url,
                    f"{vm.CUT_LABEL}: {photo.name}",
                    height=side,
                ),
            ),
            labelled(
                vm.WHOLE_LABEL,
                _whole(BACKEND_BASE + photo.url, photo.url, photo.name, height=side),
            ),
            columns="2",
            gap="0.75rem",
            width="100%",
            max_width=_PAIR_MAX,
        ),
        _whole(BACKEND_BASE + photo.url, photo.url, photo.name),
    )


def _step_note(text: rx.Var[str], tone: str = "warn", **props: Any) -> rx.Component:
    return rx.box(rx.cond(text != "", callout(text, tone)), role="alert", width="100%", **props)


def _gallery_drawer() -> rx.Component:
    """The photos the business already has: a tap chooses one, which is then looked at up close
    like an uploaded one."""

    def group(title: str, *children: rx.Component) -> rx.Component:
        heading = rx.heading(title, size="3", as_="h3")
        return rx.vstack(heading, *children, spacing="3", width="100%")

    return drawer(
        rx.vstack(
            rx.box(
                rx.cond(S.gallery_error != "", callout(S.gallery_error, "warn", live=False)),
                role="alert",
                width="100%",
            ),
            rx.cond(
                S.gallery_busy,
                rx.center(loading_spinner("md"), width="100%", padding_y="2rem"),
                rx.fragment(
                    rx.cond(
                        S.gallery_products.length() > 0,
                        group(
                            GROUP_PRODUCTS,
                            rx.foreach(
                                S.gallery_products,
                                lambda one: product_choice_group(one, S.pick_from_gallery),
                            ),
                        ),
                    ),
                    rx.cond(
                        S.gallery_business.length() > 0,
                        group(GROUP_BUSINESS, choice_grid(S.gallery_business, S.pick_from_gallery)),
                    ),
                    rx.cond(
                        (S.gallery_products.length() + S.gallery_business.length() == 0)
                        & (S.gallery_error == ""),
                        _line(vm.GALLERY_EMPTY),
                    ),
                ),
            ),
            spacing="4",
            width="100%",
        ),
        open=S.gallery_open,
        on_open_change=S.set_gallery_open,
        title=vm.GALLERY_TITLE,
        description=vm.GALLERY_HELP,
        close_disabled=S.busy,
        # after a photo is chosen the button is gone, and the step takes the focus
        on_close_auto_focus=rx.call_script(
            f"document.getElementById('{_GALLERY_ID}')?.focus()"
        ).prevent_default,
    )


#: With a notice, on a very low phone: below what has to be checked in the photo.
_GIVES_WAY = rx.cond(S.photo_error != "", "q-low-screen-last", "")


def _check_body(
    picture: rx.Component, under: rx.Component, again: str, *, said: str | rx.Var[str]
) -> rx.Component:
    opened = S.photo_error != vm.PHOTO_UNREADABLE
    return rx.vstack(
        _line(said, class_name=_GIVES_WAY),
        # the notice's box is always there (it is read when it changes), without a gap of its own
        _step_note(S.photo_error, margin_top=rx.cond(S.photo_error != "", "0", "-0.75rem")),
        # without a picture to look at, «usar otra» is what the owner has to find
        rx.cond(opened, rx.box(picture, width="100%")),
        under,
        rx.cond(
            opened,
            rx.vstack(*_list(vm.CHECKS_TITLE, vm.CHECKS), spacing="3", align_items="start"),
        ),
        rx.button(
            again,
            on_click=S.other_photo,
            disabled=S.busy,
            type="button",
            variant="soft",
            class_name="q-step-wide",  # on a phone it is in the foot, always in view
            **_BIG,
        ),
        spacing="3",
        width="100%",
        align_items="start",
    )


def _pick_body() -> rx.Component:
    return rx.vstack(
        rx.cond(
            S.own,
            rx.match(
                S.kind,
                (vm.NO_PHOTO, _line(vm.PHOTO_MISSING)),
                (vm.FAILED_PHOTO, _line(vm.OWN_KEPT)),
                rx.fragment(),
            ),
        ),
        _line(vm.PICK_TEXT),
        _step_note(rx.cond(S.photo_error != "", S.photo_error, S.photo_note)),
        dropzone(
            rx.cond(
                S.uploading,
                rx.box(loading_spinner("md"), aria_hidden="true"),
                rx.icon("camera", size=T.ICON_LG, aria_hidden="true"),
            ),
            rx.text(vm.PICK_ZONE, size="3", weight="medium", text_align="center"),
            # always there: a live region only reads what changes inside it
            rx.box(
                rx.cond(
                    S.uploading,
                    rx.vstack(
                        rx.text(S.upload_text, size="2", text_align="center"),
                        rx.text(CUT_CONNECTION_HINT, size="2", text_align="center"),
                        align="center",
                        spacing="1",
                    ),
                ),
                role="status",
                aria_live="polite",
            ),
            upload_id=UPLOAD_ID,
            accept=PHOTO_ACCEPT,
            max_files=1,
            max_size=PHOTO_MAX_BYTES,
            on_drop=[
                S.begin_upload,
                S.take_photo(
                    rx.upload_files(upload_id=UPLOAD_ID, on_upload_progress=S.upload_progress)
                ),
            ],
            on_drop_rejected=S.photo_refused,
            flex_direction="column",
            gap="0.75rem",
            width="100%",
            color=T.TEXT_STRONG,
        ),
        rx.cond(
            S.has_gallery,
            _button(
                vm.PICK_KEPT,
                S.open_gallery,
                soft=True,
                disabled=S.uploading,
                id=_GALLERY_ID,
                width=rx.breakpoints(initial="100%", sm="auto"),
            ),
        ),
        _gallery_drawer(),
        *_list(vm.PICK_TIPS_TITLE, vm.PICK_TIPS),
        spacing="4",
        width="100%",
        align_items="start",
    )


def _product_body() -> rx.Component:
    def text_input(*slots: rx.Component, **props: Any) -> rx.Component:
        return rx.input(*slots, size="3", min_height=T.TAP, width="100%", disabled=S.busy, **props)

    price = text_input(
        rx.input.slot(rx.text(S.currency, size="2"), side="right"),  # what the number is in
        value=S.new_price,
        on_change=S.set_new_price,
        input_mode="decimal",
        id=_PRICE_ID,
    )
    return rx.vstack(
        _step_note(S.form_error),
        rx.cond(
            S.products.length() > 0,
            rx.select.root(
                rx.select.trigger(
                    placeholder=vm.PRODUCT_CHOICE,
                    aria_label=vm.PRODUCT_CHOICE,
                    id=_PRODUCT_ID,
                    min_height=T.TAP,
                    width="100%",
                ),
                rx.select.content(
                    rx.select.item(vm.NEW_PRODUCT, value=vm.NEW),
                    rx.foreach(S.products, lambda one: rx.select.item(one.name, value=one.id)),
                ),
                value=S.product_choice,
                on_change=S.set_product_choice,
                disabled=S.busy,
                size="3",
            ),
        ),
        rx.cond(
            S.is_new_product,
            rx.vstack(
                form_field(
                    vm.NAME_LABEL,
                    text_input(
                        value=S.new_name,
                        on_change=S.set_new_name,
                        placeholder=vm.NAME_EXAMPLE,
                        id=_NAME_ID,
                    ),
                    error=S.name_error,
                    html_for=_NAME_ID,
                ),
                form_field(
                    vm.PRICE_LABEL,
                    price,
                    vm.PRICE_HINT,
                    error=S.price_error,
                    html_for=_PRICE_ID,
                ),
                spacing="4",
                width="100%",
            ),
        ),
        rx.text(
            rx.cond(
                S.is_new_product & S.whatsapp,
                f"{vm.GALLERY_NOTE} {vm.WHATSAPP_NOTE}",
                vm.GALLERY_NOTE,
            ),
            size="2",
            color=T.TEXT_STRONG,
        ),
        spacing="4",
        width="100%",
        align_items="start",
    )


def _photo_reason() -> rx.Var[str]:
    """Why the foot waits for `photo_ready` ("" once it loaded, or while busy). A photo
    that could not be opened never loads: the way on is another one."""
    return rx.cond(
        ~S.photo_ready & ~S.busy,
        rx.cond(
            S.photo_error == vm.PHOTO_UNREADABLE,
            "Elige otra foto para seguir.",
            "Espera a que cargue la foto.",
        ),
        "",
    )


def _steps() -> rx.Component:
    """One question at a time, in the app's step frame."""
    later = rx.redirect(vm.HOME_ROUTE)

    def foot(label: str | None, on_primary: Any = None, **props: Any) -> rx.Component:
        return step_foot(
            label,
            step=S.step_no,
            on_primary=on_primary,
            on_later=later,
            class_name="q-step-foot--even",
            **props,
        )

    return step_frame(
        _step_note(S.notice, "error"),
        rx.match(
            S.photo_step,
            (vm.STEP_LOGO, _line(rx.cond(S.own, vm.OWN_LOGO_TEXT, vm.LOGO_TEXT))),
            (
                vm.STEP_CHECK,
                _check_body(
                    _catalog_picture(),
                    _line(
                        S.photo.name,
                        weight="medium",
                        overflow_wrap="anywhere",
                        class_name=_GIVES_WAY,
                    ),
                    vm.OTHER_PHOTO,
                    said=rx.cond(S.photo.cut_url != "", vm.CHECK_TEXT_BOTH, vm.CHECK_TEXT),
                ),
            ),
            (vm.STEP_PICK, _pick_body()),
            (
                vm.STEP_PICKED,
                _check_body(
                    _whole(rx.get_upload_url(S.draft), S.draft, vm.PICKED_ALT),
                    rx.fragment(),
                    vm.PICK_AGAIN,
                    said=vm.CHECK_TEXT,
                ),
            ),
            (vm.STEP_PRODUCT, _product_body()),
            rx.fragment(),
        ),
        head=step_head(
            rx.match(
                S.photo_step,
                (vm.STEP_LOGO, vm.LOGO_TITLE),
                (vm.STEP_PICK, vm.PICK_TITLE),
                (vm.STEP_PRODUCT, vm.PRODUCT_TITLE),
                vm.CHECK_TITLE,
            ),
            step=S.step_no,
            total=S.step_total,
            back_label=S.back_label,
            back_href=S.back_href,
            show_progress=S.step_total > 1,
        ),
        foot=rx.match(
            S.photo_step,
            (vm.STEP_LOGO, foot(vm.UPLOAD_LOGO, rx.redirect(S.logo_href))),
            (
                vm.STEP_CHECK,
                foot(
                    vm.YES_PREPARE,
                    S.confirm_photo(S.photo.media_id, S.photo.cut_id, S.seen),
                    primary_disabled=~S.photo_ready,
                    primary_loading=S.busy,
                    reason=_photo_reason(),
                    phone_later=(vm.OTHER_PHOTO, S.other_photo),
                ),
            ),
            (
                vm.STEP_PICKED,
                foot(
                    vm.USE_PHOTO,
                    S.use_photo,
                    primary_disabled=~S.photo_ready,
                    reason=_photo_reason(),
                    phone_later=(vm.PICK_AGAIN, S.other_photo),
                ),
            ),
            (
                vm.STEP_PRODUCT,
                foot(
                    vm.PREPARE,
                    S.prepare_with_product(S.seen),
                    on_back=S.back_to_photo,
                    primary_loading=S.busy,
                ),
            ),
            foot(None),
        ),
        step=S.photo_step,
        width="read",
    )


def style_choice_index() -> rx.Component:
    return app_shell(
        route_history(S.follow_history, on_leave=S.leave),
        rx.cond(S.photo_step != "", _steps(), _page()),
    )


def _page() -> rx.Component:
    return rx.fragment(
        page_header(
            rx.cond(S.done, vm.DONE_TITLE, vm.TITLE),
            kicker=back_link(S.back_label, href=S.back_href),
        ),
        page_body(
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
                # a brand with a loaded style, from Tu marca: what is missing is still being read
                S.loading | (S.inviting & ~S.needs_known & (S.load_error == "")),
                skeleton_grid(4, lines=2, columns="2"),
                rx.cond(
                    S.load_error != "",
                    retry_callout(S.load_error, S.load),
                    rx.cond(S.done, _done(), _content()),
                ),
            ),
        ),
    )
