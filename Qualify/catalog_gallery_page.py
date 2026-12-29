"""«Fotos y videos de tu negocio» — the section of Galería (/catalog) below the products
(CM-2, m-24955919; contract `docs/epica-galeria-medios-negocio.md` §5 CM-2).

Built only from the design system (`Qualify/ui`, design-system §9.1): `section` for the
block, `ui.dropzone` (``variant="bare"``) behind the one solid button «Agregar fotos o
videos» — on a phone it opens the system's chooser (camera, photos, files) and takes
several at once —, `progress_panel` with the real percentage while the bytes go up,
`callout` for refusals and notices, `media_thumb` and the catalog tile material
(`.q-catalog-tile`) for each photo or video, `loading_spinner` while a video is being
prepared, and the same «¿Quitar…?» alert dialog the product media use.

m-24976806 (founder, 2026-11-08): the whole section takes files dropped anywhere on
it (`ui.dropzone` ``variant="section"``, the accent veil «Suelta aquí tus fotos y
videos» while they hover), through the same handler and refusals as the button — which
stays, for the phone, where nothing is dragged. A cut shows as a card above the tiles
(its stage, then «Listo…» with the parts, or the failure with «Intentar de nuevo»), and
a placeholder per part where the parts will land.

Phone first (360 px): two tiles per row, every action a word on a 44 px target,
nothing that depends on hovering. Media load through the backend's short-lived
`/r2media/<token>` paths (`post_card.viewable_src`), never the local upload store.
"""

from __future__ import annotations

import reflex as rx
from reflex_base.event import parse_args_spec, passthrough_event_spec

from .catalog_cut_page import cut_dialogs, cut_drawer
from .catalog_cut_state import CatalogCutState
from .catalog_cut_vm import CUT_BUTTON, CUT_DONE_DISMISS
from .catalog_gallery_state import DROP_ID, UPLOAD_ID, CatalogGalleryState
from .catalog_gallery_vm import (
    ADD_LABEL,
    CUT_RETRY,
    DESCRIPTION_HINT,
    DESCRIPTION_LABEL,
    DETAIL_CANCEL,
    DETAIL_SAVE,
    DETAIL_TITLE_PHOTO,
    DETAIL_TITLE_VIDEO,
    DRAG_HINT,
    DROP_HINT,
    GALLERY_DESCRIPTION,
    GALLERY_EMPTY,
    GALLERY_MEDIA_ACCEPT,
    GALLERY_TITLE,
    MAX_DESCRIPTION_CHARS,
    MAX_TITLE_CHARS,
    MAX_UPLOAD_BYTES,
    NO_TAGS,
    OPEN_DETAIL,
    REMOVE_DESCRIPTION,
    REMOVE_TAG,
    STYLE_GROUP_LABEL,
    STYLE_GROUP_NOTE,
    STYLE_TO_BRAND_LABEL,
    TAG_ADD,
    TAG_PLACEHOLDER,
    TAGS_HINT,
    TAGS_LABEL,
    TITLE_HINT,
    TITLE_LABEL,
    TRIMMED_DISMISS,
    TRIMMED_TEXT,
    VIDEOS_WAITING_NOTICE,
    CutCardVM,
    GalleryItemVM,
    StyleImageVM,
)
from .catalog_vm import BRAND_KIT_PATH, REMOVE_CONFIRM, REMOVE_MEDIA, REMOVE_STAY
from .media_in_use import discard_dialog, in_use_panel
from .post_card import grid_src, viewable_src
from .ui import (
    button_link,
    callout,
    card,
    drawer,
    dropzone,
    fold,
    form_field,
    loading_spinner,
    media_thumb,
    pill_editor,
    progress_panel,
    section,
    skeleton_rows,
    tone_badge,
)
from .ui import tokens as T

__all__ = [
    "gallery_dialogs",
    "gallery_section",
    "picked_files",
    "style_fold",
    "style_image_grid",
    "style_images_group",
]

