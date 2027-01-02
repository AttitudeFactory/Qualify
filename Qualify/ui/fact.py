"""One labelled datum, stacked: `fact`."""

from __future__ import annotations

from typing import Any

import reflex as rx

from . import tokens as T

#: What an empty datum says; `ad_results_vm.UNAVAILABLE` ships the same words as a value.
NO_DATA = "Sin datos"


def fact(
    label: str | rx.Var[str],
    value: str | int | None | rx.Var[str] | rx.Var[str | None] | rx.Var[int],
    *,
    size: str = "2",
    **props: Any,
) -> rx.Component:
    """A small muted label with its value under it, for the facts of a review or a detail.
    ``size="3"`` makes the value stand out. None or "" says «Sin datos», muted; a 0 is a
    value.

    Use `kv` for label and value side by side, and `summary_row` for a datum the owner can
    change."""
    if isinstance(value, rx.Var):
        shown: str | rx.Var = rx.cond((value == None) | (value == ""), NO_DATA, value)  # noqa: E711
        color: str | rx.Var = rx.cond(shown == NO_DATA, T.TEXT_MUTED, "inherit")
    else:
        shown = NO_DATA if value is None or value == "" else value
        color = T.TEXT_MUTED if shown == NO_DATA else "inherit"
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
