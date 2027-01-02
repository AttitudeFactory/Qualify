"""Overview pieces: a list that is a table or cards, and how far along a total is
(m-25464048).

`table_or_cards` and `card_line` show the same rows as a table on a wide screen and as
cards on a phone. `progress_total` says «this much of that total is done» with a name, a
count and a bar; for a blocking wait use `progress_panel` in `primitives` instead."""

from __future__ import annotations

import reflex as rx

from . import tokens as T

# m-24842998 (N12): on a phone no table slides sideways. The same rows render twice —
# a `rx.table` from `md` up and one `card` per row below it — and CSS shows one.
_DESKTOP_ONLY = rx.breakpoints(initial="none", md="block")
_PHONE_ONLY = rx.breakpoints(initial="flex", md="none")


def table_or_cards(table: rx.Component, cards: rx.Component) -> rx.Component:
    """`table` on a wide screen, `cards` (a `vstack` of `card`s) on a phone."""
    return rx.fragment(
        rx.box(table, display=_DESKTOP_ONLY, width="100%"),
        rx.flex(cards, display=_PHONE_ONLY, direction="column", width="100%"),
    )


def card_line(*parts: rx.Component) -> rx.Component:
    """One wrapped line of a phone card: «Enviada · 120 la leyeron de 128 · ≈ USD 3,00»."""
    return rx.hstack(*parts, spacing="2", align="center", wrap="wrap", width="100%")


def progress_total(
    label: str | rx.Var[str],
    count: str | rx.Var[str],
    value: int | rx.Var[int],
    *,
    size: str = "3",
    weight: str = "bold",
    value_text: str | rx.Var[str] | None = None,
) -> rx.Component:
    """How far along a total is: `label` on the left, `count` on the right and a bar.

    Use it for progress the owner reads while the screen stays usable («2 de 4 listos para
    aprobar»). For a blocking wait use `progress_panel` (`primitives`).

    `value` is 0–100; at 100 the bar stays, full and in the same colour. `size` and `weight`
    are the label's. The bar is named by `label` and a screen reader reads `value_text` (by
    default `count`) instead of Radix's percentage. An empty `count` draws no count: pass
    `value_text` then, so there is still something to read.
    """
    return rx.vstack(
        rx.hstack(
            rx.text(label, size=size, weight=weight, min_width="0", overflow_wrap="anywhere"),
            rx.cond(
                rx.Var.create(count) != "",
                rx.text(
                    count,
                    size="2",
                    color=T.TEXT_MUTED,
                    class_name="q-nums",
                    min_width="0",
                    overflow_wrap="anywhere",
                    # keeps to the right when a long name pushes it to its own line
                    margin_left="auto",
                ),
            ),
            width="100%",
            align="baseline",
            spacing="2",
            wrap="wrap",
        ),
        rx.progress(
            value=value,
            max=100,
            size="3",  # 8 px
            width="100%",
            aria_label=label,
            custom_attrs={"aria-valuetext": count if value_text is None else value_text},
        ),
        spacing="2",
        width="100%",
        align_items="start",
    )
