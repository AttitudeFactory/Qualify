"""What a text written for a recipe of the brand's style may not say (m-25042550): anything the
owner did not give us. `style_layer` runs these checks on every slot, on top of the catalog's
free-text rules (`free_text_problems`) and the claims rule (`unsupported_claims`).

A FACT is a number with its unit, a way to pay or a currency, a place, an opening time, a channel
or a verifiable attribute. It passes only when the owner stated the SAME fact: «45 cm» does not
support «45 %», a phone case «para dólares» does not support «Paga en dólares», «cerca del parque»
does not support «frente al parque». A catalog name written whole is a name, not a fact («Combo 2
dólares»), and by itself supports none.

Small explicit tables over normalised tokens, like `text_rules`. A list never covers every way to
invent something: the measurement's human column is what counts (`packages/api/evals/capa_estilo`).
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from qualify_creative.layer_spec.text_rules import UNITS, tokens

# -- numbers -------------------------------------------------------------------------------

#: Written numbers. «Un», «una» and «medio» are everyday words, not a count.
_WRITTEN = dict(
    zip(
        "dos tres cuatro cinco seis siete ocho nueve diez once doce trece catorce quince dieciseis "
        "diecisiete dieciocho diecinueve veinte treinta cuarenta cincuenta sesenta setenta ochenta "
        "noventa cien doscientos trescientos quinientos".split(),
        [*range(2, 21), *range(30, 101, 10), 200, 300, 500],
        strict=True,
    )
)
_SAME_UNIT = (
    ("g", "gr", "grs", "gramo", "gramos"),
    ("kg", "kilo", "kilos"),
    ("l", "lt", "litro", "litros"),
    ("ml", "mililitro", "mililitros"),
    ("cm", "centimetro", "centimetros"),
    ("m", "mt", "mts", "metro", "metros"),
    ("w", "watt", "watts", "vatio", "vatios"),
    ("h", "hora", "horas"),
    ("und", "unidad", "unidades"),
    ("%", "porciento"),
)
_UNIT_OF = {word: group[0] for group in _SAME_UNIT for word in group}
_MORE_UNITS = frozenset(
    "hoja hojas talla tallas puesto puestos bolsillo bolsillos planta plantas color colores jugo "
    "jugos arepa arepas pulgada pulgadas x".split()
)
#: Nouns that say what the number after them is («piso 38» is not «talla 38»).
_LABELS = frozenset(
    "calle carrera avenida local piso torre bloque apartamento oficina talla tallas modelo "
    "referencia estrato mesa puesto top".split()
)
_JOINS = frozenset({"a", "al", "-", "y", "o", ",", "/"})


def _unit(word: str) -> str | None:
    if word in _UNIT_OF:
        return _UNIT_OF[word]
    if word not in UNITS and word not in _MORE_UNITS:
        return None
    if len(word) > 3 and word.endswith("s"):  # noches/noche, habitaciones/habitacion
        word = word[:-1]
    return word[:-1] if len(word) > 3 and word.endswith("e") else word


#: a number, its unit and the noun before it
Number = tuple[str, str | None, str | None]


def _numbers(words: Sequence[str]) -> list[Number]:
    found: dict[int, list[str | None]] = {}
    words = list(words)
    for i in range(1, len(words) - 1):  # «dos por uno» is «2x1»
        if words[i] == "por" and words[i - 1] in ("2", "3", "dos", "tres"):
            if words[i + 1] in ("1", "2", "uno", "dos"):
                words[i], words[i + 1] = "x", words[i + 1].replace("uno", "1")
    for i, word in enumerate(words):
        value = word if word[0].isdigit() else str(_WRITTEN.get(word, ""))
        if not value:
            continue
        before = words[i - 1] if i else ""
        after = words[i + 1] if i + 1 < len(words) else ""
        label = before.rstrip("s") if before in _LABELS else None
        if label is None and before in _JOINS and i - 2 in found:
            label = found[i - 2][2]  # «talla 38 a 42»
        found[i] = [value, _unit(after), label]
        if before in _JOINS and i - 2 in found and found[i - 2][1] is None:
            found[i - 2][1] = found[i][1]  # «2 a 3 kg»
    return [(str(n), unit, label) for n, unit, label in found.values()]


# -- facts in words ------------------------------------------------------------------------

#: How it is said -> the fact it states.
_MONEY = {
    "pago movil": "pago movil",
    "pagomovil": "pago movil",
    "dolar": "dolares",
    "dolares": "dolares",
    "usd": "dolares",
    "divisa": "dolares",
    "divisas": "dolares",
    "bolivares": "bolivares",
    "pesos": "pesos",
    "euro": "euros",
    "euros": "euros",
    "debito": "debito",
    "credito": "credito",
    "cuota": "cuotas",
    "cuotas": "cuotas",
    "a plazos": "cuotas",
    "a plazo": "cuotas",
    "financiacion": "cuotas",
    "financiamiento": "cuotas",
    "fiado": "fiado",
    "efectivo": "efectivo",
    "tarjeta": "tarjeta",
    "tarjetas": "tarjeta",
    "transferencia": "transferencia",
    "transferencias": "transferencia",
    "contraentrega": "contra entrega",
    "contra entrega": "contra entrega",
    "datafono": "tarjeta",
    "codigo qr": "qr",
    "qr": "qr",
    "cripto": "cripto",
    "criptomonedas": "cripto",
    "bitcoin": "cripto",
    "usdt": "cripto",
    "todos los medios de pago": "todos los medios",
    "cualquier medio de pago": "todos los medios",
    "todas las formas de pago": "todos los medios",
} | {
    name: name
    for name in (
        "nequi daviplata bancolombia bancamiga banesco mercantil zelle binance paypal bizum pse "
        "visa mastercard redpagos abitab addi sistecredito"
    ).split()
}
_CHANNELS = {
    name: name
    for name in "whatsapp instagram facebook tiktok telegram web rappi pedidosya internet".split()
}
#: Beginnings of the words that turn «dólares» or «tarjeta» into a way to pay.
_PAYING = ("pag", "acept", "recib", "cobr", "abon", "financi")

_PLACES = frozenset(
    "parque plaza iglesia catedral estacion metro centro playa mar rio lago aeropuerto terminal "
    "hospital clinica colegio universidad mercado esquina avenida calle carrera barrio mall local "
    "piso puente cancha estadio malecon rambla semaforo gasolinera banco cuadra cuadras autopista "
    "museo teatro peatonal bulevar".split()
)
#: Where something is, said before the place: the first word names the relation.
_RELATIONS = {
    "frente": "frente",
    "enfrente": "frente",
    "lado": "lado",
    "junto": "lado",
    "cerca": "cerca",
    "cerquita": "cerca",
    "pasos": "cerca",
    "diagonal": "diagonal",
    "detras": "detras",
    "vuelta": "vuelta",
}
_LOCATED = frozenset(
    "estamos ubicados ubicado ubicada encuentranos visitanos queda quedamos tienda sede "
    "sucursal".split()
)
_ARTICLES = frozenset({"a", "al", "de", "del", "la", "el", "las", "los", "un", "una", "en", "por"})

_SERVING = frozenset(
    "abierto abiertos abierta abiertas abre abrimos atendemos atencion cerramos cierra "
    "servimos recibimos esperamos".split()
)
#: How an owner's brief says when to come («ven esta noche»).
_INVITING = _SERVING | frozenset("ven vente vengan venga pasa pasen visitanos llega".split())
#: Times of day: a fact only next to «abierto», «atendemos»… («café de tarde» is not).
_TIMES = frozenset(
    "noche noches tarde tardes manana mananas madrugada mediodia medianoche temprano siempre "
    "diario".split()
)
_HOURS = {
    "hasta tarde": "hasta tarde",
    "hasta la noche": "hasta tarde",
    "hasta la madrugada": "hasta tarde",
    "desde temprano": "desde temprano",
    "a toda hora": "todo el dia",
    "a cualquier hora": "todo el dia",
    "todo el dia": "todo el dia",
    "sin parar": "todo el dia",
    "horario extendido": "hasta tarde",
    "jornada continua": "todo el dia",
}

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
#: The template's own markup, links, accounts and hidden characters.
_MARKUP = re.compile(r"[|\[\]*_<>{}\\\u200b-\u200f\u202a-\u202e]|https?:|www\.|@")
#: A site: two words joined by a dot. «a.m.» has one-letter parts and is an hour's business.
_LINK = re.compile(r"[^\W_-][\w-]*[^\W\d_]\.[^\W\d_]{2,}|\bpunto com?\b", re.IGNORECASE)
_LINKS = frozenset({"de", "y", "con", "por", "x", "en", "para"})
_DENIALS = frozenset({"no", "sin", "ni", "nunca", "tampoco"})
_CLAUSE_END = frozenset(".,;:!?()")
_WORD = re.compile(r"[^\W\d_]+")
_SENTENCE_END = re.compile(r"[.!?…:¡¿]")

#: (family, fact, words that say it)
Fact = tuple[str, str, str]


def _find(words: Sequence[str], phrase: str) -> list[int]:
    said = phrase.split()
    return [i for i in range(len(words)) if list(words[i : i + len(said)]) == said]


def _denied(words: Sequence[str], at: int) -> bool:
    for word in reversed(words[max(0, at - 4) : at]):
        if word in _CLAUSE_END:
            return False
        if word in _DENIALS:
            return True
    return False


def _paying(words: Iterable[str]) -> bool:
    return any(w.startswith(_PAYING) for w in words)


def _place(words: Sequence[str]) -> list[tuple[int, str, str]]:
    """(position, «relation place», the words) of each place said as a location."""
    out = []
    for i, word in enumerate(words):
        if word in _RELATIONS or word in _LOCATED or word in ("cuadra", "cuadras"):
            if word in ("cuadra", "cuadras"):
                out.append((i, "cuadras", word))
                continue
            j = i + 1
            while j < len(words) and words[j] in _ARTICLES:
                j += 1
            if j < len(words) and words[j] in _PLACES:
                relation = _RELATIONS.get(word, "en")
                out.append((i, f"{relation} {words[j]}", " ".join(words[i : j + 1])))
        elif word == "en" and i + 2 < len(words) and words[i + 1] in ("la", "el", "pleno", "plena"):
            # the beach and the sea are also where a product is used
            if words[i + 2] in _PLACES - {"playa", "mar", "rio", "lago", "calle", "piso", "local"}:
                out.append((i, f"en {words[i + 2]}", " ".join(words[i : i + 3])))
    return out


def _parts_of_day(words: Sequence[str]) -> set[str]:
    """The parts of the day an owner's hours reach: «5 p. m. a 11 p. m.» are «tarde», «noche»."""
    out = set()
    plain = [w for w in words if w != "."]
    for i, word in enumerate(plain[:-1]):
        half = "".join(plain[i + 1 : i + 3])[:2]
        if word.isdigit() and len(word) < 3 and half in ("am", "pm"):
            evening = 6 <= int(word) <= 11
            out.add("manana" if half == "am" else "noche" if evening else "tarde")
    return out


