"""Does a text the AI wrote say something nobody told it? (m-25434965). Pure.

`Known` holds the owner's own words: the request and the texts already in the menu. `ground`
goes through a new text and puts a `[…]` gap, which cannot be published, in the place of every
price, figure, hour, day, address, contact, name, payment means or commercial promise that is not
in them. The prompt asks for the same; this does not depend on the model doing it.

It compares words and figures, not meanings: a fact that is known but said of something else
(«8 am» of the opening said of the closing) passes, and the owner reads it before saving. When in
doubt it leaves a gap: a needless one costs a word to the owner, an invented price a customer.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Final

from .propose_ai import _LINK_RE as _KNOWN_LINK_RE
from .propose_ai import _PHONE_RE, _SENSITIVE_RE
from .starter import _GAP_RE

PRICE: Final = "precio"
HOUR: Final = "hora"
NUMBER: Final = "número"
DAYS: Final = "qué días"
PAYMENT: Final = "forma de pago"
CONDITION: Final = "condición"
ADDRESS: Final = "dirección"
NAME: Final = "nombre"
PHONE: Final = "teléfono"
LINK: Final = "enlace"
OTHER: Final = "dato"

_Span = tuple[int, int, str]


def plain(text: str) -> str:
    """Without accents or case, each character in its place."""
    return "".join((unicodedata.normalize("NFKD", c)[:1] or c).lower()[:1] or c for c in text)


# --- Figures -----------------------------------------------------------------------------

_ONES: Final = {
    word: value
    for value, word in enumerate(
        "dos tres cuatro cinco seis siete ocho nueve diez once doce trece catorce quince "
        "dieciseis diecisiete dieciocho diecinueve veinte veintiuno veintidos veintitres "
        "veinticuatro veinticinco veintiseis veintisiete veintiocho veintinueve".split(),
        start=2,
    )
}
_TENS: Final = {
    word: 10 * value
    for value, word in enumerate("treinta cuarenta cincuenta sesenta setenta ochenta".split(), 3)
} | {"noventa": 90}
_HUNDREDS: Final = {"cien": 100, "ciento": 100, "quinientos": 500, "setecientos": 700} | {
    f"{word}cientos": value * 100
    for word, value in {"dos": 2, "tres": 3, "cuatro": 4, "seis": 6, "ocho": 8, "nove": 9}.items()
}
_WORDS: Final = _ONES | _TENS | _HUNDREDS
_ALONE: Final = {"un": Decimal(1), "medi": Decimal("0.5")}  # by how it starts: «una», «media»
_WORD: Final = "|".join(sorted([*_WORDS, "mil", "millon", "millones"], key=len, reverse=True))
#: «un» and «media» count only before one of these: «un asesor» is nobody's figure.
_UNIT: Final = (
    r"(?:millon|dolar|peso|bolivar|hora|mes|semana"
    r"|dia(?!\s+(?:feliz|lindo|bonito|especial|excelente|maravilloso|de)\b))"
)
_CURRENCY: Final = r"(?:us\$|u\$s|\$u|\$|usd\b|cop\b|uyu\b|ves\b|bs\.?(?=\s*\d))"
_FIGURE_RE = re.compile(
    rf"(?P<before>{_CURRENCY}\s*|\ba las?\s+|\blas\s+)?"
    r"(?:(?P<digits>\d+(?:[.,:'’]\d+)*)"
    rf"|\b(?P<words>(?:{_WORD}|una?(?=\s+{_UNIT})|una(?<=\ba la una)|medi[oa](?=\s+{_UNIT}))"
    rf"(?:\s+(?:y\s+)?(?:{_WORD})|\s+y\s+una?)*)\b)"
    r"(?P<half>\s+y\s+(?:media|cuarto)\b)?"
    r"(?P<times>\s*(?:mil|millones|millon|k)\b)?"
    r"(?P<after>\s*(?:%|(?:pesos?|dolar(?:es)?|bolivar(?:es)?|usd|cop|uyu|bs)\b"
    r"|[ap](?:\.\s?m\b\.?|\s?m\b)|de la (?:manana|tarde|noche)\b|hs?\b))?"
)
#: «de 14 a 20 hs»: what follows says that the first one is an hour too.
_TO_HOUR_RE = re.compile(
    r"\s*(?:a|-|hasta)\s*(?:las?\s+)?\d{1,2}(?::\d\d)?\s*(?:hs?\b|[ap]\.?\s?m\b)"
)
#: «Elige una de las tres opciones» or «estas dos zonas» count what is on the screen, and «mil
#: gracias» nothing: no fact of the business.
_COUNTED_RE = re.compile(r"\s+(?:opcion|boton|paso|forma)")
_THESE_RE = re.compile(r"\best[ao]s\s+$")
#: «Elige un día», «una hora que te sirva»: the customer's, not a time the business takes.
_CHOOSE_RE = re.compile(r"\b(?:elig\w+|eleg\w+|escog\w+|escoj\w+|dinos|propon\w*)\s+$")
_TIME_RE = re.compile(r"\s+(?:dia|hora|semana|mes)\b")
_SUITS_RE = re.compile(
    rf"{_TIME_RE.pattern} que (?:te|le|les) (?:sirv|qued|conven|convien|gust|acomod)"
)
_THANKS_RE = re.compile(r"\s+(?:gracias|disculpas|perdones)\b")
_THOUSANDS_RE = re.compile(r"^\d{1,3}(?:[.,'’]\d{3})+$")
_ITEM_RE = re.compile(r"(?:^|\n)\s*$")  # «1. », at the start of a line


def _spelled(words: str) -> Decimal:
    """«dos mil quinientos» → 2500."""
    total = part = Decimal(0)
    for word in words.split():
        if word == "mil":
            total, part = total + (part or 1) * 1_000, Decimal(0)
        elif word.startswith("millon"):
            total, part = (total + part or 1) * Decimal(1_000_000), Decimal(0)
        elif word in _WORDS:
            part += _WORDS[word]
        else:
            part += next((v for start, v in _ALONE.items() if word.startswith(start)), 0)
    return total + part


def _value(match: re.Match[str]) -> str:
    digits, times, half = match["digits"], match["times"] or "", match["half"] or ""
    if digits is None:
        number = _spelled(match["words"])
    elif ":" in digits:
        return digits.lstrip("0").removesuffix(":00")
    elif _THOUSANDS_RE.match(digits):
        number = Decimal(re.sub(r"\D", "", digits))
    else:
        whole, *rest = re.split(r"[.,'’]", digits)
        number = Decimal(f"{whole}.{''.join(rest) or 0}")
    factor = 1 if not times else 1_000_000 if "millon" in times else 1_000
    value = f"{(number * factor).normalize():f}"
    return f"{value}:{'30' if 'media' in half else '15'}" if half else value


def _figures(text: str) -> Iterator[tuple[int, int, str, str]]:
    """(start, end, value, sort) of each figure of a `plain` text. The sort is what it is said to
    be: "money", "am", "pm", "hour", "percent", or "" when the text does not say."""
    for match in _FIGURE_RE.finditer(text):
        before, after = match["before"] or "", (match["after"] or "").strip()
        rest = text[match.end() :]
        start = match.start()
        if match["digits"]:
            if rest.startswith(("\ufe0f\u20e3", "\u20e3")):  # the emoji of a digit
                continue
            if re.match(r"[.)]\s", rest) and _ITEM_RE.search(text[:start]):
                continue
        elif _COUNTED_RE.match(rest) or _THESE_RE.search(text[:start]):
            continue
        elif match["words"] in ("un", "una") and (
            _SUITS_RE.match(rest) or (_TIME_RE.match(rest) and _CHOOSE_RE.search(text[:start]))
        ):
            continue
        elif match["words"] == "mil" and _THANKS_RE.match(rest):
            continue
        clock = before.strip() in ("a la", "a las", "las")
        if clock:
            start += len(before)
        if after == "%":
            sort = "percent"
        elif re.match(r"[ap]\.?\s?m", after):
            sort = f"{after[0]}m"
        elif after.startswith("de la"):
            sort = "am" if after.endswith("manana") else "pm"
        elif (
            (before and not clock)
            or match["times"]
            or "mil" in (match["words"] or "")
            or after not in ("", "h", "hs")
        ):
            sort = "money"
        elif clock or after or match["half"] or ":" in (match["digits"] or ""):
            sort = "hour"
        else:
            sort = "hour" if _TO_HOUR_RE.match(rest) else ""
        yield start, match.end(), _value(match), sort


def _other_clock(value: str, sort: str) -> tuple[str, str] | None:
    """The same hour on the other clock: «20» → «8 pm», «8 pm» → «20»."""
    hour, colon, minutes = value.partition(":")
    if not hour.isdigit():
        return None
    if sort in ("hour", "pm") and 13 <= int(hour) <= 23:
        return f"{int(hour) - 12}{colon}{minutes}", "pm"
    if sort == "pm" and 1 <= int(hour) <= 11:
        return f"{int(hour) + 12}{colon}{minutes}", "hour"
    return None


#: The sorts a known figure may have for the new text to give it this one. "": the owner did not
#: say what it was, and «de 9 a 6» may be repeated as «de 9 am a 6 pm».
_SAME: Final[dict[str, frozenset[str]]] = {
    "": frozenset({"", "money", "am", "pm", "hour", "percent"}),
    "money": frozenset({"", "money"}),
    "percent": frozenset({"", "percent"}),
    "hour": frozenset({"", "hour", "am", "pm"}),
    "am": frozenset({"", "hour", "am"}),
    "pm": frozenset({"", "hour", "pm"}),
}
_GAP_OF: Final = {"": NUMBER, "money": PRICE, "percent": NUMBER} | dict.fromkeys(
    ("am", "pm", "hour"), HOUR
)

# --- Words -------------------------------------------------------------------------------

#: What each one says is a fact of the business; it is known when the owner used the word. All
#: over `plain` text; the plural is the same word («sábado», «sábados»). Short on purpose: a brand
#: or a landmark that is not here is for the owner to see.
_CLAIMS: Final[tuple[tuple[str, re.Pattern[str]], ...]] = (
    (
        DAYS,
        re.compile(
            r"\b(?:lunes|martes|miercoles|jueves|viernes|sabado|domingo|festivo|feriado"
            r"|fin(?:es)? de semana|todos los dias|dias habiles|entre semana)s?\b"
        ),
    ),
    (HOUR, re.compile(r"\b(?:mediodia|medianoche)\b")),
    (
        PAYMENT,
        re.compile(
            r"\b(?:nequi|daviplata|davivienda|bancolombia|transfiya|zelle|paypal|pago movil|bre b"
            r"|bre-b|yape|prex|oca|addi|sistecredito|mercado ?pago|binance|usdt|consignacion"
            r"|efectivo|transferencia|tarjeta|credito|debito|visa|mastercard|qr|pse|deposito"
            r"|abitab|redpagos|cheque|contra ?entrega|cuota|datafono|divisa|wompi|bold)(?:s|es)?\b"
        ),
    ),
    (
        CONDITION,
        re.compile(
            r"\b(?:(?P<root>grati|garanti|descuento|promo|oferta|rebaja|regal|devol|reembols)\w*"
            r"|sin costo|sin recargo|2x1)\b"
        ),
    ),
    (
        ADDRESS,
        re.compile(
            r"\b(?:(?:frente|al lado|diagonal|cerca|detras) (?:al?|del?)"
            r"(?! (?:ti|tu|tus|vos|usted|ustedes|su|sus|nosotros|cualquier|cada)\b)"
            # «cerca de cinco minutos» measures; the figure is looked at on its own
            rf"(?! (?:(?:{_WORD}|una?|medi[oa]|y|\d+) )+"
            r"(?:minuto|hora|dia|semana|mes|peso|dolar|bolivar))"
            r"(?: (?:la|las|el|los))? \w+"
            r"|cuadra|esquina|centro comercial|en el centro|calle|carrera|avenida)\b"
        ),
    ),
    (OTHER, _SENSITIVE_RE),
)
#: A capital in the middle of a sentence is somebody's or some place's name.
_NAME_RE = re.compile(r"(?<=[^\W_])(?:,? +)([A-ZÁÉÍÓÚÜÑ][\w'’&-]+)")
#: The names of a menu's options, which some write with a capital: «Toca Ver Catálogo».
_COMMON: Final = frozenset(
    "whatsapp si no ver menu catalogo carta horario horarios ubicacion pedido pedidos envio envios "
    "domicilio domicilios entregas precios productos servicios pagos cambios promociones "
    "persona asesor inicio".split()
)
_AROUND: Final = ".,;:!?()«»“”\"'*_"


#: A link or account: the ones `propose_ai` knows and any «name.ending»; a sentence that starts
#: without a space («esperamos.Gracias») is none.
_LINK_RE = re.compile(rf"{_KNOWN_LINK_RE.pattern}|\w\.(?-i:[a-z]{{2,}}|[A-Z]{{2,}})\b", re.I)

_DAY: Final = r"(?:lun|mar|mie|jue|vie|sab|dom)"
#: What the owner writes short → the word they mean, added to what they said.
_SHORT: Final[tuple[tuple[re.Pattern[str], str], ...]] = (
    *(
        (re.compile(rf"\b{word[:3]}\b"), word)
        for word in "lunes miercoles jueves viernes sabado domingo".split()
    ),
    (re.compile(rf"\bmar\b\.?\s*(?:a|y|-|,|/)\s*{_DAY}\b"), "martes"),
    (re.compile(rf"\b{_DAY}\.?\s*(?:a|y|-|,|/)\s*mar\b"), "martes"),
    (re.compile(r"\bcll?\b"), "calle"),
    (re.compile(r"\b(?:cra|cr|kra|kr)\b"), "carrera"),
    (re.compile(r"\bavd?a?\b"), "avenida"),
    # «Damos crédito» alone is no card.
    (re.compile(r"\bcredito (?:y|o) debito\b|\bdebito (?:y|o) credito\b"), "tarjeta de credito"),
    (re.compile(r"\bdebito\b"), "tarjeta de debito"),
    (re.compile(r"\b(?:visa|mastercard)\b"), "tarjeta"),
)


def _stem(phrase: str) -> str:
    """The singular, more or less: «cuotas» → «cuota», «consignaciones» → «consignacion»."""
    phrase = " ".join(phrase.split())
    return re.sub(r"(?<=[nrldj])es$|s$", "", phrase)


@dataclass(frozen=True)
class Known:
    """Everything the owner has said."""

    text: str
    figures: dict[str, frozenset[str]] = field(repr=False)
    phones: tuple[str, ...] = field(repr=False)

    @classmethod
    def of(cls, texts: Iterable[str]) -> Known:
        text = plain("\n".join(texts))
        figures: dict[str, frozenset[str]] = {}
        for _start, _end, value, sort in _figures(text):
            for same in filter(None, ((value, sort), _other_clock(value, sort))):
                figures[same[0]] = figures.get(same[0], frozenset()) | {same[1]}
        phones = tuple(re.sub(r"\D", "", m.group()) for m in _PHONE_RE.finditer(text))
        meant = [word for short, word in _SHORT if short.search(text)]
        return cls(" ".join("\n".join([text, *meant]).split()), figures, phones)

    def says(self, phrase: str) -> bool:
        """The whole word, or its plural or singular."""
        word = re.escape(_stem(plain(phrase)))
        return re.search(rf"(?<!\w){word}(?:s|es)?(?!\w)", self.text) is not None

    def claims(self, match: re.Match[str]) -> bool:
        """A claim of `_CLAIMS`; one with a root, in any of its words: «promo», «promociones»."""
        if root := match.groupdict().get("root"):
            return re.search(rf"\b{root}", self.text) is not None
        return self.says(match.group())

    def links(self, link: str) -> bool:
        bare = re.sub(r"^(?:https?://)?(?:www\.)?", "", link).rstrip("/")
        return re.search(rf"(?<![\w-]){re.escape(bare)}(?![\w-]|\.\w)", self.text) is not None


@dataclass(frozen=True)
class Grounded:
    text: str
    gaps: tuple[str, ...] = ()  # what was taken out, by the name of the gap left there


def _contacts(text: str, known: Known) -> Iterator[tuple[_Span, bool]]:
    """Links, accounts and phones, and whether each one is known."""
    for match in re.finditer(r"\S+", text):
        word = match.group().strip(_AROUND)
        if word and (_LINK_RE.search(word) or re.match(r"@\w", word)):
            start = match.start() + match.group().index(word)
            yield (start, start + len(word), LINK), known.links(plain(word))
    for match in _PHONE_RE.finditer(text):
        if not _THOUSANDS_RE.match(match.group()):
            digits = re.sub(r"\D", "", match.group())
            yield (*match.span(), PHONE), any(digits in phone for phone in known.phones)


def _unknown(text: str, known: Known) -> list[_Span]:
    low = plain(text)
    contacts = list(_contacts(text, known))
    out = [span for span, there in contacts if not there]

    def in_contact(start: int, end: int) -> bool:
        return any(start < e and s < end for (s, e, _gap), _there in contacts)

    for start, end, value, sort in _figures(low):
        if not in_contact(start, end) and not known.figures.get(value, frozenset()) & _SAME[sort]:
            out.append((start, end, _GAP_OF[sort]))
    for gap, claim in _CLAIMS:
        for match in claim.finditer(low):
            if not in_contact(*match.span()) and not known.claims(match):
                out.append((*match.span(), gap))
    for match in _NAME_RE.finditer(text):
        word = match.group(1)
        if plain(word) not in _COMMON and not in_contact(*match.span(1)) and not known.says(word):
            out.append((*match.span(1), NAME))
    return out


def ground(text: str, known: Known) -> Grounded:
    """`text` with a gap in the place of each thing that nobody said."""
    spans = _unknown(text, known)
    if not spans:
        return Grounded(text)
    # A gap the model left stays, unless it holds what it should not: then all of it goes.
    for gap in _GAP_RE.finditer(text):
        inside = [s for s in spans if s[0] < gap.end() and gap.start() < s[1]]
        if inside:
            spans = [s for s in spans if s not in inside] + [(*gap.span(), OTHER)]
    merged: list[_Span] = []
    for start, end, name in sorted(spans, key=lambda s: (s[0], -s[1])):
        if merged:
            first, last, before = merged[-1]
            if start < last or (before == name and not text[last:start].strip(" ,")):
                merged[-1] = (first, max(last, end), before)
                continue
        merged.append((start, end, name))
    out, at = "", 0
    for start, end, name in merged:
        kept = text[start:end]
        end -= len(kept) - len(kept.rstrip())
        out += f"{text[at:start]}[{name}]"
        at = end
    return Grounded(out + text[at:], tuple(name for *_, name in merged))


__all__ = ["Grounded", "Known", "ground", "plain"]
