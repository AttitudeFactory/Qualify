"""«Mejorar con IA» the words of a Clip (m-25367364), the pure half: the words of the card,
what one card holds and the free «which of your data is missing» lines. No Reflex, no
model call. The server contract is `qualify_api.creative.clip_text_ai`."""

from __future__ import annotations

import dataclasses
import unicodedata
from collections.abc import Mapping, Sequence
from datetime import datetime, time, timedelta
from typing import Any, Final
from uuid import UUID, uuid5
from zoneinfo import ZoneInfo

from qualify_api.creative.clip_avatar import script_seconds
from qualify_api.creative.clip_text_ai import SUBJECT_DAILY_SUGGESTIONS
from qualify_api.creative.clip_text_data import (
    Found,
    OwnerDatum,
    OwnerDatumKind,
    missing_owner_data,
    read_data,
    says,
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

#: «Escribir con IA» with nothing to write from, on the editor's two texts.
EDITOR_EMPTY_TEXT: Final = (
    "Escribe arriba, en una frase, qué quieres decir y te proponemos el texto."
)

#: How long a suggested avatar script may last when the owner fixed no time (decision 1).
AVATAR_DEFAULT_SECONDS: Final = 15

APPROACH_LABELS: Final[Mapping[str, str]] = {
    "directo": "Más directa",
    "cercano": "Más cercana",
    "con_gancho": "Más llamativa",
    "corto": "Más corta",
    "llamado": "Invita a comprar o escribir",
    "curioso": "Despierta curiosidad",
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
    what the missing data is read from (the owner's words and the data a retouch kept).
    `used`: the field's text came from a version (chosen, then maybe edited). `missing`: the
    lines for the field's text, only when `used`."""

    versions: list[Version] = dataclasses.field(default_factory=list)
    current: str = ""
    original: str = ""
    facts: str = ""
    about: str = ""
    used: bool = False
    #: The last version chosen: still not the owner's text after other versions arrive.
    chosen: str = ""
    #: The owner's latest own words exactly, with nothing added: what is sent to improve.
    own: str = ""
    #: What the field held right before the card last wrote it (a second tap sends it).
    before: str | None = None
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
    #: Its text was removed while a request was in flight: the answer is not shown.
    gone: bool = False
    #: Provenance of the versions on screen (one tap).
    prompt_version: str = ""
    model_id: str = ""


#: What a text of the editor keeps of the version it came from (strings only): the version
#: as chosen, its prompt and model, and the owner's words the «missing» lines are read from.
#: The mark is only reported while the text IS that version; the words are only for those
#: lines, never for the model.
MARK_KEYS: Final = ("ai_text", "ai_prompt", "ai_model", "ai_facts", "ai_about")


def marked(entry: Mapping[str, Any], version: str, card: Card) -> dict[str, Any]:
    """`entry` after `version` of `card` was put in its field."""
    return {
        **entry,
        "ai_text": version,
        "ai_prompt": card.prompt_version,
        "ai_model": card.model_id,
        "ai_facts": card.facts,
        "ai_about": card.about,
    }


def unmarked(entry: Mapping[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in entry.items() if key not in MARK_KEYS}


def provenance(entry: Mapping[str, Any], text: str) -> tuple[str, str] | None:
    """`(prompt_version, model_id)` while `text` is the version as it came; once the owner
    changed it, None: what is made is theirs."""
    version = str(entry.get("ai_text") or "")
    if not version or not same_text(text, version):
        return None
    return str(entry.get("ai_prompt") or ""), str(entry.get("ai_model") or "")


def _lost(entry: Mapping[str, Any], text: str, said: Sequence[str]) -> list[OwnerDatum]:
    """The owner's data behind a text that came from a version which neither it nor any of
    `said` (the other words of the video) says."""
    version = str(entry.get("ai_text") or "")
    if not version or not text.strip():
        return []
    facts = str(entry.get("ai_facts") or "")
    if not same_text(text, version):
        facts = kept_facts(facts, text)
    about = str(entry.get("ai_about") or "")
    lost = list(missing_owner_data(facts, text, about=about))
    for other in said:
        elsewhere = set(missing_owner_data(facts, other, about=about))
        lost = [datum for datum in lost if datum in elsewhere]
    return lost


def summary_missing(
    made: Sequence[tuple[Mapping[str, Any], str]], said: Sequence[str]
) -> list[list[str]]:
    """For each `(entry, text)` of the video, its «missing» lines before «Crear»: only the
    data no script nor on-screen text says (`said`), each once, on the first that lost it."""
    told: list[Found] = []
    seen: set[OwnerDatum] = set()
    out: list[list[str]] = []
    for entry, text in made:
        lines: list[str] = []
        for datum in _lost(entry, text, said):
            read = read_data(datum.text)
            if datum in seen or read and all(says(found, told) for found in read):
                continue
            seen.add(datum)
            told.extend(read)
            lines.append(_MISSING_LINES[datum.kind].format(dato=datum.text))
        out.append(lines)
    return out


def summary_value(lines: Sequence[str], text: str = "") -> str:
    """A summary row: the missing data and what the owner may do. `text`: the on-screen
    text it is about (a script is named by its row)."""
    said = f"Dice «{text}». " if text else ""
    pronoun = "lo" if len(lines) == 1 else "los"
    return (
        f"{said}{' '.join(lines)} "
        f"Puedes crear tu video así o tocar «Cambiar» para agregar{pronoun}."
    )


def restarted(card: Card) -> Card:
    """The card of a place whose text or avatar is gone or new: only what was counted of
    the day's cap stays with the place."""
    return Card(
        capped=card.capped,
        left_text=card.left_text,
        error=card.error if card.capped else "",
    )


def slot_of(editor_key: str, target: str, element: str) -> str:
    """One text of one editing session (element ids `t1`, `a1` repeat between Clips)."""
    return f"{editor_key}:{target}:{element}"


def subject_key(session: str, slot: str) -> UUID:
    return uuid5(UUID(session), slot)


def next_midnight(now: datetime, zone: ZoneInfo) -> float:
    """When the business's day ends (epoch seconds): the server counts its caps by it."""
    tomorrow = now.astimezone(zone).date() + timedelta(days=1)
    return datetime.combine(tomorrow, time.min, zone).timestamp()


def left_line(left: int, where: str = " para este video") -> str:
    """How many times the owner may still ask today: for the publication's text, for one
    text of the editor (`where` " para este texto") or for the business (`where` "")."""
    if left <= 0:
        return ""
    return f"Puedes pedir versiones {left} {'vez' if left == 1 else 'veces'} más hoy{where}."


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


def _as_written(text: str, datum: Found) -> str:
    """The owner's own characters that write `datum`, with as many of their words before it
    as it takes to be read the same alone («a las 6», not just «6»)."""
    start = datum.start
    while True:
        fragment = text[start : datum.end].strip()
        if says(datum, read_data(fragment)) or start == 0:
            return fragment
        head = text[:start].rstrip()
        start = max(head.rfind(" "), head.rfind("\n")) + 1


def kept_facts(facts: str, text: str) -> str:
    """The owner's words after retouching a version: `text`, and from the earlier `facts` the
    data of each kind (price, deal, date, hour) that `text` says nothing about, as they wrote
    them. Only for the «missing» lines: it is never sent to the model."""
    facts = unicodedata.normalize("NFC", facts)
    said = {datum.kind for datum in read_data(unicodedata.normalize("NFC", text))}
    kept = [_as_written(facts, datum) for datum in read_data(facts) if datum.kind not in said]
    tail = "\n".join(dict.fromkeys(kept))
    if not tail:
        return text
    return f"{text}\n{tail}"


def _emptied(card: Card, text: str) -> Card:
    """A field emptied after a version starts from nothing: what is typed next is theirs."""
    if card.used and not text.strip():
        return dataclasses.replace(card, used=False, chosen="")
    return card


def _facts_of(card: Card, text: str) -> str:
    """The owner's words behind `text`, the field's content."""
    if holds_ai(card, text):
        return card.facts
    return kept_facts(card.facts, text) if card.used else text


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
    card = _emptied(card, text)
    missing = missing_lines(_facts_of(card, text), card.about, text) if card.used else []
    return dataclasses.replace(card, current=text, missing=missing)


def rebased(card: Card, text: str, about: str) -> Card:
    """`text` is what the field holds now. When it is not a version as it came, it is what
    the owner wrote: the facts are read from it again (a retouched version keeps the data it
    says nothing about). The text to go back to is the one before any version was used:
    retouching a version never replaces it."""
    card = _emptied(card, text)
    if holds_ai(card, text):
        return dataclasses.replace(card, current=text, about=about)
    return dataclasses.replace(
        card,
        current=text,
        original=card.original if card.used else text,
        facts=_facts_of(card, text),
        own=text,
        about=about,
    )
