"""What Claude left to confirm while it designed («Diseño libre»), for the owner to read before
they approve: «el pedido dice Coca-Cola, pero la foto muestra 7UP».

It writes that in its answer, outside the document, next to what it says of its own design («Qué
falla: el recorte…»), which is not for the owner. Only a paragraph whose opening words say that it
is to be confirmed with the client, or before publishing, is a warning. Nothing asks for those
words (the prompt is as the founder judged it), so a warning written in another way is lost.

It is model text that a client reads, so nobody rewrites it: the paragraph is shown whole, with
its {{keys}} said, or not at all. When it cannot be (`UNSHOWN`), the owner is told that there is
something to confirm, in our words. The same saved answers always give the same note.
"""

from __future__ import annotations

import re
from collections.abc import Iterator, Mapping, Sequence
from typing import Literal

from qualify_creative.layer_spec.text_rules import normalise

from qualify_api.creative.image_pipeline.free_page import APPROVED, PLACEHOLDER

NOTE_MAX = 360
#: there is a warning and its words are not for the owner
UNSHOWN: Literal[True] = True
Note = str | Literal[True] | None

_FENCED = re.compile(r"```.*?(?:```|\Z)", re.DOTALL)
_BULLET = re.compile(r"(?:[-*•]|\d+[.)])\s+")
#: what opens a paragraph, up to its colon. In a line of its own, the colon may be missing
_OPENING = re.compile(r"(?P<label>[^:]{3,80})(?::(?P<rest>.*))?")
_CONFIRM = r"(?:confirm|revis|verific|comprob)ar"
_CONFIRMS = r"(?:confirm|revis|verific|comprueb)(?:a|ar|e|en)"
_WITH = r"con (?:(?:el|la) )?(?:client[ea]|duen[oa]|negocio)"
_BEFORE = r"antes de publicar(?:la|lo)?"
#: without accents or capitals
_LABEL = re.compile(
    rf"(?:pendientes? )?(?:de|por|para|a) {_CONFIRM} (?:{_WITH}(?: {_BEFORE})?|{_BEFORE})"
    rf"|{_CONFIRMS}(?: esto)? (?:{_WITH}(?: {_BEFORE})?|{_BEFORE})"
    rf"|{_BEFORE},? {_CONFIRMS}(?: esto)?(?: {_WITH})?"
)
#: it says that there is nothing to confirm
_NOTHING = re.compile(
    rf"|(?:no hay )?nada(?: mas)?(?: (?:que|por|para) {_CONFIRM})?|ningun[oa]|no aplica"
    r"|(?:no hay|sin)(?: puntos| temas)? pendientes|todo (?:en orden|bien|correcto|claro|listo)"
    r"|todo (?:esta|es) (?:en orden|bien|correcto)"
    r"|todo coincide(?: con (?:el pedido|la foto|las fotos|los datos))?"
    rf"|{APPROVED}"
)
#: the only signs of a text that is shown: no markup, key, code or address fits in it
_PLAIN = re.compile(r"(?:[^\W_]|[ .,;:¿?¡!«»“”\"'()$%…–—-])+")
_NOT_PLAIN = re.compile(
    r"[^\W\d_]\.[^\W\d_]|\s\.\s*\w"  # a domain
    r"|\d(?:[ -]?\d){6,}"  # a telephone number
    r"|\b[a-z]+-[a-z]+\b"  # «font-size», but not «Coca-Cola»
    r"|\b(?:descripcion|direccion|numero|telefono)\b"  # without its accent it is a key
)
#: without accents or capitals: what is not said to the owner
_NOT_THEIRS = re.compile(
    # of the owner, to somebody else
    r"\b(?:client[ea]s?|duen[oa]s?|usuari[oa]s?|brief\w*"
    # an order to whoever reads, who is not the one it was written for
    r"|\w+(?:ame|enme|dime|ime|rme)|(?:pide|pidan?|pregunt[ae]|sube|suban?|manda|envi[ae]|cambia|"
    r"cambie|corrige|corrija|agrega|quita|usa|reemplaza|consulta|confirma|revisa|verifica|avisa)"
    r"(?:le|les|lo|la|los|las|nos)?"
    # the words of the trade, and of how this is made
    r"|html|css|svg|json|png|jpe?g|webp|hex|prompt\w*|tokens?|assets?|px|pixel\w*|div|canvas|"
    r"lienzo|layout|render\w*|placeholder\w*|border|radius|font|fonts|padding|margin|flex|grid|"
    r"javascript|script|haiku|claude|modelo|approved|clave|claves|campo|campos|variables?|"
    r"halo|recort\w+|contorno|contraste|tipografia\w*|opacidad|encuadre|jerarquia|titular\w*|"
    r"maquetacion|degradado|mascara|capas?|zona segura|area segura)\b"
)


