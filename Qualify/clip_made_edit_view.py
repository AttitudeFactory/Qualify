"""m-25367033: «Recortar partes» on a made Clip's detail — its button, the list of its AI
parts (one panel open at a time, the editor's own `_ai_trim`) and «Guardar cambios».

m-25026640 (delivery 2): above it, each part that can be made again with «Rehacer esta
parte», folded. Only one of the two is open at a time.

m-25142982: between them, «Agregar parte con IA» and its panel — on a Clip without AI parts
too. It is one more panel of the same kind: one open at a time.

m-25367033: on an approved Clip the same trim, saved as a new video."""

from __future__ import annotations

from typing import Any

import reflex as rx

from . import ai_block_vm
from . import clip_parts_wait_vm as parts_vm
from . import part_review_vm as review_vm
from .clip_editor_view import _ai_trim
from .clip_made_edit_state import (
    ADD_BUTTON_ID,
    ADD_ERROR_ID,
    ADD_PANEL,
    ADD_TITLE_ID,
    ADD_WHY_ID,
    APPROVED_STATUSES,
    CANCEL_LABEL,
    COPY_MADE_TEXT,
    COPY_NOTE_ID,
    COPY_NOTICE_ID,
    COPY_OPEN_LABEL,
    COPY_SAVE_LABEL,
    COPY_SCHEDULED_ID,
    COPY_SCHEDULED_TEXT,
    EDIT_BUTTON_ID,
    EDIT_LABEL,
    ERROR_ID,
    NO_CHANGES,
    REDO_ERROR_ID_PREFIX,
    REDO_ID_PREFIX,
    REDO_TITLE_ID,
    SAVE_LABEL,
    SAVE_NOTE,
    TEXT_EDIT_OPEN,
    TITLE_ID,
    ClipMadeEditState,
    focus_script,
)
from .clip_parts_wait_view import change_fields, description_fields, mode_option, photo_fields
from .creative_state import CreativeState
from .part_progress_state import BUSY_LABEL
from .ui import tokens as T
from .ui.primitives import callout, card

S = ClipMadeEditState
_WHY_ID = "q-made-trim-save-why"
_COPY_COST_ID = "q-made-copy-cost"
_REDO_WHY_ID = "q-made-redo-why"
_REDO_COST_ID = "q-made-redo-cost"
_REDO_QUESTION_ID = "q-made-redo-question"
_LIST_TITLE_ID = "q-made-redo-list-title"
_ADD_REASON_ID = "q-made-add-reason"
_ADD_MINUS_ID = "q-made-add-minus-why"
_ADD_PLUS_ID = "q-made-add-plus-why"
_ADD_LEFT_ID = "q-made-add-only-left"
_ADD_COST_ID = "q-made-add-cost"
_ADD_SECONDS_ID = "q-made-add-seconds"
_ADD_PLACE_ID = "q-made-add-place"


def _current() -> rx.Var:
    """A Clip waiting for approval, its current version, and the state read for it."""
    draft = CreativeState.draft
    return (
        (draft.kind == "clip")
        & (draft.status == "generated")
        & ~draft.viewing_previous_version
        & (S.draft_id == draft.draft_id)
    )


def _shown() -> rx.Var:
    """With something to trim (the switches are read by the state: off, it has no
    parts)."""
    return _current() & S.has_parts


def _full_words(words: rx.Var) -> rx.Var:
    """A video with no second left names the way this page offers to make room."""
    from .clip_made_editor_view import edited_here  # noqa: PLC0415

    full = (words == parts_vm.ADD_FULL_TRIM_TEXT) | (words == parts_vm.ADD_FULL_TEXT)
    return rx.cond(edited_here() & full, parts_vm.ADD_FULL_EDIT_TEXT, words)


def _approved() -> rx.Var:
    """An approved Clip that offers its trim as a new video, and the state read for it."""
    draft = CreativeState.draft
    status = draft.status
    return (
        (draft.kind == "clip")
        & (
            (status == APPROVED_STATUSES[0])
            | (status == APPROVED_STATUSES[1])
            | (status == APPROVED_STATUSES[2])
        )
        & ~draft.viewing_previous_version
        & (S.draft_id == draft.draft_id)
        & S.copy_offered
    )


