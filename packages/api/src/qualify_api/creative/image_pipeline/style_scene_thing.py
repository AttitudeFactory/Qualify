"""What a customer should know of the thing in a photo, written in the sentence of its scene
(m-25042550): «Un pan redondo recién cortado sobre una tabla de madera, sin leche ni huevo».

Alone, «Sin leche ni huevo» does not say of what, and `style_scene_clauses.stands_alone` leaves it
out. Beside the name of the thing it says what the owner wrote: «Pan redondo» is the title, and the
part for the customer goes word for word and whole.

**It opens only when every word is known** (`title_beside`), in the scene and in the fact. The lists
here say what may be there, never what may not: nobody can list all that an adjective promises
(«pizza personal», «agua oxigenada»), nor all that is no thing for sale («una clienta», «un perro»).
Any other word closes the sentence: the style leaves nothing for the customer then, and the piece is
today's design with its notice. So a word goes in a list only when it is right in every sentence
that these rules let it be in."""

from __future__ import annotations

import re
import unicodedata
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
_ARTICLES = clauses._A | clauses._THE


def _both(words: str) -> frozenset[str]:
    """Each word and its plural."""

    def plural(word: str) -> str:
        if word[-1] in "aeiou":
            return f"{word}s"
        return f"{word[:-1]}ces" if word[-1] == "z" else f"{word}es"

    return frozenset(word for one in words.split() for word in (one, plural(one)))


def _forms(stems: str) -> frozenset[str]:
    return frozenset(stem + end for stem in stems.split() for end in ("o", "a", "os", "as"))


#: What a business sells that has one name in a photo, the food first. No person, animal nor place,
#: and no furniture that may only be where the thing is.
_EATEN = _both(
    "torta tarta pastel ponque pan galleta empanada arepa pizza hamburguesa ensalada sopa helado "
    "yogur queso brownie alfajor chocolate jugo batido cafe miel mermelada salsa"
)
_GOODS = _EATEN | _both(
    "vela jabon crema aceite perfume lampara sabana toalla cobija manta almohada cojin mantel "
    "cortina alfombra vestido camisa camiseta pantalon falda blusa chaqueta sueter abrigo gorra "
    "sombrero bufanda zapato sandalia bota bolso cartera billetera mochila cinturon arete anillo "
    "collar cadena pulsera reloj jarron florero maceta cuaderno"
)
#: what is eaten or drunk, that a thing can be of, have or not have
_FOODS = _both(
    "chocolate avena leche miel trigo maiz arroz almendra nuez mani coco limon naranja fresa mora "
    "mango manzana banano vainilla canela cafe cacao queso huevo mantequilla jugo agua soya "
    "ajonjoli azucar sal harina"
)
#: what a thing is made of; none that is said of what only looks like it («plástico», «fantasía»)
_STUFFS = frozenset(
    "papel madera oro plata cuero algodon lino lana seda vidrio ceramica barro acero".split()
)
#: how much of a food there is: without the food it is no name
_MEASURES = _both("barra vaso frasco taza botella tarro porcion rebanada")
#: what holds the things for sale: «una vitrina llena de aretes», «un tendedero con sábanas»
_HOLDERS = _both("vitrina canasta estante") | {"tendedero", "perchero"}
_HANGERS = frozenset(["tendedero", "perchero"])
_FULL = _forms("llen replet cargad")
#: how it looks, that stays in its name
_LOOKS = _forms(
    "blanc negr roj amarill rosad morad dorad platead oscur clar redond cuadrad ovalad alt larg "
    "cort"
) | _both("azul verde gris rectangular")
#: What nobody misses in its name: praise, and how it is only while the photo is taken. Not its
#: size, its age, how it is made, nor who it is for.
_PRAISE = _forms("delicios ric lind bonit hermos bell precios sabros exquisit")
_FOR_NOW = _forms(
    "encendid partid servid apilad doblad colgad apoyad acomodad puest colocad tendid extendid"
)
_SPLIT = _forms("partid")  # of a lamp, it is broken
_JUST = _forms("cortad hornead hech servid partid")  # «recién …»
_MOVES = frozenset(["moviendose", "secandose"])
_AIR = frozenset(["viento", "sol", "aire"])
#: where it is in the photo: what it is on or in, never a site of the business
_PLACES = _both(
    "mesa mesita tabla plato bandeja papel terciopelo tela mantel toalla silla sofa cama repisa "
    "estante escritorio bañera tina ventana pared piso madera marmol piedra canasta tarro jarron "
    "servilleta"
)

