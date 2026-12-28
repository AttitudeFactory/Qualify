"""When a free design may say how many: «LAS DOS», for an owner who wrote «las dos carnes».

The rules of the brand's style read a claim against the whole sentence that proves it, and what
goes after «para» is a condition that must be repeated: «para el que quiere probar las dos carnes»
proves nothing that fits in a headline. They are right for an offer and wrong for this one thing, a
count the owner gave of what is IN what they sell, so it is decided apart and only here.

It is closed on purpose. The whole line is the count and little else, the owner gave that number
to that noun, and nothing on the page or in the sentence sells by the number. Anything else goes
on to the rules that were there, which refuse it: a count is never a reason to accept a price, an
offer, a currency or a figure. «Mixto» alone does not say of how many things.
"""

from __future__ import annotations

import re
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from qualify_creative.layer_spec.text_rules import UNITS, normalise, tokens

_MARK = "…"
_COUNTS = {
    word: number
    for number, word in enumerate("dos tres cuatro cinco seis siete ocho nueve diez".split(), 2)
}
_COUNTS |= {str(number): number for number in _COUNTS.values()}

#: the only shapes of a line that is a count: «Prueba las dos carnes en un solo combo»
_LINE = re.compile(
    r"(?:(?:prueba|disfruta) )?(?:(?P<the>las|los) )?(?P<count>[a-z]+)"
    r"(?: (?!juntas\b|juntos\b|en\b)(?P<noun>[a-z]+))?(?: junt[ao]s)?"
    r"(?: en un[ao]?(?: sol[ao]| mism[ao])? (?P<inside>[a-z]+))?"
)
#: what sells by the number, on the page or in what the owner wrote
_SELLS = re.compile(
    r"\b(?:(?<!para )llev\w+|pag(?:a|as|ar|ue|ues|uen|an|ando)|cobr\w+|compr\w+|regal\w+|gratis|"
    r"descuento\w*|promo\w*|ofert\w+|rebaj\w+|obsequi\w+|cortesia|segund[oa]s?|mitad|otr[oa]s?|"
    r"extras?|adicional(?:es)?|x ?\d|\d ?x|(?:por|precio de|valor de) (?:el |la )?(?:un[oa]?|1))\b"
)
#: what limits, denies or doubts it, or says that they are things to choose from
_LIMITS = re.compile(
    r"\b(?:no|ni|nunca|tampoco|sin|solo|solamente|unicamente|si|excepto|menos|salvo|hasta|desde|"
    r"cuando|mientras|quizas?|tal vez|creo|agotad\w+|elig\w+|elij\w+|escog\w+|escoj\w+|cualquiera|"
    r"una de|uno de|o|tenemos|tengo|hay|vendemos|ofrecemos|manejamos|hoy|manana|lunes|martes|"
    r"miercoles|jueves|viernes|sabados?|domingos?|festivos?|socios?)\b"
)
#: «para el que quiere probar» says who likes it; «para socios» says who gets it
_FOR_SOME = re.compile(
    r"\bpara (?!(?:el|la|los|las) que\b|quien(?:es)?\b|(?:probar|disfrutar|compartir|comer)\b)"
)
#: a count of these is not of what the piece sells, or is a turn, an hour or an order to us
_NOT_OF_IT = frozenset(
    "personas clientes amigos comensales ninos adultos cuotas pagos veces horas minutos dias "
    "semanas meses anos pesos dolares bolivares euros sedes locales tiendas sucursales fotos "
    "imagenes lineas letras palabras textos logos colores versiones opciones publicaciones "
    "historias piezas unidades juntas juntos mejores ultimas ultimos primeras primeros nuevas "
    "nuevos mismas mismos grandes".split()
)
#: with one of these before or after, in another block, it is an hour or something else
_BEFORE = frozenset("a de desde hasta entre por sobre son casi ni no sin solo menos para".split())
_AFTER = frozenset("a de y por x mil menos pm am p en o".split())
_MEATS = "pollo|carne|res|cerdo|cordero|pavo"
#: «mixto de pollo y carne», and nothing else in the list
_BOTH = re.compile(
    rf"\bmixt[oa]s? (?:de|con) (?!(\w+) y \1\b)(?:{_MEATS}) y (?:{_MEATS})\b"
    rf"(?!(?: ,| y| e| o| con| \+)(?: \w+)? ?(?:{_MEATS})\b)"
)


