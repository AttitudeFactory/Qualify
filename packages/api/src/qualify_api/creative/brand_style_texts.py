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

A style's name is never drawn on a piece, but the owner reads it: it goes through the same rules
(`name_problems`) and the same check, and one that fails is changed for a neutral one
(`brand_style_names`).

Tables never cover every way to invent something («Apto para celíacos»): what passes here goes to
`style_check` (Haiku), and `unproven` reads its answer for these short phrases. The lists that
let something through are the closed ones. Haiku calls «producto» almost anything that describes,
so `harmless` lists what only invites or only speaks of colour. And it may call «Con miel» an
invitation, so an invitation is one only if every word of it is in `_INVITING`: with any other
(`stated`), the phrase needs the owner's data. `brand_style_moments.ordinary` is the third closed
list: what the owner says the business sells, and an ordinary moment to use it.

**The closed lists only keep the code from refusing by itself.** They never let through what Haiku
objects to: a phrase it read as a service, an amount, a condition or a result (`objected`), one it
did not read, or one that `brand_style_fit` says does not suit the business. The pieces of the
owner use `style_check` alone: nothing here changes them. The measurement's human
column is what counts.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Iterable, Mapping
from typing import Any

from qualify_creative.layer_spec.schema import free_text_problems
from qualify_creative.layer_spec.text_rules import ContextSupport, claims_in, normalise, tokens

from qualify_api.creative.brand_style_moments import ordinary
from qualify_api.creative.brand_style_names import only_looks
from qualify_api.creative.image_pipeline.style_check import (
    INVITATION,
    TextVerdict,
    promises,
    proof,
    stated_words,
)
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
#: Brands everybody knows and that are no ordinary word. It is not the barrier and does not need to
#: grow: a name with a word that does not say how it looks needs the owner's data (`unproven`).
_BRANDS = re.compile(
    r"\b(?:coca[ -]?cola|pepsi|sprite|fanta|postobon|red ?bull|nestle|nutella|oreo|milo|ferrero"
    r"|hershey\w*|m ?& ?m|starbucks|mc ?donald\w*|kfc|burger king|domino'?s|juan valdez"
    r"|kinder|nike|adidas|gucci|chanel|louis vuitton|prada|dior|versace|hermes|tiffany|zara|lacoste"
    r"|levi'?s|disney|pixar|marvel|barbie|hello kitty|pokemon|lego|mario bros|netflix|spotify"
    r"|tik ?tok|instagram|facebook|whatsapp|youtube|google|samsung|iphone|ferrari|harley\w*)\b"
)


def name_problems(name: str, owner: OwnerData, support: ContextSupport) -> list[str]:
    """Why a style cannot be called `name`. How it looks is never a reason."""
    if only_looks(name):
        return []
    plain = normalise(name)
    claims = claims_in(name, product_names=())
    found = [f"{claims.words_for(kind)}» ({kind}" for kind in sorted(_OFFERS & claims.types)]
    found += [f"{sentence}» (promise" for sentence in promises(name)]
    for kind, table in (("price", _AMOUNT), ("promise", _DIET), ("another brand", _BRANDS)):
        found += [f"{match.group()}» ({kind}" for match in table.finditer(plain)]
    return [f"«{what})" for what in found] + phrase_problems(name, owner, support)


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
#: The only words of a phrase that states nothing: who it is for, a verb that invites, the mood.
#: What the product has, how it is made, when, where or for how much is never here, nor a word
#: that could be («momento» of «preparado al momento», «noche» of «abierto de noche»).
_INVITING = frozenset(
    "a al asi con contigo cuando de del el ella en es esta la las le lo los mi mis muy nos o para "
    "por que quien se si su sus te ti tu tus tuya tuyas tuyo tuyos un una y ya "
    "acercate anda animate antojate anima asomate comparte compartir compartela compartelo conoce "
    "conocela conocelo dale darte date descubre descubrela descubrelo disfruta disfrutala "
    "disfrutalo disfrutar elige escoge llevar llevarte llevate llevatela llevatelo mira mirala "
    "miralo pasa pasate pide pidela pidelo prueba probar pruebala pruebalo quieras quieres saborea "
    "saboreala saborealo toca va ven "
    "alegria amigas amigos amor antojo antojos aprieta calma capricho carino familia favorita "
    "favorito ganas gusto gustos hambre merece mereces plan provoca rica rico sonrisa".split()
)
#: «Pide una y llévate una», «lleva uno y el otro para ti»: one more for the price of one.
_ONE_MORE = re.compile(r"\bun[ao]?\b.*\bun[ao]?\b|\bun[ao]\b.*\bllev\w*|\by llev\w* un[ao]?\b")