def editing_open() -> rx.Var:
    """The trim is open on screen: the decision bar waits (approving would lose it)."""
    return (_shown() | (_approved() & S.as_copy)) & S.editing


def redo_open() -> rx.Var:
    """A part's «Rehacer esta parte», or «Agregar parte con IA», is open: the decision bar
    and «Editar texto» wait."""
    return _current() & (S.panel_part != "")


def saving_here() -> rx.Var:
    """A trim of the piece on screen is being saved (also after coming back to it)."""
    return S.saving & (S.draft_id == CreativeState.draft.draft_id)


def _part(row: rx.Var) -> rx.Component:
    opened = S.open_part == row["id"]
    return rx.vstack(
        rx.button(
            rx.text(row["name"], as_="span", weight="bold"),
            rx.text(row["use"], as_="span", size="1", class_name="q-nums"),
            rx.icon(rx.cond(opened, "chevron-up", "chevron-down"), size=16),
            type="button",
            variant="soft",
            color_scheme="gray",
            class_name="q-made-trim__part",
            aria_expanded=rx.cond(opened, "true", "false"),
            aria_controls=row["panel_id"],
            on_click=S.toggle(row["id"]),
        ),
        rx.box(
            rx.cond(opened, _ai_trim(S.open_panel, S.nudge)),
            id=row["panel_id"],
            width="100%",
        ),
        spacing="2",
        width="100%",
        align_items="start",
    )


def _save_bar(copy: bool = False) -> rx.Component:
    """`copy`: an approved Clip, saved as a new video (its note goes under the buttons)."""
    reason = rx.cond(CreativeState.edit_mode, TEXT_EDIT_OPEN, rx.cond(S.changed, "", NO_CHANGES))
    words = S.copy_save_note if copy else SAVE_NOTE
    named = {"id": _COPY_COST_ID} if copy else {}
    note = rx.text(words, size="2", color=T.TEXT_MUTED, **named)
    described = rx.cond(reason != "", _WHY_ID, "")
    if copy:  # the cost is read with the button, with why it is off
        described = rx.cond(reason != "", _COPY_COST_ID + " " + _WHY_ID, _COPY_COST_ID)
    return rx.vstack(
        rx.fragment() if copy else note,
        rx.flex(
            rx.button(
                CANCEL_LABEL,
                type="button",
                variant="soft",
                color_scheme="gray",
                disabled=S.saving,
                on_click=S.cancel,
            ),
            rx.button(
                COPY_SAVE_LABEL if copy else SAVE_LABEL,
                type="button",
                loading=S.saving,
                on_click=S.save_copy if copy else S.save,
                aria_disabled=rx.cond(reason != "", "true", "false"),
                aria_describedby=described,
                class_name=rx.cond(reason != "", "q-button-off", ""),
            ),
            gap="0.75rem",
            wrap="wrap",
        ),
        note if copy else rx.fragment(),
        rx.cond(reason != "", rx.text(reason, size="1", color=T.TEXT_MUTED, id=_WHY_ID)),
        rx.box(
            rx.cond(S.error != "", callout(S.error, "warn")),
            role="alert",
            width="100%",
            id=ERROR_ID,
            tab_index=-1,
        ),
        spacing="2",
        width="100%",
        align_items="start",
    )


def _editor() -> rx.Component:
    return rx.vstack(
        rx.heading(EDIT_LABEL, as_="h2", size="3", id=TITLE_ID, tab_index=-1),
        rx.foreach(S.rows, _part),
        rx.cond(S.as_copy, _save_bar(copy=True), _save_bar()),
        spacing="3",
        width="100%",
        align_items="start",
    )


def _tab(kind: str, words: str) -> rx.Component:
    # ONE button whose props change, so choosing never drops the keyboard focus
    on = S.panel_kind == kind
    return rx.button(
        rx.cond(on, rx.icon("check", size=14, aria_hidden="true")),
        words,
        type="button",
        variant="soft",
        color_scheme=rx.cond(on, T.tone_scale("accent"), "gray"),
        aria_pressed=rx.cond(on, "true", "false"),
        on_click=S.show_kind(kind),
    )


