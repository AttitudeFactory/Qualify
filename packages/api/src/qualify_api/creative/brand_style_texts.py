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

A style's name is not drawn, but the owner reads it: `name_problems` refuses the ones that promise
money or delivery.

Tables never cover every way to invent something («Apto para celíacos»): what passes here goes to
`style_check` (Haiku) with the name, and the measurement's human column is what counts.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping

from qualify_creative.layer_spec.schema import free_text_problems
from qualify_creative.layer_spec.text_rules import ContextSupport, claims_in, tokens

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


def name_problems(name: str, support: ContextSupport) -> list[str]:
    """Why a style cannot be called `name`."""
    return [
        f"copy: name: «{words}» ({kind}) is not in the owner's data"
        for kind, words in support.unsupported(claims_in(name, product_names=()))
        if kind in _OFFERS
    ]


_NOTHING = OwnerData.of([])


def claims_something(text: str, *, name: bool = False) -> bool:
    """Whether our rules see a fact in `text`, true or not. Of a style's `name`, only offers."""
    kinds = claims_in(text, product_names=()).types
    if name:
        return bool(_OFFERS & kinds)
    return bool(kinds or invented(text, _NOTHING) or product_claims(text, ()))


def tone_problems(
    tone: Mapping[str, object], owner: OwnerData, support: ContextSupport
) -> list[str]:
    """The problems of a proposal's `tone` document (`tags` and `ticker`)."""
    tags, ticker = tone.get("tags") or {}, tone.get("ticker") or []
    drawn = [(f"tone.tags.{k}", v) for k, v in tags.items()]  # type: ignore[attr-defined]
    drawn += [(f"tone.ticker.{i}", v) for i, v in enumerate(ticker)]  # type: ignore[arg-type]
    return [
        f"copy: {where}: {problem}"
        for where, text in drawn
        for problem in phrase_problems(str(text), owner, support)
    ]
