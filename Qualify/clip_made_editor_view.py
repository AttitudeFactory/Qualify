"""m-25389196: «Editar video» of a made Clip, over its detail (`/drafts/<id>?editar=video`):
the preview, the timeline and the chosen block's panel of «Arma tu video», with «Guardar
cambios» and «Cancelar» at the foot. And, for the detail, the button that leads here and the
wait after saving."""

from __future__ import annotations

import reflex as rx

from . import (
    clip_editor_view,
    clip_editor_vm,
    clip_joins_vm,
    clip_logo_vm,
    clip_photos_vm,
    clip_texts_vm,
)
from . import clip_made_editor_state as state
from .catalog_cut_page import _question
from .catalog_cut_vm import LEAVE_DISCARD, UNDO
from .clip_editor_view import MUTE_LABEL, ROOM_SCRIPT, _ai_trim, _brand_font
from .clip_made_edit_state import CANCEL_LABEL, SAVE_LABEL, TEXT_EDIT_OPEN
from .clip_made_editor_state import ClipMadeEditorState
from .clip_parts_wait_view import _SR_ONLY
from .clip_parts_wait_vm import ASSEMBLING
from .close_guard import CLIP_GUARD, close_guard
from .creative_state import CreativeState
from .r2_media import BACKEND_BASE
from .ui import timeline_vm
from .ui import tokens as T
from .ui.clip_player import SOUND_LABEL
from .ui.edit_preview import edit_sequence_preview, edit_sequence_script
from .ui.layout import page_body, page_header
from .ui.logo_panel import COVER_WORDS, logo_panel, preview_move
from .ui.primitives import (
    asset_script,
    back_link,
    callout,
    card,
    drawer,
    progress_panel,
    skeleton_rows,
)
from .ui.steps import REASON_ID_PAGE, decision_foot
from .ui.text_panel import text_panel
from .ui.timeline import (
    timeline,
    timeline_add,
    timeline_join_panel,
    timeline_panel,
    timeline_script,
)

S = ClipMadeEditorState
LEAVE_SCRIPT = "leave-links.js"

#: The open panel grows after it came into view (a wipe's directions, why a block stays): the
#: page follows, so «Listo» is never left behind the foot. Not one that only got narrower (a
#: turned phone), nor one just opened: the timeline's own `reveal` brings that.
_FOLLOW_PANEL = """(() => {
  const box = document.getElementById('q-clip-editor-panels');
  if (!box || box.__qFollow || !window.ResizeObserver) return;
  let last = null, tall = 0, wide = 0;
  box.__qFollow = new ResizeObserver(() => {
    const panel = box.querySelector('.q-tl-panel');
    const now = panel ? panel.offsetHeight : 0;
    const across = panel ? panel.offsetWidth : 0;
    if (panel && panel === last && across === wide && now > tall) {
      const still = matchMedia('(prefers-reduced-motion: reduce)').matches;
      panel.scrollIntoView({ behavior: still ? 'auto' : 'smooth', block: 'nearest' });
    }
    last = panel;
    tall = now;
    wide = across;
  });
  box.__qFollow.observe(box);
  // A button of the panel with the keyboard up: leaving the field brings the foot back and
  // moves the button from under the finger. The field is left once the tap is done, and
  // before the button acts: that is when it hands over the last letters.
  const typing = e => {
    const field = document.activeElement;
    const typed = field && field.matches('.q-tl-panel input.rt-TextFieldInput');
    return typed && e.target.closest('.q-tl-panel button') ? field : null;
  };
  box.addEventListener('mousedown', e => { if (typing(e)) e.preventDefault(); });
  box.addEventListener('click', e => { typing(e)?.blur(); }, true);
})()"""
#: The drawer of effects closed: the focus goes back first, and then the panel of the effect
#: just put comes into view (the other way round, the focus stops the scroll half way).
_EFFECTS_CLOSED = (
    clip_editor_view.FLOW_FOCUS_SCRIPT
    + """;window.setTimeout(() => {
  const chosen = document.querySelector('.q-edit--made .q-edit__main [data-tl-panel]');
  if (chosen) window.__qTimeline?.reveal(chosen.dataset.tlPanel);
}, 120)"""
)
#: Existing words of the waits.
SAVING_TITLE = "Guardando tu video…"
_ENTRY_NOTE_ID = "q-clip-editor-entry-note"


def editor_open() -> rx.Var:
    """The editor is open on the piece this page shows."""
    return S.piece_id != ""


