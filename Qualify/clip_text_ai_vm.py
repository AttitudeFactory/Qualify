"""«Mejorar con IA» the words of a Clip (m-25367364), the pure half: the words of the card,
what one card holds and the free «which of your data is missing» lines. No Reflex, no
model call. The server contract is `qualify_api.creative.clip_text_ai`."""

from __future__ import annotations

import dataclasses
from collections.abc import Mapping, Sequence
from datetime import datetime, time, timedelta
from typing import Any, Final
from uuid import UUID, uuid5
from zoneinfo import ZoneInfo

from qualify_api.creative.clip_avatar import script_seconds
from qualify_api.creative.clip_text_ai import SUBJECT_DAILY_SUGGESTIONS
from qualify_api.creative.clip_text_data import (
    OwnerDatumKind,
    missing_owner_data,
)

AVATAR_SCRIPT: Final = "avatar_script"
ON_SCREEN: Final = "on_screen"
CAPTION: Final = "caption"

IMPROVE_LABEL: Final = "Mejorar con IA"
WRITE_LABEL: Final = "Escribir con IA"
USE_LABEL: Final = "Usar esta versión"
USED_LABEL: Final = "Ya está en tu texto"
AGAIN_LABEL: Final = "Otras versiones"
CLOSE_LABEL: Final = "Cerrar las versiones"
RESTORE_LABEL: Final = "Volver a mi texto"
THINKING: Final = "Preparando tus versiones…"
PICK_TITLE: Final = "Elige una versión"
CHECK_LINE: Final = "Revísala antes de usarla: puede faltar algo que escribiste."
STALE_TEXT: Final = "Cambiaste el texto mientras tanto. Toca «{button}» de nuevo."
#: Under the field while a chosen version waits for «Guardar cambios».
UNSAVED_LINE: Final = "Todavía no está guardada. Toca «Guardar cambios»."
#: The publication's own words: its cap is the video's, and its field is above the card.
CAPTION_CAP_TEXT: Final = (
    f"Ya usaste las {SUBJECT_DAILY_SUGGESTIONS} sugerencias de hoy para este video. "
    "Escríbelo tú o pide más mañana."
)
CAPTION_EMPTY_TEXT: Final = (
    "Escribe arriba, en una frase, de qué trata tu video y te proponemos el texto."
)

#: How long a suggested avatar script may last when the owner fixed no time (decision 1).
AVATAR_DEFAULT_SECONDS: Final = 15

APPROACH_LABELS: Final[Mapping[str, str]] = {
    "directo": "Directo",
    "cercano": "Cercano",
    "con_gancho": "Con gancho",
    "corto": "Más corto",
    "llamado": "Con llamado",
    "curioso": "Curioso",
    "directa": "Más directa",
    "descriptiva": "Con más detalles",
    "cercana": "Más cercana",
}
VERSION_FALLBACK: Final = "Versión"

_MISSING_LINES: Final[Mapping[OwnerDatumKind, str]] = {
    OwnerDatumKind.PRICE: "No incluye tu precio: {dato}.",
    OwnerDatumKind.PROMO: "No incluye tu promoción: «{dato}».",
    OwnerDatumKind.DATE: "No dice el día o la fecha: «{dato}».",
    OwnerDatumKind.SCHEDULE: "No dice el horario: «{dato}».",
}


@dataclasses.dataclass(frozen=True)
class Version:
    """One version on screen. `missing`: the owner's data it does not say, one line each
    (empty says nothing: the screen never states that all is there). `seconds`: how long it
    takes aloud, only for the avatar's script."""

    text: str = ""
    label: str = ""
    missing: list[str] = dataclasses.field(default_factory=list)
    seconds: str = ""