def facts_in(words: Sequence[str], serving: frozenset[str] = _SERVING) -> list[tuple[int, Fact]]:
    """Every way to pay, channel, place and opening time said, with its position."""
    found: list[tuple[int, Fact]] = []
    for family, table in (("pago", _MONEY), ("canal", _CHANNELS), ("horario", _HOURS)):
        for phrase, fact in table.items():
            if phrase == "pesos" and not (_paying(words) or _find(words, "en pesos")):
                continue  # «pesos pesados»
            found += [(i, (family, fact, phrase)) for i in _find(words, phrase)]
    found += [(i, ("lugar", fact, said)) for i, fact, said in _place(words)]
    for i, word in enumerate(words):
        if word not in serving:
            continue
        near = next((w for w in words[i + 1 : i + 5] if w in _TIMES or w in _CLAUSE_END), "")
        if near in _TIMES:
            fact = "hasta tarde" if "hasta" in words[i + 1 : i + 4] else near.rstrip("s")
            found.append((i, ("horario", fact, f"{word} {near}")))
    return sorted(found)


# -- the owner's side ----------------------------------------------------------------------


def masked(text: str, names: Iterable[str]) -> list[str]:
    """The tokens of a text, each catalog name written whole replaced by a full stop."""
    words = tokens(text)
    for name in sorted((tokens(n) for n in names), key=len, reverse=True):
        i = 0
        while name and i <= len(words) - len(name):
            if words[i : i + len(name)] == name:
                words[i : i + len(name)] = ["."]
            i += 1
    return words