def _opening(line: str) -> re.Match[str] | None:
    bullet = _BULLET.match(line)
    opening = _OPENING.fullmatch(line[bullet.end() :] if bullet else line)
    if opening is None or not _LABEL.fullmatch(normalise(opening["label"].strip("*_# "))):
        return None
    return opening


def _warnings(text: str) -> Iterator[tuple[list[str], bool]]:
    """The lines of each paragraph that is a warning, without what opens it, and whether the
    answer ends there: what follows, only the document, the approval or another warning."""
    lines = [line.strip() for line in _FENCED.sub("\n\n", text).splitlines()]
    for i, line in enumerate(lines):
        opening = _opening(line)
        if opening is None:
            continue
        first = re.sub(r"^(?:\*\*|__)", "", opening["rest"] or "").strip()
        rest = lines[i + 1 :]
        if not first or first.endswith(":"):  # what it announces comes after
            while rest and not rest[0]:
                rest = rest[1:]
        said = [first] if first else []
        while rest and rest[0] and not (_approves(rest[0]) or _opening(rest[0])):
            said.append(rest[0])
            rest = rest[1:]
        after = next((line for line in rest if line and not _approves(line)), "")
        yield said, not after or _opening(after) is not None


def _approves(line: str) -> bool:
    return line.lower().strip(" .`*") == APPROVED


def _note(said: list[str], ends: bool, facts: Mapping[str, str]) -> Note:
    # what comes after may be more of the same, or take it back
    if not ends or any(_BULLET.match(line) for line in said):
        return UNSHOWN
    if len(said) > 1 and _NOTHING.fullmatch(normalise(said[0]).strip(" .!")):
        return UNSHOWN
    text = PLACEHOLDER.sub(lambda key: facts.get(key[1], key[0]), " ".join(" ".join(said).split()))
    flat = normalise(text)
    if _NOTHING.fullmatch(flat.strip(" .!")):
        return None
    if (
        len(text) > NOTE_MAX
        or text.endswith(":")
        or not _PLAIN.fullmatch(text)
        or _NOT_PLAIN.search(text)
        or _NOT_THEIRS.search(flat)
    ):
        return UNSHOWN
    return text


def owner_note(text: str, facts: Mapping[str, str]) -> Note:
    """What the answer leaves to confirm: the paragraph, `UNSHOWN`, or None when there is none."""
    notes = [note for warning in _warnings(text) if (note := _note(*warning, facts))]
    if len(notes) > 1:  # none of them says it all
        return UNSHOWN
    return notes[0] if notes else None


def note_of_the_piece(answers: Sequence[str], facts: Mapping[str, str]) -> Note:
    """One note for the piece. `answers`: only the ones about the image that is kept, the one that
    designed it and then the ones that approve it. The latest that warns."""
    return next((note for text in reversed(answers) if (note := owner_note(text, facts))), None)


__all__ = ["NOTE_MAX", "UNSHOWN", "Note", "note_of_the_piece", "owner_note"]
