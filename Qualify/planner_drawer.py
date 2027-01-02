"""The Planificador's side panels (QUA-118 v2, founder review 2026-10-06): «Programar
publicación» — several POSTs planned in one go — and the event's own panel, which also
shows the POST. No modal anywhere on the screen: both are right-edge panels (`ui.drawer`)
and every confirmation is asked inside the panel, never in a dialog on top of it.

«Programar publicación» walks three steps named by a glyph and a word, never a number:

1. **Contenido** — the POSTs as a grid of tiles in their real shape. A ready one is a
   solid tile you can pick (several); one that is not ready is drawn with a dashed frame
   and cannot be picked (D1), with the reason on hover. Each tile says its format (Reel,
   Historia, Carrusel, Feed) by colour + glyph + word, and its temperature: **Cold**
   (evergreen, proven — it has gone out again and again) or **Hot** (new, still proving
   itself), see `planner_vm.temperature`.
2. **Cuándo sale** («Paso 2 de 3 · ¿Cuándo sale?», m-24842985, N6) — one card per piece
   asking only the day and the hour, or «Ahora» (planned at the instant «Programar» is
   tapped). The accounts already chosen are said in one line («Sale en @cuenta
   (Instagram)»); output, destination, accounts, campaign, tags and weekly repetition
   sit behind «Más opciones», which opens on its own when what is missing is in there.
3. **Confirmar** — one sentence («Sale el jueves 30 a las 7:00 p. m. en Instagram
   @cuenta», N13), then the day as it will go out: a phone-shaped mock of each piece in
   its channel's shape on a timeline, each with ✎ / 🗑, and the plan's goals folded
   behind «Más opciones».

Colours are identity here, never state: a format has its scale (`q-kind-*` in
`assets/qualify.css`), a goal has its scale, and Cold/Hot their own gradient. States keep
speaking through `signal_pill` tones. Every block of the steps and of the event panel
(tiles, plan cards, fact tiles, the hero, the timeline) sits on the system's card
material and every chip on its control material — `assets/qualify-planner.css`, on the
`--q-card-*` / `--q-control-*` tokens, no blur inside the grids (plan D5).
"""

from __future__ import annotations

from typing import Any

import reflex as rx
from qualify_api.planner.publishable import STORY_CAPTION_NOTE
from qualify_api.planner.recurrence import SERIES_CAP

from .campaign_provider import COLOR_LABELS
from .offer_mark_ui import offer_mark_control
from .planner_state import CONFIRM_CANCEL, CONFIRM_REMOVE, PlannerState
from .planner_upload_vm import (
    ACCEPT as OWN_UPLOAD_ACCEPT,
)
from .planner_upload_vm import (
    ADD_TILE_HINT,
    ADD_TILE_ID,
    ADD_TILE_LABEL,
    ADD_TILE_TITLE,
    BACK_TO_GRID,
    BACK_TO_GRID_PLACE,
    CAPTION_LABEL,
    CAPTION_PLACEHOLDER,
    CHANGE_FILE,
    CUT_CONNECTION_HINT,
    DROP_HINT,
    EMPTY_HINT,
    NOT_LISTED_TEXT,
    PHOTO_STORY_NOTE,
    PICK_DESKTOP_HINT,
    PICK_HINT,
    PICK_TITLE,
    PICKER_MAX_BYTES,
    SHOW_AGAIN,
    UPLOAD_ID,
    UPLOAD_STORY_HELP,
    VIEW_HINT,
    VIEW_TITLE,
    VIEW_TITLE_ID,
)
from .planner_upload_vm import SAVE as OWN_UPLOAD_SAVE
from .planner_upload_vm import VIDEO as OWN_UPLOAD_VIDEO
from .planner_vm import (
    ASSIGN_STEP_ICONS,
    ASSIGN_STEPS,
    AUTO_PUBLISH_ACTIVE,
    AUTO_PUBLISH_NO_CONNECTION,
    BACK_TO_WEEK,
    CANCEL_QUESTION,
    DEST_PREFIX_OUT,
    DEST_PREFIX_PLANNED,
    EXPIRED_NOTE,
    NOW_LABEL,
    PANEL_HINT_PLANNED,
    PANEL_TITLE_PLANNED,
    PLAN_GOALS,
    PROVEN_LEGEND,
    RESCHEDULE_AGAIN,
    REVIEW_EDIT_LINK,
    REVIEW_ERROR_ID,
    REVIEW_NOTHING_WITHOUT_YOU,
    SEE_PIECE,
    STEP_POST,
    STEP_PREVIEW,
    STEP_WHEN,
    STORY_TOO_LONG_TAG,
    TAG_COLORS,
    TEMPERATURE_COLD,
    TEMPERATURE_HOT,
    TEMPERATURE_ICONS,
    UNPROVEN_LEGEND,
    VIEW_ON_INSTAGRAM,
    WEEKDAY_INITIALS,
    WEEKDAY_NAMES,
)
from .post_card import (
    campaign_badge,
    color_swatches,
    destination_badge,
    destination_icon,
    grid_src,
    kind_chip,
    media_fill,
    temperature_badge,
    viewable_src,
)
from .promotion_entry import promotion_event_query, promotion_link
from .promotion_vm import (
    STORY_AD_CONTINUE,
    STORY_AD_DECLINE,
    STORY_AD_HINT,
    STORY_AD_NOTICE,
    STORY_AD_ONLY,
    STORY_AD_OPTION,
)
from .r2_media import BACKEND_BASE
from .story_mark_vm import STORY_MARK_LABEL
from .ui import (
    back_link,
    button_link,
    callout,
    choice_chip,
    choice_group,
    confirm_dialog,
    drawer,
    dropzone,
    empty_state,
    filter_row,
    fold,
    loading_spinner,
    media_thumb,
    more_options,
    quantity_stepper,
    removable_pill,
    signal_pill,
    skeleton_card,
    stepper,
    switch_row,
    tone_badge,
)
from .ui import tokens as T
from .ui.flow_history import flow_sync
from .ui.steps import focus_drawer_opener, focus_drawer_title, step_foot, step_progress
from .ui.steps_vm import NEXT_LABEL

#: m-24842985 (N6): what is not the day and the hour waits behind this fold.
MORE_OPTIONS = "Más opciones"
MORE_OPTIONS_GOALS = "Más opciones: metas de esta planificación"

# Lucide ships no brand logos, so each platform gets a generic glyph in its identity
# colour (T.PLATFORM_SCALE); the list view and the panel spell the name out.
_PLATFORM_ICON = {"instagram": "camera", "facebook": "users", "tiktok": "music-2"}
_KIND_FILTERS: tuple[tuple[str, str], ...] = (
    ("all", "Todo"),
    ("image", "Imágenes"),
    ("video", "Videos"),
    ("carousel", "Carruseles"),
    ("pack", "Multiformato"),
)


# ---------------------------------------------------------------------------
# Small shared pieces (also used by the calendar)


def platform_icon(platform: rx.Var[str], size: int = T.ICON_SM) -> rx.Component:
    """The platform's glyph in its identity scale (`T.platform_scale`, step 9 — the solid
    step, as the Radix variable so it follows light and dark)."""
    return rx.match(
        platform,
        *[
            (key, rx.icon(icon, size=size, color=f"var(--{T.platform_scale(key)}-9)"))
            for key, icon in _PLATFORM_ICON.items()
        ],
        rx.icon("globe", size=size, color=T.TEXT_MUTED),
    )


def channel_mark(platform: rx.Var[str]) -> rx.Component:
    """The channel at a glance: a small tile in the platform's own colours (`.q-ch-*`,
    `assets/qualify-planner.css` — the brand said in Radix scales) with a generic glyph
    (Lucide has no brand logos) that inherits the tile's white, the platform's name as
    tooltip. Always next to the account handle, so the word is there too."""
    return rx.match(
        platform,
        *[
            (
                key,
                rx.center(
                    rx.icon(icon, size=10, stroke_width=2.5),
                    class_name=f"q-ch q-ch-{key}",
                    title=T.PLATFORM_LABEL.get(key, key),
                    aria_label=T.PLATFORM_LABEL.get(key, key),
                ),
            )
            for key, icon in _PLATFORM_ICON.items()
        ],
        rx.center(rx.icon("globe", size=10), class_name="q-ch"),
    )


def tag_badge(tag, *, solid: bool = False) -> rx.Component:
    """A planning tag in its palette colour (identity, like a platform: never a state)."""
    return rx.match(
        tag.color,
        *[
            (
                c,
                rx.badge(
                    tag.name,
                    color_scheme=c,
                    variant="solid" if solid else "soft",
                    radius="full",
                    size="1",
                ),
            )
            for c in TAG_COLORS
        ],
        rx.badge(tag.name, color_scheme="gray", variant="soft", radius="full", size="1"),
    )


def tag_badge_plain(tag) -> rx.Component:
    """One-parameter form for `rx.foreach`, which counts the render function's params."""
    return tag_badge(tag)


def tag_dot(tag) -> rx.Component:
    return rx.box(
        class_name="q-tag-dot q-tint-" + tag.color,
        title=tag.name,
    )


def _section_title(
    icon: str, title: str, hint: str | rx.Var | None = None, *, title_id: str = ""
) -> rx.Component:
    """`title_id` makes the title a focus target for a script (never a Tab stop)."""
    focus = {"id": title_id, "tab_index": -1, "as_": "p"} if title_id else {}
    return rx.hstack(
        rx.center(rx.icon(icon, size=15), class_name="q-section-glyph"),
        rx.vstack(
            rx.text(title, size="3", weight="bold", **focus),
            *([rx.text(hint, size="1", color=T.TEXT_MUTED)] if hint is not None else []),
            spacing="0",
        ),
        align="center",
        spacing="3",
    )


def _label(text: str) -> rx.Component:
    return rx.text(text, class_name="q-field-label")


# ---------------------------------------------------------------------------
# Step «Contenido» — the grid


#: On a phone the filters slide in one row (m-25434926): a chip focused by keyboard is
#: brought in whole, 32 px short of the right edge (the fade) or 4 px from the left (the
#: ring). Only the row moves, never the drawer; a mouse or finger press leaves it still.
_SHOW_FOCUSED_FILTER = """(() => {
  const c = document.activeElement;
  const r = c?.closest('.q-kind-filters');
  if (!r || !c.matches(':focus-visible') || r.scrollWidth <= r.clientWidth) return;
  const chip = c.getBoundingClientRect(), row = r.getBoundingClientRect();
  const past = chip.right - (row.right - 32), short = row.left + 4 - chip.left;
  if (past > 0) r.scrollLeft += Math.ceil(past);
  else if (short > 0) r.scrollLeft -= Math.ceil(short);
})()"""


