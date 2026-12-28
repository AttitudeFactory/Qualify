"""m-25367364: «Mejorar con IA» under a text of a Clip, one self-contained piece.

The screen gives it the field (which text: `target` + `element`, and its HTML id) and the
text it holds; its state's `_write` puts a chosen one back. It never writes anything else. Put it
right under the field. With `QUALIFY_CLIP_TEXT_AI` off it shows nothing. Designed for
360 px: one column, 44 px buttons."""

from __future__ import annotations

import json
from typing import Any

import reflex as rx
from reflex.event import passthrough_event_spec

from . import clip_text_ai_state as st
from . import clip_text_ai_vm as vm
from .creative_state import _scroll_field_into_view
from .ui import tokens as T
from .ui.primitives import callout, focus_field_script, loading_spinner, suggestion_card

WATCH_TAG = "QClipTextWatch"
#: Read by a screen reader, not seen (as `clip_parts_wait_view`).
_SR_ONLY = {
    "position": "absolute",
    "width": "1px",
    "height": "1px",
    "overflow": "hidden",
    "clip_path": "inset(50%)",
    "white_space": "nowrap",
}


class TextWatch(rx.Component):
    """Draws nothing; tells the state each time the field's text (or the field) changes."""

    tag = WATCH_TAG

    slot: rx.Var[str]
    text: rx.Var[str]
    on_text: rx.EventHandler[passthrough_event_spec(str, str)]

    def add_imports(self) -> dict[str, list[str]]:
        return {"react": ["useEffect"]}

    def add_custom_code(self) -> list[str]:
        return [
            f"const {WATCH_TAG} = ({{slot, text, onText}}) => {{\n"
            "  useEffect(() => { onText(slot, text); }, [slot, text]);\n"
            "  return null;\n"
            "};"
        ]


def _missing(lines: rx.Var) -> rx.Component:
    return rx.foreach(
        lines,
        lambda line: rx.hstack(
            rx.icon("triangle-alert", size=T.ICON_SM, flex_shrink="0", aria_hidden="true"),
            rx.text(line, size="2", min_width="0"),
            spacing="2",
            align="start",
            color=T.tone_color("warn", 11),
        ),
    )


def _quiet_button(label: str, icon: str, **props: Any) -> rx.Component:
    return rx.button(
        rx.icon(icon, size=T.ICON_SM, flex_shrink="0"),
        label,
        variant="ghost",
        color_scheme="gray",
        size="2",
        min_height=T.TAP,
        height="auto",
        white_space="normal",
        text_align="left",
        margin="0",
        type="button",
        **props,
    )


def _live_text(field_id: str) -> rx.Var[str]:
    """What the field holds at the tap, read in the browser: the state may be one typing
    pause behind."""
    element = f"document.getElementById({json.dumps(field_id)})"
    return rx.Var(_js_expr=f'({element}?.value ?? "")').to(str)


