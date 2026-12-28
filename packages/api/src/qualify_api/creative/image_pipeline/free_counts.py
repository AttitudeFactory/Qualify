"""When a free design may say how many: «LAS DOS», for an owner who wrote «para el que quiere
probar las dos carnes».

The rules of the brand's style read a claim against the whole sentence that proves it, and what
goes after «para» is a condition that must be repeated. They are right for an offer and wrong for
this one thing, a count of what is IN the product, so it is decided apart and only here.

It is a closed list of shapes, not a list of what is wrong: the text that proves it is one of
them from its first word to its last, and so is the line of the page. A word outside of them (a
price, another product, «máximo», «quita») means that it is not proven here, and the rules that
were there decide. That sends back some counts that are true. It costs a round, and an offer that
the owner did not make reaches their customers.
"""

from __future__ import annotations

import re
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from itertools import groupby
from typing import Any

from qualify_creative.layer_spec.text_rules import UNITS, WRITTEN, tokens

_COUNTS = {
    word: number
    for number, word in enumerate("dos tres cuatro cinco seis siete ocho nueve diez".split(), 2)
}
_COUNTS |= {str(number): number for number in _COUNTS.values()}
#: what may be counted inside of a product -> how it is said with an article
_THINGS = {
    "carnes": "las",
    "proteinas": "las",
    "salsas": "las",
    "quesos": "los",
    "sabores": "los",
}
_MEATS = "pollo|carne|res|cerdo|cordero|pavo"
#: what goes beside it and changes nothing of the count
_SIDE = (
    r"(?:papas(?: fritas)?|papitas|ensalada|coca - cola|coca cola|pepsi|gaseosa|refresco|bebida|"
    r"jugo|agua)"
)
_COUNT = rf"(?:(?P<the>las|los) )?(?P<count>{'|'.join(_COUNTS)}) (?P<thing>{'|'.join(_THINGS)})"
#: the whole of what the owner wrote, or of the description of the product. `NAME`: the product's
_SOURCES = (
    # «Combo mixto con papas y Coca-Cola, con su precio, para el que quiere probar las dos carnes»
    rf"(?:NAME(?: con {_SIDE}(?: y {_SIDE})?)?(?: ,)?(?: con su precio)?(?: ,)? )?"
    rf"para (?:el|la|los|las) que quieren? probar {_COUNT}",
    # «Dos carnes», «Combo mixto con dos carnes», «Trae dos salsas y papas»
    rf"(?:NAME )?(?:(?:con|trae|lleva|incluye) )?{_COUNT}(?: y {_SIDE})?",
)
#: «Shawarma mixto de pollo y carne»: two, without saying the number
_BOTH = rf"(?:NAME|shawarma mixto) de (?P<one>{_MEATS}) y (?P<other>{_MEATS})"
#: in another of the texts, it may take back what this one says
_DENIES = frozenset("no ni sin ya nunca jamas tampoco nada".split())

#: where the page prints a fact
_FACT = "…"
#: the only lines that are a count
_LINE = re.compile(
    rf"(?:(?:prueba|disfruta) )?(?:(?P<the>las|los) )?(?P<count>{'|'.join(_COUNTS)})"
    rf"(?: (?P<thing>{'|'.join(_THINGS)}))?"
)
#: beside it, only facts, a question, or one of these
_INVITES = frozenset(
    ("pidelo hoy", "pidelo ya", "pidela hoy", "pidela ya", "pide el tuyo", "ven hoy", "ven ya")
)
#: anywhere on the page: only the CSS says what is seen beside what
_SELLS = re.compile(
    r"\b(?:llev\w+|pag(?:a|as|ar|ue|ues|uen|an|ando)|cobr\w+|compr\w+|regal\w+|gratis|"
    r"descuento\w*|promo\w*|ofert\w+|rebaj\w+|obsequi\w+|cortesia|segund[oa]s?|mitad|otr[oa]s?|"
    r"extras?|adicional(?:es)?|x ?\d|\d ?x|(?:por|precio de|valor de) (?:el |la )?(?:un[oa]?|1))\b"
)


@dataclass(frozen=True)
class _Count:
    number: int
    thing: str