def _kind_filter(key: str, label: str) -> rx.Component:
    count = PlannerState.form_kind_counts[key]
    chip = choice_chip(
        label,
        selected=PlannerState.form_kind_filter == key,
        count=count,
        on_click=PlannerState.set_form_kind_filter(key),
    )
    if key == "all":
        return chip
    return rx.cond(count > 0, chip)


def _tile(post) -> rx.Component:
    selected = PlannerState.form_selected_ids.contains(post.post_id)
    state_class = rx.cond(
        post.schedulable,
        rx.cond(selected, " q-tile--ready q-tile--selected", " q-tile--ready"),
        " q-tile--pending",
    )
    return rx.el.button(
        rx.box(
            media_fill(grid_src(post.grid_url, post.thumbnail_url), post.video_url, post.kind),
            rx.box(class_name="q-tile-shade"),
            rx.box(kind_chip(post.kind, post.kind_label, glass=True), class_name="q-tile-tl"),
            rx.cond(
                post.schedulable,
                rx.box(
                    rx.icon("check", size=13, stroke_width=3),
                    class_name="q-tile-check",
                    aria_hidden="true",
                ),
            ),
            rx.box(
                temperature_badge(post.temperature, post.temperature_label, post.temperature_hint),
                class_name="q-tile-bl",
            ),
            rx.cond(
                ~post.schedulable,
                rx.center(
                    rx.vstack(
                        rx.icon("hourglass", size=16),
                        rx.text("No listo", size="1", weight="bold"),
                        align="center",
                        spacing="1",
                    ),
                    class_name="q-tile-pending",
                ),
            ),
            class_name="q-tile-media",
        ),
        rx.box(
            rx.text(post.title, size="1", weight="bold", style=T.CLAMP_2, text_align="left"),
            # m-25398265: choosing it adds a date, said before it is chosen (it wraps)
            rx.cond(
                post.repeat_note != "",
                rx.text(post.repeat_note, size="1", color=T.TEXT_MUTED, text_align="left"),
            ),
            rx.cond(
                post.schedulable,
                rx.hstack(
                    rx.text("Sale como", size="1", color=T.TEXT_MUTED),
                    rx.foreach(
                        post.destinations,
                        lambda d: rx.cond(
                            d.available,
                            rx.box(
                                destination_icon(d.key, 11),
                                class_name="q-dest-dot q-dest-" + d.key,
                                title=d.label,
                                aria_label=d.label,
                            ),
                        ),
                    ),
                    spacing="1",
                    align="center",
                ),
                rx.text(
                    rx.cond(post.readiness_note != "", post.readiness_note, post.approval_label),
                    size="1",
                    color=T.tone_color("warn", 11),
                    style=T.ONE_LINE,
                ),
            ),
            class_name="q-tile-body",
        ),
        type="button",
        role="checkbox",
        aria_checked=selected,
        aria_disabled=~post.schedulable,
        aria_label=post.kind_label
        + " · "
        + post.title
        + rx.cond(post.repeat_note != "", " · " + post.repeat_note, ""),
        title=rx.cond(
            post.schedulable,
            post.temperature_hint,
            "Aún no está listo: "
            + rx.cond(post.readiness_note != "", post.readiness_note, post.approval_label),
        ),
        # The same Cold/Hot frost and embers as the /drafts cards.
        class_name="q-tile q-kind-"
        + post.kind
        + state_class
        + " q-chip-temp q-chip-temp--"
        + post.temperature,
        on_click=PlannerState.toggle_plan_post(post.post_id),
    )


def _legend_item(swatch: rx.Component, title: str, text: str) -> rx.Component:
    return rx.hstack(
        swatch,
        rx.vstack(
            rx.text(title, size="1", weight="bold"),
            rx.text(text, size="1", color=T.TEXT_MUTED),
            spacing="0",
            min_width="0",
        ),
        align="center",
        spacing="2",
        min_width="0",
    )


def _legend() -> rx.Component:
    """How to read a tile, in one box at the top of the step: its frame (ready or not)
    and its temperature."""
    return rx.box(
        _legend_item(
            rx.box(class_name="q-legend-solid"),
            "Lista para programar",
            "Marco sólido: puedes elegirla.",
        ),
        _legend_item(
            rx.box(class_name="q-legend-dashed"),
            "Aún no está lista",
            "Marco punteado: falta aprobación, texto, foto o video.",
        ),
        _legend_item(
            rx.box(
                rx.icon(TEMPERATURE_ICONS[TEMPERATURE_COLD], size=12),
                class_name="q-temp q-temp--cold q-temp--mini",
            ),
            "Ya probada",
            PROVEN_LEGEND,
        ),
        _legend_item(
            rx.box(
                rx.icon(TEMPERATURE_ICONS[TEMPERATURE_HOT], size=12),
                class_name="q-temp q-temp--hot q-temp--mini",
            ),
            "Por probar",
            UNPROVEN_LEGEND,
        ),
        class_name="q-legend-box",
    )


def _add_tile() -> rx.Component:
    """The grid's first card (m-25026384): «Subir foto o video» — the owner's own photo
    or video, uploaded right here and scheduled like any other piece. A real button of
    the tiles' size; the «+» never speaks alone (its words are on the card)."""
    return rx.el.button(
        rx.center(
            rx.vstack(
                rx.center(rx.icon("plus", size=22), class_name="q-tile-add-plus"),
                rx.text(ADD_TILE_TITLE, size="2", weight="bold", text_align="center"),
                align="center",
                spacing="2",
            ),
            class_name="q-tile-media q-tile-add-media",
        ),
        rx.box(
            rx.text(ADD_TILE_HINT, size="1", color=T.TEXT_MUTED, text_align="left"),
            class_name="q-tile-body",
        ),
        type="button",
        id=ADD_TILE_ID,
        aria_label=ADD_TILE_LABEL,
        title=ADD_TILE_LABEL,
        class_name="q-tile q-tile-add",
        on_click=PlannerState.open_own_upload,
    )


def _own_upload_status() -> rx.Component:
    """One live region, always mounted: only its words change, so a screen reader hears
    «Subiendo…» / «Preparando…» (same as «Crear publicación»)."""
    return rx.box(
        rx.cond(
            PlannerState.own_upload_busy,
            rx.vstack(
                rx.hstack(
                    rx.box(loading_spinner("sm"), aria_hidden="true"),
                    rx.text(PlannerState.own_upload_text, size="2", weight="medium"),
                    align="center",
                    spacing="2",
                ),
                rx.text(CUT_CONNECTION_HINT, size="1", color=T.TEXT_MUTED),
                align="center",
                spacing="1",
            ),
        ),
        role="status",
        aria_live="polite",
        width="100%",
    )


def _own_upload_zone(*children: rx.Component, variant: str) -> rx.Component:
    """The ONE dropzone of the view (`ui.dropzone`): the big «Toca para elegir» when
    nothing is stored yet, «Cambiar archivo» under the preview once it is. Never
    disabled while busy: an upload the network cut never reaches the handler that ends
    «Subiendo…», and the owner must be able to pick again."""
    return dropzone(
        *children,
        upload_id=UPLOAD_ID,
        accept=OWN_UPLOAD_ACCEPT,
        max_files=1,
        max_size=PICKER_MAX_BYTES,
        multiple=False,
        on_drop=[
            PlannerState.begin_own_upload,
            PlannerState.handle_own_upload(
                rx.upload_files(
                    upload_id=UPLOAD_ID,
                    on_upload_progress=PlannerState.own_upload_progress,
                )
            ),
        ],
        on_drop_rejected=PlannerState.own_upload_rejected,
        # m-25026384 review: no new file while «Guardar y continuar» runs (the saved
        # file and the one on screen must stay the same)
        disabled=PlannerState.own_upload_saving,
        variant=variant,
        drop_hint=DROP_HINT if variant == "zone" else None,
        width="100%",
    )


def _own_upload_pick() -> rx.Component:
    return _own_upload_zone(
        rx.vstack(
            rx.center(rx.icon("image-plus", size=22), class_name="q-section-glyph q-glyph-lg"),
            rx.text(PICK_TITLE, size="3", weight="medium"),
            rx.text(PICK_HINT, size="1", color=T.TEXT_MUTED),
            rx.text(
                PICK_DESKTOP_HINT,
                size="1",
                color=T.TEXT_MUTED,
                display=rx.breakpoints(initial="none", sm="block"),
            ),
            _own_upload_status(),
            align="center",
            spacing="2",
            text_align="center",
            width="100%",
        ),
        variant="zone",
    )


def _own_upload_preview() -> rx.Component:
    src = rx.get_upload_url(PlannerState.own_upload_key)
    return rx.vstack(
        rx.box(
            rx.cond(
                PlannerState.own_upload_media == OWN_UPLOAD_VIDEO,
                rx.el.video(
                    src=src,
                    controls=True,
                    preload="metadata",
                    # m-25026481: the frame Qualify took, while the video itself loads
                    poster=rx.cond(
                        PlannerState.own_upload_poster_key != "",
                        rx.get_upload_url(PlannerState.own_upload_poster_key),
                        "",
                    ),
                    plays_inline=True,
                    aria_label="Tu video: " + PlannerState.own_upload_name,
                    width="100%",
                    height="100%",
                ),
                media_thumb(
                    src,
                    width="100%",
                    height="100%",
                    fit="contain",
                    alt="Tu foto: " + PlannerState.own_upload_name,
                ),
            ),
            class_name="q-own-upload-preview",
        ),
        rx.hstack(
            rx.icon(
                rx.cond(PlannerState.own_upload_media == OWN_UPLOAD_VIDEO, "film", "image"),
                size=14,
                color=T.TEXT_MUTED,
            ),
            rx.text(PlannerState.own_upload_name, size="1", color=T.TEXT_MUTED, style=T.ONE_LINE),
            align="center",
            spacing="2",
            min_width="0",
            width="100%",
        ),
        _own_upload_zone(
            rx.hstack(
                rx.icon("refresh-cw", size=14),
                rx.text(CHANGE_FILE, size="2", weight="medium"),
                align="center",
                justify="center",
                spacing="2",
            ),
            variant="compact",
        ),
        _own_upload_status(),
        spacing="2",
        width="100%",
    )


#: The same zone and preview, reused by «Aprobados» › «Subir historia» (m-25040496).
own_upload_pick = _own_upload_pick
own_upload_preview = _own_upload_preview

_STORY_SWITCH_ID = "q-own-upload-story"
_STORY_NOTE_ID = "q-own-upload-story-note"


