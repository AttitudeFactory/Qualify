"""The address fragments a text states (m-25017300): a street word with its number, or a
«#» numbering. A fragment may be written only if the brief or the saved address holds it,
whatever the accents, abbreviations and punctuation. Refusing a good text costs more than
missing a claim: in doubt, it is no address.

Prices, hashtags, «#1 en sabor» and names with numbers are no address. A street named
without any number («avenida Libertador») is not read.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence

_TOKEN = re.compile(r"\d+(?:[.,]\d+)*[a-z]{0,3}\b|[a-z]+|[^\sa-z\d]")

#: every spelling of a street word → one
_STREETS = {
    spelling: name
    for name, spellings in {
        "calle": "calle cll cl",
        "carrera": "carrera cra crra kra kr",
        "avenida": "avenida avda av",
        "diagonal": "diagonal diag dg",
        "transversal": "transversal transv",
        "autopista": "autopista",
        "boulevard": "boulevard bulevar blvd blvr bvar bv",
        "rambla": "rambla",
        "camino": "camino",
        "pasaje": "pasaje psje",
        "manzana": "manzana mz",
        "local": "local loc",
        "piso": "piso",
        "esquina": "esquina esq",
        "cc": "cc",
        "torre": "torre",
        "oficina": "oficina",
        "apartamento": "apartamento apto",
        "km": "km kilometro",
    }.items()
    for spelling in spellings.split()
}
#: before the number: «No.», «N°», «número», «#»
_MARKS = frozenset("# n no nro num numero ° º".split())
#: what a number counts when it follows it — then it numbers no place. Any other plural
#: counts too (`_counts`)
_COUNTED = frozenset(
    "% x k g gr kg ml l cc oz m mm cm mt mts m2 km min h hr hs am pm ano alcoba habitacion "
    "dormitorio bano ambiente cuarto planta nivel puesto pulgada libra lb kilo litro porcion "
    "unidad pieza persona sabor ingrediente tipo opcion queso piso estrella peso dia noche "
    "semana mes mil millon cop usd bs".split()
)
#: words ending in «s» that may follow a place number
_NOT_PLURAL = frozenset(
    "las los es nos mas entre somos estamos tras lunes martes miercoles jueves viernes".split()
)
#: a number after one of these numbers the place, not a thing: «de local 10» is a shirt
_THINGS = frozenset("local piso oficina torre manzana apartamento".split())
#: the only streets whose name may come before the number
_ROADS = frozenset(
    "calle carrera avenida rambla boulevard autopista pasaje diagonal transversal".split()
)
#: the streets that split a crossing («carrera 7 con calle 45»)
_CROSSING = frozenset("calle carrera avenida diagonal transversal".split())
_FLOOR_WORDS = {"primer": "1", "segundo": "2", "tercer": "3", "cuarto": "4"}
_ORDINAL_FLOOR = re.compile(r"\b(\d)(?:ro|do|to|er) piso\b")
_WORD_FLOOR = re.compile(r"\b(primer|segundo|tercer|cuarto) piso\b")
#: «5ta avenida» is «avenida 5», unless a number follows («7ma avenida 12»)
_ORDINAL_STREET = re.compile(
    r"\b(\d+)(?:ra|da|ta|ma|va|na|er) (avenida|avda|av|calle|carrera)\b(?![ .#]*(?:no |n )?\d)"
)
_LETTERED = re.compile(r"(\d)\s?-\s?([a-z])\b")
#: how many marks may sit between a street and its number («# No.»)
_MAX_MARKS = 3
#: the words that may follow the number of a named street
_AFTER_NAME = frozenset("con y local piso esquina cc n no nro".split()) | frozenset(
    _STREETS.values()
)
#: words that end a street's name before any number
_STOP = frozenset(
    "con y a o desde hasta por para que en sin mas solo tiene hay es son te tu su".split()
)


def _tokens(normalised: str) -> list[str]:
    text = normalised.replace("centro comercial", "cc").replace("c.c.", "cc ")
    text = _ORDINAL_FLOOR.sub(r"piso \1", text)
    text = _WORD_FLOOR.sub(lambda m: f"piso {_FLOOR_WORDS[m[1]]}", text)
    text = _ORDINAL_STREET.sub(r"\2 \1", text)
    text = _LETTERED.sub(r"\1\2", text)
    return [_STREETS.get(t, t) for t in _TOKEN.findall(text)]


def _number(token: str) -> str | None:
    """«12», «45a», «7ma» → the place number it writes."""
    match = re.fullmatch(r"(\d+)([a-z]{0,3})", token)
    if not match:
        return None
    suffix = match[2]
    if suffix in _COUNTED:
        return None
    return match[1] if suffix in ("ra", "da", "ta", "ma", "va", "na", "er", "do", "to") else token


def canonical(normalised: str) -> str:
    """A source's text as fragments are compared: no punctuation, no number marks, no «con»;
    a crossing («calle 45 con carrera 7») also without its second street word, either way
    round."""
    out = [
        _number(t) or t
        for t in _tokens(normalised)
        if t not in _MARKS and t not in ("con", "y") and (t.isalnum() or t[0].isdigit())
    ]
    crossed = [
        t for i, t in enumerate(out) if not (t in _CROSSING and 0 < i and out[i - 1][0].isdigit())
    ]
    corners = [
        f"{out[i]} {out[i + 1]} {out[i - 1]}"
        for i in range(2, len(out) - 1)
        if out[i] in _CROSSING
        and out[i - 2] in _CROSSING
        and out[i - 1][0].isdigit()
        and out[i + 1][0].isdigit()
    ]
    return " | ".join(f" {part} " for part in (" ".join(out), " ".join(crossed), *corners))


def _counts(toks: Sequence[str], i: int) -> bool:
    """Whether what sits at `i` makes the number before it a count, a time or a measure."""
    after = toks[i] if i < len(toks) else ""
    following = toks[i + 1] if i + 1 < len(toks) else ""
    if after in ("/", ":", "+") or after in _COUNTED:
        return True
    if after == "en" and following[:1].isdigit():
        return True  # «2 en 1»
    if after == "a" and (following == "." or following[:1].isdigit()):
        return True  # «9 a. m.», «9 a 5»
    return after.isalpha() and after.endswith("s") and after not in _NOT_PLURAL


def _place_at(toks: Sequence[str], i: int) -> tuple[str | None, int]:
    """The number at `i` (a few marks skipped) if it numbers a place, and where it ends."""
    for _ in range(_MAX_MARKS):
        if i < len(toks) and (toks[i] in _MARKS or toks[i] in ("-", ".")):
            i += 1
    if i >= len(toks):
        return None, i
    number = _number(toks[i])
    if number is None or _counts(toks, i + 1):
        return None, i
    return number, i + 1


def _extend(toks: Sequence[str], i: int, parts: list[str]) -> int:
    """«# 5-20», «8 con 12»: the numbers that follow the first."""
    while i < len(toks):
        joined = toks[i] in ("con", "y")
        linked = toks[i] in _MARKS or toks[i] == "-"
        number, end = _place_at(toks, i + 1 if joined else i)
        if number is None or not (joined or linked or end == i + 1):
            break
        parts.append(number)
        i = end
    return i


