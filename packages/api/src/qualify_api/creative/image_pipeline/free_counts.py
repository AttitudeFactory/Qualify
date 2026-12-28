"""When a free design may say how many meats: «LAS DOS», for an owner who wrote «para el que quiere
probar las dos carnes».

The rules of the brand's style read a claim against the whole sentence that proves it, and what
goes after «para» is a condition that must be repeated. They are right for an offer and wrong for
this one thing, what a product is made of, so it is decided apart and only here.

Only meats, because nobody sells them by the unit: «dos salsas» or «dos quesos» may be two of what
the owner sells. And only closed shapes, of the text that proves it and of the whole page: what is
outside of them is not proven here, and the rules that were there decide. That sends back some
counts that are true. It costs a round, and an offer that the owner did not make reaches their
customers.
"""

from __future__ import annotations

import re
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from itertools import groupby
from typing import Any

from qualify_creative.layer_spec.text_rules import UNITS, WRITTEN, tokens

_COUNTS = {
    word: number
    for number, word in enumerate("dos tres cuatro cinco seis siete ocho nueve diez".split(), 2)
}
_COUNTS |= {str(number): number for number in _COUNTS.values()}
_MEATS = frozenset("pollo carne res cerdo cordero pavo".split())
_MEAT = "|".join(sorted(_MEATS))
#: what goes beside it and changes nothing of the count
_SIDE = (
    r"(?:papas(?: fritas)?|papitas|ensalada|coca - cola|coca cola|pepsi|gaseosa|refresco|bebida|"
    r"jugo|agua)"
)
_COUNT = rf"(?:las )?(?P<count>{'|'.join(_COUNTS)}) carnes"
#: the whole of what the owner wrote, or of the description of the product. `NAME`: the product's
_SOURCES = (
    # «Combo mixto con papas y Coca-Cola, con su precio, para el que quiere probar las dos carnes»
    rf"(?:NAME(?: con {_SIDE}(?: y {_SIDE})?)?(?: ,)?(?: con su precio)?(?: ,)? )?"
    rf"para (?:el|la|los|las) que quieren? probar {_COUNT}",
    # «Dos carnes», «Combo mixto con dos carnes», «Trae dos carnes y papas»
    rf"(?:NAME )?(?:(?:con|trae|incluye) )?{_COUNT}(?: y {_SIDE})?",
    # without its name, «lleva dos» is also an order to whoever buys
    rf"NAME lleva {_COUNT}(?: y {_SIDE})?",
)
#: «Shawarma mixto de pollo y carne»: two, without saying the number
_BOTH = rf"DISH de (?P<one>{_MEAT}) y (?P<other>{_MEAT})"
#: in another of the texts, it may take back what this one says
_AGAINST = _MEATS | frozenset("carnes no ni sin ya nunca jamas tampoco nada".split())

#: where the page prints a fact
_FACT = "…"
#: the only lines that are a count
_LINE = re.compile(
    rf"(?:(?:prueba|disfruta) )?(?P<the>las )?(?P<count>{'|'.join(_COUNTS)})(?P<thing> carnes)?"
)
#: and the only question that may go with it
_WHICH = re.compile(rf"¿ ?que carne (?:quieres|prefieres) ?\?|¿ ?({_MEAT}) o ({_MEAT}) ?\?")


@dataclass(frozen=True)
class _Count:
    number: int
    #: which ones, when the text says it
    meats: frozenset[str] = frozenset()


def _flat(text: str) -> str:
    """Its words and signs, without accents, capitals or the signs around it."""
    return " ".join(tokens(text)).strip(" .,!¡:;«»\"'")


def _texts(value: Any) -> Iterator[str]:
    if isinstance(value, list | tuple):
        for part in value:
            yield from _texts(part)
    elif value:
        yield str(value)


def _count_of(text: str, name: str, dish: str) -> _Count | None:
    """What this text counts, when all of it is one of the shapes."""
    for shape in _SOURCES:
        if said := re.fullmatch(shape.replace("NAME", re.escape(name)), text):
            return _Count(_COUNTS[said["count"]])
    said = re.fullmatch(_BOTH.replace("DISH", dish), text)
    meats = frozenset((said["one"], said["other"])) if said and "mixt" in text else frozenset()
    # «carne y res» is one, said twice
    return _Count(2, meats) if len(meats) == 2 and meats != {"carne", "res"} else None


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
    """How many meats the owner counted. Nothing when any other text has a number, names a meat or
    may take it back: which of the two is right, nobody here can tell."""
    names = list(dict.fromkeys(map(_flat, _texts([data.get("productos"), data.get("producto")]))))
    if len(names) != 1 or _counts_something(names[0]):
        return None
    [name] = names
    if any(word.startswith("carn") for word in name.split()):  # then two may be two of them
        return None
    own = re.escape(name)
    # only the description of this product may call it by the name of the dish
    where = {
        "lo_que_escribio_el_dueno": own,
        "descripcion_del_producto": f"(?:{own}|\\w+ mixt[oa])",
    }
    found = [
        (text, _count_of(text, name, dish))
        for key, dish in where.items()
        for text in map(_flat, _texts(data.get(key)))
        if text
    ]
    others = [text for text, count in found if count is None]
    others += map(_flat, _texts(data.get("lo_que_vende")))
    if any(_counts_something(text) or _AGAINST & set(text.split()) for text in others):
        return None
    counts = [count for _, count in found if count is not None]
    meats = {count.meats for count in counts if count.meats}
    if len({count.number for count in counts}) != 1 or len(meats) > 1:
        return None
    return _Count(counts[0].number, *meats)


def _is_one(line: str, given: _Count) -> re.Match[str] | None:
    """The line, when it says that count and nothing else."""
    said = None if _FACT in line else _LINE.fullmatch(_flat(line))
    if said is None or _COUNTS[said["count"]] != given.number:
        return None
    return said if said["the"] or said["thing"] else None  # «Dos», alone, is of anything


def _beside(line: str, given: _Count) -> bool:
    """Whether it leaves the count as it is: a fact, or which of the meats."""
    if not line.strip(f"{_FACT} "):
        return True
    which = _WHICH.fullmatch(_flat(line))
    return which is not None and (which[1] is None or {which[1], which[2]} == given.meats)


def owners_counts(reading: str, data: Mapping[str, Any]) -> dict[str, str]:
    """The lines of a page (`Page.written`) that only say how many there are, as the owner said it
    -> the word of that number. Of the whole page: only the CSS says what is seen beside what."""
    given = _given(data)
    if given is None:
        return {}
    # the same line twice is one, with its outline or its shadow behind (`groupby`)
    lines = [line for line, _ in groupby(filter(None, map(str.strip, reading.split("\n"))))]
    found: dict[str, str] = {}
    bare = ""
    for line in lines:
        if said := _is_one(line, given):
            found[line] = said["count"]
            bare = "" if said["thing"] else said["count"]
        elif bare and _flat(line) == "carnes":  # «LAS DOS» over «CARNES» is one thing
            found[line], bare = bare, ""
        elif _beside(line, given):
            bare = ""
        else:
            return {}
    return found


__all__ = ["owners_counts"]
