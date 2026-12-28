"""The one reader of the data in a Clip's texts (m-25367364): prices, deals, hours and dates,
each with what it means, however it is written. `missing_owner_data` (what a version lost of
the owner's) and the figure checks of `clip_text_ai` compare these, not spellings. No model.

The keys:

- price: `(value, currency or None)`, decimals kept;
- deal: `("nxm", take, pay)`, `("pct", n)` or `("free",)`;
- hour: `("at", hour)` or `("range", hour, hour)`, an hour being `(h 0-23, minute, exact)`,
  `exact` when the text says which half of the day;
- date: `("day", (d, m))`, `("range", (d, m), (d, m))`, `("weekday", name)`,
  `("days", name, name)` or `("weekend",)`.

A range is ONE datum, and «de 6 a 8» is an hour range only with a sign of the time of day.
The number lexing the figure checks share lives here too.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any, Final, NamedTuple

from qualify_api.creative.context_ai import _plain

# -- lexing ----------------------------------------------------------------------------------

_UNITS: Final[Mapping[str, int]] = {
    "cero": 0, "un": 1, "uno": 1, "una": 1, "dos": 2, "tres": 3, "cuatro": 4, "cinco": 5,
    "seis": 6, "siete": 7, "ocho": 8, "nueve": 9, "diez": 10, "once": 11, "doce": 12,
    "trece": 13, "catorce": 14, "quince": 15, "dieciseis": 16, "diecisiete": 17,
    "dieciocho": 18, "diecinueve": 19, "veinte": 20, "veintiun": 21, "veintiuno": 21,
    "veintiuna": 21, "veintidos": 22, "veintitres": 23, "veinticuatro": 24,
    "veinticinco": 25, "veintiseis": 26, "veintisiete": 27, "veintiocho": 28,
    "veintinueve": 29, "treinta": 30, "cuarenta": 40, "cincuenta": 50, "sesenta": 60,
    "setenta": 70, "ochenta": 80, "noventa": 90, "cien": 100, "ciento": 100,
    "doscientos": 200, "trescientos": 300, "cuatrocientos": 400, "quinientos": 500,
    "seiscientos": 600, "setecientos": 700, "ochocientos": 800, "novecientos": 900,
}  # fmt: skip
_PERCENT = re.compile(r"\bpor\s*cien(?:to)?\b|%")
_DAYPARTS: Final = frozenset({"manana", "tarde", "noche"})
_WEEKDAYS: Final = frozenset(
    {"lunes", "martes", "miercoles", "jueves", "viernes", "sabado", "sabados", "domingo",
     "domingos"}
)  # fmt: skip
_DAYPART_PHRASES: Final = [["de", "la", part] for part in sorted(_DAYPARTS)]
#: A time of day, one number: «6:30», also next to a colon of punctuation («Horario: 6:30:
#: desayunos»), never inside «6:30:15».
_TIME = re.compile(r"(?<![\d.,])(?<!\d:)(?:[01]?\d|2[0-4]):[0-5]\d(?!\d|:\d|[.,]\d)")
#: A number (grouped or plain, its decimals apart), a word or a sign.
_USE_TOKENS = re.compile(
    rf"(?P<time>{_TIME.pattern})|"
    r"(?P<number>\d{1,3}(?:[ .,\u00a0]\d{3})+(?!\d)|\d+)(?:[.,]\d+)?|[a-z]+|[%$€×#]"
    r"|(?P<stop>[.,;:!?()\n|])"
)
_BS = re.compile(r"\bbs\.")
_AMPM = re.compile(r"\b([ap])\.\s?m\b\.?")
#: The bolivar's code, written in capitals («ves» is also «you see»).
_VES = re.compile(r"\bVES\b")
#: Each way of writing a currency and which one it is. «$» alone is pesos or dollars.
_CURRENCY_OF: Final[Mapping[str, str]] = {
    "$": "$", "€": "eur", "euro": "eur", "euros": "eur", "peso": "peso", "pesos": "peso",
    "cop": "peso", "uyu": "peso", "luca": "peso", "lucas": "peso", "dolar": "usd",
    "dolares": "usd", "usd": "usd", "bolivar": "bs", "bolivares": "bs", "bs": "bs",
    "sol": "sol", "soles": "sol",
}  # fmt: skip
_CURRENCIES: Final = frozenset(_CURRENCY_OF)
#: Words next to a number that do not say what it counts.
_NOT_COUNTED: Final = frozenset(
    {"al", "am", "cada", "como", "con", "de", "del", "desde", "diario", "diarios", "el", "en",
     "es", "estamos", "hasta", "hs", "la", "las", "le", "lo", "los", "mas", "me", "menos", "mil",
     "no", "nos", "off", "para", "pero", "pm", "por", "que", "se", "si", "somos", "son", "su",
     "te", "todas", "todos", "tu", "un", "una", "ya"}
)  # fmt: skip
#: A number after «desde» or «en» is a year from here to the current one.
_FIRST_YEAR: Final = 1800
_DISCOUNT_WORD = re.compile(
    r"desc(?:uent|ont|to\b|$)|dcto|off|menos|rebaj|ofert|promo|ahorr|gratis|bono|reembols|devol"
)
_HOUR_LEADS: Final = tuple([lead, art] for lead in ("a", "desde", "hasta") for art in ("la", "las"))
_HOUR_MARKS: Final = frozenset({"am", "pm", "hs", "h"})


class _Number(NamedTuple):
    """A number of a text: its value and the tokens `start` to `end` that write it. `year`:
    four digits with no separator, from `_FIRST_YEAR` to the current year. A time of day is
    one number, its hour the value."""

    value: int
    start: int
    end: int
    in_digits: bool
    year: bool
    minute: int = 0
    time: bool = False


def _is_number(token: str) -> bool:
    return token in _UNITS or token == "mil" or token.isdigit()


def _read_words(tokens: list[str], i: int) -> tuple[int, int, bool]:
    """The number in words that starts at `tokens[i]`: where it ends, its value and whether
    it says how many thousands («dos mil», not a «mil» alone)."""
    j, total, current, numbered_mil = i, 0, 0, False
    while j < len(tokens):
        word = tokens[j]
        if word == "mil":
            # a «mil» alone («mil gracias») is not a figure; «dos mil» is
            numbered_mil = numbered_mil or current > 0
            total, current = total + max(current, 1) * 1000, 0
        elif word in _UNITS:
            current += _UNITS[word]
        elif (
            word == "y"
            and j > i
            and j + 1 < len(tokens)
            and 30 <= _UNITS.get(tokens[j - 1], 0) <= 90
            and _UNITS.get(tokens[j - 1], 0) % 10 == 0
            and 1 <= _UNITS.get(tokens[j + 1], 0) <= 9
        ):
            pass  # «cuarenta y cinco»
        else:
            break
        j += 1
    return j, total + current, numbered_mil


_HOUR_WORD: Final = (
    r"(?:\d{1,2}|veinticuatro|veintitres|veintidos|veintiuna?|veinte|diecinueve|dieciocho|"
    r"diecisiete|dieciseis|quince|catorce|trece|doce|once|diez|nueve|ocho|siete|seis|cinco|"
    r"cuatro|tres|dos|una)"
)
_MINUTE_WORD: Final = (
    r"(?:media|cuarto|[1-5]\d|(?:treinta|cuarenta|cincuenta)"
    r"(?:\s+y\s+(?:uno|dos|tres|cuatro|cinco|seis|siete|ocho|nueve))?|veinticuatro|veintitres|"
    r"veintidos|veintiuno|veinticinco|veintiseis|veintisiete|veintiocho|veintinueve|veinte|"
    r"diecinueve|dieciocho|diecisiete|dieciseis|quince|catorce|trece|doce|once|diez)"
)
_SPOKEN: Final = rf"(?P<time>(?P<hour>{_HOUR_WORD})\s+y\s+(?P<minute>{_MINUTE_WORD}))"
#: «seis y media» where it can only be an hour: after «a las», in «de N a M», or before
#: «am», «pm» or «de la tarde».
_SPOKEN_TIMES: Final = tuple(
    re.compile(pattern)
    for pattern in (
        r"(?:\b(?:a|desde|hasta|de)\s+las?|\b(?:de|desde)\s+[a-z0-9:]+(?:\s*[ap]\.?\s?m\b\.?)?"
        r"\s+(?:a|hasta)(?:\s+las?)?)"
        rf"\s+{_SPOKEN}(?![a-z0-9%]|[.,]\d|\s*mil\b)",
        rf"\b{_SPOKEN}(?=\s*(?:am\b|pm\b|[ap]\.\s?m\b|de\s+la\s+(?:manana|tarde|noche)\b))",
        # the start of a range: «de seis y media a once»
        rf"\b(?:de|desde)\s+{_SPOKEN}(?=\s+(?:a|hasta)\s+(?:las?\s+)?{_HOUR_WORD}\b)",
    )
)


def _value_of(words: str) -> int:
    """The number of «30», «seis» or «cuarenta y cinco»."""
    return int(words) if words.isdigit() else sum(_UNITS.get(word, 0) for word in words.split())


def _as_time(found: re.Match[str]) -> str:
    hour = _value_of(found["hour"])
    minute = {"media": 30, "cuarto": 15}.get(found["minute"]) or _value_of(found["minute"])
    if not 1 <= hour <= 24:
        return found[0]
    lead = found[0][: found.start("time") - found.start()]
    return lead + f"{hour}:{minute:02d}".ljust(len(found["time"]))


def _clock(plain_text: str) -> str:
    """Spoken minutes as digits: «a las seis y media» is «a las 6:30». The length stays."""
    for pattern in _SPOKEN_TIMES:
        plain_text = pattern.sub(_as_time, plain_text)
    return plain_text


def _tokenize(spelled: str) -> tuple[list[str], list[tuple[int, int]], set[int]]:
    """The tokens of `spelled` («|» for punctuation), where each one is, and which are years."""
    tokens: list[str] = []
    spans: list[tuple[int, int]] = []
    years: set[int] = set()
    this_year = datetime.now(UTC).year
    for match in _USE_TOKENS.finditer(spelled):
        if match["time"]:
            tokens.append(match["time"])
        elif match["number"]:
            written = match[0]
            if len(written) == 4 and written.isdigit() and _FIRST_YEAR <= int(written) <= this_year:
                years.add(len(tokens))
            tokens.append(re.sub(r"\D", "", match["number"]))
        else:
            tokens.append("|" if match["stop"] else match[0])
        spans.append(match.span())
    return tokens, spans, years


def _numbers(tokens: list[str], years: set[int]) -> list[_Number]:
    """The numbers among the tokens, in digits or words («15 mil» is 15000)."""
    numbers: list[_Number] = []
    i = 0
    while i < len(tokens):
        if ":" in tokens[i] and tokens[i][0].isdigit():
            hour, minute = map(int, tokens[i].split(":"))
            numbers.append(_Number(hour, i, i + 1, True, False, minute, True))
            i += 1
            continue
        if tokens[i].isdigit():
            end, value = i + 1, int(tokens[i])
            if tokens[end : end + 1] == ["mil"]:
                end, value = end + 1, value * 1000
        elif tokens[i] in _UNITS or tokens[i] == "mil":
            end, value, _ = _read_words(tokens, i)
        else:
            i += 1
            continue
        year = i in years and end == i + 1
        numbers.append(_Number(value, i, end, tokens[i].isdigit(), year))
        i = end
    return numbers


def _at(tokens: list[str], index: int) -> str:
    return tokens[index] if 0 <= index < len(tokens) else ""


def _content(word: str) -> str:
    """`word` when it can say what a number is about, else ""."""
    if len(word) < 2 or not word.isalpha() or word in _NOT_COUNTED or word in _CURRENCIES:
        return ""
    return "" if _is_number(word) else word


# -- the data --------------------------------------------------------------------------------


class OwnerDatumKind(StrEnum):
    PRICE = "price"
    PROMO = "promo"
    DATE = "date"
    SCHEDULE = "schedule"


@dataclass(frozen=True)
class OwnerDatum:
    """A price, a deal, a date or an hour the owner wrote, as they wrote it."""

    kind: OwnerDatumKind
    text: str


class Found(NamedTuple):
    """A datum of a text: its meaning (`key`) and the characters that write it."""

    kind: OwnerDatumKind
    key: tuple[Any, ...]
    start: int
    end: int


_MONTHS: Final = (
    "enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre",
    "octubre", "noviembre", "diciembre",
)  # fmt: skip
_DAY_SLASH_MONTH = re.compile(r"(?<![\w.,/$])(?!24/7)([0-3]?\d)/(1[0-2]|0?[1-9])(?![\w/]|[.,]\d)")
_WEEKEND = re.compile(r"\bfin(?:es)?\s+de\s+semana\b")
_NOON = re.compile(r"\bmedio\s?dia\b")
_MIDNIGHT = re.compile(r"\bmedia\s?noche\b")
#: Before a number, these say it is a price.
_SAYS_PRICE: Final = frozenset({"cuesta", "cuestan", "vale", "valen", "precio", "valor"})
#: A number after one of these is an address, a phone or a reference, not a price.
_NOT_PRICE_AFTER: Final = frozenset(
    {"local", "calle", "carrera", "cra", "avenida", "av", "tel", "telefono", "cel", "celular",
     "whatsapp", "codigo", "cod", "ref", "referencia", "modelo", "motor", "nit", "piso", "apto",
     "#"}
)  # fmt: skip
#: A number followed by one of these is a measure.
_MEASURES: Final = frozenset(
    {"g", "gr", "grs", "gramos", "kg", "kilo", "kilos", "ml", "l", "lt", "litro", "litros", "mah",
     "cc", "m", "m2", "cm", "mm", "km", "gb", "tb", "oz", "onzas", "metros", "libras"}
)  # fmt: skip
_TAKE: Final = frozenset(
    {"lleva", "lleve", "lleves", "llevas", "llevate", "compra", "compre", "compras"}
)
_PAY: Final = frozenset({"paga", "pague", "pagas", "pagues"})
#: With one of these in the sentence, «de 6 a 8» is an hour range.
_SCHEDULE_WORDS: Final = frozenset(
    {"abrimos", "abre", "abren", "abierto", "abierta", "abiertos", "abriremos", "cerramos",
     "cierra", "atendemos", "atencion", "atiende", "horario", "horarios", "hora", "horas"}
)  # fmt: skip


def _fold(text: str) -> str:
    """`_plain` one character for one, so a position in it is a position in `text`."""
    return "".join(_plain(char)[:1] or char for char in unicodedata.normalize("NFC", text))


def _part_at(tokens: list[str], index: int) -> tuple[str, int]:
    """The part of the day said at `index` («pm», «de la tarde») and where it ends."""
    if _at(tokens, index) in _HOUR_MARKS:
        return (tokens[index] if tokens[index] in ("am", "pm") else ""), index + 1
    if tokens[index : index + 3] in _DAYPART_PHRASES:
        return tokens[index + 2], index + 3
    return "", index


def _hour(number: _Number, part: str) -> tuple[int, int, bool]:
    """`(h, minute, exact)`: «6 pm» and «18:00» are `(18, 0, True)`; a bare «6» may be either."""
    h = number.value % 24
    if part in ("pm", "tarde", "noche") and h < 12:
        h += 12
    elif h == 12 and part in ("am", "noche"):
        h = 0
    return h, number.minute, bool(part) or h > 12 or h == 0


class _Reading:
    """One text being read: its tokens and what has been found."""

    def __init__(self, text: str) -> None:
        spelled = _fold(_VES.sub("bs ", text))
        #: What was rewritten shorter: a token inside one ends where the written words did.
        rewritten: list[tuple[int, int]] = []
        for pattern, word in (
            (_AMPM, lambda m: f"{m[1]}m"),
            (_BS, lambda m: "bs"),
            (_PERCENT, lambda m: "%"),
            (_NOON, lambda m: "12:00"),
            (_MIDNIGHT, lambda m: "0:00"),
        ):
            rewritten += [m.span() for m in pattern.finditer(spelled)]
            spelled = pattern.sub(lambda m, w=word: w(m).ljust(len(m[0])), spelled)
        rewritten += [m.span("time") for p in _SPOKEN_TIMES for m in p.finditer(spelled)]
        spelled = _clock(spelled)
        self.found: list[Found] = []
        for match in _DAY_SLASH_MONTH.finditer(spelled):
            key = ("day", (int(match[1]), int(match[2])))
            self.found.append(Found(OwnerDatumKind.DATE, key, *match.span()))
            spelled = spelled[: match.start()] + " " * len(match[0]) + spelled[match.end() :]
        for match in _WEEKEND.finditer(spelled):
            self.found.append(Found(OwnerDatumKind.DATE, ("weekend",), *match.span()))
        self.spelled = spelled
        self.tokens, spans, years = _tokenize(spelled)
        self.spans = [
            (start, max([end, *(last for first, last in rewritten if first < end <= last)]))
            for start, end in spans
        ]
        self.numbers = _numbers(self.tokens, years)
        self.by_start = {n.start: n for n in self.numbers}
        self.by_end = {n.end: n for n in self.numbers}
        #: Tokens already part of a datum.
        self.used: set[int] = set()

    def at(self, index: int) -> str:
        return _at(self.tokens, index)

    def add(self, kind: OwnerDatumKind, key: tuple[Any, ...], first: int, last: int) -> None:
        self.found.append(Found(kind, key, self.spans[first][0], self.spans[last][1]))
        self.used.update(range(first, last + 1))

    def free(self, number: _Number) -> bool:
        return number.start not in self.used

    # -- dates

    def _day_before(self, index: int) -> tuple[int, int] | None:
        """The day written just before `index` («de» aside): `(day, first token)`."""
        index -= self.at(index - 1) == "de"
        if self.at(index - 1) == "primero":
            return 1, index - 1
        number = self.by_end.get(index)
        if number and 1 <= number.value <= 31 and not number.time:
            return number.value, number.start
        return None

    def dates(self) -> None:
        for index, token in enumerate(self.tokens):
            if token not in _MONTHS or index in self.used:
                continue
            month = _MONTHS.index(token) + 1
            before = self._day_before(index)
            if before is None:  # «agosto 15»
                number = self.by_start.get(index + 1)
                if number and 1 <= number.value <= 31 and self.at(number.end) != "%":
                    self.add(
                        OwnerDatumKind.DATE, ("day", (number.value, month)), index, number.end - 1
                    )
                continue
            day, first = before
            lead = first - (self.at(first - 1) == "el")
            start = None
            if self.at(lead - 1) in ("a", "al", "hasta"):  # «del 10 al 15 de agosto»
                named = self.at(lead - 2)
                if named in _MONTHS:
                    earlier = self._day_before(lead - 2)
                    start = earlier and (*earlier, _MONTHS.index(named) + 1)
                else:
                    earlier = self._day_before(lead - 1)
                    start = earlier and (*earlier, month)
            if start:
                key = ("range", (start[0], start[2]), (day, month))
                self.add(OwnerDatumKind.DATE, key, start[1], index)
            else:
                self.add(OwnerDatumKind.DATE, ("day", (day, month)), first, index)
        for index, token in enumerate(self.tokens):
            if token not in _WEEKDAYS or index in self.used:
                continue
            name = token.removesuffix("s") if token in ("sabados", "domingos") else token
            other = index + 2 + (self.at(index + 2) == "el")
            if self.at(index + 1) in ("a", "hasta") and self.at(other) in _WEEKDAYS:
                last = self.at(other)
                last = last.removesuffix("s") if last in ("sabados", "domingos") else last
                self.add(OwnerDatumKind.DATE, ("days", name, last), index, other)
            else:
                self.add(OwnerDatumKind.DATE, ("weekday", name), index, index)

    # -- deals

    def _paid(self, taken: _Number, verbs: frozenset[str]) -> _Number | None:
        """The number after one of `verbs` («paga solo 2» too), a few words after `taken`."""
        for number in self.numbers:
            if number.start <= taken.end + 5 and number.start > taken.end:
                before = number.start - 1
                before -= self.at(before) in ("solo", "solamente")
                if self.at(before) in verbs:
                    return number
        return None

    def _price_of(self, taken: _Number) -> _Number | None:
        """The M of «N … por el precio de M»."""
        for index in range(taken.end, taken.end + 5):
            if self.tokens[index : index + 4] == ["por", "el", "precio", "de"]:
                return self.by_start.get(index + 4)
        return None

    def deals(self) -> None:
        promo = OwnerDatumKind.PROMO
        for index, token in enumerate(self.tokens):
            if token == "gratis":
                self.add(promo, ("free",), index, index)
            elif token == "sin" and self.at(index + 1) in ("costo", "cargo", "coste"):
                self.add(promo, ("free",), index, index + 1)
            elif token == "mitad" and self.tokens[index + 1 : index + 3] == ["de", "precio"]:
                self.add(promo, ("pct", 50), index, index + 2)
        for number in self.numbers:
            if not self.free(number) or number.time:
                continue
            before, after = self.at(number.start - 1), self.at(number.end)
            other = self.by_start.get(number.end + 1)
            if after in ("x", "×", "por") and other is not None:
                # «2x1», «dos por uno»; «una por una» is «one by one», «2 por 25.000» a price
                if other.value < 100 and not number.value == other.value == 1:
                    self.add(promo, ("nxm", number.value, other.value), number.start, other.end - 1)
                    continue
            if (paid := self._price_of(number)) is not None:
                self.add(promo, ("nxm", number.value, paid.value), number.start, paid.end - 1)
                continue
            if before in _TAKE:
                if (paid := self._paid(number, _PAY)) is not None:  # «lleva 3 y paga 2»
                    key = ("nxm", number.value, paid.value)
                    self.add(promo, key, number.start - 1, paid.end - 1)
                    continue
                got = self._paid(number, _TAKE)
                if got is not None and got.value > number.value:  # «compra 2 y lleva 3»
                    key = ("nxm", got.value, number.value)
                    self.add(promo, key, number.start - 1, got.end - 1)
                    continue
            if after == "%":
                noun_at = number.end + 1 + (self.at(number.end + 1) == "de")
                noun = _content(self.at(noun_at))
                if not noun or _DISCOUNT_WORD.match(noun):  # not «100% algodón»
                    last = number.end
                    if _DISCOUNT_WORD.match(self.at(number.end + 1)):
                        last += 1
                    elif _DISCOUNT_WORD.match(self.at(number.end + 2)):
                        last += 2
                    self.add(promo, ("pct", number.value), number.start, last)
                else:
                    self.used.add(number.start)

    # -- hours

    def _counts(self, end: int) -> bool:
        """Whether the word at `end` is what the number before it counts: «6 años», «15.000
        clientes». Not «15.000 domicilios gratis», where the noun belongs to the deal."""
        index = end + (self.at(end) == "de")
        noun = _content(self.at(index))
        if not noun.endswith("s") or noun in _WEEKDAYS or noun in ("hs",):
            return False
        return not _DISCOUNT_WORD.match(self.at(index + 1))

    def _sentence(self, index: int) -> set[str]:
        """The words of the sentence of the token at `index` (a comma does not end it)."""

        def ends(at: int) -> bool:
            return self.tokens[at] == "|" and self.spelled[self.spans[at][0]] not in ",:"

        first = last = index
        while first > 0 and not ends(first - 1):
            first -= 1
        while last < len(self.tokens) and not ends(last):
            last += 1
        return set(self.tokens[first:last])

    def hours(self) -> None:
        schedule = OwnerDatumKind.SCHEDULE
        for number in self.numbers:
            if not self.free(number) or number.value > 24:
                continue
            part, joint = _part_at(self.tokens, number.end)
            if self.at(joint) not in ("a", "hasta"):
                continue
            start = joint + 1 + (self.at(joint + 1) in ("la", "las"))
            other = self.by_start.get(start)
            if other is None or other.value > 24:
                continue
            second, last = _part_at(self.tokens, other.end)
            lead = self.at(number.start - 1)
            if self.at(other.end) in _CURRENCIES or self.at(other.end) == "%" or lead == "$":
                continue
            signs = (
                number.time
                or other.time
                or part
                or second
                or lead == "las"
                or self.at(start - 1) == "las"
                or other.value < number.value <= 12
                or self._sentence(number.start) & (_SCHEDULE_WORDS | _WEEKDAYS)
            )
            if not signs or (not second and self._counts(other.end)):
                continue
            # «de 6 a 8 pm» is both; «de 8 a 5 pm» only says the end's
            part = part or (second if number.value < other.value else "")
            key = ("range", _hour(number, part), _hour(other, second))
            self.add(schedule, key, number.start, max(last, other.end) - 1)
        for number in self.numbers:
            if not self.free(number) or number.value > 24:
                continue
            part, last = _part_at(self.tokens, number.end)
            led = self.tokens[max(0, number.start - 2) : number.start] in _HOUR_LEADS
            if number.time or last > number.end or (led and not self._counts(number.end)):
                self.add(
                    schedule, ("at", _hour(number, part)), number.start, max(last, number.end) - 1
                )

    # -- prices

    def _excluded(self, number: _Number) -> bool:
        index = number.start - 1
        while self.at(index) in ("|", "numero", "nro", "no"):
            index -= 1
        return self.at(index) in _NOT_PRICE_AFTER or self.at(number.end) in _MEASURES

    def _amount(self, number: _Number) -> tuple[Decimal, bool, int]:
        """The value with its decimals and millions, whether it is written with a thousands
        separator, and the token where it ends."""
        raw = self.spelled[slice(*self.spans[number.start])]
        written = re.fullmatch(r"(\d{1,3}(?:[ .,\u00a0]\d{3})+|\d+)(?:[.,](\d+))?", raw)
        amount, separated = Decimal(number.value), False
        if written:
            separated = bool(re.search(r"[.,]", written[1]))
            if written[2]:
                scale = 1000 if self.at(number.start + 1) == "mil" else 1
                amount += Decimal(f"0.{written[2]}") * scale
        end = number.end
        if self.at(end) in ("millon", "millones"):
            amount, end = amount * 1_000_000, end + 1
            rest = self.by_start.get(end)
            if self.tokens[end : end + 2] == ["y", "medio"]:
                amount, end = amount + 500_000, end + 2
            elif rest is not None and rest.value < 1_000_000:
                amount, end = amount + rest.value, rest.end
        return amount, separated, end

    def _currency(self, first: int, end: int) -> tuple[str | None, int, int]:
        """The currency around the number of tokens `first` to `end`, and the tokens that then
        write the price."""
        index = end + (self.at(end) == "de")
        after = _CURRENCY_OF.get(self.at(index))
        before = _CURRENCY_OF.get(self.at(first - 1))
        currency = after if after and after != "$" else before or after
        if before:
            first -= 1
            if before == "$" and self.at(first - 1) == "us":
                first, currency = first - 1, "usd"
        return currency, first, index if after else end - 1

    def prices(self) -> None:
        for number in self.numbers:
            if not self.free(number) or number.time:
                continue
            amount, separated, end = self._amount(number)
            currency, first, last = self._currency(number.start, end)
            before = self.at(number.start - 1)
            if currency is None:
                if self._excluded(number):
                    continue
                says = before in _SAYS_PRICE or (
                    before == "solo" and self.at(number.start - 2) in ("a", "por")
                )
                if not says and self._counts(end):
                    continue
                digits = self.at(number.start)
                large = amount >= 1000 and len(digits) < 7 or end > number.start + 1
                priced = (
                    (separated and amount >= 1000)
                    or (before == "a" and amount >= 1000 and not _is_number(self.at(first - 2)))
                    or (large and amount >= 1000 and not amount % 100 and not number.year)
                )
                if not (says or priced):
                    continue
            self.add(OwnerDatumKind.PRICE, (amount, currency), first, last)


def read_data(text: str) -> list[Found]:
    """The prices, deals, dates and hours of `text`, in the order they are written."""
    reading = _Reading(text)
    reading.dates()
    reading.deals()
    reading.hours()
    reading.prices()
    return sorted(reading.found, key=lambda item: item.start)


# -- comparing -------------------------------------------------------------------------------


def _same_currency(one: str | None, other: str | None) -> bool:
    """One that says none fits any; «$» is pesos or dollars."""
    if one is None or other is None or one == other:
        return True
    return "$" in (one, other) and bool({one, other} & {"peso", "usd"})


def _same_hour(one: tuple[int, int, bool], other: tuple[int, int, bool]) -> bool:
    if one[1] != other[1]:
        return False
    return one[0] == other[0] if one[2] and other[2] else one[0] % 12 == other[0] % 12


def _matches(datum: Found, other: Found) -> bool:
    if datum.kind is not other.kind:
        return False
    key, said = datum.key, other.key
    if datum.kind is OwnerDatumKind.PRICE:
        return key[0] == said[0] and _same_currency(key[1], said[1])
    if datum.kind is OwnerDatumKind.SCHEDULE:
        if key[0] == "range":
            return said[0] == "range" and all(map(_same_hour, key[1:], said[1:]))
        return any(_same_hour(key[1], hour) for hour in said[1:])  # or an end of a range
    if key[0] == "day" and said[0] == "range":
        return key[1] in said[1:]
    if key[0] == "weekday" and said[0] == "days":
        return key[1] in said[1:]
    return key == said


def says(datum: Found, data: Sequence[Found]) -> bool:
    """Whether `data` holds what `datum` says."""
    return any(_matches(datum, other) for other in data)


def owner_words(text: str, about: str) -> str:
    """What the owner wrote: their text or, when they wrote none, what they say the video is
    about."""
    return text if text.strip() else about


def missing_owner_data(owner_text: str, version: str, about: str = "") -> tuple[OwnerDatum, ...]:
    """What the owner wrote that `version` does not say: prices, deals, dates and hours, as
    the owner wrote them. `about` (what they say the video is about) adds the data that
    `owner_text` does not already say: the field's text is often not the owner's own."""
    owner_text = unicodedata.normalize("NFC", owner_text)
    about = unicodedata.normalize("NFC", about)
    said = read_data(version)
    missing: dict[tuple[OwnerDatumKind, tuple[Any, ...]], OwnerDatum] = {}
    written = read_data(owner_text)
    added = [datum for datum in read_data(about) if not says(datum, written)]
    for source, data in ((owner_text, written), (about, added)):
        for datum in data:
            if not says(datum, said):
                text = source[datum.start : datum.end].strip()
                missing.setdefault((datum.kind, datum.key), OwnerDatum(datum.kind, text))
    return tuple(missing.values())