def _street_at(toks: Sequence[str], i: int) -> tuple[list[str], int]:
    """The fragment that starts with the street word at `i`, or nothing."""
    street = toks[i]
    before = toks[i - 1] if i else ""
    if street in _THINGS and before in ("de", "para"):
        return [], i + 1
    if street == "cc" and before[:1].isdigit():
        return [], i + 1  # «150 cc»
    j = i + 1
    if j < len(toks) and toks[j] == ".":
        j += 1
    number, end = _place_at(toks, j)
    name: list[str] = []
    while number is None and street in _ROADS and j < len(toks) and len(name) < 3:
        if not toks[j].isalpha() or toks[j] in _STOP:
            break
        name.append(toks[j])
        j += 1
        number, end = _place_at(toks, j)
    # after name words the number must close the name: «calle de la moda 3 sedes»
    after = toks[end] if end < len(toks) else ""
    if name and after.isalpha() and after not in _AFTER_NAME:
        number = None
    if name and number and re.fullmatch(r"(19|20)\d\d", number):
        number = None  # «carrera solidaria 2026»
    if number is not None and street == "km" and not 0 < int(re.sub(r"\D", "", number)) < 1000:
        number = None  # «km 0», a used car's mileage
    ordinal = _number(before) if re.fullmatch(r"\d+(ra|da|ta|ma|va|na|er)", before) else None
    if number is not None:
        # «7ma avenida 12»: the ordinal before the street is part of it
        return [*([ordinal] if ordinal else []), street, *name, number], end
    return [], i + 1


def _marked_at(toks: Sequence[str], i: int) -> tuple[list[str], int]:
    """«#540-2», «la 5 #23»: a numbering without a street word."""
    number, end = _place_at(toks, i + 1)
    if number is None:
        return [], i + 1
    before = _number(toks[i - 1]) if i else None
    led = before is not None and i > 1 and toks[i - 2] in ("la", "en")
    after = toks[end] if end < len(toks) else ""
    if led and (not after.isalpha() or after in _AFTER_NAME):
        return [before or "", number], end
    if end + 1 < len(toks) and toks[end] == "-" and _place_at(toks, end + 1)[0]:
        return [number], end
    return [], i + 1


def address_fragments(normalised: str) -> list[str]:
    """The address fragments of a normalised text, in their canonical form. A floor on its
    own («piso 5 con vista»), with no street nor shopping centre named, is none."""
    toks = _tokens(normalised)
    found: list[str] = []
    streets = frozenset(_STREETS.values())
    i = 0
    while i < len(toks):
        parts, end = [], i + 1
        if toks[i] in streets:
            parts, end = _street_at(toks, i)
        elif toks[i] == "#":
            parts, end = _marked_at(toks, i)
        if parts:
            end = _extend(toks, end, parts)
            found.append(" ".join(parts))
        i = end
    placed = any(t in _ROADS or t == "cc" for t in toks)
    return found if placed or not all(f.startswith("piso ") for f in found) else []


def unsupported_fragments(fragments: Iterable[str], sources: Iterable[str]) -> list[str]:
    """The fragments no source (already `canonical`) holds."""
    held = tuple(sources)
    return [f for f in fragments if not any(f" {f} " in s for s in held)]


__all__ = ["address_fragments", "canonical", "unsupported_fragments"]
