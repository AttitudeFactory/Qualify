"""What a Clip waiting for its avatars shows — on its «Por aprobar» card, on «Crear
publicación»'s result and on its own page (m-25112921, `clip_wait_state`). The words are
the server's (`clip_wait`'s `owner_text`, each failed avatar's), the state a `tone_badge` by
tone, the buttons the server offers.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import reflex as rx

from . import clip_avatar_vm as vm
from .clip_wait_state import (
    AVATAR_WAITING,
    REMOVE_ID_PREFIX,
    REMOVE_NOTE_ID_PREFIX,
    RETRY_ID_PREFIX,
    RETRY_NOTE_ID_PREFIX,
    STATE_ID_PREFIX,
    ClipWaitState,
)
from .gallery_state import GalleryState
from .ui import tokens as T
from .ui.primitives import tone_badge

S = ClipWaitState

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


def _state_badge(card: Any) -> rx.Component:
    return rx.match(
        card["tone"],
        ("warn", tone_badge(card["label"], "warn", icon="triangle-alert")),
        ("info", tone_badge(card["label"], "info", icon="clock")),
        ("ok", tone_badge(card["label"], "ok", icon="circle-check")),
        ("error", tone_badge(card["label"], "error", icon="circle-x")),
        tone_badge(card["label"], "neutral"),
    )


def _retry_button(row: Any, busy: Any) -> rx.Component:
    """«Intentar de nuevo»: soft accent while it can be tapped (it repeats per row, §10.20-3),
    soft and gray when it is off (cap spent / queue off) or running. Off it is
    `aria-disabled`, never `disabled`, so its reason stays reachable (`aria-describedby`);
    the tap does nothing and never calls the server — unless it is off only for the vistas
    previas (`retry_locked` False): then the tap reads them again."""
    off = (S.retry_off != "") | (S.busy_block != "")

    def button(**look: Any) -> rx.Component:
        return rx.button(
            rx.icon("refresh-cw", size=15),
            rx.cond(busy, vm.BUSY, vm.RETRY),
            id=RETRY_ID_PREFIX + row["block_id"],
            size="2",
            min_height="44px",
            aria_label=vm.RETRY_ARIA.format(name="") + row["name"],
            aria_disabled=rx.cond(off, "true", "false"),
            aria_busy=rx.cond(busy, "true", "false"),
            aria_describedby=RETRY_NOTE_ID_PREFIX + row["block_id"],
            # no confirmation window (D5): the cost is said beside it
            on_click=rx.cond(
                S.retry_locked | (S.busy_block != ""),
                rx.noop(),
                S.retry(row["clip_id"], row["block_id"]),
            ),
            **look,
        )

    return rx.cond(off, button(variant="soft", color_scheme="gray"), button(variant="soft"))


def _avatar_row(row: Any) -> rx.Component:
    """A failed avatar: its name, the server's words and its buttons (`actions`)."""
    busy = S.busy_block == row["block_id"]
    return rx.cond(
        row["state"] == "failed",
        rx.vstack(
            rx.text(row["name"], size="2", weight="medium"),
            rx.cond(row["text"] != "", rx.text(row["text"], size="2", color=T.TEXT_MUTED)),
            rx.flex(
                rx.cond(
                    row["retry"] == "1",
                    rx.flex(
                        _retry_button(row, busy),
                        rx.text(
                            S.retry_note,
                            id=RETRY_NOTE_ID_PREFIX + row["block_id"],
                            # as readable as the button's reason when it is off
                            size=rx.cond(S.retry_off != "", "2", "1"),
                            color=T.TEXT_MUTED,
                        ),
                        align="center",
                        gap="0.5rem",
                        wrap="wrap",
                        min_height="44px",
                    ),
                ),
                rx.cond(
                    row["remove"] == "1",
                    rx.flex(
                        rx.button(
                            rx.icon("trash-2", size=15),
                            rx.cond(busy, vm.BUSY, vm.REMOVE),
                            id=REMOVE_ID_PREFIX + row["block_id"],
                            size="2",
                            min_height="44px",
                            variant="soft",
                            color_scheme="gray",
                            aria_label=vm.REMOVE_ARIA.format(name="") + row["name"],
                            aria_describedby=REMOVE_NOTE_ID_PREFIX + row["block_id"],
                            aria_busy=rx.cond(busy, "true", "false"),
                            disabled=S.busy_block != "",
                            on_click=S.remove(row["clip_id"], row["block_id"]),
                        ),
                        rx.text(
                            row["remove_note"],
                            id=REMOVE_NOTE_ID_PREFIX + row["block_id"],
                            size="1",
                            color=T.TEXT_MUTED,
                        ),
                        align="center",
                        gap="0.5rem",
                        wrap="wrap",
                        min_height="44px",
                    ),
                ),
                gap="0.5rem",
                wrap="wrap",
                align="center",
            ),
            # the last refusal stays here (besides the toast) until the owner acts again
            rx.cond(
                S.refusals.contains(row["block_id"]),  # type: ignore[attr-defined]
                # no `role`: the live region already says it once
                rx.text(S.refusals[row["block_id"]], size="2"),
            ),
            spacing="1",
            width="100%",
            min_width="0",
            align_items="start",
        ),
    )


