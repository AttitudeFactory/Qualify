"""What a reel card paints over its picture (RF-09, m-25119466): the badges in the top-left
corner and the network and the length on the bottom line. Kept apart from
`discover_reels.py` (the screen other stories of the epic change at the same time); the
card calls `cover_badges` and `cover_marks` inside `_reel_media`. While the reel plays,
`cover_badges` stays over our own `<video>`, and over the network's embed nothing does:
`playing_line` puts the badges, the network and the length under it.

Card keys read (`reels_badges_vm.badge_fields`, `reels.reel_card`): `rising`,
`lift_views`, `lift`, `top_rubro`, `network_label`, `seconds`.

Layout (Deivid's rules: never a cut badge, never one element alone on a split line):
the badges stack one per line in the top-left corner — side by side «En ascenso · x2,4 vistas»
and «Top 10 % de tu rubro» do not fit a 16 rem card — so the network mark that used to sit
top-right moves to the bottom line, next to the length: the top holds only what makes the
reel stand out, the bottom what it is.
"""

from __future__ import annotations

import reflex as rx

from . import reels_badges_vm
from .ui import tokens as T

#: The pills are solid colour (Deivid, 2026-11-27): an opaque light step of the family with
#: its step 12 for text and icon, the same in both themes. Radix scopes its scales by the
#: `light` class, so the pill always reads the light scale — over a photo, a dark theme's
#: dark step would be just another dark pill.
_PILL = "q-dr-badge light"


def _rising(reel: rx.Var[dict[str, str]]) -> rx.Component:
    """«En ascenso · x2,4 vistas» — the badge and its figure in one green pill (the figure
    is the badge's own lift, so the two never disagree). Its full words are its tooltip
    and the «Detalles» row («Vistas frente a lo normal de la cuenta»). The figure is its
    own span: with large text, where the pill would not fit the card, CSS hides it and
    the pill says only «En ascenso» (the figure stays in «Detalles»)."""
    return rx.box(
        rx.icon("trending-up", size=12, class_name="q-dr-badge-icon", aria_hidden="true"),
        rx.text(
            reel["rising"],
            rx.el.span(
                rx.el.span(" · ", aria_hidden="true"),
                reel["lift_views"],
                class_name="q-dr-badge-figure",
            ),
            size="1",
            weight="bold",
        ),
        class_name=f"{_PILL} q-dr-badge--ok",
        title=reel["lift"],
    )


def _top_rubro(reel: rx.Var[dict[str, str]]) -> rx.Component:
    """«Top 10 % de tu rubro» — the gold pill, under the green one; its `title` says what
    it means (the same words as its «Detalles» row)."""
    return rx.box(
        rx.icon("award", size=12, class_name="q-dr-badge-icon", aria_hidden="true"),
        rx.text(reel["top_rubro"], size="1", weight="bold"),
        class_name=f"{_PILL} q-dr-badge--gold",
        title=reels_badges_vm.TOP_WORDS,
    )


def cover_badges(reel: rx.Var[dict[str, str]]) -> rx.Component:
    """The reel's badges, «En ascenso» first; nothing at all when it earned none."""
    return rx.cond(
        (reel["rising"] != "") | (reel["top_rubro"] != ""),
        rx.box(
            rx.cond(reel["rising"] != "", _rising(reel)),
            rx.cond(reel["top_rubro"] != "", _top_rubro(reel)),
            class_name="q-dr-badges",
        ),
    )


def cover_marks(reel: rx.Var[dict[str, str]]) -> rx.Component:
    """The bottom line: the network on the left, the length (when known) on the right."""
    return rx.box(
        rx.box(
            rx.text(reel["network_label"], size="1", weight="medium"),
            class_name="q-cr-mark",
        ),
        rx.cond(
            reel["seconds"] != "",
            rx.box(
                rx.text(reel["seconds"], size="1", weight="medium"),
                class_name="q-cr-mark",
            ),
        ),
        class_name="q-dr-marks",
    )


def playing_line(reel: rx.Var[dict[str, str]]) -> rx.Component:
    """While the reel plays in its place (Deivid, 2026-11-30): the player replaces the
    cover, and nothing may sit over it (it would cover TikTok's header), so the badges and
    the network and the length move to a line under the video — the pills first, as one
    group (they wrap together, never one pill apart from the other), then «TikTok · 130 s».
    Closing the video brings the cover, and the badges, back."""
    return rx.box(
        rx.cond(
            (reel["rising"] != "") | (reel["top_rubro"] != ""),
            rx.box(
                rx.cond(reel["rising"] != "", _rising(reel)),
                rx.cond(reel["top_rubro"] != "", _top_rubro(reel)),
                class_name="q-dr-playing-badges",
            ),
        ),
        rx.text(
            reel["network_label"],
            rx.cond(
                reel["seconds"] != "",
                rx.el.span(rx.el.span(" · ", aria_hidden="true"), reel["seconds"]),
            ),
            size="1",
            weight="medium",
            color=T.TEXT_MUTED,
            class_name="q-dr-playing-meta",
        ),
        class_name="q-dr-playing-line",
    )


__all__ = ["cover_badges", "cover_marks", "playing_line"]
