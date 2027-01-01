"""The logo's panel of «Arma tu video» (m-25454614), a self-contained component: it receives
its Vars and events and knows no state. The same one in the side panel («Agregar → Logo»)
and under the timeline when the logo is chosen: which logo (a radiogroup of cards, one tab
stop), its size and «Quitar logo». With no logo to choose, why, and where to upload one
(``upload_url``; ``keep_changes``: a screen that keeps its unsaved changes while he is away
says so, and `assets/leave-links.js` does not ask)."""

from __future__ import annotations

from typing import Any

import reflex as rx

from .. import clip_logo_vm as vm
from ..clip_texts_vm import POSITION_WORDS
from . import tokens as T
from .edit_preview import CoverWords, PreviewMove
from .primitives import (
    asset_script,
    button_link,
    callout,
    choice_card,
    choice_card_check,
    slider,
)

_CHOICES_ID = "clip-logo-choices"
_SIZE_ID = "clip-logo-size"
#: What the preview says of one thing over another, and of moving them.
COVER_WORDS = CoverWords(
    over_logo=vm.OVER_LOGO,
    over_text=vm.OVER_TEXT,
    range=vm.WHEN_RANGE,
    always=vm.WHEN_ALWAYS,
)


def preview_move(on_move: Any, chosen: rx.Var[str]) -> PreviewMove:
    """`edit_sequence_preview(move=…)` with the words of the texts and the logo."""
    return PreviewMove(
        on_move=on_move,
        chosen=chosen,
        logo_name=vm.TITLE,
        hint=vm.MOVE_HINT,
        wide=vm.WIDE_TEXT,
        wide_logo=vm.WIDE_LOGO,
        band=vm.WIDE_BAND,
        positions=POSITION_WORDS,
        tip=vm.TIP_IDLE,
        tip_picked=vm.TIP_PICKED,
    )


def _choice(
    row: rx.Var, on_choose: Any, base: rx.Var[str] | str, none_chosen: rx.Var, at: rx.Var
) -> rx.Component:
    chosen = row["chosen"] == "1"
    return choice_card(
        rx.vstack(
            rx.cond(
                row["view"] != "",
                rx.image(
                    src=base + row["view"].to(str),
                    alt="",
                    width="100%",
                    height="4rem",
                    object_fit="contain",
                ),
                rx.icon("image", size=T.ICON_MD, color=T.TEXT_FAINT),
            ),
            rx.text(row["label"], size="1", class_name="q-clamp-2"),
            spacing="2",
            align="center",
            width="100%",
        ),
        rx.cond(chosen, choice_card_check()),
        selected=chosen,
        on_select=on_choose(row["key"]),
        padding="0.75rem",
        tab_index=rx.cond(chosen | (none_chosen & (at == 0)), 0, -1),
        aria_label=row["label"],
    )


def logo_panel(
    *,
    choices: rx.Var,
    has_logo: rx.Var[bool],
    missing: rx.Var[bool],
    size: rx.Var[int],
    svg_only: rx.Var[bool],
    on_choose: Any,
    on_size: Any,
    on_remove: Any,
    on_check: Any,
    base: rx.Var[str] | str = "",
    upload_url: rx.Var[str] | str = vm.UPLOAD_URL,
    keep_changes: bool = False,
    unread: rx.Var[bool] | bool = False,
    on_retry: Any = None,
) -> rx.Component:
    """``choices``: `clip_logo_vm.choices` rows (``base`` before each ``view``);
    ``missing``: the one on the video is not in the brand any more; ``size``: % of the
    video's width; ``on_check``: asked once when there is no logo to choose; ``on_retry``:
    while ``unread``, reads them again instead of offering to upload one he may have."""
    pick = rx.vstack(
        rx.text(vm.CHOICES_LABEL, size="2", weight="medium", id=_CHOICES_ID),
        rx.grid(
            rx.foreach(
                choices, lambda row, at: _choice(row, on_choose, base, ~has_logo | missing, at)
            ),
            columns=rx.breakpoints(initial="2", sm="3"),
            spacing="2",
            width="100%",
            role="radiogroup",
            aria_labelledby=_CHOICES_ID,
            custom_attrs={"data-q-radiogroup": "clip-logo"},
        ),
        spacing="2",
        width="100%",
        align_items="start",
    )
    upload = button_link(
        rx.icon("upload", size=T.ICON_SM, aria_hidden="true"),
        vm.UPLOAD,
        href=upload_url,
        variant="surface",
        min_height=T.TAP,
        **({"custom_attrs": {"data-leave-keep": ""}} if keep_changes else {}),
    )
    if on_retry is not None:
        upload = rx.cond(
            unread,
            rx.button(
                rx.icon("refresh-cw", size=T.ICON_SM, aria_hidden="true"),
                vm.RETRY,
                type="button",
                variant="surface",
                min_height=T.TAP,
                on_click=on_retry,
            ),
            upload,
        )
    none = rx.vstack(
        rx.box(display="none", on_mount=on_check),
        rx.text(
            rx.cond(unread, vm.UNREAD, rx.cond(svg_only, vm.SVG_ONLY, vm.NO_LOGO)),
            size="2",
            role="status",
        ),
        upload,
        spacing="3",
        width="100%",
        align_items="start",
    )
    fields = rx.vstack(
        rx.el.div(
            rx.text(
                vm.SIZE_LABEL + ": ",
                rx.el.span(size, " %", class_name="q-nums"),
                size="2",
                weight="medium",
                id=_SIZE_ID,
            ),
            slider(
                # uncontrolled: a round trip of the server never pulls the thumb back, nor
                # loses keys pressed in a row; the release always lands where it stopped
                default_value=[size],
                min=vm.SIZE_MIN,
                max=vm.SIZE_MAX,
                step=1,
                on_change=on_size.throttle(80),
                on_value_commit=on_size,
                size="2",
                width="100%",
                aria_label=vm.SIZE_NAME,
            ),
            class_name="q-tl-panel__field",
            style={"width": "100%"},
        ),
        rx.button(
            rx.icon("trash-2", size=T.ICON_SM, aria_hidden="true"),
            vm.REMOVE,
            type="button",
            variant="surface",
            min_height=T.TAP,
            on_click=on_remove,
        ),
        spacing="5",
        width="100%",
        align_items="start",
    )
    return rx.vstack(
        rx.box(display="none", on_mount=rx.call_script(asset_script("choice-radio.js"))),
        rx.cond(missing, callout(vm.MISSING, "warn")),
        rx.cond(
            choices.length() > 0,
            rx.fragment(
                rx.text(rx.cond(has_logo, vm.HELP, vm.HELP_NONE), size="2", color=T.TEXT_MUTED),
                pick,
            ),
            none,
        ),
        rx.cond(has_logo, fields),
        spacing="4",
        width="100%",
        align_items="start",
    )


__all__ = ["COVER_WORDS", "logo_panel", "preview_move"]
