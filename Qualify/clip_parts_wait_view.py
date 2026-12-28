"""m-25026640 (ED-08b, delivery 1): the list of a Clip's AI parts while it waits for them,
on its detail — each part's state and, on a failed one, the buttons the server offers.
Only the design system (`Qualify/ui/`); one `aria-live="polite"` region.
"""

from __future__ import annotations

from typing import Any

import reflex as rx
from reflex_base.event import parse_args_spec, passthrough_event_spec

from . import clip_parts_wait_vm as vm
from . import part_review_vm as review_vm
from . import photo_upload_vm
from .catalog_gallery_page import picked_files
from .clip_parts_wait_state import (
    CONFIRM_NO_ID,
    ERROR_ID_PREFIX,
    NAME_ID_PREFIX,
    PANEL_TITLE_ID,
    STATUS_ID,
    ClipPartsWaitState,
)
from .clip_wait_ui import avatar_waiting
from .creative_state import CreativeState
from .part_progress_state import BUSY_LABEL
from .part_progress_vm import REMOVE_CONFIRM_NO, REMOVE_CONFIRM_YES
from .r2_media import BACKEND_BASE
from .ui import tokens as T
from .ui.primitives import callout, card, dropzone, signal_pill, tone_badge
from .upload_images import PHOTO_MAX_BYTES

S = ClipPartsWaitState
_COST_ID = "q-clip-parts-cost-"
_WHY_ID = "q-clip-parts-submit-why"
_PHOTOS_LABEL_ID = "q-clip-parts-photos-label"
_DESCRIPTION_ID = "q-clip-parts-description"

#: Visually hidden, still read (the usual «sr-only» rules, as `part_progress_panel`).
_SR_ONLY = {
    "position": "absolute",
    "width": "1px",
    "height": "1px",
    "padding": "0",
    "margin": "-1px",
    "overflow": "hidden",
    "clip": "rect(0, 0, 0, 0)",
    "clip_path": "inset(50%)",
    "white_space": "nowrap",
    "border": "0",
}


def shown_here() -> rx.Var:
    """The list is for the piece on screen."""
    return S.shown & (S.draft_id == CreativeState.draft.draft_id)


def clip_parts_badge(status: rx.Component, making: rx.Component) -> rx.Component:
    """The state pill of a Clip's detail. While it lists its AI parts: «Espera tu decisión»
    with a part to decide about (what the status line says), else `making`. `status`: the
    piece's own pill, for everything else."""
    listed = CreativeState.draft.is_drafting & shown_here()
    return rx.cond(
        listed,
        rx.cond(
            S.deciding,
            tone_badge(vm.DECIDE_BADGE, "warn", icon="triangle-alert", size="2"),
            making,
        ),
        status,
    )


def _button(button: rx.Var, row: rx.Var) -> rx.Component:
    """One of the server's actions. A button that spends on the tap has its cost beside it
    and, with no vista previa left, stays focusable but off."""
    cost_id = _COST_ID + row.part_id
    off = (S.busy_part != "") | (button.spends & S.no_previews)
    working = (S.busy_part == row.part_id) & (S.busy_action == button.action)
    made = rx.button(
        rx.cond(working, BUSY_LABEL, button.label),
        type="button",
        aria_label=rx.cond(working, BUSY_LABEL, button.aria_label),
        aria_busy=rx.cond(working, "true", "false"),
        aria_disabled=rx.cond(off, "true", "false"),
        aria_describedby=rx.cond(button.spends, cost_id, ""),
        class_name=rx.cond(off, "q-button-off", ""),
        # one per row, so never filled: accent for the main one, gray for the others
        variant="soft",
        color_scheme=rx.cond(button.primary, T.tone_scale("accent"), "gray"),
        size="2",
        min_height="44px",
        on_click=S.tap(row.part_id, button.action),
    )
    return rx.cond(
        button.spends,
        rx.vstack(
            made,
            rx.text(S.cost_line, id=cost_id, size="2"),
            spacing="1",
            align_items="start",
            max_width="100%",
        ),
        made,
    )


