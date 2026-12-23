"""What a customer should know of the thing in a photo, written in the sentence of its scene
(m-25042550): «Un pan redondo recién cortado sobre una tabla de madera, sin leche ni huevo».

Alone, «Sin leche ni huevo» does not say of what, and `style_scene_clauses.stands_alone` leaves it
out. Beside the name of the thing it says what the owner wrote: «Pan redondo» is the title, and the
part for the customer goes word for word and whole. Here is which parts can go like that
(`said_of_the_thing`) and how a neighbor would name the thing (`plain_name`): what it is, what it is
of and how it looks, never what the scene says of it. In any doubt neither gives anything, and the
sentence stays closed."""

from __future__ import annotations

import re
from collections.abc import Sequence

from qualify_api.creative.image_pipeline import style_scene_clauses as clauses

#: The adjectives that usually go before the thing («una deliciosa torta»): with another word after
#: it, one of them is not taken for its name.
QUALITY = re.compile(
    r"gran|grandes?|buen[oa]?s?|mal[oa]?s?|nuev[oa]s?|viej[oa]s?|antigu[oa]s?|pequen[oa]s?"
    r"|lind[oa]s?|bonit[oa]s?|bell[oa]s?|ric[oa]s?|dulces?|fin[oa]s?|fresc[oa]s?|larg[oa]s?"
    r"|autentic[oa]s?|verdader[oa]s?|elegantes?|impresionantes?|tradicional(?:es)?|artesanal(?:es)?"
    r"|(?:primer|segund|tercer|ultim|unic)[oa]?s?|mejor(?:es)?|\w+(?:os[oa]|isim[oa]|ble)s?"
)
#: the ones that are never the name of a thing: the word after them is
_ONLY_BEFORE = re.compile(
    r"gran|buen[oa]?s?|(?:pequen|lind|bonit|bell|hermos|precios|delicios|sabros)[oa]s?"
)
_ARTICLES = clauses._A | clauses._THE
#: «una vitrina llena de aretes»: what it holds is the thing
_FULL = re.compile(r"(?:llen|replet|cargad)[oa]s?")
#: the only adjectives that stay in the name: a color or a shape that the photo shows
_LOOKS = re.compile(
    r"(?:blanc|negr|roj|amarill|rosad|morad|oscur|clar|redond|cuadrad|ovalad)[oa]s?|azul(?:es)?"
    r"|verdes?|gris(?:es)?|rectangular(?:es)?|triangular(?:es)?"
)
#: how the thing is in this photo, that nobody misses in its name
_FOR_NOW = re.compile(
    r"(?:encendid|apagad|partid|cortad|abiert|servid|apilad|doblad|colgad|apoyad|acomodad|puest"
    r"|colocad|tendid|dormid|sentad|acostad|hornead|decorad|rodead)[oa]s?|recien|\w+(?:a|ie|ye)ndo(?:se)?"
)
#: where the name ends: what is next says with what the thing is, or where
_ENDS = frozenset(
    "con en sobre junto para a al bajo entre por sin y e o u ante tras frente dentro encima "
    "debajo delante detras desde hacia mientras que".split()
)
#: without one of these the name would say that it is what it is not
_NOT_ONE = re.compile(r"(?:fals|sintetic|vegan|hidraulic)[oa]s?|artificial(?:es)?|vegetal(?:es)?")
#: «los martes recogemos la ropa»: what the business does
_WE_DO = re.compile(r"(?!(?:ult|prox|max|min|opt)im)\w{3,}(?:amos|emos|imos)")
#: what the business is, wants or needs is not what it does for a customer
_OF_US = frozenset(
    "somos fuimos seremos vamos queremos podemos debemos necesitamos sabemos creemos pensamos "
    "buscamos perdimos".split()
)
_INFINITIVE = re.compile(r"\w{2,}[aei]r(?:se|l[oa]s?)?")
_MONTHS = frozenset(
    "enero febrero marzo abril mayo junio julio agosto septiembre octubre noviembre "
    "diciembre".split()
)


def _first(whole: Sequence[str], part: Sequence[str]) -> int:
    """Where some words begin among others; -1 when they are not there."""
    ends = range(len(whole) - len(part) + 1) if part else ()
    return next((i for i in ends if list(whole[i : i + len(part)]) == list(part)), -1)


