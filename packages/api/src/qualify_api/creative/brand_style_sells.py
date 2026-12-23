"""What the owner says the business sells, and whether a description says only that (m-25042555).
Pure and free, and with no word of any trade: the only things it knows are the owner's.

Haiku calls «Flores para regalar» a description, and a description needs the owner's data. Asking
for every word of it left the unseen businesses with no phrase at all: nobody writes «para regalar»
in a florist's catalog. `describes` reads it as what it is: a thing, and what it is for.

- **The thing** has to be the owner's: what the sector says, the first word of a product's name
  («Ramo de rosas» is a «ramo»), or what gives the shop its name («floristería», flowers). With
  anything else beside it («Flores frescas», «Pan con miel») it says how the thing is.
- **What it is for** states nothing about the thing, unless the code sees something in it
  (`style_check.states_something`): «para pieles sensibles» does.

It approves nothing: both questions to Haiku still have the last word (`brand_style_texts`).
"""

from __future__ import annotations

import re
from collections.abc import Iterator, Mapping
from typing import Any, Final

from qualify_creative.layer_spec.text_rules import normalise, tokens

from qualify_api.creative.image_pipeline.style_check import stated_words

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
#: «Floristería», «arepera», «panadero»: the shop is named after what it sells.
_NAMED_AFTER: Final = re.compile(r"(\w{3,}?)(?:er(?:ia|a|o)s?|istas?)$")
#: How much longer than the thing its shop's name may be: «pan» and «panad-ería».
_LINK: Final = 3
#: From here on a phrase says when, for whom or for what.
_PURPOSE: Final = re.compile(r"\b(?:para|mientras|cuando|(?:a la )?hora de)\b")


def singular(text: str) -> str:
    """Without the last «s» of any word that ends in a vowel and it."""
    return re.sub(r"(?<=[aeiou])s\b", "", " ".join(text.split()))


def _items(sector: str) -> Iterator[str]:
    """Each thing the sector names, whole and without the ends that may be left out."""
    for sentence in re.split(r"[.!?\n]+", normalise(sector)):
        if not sentence.strip() or _NOT_PLAIN.search(sentence):
            continue
        for part in _ITEMS.split(sentence):
            item = _SHOP.sub("", " ".join(part.split()))
            while item:
                yield item
                shorter = _LEFT_OUT.sub("", item)
                item = "" if shorter == item else shorter


def _listed(value: Any) -> list[str]:
    return [str(v) for v in value] if isinstance(value, list | tuple) else [str(value or "")]


def sold(facts: Mapping[str, Any]) -> list[str]:
    """What the owner says the business sells, as it is written and in singular. `facts`: what the
    owner saved (`known_facts`)."""
    things = list(_items(str(facts.get("a_que_se_dedica") or "")))
    return list(dict.fromkeys([*things, *map(singular, things)]))


def _named_after(sector: str) -> set[str]:
    """«florist» of «floristería»: how the names of what such a shop sells begin."""
    words = [w for item in _items(sector) for w in tokens(item)[:1]]
    return {m[1] for m in map(_NAMED_AFTER.match, words) if m}


def _is_sold(part: str, facts: Mapping[str, Any]) -> bool:
    if singular(part) in sold(facts):
        return True
    shops = _named_after(str(facts.get("a_que_se_dedica") or ""))
    heads = {
        stem
        for name in _listed(facts.get("productos"))
        for word in tokens(name)[:1]
        for stem in stated_words(word)
    }

    def of_the_shop(stem: str, name: str) -> bool:
        return len(stem) >= 3 and name.startswith(stem) and len(name) - len(stem) <= _LINK

    first, *rest = [w for w in tokens(part) if stated_words(w)]
    [stem] = stated_words(first)
    known = stem in heads or any(of_the_shop(stem, shop) for shop in shops)
    # «arreglos florales» of a florist: an adjective made from the same word
    return known and all(len(w) > 3 and any(shop[:4] == w[:4] for shop in shops) for w in rest)


def beside_what_is_sold(text: str, facts: Mapping[str, Any]) -> list[str]:
    """What `text` puts right beside a thing the business sells: how it is («flores frescas») or
    another thing that it may not sell («flores y chocolates»)."""
    words = tokens(normalise(text))
    found: list[str] = []
    for at, word in enumerate(words):
        if not stated_words(word) or not _is_sold(word, facts):
            continue
        joined = words[at + 1 : at + 2] in (["y"], ["e"])
        after = words[at + 2 if joined else at + 1 :][:1]
        if not after or not stated_words(after[0]) or _PURPOSE.fullmatch(after[0]):
            continue
        if not _is_sold(after[0] if joined else f"{word} {after[0]}", facts):
            found.append(" ".join([word, *(["y"] if joined else []), *after]))
    return found


def describes(claim: str, facts: Mapping[str, Any]) -> bool:
    """Whether `claim` only names what the business sells and what it is for."""
    thing = _PURPOSE.split(re.sub(r"[¡!¿?.…]+", " ", normalise(claim)), maxsplit=1)[0]
    parts = [part for part in _ITEMS.split(thing) if stated_words(part)]
    return all(_is_sold(part, facts) for part in parts)