def _question(row: rx.Var) -> rx.Component:
    """«Quitar parte» asked in the row; the focus lands on «Dejarla», the safe answer."""
    question_id = "q-clip-part-remove-" + row.part_id
    return rx.vstack(
        rx.text(row.remove_confirm, id=question_id, size="2", weight="medium"),
        rx.flex(
            rx.button(
                REMOVE_CONFIRM_YES,
                type="button",
                variant="soft",
                color_scheme="tomato",
                min_height="44px",
                disabled=S.busy_part != "",
                on_click=S.confirm_remove,
            ),
            rx.button(
                REMOVE_CONFIRM_NO,
                id=CONFIRM_NO_ID,
                type="button",
                variant="soft",
                color_scheme="gray",
                min_height="44px",
                on_click=S.cancel_remove,
            ),
            spacing="2",
            wrap="wrap",
        ),
        role="group",
        aria_labelledby=question_id,
        spacing="2",
        width="100%",
        align_items="start",
    )


def _photo(state: Any, photo: rx.Var) -> rx.Component:
    """One product photo: a tap puts it in or takes it out (tick and `aria-pressed`)."""
    on = state.selected.contains(photo["key"])
    src = rx.cond(photo["url"] != "", BACKEND_BASE + photo["url"], rx.get_upload_url(photo["key"]))
    return rx.el.button(
        rx.image(
            src=src,
            alt="",
            width="100%",
            height="100%",
            object_fit="cover",
            border_radius=T.RADIUS_CONTROL,
        ),
        rx.cond(
            on,
            rx.box(
                rx.icon("check", size=14),
                position="absolute",
                top="2px",
                right="2px",
                background=T.SURFACE_BG,
                border_radius="50%",
                aria_hidden="true",
            ),
        ),
        type="button",
        aria_pressed=rx.cond(on, "true", "false"),
        aria_label=photo["label"],
        on_click=state.toggle_photo(photo["key"]),
        class_name=rx.cond(on, "q-choice-card q-choice-card--on", "q-choice-card"),
        position="relative",
        width="4.5rem",
        height="4.5rem",
        padding="0.25rem",
        flex_shrink="0",
    )


def rejected_files() -> rx.Var:
    """What the browser refused, in an `on_drop_rejected`: name and error codes only, the
    shape `photo_upload_vm.rejection_text` reads. Sent as is, a `File` loses its name (not
    an own property, so the JSON drops it)."""
    placeholders, _ = parse_args_spec(passthrough_event_spec(list[dict[str, Any]]))
    return rx.Var(
        f"(({placeholders[0]}) ?? []).map((r) => ({{"
        "file: {name: r.file?.name ?? r.file?.path ?? ''}, "
        "errors: (r.errors ?? []).map((e) => ({code: e.code}))}))",
        _var_type=list[dict[str, Any]],
    )


def _upload(state: Any, upload_id: str) -> rx.Component:
    """«Subir fotos»: the button opens the picker; what was picked goes up and is chosen.
    The browser refuses what is not a photo or is too heavy and says which; the rest goes
    up, and the server checks it again. While one goes up the button and the drop are off:
    Reflex takes one upload at a time under an id, and discards a second one. The way out
    is «Dejar de subir», always on: an upload the network cut never reaches its handler.
    A refusal is announced (`role="alert"`), never focused too."""
    pick_id = upload_id + "-pick"
    return rx.vstack(
        dropzone(
            rx.button(
                rx.icon("upload", size=15),
                vm.UPLOAD_LABEL,
                id=pick_id,
                type="button",
                disabled=state.uploading,
                variant="soft",
                color_scheme="gray",
                min_height="44px",
                aria_label=vm.UPLOAD_ARIA,
            ),
            upload_id=upload_id,
            accept=photo_upload_vm.PHOTO_ACCEPT,
            max_files=0,
            max_size=PHOTO_MAX_BYTES,
            multiple=True,
            no_keyboard=True,
            disabled=state.uploading,
            on_drop=[
                state.begin_upload(picked_files()),
                state.upload_photos(rx.upload_files(upload_id=upload_id), picked_files()),
            ],
            on_drop_rejected=state.reject_photos(rejected_files()),
            variant="bare",
        ),
        # one live region, always mounted: only its words change
        rx.box(rx.text(state.photo_status, size="2"), role="status"),
        rx.cond(
            state.uploading,
            rx.vstack(
                rx.text(photo_upload_vm.CUT_CONNECTION_HINT, size="2"),
                rx.button(
                    vm.UPLOAD_STOP,
                    type="button",
                    variant="soft",
                    color_scheme="gray",
                    min_height="44px",
                    on_click=[rx.cancel_upload(upload_id), state.stop_upload],
                ),
                spacing="1",
                align_items="start",
            ),
        ),
        rx.box(
            rx.cond(
                state.rejected_note != "", rx.text(state.rejected_note, size="2", weight="medium")
            ),
            rx.cond(state.photo_error != "", rx.text(state.photo_error, size="2", weight="medium")),
            role="alert",
        ),
        spacing="1",
        align_items="start",
        width="100%",
    )


