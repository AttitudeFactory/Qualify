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

**What stays is decided by two questions to Haiku, and both must agree** (`unproven`,
`brand_style_fit`): the first one says what each phrase claims (`style_check`), without knowing
whose it is; the second one knows what the business sells. What either of them objects to never
stays, and neither does what one of them did not answer. An earlier closed list of words had to
have every word of an invitation, and with it none of the 67 phrases of four unseen businesses was
left: it only knew the moments of a food shop.

The code refuses by itself what can be checked: figures, places, times, promises, a description
that does not say only what the business sells and what it is for (`brand_style_sells`), and the
shapes with which a fact passes for an invitation (`facts_in_shape`): «bien crujientes», «con
miel». Those are shapes of the language, not words of a trade: do not grow them into one.

A name is not drawn and there is always a neutral one to change it for, so it keeps the stricter
rule: every word of it says how the style looks, invites, or is the owner's (`name_unproven`).
The pieces of the owner use `style_check` alone: nothing here changes them.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from typing import Any

from qualify_creative.layer_spec.schema import free_text_problems
from qualify_creative.layer_spec.text_rules import ContextSupport, claims_in, normalise, tokens

from qualify_api.creative.brand_style_names import only_looks
from qualify_api.creative.brand_style_sells import beside_what_is_sold, describes, sold
from qualify_api.creative.image_pipeline.style_check import (
    INVITATION,
    TextVerdict,
    judge,
    promises,
    proof,
    stated_words,
    states_something,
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
_MADE_WITH = frozenset({"con", "de", "a", "al", "sin", "en", "hoy", "cada"})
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
    """Whether the whole of `text` only invites or only speaks of colour, from a closed list. It
    only keeps the code from refusing them as a description: both questions still decide."""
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


# --- the shapes of a fact -------------------------------------------------------------------

#: How somebody does something, or with whom, and never what a thing has: «con calma».
_MANNER = _FEELINGS | frozenset(
    "amiga amigas amigo amigos calma compania emocion estilo familia ilusion libertad "
    "musica orgullo paciencia ritmo ternura tiempo tranquilidad acompanado "
    "acompanada juntos juntas".split()
)
#: They say how much of a quality something has: «bien crujientes», «más suave».
_HOW_MUCH = frozenset("bien muy mas menos tan super extra ultra".split())
#: «Con las manos», «con tus amigos»: with something the reader already has.
_ONES_OWN = frozenset(
    "el la los las tu tus su sus mi mis ti ella ellos ellas quien quienes un una "
    "otro otra otros otras".split()
)
#: Sentences that state something with any noun in them. Each one is a way of saying, not a word.
_SHAPES = re.compile(
    r"\b(?:a|hasta) (?:tu|su) (?:casa|mesa|puerta|oficina|barrio)\b"  # it gets there
    r"|\blleg\w+ (?:a|hasta|hoy|en|tal)\b"
    r"|\b(?:hay|tenemos|vendemos|hacemos|ofrecemos|incluye|trae)\b|\btambien\b|\by mas\b"
    r"|\bmira (?:que|cuant\w+)\b|\b(?:asi se|tal como|de verdad|por menos)\b"
    r"|\bel (?:doble|triple|mejor|unico)\b|\b(?:la|los|las) (?:mejor|unic)\w*\b"
    r"|\bun[oa]?\b.*\by\b.*\b(?:un[oa]?|otr[oa])$"  # «pide una y llévate otra»
    r"|\bun[oa] (?:para|por) \w+ y un[oa]\b"
    r"|^(?:al?|del?)(?: la| los| las)? \w+$"  # «al carbón», «a mano», «de la finca»
)
#: «Color que dura»: what the thing does. «Lo que te gusta» only speaks of the reader.
_THAT_DOES = re.compile(r"\w+ que (?:(?:no|se|te|la|lo|las|los|le|nos) )*(\w+)")
#: Food to take away is a service: the owner has to offer it.
_TO_GO = re.compile(r"\bpara llevar$")


def facts_in_shape(text: str, facts: Mapping[str, Any]) -> list[str]:
    """What `text` states by its shape, whatever its words are, that the owner did not say."""
    if proof(text, text, facts) is not None:
        return []
    plain = _plain(text)
    words = tokens(plain)
    # part of a sentence proves nothing: «a tu casa» is in «plantas para la casa»
    found = [m.group() for table in (_BRANDS, _DIET, _SHAPES) for m in table.finditer(plain)]
    found += [
        m.group()
        for m in _THAT_DOES.finditer(plain)
        if " que no " in m.group() or m[1] not in _INVITING | _MANNER | {"es"}
    ]
    said = [m.group() for m in _TO_GO.finditer(plain)]
    for at, (word, after) in enumerate(zip(words, words[1:], strict=False)):
        if not after.isalpha() or after in _INVITING | _MANNER or not stated_words(after):
            continue
        if word in _HOW_MUCH or (word == "con" and after not in _ONES_OWN):
            said.append(" ".join(words[at:]))
    said += beside_what_is_sold(plain, facts)
    return list(dict.fromkeys([*found, *(f for f in said if proof(f, text, facts) is None)]))


# --- the verdicts ---------------------------------------------------------------------------


def _kind(claim: str, listed: Iterable[Mapping[str, Any]]) -> str:
    """What the check called the phrase that `claim` is or is in; "" if no phrase has it."""
    said = " ".join(tokens(claim))
    kinds = [
        str(phrase.get("tipo"))
        for phrase in listed
        if said and f" {said} " in f" {' '.join(tokens(str(phrase.get('frase'))))} "
    ]
    return next((kind for kind in kinds if kind != INVITATION), INVITATION if kinds else "")


def _read(
    text: str, listed: Sequence[Mapping[str, Any]], facts: Mapping[str, Any]
) -> tuple[TextVerdict, list[str], list[str]]:
    """The verdict of `style_check` on a text, what it claims that the owner says and what not."""
    verdict = judge(text, listed, facts)

    def said(claim: str) -> bool:
        rest = _without_invitation(claim)
        return rest != normalise(claim) and proof(rest, text, facts) is not None

    proven = [c.text for c in verdict.claims if c.datum is not None or said(c.text)]
    return verdict, proven, [c.text for c in verdict.claims if c.text not in proven]


def _unread(text: str, listed: Sequence[Mapping[str, Any]]) -> list[str]:
    if not listed:
        return [f"the check read nothing in «{text}»"]
    return [] if read_whole(text, listed) else [f"«{text}» was not read whole"]


def unproven(text: str, listed: Sequence[Mapping[str, Any]], facts: Mapping[str, Any]) -> list[str]:
    """Why a phrase is not used after the first question; empty: the second one decides.
    `listed`: the phrases that `style_check` read in it, each with its kind.

    A service, an amount, a condition or a result needs the owner's data, and so does whatever our
    own rules see, called an invitation or not. A description needs it too, unless it only says
    what the business sells and what it is for."""
    if unread := _unread(text, listed):
        return unread
    verdict, proven, claims = _read(text, listed, facts)
    if promises(text):  # judged with its whole sentence
        return list(verdict.why)
    names = [*map(str, facts.get("productos") or ()), *sold(facts)]

    def states(claim: str) -> bool:
        kind = _kind(claim, listed)
        if kind not in (INVITATION, "producto"):
            return True
        if harmless(text):
            return False
        described = kind == INVITATION or describes(claim, facts)
        return not described or states_something(claim, text, names)

    why = [f"«{claim}» is not in the data" for claim in claims if states(claim)]
    owned = proven or proof(_without_invitation(text), text, facts) is not None
    if not why and not owned and claims_something(text):
        why.append(f"«{text}» was not verified")
    return why or [f"«{what}» is not in the data" for what in facts_in_shape(text, facts)]


def name_unproven(
    name: str, listed: Sequence[Mapping[str, Any]], facts: Mapping[str, Any]
) -> list[str]:
    """Why the style is not called `name`; empty: it says how it looks, or the owner said it."""
    if unread := _unread(name, listed):
        return unread
    verdict, proven, claims = _read(name, listed, facts)
    if promises(name):
        return list(verdict.why)
    if only_looks(name) or harmless(name):  # unless the check says that it is more than that
        claims = [c for c in claims if _kind(c, listed) not in (INVITATION, "producto")]
        return [f"«{claim}» is not in the data" for claim in claims]
    why = [f"«{claim}» is not in the data" for claim in claims]
    if not proven and proof(_without_invitation(name), name, facts) is not None:
        words = set(tokens(name))
    else:
        words = {w for claim in proven for w in tokens(claim)}
    if not why and (set(stated(name)) - words or (not proven and claims_something(name))):
        why.append(f"«{name}» was not verified")
    return why
