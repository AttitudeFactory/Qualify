"""One labelled datum, stacked: `fact`."""

from __future__ import annotations

from typing import Any

import reflex as rx

from ..ad_results_vm import UNAVAILABLE
from . import tokens as T


def fact(
    label: str | rx.Var[str],
    value: str | rx.Var[str] | rx.Var[str | None],
    *,
    size: str = "2",
    **props: Any,
) -> rx.Component:
    """A small muted label with its value under it, for the facts of a review or a detail.
    ``size="3"`` makes the value stand out. An empty value says «Sin datos», muted.

    Use `kv` for label and value side by side, and `summary_row` for a datum the owner can
    change."""
    if isinstance(value, rx.Var):
        shown: str | rx.Var = rx.cond(value, value, UNAVAILABLE)
        color: str | rx.Var = rx.cond(shown == UNAVAILABLE, T.TEXT_MUTED, "inherit")
    else:
        shown = value or UNAVAILABLE
        color = T.TEXT_MUTED if shown == UNAVAILABLE else "inherit"
    weight = {"weight": "medium"} if size == "3" else {}
    return rx.vstack(
        rx.text(label, size="1", color=T.TEXT_MUTED),
        rx.text(
            shown,
            size=size,
            color=color,
            overflow_wrap="anywhere",
            white_space="pre-wrap",
            **weight,
        ),
        **{
            "spacing": "1",
            "align_items": "start",
            "min_width": "0",
            "width": "100%",
            **props,
        },
    )