def change_fields(state: Any, upload_id: str, note: str = "") -> rx.Component:
    """Description and photos of a part, on a waiting or a made Clip. `note`: a line under
    the description."""
    return rx.vstack(
        *description_fields(state, note),
        *photo_fields(state, upload_id),
        spacing="2",
        width="100%",
        align_items="start",
    )


def description_fields(state: Any, note: str = "") -> list[rx.Component]:
    """«¿Qué pasa en esta parte?» (m-25142982: also a new part's)."""
    return [
        rx.el.label(
            review_vm.DESCRIPTION_LABEL,
            html_for=_DESCRIPTION_ID,
            font_size="var(--font-size-2)",
            font_weight="500",
        ),
        rx.text_area(
            id=_DESCRIPTION_ID,
            value=state.description,
            on_change=state.set_description,
            placeholder=review_vm.DESCRIPTION_EXAMPLE,
            max_length=600,
            rows="3",
            width="100%",
        ),
        *([rx.text(note, size="2")] if note else []),
    ]


def photo_fields(state: Any, upload_id: str) -> list[rx.Component]:
    """The part's product photos and «Subir fotos»."""
    return [
        rx.text(review_vm.PHOTOS_LABEL, size="2", weight="medium", id=_PHOTOS_LABEL_ID),
        rx.cond(
            state.photos.length() > 0,
            rx.vstack(
                rx.flex(
                    rx.foreach(state.photos, lambda photo: _photo(state, photo)),
                    role="group",
                    aria_labelledby=_PHOTOS_LABEL_ID,
                    spacing="2",
                    wrap="wrap",
                    width="100%",
                ),
                rx.text(vm.PHOTOS_HINT, size="2"),
                spacing="2",
                width="100%",
                align_items="start",
            ),
            rx.text(review_vm.NO_PHOTOS_TEXT, size="2"),
        ),
        _upload(state, upload_id),
    ]


def mode_option(state: Any, option: rx.Var) -> rx.Component:
    """One way of «¿Cómo la hacemos?»: the part's own is marked, one with a reason against
    it says why and cannot be chosen."""
    chosen = (state.chosen_mode == option["mode"]) | (
        (state.chosen_mode == "") & (option["chosen"] == "1")
    )
    off = (option["reason"] != "") | (option["chosen"] == "1")
    return rx.el.button(
        rx.text(option["label"], as_="span", size="2", weight="bold"),
        rx.text(
            rx.cond(option["reason"] != "", option["reason"], option["help"]),
            as_="span",
            size="2",
        ),
        type="button",
        aria_pressed=rx.cond(chosen, "true", "false"),
        aria_disabled=rx.cond(off, "true", "false"),
        on_click=state.choose_mode(option["mode"]),
        class_name=rx.cond(
            chosen,
            "q-choice-card q-choice-card--on q-clip-parts__mode",
            "q-choice-card q-clip-parts__mode",
        ),
    )


def _panel(row: rx.Var) -> rx.Component:
    """«Cambiar» or «¿Cómo la hacemos?»: opening it spends nothing; its last button does,
    with the cost beside it."""
    off = (S.submit_reason != "") | (S.busy_part != "")
    changing = S.panel_kind == vm.CHANGE
    working = S.busy_part == row.part_id
    return rx.vstack(
        rx.heading(
            rx.cond(changing, vm.CHANGE_TITLE, review_vm.QUESTION),
            as_="h4",
            size="3",
            id=PANEL_TITLE_ID,
            tab_index=-1,
        ),
        rx.cond(
            changing,
            change_fields(S, S.UPLOAD_ID),
            rx.vstack(
                rx.foreach(S.modes, lambda option: mode_option(S, option)),
                role="group",
                aria_label=review_vm.QUESTION,
                spacing="2",
                width="100%",
            ),
        ),
        # with no vista previa left the cost line IS the reason under the button: once
        rx.cond(~S.no_previews, rx.text(S.cost_line, size="2")),
        rx.flex(
            rx.button(
                vm.CANCEL,
                type="button",
                variant="soft",
                color_scheme="gray",
                min_height="44px",
                disabled=S.busy_part != "",
                on_click=S.close_panel,
            ),
            rx.button(
                rx.cond(working, BUSY_LABEL, rx.cond(changing, vm.CHANGE_SUBMIT, vm.MODE_SUBMIT)),
                type="button",
                min_height="44px",
                aria_busy=rx.cond(working, "true", "false"),
                aria_disabled=rx.cond(off, "true", "false"),
                aria_describedby=rx.cond(S.submit_reason != "", _WHY_ID, ""),
                class_name=rx.cond(off, "q-button-off", ""),
                on_click=S.submit,
            ),
            gap="0.75rem",
            wrap="wrap",
        ),
        rx.cond(
            S.submit_reason != "",
            rx.text(S.submit_reason, size="2", id=_WHY_ID),
        ),
        spacing="3",
        width="100%",
        align_items="start",
    )


