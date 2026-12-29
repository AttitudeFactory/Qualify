"""The content generator (§ request 2026-09-25), the whole of /create since 2026-09-30.

Since 2026-10-08 it is ONE view with numbered sections (it was a step-by-step wizard);
since 2026-10-14 it has two columns (§ request: "un panel lateral con las opciones"):

1. **¿Qué creamos?** in a side panel on the left — the content kind, which decides the
   rest; Video opens its types under it. The centre heads with what was chosen.
2. **Its sections**, in the centre, numbered, only the ones the kind uses
   (`creative_state.generator_sections`): ¿Qué quieres…? → ¿Dónde se publica? →
   ¿Quién lo presenta? (avatar kinds only) → the kind's own inputs. «Reglas» is a folded,
   optional extra, and Generar closes the form.
3. **Tu pieza** appears below, on the same page, filled in as the draft lands
   (`poll_generator`): the script for a real creator; the video for both avatar kinds;
   the image or the carousel's slides; a template's outputs.

Same `CreativeState` and the same service underneath: every piece is also a draft at
/drafts/{id}, where it is edited and approved."""

from __future__ import annotations

from typing import Any

import reflex as rx

from . import (
    ai_block_vm,
    clip_editor_vm,
    clip_gallery_vm,
    clip_refs_vm,
    data_post_vm,
    editor_idea_vm,
    left_out_vm,
    part_editor_vm,
    reel_parts_vm,
    reel_wait_vm,
)
from .ask_more_ui import ask_more_block, ask_more_card
from .audience_view import audience_question
from .brand_style_choice_state import StyleChoiceState
from .brand_style_choice_ui import style_choice_notice
from .brand_style_choice_vm import one_notice
from .campaign_provider import COLOR_LABELS, NEW_CAMPAIGN, NO_CAMPAIGN
from .catalog_cutout_page import create_cutout_notice
from .catalog_vm import ADD_PRODUCT_LABEL, CREATE_RETURN_PATH, new_product_href
from .clip_editor_view import arma_tu_video
from .clip_wait_ui import avatar_waiting, clip_wait_one_watcher, clip_wait_or
from .create_data_notice import CreateDataNoticeState, data_notice
from .create_style_gate_ui import style_gate_block, style_gate_hooks
from .creative_state import (
    _INSPIRATION_TARGETS,
    _NO_CATALOG_TARGETS,
    _OWN_HITS_TARGETS,
    CLIP_SOURCE_TABS,
    CONTEXT_FIELD_ID,
    DURATIONS,
    INSPIRATION_PLACEHOLDERS,
    INSPIRATION_SLOT_LIMITS,
    MEDIA_DRAWER_CLIP,
    MEDIA_DRAWER_PRODUCT,
    OWN_SCRIPT_FIELD_ID,
    PINTEREST_IMAGE_TARGETS,
    PRODUCT_ROW_ID,
    REEL_PART_CARD_ID,
    REEL_PART_UNDO_ID,
    REEL_WAIT_HEARTBEAT_MS,
    REF_PICK_TARGETS,
    SLIDE_SECONDS,
    CreativeState,
    _own_key,
)
from .creative_vm import (
    BRAND_FIX_LABEL,
    BRAND_FIX_ROUTE,
    CATEGORY_OPTIONS,
    LATE_DESIGN_TEXT,
    LONG_DESIGN_TEXT,
    PHRASE_LIMIT,
    PHRASE_LIMIT_HINT,
    PREVIEW_RECOVERING_CREATE_TEXT,
    PRICE_FACT_LABEL,
    STYLED_CATEGORIES,
    VIDEO_TYPE_OPTIONS,
    WAITING_VENDOR_TEXT,
)
from .creative_wizard_pages import (  # the Brand Kit's own chrome, shared
    _CONTROL_RADIUS,
    _asset_script,
    _loading_view,
    _script_on_mount,
)
from .discover_reels import discover_view
from .download_buttons import piece_download_button
from .final_video_card_state import FinalVideoState
from .generator_summary_vm import CLIP_MIDDLE_NOTE, LOGO_SIGNATURE_TEXT
from .media_carousel import media_carousel
from .part_editor_view import part_editor
from .part_progress_panel import part_progress_panel
from .part_progress_state import PartProgressState
from .part_progress_vm import (
    PARTS_HEADING_TEXT,
    PARTS_KIND_LABEL,
)
from .parts_start_view import parts_empty_notice, parts_start_card
from .photo_upload_vm import CUT_CONNECTION_HINT, PHOTO_ACCEPT
from .picker_tabs import upload_host_id
from .post_card import color_swatches
from .r2_media import BACKEND_BASE
from .reels_ideas_vm import IDEAS_BACK_LABEL
from .ui import (
    NavState,
    app_shell,
    assistant_panel,
    assistant_toggle,
    back_link,
    button_link,
    callout,
    card,
    change_button,
    choice_card,
    choice_card_check,
    choice_card_number,
    drawer,
    dropzone,
    empty_state,
    expandable_text,
    field_error,
    form_field,
    loading_spinner,
    media_thumb,
    more_options,
    page_header,
    progress_panel,
    removable_pill,
    skeleton_card,
    suggestion_card,
    summary_row,
    tag,
)
from .ui import tokens as T
from .ui.clip_player import clip_player, clip_player_notice, clip_player_script
from .ui.primitives import MORE_OPTIONS_LABEL
from .ui.steps import step_foot, step_frame, step_head, step_sync
from .upload_images import PHOTO_MAX_BYTES
from .variations_state import VariationsState
from .variations_view import variations_view


def _card(
    *children: rx.Component,
    title: str | rx.Var | None = None,
    icon: str | None = None,
    actions: tuple[rx.Component, ...] = (),
    **props,
) -> rx.Component:
    """A generator block: design-system `card` with, optionally, its entity title
    (heading 4 — §3.2) and the block's own controls on the right."""
    header: list[rx.Component] = []
    if title is not None:
        header.append(
            rx.hstack(
                rx.icon(icon, size=T.ICON_MD, color=T.TEXT_MUTED) if icon else rx.fragment(),
                rx.heading(title, size="4", as_="h3"),
                rx.spacer(),
                *actions,
                spacing="2",
                width="100%",
                align="center",
            )
        )
    return card(
        rx.vstack(*header, *children, spacing="3", align_items="start", width="100%"),
        padding="1.25rem 1.5rem",
        **props,
    )


def _field_label(text: str | rx.Var, hint: str | None = None) -> rx.Component:
    """§5.6: visible label above, help below in size 1 muted."""
    return rx.vstack(
        rx.text(text, size="2", weight="medium"),
        rx.text(hint, size="1", color=T.TEXT_MUTED) if hint else rx.fragment(),
        spacing="0",
        align_items="start",
    )


#: m-25017273: JPG, PNG, WEBP and the iPhone's HEIC/HEIF (converted to JPEG on the server)
_IMAGE_ACCEPT = PHOTO_ACCEPT


def _help(title: str, text: str) -> rx.Component:
    """A small «?» that explains an option (§ request 2026-10-09: "un pequeño icono de
    ayuda"). A click or a tap opens it — a hover-only tooltip never opens on a phone —
    and the click stops there, so the help inside a clickable card never picks it."""
    return rx.popover.root(
        rx.popover.trigger(
            rx.icon_button(
                rx.icon("circle-help", size=14),
                variant="ghost",
                color_scheme="gray",
                size="1",
                radius="full",
                aria_label=f"Qué es «{title}»",
                title=f"Qué es «{title}»",
                on_click=rx.stop_propagation,
                flex_shrink="0",
            )
        ),
        rx.popover.content(
            rx.vstack(
                rx.text(title, size="2", weight="bold"),
                rx.text(text, size="1", color=T.TEXT_MUTED),
                spacing="1",
                max_width="18rem",
            ),
            side="bottom",
            align="start",
        ),
    )


def _label_with_help(label: str, title: str, text: str, **props: object) -> rx.Component:
    """A field's label and its «?»."""
    return rx.hstack(
        rx.text(label, **props),
        _help(title, text),
        spacing="1",
        align="center",
    )


def _choice_card(
    title: str,
    blurb: str,
    icon: str,
    *,
    selected: rx.Var[bool],
    on_click: rx.event.EventSpec,
    compact: bool = False,
    help_text: str = "",
) -> rx.Component:
    """One radio tile of «¿Qué quieres crear?»: a category, or a type within Video —
    or a kind of carousel slide, with its «?» (`help_text`). The tile is a `choice_card`
    (a real ``<button>``); the «?» is a button too, so it sits beside the tile, never
    inside it — nested buttons are not HTML."""
    tile = choice_card(
        rx.hstack(
            rx.icon(
                icon,
                size=T.ICON_MD,
                color=rx.cond(selected, T.tone_color("accent", 11), T.TEXT_FAINT),
                flex_shrink="0",
            ),
            rx.vstack(
                rx.text(title, size="2", weight="medium"),
                rx.text(blurb, size="1", color=T.TEXT_MUTED),
                spacing="1",
                align_items="start",
                flex="1",
            ),
            spacing="3",
            align="start",
            width="100%",
        ),
        selected=selected,
        on_select=on_click,
        padding="0.65rem 0.85rem" if compact else "0.95rem 1rem",
        width="100%",
        height="100%",
    )
    if not help_text:
        return tile
    return rx.hstack(
        tile,
        _help(title, help_text),
        spacing="1",
        align="start",
        width="100%",
        height="100%",
    )


def _option(
    title: str,
    blurb: str,
    icon: str,
    *,
    selected: rx.Var[bool],
    on_click: rx.event.EventSpec,
    help_text: str = "",
) -> rx.Component:
    """One entry of the side panel: a compact `choice_card` (a real ``<button>``,
    ``role="radio"``) with its icon, its title and — CREAR-6 (m-24842980) — its blurb,
    visible on a phone where the panel is one column (`.q-cr-option-blurb`). On a wide
    screen the panel stays compact: the blurb is the centre's heading once chosen, and
    the longer explanation of an option that needs one is a «?» opened by a click or a
    tap (`_help`), never a hover-only tooltip (N12)."""
    entry = choice_card(
        rx.hstack(
            rx.icon(
                icon,
                size=T.ICON_MD,
                color=rx.cond(selected, T.tone_color("accent", 11), T.TEXT_FAINT),
                flex_shrink="0",
            ),
            rx.vstack(
                rx.text(title, size="2", weight="medium"),
                rx.text(blurb, size="1", color=T.TEXT_MUTED, class_name="q-cr-option-blurb"),
                spacing="1",
                align_items="start",
                flex="1",
                min_width="0",
            ),
            spacing="3",
            align="center",
            width="100%",
        ),
        selected=selected,
        on_select=on_click,
        padding="0.6rem 0.8rem",
        width="100%",
        min_height="2.75rem",
    )
    if not help_text:
        return entry
    return rx.hstack(
        entry,
        rx.box(_help(title, help_text), class_name="q-cr-option-help"),
        spacing="1",
        align="center",
        width="100%",
    )


#: The longer explanation of an option, behind its «?» on a wide screen (§ request
#: 2026-10-14: «Generar guion» goes to a UGC creator; m-24842979: said without the word
#: «UGC»).
#: Where «Completar mi marca» goes: the kit inside the session (m-24842979 — `/brand`
#: is the onboarding flow and redirects once inside).
BRAND_KIT_ROUTE = "/brand/kit"

_OPTION_HELP = {
    "script": (
        "Este guion lo graba una persona real —un cliente, alguien de tu equipo o un "
        "creador— con su celular y en tono natural, como si recomendara tu marca. Funciona "
        "porque se siente auténtico, no como un anuncio."
    ),
}
#: m-24803289 — what «Variaciones» is, behind its «?».
_VARIATIONS_HELP = (
    "Parte de un producto de tu catálogo y propone diez ángulos visuales distintos para "
    "anunciarlo: otro escenario, otra composición y otro enfoque en cada uno. Tú eliges "
    "cuáles se convierten en publicaciones."
)


def _create_options(creating: rx.Var[bool]) -> list[rx.Component]:
    """What can be created, in the panel's order (`CATEGORY_OPTIONS`)."""
    options: list[rx.Component] = []
    for key, title, blurb, icon in CATEGORY_OPTIONS:
        options.append(
            _option(
                title,
                blurb,
                icon,
                selected=creating & (CreativeState.gen_category == key),
                on_click=CreativeState.choose_category(key),
                help_text=_OPTION_HELP.get(key, ""),
            )
        )
    return options


def _kind_picker() -> rx.Component:
    """The side panel's list (§ request 2026-10-14): what can be created — Guion · Clip ·
    Galería · Flyer · Plantilla · Ad — and, below them, «Descubrir ideas de videos»
    (ex «Descubrir reels», CREAR-6: no English word). Clip's types are its first view,
    in the centre, not a sub-list here. On a phone it is one column, every option with
    its blurb (CREAR-6, `.q-cr-option-blurb`)."""
    creating = CreativeState.gen_mode == "create"
    return rx.vstack(
        rx.vstack(
            *_create_options(creating),
            spacing="2",
            width="100%",
            role="radiogroup",
            aria_label="Tipo de contenido",
            class_name="q-cr-options-list",
        ),
        # m-25042561: a screen of its own, so it is a way there, not one of the kinds
        rx.cond(
            CreativeState.one_notice,
            _option(
                data_post_vm.TITLE,
                data_post_vm.OPTION_BLURB,
                data_post_vm.OPTION_ICON,
                selected=False,
                on_click=rx.redirect(data_post_vm.ROUTE),
            ),
        ),
        rx.divider(class_name="q-cr-options-rule"),
        # m-24803289: ten visual angles of one catalog product. Not a kind of piece —
        # it MAKES pieces of a kind — so it sits below the rule, next to «Descubrir
        # reels», and opens its own view with its own state.
        _option(
            _VARIATIONS_HEADING[0],
            _VARIATIONS_HEADING[1],
            _VARIATIONS_HEADING[2],
            selected=CreativeState.gen_mode == "variations",
            on_click=[CreativeState.open_variations, VariationsState.load],
            help_text=_VARIATIONS_HELP,
        ),
        _option(
            *_DISCOVER_HEADING,
            selected=CreativeState.gen_mode == "discover",
            on_click=CreativeState.open_discover,
        ),
        spacing="2",
        width="100%",
        class_name="q-cr-options-list",
    )


def _style_blocked() -> rx.Var[bool]:
    """The style block has taken the form's place (m-25195547): what would push «Elegir mi
    estilo» out of a phone steps aside. False with the switch off."""
    reviewing = (
        (CreativeState.gen_mode == "variations")
        & VariationsState.has_set
        & ~VariationsState.style_refused
    )
    return (CreativeState.style_gate_view != "") & ~reviewing


def _options_panel() -> rx.Component:
    """The side panel, the full height of the screen beside the views (§ request
    2026-10-14); on a phone, on top of them (`.q-cr-options`). Inert while a piece
    generates. Deivid 2026-11-13: «Producto» (and «Elegir producto») under «¿Qué
    creamos?» and the month's creations, right above the options."""
    return rx.box(
        card(
            rx.vstack(
                rx.hstack(
                    rx.text(
                        rx.match(
                            CreativeState.gen_mode,
                            ("variations", _VARIATIONS_HEADING[0]),
                            ("discover", _DISCOVER_HEADING[0]),
                            # UI-6: a reel's parts are «Video por partes», not «Clip»
                            rx.cond(
                                CreativeState.reel_plan_shown,
                                reel_parts_vm.PARTS_PIECE_LABEL,
                                rx.match(
                                    CreativeState.gen_category,
                                    *[(key, title) for key, title, _, _ in CATEGORY_OPTIONS],
                                    "Crear publicación",
                                ),
                            ),
                        ),
                        size="2",
                        weight="medium",
                        flex="1",
                        min_width="0",
                    ),
                    rx.button(
                        rx.cond(CreativeState.create_options_open, "Cerrar opciones", "Cambiar"),
                        on_click=CreativeState.toggle_create_options,
                        variant="soft",
                        color_scheme="gray",
                        size="2",
                        min_height="44px",
                        aria_expanded=CreativeState.create_options_open,
                        aria_controls="create-kind-options",
                        disabled=CreativeState.gen_generating,
                    ),
                    width="100%",
                    align="center",
                    spacing="2",
                    class_name="q-cr-options-toggle",
                ),
                rx.vstack(
                    rx.heading("¿Qué creamos?", size="4", as_="h2"),
                    rx.text("Elige qué hacer.", size="1", color=T.TEXT_MUTED),
                    # CREAR-5: the month's creations, never money («Te quedan 18 de 30»)
                    rx.cond(
                        CreativeState.creations_left_text != "",
                        rx.hstack(
                            rx.icon("sparkles", size=T.ICON_SM, color=T.TEXT_MUTED),
                            rx.text(CreativeState.creations_left_text, size="1", weight="medium"),
                            spacing="1",
                            align="center",
                            margin_top="0.35rem",
                        ),
                    ),
                    spacing="0",
                    align_items="start",
                    class_name="q-cr-options-head",
                ),
                # Deivid 2026-11-13 (round 9): «Producto» right above the options —
                # on «Arma tu video» too (Deivid 2026-11-17: back here, above «Guion para
                # grabar», as before ED-05; its «Cambiar» opens the editor's side panel)
                rx.cond(
                    _style_blocked(),
                    rx.box(_product_chip(), class_name="q-cr-product-wide", width="100%"),
                    _product_chip(),
                ),
                rx.box(
                    _kind_picker(),
                    id="create-kind-options",
                    width="100%",
                    class_name=rx.cond(
                        CreativeState.create_options_open,
                        "q-cr-kinds q-cr-kinds--open",
                        "q-cr-kinds",
                    ),
                ),
                spacing="3",
                width="100%",
                align_items="start",
                class_name="q-cr-options-inner",
            ),
            padding="1rem",
            width="100%",
            height="100%",
        ),
        class_name=rx.cond(
            CreativeState.gen_generating,
            "q-cr-options q-cr-form q-cr-form--busy",
            "q-cr-options q-cr-form",
        ),
        aria_disabled=rx.cond(CreativeState.gen_generating, "true", "false"),
    )


_CATEGORY_BY_KEY = {key: (title, blurb, icon) for key, title, blurb, icon in CATEGORY_OPTIONS}
_VIDEO_TYPE_BY_KEY = {key: (title, blurb, icon) for key, title, blurb, icon in VIDEO_TYPE_OPTIONS}
_DISCOVER_HEADING = (
    "Descubrir ideas de videos",
    # R7 (m-24854854, UX review 8): the weekly rhythm, and the accounts by the one name the
    # screen gives them («las cuentas que te inspiran»); what the filter keeps
    # (`referentes/reels_ai.py`, FITS = producto | categoria)
    "Cada lunes, los reels que mejor les funcionan a las cuentas que te inspiran, solo de "
    "tu producto o su categoría, para que hagas uno parecido.",
    "compass",
)
_VARIATIONS_HEADING = (
    "Variaciones",
    "Diez ángulos visuales distintos de un producto de tu catálogo: otro escenario, otra "
    "composición, otro enfoque en cada uno.",
    "layers",
)


def _kind_header_row(title: str, blurb: str, icon: str) -> rx.Component:
    return rx.hstack(
        rx.center(
            rx.icon(icon, size=T.ICON_MD, color=T.tone_color("accent", 11)),
            width="2.5rem",
            height="2.5rem",
            flex_shrink="0",
            border_radius=T.RADIUS_CONTROL,
            background=T.tone_color("accent", 3),
        ),
        rx.vstack(
            rx.heading(title, size="5", as_="h2"),
            rx.text(blurb, size="2", color=T.TEXT_MUTED),
            spacing="1",
            align_items="start",
        ),
        spacing="3",
        align="center",
        width="100%",
    )


def _kind_header() -> rx.Component:
    """The centre's top: what was chosen in the side panel and what it makes — for
    Avatar, the chosen type once past its first view."""
    clip = rx.cond(
        CreativeState.gen_view == "avatar_type",
        _kind_header_row(*_CATEGORY_BY_KEY["video"]),
        rx.match(
            CreativeState.video_type,
            *(
                (key, _kind_header_row(title, blurb, icon))
                for key, (title, blurb, icon) in _VIDEO_TYPE_BY_KEY.items()
            ),
            _kind_header_row(*_CATEGORY_BY_KEY["video"]),
        ),
    )
    created = rx.match(
        CreativeState.gen_category,
        *(
            (key, _kind_header_row(title, blurb, icon))
            for key, (title, blurb, icon) in _CATEGORY_BY_KEY.items()
            if key != "video"
        ),
        ("video", clip),
        _kind_header_row(*_CATEGORY_BY_KEY["script"]),
    )
    return rx.match(
        CreativeState.gen_mode,
        ("discover", _kind_header_row(*_DISCOVER_HEADING)),
        ("variations", _kind_header_row(*_VARIATIONS_HEADING)),
        created,
    )


def _avatar_type_card(key: str, title: str, blurb: str, icon: str) -> rx.Component:
    """One clip type (§ request 2026-10-14): a skeleton box holding only the avatar —
    the ghost of who appears, no text-like bars — and, under it, the type's name and
    what it makes."""
    selected = CreativeState.video_type == key
    return choice_card(
        rx.vstack(
            rx.box(
                rx.box(rx.icon(icon, size=30), class_name="q-cr-ghost-head"),
                rx.cond(
                    selected,
                    rx.box(choice_card_check(), class_name="q-cr-ghost-check"),
                ),
                class_name="q-cr-ghost",
                aria_hidden="true",
            ),
            rx.vstack(
                rx.text(title, size="3", weight="bold"),
                rx.text(blurb, size="2", color=T.TEXT_MUTED),
                spacing="1",
                align_items="start",
            ),
            spacing="3",
            width="100%",
        ),
        selected=selected,
        on_select=CreativeState.choose_video_type(key),
        padding="0.75rem",
        width="100%",
        height="100%",
    )


_VIDEO_ACCEPT = {"video/*": [".mp4", ".mov", ".webm", ".m4v"]}
_REFERENCE_MAX_BYTES = 200 * 1024 * 1024


_REFERENCE_HINT = (
    "Un clip que te guste: su ritmo, encuadre y estructura son la referencia para hacer tu video."
)


def _reference_view() -> rx.Component:
    """«Ad»'s «Referencia» (§ request 2026-10-14): a video to make the piece from —
    optional; from the catalog, uploaded or one of the pieces. An avatar asks it in
    «Guion y fondo» since 2026-10-20 (`_reference_body`)."""
    return rx.vstack(
        rx.vstack(
            rx.heading("Video de referencia (opcional)", size="4", as_="h3"),
            rx.text(_REFERENCE_HINT, size="1", color=T.TEXT_MUTED),
            spacing="0",
            align_items="start",
        ),
        _reference_body(),
        spacing="4",
        width="100%",
        align_items="start",
    )


def _reference_body() -> rx.Component:
    """The reference video held, and its picker."""
    key = CreativeState.reference_video_key
    return rx.vstack(
        rx.cond(
            key != "",
            rx.vstack(
                rx.cond(
                    CreativeState.piece_views.contains(key),
                    _clip_thumb(key, size="9rem"),
                    rx.el.video(
                        src=rx.get_upload_url(key),
                        controls=True,
                        muted=True,
                        plays_inline=True,
                        preload="metadata",
                        class_name="q-cr-output q-cr-reference",
                    ),
                ),
                rx.hstack(
                    rx.icon("film", size=T.ICON_SM, color=T.TEXT_MUTED),
                    rx.text(
                        CreativeState.reference_video_name,
                        size="2",
                        weight="medium",
                        overflow="hidden",
                        text_overflow="ellipsis",
                        white_space="nowrap",
                    ),
                    rx.spacer(),
                    rx.button(
                        rx.icon("x", size=12),
                        "Quitar",
                        variant="ghost",
                        color_scheme="gray",
                        size="1",
                        on_click=CreativeState.clear_reference_video,
                    ),
                    width="100%",
                    align="center",
                    spacing="2",
                ),
                spacing="2",
                width="100%",
                align_items="start",
            ),
        ),
        _slot_open_button("reference"),
        _upload_error(),
        spacing="4",
        width="100%",
        align_items="start",
    )


# -- the media picker (§ request 2026-10-14) ----------------------------------------------
# «en todas partes se pueda ver y seleccionar lo que venga del catálogo, importarlo a mano
# y/o desde las piezas ya creadas»: every slot that takes a file has the same three tabs.


def _key_has(key: rx.Var[str]) -> rx.Var[bool]:
    """Whether `key` has a picture to show: a piece only when it got a thumbnail."""
    return rx.cond(
        CreativeState.piece_views.contains(key),
        CreativeState.piece_views[key].to(str) != "",
        key != "",
    )


def _key_src(key: rx.Var[str]) -> rx.Var[str]:
    """Where a slot's file is shown from: a piece through `/r2media` (it lives in R2),
    anything else — an upload, the catalog — from the upload store."""
    return rx.cond(
        CreativeState.piece_views.contains(key),
        BACKEND_BASE + CreativeState.piece_views[key].to(str),
        rx.get_upload_url(key),
    )


#: «Publicaciones» marks each thumbnail with what the publication is (Deivid 2026-11-17:
#: «quiero que haya una manera de distinguir cuales son videos, galerias e imagenes»):
#: `creative_provider.piece_kind` → its icon and its name (read before the title).
PIECE_KIND_ICONS = {"video": "film", "gallery": "gallery-horizontal", "image": "image"}
PIECE_KIND_NAMES = {"video": "Video", "gallery": "Carrusel", "image": "Imagen"}


def _piece_kind_name(kind: rx.Var[str]) -> rx.Var[str]:
    return rx.match(  # type: ignore[return-value]
        kind,
        ("video", PIECE_KIND_NAMES["video"]),
        ("gallery", PIECE_KIND_NAMES["gallery"]),
        PIECE_KIND_NAMES["image"],
    )


def _piece_kind_mark(kind: rx.Var[str], count: rx.Var[str] | None = None) -> rx.Component:
    """The publication's kind in the thumbnail's corner: an icon on a glass chip (the
    name is in the tile's `aria-label`/`title` and in hidden text). `count`: a whole
    gallery's number of files beside its icon (ED-10), "" for none."""
    icon = rx.match(
        kind,
        ("video", rx.icon(PIECE_KIND_ICONS["video"], size=12, aria_hidden="true")),
        ("gallery", rx.icon(PIECE_KIND_ICONS["gallery"], size=12, aria_hidden="true")),
        rx.icon(PIECE_KIND_ICONS["image"], size=12, aria_hidden="true"),
    )
    if count is None:
        return rx.box(
            icon,
            rx.el.span(_piece_kind_name(kind), class_name="q-edit-sr"),
            class_name="q-cr-kind",
            data_kind=kind,
        )
    return rx.box(
        icon,
        rx.cond(count != "", rx.el.span(count, aria_hidden="true")),
        rx.el.span(_piece_kind_name(kind), class_name="q-edit-sr"),
        class_name=rx.cond(count != "", "q-cr-kind q-cr-kind--count", "q-cr-kind"),
        data_kind=kind,
    )


def _picker_tile(
    src: rx.Var[str],
    has: rx.Var[bool],
    selected: rx.Var[bool],
    on_select: object,
    icon: str,
    label: rx.Var[str] | str,
    *,
    video: bool = False,
    kind: rx.Var[str] | None = None,
    count: rx.Var[str] | None = None,
    number: rx.Var[str] | None = None,
    **props: Any,
) -> rx.Component:
    """One file of a slot's gallery; a video file shows its first frame as the preview
    (§ request 2026-10-15) instead of a film glyph. A publication's file (`kind`) wears
    its kind — video, gallery or image — in a corner and in its name; a whole gallery
    (`count`, ED-10) also how many files it brings. m-25143472: `number` — «Mostrar a la
    IA»'s place in its order ("" = none), drawn with `choice_card_number` instead of ✓."""
    name: rx.Var[str] | str = label
    if kind is not None:
        many = (
            rx.cond(count != "", " de " + count.to(str) + " archivos", "").to(str)
            if count is not None
            else ""
        )
        name = _piece_kind_name(kind).to(str) + many + ": " + label
    mark = rx.cond(selected, rx.box(choice_card_check(), class_name="q-cr-ghost-check"))
    if number is not None:
        mark = rx.cond(
            number != "",
            choice_card_number(number),
            rx.cond(selected, rx.box(choice_card_check(), class_name="q-cr-ghost-check")),
        )
        name = rx.cond(number != "", name + ", número " + number, name).to(str)
    return choice_card(
        rx.box(
            _video_thumb(src) if video else media_thumb(src, size="4.5rem", icon=icon, has=has),
            mark,
            _piece_kind_mark(kind, count) if kind is not None else rx.fragment(),
            position="relative",
        ),
        selected=selected,
        role="checkbox",
        on_select=on_select,
        padding="0.3rem",
        width="auto",
        aria_label=props.pop("aria_label", name),
        title=name,
        **props,
    )


def _play_button(on_click: object, top: str, *, small: bool = False) -> rx.Component:
    """The round play over a video's poster, as in «Descubrir reels» (§ requests
    2026-10-19): centred on the poster (`top` is its middle). A sibling of the tile's
    button — a button inside a button is not valid HTML."""
    return rx.el.button(
        rx.icon("play", size=14 if small else 22),
        type="button",
        on_click=on_click,
        aria_label="Ver el video aquí",
        title="Ver el video aquí",
        class_name="q-cr-stock-playbtn q-cr-stock-playbtn--sm" if small else "q-cr-stock-playbtn",
        top=top,
    )


def _pause_button(*, small: bool = False) -> rx.Component:
    """The round pause over a playing video, shown on hover (§ request 2026-10-19: no
    ✕ — «cuando se haga hover se ponga el iconito de pausar»): it stops the video and
    the poster comes back. On a touch screen it stays visible."""
    return rx.el.button(
        rx.icon("pause", size=14 if small else 22),
        type="button",
        on_click=CreativeState.stop_stock_video.stop_propagation,
        aria_label="Pausar el video",
        title="Pausar el video",
        class_name="q-cr-stock-playbtn q-cr-stock-playbtn--sm" if small else "q-cr-stock-playbtn",
        top="50%",
    )


def _pick_hit(on_select: object, selected: rx.Var[bool], label: rx.Var[str] | str) -> rx.Component:
    """The playing video's own pick: a real button over the whole frame, under the pause
    and the sound, so the keyboard can still pick a video while it plays (review
    2026-10-19 — a clickable box is not focusable)."""
    return rx.el.button(
        type="button",
        on_click=on_select,
        role="checkbox",
        aria_checked=rx.cond(selected, "true", "false"),
        aria_label=label,
        title=label,
        class_name="q-cr-pick-hit",
    )


def _sound_button(*, small: bool = False) -> rx.Component:
    """Sound on or off for a previewed stock video, on hover like the pause (§ request
    2026-10-19, «audio solo en la vista previa»): the bank's rendition is heard while
    choosing; the piece never takes a stock file's audio (the import drops it)."""
    return rx.el.button(
        rx.cond(
            CreativeState.preview_sound,
            rx.icon("volume-2", size=12 if small else 14),
            rx.icon("volume-x", size=12 if small else 14),
        ),
        type="button",
        on_click=CreativeState.toggle_preview_sound.stop_propagation,
        aria_label=rx.cond(CreativeState.preview_sound, "Quitar el sonido", "Poner el sonido"),
        title=rx.cond(CreativeState.preview_sound, "Quitar el sonido", "Poner el sonido"),
        class_name="q-cr-soundbtn q-cr-soundbtn--sm" if small else "q-cr-soundbtn",
    )


def _picker_video_tile(
    key: rx.Var[str],
    poster: rx.Var[str] | None,
    src: rx.Var[str],
    selected: rx.Var[bool],
    on_select: object,
    label: rx.Var[str] | str,
    *,
    on_play: object = None,
    sound: bool = False,
    busy: rx.Var[bool] | None = None,
    checked: rx.Var[bool] | None = None,
    mark: rx.Component | None = None,
) -> rx.Component:
    """A video in a slot's picker: its poster (`poster` — a stock video's, or a bank's
    thumbnail) or its first frame, with the round play in the centre. Play shows it
    moving in the SAME frame — the picker never grows or shifts (§ request 2026-10-19);
    a click on it picks it, the pause shown on hover stops it. `sound`: a bank's preview,
    which may be heard (an imported file has no audio). `checked`: what `aria-checked`
    and the check say when the ring is also on for a wait (`busy`); None = `selected`.
    m-25143472 `mark`: what marks it chosen instead of ✓ (its number in «Mostrar a la
    IA»); None = ✓ as always."""
    chosen = selected if checked is None else checked
    check = (
        mark
        if mark is not None
        else rx.cond(chosen, rx.box(choice_card_check(), class_name="q-cr-ghost-check"))
    )
    thumb = (
        media_thumb(
            poster,
            size="4.5rem",
            icon="film",
            has=poster != "",
            custom_attrs={"referrerpolicy": "no-referrer"},
        )
        if poster is not None
        else _video_thumb(src, mark=False)
    )
    tile = choice_card(
        rx.box(
            thumb,
            check,
            *(
                [rx.cond(busy, rx.center(loading_spinner("sm"), class_name="q-cr-stock-busy"))]
                if busy is not None
                else []
            ),
            position="relative",
        ),
        selected=selected,
        checked=chosen,
        role="checkbox",
        on_select=on_select,
        padding="0.3rem",
        width="auto",
        aria_label=label,
        title=label,
    )
    player = rx.box(
        rx.el.video(
            src=src,
            auto_play=True,
            muted=~CreativeState.preview_sound if sound else True,
            loop=True,
            plays_inline=True,
            preload="auto",
            custom_attrs={"referrerPolicy": "no-referrer"},
            class_name="q-cr-pick-video",
        ),
        _pick_hit(on_select, chosen, label),
        check,
        _pause_button(small=True),
        *([_sound_button(small=True)] if sound else []),
        class_name=rx.cond(selected, "q-cr-pick-player q-cr-pick-player--on", "q-cr-pick-player"),
    )
    return rx.box(
        rx.cond(
            # `on_play` is a bank hit's own play; without it the tile is a slot's file
            (CreativeState.hit_playing if on_play is not None else CreativeState.file_playing)
            == key,
            player,
            rx.fragment(
                tile,
                _play_button(
                    on_play if on_play is not None else CreativeState.play_media(key),
                    "calc(0.3rem + 2.25rem)",
                    small=True,
                ),
            ),
        ),
        position="relative",
        flex_shrink="0",
        class_name="q-cr-play-host",
    )


