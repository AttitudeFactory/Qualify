"""«Aprobados» (`/aprobados`, m-24986801, docs/ux-aprobados-y-menus.md §3): what the owner
already approved, ready to go out — publications (Le falta algo first, then the most
recently approved) and the season's stickers and videos, one «Tipo» filter each.

Views only: the publications come from `GalleryState` (the same read as «Por aprobar», no
second one), the stickers and videos from `SeasonalState`. Every card is «Por aprobar»'s
own (`creative_pages._gallery_card`, `seasonal_ui`); nothing new is drawn here.
"""

from __future__ import annotations

import reflex as rx

from .creative_pages import (
    _gallery_card,
    _gallery_reject_dialog,
    list_panel,
    list_tabs,
    load_error,
)
from .gallery_state import GalleryState
from .planner_drawer import own_upload_pick, own_upload_preview
from .planner_state import PlannerState
from .planner_vm import GALLERY_FILTER_ALL, VIEW_POSTS, VIEW_STICKERS
from .seasonal_state import SeasonalState
from .seasonal_ui import approved_section
from .story_mark_vm import (
    UPLOAD_STORY_ENTRY,
    UPLOAD_STORY_HINT,
    UPLOAD_STORY_SAVE,
    UPLOAD_STORY_TITLE,
)
from .ui import (
    app_shell,
    button_link,
    callout,
    choice_chip,
    clear_filters_button,
    empty_state,
    filter_select,
    page_body,
    page_header,
    skeleton_rows,
)
from .ui import tokens as T

KIND_LABEL = "Tipo"
ALL_KINDS = "Todos los tipos"
EMPTY_TITLE = "Todavía no apruebas ninguna publicación"
EMPTY_TEXT = "Cuando apruebes una, aparece aquí lista para elegir día y hora."
EMPTY_ACTION = "Ver lo que espera tu aprobación"
FILTER_EMPTY_TITLE = "Nada de ese tipo todavía"
FILTER_EMPTY_ACTION = "Quitar filtros"
RETRY = "Reintentar"

_KIND_ID = "approved-posts-kind"


def _kind_filter() -> rx.Component:
    """«Tipo» with its label in sight: the creation types that exist and have something
    approved (never an invented category). An old `?estado=listo|usado` shows as a chip
    that can be taken off."""
    return rx.flex(
        filter_select(
            KIND_LABEL,
            rx.select.item(ALL_KINDS, value=GALLERY_FILTER_ALL),
            rx.foreach(
                GalleryState.approved_kind_options,
                lambda option: rx.select.item(option.label, value=option.value),
            ),
            select_id=_KIND_ID,
            value=GalleryState.approved_kind_filter,
            on_change=GalleryState.set_approved_kind_filter,
        ),
        rx.cond(
            GalleryState.approved_state_label != "",
            choice_chip(
                GalleryState.approved_state_label,
                selected=True,
                on_click=GalleryState.clear_approved_state,
            ),
        ),
        rx.cond(
            GalleryState.approved_is_filtered,
            clear_filters_button(GalleryState.clear_approved_filters),
        ),
        gap="0.5rem",
        align="center",
        wrap="wrap",
    )


def _empty() -> rx.Component:
    return rx.cond(
        GalleryState.approved_is_filtered,
        empty_state(
            "filter",
            FILTER_EMPTY_TITLE,
            "",
            action=rx.button(
                FILTER_EMPTY_ACTION,
                variant="soft",
                size="2",
                min_height=T.TAP,
                on_click=GalleryState.clear_approved_filters,
            ),
            card=True,
        ),
        empty_state(
            "list-checks",
            EMPTY_TITLE,
            EMPTY_TEXT,
            action=button_link(
                EMPTY_ACTION, href="/drafts", variant="soft", size="3", min_height=T.TAP
            ),
            card=True,
        ),
    )


def _approved_card(post) -> rx.Component:
    return _gallery_card(post, approved=True)


def _posts() -> rx.Component:
    return list_panel(
        VIEW_POSTS,
        load_error(RETRY),
        rx.cond(
            GalleryState.approved_count > 0,
            _kind_filter(),
        ),
        rx.cond(
            GalleryState.loading,
            rx.box(
                *[skeleton_rows(1, height="20rem", radius=T.RADIUS_CARD) for _ in range(6)],
                class_name="q-gallery q-gallery--cards",
            ),
            rx.cond(
                GalleryState.approved_visible_count > 0,
                rx.vstack(
                    # m-25418624: the tab says the total; this only what a filter leaves
                    rx.cond(
                        GalleryState.approved_visible_count < GalleryState.approved_count,
                        rx.text(GalleryState.approved_count_line, size="1", color=T.TEXT_MUTED),
                    ),
                    rx.box(
                        rx.foreach(GalleryState.approved_visible, _approved_card),
                        class_name="q-gallery q-gallery--cards",
                    ),
                    spacing="2",
                    width="100%",
                    align_items="start",
                ),
                rx.cond(GalleryState.error != "", rx.fragment(), _empty()),
            ),
        ),
    )


def _story_upload_dialog() -> rx.Component:
    """«Subir historia» (founder 2026-11-17): ONE decision, the file — the planner's own
    upload (zone, preview, checks, `record_upload_piece`) in a dialog, saved as a
    historia and never scheduled. A video over 60 s is said before saving."""
    has_file = PlannerState.own_upload_key != ""
    return rx.dialog.root(
        rx.dialog.content(
            rx.dialog.title(UPLOAD_STORY_TITLE),
            rx.dialog.description(UPLOAD_STORY_HINT, size="2", color=T.TEXT_MUTED),
            rx.vstack(
                rx.cond(has_file, own_upload_preview(), own_upload_pick()),
                rx.cond(
                    PlannerState.story_upload_too_long,
                    callout(PlannerState.own_upload_story_reason, "warn"),
                ),
                rx.cond(
                    PlannerState.own_upload_error != "",
                    callout(PlannerState.own_upload_error, "error"),
                ),
                rx.flex(
                    rx.dialog.close(
                        rx.button(
                            "Cancelar",
                            variant="soft",
                            color_scheme="gray",
                            size="3",
                            disabled=PlannerState.own_upload_saving,
                        ),
                    ),
                    rx.button(
                        rx.icon("circle-fading-plus", size=16),
                        UPLOAD_STORY_SAVE,
                        size="3",
                        loading=PlannerState.own_upload_saving,
                        disabled=~has_file
                        | PlannerState.own_upload_busy
                        | PlannerState.story_upload_too_long,
                        on_click=PlannerState.save_story_upload,
                    ),
                    justify="end",
                    gap="0.75rem",
                    wrap="wrap",
                    width="100%",
                ),
                spacing="3",
                width="100%",
                margin_top="1rem",
            ),
            max_width="28rem",
        ),
        open=PlannerState.story_upload_open,
        on_open_change=PlannerState.set_story_upload_open,
    )


def approved_index() -> rx.Component:
    return app_shell(
        page_header(
            "Aprobados",
            "Lo que ya aprobaste, listo para programar o mandar por WhatsApp.",
            # founder 2026-11-17: his own stories, saved straight into «Historias»
            rx.button(
                rx.icon("circle-fading-plus", size=T.ICON_MD),
                UPLOAD_STORY_ENTRY,
                size="3",
                min_height=T.TAP,
                on_click=PlannerState.open_story_upload,
            ),
        ),
        page_body(
            list_tabs(GalleryState.approved_tab_label, SeasonalState.approved_tab_label),
            _posts(),
            list_panel(VIEW_STICKERS, approved_section()),
            _gallery_reject_dialog(),
            _story_upload_dialog(),
        ),
    )