def _redo_panel() -> rx.Component:
    """Opening it spends nothing; «Crear otra versión» does, with its cost beside it."""
    changing = S.panel_kind == parts_vm.CHANGE
    reason = rx.cond(CreativeState.edit_mode, TEXT_EDIT_OPEN, S.submit_reason)
    off = (reason != "") | S.saving
    dropped = S.mode_note == parts_vm.REDO_MODE_DROPS
    return rx.vstack(
        rx.heading(parts_vm.REDO_LABEL, as_="h4", size="3", id=REDO_TITLE_ID, tab_index=-1),
        rx.text(parts_vm.REDO_ONLY_THIS, size="2"),
        rx.cond(
            S.panel_can_redo & S.panel_can_mode,
            rx.vstack(
                rx.text(parts_vm.REDO_QUESTION, size="2", weight="medium", id=_REDO_QUESTION_ID),
                rx.flex(
                    _tab(parts_vm.CHANGE, parts_vm.REDO_TAB_WORDS),
                    _tab(parts_vm.CHANGE_MODE, review_vm.QUESTION),
                    role="group",
                    aria_labelledby=_REDO_QUESTION_ID,
                    spacing="2",
                    wrap="wrap",
                ),
                spacing="1",
                align_items="start",
            ),
        ),
        rx.cond(
            changing,
            change_fields(S, S.UPLOAD_ID, note=parts_vm.REDO_SAME_WORDS),
            rx.vstack(
                rx.cond(~dropped, rx.text(parts_vm.REDO_MODE_ONLY, size="2")),
                rx.vstack(
                    rx.foreach(S.modes, lambda option: mode_option(S, option)),
                    role="group",
                    aria_label=review_vm.QUESTION,
                    spacing="2",
                    width="100%",
                ),
                spacing="2",
                width="100%",
                align_items="start",
            ),
        ),
        rx.cond(S.panel_trim_note != "", rx.text(S.panel_trim_note, size="2")),
        # what the tap leaves out and what it costs, right above the buttons: both are read
        # with «Crear otra versión». With no vista previa left the cost line IS the reason
        # under the button: once
        rx.box(
            rx.cond(S.left_out_note != "", rx.text(S.left_out_note, size="2")),
            rx.cond(~S.no_previews, rx.text(S.cost_line, size="2")),
            id=_REDO_COST_ID,
        ),
        rx.flex(
            rx.button(
                parts_vm.CANCEL,
                type="button",
                variant="soft",
                color_scheme="gray",
                disabled=S.saving,
                on_click=S.close_redo,
            ),
            rx.button(
                rx.cond(S.saving, BUSY_LABEL, parts_vm.REDO_SUBMIT),
                type="button",
                aria_busy=rx.cond(S.saving, "true", "false"),
                aria_disabled=rx.cond(off, "true", "false"),
                aria_describedby=rx.cond(
                    reason != "", _REDO_COST_ID + " " + _REDO_WHY_ID, _REDO_COST_ID
                ),
                class_name=rx.cond(off, "q-button-off", ""),
                on_click=S.redo,
            ),
            spacing="3",
            wrap="wrap",
        ),
        rx.cond(reason != "", rx.text(reason, size="2", id=_REDO_WHY_ID)),
        spacing="3",
        width="100%",
        align_items="start",
    )


