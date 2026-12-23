"""What a line break of the owner's is, when what they typed goes on one line (m-25042550).

Mostly the end of an item: «una linterna⏎repelente» are two things. After a word that ends no
sentence it is only where the line had no more room: «Hoy no⏎abrimos» is «Hoy no abrimos», and a
comma there says the opposite. Sometimes both can be read and they are different facts: «Hoy no⏎
abrimos mañana». Then nobody chooses for the owner: the text is not printed, and they read it in
the notice (`style_units`). Only a closed list of words, whole and in any case."""

from __future__ import annotations

import re

from qualify_creative.layer_spec.text_rules import normalise

#: the line goes on; what comes next is another thing; it can be both
GOES_ON, IS_OVER, IN_DOUBT = " ", ", ", "\n"

#: a mark of the owner's that already says how the line ends
MARKED = re.compile(r"[.!?…:;,][\"»”)]*$")
_WORD = re.compile(r"[^\W_]+")
#: the last word of a line, and what is after it that is no mark («Hoy no 😢»)
_LAST = re.compile(r"([^\W\d_]+)([^\w]*)$")
_CLAUSE = re.compile(r"[.!?…:;,]")

#: No sentence ends in these. With their accents: «él», «tú» and «sí» can end one.
_WRAPPED = frozenset(
    "sin ni solo sólo solamente con de del a al en por para y e o u que si el la los las un una su "
    "sus tu tus hasta desde entre más mas menos muy es son se lo".split()
)
_ONLY = frozenset("solo sólo solamente".split())
_MORE = frozenset("más mas menos".split())
#: alone in its line, a comma after one of these changes what it says of the rest
_TURNS = frozenset({"sin", "ni", "menos"}) | _ONLY
#: the others that deny: they do end sentences
_NEVER = frozenset("nunca jamas tampoco nadie ningun ninguno ninguna".split())
_AMOUNT = re.compile(r"\d.*|un[oa]?|dos|tres|cuatro|cinco|seis|siete|ocho|nueve|diez|mil|medi[oa]")
_WHEN = frozenset(
    "hoy ayer manana tarde noche mediodia lunes martes miercoles jueves viernes sabado sabados "
    "domingo domingos semana dia dias mes festivo festivos feriado feriados ahora siempre "
    "enero febrero marzo abril mayo junio julio agosto septiembre octubre noviembre "
    "diciembre".split()
)


def _when(text: str) -> bool:
    return bool(_WHEN.intersection(normalise(text).split()))


def _says_yes(clause: str) -> bool:
    words = [word.casefold() for word in _WORD.findall(clause)]
    return "sí" in words or words[-1:] == ["si"]


def between(before: str, after: str, *, apart: bool = False) -> str:
    """What the break between two lines is. `before`: the sentence that the first one ends in.
    `apart`: with an empty line between them, or the second is an item of a list."""
    if MARKED.search(before):
        return GOES_ON
    last = _LAST.search(before)
    if last is None:
        return IS_OVER
    word, plain = last[1].casefold(), normalise(last[1])
    asks = after[:1] in ("¿", "¡")  # it begins another sentence
    # a capital says that too, unless all of it is in capitals
    letter = next((c for c in after if c.isalnum()), "")
    new = letter.isupper() and any(c.islower() for c in before)
    if last[2]:  # «Hoy no 😢», «no»
        turns = plain in _NEVER or word in ("no", "sin", "ni")
        return IN_DOUBT if turns and not asks else IS_OVER
    alone = len(_WORD.findall(before)) == 1
    clause = _CLAUSE.split(after, maxsplit=1)[0]
    if word == "no":
        if asks:
            return IS_OVER
        if alone:  # «¿Abren hoy?⏎No⏎Mañana sí», and «No⏎abrimos los lunes»
            return IS_OVER if new or _says_yes(clause) else IN_DOUBT
        if _says_yes(clause):  # «Hoy no⏎mañana sí» says the same either way
            return IS_OVER if apart else GOES_ON
        return IN_DOUBT if new or apart or (_when(before) and _when(clause)) else GOES_ON
    if plain in _NEVER:
        return IS_OVER if asks or new else IN_DOUBT
    if word not in _WRAPPED:
        return IS_OVER
    if alone:
        return IN_DOUBT if word in _TURNS and not asks else IS_OVER
    if word in _ONLY and new:  # «Café solo⏎Abrimos hoy»
        return IN_DOUBT
    if word in _MORE and _AMOUNT.fullmatch(normalise(_WORD.findall(before)[-2])):
        return IN_DOUBT  # «Lleva uno más⏎gratis el domicilio»
    return GOES_ON


def in_one(lines: list[tuple[str, bool]]) -> str:
    """The lines of one sentence on one line, never with a new full stop nor another capital; as
    they are, line by line, when one of the breaks is in doubt. Of each line, whether it goes
    `apart` from the one before."""
    text = lines[0][0]
    for (before, _), (after, apart) in zip(lines, lines[1:], strict=False):
        what = between(before, after, apart=apart)
        if what == IN_DOUBT:
            rest = "".join(("\n\n" if gap else "\n") + line for line, gap in lines[1:])
            return lines[0][0] + rest
        text += what + after
    return text


def is_in_doubt(sentence: str) -> bool:
    return "\n" in sentence


__all__ = ["MARKED", "GOES_ON", "IN_DOUBT", "IS_OVER", "between", "in_one", "is_in_doubt"]