def _preview() -> rx.Component:
    return rx.box(
        edit_sequence_preview(
            sequence=S.seq_json.replace(clip_editor_vm.SEQ_BASE, BACKEND_BASE),
            texts=S.seq_texts,
            effects=S.seq_effects,
            effect_url_base=(clip_editor_vm.SEQ_BASE, BACKEND_BASE),
            slower=S.seq_slower,
            on_duration=S.report_media,
            on_time=S.hear_time,
            note_text="",
            broken_text=clip_editor_vm.PREVIEW_UNAVAILABLE,
            slower_text=clip_editor_vm.PREVIEW_SLOWER,
            play_label=clip_editor_vm.PREVIEW_PLAY,
            pause_label=clip_editor_vm.PREVIEW_PAUSE,
            sound_label=SOUND_LABEL,
            mute_label=MUTE_LABEL,
            region_label=clip_editor_vm.PREVIEW_REGION,
            clock=False,
            heading=S.font_name,
            logo=S.seq_logo,
            logo_base=BACKEND_BASE,
            on_logo_error=S.renew_logo,
            covers=COVER_WORDS,
            move=preview_move(S.move_on_preview, S.preview_picked),
        ),
        _brand_font(S.font_path, S.font_css_url),
        class_name="q-edit__preview",
        style={
            clip_texts_vm.FONT_VAR: rx.cond(
                S.font_family != "", S.font_family, "var(--heading-font-family, inherit)"
            )
        },
    )


def _tracks() -> rx.Component:
    return timeline(
        media=S.media_rows,
        texts=S.text_rows,
        effects=S.effect_lanes[0],
        ticks=S.ticks,
        total=S.total,
        selected=S.selected,
        on_select=S.select,
        status=S.notice,
        on_key=S.block_key,
        on_drag=S.drop_block,
        effect_lanes=S.effect_lanes,
        effect_lane_names=S.effect_names,
        thumb_base=BACKEND_BASE,
        frames=S.frames,
        joins=S.joins,
        on_join=S.open_join,
        ai_on=S.has_ai,
        status_action=_undo(),
    )


def _undo() -> rx.Component:
    """«Deshacer», beside what the last «Quitar» did."""
    return rx.cond(
        S.can_undo & (S.join_open == ""),
        rx.el.div(
            rx.button(
                rx.icon("undo-2", size=T.ICON_SM, aria_hidden="true"),
                UNDO,
                type="button",
                variant="soft",
                size="2",
                min_height=T.TAP,
                on_click=S.undo,
            ),
            custom_attrs={"data-tl-actions": ""},
        ),
    )


def _note(text: rx.Var | str, **props: object) -> rx.Component:
    return rx.text(text, size="1", color=T.TEXT_MUTED, **props)


def _block_panel() -> rx.Component:
    """The chosen block: its times (changed with its bars), why it stops there, and an AI
    part's buttons, the only way to trim it with a finger."""
    limit = S.chosen["limit"].bool()
    return timeline_panel(
        S.chosen,
        on_nudge=lambda _id, _edge, _delta: rx.noop(),
        on_done=S.done,
        nudges=False,
        extra=rx.vstack(
            rx.cond(S.block_problem != "", callout(S.block_problem, "warn")),
            rx.match(
                S.chosen_kind,
                ("video", _note(clip_editor_vm.TRIM_HINT)),
                ("photo", _note(clip_photos_vm.DRAG_HINT)),
                rx.fragment(),
            ),
            rx.cond(limit, _note(S.chosen["limit"], id=clip_photos_vm.LIMIT_ID)),
            rx.cond(S.trim["label"].bool(), _ai_trim(S.trim, S.nudge_trim)),
            spacing="2",
            width="100%",
            align_items="start",
        ),
    )


def _logo_panel() -> rx.Component:
    """The logo chosen, with the panel of «Crear»."""
    return timeline_panel(
        S.chosen,
        on_nudge=lambda _id, _edge, _delta: rx.noop(),
        on_done=S.done,
        nudges=False,
        pin_done=True,
        extra=rx.vstack(
            rx.cond(S.logo_painted_line != "", callout(S.logo_painted_line, "warn")),
            logo_panel(
                choices=S.logo_choices,
                has_logo=S.logo_on,
                missing=S.logo_missing,
                size=S.logo_size,
                svg_only=S.logo_svg_only,
                unread=S.logo_unread,
                on_retry=S.retry_logos,
                on_choose=S.choose_logo,
                on_size=S.resize_logo,
                on_remove=S.remove_logo,
                on_check=S.check_logo,
                base=BACKEND_BASE,
                upload_url=S.logo_upload_url,
                keep_changes=True,
            ),
            spacing="3",
            width="100%",
            align_items="start",
        ),
    )


