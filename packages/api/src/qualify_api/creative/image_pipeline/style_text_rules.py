"""What a text written for a recipe of the brand's style may not say (m-25042550): anything the
owner did not give us. `style_layer` runs these checks on every slot, on top of the catalog's
free-text rules (`free_text_problems`) and the claims rule (`unsupported_claims`).

A FACT is a number with its unit, a way to pay or a currency, a place, an opening time, a channel
or a verifiable attribute. It passes only when the owner stated the SAME fact: «45 cm» does not
support «45 %», a phone case «para dólares» does not support «Paga en dólares», «cerca del parque»
does not support «frente al parque». A catalog name written whole is a name, not a fact («Combo 2
dólares»), and by itself supports none.

Small explicit tables over normalised tokens, like `text_rules`: the free first pass, for facts
with a fixed shape. A list never covers every promise («Te devolvemos tu dinero»): `style_check`
reads those, so do not grow these tables to chase one.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from qualify_creative.layer_spec.text_rules import UNITS, normalise, tokens

# -- numbers -------------------------------------------------------------------------------

#: Written numbers. «Un», «una» and «medio» are everyday words, not a count.
_WRITTEN = dict(
    zip(
        "dos tres cuatro cinco seis siete ocho nueve diez once doce trece catorce quince dieciseis "
        "diecisiete dieciocho diecinueve veinte veintiuno veintidos veintitres veinticuatro "
        "veinticinco veintiseis veintisiete veintiocho veintinueve treinta cuarenta cincuenta "
        "sesenta setenta ochenta noventa cien doscientos trescientos quinientos".split(),
        [*range(2, 30), *range(30, 101, 10), 200, 300, 500],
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
#: Every way to say a measure: «gramos», «horas». «Unidades» counts things, so it is not one.
MEASURE_WORDS = frozenset(w for w, unit in _UNIT_OF.items() if unit != "und")
_MORE_UNITS = frozenset(
    "hoja hojas talla tallas puesto puestos bolsillo bolsillos planta plantas color colores jugo "
    "jugos arepa arepas pulgada pulgadas cuota cuotas x".split()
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


def count_and_unit(word: str) -> str:
    """«seis» as «6» and «gramos» as «g»; any other word as it is."""
    if word in _WRITTEN:
        return str(_WRITTEN[word])
    return _UNIT_OF.get(word, word)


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
#: What may also be the product itself («funda para dólares», «tarjetas de invitación»): in the
#: brief it is a way to pay only beside a word that says so. «6 cuotas» needs none.
_ALSO_THINGS = frozenset(
    "dolares bolivares pesos euros efectivo tarjeta transferencia qr visa".split()
)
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

_TIME = re.compile(r"(?<!\d)(\d{1,2})(?::(\d{2}))?\s*(?:([ap])\.?\s*m\b|(m)\b)?")
_NONSTOP = re.compile(r"(?<!\d)24\s*(?:horas|h\b|/\s*7)", re.IGNORECASE)
_WHOLE_WEEK = re.compile(r"lunes a domingo|todos los d[ií]as|24\s*/\s*7", re.IGNORECASE)
#: opening by 7 is «temprano»; closing at 9 at night or later, «hasta tarde»
_EARLY, _LATE = 7, 21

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
#: Words a headline and a product's name share without it naming the product.
_SMALL = frozenset("para con por del los las una que sin tus sus".split())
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


def _clock(text: str) -> list[int]:
    """The hours a text gives, 0 to 23: «5 p. m.», «17:00». A bare number is not one."""
    out = []
    for hour, minutes, half, noon in _TIME.findall(text.lower()):
        if noon and hour == "12":  # «12 m» is midday
            out.append(12)
        elif (half or minutes) and int(hour) < 24:
            out.append(int(hour) % 12 + 12 * (half == "p") if half else int(hour))
    return out


def hours_facts(text: str) -> set[str]:
    """What an owner's own hours let a text say: «5 p. m. a 11 p. m.» is open «tarde», «noche» and
    «hasta tarde»; «24 horas», at any time."""
    if _NONSTOP.search(text):
        return {*_HOURS.values(), *(t.rstrip("s") for t in _TIMES)}
    clock = _clock(text)
    out = set()
    for start, end in zip(clock[::2], clock[1::2], strict=False):
        end = end if end > start else end + 24
        spans = {"manana": (5, 12), "tarde": (12, 19), "noche": (19, 29)}
        out |= {part for part, (a, b) in spans.items() if start < b and end > a}
        if start <= _EARLY:
            out |= {"temprano", "desde temprano"}
        if end >= _LATE:
            out.add("hasta tarde")
    if len(clock) % 2:  # one hour alone: «abrimos a las 5 p. m.»
        last = clock[-1]
        out.add("manana" if 5 <= last < 12 else "tarde" if 12 <= last < 19 else "noche")
    return out


def facts_in(words: Sequence[str]) -> list[tuple[int, Fact]]:
    """Every way to pay, channel, place and opening time said, with its position."""
    found: list[tuple[int, Fact]] = []
    for family, table in (("pago", _MONEY), ("canal", _CHANNELS), ("horario", _HOURS)):
        for phrase, fact in table.items():
            if phrase == "pesos" and not (_paying(words) or _find(words, "en pesos")):
                continue  # «pesos pesados»
            found += [(i, (family, fact, phrase)) for i in _find(words, phrase)]
    found += [(i, ("lugar", fact, said)) for i, fact, said in _place(words)]
    for i, word in enumerate(words):
        if word == "24" and list(words[i + 1 : i + 3]) == ["/", "7"]:
            found.append((i, ("horario", "todo el dia", "24/7")))
        if word not in _SERVING:
            continue
        for j in range(i + 1, min(i + 5, len(words))):  # «abierto las 24 horas»
            if words[j] in ("24", "veinticuatro") and _unit("".join(words[j + 1 : j + 2])) == "h":
                found.append((i, ("horario", "todo el dia", f"{word} 24 horas")))
        near = next((w for w in words[i + 1 : i + 5] if w in _TIMES or w in _CLAUSE_END), "")
        if near in _TIMES:
            fact = "hasta tarde" if "hasta" in words[i + 1 : i + 4] else near.rstrip("s")
            found.append((i, ("horario", fact, f"{word} {near}")))
    return sorted(found)


def opens(words: Sequence[str]) -> bool:
    """Whether a text says when the shop attends («abierto», «atendemos»)."""
    return any(word in _SERVING for word in words)


def said_facts(text: str, names: Iterable[str] = ()) -> list[str]:
    """The words with which `text` states a fact these rules know, true or not."""
    words = masked(text, names)
    found = [
        f"{n} {words[i + 1]}" if i + 1 < len(words) and _unit(words[i + 1]) else str(n)
        for i, n in enumerate(words)
        if n[0].isdigit() or n in _WRITTEN
    ]
    found += [said for _, (_, _, said) in facts_in(words)]
    return found + [w for w in words if w.startswith(_ATTRIBUTES)]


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
        brief = [text for text in brief if text]
        texts = [tokens(text) for text in brief]
        named = [tokens(name) for name in names]
        # only the saved opening hours open the shop: «24 horas» of a battery or of a delivery, or
        # «ven esta noche» in a brief, say nothing about when it is open
        facts = {("horario", t) for t in hours_facts(hours)}
        if contact:
            facts.add(("canal", "whatsapp"))
        for words in texts:
            for i, (family, fact, _) in facts_in(words):
                if family == "horario":
                    continue
                # «funda para dólares» sells a case; only «aceptamos dólares» says how to pay
                thing = family == "pago" and fact in _ALSO_THINGS and not _paying(words)
                if not _denied(words, i) and not thing:
                    facts.add((family, fact))
        for saved in (payment, location, hours):
            facts |= {(family, fact) for _, (family, fact, _) in facts_in(tokens(saved))}
        numbers = {n for words in [*texts, *named] for n in _numbers(words)}
        for saved in (payment, location, hours):  # «8» of an opening hour supports no other «8»
            numbers |= {n for n in _numbers(tokens(saved)) if n[1] or n[2]}
        if _NONSTOP.search(hours):
            numbers |= {("24", "h", None), ("24", None, None)}
        if _WHOLE_WEEK.search(hours):
            numbers |= {("7", "dia", None), ("7", None, None)}
        said = frozenset(w for words in [*texts, *named] for w in words)
        saved_words = {w for t in (*business, payment, location) for w in tokens(t)}
        return cls(
            names,
            said,
            said | saved_words | ({"whatsapp"} if contact else set()),
            frozenset(numbers),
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


def number_and_unit(text: str) -> bool:
    """Whether a seal reads as one datum: a number and the word it counts, and nothing more. «45 cm
    asiento» and «Talla única» do not."""
    words = tokens(text)
    number, unit = words[:-1], words[-1] if words else ""
    counts = all(w[0].isdigit() or w in _WRITTEN or w == "/" for w in number)
    named = unit == "%" or (unit.isalpha() and unit not in _LINKS | _JOINS)
    return bool(number) and counts and named


def names_in_full(text: str, names: Iterable[str]) -> list[str]:
    """The names that `text` has whole, word for word. Of «Arepa mixta» and «Arepa mixta doble»,
    only the one it says."""
    words, found = tokens(text), []
    for name in sorted(dict.fromkeys(names), key=lambda n: -len(tokens(n))):
        said = tokens(name)
        at = next((i for i in range(len(words)) if words[i : i + len(said)] == said), None)
        if said and at is not None:
            words[at : at + len(said)] = ["."]
            found.append(name)
    return found


#: Units that measure something of a thing, so the number alone does not say what: «45 cm» may be
#: the seat or the table. Portions, pieces, people or a volume say it by themselves.
_MEASURES = frozenset(
    "mm cm centimetro centimetros m mt mts metro metros m2 km pulgada pulgadas g gr grs gramo "
    "gramos kg kilo kilos lb libra libras % porciento w watt watts vatio vatios v voltio voltios "
    "h hora horas min minuto minutos dia dias semana semanas mes meses ano anos grado grados "
    "hz mah gb tb mp cc".split()
)
#: Beside a measure, they say that it is of the whole thing.
_OF_ALL = frozenset(
    "mide miden medida medidas tamano pesa pesan peso neto contenido frasco bolsa bolsita paquete "
    "caja cajita bote botella lata tarro sobre barra tableta bandeja vaso porcion presentacion "
    "trae contiene cada unidad total".split()
)
#: What a measure may be of: never left unsaid, not even when the product's name has the word.
_SIDES = frozenset(
    "alto alta altura ancho ancha anchura largo larga longitud fondo profundidad grosor espesor "
    "diametro radio".split()
)


#: «Nuestra pizza grande mide 35 cm»: the measure is of what it names.
_OURS = re.compile(r"\b(?:nuestr[ao]s?|est[aeo]s?) (?:\w+ ){1,3}(?:mide|pesa)n?\b")


def unnamed_measure(seal: str, told: Iterable[str], names: Iterable[str]) -> bool:
    """Whether a seal is a measure that the owner ties to a part or to what it does («Asiento de
    45 cm», «Alto: 98 cm», «Carga en 2 horas»): drawn alone, nobody knows what it measures. «280 g»
    alone in its sentence, or beside the name of the product, is the product's own."""
    said, names, told = tokens(seal), [normalise(name) for name in names], list(told)
    unit = _UNIT_OF.get(said[-1], said[-1]) if said else ""
    if unit not in _MEASURES:
        return False
    whole = {w for text in told for m in _OURS.finditer(normalise(text)) for w in tokens(m[0])}
    own = (whole | {w for name in names for w in tokens(name)} | _OF_ALL) - _SIDES
    tied = False
    for text in (*names, *told):
        for part in re.split(r"[.;,!?·|•\n](?!\d)|\b(?:y|e|con)\b", normalise(text)):
            words = tokens(part)
            last = len(said) - 1
            ends = (
                w for i, w in enumerate(words) if i >= last and words[i - last : i] == said[:-1]
            )
            if unit not in {_UNIT_OF.get(w, w) for w in ends}:
                continue
            rest = {w for w in words if w.isalpha() and len(w) > 2} - _LINKS - own - {said[-1]}
            if text in names or not rest:
                return False
            tied = True
    return tied