def _own_upload_story_switch() -> rx.Component:
    """m-25040496: «Es una historia» for the stored video — the piece page's words
    (`story_mark_vm`); off with its reason when the video lasts over 60 s."""
    return rx.vstack(
        rx.el.label(
            rx.hstack(
                rx.switch(
                    id=_STORY_SWITCH_ID,
                    checked=PlannerState.own_upload_story,
                    on_change=PlannerState.set_own_upload_story,
                    disabled=PlannerState.own_upload_saving | ~PlannerState.own_upload_story_can,
                    size="2",
                    custom_attrs={"aria-describedby": _STORY_NOTE_ID},
                ),
                rx.text(STORY_MARK_LABEL, size="2", weight="medium"),
                spacing="2",
                align="center",
                min_height="44px",
            ),
            html_for=_STORY_SWITCH_ID,
        ),
        rx.text(
            rx.cond(
                PlannerState.own_upload_story_reason != "",
                PlannerState.own_upload_story_reason,
                UPLOAD_STORY_HELP,
            ),
            id=_STORY_NOTE_ID,
            size="1",
            color=T.TEXT_MUTED,
        ),
        spacing="1",
        align_items="start",
        width="100%",
    )


def _own_upload_view() -> rx.Component:
    """«Sube tu foto o video» — step 1's body while the owner uploads ONE file: the
    zone (or the stored file's preview and «Cambiar archivo») and the optional text; the
    foot's «Guardar y continuar» creates the piece, selects it and opens «Cuándo sale».
    Same panel, no second drawer and no dialog (§9.1). No format is asked here: step 2
    asks «¿Dónde quieres publicarlo?»."""
    has_file = PlannerState.own_upload_key != ""
    return rx.vstack(
        back_link(
            BACK_TO_GRID_PLACE,
            aria_label=BACK_TO_GRID,
            disabled=PlannerState.own_upload_saving,
            on_click=PlannerState.close_own_upload,
        ),
        rx.box(
            _section_title("image-plus", VIEW_TITLE, VIEW_HINT, title_id=VIEW_TITLE_ID),
            class_name="q-step-panel",
        ),
        rx.cond(has_file, _own_upload_preview(), _own_upload_pick()),
        rx.cond(
            has_file,
            rx.vstack(
                rx.el.label(
                    CAPTION_LABEL, html_for="q-own-upload-caption", class_name="q-field-label"
                ),
                rx.text_area(
                    id="q-own-upload-caption",
                    value=PlannerState.own_upload_caption,
                    on_change=PlannerState.set_own_upload_caption,
                    placeholder=CAPTION_PLACEHOLDER,
                    max_length=2200,
                    disabled=PlannerState.own_upload_saving,
                    rows="3",
                    size="3",
                    width="100%",
                ),
                spacing="1",
                width="100%",
            ),
        ),
        # m-25040496: a video may be a historia from the start (a 9:16 photo already is)
        rx.cond(
            has_file & (PlannerState.own_upload_media == OWN_UPLOAD_VIDEO),
            _own_upload_story_switch(),
        ),
        # …and a vertical photo is saved as one by itself (`own_upload.shape_for`)
        rx.cond(
            has_file & PlannerState.own_upload_photo_story,
            rx.text(PHOTO_STORY_NOTE, size="1", color=T.TEXT_MUTED),
        ),
        rx.cond(
            PlannerState.own_upload_error != "",
            callout(PlannerState.own_upload_error, "error"),
        ),
        # saved, but the reload did not list it yet: the foot reads again (same file, same piece)
        rx.cond(PlannerState.own_upload_not_listed, callout(NOT_LISTED_TEXT, "info")),
        spacing="4",
        width="100%",
    )


def _step_grid() -> rx.Component:
    empty = rx.box(
        empty_state(
            "layout-grid",
            "No hay publicaciones para programar",
            EMPTY_HINT,
            button_link(
                rx.icon("sparkles", size=16),
                "Crear una publicación",
                variant="soft",
                size="3",
                href="/create",
            ),
        ),
        class_name="q-step-panel",
        width="100%",
    )
    return rx.vstack(
        # How to read a tile comes first, then the question and the pieces; on a phone
        # it is folded under the header, and `.q-content-step` tightens the step so the
        # pieces are in sight (m-25434926).
        rx.cond(
            PlannerState.schedulable.length() > 0,
            rx.box(_legend(), display=rx.breakpoints(initial="none", sm="block"), width="100%"),
        ),
        # The question and how to pick, in one header panel.
        rx.box(
            _section_title(
                "layout-grid",
                "¿Qué vas a publicar?",
                "Elige una o varias publicaciones listas, o sube una foto o un video tuyo. "
                "Cada una tendrá su propio horario.",
            ),
            rx.cond(
                PlannerState.schedulable.length() > 0,
                filter_row(
                    *[_kind_filter(key, label) for key, label in _KIND_FILTERS],
                    label="Tipo de publicación",
                    class_name="q-kind-filters",
                    # Tab leaves a half-cut chip where it is: bring it in (bubbles up)
                    on_focus=rx.call_script(_SHOW_FOCUSED_FILTER),
                ),
            ),
            class_name="q-step-panel q-content-head",
        ),
        rx.cond(
            PlannerState.schedulable.length() > 0,
            rx.box(
                more_options(
                    _legend(),
                    is_open=PlannerState.legend_open,
                    on_toggle=PlannerState.toggle_legend,
                    label="Cómo leer las publicaciones",
                ),
                display=rx.breakpoints(initial="block", sm="none"),
                width="100%",
            ),
        ),
        # m-25026384: «Subir foto o video» is always the first card, with or without
        # ready publications.
        rx.box(
            _add_tile(),
            rx.foreach(PlannerState.form_tiles, _tile),
            class_name="q-tile-grid",
        ),
        rx.cond(PlannerState.schedulable.length() == 0, empty),
        spacing="4",
        width="100%",
        class_name="q-content-step",
    )


def _step_content() -> rx.Component:
    return rx.cond(PlannerState.own_upload_view, _own_upload_view(), _step_grid())


# ---------------------------------------------------------------------------
# Step «Programación» — one card per piece


def _meridiem(row, value: str, label: str) -> rx.Component:
    selected = row.meridiem == value
    return rx.el.button(
        label,
        type="button",
        class_name=rx.cond(selected, "q-ampm q-ampm--on", "q-ampm"),
        aria_pressed=selected,
        on_click=PlannerState.set_item_meridiem(row.post_id, value),
    )


def _time_picker(row) -> rx.Component:
    """Hour, minute and a. m./p. m. with the app's own controls (the native time popup
    is drawn by the browser and cannot be styled)."""
    return rx.hstack(
        rx.select.root(
            rx.select.trigger(aria_label="Hora", min_width="3.6rem"),
            rx.select.content(*[rx.select.item(str(h), value=str(h)) for h in range(1, 13)]),
            value=row.hour12,
            on_change=lambda v: PlannerState.set_item_hour12(row.post_id, v),
        ),
        rx.text(":", weight="bold", color=T.TEXT_MUTED),
        rx.select.root(
            rx.select.trigger(aria_label="Minutos", min_width="3.6rem"),
            rx.select.content(
                rx.foreach(PlannerState.minute_options, lambda m: rx.select.item(m, value=m))
            ),
            value=row.minute,
            on_change=lambda v: PlannerState.set_item_minute(row.post_id, v),
        ),
        rx.box(
            _meridiem(row, "am", "a. m."),
            _meridiem(row, "pm", "p. m."),
            class_name="q-ampm-group",
            role="group",
            aria_label="a. m. o p. m.",
        ),
        align="center",
        spacing="1",
    )


def _account_chip(row, c) -> rx.Component:
    """One account to publish this piece to. An incompatible one is listed, disabled,
    with the reason (QUA-118 AC 6) — it can never be chosen."""
    on = row.connection_ids.contains(c.id)
    return rx.el.button(
        platform_icon(c.platform),
        rx.text(c.label, as_="span"),
        rx.cond(on, rx.icon("check", size=12, stroke_width=3)),
        type="button",
        role="checkbox",
        aria_checked=on,
        disabled=~c.compatible,
        title=rx.cond(c.compatible, c.label, "No compatible: " + c.note),
        class_name=rx.cond(on, "q-choice q-choice--on", "q-choice"),
        on_click=PlannerState.toggle_item_connection(row.post_id, c.id),
    )


def _tag_chip(row, t) -> rx.Component:
    on = row.tag_ids.contains(t.id)
    return rx.el.button(
        rx.box(class_name="q-tag-dot q-tint-" + t.color),
        rx.text(t.name, as_="span"),
        type="button",
        role="checkbox",
        aria_checked=on,
        class_name=rx.cond(on, "q-choice q-choice--tag q-tint-" + t.color, "q-choice"),
        on_click=PlannerState.toggle_item_tag(row.post_id, t.id),
    )


def _suggested_chip(row, suggestion) -> rx.Component:
    """A recommended tag not created yet: one click creates it and puts it here."""
    return rx.el.button(
        rx.icon("plus", size=11),
        rx.text(suggestion.name, as_="span"),
        type="button",
        title=suggestion.hint,
        class_name="q-choice q-choice--ghost",
        on_click=PlannerState.add_suggested_tag(suggestion.name, suggestion.color, row.post_id),
    )


def _weekday_chip(row, day: int) -> rx.Component:
    on = row.repeat_days.contains(day)
    return rx.el.button(
        WEEKDAY_INITIALS[day],
        type="button",
        role="checkbox",
        aria_checked=on,
        aria_label=WEEKDAY_NAMES[day],
        title=WEEKDAY_NAMES[day].capitalize(),
        class_name=rx.cond(on, "q-weekday q-weekday--on", "q-weekday"),
        on_click=PlannerState.toggle_item_repeat_day(row.post_id, day),
    )


def _repeat(row) -> rx.Component:
    """QUA-118 v2: a weekly series — which days of the week, at what time, for how many
    weeks — with the dates it adds up to. Hidden on a reschedule (a move is one event)."""
    return rx.cond(
        ~PlannerState.form_is_reschedule,
        rx.vstack(
            switch_row(
                "Repetir cada semana",
                checked=row.repeat,
                on_change=lambda v: PlannerState.set_item_repeat(row.post_id, v),
            ),
            rx.cond(
                row.repeat,
                rx.box(
                    rx.box(
                        _label("Días"),
                        rx.flex(
                            *[_weekday_chip(row, day) for day in range(7)],
                            gap="0.35rem",
                            wrap="wrap",
                        ),
                    ),
                    rx.box(
                        rx.box(_label("Hora"), _time_picker(row)),
                        rx.box(
                            _label("Durante"),
                            quantity_stepper(
                                row.repeat_count,
                                min_value=1,
                                max_value=SERIES_CAP,
                                label="Cuántas semanas se repite «" + row.title + "»",
                                decrement_label="Una semana menos",
                                increment_label="Una semana más",
                                unit=rx.cond(row.repeat_count == 1, "semana", "semanas"),
                                on_decrement=PlannerState.step_item_repeat_count(row.post_id, -1),
                                on_increment=PlannerState.step_item_repeat_count(row.post_id, 1),
                            ),
                        ),
                        class_name="q-repeat-row",
                    ),
                    rx.box(
                        # Always drawn: a live region that appears with its text is not read.
                        rx.box(
                            rx.cond(
                                row.series.error != "",
                                rx.text(row.series.error, size="1", color=T.tone_color("warn", 11)),
                            ),
                            role="status",
                        ),
                        rx.cond(
                            row.series.error == "",
                            rx.vstack(
                                rx.text(
                                    row.series.summary,
                                    size="1",
                                    weight="bold",
                                    color=T.TEXT_MUTED,
                                ),
                                rx.flex(
                                    rx.foreach(
                                        row.series.dates,
                                        lambda d: rx.box(d, class_name="q-date-chip"),
                                    ),
                                    wrap="wrap",
                                    gap="0.25rem",
                                ),
                                spacing="1",
                                width="100%",
                            ),
                        ),
                        width="100%",
                    ),
                    class_name="q-repeat-box",
                ),
            ),
            spacing="2",
            width="100%",
        ),
    )