#: what a fact may say that a thing does not have, and nothing else
_WITHOUT = _FOODS | _both(
    "gluten lactosa conservante preservante colorante aditivo saborizante grasa parabeno sulfato "
    "alcohol"
)
#: what it comes with
_WITH = frozenset(
    "con y de caja empaque bolsa regalo garantia envio domicilio bebida funda lavable gratis "
    "incluido incluida".split()
)
#: how it is safe to use
_USE = frozenset(
    "solo con sin ni y un una adulto adultos cerca encima vela velas tela telas papel papeles "
    "bombillo bombillos caliente calientes fuego agua".split()
)
#: What a business does for a customer, and with what. No verb that may be of its own purchases or
#: accounts: «compramos la masa», «ganamos muy poco».
_WE_DO = frozenset(
    "recogemos entregamos enviamos llevamos lavamos planchamos reparamos arreglamos "
    "instalamos".split()
)
_DONE = frozenset("la ropa en tu casa a domicilio gratis pedido pedidos".split())
#: the words of those lists that no fact ends with: «entregamos la», «para usar con agua y sin»
_UNFINISHED = frozenset("a con de en la ni sin solo tu un una y".split())
#: the words of an offer that is whole without another thing that it is of
_OFFERED = frozenset(
    "el la los las primer segundo segunda tercer tercera par unidad sale salen queda quedan va van "
    "gratis descuento envio envios x".split()
)
#: what an offer says in several words, that mean something else apart («la mitad», «a tu casa»)
_AT = re.compile(r"\b(?:a mitad de precio|por la casa|de descuento)\b")
_MONTHS = frozenset(
    "enero febrero marzo abril mayo junio julio agosto septiembre octubre noviembre "
    "diciembre".split()
)


def _plain(word: str) -> str:
    """A word without its accents and capitals, but with its «ñ»: «uñas» is not «unas»."""
    parts = unicodedata.normalize("NFC", word).lower().split("ñ")
    bare = (unicodedata.normalize("NFD", part) for part in parts)
    return "ñ".join("".join(c for c in part if not unicodedata.combining(c)) for part in bare)


def _known(words: Sequence[str], these: frozenset[str]) -> bool:
    return bool(words) and these.issuperset(words)


def title_beside(scenes: Sequence[str], fact: str, shared: str) -> str:
    """The name of the thing of a scene, as the title of a piece whose text is `fact`: «Aretes» of
    «Una vitrina llena de aretes sobre terciopelo negro». `scenes`: the clauses of the scene, all of
    them before the fact; `shared`: the words that both models gave for the thing. "" unless every
    word is known, and what the fact says there it also says beside that name."""
    first, *more = [[_plain(word) for word in one.split()] for one in scenes]
    begins, head, ends = _thing(first)
    if not ends or not _is_setting(first[ends:]):
        return ""
    if not all(one and _is_setting(one) for one in more):  # «…, unas flores»: of which is it said?
        return ""
    if first[head] not in [_plain(word) for word in shared.split()]:
        return ""
    if first[head] not in _EATEN | _MEASURES and any(
        _SPLIT.intersection(x) for x in (first, *more)
    ):
        return ""
    held = begins > 0 and first[begins - 1] not in _ARTICLES | _PRAISE
    # «sin tapa», of a box full of cookies, may be of the box
    if not (_is_what_we_do(fact) or (not held and _hangs(fact))):
        return ""
    return " ".join(scenes[0].split()[head:ends])


def _thing(words: Sequence[str]) -> tuple[int, int, int]:
    """Where the words of the thing begin in a scene, with its praise, and where its name begins and
    ends. The last one is 0 when it is not known."""

    def skip(at: int, these: frozenset[str]) -> int:
        while words[at : at + 1] and words[at] in these:
            at += 1
        return at

    at = skip(0, _ARTICLES)
    if at > 1:
        return 0, 0, 0
    begins = 0
    if words[at : at + 1] and words[at] in _HOLDERS:
        after = list(words[at + 1 : at + 3])
        if len(after) == 2 and after[0] in _FULL and after[1] == "de":
            begins = at + 3
        elif after[:1] == ["con"] and words[at] in _HANGERS:
            begins = at + 2
        else:
            return 0, 0, 0
        at = begins + (words[begins : begins + 1] != [] and words[begins] in _ARTICLES)
    head = skip(at, _PRAISE)
    name = words[head : head + 1]
    measure = bool(name) and name[0] in _MEASURES
    if not name or not (measure or name[0] in _GOODS):
        return 0, 0, 0
    ends = _described(words, head + 1, _FOODS if measure else _FOODS | _STUFFS)
    return begins, head, 0 if measure and words[head + 1 : head + 2] != ["de"] else ends