G = CatalogGalleryState
_THUMB_H = "var(--q-catalog-thumb-h, 8rem)"
#: m-25264112: the detail sheet rises from the bottom up to this window width, else
#: slides in from the right — the app's phone width, asked at the tap as
#: `discover_reels.PHONE_MEDIA` does (not imported: that module pulls the generator in).
_PHONE_MEDIA = "window.matchMedia('(max-width: 640px)').matches"


def _dropped_files() -> rx.Var:
    """The files `on_drop` is called with: the placeholder Reflex itself substitutes for
    the upload's `files` argument (`Upload._update_arg_tuple_for_on_drop`), built the
    same way (`parse_args_spec` of the trigger's spec), so it names the same JS value."""
    placeholders, _ = parse_args_spec(passthrough_event_spec(list[rx.UploadFile]))
    return placeholders[0]


def picked_files() -> rx.Var:
    """The names and sizes of the files just chosen, in an `on_drop` chain. Sent with
    the business upload as a bound argument (Reflex parses it before the first file
    byte, so the handler can refuse without receiving the files), and before each
    product upload to `CatalogState.check_upload_size` (Caddy's 520 MB per request)."""
    files = _dropped_files()
    return rx.Var(
        f"(({files}) ?? []).map((f) => ({{name: f.name ?? f.path ?? '', size: f.size ?? 0}}))",
        _var_type=list[dict[str, str | int]],
    )


def _add_button() -> rx.Component:
    return dropzone(
        rx.button(
            rx.cond(G.uploading, loading_spinner("sm"), rx.icon("image-plus", size=T.ICON_SM)),
            ADD_LABEL,
            variant="soft",  # the page header already shows the filled one (§12.5)
            size="3",
            type="button",
            min_height=T.TAP,
            width=rx.breakpoints(initial="100%", sm="auto"),
            disabled=G.uploading | G.busy,
        ),
        upload_id=UPLOAD_ID,
        accept=GALLERY_MEDIA_ACCEPT,
        multiple=True,
        max_files=0,
        max_size=MAX_UPLOAD_BYTES,
        disabled=G.uploading | G.busy,
        on_drop=G.receive_upload(
            rx.upload_files_chunk(upload_id=UPLOAD_ID, on_upload_progress=G.upload_progress),
            picked_files(),
        ),
        on_drop_rejected=G.picker_rejected,
        # files dragged over the button are the section's (one drop, one upload)
        no_drag=True,
        variant="bare",
        width=rx.breakpoints(initial="100%", sm="auto"),
    )


def _drag_hint() -> rx.Component:
    """One line under the button, on a computer only (a phone drags nothing)."""
    return rx.text(
        DRAG_HINT,
        size="1",
        color=T.TEXT_MUTED,
        display=rx.breakpoints(initial="none", md="block"),
    )


def _droppable(body: rx.Component) -> rx.Component:
    """The whole section as a drop target (m-24976806): the same handler, refusals and
    limits as the button's picker, checked before any byte goes up."""
    return dropzone(
        body,
        upload_id=DROP_ID,
        accept=GALLERY_MEDIA_ACCEPT,
        multiple=True,
        max_files=0,
        max_size=MAX_UPLOAD_BYTES,
        on_drop=G.receive_drop(
            rx.upload_files_chunk(upload_id=DROP_ID, on_upload_progress=G.upload_progress),
            picked_files(),
        ),
        on_drop_rejected=G.picker_rejected,
        variant="section",
        drop_hint=DROP_HINT,
    )