_MANY = (
    r"(?:\d+|dos|tres|cuatro|cinco|seis|siete|ocho|nueve|diez|est[ao]s|algun[ao]s|un[ao]s|l[ao]s|vari[ao]s"
    r"|otr[ao]s|mas)"
)
_CONTENTS = (
    r"(?:senales|trucos|pasos|razones|consejos|errores|claves|secretos|ideas|cosas|tips|formas|maneras"
    r"|motivos|beneficios|ventajas|mitos|preguntas|respuestas|datos|recomendaciones)"
)
#: What a title may announce, and the piece then has to give.
_ANNOUNCES = re.compile(
    r"[¿?]|^(?:todo )?lo que\b|\blo que (?:no )?(?:deb|pued|necesit|tien|hay|nadie|falt|import)"
    rf"|\b{_MANY} (?:\w+ )?{_CONTENTS}\b|^{_CONTENTS}\b"
    r"|\b(?:el truco|el secreto|la clave|la razon)\b"
    r"|\b(?:guia|paso a paso|descubre|enterate|conoce (?:por|como|cuando|cual))\b"
)
#: With its accent, a question even without its marks: «Cómo lavar la lana», «Por qué lavarla».
_ASKS = re.compile(r"\b(?:cómo|qué|cuál|cuáles|cuándo|cuánt[oa]s?|dónde|quién)\b")