def _plain(text: str) -> str:
    return re.sub(r"[¡!¿?.…]+", "", normalise(text)).strip()


def harmless(text: str) -> bool:
    """Whether the whole of `text` only invites or only speaks of colour, from a closed list. What
    is not in it is not a lie: it needs the owner's data, as any other phrase."""
    plain = _plain(text)
    known = _INVITES.fullmatch(plain) or _LOOKS.fullmatch(plain)
    return bool(known) and not promises(text) and not claims_something(text)


def stated(text: str) -> list[str]:
    """The words of `text` that are more than an invitation, whatever the check called it."""
    plain = _plain(text)
    found = [w for w in tokens(plain) if w[0].isalnum() and w not in _INVITING]
    if _ONE_MORE.search(plain):
        found.append("una")
    return list(dict.fromkeys(found))


def _without_invitation(claim: str) -> str:
    """«para llevar» of «Pídelo para llevar»."""
    return re.sub(rf"^(?:{_VERB})\b[ ,]*", "", normalise(claim))


def objected(listed: Iterable[Mapping[str, Any]]) -> list[str]:
    """The phrases of a text that the check read as something a customer can hold the business to:
    whatever is not an invitation nor a description of the product, which the code proves."""
    return [str(p.get("frase")) for p in listed if p.get("tipo") not in (INVITATION, "producto")]


#: Left out of a phrase, they turn around what is left of it.
_TURNS = frozenset({"no", "sin", "ni"})


def read_whole(text: str, listed: Iterable[Mapping[str, Any]]) -> bool:
    """Whether the phrases that the check read in `text` have all of it that says something."""
    words = [w for w in tokens(text) if w[0].isalnum()]
    read: set[int] = set()
    for phrase in listed:
        said = [w for w in tokens(str(phrase.get("frase"))) if w[0].isalnum()]
        for i in range(len(words) - len(said) + 1):
            if words[i : i + len(said)] == said:
                read.update(range(i, i + len(said)))
    left = [w for i, w in enumerate(words) if i not in read]
    return not (_TURNS.intersection(left) or stated_words(" ".join(left)))


def _overruled(verdict: TextVerdict, objections: Collection[str]) -> bool:
    """Whether the check says more against a text than a closed list of ours may let through: it did
    not read it, or it objected to something that the owner did not say."""
    if not verdict.accepted and not verdict.claims:
        return True
    unsaid = [c.text for c in verdict.claims if c.datum is None]
    return any(claim in o or o in claim for claim in unsaid for o in objections)


def name_unproven(
    name: str, verdict: TextVerdict, facts: Mapping[str, Any], objections: Collection[str] = ()
) -> list[str]:
    """Why the style is not called `name`; empty: it says how it looks, or the owner said it."""
    if only_looks(name) and not _overruled(verdict, objections):
        return []
    return unproven(name, verdict, facts, objections)


def unproven(
    text: str, verdict: TextVerdict, facts: Mapping[str, Any], objections: Collection[str] = ()
) -> list[str]:
    """Why a phrase is not used; empty: it states nothing, or the owner said it.

    A promise is judged by `style_check` alone. A reading that listed nothing where our own rules
    see a fact verifies nothing. `objections`: what the check read as more than a description
    (`objected`), which no list of ours overrules."""
    overruled = _overruled(verdict, objections)
    if (harmless(text) or ordinary(text, facts)) and not overruled:
        return []
    if overruled and not verdict.claims:
        return list(verdict.why)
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
    if not why and (set(stated(text)) - words or (not proven and claims_something(text))):
        why.append(f"«{text}» was not verified")
    return why