def _status() -> rx.Component:
    """What is happening with the last upload, right under the button."""
    return rx.vstack(
        rx.cond(
            G.uploading,
            card(
                progress_panel(G.upload_label, value=G.upload_percent),
                padding="0 1rem",
                width="100%",
            ),
        ),
        rx.cond(G.upload_error != "", callout(G.upload_error, "error")),
        in_use_panel(G.in_use_shown, G.ask_discard_holder, label=G.discard_label_text),
        discard_dialog(
            G.discard_open,
            G.discard_text,
            G.set_discard_open,
            G.confirm_discard_holder,
            label=G.discard_label_text,
        ),
        rx.cond(
            # not twice: the red refusal may already say the same sentence
            G.videos_full & ~G.uploading & (G.upload_error != VIDEOS_WAITING_NOTICE),
            callout(VIDEOS_WAITING_NOTICE, "info"),
        ),
        rx.cond(
            G.show_trimmed,
            rx.vstack(
                callout(TRIMMED_TEXT, "info"),
                rx.button(
                    rx.icon("check", size=T.ICON_SM),
                    TRIMMED_DISMISS,
                    variant="soft",
                    color_scheme=T.tone_scale("neutral"),
                    size="2",
                    type="button",
                    min_height=T.TAP,
                    width=rx.breakpoints(initial="100%", sm="auto"),
                    on_click=G.dismiss_trimmed,
                    disabled=G.busy,
                ),
                spacing="2",
                width="100%",
                align_items="start",
            ),
        ),
        rx.cond(G.load_error != "", callout(G.load_error, "error")),
        # m-24976806: every cut on its way (and the ended ones this tab saw running)
        rx.foreach(G.cut_cards, _cut_card),
        spacing="2",
        width="100%",
    )


def _dismiss_cut(cut: rx.Var[CutCardVM], **props: object) -> rx.Component:
    return rx.button(
        rx.icon("check", size=T.ICON_SM),
        CUT_DONE_DISMISS,
        variant="soft",
        color_scheme=T.tone_scale("neutral"),
        size="2",
        type="button",
        min_height=T.TAP,
        width=rx.breakpoints(initial="100%", sm="auto"),
        on_click=G.dismiss_cut(cut.job_id),
        **props,
    )


def _cut_card(cut: rx.Var[CutCardVM]) -> rx.Component:
    """A cut above the tiles: the video's poster, the stage it is in (read from the
    job, so it survives leaving and coming back), then how it ended."""
    running = rx.vstack(
        rx.text(cut.title, size="3", weight="medium"),
        rx.hstack(
            loading_spinner("sm"),
            rx.text(cut.stage_text, size="2"),
            align="center",
            spacing="2",
        ),
        rx.text(cut.detail, size="1", color=T.TEXT_MUTED),
        spacing="1",
        width="100%",
        min_width="0",
    )
    # the parts are the first tiles right below: the card only says it is done (UX)
    done = rx.vstack(
        callout(cut.title, "ok"),
        _dismiss_cut(cut),
        spacing="2",
        width="100%",
        min_width="0",
        align_items="start",
    )
    failed = rx.vstack(
        callout(cut.title, "error"),
        rx.cond(
            (G.retry_error != "") & (G.retry_for == cut.job_id),
            rx.text(G.retry_error, size="2", role="alert"),
        ),
        rx.box(
            rx.button(
                rx.cond(
                    G.retrying & (G.retry_for == cut.job_id),
                    loading_spinner("sm"),
                    rx.icon("rotate-ccw", size=T.ICON_SM),
                ),
                CUT_RETRY,
                variant="soft",
                size="2",
                type="button",
                min_height=T.TAP,
                width="100%",
                on_click=G.retry_cut(cut.job_id),
                disabled=G.retrying,
            ),
            _dismiss_cut(cut, disabled=G.retrying),
            display="grid",
            grid_template_columns=rx.breakpoints(
                initial="minmax(0, 1fr)", sm="repeat(2, max-content)"
            ),
            gap="0.5rem",
            width="100%",
        ),
        spacing="2",
        width="100%",
        min_width="0",
        align_items="start",
    )
    return card(
        rx.hstack(
            media_thumb(
                viewable_src(grid_src(cut.grid_url, cut.thumb_url)),
                has=grid_src(cut.grid_url, cut.thumb_url) != "",
                size="4.5rem",
                icon="clapperboard",
            ),
            # how it goes is announced as it changes, the end too (UX review)
            rx.box(
                rx.match(cut.phase, ("done", done), ("failed", failed), running),
                aria_live="polite",
                width="100%",
                min_width="0",
            ),
            align="start",
            spacing="3",
            width="100%",
        ),
        padding="0.9rem 1rem",
        width="100%",
        key=cut.job_id,
    )