def _dest_warning_id(row) -> rx.Var:
    return "dest-warn-" + row.post_id


def _destination_button(row, d) -> rx.Component:
    on = row.destination == d.key
    return rx.el.button(
        destination_icon(d.key, 18),
        rx.text(d.label, as_="span", class_name="q-dest-word"),
        rx.cond(on, rx.icon("check", size=12, stroke_width=3, class_name="q-dest-tick")),
        type="button",
        role="radio",
        aria_checked=on,
        disabled=~d.available,
        # m-25026481: the chosen button is described by its warning (a video story too
        # long / of unknown length), which is only drawn while it is chosen
        aria_describedby=rx.cond(on & (row.destination_warning != ""), _dest_warning_id(row), ""),
        title=rx.cond(d.available, d.label, d.label + ": " + d.reason),
        class_name=rx.cond(
            on, "q-dest-btn q-dest-btn--on q-dest-" + d.key, "q-dest-btn q-dest-" + d.key
        ),
        on_click=PlannerState.set_item_destination(row.post_id, d.key),
    )


def _destination_selector(row) -> rx.Component:
    """«¿Dónde quieres publicarlo?» (QUA-118 v2): one button per destination Instagram
    could take for this content; an impossible one is shown off, with its reason written
    under it — not only on hover. A move keeps its destination (read-only)."""
    return rx.cond(
        PlannerState.form_is_reschedule,
        rx.box(
            _label("Destino"),
            rx.hstack(
                destination_badge(row.destination, row.destination_label, prefix="Sale como "),
                rx.text("Reprogramar mantiene el destino.", size="1", color=T.TEXT_MUTED),
                align="center",
                spacing="2",
                wrap="wrap",
            ),
            width="100%",
        ),
        rx.box(
            rx.text(
                "¿Dónde quieres publicarlo?",
                as_="div",
                class_name="q-field-label",
                id="dest-" + row.post_id,
            ),
            rx.box(
                rx.foreach(row.destinations, lambda d: _destination_button(row, d)),
                class_name="q-dest-seg",
                role="radiogroup",
                aria_labelledby="dest-" + row.post_id,
            ),
            rx.vstack(
                rx.foreach(
                    row.destinations,
                    lambda d: rx.cond(
                        ~d.available & (d.reason != ""),
                        rx.hstack(
                            rx.icon("info", size=12, flex_shrink="0", margin_top="2px"),
                            rx.text(
                                rx.text(d.label + ": ", as_="span", weight="bold"),
                                d.reason,
                                size="1",
                            ),
                            align="start",
                            spacing="1",
                            color=T.TEXT_MUTED,
                        ),
                    ),
                ),
                spacing="1",
                margin_top="0.45rem",
            ),
            rx.cond(
                row.destination_warning != "",
                rx.hstack(
                    rx.icon("triangle-alert", size=13, flex_shrink="0"),
                    rx.text(row.destination_warning, size="1"),
                    id=_dest_warning_id(row),
                    class_name="q-plan-status q-plan-status--todo",
                    margin_top="0.45rem",
                    align="start",
                ),
            ),
            rx.cond(
                row.destination == "story",
                rx.text(STORY_CAPTION_NOTE, size="1", color=T.TEXT_MUTED, margin_top="0.3rem"),
            ),
            width="100%",
        ),
    )


def _plan_campaign(row) -> rx.Component:
    """QUA-143: the POST's campaign, from the piece. The campaign belongs to the POST:
    the selector shows the POST's own, a change is applied to the POST on «Confirmar»
    (only once its publications were created), and the warning says it reaches every
    publication the POST already has."""
    picker = rx.select.root(
        rx.select.trigger(
            placeholder="Sin campaña",
            aria_label="Campaña de la publicación",
            max_width="100%",  # a long campaign name ends in «…»
            min_height=T.TAP,
        ),
        rx.select.content(
            rx.select.item("Sin campaña", value="none"),
            rx.cond(PlannerState.campaigns.length() > 0, rx.select.separator()),
            rx.foreach(
                PlannerState.campaigns,
                lambda c: rx.select.item(c.name, value=c.id),
            ),
            rx.select.separator(),
            rx.select.item("+ Nueva campaña", value="new"),
            class_name="q-campaign-options",
        ),
        value=row.campaign_value,
        on_change=lambda v: PlannerState.set_item_campaign(row.post_id, v),
        size="2",
    )
    new_campaign = rx.hstack(
        rx.input(
            value=row.new_campaign_name,
            on_change=lambda v: PlannerState.set_item_new_campaign_name(row.post_id, v),
            placeholder="Nombre de la nueva campaña",
            max_length=60,
            size="2",
            flex="1",
            min_width="10rem",
            aria_label="Nombre de la nueva campaña",
        ),
        color_swatches(
            row.new_campaign_color,
            lambda key: PlannerState.set_item_new_campaign_color(row.post_id, key),
            COLOR_LABELS,
            label="Color de la nueva campaña",
        ),
        align="center",
        spacing="3",
        wrap="wrap",
        width="100%",
    )
    new_campaign = rx.vstack(
        new_campaign,
        rx.text("Se creará al confirmar la programación.", size="1", color=T.TEXT_MUTED),
        spacing="1",
        width="100%",
    )
    return rx.box(
        _label("Campaña"),
        rx.vstack(
            picker,
            rx.cond(row.creating_campaign, new_campaign),
            rx.cond(
                row.campaign_warning != "",
                rx.hstack(
                    rx.icon("info", size=14, flex_shrink="0"),
                    rx.text(row.campaign_warning, size="1"),
                    class_name="q-plan-status q-plan-status--todo",
                    align="start",
                    spacing="1",
                ),
            ),
            spacing="2",
            width="100%",
            align_items="start",
        ),
        width="100%",
    )


def _confirm_campaign(row) -> rx.Component:
    """QUA-143, «Confirmar»: the campaign the piece's POST will have once programmed — and,
    when that is a change, what happens (created, changed or cleared) and what it reaches."""
    note = rx.cond(
        row.creating_campaign,
        "Campaña nueva: se creará al programar.",
        rx.cond(
            row.chosen_campaign_name == "",
            "La publicación quedará sin campaña al programar.",
            "La campaña de la publicación cambiará al programar.",
        ),
    )
    return rx.fragment(
        campaign_badge(row.chosen_campaign_name, row.chosen_campaign_color),
        rx.cond(
            row.campaign_changed,
            rx.text(
                note,
                rx.cond(row.campaign_warning != "", " " + row.campaign_warning, ""),
                size="1",
                color=T.TEXT_MUTED,
            ),
        ),
    )


def _when_choice(row, now: bool, label: str, icon: str) -> rx.Component:
    """One of «Elegir día y hora» / «Ahora» (m-24842985): a radio pair, thumb-sized."""
    on = row.now if now else ~row.now
    return rx.el.button(
        rx.icon(icon, size=14),
        rx.text(label, as_="span"),
        type="button",
        role="radio",
        aria_checked=on,
        tab_index=rx.cond(on, 0, -1),
        class_name=rx.cond(on, "q-choice q-choice--on", "q-choice"),
        on_click=PlannerState.set_item_now(row.post_id, now),
    )


def _when_fields(row) -> rx.Component:
    """«¿Cuándo sale?» — only the day and the hour, or «Ahora» (N6)."""
    return rx.vstack(
        choice_group(
            _when_choice(row, False, "Elegir día y hora", "calendar-days"),
            _when_choice(row, True, NOW_LABEL, "zap"),
            class_name="q-when-choice",
            aria_label="¿Cuándo sale?",
        ),
        rx.cond(
            row.now,
            rx.hstack(
                rx.icon("info", size=14, flex_shrink="0", margin_top="2px"),
                rx.text(
                    "Sale unos minutos después de que toques «"
                    + PlannerState.form_submit_label
                    + "».",
                    size="2",
                ),
                align="start",
                spacing="2",
                color=T.TEXT_MUTED,
            ),
            rx.box(
                rx.box(
                    rx.cond(row.repeat, _label("Desde"), _label("Día")),
                    rx.input(
                        type="date",
                        value=row.date,
                        on_change=lambda v: PlannerState.set_item_date(row.post_id, v),
                        min=PlannerState.form_today_iso,
                        width="100%",
                        aria_label="Día",
                    ),
                ),
                rx.box(_label("Hora"), _time_picker(row)),
                class_name="q-plan-grid",
            ),
        ),
        # m-25398265: the date it already has stays, and this one is added
        rx.cond(
            row.other_date_note != "",
            rx.hstack(
                rx.icon("info", size=14, flex_shrink="0", margin_top="2px"),
                rx.text(row.other_date_note, size="2"),
                align="start",
                spacing="2",
                color=T.TEXT_MUTED,
            ),
        ),
        spacing="2",
        width="100%",
    )


def _where_line(row) -> rx.Component:
    """Where it goes out, already chosen («Sale en Instagram @cuenta»), so the owner
    does not have to open «Más opciones» to know it."""
    return rx.cond(
        row.accounts_line != "",
        rx.hstack(
            rx.icon("send", size=14, flex_shrink="0", margin_top="2px"),
            rx.text(row.accounts_line, size="2"),
            align="start",
            spacing="2",
            color=T.TEXT_MUTED,
        ),
        rx.cond(
            PlannerState.connections.length() == 0,
            rx.vstack(
                rx.text(
                    "No hay cuentas activas: conéctalas en Tus redes.",
                    size="2",
                    color=T.tone_color("warn", 11),
                ),
                rx.link(
                    rx.hstack(
                        rx.text("Ir a Tus redes", size="2"),
                        rx.icon("arrow-right", size=14),
                        align="center",
                        spacing="1",
                    ),
                    href="/connections",
                    class_name="q-plan-link",
                ),
                spacing="1",
            ),
        ),
    )


