"""The cutout approval drawer and its entry points (m-25042551 (b)): the original beside
the cutout, a close-up of each, and what Galería's tiles, cards, «Listo» step and /create
say about it. Built from the design system's pieces; nothing here decides a rule.
"""

from __future__ import annotations

import reflex as rx

from . import catalog_cutout_vm as vm
from .catalog_cutout_state import CatalogCutoutState as S
from .catalog_state import CatalogState
from .r2_media import BACKEND_BASE
from .ui import (
    button_link,
    callout,
    drawer,
    media_thumb,
    skeleton_rows,
    suggestion_card,
    tone_badge,
)
from .ui import tokens as T

#: Behind a cutout: a mid grey, where neither a dark nor a light product vanishes.
_CUTOUT_BG = "var(--gray-8)"
_BIG = {"size": "3", "min_height": T.TAP, "width": "100%"}


def _image_button(label: str, caption: str, picture: rx.Component, tab: str) -> rx.Component:
    return rx.vstack(
        rx.text(caption, size="2", weight="medium"),
        rx.el.button(
            picture,
            type="button",
            aria_label=label,
            on_click=S.show_close(tab),
            display="block",
            width="100%",
            aspect_ratio="4 / 5",
            padding="0",
            border="none",
            background="transparent",
            cursor="pointer",
        ),
        spacing="1",
        width="100%",
        min_width="0",
    )


def _pair() -> rx.Component:
    """Two equal columns. The images are remounted per cutout, so each one says it loaded."""
    frame = {"size": None, "width": "100%", "height": "100%", "fit": "contain"}
    return rx.box(
        rx.box(
            _image_button(
                vm.CLOSER_ORIGINAL,
                vm.ORIGINAL_LABEL,
                media_thumb(
                    rx.get_upload_url(S.shown.original_key),
                    has=S.shown.original_key != "",
                    alt=S.original_alt,
                    on_load=S.original_loaded(S.shot),
                    on_error=S.image_failed(S.shot),
                    key="original-" + S.shot,
                    **frame,
                ),
                vm.TAB_ORIGINAL,
            ),
            _image_button(
                vm.CLOSER_CUTOUT,
                vm.CUTOUT_LABEL,
                media_thumb(
                    BACKEND_BASE + S.shown.cutout_src,
                    has=S.shown.cutout_src != "",
                    alt=S.cutout_alt,
                    on_load=S.cutout_loaded(S.shot),
                    on_error=S.image_failed(S.shot),
                    key="cutout-" + S.shot,
                    background=_CUTOUT_BG,
                    **frame,
                ),
                vm.TAB_CUTOUT,
            ),
            display="grid",
            grid_template_columns="repeat(2, minmax(0, 1fr))",
            gap="0.75rem",
            width="100%",
        ),
        rx.cond(
            ~S.image_broken,
            rx.button(
                rx.icon("zoom-in", size=T.ICON_SM),
                vm.CLOSER,
                variant="soft",
                color_scheme="gray",
                type="button",
                on_click=S.show_close(vm.TAB_ORIGINAL),
                margin_top="0.75rem",
                **_BIG,
            ),
        ),
        display=rx.cond(S.close_up, "none", "block"),
        width="100%",
    )


def _zoom_box(
    src: rx.Var[str] | str,
    alt: rx.Var[str],
    tab: str,
    zoomed: rx.Var[bool],
    **style: str,
) -> rx.Component:
    """One full-width square that scrolls inside itself at 200 %. Both stay mounted, so
    each keeps its own zoom and position."""
    side = rx.cond(zoomed, "200%", "100%")
    return rx.box(
        rx.image(
            src=src,
            alt=alt,
            width=side,
            height=side,
            max_width="none",
            object_fit="contain",
        ),
        tab_index=0,
        role="region",
        aria_label=vm.ZOOM_REGION,
        class_name="q-thumb",
        display=rx.cond(S.tab == tab, "block", "none"),
        width="100%",
        aspect_ratio="1 / 1",
        overflow="auto",
        **style,
    )


