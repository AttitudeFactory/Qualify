"""What a reel card paints over its picture (RF-09, m-25119466): the badges in the top-left
corner and the network and the length on the bottom line. Kept apart from
`discover_reels.py` (the screen other stories of the epic change at the same time); the
card calls `cover_badges` and `cover_marks` inside `_reel_media`.

Card keys read (`reels_badges_vm.badge_fields`, `reels.reel_card`): `rising`,
`lift_figure`, `lift`, `top_rubro`, `network_label`, `seconds`.

Layout (Deivid's rules: never a cut badge, never one element alone on a split line):
the badges stack one per line in the top-left corner — side by side «En ascenso · x2,4»
and «Top 10 % de tu rubro» do not fit a 16 rem card — so the network mark that used to sit
top-right moves to the bottom line, next to the length: the top holds only what makes the
reel stand out, the bottom what it is.
"""

from __future__ import annotations

import reflex as rx


def _rising(reel: rx.Var[dict[str, str]]) -> rx.Component:
    """«En ascenso · x2,4» — the badge and its figure in one pill (the figure is the
    badge's own lift, so the two never disagree). Its full words are its tooltip and the
    «Detalles» row («Vistas sobre su media»)."""
    return rx.box(
        rx.icon("trending-up", size=12, class_name="q-dr-badge-icon--ok", aria_hidden="true"),
        rx.text(
            reel["rising"],
            rx.el.span(" · ", aria_hidden="true"),
            reel["lift_figure"],
            size="1",
            weight="bold",
        ),
        class_name="q-dr-badge",
        title=reel["lift"],
    )


def _top_rubro(reel: rx.Var[dict[str, str]]) -> rx.Component:
    return rx.box(
        rx.icon("award", size=12, class_name="q-dr-badge-icon--accent", aria_hidden="true"),
        rx.text(reel["top_rubro"], size="1", weight="bold"),
        class_name="q-dr-badge",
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


__all__ = ["cover_badges", "cover_marks"]