def _text_panel() -> rx.Component:
    """The chosen text, with the panel of «Crear»; its times change on the track."""
    return text_panel(
        S.text_row,
        on_text=lambda words: S.type_text(S.text_row["uid"], words),
        on_text_commit=lambda words: S.typed(S.text_row["uid"], words),
        on_place=S.set_text_place,
        on_fade=S.set_text_fade,
        fade=S.text_fade,
        on_layout=S.set_text_layout,
        on_motion_in=S.set_text_motion_in,
        on_motion_out=S.set_text_motion_out,
        on_show_motion=S.show_text_motion,
        on_done=S.done,
        warning=S.text_warning,
        colors=S.text_colors,
        on_color=S.set_text_box_color,
        on_text_color=S.set_text_color,
        on_size=S.set_text_size,
    )


def _effects_drawer() -> rx.Component:
    """«Agregar → Efecto», in the side panel of «Crear»."""
    picker = clip_editor_view.EffectPicker(
        parts=S.effect_part_rows,
        on_part=lambda block: S.toggle_effect_part(block),
        filters=S.effect_filters,
        filter_shown=S.effect_filter_shown,
        filter_offered=S.effect_filter_offered,
        on_filter=S.set_effect_filter,
        choices=S.effect_choices,
        off=S.effect_off,
        error=S.effect_error,
        on_add=lambda effect: S.add_effect(effect),
        on_text=[S.set_effects_open(False), S.add(clip_editor_vm.FLOW_TEXT)],
        note=S.effect_avatar_note,
    )
    return drawer(
        rx.cond(
            S.effects_open,
            rx.vstack(
                rx.heading(
                    clip_editor_vm.FLOW_QUESTIONS[clip_editor_vm.FLOW_EFFECT], as_="h3", size="3"
                ),
                clip_editor_view._effects(picker),
                spacing="4",
                width="100%",
                align_items="start",
            ),
        ),
        open=S.effects_open,
        on_open_change=S.set_effects_open,
        title=clip_editor_vm.FLOW_PANEL_TITLE,
        icon="plus",
        on_close_auto_focus=rx.call_script(_EFFECTS_CLOSED).prevent_default,
    )


def _add() -> rx.Component:
    """«Agregar» with nothing chosen: other files need a new video."""
    kinds = (clip_editor_vm.FLOW_TEXT, clip_editor_vm.FLOW_EFFECT)
    options = [option for option in timeline_vm.ADD_OPTIONS if option[0] in kinds]
    add = timeline_add(
        S.add,
        off={clip_editor_vm.FLOW_TEXT: S.texts_full, clip_editor_vm.FLOW_EFFECT: S.effects_full},
        note=S.add_note,
        options=[*options, clip_editor_vm.LOGO_TAB],
    )
    return rx.fragment(add, _note(state.OTHER_FILES))


def _join_panel() -> rx.Component:
    return timeline_join_panel(
        S.join_chosen,
        S.join_choices,
        on_change=S.set_join,
        on_done=S.close_join,
        help_text=clip_joins_vm.HELP,
        seconds=S.join_seconds,
        seconds_min=S.join_seconds_min,
        seconds_max=S.join_seconds_max,
        seconds_step=clip_joins_vm.STEP_S,
        on_seconds=S.set_join_seconds,
        directions=S.join_directions,
        on_direction=S.set_join_direction,
    )


def _remove() -> rx.Component:
    return rx.button(
        rx.icon("trash-2", size=T.ICON_SM, aria_hidden="true"),
        clip_editor_vm.REMOVE,
        type="button",
        variant="soft",
        color_scheme=T.tone_scale("neutral"),
        size="3",
        min_height=T.TAP,
        width=rx.breakpoints(initial="100%", sm="auto"),
        aria_label=clip_editor_vm.REMOVE + " " + S.chosen_label,
        on_click=S.bar_action(clip_editor_vm.REMOVE),
    )


def _refusal() -> rx.Component:
    """Why the last save was refused, where the focus goes."""
    return rx.box(
        rx.cond(S.error != "", callout(S.error, "warn", live=False)),
        rx.cond(
            S.moved,
            rx.button(
                rx.icon("refresh-cw", size=T.ICON_SM),
                state.OPEN_NEW_VERSION,
                type="button",
                variant="soft",
                size="3",
                min_height=T.TAP,
                margin_top="0.75rem",
                on_click=S.retry,
            ),
        ),
        role="alert",
        width="100%",
        id=state.ERROR_ID,
        tab_index=-1,
    )


