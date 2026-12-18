"""«Por aprobar»: what a Clip waiting for its avatars shows on its card (m-25112921,
`clip_wait_state`). The words are the server's (`clip_wait`'s `owner_text`, each failed
avatar's), the state a `tone_badge` by tone, the buttons the server offers.
"""

from __future__ import annotations

from typing import Any

import reflex as rx

from . import clip_avatar_vm as vm
from .clip_wait_state import CONFIRM_YES_ID, RETRY_ID_PREFIX, ClipWaitState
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
                    rx.button(
                        rx.icon("refresh-cw", size=15),
                        rx.cond(busy, vm.BUSY, vm.RETRY),
                        id=RETRY_ID_PREFIX + row["block_id"],
                        size="2",
                        min_height="44px",
                        # a try counts for today's cap — none left, it is off
                        disabled=(S.busy_block != "") | (S.day_left == 0),
                        # it asks first (P2): «Sí, intentar» is what charges
                        on_click=S.ask_retry(row["block_id"]),
                    ),
                ),
                rx.cond(
                    row["remove"] == "1",
                    rx.button(
                        rx.icon("trash-2", size=15),
                        rx.cond(busy, vm.BUSY, vm.REMOVE),
                        size="2",
                        min_height="44px",
                        variant="soft",
                        color_scheme="gray",
                        disabled=S.busy_block != "",
                        on_click=S.remove(row["clip_id"], row["block_id"]),
                    ),
                ),
                gap="0.5rem",
                wrap="wrap",
            ),
            rx.cond(
                S.confirm_block == row["block_id"],
                rx.vstack(
                    rx.text(S.retry_confirm, size="2", weight="medium", role="alert"),
                    rx.flex(
                        rx.button(
                            vm.RETRY_CONFIRM_YES,
                            id=CONFIRM_YES_ID,
                            size="2",
                            min_height="44px",
                            on_click=S.confirm_retry(row["clip_id"], row["block_id"]),
                        ),
                        rx.button(
                            vm.RETRY_CONFIRM_NO,
                            size="2",
                            min_height="44px",
                            variant="soft",
                            color_scheme="gray",
                            on_click=S.cancel_retry,
                        ),
                        gap="0.5rem",
                        wrap="wrap",
                    ),
                    spacing="2",
                    align_items="start",
                ),
            ),
            rx.cond(
                row["retry"] == "1",
                rx.text(S.retry_note, size="1", color=T.TEXT_MUTED),
            ),
            spacing="1",
            width="100%",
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
            _state_badge(card),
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
            align_items="start",
            class_name="q-clip-wait",
        ),
    )


def clip_wait_watcher() -> rx.Component:
    """Starts the poll once the grid is read (and again after each read), stops it when
    the list leaves the screen; its one live region says the last change."""
    return rx.fragment(
        rx.cond(
            S.avatar_on & ~GalleryState.loading,  # both switches off: not mounted at all
            rx.box(display="none", on_mount=S.watch, on_unmount=S.leave),
        ),
        rx.el.span(S.announcement, style=_SR_ONLY, aria_live="polite", role="status"),
    )


__all__ = ["clip_wait_box", "clip_wait_watcher"]