@dataclasses.dataclass(frozen=True)
class Card:
    """What the screen keeps for one text. `current`: the field as last seen. `original`:
    the text «Volver a mi texto» brings back (the one before any version was used). `facts`:
    the owner's latest own words, read for the missing data and sent to improve. `used`: the
    field's text came from a version (chosen, then maybe edited). `missing`: the lines for
    the field's text, only when `used`."""

    versions: list[Version] = dataclasses.field(default_factory=list)
    current: str = ""
    original: str = ""
    facts: str = ""
    about: str = ""
    used: bool = False
    #: The last version chosen: still not the owner's text after other versions arrive.
    chosen: str = ""
    #: The saved text when it was chosen: a save moves it and the «not saved» line goes.
    saved: str = ""
    missing: list[str] = dataclasses.field(default_factory=list)
    left_text: str = ""
    capped: bool = False
    busy: bool = False
    error: str = ""
    #: What the card's live region says.
    announcement: str = ""
    #: The request in flight; an answer with another token is not written.
    token: str = ""


def slot_of(editor_key: str, target: str, element: str) -> str:
    """One text of one editing session (element ids `t1`, `a1` repeat between Clips)."""
    return f"{editor_key}:{target}:{element}"


def subject_key(session: str, slot: str) -> UUID:
    return uuid5(UUID(session), slot)


def next_midnight(now: datetime, zone: ZoneInfo) -> float:
    """When the business's day ends (epoch seconds): the server counts its caps by it."""
    tomorrow = now.astimezone(zone).date() + timedelta(days=1)
    return datetime.combine(tomorrow, time.min, zone).timestamp()


def left_line(left: int) -> str:
    """How many times the owner may still ask today, for the publication's text."""
    if left <= 0:
        return ""
    return (
        f"Puedes pedir versiones {left} {'vez' if left == 1 else 'veces'} más hoy para este video."
    )


def ready_line(count: int) -> str:
    """What a screen reader hears when the versions arrive."""
    if count == 1:
        return "Lista: 1 versión para elegir"
    return f"Listo: {count} versiones para elegir"


def button_label(text: str) -> str:
    return IMPROVE_LABEL if text.strip() else WRITE_LABEL


def missing_lines(facts: str, about: str, version: str) -> list[str]:
    """The owner's data `version` does not say (free: no model call)."""
    return [
        _MISSING_LINES[datum.kind].format(dato=datum.text)
        for datum in missing_owner_data(facts, version, about=about)
    ]


def duration_line(text: str) -> str:
    seconds = script_seconds(text)
    return "Dura 1 segundo" if seconds == 1 else f"Dura unos {seconds} segundos"


def holds(text: str, versions: Sequence[Version]) -> bool:
    """Whether the field holds one of the versions, untouched."""
    return any(same_text(text, version.text) for version in versions)


def same_text(one: str, other: str) -> bool:
    """Whether two readings of a field are the same (a browser drops the CR of a line end)."""
    return one.replace("\r\n", "\n").strip() == other.replace("\r\n", "\n").strip()


def holds_ai(card: Card, text: str) -> bool:
    """Whether `text` is a version as it came: on screen, or the one chosen earlier."""
    return holds(text, card.versions) or bool(card.chosen) and same_text(text, card.chosen)


def versions_of(suggestion: Any, target: str, facts: str, about: str) -> list[Version]:
    """The cards of a `ClipTextSuggestion`, in the order the server gave them."""
    approaches = tuple(suggestion.approaches)
    out: list[Version] = []
    for index, text in enumerate(suggestion.texts[:3]):
        approach = approaches[index] if index < len(approaches) else ""
        out.append(
            Version(
                text=text,
                label=APPROACH_LABELS.get(approach, f"{VERSION_FALLBACK} {index + 1}"),
                missing=missing_lines(facts, about, text),
                seconds=duration_line(text) if target == AVATAR_SCRIPT else "",
            )
        )
    return out


def seen(card: Card, text: str) -> Card:
    """The field now holds `text` (typed, chosen or restored)."""
    missing = missing_lines(card.facts, card.about, text) if card.used and text.strip() else []
    return dataclasses.replace(card, current=text, missing=missing)


def rebased(card: Card, text: str, about: str) -> Card:
    """`text` is what the field holds now. When it is not a version as it came, it is what
    the owner wrote: the facts are read from it again. The text to go back to is the one
    before any version was used: retouching a version never replaces it."""
    if holds_ai(card, text):
        return dataclasses.replace(card, current=text, about=about)
    return dataclasses.replace(
        card,
        current=text,
        original=card.original if card.used else text,
        facts=text,
        about=about,
    )