def _close_view() -> rx.Component:
    return rx.vstack(
        rx.segmented_control.root(
            rx.segmented_control.item(vm.ORIGINAL_LABEL, value=vm.TAB_ORIGINAL),
            rx.segmented_control.item(vm.CUTOUT_LABEL, value=vm.TAB_CUTOUT),
            value=S.tab,
            on_change=S.set_tab,
            size="3",
            aria_label=vm.TAB_NAME,
            width="100%",
            min_height=T.TAP,
        ),
        _zoom_box(
            rx.get_upload_url(S.shown.original_key),
            S.original_alt,
            vm.TAB_ORIGINAL,
            S.zoom_original,
        ),
        _zoom_box(
            BACKEND_BASE + S.shown.cutout_src,
            S.cutout_alt,
            vm.TAB_CUTOUT,
            S.zoom_cutout,
            background=_CUTOUT_BG,
        ),
        rx.button(
            rx.cond(
                rx.cond(S.tab == vm.TAB_CUTOUT, S.zoom_cutout, S.zoom_original),
                vm.ZOOM_OUT,
                vm.ZOOM_IN,
            ),
            variant="soft",
            color_scheme="gray",
            type="button",
            on_click=S.toggle_zoom,
            **_BIG,
        ),
        rx.button(
            vm.PAIR,
            variant="ghost",
            color_scheme="gray",
            type="button",
            on_click=S.show_pair,
            size="3",
            min_height=T.TAP,
        ),
        display=rx.cond(S.close_up, "flex", "none"),
        spacing="3",
        width="100%",
        align_items="center",
    )


def _badge() -> rx.Component:
    return rx.match(
        S.badge_tone,
        ("ok", tone_badge(S.badge_label, "ok")),
        ("warn", tone_badge(S.badge_label, "warn")),
        tone_badge(S.badge_label, "neutral"),
    )


def _body() -> rx.Component:
    return rx.vstack(
        rx.cond(S.badge_label != "", _badge()),
        # one live region: «working» turning into «ready» is announced
        rx.box(rx.text(S.body, size="2"), aria_live="polite", width="100%"),
        rx.cond(S.kind == "loading", skeleton_rows(1, height="12rem")),
        rx.cond(S.image_broken, callout(vm.IMAGE_FAILED, "warn")),
        rx.cond(S.error != "", callout(S.error, "error")),
        rx.cond(S.kind == "pair", rx.box(_pair(), _close_view(), width="100%")),
        spacing="3",
        width="100%",
        align_items="start",
    )


def _soft(label: str | rx.Var[str], **props: object) -> rx.Component:
    return rx.button(label, variant="soft", color_scheme="gray", type="button", **_BIG, **props)


def _footer() -> rx.Component:
    """One full-width column on a phone, the solid button last."""
    locked = ~S.images_loaded | S.saving
    # with an image that did not load, only answers that approve and pay nothing are left
    unlocked_if_broken = locked & ~(S.image_broken & ~S.saving)
    return rx.box(
        rx.match(
            S.kind,
            (
                "pair",
                rx.fragment(
                    _soft(
                        S.soft_label,
                        on_click=S.soft_action(S.shown.cutout_id),
                        disabled=unlocked_if_broken,
                    ),
                    rx.button(
                        S.solid_label,
                        type="button",
                        on_click=S.solid_action(S.shown.cutout_id),
                        disabled=unlocked_if_broken,
                        loading=S.saving,
                        **_BIG,
                    ),
                ),
            ),
            (
                "nothing",
                rx.button(
                    vm.UNDERSTOOD, type="button", on_click=S.move_on(S.shown.media_id), **_BIG
                ),
            ),
            (
                "gone",
                rx.button(vm.NEXT, type="button", on_click=S.move_on(S.shown.media_id), **_BIG),
            ),
            (
                "end",
                rx.fragment(
                    _soft(S.back_label, on_click=S.request_close),
                    button_link(
                        vm.CREATE,
                        **_BIG,
                        href=S.create_href,
                    ),
                ),
            ),
            rx.fragment(),
        ),
        display="grid",
        grid_template_columns=rx.breakpoints(initial="minmax(0, 1fr)", sm="repeat(2, 1fr)"),
        gap="0.75rem",
        width="100%",
    )


def cutout_drawer() -> rx.Component:
    return drawer(
        rx.cond(S.open, _body()),
        open=S.open,
        on_open_change=S.set_open,
        title=vm.TITLE,
        step=rx.text(S.subtitle, size="2", weight="medium", id="q-step-count-drawer"),
        footer=_footer(),
        width="34rem",
        close_disabled=S.saving,
    )