def _editor() -> rx.Component:
    chosen = S.selected != ""
    edit = rx.box(
        edit_sequence_script(movable=True),
        timeline_script(),
        rx.box(display="none", on_mount=rx.call_script(asset_script(ROOM_SCRIPT))),
        _preview(),
        rx.box(
            rx.el.div(
                rx.el.div(
                    _tracks(),
                    rx.foreach(S.help_lines, lambda line: _note(line, class_name="q-nums")),
                    class_name="q-tl-stack__track",
                ),
                class_name="q-tl-stack q-tl-stack--bar-below",
            ),
            class_name="q-edit__timeline",
        ),
        rx.el.div(
            rx.el.div(
                # what is chosen changes on the track itself and in its panel
                rx.cond(
                    chosen,
                    # the logo's «Quitar» is in its panel
                    rx.cond(
                        S.selected != clip_logo_vm.BLOCK,
                        rx.el.div(_remove(), custom_attrs={"data-tl-actions": ""}),
                    ),
                    rx.cond(S.join_open == "", _add()),
                ),
                class_name="q-tl-stack__actions",
            ),
            class_name="q-tl-stack q-tl-stack--bar-below q-edit__bar",
        ),
        rx.box(
            _refusal(),
            rx.cond(
                chosen,
                rx.cond(
                    S.selected == clip_logo_vm.BLOCK,
                    _logo_panel(),
                    rx.cond(S.text_open, _text_panel(), _block_panel()),
                ),
            ),
            rx.cond(S.join_open != "", _join_panel()),
            class_name="q-edit__main",
            id="q-clip-editor-panels",
            on_mount=rx.call_script(_FOLLOW_PANEL),
        ),
        _effects_drawer(),
        class_name="q-edit q-edit--timeline q-edit--made",
        custom_attrs={
            "data-edit-sync": "",
            "data-chosen": rx.cond(chosen, "true", "false"),
            "data-join-open": rx.cond(S.join_open != "", "true", "false"),
        },
    )
    return rx.box(edit, class_name="q-edit-host")


def _closed() -> rx.Component:
    """It cannot be edited: why, and the way back."""
    return rx.vstack(
        callout(S.closed, "info"),
        rx.flex(
            rx.button(
                state.BACK_TO_PIECE,
                type="button",
                size="3",
                min_height=T.TAP,
                on_click=S.request_close,
            ),
            rx.cond(
                S.closed_retry,
                rx.button(
                    rx.icon("refresh-cw", size=T.ICON_SM),
                    "Reintentar",
                    type="button",
                    variant="soft",
                    size="3",
                    min_height=T.TAP,
                    on_click=S.retry,
                ),
            ),
            gap="0.75rem",
            wrap="wrap",
        ),
        spacing="4",
        width="100%",
        align_items="start",
    )


def _foot() -> rx.Component:
    return rx.cond(
        S.ready & ~S.saving,
        decision_foot(
            rx.button(
                rx.icon("save", size=T.ICON_SM),
                SAVE_LABEL,
                type="button",
                size="3",
                class_name=rx.cond(S.save_off, "q-step-primary q-button-off", "q-step-primary"),
                aria_disabled=rx.cond(S.save_off, "true", "false"),
                aria_describedby=rx.cond(S.reason != "", REASON_ID_PAGE, state.ERROR_ID),
                on_click=S.save,
            ),
            rx.button(
                rx.icon("x", size=T.ICON_SM),
                CANCEL_LABEL,
                type="button",
                variant="soft",
                color_scheme=T.tone_scale("neutral"),
                size="3",
                min_height=T.TAP,
                on_click=S.request_close,
            ),
            reason=S.reason,
        ),
    )


def _links_guard() -> rx.Component:
    """The menu or another publication with changes: `assets/leave-links.js` stops the link
    and asks here, as «Cancelar» does. Only while there is something to lose."""
    return rx.cond(
        S.changed & ~S.saving,
        rx.el.button(
            type="button",
            hidden=True,
            tab_index=-1,
            aria_hidden="true",
            custom_attrs={"data-leave-ask": ""},
            on_mount=rx.call_script(asset_script(LEAVE_SCRIPT)),
            on_click=S.ask_leave_to(rx.Var("(window.__qLeaveTo || '')", _var_type=str)),
        ),
    )