@dataclass(frozen=True)
class _Count:
    number: int
    noun: str
    #: «las», «los», or nothing when neither the owner nor the noun says it
    article: str


def _flat(text: str) -> str:
    """Its words and signs, without accents or capitals, one space between them."""
    return " ".join(tokens(text))


def _sentences(value: Any) -> Iterator[str]:
    if isinstance(value, list | tuple):
        for part in value:
            yield from _sentences(part)
    elif value:
        yield from (s for s in re.split(r"(?<=[.!?;])\s+|\n+", str(value)) if s.strip())


def _article(noun: str, before: str) -> str:
    if before in ("las", "los"):
        return before
    return {"as": "las", "os": "los"}.get(noun[-2:], "")


def _given(data: Mapping[str, Any], names: set[str]) -> list[_Count]:
    """What the owner counted. A sentence that sells, limits or doubts takes its numbers out, also
    when another one says them well."""
    found: list[_Count] = []
    out: set[int] = set()
    for sentence in _sentences(
        [data.get("lo_que_escribio_el_dueno"), data.get("descripcion_del_producto")]
    ):
        flat, words = _flat(sentence), tokens(sentence)
        if "?" in sentence or any(rule.search(flat) for rule in (_SELLS, _LIMITS, _FOR_SOME)):
            out |= {_COUNTS[word] for word in words if word in _COUNTS}
            continue
        for i, word in enumerate(words[:-1]):
            noun = words[i + 1]
            if word in _COUNTS and _countable(noun, names):
                before = words[i - 1] if i else ""
                found.append(_Count(_COUNTS[word], noun, _article(noun, before)))
        if _BOTH.search(flat):
            found.append(_Count(2, "carnes", "las"))
    return [count for count in found if count.number not in out]


def _countable(noun: str, names: set[str]) -> bool:
    """Whether it may be a thing inside of what is sold. Of the product itself, «dos combos» next to
    a price is an offer."""
    if not (noun.isalpha() and len(noun) > 3 and noun.endswith("s")):
        return False
    one = {noun, noun[:-1], noun[:-2]}
    return noun not in _NOT_OF_IT and not one & (names | set(UNITS))


def _is_one(line: str, given: Sequence[_Count], own: set[str]) -> tuple[bool, str]:
    """(whether the line is a count of the owner, the noun it says)."""
    said = _LINE.fullmatch(normalise(line).strip(" .,!¡:;«»\"'"))
    if said is None or said["count"] not in _COUNTS:
        return False, ""
    noun, article = said["noun"] or "", said["the"] or ""
    if said["inside"] and said["inside"] not in own:
        return False, noun
    return (
        any(
            count.number == _COUNTS[said["count"]]
            and (noun == count.noun if noun else bool(article))
            # nobody says it of «2 carnes»: with the noun it is only grammar
            and article in ("", count.article, *([] if count.article or not noun else [article]))
            for count in given
        ),
        noun,
    )


def owners_counts(reading: str, data: Mapping[str, Any]) -> dict[str, str]:
    """The lines of a page (`Page.written`) that only say how many there are, as the owner said it
    -> the word of that number."""
    names = set(tokens(" ".join(_sentences([data.get("productos"), data.get("producto")]))))
    given = _given(data, names)
    if not given or _SELLS.search(_flat(reading.replace("\n", " . "))):
        return {}
    own = set(
        tokens(" ".join(_sentences([*map(data.get, ("lo_que_escribio_el_dueno", "productos"))])))
    )
    lines = [line.strip() for line in reading.split("\n") if line.strip()]
    found: dict[str, str] = {}
    refused: set[str] = set()
    for i, line in enumerate(lines):
        if _MARK in line:
            continue
        fine, noun = _is_one(line, given, own)
        if not fine:
            continue
        before = tokens(lines[i - 1])[-1:] if i else []
        after = tokens(lines[i + 1]) if i + 1 < len(lines) else []
        word = next(word for word in tokens(line) if word in _COUNTS)
        # «LAS DOS» over «CARNES» is one thing, and over «salsas» it is about the sauces
        plural = not noun and after and len(after[0]) > 3 and after[0].endswith("s")
        same = plural and _is_one(f"{line} {lines[i + 1]}", given, own)[0]
        if {*before} & _BEFORE or {*after[:1]} & _AFTER or (plural and not same):
            refused.add(line)
            continue
        found[line] = word
        if same:
            found[lines[i + 1]] = word
    return {line: word for line, word in found.items() if line not in refused}


__all__ = ["owners_counts"]