def _described(words: Sequence[str], at: int, of: frozenset[str]) -> int:
    """Where the colors, the shapes and the «de …» that follow a noun end."""
    while at < len(words):
        if words[at] in _LOOKS:
            at += 1
        elif words[at] == "de" and words[at + 1 : at + 2] and words[at + 1] in of:
            at += 2
        else:
            break
    return at


def _is_setting(words: Sequence[str]) -> bool:
    """Whether some words only say how the thing is now and what it is on: «recién cortado sobre
    una tabla de madera», «moviéndose al viento»."""
    at = 0
    while at < len(words):
        word, after = words[at], list(words[at + 1 : at + 3])
        if word in _FOR_NOW or word in _PRAISE:
            at += 1
        elif word == "recien" and after and after[0] in _JUST:
            at += 2
        elif word in _MOVES and len(after) == 2 and after[0] == "al" and after[1] in _AIR:
            at += 3
        elif place := _place(words, at):
            at = place
        else:
            return False
    return True


def _place(words: Sequence[str], at: int) -> int:
    """Where a place that begins at `at` ends; 0 when it is none that is known."""
    for said in (["sobre"], ["en"], ["encima", "de"], ["junto", "a"], ["al", "lado", "de"]):
        if list(words[at : at + len(said)]) == said:
            break
    else:
        return 0
    at += len(said)
    has_article = words[at : at + 1] != [] and words[at] in _ARTICLES
    if not has_article and said != ["sobre"]:  # «en seda» is what it is made of
        return 0
    at += has_article
    if not words[at : at + 1] or words[at] not in _PLACES:
        return 0
    if words[at] in ("mesa", "mesita") and list(words[at + 1 : at + 3]) == ["de", "noche"]:
        return at + 3
    return _described(words, at + 1, _STUFFS)


def _hangs(fact: str) -> bool:
    """«sin leche», «con trazas de nuez», «para usar sin velas»: what is said of something named."""
    words = [_plain(word.strip(",;.")) for word in fact.split()]
    if words[:1] == ["sin"]:
        return words[-1] in _WITHOUT and _known(words, _WITHOUT | {"sin", "ni", "y", "o"})
    if words[:3] == ["con", "trazas", "de"]:
        return words[-1] in _FOODS and _known(words[3:], _FOODS | {"de", "y", "o", "ni"})
    if words[:1] == ["con"]:
        return words[-1] not in _UNFINISHED and _known(words[1:], _WITH)
    if words[:2] == ["para", "usar"]:
        rest = words[3:] if words[2:3] == ["solo"] else words[2:]
        whole = len(rest) > 1 and rest[0] in ("con", "sin") and words[-1] not in _UNFINISHED
        return whole and _known(rest, _USE)
    return False


def _is_what_we_do(fact: str) -> bool:
    """A clause with all that it needs: an offer with its day or what the business does."""
    if any(fact.count(sign) for sign in "«»“”()¿?"):
        return False
    words = clauses._words(fact)
    rest = clauses._after_when(words) or _after_until(words)
    said = rest or words
    if said[:1] in (["te"], ["les"]):
        said = said[1:]
    if said[:1] and said[0] in _WE_DO:
        return _known(said[1:], _DONE) and said[-1] not in _UNFINISHED
    known = all(w in _OFFERED or w.isdigit() for w in _AT.sub("", " ".join(said)).split())
    return known and clauses._is_said(said, dated=rest is not None)


def _after_until(words: list[str]) -> list[str] | None:
    """The words after «hasta el sábado», «desde hoy» or «hasta el 30 de junio»."""
    if words[:1] not in (["hasta"], ["desde"]):
        return None
    if words[1:2] == ["el"] and words[2:3] and words[2].isdigit() and words[3:4] == ["de"]:
        return (words[5:] or None) if words[4:5] and words[4] in _MONTHS else None
    return clauses._after_when(words[1:]) or None


__all__ = ["QUALITY", "title_beside"]
