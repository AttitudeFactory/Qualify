"""What a text written for a recipe of the brand's style may not say (m-25042550): anything the
owner did not give us. `style_layer` runs these checks on every slot, on top of the catalog's
free-text rules (`free_text_problems`) and the claims rule (`unsupported_claims`).

Small explicit tables over normalised tokens. They catch the inventions that cost the business
something — a number, a place, a payment method, a certificate — not every loose adjective:
that is what the measurement's human column is for (`packages/api/evals/capa_estilo`)."""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass

from qualify_creative.layer_spec.text_rules import WRITTEN, tokens

#: Written numbers that are also articles or everyday words.
_NUMBER_WORDS = WRITTEN - {"un", "uno", "una", "medio"}
#: Ways to pay, order or follow: a fact of the business, never decoration.
_CHANNELS = frozenset(
    "nequi daviplata bancolombia bancamiga banesco mercantil zelle binance paypal bizum pse visa "
    "mastercard redpagos abitab efectivo tarjeta tarjetas transferencia transferencias credito "
    "cuotas contraentrega whatsapp instagram facebook tiktok telegram web rappi pedidosya".split()
)
#: Beginnings of words that state something verifiable about the product or the business.
_ATTRIBUTES = (
    "organic",
    "vegan",
    "vegetarian",
    "gluten",
    "artesanal",
    "caser",
    "certific",
    "garanti",
    "importad",
    "premiad",
    "exclusiv",
    "autentic",
    "medicinal",
    "saludable",
)
#: The template's own markup, links and hidden characters.
_MARKUP = re.compile(r"[|\[\]*_<>{}\\\u200b-\u200f\u202a-\u202e]|https?:|www\.|\.com\b|@")
_UNITS = (
    frozenset({"g", "gr", "grs", "gramo", "gramos"}),
    frozenset({"kg", "kilo", "kilos"}),
    frozenset({"l", "lt", "litro", "litros"}),
    frozenset({"ml", "mililitros"}),
    frozenset({"m2", "metros"}),
    frozenset({"und", "unidad", "unidades"}),
)
_LINKS = frozenset({"de", "y", "con", "por", "x", "en", "para"})
_WORD = re.compile(r"[^\W\d_]+")
_SENTENCE_END = re.compile(r"[.!?…:¡¿]")


@dataclass(frozen=True)
class OwnerData:
    """The words the owner gave us. `brief`: about this piece (topic, products, approved
    caption); `known`: that plus the business's name, sector and saved data."""

    brief: frozenset[str]
    known: frozenset[str]

    @classmethod
    def of(cls, brief: Iterable[str], business: Iterable[str]) -> OwnerData:
        said = frozenset(t for text in brief for t in tokens(text))
        return cls(said, said | {t for text in business for t in tokens(text)})


def _names(text: str) -> list[str]:
    """Capitalised words that do not open a sentence."""
    found, end = [], 0
    for match in _WORD.finditer(text):
        opens = end == 0 or bool(_SENTENCE_END.search(text[end : match.start()]))
        if match.group()[0].isupper() and not opens:
            found.append(match.group())
        end = match.end()
    return found


def invented(text: str, owner: OwnerData) -> list[str]:
    """What `text` states that the owner's data does not (empty: nothing)."""
    out = []
    if _MARKUP.search(text):
        out.append("symbols, links or accounts are not allowed")
    words = tokens(text)
    for word in dict.fromkeys(words):
        if (word[0].isdigit() or word in _NUMBER_WORDS) and word not in owner.brief:
            out.append(f"the number «{word}» is not in the data")
        elif word in _CHANNELS and word not in owner.known:
            out.append(f"«{word}» is not in the data: the business did not say it")
        elif word.startswith(_ATTRIBUTES) and not any(
            w.startswith(_ATTRIBUTES) and w[:5] == word[:5] for w in owner.brief
        ):
            out.append(f"«{word}» is a claim that is not in the data")
    for name in dict.fromkeys(_names(text)):
        if not set(tokens(name)) <= owner.known:
            out.append(f"the name «{name}» is not in the data")
    return out


def ungrounded_seal(text: str, owner: OwnerData) -> list[str]:
    """A seal repeats a datum («400 g»): every word of it must be the owner's."""
    out = []
    for word in tokens(text):
        same = next((u for u in _UNITS if word in u), frozenset({word}))
        if word.isalnum() and word not in _LINKS and not same & owner.brief:
            out.append(f"the seal says «{word}», which is not in the data")
    return out


def names_product(text: str, product_names: Iterable[str]) -> bool:
    """Whether a headline names one of the products, singular or plural."""
    said = {w[:5] for w in tokens(text) if len(w) > 2}
    names = [{w[:5] for w in tokens(name) if len(w) > 2} for name in product_names]
    names = [n for n in names if n]
    return not names or any(said & n for n in names)