def _product_video_src(key: rx.Var[str]) -> rx.Var[str]:
    """Where a product video plays from: a stock one's mp4 through `/r2media`, a catalog
    one from the upload store."""
    return rx.cond(
        CreativeState.stock_video_views.contains(key),
        BACKEND_BASE + CreativeState.stock_video_views[key].to(str),
        rx.get_upload_url(key),
    )


def _catalog_picker_tile(
    key: rx.Var[str], selected: rx.Var[bool], on_select: object, image: bool
) -> rx.Component:
    """A file of the chosen product in a slot's «Galería» / «Inspiración» tab. A stock
    product's files live in R2 (`piece_views` maps them, a video to its POSTER), a
    catalog product's in the upload store."""
    label = "De tu producto"
    if image:
        return _picker_tile(_key_src(key), _key_has(key), selected, on_select, "image", label)
    src = _product_video_src(key)
    return rx.cond(
        CreativeState.piece_views.contains(key),
        _picker_video_tile(key, _key_src(key), src, selected, on_select, label),
        _picker_video_tile(key, None, src, selected, on_select, label),
    )


def _picker_note(text: rx.Var[str] | str) -> rx.Component:
    return rx.text(text, size="1", color=T.TEXT_MUTED)


def _inspiration_hit_tile(tile: rx.Var[dict[str, str]], target: str, image: bool) -> rx.Component:
    """One hit of a slot's inspiration search: a click imports it and puts it in the
    slot (the tile shows the wait); a video plays in its frame first, with its sound.
    While the slot holds it the tile is marked (border, check, `aria-checked`), as in
    «Tus productos» and «Tu Galería»; tapped again it leaves the slot (ED-10, Deivid
    2026-11-17: the slot holds the stored file's key, never the bank's id — the
    `inspiration_held_hits` link is what the tile compares)."""
    busy = CreativeState.inspiration_importing == tile["id"]
    media = "image" if image else "video"
    ref = f"{media}|" + tile["id"].to(str)
    held = CreativeState.inspiration_held_hits[target].to(list[str]).contains(ref)
    marked = busy | held
    on_select = CreativeState.use_inspiration_hit(target, tile["id"], media)
    check = rx.cond(held, rx.box(choice_card_check(), class_name="q-cr-ghost-check"))
    if target in REF_PICK_TARGETS:
        # m-25143472 (UX review): «Mostrar a la IA» numbers what it chose, never ✓
        key = CreativeState.inspiration_hit_keys[ref].to(str)
        numbers = CreativeState.clip_ref_numbers
        check = rx.cond(
            held & numbers.contains(key), choice_card_number(numbers[key].to(str)), check
        )
    if image:
        return choice_card(
            rx.box(
                media_thumb(
                    tile["thumb"],
                    size="4.5rem",
                    alt=tile["author"],
                    custom_attrs={"referrerpolicy": "no-referrer"},
                ),
                rx.cond(busy, rx.center(loading_spinner("sm"), class_name="q-cr-stock-busy")),
                check,
                position="relative",
            ),
            selected=marked,
            checked=held,  # the wait draws the ring; only a held hit is chosen
            role="checkbox",
            on_select=on_select,
            disabled=CreativeState.inspiration_importing != "",
            padding="0.3rem",
            width="auto",
            aria_label="Usar " + tile["author"],
            title=tile["author"],
        )
    return _picker_video_tile(
        tile["id"],
        tile["thumb"],
        tile["preview"],
        marked,
        on_select,
        tile["author"],
        on_play=CreativeState.play_stock_video(tile["id"]),
        sound=True,
        busy=busy,
        checked=held,
        # m-25143472: a video of «Mostrar a la IA» wears its number too
        mark=check if target in REF_PICK_TARGETS else None,
    )


#: The slots that hold several files: their «Inspiración» stays open until they are full.
SEVERAL_FILE_TARGETS = tuple(INSPIRATION_SLOT_LIMITS)
INSPIRATION_FULL = "Este espacio ya está completo. Quita uno para tomar otra inspiración."
#: The box's hint outside a gallery picker (a gallery picker has its own: D5).
INSPIRATION_PLACEHOLDER = "Busca inspiración: hamburguesa, cocina, ciudad de noche…"


def _inspiration_search(target: str, image: bool | None) -> rx.Component:
    """«Inspiración» inside a slot's picker: the Brand Kit's words searched straight
    away, or the operator's own; a click on a hit brings it into the slot. Once the slot
    holds something from inspiration the search folds away — no second discovery, and no
    preview of what was picked: the slot above already shows it — until «Buscar otra»
    (§ request 2026-10-19). The background keeps its search open. `image=None`: a mixed
    slot, its images and its videos under one search box (§ request 2026-10-20)."""
    search = _inspiration_search_body(target, image)
    if target == "background" or target in REF_PICK_TARGETS:
        # m-25143472: «Mostrar a la IA» chooses several: its search never folds
        return search
    # live test 2026-11-03: a slot of several folds only once it is full — a new search
    # could not add anything, so it says how to make room instead of «Buscar otra»
    several = target in SEVERAL_FILE_TARGETS
    folded = rx.hstack(
        rx.icon("check", size=T.ICON_SM, color=T.tone_color("accent", 11)),
        rx.text(
            INSPIRATION_FULL if several else "Ya tomaste inspiración para este espacio.",
            size="1",
            color=T.TEXT_MUTED,
        ),
        rx.fragment()
        if several
        else rx.button(
            rx.icon("search", size=12),
            "Buscar otra",
            variant="ghost",
            size="1",
            on_click=CreativeState.reopen_inspiration(target),
        ),
        spacing="2",
        align="center",
        wrap="wrap",
    )
    return rx.cond(
        CreativeState.inspiration_held.contains(target)
        & ~CreativeState.inspiration_reopened.contains(target),
        folded,
        search,
    )


def _inspiration_hits(target: str, image: bool, *, titled: bool = False) -> rx.Component:
    """One bank's hits in a slot's inspiration search; `titled` (a mixed slot) names the
    grid, since images and videos sit one above the other."""
    # another slot's typed search is not this one's: its hits stay there
    ours = (CreativeState.stock_results_for == "") | (CreativeState.stock_results_for == target)
    bank_loading = CreativeState.stock_loading if image else CreativeState.vstock_loading
    shared = rx.cond(
        ours,
        CreativeState.stock_results if image else CreativeState.vstock_results,
        rx.Var.create([]),
    )
    noun = "imágenes" if image else "videos"
    empty_note = _picker_note(
        f"Aún no hay {noun}: busca arriba o deja la caja vacía para usar tu marca."
        if titled
        else f"Escribe qué buscas o deja la caja vacía para usar tu marca. "
        f"Solo {noun} sin personas."
    )
    if target in _OWN_HITS_TARGETS:
        # live bug 2026-11-04: in a gallery the background and the OPEN slide keep the
        # hits of their own search — the tap goes where it was made (same key as the state)
        key = _own_key(target, "image" if image else "video")
        own = CreativeState.inspiration_own_view.contains(key)
        hits = rx.cond(own, CreativeState.inspiration_own_shown[key], shared).to(
            list[dict[str, str]]
        )
        # UX review 2026-11-04 D4: this picker's own search replaces its grid with
        # «Buscando…» — the old tiles cannot be tapped meanwhile; the shared hits wait
        # only for a shared search (never another picker's)
        busy = bank_loading & (
            (CreativeState.inspiration_searching_here == target)
            | (~own & ours & (CreativeState.inspiration_searching == "") & (hits.length() == 0))
        )
        # D1/D2: after an own search with no hits, its own «no encontramos» — never
        # «deja la caja vacía», which would send the owner to repeat that search
        none = rx.cond(
            own, _picker_note(CreativeState.inspiration_own_empty[key].to(str)), empty_note
        )
    else:
        hits = shared.to(list[dict[str, str]])
        busy = bank_loading & ours & (hits.length() == 0)
        none = empty_note
    grid = rx.cond(
        busy,
        _picker_note(f"Buscando {noun}…"),
        rx.cond(
            hits.length() > 0,
            rx.flex(
                rx.foreach(hits, lambda tile: _inspiration_hit_tile(tile, target, image)),
                wrap="wrap",
                spacing="2",
                max_height="18rem",
                overflow_y="auto",
                width="100%",
            ),
            none,
        ),
    )
    if not titled:
        return grid
    return rx.vstack(
        rx.text(noun.capitalize(), size="1", weight="medium", color=T.TEXT_MUTED),
        grid,
        spacing="1",
        width="100%",
        align_items="start",
    )


def _inspiration_search_body(target: str, image: bool | None) -> rx.Component:
    grids = (
        [
            _inspiration_hits(target, True, titled=True),
            _inspiration_hits(target, False, titled=True),
        ]
        if image is None
        else [_inspiration_hits(target, image)]
    )
    placeholder: rx.Var[str] | str = INSPIRATION_PLACEHOLDER
    loading: rx.Var[bool] = CreativeState.stock_any_loading
    disabled: rx.Var[bool] = ~CreativeState.stock_on
    error: rx.Var[str] = CreativeState.stock_error
    head: list[rx.Component] = []
    if target in _OWN_HITS_TARGETS:
        # UX review 2026-11-04: in a gallery only the picker that searches spins (D3),
        # the others wait without spinning; the box says what to look for there, a line
        # says what its grid is for (D5); the callout is only for a bank that is down
        # or an import that failed (D1)
        gallery = CreativeState.brief_kind == "carousel"
        placeholder = rx.cond(gallery, INSPIRATION_PLACEHOLDERS[target], INSPIRATION_PLACEHOLDER)
        loading = rx.cond(
            gallery,
            CreativeState.inspiration_searching_here == target,
            CreativeState.stock_any_loading,
        )
        disabled = ~CreativeState.stock_on | (gallery & CreativeState.stock_any_loading)
        error = rx.cond(gallery, CreativeState.inspiration_shared_error, CreativeState.stock_error)
        label = CreativeState.inspiration_picker_label[target].to(str)
        head = [
            rx.cond(
                label != "",
                rx.text(label, size="1", weight="medium", color=T.TEXT_MUTED),
            )
        ]
    return rx.vstack(
        rx.hstack(
            rx.input(
                rx.input.slot(rx.icon("search", size=T.ICON_SM)),
                # live test 2026-11-03: each slot's box has its own words
                value=CreativeState.inspiration_query_view[target].to(str),
                on_change=lambda value: CreativeState.set_inspiration_query(target, value),
                on_key_down=lambda key: CreativeState.inspiration_search_on_enter(target, key),
                placeholder=placeholder,
                max_length=100,
                size="2",
                flex="1",
                aria_label="Buscar inspiración",
            ),
            rx.button(
                "Buscar",
                size="2",
                loading=loading,
                disabled=disabled,
                on_click=CreativeState.search_inspiration(target),
            ),
            width="100%",
            spacing="2",
        ),
        rx.cond(error != "", callout(error, "warn")),
        *head,
        *grids,
        spacing="2",
        width="100%",
        align_items="start",
    )


#: m-24985141 (Deivid): a picker's sources, in this order — the same in the Clip's drawer
#: and in every slot's.
PICKER_TAB_LABELS = {
    "catalog": "Tus productos",
    "gallery": "Tu Galería",
    "upload": "Subir",
    "pieces": "Publicaciones",
    "inspiration": "Inspiración",
    "pinterest": "Pinterest",
}


#: The sources' menu (m-24985141, Deivid 2026-11-13, round 7): the kit's `lq-segmented`
#: (Radix segmented control + the «Liquid Glass: Radix skin»), icon and text.
#: `.q-source-seg` (assets/qualify.css) is its width rule: tracks sized to their content
#: and the row's width — never `min-width: max-content` — and an option not chosen shows
#: its icon only (its name in `aria-label` and `title`), so the five fit a 375 px phone
#: and the 512 px drawer whole: no sideways scroll, no cut label.
SOURCE_TABS_CLASS = "q-source-seg"
SOURCE_TAB_ICONS = {
    "catalog": "package",
    "gallery": "images",
    "upload": "upload",
    "pieces": "layout-grid",
    "inspiration": "sparkles",
    "pinterest": "pin",
}


def _source_tabs(
    items: list[str],
    value: rx.Var[str],
    on_change: object,
    control_id: str,
    *,
    upload_host: str = "",
) -> rx.Component:
    """The sources as the design system's segmented menu (`lq-segmented`) with an icon
    and its name; the chosen one shows both, the others their icon (`.q-source-seg`).
    Radix's radios: arrows move, `aria-checked`, the kit's focus ring; 44 px tall.
    `upload_host`: the always-mounted «Subir» zone (m-25017273) — a tap on «Subir» opens
    the file picker at once (`open_upload_picker_script`)."""
    from .picker_tabs import open_upload_picker_script

    return rx.box(
        rx.segmented_control.root(
            *(
                rx.segmented_control.item(
                    rx.icon(SOURCE_TAB_ICONS[v], size=16, aria_hidden="true"),
                    rx.el.span(PICKER_TAB_LABELS[v], class_name="q-source-seg__text"),
                    value=v,
                    min_height="44px",
                    aria_label=PICKER_TAB_LABELS[v],
                    title=PICKER_TAB_LABELS[v],
                    custom_attrs={"data-picker-tab": v},
                )
                for v in items
            ),
            value=value,
            on_change=on_change,
            size="2",
            aria_label="De dónde viene",
            class_name=SOURCE_TABS_CLASS,
        ),
        width="100%",
        min_width="0",
        id=control_id,
        on_mount=(
            rx.call_script(open_upload_picker_script(control_id, upload_host))
            if upload_host
            else None
        ),
    )


def _picker_tabs(target: str, tab: rx.Var[str], *, uploads: bool = True) -> rx.Component:
    """The slot's sources: «Tus productos · Tu Galería · Subir · Publicaciones ·
    Inspiración» (m-24985141) — Pinterest lives inside «Inspiración». A background or a
    motion reference is not a product: no «Tus productos» there."""
    items = [
        *(() if target in _NO_CATALOG_TARGETS else ("catalog",)),
        "gallery",
        *(("upload",) if uploads else ()),
        "pieces",
        *(("inspiration",) if target in _INSPIRATION_TARGETS else ()),
    ]
    return _source_tabs(
        items,
        tab,
        lambda value: CreativeState.set_picker_tab(target, value),
        f"picker-tabs-{target}",
        upload_host=upload_host_id(target) if uploads else "",
    )


def _pinterest_block(target: str) -> rx.Component:
    """Pinterest, inside «Inspiración» (m-24985141: five tabs, no sixth): a button that
    opens the boards here, and the boards."""
    from .pinterest_ui import pinterest_picker

    return rx.vstack(
        rx.button(
            rx.icon("pin", size=T.ICON_SM),
            "Buscar en Pinterest",
            variant="soft",
            color_scheme="gray",
            size="3",
            min_height="44px",
            on_click=CreativeState.open_pinterest(target),
        ),
        pinterest_picker(target),
        spacing="3",
        width="100%",
        align_items="start",
    )


def _with_pinterest(target: str, search: rx.Component) -> rx.Component:
    if target not in PINTEREST_IMAGE_TARGETS:
        return search
    return rx.vstack(search, _pinterest_block(target), spacing="4", width="100%")


def _pinterest_source_links(target: str) -> rx.Component:
    return rx.vstack(
        rx.foreach(
            CreativeState.picker_pinterest_sources[target],
            lambda source: rx.link(
                "Referencia de Pinterest ↗",
                href=source["url"],
                is_external=True,
                size="1",
            ),
        ),
        spacing="1",
        align_items="start",
        width="100%",
    )


def _upload_tab(target: str, tab: rx.Var[str], upload: rx.Component) -> rx.Component:
    """«Subir»'s drop zone, mounted whatever tab is open and shown only on «Subir»
    (m-25017273): its file input must exist at the very tap on «Subir», which opens the
    picker at once (`open_upload_picker_script`) — no second tap on the zone."""
    return rx.box(
        upload,
        id=upload_host_id(target),
        display=rx.cond(tab == "upload", "block", "none"),
        width="100%",
    )


def _product_files(tiles: list[rx.Component], has: rx.Var[bool], noun: str) -> rx.Component:
    """Under «Tus productos»: the chosen product's own files, to tick into the slot."""
    return rx.cond(
        CreativeState.selected_product_id != "",
        rx.vstack(
            rx.text(
                "Fotos y videos de " + CreativeState.brief_product_ref,
                size="2",
                weight="medium",
            ),
            rx.cond(
                has,
                rx.flex(*tiles, wrap="wrap", spacing="2"),
                _picker_note(f"El producto que elegiste no tiene {noun}."),
            ),
            spacing="2",
            width="100%",
            align_items="start",
        ),
    )


def _products_tab(files: rx.Component | None = None) -> rx.Component:
    """«Tus productos» (m-24985141): a tap makes it THE product of the publication — its
    name and its real photos go in —, one at a time, changed or taken out here. With no
    product the list comes first; with one, its photos for this slot come first (`files`)
    and the list to change it after (round 11)."""
    chosen = CreativeState.selected_product_id != ""
    status = rx.cond(
        chosen,
        rx.hstack(
            rx.icon("circle-check", size=T.ICON_SM, color=T.tone_color("accent", 11)),
            rx.text(
                "Producto de la publicación: ",
                rx.text.strong(CreativeState.brief_product_ref),
                size="2",
                flex="1",
                min_width="0",
                overflow_wrap="anywhere",
            ),
            rx.button(
                "Quitar el producto",
                variant="ghost",
                color_scheme="gray",
                size="3",
                min_height="44px",
                on_click=CreativeState.remove_catalog_product,
            ),
            align="center",
            width="100%",
            flex_wrap="wrap",
            spacing="2",
        ),
        rx.text(
            "Es opcional: sin producto, la publicación se hace con tu marca.",
            size="1",
            color=T.TEXT_MUTED,
        ),
    )
    add = button_link(
        rx.icon("plus", size=T.ICON_SM),
        ADD_PRODUCT_LABEL,
        variant="ghost",
        size="3",
        min_height="44px",
        href=new_product_href(CREATE_RETURN_PATH),
    )
    files = files if files is not None else rx.fragment()
    return rx.cond(
        chosen,
        rx.vstack(
            files,
            status,
            _product_change_note(),
            rx.text("Cambiar de producto", size="2", weight="medium"),
            _catalog_product_grid(),
            add,
            spacing="3",
            width="100%",
            align_items="start",
        ),
        rx.vstack(
            # Deivid 2026-11-13: choosing the product is the first thing the drawer shows
            _catalog_product_grid(),
            status,
            _product_change_note(),
            add,
            spacing="3",
            width="100%",
            align_items="start",
        ),
    )


def _inline_product_files(files: rx.Component) -> rx.Component:
    """«Tus productos» in a part's sheet: the chosen product's files only, and where to
    change it — the side panel (never here: it would close the sheet)."""
    return rx.vstack(
        files,
        rx.text(
            rx.cond(
                CreativeState.selected_product_id != "",
                rx.fragment(
                    "Producto de la publicación: ",
                    rx.text.strong(CreativeState.brief_product_ref),
                    ". Para cambiarlo, toca «Cambiar» en el panel.",
                ),
                "Elige el producto de tu publicación en el panel, en «Producto».",
            ),
            size="2",
            color=T.TEXT_MUTED,
        ),
        spacing="3",
        width="100%",
        align_items="start",
    )


def _product_change_note() -> rx.Component:
    """After a product change: which photos left the references, and what of the new
    one did not fit (m-24985141)."""
    return rx.fragment(
        rx.cond(
            CreativeState.product_change_note != "",
            rx.box(
                callout(CreativeState.product_change_note, "info"),
                role="status",
                width="100%",
            ),
        ),
        rx.cond(
            CreativeState.product_seed_note != "",
            rx.box(
                callout(CreativeState.product_seed_note, "warn"),
                role="status",
                width="100%",
            ),
        ),
    )


def _product_confirm_dialog() -> rx.Component:
    """«¿Cambiar el producto?» — a video's parts are planned, and a new product makes
    them again (review 2026-11-13). The system's alert dialog: «Dejar como está» first
    and on Esc, the verb second."""
    return rx.alert_dialog.root(
        rx.alert_dialog.content(
            rx.alert_dialog.title(
                rx.cond(
                    CreativeState.product_confirm_removes,
                    "¿Quitar el producto?",
                    "¿Cambiar el producto?",
                ),
                size="4",
            ),
            rx.alert_dialog.description(
                rx.cond(
                    CreativeState.product_confirm_removes,
                    "Las partes de tu video se borran y las vuelves a pedir sin producto.",
                    "Las partes de tu video se borran y las vuelves a pedir con el producto nuevo.",
                ),
                size="2",
            ),
            rx.flex(
                rx.alert_dialog.cancel(
                    rx.button(
                        "Dejar como está",
                        variant="soft",
                        color_scheme="gray",
                        size="3",
                        min_height="44px",
                    ),
                ),
                rx.alert_dialog.action(
                    rx.button(
                        rx.cond(
                            CreativeState.product_confirm_removes,
                            "Quitar producto",
                            "Cambiar producto",
                        ),
                        size="3",
                        min_height="44px",
                        on_click=CreativeState.confirm_product_change,
                    ),
                ),
                gap="0.75rem",
                justify="end",
                wrap="wrap",
                margin_top="1rem",
            ),
            max_width="28rem",
        ),
        open=CreativeState.product_confirm != "",
        on_open_change=CreativeState.set_product_confirm_open,
    )


def media_picker_inline(
    target: str, upload: rx.Component, *, media_type: str = "image", uploads: bool = True
) -> rx.Component:
    """A slot's selector IN LINE — what the media drawer shows, and what a sheet that is
    already a drawer (UI-4's part sheet) embeds instead of opening a second one (one
    drawer at a time, never nested). «Tu Galería» then carries its own «Agregar»."""
    return _media_picker(target, upload, media_type=media_type, uploads=uploads, inline=True)


def _media_picker(
    target: str,
    upload: rx.Component,
    *,
    media_type: str = "image",
    uploads: bool = True,
    inline: bool = False,
) -> rx.Component:
    """A slot's sources (m-24985141): «Tus productos» (choose THE product; its files
    for this slot under it), «Tu Galería» (the business's and the products' photos and
    videos, added with «Agregar»), an upload (`upload`), the brand's pieces, inspiration
    to search where the licence lets stock go, Pinterest where it applies. A tile is
    ticked while the slot holds it; a click puts it in or takes it out
    (`CreativeState.pick_media`). `inline`: not inside the media drawer (the Galería's
    «Agregar» goes with it)."""
    from .gen_gallery_pick_page import gallery_tab

    image = media_type == "image"
    tab = CreativeState.picker_tab_view[target].to(str)
    if not uploads:
        # no «Subir» tab here: a slot that would open on it opens on «Tus productos»
        tab = rx.cond(tab == "upload", "catalog", tab).to(str)
    held = CreativeState.picker_selected[target].to(list[str])
    icon = "image" if image else "film"
    noun = "fotos" if image else "videos"
    catalog = CreativeState.product_photo_keys if image else CreativeState.product_video_keys
    pieces = CreativeState.piece_images if image else CreativeState.piece_videos

    product_tiles = [
        rx.foreach(
            catalog,
            lambda key: _catalog_picker_tile(
                key, held.contains(key), CreativeState.pick_media(target, "catalog", key), image
            ),
        )
    ]
    files = _product_files(product_tiles, catalog.length() > 0, noun)
    # review 2026-11-13 (blocker): in a part's sheet, «Tus productos» only shows the
    # chosen product's files — changing THE product there would close the sheet and lose
    # the draft (or a plan made without a reel)
    catalog_tab = _inline_product_files(files) if inline else _products_tab(files)
    pieces_tab = rx.cond(
        CreativeState.pieces_loading,
        _picker_note("Cargando tus publicaciones…"),
        rx.cond(
            pieces.length() > 0,
            rx.flex(
                rx.foreach(
                    pieces,
                    lambda item: _picker_tile(
                        BACKEND_BASE + item["view"],
                        item["view"] != "",
                        held.contains(item["key"]),
                        CreativeState.pick_media(target, "pieces", item["key"]),
                        icon,
                        item["label"],
                        kind=item["kind"].to(str),
                    ),
                ),
                wrap="wrap",
                spacing="2",
                max_height="18rem",
                overflow_y="auto",
                width="100%",
            ),
            _picker_note(f"Aún no tienes publicaciones con {noun}."),
        ),
    )
    searchable = target in _INSPIRATION_TARGETS
    return rx.vstack(
        _picker_tabs(target, tab, uploads=uploads),
        rx.match(
            tab,
            ("catalog", catalog_tab),
            ("gallery", gallery_tab(inline=target if inline else "")),
            (
                "inspiration",
                _with_pinterest(target, _inspiration_search(target, image))
                if searchable
                else rx.fragment(),
            ),
            ("pieces", pieces_tab),
            rx.fragment() if uploads else catalog_tab,
        ),
        _upload_tab(target, tab, upload) if uploads else rx.fragment(),
        _pinterest_source_links(target) if image else rx.fragment(),
        spacing="2",
        width="100%",
        align_items="start",
    )


def _mixed_media_picker(target: str, upload: rx.Component) -> rx.Component:
    """A mixed slot's sources (§ request 2026-10-20: «cuando se quiera un video se junten
    … videos e imágenes»): the same tabs as `_media_picker`, each showing the images AND
    the videos it has. A click sends the file to the slot of its type
    (`CreativeState.pick_mixed_media`)."""
    from .gen_gallery_pick_page import gallery_tab

    tab = CreativeState.picker_tab_view[target].to(str)
    held = CreativeState.picker_selected[target].to(list[str])

    def pick(source: str, key: rx.Var[str], media: str) -> object:
        return CreativeState.pick_mixed_media(target, source, key, media)

    def tiles(*groups: rx.Component) -> rx.Component:
        return rx.flex(
            *groups,
            wrap="wrap",
            spacing="2",
            max_height="18rem",
            overflow_y="auto",
            width="100%",
        )

    photos, videos = CreativeState.product_photo_keys, CreativeState.product_video_keys
    product_tiles = [
        rx.foreach(
            photos,
            lambda key: _catalog_picker_tile(
                key, held.contains(key), pick("catalog", key, "image"), True
            ),
        ),
        rx.foreach(
            videos,
            lambda key: _catalog_picker_tile(
                key, held.contains(key), pick("catalog", key, "video"), False
            ),
        ),
    ]
    catalog_tab = _products_tab(
        _product_files(product_tiles, (photos.length() + videos.length()) > 0, "fotos ni videos")
    )

    def piece(item: rx.Var[dict[str, str]], media: str) -> rx.Component:
        return _picker_tile(
            BACKEND_BASE + item["view"],
            item["view"] != "",
            held.contains(item["key"]),
            pick("pieces", item["key"], media),
            "image" if media == "image" else "film",
            item["label"],
            kind=item["kind"].to(str),
        )

    piece_images, piece_videos = CreativeState.piece_images, CreativeState.piece_videos
    pieces_tab = rx.cond(
        CreativeState.pieces_loading,
        _picker_note("Cargando tus publicaciones…"),
        rx.cond(
            (piece_images.length() + piece_videos.length()) > 0,
            tiles(
                rx.foreach(piece_images, lambda item: piece(item, "image")),
                rx.foreach(piece_videos, lambda item: piece(item, "video")),
            ),
            _picker_note("Aún no tienes publicaciones con fotos o videos."),
        ),
    )
    return rx.vstack(
        _picker_tabs(target, tab),
        rx.match(
            tab,
            ("catalog", catalog_tab),
            ("gallery", gallery_tab()),
            ("inspiration", _with_pinterest(target, _inspiration_search(target, None))),
            ("pieces", pieces_tab),
            rx.fragment(),
        ),
        _upload_tab(target, tab, upload),
        _pinterest_source_links(target),
        spacing="2",
        width="100%",
        align_items="start",
    )


_CLIP_IMAGE_ACCEPT = {"image/*": [".png", ".jpg", ".jpeg", ".webp"]}
_CLIP_VIDEO_ACCEPT = {"video/mp4": [".mp4"], "video/quicktime": [".mov"]}
_CLIP_AUDIO_ACCEPT = {"audio/mpeg": [".mp3"], "audio/wav": [".wav"]}
_CLIP_MAX_BYTES = 200 * 1024 * 1024


def _clip_drop(
    upload_id: str,
    label: str,
    hint: str,
    accept: dict,
    handler: object,
    *,
    max_files: int,
    on_rejected: object = None,
) -> rx.Component:
    """A compact drop zone for one kind of clip input. `on_rejected`: what the browser
    refused (over 200 MB, another type) is said, never dropped in silence."""
    return dropzone(
        rx.vstack(
            rx.icon("upload", size=T.ICON_MD, color=T.TEXT_FAINT),
            rx.text(label, size="1", weight="medium", text_align="center"),
            rx.text(hint, size="1", color=T.TEXT_MUTED, text_align="center"),
            align="center",
            spacing="1",
        ),
        upload_id=upload_id,
        accept=accept,
        max_files=max_files,
        multiple=max_files != 1,  # 0 = no cap: several files (re-review)
        max_size=_CLIP_MAX_BYTES,
        on_drop=handler(rx.upload_files(upload_id=upload_id)),  # type: ignore[operator]
        **({"on_drop_rejected": on_rejected} if on_rejected is not None else {}),
        variant="compact",
        width="100%",
    )


def _clip_thumb(key: rx.Var[str], *, size: str = "4.5rem") -> rx.Component:
    return media_thumb(_key_src(key), size=size, icon="image", has=_key_has(key))


def _video_thumb(src: rx.Var[str], *, size: str = "4.5rem", mark: bool = True) -> rx.Component:
    """A video's small preview (§ request 2026-10-15): its first frame in the thumb
    frame, with the play mark (`mark`; a picker tile has the round play instead) — only
    the metadata is fetched, never the whole file."""
    return rx.box(
        rx.el.video(
            src=src + "#t=0.1",
            muted=True,
            preload="metadata",
            plays_inline=True,
            aria_hidden="true",
        ),
        *(
            [
                rx.box(
                    rx.icon("play", size=12),
                    class_name="q-cr-mark",
                    bottom="0.2rem",
                    right="0.2rem",
                    padding="0.15rem",
                )
            ]
            if mark
            else []
        ),
        class_name="q-thumb q-cr-video-thumb",
        width=size,
        height=size,
        min_width=size,
    )


def _preview_thumb(key: rx.Var[str], on_remove: object, label: str) -> rx.Component:
    """A picture the piece holds, with its ✕ — the previews of the clip, the products
    and the background (§ request 2026-10-14)."""
    return _removable(_clip_thumb(key, size="5rem"), on_remove, label)


def _removable(picture: rx.Component, on_remove: object, label: str) -> rx.Component:
    """A thumbnail with its ✕ in the corner."""
    return rx.box(
        picture,
        rx.icon_button(
            rx.icon("trash-2", size=13),
            size="1",
            variant="solid",
            color_scheme="gray",
            high_contrast=True,
            radius="full",
            aria_label=label,
            title=label,
            on_click=on_remove,
            position="absolute",
            top="0.25rem",
            right="0.25rem",
        ),
        position="relative",
        flex_shrink="0",
    )


def _clip_role_select(
    key: rx.Var[str], role: rx.Var[str], on_change: object = None
) -> rx.Component:
    """What a clip image is for (§ 2026-10-14: the prompt names it so) — «Producto»,
    «Fondo» or «Estilo», kept in `clip_images[].role`. The strip's selector, and (UI-3
    round 9) the one under each held image in «Imágenes» while a reel's parts show."""
    return rx.select.root(
        rx.select.trigger(width="100%", min_height="44px", aria_label="Para qué es esta foto"),
        rx.select.content(
            rx.select.item("Producto", value="product"),
            # m-24985141 round 13 (Deivid): the label says what it is — the role
            # stored stays `place` (saved drafts, prompts)
            rx.select.item("Fondo", value="place"),
            rx.select.item("Estilo", value="style"),
        ),
        value=role,
        on_change=(
            on_change
            if on_change is not None
            else lambda value: CreativeState.set_clip_image_role(key, value)
        ),
        size="1",
    )


def _clip_strip_item(item: rx.Var[dict[str, str]], index: rx.Var[int]) -> rx.Component:
    """One file of the clip — an image or a video — dragged into its place (§ requests
    2026-10-14/19: «según el orden sea el clip inicial/final», videos included): the
    first opens the clip, the last closes it — marked on the picture; an image between
    says what it is for, a video between lends its movement."""
    key = item["key"]
    video = item["kind"] == "video"
    first = CreativeState.clip_first_frame_key == key
    last = CreativeState.clip_last_frame_key == key
    picture = rx.cond(
        video,
        _removable(
            rx.cond(
                CreativeState.piece_views.contains(key),
                _slide_thumb(
                    CreativeState.piece_views[key].to(str), rx.Var.create("video"), "5rem"
                ),
                _video_thumb(rx.get_upload_url(key), size="5rem"),
            ),
            CreativeState.remove_clip_video(key),
            "Quitar video",
        ),
        _preview_thumb(key, CreativeState.remove_clip_image(key), "Quitar foto"),
    )
    return _SlideCard.create(
        rx.box(
            picture,
            rx.cond(
                first | last,
                _strip_badge(
                    rx.text(rx.cond(first, "Inicio", "Final"), size="1", weight="bold"),
                    bottom="0.3rem",
                    left="0.3rem",
                ),
            ),
            position="relative",
        ),
        rx.cond(
            first | last,
            rx.text(
                # ED-05: on «Arma tu video» it is «tu video»; with the switch off, as before
                rx.cond(
                    CreativeState.clip_editor_shown,
                    rx.cond(first, clip_editor_vm.STRIP_OPENS, clip_editor_vm.STRIP_CLOSES),
                    rx.cond(first, "Abre el clip", "Cierra el clip"),
                ),
                size="1",
                color=T.TEXT_MUTED,
                text_align="center",
            ),
            rx.cond(
                video,
                rx.text("Movimiento", size="1", color=T.TEXT_MUTED, text_align="center"),
                # round 12: what an image is for is chosen in the gallery above
                rx.fragment(),
            ),
        ),
        # ED-05: a second video only guides the movement (only on «Arma tu video»)
        rx.cond(
            CreativeState.clip_strip_motion_keys.contains(key),
            rx.text(clip_editor_vm.SECOND_VIDEO_NOTE, size="1", color=T.TEXT_MUTED),
        ),
        on_drag_start=CreativeState.start_clip_image_drag(index),
        on_drop=CreativeState.drop_clip_image(index),
        custom_attrs={
            "data-slide-group": "clip",
            "data-slide-key": key,
            "aria-label": rx.cond(video, "Video ", "Foto ") + (index + 1).to(str) + " del clip",
        },
        display="flex",
        flex_direction="column",
        align_items="center",
        gap="0.25rem",
        width="6.5rem",
        class_name="q-cr-slide--drag",
    )