def plain_name(scene: str, shared: str) -> str:
    """The thing of a scene as its title: «Aretes» of «Una vitrina llena de aretes sobre terciopelo
    negro». Only with words that both models gave for it (`shared`). An adjective that is not of
    its look goes out, and with it what it was of («Bolso» of «Un bolso de cuero vegetal»). ""
    when it is not known which word is the thing."""
    raw = scene.split()
    each = [clauses._words(word) for word in raw]
    if any(len(word) != 1 for word in each):
        return ""
    words, both = [word for (word,) in each], clauses._words(shared)
    at = _first(words, both)
    if at < 0:
        return ""

    def thing(i: int) -> int:
        while i < len(words) and (words[i] in _ARTICLES or _ONLY_BEFORE.fullmatch(words[i])):
            i += 1
        return i

    at = thing(at)
    if len(words) > at + 2 and _FULL.fullmatch(words[at + 1]) and words[at + 2] == "de":
        at = thing(at + 3)
    if at >= len(words) or words[at] not in both or _is_no_name(words[at]):
        return ""
    if QUALITY.fullmatch(words[at]) and words[at + 1 : at + 2] not in ([], ["de"]):
        return ""
    ends, i = [at + 1], at + 1  # where the name may end, the shortest first
    while i < len(words):
        if words[i] in _ENDS or _FOR_NOW.fullmatch(words[i]):
            break
        if words[i] == "de":
            if i + 1 == len(words) or _is_no_name(words[i + 1]):
                break
            i += 2
        elif _LOOKS.fullmatch(words[i]):
            i += 1
        else:
            if _NOT_ONE.fullmatch(words[i]):
                return ""
            while len(ends) > 1 and "de" in words[ends[0] : ends[-1]]:  # «de cuero vegetal»
                ends.pop()
            break
        ends.append(i)
    end = next(end for end in reversed(ends) if set(words[at:end]) <= {*both, "de"})
    return " ".join(raw[at:end]).strip('.,;:!?¡¿«»“”"()')


def _is_no_name(word: str) -> bool:
    return (
        any(c.isdigit() for c in word)
        or word in _ARTICLES | _ENDS | clauses._LIMITS | clauses._POINTS_BACK
        or bool(_FOR_NOW.fullmatch(word) or _NOT_ONE.fullmatch(word))
    )


def said_of_the_thing(before: Sequence[str], clause: str, shared: str) -> bool:
    """Whether the part of a sentence for the customer (`clause`) says, beside the name of the thing
    of its scene, what it says there. `before`: the clauses of the scene, all of them before it;
    `shared`: the words that both models gave for the thing. What the scene limits is never one:
    without its day, «Una terraza los lunes, 2x1» is another offer."""
    scene, words = [clauses._words(one) for one in before], _whole_price(clauses._words(clause))
    pairs = zip(clauses._OPEN, clauses._CLOSE, strict=True)
    if not words or any(clause.count(a) != clause.count(b) for a, b in pairs):
        return False
    if any(not _only_its_state(one) for one in scene[1:]):  # another thing: of which is it said?
        return False
    first = scene[0]
    at = _first(first, clauses._words(shared))
    if at < 0 or clauses._PLACES.intersection(first[:1]) or clauses._speaks_back(words):
        return False
    hangs = _hangs(words)
    if hangs and (first[:at] not in ([], *([one] for one in _ARTICLES)) or {*"yeou"} & {*first}):
        return False
    # «un tendedero con sábanas»: they are the thing, and what we do is not of the rest
    held = at - 1 if not hangs and at and first[at - 1] == "con" else -1
    left = (i for i in range(len(first)) if i != held and not _is_of_a_night_table(first, i))
    seen = [first[i] for i in left]
    if not all(map(clauses._is_only_seen, (seen, *scene[1:]))):
        return False
    return hangs or _is_what_we_do(words)


def _whole_price(words: list[str]) -> list[str]:
    """«a mitad de precio» is half of its price, and not of something said before."""
    out: list[str] = []
    for i, word in enumerate(words):
        if word != "mitad" or words[i + 1 : i + 3] != ["de", "precio"]:
            out.append(word)
    return out


def _is_of_a_night_table(words: Sequence[str], at: int) -> bool:
    return words[at] == "noche" and at > 1 and words[at - 2] in ("mesa", "mesita")


def _only_its_state(words: Sequence[str]) -> bool:
    """«…, recién cortado», «…, sobre una tabla»: more of the same thing."""
    return bool(words) and (words[0] in _ENDS - {*"yeou"} or bool(_FOR_NOW.fullmatch(words[0])))


def _hangs(words: Sequence[str]) -> bool:
    """«sin leche», «con trazas de nuez», «para usar sin velas»: what is said of something named."""
    if len(words) < 2:
        return False
    if words[0] == "para":
        return bool(_INFINITIVE.fullmatch(words[1]))
    return words[0] in ("sin", "con") and words[1] not in clauses._REACH


def _is_what_we_do(words: list[str]) -> bool:
    """A clause with all that it needs: an offer with its day or what the business does."""
    rest = clauses._after_when(words) or _after_until(words)
    said = rest or words
    if clauses._is_said(said, dated=rest is not None):
        return True
    said = said[1:] if said[:1] in (["te"], ["les"]) else said
    return (
        len(said) > 1
        and bool(_WE_DO.fullmatch(said[0]))
        and said[0] not in clauses._WHAT | _OF_US
        and said[1] not in clauses._BEFORE_IT
    )


def _after_until(words: list[str]) -> list[str] | None:
    """The words after «hasta el sábado», «desde hoy» or «hasta el 30 de junio»."""
    if words[:1] not in (["hasta"], ["desde"]):
        return None
    if words[1:2] == ["el"] and words[2:3] and words[2].isdigit() and words[3:4] == ["de"]:
        return (words[5:] or None) if words[4:5] and words[4] in _MONTHS else None
    return clauses._after_when(words[1:]) or None


__all__ = ["QUALITY", "plain_name", "said_of_the_thing"]