def _picture(item: rx.Var[GalleryItemVM]) -> rx.Component:
    """The photo, the video (its poster until it plays, its length in a corner), or the
    frame with a glyph while a video is not ready."""
    picture = grid_src(item.grid_url, item.thumb_url)
    video = rx.box(
        rx.el.video(
            src=viewable_src(item.video_url),
            poster=rx.cond(picture != "", viewable_src(picture), ""),
            controls=True,
            preload="none",
            plays_inline=True,
            aria_label=item.label,
            width="100%",
            height="100%",
        ),
        rx.cond(
            item.duration != "",
            rx.box(
                tone_badge(item.duration, "neutral", icon="film"),
                position="absolute",
                top="0.45rem",
                left="0.45rem",
                class_name="q-nums",
            ),
        ),
        class_name="q-catalog-video",
        position="relative",
        height=_THUMB_H,
    )
    pending = rx.box(
        media_thumb(
            "",
            has=rx.Var.create(False),
            size=None,
            width="100%",
            height=_THUMB_H,
            icon=rx.cond(item.state == "failed", "film", "clapperboard"),
        ),
        rx.cond(
            (item.state == "preparing") | (item.state == "part_pending"),
            rx.center(loading_spinner("md"), position="absolute", inset="0"),
        ),
        # a part on its way already knows its length
        rx.cond(
            item.duration != "",
            rx.box(
                tone_badge(item.duration, "neutral", icon="film"),
                position="absolute",
                top="0.45rem",
                left="0.45rem",
                class_name="q-nums",
            ),
        ),
        position="relative",
        width="100%",
        role="img",
        aria_label=item.label,
    )
    return rx.cond(
        (item.state == "preparing") | (item.state == "failed") | (item.state == "part_pending"),
        pending,
        rx.cond(
            item.media_type == "video",
            video,
            media_thumb(
                viewable_src(picture),
                has=picture != "",
                size=None,
                width="100%",
                height=_THUMB_H,
                alt=item.label,
            ),
        ),
    )


def _open_detail(item: rx.Var[GalleryItemVM]) -> rx.event.EventSpec:
    return rx.call_script(
        _PHONE_MEDIA, callback=lambda bottom: G.open_detail(item.media_id, bottom)
    )


def _name_button(item: rx.Var[GalleryItemVM]) -> rx.Component:
    """m-25264112: the file's name under the picture, with a pencil — the way into its
    detail sheet (a video's own tap plays it, so the name is what opens it)."""
    name = rx.cond(item.title != "", item.title, item.label)
    return rx.button(
        rx.text(
            name,
            as_="span",
            size="2",
            overflow="hidden",
            text_overflow="ellipsis",
            white_space="nowrap",
            flex="1",
            min_width="0",
            text_align="left",
        ),
        rx.icon("pencil", size=T.ICON_SM, aria_hidden="true", flex_shrink="0"),
        variant="ghost",
        color_scheme=T.tone_scale("neutral"),
        size="2",
        type="button",
        min_height=T.TAP,
        width="100%",
        margin="0",
        on_click=_open_detail(item),
        disabled=G.busy,
        aria_label=OPEN_DETAIL + name,
    )