def _more_options(row) -> rx.Component:
    """Everything that is not the day and the hour (N6): format, where, accounts,
    campaign, tags and weekly repetition — closed by default, open on its own when what
    is missing is in here (`row.needs_more`)."""
    return fold(
        MORE_OPTIONS,
        rx.vstack(
            rx.cond(
                row.has_outputs,
                rx.box(
                    _label("Formato"),
                    rx.segmented_control.root(
                        rx.foreach(
                            row.outputs,
                            lambda o: rx.segmented_control.item(o.label, value=o.port),
                        ),
                        value=row.output_port,
                        on_change=lambda v: PlannerState.set_item_output(row.post_id, v),
                        size="1",
                    ),
                    width="100%",
                ),
            ),
            _destination_selector(row),
            # With no account at all, the warning and «Ir a Tus redes» sit above the
            # fold (`_where_line`), so this box says nothing then.
            rx.cond(
                PlannerState.connections.length() > 0,
                rx.box(
                    _label("Canales"),
                    rx.flex(
                        rx.foreach(PlannerState.connections, lambda c: _account_chip(row, c)),
                        wrap="wrap",
                        gap="0.4rem",
                    ),
                    width="100%",
                ),
            ),
            rx.cond(~PlannerState.form_is_reschedule, _plan_campaign(row)),
            rx.box(
                _label("Etiquetas"),
                rx.flex(
                    rx.foreach(PlannerState.tags, lambda t: _tag_chip(row, t)),
                    rx.foreach(PlannerState.tag_suggestions, lambda s: _suggested_chip(row, s)),
                    wrap="wrap",
                    gap="0.35rem",
                ),
                width="100%",
            ),
            _new_tag_box(),
            rx.cond(~row.now, _repeat(row)),
            rx.cond(
                PlannerState.form_count > 1,
                rx.button(
                    rx.icon("copy", size=12),
                    "Usar canales, etiquetas y campaña en todas",
                    size="2",
                    variant="ghost",
                    on_click=PlannerState.apply_to_all(row.post_id),
                ),
            ),
            spacing="4",
            width="100%",
        ),
        value="more",
        open=PlannerState.more_open.contains(row.post_id),
        on_open_change=lambda opened: PlannerState.set_item_more(
            row.post_id, rx.cond(opened, "more", "")
        ),
        class_name="q-plan-more",
    )


def _story_ad_offer(row) -> rx.Component:
    """m-25026350: a historia cannot carry a link unless it is paid. The option first
    says so in one line and asks; only «Promocionar como anuncio» leaves for the wizard, and then
    the historia is NOT scheduled (the ad replaces it)."""
    asking = PlannerState.story_ad_post == row.post_id
    # Drawn only once the piece is checked to be a story ad source (`check_story_ad`,
    # run when «Cuándo sale» mounts and when Historia is chosen).
    return rx.cond(
        PlannerState.story_ad_ready.contains(row.post_id),
        _story_ad_choice(row, asking),
    )


def _story_ad_choice(row, asking) -> rx.Component:
    return rx.box(
        rx.cond(
            asking,
            rx.vstack(
                rx.hstack(
                    rx.icon("megaphone", size=16, flex_shrink="0", margin_top="2px"),
                    rx.text(STORY_AD_NOTICE, size="2", weight="medium"),
                    align="start",
                    spacing="2",
                ),
                rx.text(STORY_AD_ONLY, size="2", color=T.TEXT_MUTED),
                rx.hstack(
                    rx.button(
                        STORY_AD_CONTINUE,
                        on_click=PlannerState.continue_story_ad,
                        disabled=PlannerState.story_ad_busy | PlannerState.saving,
                        loading=PlannerState.story_ad_busy,
                        size="2",
                        min_height="44px",
                    ),
                    rx.button(
                        STORY_AD_DECLINE,
                        on_click=PlannerState.dismiss_story_ad,
                        variant="outline",
                        size="2",
                        min_height="44px",
                    ),
                    spacing="2",
                    wrap="wrap",
                ),
                spacing="2",
                width="100%",
                role="group",
                aria_label=STORY_AD_OPTION,
            ),
            rx.vstack(
                rx.button(
                    rx.icon("link", size=16),
                    STORY_AD_OPTION,
                    on_click=PlannerState.ask_story_ad(row.post_id),
                    variant="soft",
                    size="2",
                    min_height="44px",
                ),
                rx.text(STORY_AD_HINT, size="1", color=T.TEXT_MUTED),
                spacing="1",
                align_items="start",
            ),
        ),
        class_name="q-soft-box",
        width="100%",
    )


def _plan_card(row) -> rx.Component:
    return rx.box(
        rx.box(
            rx.box(
                media_fill(grid_src(row.grid_url, row.thumbnail_url), row.video_url, row.kind),
                class_name="q-plan-thumb",
                style={"aspect_ratio": row.aspect},
            ),
            rx.vstack(
                rx.hstack(
                    kind_chip(row.kind, row.kind_label),
                    rx.icon("arrow-right", size=12, color=T.TEXT_FAINT),
                    destination_badge(row.destination, row.destination_label),
                    temperature_badge(row.temperature, row.temperature_label, row.temperature_hint),
                    # QUA-143: the campaign the POST has today (nothing when independent).
                    campaign_badge(row.current_campaign_name, row.current_campaign_color),
                    spacing="1",
                    align="center",
                    wrap="wrap",
                    class_name="q-plan-badges",
                ),
                rx.text(row.title, size="2", weight="bold", style=T.CLAMP_2),
                spacing="1",
                min_width="0",
                flex="1",
                class_name="q-plan-meta",
            ),
            rx.cond(
                row.error == "",
                rx.box(
                    rx.icon("clock", size=12),
                    rx.text(row.when_label, as_="span"),
                    class_name="q-when-pill",
                ),
            ),
            width="100%",
            class_name="q-plan-head",
        ),
        _when_fields(row),
        _where_line(row),
        rx.cond(
            (row.destination == "story") & PlannerState.story_ad_offered,
            _story_ad_offer(row),
        ),
        rx.hstack(
            rx.cond(
                row.error != "",
                rx.hstack(
                    rx.icon("circle-alert", size=14, flex_shrink="0"),
                    rx.text(row.error, size="1"),
                    class_name="q-plan-status q-plan-status--todo",
                ),
                rx.hstack(
                    rx.icon("circle-check", size=14, flex_shrink="0"),
                    rx.text(
                        rx.cond(
                            row.event_count == 1,
                            "Lista · 1 publicación",
                            "Lista · " + row.event_count.to_string() + " publicaciones",
                        ),
                        size="1",
                    ),
                    class_name="q-plan-status q-plan-status--ok",
                ),
            ),
            align="center",
            width="100%",
            wrap="wrap",
            gap="0.5rem",
        ),
        _more_options(row),
        key=row.post_id,  # the group inside has a mount hook
        class_name="q-plan-card q-kind-" + row.kind,
    )


def _new_tag_box() -> rx.Component:
    return rx.hstack(
        rx.icon("tag", size=14, color=T.TEXT_MUTED),
        rx.input(
            value=PlannerState.form_tag_query,
            on_change=PlannerState.set_form_tag_query,
            placeholder="Nueva etiqueta (p. ej. Campaña octubre)",
            size="1",
            flex="1",
            max_length=40,
        ),
        rx.button(
            rx.icon("plus", size=T.ICON_SM),
            "Crear",
            size="1",
            variant="soft",
            disabled=~PlannerState.form_can_create_tag,
            on_click=PlannerState.create_tag_in_form,
        ),
        align="center",
        width="100%",
        class_name="q-soft-box q-new-tag",
    )


def _step_schedule() -> rx.Component:
    """m-24842985 (N6): «Paso 2 de 3 · ¿Cuándo sale?» — one question per piece."""
    return rx.vstack(
        rx.flex(
            _section_title(
                "calendar-clock",
                "¿Cuándo sale?",
                rx.cond(
                    PlannerState.form_is_reschedule,
                    "Elige el nuevo día y la hora.",
                    "Elige el día y la hora, o «Ahora».",
                ),
            ),
            rx.box(
                rx.icon("globe", size=12),
                rx.text("Hora de " + PlannerState.form_tz_city, as_="span"),
                class_name="q-tz-chip",
                title="Hora de " + PlannerState.form_tz_city,
            ),
            justify="between",
            align="center",
            wrap="wrap",
            gap="0.5rem",
            width="100%",
        ),
        rx.foreach(PlannerState.plan_rows, _plan_card),
        spacing="4",
        width="100%",
        # m-25026350: is the lone historia a story ad source? (draws its option)
        on_mount=PlannerState.check_story_ad,
    )


# ---------------------------------------------------------------------------
# Step «Confirmar» — the day as it will go out


def _avatar() -> rx.Component:
    return rx.box(class_name="q-mock-avatar")


def _story_mock(row) -> rx.Component:
    return rx.box(
        media_fill(grid_src(row.grid_url, row.thumbnail_url), row.video_url, row.kind),
        rx.box(class_name="q-mock-top-shade"),
        rx.box(
            rx.box(class_name="q-story-bar q-story-bar--on"),
            rx.box(class_name="q-story-bar"),
            rx.box(class_name="q-story-bar"),
            class_name="q-story-bars",
        ),
        rx.hstack(
            _avatar(),
            rx.text(row.first_account, class_name="q-mock-handle", style=T.ONE_LINE),
            rx.text(row.time_label, class_name="q-mock-meta"),
            align="center",
            spacing="1",
            class_name="q-mock-story-head",
        ),
        rx.box(
            rx.box("Enviar mensaje", class_name="q-mock-reply"),
            rx.icon("heart", size=12),
            rx.icon("send", size=12),
            class_name="q-mock-story-foot",
        ),
        class_name="q-mock q-mock--tall",
    )


def _reel_mock(row) -> rx.Component:
    return rx.box(
        media_fill(grid_src(row.grid_url, row.thumbnail_url), row.video_url, row.kind),
        rx.box(class_name="q-mock-bottom-shade"),
        rx.text("Reels", class_name="q-mock-reels"),
        rx.vstack(
            rx.icon("heart", size=14),
            rx.icon("message-circle", size=14),
            rx.icon("send", size=14),
            rx.icon("ellipsis", size=14),
            spacing="2",
            class_name="q-mock-rail",
        ),
        rx.box(
            rx.hstack(
                _avatar(),
                rx.text(row.first_account, class_name="q-mock-handle", style=T.ONE_LINE),
                align="center",
                spacing="1",
            ),
            rx.text(row.title, class_name="q-mock-caption", style=T.ONE_LINE),
            class_name="q-mock-reel-foot",
        ),
        rx.center(rx.icon("play", size=16, fill="white"), class_name="q-mock-play"),
        class_name="q-mock q-mock--tall",
    )


