"""m-25406906: «Descartar» as the gallery and the final-review panel ask and answer it."""

from __future__ import annotations

from typing import Any

import reflex as rx

from .ui import tokens as T

DISCARD_DONE = "Publicación descartada."


def discard_done_text(seconds: int) -> str:
    """What is said after a discard, with the seconds of video the ledger gave back
    (m-25434896: none on record says only the first sentence)."""
    if seconds <= 0:
        return DISCARD_DONE
    unit = "segundo" if seconds == 1 else "segundos"
    return f"{DISCARD_DONE} Te devolvimos {seconds} {unit}."


#: An approved piece whose video final failed.
DISCARD_FAILED_FINAL_TEXT = (
    "se descarta y no se podrá publicar. Si en el video aún ves «Intentar de nuevo», puedes "
    "usarlo gratis en vez de descartarla."
)
#: The server refused the discard because the piece changed since it was drawn.
DISCARD_CHANGED = "Esta publicación cambió y no se descartó. Mira cómo está ahora."
REVIEW_FAILED = "No se pudo completar. Abre la publicación y vuelve a intentarlo."


def discard_dialog(
    *,
    open_: rx.Var[bool],
    description: rx.Var | str,
    on_confirm: Any,
    on_open_change: Any,
    **content_props: Any,
) -> rx.Component:
    """The confirmation before a discard. The focus starts on «Volver»."""
    return rx.alert_dialog.root(
        rx.alert_dialog.content(
            rx.alert_dialog.title("¿Descartar esta publicación?"),
            rx.alert_dialog.description(description, size="2"),
            rx.flex(
                rx.alert_dialog.cancel(
                    rx.button(
                        rx.icon("arrow-left", size=15),
                        "Volver",
                        variant="soft",
                        color_scheme="gray",
                        size="2",
                        min_height=T.TAP,
                    ),
                ),
                rx.alert_dialog.action(
                    rx.button(
                        rx.icon("circle-x", size=15),
                        "Sí, descartar",
                        size="2",
                        min_height=T.TAP,
                        on_click=on_confirm,
                        **T.tone_scheme("error"),
                    ),
                ),
                justify="end",
                gap="0.75rem",
                margin_top="1.25rem",
            ),
            max_width=T.DIALOG_MAX,
            **content_props,
        ),
        open=open_,
        on_open_change=on_open_change,
    )