def _tile(item: rx.Var[GalleryItemVM]) -> rx.Component:
    remove = rx.button(
        rx.icon("trash-2", size=T.ICON_SM),
        REMOVE_MEDIA,
        variant="soft",
        size="2",
        type="button",
        min_height=T.TAP,
        width="100%",
        on_click=rx.cond(
            item.state == "failed", G.dismiss(item.job_id), G.ask_remove(item.media_id)
        ),
        disabled=G.busy,
        aria_label="Quitar " + item.remove_label,
        **T.tone_scheme("error"),
    )
    ready = item.state == "ready"
    picture = rx.cond(
        ready & (item.media_type == "image"),
        # a tap on a photo opens its sheet too; the name button is the keyboard's way
        rx.box(_picture(item), on_click=_open_detail(item), cursor="pointer"),
        _picture(item),
    )
    return rx.box(
        picture,
        rx.vstack(
            rx.cond(ready, _name_button(item)),
            # the length is the badge on the picture; the footer only says what is
            # happening and offers «Quitar» (UX review: once, not three times)
            rx.cond(
                item.note != "",
                rx.text(
                    item.note,
                    size="1",
                    color=rx.cond(
                        item.note_tone == "error", T.tone_color("error", 11), T.TEXT_MUTED
                    ),
                    role=rx.cond(item.state == "failed", "alert", "status"),
                ),
            ),
            # CM-4: a ready video can be cut into parts — or, too short, the button
            # says so instead of vanishing (m-24976897)
            rx.cond(
                item.cut_shown,
                rx.vstack(
                    rx.button(
                        rx.icon("scissors", size=T.ICON_SM),
                        CUT_BUTTON,
                        variant="soft",
                        size="2",
                        type="button",
                        min_height=T.TAP,
                        width="100%",
                        on_click=CatalogCutState.open_cut(item.media_id),
                        disabled=G.busy | ~item.cuttable,
                        aria_label="Cortar " + item.remove_label,
                        aria_describedby=rx.cond(
                            item.cut_reason != "", "cut-why-" + item.key, None
                        ),
                    ),
                    rx.cond(
                        item.cut_reason != "",
                        rx.text(
                            item.cut_reason,
                            size="1",
                            color=T.TEXT_MUTED,
                            id="cut-why-" + item.key,
                        ),
                    ),
                    spacing="1",
                    width="100%",
                ),
            ),
            rx.cond(item.can_remove, remove),
            class_name="q-catalog-tile-foot",
            spacing="2",
            width="100%",
            align_items="stretch",
        ),
        class_name="q-catalog-tile",
        role="listitem",
        key=item.key,
        width="100%",
        min_width="0",
    )


def _more_button() -> rx.Component:
    """«Ver todas (14)» / «Ver menos»: only the first six tiles show until asked, so the
    products below stay within reach on a phone. Words, 44 px, full width there."""
    return rx.cond(
        G.more_text != "",
        rx.button(
            rx.cond(
                G.show_all,
                rx.icon("chevron-up", size=T.ICON_SM),
                rx.icon("chevron-down", size=T.ICON_SM),
            ),
            G.more_text,
            variant="soft",
            color_scheme=T.tone_scale("neutral"),
            size="2",
            type="button",
            min_height=T.TAP,
            width=rx.breakpoints(initial="100%", sm="auto"),
            aria_expanded=rx.cond(G.show_all, "true", "false"),
            on_click=G.toggle_show_all,
        ),
    )


def _grid() -> rx.Component:
    return rx.box(
        rx.foreach(G.shown_items, _tile),
        display="grid",
        # two per row on a 360 px phone, as many as fit on a laptop
        grid_template_columns="repeat(auto-fill, minmax(9rem, 1fr))",
        gap="0.6rem",
        width="100%",
        role="list",
        aria_label=GALLERY_TITLE,
    )


def gallery_section() -> rx.Component:
    """The section, or nothing when the business cannot have one yet (no session, no
    brand: `CatalogState` already says what to do)."""
    body = section(
        GALLERY_TITLE,
        _add_button(),
        _drag_hint(),
        _status(),
        rx.cond(
            G.has_items,
            rx.fragment(_grid(), _more_button()),
            rx.cond(
                ~G.uploading,
                rx.text(GALLERY_EMPTY, size="2", color=T.TEXT_MUTED),
            ),
        ),
        description=GALLERY_DESCRIPTION,
    )
    return rx.cond(
        G.loaded,
        rx.cond(G.available, _droppable(body)),
        rx.box(skeleton_rows(2), width="100%", aria_busy="true"),
    )


def _style_image(image: rx.Var[StyleImageVM]) -> rx.Component:
    return rx.el.li(
        media_thumb(
            viewable_src(image.src),
            has=image.src != "",
            size=None,
            width="100%",
            height="7.5rem",
            fit="contain",
            alt=image.label,
        ),
        min_width="0",
    )