def _clip_block(title: str, hint: str, *body: rx.Component) -> rx.Component:
    return rx.vstack(
        _field_label(title, hint),
        *body,
        spacing="2",
        width="100%",
        align_items="start",
    )


def _clip_references_view() -> rx.Component:
    """The clip's «Qué mostrar» (UI-3, Deivid 2026-11-09): «Orden del clip» first (a reel's parts,
    or the strip of files without a plan), the reel's own text choice, then «Referencias
    (opcional)» — ONE gallery of every image, video and audio, one drop zone and «Elegir
    de tus fotos y videos» — and the brand's resources."""
    return rx.vstack(
        # «Orden del clip»: a reel's parts (UI-3) or, without a plan, the strip of files —
        # same component, events and drag as before; the role is set in the gallery
        rx.cond(
            CreativeState.reel_plan_shown,
            _clip_parts_block(),
            rx.cond(
                CreativeState.clip_strip.length() > 0,
                _clip_block(
                    "Orden del clip",
                    "Arrastra las fotos y los videos para ordenarlos: el primero abre el clip y "
                    "el último lo cierra (de un video se toma su primer o su último fotograma). "
                    "Son los mismos de abajo.",
                    rx.flex(
                        rx.foreach(CreativeState.clip_strip, _clip_strip_item),
                        _script_on_mount(_SLIDE_DRAG_JS),
                        spacing="3",
                        wrap="wrap",
                    ),
                    # review 2026-10-20: what sits between the first and the last file is a
                    # reference — only the advanced video model takes it
                    rx.cond(
                        CreativeState.clip_strip.length() > 2,
                        callout(CLIP_MIDDLE_NOTE, "info"),
                    ),
                ),
            ),
        ),
        # m-24820842: the reel's own text choice — right under «Orden del clip»: it acts on
        # the reel, like the parts
        rx.cond(CreativeState.clip_is_reel_replica, _replica_brand_text()),
        rx.vstack(
            rx.vstack(
                rx.heading(clip_gallery_vm.TITLE, size="4", as_="h3"),
                rx.text(clip_gallery_vm.HINT, size="1", color=T.TEXT_MUTED),
                spacing="0",
                align_items="start",
            ),
            _clip_gallery(),
            spacing="3",
            width="100%",
            align_items="start",
        ),
        _brand_resources(),
        _upload_error(),
        # m-24921079: «¿Quieres un video más largo? Armar mi video por partes» — under what
        # «Qué mostrar» of a Clip shows today, only while no plan is on screen
        rx.cond(CreativeState.parts_start_shown, parts_start_card()),
        spacing="5",
        width="100%",
        align_items="start",
    )


#: The gallery's tile side (the strip's item width).
_GALLERY_TILE = "6.5rem"


def _gallery_picture(picture: rx.Component, on_remove: rx.event.EventSpec) -> rx.Component:
    return rx.box(
        picture,
        _small_remove(on_remove, "Quitar"),
        position="relative",
        width=_GALLERY_TILE,
        height=_GALLERY_TILE,
        overflow="hidden",
        border_radius=T.RADIUS_CONTROL,
    )


def _image_tile(tile: rx.Var) -> rx.Component:
    """A photo with its small ✕ and «Producto / Fondo / Estilo» — the one place its role
    is chosen (`clip_images[].role`, what the strip used)."""
    key = tile["key"]
    return rx.vstack(
        _gallery_picture(
            _clip_thumb(key, size=_GALLERY_TILE), CreativeState.remove_clip_image(key)
        ),
        _clip_role_select(key, tile["role"]),
        spacing="1",
        width=_GALLERY_TILE,
        align_items="stretch",
    )


def _video_tile(tile: rx.Var) -> rx.Component:
    """A video of the owner's (never the reel's original), its ✕ and «Movimiento»."""
    key = tile["key"]
    return rx.vstack(
        _gallery_picture(
            rx.cond(
                CreativeState.piece_views.contains(key),
                _slide_thumb(
                    CreativeState.piece_views[key].to(str), rx.Var.create("video"), _GALLERY_TILE
                ),
                _video_thumb(rx.get_upload_url(key), size=_GALLERY_TILE),
            ),
            CreativeState.remove_clip_video(key),
        ),
        rx.text(
            # ED-05 (m-25026630): on «Arma tu video» the video the editor plays and cuts is
            # «Tu video», not a motion reference
            rx.cond(
                CreativeState.clip_editor_shown & (key == CreativeState.clip_edit_video_key),
                clip_editor_vm.OWN_VIDEO_TAG,
                clip_gallery_vm.VIDEO_TAG,
            ),
            size="1",
            color=T.TEXT_MUTED,
            text_align="center",
        ),
        spacing="1",
        width=_GALLERY_TILE,
        align_items="center",
    )


def _audio_tile(tile: rx.Var) -> rx.Component:
    """An audio as a square like the others: a neutral ground, the music icon, its name
    on one line (whole in `title` and the label: the cut hides the extension), «Música»."""
    key = tile["key"]
    return rx.vstack(
        _gallery_picture(
            rx.box(
                rx.center(
                    rx.icon("music", size=T.ICON_LG, color=T.TEXT_MUTED),
                    width="100%",
                    height="100%",
                    aria_hidden="true",
                ),
                _strip_badge(
                    rx.text(tile["name"], size="1", truncate=True),
                    bottom="0.3rem",
                    left="0.3rem",
                    right="0.3rem",
                ),
                position="relative",
                width="100%",
                height="100%",
                background=T.SURFACE_BG_RAISED,
            ),
            CreativeState.remove_clip_audio(key),
        ),
        rx.text(clip_gallery_vm.AUDIO_TAG, size="1", color=T.TEXT_MUTED, text_align="center"),
        spacing="1",
        width=_GALLERY_TILE,
        align_items="center",
        role="group",
        title=tile["name"],
        aria_label=tile["name"],
    )


def _ref_tile(tile: rx.Var) -> rx.Component:
    """One chosen reference in the grid, drawn by its kind."""
    return rx.match(
        tile["kind"],
        (clip_gallery_vm.IMAGE, _image_tile(tile)),
        (clip_gallery_vm.VIDEO, _video_tile(tile)),
        _audio_tile(tile),
    )


def _ref_note(text: rx.Var[str]) -> rx.Component:
    """What could not be added; a file name has no spaces, so it breaks anywhere rather
    than scroll sideways at 375 px."""
    return rx.cond(
        text != "",
        rx.box(
            callout(text, "warn"),
            style={"& *": {"overflow_wrap": "anywhere"}},
            width="100%",
            min_width="0",
        ),
    )


def _ref_upload(kind: str, upload_id: str, accept: dict, handler: object) -> rx.Component:
    """A category's «Subir …» at the end of its picker: takes only that kind (its own
    handler, and what the browser refuses is said) — or, when the category is full,
    what to do instead. No `max_files`: the handler says what did not fit."""
    full = CreativeState.clip_full_notes[kind].to(str)
    return rx.cond(
        full != "",
        _picker_note(full),
        dropzone(
            rx.button(
                rx.icon("upload", size=T.ICON_MD),
                clip_gallery_vm.UPLOAD_LABELS[kind],
                variant="soft",
                size="3",
                min_height="44px",
            ),
            upload_id=upload_id,
            accept=accept,
            max_files=0,
            multiple=True,
            max_size=_CLIP_MAX_BYTES,
            on_drop=handler(rx.upload_files(upload_id=upload_id)),  # type: ignore[operator]
            on_drop_rejected=lambda rejected: CreativeState.clip_files_rejected(kind, rejected),
            variant="bare",
        ),
    )


def _clip_upload_tab() -> rx.Component:
    """The Clip drawer's «Subir»: one place per kind — photos, videos, music — each with
    what it takes, «Subir …», and what it could not take. With the owner's photos or
    videos on the timeline (`clip_edit_local`) the music is not offered: the video made
    from them is silent, and an audio would block «Crear» (B6 UX review)."""
    image, video, audio = clip_gallery_vm.IMAGE, clip_gallery_vm.VIDEO, clip_gallery_vm.AUDIO
    uploads = {
        image: _ref_upload(
            image, "clip_images", _CLIP_IMAGE_ACCEPT, CreativeState.handle_clip_image_uploads
        ),
        video: _ref_upload(
            video, "clip_videos", _CLIP_VIDEO_ACCEPT, CreativeState.handle_clip_video_uploads
        ),
        audio: _ref_upload(
            audio, "clip_audios", _CLIP_AUDIO_ACCEPT, CreativeState.handle_clip_audio_uploads
        ),
    }

    def place(kind: str) -> rx.Component:
        return rx.vstack(
            rx.text(clip_gallery_vm.SECTION_TITLES[kind], size="2", weight="medium"),
            rx.text(clip_gallery_vm.SECTION_HINTS[kind], size="1", color=T.TEXT_MUTED),
            uploads[kind],
            _ref_note(CreativeState.clip_notes[kind].to(str)),
            spacing="2",
            width="100%",
            align_items="start",
        )

    return rx.vstack(
        *(
            place(kind) if kind != audio else rx.cond(~CreativeState.clip_edit_local, place(kind))
            for kind in clip_gallery_vm.KINDS
        ),
        rx.cond(
            ~CreativeState.clip_edit_local,
            rx.text(clip_gallery_vm.AUDIO_SOURCE_NOTE, size="1", color=T.TEXT_MUTED),
        ),
        spacing="5",
        width="100%",
        align_items="start",
    )


def _clip_pieces_tab(*, refs: bool = False) -> rx.Component:
    """The Clip drawer's «Publicaciones»: the brand's pieces, ONE tile per publication
    (ED-10, Deivid 2026-11-17: «cuando selecciona una galería solo trae una imagen, no
    todo su contenido») — a gallery shows its cover and its number of files, and a tap
    puts all of them in the Clip's media in their order (or, all in, takes them out).

    m-25143472 `refs`: «Mostrar a la IA»'s «De tus publicaciones» — only the kind shown,
    and a carousel OPENS under its tile to choose its photos one by one (P4=A), each with
    its number."""
    if refs:
        return _clip_ref_pieces()
    tiles = CreativeState.clip_piece_tiles

    def tile(item: rx.Var[dict[str, str]]) -> rx.Component:
        return _picker_tile(
            BACKEND_BASE + item["view"],
            item["view"] != "",
            item["held"] == "1",
            CreativeState.pick_clip_piece(item["piece"]),
            "image",  # no picture yet: the corner chip still says what it is
            item["label"],
            kind=item["kind"].to(str),
            count=item["count"].to(str),
        )

    return rx.cond(
        CreativeState.pieces_loading,
        _picker_note("Cargando tus publicaciones…"),
        rx.cond(
            tiles.length() > 0,
            rx.flex(
                rx.foreach(tiles, tile),
                wrap="wrap",
                spacing="2",
                width="100%",
            ),
            _picker_note("Aún no tienes publicaciones con fotos o videos."),
        ),
    )


def _clip_ref_pieces() -> rx.Component:
    """m-25143472: «De tus publicaciones» in «Mostrar a la IA» (P4=A): a publication of
    one file is chosen on the tap; a carousel opens below to choose its photos."""
    tiles = CreativeState.clip_ref_piece_tiles
    numbers = CreativeState.clip_ref_numbers
    photo = CreativeState.clip_ref_kind == "photo"

    def tile(item: rx.Var[dict[str, str]]) -> rx.Component:
        carousel = item["carousel"] == "1"
        # a single file wears its number; a carousel is chosen only when it holds one
        number = rx.cond(
            ~carousel & numbers.contains(item["key"]), numbers[item["key"]].to(str), ""
        ).to(str)
        return _picker_tile(
            BACKEND_BASE + item["view"],
            item["view"] != "",
            item["chosen"] != "0",
            CreativeState.pick_clip_ref_piece(item["piece"]),
            "image",
            item["label"],
            kind=rx.cond(carousel, "gallery", rx.cond(photo, "image", "video")).to(str),
            count=rx.cond(carousel, item["count"], "").to(str),
            number=number,
            # UX review: a carousel opens under its tile
            aria_expanded=rx.cond(
                carousel,
                rx.cond(CreativeState.clip_ref_piece_open == item["piece"], "true", "false"),
                None,
            ),
        )

    def slide(item: rx.Var[dict[str, str]]) -> rx.Component:
        chosen = numbers.contains(item["key"])
        held = CreativeState.clip_ref_held.contains(item["key"])
        return rx.el.button(
            media_thumb(BACKEND_BASE + item["view"], size="4.5rem", alt=""),
            rx.cond(chosen, choice_card_number(numbers[item["key"]].to(str))),
            rx.cond(held, rx.text(clip_refs_vm.ALREADY_HERE, size="1", color=T.TEXT_MUTED)),
            type="button",
            class_name=rx.cond(
                chosen, "q-ref-slide q-choice-card q-choice-card--on", "q-ref-slide q-choice-card"
            ),
            padding="0.3rem",
            aria_pressed=rx.cond(chosen, "true", "false"),
            aria_disabled=rx.cond((~chosen & CreativeState.clip_ref_full) | held, "true", "false"),
            aria_label=rx.cond(
                chosen,
                "Foto " + item["n"].to(str) + ", elegida, número " + numbers[item["key"]].to(str),
                "Foto " + item["n"].to(str) + rx.cond(held, clip_refs_vm.ALREADY_HERE_NAME, ""),
            ),
            on_click=CreativeState.pick_clip_ref_piece_file(item["key"]),
        )

    carousel = rx.cond(
        CreativeState.clip_ref_piece_files.length() > 0,
        rx.vstack(
            rx.text(CreativeState.clip_ref_piece_title, size="2", weight="medium"),
            _picker_note(clip_refs_vm.CAROUSEL_HELP),
            rx.flex(
                rx.foreach(CreativeState.clip_ref_piece_files, slide),
                wrap="wrap",
                spacing="2",
                width="100%",
            ),
            spacing="2",
            width="100%",
            align_items="start",
        ),
    )
    return rx.cond(
        CreativeState.pieces_loading,
        _picker_note("Cargando tus publicaciones…"),
        rx.cond(
            tiles.length() > 0,
            rx.vstack(
                _picker_note(
                    rx.cond(
                        photo,
                        clip_refs_vm.PIECES_NOTES["photo"],
                        clip_refs_vm.PIECES_NOTES["video"],
                    )
                ),
                rx.flex(rx.foreach(tiles, tile), wrap="wrap", spacing="2", width="100%"),
                carousel,
                spacing="2",
                width="100%",
                align_items="start",
            ),
            _picker_note(
                rx.cond(
                    photo, clip_refs_vm.PIECES_EMPTY["photo"], clip_refs_vm.PIECES_EMPTY["video"]
                )
            ),
        ),
    )


def _clip_inspiration_tab() -> rx.Component:
    """The Clip drawer's «Inspiración»: the banks' photos and videos (no people; videos
    up to 15 s), and Pinterest for a photo of style."""

    return rx.vstack(
        rx.text("Fotos", size="2", weight="medium"),
        _inspiration_search("clip_images", True),
        rx.text("Videos", size="2", weight="medium"),
        _inspiration_search("clip_videos", False),
        _pinterest_block("clip_images"),
        _pinterest_source_links("clip_images"),
        spacing="3",
        width="100%",
        align_items="start",
    )


def _clip_drawer_body(*, inline: bool = False) -> rx.Component:
    """The Clip's selector in the drawer (m-24985141, Deivid: «todo integrado junto a
    elegir fotos, videos o audios»): «Tus productos · Tu Galería · Subir · Publicaciones
    · Inspiración». The same for a video in parts — nothing here is about parts.
    `inline`: inside «Arma tu video»'s own side panel (no drawer foot there: «Tu Galería»
    carries its «Agregar» under its tiles)."""
    from .gen_gallery_pick_page import gallery_tab

    held_images = CreativeState.picker_selected["clip_images"].to(list[str])
    held_videos = CreativeState.picker_selected["clip_videos"].to(list[str])
    photos, videos = CreativeState.product_photo_keys, CreativeState.product_video_keys
    product_tiles = [
        rx.foreach(
            photos,
            lambda key: _catalog_picker_tile(
                key,
                held_images.contains(key),
                CreativeState.pick_media("clip_images", "catalog", key),
                True,
            ),
        ),
        rx.foreach(
            videos,
            lambda key: _catalog_picker_tile(
                key,
                held_videos.contains(key),
                CreativeState.pick_media("clip_videos", "catalog", key),
                False,
            ),
        ),
    ]

    def tabs(items: list[str]) -> rx.Component:
        return _source_tabs(
            items,
            CreativeState.clip_source_tab_shown,
            CreativeState.set_clip_source_tab,
            "clip-source-tabs",
        )

    return rx.vstack(
        # B6 UX review: with the owner's photos or videos on the timeline the video is
        # made from them only — «Inspiración» is not offered (it would block «Crear»)
        # m-25143472 (P6=A): with AI parts neither — they go to «Mostrar a la IA»
        rx.cond(
            CreativeState.clip_edit_local | CreativeState.clip_media_to_refs,
            tabs([tab for tab in CLIP_SOURCE_TABS if tab != "inspiration"]),
            tabs(list(CLIP_SOURCE_TABS)),
        ),
        rx.match(
            CreativeState.clip_source_tab_shown,
            (
                "catalog",
                _products_tab(
                    _product_files(
                        product_tiles,
                        (photos.length() + videos.length()) > 0,
                        "fotos ni videos",
                    )
                ),
            ),
            ("gallery", gallery_tab(inline=MEDIA_DRAWER_CLIP if inline else "")),
            ("upload", _clip_upload_tab()),
            ("pieces", _clip_pieces_tab()),
            _clip_inspiration_tab(),
        ),
        # m-25143472 (P6=A): the box at the end that leads to «Mostrar a la IA»
        *([_clip_media_to_refs()] if inline else []),
        spacing="4",
        width="100%",
        align_items="start",
        padding_bottom="1rem",
    )


def _clip_media_to_refs() -> rx.Component:
    """P6=A: with AI parts, Inspiración and Pinterest are not offered in «Foto o video»;
    this box says where they are and opens «Mostrar a la IA» on «Foto» with «Inspiración
    gratis» open."""
    return rx.cond(
        CreativeState.clip_media_to_refs,
        card(
            rx.vstack(
                rx.text(clip_refs_vm.MEDIA_TO_REFS, size="2"),
                rx.button(
                    rx.icon(T.AI_ICON, size=T.ICON_SM, aria_hidden="true"),
                    clip_refs_vm.MEDIA_TO_REFS_BUTTON,
                    type="button",
                    variant="surface",
                    min_height="44px",
                    on_click=CreativeState.open_clip_refs_inspiration,
                ),
                spacing="2",
                align_items="start",
            ),
            width="100%",
        ),
    )


#: Each slot's selector in the drawer: its upload is the slot's own (the same handler as
#: before m-24985141, when it showed in line).
def _slot_drawer_body(target: str) -> rx.Component:
    if target == "products":
        return _media_picker(
            "products",
            _upload_zone(
                "creative_products",
                "Arrastra una o varias fotos de producto (hasta 10). Con fondo transparente"
                " quedan mejor.",
                CreativeState.handle_product_uploads,
                multiple=True,
            ),
        )
    if target == "background":
        return _media_picker(
            "background",
            _upload_zone(
                "creative_background",
                BACKGROUND_UPLOAD_HINT,
                CreativeState.handle_background_upload,
                multiple=False,
            ),
        )
    if target == "slide":
        return _media_picker(
            "slide",
            _upload_zone(
                "creative_slide_photo",
                "Toca para elegir otra foto o arrástrala aquí",
                CreativeState.handle_slide_photo_upload,
                multiple=False,
            ),
        )
    if target == "reference":
        return _media_picker(
            "reference",
            dropzone(
                rx.vstack(
                    rx.icon("clapperboard", size=T.ICON_LG, color=T.TEXT_FAINT),
                    rx.text("Arrastra tu clip o elígelo", size="2", weight="medium"),
                    rx.text("MP4, MOV o WEBM · hasta 200 MB", size="1", color=T.TEXT_MUTED),
                    align="center",
                    spacing="1",
                ),
                upload_id="reference_video",
                accept=_VIDEO_ACCEPT,
                max_files=1,
                max_size=_REFERENCE_MAX_BYTES,
                on_drop=CreativeState.handle_reference_upload(
                    rx.upload_files(upload_id="reference_video")
                ),
            ),
            media_type="video",
        )
    if target == "avatar_refs":
        # round 13: the avatar's references — photos and its reference video
        return _mixed_media_picker(
            "avatar_refs",
            _clip_drop(
                "creative_avatar_refs",
                "Arrastra tus fotos y un video, o toca para elegirlos",
                "JPG, PNG o WEBP · MP4 o MOV hasta 200 MB",
                {**_CLIP_IMAGE_ACCEPT, **_CLIP_VIDEO_ACCEPT},
                CreativeState.handle_avatar_ref_uploads,
                # no cap here: what does not fit is said by the handler (review)
                max_files=0,
                on_rejected=CreativeState.ref_files_rejected,
            ),
        )
    if target == "slide_style":
        return _media_picker(
            "slide_style",
            _upload_zone(
                "creative_slide_style",
                "Toca para elegir una foto de estilo o arrástrala aquí",
                CreativeState.handle_slide_style_upload,
                multiple=False,
            ),
        )
    if target == "slide_reference":
        return _media_picker(
            "slide_reference",
            _clip_drop(
                "creative_slide_reference",
                "Arrastra el video o toca para elegirlo",
                "MP4 o MOV hasta 200 MB",
                _CLIP_VIDEO_ACCEPT,
                CreativeState.handle_slide_reference_upload,
                max_files=1,
            ),
            media_type="video",
        )
    # slide_media: an animated slide's photo and motion video together
    return _mixed_media_picker(
        "slide_media",
        _clip_drop(
            "creative_slide_media",
            "Arrastra una foto y/o un video, o haz clic",
            "JPG, PNG o WEBP · MP4 o MOV hasta 200 MB",
            {**_CLIP_IMAGE_ACCEPT, **_CLIP_VIDEO_ACCEPT},
            CreativeState.handle_slide_media_upload,
            max_files=2,
        ),
    )


_SLOT_DRAWER_TARGETS = (
    "products",
    "background",
    "slide",
    "reference",
    "slide_media",
    "slide_style",
    "slide_reference",
    "avatar_refs",
)
#: The buttons that open a slot's selector, by slot.
_SLOT_OPEN_LABELS = {
    "products": "Elegir fotos para tu publicación",
    "slide": "Elegir la foto de la diapositiva",
    "reference": "Elegir el video de referencia",
    "slide_media": "Elegir la foto y el video",
    "avatar_refs": "Elegir fotos y videos",
}


def _slot_open_button(target: str) -> rx.Component:
    """A slot's one way in to its files: the selector opens in the media drawer."""
    opener = f"media-open-{target}"
    return rx.button(
        rx.icon("images", size=T.ICON_MD),
        _SLOT_OPEN_LABELS[target],
        variant="soft",
        size="3",
        min_height="44px",
        id=opener,
        aria_haspopup="dialog",
        on_click=CreativeState.open_media_drawer(target, "", opener),
    )


def media_drawer() -> rx.Component:
    """The ONE media drawer of the create flow (m-24985141): the Clip's references, a
    slot's files, or the product alone (the side panel's «Producto» row) — on the right
    on a desktop, the whole screen on a phone. «Agregar» adds what «Tu Galería» holds
    chosen and closes it; Esc, the backdrop and ✕ close it too, and the focus goes back
    to the button that opened it. Never opened from inside another drawer."""
    from .gen_gallery_pick_page import gallery_add_bar

    target = CreativeState.media_drawer_target
    return drawer(
        rx.cond(
            CreativeState.media_drawer_open,
            rx.match(
                target,
                (MEDIA_DRAWER_CLIP, _clip_drawer_body()),
                (MEDIA_DRAWER_PRODUCT, _products_tab()),
                *((t, _slot_drawer_body(t)) for t in _SLOT_DRAWER_TARGETS),
                rx.fragment(),
            ),
        ),
        open=CreativeState.media_drawer_open,
        on_open_change=CreativeState.set_media_drawer_open,
        title=CreativeState.media_drawer_title,
        icon="images",
        footer=gallery_add_bar(CreativeState.media_drawer_summary),
    )


def _clip_gallery() -> rx.Component:
    """The references, together (round 16, Deivid: «centralizado en un botón»): every
    chosen photo, video and audio in one grid (never the reel's original), what could
    not be added in one line under it, and ONE button — «Elegir fotos, videos o audios»
    — that opens the selector in the media drawer (m-24985141). The same in a normal
    video and in a video by parts."""
    opener = "media-open-clip"
    return rx.vstack(
        rx.cond(
            CreativeState.clip_reference_tiles.length() > 0,
            rx.flex(
                rx.foreach(CreativeState.clip_reference_tiles, _ref_tile),
                gap="0.75rem",
                wrap="wrap",
                width="100%",
            ),
        ),
        _ref_note(CreativeState.clip_notes_line),
        _ref_note(CreativeState.gallery_pick_note),
        _product_change_note(),
        rx.button(
            rx.icon("images", size=T.ICON_MD),
            clip_gallery_vm.PICK_LABEL,
            variant="soft",
            size="3",
            min_height="44px",
            id=opener,
            aria_haspopup="dialog",
            on_click=CreativeState.open_media_drawer(MEDIA_DRAWER_CLIP, "", opener),
        ),
        spacing="3",
        width="100%",
        align_items="start",
    )


#: m-24820842: the replica's brand phrases — the label names what the backend really uses
#: (the Brand Kit's «Cómo invitas a comprar»), the help where they go and what never happens.
REPLICA_TEXT_LABEL = "Usar tus frases para invitar a comprar"
REPLICA_TEXT_HINT = (
    "Si el video original muestra textos (letreros, carteles o letras en pantalla), los "
    "cambiamos por tus frases. Donde no hay texto, no agregamos ninguno."
)
REPLICA_TEXT_EMPTY = (
    "Aún no tienes frases para invitar a comprar. Agrégalas en Tu marca y vuelve para "
    "usarlas en este video."
)
REPLICA_TEXT_UNREADABLE = (
    "No pudimos cargar tus frases para invitar a comprar. Recarga la página para usarlas."
)
REPLICA_TEXT_ADD = "Agregar mis frases"
#: «Agregar mis frases»: «Cómo hablas» of Tu marca, with the way back to this piece
#: (`brand_kit_editor.SECTION_PARAM` / `RETURN_PARAM`); /create keeps the replica.
REPLICA_TEXT_ADD_HREF = "/brand/kit?seccion=habla&volver=/create"
_REPLICA_TEXT_HINT_ID = "q-replica-text-hint"


def _replica_brand_text() -> rx.Component:
    """«Textos del video» on a reel replica only (m-24820842, founder 2026-11-02): OFF by
    default, the replica keeps none of the brand's wording. Without phrases in the Brand
    Kit there is no switch — it would change nothing —, only where to add them; a failed
    read says so instead of claiming there are none."""
    has_phrases = CreativeState.brand_cta_phrases.length() > 0
    switch = rx.vstack(
        # UX review (N12): the text toggles the switch too, a ≥ 44 px target with a name
        rx.el.label(
            rx.hstack(
                rx.switch(
                    checked=CreativeState.replication_brand_text,
                    on_change=CreativeState.set_replication_brand_text,
                    size="2",
                    aria_label=REPLICA_TEXT_LABEL,
                    custom_attrs={"aria-describedby": _REPLICA_TEXT_HINT_ID},
                ),
                rx.text(REPLICA_TEXT_LABEL, size="2", min_width="0"),
                spacing="2",
                align="center",
                min_height="44px",
            ),
            cursor="pointer",
        ),
        rx.text(REPLICA_TEXT_HINT, size="1", color=T.TEXT_MUTED, id=_REPLICA_TEXT_HINT_ID),
        rx.text("Tus frases:", size="1", color=T.TEXT_MUTED),
        rx.foreach(
            CreativeState.brand_cta_lines,
            lambda line: rx.text(line, size="1", color=T.TEXT_MUTED, overflow_wrap="anywhere"),
        ),
        spacing="1",
        width="100%",
        align_items="start",
    )
    empty = rx.vstack(
        callout(REPLICA_TEXT_EMPTY, "info"),
        button_link(
            REPLICA_TEXT_ADD,
            variant="soft",
            size="3",
            min_height="44px",
            href=REPLICA_TEXT_ADD_HREF,
        ),
        spacing="2",
        width="100%",
        align_items="start",
    )
    return rx.vstack(
        _field_label("Textos del video (opcional)"),
        rx.cond(
            CreativeState.brand_cta_unreadable,
            callout(REPLICA_TEXT_UNREADABLE, "warn"),
            rx.cond(has_phrases, switch, empty),
        ),
        spacing="2",
        width="100%",
        align_items="start",
    )


def _catalog_product_grid() -> rx.Component:
    """«Elige un producto de tu catálogo» unfolded (m-24985141): the brand's products as
    large cards; a tap chooses one and folds the grid away."""
    return rx.fragment(
        rx.cond(
            CreativeState.catalog_error != "",
            callout(CreativeState.catalog_error, "warn"),
        ),
        rx.box(
            rx.cond(
                CreativeState.catalog_loading | ~CreativeState.catalog_loaded,
                rx.cond(
                    CreativeState.catalog_error == "",
                    skeleton_card(lines=4),
                    rx.button("Reintentar", on_click=CreativeState.load_catalog_products, size="3"),
                ),
                rx.cond(
                    CreativeState.catalog_items.length() > 0,
                    rx.grid(
                        rx.foreach(CreativeState.catalog_items, _catalog_card),
                        _script_on_mount(_CATALOG_HOVER_JS),
                        columns=rx.breakpoints(initial="1", sm="2", md="3", xl="4"),
                        spacing="3",
                        width="100%",
                        role="radiogroup",
                        aria_label="Producto del catálogo",
                    ),
                    empty_state(
                        "package",
                        "Aún no hay productos en tu catálogo",
                        rx.cond(
                            CreativeState.media_drawer_target == MEDIA_DRAWER_PRODUCT,
                            "Agrega tu producto con sus fotos y vuelves aquí con él ya "
                            "elegido. También puedes crear sin producto: la publicación se "
                            "hace con tu marca.",
                            "Agrega tu producto con sus fotos y vuelves aquí con él ya "
                            "elegido. También puedes crear sin producto y buscar imágenes "
                            "en «Inspiración».",
                        ),
                        # N8 (m-24842961); coming back with it chosen (m-24842973, N4)
                        action=button_link(
                            rx.icon("plus", size=T.ICON_SM),
                            ADD_PRODUCT_LABEL,
                            size="3",
                            class_name="q-tap-phone",
                            href=new_product_href(CREATE_RETURN_PATH),
                        ),
                    ),
                ),
            ),
            width="100%",
            flex="1",
        ),
    )


def _product_bubble(item: rx.Var[dict[str, str]]) -> rx.Component:
    """One reference as a bubble: a photo; a video's poster (its play mark when it has
    none); an audio's music mark."""
    key = item["key"].to(str)

    def mark(glyph: str) -> rx.Component:
        return rx.avatar(
            fallback=glyph,
            size="2",
            radius="full",
            aria_hidden="true",
            class_name="q-avatar-thumb",
        )

    return rx.match(
        item["kind"],
        (
            "image",
            rx.avatar(
                src=_key_src(key),
                fallback="",
                size="2",
                radius="full",
                aria_hidden="true",
                class_name="q-avatar-thumb",
            ),
        ),
        (
            "video",
            rx.cond(
                CreativeState.piece_views.contains(key),
                rx.avatar(
                    src=BACKEND_BASE + CreativeState.piece_views[key].to(str),
                    fallback="▶",
                    size="2",
                    radius="full",
                    aria_hidden="true",
                    class_name="q-avatar-thumb",
                ),
                mark("▶"),
            ),
        ),
        mark("♪"),
    )


