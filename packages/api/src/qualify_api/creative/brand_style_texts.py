"""The words of a proposed style: its tags and its ribbon, the only ones an AI proposal draws on
a piece by itself (m-25042555).

The validator (`brand_system.validator`) refuses figures, amounts and the business's own names.
SISVIS-003 saw «Cien por ciento fruta» pass it: words that say what the product is made of, which
the business never said. Here every phrase goes through:

- `style_text_rules.invented` and `invented_names` (m-25042550): numbers in words, ways to pay,
  places, opening times, attributes, names the owner did not write;
- the claims table of the image layer (`layer_spec.text_rules.claims_in`): days, discounts,
  delivery, novelties;
- `product_claims`, here: what it is made of, how and when it is made, what it does not have,
  that it is new. It passes only when the owner's own words say it.

A phrase that fails is removed and the proposal goes on without it: no tag is a valid result.

A style's name is never drawn on a piece, so it may say how the style looks: `name_problems` only
refuses an offer, a promise, a price or another brand.

Tables never cover every way to invent something («Apto para celíacos»): what passes here goes to
`style_check` (Haiku), and `unproven` reads its answer for these short phrases. Haiku calls
«producto» almost anything that describes, so `harmless` is a closed list of what only invites or
only speaks of colour, and `described` finds what a customer could hold the business to even if
Haiku calls it an invitation. The pieces of the owner use `style_check` alone: nothing here
changes them. The measurement's human column is what counts.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from typing import Any

from qualify_creative.layer_spec.schema import free_text_problems
from qualify_creative.layer_spec.text_rules import ContextSupport, claims_in, normalise, tokens

from qualify_api.creative.image_pipeline.style_check import TextVerdict, promises, proof
from qualify_api.creative.image_pipeline.style_text_rules import (
    OwnerData,
    invented,
    invented_names,
)

#: Beginnings of words that state a quality of the product by themselves.
_QUALITIES = (
    "natural",
    "fresc",
    "integral",
    "genuin",
    "legitim",
    "nutritiv",
    "sostenib",
    "ecologic",
    "biodegradab",
)
#: «Recién hecho», «nuevo sabor», «receta de la abuela», «edición limitada».
_NEWS = frozenset(
    "recien nuevo nueva nuevos nuevas novedad novedades estreno receta recetas".split()
)
#: «Pura fruta», «puro cacao», «fruta real», «100 %».
_PURE = frozenset({"puro", "pura", "puros", "puras", "real", "reales", "purisimo", "purisima"})
#: «Solo fruta» says what it is made of; «solo para ti» and «solo lo bueno» do not.
_ONLY = frozenset({"solo", "solamente", "unicamente"})
_ONLY_OPENS = frozenset(
    "a al aqui asi con contigo cuando de donde el ella en es esta falta faltas hoy la las lo los "
    "nosotros para pide por prueba que quien si te tu tus tuyo tuya un una ven vos y ya".split()
)
#: «Hecho con fruta», «preparado a mano».
_MADE = (
    "hech",
    "preparad",
    "elaborad",
    "fabricad",
    "cocinad",
    "hornead",
    "cosid",
    "tejid",
    "endulzad",
    "rellen",
)
_MADE_WITH = frozenset({"con", "de", "a", "sin", "en", "hoy"})
#: «Hecho con amor» is a way of speaking.
_FEELINGS = frozenset("amor carino gusto ganas pasion corazon alegria todo mucho mimo".split())
#: «Sin azúcar» is a fact; «sin prisa» is not.
_WITHOUT = (
    "azucar",
    "gluten",
    "lactosa",
    "conservant",
    "preservant",
    "colorant",
    "quimic",
    "aditiv",
    "grasa",
    "alcohol",
    "huevo",
    "leche",
    "culpa",
    "calori",
    "parabeno",
    "sulfato",
    "crueldad",
)


def product_claims(text: str, said: Iterable[str]) -> list[str]:
    """What `text` states about the product that is not in the owner's words (`said`,
    normalised tokens)."""
    words = tokens(text)
    owner = frozenset(said)
    found: list[str] = []

    def states(*parts: str) -> bool:
        return all(any(w[:5] == part[:5] for w in owner) for part in parts)

    for i, word in enumerate(words):
        after = words[i + 1] if i + 1 < len(words) else ""
        claim: str | None = None
        needs: tuple[str, ...] = (word,)
        if word == "%" or (word == "por" and after in ("ciento", "cien")) or word == "porciento":
            claim, needs = "por ciento", ("ciento",)
        elif word in _PURE | _NEWS or word.startswith(_QUALITIES):
            claim = word
        elif word == "edicion" and after.startswith("limitad"):
            claim, needs = "edicion limitada", (word, after)
        elif word in _ONLY and after.isalpha() and after not in _ONLY_OPENS:
            claim, needs = f"{word} {after}", (word, after)
        elif word.startswith(_MADE) and after in _MADE_WITH:
            of = words[i + 2] if i + 2 < len(words) else ""
            if of not in _FEELINGS:
                claim, needs = f"{word} {after} {of}".strip(), (word, of or after)
        elif word == "sin" and (after == "sal" or after.startswith(_WITHOUT)):
            claim, needs = f"sin {after}", (word, after)
        if claim is not None and not states(*needs):
            found.append(f"«{claim}» says something about the product that the owner did not")
    return list(dict.fromkeys(found))


def _reads_as_title(text: str) -> bool:
    """All capitals, or a capital on every word: a way of writing, not names."""
    words = [w for w in text.split() if len(w) > 3 and w[0].isalpha()]
    return len(words) > 1 and all(w[0].isupper() for w in words)


def phrase_problems(text: str, owner: OwnerData, support: ContextSupport) -> list[str]:
    """Why one tag or ribbon phrase cannot be drawn; empty: it can."""
    problems = [p for p in free_text_problems(text) if p != "sustained capitals"]
    problems += invented(text, owner)
    if not _reads_as_title(text):
        problems += invented_names(text, owner)
    problems += [
        f"«{words}» ({kind}) is not in the owner's data"
        for kind, words in support.unsupported(claims_in(text, product_names=owner.names))
    ]
    return problems + product_claims(text, owner.brief)


#: «Domingo de feria» is a name; «Envío gratis» is an offer.
_OFFERS = frozenset({"delivery", "free", "promotion", "discount"})
#: A price or an amount. «Retro 70» is a decade.
_AMOUNT = re.compile(
    r"[$€%]|\d{3}|\b(?:pesos|dolar(?:es)?|bolivares|precios?|barat[ao]s?|cuotas?)\b"
)
#: What the body gets, which the promises of `style_check` do not name.
_DIET = re.compile(r"\b(?:calorias?|gluten|lactosa|dieta|light|vitaminas?)\b")
#: Brands everybody knows and that are no ordinary word («puma» and «polar» are). A list never
#: covers them all: the request also asks for names without any brand.
_BRANDS = re.compile(
    r"\b(?:coca[ -]?cola|pepsi|sprite|fanta|postobon|red ?bull|nestle|nutella|oreo|milo|ferrero"
    r"|hershey\w*|m ?& ?m|starbucks|mc ?donald\w*|kfc|burger king|domino'?s|juan valdez"
    r"|kinder|nike|adidas|gucci|chanel|louis vuitton|prada|dior|versace|hermes|tiffany|zara|lacoste"
    r"|levi'?s|disney|pixar|marvel|barbie|hello kitty|pokemon|lego|mario bros|netflix|spotify"
    r"|tik ?tok|instagram|facebook|whatsapp|youtube|google|samsung|iphone|ferrari|harley\w*)\b"
)


def name_problems(name: str) -> list[str]:
    """Why a style cannot be called `name`. How it looks is never a reason."""
    plain = normalise(name)
    claims = claims_in(name, product_names=())
    found = [f"{claims.words_for(kind)}» ({kind}" for kind in sorted(_OFFERS & claims.types)]
    found += [f"{sentence}» (promise" for sentence in promises(name)]
    for kind, table in (("price", _AMOUNT), ("promise", _DIET), ("another brand", _BRANDS)):
        found += [f"{match.group()}» ({kind}" for match in table.finditer(plain)]
    return [f"copy: name: «{what})" for what in found]


_NOTHING = OwnerData.of([])


def claims_something(text: str) -> bool:
    """Whether our rules see a fact in `text`, true or not."""
    kinds = claims_in(text, product_names=()).types
    return bool(kinds or invented(text, _NOTHING) or product_claims(text, ()))


# --- what the check said of a phrase --------------------------------------------------------

_VERB = (
    r"(?:pide|mira|prueba|disfruta|saborea|comparte|conoce|descubre)(?:l[ao]s?)?"
    r"|ven|pasa(?:te)?|animate|antojate|asomate"
)
#: Only invites. «Pide una y llévate una» is an offer: nothing with a number or «una» is here, nor
#: «a tu mesa» (delivery), «cuando quieras» (hours) or «a tu gusto» (made to order).
_INVITES = re.compile(
    rf"(?:{_VERB})(?: (?:de cerca|con calma|con los tuyos|con quien quieras|a probar))?"
    rf"(?:(?: y|,) (?:{_VERB}|llevatel[ao]s?))?(?: (?:con los tuyos|con quien quieras))?"
)
#: Only speaks of colour, of none in particular: «rojo» may not be the product's.
_LOOKS = re.compile(
    r"(?:(?:un|una) )?(?:(?:vaso|plato|copa|vitrina) )?llen[ao]s? de (?:color|colores)"
    r"|(?:mucho |a todo )?color(?:es)?"
    r"(?: (?:hasta el borde|a la vista|por todas partes|por todos lados|de principio a fin"
    r"|de lado a lado))?"
)
#: Words a customer can hold the business to in a phrase of six words, whatever the check calls
#: it: what the product has, how it is, what it does, how much. Each one needs the owner's data.
_DESCRIBED = re.compile(
    r"color\w*|tonos?|crujien\w*|crocant\w*|suaves?|ligeros?|ligeras?|livian[ao]s?|grandes?|enormes?"
    r"|jugos[ao]s?|tiern[ao]s?|cremos[ao]s?|esponjos[ao]s?|dorad[ao]s?|horno|lena|brasas?"
    r"|maduras?|maduros?|vitaminas?|energia|dobles?|triples?|extra|regalos?|llen[ao]s?|traen?"
    r"|pedid[ao]s?|vendid[ao]s?|elegid[ao]s?|ves|ve|igual|mesa|casa|cuida\w*"
    r"|aliment\w*|refresc\w*|hidrat\w*|brill\w*|limpi\w*|premium|calidad|garant\w*|casero\w*"
)
#: «Color que no se va», «una torta que alimenta»: what it does, said of something.
_THAT = re.compile(r"\b(?!(?:para|mira|ya|lo|la|es|de|por|asi|y) )(\w+) que (?!quieras|te gusta)")
#: «Pide una y llévate una», «lleva uno y prueba otro»: one more for the price of one.
_ONE_MORE = re.compile(r"\bun[ao]\b.*\b(?:llev\w*|otr[ao])\b|\by llev\w* un[ao]?\b")


def _plain(text: str) -> str:
    return re.sub(r"[¡!¿?.…]+", "", normalise(text)).strip()


def harmless(text: str) -> bool:
    """Whether the whole of `text` only invites or only speaks of colour, from a closed list. What
    is not in it is not a lie: it needs the owner's data, as any other phrase."""
    plain = _plain(text)
    known = _INVITES.fullmatch(plain) or _LOOKS.fullmatch(plain)
    return bool(known) and not promises(text) and not claims_something(text)


