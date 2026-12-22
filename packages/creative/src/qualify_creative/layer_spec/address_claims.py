"""The address fragments a text states (m-25017300): a street word with its number, or a
«#» numbering. A fragment may be written only if the brief or the saved address holds it,
whatever the accents, abbreviations and punctuation.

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
        "avenida": "avenida avda av ave",
        "diagonal": "diagonal diag dg",
        "transversal": "transversal transv tv",
        "autopista": "autopista",
        "boulevard": "boulevard bulevar blvd",
        "rambla": "rambla",
        "camino": "camino",
        "pasaje": "pasaje psje",
        "manzana": "manzana mz",
        "local": "local",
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
#: what a number counts when it follows it — then it numbers no place
_COUNTED = frozenset(
    "% x k g gr kg ml l cc oz m m2 metros cuadras km minutos min horas h dias anos personas "
    "sabores ingredientes unidades porciones tipos opciones quesos pisos estrellas pesos "
    "mil cop usd bs".split()
)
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
    """A source's text as fragments are compared: no punctuation, no number marks."""
    out = [
        _number(t) or t
        for t in _tokens(normalised)
        if t not in _MARKS and (t.isalnum() or t[0].isdigit())
    ]
    return f" {' '.join(out)} "


def _place_at(toks: Sequence[str], i: int) -> tuple[str | None, int]:
    """The number at `i` (marks skipped) if it numbers a place, and where it ends."""
    while i < len(toks) and (toks[i] in _MARKS or toks[i] in ("-", ".")):
        i += 1
    if i >= len(toks):
        return None, i
    number = _number(toks[i])
    after = toks[i + 1] if i + 1 < len(toks) else ""
    if number is None or after in _COUNTED:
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
        parts.extend([toks[i], number] if joined else [number])
        i = end
    return i


def address_fragments(normalised: str) -> list[str]:
    """The address fragments of a normalised text, in their canonical form."""
    toks = _tokens(normalised)
    found: list[str] = []
    i = 0
    while i < len(toks):
        parts: list[str] = []
        end = i + 1
        if toks[i] in _STREETS.values():
            j = i + 1
            if j < len(toks) and toks[j] == ".":
                j += 1
            number, end = _place_at(toks, j)
            name: list[str] = []
            while number is None and j < len(toks) and len(name) < 3:
                if not toks[j].isalpha() or toks[j] in _STOP:
                    break
                name.append(toks[j])
                j += 1
                number, end = _place_at(toks, j)
            # after name words the number must close the name: «apto de 3 alcobas» counts
            after = toks[end] if end < len(toks) else ""
            if name and after.isalpha() and after not in _AFTER_NAME:
                number = None
            if number is not None:
                before = toks[i - 1] if i else ""
                # «7ma avenida 12»: the ordinal before the street is part of it
                ordinal = _number(before) if re.fullmatch(r"\d+[a-z]{2}", before) else None
                parts = [*([ordinal] if ordinal else []), toks[i], *name, number]
            elif i and re.fullmatch(r"\d+(ra|da|ta|ma|va|na|er)", toks[i - 1]):
                parts, end = [_number(toks[i - 1]) or "", toks[i]], i + 1
        elif toks[i] == "#":
            number, end = _place_at(toks, i + 1)
            before = _number(toks[i - 1]) if i else None
            dashed = end + 1 < len(toks) and toks[end] == "-" and _number(toks[end + 1])
            if number is not None and (before or dashed):
                parts = [*([before] if before else []), number]
        if parts:
            end = _extend(toks, end, parts)
            found.append(" ".join(parts))
            i = end
        else:
            i += 1
    return found


def unsupported_fragments(fragments: Iterable[str], sources: Iterable[str]) -> list[str]:
    """The fragments no source (already `canonical`) holds."""
    held = tuple(sources)
    return [f for f in fragments if not any(f" {f} " in s for s in held)]


__all__ = ["address_fragments", "canonical", "unsupported_fragments"]