def _product_bubbles() -> rx.Component:
    """The kit's avatar stack (`lq-avatar-stack`, brought in by m-24985141 as the skin
    `.q-avatar-stack` over Radix's avatar, design-system §5.6): up to 4 round pictures —
    every reference the piece holds, the product's photos among them — and «+N» for the
    rest («y 5 referencias más»)."""
    return rx.cond(
        CreativeState.product_row_thumbs.length() > 0,
        rx.flex(
            rx.foreach(CreativeState.product_row_thumbs, _product_bubble),
            # a wide row: 4 bubbles, or 3 and «+N»
            rx.cond(
                CreativeState.product_row_more > 0,
                rx.avatar(
                    fallback="+" + CreativeState.product_row_more.to_string(),
                    size="2",
                    radius="full",
                    role="img",
                    aria_label=CreativeState.product_row_more_label,
                    title=CreativeState.product_row_more_label,
                    class_name="q-avatar-more q-avatar-more--wide",
                ),
            ),
            # a narrow row (the desktop's left column, ~214 px): 1 bubble and «+N» counting
            # everything hidden (`.q-cr-product-chip` container query)
            rx.cond(
                CreativeState.product_row_more_narrow > 0,
                rx.avatar(
                    fallback="+" + CreativeState.product_row_more_narrow.to_string(),
                    size="2",
                    radius="full",
                    role="img",
                    aria_label=CreativeState.product_row_more_narrow_label,
                    title=CreativeState.product_row_more_narrow_label,
                    class_name="q-avatar-more q-avatar-more--narrow",
                ),
            ),
            class_name="q-avatar-stack",
            flex_shrink="0",
            # the bubbles themselves are pictures only: the group says how many there are
            role="group",
            aria_label=CreativeState.product_row_total_label,
        ),
        rx.center(
            rx.icon("package", size=T.ICON_SM, color=T.TEXT_MUTED),
            width="2rem",
            height="2rem",
            flex_shrink="0",
        ),
    )


#: The product's name in the side panel's row: its own clamp (`.q-cr-product-row-name`:
#: two lines on a wide row, one with «…» on a narrow one; the whole name in `title`).
PRODUCT_ROW_NAME_CLASS = "q-cr-product-row-name"


def _product_chip() -> rx.Component:
    """Right above the options of the side panel: the product the piece is about, shown
    only (m-24985141) — every reference as overlapping bubbles, its name and, on the same
    line, «Cambiar» / «Elegir producto», which opens the media drawer on «Tus productos»
    (the Clip's drawer for a Clip); the focus comes back to it.

    The row never wraps and the button never drops under the name (Deivid, round 9).
    Nothing ever overlaps (round 10): the name's block takes what is left (`flex: 1 1 0`,
    `min-width: 0`) and clamps its text (the whole name in `title`); the bubbles and the
    button never shrink. The box is a size container: a narrow row — the desktop's left
    column — shows 1 smaller bubble and «+N», the name on one line with «…», and the
    button as its icon only (44×44, its name in `aria-label` and `title`)."""
    chosen = CreativeState.selected_product_id != ""
    name = rx.cond(chosen, CreativeState.brief_product_ref, "Sin producto")
    label = rx.cond(chosen, "Cambiar el producto", "Elegir producto")
    return rx.box(
        rx.hstack(
            _product_bubbles(),
            rx.vstack(
                rx.text("Producto", size="1", color=T.TEXT_MUTED),
                rx.text(
                    name,
                    size="2",
                    weight="medium",
                    class_name=PRODUCT_ROW_NAME_CLASS,
                    title=name,
                ),
                spacing="0",
                flex="1 1 0",
                min_width="0",
                align_items="stretch",
                overflow="hidden",
                class_name="q-cr-product-row-text",
            ),
            rx.button(
                rx.el.span(
                    rx.cond(
                        chosen,
                        rx.icon("pencil", size=18, aria_hidden="true"),
                        rx.icon("package-plus", size=18, aria_hidden="true"),
                    ),
                    class_name="q-cr-product-btn-icon",
                ),
                rx.el.span(
                    rx.cond(chosen, "Cambiar", "Elegir producto"),
                    class_name="q-cr-product-btn-text",
                ),
                variant="soft",
                color_scheme="gray",
                size="2",
                min_height="44px",
                min_width="44px",
                on_click=CreativeState.change_product,
                flex_shrink="0",
                id=PRODUCT_ROW_ID,
                aria_haspopup="dialog",
                aria_label=label,
                title=label,
                class_name="q-cr-product-btn",
            ),
            spacing="3",
            align="center",
            width="100%",
            class_name="q-cr-product-row",
        ),
        create_cutout_notice(CreativeState.selected_product_id),
        width="100%",
        class_name="q-cr-product-chip",
    )


def _avatar_type_view() -> rx.Component:
    """Avatar's first view: which avatar — humano or animado. The animated avatar has
    no «Presentador» view and asks nothing more (§ request 2026-10-20): its character
    comes from the Brand Kit (`CreativeState.load_brand_character`), its voice is the
    brand's (`_sync_voice`)."""
    return rx.vstack(
        rx.vstack(
            rx.heading("¿Qué tipo de avatar?", size="4", as_="h3"),
            rx.text("Quién aparece en el video y lo cuenta.", size="1", color=T.TEXT_MUTED),
            spacing="0",
            align_items="start",
        ),
        rx.grid(
            *(_avatar_type_card(*option) for option in VIDEO_TYPE_OPTIONS),
            columns=rx.breakpoints(initial="1", sm="2"),
            spacing="4",
            width="100%",
            role="radiogroup",
            aria_label="Tipo de avatar",
        ),
        spacing="4",
        width="100%",
        align_items="start",
    )


def _discover_view() -> rx.Component:
    """«Descubrir reels» (QUA-223 §2, built § request 2026-10-15; «Ideas para tus reels»,
    ADR 42): the stored ideas of the brand's latest run — the reels that work best among
    the accounts it follows, of its product — read from Postgres, never paid on open
    (`discover_reels`, R7 m-24854854)."""
    return discover_view()


def _upload_zone(upload_id: str, label: str, handler: object, *, multiple: bool) -> rx.Component:
    """A compact drop zone (`ui.dropzone`) for the pictures of a piece. m-25017273: up
    to 50 MB a photo, HEIC included; what it refuses is said in Spanish
    (`photo_upload_rejected`), and while a photo goes up it shows how far it got."""
    busy = CreativeState.photo_upload_id == upload_id
    return dropzone(
        rx.cond(
            busy,
            # hidden from screen readers: the live region below already says it
            rx.box(loading_spinner("sm"), aria_hidden="true"),
            rx.icon("image-up", size=T.ICON_MD, color=T.TEXT_FAINT),
        ),
        # one live region, always mounted: only its words change, so a screen reader
        # announces «Subiendo…» / «Preparando…» (UX review m-25017273)
        rx.box(
            rx.cond(
                busy,
                rx.vstack(
                    rx.text(
                        CreativeState.photo_upload_text,
                        size="1",
                        text_align="center",
                        color=T.TEXT_MUTED,
                    ),
                    rx.text(
                        CUT_CONNECTION_HINT,
                        size="1",
                        text_align="center",
                        color=T.TEXT_MUTED,
                    ),
                    align="center",
                    spacing="1",
                ),
                rx.text(label, size="1", text_align="center", color=T.TEXT_MUTED),
            ),
            role="status",
            aria_live="polite",
            width="100%",
        ),
        upload_id=upload_id,
        accept=_IMAGE_ACCEPT,
        max_files=10 if multiple else 1,
        max_size=PHOTO_MAX_BYTES,
        multiple=multiple,
        on_drop=[
            CreativeState.begin_photo_upload(upload_id, multiple),
            handler(
                rx.upload_files(
                    upload_id=upload_id,
                    on_upload_progress=CreativeState.photo_upload_progress,
                )
            ),
        ],
        on_drop_rejected=CreativeState.photo_upload_rejected,
        # never disabled while busy: an upload the network cut never reaches the
        # handler that clears `photo_upload_id`, and the owner must be able to retry
        variant="compact",
        width="100%",
    )


def _file_chip(name: rx.Var[str], on_remove: object) -> rx.Component:
    return rx.box(
        removable_pill(name, on_remove, icon="image", remove_label="Quitar imagen"),
        max_width="18rem",
    )


def _brand_media_tile(item: rx.Var, flag: str, handler: object) -> rx.Component:
    """One Brand Kit image: its thumbnail (through `/r2media`) and name; a click puts it
    in the piece or takes it out."""
    selected = item[flag] != ""
    return rx.vstack(
        rx.box(
            rx.cond(
                item["view"] != "",
                rx.image(
                    src=BACKEND_BASE + item["view"],
                    alt=item["label"],
                    width="100%",
                    height="100%",
                    object_fit="contain",
                ),
                rx.icon("image", size=T.ICON_MD, color=T.TEXT_FAINT),
            ),
            rx.cond(
                selected,
                rx.box(
                    rx.icon("check", size=12, color="white"),
                    position="absolute",
                    top="0.25rem",
                    right="0.25rem",
                    background="var(--q-fill)",
                    border_radius="9999px",
                    padding="0.15rem",
                    display="flex",
                ),
            ),
            position="relative",
            width="4.5rem",
            height="4.5rem",
            padding="0.35rem",
            display="flex",
            align_items="center",
            justify_content="center",
            background=T.SURFACE_BG_RAISED,
            border=rx.cond(selected, f"2px solid {T.tone_color('accent', 8)}", T.BORDER),
            border_radius=T.RADIUS_CONTROL,
            overflow="hidden",
        ),
        rx.text(
            item["label"],
            size="1",
            color=T.TEXT_MUTED,
            max_width="4.5rem",
            white_space="nowrap",
            overflow="hidden",
            text_overflow="ellipsis",
            text_align="center",
        ),
        (
            # UX review 2026-11-03: no «variante» — with several logos marked, the
            # main one is named in plain words
            rx.cond(
                (item["key"] == CreativeState.brand_logo_key)
                & (CreativeState.brand_logo_reference_keys.length() > 0),
                rx.text("Principal", size="1", color=T.TEXT_MUTED, text_align="center"),
            )
            if flag == "chosen"
            else rx.fragment()
        ),
        spacing="1",
        align="center",
        on_click=handler(item["key"]),  # type: ignore[operator]
        role="checkbox",
        aria_checked=rx.cond(selected, "true", "false"),
        aria_label=item["label"],
        cursor="pointer",
    )


def _brand_media_picker(
    items: rx.Var, flag: str, handler: object, title: str, hint: str = ""
) -> rx.Component:
    """A row of Brand Kit images to pick from (`items`, each with its `flag` "1" when in
    use): the animated character's «O elige del Brand Kit», and both halves of
    «Recursos de tu marca»."""
    return rx.cond(
        items.length() > 0,
        rx.vstack(
            rx.text(title, size="1", weight="medium", color=T.TEXT_MUTED),
            rx.text(hint, size="1", color=T.TEXT_MUTED) if hint else rx.fragment(),
            rx.flex(
                rx.foreach(items, lambda item: _brand_media_tile(item, flag, handler)),
                wrap="wrap",
                spacing="2",
                role="group",
                aria_label=title,
            ),
            spacing="1",
            width="100%",
            align_items="start",
        ),
    )


#: «Recursos de tu marca» (UX review 2026-11-03): one decision per block — the logo,
#: where it goes, and the other brand images folded behind «Más opciones».
BRAND_LOGO_TITLE = "Tu logo"
BRAND_LOGO_HINT = "Toca el que quieras usar. Si marcas varios, el primero es el principal."
BRAND_LOGO_PLACE_TITLE = "¿Dónde lo ponemos?"
BRAND_OTHER_IMAGES_TITLE = "Otras imágenes de tu marca (opcional)"
BRAND_OTHER_IMAGES_CAP = "Puedes elegir hasta 6."


def _logo_place_card(value: str, title: str | rx.Var[str]) -> rx.Component:
    """One answer of «¿Dónde lo ponemos?» — the same radio `choice_card` as the slide's
    product picker, no new pattern."""
    selected = CreativeState.brand_logo_usage == value
    return choice_card(
        rx.hstack(
            rx.text(title, size="2", weight="medium"),
            rx.cond(selected, choice_card_check()),
            spacing="2",
            align="center",
            justify="between",
            width="100%",
        ),
        selected=selected,
        role="radio",
        on_select=CreativeState.set_brand_logo_usage(value),
        padding="0.75rem 1rem",
        min_height="44px",
        flex="1 1 12rem",
    )


def _brand_logo_place() -> rx.Component:
    """«¿Dónde lo ponemos?»: one tap, never an instruction to type. A template's logo
    always goes in its slot, so it is said instead of asked."""
    return rx.cond(
        CreativeState.brand_logo_key != "",
        rx.cond(
            CreativeState.brief_kind == "template",
            rx.text(
                "Tu logo va en el espacio para el logo de tu plantilla.",
                size="1",
                color=T.TEXT_MUTED,
            ),
            rx.vstack(
                rx.text(BRAND_LOGO_PLACE_TITLE, size="1", weight="medium", color=T.TEXT_MUTED),
                rx.flex(
                    _logo_place_card("scene", CreativeState.logo_in_scene_label),
                    _logo_place_card("signature", LOGO_SIGNATURE_TEXT),
                    spacing="2",
                    wrap="wrap",
                    width="100%",
                    role="radiogroup",
                    aria_label=BRAND_LOGO_PLACE_TITLE,
                ),
                spacing="1",
                width="100%",
                align_items="start",
            ),
        ),
    )


def _brand_other_images(*, folded: bool = True) -> rx.Component:
    """«Más opciones» → the brand's other images (a mascot, a pattern, the bag…), each
    used as its note in Tu marca says. The cap is said only near it. Already inside a
    «Más opciones» (an avatar's), they are not folded a second time."""
    body = rx.vstack(
        _brand_media_picker(
            CreativeState.brand_element_choices,
            "chosen",
            CreativeState.toggle_brand_element,
            BRAND_OTHER_IMAGES_TITLE,
        ),
        rx.cond(
            CreativeState.brand_additional_resource_count >= 5,
            rx.text(BRAND_OTHER_IMAGES_CAP, size="1", color=T.TEXT_MUTED),
        ),
        spacing="1",
        width="100%",
        align_items="start",
    )
    return rx.cond(
        (CreativeState.brief_kind != "template")
        & (CreativeState.brand_element_choices.length() > 0),
        _more_options(
            CreativeState.brand_more_open,
            CreativeState.toggle_brand_more_open,
            rx.cond(
                CreativeState.brand_element_keys.length() > 0,
                "Elegiste otras imágenes de tu marca. Puedes cambiarlas aquí.",
                "Otras imágenes de tu marca, como tu mascota o tu empaque.",
            ),
            body,
        )
        if folded
        else body,
    )


def _brand_resources(*, folded: bool = True) -> rx.Component:
    """«Recursos de tu marca» (§ request 2026-10-06): the Brand Kit's files as a resource
    of their own, apart from the background and products. UX review 2026-11-03: «Tu
    logo» (a tap; the first one marked is the main one), «¿Dónde lo ponemos?», and the
    other brand images behind «Más opciones» — no variants, usage notes or counts."""
    return rx.cond(
        (CreativeState.brand_media_items.length() > 0)
        | (CreativeState.brand_resources_notice != ""),
        rx.vstack(
            _field_label("Recursos de tu marca (opcional)"),
            rx.cond(
                CreativeState.brand_resources_notice != "",
                callout(CreativeState.brand_resources_notice, "warn"),
            ),
            _brand_media_picker(
                CreativeState.brand_logo_choices,
                "chosen",
                CreativeState.toggle_brand_logo,
                BRAND_LOGO_TITLE,
                BRAND_LOGO_HINT,
            ),
            _brand_logo_place(),
            _brand_other_images(folded=folded),
            spacing="3",
            width="100%",
            align_items="start",
        ),
    )


def _ref_list_tile(item: rx.Var[dict[str, str]]) -> rx.Component:
    """A photo of the single list: its ✕ and «Producto / Fondo / Estilo» (the Clip's
    select)."""
    key = item["key"].to(str)
    return rx.vstack(
        _gallery_picture(_clip_thumb(key, size=_GALLERY_TILE), CreativeState.remove_ref(key)),
        _clip_role_select(key, item["role"], lambda value: CreativeState.set_ref_role(key, value)),
        spacing="1",
        width=_GALLERY_TILE,
        align_items="stretch",
    )


#: m-24985141 round 11: the single list's words.
REF_LIST_TITLE = clip_gallery_vm.TITLE  # «Referencias (opcional)», as the Clip's
REF_LIST_HINT = (
    "Elige qué es cada foto: tu producto, el fondo (solo una) o un estilo para inspirar la imagen."
)
#: Round 13 (Deivid: «adaptar los avatars a lo que está en el clip»): the avatar's one
#: references section, photos and its reference video.
AVATAR_REF_HINT = (
    "Todo lo que el video debe seguir: fotos de tu producto, el fondo, un estilo y, si "
    "quieres, un video de referencia."
)


def _avatar_reference_tile() -> rx.Component:
    """The avatar's reference video in its references: its picture, ✕, «Video de
    referencia»."""
    key = CreativeState.reference_video_key
    return rx.vstack(
        _gallery_picture(_reference_video_thumb(key), CreativeState.clear_reference_video),
        rx.text("Video de referencia", size="1", color=T.TEXT_MUTED, text_align="center"),
        spacing="1",
        width=_GALLERY_TILE,
        align_items="center",
    )


def _reference_video_thumb(key: rx.Var[str], size: str = _GALLERY_TILE) -> rx.Component:
    """A reference video's picture: its poster when it has one (an inspiration or a
    piece), else its first frame (QA round 12: never a dark box)."""
    return rx.cond(
        CreativeState.piece_views.contains(key),
        _clip_thumb(key, size=size),
        _video_thumb(rx.get_upload_url(key), size=size),
    )


def _images_section(*, video: bool = False) -> rx.Component:
    """m-24985141 (Deivid): ONE references section with ONE button, like the Clip's
    «Referencias (opcional)» — each photo with «Producto», «Fondo» (the background, only
    one) or «Estilo»; the avatar's (`video`) also holds its reference video. The section
    title is the kind's own heading for the avatar, this list's for the ad image."""
    return rx.vstack(
        rx.fragment() if video else _field_label(REF_LIST_TITLE, REF_LIST_HINT),
        rx.flex(
            rx.foreach(CreativeState.ref_items, _ref_list_tile),
            rx.cond(CreativeState.reference_video_key != "", _avatar_reference_tile())
            if video
            else rx.fragment(),
            gap="0.75rem",
            wrap="wrap",
            width="100%",
        ),
        rx.cond(
            CreativeState.ref_role_note != "",
            rx.box(callout(CreativeState.ref_role_note, "info"), role="status", width="100%"),
        ),
        _slot_open_button("avatar_refs" if video else "products"),
        _upload_error(),
        spacing="2",
        width="100%",
        align_items="start",
    )


#: UX review 2026-11-03: the background is not always «tu local» (a travel agency's is a
#: beach), and a phone does not drag — a tap opens the picker.
BACKGROUND_UPLOAD_HINT = (
    "Toca para subir la foto del lugar donde quieres ver tu producto: tu local, una mesa, "
    "una playa…"
)


def _products_upload(label: str) -> rx.Component:
    """The piece's product photos: those it holds — uploaded or from a piece — and the
    catalog product's, each ticked in or out, an upload or a piece to add (2026-10-14)."""
    return rx.vstack(
        rx.text(label, size="2", weight="medium"),
        # the photos it uses, as pictures (§ 2026-10-14: «las previews … como en los clips»)
        rx.cond(
            CreativeState.product_previews.length() > 0,
            rx.flex(
                rx.foreach(
                    CreativeState.product_previews,
                    lambda item: _preview_thumb(
                        item["key"],
                        CreativeState.remove_product_preview(item["key"]),
                        "Quitar foto",
                    ),
                ),
                wrap="wrap",
                spacing="2",
            ),
        ),
        _slot_open_button("products"),
        # § 2026-10-09: no «Hacerlo carrusel» here any more — the carousel is its own kind
        spacing="2",
        width="100%",
        align_items="start",
    )


def _upload_error() -> rx.Component:
    # always mounted, `role="alert"`: a refusal is announced the moment it appears
    return rx.box(
        rx.cond(
            CreativeState.upload_error != "",
            rx.text(CreativeState.upload_error, size="1", color=T.tone_color("error", 11)),
        ),
        role="alert",
    )


# -- the carousel (§ request 2026-10-09) ------------------------------------------------


def _slide_source_label(source: rx.Var) -> rx.Var:
    return rx.match(
        source,
        ("generated", "Imagen generada"),
        ("animated", "Video animado"),
        ("stock", "Video de inspiración"),
        "De una publicación",
    )


def _slide_source_icon(source: rx.Var) -> rx.Component:
    return rx.match(
        source,
        ("generated", rx.icon("image", size=T.ICON_SM)),
        ("animated", rx.icon("clapperboard", size=T.ICON_SM)),
        ("stock", rx.icon("film", size=T.ICON_SM)),
        rx.icon("library", size=T.ICON_SM),
    )


def _slide_thumb(view: rx.Var, media_type: rx.Var, size: str = "3.5rem") -> rx.Component:
    """A reused piece's thumbnail (a video shows its poster, or a film glyph)."""
    return rx.box(
        rx.cond(
            view != "",
            rx.image(
                src=BACKEND_BASE + view, alt="", width="100%", height="100%", object_fit="cover"
            ),
            rx.cond(
                media_type == "video",
                rx.icon("film", size=T.ICON_MD, color=T.TEXT_FAINT),
                rx.icon("image", size=T.ICON_MD, color=T.TEXT_FAINT),
            ),
        ),
        rx.cond(
            (view != "") & (media_type == "video"),
            rx.box(
                rx.icon("play", size=12),
                class_name="q-cr-mark",
                bottom="0.2rem",
                right="0.2rem",
                padding="0.15rem",
            ),
        ),
        position="relative",
        width=size,
        height=size,
        flex_shrink="0",
        display="flex",
        align_items="center",
        justify_content="center",
        background=T.SURFACE_BG_RAISED,
        border=T.BORDER,
        border_radius=T.RADIUS_CONTROL,
        overflow="hidden",
    )


def _slide_icon_button(icon: str, label: str, on_click: object, **props: object) -> rx.Component:
    return rx.icon_button(
        rx.icon(icon, size=14),
        on_click=on_click,
        variant="ghost",
        color_scheme="gray",
        size="1",
        aria_label=label,
        title=label,
        **props,
    )


#: The «?» of a slide's text options (§ request 2026-10-09: «Gancho» and «CTA»
#: renamed «Título» and «Botón de acción»).
_SLIDE_TEXT_HELP = (
    "La frase grande de arriba, la que hace que se detengan a mirar: el gancho que escribe "
    "la IA con la voz de tu marca. Es el mismo texto para todo el carrusel, así que va en "
    "una sola diapositiva (casi siempre la primera)."
)


def _strip_badge(content: rx.Component, **position: str) -> rx.Component:
    """A mark over a thumbnail's picture (`.q-cr-mark`: a dark pill, white on it)."""
    return rx.box(
        content,
        class_name="q-cr-mark",
        padding="0.05rem 0.4rem",
        line_height="1.4",
        **position,
    )


def _strip_picture(row: rx.Var) -> rx.Component:
    """What a thumbnail shows: the slide's own product photo, a reused piece's image, or
    the glyph of its kind while it has neither."""
    cover = {"width": "100%", "height": "100%", "object_fit": "cover"}
    return rx.cond(
        row["photo_key"] != "",
        rx.image(src=_key_src(row["photo_key"]), alt="", **cover),
        rx.cond(
            row["view"] != "",
            rx.image(src=BACKEND_BASE + row["view"], alt="", **cover),
            rx.center(
                rx.vstack(
                    _slide_source_icon(row["source"]),
                    rx.cond(
                        row["source"] != "existing",
                        rx.text("Sin foto", size="1"),
                    ),
                    spacing="1",
                    align="center",
                ),
                width="100%",
                height="100%",
                color=T.TEXT_MUTED,
            ),
        ),
    )


class _SlideCard(rx.el.Div):
    """A gallery thumbnail that can be dragged onto another (§ 2026-10-14).
    `assets/slide-drag.js` moves it with pointer events — animated, the others making
    room live — and dispatches a synthetic `dragstart` on it when it is lifted and a
    `drop` on the slide it is released over, the Brand Kit ranking's `_RankCard` trick;
    Reflex's elements declare no drag triggers of their own, so they are added here."""

    on_drag_start: rx.EventHandler[rx.event.no_args_event_spec]
    on_drop: rx.EventHandler[rx.event.no_args_event_spec]


#: The gallery's drag motion, sent when the gallery mounts (head scripts are not
#: reliable in dev, see `head_components` in Qualify.py); it guards against running twice.
_SLIDE_DRAG_JS = _asset_script("slide-drag.js")


def _strip_thumb(row: rx.Var, index: rx.Var[int]) -> rx.Component:
    """One slide in the strip (§ 2026-10-09, option A): its picture at the post's
    shape, its number, a play mark when it is a video and the words printed on it.
    A click opens it in the editor below."""
    selected = row["selected"] != ""
    return _SlideCard.create(
        _strip_picture(row),
        _strip_badge(rx.text(row["n"], size="1", weight="bold"), top="0.3rem", left="0.3rem"),
        rx.cond(
            row["media_type"] == "video",
            _strip_badge(rx.icon("play", size=11), top="0.3rem", right="0.3rem"),
        ),
        rx.cond(
            row["text_label"] != "",
            _strip_badge(rx.text(row["text_label"], size="1"), bottom="0.3rem", left="0.3rem"),
        ),
        on_click=CreativeState.select_carousel_slide(index),
        # § 2026-10-14: drag a thumbnail onto another to reorder the gallery — the
        # motion is `assets/slide-drag.js`'s, the order the server's
        on_drag_start=CreativeState.start_slide_drag(index),
        on_drop=CreativeState.drop_slide(index),
        custom_attrs={
            "data-slide-group": "gallery",
            "data-slide-key": row["uid"],
            "role": "button",
            "aria-label": "Diapositiva " + row["n"].to(str),
            "aria-pressed": rx.cond(selected, "true", "false"),
        },
        position="relative",
        width="100%",
        aspect_ratio="4 / 5",
        # a fixed class: the open slide is drawn from `aria-pressed`, so React never
        # rewrites `className` mid-drop and wipes the classes `slide-drag.js` sets
        class_name="q-cr-slide q-cr-slide--drag",
        tab_index=0,
        overflow="hidden",
    )


def _carousel_strip() -> rx.Component:
    """The gallery as Instagram will show it (§ 2026-10-14): its three slides in order,
    across the whole view, dragged onto one another to reorder them."""
    return rx.grid(
        rx.foreach(CreativeState.carousel_slide_rows, _strip_thumb),
        _script_on_mount(_SLIDE_DRAG_JS),
        columns="3",
        spacing="4",
        width="100%",
        role="list",
        aria_label="Diapositivas del carrusel",
    )


def _slide_reference_thumb(key: rx.Var[str]) -> rx.Component:
    """The motion reference held: a piece by its poster, an inspiration or catalog video
    by its first frame (a stock one plays from R2, `_product_video_src`)."""
    return rx.cond(
        CreativeState.piece_views.contains(key),
        _slide_thumb(CreativeState.piece_views[key].to(str), rx.Var.create("video"), "4.5rem"),
        _video_thumb(_product_video_src(key)),
    )


def _slide_panel(label: rx.Component, control: rx.Component, **props: object) -> rx.Component:
    """One block of the slide editor, visibly apart from its neighbours (§ request
    2026-10-09: "quiero separaciones"): its own raised panel with a border and padding —
    a hairline separator was invisible on the dark theme."""
    return rx.box(
        rx.vstack(label, control, spacing="2", align_items="start", width="100%"),
        padding="0.75rem 0.9rem",
        class_name="q-cr-tray",
        **props,
    )


def _slide_element(
    label: str,
    key: rx.Var[str],
    which: str,
    noun: str,
    *,
    chosen_word: str = "Elegida",
    video: bool = False,
    on_remove: object,
) -> rx.Component:
    """One element of the open slide (round 14, «Uno para todo»): its picture or «Sin
    …», «Elegir …» / «Cambiar …» — the media drawer on that slot, closed when it holds
    the file — and «Quitar …»."""
    has = key != ""
    return rx.hstack(
        rx.cond(
            has,
            _reference_video_thumb(key, size="3.5rem")
            if video
            else _clip_thumb(key, size="3.5rem"),
            rx.center(
                rx.icon("film" if video else "image-off", size=T.ICON_SM),
                width="3.5rem",
                height="3.5rem",
                color=T.TEXT_FAINT,
                flex_shrink="0",
            ),
        ),
        rx.vstack(
            rx.text(label, size="1", color=T.TEXT_MUTED),
            rx.text(rx.cond(has, chosen_word, f"Sin {noun}"), size="2"),
            spacing="0",
            flex="1",
            min_width="0",
        ),
        rx.flex(
            rx.button(
                rx.cond(has, f"Cambiar {noun}", f"Elegir {noun}"),
                variant="soft",
                color_scheme="gray",
                size="2",
                min_height="44px",
                id=f"slide-open-{which}",
                aria_haspopup="dialog",
                on_click=CreativeState.open_slide_drawer(which),
            ),
            rx.cond(
                has,
                rx.button(
                    f"Quitar {noun}",
                    variant="ghost",
                    color_scheme="gray",
                    size="2",
                    min_height="44px",
                    on_click=on_remove,
                ),
            ),
            gap="0.5rem",
            wrap="wrap",
            justify="end",
        ),
        align="center",
        width="100%",
        spacing="3",
    )


SLIDE_BACKGROUND_NOTE = "El fondo es el mismo en todas las diapositivas."


def _slide_assignment(animated: rx.Var[bool]) -> rx.Component:
    """Round 14 (Deivid, «Uno para todo»): what the open slide shows, chosen here — its
    photo (the product), its style (a guide), its motion (an animated one) and the
    background, ONE for the whole carousel, with «Usar el fondo» for this slide."""
    plan = CreativeState.carousel_current_plan
    current = CreativeState.carousel_current
    index = CreativeState.carousel_selected
    return _slide_panel(
        rx.text("Lo que sale en esta diapositiva", size="1", color=T.TEXT_MUTED),
        rx.vstack(
            _slide_element(
                "Foto",
                plan["photo"].to(str),
                "photo",
                "foto",
                on_remove=CreativeState.clear_slide_photo,
            ),
            _slide_element(
                "Estilo",
                plan["guide"].to(str),
                "style",
                "estilo",
                chosen_word="Elegido",
                on_remove=CreativeState.clear_slide_style,
            ),
            rx.cond(
                animated,
                _slide_element(
                    "Movimiento",
                    plan["motion"].to(str),
                    "motion",
                    "movimiento",
                    chosen_word="Elegido",
                    video=True,
                    on_remove=CreativeState.clear_slide_reference,
                ),
            ),
            _slide_element(
                "Fondo",
                CreativeState.media_background_key,
                "background",
                "fondo",
                chosen_word="Elegido",
                on_remove=CreativeState.clear_background,
            ),
            rx.cond(
                CreativeState.media_background_key != "",
                rx.vstack(
                    rx.text(SLIDE_BACKGROUND_NOTE, size="1", color=T.TEXT_MUTED),
                    _switch_row(
                        "Usar el fondo",
                        current["background"] != "",
                        lambda _: CreativeState.toggle_slide_background(index),
                    ),
                    spacing="1",
                    width="100%",
                ),
            ),
            spacing="3",
            width="100%",
        ),
        width="100%",
    )


def _switch_row(label: str, checked: rx.Var[bool], on_change: object) -> rx.Component:
    """A switch and its words in one label (the words toggle it too), 44 px tall."""
    return rx.el.label(
        rx.hstack(
            rx.switch(checked=checked, on_change=on_change, size="2"),
            rx.text(label, size="2"),
            spacing="2",
            align="center",
            min_height="44px",
        ),
        cursor="pointer",
    )


def _slide_generated_fields() -> rx.Component:
    """The open generated or animated slide: its photo, what it shows, whether it uses
    the common background, its words and — a video — its length. One panel each."""
    current = CreativeState.carousel_current
    index = CreativeState.carousel_selected
    animated = current["source"] == "animated"
    muted = {"size": "1", "color": T.TEXT_MUTED}
    what_it_shows = _slide_panel(
        rx.text("¿Qué muestra?", **muted),
        rx.vstack(
            rx.input(
                value=current["scene"],
                on_change=lambda value: CreativeState.set_slide_field(index, "scene", value),
                placeholder="La hamburguesa de cerca, con el queso derritiéndose",
                max_length=600,
                width="100%",
            ),
            spacing="2",
            width="100%",
        ),
        width="100%",
    )
    # § 2026-10-14: only the title — the hook — and on one slide (it is the same words
    # on every slide); the «Botón de acción» left, the scene already holds the button
    text = _slide_panel(
        rx.hstack(
            rx.text("Título", **muted),
            _help("Título", _SLIDE_TEXT_HELP),
            spacing="1",
            align="center",
        ),
        _switch_row(
            "Poner el gancho encima de esta diapositiva",
            current["text"] == "hook",
            lambda _: CreativeState.toggle_slide_title(index),
        ),
        width="100%",
    )
    length = _slide_panel(
        rx.text("Duración", **muted),
        rx.vstack(
            rx.segmented_control.root(
                *_seconds_items(SLIDE_SECONDS),
                value=current["seconds"],
                on_change=lambda value: CreativeState.set_slide_field(index, "seconds", value),
                size="2",
                width="100%",
                class_name="q-seg-fit q-seg-fit--nowrap q-tap-phone",
            ),
            # § request 2026-10-23: the gallery's video may bring its sound — off by default
            _audio_switch(
                checked=current["audio"] != "",
                on_change=lambda _: CreativeState.toggle_slide_audio(index),
            ),
            spacing="3",
            width="100%",
        ),
        width="100%",
    )
    # § 2026-10-14: everything under the slides, across the whole view — the photo,
    # what it shows, then its text beside its length (a phone stacks them). An animated
    # slide takes its photo and its motion video from ONE picker (§ request 2026-10-20)
    return rx.vstack(
        _slide_assignment(animated),
        what_it_shows,
        rx.grid(
            text,
            rx.cond(animated, length),
            columns=rx.cond(
                animated,
                rx.breakpoints(initial="1", sm="2"),
                "1",
            ),
            spacing="4",
            width="100%",
        ),
        spacing="4",
        width="100%",
        align_items="stretch",
    )