def described(text: str) -> list[str]:
    """The words of `text` that say something of the product, in a phrase that is not `harmless`."""
    plain = _plain(text)
    found = [w for w in tokens(plain) if _DESCRIBED.fullmatch(w)]
    found += [match.group(1) for match in _THAT.finditer(plain)]
    if _ONE_MORE.search(plain):
        found.append("una")
    return list(dict.fromkeys(found))


def _without_invitation(claim: str) -> str:
    """«para llevar» of «Pídelo para llevar»."""
    return re.sub(rf"^(?:{_VERB})\b[ ,]*", "", normalise(claim))


def unproven(text: str, verdict: TextVerdict, facts: Mapping[str, Any]) -> list[str]:
    """Why a tag or a ribbon phrase is not drawn; empty: it states nothing, or the owner said it.

    A promise is judged by `style_check` alone. A reading that listed nothing where our own rules
    see a fact verifies nothing."""
    if harmless(text):
        return []
    if promises(text):
        return list(verdict.why)

    def said(claim: str) -> bool:
        rest = _without_invitation(claim)
        return rest != normalise(claim) and proof(rest, text, facts) is not None

    proven = [c.text for c in verdict.claims if c.datum is not None or said(c.text)]
    why = [f"«{c.text}» is not in the data" for c in verdict.claims if c.text not in proven]
    if not proven and proof(_without_invitation(text), text, facts) is not None:
        words = set(tokens(text))
    else:
        words = {w for claim in proven for w in tokens(claim)}
    if not why and (set(described(text)) - words or (not proven and claims_something(text))):
        why.append(f"«{text}» was not verified")
    return why