def _flat(text: str) -> str:
    """Its words and signs, without accents, capitals or the signs around it."""
    return " ".join(tokens(text)).strip(" .,!¡:;«»\"'")


def _texts(value: Any) -> Iterator[str]:
    if isinstance(value, list | tuple):
        for part in value:
            yield from _texts(part)
    elif value:
        yield str(value)


def _count_of(text: str, name: str) -> _Count | None:
    """What this text counts, when all of it is one of the shapes."""
    for shape in _SOURCES:
        said = re.fullmatch(shape.replace("NAME", re.escape(name)), text)
        if said and said["the"] in (None, _THINGS[said["thing"]]):
            return _Count(_COUNTS[said["count"]], said["thing"])
    said = re.fullmatch(_BOTH.replace("NAME", re.escape(name)), text) if "mixt" in text else None
    return _Count(2, "carnes") if said and said["one"] != said["other"] else None


def _counts_something(text: str) -> bool:
    """A number that is not a measure: «una carne», «2 presas», but not «300 g»."""
    words = text.split()
    return any(
        word in WRITTEN
        or word in _COUNTS
        or (word[0].isdigit() and [*words, ""][i + 1] not in UNITS)
        for i, word in enumerate(words)
    )


def _given(data: Mapping[str, Any]) -> _Count | None:
    """The one thing the owner counted. Nothing when any other text has a number, names that thing
    or may take it back: which of the two is right, nobody here can tell."""
    names = list(dict.fromkeys(map(_flat, _texts([data.get("productos"), data.get("producto")]))))
    if len(names) != 1 or _counts_something(names[0]):
        return None
    where = ("lo_que_escribio_el_dueno", "descripcion_del_producto")
    texts = [flat for text in _texts([data.get(key) for key in where]) if (flat := _flat(text))]
    found = {text: _count_of(text, names[0]) for text in texts}
    counts = {count for count in found.values() if count is not None}
    if len(counts) != 1:
        return None
    [count] = counts
    singular = count.thing.removesuffix("es" if count.thing == "sabores" else "s")
    against = _DENIES | {count.thing, singular}
    others = [text for text, of_it in found.items() if of_it is None]
    others += map(_flat, _texts(data.get("lo_que_vende")))
    if any(_counts_something(text) or against & set(text.split()) for text in others):
        return None
    return count


def _is_one(line: str, given: _Count) -> re.Match[str] | None:
    """The line, when it says that count and nothing else."""
    said = None if _FACT in line else _LINE.fullmatch(_flat(line))
    if said is None or _COUNTS[said["count"]] != given.number:
        return None
    article = _THINGS[given.thing]
    if said["thing"]:
        return said if said["thing"] == given.thing and said["the"] in (None, article) else None
    return said if said["the"] == article else None  # «Dos», alone, is of anything


def _beside(lines: Sequence[str], i: int) -> bool:
    """Whether the line there, if any, leaves the count as it is."""
    if not 0 <= i < len(lines):
        return True
    line = lines[i]
    question = re.fullmatch(r"¿[^?]*\?", line)
    return bool(question) or not line.strip(f"{_FACT} ") or _flat(line) in _INVITES


def owners_counts(reading: str, data: Mapping[str, Any]) -> dict[str, str]:
    """The lines of a page (`Page.written`) that only say how many there are, as the owner said it
    -> the word of that number."""
    given = _given(data)
    if given is None or _SELLS.search(_flat(reading.replace("\n", " . "))):
        return {}
    # the same line twice is one, with its outline or its shadow behind (`groupby`)
    lines = [line for line, _ in groupby(filter(None, map(str.strip, reading.split("\n"))))]
    found: dict[str, str] = {}
    refused: set[str] = set()
    for i, line in enumerate(lines):
        said = _is_one(line, given)
        if said is None:
            continue
        # «LAS DOS» over «CARNES» is one thing
        split = not said["thing"] and i + 1 < len(lines) and _flat(lines[i + 1]) == given.thing
        if _beside(lines, i - 1) and _beside(lines, i + 1 + split):
            found[line] = said["count"]
            if split:
                found[lines[i + 1]] = said["count"]
        else:
            refused.add(line)
    return {line: word for line, word in found.items() if line not in refused}


__all__ = ["owners_counts"]