def editor_page() -> rx.Component:
    """The whole screen, inside the detail's `app_shell`."""
    return rx.fragment(
        page_header(
            state.EDIT_VIDEO,
            # nothing to go back to until the save says how it ended
            kicker=rx.cond(~S.saving, back_link("Revisar publicación", on_click=S.request_close)),
            title_id=state.TITLE_ID,
        ),
        page_body(
            close_guard(S.changed & ~S.saving, CLIP_GUARD),
            _links_guard(),
            rx.box(display="none", on_mount=S.page_shown, on_unmount=S.page_left),
            rx.cond(
                S.saving,
                rx.fragment(
                    progress_panel(SAVING_TITLE),
                    rx.moment(
                        interval=state.SAVE_CHECK_MS, on_change=S.check_saving, display="none"
                    ),
                ),
                rx.cond(
                    S.closed != "",
                    _closed(),
                    rx.cond(S.ready, _editor(), skeleton_rows(4)),
                ),
            ),
        ),
        _foot(),
        _question(
            "¿Salir sin guardar?",
            state.LEAVE_UNSAVED,
            open_=S.leave_open,
            on_open_change=S.set_leave_open,
            stay=S.stay,
            go_label=LEAVE_DISCARD,
            go=S.discard,
            tone="error",
        ),
    )


def saved_wait(otherwise: rx.Component) -> rx.Component:
    """The wait of a video saved from the editor; any other piece's is `otherwise`."""
    return rx.cond(
        S.saved_piece == CreativeState.draft.draft_id,
        rx.box(
            card(progress_panel(ASSEMBLING, state.WAIT_NOTE), padding="1.25rem 1.5rem"),
            width="100%",
        ),
        otherwise,
    )


def saved_wait_over() -> rx.Component:
    """On the detail: once the piece saved from the editor is made, its wait is forgotten.
    How it ended is seen on the page itself: here it is said to a screen reader."""
    draft = CreativeState.draft
    return rx.fragment(
        rx.cond(
            draft
            & ~draft.is_drafting
            & (S.saved_piece == draft.draft_id)
            & (draft.revision > S.saved_revision),
            rx.box(display="none", on_mount=S.forget_saved(draft.draft_id, draft.revision)),
        ),
        rx.el.span(
            rx.cond(S.landed_piece == draft.draft_id, S.landed, ""),
            role="status",
            aria_live="polite",
            style=_SR_ONLY,
        ),
    )


def _waiting_for_approval() -> rx.Var:
    draft = CreativeState.draft
    return (draft.kind == "clip") & (draft.status == "generated")


def edited_here() -> rx.Var:
    """This page offers «Editar video» and it can be used: what the others say of changing
    the video names it. Never with `BUTTON_ON` off: nothing is offered then."""
    draft = CreativeState.draft
    return (
        _waiting_for_approval()
        & (S.entry_piece == draft.draft_id)
        & (S.entry_note == "")
        & ~draft.viewing_previous_version
    )


def edit_video_entry(on: bool | None = None) -> rx.Component:
    """«Editar video» under the video of a Clip waiting for approval; nothing at all while it
    is off (`BUTTON_ON`)."""
    if not (state.BUTTON_ON if on is None else on):
        return rx.fragment()
    draft = CreativeState.draft
    texts_open = rx.cond(CreativeState.edit_mode, TEXT_EDIT_OPEN, "")
    why = rx.cond(S.entry_note == "", texts_open, S.entry_note)
    why = rx.cond(draft.viewing_previous_version, state.OLD_VERSION, why)
    off = why != ""
    button = rx.vstack(
        rx.button(
            rx.icon("scissors", size=T.ICON_SM),
            state.EDIT_VIDEO,
            type="button",
            variant="soft",
            size="3",
            min_height=T.TAP,
            class_name=rx.cond(off, "q-button-off", ""),
            aria_disabled=rx.cond(off, "true", "false"),
            aria_describedby=_ENTRY_NOTE_ID,
            on_click=rx.cond(off, rx.noop(), S.open_editor(draft.draft_id)),
        ),
        _note(rx.cond(off, why, state.EDIT_NOTE), id=_ENTRY_NOTE_ID),
        spacing="2",
        align_items="start",
        width="100%",
        margin_top="0.75rem",  # here and not in the box: with no button nothing is left
    )
    # its place while it is read: it must not push what he is about to touch
    place = rx.vstack(
        rx.box(height=T.TAP),
        _note(state.EDIT_NOTE),
        spacing="2",
        aria_hidden="true",
        visibility="hidden",
        width="100%",
        margin_top="0.75rem",
    )
    return rx.cond(
        _waiting_for_approval(),
        rx.box(
            rx.cond(
                S.entry_piece == draft.draft_id,
                button,
                rx.cond(S.entry_on & (S.entry_read != draft.draft_id), place),
            ),
            key=draft.draft_id,
            on_mount=S.load_entry(draft.draft_id),
            width="100%",
        ),
    )
