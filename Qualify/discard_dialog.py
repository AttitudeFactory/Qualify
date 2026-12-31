"""m-25406906: «Descartar» as the gallery and the final-review panel ask and answer it."""

from __future__ import annotations

from typing import Any

import reflex as rx

from .ui import confirm_dialog

DISCARD_DONE = "Publicación descartada."
REJECT_DONE = "Publicación rechazada: no saldrá."
#: A notice that says seconds came back stays long enough to be read (ms).
SECONDS_NOTICE_MS = 8000


def seconds_notice(seconds: int) -> dict[str, int]:
    """The toast's own arguments: longer only when it says seconds."""
    return {"duration": SECONDS_NOTICE_MS} if seconds > 0 else {}


def rejected_text(seconds: int) -> str:
    """What «Tu semana» says after «No la quiero» (m-25460119)."""
    if seconds <= 0:
        return REJECT_DONE
    unit = "segundo" if seconds == 1 else "segundos"
    return f"{REJECT_DONE} Te devolvimos {seconds} {unit}."


def discard_done_text(seconds: int, earlier: int = 0) -> str:
    """What is said after a discard, with the seconds of video it gave back, or those
    that had all come back before it (m-25434896: none says only the first sentence)."""
    if seconds <= 0:
        # one second has no approved wording: only the first sentence
        return (
            f"{DISCARD_DONE} Sus {earlier} segundos ya habían vuelto."
            if earlier > 1
            else (DISCARD_DONE)
        )
    unit = "segundo" if seconds == 1 else "segundos"
    return f"{DISCARD_DONE} Te devolvimos {seconds} {unit}."


def freed_text(seconds: int) -> str:
    """What «Editar video» says after saving took something with a final waiting out of the
    video (m-25460119); "" when no second came back."""
    if seconds <= 0:
        return ""
    unit = "segundo" if seconds == 1 else "segundos"
    return f"Te devolvimos {seconds} {unit} de lo que quitaste."


#: An approved piece whose video final failed.
DISCARD_FAILED_FINAL_TEXT = (
    "se descarta y no se podrá publicar. Si en el video aún ves «Intentar de nuevo», puedes "
    "usarlo gratis en vez de descartarla."
)
#: Added for a video made of parts, whose discard gives back what has not come back.
DISCARD_PARTS_SECONDS_TEXT = (
    " Te devolvemos los segundos de video que usó y que aún no hayan vuelto."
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
    """The confirmation before a discard. The focus starts on «Cancelar»."""
    return confirm_dialog(
        "¿Descartar esta publicación?",
        description,
        confirm="Sí, descartar",
        on_confirm=on_confirm,
        tone="error",
        icon="circle-x",
        open=open_,
        on_open_change=on_open_change,
        **content_props,
    )