@dataclass(frozen=True)
class OwnerData:
    """What the owner gave us, read as facts."""

    names: tuple[str, ...]
    #: words about this piece (topic, description, approved caption, names), and those plus the
    #: business's name, sector and saved data
    brief: frozenset[str]
    known: frozenset[str]
    numbers: frozenset[Number]
    facts: frozenset[tuple[str, str]]

    @classmethod
    def of(
        cls,
        brief: Iterable[str],
        *,
        names: Iterable[str] = (),
        business: Iterable[str] = (),
        payment: str = "",
        location: str = "",
        hours: str = "",
        contact: bool = False,
    ) -> OwnerData:
        names = tuple(n for n in names if n)
        texts = [tokens(text) for text in brief if text]
        named = [tokens(name) for name in names]
        facts = {("horario", t) for text in (*texts, tokens(hours)) for t in _parts_of_day(text)}
        if contact:
            facts.add(("canal", "whatsapp"))
        for words in texts:
            for i, (family, fact, _) in facts_in(words, _INVITING):
                # «funda para dólares» sells a case; only «aceptamos dólares» says how to pay
                if not _denied(words, i) and (family != "pago" or _paying(words)):
                    facts.add((family, fact))
        for saved in (payment, location, hours):
            facts |= {(family, fact) for _, (family, fact, _) in facts_in(tokens(saved))}
        said = frozenset(w for words in [*texts, *named] for w in words)
        saved_words = {w for t in (*business, payment, location) for w in tokens(t)}
        return cls(
            names,
            said,
            said | saved_words | ({"whatsapp"} if contact else set()),
            frozenset(n for words in [*texts, *named] for n in _numbers(words)),
            frozenset(facts | {("lugar", w) for w in tokens(location)}),
        )

    def states(self, family: str, fact: str, words: Sequence[str]) -> bool:
        if (family, fact) in self.facts:
            return True
        if family == "lugar":  # «estamos en el centro comercial» of a saved address
            relation, _, place = fact.partition(" ")
            return relation == "en" and ("lugar", place) in self.facts
        # the product itself: a stationer's «tarjetas», a trip's «visa», a page called «web»
        return family in ("pago", "canal") and fact in self._things and not _paying(words)

    @property
    def _things(self) -> set[str]:
        return {(_MONEY | _CHANNELS)[w] for w in self.brief if w in _MONEY or w in _CHANNELS}


