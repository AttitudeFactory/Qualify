"""m-25367033: «Recortar partes» on a made Clip's detail — its button, the list of its AI
parts (one panel open at a time, the editor's own `_ai_trim`) and «Guardar cambios»."""

from __future__ import annotations

import reflex as rx

from .clip_editor_view import _ai_trim
from .clip_made_edit_state import (
    CANCEL_LABEL,
    EDIT_BUTTON_ID,
    EDIT_LABEL,
    ERROR_ID,
    NO_CHANGES,
    SAVE_LABEL,
    SAVE_NOTE,
    TEXT_EDIT_OPEN,
    TITLE_ID,
    ClipMadeEditState,
)
from .creative_state import CreativeState
from .ui import tokens as T
from .ui.primitives import callout

S = ClipMadeEditState
_WHY_ID = "q-made-trim-save-why"


def _shown() -> rx.Var:
    """A Clip waiting for approval, its current version, with something to trim (the
    switches are read by the state: off, it has no parts)."""
    draft = CreativeState.draft
    return (
        (draft.kind == "clip")
        & (draft.status == "generated")
        & ~draft.viewing_previous_version
        & (S.draft_id == draft.draft_id)
        & S.has_parts
    )


def editing_open() -> rx.Var:
    """The trim is open on screen: the decision bar waits (approving would lose it)."""
    return _shown() & S.editing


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


def _save_bar() -> rx.Component:
    reason = rx.cond(CreativeState.edit_mode, TEXT_EDIT_OPEN, rx.cond(S.changed, "", NO_CHANGES))
    return rx.vstack(
        rx.text(SAVE_NOTE, size="2", color=T.TEXT_MUTED),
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
                SAVE_LABEL,
                type="button",
                loading=S.saving,
                on_click=S.save,
                aria_disabled=rx.cond(reason != "", "true", "false"),
                aria_describedby=rx.cond(reason != "", _WHY_ID, ""),
                class_name=rx.cond(reason != "", "q-button-off", ""),
            ),
            gap="0.75rem",
            wrap="wrap",
        ),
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
        _save_bar(),
        spacing="3",
        width="100%",
        align_items="start",
    )


def made_trim_section() -> rx.Component:
    """Mounted on the piece's detail; read again, and closed, for each piece."""
    draft_id = CreativeState.draft.draft_id
    return rx.box(
        rx.cond(
            _shown(),
            rx.cond(
                S.editing,
                _editor(),
                rx.button(
                    rx.icon("scissors", size=15),
                    EDIT_LABEL,
                    id=EDIT_BUTTON_ID,
                    type="button",
                    variant="soft",
                    on_click=S.open_edit,
                ),
            ),
        ),
        key=draft_id,
        on_mount=S.load_for(draft_id),
        on_unmount=S.leave,
        class_name="q-made-trim",
        width="100%",
    )
