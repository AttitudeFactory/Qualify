"""Small actions that sit next to content: copy a text, explain a figure (m-25464049)."""

from __future__ import annotations

from typing import Any

import reflex as rx

from . import tokens as T


def copy_button(
    text: rx.Var[str] | str,
    label: rx.Var[str] | str,
    copied: str,
    **props: Any,
) -> rx.Component:
    """Put `text` on the clipboard and say so with the toast `copied`, which is required.

    For any text the owner takes elsewhere (a caption, a script, a link). `props` override
    the look (`variant`, `size`, `color_scheme`, ...); it is soft, size 2 and 44 px tall."""
    style: dict[str, Any] = {"variant": "soft", "size": "2", "min_height": T.TAP, **props}
    icon_size = 16 if style["size"] == "3" else T.ICON_SM
    return rx.button(
        rx.icon("copy", size=icon_size),
        label,
        type="button",
        on_click=[rx.set_clipboard(text), rx.toast.success(copied)],
        **style,
    )


def help_popover(
    label: rx.Var[str] | str,
    text: rx.Var[str] | str,
    *,
    title: str = "¿Cómo lo contamos?",
) -> rx.Component:
    """A «?» with a short explanation of `label`, such as how a figure is counted.

    Opens with a tap or the keyboard and closes with Esc, never on hover (a phone has none).
    Not for long texts or anything needed to decide: write that on the screen."""
    return rx.popover.root(
        rx.popover.trigger(
            rx.icon_button(
                rx.icon("circle-help", size=T.ICON_MD),
                variant="ghost",
                color_scheme="gray",
                size="2",
                aria_label="Qué quiere decir " + label,
                min_width=T.TAP,
                min_height=T.TAP,
                # Radix draws a ghost icon button content-box (its padding outside the
                # minimum: 56 px) with negative margins. «&&» outranks its selector.
                style={"&&": {"boxSizing": "border-box", "margin": "0"}},
            ),
        ),
        rx.popover.content(
            rx.text(title, size="2", weight="bold"),
            rx.text(text, size="2", margin_top="0.25rem"),
            max_width="20rem",
        ),
    )