def _redo_part(row: rx.Var) -> rx.Component:
    opened = S.panel_part == row["id"]
    return card(
        rx.vstack(
            rx.heading(row["name"], as_="h3", size="3"),
            rx.cond(row["notice"] != "", rx.text(row["notice"], size="2")),
            rx.cond(
                row["note"] != "",
                rx.text(row["note"], size="2", overflow_wrap="anywhere"),
            ),
            # focused when it appears, which reads it: no second live region
            rx.cond(
                S.redo_errors.contains(row["id"]),
                rx.text(
                    S.redo_errors[row["id"]],
                    id=REDO_ERROR_ID_PREFIX + row["id"],
                    tab_index=-1,
                    size="2",
                    weight="medium",
                ),
            ),
            rx.cond(
                opened,
                _redo_panel(),
                rx.cond(
                    S.panel_part != ADD_PANEL,
                    rx.button(
                        rx.cond(S.redoing_part == row["id"], BUSY_LABEL, parts_vm.REDO_LABEL),
                        id=REDO_ID_PREFIX + row["id"],
                        type="button",
                        variant="soft",
                        aria_label=rx.cond(S.redoing_part == row["id"], BUSY_LABEL, row["aria"]),
                        aria_expanded="false",
                        disabled=S.saving,
                        on_click=S.open_redo(row["id"]),
                    ),
                ),
            ),
            spacing="2",
            width="100%",
            min_width="0",
            align_items="start",
        ),
        padding="0.875rem 1rem",
        role="listitem",
    )


def _redo_list() -> rx.Component:
    listed: Any = rx.vstack(
        rx.heading(parts_vm.LIST_LABEL, as_="h2", size="3", id=_LIST_TITLE_ID),
        rx.vstack(
            rx.foreach(S.redo_rows, _redo_part),
            role="list",
            aria_labelledby=_LIST_TITLE_ID,
            spacing="2",
            width="100%",
        ),
        spacing="2",
        width="100%",
        class_name="q-clip-parts",
    )
    return listed


def _step_button(words: str, step: int, reason: rx.Var, why_id: rx.Var | str) -> rx.Component:
    return rx.button(
        words,
        type="button",
        variant="soft",
        color_scheme="gray",
        min_width="4rem",
        aria_disabled=rx.cond((reason != "") | S.saving, "true", "false"),
        aria_describedby=rx.cond(reason != "", why_id, ""),
        class_name=rx.cond(reason != "", "q-button-off", ""),
        on_click=S.add_nudge(step),
    )


def _add_seconds() -> rx.Component:
    minus, plus = S.add_length["minus_reason"], S.add_length["plus_reason"]
    left, short = S.add_length["only_left"], S.add_length["short"]
    plus_why = rx.cond(left != "", _ADD_LEFT_ID, _ADD_PLUS_ID)
    return rx.vstack(
        rx.text(parts_vm.ADD_SECONDS_LABEL, size="2", weight="medium", id=_ADD_SECONDS_ID),
        rx.flex(
            _step_button(ai_block_vm.MINUS_LABEL, -1, minus, _ADD_MINUS_ID),
            rx.text(
                S.add_length["text"],
                size="3",
                weight="bold",
                role="status",
                class_name="q-nums",
            ),
            _step_button(ai_block_vm.PLUS_LABEL, 1, plus, plus_why),
            role="group",
            aria_labelledby=_ADD_SECONDS_ID,
            gap="0.75rem",
            align="center",
            wrap="wrap",
        ),
        rx.cond(minus != "", rx.text(minus, size="1", color=T.TEXT_MUTED, id=_ADD_MINUS_ID)),
        rx.cond(
            (plus != "") & (left == ""),
            rx.text(plus, size="1", color=T.TEXT_MUTED, id=_ADD_PLUS_ID),
        ),
        rx.cond(left != "", rx.text(left, size="2", id=_ADD_LEFT_ID)),
        rx.cond(short != "", rx.text(short, size="2")),
        spacing="1",
        width="100%",
        align_items="start",
    )


def _add_place() -> rx.Component:
    return rx.vstack(
        rx.text(parts_vm.ADD_PLACE_LABEL, size="2", weight="medium", id=_ADD_PLACE_ID),
        rx.select.root(
            rx.select.trigger(aria_labelledby=_ADD_PLACE_ID, width="100%", min_height="44px"),
            rx.select.content(
                rx.foreach(
                    S.add_places,
                    lambda place: rx.select.item(place["label"], value=place["value"]),
                ),
            ),
            value=S.add_place,
            on_change=S.set_add_place,
            disabled=S.saving,
            size="3",
        ),
        spacing="1",
        width="100%",
        align_items="start",
    )