def announces(title: str) -> bool:
    """Whether a title promises a list or an answer («Cinco errores al…», «Lo que debes saber»,
    «¿Cada cuánto…?»)."""
    said = " ".join(unicodedata.normalize("NFC", title).casefold().split())
    return bool(_ASKS.search(said) or _ANNOUNCES.search(" ".join(normalise(title).split())))


def asked_by_the_owner(title: str, told: Iterable[str]) -> bool:
    """Whether a title is, whole, a question that the owner wrote («¿Café o chocolate?») or a text
    they gave between quotes: it is what they want to say, and no promise of ours."""
    title = " ".join(title.replace("|", " ").split())
    said = " ".join(tokens(title))
    asks = "?" in title
    for text in told:
        quoted = re.findall(r"[«“\"]([^»”\"]+)[»”\"]", text)
        questions = re.findall(r"¿[^?]*\?|[^.!?:;\n]+\?", text) if asks else []
        if said in {" ".join(tokens(part)) for part in (*quoted, *questions)}:
            return True
    return False


#: What each datum of the business says by itself, the word it goes with, and what it has to be to
#: take that word: «Abierto: cerrado los domingos» or «Estamos en solo domicilios» say nothing.
_SAYS_ITSELF = {
    "hours": r"abiert|abri|abre|cerr|cierr|atend|atienden|horario|turno|cita|servicio|reserv",
    "location": r"estamos|ven\b|visit|ubicad|direccion|encuentr|encontr|sede|domicilio"
    r"|envio|entrega|virtual|en linea|online|internet",
    "payment": r"pag|acept|recib|efectivo solo|solo|unicamente|no |sin |contra|credito|cuota",
}
_ITS_WORD = {"hours": "Abierto: ", "location": "Estamos en ", "payment": "Pagas con "}
_CLOCK = re.compile(
    r"\d ?(?:a|p)\.? ?m\b|\d:\d\d|\b\d{1,2} ?(?:a|-|–|hasta) ?(?:las )?\d{1,2}\b|24 ?h"
    r"|\b(?:todos los dias|lun|mar|mie|jue|vie|sab|dom)"
)
_NOT_ALL = re.compile(r"\b(?:no|sin|solo|solamente|salvo|excepto|menos|previa?|segun|consult\w+)\b")