# -- the entry points -----------------------------------------------------------------


def _tile_button(label: str, media_id: rx.Var[str], *, request: bool = False) -> rx.Component:
    return rx.button(
        label,
        variant="soft",
        size="2",
        type="button",
        min_height=T.TAP,
        width="100%",
        white_space="normal",
        line_height="1.2",
        on_click=CatalogState.open_cutout(media_id, request),
    )


def _nothing_worked() -> rx.Component:
    """Why this photo stays whole, in the owner's words."""
    return rx.fragment(
        tone_badge(vm.BADGE_WHOLE, "neutral"),
        rx.text(vm.NOTHING_WORKED, size="1", color=T.TEXT_MUTED),
    )


def tile_cutout(media_id: rx.Var[str]) -> rx.Component:
    """A photo tile's badge and button."""
    return rx.cond(
        S.on,
        rx.match(
            rx.cond(S.tiles.contains(media_id), S.tiles[media_id], vm.TILE_REQUEST),
            (
                vm.TILE_WORKING,
                rx.fragment(
                    tone_badge(vm.BADGE_WORKING, "neutral"),
                    _tile_button(vm.WATCH, media_id),
                ),
            ),
            (
                vm.TILE_REVIEW,
                rx.fragment(
                    tone_badge(vm.BADGE_REVIEW, "warn"), _tile_button(vm.REVIEW_ONE, media_id)
                ),
            ),
            (
                vm.TILE_APPROVED,
                rx.fragment(tone_badge(vm.BADGE_APPROVED, "ok"), _tile_button(vm.SEE, media_id)),
            ),
            (
                vm.TILE_REJECTED,
                rx.fragment(
                    tone_badge(vm.BADGE_WHOLE, "neutral"), _tile_button(vm.SEE_AGAIN, media_id)
                ),
            ),
            (vm.TILE_NOTHING, _nothing_worked()),
            (
                vm.TILE_RETRY,
                rx.fragment(
                    _nothing_worked(),
                    _tile_button(vm.RETRY, media_id, request=True),
                ),
            ),
            _tile_button(vm.REQUEST, media_id, request=True),
        ),
    )


def remove_label(media_type: rx.Var[str], label: str) -> rx.Var[str]:
    """The tile's delete button: a photo says what it removes, next to «Quitar el fondo»."""
    return rx.cond((media_type == "image") & S.on, vm.REMOVE_PHOTO, label)


def card_cutout_badge(product_id: rx.Var[str]) -> rx.Component:
    return rx.cond(S.review_product_ids.contains(product_id), tone_badge(vm.BADGE_REVIEW, "warn"))


def done_step_cutout() -> rx.Component:
    """«Listo»: the waiting line while the new photos are cut, then «Revisar recorte»."""
    product = CatalogState.created_product_id
    return rx.vstack(
        rx.cond(
            S.working_product_ids.contains(product),
            rx.text(
                rx.cond(
                    S.slow_product_ids.contains(product),
                    vm.WORKING_SLOW,
                    rx.cond(S.working_total > 1, vm.WORKING_SEVERAL, vm.WORKING_ONE),
                ),
                size="2",
                color=T.TEXT_MUTED,
                aria_live="polite",
            ),
        ),
        rx.cond(
            S.review_product_ids.contains(product),
            rx.button(
                vm.REVIEW_ONE,
                variant="soft",
                type="button",
                on_click=CatalogState.review_created_cutout,
                **_BIG,
            ),
        ),
        on_mount=S.watch,
        spacing="2",
        width="100%",
    )


def cutout_suggestion(fold: object) -> rx.Component:
    """The first card of «Qualify te sugiere»; `fold` closes the phone's sheet."""
    return rx.cond(
        S.review_count > 0,
        suggestion_card(
            vm.CARD_LABEL,
            rx.text(S.card_text),
            use_label=vm.CARD_BUTTON,
            on_use=[fold, S.open_queue],
            ai=False,
        ),
    )


def create_cutout_notice(product_id: rx.Var[str]) -> rx.Component:
    """/create: a notice, never a block."""
    return rx.box(
        rx.cond(S.create_warn_ids.contains(product_id), callout(vm.CREATE_WARNING, "neutral")),
        on_mount=S.arrive_create,
        width="100%",
    )