def _add_panel() -> rx.Component:
    """Opening it spends nothing; «Agregar parte» does, with its cost beside it."""
    reason = rx.cond(CreativeState.edit_mode, TEXT_EDIT_OPEN, S.add_submit_reason)
    unplaced = S.add_place == ""
    off = (reason != "") | S.saving | unplaced
    described = rx.cond(
        reason != "",
        _ADD_COST_ID + " " + ADD_WHY_ID,
        rx.cond(unplaced, _ADD_COST_ID + " " + ADD_ERROR_ID, _ADD_COST_ID),
    )
    return card(
        rx.vstack(
            rx.heading(parts_vm.ADD_LABEL, as_="h2", size="3", id=ADD_TITLE_ID, tab_index=-1),
            rx.text(parts_vm.ADD_ONLY_THIS, size="2"),
            rx.vstack(
                *description_fields(S),
                spacing="2",
                width="100%",
                align_items="start",
            ),
            rx.cond(
                S.add_on_tracks,
                rx.text(parts_vm.ADD_ON_TRACKS_LINE, size="2"),
                rx.vstack(
                    *photo_fields(S, S.UPLOAD_ID),
                    spacing="2",
                    width="100%",
                    align_items="start",
                ),
            ),
            _add_seconds(),
            _add_place(),
            rx.box(
                rx.cond(~S.add_no_previews, rx.text(S.add_cost_line, size="2")),
                id=_ADD_COST_ID,
            ),
            # focused when a tap is refused, which reads it: no second live region
            rx.cond(
                S.add_error != "",
                rx.text(
                    _full_words(S.add_error),
                    id=ADD_ERROR_ID,
                    tab_index=-1,
                    size="2",
                    weight="medium",
                ),
            ),
            rx.flex(
                rx.button(
                    parts_vm.CANCEL,
                    type="button",
                    variant="soft",
                    color_scheme="gray",
                    disabled=S.saving,
                    on_click=S.close_add,
                ),
                rx.button(
                    rx.cond(S.saving, BUSY_LABEL, parts_vm.ADD_SUBMIT),
                    type="button",
                    aria_busy=rx.cond(S.saving, "true", "false"),
                    aria_disabled=rx.cond(off, "true", "false"),
                    aria_describedby=described,
                    class_name=rx.cond(off, "q-button-off", ""),
                    on_click=S.add,
                ),
                spacing="3",
                wrap="wrap",
            ),
            rx.cond(reason != "", rx.text(reason, size="2", id=ADD_WHY_ID, tab_index=-1)),
            spacing="3",
            width="100%",
            min_width="0",
            align_items="start",
        ),
        padding="0.875rem 1rem",
        width="100%",
    )


def _add_section() -> rx.Component:
    """The button (off with its reason under it, hidden while another panel is open) or
    the panel."""
    idle = (S.panel_part == "") & ((S.redoing_part == "") | (S.redoing_part == ADD_PANEL))
    off = S.add_reason != ""
    return rx.cond(
        S.panel_part == ADD_PANEL,
        _add_panel(),
        rx.cond(
            idle,
            rx.vstack(
                rx.button(
                    rx.icon("plus", size=15),
                    rx.cond(S.redoing_part == ADD_PANEL, BUSY_LABEL, parts_vm.ADD_LABEL),
                    id=ADD_BUTTON_ID,
                    type="button",
                    variant="soft",
                    aria_expanded="false",
                    aria_disabled=rx.cond(off, "true", "false"),
                    aria_describedby=rx.cond(off, _ADD_REASON_ID, ""),
                    class_name=rx.cond(off, "q-button-off", ""),
                    disabled=S.saving,
                    on_click=S.open_add,
                ),
                rx.cond(off, rx.text(_full_words(S.add_reason), size="2", id=_ADD_REASON_ID)),
                spacing="1",
                width="100%",
                align_items="start",
            ),
        ),
    )