def _slide_kind_picker() -> rx.Component:
    """The open slide's kind (§ 2026-10-14: «que se pueda cambiar el tipo de
    diapositiva»): a generated scene, that scene animated — the gallery's one video — or
    a piece already made."""
    source = CreativeState.carousel_current["source"]
    return rx.grid(
        _choice_card(
            "Imagen generada",
            "Una escena nueva con tu producto.",
            "image",
            selected=source == "generated",
            on_click=CreativeState.set_slide_source("generated"),
            compact=True,
            help_text=(
                "Creamos una escena nueva con IA a partir de la foto de tu producto (y "
                "tu fondo, si lo usas). Encima va el texto que elijas y tu logo."
            ),
        ),
        rx.cond(
            CreativeState.carousel_video_taken & (source != "animated"),
            choice_card(
                rx.hstack(
                    rx.icon("clapperboard", size=T.ICON_MD, color=T.TEXT_FAINT),
                    rx.vstack(
                        rx.text("Video animado", size="2", weight="medium"),
                        rx.text("Ya hay un video en el carrusel.", size="1", color=T.TEXT_MUTED),
                        spacing="1",
                        align_items="start",
                    ),
                    spacing="3",
                    align="start",
                ),
                selected=False,
                disabled=True,
                padding="0.65rem 0.85rem",
                width="100%",
            ),
            _choice_card(
                "Video animado",
                "La escena en movimiento. Solo uno por carrusel.",
                "clapperboard",
                selected=source == "animated",
                on_click=CreativeState.set_slide_source("animated"),
                compact=True,
                help_text=(
                    "Generamos la escena y la animamos en un video corto de 5 o 10 segundos, "
                    "sin voz ni música. Un carrusel lleva como máximo un video."
                ),
            ),
        ),
        _choice_card(
            "De una publicación",
            "Una imagen o un video que ya hiciste.",
            "library",
            selected=source == "existing",
            on_click=CreativeState.set_slide_source("existing"),
            compact=True,
            help_text=(
                "Reutiliza una imagen o un video de una publicación que ya hiciste con esta "
                "marca. Se usa tal cual, recortado al formato de la publicación, sin texto "
                "nuevo."
            ),
        ),
        columns=rx.breakpoints(initial="1", sm="2"),
        spacing="2",
        width="100%",
        role="radiogroup",
        aria_label="Tipo de diapositiva",
    )


def _slide_editor() -> rx.Component:
    """The slide open in the strip: its number and kind, moving it left or right,
    removing it, and its own inputs — a reused piece shows what it reuses."""
    current = CreativeState.carousel_current
    index = CreativeState.carousel_selected
    return rx.box(
        rx.vstack(
            rx.hstack(
                rx.text("Diapositiva ", current["n"], size="2", weight="bold"),
                rx.text("·", size="2", color=T.TEXT_FAINT),
                _slide_source_icon(current["source"]),
                rx.text(_slide_source_label(current["source"]), size="2"),
                rx.spacer(),
                _slide_icon_button(
                    "chevron-left",
                    "Mover a la izquierda",
                    CreativeState.move_carousel_slide(index, -1),
                    disabled=current["first"] != "",
                ),
                _slide_icon_button(
                    "chevron-right",
                    "Mover a la derecha",
                    CreativeState.move_carousel_slide(index, 1),
                    disabled=current["last"] != "",
                ),
                spacing="2",
                align="center",
                width="100%",
            ),
            _slide_panel(
                rx.text("Tipo de diapositiva", size="1", color=T.TEXT_MUTED),
                _slide_kind_picker(),
                width="100%",
            ),
            rx.cond(
                CreativeState.carousel_notice != "",
                callout(CreativeState.carousel_notice, "warn"),
            ),
            rx.cond(CreativeState.piece_picker_open, _piece_picker()),
            rx.box(class_name="q-cr-rule"),
            rx.cond(
                current["source"] == "existing",
                rx.hstack(
                    _slide_thumb(current["view"], current["media_type"], size="5rem"),
                    rx.vstack(
                        rx.text(current["label"], size="2"),
                        rx.text(
                            rx.cond(current["media_type"] == "video", "Video", "Imagen"),
                            " · se usa tal cual, ajustada al formato",
                            size="1",
                            color=T.TEXT_MUTED,
                        ),
                        spacing="0",
                        align_items="start",
                    ),
                    spacing="3",
                    align="center",
                ),
                rx.cond(
                    current["source"] == "stock",
                    _slide_stock_fields(),
                    _slide_generated_fields(),
                ),
            ),
            spacing="4",
            width="100%",
            align_items="stretch",
        ),
        padding="1rem 1.15rem",
        class_name="q-cr-editor",
        width="100%",
    )


def _piece_tile(item: rx.Var) -> rx.Component:
    return rx.vstack(
        _slide_thumb(item["view"], item["media_type"], size="5rem"),
        rx.text(
            item["label"],
            size="1",
            color=T.TEXT_MUTED,
            max_width="5rem",
            white_space="nowrap",
            overflow="hidden",
            text_overflow="ellipsis",
        ),
        spacing="1",
        align="center",
        on_click=CreativeState.pick_piece(item["key"]),
        role="button",
        aria_label=item["label"],
        cursor="pointer",
    )


def _piece_picker() -> rx.Component:
    """«De una pieza»: the images and videos the brand already made, the newest first."""
    return rx.vstack(
        rx.text("Elige una imagen o un video de tus publicaciones", size="1", weight="medium"),
        rx.cond(
            CreativeState.pieces_loading,
            rx.text("Cargando tus publicaciones…", size="1", color=T.TEXT_MUTED),
            rx.cond(
                CreativeState.piece_items.length() > 0,
                rx.flex(
                    rx.foreach(CreativeState.piece_items, _piece_tile),
                    wrap="wrap",
                    spacing="2",
                    max_height="16rem",
                    overflow_y="auto",
                    width="100%",
                ),
                rx.text(
                    "Aún no tienes publicaciones con imágenes o videos.",
                    size="1",
                    color=T.TEXT_MUTED,
                ),
            ),
        ),
        spacing="2",
        width="100%",
        align_items="start",
        padding="0.75rem",
        class_name="q-cr-tray q-cr-tray--dashed",
    )


def _carousel_section() -> rx.Component:
    """The gallery (ex-carrusel; § 2026-10-14): one common background, then its three
    slides — dragged to reorder, a click opens one in the editor below, where its kind
    changes. One video at most; no closing slide."""
    return rx.vstack(
        _upload_error(),
        rx.divider(),
        _field_label(
            "Diapositivas",
            "Son 3. Arrástralas para cambiar el orden (en el celular, mantén presionada "
            "una) y tócalas para editarlas abajo. Máximo 1 video.",
        ),
        _carousel_strip(),
        rx.cond(CreativeState.carousel_slides.length() > 0, _slide_editor()),
        spacing="3",
        width="100%",
        align_items="start",
    )


def _carousel_result() -> rx.Component:
    """The carousel: its slides as Instagram shows them, then the post's text."""
    return _media_result(_post_text(), title="Carrusel", icon="gallery-horizontal-end")


def _ad_image_section() -> rx.Component:
    """The advertising image: the scene, generated by Seedream (§ 2026-10-07) with the
    operator's product and/or background as references when they upload them — both
    optional since 2026-10-12, no picker: whatever is uploaded is used (`AdImageMode`
    derived in the state); the words and the logo are set on top. Its scene is asked in
    «Contexto», like every option's context (§ request 2026-10-20)."""
    # m-24985141 round 11: the single list with a category, like the avatar's
    return _images_section()


def _voice_select() -> rx.Component:
    """The voice that reads the script (§ 2026-10-16, OmniHuman + Seed Speech): the
    brand's own cloned voice first when it is ready, then the public voices of one
    gender. With a woman or a man presenter the gender follows it; with a custom or
    animated presenter the operator picks it here."""
    voice_follows_avatar = (CreativeState.brief_kind == "avatar_video") & (
        CreativeState.human_avatar_mode != "custom"
    )
    return rx.vstack(
        rx.hstack(
            rx.text("Voz", size="2", weight="medium"),
            rx.cond(
                voice_follows_avatar,
                rx.text(
                    rx.cond(CreativeState.voice_gender == "female", "· de mujer", "· de hombre"),
                    size="2",
                    color=T.TEXT_MUTED,
                ),
            ),
            spacing="1",
        ),
        rx.cond(
            ~voice_follows_avatar,
            rx.segmented_control.root(
                rx.segmented_control.item("Femenina", value="female"),
                rx.segmented_control.item("Masculina", value="male"),
                value=CreativeState.voice_gender,
                on_change=CreativeState.set_voice_gender,
                size="2",
            ),
        ),
        rx.select.root(
            rx.select.trigger(placeholder="Elige la voz", width="100%"),
            rx.select.content(
                rx.foreach(
                    CreativeState.visible_voices,
                    lambda voice: rx.select.item(voice["name"], value=voice["id"]),
                ),
            ),
            value=CreativeState.voice_id,
            on_change=CreativeState.set_voice_id,
        ),
        spacing="2",
        width="100%",
        align_items="start",
    )


def _avatar_section() -> rx.Component:
    """The presenter — a described woman or man, or a custom person (human avatar); or
    an animated character, described or animated from the operator's image — and, on
    OmniHuman (§ 2026-10-16), the voice that reads the script."""
    custom = rx.vstack(
        rx.text_area(
            value=CreativeState.human_avatar_prompt,
            on_change=CreativeState.set_human_avatar_prompt,
            placeholder=(
                "Describe a la persona: mujer de unos 30 años, pelo rizado castaño, blusa "
                "verde, sonriente, en una cocina luminosa…"
            ),
            width="100%",
            rows="3",
            max_length=600,
        ),
        rx.text(
            "Creamos una persona sintética (no es nadie real) para el video.",
            size="1",
            color=T.TEXT_MUTED,
        ),
        spacing="2",
        width="100%",
        align_items="start",
    )
    animated = rx.vstack(
        rx.text("Personaje", size="2", weight="medium"),
        rx.segmented_control.root(
            rx.segmented_control.item("Generado por IA", value="ai"),
            rx.segmented_control.item("Desde una imagen", value="image"),
            value=CreativeState.avatar_source,
            on_change=CreativeState.set_avatar_source,
        ),
        rx.cond(
            CreativeState.avatar_source == "ai",
            rx.text_area(
                value=CreativeState.avatar_prompt,
                on_change=CreativeState.set_avatar_prompt,
                placeholder=(
                    "Describe al personaje: una hamburguesa sonriente con gorra roja, "
                    "un chef bigotón con delantal verde…"
                ),
                width="100%",
                rows="3",
                max_length=600,
            ),
            rx.vstack(
                rx.cond(
                    CreativeState.avatar_image_key != "",
                    _file_chip(CreativeState.avatar_image_name, CreativeState.clear_avatar_image),
                    _upload_zone(
                        "creative_avatar",
                        "Sube la imagen del personaje (tu mascota, una ilustración)",
                        CreativeState.handle_avatar_upload,
                        multiple=False,
                    ),
                ),
                _brand_media_picker(
                    CreativeState.brand_media_choices,
                    "avatar",
                    CreativeState.use_brand_avatar_image,
                    "O elige de tu marca",
                ),
                rx.checkbox(
                    "Tengo derecho a animar esta imagen (no es la foto de una persona real "
                    "sin su permiso).",
                    checked=CreativeState.avatar_rights_confirmed,
                    on_change=CreativeState.set_avatar_rights_confirmed,
                    size="2",
                ),
                spacing="2",
                width="100%",
                align_items="start",
            ),
        ),
        spacing="2",
        width="100%",
        align_items="start",
    )
    human = rx.vstack(
        rx.text("Presentador", size="2", weight="medium"),
        rx.segmented_control.root(
            rx.segmented_control.item("Mujer", value="female"),
            rx.segmented_control.item("Hombre", value="male"),
            rx.segmented_control.item("Personalizado", value="custom"),
            value=CreativeState.human_avatar_mode,
            on_change=CreativeState.set_human_avatar_mode,
            size="2",
        ),
        rx.cond(
            CreativeState.human_avatar_mode == "custom",
            custom,
            rx.text(
                "Una persona sintética (no es nadie real) generada con IA para tu video. Si "
                "quieres elegir cómo se ve, usa «Personalizado».",
                size="1",
                color=T.TEXT_MUTED,
            ),
        ),
        spacing="2",
        width="100%",
        align_items="start",
    )
    voice = rx.cond(
        CreativeState.voices_loading,
        rx.hstack(
            loading_spinner("sm"),
            rx.text("Cargando las voces…", size="2", color=T.TEXT_MUTED),
            spacing="2",
            align="center",
        ),
        rx.cond(
            CreativeState.voices_error != "",
            callout(CreativeState.voices_error, "warn"),
            _voice_select(),
        ),
    )
    return rx.vstack(
        rx.cond(CreativeState.brief_kind == "avatar_video", human, animated),
        rx.cond(
            CreativeState.video_reads_with_voice,
            rx.vstack(
                voice,
                _subtitles_switch(),
                callout(
                    "Tu presentador dice el guion con la voz elegida, con los labios "
                    "sincronizados. Hasta un minuto de guion; el video tarda unos minutos.",
                    "info",
                ),
                spacing="4",
                width="100%",
                align_items="start",
            ),
            callout(
                "El video se arma con tu presentador, tus productos y tu fondo. Por ahora sale "
                "sin voz y dura como máximo 12 s: el guion queda en el texto de la publicación.",
                "info",
            ),
        ),
        spacing="4",
        width="100%",
        align_items="start",
    )


def _subtitles_switch() -> rx.Component:
    """Subtitles of what the presenter says (m-24828920), on or off for this video."""
    return rx.vstack(
        rx.el.label(
            rx.hstack(
                rx.switch(
                    checked=CreativeState.media_subtitles,
                    on_change=CreativeState.set_media_subtitles,
                ),
                rx.text("Subtítulos", size="2"),
                class_name="q-tap-phone",
                spacing="2",
                align="center",
            ),
            display="contents",
            cursor="pointer",
        ),
        rx.text(
            "Lo que dice el presentador, escrito en el video con la tipografía y los colores "
            "de tu marca.",
            size="1",
            color=T.TEXT_MUTED,
        ),
        spacing="1",
        width="100%",
        align_items="start",
    )


def _error_attrs(field_id: str, error: rx.Var) -> dict[str, rx.Var]:
    """What ties a field to the error line under it (m-25434925)."""
    return {
        "aria-invalid": rx.cond(error != "", "true", "false"),
        "aria-describedby": rx.cond(error != "", f"{field_id}-error", ""),
    }


def _script_source() -> rx.Component:
    """Claude writes the script to the chosen length, or the operator writes it and the
    avatar reads it word for word."""
    return rx.vstack(
        # UX review (N12): the text toggles the switch too, a ≥ 44 px target with a name
        rx.el.label(
            rx.hstack(
                rx.switch(
                    checked=CreativeState.own_script_on,
                    on_change=CreativeState.set_own_script_on,
                    aria_label="Escribir mi propio guion",
                ),
                rx.text("Escribir mi propio guion", size="2"),
                spacing="2",
                align="center",
                min_height="44px",
            ),
            cursor="pointer",
        ),
        rx.cond(
            CreativeState.own_script_on,
            rx.vstack(
                rx.text_area(
                    value=CreativeState.own_script,
                    on_change=CreativeState.set_own_script,
                    id=OWN_SCRIPT_FIELD_ID,
                    placeholder="Lo que va a decir el avatar, palabra por palabra.",
                    width="100%",
                    rows="5",
                    max_length=2000,
                    custom_attrs=_error_attrs(OWN_SCRIPT_FIELD_ID, CreativeState.own_script_error),
                ),
                field_error(
                    CreativeState.own_script_error, error_id=f"{OWN_SCRIPT_FIELD_ID}-error"
                ),
                spacing="1",
                width="100%",
                align_items="start",
            ),
            _duration_select(),
        ),
        spacing="2",
        width="100%",
        align_items="start",
    )


def _seconds_items(values: tuple[str, ...]) -> list[rx.Component]:
    """A duration control's options, «15 s»: number and unit joined by a no-break space,
    so a phone-width segment never splits them over two lines (m-24820845)."""
    return [rx.segmented_control.item(f"{s}\u00a0s", value=s) for s in values]


def _duration_select() -> rx.Component:
    """The avatar's length when Claude writes the script. The label sits above the
    control, as in `_field`, so the control has the full width and a phone never splits
    «15 s» over two lines (m-24820845)."""
    return rx.vstack(
        rx.text("Duración", size="2", weight="medium"),
        # CREAR-5: a presenter offers only the lengths the month still pays for
        rx.segmented_control.root(
            rx.foreach(
                CreativeState.duration_choices,
                lambda s: rx.segmented_control.item(s + "\u00a0s", value=s),
            ),
            value=CreativeState.media_duration,
            on_change=CreativeState.set_media_duration,
            class_name="q-seg-fit q-seg-fit--nowrap q-tap-phone",
        ),
        spacing="1",
        width="100%",
        align_items="start",
    )


# -- the sections (§ request 2026-10-08: one view with numbered sections replaced the
# step-by-step wizard). Which sections a kind shows: `creative_state.generator_sections`.


def _section(
    key: str,
    title: str | rx.Var | None,
    subtitle: str | rx.Var,
    *body: rx.Component,
    lead: rx.Component | None = None,
    title_id: str | None = None,
) -> rx.Component:
    """One section: its title and help, then its fields; `title` is None when the step's
    own title already says it. It is the body of its own view since 2026-10-14 (the
    view's card frames it and the step bar numbers it); shown only when the chosen kind
    uses it. `lead`, when given, goes above the title."""
    return rx.cond(
        CreativeState.gen_sections.contains(key),
        rx.vstack(
            *([lead] if lead is not None else []),
            rx.vstack(
                *(
                    []
                    if title is None
                    else [
                        rx.heading(
                            title, size="4", as_="h3", **({"id": title_id} if title_id else {})
                        )
                    ]
                ),
                rx.text(subtitle, size="2" if title is None else "1", color=T.TEXT_MUTED),
                spacing="0",
                align_items="start",
            ),
            *body,
            spacing="4",
            width="100%",
            align_items="start",
        ),
    )


_CATALOG_HOVER_JS = _asset_script("catalog-hover.js")


def _catalog_card(item: rx.Var[dict[str, str]]) -> rx.Component:
    """«Mi catálogo»: one product as a large card (§ request 2026-10-19, option A) — its
    photo big with what it has in the corner, the name and a check under it, no price.
    On hover its other photos follow one another (`assets/catalog-hover.js`), the dots
    under the name marking which."""
    selected = CreativeState.selected_product_id == item["id"]
    photos = item["photo_keys"].to(str).split("\n")
    return rx.box(
        choice_card(
            rx.box(
                rx.cond(
                    item["photo_key"] != "",
                    rx.foreach(
                        photos,
                        lambda key, i: rx.image(
                            src=rx.get_upload_url(key),
                            alt=item["name"],
                            loading="lazy",
                            class_name=rx.cond(i == 0, "q-cr-cat-photo is-on", "q-cr-cat-photo"),
                        ),
                    ),
                    rx.center(rx.icon("image-off", size=22, color=T.TEXT_FAINT), height="100%"),
                ),
                rx.cond(
                    item["counts_label"] != "",
                    rx.text(item["counts_label"], class_name="q-cr-mark q-cr-cat-count"),
                ),
                class_name="q-cr-cat-photos",
            ),
            rx.hstack(
                rx.text(
                    item["name"],
                    size="2",
                    weight="medium",
                    white_space="nowrap",
                    overflow="hidden",
                    text_overflow="ellipsis",
                    min_width="0",
                ),
                rx.spacer(),
                rx.cond(
                    selected,
                    rx.icon("circle-check", size=T.ICON_SM, color=T.tone_color("accent", 11)),
                ),
                align="center",
                width="100%",
                padding="0.45rem 0.25rem 0.2rem",
            ),
            rx.cond(
                photos.length() > 1,
                rx.hstack(
                    rx.foreach(
                        photos,
                        lambda _, i: rx.box(
                            class_name=rx.cond(i == 0, "q-cr-cat-dot is-on", "q-cr-cat-dot")
                        ),
                    ),
                    spacing="1",
                    padding="0 0.25rem 0.25rem",
                ),
            ),
            key=item["id"],
            selected=selected,
            on_select=CreativeState.pick_catalog_product(item["id"]),
            padding="0.3rem",
            width="100%",
            aria_label=item["name"],
        ),
        class_name="q-cr-cat-card",
        width="100%",
    )


def _own_photo_switch() -> rx.Component:
    """«Usar mi foto» (m-25017286): the text goes on the owner's one photo, unchanged, and
    it uses no creation (ADR 49 #12)."""
    return rx.vstack(
        _switch_row("Usar mi foto", CreativeState.own_photo_on, CreativeState.set_ad_own_photo),
        rx.text(
            "Tu foto queda igual. No gasta creaciones.",
            size="1",
            color=T.TEXT_MUTED,
        ),
        spacing="0",
        width="100%",
        class_name="q-cr-own-photo",
    )


def _own_photo_lead() -> rx.Component:
    """Above the advertising image's title: the switch with one photo; with several, how
    to get it."""
    return rx.cond(
        CreativeState.own_photo_offered,
        _own_photo_switch(),
        rx.cond(
            CreativeState.own_photo_needs_one,
            rx.text(OWN_PHOTO_ONE_TEXT, size="1", color=T.TEXT_MUTED),
        ),
    )


#: m-25017286: the switch is hidden with two or more photos — how to get it back.
OWN_PHOTO_ONE_TEXT = "Para usarla tal cual, deja solo una foto."


#: m-25434925: the visible title that names the context field.
CONTEXT_TITLE_ID = "q-context-title"


def _section_topic() -> rx.Component:
    # § request 2026-10-06: not a topic or a product name — the general context of what
    # the operator wants, in their own words. Objetivo was asked here until 2026-10-05;
    # the brief keeps `brief_objective` at its default.
    # § request 2026-10-20: the second-to-last view of every option (after «Datos
    # clave»); the flyer's context is its scene, asked here too since that day
    flyer = CreativeState.brief_kind == "static_flyer"
    own = flyer & CreativeState.own_photo_on
    attrs = {
        "aria-labelledby": CONTEXT_TITLE_ID,
        **_error_attrs(CONTEXT_FIELD_ID, CreativeState.context_error),
    }
    return _section(
        "topic",
        rx.cond(
            own,
            "¿Qué dice tu publicación?",
            rx.match(
                CreativeState.gen_category,
                ("script", "¿Qué quieres en el guion?"),
                ("image", "Describe la escena"),
                ("template", "¿Qué quieres en la publicación?"),
                ("carousel", "¿De qué trata el carrusel?"),
                ("clip", "¿Qué quieres en el clip?"),
                "¿Qué quieres en el video?",
            ),
        ),
        rx.cond(
            own,
            "Escribe lo que va encima de tu foto: el producto, la promoción o cómo pedir. "
            "Tu foto queda igual.",
            rx.cond(
                flyer,
                "Qué se ve, dónde y cómo se siente. Es lo único obligatorio. Si tu producto "
                "tiene precio, lo ponemos en la imagen.",
                "Un contexto general: de qué trata, qué debe transmitir, a quién le habla y "
                "cualquier detalle que importe. Es lo único obligatorio.",
            ),
        ),
        _carried_text_notice(),
        rx.vstack(
            rx.cond(
                flyer,
                rx.text_area(
                    value=CreativeState.ad_scene_prompt,
                    on_change=CreativeState.set_ad_scene_prompt,
                    on_blur=CreateDataNoticeState.check,
                    id=CONTEXT_FIELD_ID,
                    custom_attrs=attrs,
                    placeholder=rx.cond(
                        own,
                        "Ej.: Shawarma mixto + bebida, solo este viernes. Pide por WhatsApp.",
                        "Una mano sosteniendo el vaso a la altura del pecho, de frente, con el "
                        "local desenfocado detrás y luz cálida…",
                    ),
                    width="100%",
                    rows="5",
                    max_length=600,
                ),
                rx.text_area(
                    value=CreativeState.brief_topic,
                    on_change=CreativeState.set_brief_topic,
                    on_blur=CreateDataNoticeState.check,
                    id=CONTEXT_FIELD_ID,
                    custom_attrs=attrs,
                    placeholder=(
                        "Ej.: quiero mostrar nuestra hamburguesa doble con papas, en promo solo "
                        "este fin de semana. Que se sienta antojable y cercano, para gente joven "
                        "que pide a domicilio, y que cierre invitando a pedir por WhatsApp."
                    ),
                    width="100%",
                    rows="7",
                ),
            ),
            field_error(CreativeState.context_error, error_id=f"{CONTEXT_FIELD_ID}-error"),
            spacing="1",
            width="100%",
            align_items="start",
        ),
        data_notice(),
        _context_ai_tools(),
        # m-25026509: only a clip asks who the video talks to — in plain view, under the
        # sentence and «Mejorar mi texto», so both stay on the first screen
        rx.cond(
            CreativeState.brief_kind == "clip", audience_question("clip-audience", closable=True)
        ),
        lead=_own_photo_lead(),
        title_id=CONTEXT_TITLE_ID,
    )


NEW_VERSION_LABEL = "Hacer otra versión de esta"
NEW_PIECE_LABEL = "Crear una publicación nueva"
#: review 2026-11-04 B8: «Borrarlo» read alone under the notice — say what goes.
CLEAR_CARRIED_TEXT_LABEL = "Borrar este texto"
CARRIED_TEXT_NOTICE = "Este texto viene de tu publicación anterior."


def _carried_text_notice() -> rx.Component:
    """UX review 2026-11-03: after «Hacer otra versión de esta» the owner changed the
    kind and the last piece's text is still in the field — said, with one way out."""
    return rx.cond(
        CreativeState.carried_text_notice,
        rx.vstack(
            callout(CARRIED_TEXT_NOTICE, "info"),
            rx.button(
                rx.icon("eraser", size=T.ICON_SM),
                CLEAR_CARRIED_TEXT_LABEL,
                variant="soft",
                color_scheme="gray",
                size="2",
                min_height="44px",
                on_click=CreativeState.clear_carried_text,
            ),
            spacing="2",
            width="100%",
            align_items="start",
        ),
    )


#: m-25017274: what «Mejorar mi texto» says around its three cards.
ENHANCE_LABEL = "Mejorar mi texto"
ENHANCE_HINT = (
    "Te proponemos versiones con lo que sabemos de tu marca, sin inventar precios ni "
    "promociones. No gasta creaciones."
)
ENHANCE_PICK_TITLE = "Elige una versión"
ENHANCE_PICK_HINT = (
    "Con «Usar esta versión» la pasamos a tu texto. Puedes cambiarla antes de crear."
)
ENHANCE_AGAIN_LABEL = "Ver otras versiones"
ENHANCE_RESTORE_LABEL = "Volver a mi texto"


def _context_ai_tools() -> rx.Component:
    """What stays under the context field: «Volver a mi texto» — it edits the work, so it
    is not a suggestion. «Mejorar mi texto» and its versions moved to «Qualify te
    sugiere» (m-25249767, `_context_suggestions`)."""
    return rx.cond(
        (CreativeState.context_before_enhance != "")
        & ~CreativeState.context_is_original
        & ~CreativeState.context_enhancing,
        rx.button(
            rx.icon("undo-2", size=T.ICON_SM),
            ENHANCE_RESTORE_LABEL,
            variant="ghost",
            color_scheme="gray",
            size="2",
            min_height=T.TAP,
            on_click=CreativeState.undo_enhance_context,
        ),
    )


# -- «Qualify te sugiere» (m-25249767, docs/design-system.md §11.4) -----------------------
#
# Crear's AI help, gathered in the panel beside the work: «Mejorar mi texto» and its
# versions (m-25017274) — the same handlers, no new model call (founder, 2026-12-06,
# decision 1) — and, last and without ✦, «Pedir más» when the month ran out
# (decision 2). The field keeps only «Volver a mi texto»: it edits the work.

ENHANCE_USE_LABEL = "Usar esta versión"
ENHANCE_USED_LABEL = "Ya está en tu texto"
ENHANCE_THINKING = "Pensando otras formas de decirlo…"
ENHANCE_RETRY_LABEL = "Reintentar"
ENHANCE_ASK_TITLE = "¿Otra forma de decirlo?"
ENHANCE_IDLE_TITLE = "Aquí verás versiones de tu texto"
ENHANCE_IDLE_TEXT = (
    "Cuando escribas de qué trata tu publicación, aquí te proponemos otras formas de "
    "decirlo con lo que sabemos de tu marca."
)
ENHANCE_VERSION_FALLBACK = "Versión"


def _context_field_shown() -> rx.Var[bool]:
    """The context field is on screen: «Qué decir» with its topic, or the Clip editor's
    general panel (its topic moved there, ED-06). Not in the ideas, the groups, the
    result or the photos chosen in Galería."""
    from .create_gallery_state import CreateGalleryState  # noqa: PLC0415 — as generator_page

    on_step = (
        (CreativeState.gen_step_key == "say") & CreativeState.gen_sections.contains("topic")
    ) | (CreativeState.clip_editor_shown & (CreativeState.gen_step_key == "show"))
    return (
        (CreativeState.gen_mode == "create")
        & (CreativeState.generator_view != "result")
        & ~CreateGalleryState.active
        & on_step
    )


def _context_cards_on() -> rx.Var[bool]:
    """The cards of the last press, until the owner edits the text (UX review)."""
    return (CreativeState.context_versions.length() > 0) & ~CreativeState.context_text_edited


def _context_suggestion(version: rx.Var[dict[str, str]], index: rx.Var[int]) -> rx.Component:
    """One version: its approach as the label, the whole text, «Usar esta versión» —
    fills the field (`choose_context_version`), folds the phone's sheet and puts the
    focus there."""
    return suggestion_card(
        rx.cond(version["label"] != "", version["label"], ENHANCE_VERSION_FALLBACK),
        rx.text(version["text"], white_space="pre-wrap"),
        use_label=rx.cond(
            CreativeState.context_chosen == index, ENHANCE_USED_LABEL, ENHANCE_USE_LABEL
        ),
        on_use=CreativeState.choose_context_version(index),
        fills=CONTEXT_FIELD_ID,
        disabled=CreativeState.context_enhancing,
    )


def _context_suggestions() -> rx.Component:
    """«Mejorar mi texto» in the panel (§11.4 states): working → spinner and words;
    cards → «Elige una versión», the cards and «Ver otras versiones»; nothing yet → a
    compact empty state whose one button asks; a failure → `warn` with «Reintentar»."""
    enhancing = CreativeState.context_enhancing
    ask = empty_state(
        "pen-line",
        ENHANCE_ASK_TITLE,
        ENHANCE_HINT,
        rx.button(
            rx.icon("sparkles", size=T.ICON_SM),
            ENHANCE_LABEL,
            variant="soft",
            size="2",
            min_height=T.TAP,
            on_click=CreativeState.enhance_context(False),
        ),
        compact=True,
    )
    cards = rx.vstack(
        rx.text(ENHANCE_PICK_TITLE, size="2", weight="medium"),
        rx.text(ENHANCE_PICK_HINT, size="1", color=T.TEXT_MUTED),
        rx.foreach(CreativeState.context_versions, _context_suggestion),
        rx.cond(
            CreativeState.context_enhance_note != "",
            callout(CreativeState.context_enhance_note, "warn"),
        ),
        rx.button(
            rx.icon("refresh-cw", size=T.ICON_SM),
            ENHANCE_AGAIN_LABEL,
            variant="ghost",
            color_scheme="gray",
            size="2",
            min_height=T.TAP,
            margin="0",
            loading=enhancing,
            on_click=CreativeState.enhance_context(True),
        ),
        spacing="3",
        width="100%",
        align_items="start",
    )
    return rx.el.div(
        rx.cond(
            enhancing & ~_context_cards_on(),
            rx.hstack(
                loading_spinner("sm"),
                rx.text(ENHANCE_THINKING, size="2", color=T.TEXT_MUTED),
                spacing="2",
                align="center",
                role="status",
            ),
            # a failure offers «Reintentar» below instead of a second «Mejorar mi texto»
            rx.cond(
                _context_cards_on(),
                cards,
                rx.cond(CreativeState.context_enhance_error == "", ask),
            ),
        ),
        rx.cond(
            CreativeState.context_enhance_error != "",
            rx.vstack(
                callout(CreativeState.context_enhance_error, "warn"),
                rx.button(
                    rx.icon("rotate-ccw", size=T.ICON_SM),
                    ENHANCE_RETRY_LABEL,
                    variant="ghost",
                    color_scheme="gray",
                    size="2",
                    min_height=T.TAP,
                    margin="0",
                    loading=enhancing,
                    on_click=CreativeState.enhance_context(False),
                ),
                spacing="2",
                width="100%",
                align_items="start",
            ),
        ),
        # polite: a screen reader hears the cards arrive (m-25017274)
        aria_live="polite",
        width="100%",
        display="flex",
        flex_direction="column",
        gap="var(--space-3)",
    )


def _any_exhausted() -> rx.Var[str]:
    """Which counter is at 0 on the summary or the parts' review ("" = none)."""
    return rx.cond(
        CreativeState.gen_exhausted != "", CreativeState.gen_exhausted, CreativeState.reel_exhausted
    )


def _assist_shown() -> rx.Var[bool]:
    """Crear draws the panel and its toggle only where it has something to suggest:
    the wizard's steps (Galería's own screen, Variaciones and Descubrir ideas have no AI
    help), or whenever a counter is at 0 («Pedir más», §11.12-c)."""
    from .create_gallery_state import CreateGalleryState  # noqa: PLC0415 — as generator_page

    wanted = ((CreativeState.gen_mode == "create") & ~CreateGalleryState.active) | (
        _any_exhausted() != ""
    )
    # m-25195547: nothing to suggest while the form is not there
    return wanted & ~_style_blocked()


def _assist_idle() -> rx.Var[bool]:
    """Nothing to suggest on this step (no context field, no counter at 0): the column
    starts closed (§11.12-c, m-25418625)."""
    return ~_context_field_shown() & (_any_exhausted() == "")