def _feed_mock(row) -> rx.Component:
    return rx.box(
        rx.hstack(
            _avatar(),
            rx.text(row.first_account, class_name="q-mock-handle q-mock-handle--ink"),
            rx.spacer(),
            rx.icon("ellipsis", size=12),
            align="center",
            spacing="1",
            class_name="q-mock-feed-head",
        ),
        rx.box(
            media_fill(grid_src(row.grid_url, row.thumbnail_url), row.video_url, row.kind),
            rx.cond(
                row.mock == "carousel",
                rx.box("1/3", class_name="q-mock-counter"),
            ),
            class_name="q-mock-feed-media",
            style={"aspect_ratio": row.aspect},
        ),
        rx.hstack(
            rx.icon("heart", size=12),
            rx.icon("message-circle", size=12),
            rx.icon("send", size=12),
            rx.spacer(),
            rx.cond(
                row.mock == "carousel",
                rx.hstack(
                    rx.box(class_name="q-dot q-dot--on"),
                    rx.box(class_name="q-dot"),
                    rx.box(class_name="q-dot"),
                    spacing="1",
                ),
            ),
            rx.spacer(),
            rx.icon("bookmark", size=12),
            align="center",
            spacing="2",
            class_name="q-mock-feed-actions",
        ),
        rx.text(
            rx.text(row.first_account, as_="span", weight="bold"),
            " ",
            row.title,
            class_name="q-mock-feed-caption",
            style=T.CLAMP_2,
        ),
        class_name="q-mock q-mock--feed",
    )


def _mock(row) -> rx.Component:
    return rx.match(
        row.mock,
        ("story", _story_mock(row)),
        ("reel", _reel_mock(row)),
        _feed_mock(row),
    )


def _timeline_item(row) -> rx.Component:
    return rx.box(
        rx.vstack(
            # «Ahora» has no day or hour to show.
            rx.cond(
                row.now,
                rx.text(NOW_LABEL, class_name="q-tl-time"),
                rx.fragment(
                    rx.text(row.time_label, class_name="q-tl-time"),
                    rx.text(row.day_label, size="1", color=T.TEXT_MUTED),
                ),
            ),
            rx.box(class_name="q-tl-node"),
            spacing="1",
            align="end",
            class_name="q-tl-when",
        ),
        rx.box(
            _mock(row),
            rx.vstack(
                rx.hstack(
                    kind_chip(row.kind, row.kind_label),
                    rx.icon("arrow-right", size=12, color=T.TEXT_FAINT),
                    destination_badge(row.destination, row.destination_label),
                    temperature_badge(row.temperature, row.temperature_label, row.temperature_hint),
                    rx.spacer(),
                    rx.icon_button(
                        rx.icon("pencil", size=14),
                        size="3",
                        variant="soft",
                        color_scheme="gray",
                        min_width=T.TAP,
                        min_height=T.TAP,
                        aria_label="Editar " + row.title,
                        title="Editar horario, canales y etiquetas",
                        on_click=PlannerState.edit_plan_item(row.post_id),
                    ),
                    rx.cond(
                        ~PlannerState.form_is_reschedule,
                        rx.icon_button(
                            rx.icon("trash-2", size=14),
                            size="3",
                            variant="soft",
                            color_scheme="gray",
                            min_width=T.TAP,
                            min_height=T.TAP,
                            aria_label="Quitar " + row.title + " del plan",
                            title="Quitar del plan",
                            on_click=PlannerState.remove_plan_item(row.post_id),
                        ),
                    ),
                    align="center",
                    spacing="1",
                    width="100%",
                    wrap="wrap",  # m-25397511: the badges never widen a narrow card
                    class_name="q-tl-badges",
                ),
                rx.text(row.title, size="2", weight="bold", style=T.CLAMP_2),
                # m-25026481: which story is too long (the plan note counts several); on its
                # own line, so the badge row above never overflows
                rx.cond(
                    row.story_too_long,
                    rx.box(tone_badge(STORY_TOO_LONG_TAG, "warn", icon="clock-alert")),
                ),
                rx.cond(row.sale_line != "", rx.text(row.sale_line, size="2")),
                rx.flex(
                    rx.foreach(
                        row.accounts,
                        lambda c: rx.box(
                            platform_icon(c.platform, 12),
                            rx.text(c.label, as_="span"),
                            class_name="q-mini-chip",
                        ),
                    ),
                    wrap="wrap",
                    gap="0.3rem",
                ),
                _confirm_campaign(row),
                rx.cond(
                    row.tags.length() > 0,
                    rx.flex(rx.foreach(row.tags, tag_badge_plain), wrap="wrap", gap="0.25rem"),
                ),
                rx.cond(
                    row.repeat,
                    rx.hstack(
                        rx.icon("repeat", size=12),
                        rx.text(row.series.summary, size="1"),
                        align="center",
                        spacing="1",
                        color=T.TEXT_MUTED,
                    ),
                ),
                rx.cond(
                    row.destination_warning != "",
                    rx.hstack(
                        rx.icon("triangle-alert", size=12, flex_shrink="0"),
                        rx.text(row.destination_warning),
                        class_name="q-plan-status q-plan-status--todo",
                        align="start",
                    ),
                ),
                rx.cond(
                    row.destination == "story",
                    rx.text(STORY_CAPTION_NOTE, size="1", color=T.TEXT_MUTED),
                ),
                rx.cond(
                    row.note != "",
                    rx.hstack(
                        rx.icon("triangle-alert", size=12, flex_shrink="0"),
                        rx.text("Se programa, pero no sale hasta que esté listo: " + row.note),
                        class_name="q-plan-status q-plan-status--todo",
                        align="start",
                    ),
                ),
                spacing="2",
                min_width="0",
                flex="1",
            ),
            class_name="q-tl-card q-kind-" + row.kind,
        ),
        class_name="q-tl-item",
    )


def _goal(goal) -> rx.Component:
    on = PlannerState.form_goals.contains(goal.key)
    return rx.el.button(
        rx.center(rx.icon(goal.icon, size=16), class_name="q-goal-glyph"),
        rx.box(
            rx.text(goal.label, as_="div", class_name="q-goal-label"),
            rx.text(goal.hint, as_="div", class_name="q-goal-hint"),
            text_align="left",
            min_width="0",
        ),
        rx.box(
            rx.icon("check", size=12, stroke_width=3),
            class_name="q-goal-check",
            aria_hidden="true",
        ),
        type="button",
        role="checkbox",
        aria_checked=on,
        class_name=rx.cond(
            on, f"q-goal q-goal--on q-tint-{goal.color}", f"q-goal q-tint-{goal.color}"
        ),
        on_click=PlannerState.toggle_goal(goal.key),
    )


def _goals() -> rx.Component:
    return rx.vstack(
        _section_title("target", "Metas de esta planificación", "¿Qué buscas conseguir?"),
        rx.box(*[_goal(g) for g in PLAN_GOALS], class_name="q-goal-grid"),
        spacing="3",
        width="100%",
    )


def _step_confirm() -> rx.Component:
    return rx.vstack(
        rx.box(
            rx.center(rx.icon("calendar-check", size=20), class_name="q-hero-glyph"),
            rx.vstack(
                rx.text(
                    rx.cond(
                        PlannerState.form_is_reschedule,
                        "Así queda la publicación",
                        "Así sale tu plan",
                    ),
                    size="4",
                    weight="bold",
                ),
                rx.text(PlannerState.form_confirm_line, size="3", weight="medium"),
                rx.text(
                    "Hora de "
                    + PlannerState.form_tz_city
                    + " · Nada sale antes de que toques «"
                    + PlannerState.form_submit_label
                    + "».",
                    size="1",
                    opacity="0.8",
                ),
                spacing="1",
            ),
            class_name="q-hero",
        ),
        rx.box(rx.foreach(PlannerState.plan_rows_by_time, _timeline_item), class_name="q-tl"),
        rx.cond(
            ~PlannerState.form_is_reschedule,
            fold(MORE_OPTIONS_GOALS, _goals(), value="goals", class_name="q-plan-more"),
        ),
        rx.cond(
            PlannerState.form_story_too_long_note != "",
            callout(PlannerState.form_story_too_long_note, "warn"),
        ),
        rx.cond(
            PlannerState.form_story_unknown_note != "",
            callout(PlannerState.form_story_unknown_note, "warn"),
        ),
        rx.cond(PlannerState.form_error != "", callout(PlannerState.form_error, "error")),
        spacing="5",
        width="100%",
    )


# ---------------------------------------------------------------------------
# The drawer


def _assign_footer() -> rx.Component:
    """The drawer's foot (`step_foot`): «Atrás» and «Siguiente» with what is chosen or
    missing, the submit on the last step, and the upload view's own save. The way out is
    the drawer's ✕."""
    common: dict[str, Any] = {
        "step": PlannerState.form_flow_step,
        "in_drawer": True,
    }
    return rx.cond(
        PlannerState.own_upload_view & (PlannerState.form_step == STEP_POST),
        # no «Atrás»: the view's body has its own way back to the grid
        step_foot(
            rx.cond(PlannerState.own_upload_not_listed, SHOW_AGAIN, OWN_UPLOAD_SAVE),
            on_primary=PlannerState.save_own_upload,
            primary_loading=PlannerState.own_upload_saving,
            primary_disabled=PlannerState.own_upload_blocked,
            reason=PlannerState.own_upload_foot_note,
            **common,
        ),
        rx.cond(
            PlannerState.form_is_last_step,
            step_foot(
                PlannerState.form_submit_label,
                on_primary=PlannerState.submit_form,
                on_back=PlannerState.prev_step,
                primary_loading=PlannerState.saving,
                **common,
            ),
            step_foot(
                NEXT_LABEL,
                on_primary=PlannerState.next_step,
                on_back=PlannerState.prev_step,
                primary_disabled=~PlannerState.form_can_advance,
                reason=PlannerState.form_foot_note,
                **common,
            ),
        ),
    )


def leave_form_dialog() -> rx.Component:
    """«¿Salir sin programar?» (m-25465482): closing the form with changes asks first."""
    moving = PlannerState.form_is_reschedule
    return confirm_dialog(
        rx.cond(moving, "¿Salir sin guardar el cambio?", "¿Salir sin programar?"),
        rx.cond(
            moving,
            "La publicación se queda con la fecha y la cuenta que tenía.",
            "Se pierde lo que elegiste en este plan: las publicaciones, sus horas y sus "
            "cuentas. Las publicaciones siguen en «Por programar».",
        ),
        cancel="Seguir aquí",
        confirm=rx.cond(moving, "Salir sin guardar", "Salir sin programar"),
        tone="error",
        open=PlannerState.form_leave_open,
        on_open_change=PlannerState.set_form_leave_open,
        on_confirm=PlannerState.confirm_leave_form,
    )


