"""What Claude left to confirm while it designed («Diseño libre»), for the owner to read before
they approve: «el pedido dice Coca-Cola, pero la foto muestra 7UP».

It writes that in its answer, outside the document, next to what it says of its own design («Qué
falla: el recorte…»), which is not for the owner. The two are told apart by the words that open the
paragraph: only one that says that it is to be confirmed, checked before publishing, or for the
client, is a warning. Nothing asks for those words (the prompt is as the founder judged it), so a
warning written in another way is lost, as all of them were. Nobody is asked to read it: the same
saved answer always gives the same text.

It is model text that a client reads: without marks, HTML, keys or words of the trade, and short.
A sentence with something that cannot be cleaned is dropped whole.
"""

from __future__ import annotations

import re
from collections.abc import Mapping

from qualify_creative.layer_spec.text_rules import normalise

from qualify_api.creative.image_pipeline.free_page import APPROVED, PLACEHOLDER

NOTE_MAX = 360

_FENCED = re.compile(r"```.*?(?:```|\Z)", re.DOTALL)
#: what opens a paragraph, up to its colon: «**Por confirmar con el cliente:** …»
_OPENING = re.compile(r"^(?P<bullet>[-*•]\s+|\d+[.)]\s+)?(?P<label>[^:]{3,70}):(?P<rest>.*)$")
_THEIRS = r"(?:(?:el|la|los) )?(?:client\w+|duen\w+|negocio)"
_BEFORE = r"antes de (?:publicar|aprobar)(?:la|lo)?"
#: who the paragraph talks to, without accents or capitals
_FOR_THE_OWNER = re.compile(
    rf"(?:(?:pendientes? )?(?:de|por|para|a) (?:confirmar|revisar|verificar)"
    rf"(?: (?:con|por) {_THEIRS})?(?: {_BEFORE})?"
    rf"|(?:revis|confirm|verific|comprueb)\w+(?: esto)?(?: con {_THEIRS}| {_BEFORE})+"
    rf"|{_BEFORE}(?:,? (?:revis|confirm|verific)\w+(?: esto)?)?"
    rf"|(?:aviso|nota|pregunta|duda|ojo|atencion|advertencia)s?(?: importante)? "
    rf"(?:para|al?|con) {_THEIRS})"
)
_MARKS = re.compile(r"\*+|__|`+|^#+\s*")
_LINK = re.compile(r"\[([^\]]*)\]\([^)]*\)")
#: a sentence with one of these is about how the image was made, or cannot be shown
_NOT_FOR_THEM = re.compile(
    r"[<>{}\[\]|\\@]|https?:|www\.|\b(?:html|css|svg|json|png|jpe?g|webp|hex|prompt|tokens?|assets?|"
    r"px|pixel\w*|z-index|clip-path|div|canvas|lienzo|layout|render\w*|zona segura|placeholder\w*|"
    r"haiku|claude|approved)\b|#[0-9a-f]{3,8}\b",
    re.IGNORECASE,
)
_SENTENCE = re.compile(r"(?<=[.!?…])\s+(?=[«“\"¿¡(]?[A-ZÁÉÍÓÚÑ0-9])")
#: the model speaks of the owner to somebody else, and here it is the owner who reads
_TO_THEM = (
    (re.compile(r"^(?:(?:el|la) client[ea] )?pid(?:e|ió)\b", re.IGNORECASE), "Pediste"),
    (re.compile(r"\b(?:el|la) client[ea] (?:pide|pidió)\b", re.IGNORECASE), "pediste"),
    (re.compile(r"\bel pedido\b(?= (?:dice|menciona|pide|habla|nombra))"), "tu pedido"),
    (re.compile(r"\bEl pedido\b(?= (?:dice|menciona|pide|habla|nombra))"), "Tu pedido"),
    (re.compile(r"\benvíame\b"), "sube"),
    (re.compile(r"\bEnvíame\b"), "Sube"),
)


def _paragraph(text: str) -> str:
    """The first one for the owner, without what opens it."""
    lines = [line.strip() for line in _FENCED.sub("\n\n", text).splitlines()]
    for i, line in enumerate(lines):
        opening = _OPENING.match(line[:1] + _MARKS.sub("", line[1:]) if line[:2] == "* " else line)
        if opening is None:
            opening = _OPENING.match(_MARKS.sub("", line))
        if opening is None:
            continue
        label = " ".join(normalise(_MARKS.sub("", opening["label"])).split())
        if not _FOR_THE_OWNER.fullmatch(label):
            continue
        said = [_MARKS.sub("", opening["rest"]).strip()]
        rest = lines[i + 1 :]
        if not said[0]:  # what it announces is the list or the paragraph that follows
            while rest and not rest[0]:
                rest = rest[1:]
        for following in rest:
            bullet = re.match(r"(?:[-*•]|\d+[.)])\s+", following)
            if not following or (said[0] and bullet) or following.lower() == APPROVED:
                break
            said.append(following[bullet.end() :] if bullet else following)
        return "\n".join(filter(None, said))
    return ""


def owner_note(text: str, facts: Mapping[str, str]) -> str:
    """What the answer leaves for the owner to confirm, as they may read it. "" when nothing."""
    kept: list[str] = []
    for line in _paragraph(text).splitlines():
        line = _MARKS.sub("", _LINK.sub(r"\1", line))
        line = PLACEHOLDER.sub(lambda key: facts.get(key[1], key[0]), line)
        for sentence in _SENTENCE.split(" ".join(line.split())):
            if not any(c.isalpha() for c in sentence) or _NOT_FOR_THEM.search(sentence):
                continue
            for said, then in _TO_THEM:
                sentence = said.sub(then, sentence)
            sentence = sentence[0].upper() + sentence[1:]
            kept.append(sentence if sentence[-1] in ".!?…»”)" else sentence.rstrip(" ,;:") + ".")
    return _short(kept)


def _short(sentences: list[str]) -> str:
    """The first sentences that fit; of one that is too long, its first words."""
    said = ""
    for sentence in sentences:
        longer = f"{said} {sentence}".strip()
        if len(longer) > NOTE_MAX:
            break
        said = longer
    if said or not sentences:
        return said
    cut = sentences[0][: NOTE_MAX - 1]
    return cut[: cut.rfind(" ")].rstrip(" ,;:.") + "…"


def note_of_the_piece(answers: Mapping[int, str], first: int, facts: Mapping[str, str]) -> str:
    """One note for the piece: of the answer `first`, and else of the latest one that has it. The
    order and the photos are the same in every round, so a warning about them that
    the last answer does not repeat still stands."""
    for number in dict.fromkeys([first, *sorted(answers, reverse=True)]):
        if note := owner_note(answers.get(number, ""), facts):
            return note
    return ""


__all__ = ["NOTE_MAX", "note_of_the_piece", "owner_note"]