def with_its_word(kind: str, value: str) -> str | None:
    """A loose datum of the business with the word that says what it is, as it was saved when it
    already says it, or None when no word fits it."""
    said = normalise(value)
    if kind not in _ITS_WORD or re.search(rf"\b(?:{_SAYS_ITSELF[kind]})", said):
        return value
    if _NOT_ALL.search(said) or (kind == "hours" and not _CLOCK.search(said)):
        return None
    if kind == "location" and re.match(r"(?:en|frente|al|junto|cerca|a) ", said):
        return f"Estamos {value[0].lower()}{value[1:]}"
    return _ITS_WORD[kind] + value


def split_announced(text: str) -> tuple[str, str]:
    """What a text announces and what it says besides: «Tres cosas para la maleta:» and
    «pasaporte, cargador»."""
    parts = re.split(r"(?<=[.!?:;\n])\s+", text)
    told = [part for part in parts if not announces(part)]
    return " ".join(part for part in parts if announces(part)), " ".join(told)


#: What a brief about visiting, ordering, paying or when the business opens says.
_VISITS = re.compile(
    r"\b(?:horarios?|abiert[oa]s?|abrimos|abre[ns]?|cerrad[oa]s?|cerramos|atend\w+|a que hora"
    r"|visit\w+|ven|vengan|venir|pas(?:a|ate|en) por|acerca(?:te|rse)|lleg(?:a|ar|as|en)"
    r"|donde (?:estamos|queda\w*|encontrar\w*)|direccion|ubica\w+|sedes?"
    r"|pedidos?|pid[ea]\w*|pedir\w*|encarg\w+|reserv\w+|agend\w+|citas?|turnos?"
    r"|pag(?:a|ar|as|o|os|ue|uen|amos)|recog\w+|domicilios?)\b"
)


def about_visiting(brief: Iterable[str]) -> bool:
    """Whether the brief asks for the opening hours, the address or the ways to pay."""
    return any(_VISITS.search(normalise(text)) for text in brief)
