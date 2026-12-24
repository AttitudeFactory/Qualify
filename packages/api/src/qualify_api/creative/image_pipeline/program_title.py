"""The title that the program writes when no other can go on the image (m-25042550). It says
nothing that the owner did not: the product's name as they saved it, never cut nor all in capitals,
which no title takes (`as_a_title`); if there is no
product, or its name does not fit or is already beside it, `PROGRAM_TITLE`; and the business's name
only where that does not fit. When the title is all that the image says, the business's name goes
before `PROGRAM_TITLE`, which announces something that is not there. Never a sentence of theirs, an
offer, news, urgency, a question nor a promise.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Iterator

from qualify_creative.layer_spec.text_rules import tokens

PROGRAM_TITLE = "Les contamos"
#: `image_assets.params`, only when it is so: the image's title is one of these.
PROGRAM_TITLE_PARAM = "layer_program_title"
#: The same in the provenance of today's layer (`piece_layers.prompt_version`).
PROGRAM_TITLE_SUFFIX = "+titulo-del-programa"
#: the words of a name that keep no capital in the middle of it
_JOINERS = frozenset("a al con de del e el en la las los o para por sin u y".split())
_WORD = re.compile(r"[^\W\d_]+")
#: a Roman numeral from I to MMMCMXCIX, correctly written
_ROMAN = re.compile(r"M{0,3}(?:CM|CD|D?C{0,3})(?:XC|XL|L?X{0,3})(?:IX|IV|V?I{0,3})")
#: numerals that in the name of a business or a product are likelier a word or a name
_NOT_ROMAN = frozenset("MI DI LI LIV MIX".split())


def as_a_title(name: str) -> str:
    """A saved name as a title writes it: one all in capitals, with only its initials in capitals
    («TALLER ANDINO», «PAN DE CASA» -> «Taller Andino», «Pan de Casa»). What has no vowels, and a
    whole name of up to three letters, are initials already («JM», «BBQ», «JM Joyería»). A Roman
    numeral of two letters or more after the first word stays as it is («Juan Pablo II»)."""
    if not name.isupper() or sum(map(str.isalpha, name)) <= 3:
        return name

    def written(match: re.Match[str]) -> str:
        word, before = match[0], name[: match.start()]
        if before and before[-1].isspace() and word.lower() in _JOINERS:
            return word.lower()
        if len(word) == 1 and before[-1:] in ("'", "’") and before[:-1][-1:].isalpha():
            return word.lower()  # «MARY'S»
        if len(word) > 1 and word not in _NOT_ROMAN and _ROMAN.fullmatch(word):
            if _WORD.search(before):
                return word
        return word.capitalize() if re.search("[AEIOUÁÉÍÓÚÜ]", word) else word

    return _WORD.sub(written, name)


def program_titles(product: str, business: str, beside: Iterable[str]) -> Iterator[str]:
    """The titles, the best first; whoever draws them says which fits. `beside`: the image's other
    texts."""
    named, product, business = tokens(product), as_a_title(product), as_a_title(business)
    said = [words for text in beside if (words := tokens(text))]
    if named and not any(
        text[at : at + len(named)] == named for text in said for at in range(len(text))
    ):
        yield " ".join(product.split())
    ours = " ".join(business.split())
    yield from filter(None, (PROGRAM_TITLE, ours) if said else (ours, PROGRAM_TITLE))


__all__ = [
    "PROGRAM_TITLE",
    "PROGRAM_TITLE_PARAM",
    "PROGRAM_TITLE_SUFFIX",
    "as_a_title",
    "program_titles",
]