def style_image_grid(images: rx.Var[list[StyleImageVM]]) -> rx.Component:
    """m-25389266: the images of a brand style, only to look at (also in Tu marca)."""
    return rx.el.ul(
        rx.foreach(images, _style_image),
        role="list",
        aria_label=STYLE_GROUP_LABEL,
        display="grid",
        # never one column: at 320 px two of 7.5rem miss by under 2 px
        grid_template_columns="repeat(auto-fill, minmax(min(7.5rem, calc(50% - 0.3rem)), 1fr))",
        gap="0.6rem",
        list_style="none",
        padding="0",
        margin="0",
        width="100%",
    )


def style_fold(title: rx.Var[str], content: rx.Component) -> rx.Component:
    """`fold` with its title to the left also when it wraps (on a phone)."""
    return rx.box(
        fold(title, content),
        style={"& .AccordionTrigger": {"text_align": "left"}},
        width="100%",
    )


def style_images_group() -> rx.Component:
    """Galería's closed group, outside the drop target. Nothing without such images."""
    return rx.cond(
        G.has_style_group,
        style_fold(
            G.style_title,
            rx.vstack(
                rx.text(STYLE_GROUP_NOTE, size="2", color=T.TEXT_MUTED),
                style_image_grid(G.style_items),
                button_link(
                    STYLE_TO_BRAND_LABEL,
                    href=BRAND_KIT_PATH,
                    variant="soft",
                    size="3",
                    min_height=T.TAP,
                    align_self=rx.breakpoints(initial="stretch", sm="start"),
                ),
                spacing="3",
                width="100%",
                align_items="stretch",
            ),
        ),
    )


def _remove_dialog() -> rx.Component:
    """«¿Quitar este video de tu Galería? Las publicaciones que ya hiciste no
    cambian.»: «Volver» first and on Esc, «Sí, quitar» as the destructive verb; stacked
    full width on a phone."""
    big = {"size": "3", "min_height": T.TAP, "width": "100%"}
    return rx.alert_dialog.root(
        rx.alert_dialog.content(
            rx.alert_dialog.title(G.remove_title_text),
            rx.alert_dialog.description(REMOVE_DESCRIPTION, size="2"),
            rx.box(
                rx.alert_dialog.cancel(
                    rx.button(
                        rx.icon("arrow-left", size=T.ICON_SM),
                        REMOVE_STAY,
                        variant="soft",
                        color_scheme=T.tone_scale("neutral"),
                        type="button",
                        **big,
                    ),
                ),
                rx.alert_dialog.action(
                    rx.button(
                        rx.icon("trash-2", size=T.ICON_SM),
                        REMOVE_CONFIRM,
                        type="button",
                        on_click=G.confirm_remove,
                        **T.tone_scheme("error"),
                        **big,
                    ),
                ),
                display="grid",
                grid_template_columns=rx.breakpoints(
                    initial="minmax(0, 1fr)", sm="repeat(2, minmax(0, 1fr))"
                ),
                gap="0.75rem",
                margin_top="1.25rem",
                width="100%",
            ),
            max_width="28rem",
        ),
        open=G.remove_open,
        on_open_change=G.set_remove_open,
    )


def _detail_preview() -> rx.Component:
    """The photo, or the video with its controls, at the top of the sheet."""
    return rx.cond(
        G.detail_is_video,
        rx.el.video(
            src=viewable_src(G.detail_video),
            poster=rx.cond(G.detail_thumb != "", viewable_src(G.detail_thumb), ""),
            controls=True,
            preload="none",
            plays_inline=True,
            aria_label=G.detail_label,
            width="100%",
            max_height="16rem",
            class_name="q-catalog-video",
        ),
        media_thumb(
            viewable_src(G.detail_thumb),
            has=G.detail_thumb != "",
            size=None,
            width="100%",
            height="14rem",
            alt=G.detail_label,
        ),
    )


def _detail_actions() -> rx.Component:
    """The sheet's actions row, under the facts. Empty for now: «Descargar» (m-25264115)
    goes here, as a `soft` button, full width on a phone."""
    return rx.fragment()


def _detail_more() -> rx.Component:
    """A section under the form. Empty for now: «Usada en» (m-25264116), the publications
    that use this file, goes here as its own `section`."""
    return rx.fragment()