def _copy_section() -> rx.Component:
    """An approved Clip: its button and what is said about it."""
    return rx.vstack(
        rx.button(
            rx.icon("scissors", size=15),
            rx.cond(S.opening, BUSY_LABEL, EDIT_LABEL),
            id=EDIT_BUTTON_ID,
            type="button",
            variant="soft",
            disabled=S.opening | S.saving,
            on_click=S.open_copy_edit,
        ),
        rx.cond(
            S.copy_note != "",
            rx.vstack(
                rx.text(S.copy_note, size="2"),
                rx.cond(
                    S.copy_id != "",
                    rx.button(
                        COPY_OPEN_LABEL,
                        type="button",
                        variant="soft",
                        on_click=S.open_made_copy,
                    ),
                ),
                id=COPY_NOTE_ID,
                tab_index=-1,
                spacing="2",
                width="100%",
                align_items="start",
            ),
        ),
        spacing="2",
        width="100%",
        align_items="start",
    )


def _made_copy_shown() -> rx.Var:
    draft = CreativeState.draft
    return (S.made_copy != "") & (S.made_copy == draft.draft_id) & draft.is_drafting


def _original_scheduled() -> rx.Var:
    """While the new video is in «Por aprobar» and the approved one still has a date."""
    draft = CreativeState.draft
    return S.scheduled_hrefs.contains(draft.draft_id) & (
        (draft.status == "drafting") | (draft.status == "generated")
    )


def _scheduled_line() -> rx.Component:
    """«Tu semana» inside the words leads to the date, where «Cancelar publicación» is."""
    before, after = COPY_SCHEDULED_TEXT.split("«Tu semana»")
    return rx.text(
        before,
        rx.link(
            "«Tu semana»",
            href=S.scheduled_hrefs[CreativeState.draft.draft_id],
            underline="always",
        ),
        after,
        id=COPY_SCHEDULED_ID,
        size="2",
    )


def made_copy_notice() -> rx.Component:
    """The video just made from an approved one's trim: it says so while it is assembled
    and takes the focus (which reads it: no live region), with the line of the approved
    one's date, which stays while the new one waits in «Por aprobar». Mounted on every
    detail, so the date is read again on each load."""
    draft_id = CreativeState.draft.draft_id
    return rx.box(
        rx.cond(
            _made_copy_shown(),
            rx.box(
                callout(COPY_MADE_TEXT, "info", live=False),
                id=COPY_NOTICE_ID,
                tab_index=-1,
                width="100%",
                aria_describedby=rx.cond(_original_scheduled(), COPY_SCHEDULED_ID, ""),
                on_mount=rx.call_script(focus_script(COPY_NOTICE_ID)),
            ),
        ),
        rx.cond(_original_scheduled(), _scheduled_line()),
        key=draft_id,
        on_mount=S.check_original(draft_id),
        # nothing to say: no gap left in the column
        display=rx.cond(_made_copy_shown() | _original_scheduled(), "block", "none"),
        width="100%",
    )


def trim_offered() -> rx.Var:
    """«Recortar partes», where «Editar video» does not take its place."""
    from .clip_made_editor_view import edited_here  # noqa: PLC0415

    return _shown() & ~edited_here() & (S.panel_part == "") & (S.redoing_part == "")


def made_trim_section() -> rx.Component:
    """Mounted on the piece's detail; read again, and closed, for each piece. «Editar video»
    trims too: where it can be used, «Recortar partes» is not offered."""
    draft_id = CreativeState.draft.draft_id
    return rx.box(
        rx.cond(
            editing_open(),
            _editor(),
            rx.vstack(
                rx.cond(_current() & (S.redo_rows.length() > 0), _redo_list()),
                rx.cond(
                    trim_offered(),
                    rx.button(
                        rx.icon("scissors", size=15),
                        EDIT_LABEL,
                        id=EDIT_BUTTON_ID,
                        type="button",
                        variant="soft",
                        on_click=S.open_edit,
                    ),
                ),
                rx.cond(_current() & S.add_offered, _add_section()),
                rx.cond(_approved(), _copy_section()),
                spacing="3",
                width="100%",
                align_items="start",
            ),
        ),
        # its status too: approving on this screen reads it again
        key=draft_id + ":" + CreativeState.draft.status,
        on_mount=S.load_for(draft_id),
        on_unmount=S.leave,
        class_name="q-made-trim",
        width="100%",
    )