def assign_drawer() -> rx.Component:
    """«Programar publicación» / «Reprogramar publicación» (QUA-118 v2): Contenido →
    Programación → Confirmar. A step must be valid to leave it; a completed step is one
    click away to fix; «Confirmar» is where the service's answer lands."""
    return drawer(
        flow_sync(
            PlannerState.form_flow_name,
            PlannerState.form_flow_step,
            ready=PlannerState.flow_ready,
            objeto=PlannerState.form_event_id,
        ),
        rx.box(
            rx.cond(
                PlannerState.form_is_reschedule,
                stepper(
                    list(ASSIGN_STEPS[1:]),
                    current=PlannerState.form_step - 1,
                    completed=PlannerState.form_steps_done[1:],
                    on_select=lambda index: PlannerState.go_to_step(index + 1),
                    icons=list(ASSIGN_STEP_ICONS[1:]),
                ),
                stepper(
                    list(ASSIGN_STEPS),
                    current=PlannerState.form_step,
                    completed=PlannerState.form_steps_done,
                    on_select=PlannerState.go_to_step,
                    icons=list(ASSIGN_STEP_ICONS),
                ),
            ),
            class_name="q-stepper-wrap q-assign-stepper",
            display=rx.breakpoints(initial="none", sm="block"),
        ),
        rx.box(
            rx.match(
                PlannerState.form_step,
                (STEP_POST, _step_content()),
                (STEP_WHEN, _step_schedule()),
                (STEP_PREVIEW, _step_confirm()),
                _step_content(),
            ),
            margin_top="1.25rem",
            width="100%",
            class_name="q-assign-step",
        ),
        open=PlannerState.form_open,
        on_open_change=PlannerState.set_form_open,
        on_open_auto_focus=focus_drawer_title(),
        on_close_auto_focus=focus_drawer_opener(),
        title=PlannerState.form_title,
        step=rx.vstack(
            step_progress(PlannerState.form_flow_step, PlannerState.form_step_total),
            rx.text(PlannerState.form_step_name, size="2", weight="medium"),
            spacing="1",
            width="100%",
        ),
        description=rx.cond(
            PlannerState.form_is_reschedule,
            "Mueve la publicación a otra fecha, hora o cuenta.",
            "Arma tu día: elige las publicaciones, dales hora y cuenta, y confirma. "
            "Nada se publica hasta su hora.",
        ),
        footer=_assign_footer(),
        width="46rem",
        icon="calendar-plus",
    )


# ---------------------------------------------------------------------------
# The event's panel (was a dialog) — the planned publication AND its POST


def _detail_tag(tag) -> rx.Component:
    """A tag on the open event: its ✕ takes it off (saved right away)."""
    return removable_pill(
        tag.name,
        PlannerState.remove_detail_tag(tag.id),
        leading=rx.box(class_name="q-tag-dot q-tint-" + tag.color),
        remove_label="Quitar etiqueta " + tag.name,
        remove_target=T.TAP,
    )


def _detail_add_tag() -> rx.Component:
    return rx.dropdown_menu.root(
        rx.dropdown_menu.trigger(
            rx.button(
                rx.icon("plus", size=12),
                "Etiqueta",
                size="1",
                variant="ghost",
                class_name="q-tap-phone q-tag-add",
            ),
        ),
        rx.dropdown_menu.content(
            rx.cond(
                PlannerState.detail_available_tags.length() > 0,
                rx.foreach(
                    PlannerState.detail_available_tags,
                    lambda t: rx.dropdown_menu.item(
                        rx.hstack(tag_dot(t), rx.text(t.name), align="center", spacing="2"),
                        on_click=PlannerState.add_detail_tag(t.id),
                    ),
                ),
                rx.dropdown_menu.item(
                    "No hay más etiquetas. Créalas desde «Etiquetas» o al programar.",
                    disabled=True,
                ),
            ),
            size="1",
            class_name="q-tag-menu",
        ),
    )


def _fact_tile(icon: str, label: str, *value: rx.Component) -> rx.Component:
    """One fact of the event as a tile of the panel's grid: glyph, small caps label,
    value. Every tile has the same edges, so the grid reads as one aligned block."""
    return rx.box(
        rx.hstack(
            rx.center(rx.icon(icon, size=13), class_name="q-fact-glyph"),
            rx.text(label, class_name="q-fact-label"),
            align="center",
            spacing="2",
        ),
        rx.box(*value, class_name="q-fact-value"),
        class_name="q-fact-tile",
    )


def _panel_section(icon: str, title: str, *children: rx.Component, action=None) -> rx.Component:
    return rx.box(
        rx.hstack(
            rx.icon(icon, size=14, color=T.TEXT_MUTED),
            rx.text(title, class_name="q-fact-label"),
            rx.spacer(),
            *([action] if action is not None else []),
            align="center",
            spacing="2",
            width="100%",
        ),
        *children,
        class_name="q-panel-section",
    )


def _detail_goal(goal) -> rx.Component:
    """One goal on the event's panel, in its own colour and glyph (as in «Programar
    publicación»); a click turns it on or off, saved right away."""
    on = PlannerState.detail.goal_keys.contains(goal.key)
    return rx.el.button(
        rx.icon(goal.icon, size=13),
        rx.text(goal.label, as_="span"),
        rx.cond(on, rx.icon("check", size=12, stroke_width=3)),
        type="button",
        role="checkbox",
        aria_checked=on,
        title=goal.hint,
        class_name=rx.cond(
            on,
            f"q-goal-chip q-goal-chip--on q-tint-{goal.color}",
            f"q-goal-chip q-tint-{goal.color}",
        ),
        on_click=PlannerState.toggle_detail_goal(goal.key),
    )


def _detail_body() -> rx.Component:
    """The event panel's body (QUA-118 v2): a stage with the piece as it will look, the
    title and its states, an aligned grid of facts (when, channel, destination, content),
    then the POST's text, the tags and what may keep it from going out."""
    d = PlannerState.detail
    p = PlannerState.detail_post
    media = rx.cond(
        d.video_url != "",
        rx.video(
            src=BACKEND_BASE + d.video_url,
            controls=True,
            muted=True,
            preload="metadata",
            width="100%",
            height="100%",
            style={"object_fit": "cover", "background": "black"},
        ),
        media_fill(d.thumbnail_url, "", d.kind),
    )
    stage = rx.box(
        rx.box(
            rx.cond(
                d.thumbnail_url != "",
                rx.image(src=viewable_src(d.thumbnail_url), alt="", class_name="q-stage-blur"),
            ),
            class_name="q-stage-bg",
        ),
        rx.hstack(
            kind_chip(d.kind, d.kind_label, glass=True),
            rx.spacer(),
            temperature_badge(p.temperature, p.temperature_label, p.temperature_hint),
            class_name="q-stage-top",
            align="center",
        ),
        rx.box(media, class_name="q-detail-media q-detail-media--" + d.destination),
        rx.box(
            rx.cond(
                d.went_out,
                destination_badge(
                    d.destination, d.destination_label.lower(), prefix=DEST_PREFIX_OUT
                ),
                destination_badge(d.destination, d.destination_label, prefix=DEST_PREFIX_PLANNED),
            ),
            class_name="q-stage-bottom",
        ),
        class_name="q-stage q-dest-" + d.destination,
    )
    facts = rx.box(
        _fact_tile(
            "calendar-clock",
            "Cuándo",
            rx.text(d.when_label, size="2", weight="bold"),
        ),
        _fact_tile(
            "radio-tower",
            "Canal",
            rx.hstack(
                channel_mark(d.platform),
                rx.text(d.account_label, size="2", weight="bold", style=T.ONE_LINE),
                align="center",
                spacing="2",
                min_width="0",
            ),
        ),
        _fact_tile(
            "send",
            "Destino",
            destination_badge(d.destination, d.destination_label),
        ),
        _fact_tile(
            "shapes",
            "Contenido",
            rx.hstack(
                kind_chip(d.kind, d.kind_label),
                rx.cond(
                    d.content_type_label != "",
                    rx.text(d.content_type_label, size="2", color=T.TEXT_MUTED),
                ),
                align="center",
                spacing="2",
                wrap="wrap",
            ),
        ),
        rx.cond(
            d.output_label != "",
            _fact_tile("layers", "Formato", rx.text(d.output_label, size="2", weight="bold")),
        ),
        # QUA-143: the POST's campaign — shown only when the POST belongs to one.
        rx.cond(
            d.campaign_name != "",
            _fact_tile("flag", "Campaña", campaign_badge(d.campaign_name, d.campaign_color)),
        ),
        # `revision` is the event's reschedule counter (it keys the publish attempt, so a
        # moved event can never collide with the old one) — internal. Shown only once it
        # means something: how many times the publication was moved.
        rx.cond(
            d.revision > 1,
            _fact_tile(
                "history",
                "Reprogramado",
                rx.text(
                    rx.cond(d.revision == 2, "1 vez", (d.revision - 1).to_string() + " veces"),
                    size="2",
                    weight="bold",
                ),
            ),
        ),
        class_name="q-fact-grid",
    )
    notes = rx.fragment(
        rx.cond(
            # m-25419928: the video is on its way or lost: neither note below is true
            d.video_note != "",
            callout(d.video_note, "warn"),
            rx.cond(
                # QUA-115: an expired event will NOT publish when it is ready — only a
                # reschedule brings it back, so the expiry note replaces the readiness one.
                d.expired,
                callout(EXPIRED_NOTE, "warn"),
                rx.cond(
                    d.publish_note != "",
                    callout(
                        "No se publicará hasta completarlo: "
                        + d.publish_note
                        + " La publicación sigue programada y sale en el siguiente minuto en que "
                        "esté lista.",
                        "warn",
                    ),
                ),
            ),
        ),
        rx.cond(
            d.destination == "story",
            callout(STORY_CAPTION_NOTE, "info"),
        ),
        # m-25192166: before «Aprobar», as on the publication's own page
        rx.cond(
            d.can_reject_post,
            rx.foreach(d.style_notes, lambda text: callout(text, "warn")),
        ),
        # m-24842984: in review, what approving means — nothing goes out without the
        # owner, and if they approve it goes out on the day and hour they chose (N13).
        # The hour only when the worker can publish for this tenant and nothing else is
        # missing (UX review): otherwise just «Nada sale sin tu aprobación.».
        rx.cond(
            d.can_reject_post,
            rx.cond(
                PlannerState.auto_publish == AUTO_PUBLISH_ACTIVE,
                callout(d.review_line, "info"),
                callout(REVIEW_NOTHING_WITHOUT_YOU, "info"),
            ),
        ),
        # «Aprobar» refused for the text itself: the way out stays on the panel, with a
        # link to where it is edited (N3/N4 — the toast alone is a dead end).
        rx.cond(
            PlannerState.review_error != "",
            rx.vstack(
                callout(PlannerState.review_error, "warn", id=REVIEW_ERROR_ID, tab_index=-1),
                rx.cond(
                    d.detail_href != "",
                    rx.link(
                        REVIEW_EDIT_LINK,
                        href=d.detail_href + PlannerState.week_return_query,
                        size="2",
                    ),
                ),
                spacing="2",
                width="100%",
            ),
        ),
        # Nothing about scheduled publishing once it went out.
        rx.cond(
            ~d.went_out,
            rx.match(
                PlannerState.auto_publish,
                (
                    AUTO_PUBLISH_ACTIVE,
                    # N13 (m-24842959): nothing goes out without the owner's approval, so the
                    # line names that approval and only shows for an approved, still
                    # scheduled publication — never a generic «automatic publishing» promise.
                    rx.cond(
                        (d.approval_tone == "ok")
                        & (d.status_tone == "info")
                        & ~d.expired
                        & (d.approved_line != ""),
                        rx.hstack(
                            rx.box(class_name="q-live-dot"),
                            rx.text(
                                d.approved_line,
                                size="1",
                                color=T.TEXT_MUTED,
                            ),
                            align="center",
                            spacing="2",
                        ),
                    ),
                ),
                (
                    AUTO_PUBLISH_NO_CONNECTION,
                    rx.vstack(
                        callout(
                            "Conecta tu cuenta en Tus redes para que esta publicación pueda salir.",
                            "warn",
                        ),
                        rx.link(
                            rx.hstack(
                                rx.text("Ir a Tus redes", size="2"),
                                rx.icon("arrow-right", size=14),
                                align="center",
                                spacing="1",
                            ),
                            href="/connections",
                        ),
                        spacing="2",
                        width="100%",
                    ),
                ),
                callout(
                    "Ahora mismo no podemos publicar a la hora programada. Tus publicaciones "
                    "siguen guardadas; revisa esta pantalla más tarde.",
                    "warn",
                ),
            ),
        ),
    )
    return rx.vstack(
        stage,
        rx.vstack(
            rx.text(d.title, size="5", weight="bold", line_height="1.25"),
            rx.flex(
                signal_pill(d.approval_label, d.approval_tone),
                signal_pill(d.status_label, d.status_tone),
                wrap="wrap",
                gap="0.35rem",
            ),
            # m-24945889: the business's offer for its WhatsApp chats («Tu oferta»).
            # ASSUMES the planner's POST id IS the piece's draft id (`content_drafts.id`,
            # confirmed in review 2026-11-08): the mark control reads it as a draft id.
            # If a future reader gives the panel another id, pass the draft id here.
            rx.cond(d.post_id != "", offer_mark_control(d.post_id, d.approved)),
            spacing="2",
            width="100%",
        ),
        facts,
        _panel_section(
            "file-text",
            "Lo que se publica",
            rx.cond(
                d.caption_excerpt != "",
                rx.text(d.caption_excerpt, size="2", class_name="q-caption-quote"),
                rx.text("Sin texto.", size="2", color=T.TEXT_MUTED),
            ),
            action=rx.cond(
                # one way out: the refusal's own link stands for this one while it shows
                (d.detail_href != "") & (PlannerState.review_error == ""),
                # Stays in Qualify (N9: no ↗) and comes back with «‹ Tu semana».
                button_link(
                    SEE_PIECE,
                    size="2",
                    variant="ghost",
                    min_height="44px",
                    align_self="flex-start",
                    href=d.detail_href + PlannerState.week_return_query,
                ),
            ),
        ),
        _panel_section(
            "target",
            "Metas de esta publicación",
            rx.box(*[_detail_goal(goal) for goal in PLAN_GOALS], class_name="q-goal-chips"),
            rx.text(
                "Toca para activar o quitar. Se guardan para analizar después qué buscaba "
                "cada publicación.",
                size="1",
                color=T.TEXT_MUTED,
            ),
        ),
        _panel_section(
            "tag",
            "Etiquetas",
            rx.flex(
                rx.foreach(d.tags, _detail_tag),
                _detail_add_tag(),
                wrap="wrap",
                gap="0.35rem",
                align="center",
            ),
        ),
        notes,
        spacing="4",
        width="100%",
    )