def _detail_form() -> rx.Component:
    return rx.vstack(
        form_field(
            TITLE_LABEL,
            rx.input(
                value=G.draft_title,
                on_change=G.set_draft_title,
                max_length=MAX_TITLE_CHARS,
                size="3",
                min_height=T.TAP,
                width="100%",
                disabled=G.detail_saving,
            ),
            TITLE_HINT,
            counter=G.title_count,
        ),
        form_field(
            DESCRIPTION_LABEL,
            rx.text_area(
                value=G.draft_description,
                on_change=G.set_draft_description,
                max_length=MAX_DESCRIPTION_CHARS,
                rows="3",
                size="3",
                width="100%",
                disabled=G.detail_saving,
            ),
            DESCRIPTION_HINT,
            counter=G.description_count,
        ),
        form_field(
            TAGS_LABEL,
            pill_editor(
                G.draft_tags,
                draft=G.tag_input,
                on_draft_change=G.set_tag_input,
                on_add=G.add_tag,
                on_remove=G.remove_tag,
                placeholder=TAG_PLACEHOLDER,
                add_label=TAG_ADD,
                empty_hint=NO_TAGS,
                remove_label=REMOVE_TAG,
                size="3",
            ),
            TAGS_HINT,
            # a tag refused shows by its box, not by «Guardar» (UX review)
            error=G.tag_error,
            counter=G.tags_count,
        ),
        spacing="4",
        width="100%",
    )


def _detail_footer() -> rx.Component:
    """Why it was not saved (the service's sentence), then «Cancelar» / «Guardar»;
    stacked full width on a phone, «Guardar» on top under the thumb."""
    big = {"size": "3", "min_height": T.TAP, "width": "100%"}
    return rx.vstack(
        rx.cond(
            G.detail_error != "",
            rx.text(G.detail_error, size="2", color=T.tone_color("error", 11), role="alert"),
        ),
        rx.box(
            rx.button(
                rx.cond(G.detail_saving, loading_spinner("sm"), rx.icon("check", size=T.ICON_SM)),
                DETAIL_SAVE,
                type="button",
                on_click=G.save_detail,
                disabled=G.detail_saving,
                order=rx.breakpoints(initial="0", sm="1"),
                **big,
            ),
            rx.button(
                DETAIL_CANCEL,
                variant="soft",
                color_scheme=T.tone_scale("neutral"),
                type="button",
                on_click=G.set_detail_open(False),
                disabled=G.detail_saving,
                **big,
            ),
            display="grid",
            grid_template_columns=rx.breakpoints(
                initial="minmax(0, 1fr)", sm="repeat(2, minmax(0, 1fr))"
            ),
            gap="0.75rem",
            width="100%",
        ),
        spacing="2",
        width="100%",
    )


def _detail_sheet(*, bottom: bool) -> rx.Component:
    """m-25264112: a file's data — the picture, «Foto · 2,4 MB · subida el …», its name,
    description and tags, saved as one form. From the bottom on a phone, from the right
    on a wider window (the same content; the open one is the side the tap asked for)."""
    body = rx.vstack(
        _detail_preview(),
        rx.text(G.detail_facts, size="2", color=T.TEXT_MUTED, class_name="q-nums"),
        _detail_actions(),
        _detail_form(),
        _detail_more(),
        spacing="4",
        width="100%",
        padding_bottom="1rem",
    )
    return drawer(
        body,
        open=G.detail_open & (G.detail_bottom if bottom else ~G.detail_bottom),
        on_open_change=G.set_detail_open,
        title=rx.cond(G.detail_is_video, DETAIL_TITLE_VIDEO, DETAIL_TITLE_PHOTO),
        icon="image",
        footer=_detail_footer(),
        side="bottom" if bottom else "right",
    )


def gallery_dialogs() -> rx.Component:
    """The section's dialogs and the cutter (CM-4), mounted once at page level
    (outside any `rx.cond`)."""
    return rx.fragment(
        _remove_dialog(),
        cut_drawer(),
        cut_dialogs(),
        _detail_sheet(bottom=True),
        _detail_sheet(bottom=False),
    )
