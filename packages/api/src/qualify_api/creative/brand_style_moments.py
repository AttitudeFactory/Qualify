"""The phrases of a style that only name what the business sells, or an ordinary moment to use it
(m-25042555). Pure and free.

In the second dev round every tag fell. Haiku called «Tu almuerzo para llevar» an invitation and
our closed list of words did not know «almuerzo»; and «Sodas, waffles y figuras» was not proven by
«waffles recién preparados y figuras para pintar», because a proof keeps what limits its datum.

`ordinary` keeps the code from refusing those by itself, by a closed grammar: a whole phrase is one
of its shapes, and the only words that are not written here are the owner's. It approves nothing:
the phrase still goes to Haiku, whose objection is final (`brand_style_fit`, `objected`). A list
cannot know that «Tu té mientras sanas» says a tea heals. What stays out on purpose, and needs the
owner's data as any other phrase:

- «todo», «siempre», «más»: they state how much;
- «refrescar», «fresco», «rico»: they state how the product is;
- «desayuno», «cena», «noche» and the days: they may read as opening hours;
- «a tu mesa», «a tu casa»: they may read as deliveries;
- «para llevar», unless the owner says it: it may read as a service.
"""

from __future__ import annotations

import re
from collections.abc import Iterator, Mapping
from typing import Any, Final

from qualify_creative.layer_spec.text_rules import normalise

from qualify_api.creative.image_pipeline.style_check import promises

#: Moments of any day. None names an hour, a day of the week, a season nor a celebration.
_MOMENT: Final = (
    r"(?:(?:el|la|un|una|tu) )?(?:almuerzo|merienda|tarde|mediodia)(?: de (?:calor|sol|lluvia))?"
)
_WHEN: Final = rf"(?:para {_MOMENT}|para el calor(?: de la tarde| del mediodia)?)"
_ONE: Final = r"(?:(?:un|una|tu) )?"
_TO_GO: Final = "para llevar"

#: What the owner may write between commas before the thing itself.
_SHOP: Final = re.compile(r"(?:(?:venta|tienda) de )")
_ITEMS: Final = re.compile(r"[,;/+&|·•:()\n]|\by\b|\be\b")
#: A sentence that denies, doubts or limits says nothing that may be repeated in part.
_NOT_PLAIN: Final = re.compile(
    r"\b(?:no|sin|ni|nunca|tampoco|excepto|salvo|solo|solamente|unicamente|pronto|proximamente"
    r"|agotad\w+|antes|encargo|pedido|desde|hasta|minimo)\b"
)
#: The only ends of an item that can be left out and leave it as true: «cuero sintético» is not
#: «cuero», nor «comida para perros» «comida», but «figuras para pintar» are figures.
_LEFT_OUT: Final = re.compile(
    r" (?:para llevar|para (?!llevar)\w+[aei]r|del dia|al momento"
    r"|(?:recien (?:hech|preparad|hornead)|saborizad|casero|casera|artesanal|natural)\w*)$"
)


def _singular(text: str) -> str:
    """Without the last «s» of any word: «mientras pintas tus figuras» is «mientra pinta tu figura»,
    and so are written the shapes of `ordinary`."""
    return re.sub(r"(?<=[aeiou])s\b", "", " ".join(text.split()))


def _sentences(text: str) -> Iterator[str]:
    for sentence in re.split(r"[.!?\n]+", normalise(text)):
        if sentence.strip() and not _NOT_PLAIN.search(sentence):
            yield sentence


def _sold(sector: str) -> tuple[set[str], set[str]]:
    """What the owner says the business sells, in singular, and what is done with it: «figura» and
    «pinta» of «figuras para pintar»."""
    things: set[str] = set()
    doing: set[str] = set()
    for sentence in _sentences(sector):
        for part in _ITEMS.split(sentence):
            item = _SHOP.sub("", " ".join(part.split()))
            if use := re.search(r" para (\w+)([aei])r$", item):
                doing.add(use[1] + ("a" if use[2] == "a" else "e"))
            while item:
                things.add(_singular(item))
                shorter = _LEFT_OUT.sub("", item)
                item = "" if shorter == item else shorter
    return things, doing - {"lleva"}


def ordinary(text: str, facts: Mapping[str, Any]) -> bool:
    """Whether the whole of `text` only names what the owner says the business sells, or an
    ordinary moment to use it. `facts`: what the owner saved (`known_facts`)."""
    if promises(text):
        return False
    sector = str(facts.get("a_que_se_dedica") or "")
    said = [sector, *map(str, facts.get("lo_que_escribio_el_dueno") or ())]
    things, doing = _sold(sector)
    plain = _singular(re.sub(r"[¡!¿?.…]+", " ", normalise(text)))

    known = "|".join(re.escape(t) for t in sorted(things, key=len, reverse=True)) or r"(?!)"
    use = "|".join(map(re.escape, sorted(doing))) or r"(?!)"
    thing, while_ = rf"(?:{known})", rf"mientra (?:{use})"
    shapes = [
        _WHEN,
        rf"{thing}(?:, {thing})*(?:,? y {thing})?",
        rf"para acompanar(?: (?:{_ONE}|el |la ){thing})?",
        rf"{while_}(?: {_ONE}{thing})?",
        rf"{_ONE}{thing} (?:{_WHEN}|{while_})",
    ]
    if any(_TO_GO in sentence for value in said for sentence in _sentences(value)):
        shapes += [
            rf"(?:tu (?:almuerzo|merienda) |{_ONE}{thing} )?{_TO_GO}",
            rf"{_TO_GO} a donde vaya",
        ]
    return any(re.fullmatch(shape, plain) for shape in shapes)