def _create_assistant() -> rx.Component:
    """Crear's `assistant_panel`: the text help where the context field is, a compact
    empty state elsewhere, and «Pedir más» last when a counter is at 0."""
    exhausted = _any_exhausted()
    count = rx.cond(
        _context_field_shown() & _context_cards_on(),
        CreativeState.context_versions.length().to_string(),
        rx.cond(exhausted != "", "1", ""),
    )
    return assistant_panel(
        rx.cond(
            _context_field_shown(),
            _context_suggestions(),
            empty_state("pen-line", ENHANCE_IDLE_TITLE, ENHANCE_IDLE_TEXT, compact=True),
        ),
        rx.cond(exhausted != "", ask_more_card(exhausted)),
        count=count,
        idle=_assist_idle(),
    )


def _section_channel() -> rx.Component:
    # Destino was asked here until 2026-10-05; the brief keeps `brief_intent` at its
    # default.
    return _section(
        "channel",
        None,  # the step is already «Cómo la quieres»
        "El formato en que sale. Ya elegimos uno por ti; cámbialo si quieres.",
        form_field(
            "Tipo de publicación",
            rx.select.root(
                rx.select.trigger(
                    width="100%", aria_label="Tipo de publicación", class_name="q-tap-phone"
                ),
                rx.select.content(
                    rx.foreach(
                        CreativeState.content_type_choices,
                        lambda pair: rx.select.item(pair[1], value=pair[0]),
                    ),
                    class_name="q-tap-phone",
                ),
                value=CreativeState.brief_content_type,
                on_change=CreativeState.set_content_type,
            ),
        ),
        # UX review (N12): one option per line, so a long name such as «Reel (video
        # corto) 9:16» never pushes the screen sideways at 360 px
        form_field(
            "Formato",
            rx.radio_group.root(
                rx.foreach(
                    CreativeState.format_options,
                    lambda option: rx.radio_group.item(
                        option[1], value=option[0], min_height="44px"
                    ),
                ),
                value=CreativeState.effective_format,
                on_change=CreativeState.set_brief_format,
                size="3",
                aria_label="Formato",
            ),
        ),
        # § request 2026-10-14: the script's length is asked here, with the format
        rx.cond(
            CreativeState.brief_kind == "creator_script",
            form_field(
                "Duración",
                rx.segmented_control.root(
                    *_seconds_items(DURATIONS),
                    value=CreativeState.media_duration,
                    on_change=CreativeState.set_media_duration,
                    size="2",
                    aria_label="Duración",
                    class_name="q-seg-fit q-seg-fit--nowrap q-tap-phone",
                ),
            ),
        ),
        # § request 2026-10-23: a clip's length, from 5 s up to 15 s. B6 (m-25048789): the
        # editor's video made here lasts what its timeline lasts — no «Duración»
        rx.cond(
            (CreativeState.brief_kind == "clip") & ~CreativeState.clip_edit_local,
            form_field(
                "Duración",
                # CREAR-5 v2: only the lengths the month can pay for
                rx.vstack(
                    rx.segmented_control.root(
                        rx.foreach(
                            CreativeState.clip_duration_choices,
                            lambda s: rx.segmented_control.item(s + "\u00a0s", value=s),
                        ),
                        value=CreativeState.clip_duration,
                        on_change=CreativeState.set_clip_duration,
                        size="2",
                        aria_label="Duración",
                        class_name="q-seg-fit q-seg-fit--nowrap q-tap-phone",
                    ),
                    # VE-21 U1: the seconds this length will use, before creating it
                    rx.cond(
                        CreativeState.video_seconds_notice != "",
                        rx.text(
                            CreativeState.video_seconds_notice,
                            size="1",
                            color=T.TEXT_MUTED,
                            aria_live="polite",
                        ),
                    ),
                    spacing="2",
                    width="100%",
                    align_items="start",
                ),
            ),
        ),
        # The clip's «Con sonido» (§ request 2026-10-23) is behind «Más opciones» in
        # `_step_how` (UX review 2026-10-24, finding 4).
    )


#: What «Con sonido» adds (§ request 2026-10-23; wording from the UX review 2026-10-24,
#: finding 4 — no line about models that make no sound: a kind that cannot bring sound
#: does not show the switch).
_AUDIO_HINT = "Sonido de ambiente y voces, creados junto con el video."


def _audio_switch(*, checked: object, on_change: object) -> rx.Component:
    """«Con sonido»: the sound the video model makes with the video (clip and the
    gallery's animated slide)."""
    return rx.vstack(
        # UX review (N12): the text toggles the switch too, a ≥ 44 px target with a name
        rx.el.label(
            rx.hstack(
                rx.switch(checked=checked, on_change=on_change, size="2", aria_label="Con sonido"),
                rx.text("Con sonido", size="2"),
                spacing="2",
                align="center",
                min_height="44px",
            ),
            cursor="pointer",
        ),
        rx.text(_AUDIO_HINT, size="1", color=T.TEXT_MUTED),
        spacing="1",
        width="100%",
    )


#: UX review 2026-11-03: the words are the opening line and the invitation to buy of the
#: text Qualify proposes (`qualify_creative.subtitles.clip_cues`), laid on the clip when
#: it is created — not words the owner wrote.
CLIP_SUBTITLES_LABEL = "Poner en el video la frase inicial y la invitación a comprar"
CLIP_SUBTITLES_HINT = (
    "Con la letra y los colores de tu marca. Las ves en el video antes de aprobarlo."
)
_CLIP_SUBTITLES_HINT_ID = "q-clip-subtitles-hint"


def _clip_subtitles_switch() -> rx.Component:
    """The clip's subtitles (founder, 2026-11-03): off by default; the words are laid
    over the finished clip, never drawn by the video model."""
    return rx.vstack(
        # UX review (N12): the text toggles the switch too, a ≥ 44 px target with a name
        rx.el.label(
            rx.hstack(
                rx.switch(
                    checked=CreativeState.clip_subtitles,
                    on_change=CreativeState.set_clip_subtitles,
                    size="2",
                    aria_label=CLIP_SUBTITLES_LABEL,
                    custom_attrs={"aria-describedby": _CLIP_SUBTITLES_HINT_ID},
                ),
                rx.text(CLIP_SUBTITLES_LABEL, size="2", min_width="0"),
                spacing="2",
                align="center",
                min_height="44px",
            ),
            cursor="pointer",
        ),
        rx.text(CLIP_SUBTITLES_HINT, size="1", color=T.TEXT_MUTED, id=_CLIP_SUBTITLES_HINT_ID),
        spacing="1",
        width="100%",
    )


def _section_presenter() -> rx.Component:
    """The two avatar kinds only: who presents the video (and, on OmniHuman, with
    which voice)."""
    return _section(
        "presenter",
        "¿Quién lo presenta?",
        rx.cond(
            CreativeState.video_reads_with_voice,
            "El presentador y la voz que va a leer el guion.",
            "Cómo es la persona o el personaje que aparece en el video.",
        ),
        _avatar_section(),
    )


def _template_details() -> rx.Component:
    """The template kind: the catalog product's photos already count; the operator may
    add more for THIS piece (the template takes 2 to 4)."""
    return rx.vstack(
        # § 2026-10-13: no «Sin producto del catálogo» note — only what the piece uses
        rx.cond(
            CreativeState.selected_product_id != "",
            callout(
                rx.text(
                    "Tu producto: ",
                    rx.text.strong(CreativeState.brief_product_ref),
                    rx.cond(
                        CreativeState.template_photo_count == 1,
                        " · 1 foto",
                        rx.text.span(" · ", CreativeState.template_photo_count, " fotos"),
                    ),
                    size="2",
                ),
                "info",
                icon="package",
            ),
        ),
        _products_upload("Fotos de la publicación"),
        _upload_error(),
        spacing="3",
        width="100%",
        align_items="start",
    )


#: Title + help of the kind's own section.
_DETAILS_HEADINGS: dict[str, tuple[str, str]] = {
    "creator_script": (
        "El guion",
        "Generamos lo que dice la persona, toma por toma, y el texto de la publicación.",
    ),
    "static_flyer": ("El anuncio", "Con qué fotos y qué escena armamos la imagen."),
    "template": ("Tus fotos", "Necesita al menos 2 fotos; las del catálogo ya cuentan."),
    "carousel": (
        "Las diapositivas",
        "Imágenes generadas, videos animados o publicaciones que ya hiciste, en el orden "
        "en que salen.",
    ),
    "video": (clip_gallery_vm.TITLE, AVATAR_REF_HINT),
    "clip": (
        "Fotogramas",
        "La foto con la que empieza el clip y, si quieres, con la que termina.",
    ),
}


def _details_heading(index: int) -> rx.Var[str]:
    return rx.match(
        CreativeState.brief_kind,
        ("creator_script", _DETAILS_HEADINGS["creator_script"][index]),
        ("static_flyer", _DETAILS_HEADINGS["static_flyer"][index]),
        ("template", _DETAILS_HEADINGS["template"][index]),
        ("carousel", _DETAILS_HEADINGS["carousel"][index]),
        ("clip", _DETAILS_HEADINGS["clip"][index]),
        _DETAILS_HEADINGS["video"][index],
    )


def _section_details() -> rx.Component:
    """What the chosen kind takes beyond the brief (the presenter has its own section),
    and the brand's own resources for any kind."""
    return _section(
        "details",
        _details_heading(0),
        _details_heading(1),
        rx.match(
            CreativeState.brief_kind,
            ("static_flyer", _ad_image_section()),
            ("template", _template_details()),
            ("carousel", _carousel_section()),
            rx.vstack(
                # CREAR-2: the script is asked in step 2, «Qué decir»
                # round 13 (Deivid): like the Clip — ONE references section, its reference
                # video among them; the brand resources stay under «Más opciones»
                _images_section(video=True),
                rx.divider(),
                _more_options(
                    CreativeState.show_more_open,
                    CreativeState.toggle_show_more,
                    "Tus fotos de marca. Puedes crear sin tocarlas.",
                    rx.vstack(
                        _brand_resources(folded=False),
                        spacing="4",
                        align_items="start",
                        width="100%",
                    ),
                ),
                spacing="4",
                align_items="start",
                width="100%",
            ),
        ),
        # a real creator's script takes no brand resources (§ request 2026-10-08): they
        # record with whatever they have
        # A clip has the same resources in its own «Referencias» view.
        # an avatar's are behind its «Más opciones», above
        rx.cond(
            (CreativeState.brief_kind != "creator_script")
            & (CreativeState.brief_kind != "clip")
            & (CreativeState.gen_category != "video"),
            rx.fragment(
                rx.cond(CreativeState.brand_media_items.length() > 0, rx.divider()),
                _brand_resources(),
            ),
        ),
    )


def _highlight_field(
    label: str,
    field_id: str,
    control: rx.Component,
) -> rx.Component:
    """One labelled half of a «Datos clave» row (CREAR-6: a visible label, not only a
    placeholder)."""
    return rx.vstack(
        rx.el.label(label, html_for=field_id, class_name="q-cr-highlight-label"),
        control,
        spacing="1",
        width="100%",
        align_items="start",
    )


def _highlight_row(row: rx.Var[dict[str, str]], index: rx.Var[int]) -> rx.Component:
    """One fact of «Datos clave» (CREAR-6, m-24842980): «¿Qué dato?» and «¿Cuánto o
    cuál?», each with its label — side by side on a wide screen, one under the other on
    a phone (`.q-cr-highlight-row`) — and a ≥ 44 px «Quitar».

    The chosen catalog product's price row (`product` marker, founder 2026-11-04) has
    no «Quitar» and a fixed «Precio»; only its value is editable, with a note below
    (`remove_highlight`/`set_highlight` refuse the rest server-side too). An owner row
    named «Precio» beside it gets a note too: the brief keeps the catalog's price."""
    key_id = f"q-cr-hl-key-{index}"
    value_id = f"q-cr-hl-value-{index}"
    hint_id = f"q-cr-hl-hint-{index}"
    from_catalog = rx.cond(row["product"], True, False)
    # «Viene de la Galería…» (or, edited, what creating does to it) under the
    # catalog row, «Ya tienes el precio…» under an
    # owner «Precio» beside it (`highlight_notes`); "" = no note
    note = CreativeState.highlight_notes[index]
    has_note = note != ""

    def value_input(**props: str) -> rx.Component:
        return rx.input(
            id=value_id,
            value=row["value"],
            on_change=lambda value: CreativeState.set_highlight(index, "value", value),
            placeholder="Ej.: 18.900, 20 %, viernes 31",
            max_length=200,
            size="3",
            width="100%",
            **props,
        )

    fields = rx.hstack(
        rx.box(
            rx.cond(
                from_catalog,
                # the catalog row's name is fixed: plain text, never an input box
                rx.vstack(
                    rx.el.span("¿Qué dato?", class_name="q-cr-highlight-label"),
                    rx.text(PRICE_FACT_LABEL, size="3", class_name="q-cr-highlight-fixed"),
                    spacing="1",
                    width="100%",
                    align_items="start",
                ),
                _highlight_field(
                    "¿Qué dato?",
                    key_id,
                    rx.input(
                        id=key_id,
                        value=row["key"],
                        on_change=lambda value: CreativeState.set_highlight(index, "key", value),
                        placeholder="Ej.: precio, descuento, fecha",
                        max_length=40,
                        size="3",
                        width="100%",
                    ),
                ),
            ),
            _highlight_field(
                "¿Cuánto o cuál?",
                value_id,
                # described by the note only when there is one: no empty attribute
                rx.cond(
                    has_note,
                    value_input(aria_describedby=hint_id),
                    value_input(),
                ),
            ),
            class_name="q-cr-highlight-row",
            flex="1",
            min_width="0",
        ),
        rx.cond(
            from_catalog,
            # same width as «Quitar», so the catalog row's fields line up with the rest
            rx.box(class_name="q-cr-highlight-spacer", aria_hidden="true"),
            rx.icon_button(
                rx.icon("x", size=16),
                on_click=CreativeState.remove_highlight(index),
                variant="ghost",
                color_scheme="gray",
                size="3",
                aria_label="Quitar este dato",
                flex_shrink="0",
            ),
        ),
        spacing="2",
        width="100%",
        align="end",
    )
    return rx.vstack(
        fields,
        rx.cond(has_note, rx.text(note, id=hint_id, size="1", color=T.TEXT_MUTED)),
        spacing="1",
        width="100%",
        align_items="start",
    )


def _phrase_chip(phrase: rx.Var[str], on_remove: rx.event.EventSpec) -> rx.Component:
    """A phrase of «Debe mencionar» / «Debe evitar» (CREAR-6): the chip itself only
    shows it — a tap to read it never removes it (UX review) — and the ✕ beside it, a
    ≥ 44 px target, removes it."""
    return rx.hstack(
        rx.el.span(phrase, class_name="q-rv-chip q-cr-phrase-chip"),
        rx.icon_button(
            rx.icon("x", size=16),
            on_click=on_remove,
            variant="ghost",
            color_scheme="gray",
            size="3",
            aria_label="Quitar «" + phrase + "»",
            flex_shrink="0",
        ),
        spacing="1",
        align="center",
    )


def _phrase_field(
    label: str,
    hint: str,
    items: rx.Var[list[str]],
    draft: rx.Var[str],
    on_change: rx.event.EventHandler,
    on_submit: rx.event.EventHandler,
    on_remove: object,
    placeholder: str,
    field_id: str = "",
) -> rx.Component:
    """«Debe mencionar» / «Debe evitar» (CREAR-6): one phrase per «Agregar» (or the
    keyboard's Intro / «Listo»), each a chip — never a single field «separado por
    comas». At `PHRASE_LIMIT` phrases the field and «Agregar» are off and the help says
    why (UX review)."""
    full = items.length() >= PHRASE_LIMIT
    return rx.vstack(
        rx.vstack(
            rx.text(label, size="2", weight="medium"),
            rx.text(
                rx.cond(full, PHRASE_LIMIT_HINT, hint),
                size="1",
                color=T.TEXT_MUTED,
                # ED-06: with 12 phrases the field is off — «Cambiar» focuses this instead
                **({"id": f"{field_id}-help", "tab_index": -1} if field_id else {}),
            ),
            spacing="0",
            align_items="start",
        ),
        rx.cond(
            items.length() > 0,
            rx.flex(
                rx.foreach(items, lambda phrase: _phrase_chip(phrase, on_remove(phrase))),
                wrap="wrap",
                gap="2",
                width="100%",
            ),
        ),
        # live test 2026-11-03: a form — Intro / «Listo» / «Agregar» send the phrase WITH
        # the submit, and the form's own submit handler empties the field in the SAME
        # tick (`reset_on_submit` → `$form.reset()`, before any server reply). The field
        # is uncontrolled (no `value`, never re-keyed), so no server update can put an
        # old phrase back while the owner types the next one («…WhatsAppCarne…»).
        rx.form(
            rx.hstack(
                rx.input(
                    name="phrase",
                    on_change=on_change,
                    enter_key_hint="done",
                    placeholder=placeholder,
                    max_length=80,
                    size="3",
                    flex="1",
                    min_width="0",
                    aria_label=label,
                    disabled=full,
                    # ED-06: «Cambiar» of its own row on «Revisa y crea» focuses it
                    **({"id": field_id} if field_id else {}),
                ),
                rx.button(
                    rx.icon("plus", size=T.ICON_SM),
                    "Agregar",
                    type="submit",
                    variant="soft",
                    size="3",
                    # never disabled by the draft: a disabled submit button stops Intro
                    # from submitting the form (HTML implicit submission) — live regression
                    # 2026-11-03; an empty phrase is ignored by the handler
                    disabled=full,
                    # a click must not take the focus: the owner keeps typing in the field
                    on_mouse_down=rx.prevent_default,
                ),
                spacing="2",
                width="100%",
            ),
            on_submit=on_submit,
            reset_on_submit=True,
            width="100%",
        ),
        spacing="2",
        width="100%",
        align_items="start",
    )


def _section_rules() -> rx.Component:
    """«Datos clave» (ex «Reglas», § request 2026-10-14 — and before «Contexto» now):
    the facts the piece must feature exactly — the price, a discount, a date… — as
    rows of name and value, or as one JSON object; then what it must say or avoid —
    CREAR-6: one labelled row per fact and one chip per phrase, never «separado por
    comas»; every control a ≥ 44 px target (`.q-cr-rules`)."""
    return rx.vstack(
        rx.vstack(
            rx.heading("Datos clave (opcional)", size="4", as_="h3"),
            rx.text(
                # m-25042541: of these, only the product's catalog price reaches the image
                "Lo que el texto de la publicación debe decir tal cual: el precio, un "
                "descuento, una fecha, un código… La IA no los cambia ni inventa otros. Sobre "
                "la imagen solo va el precio de tu producto en la Galería; los demás datos van "
                "en el texto. Revisa los dos antes de aprobar.",
                size="1",
                color=T.TEXT_MUTED,
            ),
            # CREAR-2: these facts never edit the brand
            rx.text(
                "Solo para esta publicación: tu marca no cambia.",
                size="1",
                weight="medium",
                color=T.TEXT_MUTED,
            ),
            spacing="0",
            align_items="start",
        ),
        rx.vstack(
            rx.foreach(CreativeState.brief_highlights, _highlight_row),
            rx.hstack(
                rx.button(
                    rx.icon("plus", size=T.ICON_SM),
                    "Agregar dato",
                    variant="soft",
                    color_scheme="gray",
                    size="2",
                    on_click=CreativeState.add_highlight,
                    disabled=CreativeState.brief_highlights.length() >= 12,
                    id=editor_idea_vm.RULES_ADD_ID,
                ),
                spacing="2",
                wrap="wrap",
            ),
            spacing="2",
            width="100%",
            align_items="start",
        ),
        rx.divider(),
        _phrase_field(
            "Debe mencionar",
            "Escribe una frase y toca «Agregar». Para quitarla, toca la ✕.",
            CreativeState.brief_must_mention_items,
            CreativeState.brief_must_mention_draft,
            CreativeState.set_brief_must_mention_draft,
            CreativeState.submit_must_mention,
            CreativeState.remove_must_mention,
            "Ej.: envío gratis",
            field_id=editor_idea_vm.MENTION_FIELD_ID,
        ),
        _phrase_field(
            "Debe evitar",
            "Palabras o frases que no quieres en la publicación, una por vez. "
            "Para quitarla, toca la ✕.",
            CreativeState.brief_must_avoid_items,
            CreativeState.brief_must_avoid_draft,
            CreativeState.set_brief_must_avoid_draft,
            CreativeState.submit_must_avoid,
            CreativeState.remove_must_avoid,
            "Ej.: barato",
            field_id=editor_idea_vm.AVOID_FIELD_ID,
        ),
        spacing="4",
        width="100%",
        align_items="start",
        class_name="q-cr-rules",
    )


def _campaign_view() -> rx.Component:
    """«Campaña» (m-24820838, optional): the piece joins one of the brand's campaigns, a
    new one named and coloured here, or none — the same choice the planner's drawer
    offers. It is applied once Generar created the piece, and the Planificador groups it
    with its campaign."""
    picker = rx.select.root(
        rx.select.trigger(
            placeholder="Sin campaña",
            aria_label="Campaña de la publicación",
            max_width="100%",  # a long campaign name ends in «…»
            min_height=T.TAP,
        ),
        rx.select.content(
            rx.select.item("Sin campaña", value=NO_CAMPAIGN),
            rx.cond(CreativeState.gen_campaigns.length() > 0, rx.select.separator()),
            rx.foreach(
                CreativeState.gen_campaigns,
                lambda c: rx.select.item(c.name, value=c.id),
            ),
            rx.select.separator(),
            rx.select.item("+ Nueva campaña", value=NEW_CAMPAIGN),
            class_name="q-campaign-options",
        ),
        value=CreativeState.gen_campaign,
        on_change=CreativeState.set_gen_campaign,
        size="2",
    )
    new_campaign = rx.vstack(
        rx.hstack(
            rx.input(
                value=CreativeState.gen_campaign_new_name,
                on_change=CreativeState.set_gen_campaign_new_name,
                placeholder="Nombre de la nueva campaña",
                max_length=60,
                size="2",
                flex="1",
                min_width="10rem",
                aria_label="Nombre de la nueva campaña",
            ),
            color_swatches(
                CreativeState.gen_campaign_new_color,
                CreativeState.set_gen_campaign_new_color,
                COLOR_LABELS,
                label="Color de la nueva campaña",
            ),
            align="center",
            spacing="3",
            wrap="wrap",
            width="100%",
        ),
        rx.text("Se creará al crear la publicación.", size="1", color=T.TEXT_MUTED),
        spacing="1",
        width="100%",
    )
    return rx.vstack(
        rx.vstack(
            rx.heading("Campaña (opcional)", size="4", as_="h3"),
            rx.text(
                "Agrupa la publicación con otras de la misma campaña: así se ven juntas en "
                "Tu semana. Sin campaña, la publicación queda independiente.",
                size="1",
                color=T.TEXT_MUTED,
            ),
            spacing="0",
            align_items="start",
        ),
        form_field(
            "Campaña",
            rx.vstack(
                picker,
                rx.cond(CreativeState.gen_campaign == NEW_CAMPAIGN, new_campaign),
                spacing="2",
                width="100%",
                align_items="start",
            ),
        ),
        spacing="4",
        width="100%",
        align_items="start",
    )


def _view_step(step: rx.Var[dict[str, str]]) -> rx.Component:
    """One step of the bar — the design system's stepper look (`.q-step*`), built from
    the kind's own views, so its labels are dynamic."""
    done = step["done"] == "true"
    current = step["current"] == "true"
    return rx.fragment(
        rx.cond(
            step["index"] != "0",
            rx.box(
                class_name=rx.cond(done | current, "q-step-line q-step-line--on", "q-step-line"),
                aria_hidden="true",
            ),
        ),
        rx.el.button(
            rx.box(
                rx.cond(
                    done,
                    rx.icon("check", size=12, stroke_width=3),
                    rx.text(step["number"], size="1", weight="bold", line_height="1"),
                ),
                class_name=rx.cond(
                    done,
                    "q-step-dot q-step-dot--done",
                    rx.cond(current, "q-step-dot q-step-dot--current", "q-step-dot"),
                ),
                aria_hidden="true",
            ),
            rx.text(
                step["label"],
                size="1",
                weight=rx.cond(current, "bold", "medium"),
                color=rx.cond(current | done, T.TEXT_STRONG, T.TEXT_MUTED),
                class_name="q-step-label",
            ),
            type="button",
            title=step["label"],
            class_name=rx.cond(current, "q-step q-step--current", "q-step"),
            aria_current=rx.cond(current, "step", "false"),
            on_click=CreativeState.go_to_view(step["index"]),
        ),
    )


def _view_steps() -> rx.Component:
    """The optional desktop index; the frame owns the one visible step count."""
    return rx.vstack(
        rx.box(
            rx.foreach(CreativeState.gen_view_steps, _view_step),
            class_name="q-stepper",
            role="list",
            aria_label="Pasos",
            width="100%",
        ),
        spacing="2",
        width="100%",
        align_items="start",
    )


def _has_view(view: str) -> rx.Var[bool]:
    return CreativeState.gen_step_views.contains(view)


def _reel_wait_button(label: str, on_click: rx.EventHandler, variant: str) -> rx.Component:
    return rx.button(
        label,
        variant=variant,
        size="3",
        min_height="44px",
        width=["100%", "auto"],
        on_click=on_click,
    )


def _reel_wait_actions() -> rx.Component:
    """The wait's ways forward: «Elegir otro reel» (back to the ideas, as the head's
    «‹») and «Armar sin el reel» (forget the analysis, keep the piece)."""
    return rx.flex(
        rx.cond(
            CreativeState.reel_wait_pick_other,
            _reel_wait_button(reel_wait_vm.PICK_OTHER_LABEL, CreativeState.exit_create, "outline"),
        ),
        rx.cond(
            # also whenever no loop is polling (a restart, a lost connection): a wait
            # that froze always has a way forward
            CreativeState.reel_wait_without
            | (CreativeState.reel_wait_pending & ~CreativeState.reel_poll_live),
            _reel_wait_button(reel_wait_vm.WITHOUT_LABEL, CreativeState.reel_go_without, "soft"),
        ),
        gap="0.75rem",
        wrap="wrap",
        width="100%",
    )


def _reel_wait_bar() -> rx.Component:
    """«Mirando el reel»: the stage over the bar (`progress_panel`, never a spinner),
    with the real value when the stage informs it and a creeping bar otherwise."""
    steps = CreativeState.reel_wait_steps
    return rx.cond(
        CreativeState.reel_wait_value >= 0,
        progress_panel(
            reel_wait_vm.WAIT_TITLE,
            reel_wait_vm.WAIT_DETAIL,
            value=CreativeState.reel_wait_value,
            steps=steps,
        ),
        progress_panel(
            reel_wait_vm.WAIT_TITLE, reel_wait_vm.WAIT_DETAIL, steps=steps, creep_seconds=90
        ),
    )


# -- UI-3 (m-24921077): the reel's parts in «Orden del clip» ----------------------------

#: A part's card (round 12, Deivid: «menos juntas», centred on a phone): one per row,
#: up to 18rem and centred below `sm`; 9.5rem side by side from `sm` up.
_PART_CARD_W = ["100%", "9.5rem"]
_PART_UNIT_W = ["min(100%, 18rem)", "auto"]
#: The why line: the description's clamp (`q-cr-product-name`) at 3 lines.
_WHY_CLAMP = {"WebkitLineClamp": "3"}
#: Round 15 (Deivid: «no las quiero»): no arrows on the cards. A keyboard user still
#: sees where the focus is.
_CARD_FOCUS = {
    "&:focus-visible": {"outline": "2px solid var(--q-focus-ring)", "outline_offset": "2px"}
}
#: The parts' keyboard (round 15): ←/→ with no modifier on a focused card press its
#: hidden «move» buttons (`data-part-move`) — only those keys reach the server, and the
#: page does not scroll with them. Nothing of it is on screen; a stuck part has none.
_PART_KEYS_JS = """
(function () {
  if (window.__qPartKeysV2) return;
  window.__qPartKeysV2 = true;
  document.addEventListener("keydown", function (e) {
    if (e.key !== "ArrowLeft" && e.key !== "ArrowRight") return;
    if (e.altKey || e.ctrlKey || e.metaKey || e.shiftKey) return;
    var card = e.target.closest && e.target.closest(".q-part-card");
    if (!card) return;
    e.preventDefault();
    var move = card.querySelector(
      '[data-part-move="' + (e.key === "ArrowLeft" ? "up" : "down") + '"]'
    );
    if (move) move.click();
  });
})();
"""


def _small_remove(on_click: rx.event.EventSpec, label: rx.Var[str] | str) -> rx.Component:
    """The ✕ of a tile (round 12, Deivid: «baje el tamaño a la x»): a 14 px muted icon on
    a 24 px translucent chip, inside a transparent 44 × 44 hit area in the corner."""
    return rx.el.button(
        rx.center(
            rx.icon("x", size=14),
            width="24px",
            height="24px",
            border_radius="9999px",
            background="rgba(0, 0, 0, 0.45)",
            color="rgba(255, 255, 255, 0.85)",
        ),
        type="button",
        on_click=on_click,
        aria_label=label,
        title=label,
        position="absolute",
        top="0",
        right="0",
        width="44px",
        height="44px",
        display="flex",
        align_items="center",
        justify_content="center",
        background="transparent",
        border="none",
        padding="0",
        cursor="pointer",
    )


def _part_move(direction: str, on_click: rx.event.EventSpec) -> rx.Component:
    """A hidden «move» button the keyboard script presses (never shown, never in the
    reading order): the server's `move_reel_part_up` / `move_reel_part_down`."""
    return rx.el.button(
        type="button",
        on_click=on_click,
        tab_index=-1,
        aria_hidden="true",
        display="none",
        custom_attrs={"data-part-move": direction},
    )


def _part_picture(row: rx.Var) -> rx.Component:
    """The part's scene across the card, square, cropped to fill: a frame of its cuts
    (`/avatar/frame/…`, signed; decorative, empty alt — the item's label names the
    part), or its film glyph while no frame is kept."""
    return rx.cond(
        row["thumb"] != "",
        rx.image(
            src=BACKEND_BASE + row["thumb"],
            alt="",
            width="100%",
            height="100%",
            object_fit="cover",
            loading="lazy",
        ),
        rx.center(
            rx.icon("film", size=T.ICON_MD, color=T.TEXT_MUTED),
            width="100%",
            height="100%",
            aria_hidden="true",
        ),
    )


def _with_n(template: str, n: rx.Var) -> rx.Var:
    """A `{n}` copy template filled with a row's number (a Var)."""
    before, after = template.split("{n}")
    return before + n + after


def _part_scene(row: rx.Var) -> rx.Component:
    """m-24992893: the part's scene, which plays ITS stretch of the original reel in
    place (`ui.clip_player`: one stored copy, `#t=start,end`, muted, a sound toggle)
    when the reel's copy is kept; just the scene when it is not (`source` "")."""
    n = row["index"]
    return rx.cond(
        row["source"] != "",
        clip_player(
            _part_picture(row),
            src=BACKEND_BASE + row["source"] + "#t=" + row["start_s"] + "," + row["end_s"],
            start=row["start_s"],
            end=row["end_s"],
            label=_with_n(reel_parts_vm.PLAY_ORIGINAL_TEXT, n),
            pause_label=_with_n(reel_parts_vm.PAUSE_PART_TEXT, n),
            broken_text=reel_parts_vm.ORIGINAL_GONE_TEXT,
            key=row["key"],
        ),
        _part_picture(row),
    )


def _part_item(row: rx.Var) -> rx.Component:
    """One part as a card: its scene with «Parte n · s s» («↳ Parte n · s s» when it is
    stuck to the one before) and the small ✕ of «Quitar»; under it what it shows (two
    lines) and why (three) — the form and «Aparece una persona» are in the item's label.
    It is reordered by dragging; with the focus on it, ←/→ move it too (nothing shown)."""
    key = row["key"]
    movable = row["movable"] != ""
    picture = rx.box(
        _part_scene(row),
        _strip_badge(
            rx.text(row["label"], size="1", weight="bold"), bottom="0.3rem", left="0.3rem"
        ),
        _small_remove(CreativeState.remove_reel_part(key), row["remove_label"]),
        position="relative",
        width="100%",
        aspect_ratio="1 / 1",
        overflow="hidden",
        border_radius=T.RADIUS_CONTROL,
        background=T.SURFACE_BG_RAISED,
    )
    return rx.flex(
        picture,
        rx.cond(
            row["description"] != "",
            # Deivid, 2026-11-10: cut at two lines, «Ver más» opens it in place
            expandable_text(
                row["description"],
                expanded=CreativeState.reel_expanded.contains(key),
                on_toggle=CreativeState.toggle_reel_part_text(key),
                id=REEL_PART_CARD_ID + "-text-" + key,
            ),
            rx.text(row["describe"], size="1", color=T.TEXT_MUTED),
        ),
        rx.cond(
            row["why"] != "",
            rx.text(
                row["why"],
                size="1",
                color=T.TEXT_MUTED,
                class_name="q-cr-product-name",
                style=_WHY_CLAMP,
            ),
        ),
        rx.cond(
            movable,
            rx.fragment(
                _part_move("up", CreativeState.move_reel_part_up(key)),
                _part_move("down", CreativeState.move_reel_part_down(key)),
            ),
        ),
        rx.button(
            "Cambiar",
            variant="soft",
            size="2",
            min_height="44px",
            on_click=CreativeState.edit_reel_part(key),
            id=part_editor_vm.CHANGE_ID + key,
            aria_label="Cambiar la parte " + row["index"],
            aria_disabled=CreativeState.reel_plan_edit_reason != "",
            aria_describedby="q-part-plan-locked",
            # UI-4: pinned to the card's foot, level across the row (`.q-part-card`)
            class_name="q-part-change",
            margin_top="auto",
        ),
        id=REEL_PART_CARD_ID + "-" + key,
        role="listitem",
        aria_label=row["aria"],
        tab_index=0,
        custom_attrs={
            "aria-keyshortcuts": rx.cond(movable, "ArrowLeft ArrowRight", ""),
            # `_PART_KEYS_JS` finds the card by it
            "data-part-key": key,
        },
        class_name="q-part-card",
        direction="column",
        align_items="start",
        gap="0.25rem",
        width=_PART_CARD_W,
        padding="0.25rem",
        border=T.BORDER,
        border_radius=T.RADIUS_CONTROL,
        style=_CARD_FOCUS,
    )