def _confirm_bar(
    text: str, action_label: str, on_confirm: Any, *, safe_label: str = "Cancelar"
) -> rx.Component:
    """The panel asks before cancelling or removing: the question on top, then the safe
    answer and the red confirmation side by side — same size and shape as the actions.
    Asking to cancel, the safe answer is never «Cancelar»."""
    return rx.vstack(
        rx.hstack(
            rx.icon("triangle-alert", size=16, color=T.tone_color("error", 11), flex_shrink="0"),
            rx.text(text, size="2"),
            align="start",
            spacing="2",
            width="100%",
        ),
        rx.box(
            rx.button(
                safe_label,
                variant="soft",
                color_scheme="gray",
                size="3",
                on_click=PlannerState.dismiss_confirm,
            ),
            rx.button(
                rx.icon("circle-x", size=16),
                action_label,
                color_scheme="red",
                size="3",
                on_click=on_confirm,
            ),
            class_name="q-panel-actions",
        ),
        spacing="3",
        width="100%",
        class_name="q-confirm-bar",
    )


def _detail_footer() -> rx.Component:
    """The event's actions as two equal buttons across the panel's foot — what undoes
    the plan (outlined red) on the left, what moves it (solid) on the right. Every
    button the same size, each with its glyph."""
    d = PlannerState.detail
    # m-24842984: a publication still in review is decided right here — «No la quiero»
    # (outlined red) and «Aprobar» (solid), the gallery's own approval. Its own row, so
    # the decision never gets mixed with moving or cancelling the date.
    review = rx.cond(
        d.can_reject_post,
        # «Aprobar» first: on a phone the grid is one column, so the first thing under
        # the thumb is approving, never discarding (UX review).
        rx.box(
            rx.button(
                rx.icon("check", size=16),
                "Aprobar",
                size="3",
                loading=PlannerState.review_busy,
                on_click=PlannerState.approve_post_from_detail,
            ),
            rx.button(
                rx.icon("thumbs-down", size=16),
                "No la quiero",
                variant="outline",
                color_scheme="red",
                size="3",
                disabled=PlannerState.review_busy,
                on_click=PlannerState.reject_post_from_detail,
            ),
            class_name="q-panel-actions",
        ),
    )
    actions = rx.box(
        # m-25019224: one that went out can be planned again, with this piece chosen
        rx.cond(
            d.went_out & PlannerState.schedulable_ids.contains(d.post_id),
            rx.button(
                rx.icon("calendar-plus", size=16),
                RESCHEDULE_AGAIN,
                variant="soft",
                size="3",
                on_click=PlannerState.schedule_again(d.post_id),
            ),
        ),
        # m-25019217: the publication on Instagram, in a new tab — only with its address
        rx.cond(
            d.permalink != "",
            rx.button(
                rx.el.a(
                    rx.icon("external-link", size=16),
                    VIEW_ON_INSTAGRAM,
                    href=d.permalink,
                    target="_blank",
                    rel="noopener noreferrer",
                    aria_label=VIEW_ON_INSTAGRAM + " (se abre en otra pestaña)",
                ),
                as_child=True,
                variant="soft",
                size="3",
                width="100%",
            ),
        ),
        rx.cond(
            (d.status_label == "Publicado")
            & (d.platform == "instagram")
            & (d.destination != "story"),
            promotion_link(
                d.post_id,
                query=promotion_event_query(PlannerState.week_return_query, d.event_id),
            ),
        ),
        rx.cond(
            d.can_remove_rejected,
            rx.button(
                rx.icon("trash-2", size=16),
                "Quitar del calendario",
                variant="soft",
                color_scheme="gray",
                size="3",
                on_click=PlannerState.ask_remove_rejected,
            ),
        ),
        rx.cond(
            d.can_modify,
            rx.fragment(
                rx.button(
                    rx.icon("calendar-x", size=16),
                    "Cancelar publicación",
                    variant="soft",
                    color_scheme="gray",
                    size="3",
                    on_click=PlannerState.ask_cancel_from_detail,
                ),
                rx.button(
                    rx.icon("calendar-clock", size=16),
                    "Reprogramar",
                    size="3",
                    on_click=PlannerState.reschedule_from_detail,
                ),
            ),
        ),
        class_name="q-panel-actions",
    )
    return rx.match(
        PlannerState.detail_confirm,
        (
            CONFIRM_CANCEL,
            _confirm_bar(
                CANCEL_QUESTION,
                "Sí, cancelar",
                PlannerState.confirm_cancel,
                safe_label="Dejarla programada",
            ),
        ),
        (
            CONFIRM_REMOVE,
            _confirm_bar(
                "¿Quitar la publicación rechazada del calendario? Se cancelan sus fechas "
                "programadas pendientes; lo ya publicado se conserva.",
                "Sí, quitar",
                PlannerState.confirm_remove_rejected,
            ),
        ),
        rx.vstack(review, actions, spacing="3", width="100%"),
    )


def event_panel() -> rx.Component:
    """The planned publication, in a side panel like «Programar publicación» (never a
    modal): the POST itself — media, text, format, Cold/Hot — when and where it goes
    out, its tags, and what can be done with it. Confirmations happen in the footer."""
    return drawer(
        rx.vstack(
            rx.cond(
                PlannerState.detail_loading,
                # content loading (the POST, its media, dates): a skeleton, never a spinner
                rx.box(skeleton_card(5), padding="0.5rem 0", width="100%"),
                rx.cond(
                    PlannerState.detail_error != "",
                    callout(PlannerState.detail_error, "error"),
                    _detail_body(),
                ),
            ),
            width="100%",
            class_name="q-event-panel",
        ),
        open=PlannerState.detail_open,
        on_open_auto_focus=focus_drawer_title(),
        on_close_auto_focus=focus_drawer_opener(),
        on_open_change=PlannerState.set_detail_open,
        title=rx.el.span(
            # the class sits on a wrapper: its `display: block` would stack arrow and word
            rx.el.span(
                back_link(BACK_TO_WEEK, on_click=PlannerState.set_detail_open(False)),
                class_name="q-narrow-only",
            ),
            rx.el.span(
                rx.cond(
                    PlannerState.detail.panel_title != "",
                    PlannerState.detail.panel_title,
                    PANEL_TITLE_PLANNED,
                )
            ),
            display="flex",
            flex_direction="column",
            align_items="start",
            gap="0.5rem",
        ),
        icon="calendar-check",
        description=rx.cond(
            PlannerState.detail.panel_hint != "", PlannerState.detail.panel_hint, PANEL_HINT_PLANNED
        ),
        footer=_detail_footer(),
        width="36rem",
    )
