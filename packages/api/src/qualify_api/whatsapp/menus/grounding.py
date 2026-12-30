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

from .propose_ai import _LINK_RE, _PHONE_RE, _SENSITIVE_RE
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
_WORD: Final = "|".join(sorted(_WORDS, key=len, reverse=True))
_CURRENCY: Final = r"(?:us\$|u\$s|\$u|\$|usd\b|cop\b|uyu\b|ves\b|bs\.?(?=\s*\d))"
_FIGURE_RE = re.compile(
    rf"(?P<before>{_CURRENCY}\s*|\ba las?\s+|\blas\s+)?"
    rf"(?:(?P<digits>\d+(?:[.,:'’]\d+)*)|\b(?P<words>(?:{_WORD})(?:\s+(?:y\s+)?(?:{_WORD}))*)\b)"
    r"(?P<times>\s*(?:mil|millones|millon|k)\b)?"
    r"(?P<after>\s*(?:%|(?:pesos|dolares|bolivares|usd|cop|uyu|bs)\b|[ap](?:\.\s?m\b\.?|\s?m\b)|hs?\b))?"
)
#: «Elige una de las tres opciones» counts what is on the screen, not a fact of the business.
_COUNTED_RE = re.compile(r"\s+(?:opcion|boton|paso|forma)")
_THOUSANDS_RE = re.compile(r"^\d{1,3}(?:[.,'’]\d{3})+$")
_ITEM_RE = re.compile(r"(?:^|\n)\s*$")  # «1. », at the start of a line


def _value(digits: str | None, words: str | None, times: str) -> str:
    if digits is None:
        number = Decimal(sum(_WORDS.get(word, 0) for word in (words or "").split()))
    elif ":" in digits:
        return digits.lstrip("0").removesuffix(":00")
    elif _THOUSANDS_RE.match(digits):
        number = Decimal(re.sub(r"\D", "", digits))
    else:
        whole, *rest = re.split(r"[.,'’]", digits)
        number = Decimal(f"{whole}.{''.join(rest) or 0}")
    factor = 1 if not times else 1_000_000 if "millon" in times else 1_000
    return f"{(number * factor).normalize():f}"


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
        elif _COUNTED_RE.match(rest):
            continue
        clock = before.strip() in ("a la", "a las", "las")
        if clock:
            start += len(before)
        if after == "%":
            sort = "percent"
        elif re.match(r"[ap]\.?\s?m", after):
            sort = f"{after[0]}m"
        elif (before and not clock) or match["times"] or after not in ("", "h", "hs"):
            sort = "money"
        else:
            sort = "hour" if clock or after or ":" in (match["digits"] or "") else ""
        yield (
            start,
            match.end(),
            _value(match["digits"], match["words"], match["times"] or ""),
            sort,
        )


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
#: over `plain` text; the plural is the same word («sábado», «sábados»).
_CLAIMS: Final[tuple[tuple[str, re.Pattern[str]], ...]] = (
    (
        DAYS,
        re.compile(
            r"\b(?:lunes|martes|miercoles|jueves|viernes|sabado|domingo|festivo|feriado"
            r"|fin(?:es)? de semana|todos los dias|dias habiles|entre semana)s?\b"
        ),
    ),
    (HOUR, re.compile(r"\b(?:y media|y cuarto|mediodia|medianoche)\b")),
    (
        PAYMENT,
        re.compile(
            r"\b(?:nequi|daviplata|davivienda|bancolombia|transfiya|zelle|paypal|pago movil|bre b"
            r"|bre-b|yape|prex|oca|addi|sistecredito|mercado ?pago|binance|usdt|consignacion"
            r"|efectivo|transferencia|tarjeta|credito|debito|visa|mastercard|qr|pse|deposito"
            r"|abitab|redpagos|cheque|contra ?entrega|cuotas?)(?:s|es)?\b"
        ),
    ),
    (
        CONDITION,
        re.compile(
            r"\b(?:grati|garanti|descuento|promo|oferta|rebaja|regal|devol|reembols|sin costo"
            r"|sin recargo|2x1)\w*"
        ),
    ),
    (
        ADDRESS,
        re.compile(
            r"\b(?:frente al?|al lado de|diagonal a|cerca de|detras de|esquina|centro comercial"
            r"|en el centro|calle|carrera|avenida)\b"
        ),
    ),
    (OTHER, _SENSITIVE_RE),
)
#: A capital in the middle of a sentence is somebody's or some place's name.
_NAME_RE = re.compile(r"(?<=[^\W_])(?:,? +)([A-ZÁÉÍÓÚÜÑ][\w'’&-]+)")
_COMMON: Final = frozenset({"whatsapp", "si", "no"})
_AROUND: Final = ".,;:!?()«»“”\"'*_"


def _stem(phrase: str) -> str:
    return " ".join(phrase.split()).rstrip("s")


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
            figures[value] = figures.get(value, frozenset()) | {sort}
        phones = tuple(re.sub(r"\D", "", m.group()) for m in _PHONE_RE.finditer(text))
        return cls(" ".join(text.split()), figures, phones)

    def says(self, phrase: str) -> bool:
        return re.search(rf"(?<!\w){re.escape(_stem(plain(phrase)))}", self.text) is not None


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
            yield (start, start + len(word), LINK), word in known.text
    for match in _PHONE_RE.finditer(text):
        if not _THOUSANDS_RE.match(match.group()):
            digits = re.sub(r"\D", "", match.group())
            yield (*match.span(), PHONE), any(digits in phone for phone in known.phones)


def _unknown(text: str, known: Known) -> list[_Span]:
    low = plain(text)
    contacts = list(_contacts(low, known))
    out = [span for span, there in contacts if not there]

    def in_contact(start: int, end: int) -> bool:
        return any(start < e and s < end for (s, e, _gap), _there in contacts)

    for start, end, value, sort in _figures(low):
        if not in_contact(start, end) and not known.figures.get(value, frozenset()) & _SAME[sort]:
            out.append((start, end, _GAP_OF[sort]))
    for gap, claim in _CLAIMS:
        for match in claim.finditer(low):
            if not in_contact(*match.span()) and not known.says(match.group()):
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