def _part_unit(unit: rx.Var) -> rx.Component:
    """A unit — a part and the «Sigue a la anterior» parts stuck to it, inside a soft
    border (stacked on a phone, side by side from `sm` up) — as ONE drag card of
    `slide-drag.js` (group `reel-parts`; the drop names the unit), so a pair travels
    together. The card is `role="none"`: the list's items stay the PARTS («Parte n de N»
    counts right)."""
    head = unit[0]
    return _SlideCard.create(
        rx.foreach(unit, _part_item),
        on_drag_start=CreativeState.start_reel_part_drag(head["unit"]),
        on_drop=CreativeState.drop_reel_part(head["unit"]),
        custom_attrs={
            "data-slide-group": "reel-parts",
            "data-slide-key": head["key"],
            "role": "none",
        },
        display="flex",
        flex_direction=["column", "row"],
        flex_wrap="wrap",
        gap=["1.25rem", "0.5rem"],
        align_items="stretch",
        width=_PART_UNIT_W,
        max_width="100%",
        margin_x=["auto", "0"],
        border=rx.cond(unit.length() > 1, T.BORDER, "none"),
        border_radius=T.RADIUS_CONTROL,
        padding=rx.cond(unit.length() > 1, "0.25rem", "0"),
        class_name="q-cr-slide--drag",
    )


def _parts_live() -> rx.Component:
    """The list's one polite live region: «Quitaste la parte n. Deshacer» (N3) — the
    keyboard lands on «Deshacer» after «Quitar» — or «Moviste la parte n: ahora es la parte m.»."""
    return rx.box(
        rx.cond(
            CreativeState.reel_undo_text != "",
            rx.flex(
                rx.text(CreativeState.reel_undo_text, size="2"),
                rx.button(
                    reel_parts_vm.UNDO_LABEL,
                    variant="ghost",
                    size="3",
                    min_height="44px",
                    on_click=CreativeState.undo_reel_part,
                    id=REEL_PART_UNDO_ID,
                ),
                gap="0.5rem",
                align="center",
                wrap="wrap",
            ),
            rx.cond(
                CreativeState.reel_move_text != "",
                rx.text(CreativeState.reel_move_text, size="2"),
            ),
        ),
        rx.cond(
            CreativeState.reel_parts_notice != "",
            rx.text(CreativeState.reel_parts_notice, size="2"),
        ),
        aria_live="polite",
        width="100%",
    )


def _parts_usage() -> rx.Component:
    """«Lo que usa de tu mes» — vistas previas and seconds of video, never money; it
    informs and never holds «Siguiente»."""
    return rx.cond(
        CreativeState.reel_usage_lines.length() > 0,
        rx.vstack(
            rx.text(reel_parts_vm.USAGE_TITLE, size="2", weight="medium"),
            rx.foreach(
                CreativeState.reel_usage_lines,
                lambda line: rx.text(line, size="2", color=T.TEXT_MUTED),
            ),
            spacing="1",
            border=T.BORDER,
            border_radius=T.RADIUS_CONTROL,
            padding="0.75rem 1rem",
            width="100%",
            align_items="start",
        ),
    )


def _parts_head() -> rx.Component:
    """«Orden del clip», «4 partes · 18 s», the hint and the reel it is based on."""
    href = CreativeState.reel_source_href
    return rx.vstack(
        rx.flex(
            _field_label(reel_parts_vm.LIST_TITLE),
            rx.cond(
                href != "",
                rx.link(
                    rx.text(
                        CreativeState.reel_based_on_text,
                        as_="span",
                        display=["none", "inline"],
                    ),
                    rx.text(reel_parts_vm.REEL_LINK_SHORT, as_="span", display=["inline", "none"]),
                    rx.icon("external-link", size=T.ICON_SM),
                    href=href,
                    is_external=True,
                    size="2",
                    display="inline-flex",
                    align_items="center",
                    gap="0.25rem",
                    min_height="44px",
                ),
            ),
            justify="between",
            align="center",
            gap="0.5rem",
            wrap="wrap",
            width="100%",
        ),
        # one part: its length and, for a reel of one scene, why (nothing to order)
        rx.cond(
            CreativeState.reel_parts_count > 1,
            rx.text(
                CreativeState.reel_parts_summary + ". " + reel_parts_vm.LIST_HELP,
                size="1",
                color=T.TEXT_MUTED,
            ),
            rx.cond(
                CreativeState.reel_parts_count == 1,
                rx.text(CreativeState.reel_parts_summary + ".", size="1", color=T.TEXT_MUTED),
            ),
        ),
        rx.cond(
            CreativeState.reel_single_part & (CreativeState.reel_parts_count == 1),
            rx.text(
                reel_wait_vm.SINGLE_PART_TITLE + " " + reel_wait_vm.SINGLE_PART_BODY,
                size="1",
                color=T.TEXT_MUTED,
            ),
        ),
        spacing="0",
        width="100%",
        align_items="start",
    )


def _clip_parts_block() -> rx.Component:
    """UI-3 round 6 (Deivid, 2026-11-09): with a reel's plan, «Orden del clip» holds its
    PARTS instead of the strip's files — one under the other (also at 375 px, never
    sideways), dragged or moved with «Antes» / «Después». «Siguiente» never waits."""
    return rx.vstack(
        _parts_head(),
        rx.text(
            CreativeState.reel_plan_edit_reason,
            id="q-part-plan-locked",
            size="1",
            color=T.TEXT_MUTED,
        ),
        # m-24921079: empty parts (with UI-4's «Prefiero armarlas yo»): none says what it shows
        rx.cond(CreativeState.reel_plan_empty, parts_empty_notice()),
        _parts_live(),
        rx.cond(
            CreativeState.reel_parts_count > 0,
            rx.flex(
                rx.foreach(CreativeState.reel_part_units, _part_unit),
                _script_on_mount(_SLIDE_DRAG_JS),
                _script_on_mount(_PART_KEYS_JS),
                clip_player_script(),
                role="list",
                aria_label=reel_parts_vm.LIST_TITLE,
                wrap="wrap",
                # every unit as tall as its row: «Cambiar» lines up at the cards' foot
                align_items="stretch",
                # round 12: one part per row, centred, with air on a phone
                gap=["1.25rem", "1rem"],
                justify=rx.breakpoints(initial="center", sm="start"),
                position="relative",
                width="100%",
                min_width="0",
            ),
            rx.vstack(
                rx.text(reel_parts_vm.EMPTY_TITLE, size="3", weight="medium"),
                rx.text(reel_parts_vm.EMPTY_BODY, size="2", color=T.TEXT_MUTED),
                spacing="1",
                align_items="start",
                width="100%",
            ),
        ),
        # m-24992893: «Ya no podemos mostrar el reel original…», written by the clips'
        # script once the stored reel cannot be played (empty and hidden until then)
        clip_player_notice(),
        rx.vstack(
            rx.button(
                rx.icon("plus", size=T.ICON_SM),
                "Añadir parte",
                variant="soft",
                min_height="44px",
                on_click=CreativeState.add_reel_part,
                aria_disabled=CreativeState.reel_add_reason != "",
                aria_describedby="q-part-add-reason",
                id=part_editor_vm.ADD_ID,
            ),
            rx.text(
                CreativeState.reel_add_reason, size="1", color=T.TEXT_MUTED, id="q-part-add-reason"
            ),
            spacing="1",
            width="100%",
            align_items="start",
        ),
        _script_on_mount(_asset_script("part-editor.js")),
        part_editor(
            _part_media_editor("image"), _part_media_editor("video"), _part_media_editor("audio")
        ),
        _parts_usage(),
        spacing="2",
        width="100%",
        align_items="start",
    )


def _part_media_editor(kind: str) -> rx.Component:
    image, video = kind == "image", kind == "video"
    held = (
        CreativeState.reel_edit_images
        if image
        else CreativeState.reel_edit_videos
        if video
        else CreativeState.reel_edit_audios
    )
    handler = (
        CreativeState.handle_part_image_uploads
        if image
        else CreativeState.handle_part_video_uploads
        if video
        else CreativeState.handle_part_audio_uploads
    )
    accept = _CLIP_IMAGE_ACCEPT if image else _CLIP_VIDEO_ACCEPT if video else _CLIP_AUDIO_ACCEPT
    target = "part_images" if image else "part_videos" if video else "part_audios"
    upload = _clip_drop(
        target,
        "Agregar fotos" if image else "Agregar video" if video else "Agregar audio",
        "Hasta 9 fotos." if image else "Hasta 3 videos." if video else "Hasta 3 audios.",
        accept,
        handler,
        max_files=9 if image else 3,
    )

    def item(file: rx.Var) -> rx.Component:
        return rx.vstack(
            _clip_thumb(file["key"])
            if image
            else rx.video(
                src=_key_src(file["key"]),
                controls=True,
                auto_play=False,
                loop=False,
                width="100%",
                max_height="8rem",
            )
            if video
            else rx.audio(src=_key_src(file["key"]), controls=True, width="100%"),
            rx.text(file["name"], size="1", style={"overflow_wrap": "anywhere"}),
            rx.button(
                "Quitar foto" if image else "Quitar video" if video else "Quitar audio",
                type="button",
                variant="ghost",
                min_height="44px",
                # the accessible name starts with the visible label (WCAG 2.5.3)
                aria_label=(
                    "Quitar foto " if image else "Quitar video " if video else "Quitar audio "
                )
                + file["name"].to(str),
                on_click=CreativeState.remove_part_media(kind, file["key"]),
            ),
            width="6rem" if image else "100%",
            max_width="100%",
            min_width="0",
            spacing="1",
        )

    return rx.vstack(
        rx.flex(rx.foreach(held, item), gap="0.5rem", wrap="wrap", width="100%"),
        # m-24985141: the sheet is a drawer already — the selector goes in line, never
        # a second drawer
        media_picker_inline(target, upload, media_type=kind) if kind != "audio" else upload,
        spacing="2",
        width="100%",
        align_items="start",
        min_width="0",
    )


def _reel_wait_view() -> rx.Component:
    """UI-2 (m-24921076): «Qué mostrar»'s wait for the reel's analysis, and how it ended. Only
    for a piece from «Hacer uno parecido» with an analysis in play; mounting it starts
    the poll (one at a time), unmounting stops it."""
    waiting = CreativeState.reel_wait_pending
    error = CreativeState.reel_wait_phase == reel_wait_vm.PHASE_ERROR
    return rx.box(
        rx.cond(
            waiting,
            _card(
                _reel_wait_bar(),
                rx.cond(
                    CreativeState.reel_wait_queue_note != "",
                    rx.text(
                        CreativeState.reel_wait_queue_note,
                        size="2",
                        color=T.TEXT_MUTED,
                        text_align="center",
                        width="100%",
                    ),
                ),
                rx.cond(
                    CreativeState.reel_wait_slow,
                    rx.vstack(
                        callout(CreativeState.reel_wait_notice, "warn"),
                        _reel_wait_actions(),
                        spacing="3",
                        width="100%",
                    ),
                    rx.cond(~CreativeState.reel_poll_live, _reel_wait_actions()),
                ),
                # the wait is still on screen: keeps the poll alive, restarts it after a
                # reconnect that did not remount the view (browser-side timer)
                rx.moment(
                    interval=REEL_WAIT_HEARTBEAT_MS,
                    on_change=lambda _tick: CreativeState.reel_wait_heartbeat,
                    display="none",
                ),
            ),
            rx.cond(
                error,
                _card(
                    rx.text(CreativeState.reel_wait_error_title, size="3", weight="medium"),
                    rx.text(CreativeState.reel_wait_error_body, size="2", color=T.TEXT_MUTED),
                    _reel_wait_actions(),
                    role="alert",
                ),
                # ready: the plan's parts live in «Orden del clip» (UI-3 round 6)
                rx.fragment(),
            ),
        ),
        width="100%",
        on_mount=CreativeState.poll_reel_analysis,
        on_unmount=CreativeState.leave_reel_wait,
    )


def _movable_ref(item: rx.Var[dict[str, str]]) -> rx.Component:
    """P7=A: «Inspiración: solo para la IA · Pasar a referencias» for one of the Clip's
    files that only guides the AI (its tile above keeps its ✕)."""
    return rx.hstack(
        rx.icon(T.AI_ICON, size=T.ICON_SM, aria_hidden="true", flex_shrink="0"),
        rx.vstack(
            rx.text(item["name"], size="1", class_name="q-truncate"),
            rx.text(item["tag"], size="1", color=T.TEXT_MUTED),
            spacing="0",
            min_width="0",
            flex="1",
        ),
        rx.button(
            clip_refs_vm.MOVE_LABEL,
            type="button",
            variant="soft",
            size="1",
            min_height="44px",
            on_click=CreativeState.move_clip_media_to_refs(item["key"]),
            aria_label=clip_refs_vm.MOVE_LABEL + ": " + item["name"],
        ),
        spacing="2",
        align="center",
        width="100%",
        role="listitem",
    )


def _clip_editor_media() -> rx.Component:
    """«¿Con qué lo armamos?», the first tab of «Arma tu video»'s ONE side panel (Deivid
    2026-11-17): what the Clip already uses (its tiles, each with its ✕ — an
    «Inspiración» among them, which is a reference for the AI and never a block of the
    timeline), then the SAME selector the Clip's media drawer has (`_clip_drawer_body`:
    products, «Tu Galería», uploads, publications, «Inspiración») right here — no second
    panel on top — and the brand's resources. The «Producto» row is above the options
    again; the order is the timeline's own."""
    return rx.vstack(
        rx.cond(
            CreativeState.clip_reference_tiles.length() > 0,
            rx.flex(
                rx.foreach(CreativeState.clip_reference_tiles, _ref_tile),
                gap="0.75rem",
                wrap="wrap",
                width="100%",
            ),
        ),
        # m-25143472 (P7=A): an Inspiración or Pinterest file can pass to the AI's tracks
        rx.cond(
            CreativeState.clip_movable_refs.length() > 0,
            rx.vstack(
                rx.foreach(CreativeState.clip_movable_refs, _movable_ref),
                spacing="2",
                width="100%",
                role="list",
            ),
        ),
        _ref_note(CreativeState.clip_notes_line),
        _ref_note(CreativeState.gallery_pick_note),
        _product_change_note(),
        _clip_drawer_body(inline=True),
        _brand_resources(),
        _upload_error(),
        spacing="4",
        width="100%",
        align_items="start",
    )


_CLIP_TOPIC_HELP_ID = "clip-topic-help"


def _clip_general() -> rx.Component:
    """ED-06 (m-25026636, D-E4 signed): «Arma tu video»'s general panel, with nothing
    chosen — the context of the whole video, moved here from «Qué decir» (the video walks
    3 steps): «¿De qué trata tu video?» with its help and example (never a placeholder),
    «Mejorar mi texto», «¿A quién le habla este video?» and «Datos clave» behind «Más
    opciones». The same fields as step 2's: `topic` and `rules` reach the copy as before."""
    return rx.vstack(
        rx.el.label(
            rx.heading(editor_idea_vm.TOPIC_QUESTION, size="4", as_="span"),
            html_for=CONTEXT_FIELD_ID,
        ),
        rx.text(
            editor_idea_vm.TOPIC_HELP + " " + editor_idea_vm.TOPIC_EXAMPLE,
            id=_CLIP_TOPIC_HELP_ID,
            size="1",
            color=T.TEXT_MUTED,
        ),
        _carried_text_notice(),
        rx.text_area(
            value=CreativeState.brief_topic,
            on_change=CreativeState.set_brief_topic,
            id=CONTEXT_FIELD_ID,
            aria_describedby=_CLIP_TOPIC_HELP_ID,
            width="100%",
            rows="4",
        ),
        _context_ai_tools(),
        rx.divider(),
        # ED-06 (UX review): «¿A quién le habla?» (m-25026509, under step 2's field before)
        # and «Datos clave» fold under ONE «Más opciones» that names them
        _more_options(
            CreativeState.rules_open,
            CreativeState.toggle_rules,
            CreativeState.rules_hint,
            rx.vstack(
                audience_question(editor_idea_vm.AUDIENCE_FIELD_ID, closable=True),
                _section_rules(),
                spacing="5",
                width="100%",
                align_items="start",
            ),
            label=editor_idea_vm.MORE_LABEL,
        ),
        spacing="3",
        width="100%",
        align_items="start",
        class_name="q-edit__general",
    )


def _clip_inspiration() -> rx.Component:
    """ED-06 (design D20): «Hacer uno parecido» on the editor — the reel the blocks come
    from, in one row over the editor: «Video de inspiración», «Basado en un reel de @…»
    and «Ir al video ↗»."""
    href = CreativeState.reel_source_href
    return rx.cond(
        CreativeState.clip_reel_blocks,
        rx.box(
            card(
                rx.flex(
                    rx.vstack(
                        # the icon and the title in one row: alone in a line when stacked
                        rx.hstack(
                            rx.icon("film", size=T.ICON_SM, aria_hidden="true", flex_shrink="0"),
                            rx.text(editor_idea_vm.INSPIRATION_TITLE, size="2", weight="medium"),
                            spacing="2",
                            align="center",
                        ),
                        rx.text(CreativeState.reel_based_on_text, size="1", color=T.TEXT_MUTED),
                        # m-25143223: the plan stops before the reel's end — how much it uses
                        rx.cond(
                            CreativeState.clip_reel_cut != "",
                            rx.text(CreativeState.clip_reel_cut, size="1", color=T.TEXT_MUTED),
                        ),
                        spacing="0",
                        align_items="start",
                        flex="1 1 12rem",
                        min_width="0",
                        class_name="q-insp-card__text",
                    ),
                    # m-25362402: the buttons are one box that wraps UNDER the text, never over it
                    rx.flex(
                        # m-25143223 (Deivid, option A): what the cut left out, behind the switch
                        rx.cond(
                            CreativeState.clip_left_out_on,
                            rx.button(
                                rx.icon("scissors", size=T.ICON_SM, aria_hidden="true"),
                                left_out_vm.OPEN_LABEL,
                                type="button",
                                variant="soft",
                                min_height="44px",
                                # the focus comes back here when the panel closes
                                id=left_out_vm.OPEN_ID,
                                on_click=CreativeState.open_clip_left_out,
                            ),
                        ),
                        rx.cond(
                            href != "",
                            # the same soft button as the one beside it, wrapping the link
                            rx.button(
                                rx.link(
                                    editor_idea_vm.GO_TO_VIDEO,
                                    rx.icon("external-link", size=T.ICON_SM, aria_hidden="true"),
                                    aria_label=editor_idea_vm.GO_TO_VIDEO_ARIA,
                                    href=href,
                                    is_external=True,
                                    underline="none",
                                ),
                                variant="soft",
                                as_child=True,
                                min_height="44px",
                            ),
                        ),
                        align="center",
                        gap="0.5rem",
                        wrap="wrap",
                        flex_shrink="0",
                        class_name="q-insp-card__actions",
                    ),
                    align="center",
                    gap="0.75rem",
                    wrap="wrap",
                    width="100%",
                    class_name="q-insp-card__row",
                ),
                padding="0.75rem 1rem",
                role="region",
                aria_label=editor_idea_vm.INSPIRATION_TITLE,
            ),
            class_name="q-insp-card",
        ),
    )


def _clip_editor() -> rx.Component:
    """ED-10 (m-25026648): «Arma tu video» — the preview in sequence, the timeline, its
    bar and the chosen block's panel. ED-06: with nothing chosen its panel is the general
    one (`_clip_general`), and a reel's plan laid as blocks has its card on top."""
    # a fragment: the step's own stack spaces them, the editor's layout is untouched
    return rx.fragment(
        _clip_inspiration(),
        arma_tu_video(_clip_editor_media(), general=_clip_general()),
    )


def _reel_fallback_notice() -> rx.Component:
    """m-25129410: the reel could not be laid as blocks — a notice over the empty editor.
    The status region is there from the wait on, so what appears in it is read once;
    empty, it takes no place in the step's stack."""
    return rx.box(
        rx.cond(
            CreativeState.clip_reel_blocks & CreativeState.clip_reel_fallback,
            callout(editor_idea_vm.REEL_FALLBACK_LINE, "warn", live=False),
        ),
        role="status",
        width="100%",
        style={"&:empty": {"position": "absolute"}},
    )


def _step_show() -> rx.Component:
    """① Qué mostrar: Avatar's types, the references, the presenter and the kind's own
    section — everything a kind cannot do without (CREAR-2). From «Hacer uno parecido»,
    the reel's analysis wait goes first (UI-2)."""
    usual = rx.vstack(
        rx.cond(_has_view("avatar_type"), _avatar_type_view()),
        rx.cond(
            _has_view("reference"),
            rx.cond(
                CreativeState.gen_category == "clip",
                # ED-02 (m-25026621): a normal Clip is «Arma tu video»; a video by parts
                # and «Hacer uno parecido» keep «Qué mostrar» as it was
                rx.cond(
                    CreativeState.clip_editor_shown,
                    _clip_editor(),
                    _clip_references_view(),
                ),
                _reference_view(),
            ),
        ),
        rx.cond(_has_view("presenter"), _section_presenter()),
        rx.cond(_has_view("details"), _section_details()),
        spacing="6",
        width="100%",
        align_items="start",
    )
    # UI-2: while the reel is being looked at (or could not be) the wait is the whole
    # step (mockup §3a); a normal Clip and a finished analysis show the usual step
    return rx.vstack(
        rx.cond(CreativeState.reel_wait_shown, _reel_wait_view()),
        _reel_fallback_notice(),
        rx.cond(CreativeState.reel_wait_takes_step, rx.fragment(), usual),
        spacing="6",
        width="100%",
        align_items="start",
    )


def _step_say() -> rx.Component:
    """② Qué decir: the context, «Mejorar mi texto», for an avatar its script, and
    «Datos clave» behind «Más opciones»."""
    return rx.vstack(
        _section_topic(),
        rx.cond(
            CreativeState.gen_category == "video",
            rx.vstack(
                rx.divider(),
                _field_label("El guion", "Lo escribimos con tu texto, o lo escribes tú."),
                _script_source(),
                spacing="3",
                width="100%",
                align_items="start",
            ),
        ),
        rx.divider(),
        # UX review: the price or a promotion are what the piece says
        _more_options(
            CreativeState.rules_open,
            CreativeState.toggle_rules,
            CreativeState.rules_hint,
            _section_rules(),
        ),
        spacing="5",
        width="100%",
        align_items="start",
        # m-25434925: a phone tightens this step so the context shows without scrolling
        class_name="q-cr-say",
    )


def _more_options(
    is_open: rx.Var[bool],
    toggle: rx.event.EventHandler,
    hint: str | rx.Var[str],
    body: rx.Component,
    label: str = MORE_OPTIONS_LABEL,
) -> rx.Component:
    """«Más opciones» (N6) in this file's argument order: the design system's
    `more_options`. `label`: ED-06's general panel names what it folds."""
    return more_options(body, is_open=is_open, on_toggle=toggle, hint=hint, label=label)


def _step_how() -> rx.Component:
    """③ Cómo la quieres: format and length; behind «Más opciones» the campaign and,
    for a clip, «Con sonido» (UX review 2026-10-24, finding 4)."""
    # B6 (m-25048789): the editor's video made here is silent and draws its own texts —
    # the AI's «Con sonido» and subtitles do not apply to it
    is_clip = (CreativeState.brief_kind == "clip") & ~CreativeState.clip_edit_local
    return rx.vstack(
        _section_channel(),
        rx.divider(),
        _more_options(
            CreativeState.campaign_open,
            CreativeState.toggle_campaign_open,
            # live test 2026-11-03: a campaign kept by «Crear otra» is named here
            CreativeState.gen_campaign_hint,
            rx.vstack(
                # § request 2026-10-23: «generar el clip con audio» — on by default
                rx.cond(
                    is_clip,
                    _audio_switch(
                        checked=CreativeState.clip_audio,
                        on_change=CreativeState.set_clip_audio,
                    ),
                ),
                # founder, 2026-11-03: the copy «como subtítulos», laid by us after the video
                rx.cond(is_clip, _clip_subtitles_switch()),
                _campaign_view(),
                spacing="4",
                width="100%",
                align_items="start",
            ),
        ),
        spacing="5",
        width="100%",
        align_items="start",
    )


def _summary_row(item: rx.Var[dict[str, str]]) -> rx.Component:
    """One choice of the piece, and «Cambiar» back to the view that sets it
    (`summary_row`, §12.7)."""
    return summary_row(
        item["label"],
        # live test 2026-11-03: «Basado en el reel» opens the original reel
        rx.box(
            rx.cond(
                item["href"] != "",
                rx.link(item["value"], href=item["href"], is_external=True, size="2"),
                rx.cond(
                    item["thumb"] != "",
                    # UX review 2026-11-03: the owner knows their logo by sight, not by name
                    rx.hstack(
                        rx.image(
                            src=BACKEND_BASE + item["thumb"],
                            alt="",
                            width="2.5rem",
                            height="2.5rem",
                            min_width="2.5rem",
                            object_fit="contain",
                            padding="0.2rem",
                            background=T.SURFACE_BG_RAISED,
                            border=T.BORDER,
                            border_radius=T.RADIUS_CONTROL,
                        ),
                        rx.text(item["value"], size="2", min_width="0"),
                        spacing="2",
                        align="center",
                    ),
                    rx.text(item["value"], size="2"),
                ),
            ),
        ),
        rx.cond(
            item["index"] != "",
            change_button(item["label"], on_click=CreativeState.edit_view(item["view"])),
        ),
    )


def _summary_view() -> rx.Component:
    """«Resumen» (§ request 2026-10-20): every option's last view — what the piece will
    be made from, each choice with «Cambiar» back to its view, and what still keeps
    Generar from running. Generar is in its footer."""
    return rx.vstack(
        # no heading: the step is already «Revisa y crea»
        rx.text(
            "Revisa lo que vamos a crear. Crear no publica nada: después la revisas y tú "
            "decides si sale.",
            size="2",
            color=T.TEXT_MUTED,
        ),
        rx.cond(
            CreativeState.gen_problem != "",
            callout(CreativeState.gen_problem, "warn"),
        ),
        # m-24852129: a counter at 0 — Crear is disabled; «Pedir más» is the
        # last card of «Qualify te sugiere» (m-25249767, founder 2026-12-06, decision 2),
        # and, where the panel is only a folded sheet (below the column), here too
        _ask_more_phone(CreativeState.gen_exhausted),
        rx.cond(CreativeState.reel_plan_shown, _parts_review_text()),
        rx.vstack(
            rx.foreach(CreativeState.gen_summary, _summary_row),
            spacing="0",
            width="100%",
        ),
        rx.cond(CreativeState.reel_plan_shown, _parts_review()),
        # ED-07 (m-25026638): a Clip with «partes con IA» — what it uses, and when
        rx.cond(CreativeState.clip_ai_review_shown, _ai_parts_review()),
        _creations_notice(),
        spacing="4",
        width="100%",
        align_items="start",
    )


def _ai_parts_review() -> rx.Component:
    """«Lo que usa de tu mes» of a Clip with AI parts (design D12, 04A): «Ahora, al
    crear» and «Después, al aprobar» apart and «Si una parte no sale…». Why «Crear» is
    off until PR 2 (m-25129406) is said ONCE, by the summary's problem line above
    (`gen_problem`), and in short beside «Crear» (`create_reason`); «Probar esta parte»
    lives in each part's panel, which says which part (ux review). Nothing here charges:
    it only says."""
    review = CreativeState.clip_ai_review
    return rx.vstack(
        rx.heading(ai_block_vm.REVIEW_TITLE, size="3", as_="h4"),
        rx.text(review["now"], size="2"),
        rx.text(review["later"], size="2"),
        rx.text(review["not_counted"], size="1", color=T.TEXT_MUTED),
        # m-25026640: the parts a try already paid are not counted
        rx.box(display="none", on_mount=CreativeState.refresh_clip_try_review),
        spacing="2",
        width="100%",
        align_items="start",
        custom_attrs={"data-ai-review": ""},
    )


def _ask_more_phone(exhausted: rx.Var[str]) -> rx.Component:
    """«Pedir más» in the work area, drawn only where the panel is a folded
    sheet (`.q-ask-more-phone`, hidden once the column shows, unless the owner closed it):
    the owner whose counter is at 0 never meets a dead end (UX review m-25249767, N4)."""
    return rx.cond(
        exhausted != "",
        rx.box(
            ask_more_block(exhausted),
            # Wide screens hide it (CSS) unless the owner closed the column.
            class_name=rx.cond(NavState.assist_closed, "", "q-ask-more-phone"),
            width="100%",
        ),
    )


def _creations_notice() -> rx.Component:
    """CREAR-5 (m-24848531): before Crear, what the piece uses of the month's creations
    and what would be left — never money. A presenter the month cannot pay offers the
    shorter one instead, when that one fits."""
    return rx.fragment(
        rx.cond(
            CreativeState.gen_creations_notice != "",
            callout(CreativeState.gen_creations_notice, "info", icon="sparkles"),
        ),
        rx.cond(
            CreativeState.gen_presenter_fallback != "",
            rx.vstack(
                callout(CreativeState.gen_presenter_fallback, "info"),
                rx.button(
                    rx.icon("timer", size=T.ICON_SM),
                    "Usar el video de 15 segundos",
                    variant="soft",
                    size="3",
                    radius=_CONTROL_RADIUS,
                    min_height="44px",
                    on_click=CreativeState.use_short_presenter,
                ),
                spacing="2",
                width="100%",
                align_items="start",
            ),
        ),
    )


def brand_fix_link() -> rx.Component:
    """«Ir a Tu marca» under a refusal whose fix is there (UX review 2026-11-03 #4)."""
    return button_link(
        rx.icon("palette", size=T.ICON_SM),
        BRAND_FIX_LABEL,
        variant="soft",
        size="2",
        min_height="44px",
        href=BRAND_FIX_ROUTE,
    )


def _create_error() -> rx.Component:
    """Why «Crear» refused, and — when the fix is in «Tu marca» — the way there."""
    return rx.cond(
        CreativeState.create_error != "",
        rx.vstack(
            callout(CreativeState.create_error, "error"),
            rx.cond(CreativeState.create_error_brand_fix, brand_fix_link()),
            spacing="2",
            width="100%",
            align_items="start",
        ),
    )


def _view_nav() -> rx.Component:
    """The view's footer: Atrás, and Siguiente — or, on the last view, Generar, the
    form's one solid action (§5.5), with what still keeps it from generating above it."""
    return rx.vstack(
        _create_error(),
        rx.hstack(
            rx.cond(
                ~CreativeState.gen_is_first_view,
                rx.button(
                    rx.icon("arrow-left", size=T.ICON_SM),
                    "Atrás",
                    variant="soft",
                    color_scheme="gray",
                    size="3",
                    radius=_CONTROL_RADIUS,
                    min_height="44px",
                    on_click=CreativeState.prev_view,
                ),
            ),
            rx.spacer(),
            rx.cond(
                CreativeState.gen_is_last_view,
                rx.button(
                    rx.icon("sparkles", size=T.ICON_SM),
                    rx.cond(CreativeState.gen_generating, "Creando…", "Crear"),
                    size="3",
                    radius=_CONTROL_RADIUS,
                    min_height="44px",
                    on_click=CreativeState.submit_generator_form,
                    loading=CreativeState.is_submitting,
                    # m-24852129: never an active Crear that is then refused
                    disabled=CreativeState.gen_generating | (CreativeState.gen_exhausted != ""),
                ),
                rx.button(
                    "Siguiente",
                    rx.icon("arrow-right", size=T.ICON_SM),
                    size="3",
                    radius=_CONTROL_RADIUS,
                    min_height="44px",
                    on_click=CreativeState.next_view,
                ),
            ),
            width="100%",
            align="center",
            spacing="3",
        ),
        spacing="3",
        width="100%",
        class_name="q-cr-view-nav",
    )


# -- UI-6 (m-24921081): «Revisa y crea» por partes ---------------------------------------
#
# The main action, «Crear las n partes», is the step frame's own primary (its label,
# its disabled state and what it does come from `CreativeState.create_primary_*` /
# `create_continue`). The body, in order: the summary in words, the rows with «Cambiar»
# (`gen_summary`), «Lo que usa de tu mes», «Probar solo la parte 1» with what it uses,
# and — when the parts cannot be created — why, with the way out (and «Pedir más a
# Qualify» right under a counter at 0).

#: The line that says why the parts cannot be created (the secondary's
#: `aria-describedby`).
REEL_CREATE_REASON_ID = "reel-create-reason"


def _try_first_button() -> rx.Component:
    """«Probar solo la parte 1». Disabled it stays focusable (`aria-disabled`) and
    sends nothing; `aria-describedby` points to the reason only while one is written
    below (a press in progress has none)."""
    look = {
        "variant": "soft",
        "size": "3",
        "radius": _CONTROL_RADIUS,
        "min_height": "44px",
        "width": rx.breakpoints(initial="100%", sm="auto"),
    }
    label = (rx.icon("sparkles", size=T.ICON_SM), reel_parts_vm.TRY_FIRST_LABEL)
    # m-24993023: the design system's unavailable greys (`q-button-off`, as the disabled
    # primary beside it), never a faded accent; `aria-disabled` keeps it focusable
    off = {"aria_disabled": "true", "class_name": "q-button-off"}
    return rx.cond(
        CreativeState.reel_try_first_reason != "",
        rx.button(*label, aria_describedby=REEL_CREATE_REASON_ID, **off, **look),
        rx.cond(
            CreativeState.is_submitting | CreativeState.gen_generating,
            rx.button(*label, **off, **look),
            rx.button(*label, on_click=CreativeState.try_first_reel_part, **look),
        ),
    )