def clip_text_ai(
    state: type[st.ClipTextAiMixin],
    *,
    target: str,
    editor_key: rx.Var | str,
    element: rx.Var | str,
    text: rx.Var[str],
    field_id: str,
    saved: rx.Var | None = None,
    about: rx.Var | str = "",
    draft_id: rx.Var | str = "",
    product_id: rx.Var | str = "",
    seconds: rx.Var | float | None = None,
) -> rx.Component:
    """`target`: `avatar_script`, `on_screen` or `caption`. `editor_key`: the editing
    session or the Clip; `element`: the text's id inside it (`t1`, `a1`, `caption`).
    `text`: what the field holds now. `field_id`: the field's HTML id. `saved`: the stored
    text, when the screen saves by hand (says a chosen version is not saved yet).
    `seconds`: the block's fixed time (avatar) or how long the text shows (on screen)."""
    slot = rx.Var.create(f"{editor_key}:{target}:{element}").to(str)
    card = state.cards[slot]
    known = state.cards.contains(slot)
    blocked = state.business_block != ""
    video_capped = (
        state.capped_videos.contains(editor_key) if target == vm.CAPTION else rx.Var.create(False)
    )
    closed = blocked | card.capped | video_capped
    text = rx.Var.create(text).to(str)
    field_focus = rx.call_script(focus_field_script(field_id))
    live = _live_text(field_id)
    ask = state.ask(slot, field_id, target, live, about, draft_id, product_id, seconds)

    def version_card(version: rx.Var, index: rx.Var[int]) -> rx.Component:
        chosen = card.current.strip() == version.text.strip()
        return rx.el.div(
            suggestion_card(
                version.label,
                rx.text(version.text, white_space="pre-wrap", overflow_wrap="anywhere"),
                rx.cond(
                    version.seconds != "",
                    rx.text(version.seconds, size="1", color=T.TEXT_MUTED),
                ),
                rx.cond(
                    version.missing.length() > 0,
                    rx.vstack(
                        rx.text(vm.CHECK_LINE, size="2", weight="medium"),
                        _missing(version.missing),
                        spacing="1",
                        align_items="start",
                        margin_top="0.5rem",
                    ),
                ),
                use_label=rx.cond(chosen, vm.USED_LABEL, vm.USE_LABEL),
                on_use=[
                    state.choose(slot, index, live, "" if saved is None else saved),
                    _scroll_field_into_view(field_id),
                    field_focus,
                ],
                disabled=card.busy,
            ),
            role="group",
            aria_label=version.label,
            width="100%",
        )

    def restore() -> rx.Component:
        return rx.cond(
            card.used & (card.current != card.original),
            _quiet_button(
                vm.RESTORE_LABEL,
                "undo-2",
                on_click=[
                    state.undo(slot, live),
                    # in the editor the field may be out of sight (side panel)
                    *([] if target == vm.CAPTION else [_scroll_field_into_view(field_id)]),
                    field_focus,
                ],
                disabled=card.busy,
            ),
        )

    def close() -> rx.Component:
        return _quiet_button(
            vm.CLOSE_LABEL, "x", on_click=state.close(slot, field_id), disabled=card.busy
        )

    def trigger(loading: Any) -> rx.Component:
        return rx.button(
            rx.icon("sparkles", size=T.ICON_SM),
            rx.cond(text.strip() != "", vm.IMPROVE_LABEL, vm.WRITE_LABEL),
            id=st.trigger_id(field_id),
            variant="soft",
            size="2",
            min_height=T.TAP,
            type="button",
            loading=loading,
            on_click=ask,
        )

    def versions() -> rx.Component:
        return rx.vstack(
            rx.text(
                vm.PICK_TITLE,
                size="2",
                weight="medium",
                id=st.title_id(field_id),
                tab_index=-1,
            ),
            rx.foreach(card.versions, version_card),
            rx.cond(
                ~closed,
                _quiet_button(vm.AGAIN_LABEL, "refresh-cw", on_click=ask, disabled=card.busy),
            ),
            close(),
            spacing="3",
            width="100%",
            align_items="start",
        )

    def not_saved() -> rx.Component:
        if saved is None:
            return rx.fragment()
        return rx.cond(
            card.used & (card.saved == saved) & (text != saved),
            rx.text(vm.UNSAVED_LINE, size="2", weight="medium"),
        )

    body = rx.cond(
        known,
        rx.vstack(
            not_saved(),
            rx.cond(card.missing.length() > 0, _missing(card.missing)),
            restore(),
            rx.cond(
                card.versions.length() > 0,
                versions(),
                rx.cond(~closed, trigger(card.busy)),
            ),
            rx.cond(
                card.busy,
                rx.hstack(
                    loading_spinner("sm"),
                    rx.text(vm.THINKING, size="2", color=T.TEXT_MUTED),
                    spacing="2",
                    align="center",
                    aria_hidden="true",  # the live region below says it
                ),
            ),
            rx.cond(
                (card.error != "") & (card.error != state.business_block),
                callout(card.error, "warn", live=False),
            ),
            rx.cond(
                (card.left_text != "") & ~blocked & ~video_capped,
                rx.text(card.left_text, size="1", color=T.TEXT_MUTED),
            ),
            spacing="2",
            width="100%",
            align_items="start",
        ),
        rx.cond(~closed, trigger(False)),
    )
    return rx.el.div(
        rx.cond(
            state.enabled,
            rx.el.div(
                TextWatch.create(slot=slot, text=text, on_text=state.sync),
                body,
                rx.cond(blocked, callout(state.business_block, "warn", live=False)),
                rx.cond(
                    video_capped & ~blocked,
                    callout(vm.CAPTION_CAP_TEXT, "warn", live=False),
                ),
                # always in the page, so what it says later is read
                rx.el.span(
                    rx.cond(known, card.announcement, ""),
                    role="status",
                    style=_SR_ONLY,
                ),
                width="100%",
                position="relative",
            ),
        ),
        on_mount=state.load,
        width="100%",
        display=rx.cond(state.enabled, "block", "none"),
    )