# -- the checks ----------------------------------------------------------------------------


def _names(text: str) -> list[str]:
    """Capitalised words that do not open a sentence."""
    found, end = [], 0
    for match in _WORD.finditer(text):
        opens = end == 0 or bool(_SENTENCE_END.search(text[end : match.start()]))
        if match.group()[0].isupper() and not opens:
            found.append(match.group())
        end = match.end()
    return found


_FAMILIES = {
    "pago": "a way to pay",
    "canal": "a channel",
    "lugar": "a place",
    "horario": "an opening time",
}


def invented(text: str, owner: OwnerData) -> list[str]:
    """What `text` (a whole slot: a fact may be split over two lines) states that the owner's
    data does not. Empty: nothing."""
    out = []
    if _MARKUP.search(text) or _LINK.search(text):
        out.append("symbols, links or accounts are not allowed")
    words = masked(text, owner.names)
    for number, unit, label in dict.fromkeys(_numbers(words)):
        if (number, unit, label) in owner.numbers:
            continue
        same = any(number == n for n, _, _ in owner.numbers)
        why = "has another unit or meaning in the data" if same else "is not in the data"
        out.append(f"the number «{number}» {why}")
    for family, fact, said in dict.fromkeys(f for _, f in facts_in(words)):
        if not owner.states(family, fact, words):
            out.append(f"«{said}» is {_FAMILIES[family]} that is not in the data")
    for word in dict.fromkeys(words):
        if word.startswith(_ATTRIBUTES) and not any(
            w.startswith(_ATTRIBUTES) and w[:5] == word[:5] for w in owner.brief
        ):
            out.append(f"«{word}» is a claim that is not in the data")
    return out


def invented_names(text: str, owner: OwnerData) -> list[str]:
    """Proper names the owner did not write. One line at a time: a second line may open with a
    capital."""
    return [
        f"the name «{name}» is not in the data"
        for name in dict.fromkeys(_names(text))
        if not set(tokens(name)) <= owner.known
    ]


def ungrounded_seal(text: str, owner: OwnerData) -> list[str]:
    """A seal repeats a datum («400 g»): every word of it must be the owner's. Its number and
    unit are checked together by `invented`."""
    units = {_unit(w) for w in owner.brief} - {None}
    return [
        f"the seal says «{word}», which is not in the data"
        for word in dict.fromkeys(tokens(text))
        if word.isalpha()
        and word not in _LINKS
        and word not in owner.brief
        and _unit(word) not in units
        and word not in _WRITTEN
    ]


def names_product(text: str, product_names: Iterable[str]) -> bool:
    """Whether a headline names one of the products, singular or plural."""
    said = {w[:5] for w in tokens(text) if len(w) > 2}
    names = [{w[:5] for w in tokens(name) if len(w) > 2} for name in product_names]
    names = [n for n in names if n]
    return not names or any(said & n for n in names)