def _parts_way_out() -> rx.Component:
    """Where the fix is: another reel when no part can be created (the head's own
    «‹ Ideas para tus reels»), else the parts list («Volver al paso 2», the same step
    change as the summary's «Cambiar»)."""
    look = {
        "variant": "soft",
        "size": "3",
        "radius": _CONTROL_RADIUS,
        "min_height": "44px",
        "width": rx.breakpoints(initial="100%", sm="auto"),
    }
    return rx.cond(
        CreativeState.reel_to_ideas,
        rx.button(
            rx.icon("arrow-left", size=T.ICON_SM),
            IDEAS_BACK_LABEL,
            on_click=CreativeState.exit_create,
            **look,
        ),
        rx.cond(
            CreativeState.reel_back_to_parts,
            rx.button(
                rx.icon("arrow-left", size=T.ICON_SM),
                reel_parts_vm.BACK_TO_PARTS_LABEL,
                on_click=CreativeState.edit_view("reference"),
                **look,
            ),
        ),
    )


def _parts_reason() -> rx.Component:
    """Why the parts cannot be created yet, right under the actions; «Pedir más a
    Qualify» under a counter at 0; then the way out."""
    return rx.cond(
        CreativeState.reel_create_all_reason != "",
        rx.vstack(
            rx.box(
                callout(CreativeState.reel_create_all_reason, "warn"),
                id=REEL_CREATE_REASON_ID,
                width="100%",
            ),
            _ask_more_phone(CreativeState.reel_exhausted),
            rx.cond(
                CreativeState.reel_missing_description,
                rx.button(
                    CreativeState.reel_describe_label,
                    variant="soft",
                    min_height="44px",
                    on_click=CreativeState.describe_reel_part,
                ),
                rx.cond(
                    CreativeState.reel_unsupported_parts,
                    rx.button(
                        CreativeState.reel_change_label,
                        variant="soft",
                        min_height="44px",
                        on_click=CreativeState.change_unsupported_reel_part,
                    ),
                    _parts_way_out(),
                ),
            ),
            spacing="2",
            width="100%",
            align_items="start",
        ),
    )


def _parts_review_text() -> rx.Component:
    """What will be made, in words — first on step 5 of a video by parts."""
    return rx.cond(
        CreativeState.reel_review_text != "",
        rx.text(CreativeState.reel_review_text, size="3"),
    )


def _parts_review() -> rx.Component:
    """After the rows: what it uses of the month (UI-3's «Lo que usa de tu mes», the
    same lines), «Probar solo la parte 1» with what it uses (only with more than one
    part) and why nothing can be created yet, when so."""
    return rx.vstack(
        _parts_usage(),
        rx.cond(
            CreativeState.reel_try_first_shown,
            rx.vstack(
                _try_first_button(),
                rx.text(reel_parts_vm.TRY_FIRST_NOTE, size="2", color=T.TEXT_MUTED),
                spacing="1",
                width="100%",
                align_items="start",
            ),
        ),
        _parts_reason(),
        spacing="3",
        width="100%",
        align_items="start",
    )


def _create_view() -> rx.Component:
    """The current step's fields; the frame owns the head and the fixed actions."""
    return card(
        rx.vstack(
            rx.box(
                rx.match(
                    CreativeState.gen_step_key,
                    ("show", _step_show()),
                    ("say", _step_say()),
                    ("how", _step_how()),
                    _summary_view(),
                ),
                width="100%",
                # the Clip's timeline editor gets a wider step; the others read at §11.3's
                # width
                max_width=rx.cond(
                    CreativeState.clip_editor_shown & (CreativeState.gen_step_key == "show"),
                    "72rem",
                    T.READ_MAX,
                ),
                class_name="q-settle",
                key=CreativeState.gen_step_key,
            ),
            spacing="5",
            width="100%",
            flex="1",
        ),
        padding="1.25rem 1.5rem",
        width="100%",
        flex="1",
        display="flex",
        class_name="q-cr-view",
    )


_RESULT_HEADING = ("Tu publicación", "Así quedó. Revísala y apruébala para poder programarla.")


# -- the result view -------------------------------------------------------------------


def _media_src(key: rx.Var[str]) -> rx.Var[str]:
    """A file in the local upload store."""
    return rx.get_upload_url(key)


def _item_src(item: rx.Var) -> rx.Var[str]:
    """A generated piece: through `/r2media` — its only copy is in R2 since 2026-10-06 —
    or, for one generated before, from the local upload store."""
    return rx.cond(item.url != "", BACKEND_BASE + item.url, rx.get_upload_url(item.key))


def _item_poster(item: rx.Var) -> rx.Var[str]:
    return rx.cond(
        item.poster_url != "",
        BACKEND_BASE + item.poster_url,
        rx.cond(item.poster_key != "", rx.get_upload_url(item.poster_key), ""),
    )


def _download(key: rx.Var[str], label: str = "Descargar") -> rx.Component:
    return rx.link(
        rx.hstack(rx.icon("download", size=14), rx.text(label, size="2"), spacing="1"),
        href=_media_src(key),
        is_external=True,
        download=True,
    )


def _item_download(item: rx.Var) -> rx.Component:
    """§ request 2026-10-21: the ONE «Descargar» — the whole piece (its files and its
    words, m-24828908); the file alone only when the .zip link could not be minted."""
    return piece_download_button(
        CreativeState.gen_draft.download_path,
        CreativeState.gen_draft.download_name,
        file_url=rx.cond(
            item.url != "", BACKEND_BASE + item.url + "?download=1", rx.get_upload_url(item.key)
        ).to(str),
        file_name=rx.cond(item.media_type == "video", "qualify-video.mp4", "qualify-imagen.jpg"),
    )


def _variant_switch() -> rx.Component:
    return rx.cond(
        CreativeState.gen_variant_labels.length() > 1,
        rx.segmented_control.root(
            rx.foreach(
                CreativeState.gen_variant_labels,
                lambda option: rx.segmented_control.item(option[1], value=option[0]),
            ),
            value=CreativeState.gen_variant.to_string(),
            on_change=CreativeState.choose_gen_variant,
            size="1",
        ),
    )


def _shot_row(line: rx.Var[str]) -> rx.Component:
    return rx.box(
        rx.text(line, size="2"),
        padding="0.6rem 0.8rem",
        border_left=f"3px solid {T.tone_color('accent', 7)}",
        background=T.SURFACE_BG_RAISED,
        border_radius=T.RADIUS_CONTROL,
        width="100%",
    )


def _script_result() -> rx.Component:
    """Creator's script: only the script — what is said, and the shots to record. "Copiar"
    takes both, the shots under the script (§ request 2026-10-06)."""
    variant = CreativeState.gen_variant_vm
    has_shots = variant.shots.length() > 0
    return _card(
        rx.text(variant.script, size="3", white_space="pre-wrap", line_height="1.6"),
        rx.cond(
            has_shots,
            rx.vstack(
                rx.text("Tomas", size="2", weight="medium", color=T.TEXT_MUTED),
                rx.foreach(variant.shots, _shot_row),
                spacing="2",
                width="100%",
            ),
        ),
        rx.hstack(
            rx.button(
                rx.icon("copy", size=14),
                rx.cond(has_shots, "Copiar guion y tomas", "Copiar guion"),
                variant="soft",
                size="1",
                on_click=[
                    rx.set_clipboard(variant.script_clipboard),
                    rx.toast.success("Guion copiado"),
                ],
            ),
            # a script has no file: its «Descargar» is the .zip of its words (m-24828908)
            piece_download_button(
                CreativeState.gen_draft.download_path, CreativeState.gen_draft.download_name
            ),
            spacing="2",
            align="center",
            wrap="wrap",
        ),
        rx.divider(),
        _copy_block("Descripción de la publicación", variant.description, "Descripción copiada"),
        rx.cond(
            variant.hashtags_text != "",
            _copy_block("Etiquetas", variant.hashtags_text, "Etiquetas copiadas"),
        ),
        title="Guion",
        icon="clapperboard",
        actions=(_variant_switch(),),
    )


def _copy_block(label: str, text: rx.Var[str], copied: str) -> rx.Component:
    """A labelled piece of the post under a creator's script (§ request 2026-10-08) —
    the description or the hashtags — with its own Copiar."""
    return rx.vstack(
        rx.text(label, size="2", weight="medium", color=T.TEXT_MUTED),
        rx.text(text, size="2", white_space="pre-wrap"),
        rx.button(
            rx.icon("copy", size=14),
            "Copiar",
            variant="soft",
            size="1",
            on_click=[rx.set_clipboard(text), rx.toast.success(copied)],
        ),
        spacing="2",
        width="100%",
        align_items="start",
    )


def _post_text() -> rx.Component:
    """The post's own copy under a video or an image: what goes in the caption."""
    variant = CreativeState.gen_variant_vm
    return rx.vstack(
        rx.text("Texto de la publicación", size="2", weight="medium", color=T.TEXT_MUTED),
        rx.text(variant.rendered_caption, size="2", white_space="pre-wrap"),
        rx.button(
            rx.icon("copy", size=14),
            "Copiar texto",
            variant="soft",
            size="1",
            on_click=rx.set_clipboard(variant.rendered_caption),
        ),
        spacing="2",
        width="100%",
        align_items="start",
    )


def _media_preview(item: rx.Var) -> rx.Component:
    """One generated file as Borradores shows it (`creative_pages._media_item`): a rounded
    frame with its ring and shadow, the file's bar under it. A video keeps the 9:16 frame;
    an image keeps its own shape — a story or a square is never cropped to 4:5."""
    is_video = item.media_type == "video"
    return rx.vstack(
        rx.cond(
            is_video,
            rx.video(
                src=_item_src(item),
                poster=_item_poster(item),
                controls=True,
                width="100%",
                height="auto",
                # a carousel's video is a feed slide (4:5 or 1:1): framed at its own
                # shape — in the 9:16 frame of a Reel its sides, and the words on
                # them, were cut off (2026-10-09: "las letras se cortan")
                class_name=rx.cond(
                    item.is_slide, "q-rv-media q-rv-media--slide", "q-rv-media q-rv-media--video"
                ),
            ),
            rx.image(src=_item_src(item), alt="", height="auto", class_name="q-rv-media"),
        ),
        rx.hstack(
            rx.center(
                rx.cond(is_video, rx.icon("film", size=15), rx.icon("image", size=15)),
                class_name="q-rv-glyph",
            ),
            rx.vstack(
                rx.text(item.label, size="2", weight="bold"),
                rx.text(rx.cond(is_video, "Video", "Imagen"), size="1", color=T.TEXT_MUTED),
                spacing="0",
                min_width="0",
            ),
            rx.spacer(),
            _item_download(item),
            align="center",
            spacing="2",
            width="100%",
            class_name="q-rv-mediabar",
        ),
        spacing="3",
        align="center",
        width="100%",
    )


def _media_result(
    *sections: rx.Component,
    title: str,
    icon: str,
    empty: str = "",
) -> rx.Component:
    """Every piece with media is shown the same way (§ request 2026-10-08), laid out as
    Borradores lays a draft out (`creative_pages._review_panel`): a grid, the media on its
    own stage in a fixed track, a real gutter, the text in its sections beside it."""
    media = rx.cond(
        # § request 2026-10-08: a carousel's slides as a real carousel, not stacked
        CreativeState.gen_is_carousel,
        media_carousel(
            CreativeState.gen_draft.media,
            CreativeState.gen_slide,
            on_prev=CreativeState.gen_slide_step(-1),
            on_next=CreativeState.gen_slide_step(1),
            on_pick=CreativeState.gen_slide_pick,
            on_tick=CreativeState.gen_slide_auto,
            render_item=_media_preview,
        ),
        rx.vstack(
            rx.foreach(CreativeState.gen_draft.media, _media_preview),
            spacing="3",
            width="100%",
        ),
    )
    if empty:
        # a template's outputs land one by one; until the first, say so
        media = rx.cond(
            CreativeState.gen_draft.media.length() > 0,
            media,
            rx.text(empty, size="2", color=T.TEXT_MUTED),
        )
    return _card(
        rx.box(
            rx.box(
                media,
                class_name="q-rv-stage",
                width="100%",
                max_width=rx.breakpoints(initial="22rem", md="none"),
                margin_x=rx.breakpoints(initial="auto", md="0"),
            ),
            rx.vstack(
                *(rx.box(section, class_name="q-rv-section") for section in sections),
                spacing="3",
                min_width="0",
                width="100%",
            ),
            display="grid",
            grid_template_columns=rx.breakpoints(
                initial="minmax(0, 1fr)",
                md="18rem minmax(0, 1fr)",
                xl="20rem minmax(0, 1fr)",
            ),
            column_gap=rx.breakpoints(initial="0", md="2rem", xl="2.5rem"),
            row_gap="1.5rem",
            align_items="start",
            width="100%",
        ),
        title=title,
        icon=icon,
        actions=(_variant_switch(),),
    )


def _video_result() -> rx.Component:
    """Avatar video (human or animated): the video, its script, the post. A Seedance 1.0
    video is silent, so its script is not "read" — it stays as the post's script. A video
    by parts (`shot_video`, ADR 44) has no file of its own: `_parts_video_result`."""
    return rx.cond(
        CreativeState.gen_kind == "shot_video",
        _parts_video_result(),
        _media_result(
            rx.fragment(
                rx.text(
                    rx.cond(CreativeState.video_on_seedance, "Guion", "Guion leído"),
                    class_name="q-rv-title",
                ),
                rx.text(
                    CreativeState.gen_variant_vm.script, class_name="q-rv-read q-rv-read--multi"
                ),
            ),
            _post_text(),
            title="Video",
            icon="video",
        ),
    )


def _parts_video_result() -> rx.Component:
    """A video by parts on its result (UI-7, m-24921082): how each part is doing
    (`part_progress_panel`, the screen's one poll), then «Tu video completo»
    (`final_video_card`, UI-9 — always mounted: it is the one that offers «Crear la
    parte N» while parts are missing), then the post's text. Never the empty video stage
    of a single video: its media is the join, not a file of the parent.

    Shown once the parent's own text came out (`gen_is_ready`, as every other kind):
    while the parent is `drafting` its parts do not exist yet (the creative worker
    creates them once its text passes, UI-6), so the rows would all read «Sin crear» —
    the generic wait (`_waiting`) says it better meanwhile."""
    # lazy: `final_video_card` imports `creative_pages`, which imports this module
    from .final_video_card import final_video_card  # noqa: PLC0415

    return rx.vstack(
        part_progress_panel(CreativeState.gen_draft_id, with_card=True),
        final_video_card(CreativeState.gen_draft_id),
        _card(_post_text(), actions=(_variant_switch(),)),
        spacing="3",
        width="100%",
    )


def _image_result() -> rx.Component:
    """Ad image: the image, or the carousel's slides in order (the scene generated by
    Seedream, the words and the logo set on top)."""
    return _media_result(_post_text(), title="Imagen", icon="image")


def _template_result() -> rx.Component:
    """Template run: every output as it lands (Reel, feed, story), then the post's text.
    An output still rendering is simply not in the list yet (plan §2.2: a still never
    waits for the video)."""
    return _media_result(
        _post_text(),
        title="Tu paquete",
        icon="layout-template",
        empty="Las salidas aparecen aquí según van saliendo.",
    )


def _waiting() -> rx.Component:
    # § request 2026-10-02: every Brand Kit loader is the progress-bar one. A render
    # reports no progress, so the bar creeps; a video can outlast it (gen_timed_out).
    return rx.cond(
        CreativeState.gen_recovering,
        # m-25419940: only the notice — no bar, no «takes a few minutes»; it may take days
        rx.fragment(
            _card(callout(PREVIEW_RECOVERING_CREATE_TEXT, "info")),
            # the slow watch lasts while the page says it is on screen
            rx.moment(
                interval=REEL_WAIT_HEARTBEAT_MS,
                on_change=lambda _tick: CreativeState.final_wait_heartbeat,
                display="none",
            ),
        ),
        _card(
            progress_panel(
                CreativeState.gen_waiting_label,
                rx.cond(
                    CreativeState.gen_long_design,
                    LONG_DESIGN_TEXT,
                    rx.cond(
                        CreativeState.gen_timed_out,
                        "",
                        "Puedes quedarte aquí: el resultado aparece solo cuando esté listo.",
                    ),
                ),
                creep_seconds=rx.cond(CreativeState.gen_long_design, 180, 60),
            ),
            rx.cond(
                CreativeState.gen_waiting_vendor,
                # m-24852154: true now — the video lands in Por aprobar on its own
                callout(WAITING_VENDOR_TEXT, "warn"),
                rx.cond(
                    CreativeState.gen_timed_out,
                    callout(LATE_DESIGN_TEXT, "warn"),
                ),
            ),
        ),
    )


def _clip_waiting() -> rx.Component:
    """`_waiting`, or — a Clip whose avatars are being made — their box (m-25112921)."""
    return clip_wait_or(
        CreativeState.gen_draft_id, CreativeState.gen_draft.clip_mixed, _waiting(), _card
    )


def _failed() -> rx.Component:
    from .creative_pages import finish_gallery_button  # noqa: PLC0415

    return rx.vstack(
        callout(
            rx.cond(
                CreativeState.gen_failure_label != "",
                CreativeState.gen_failure_label,
                "No se pudo crear esta publicación.",
            ),
            "error",
        ),
        # m-24820842: a gallery that kept some slides makes only the missing ones
        rx.cond(
            CreativeState.gen_draft.can_finish_gallery,
            finish_gallery_button(
                CreativeState.finish_gallery_generated, CreativeState.gen_draft.missing_slides
            ),
            rx.cond(CreativeState.gen_failure_brand_fix, brand_fix_link()),
        ),
        spacing="3",
        width="100%",
        align_items="start",
    )


def _result_view() -> rx.Component:
    from .queue_notice import queue_notice  # noqa: PLC0415

    return rx.vstack(
        rx.cond(
            CreativeState.gen_draft,
            rx.cond(
                # m-25112921: «en fila» would be false beside the avatars' box
                CreativeState.gen_is_drafting & avatar_waiting(CreativeState.gen_draft_id),
                rx.fragment(),
                queue_notice(CreativeState.gen_draft.queue, CreativeState.gen_draft.draft_id),
            ),
        ),
        rx.cond(CreativeState.action_error != "", callout(CreativeState.action_error, "warn")),
        # the catalog price edited in «Datos clave»: updated with this piece, or why not
        rx.cond(
            CreativeState.gen_price_note != "",
            rx.cond(
                CreativeState.gen_price_ok,
                callout(CreativeState.gen_price_note, "ok"),
                callout(CreativeState.gen_price_note, "warn"),
            ),
        ),
        # what the piece is — metadata, so `tag`s (§5.3), not state badges
        rx.hstack(
            rx.cond(
                CreativeState.gen_draft,
                tag(
                    rx.cond(
                        CreativeState.gen_kind == "shot_video",
                        PARTS_KIND_LABEL,
                        CreativeState.gen_kind_label,
                    ),
                    size="2",
                ),
            ),
            tag(CreativeState.effective_format_label, size="2"),
            spacing="2",
        ),
        # m-25192166: the same notices its review page shows, before the image itself
        rx.cond(
            CreativeState.gen_is_ready,
            rx.foreach(CreativeState.gen_notices, lambda warning: callout(warning, "warn")),
        ),
        rx.cond(
            CreativeState.gen_is_ready,
            rx.foreach(CreativeState.gen_notes, lambda text: callout(text, "info")),
        ),
        rx.cond(
            CreativeState.gen_is_ready,
            rx.match(
                CreativeState.gen_kind,
                ("creator_script", _script_result()),
                ("static_flyer", _image_result()),
                ("template", _template_result()),
                ("carousel", _carousel_result()),
                _video_result(),
            ),
            rx.cond(
                CreativeState.gen_is_failed,
                rx.cond(CreativeState.gen_draft.queue.cancelled, rx.fragment(), _failed()),
                _clip_waiting(),
            ),
        ),
        clip_wait_one_watcher(
            CreativeState.gen_draft_id,
            CreativeState.gen_draft.clip_avatars & CreativeState.gen_is_drafting,
        ),
        # UX review 2026-11-03: «otra» meant another publication to the owner, yet it
        # kept the last one's text, logos and products — two intentions, two buttons
        # review 2026-11-04: «otra versión de esta» only of a piece that came out — a
        # failed one or one still being made has nothing to make another version of
        rx.flex(
            rx.cond(
                CreativeState.gen_is_ready,
                rx.button(
                    rx.icon("copy", size=16),
                    NEW_VERSION_LABEL,
                    variant="soft",
                    color_scheme="gray",
                    on_click=CreativeState.new_generation,
                    size="3",
                    min_height="44px",
                ),
            ),
            rx.button(
                rx.icon("plus", size=16),
                NEW_PIECE_LABEL,
                variant="soft",
                on_click=CreativeState.start_new_piece,
                size="3",
                min_height="44px",
            ),
            spacing="3",
            wrap="wrap",
            width="100%",
        ),
        spacing="4",
        width="100%",
        align_items="start",
    )


def _flag(icon: str, text: str, button: rx.Component) -> rx.Component:
    """A small warning with its one button: beside the text, below it when its box is
    narrow (`.q-cr-flag`, a container)."""
    return rx.box(
        rx.flex(
            rx.hstack(
                rx.icon(icon, size=T.ICON_SM, color=T.tone_color("warn", 11), flex_shrink="0"),
                rx.text(text, size="2", color=T.tone_color("warn", 11), flex="1"),
                spacing="3",
                align="center",
                flex="1",
                min_width="0",
            ),
            button,
            class_name="q-cr-flag-row",
            gap="0.75rem",
            width="100%",
        ),
        class_name="q-cr-flag",
        padding="0.6rem 0.85rem",
        background=T.tone_color("warn", 2),
        border=f"1px solid {T.tone_color('warn', 6)}",
        border_radius=T.RADIUS_CONTROL,
        role="status",
    )


def _voice_flag() -> rx.Component:
    """The Brand Kit's Tu voz y tono is still to configure (§ request 2026-10-06): a small
    warning above the step, with the one button that goes to configure it. It never
    blocks Generar — the piece just comes out with the default tone."""
    return _flag(
        "mic-off",
        "Tu marca todavía no tiene su voz: lo que crees sonará genérico.",
        rx.button(
            "Preparar mi voz",
            rx.icon("arrow-right", size=14),
            size="2",
            min_height=T.TAP,
            variant="soft",
            **T.tone_scheme("warn"),
            on_click=CreativeState.configure_voice,
            flex_shrink="0",
        ),
    )


def _brand_flag() -> rx.Component:
    """The brand is not ready to create from (m-24842979): say it in the owner's words,
    with the one button that goes to complete it — the kit inside the session. It never
    blocks Generar (the readiness gate is lifted, § request 2026-09-30)."""
    return _flag(
        "palette",
        "Completa tu marca (colores, logo y forma de hablar) para que todo salga con tu estilo.",
        button_link(
            "Completar mi marca",
            rx.icon("arrow-right", size=14),
            href=BRAND_KIT_ROUTE,
            size="2",
            min_height=T.TAP,
            variant="soft",
            **T.tone_scheme("warn"),
            flex_shrink="0",
        ),
    )


def _generator_body() -> rx.Component:
    """The workspace, shared by the step frame and the non-wizard modes (m-24985141: no
    product screen before it — the product is optional, chosen in «Tus productos»)."""
    return rx.cond(
        CreativeState.create_loading | ~CreativeState.create_entered,
        card(_loading_view("Cargando el generador"), width="100%"),
        # the size container both layouts measure (assets/qualify-creative.css)
        rx.box(
            rx.box(
                _options_panel(),
                _workspace(CreativeState.readiness),
                class_name="q-cr-layout",
                width="100%",
                flex="1",
            ),
            class_name="q-cr-host",
        ),
    )


def _generator_frame() -> rx.Component:
    loading = CreativeState.create_loading | ~CreativeState.create_entered
    active = CreativeState.create_uses_step_frame
    frame = step_frame(
        rx.cond(
            active & CreativeState.create_entered & ~CreativeState.create_loading,
            step_sync(
                CreativeState.create_step_n,
                CreativeState.gen_direction,
                epoch=CreativeState.create_entry_epoch,
            ),
        ),
        _generator_body(),
        media_drawer(),
        _product_confirm_dialog(),
        head=rx.cond(
            active,
            step_head(
                rx.cond(loading, "Crear publicación", CreativeState.create_step_title),
                step=CreativeState.create_step_n,
                total=CreativeState.create_step_m,
                # UI-1 (m-24921075): «‹ Ideas para tus reels» for a piece opened by
                # «Hacer uno parecido», back to the ideas; else «‹ Inicio»
                back_label=CreativeState.create_back_label,
                on_exit=CreativeState.exit_create,
                below=rx.cond(CreativeState.generator_view != "result", _view_steps()),
                tools=rx.cond(_assist_shown(), assistant_toggle(idle=_assist_idle())),
            ),
            page_header(
                "Crear publicación",
                "Elige qué quieres crear.",
                rx.cond(_assist_shown(), assistant_toggle(idle=_assist_idle())),
                kicker=rx.cond(
                    (CreativeState.gen_mode == "variations") & VariationsState.has_set,
                    back_link("Tus grupos", on_click=VariationsState.close_set),
                ),
            ),
        ),
        foot=rx.cond(
            active & ~loading,
            # UI-7 (Deivid, «Solo el de la tarjeta»): a video by parts is approved only
            # with «Aprobar» in «Tu video completo»; its foot keeps «Atrás» and «Seguir
            # después», no primary
            rx.cond(
                # m-25195547: the block is the way forward; only leaving stays in the foot
                CreativeState.style_gate_view != "",
                step_foot(
                    None,
                    step=CreativeState.create_step_n,
                    on_primary=None,
                    on_later=CreativeState.save_for_later,
                ),
                rx.cond(
                    _approves_on_card(),
                    step_foot(
                        None,
                        step=CreativeState.create_step_n,
                        on_primary=None,
                        on_back=CreativeState.create_back,
                        on_later=CreativeState.save_for_later,
                    ),
                    step_foot(
                        CreativeState.create_primary_label,
                        step=CreativeState.create_step_n,
                        on_primary=CreativeState.create_continue,
                        on_back=CreativeState.create_back,
                        on_later=CreativeState.save_for_later,
                        primary_disabled=CreativeState.create_primary_disabled,
                        primary_loading=CreativeState.is_submitting,
                        primary_busy=CreativeState.create_primary_busy,
                        reason=CreativeState.create_reason,
                    ),
                ),
            ),
        ),
        step=CreativeState.create_step_n,
        direction=CreativeState.gen_direction,
        on_pop=CreativeState.enter_create_step,
        on_enter=CreativeState.enter_create_step,
        on_leave=CreativeState.leave_create_frame,
    )
    # Discovery and variations are forms, not numbered wizards. Keep one workspace
    # mounted when changing mode, and restore the usual mobile navigation for them.
    frame.class_name = rx.cond(
        active, "q-step-frame q-create-frame", "q-generator-form q-create-frame"
    )
    return frame


def generator_page() -> rx.Component:
    """Create's real steps share one frame. Variations remains a form. CM-7
    (m-24955928): `/create?medios=…` — what the owner chose in Galería — is its own short
    screen (`create_gallery_page`), never the generator."""
    from .create_gallery_page import create_gallery_view  # noqa: PLC0415
    from .create_gallery_state import CreateGalleryState  # noqa: PLC0415

    return app_shell(
        rx.cond(CreateGalleryState.active, create_gallery_view(), _generator_frame()),
        assistant=rx.cond(_assist_shown(), _create_assistant()),
    )


def _join_not_ready() -> rx.Var:
    """UI-9 has no joined video to review: waiting, joining, rejoining, failed, purged or
    not read yet (`FinalVideoState.join_state` other than `ready` / `approved`)."""
    return ~((FinalVideoState.join_state == "ready") | (FinalVideoState.join_state == "approved"))


def _approves_on_card() -> rx.Var:
    """UI-7: the result of a video by parts — approved only on its card (UI-9)."""
    return (CreativeState.generator_view == "result") & (CreativeState.gen_kind == "shot_video")


def _parts_hold() -> rx.Var:
    """UI-7: the result of a video by parts whose text came out (never a failed or
    cancelled one) with parts not made or waiting for the owner
    (`PartProgressState.parts_pending`) or no joined video yet (`_join_not_ready`): its
    heading says «Así va tu video…», not «Así quedó…»."""
    return (
        (CreativeState.generator_view == "result")
        & (CreativeState.gen_kind == "shot_video")
        & CreativeState.gen_is_ready
        & ~CreativeState.gen_draft.queue.cancelled
        & (PartProgressState.parts_pending | _join_not_ready())
    )


def _takes_brand_style() -> rx.Var[bool]:
    """The first screen of an image (one, a carousel, a template or variations): where the brand's
    style may still be chosen (m-25042557). Never over a script, a video, the ideas or a result."""
    first = (
        CreativeState.create_uses_step_frame
        & rx.Var.create(list(STYLED_CATEGORIES)).contains(CreativeState.gen_category)
        & (CreativeState.generator_view != "result")
        & CreativeState.gen_is_first_view
    )
    variations = (CreativeState.gen_mode == "variations") & ~VariationsState.has_set
    return (first | variations) & ~CreativeState.gen_generating


def _workspace(readiness: rx.Var) -> rx.Component:
    """The centre of /create: what was chosen, the brand's warnings, and then the
    discovery, the piece once generated, or the chosen option's views."""
    blocked = CreativeState.style_gate_view == "blocked"
    notices = one_notice(
        only_one=CreativeState.one_notice,
        style=_takes_brand_style(),
        read=StyleChoiceState.create_read,
        place=StyleChoiceState.create_place,
        brand=rx.cond(readiness, ~readiness.can_generate, False),
        voice=CreativeState.kit_voice_missing,
    )
    result = card(
        rx.vstack(
            # UI-7: a video by parts is not «Así quedó» while its parts are coming
            rx.text(
                rx.cond(_parts_hold(), PARTS_HEADING_TEXT, _RESULT_HEADING[1]),
                size="2",
                color=T.TEXT_MUTED,
            ),
            _result_view(),
            spacing="4",
            width="100%",
            align_items="start",
        ),
        padding="1.75rem",
        width="100%",
        id="gen-result",
        scroll_margin_top=T.SCROLL_MARGIN_TOP,
    )
    return rx.vstack(
        rx.cond(
            # m-25195547: in «Variaciones» it repeats the row above the block
            ~CreativeState.create_uses_step_frame
            & ~((CreativeState.gen_mode == "variations") & _style_blocked()),
            _kind_header(),
        ),
        _create_error(),
        style_choice_notice(
            reads=CreativeState.one_notice & _takes_brand_style(),
            shown=notices.style & ~blocked,
        ),
        style_gate_hooks(),
        # The BrandReadiness gate is lifted for now (§ request 2026-09-30):
        # the warning stays, but it never blocks Generar. Both notices are about creating
        # a piece: the reels ideas (R7, UX review 6) do not show them — on a phone they
        # pushed the first idea below the screen.
        rx.cond(
            (CreativeState.gen_mode != "discover")
            & ~blocked
            # m-25434925: in the numbered wizard, its first step only
            & (
                ~CreativeState.create_uses_step_frame
                | (CreativeState.gen_is_first_view & (CreativeState.generator_view != "result"))
            ),
            rx.fragment(
                rx.cond(notices.brand, _brand_flag()),
                rx.cond(notices.voice, _voice_flag()),
            ),
        ),
        # § request 2026-10-09: while a piece generates the form is off — it
        # comes back on its own when the piece is ready (or failed)
        rx.cond(
            CreativeState.gen_generating,
            callout(
                "Creando tu publicación. El formulario se reactiva cuando termine; "
                "te avisamos aquí.",
                "info",
                icon="loader-circle",
            ),
        ),
        rx.match(
            CreativeState.gen_mode,
            ("discover", _discover_view()),
            ("variations", variations_view()),
            rx.cond(
                CreativeState.generator_view == "result",
                result,
                rx.match(
                    CreativeState.style_gate_view,
                    ("reading", skeleton_card(4)),
                    ("blocked", style_gate_block()),
                    _create_view(),
                ),
            ),
        ),
        spacing="4",
        width="100%",
        min_width="0",
        min_height="100%",
        # CREAR-6: where choosing an option scrolls to on a phone (`_scroll_to_view`)
        id="q-cr-view",
        scroll_margin_top=T.SCROLL_MARGIN_TOP,
    )


def _slide_stock_fields() -> rx.Component:
    """A slide holding an inspiration video (picked from the slide's «Inspiración»
    tab): the video it uses and its words — always the title or the button: the words and
    the logo over it are what make it the brand's piece."""
    current = CreativeState.carousel_current
    index = CreativeState.carousel_selected
    return rx.vstack(
        rx.hstack(
            _slide_thumb(current["view"], current["media_type"], size="5rem"),
            rx.vstack(
                rx.text(current["label"], size="2"),
                rx.text(
                    "Video · ajustado al formato, con tu texto y tu logo encima",
                    size="1",
                    color=T.TEXT_MUTED,
                ),
                rx.button(
                    "Quitar video",
                    variant="ghost",
                    color_scheme="gray",
                    size="1",
                    on_click=CreativeState.set_slide_source("generated"),
                ),
                spacing="1",
                align_items="start",
            ),
            spacing="3",
            align="center",
        ),
        _slide_panel(
            rx.text("Texto encima", size="1", color=T.TEXT_MUTED),
            rx.segmented_control.root(
                rx.segmented_control.item("Título", value="hook"),
                # m-25017276: printed as text, never a button
                rx.segmented_control.item("Invitación a comprar o escribir", value="cta"),
                value=current["text"],
                on_change=lambda value: CreativeState.set_slide_field(index, "text", value),
                size="2",
                width="100%",
            ),
            width="100%",
        ),
        spacing="4",
        width="100%",
        align_items="stretch",
    )
