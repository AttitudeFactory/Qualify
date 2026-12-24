"""What a line break of the owner's is, when what they typed goes on one line (m-25042550).

«Cero gluten⏎Leche entera, huevo y maní» says something else with a comma, and no list of words
tells when. So a line break is printed as « · », whatever the words: the things stay apart, and
nothing that one denies reaches the next. Only after a word that ends no sentence, or a mark of the
owner's own, is it a space. The program never writes a comma of its own.

A second defence, for «Gluten no⏎contiene leche», where the lines are not two things: a block is the
lines with no closing mark between them, and one with a line break and a word that denies or limits
(`_LIMITS`), anywhere in it, is not printed. It is one sentence for the models, and the owner reads
it in the notice with its line breaks."""

from __future__ import annotations

import re
from collections.abc import Sequence
from typing import NamedTuple

from qualify_creative.layer_spec.text_rules import normalise

#: the line goes on; what comes next is another thing; nobody knows
GOES_ON, IS_OVER, IN_DOUBT = " ", " · ", "\n"
#: what parts two lines, as it is printed: only the program writes it (`style_layer`)
DOT = IS_OVER.strip()

#: The emoji and signs that deny.
DENYING = frozenset("❌✖✕✗✘❎🚫⛔🙅🔞📵🚭🚱🚳🚯")
_SIGNS = DENYING | frozenset("✅✔☑")
#: The words that deny or limit, whole and without accents: «sí» and «si» are both here.
_LIMITS = re.compile(
    r"no|si|ni|sin|sol[oa]|solamente|unicamente|nunca|jamas|tampoco|nada|nadie|ningun(?:[oa]s?)?"
    r"|excepto|salvo|menos|libres?|apt[oa]s?|prohibid[oa]s?|evit\w+|cero|contraindicad[oa]s?"
    r"|agotad[oa]s?|cerrad[oa]s?|exclu[iy]\w*|care[cz]\w+|free"
)
#: «0% gluten», «× gluten»; in «2 × 1» it is no sign
_NONE = re.compile(r"(?<![\d.,])0\s*%|×(?!\s*\d)")
#: No sentence ends in these. With their accents: «él» and «tú» can end one.
_WRAPPED = frozenset(
    "con de del a al en por para y e o u que el la los las un una su sus tu tus hasta desde entre "
    "muy es son se lo".split()
)
_WORD = re.compile(r"[^\W\d_]+")
_LAST_WORD = re.compile(r"[^\W\d_]+$")
_QUOTES = r"[\"»”)]*$"
#: a sentence ends; those of «Hoy no...» do not say so
_ENDS = re.compile(rf"(?<![.…])[.!?]{_QUOTES}")
_CLOSES = re.compile(rf"(?:(?<![.…])[.!?]|[:;]){_QUOTES}")
#: a dot or a dash of the owner's parts two things too
_MARKED = re.compile(rf"(?:[.!?…:;,]{_QUOTES}|[·•–—-]$)")


_SEPARATOR = re.compile(r"[\s·•*|_=~–—-]+")


class Line(NamedTuple):
    text: str
    #: it is an item of a list, with its bullet or number
    item: bool = False
    #: it goes on the same line as what is before it
    inline: bool = False


def only_separates(line: str) -> bool:
    """Whether a line has nothing but the signs that part two things."""
    return bool(_SEPARATOR.fullmatch(line))


def ends_a_sentence(line: str) -> bool:
    return bool(_ENDS.search(line))


def is_marked(line: str) -> bool:
    """Whether a line has its own mark at the end, so that no dot goes after it."""
    return bool(_MARKED.search(line))


def _limits(lines: Sequence[Line]) -> bool:
    return any(
        _SIGNS.intersection(line.text)
        or _NONE.search(line.text)
        or any(_LIMITS.fullmatch(normalise(w)) for w in _WORD.findall(line.text) if "º" not in w)
        for line in lines
    )


def limits(text: str) -> bool:
    """Whether a text has a word or a sign that denies or limits."""
    return _limits([Line(text)])


def breaks(lines: Sequence[Line]) -> list[str]:
    """What each break between the lines of a sentence is. A heading that denies («No contiene:»)
    reaches what is below it, and only the items of a list say how far."""
    out: list[str] = []
    begin = 0
    for at, line in enumerate(lines):
        if at + 1 < len(lines) and not _CLOSES.search(line.text):
            continue
        block, heading = lines[begin : at + 1], lines[:begin]
        doubt = _limits(block) or (_limits(heading) and not all(one.item for one in block))
        for one, then in zip(block, block[1:], strict=False):
            last = _LAST_WORD.search(one.text)
            wrapped = last is not None and last[0].casefold() in _WRAPPED
            # «Domicilios hasta la una», «Talla U»: another thing begins in capitals or in figures
            wrapped = wrapped and then.text[:1].islower()
            joined = GOES_ON if wrapped or is_marked(one.text) else IS_OVER
            out.append(IN_DOUBT if doubt else joined)
        out += [GOES_ON] * (at + 1 < len(lines))
        begin = at + 1
    return out


def in_one(lines: Sequence[Line]) -> str:
    """The lines of one sentence on one line, never with a new full stop nor another capital; as
    they are, line by line, when one of the breaks is in doubt."""
    found = breaks(lines)
    if IN_DOUBT in found:
        return "\n".join(line.text for line in lines)
    return "".join(a + b.text for a, b in zip(["", *found], lines, strict=True))


def is_in_doubt(sentence: str) -> bool:
    return "\n" in sentence


__all__ = [
    "DENYING",
    "DOT",
    "GOES_ON",
    "IN_DOUBT",
    "IS_OVER",
    "Line",
    "breaks",
    "ends_a_sentence",
    "in_one",
    "is_in_doubt",
    "limits",
    "is_marked",
    "only_separates",
]