def clip_wait_box(post_id: Any) -> rx.Component:
    """The card's lines for a Clip with avatars ("" for any other card): its state, the
    server's words, until when it waits for the owner, and each failed avatar."""
    card = S.cards[post_id]
    return rx.cond(
        S.cards.contains(post_id),  # type: ignore[attr-defined]
        rx.vstack(
            rx.box(_state_badge(card), id=STATE_ID_PREFIX + post_id, tab_index=-1),
            rx.text(card["text"], size="2"),
            rx.cond(
                card["until"] != "",
                rx.text(card["until"], size="1", color=T.TEXT_MUTED),
            ),
            rx.foreach(
                S.blocks,
                lambda row: rx.cond(row["clip_id"] == post_id, _avatar_row(row)),
            ),
            spacing="2",
            width="100%",
            min_width="0",
            align_items="start",
            class_name="q-clip-wait",
        ),
    )


def avatar_needs_owner(clip_id: Any) -> Any:
    """An avatar failed: the Clip waits for its owner."""
    return S.cards.contains(clip_id) & (S.cards[clip_id]["state"] == "block_failed")  # type: ignore[attr-defined]


def avatar_waiting(clip_id: Any) -> Any:
    """The Clip waits for its avatars (being made, or one failed): it is not «en fila»."""
    state = S.cards[clip_id]["state"]
    making, failed = AVATAR_WAITING
    return S.cards.contains(clip_id) & ((state == making) | (state == failed))  # type: ignore[attr-defined]


def clip_wait_or(
    clip_id: Any,
    mixed: Any,
    otherwise: rx.Component,
    frame: Callable[[rx.Component], rx.Component],
) -> rx.Component:
    """On the screen of one Clip: its avatars' box (in `frame`) instead of the general
    wait (`otherwise`), never both. `mixed` (AI parts too): only while an avatar is what
    it waits for — «armando» would be false while its parts are still to be made."""
    return rx.cond(
        S.cards.contains(clip_id) & (~mixed | avatar_waiting(clip_id)),  # type: ignore[attr-defined]
        frame(clip_wait_box(clip_id)),
        otherwise,
    )


def clip_wait_one_watcher(clip_id: Any, waiting: Any) -> rx.Component:
    """The watch of the ONE Clip a screen shows, mounted only while it is being made and
    has avatars (`waiting`); it stops when it leaves or shows another."""
    return rx.cond(
        S.avatar_on & waiting,
        rx.fragment(
            rx.box(
                display="none",
                key=clip_id,
                on_mount=S.watch_clip(clip_id),
                on_unmount=S.leave,
            ),
            _announcer(),
        ),
    )


def _announcer() -> rx.Component:
    """The watch's one polite live region: the last change."""
    return rx.el.span(S.announcement, style=_SR_ONLY, aria_live="polite", role="status")


def clip_wait_watcher() -> rx.Component:
    """Starts the poll once the grid is read (and again after each read), stops it when
    the list leaves the screen; its one live region says the last change."""
    return rx.fragment(
        rx.cond(
            S.avatar_on & ~GalleryState.loading,  # both switches off: not mounted at all
            rx.box(display="none", on_mount=S.watch, on_unmount=S.leave),
        ),
        _announcer(),
    )


__all__ = [
    "avatar_needs_owner",
    "avatar_waiting",
    "clip_wait_box",
    "clip_wait_one_watcher",
    "clip_wait_or",
    "clip_wait_watcher",
]