def _row(row: rx.Var) -> rx.Component:
    opened = S.panel_part == row.part_id
    asking = S.confirming == row.part_id
    return card(
        rx.vstack(
            rx.flex(
                rx.heading(
                    row.name,
                    as_="h3",
                    size="3",
                    id=NAME_ID_PREFIX + row.part_id,
                    tab_index=-1,
                ),
                signal_pill(row.word, row.tone),
                justify="between",
                align="center",
                spacing="2",
                wrap="wrap",
                width="100%",
            ),
            rx.cond(row.detail != "", rx.text(row.detail, size="2", overflow_wrap="anywhere")),
            rx.cond(row.notice != "", rx.text(row.notice, size="2")),
            rx.cond(row.remove_note != "", rx.text(row.remove_note, size="2")),
            # focused when it appears, which reads it: no second live region
            rx.cond(
                S.errors.contains(row.part_id),
                rx.text(
                    S.errors[row.part_id],
                    id=ERROR_ID_PREFIX + row.part_id,
                    tab_index=-1,
                    size="2",
                    weight="medium",
                ),
            ),
            rx.cond(asking, _question(row)),
            rx.cond(
                (row.buttons.length() > 0) & ~asking & ~opened,
                rx.flex(
                    rx.foreach(row.buttons, lambda b: _button(b, row)),
                    spacing="2",
                    wrap="wrap",
                    align="start",
                    width="100%",
                ),
            ),
            rx.cond(opened, _panel(row)),
            spacing="2",
            width="100%",
            min_width="0",
            align_items="start",
        ),
        padding="0.875rem 1rem",
        role="listitem",
        aria_busy=rx.cond(S.busy_part == row.part_id, "true", "false"),
    )


def _list() -> rx.Component:
    removed: Any = callout(S.removed_text, "ok")
    removed.role = rx.Var.create("note")  # the one live region says it
    return rx.vstack(
        rx.heading(S.status_line, id=STATUS_ID, tab_index=-1, as_="h2", size="3"),
        rx.cond(S.redoing, rx.text(vm.REDOING_KEEPS, size="2")),
        rx.cond(
            # m-25112921: while the avatar's box is right above, no link to «Por aprobar»
            S.avatar_pending & ~avatar_waiting(S.draft_id),
            rx.link(
                vm.AVATAR_LINK,
                href="/drafts",
                display="inline-flex",
                align_items="center",
                min_height="44px",
            ),
        ),
        rx.cond(
            S.until_line != "",
            rx.vstack(
                rx.text(S.until_line, size="2"),
                rx.cond(S.free_remove != "", rx.text(S.free_remove, size="2")),
                spacing="1",
                align_items="start",
            ),
        ),
        rx.cond(S.removed_text != "", removed),
        rx.vstack(
            rx.foreach(S.rows, _row),
            role="list",
            aria_label=vm.LIST_LABEL,
            spacing="2",
            width="100%",
        ),
        spacing="3",
        width="100%",
        min_width="0",
        class_name="q-clip-parts",
    )


def clip_parts_wait_section(
    otherwise: rx.Component, above: rx.Component | None = None
) -> rx.Component:
    """Mounted on a Clip being made. `otherwise`: what shows when it does not wait for AI
    parts (the usual wait) — with the switch off, always. `above`: what goes over the
    parts' list."""
    draft_id = CreativeState.draft.draft_id
    listed = _list()
    if above is not None:
        listed = rx.vstack(above, listed, spacing="3", width="100%", min_width="0")
    return rx.box(
        rx.cond(S.top_error != "", callout(S.top_error, "error")),
        rx.cond(shown_here(), listed, otherwise),
        rx.box(S.announcement, aria_live="polite", style=_SR_ONLY),
        key=draft_id,
        on_mount=S.load_for(draft_id),
        on_unmount=S.leave,
        width="100%",
        min_width="0",
        position="relative",
    )


__all__ = [
    "change_fields",
    "clip_parts_badge",
    "clip_parts_wait_section",
    "mode_option",
    "shown_here",
]
