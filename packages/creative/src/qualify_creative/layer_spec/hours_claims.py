"""The times a text states about being open (m-25017300), and whether a source states them.

`text_rules` reads which DAYS a text names; this module reads the TIMES: a clock time, a
range, or a vague promise («24 horas», «toda la noche», «hasta tarde»). Each is a `TimeFact`
with the days named next to it, checked against the saved opening hours or the owner's brief.

Refusing a good text costs more than missing a claim: a text is read as stating opening
hours only when it speaks of being open (`_OPENING`), says nothing but the time
(`_is_bare`) or puts a range next to a day. «Almuerzos desde las 12», «24 horas de
fermentación» or a class's timetable (`_ACTIVITIES`) state none. A source
(saved hours, brief) is read in full. What a claim cannot prove is not supported. «Hasta
tarde» is proved by hours that close at `LATE_CLOSING` or later.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace

DayReader = Callable[[Sequence[str]], Sequence[tuple[int, list[str], str]]]

_DAY_MINUTES = 24 * 60
#: saved hours closing from this minute on (or past midnight) prove «hasta tarde»
LATE_CLOSING = 22 * 60
_TOKEN = re.compile(r"\d{1,2}:[0-5]\d|\d+(?:[.,]\d+)*|[a-z]+|[^\sa-z\d]")
_MERIDIEM = re.compile(r"(?<=\d)\s*\b([ap])\s?\.?\s?m\b\.?|(?<=\d)\s*([ap])\.?m\b\.?")
_GLUED_MINUTES = re.compile(r"(?<=\d)\s?h\s?(?=[0-5]\d\b)")
_DOTTED_TIME = re.compile(r"\b([01]?\d|2[0-3])\.([0-5]\d)(?= ?(?:[ap] ?\.? ?m\b|h\b|hrs\b|hs\b))")
_DAY_DOT = re.compile(r"\b(lun|mar|mie|mier|jue|vie|sab|dom|hrs|hr|hs)\.")
_SEGMENT = re.compile(r"[;!?¡¿|•]|\.(?=\s|$)")

_WRITTEN_HOURS = {
    word: n
    for n, word in enumerate(
        "una dos tres cuatro cinco seis siete ocho nueve diez once doce".split(), start=1
    )
}
#: what a number counts when it follows it — then it is no time («de 7 a 20 personas»)
_COUNTED = frozenset(
    "% x g gr grs gramo gramos kg kilo kilos ml l litro litros cc onza onzas oz cm m m2 metro "
    "metros km cuadra cuadras unidad unidades pieza piezas porcion porciones persona personas "
    "sabor sabores ingrediente ingredientes opcion opciones tipo tipos paso pasos segundo "
    "segundos minuto minutos min dia dias semana semanas mes meses ano anos cuota cuotas mil "
    "estrella estrellas pedido pedidos talla tallas".split()
)
_MONTHS = frozenset(
    "enero febrero marzo abril mayo junio julio agosto septiembre setiembre octubre noviembre "
    "diciembre".split()
)
#: a number after one of these is an address or a code
_NUMBERING = frozenset(
    "# no n calle cl cra carrera av avenida local piso casa apto km talla ref".split()
)
#: words that make a segment talk about being open
_OPENING = frozenset(
    "abierto abierta abiertos abiertas abrimos abre abren cerramos cierra cierran cerrado "
    "atendemos atiende atienden atencion servicio horario horarios esperamos estamos visitanos "
    "pedidos domicilios".split()
)
#: the times beside one of these are its own, not the business's (`_excused`)
_ACTIVITIES = frozenset(
    "clase clases taller talleres curso cursos show shows entrega entregas evento eventos "
    "concierto conciertos yoga pilates zumba baile cata catas charla charlas feria ferias "
    "karaoke".split()
)
#: opening words that are about being open wherever they stand; the others of `_OPENING`
#: («estamos», «pedidos») only make a vague promise when they stand next to it
_OPEN_PLAINLY = frozenset(
    "abierto abierta abiertos abiertas abrimos abre abren cerramos cierra cierran cerrado "
    "atendemos atiende atienden atencion horario horarios".split()
)
_WEEKDAYS = ["lunes", "martes", "miercoles", "jueves", "viernes"]
#: the words that may surround a time in a text that says nothing else
_FILLER = frozenset(
    "desde hasta las la los el de del a al y e en entre solo ya hoy manana ahora esta este "
    "todos todas todo toda dia dias fin finde semana festivo festivos feriado feriados ven pasa "
    "antes despues punto am pm h hr hrs hs horas hora mediodia medianoche medio media cuarto "
    "noche tarde madrugada santo santa muy altas cualquier amanecer amanezca que entrada entera "
    "lun mar mie mier jue vie sab dom".split()
)
_OPENS = frozenset({"abrimos", "abre", "abren"})
_CLOSES = frozenset({"cerramos", "cierra", "cierran"})

#: vague promises, by kind, as whole normalised words
_VAGUE: dict[str, tuple[str, ...]] = {
    "all_day": (
        "24 horas",
        "24 h",
        "24 hrs",
        "24 hs",
        "24 / 7",
        "24 / 24",
        "todo el dia",
        "todo el santo dia",
        "a toda hora",
        "a cualquier hora",
        "dia y noche",
        "de dia y de noche",
        "nunca cerramos",
        "no cerramos",
        "sin cerrar",
    ),
    "all_night": ("toda la noche", "toda la madrugada", "la noche entera"),
    "dawn": (
        "hasta la madrugada",
        "hasta de madrugada",
        "hasta el amanecer",
        "hasta que amanezca",
    ),
    "late": ("hasta tarde", "hasta muy tarde", "hasta altas horas", "hasta entrada la noche"),
}


@dataclass(frozen=True)
class TimeFact:
    """One statement about the time of day. `kind`: «range», «start», «end», «at» or a vague
    one of `_VAGUE`. `first` and `last` hold the minutes each written time may mean (a bare
    «8» is 8:00 or 20:00). `days`: the days named next to it, () when none."""

    kind: str
    words: str
    first: frozenset[int] = frozenset()
    last: frozenset[int] = frozenset()
    days: frozenset[str] = frozenset()
    #: said of one day without naming it («hoy», «mañana», «esta noche»)
    some_day: bool = False


@dataclass(frozen=True)
class _Atom:
    minutes: frozenset[int]
    end: int
    #: written as a clock time («5 p. m.», «17:00»): a time on its own
    strong: bool = False
    number: bool = True


def _minutes_of(hour: int, minute: int, period: str) -> frozenset[int]:
    if period == "am":
        hour %= 12
    elif period == "pm":
        hour = hour % 12 + 12
    elif period == "night":
        hour = hour % 12 + 12 if 6 <= hour < 12 else hour % 12
    elif period == "day":
        return frozenset({(hour * 60 + minute) % _DAY_MINUTES})
    elif 1 <= hour <= 12 and not period:
        return frozenset({(hour % 12) * 60 + minute, (hour % 12 + 12) * 60 + minute})
    return frozenset({(hour * 60 + minute) % _DAY_MINUTES})


def _atom(toks: Sequence[str], i: int, *, saved: bool = False) -> _Atom | None:
    """The time written at position `i`, or None. `saved`: in the business's saved hours a
    bare «11:00» (two-digit hour) is on the 24-hour clock, never also 11 p. m."""
    at = lambda k: toks[k] if 0 <= k < len(toks) else ""  # noqa: E731
    tok = toks[i]
    if tok in ("mediodia", "medianoche"):
        return _Atom(frozenset({720 if tok == "mediodia" else 0}), i + 1, number=False)
    if tok in ("medio", "media") and at(i + 1) == ("dia" if tok == "medio" else "noche"):
        return _Atom(frozenset({720 if tok == "medio" else 0}), i + 2, number=False)
    strong = False
    if len(tok) > 1 and ":" in tok:
        hour, minute = (int(part) for part in tok.split(":"))
        strong = True
    elif tok.isdigit() and len(tok) <= 2:
        hour, minute = int(tok), 0
    elif tok in _WRITTEN_HOURS:
        hour, minute = _WRITTEN_HOURS[tok], 0
    else:
        return None
    if hour > 24:
        return None
    end = i + 1
    period = ""
    if at(end) == "y" and at(end + 1) in ("media", "cuarto"):
        minute = 30 if at(end + 1) == "media" else 15
        end += 2
    if hour == 12 and at(end) == "m" and at(i - 1) in ("las", "a"):
        period, strong, end = "day", True, end + 1  # «12 m.»: noon
    elif at(end) == "del" and at(end + 1) == "mediodia":
        period, strong, end = "day", True, end + 2
    elif at(end) in ("am", "pm"):
        period, strong, end = at(end), True, end + 1
    elif at(end) == "horas":
        # «18 horas de humo» is a duration; «a las 17 horas», «17:00 horas» are not
        if ":" not in tok and at(i - 1) not in ("las", "la"):
            return None
        strong, end = True, end + 1
    elif at(end) in ("h", "hr", "hrs", "hs"):
        strong, end = hour >= 13 or ":" in tok, end + 1
    elif at(end) == "de" and at(end + 1) == "la":
        named = {"manana": "am", "tarde": "pm", "noche": "night", "madrugada": "am"}
        if at(end + 2) in named:
            period, strong, end = named[at(end + 2)], True, end + 3
    elif at(end) == "del" and at(end + 1) == "dia":
        period, strong, end = ("pm" if hour == 12 else "am"), True, end + 2
    if not strong and (at(end) in _COUNTED or (at(end) == "de" and at(end + 1) in _MONTHS)):
        return None
    if not strong and (at(i - 1) in _NUMBERING or at(i - 1) in ("del", "el")):
        return None
    two_digit = saved and ":" in tok and len(tok) == 5
    if not period and (hour == 0 or hour >= 13 or tok.startswith("0") or two_digit):
        period = "day"
    return _Atom(_minutes_of(hour, minute, period), end, strong)


def _marker(toks: Sequence[str], i: int, opening: bool, verbs: tuple[int, int]) -> str:
    """What the words before a time make of it: «start», «end», «at» or nothing."""
    j = i - 1
    article = j >= 0 and toks[j] in ("las", "la")
    if article:
        j -= 1
    word = toks[j] if j >= 0 else ""
    before = toks[j - 1] if j > 0 else ""
    if word == "hasta":
        return "end"
    if word == "desde" or (word == "de" and before == "partir"):
        return "start"
    if word == "a" and before == "partir":
        return "start"
    if (word == "a" and article) or (word in ("a", "al") and opening):
        opens, closes = verbs
        if opens < j:
            return "start"
        return "end" if closes < j else "at"
    return ""


def _counts_a_noun(toks: Sequence[str], i: int, days: frozenset[int]) -> bool:
    """«hasta las 3 salsas»: the number counts the plural after it."""
    nxt = toks[i] if i < len(toks) else ""
    return (
        nxt.isalpha()
        and nxt.endswith("s")
        and i not in days
        and nxt not in ("los", "las", "todos", "nos", "es")
    )


def _clock_facts(
    toks: Sequence[str], *, opening: bool, day_at: frozenset[int], saved: bool = False
) -> list[tuple[int, TimeFact]]:
    found: list[tuple[int, TimeFact]] = []
    # where the segment first says it opens, and that it closes
    opens = next((k for k, t in enumerate(toks) if t in _OPENS), len(toks))
    closes = next((k for k, t in enumerate(toks) if t in _CLOSES), len(toks))
    i = 0
    while i < len(toks):
        if (
            toks[i] == "24"
            and i + 1 < len(toks)
            and toks[i + 1] in ("h", "hr", "hrs", "hs", "horas", "/")
        ):
            i += 3 if toks[i + 1] == "/" else 2
            continue
        first = _atom(toks, i, saved=saved)
        if first is None:
            i += 1
            continue
        marker = _marker(toks, i, opening, (opens, closes))
        j = first.end
        connector = toks[j] if j < len(toks) else ""
        second = None
        if connector in ("a", "al", "-", "hasta") or (
            connector == "y" and i > 0 and "entre" in toks[max(0, i - 2) : i]
        ):
            j += 1
            while j < len(toks) and toks[j] in ("las", "la", "el"):
                j += 1
            second = _atom(toks, j, saved=saved) if j < len(toks) else None
        if second is not None:
            alone = i <= 1 and second.end == len(toks) and toks[:i] in ([], ["de"])
            led = marker == "start" or toks[max(0, i - 2) : i] == ["de", "las"]
            if first.strong or second.strong or opening or day_at or led or alone:
                words = " ".join(toks[i : second.end])
                found.append((i, TimeFact("range", words, first.minutes, second.minutes)))
            i = second.end
            continue
        # a bare number is a time after «las»/«la» or in words about being open («Desde 15»
        # alone reads as a price)
        article = i > 0 and toks[i - 1] in ("las", "la")
        weak_ok = bool(marker) and (opening or article or (not first.number and marker != "at"))
        if first.number and _counts_a_noun(toks, first.end, day_at):
            weak_ok = False
        if not first.number and opening and not marker:
            weak_ok = True
        if first.strong or weak_ok:
            kind = marker or "at"
            words = " ".join(toks[i : first.end])
            minutes = first.minutes
            found.append(
                (
                    i,
                    TimeFact(
                        kind,
                        words,
                        minutes if kind != "end" else frozenset(),
                        minutes if kind == "end" else frozenset(),
                    ),
                )
            )
        i = first.end
    return found


def _is_duration(toks: Sequence[str], start: int, end: int) -> bool:
    """«entrega en 24 horas», «24 horas de fermentación»."""
    j = start - 1
    while j >= 0 and toks[j] in ("las", "unas"):
        j -= 1
    if j >= 0 and toks[j] in ("en", "por", "con", "durante", "dentro", "antes", "despues", "cada"):
        return True
    if j > 0 and toks[j] == "de" and toks[j - 1] in ("menos", "mas", "antes", "despues"):
        return True
    after = toks[end] if end < len(toks) else ""
    following = toks[end + 1] if end + 1 < len(toks) else ""
    if after in ("antes", "despues"):
        return True
    return after == "de" and following not in ("lunes", "martes", "atencion", "servicio", "domingo")


def _about_opening(toks: Sequence[str], phrase: str, start: int, end: int) -> bool:
    """«Estamos hasta tarde» is about being open; «pedidos que alegran la noche entera» not.
    «Todo el día» also talks of a product, so it needs a word that only means open."""
    if _OPEN_PLAINLY & set(toks):
        return True
    if phrase.startswith("todo el"):
        return False
    return bool(_OPENING & {*toks[max(0, start - 2) : start], *toks[end : end + 2]})


def _vague_facts(toks: Sequence[str], *, claim: bool) -> list[tuple[int, TimeFact]]:
    """`claim`: not a source, so a promise must be about being open."""
    found: list[tuple[int, TimeFact]] = []
    for kind, phrases in _VAGUE.items():
        for phrase in phrases:
            target = phrase.split()
            n = len(target)
            for i in range(len(toks) - n + 1):
                if list(toks[i : i + n]) != target:
                    continue
                if phrase.startswith("24 h") and _is_duration(toks, i, i + n):
                    continue
                found.append((i, TimeFact(kind, phrase)))
    if claim and found and not _is_bare(toks, frozenset()):
        found = [
            (i, f) for i, f in found if _about_opening(toks, f.words, i, i + len(f.words.split()))
        ]
    return found


def _is_bare(toks: Sequence[str], day_at: frozenset[int]) -> bool:
    """A segment that says nothing but a time and its days («Sábados hasta las 6 p. m.»)."""
    return all(
        not t.isalpha() or t in _FILLER or t in _WRITTEN_HOURS or i in day_at or t == "al"
        for i, t in enumerate(toks)
    )


def _of_some_day(toks: Sequence[str]) -> bool:
    for i, t in enumerate(toks):
        if t in ("hoy", "ahora"):
            return True
        if t == "manana" and (i == 0 or toks[i - 1] not in ("la", "las")):
            return True
        if t in ("esta", "este") and i + 1 < len(toks):
            return True
    return False


def _excused(segments: Sequence[Sequence[str]]) -> list[frozenset[int]]:
    """For each segment, the positions whose times are an activity's. Read clause by clause
    (commas): a word that only means open checks its clause and those after it; an activity
    («taller», «entregas») excuses its own and those after it, until the other appears."""
    every = {t for toks in segments for t in toks}
    if not _ACTIVITIES & every:
        return [frozenset() for _ in segments]
    out: list[frozenset[int]] = []
    open_ = False
    for toks in segments:
        excused: set[int] = set()
        start = 0
        for end in (*(i for i, t in enumerate(toks) if t == ","), len(toks)):
            words = set(toks[start:end])
            if words & _OPEN_PLAINLY:
                open_ = True
            elif words & _ACTIVITIES:
                open_ = False
            if not open_:
                excused.update(range(start, end))
            start = end + 1
        out.append(frozenset(excused))
    return out


def time_facts(
    normalised: str,
    *,
    days_of: DayReader,
    negated: Callable[[Sequence[str], int], bool] | None = None,
    saved: bool = False,
) -> tuple[TimeFact, ...]:
    """The times `normalised` (the output of `text_rules.normalise`) states. `saved`: it is
    the business's saved hours, where every number is one. `negated`: a context's view."""
    text = _MERIDIEM.sub(lambda m: f" {m[1] or m[2]}m ", _DOTTED_TIME.sub(r"\1:\2", normalised))
    text = _GLUED_MINUTES.sub(":", _DAY_DOT.sub(r"\1 ", text.replace("–", "-").replace("—", "-")))
    out: list[TimeFact] = []
    claim = not saved and negated is None
    segments = [_TOKEN.findall(segment) for segment in _SEGMENT.split(text)]
    excused = _excused(segments) if claim else [frozenset()] * len(segments)
    for toks, excluded in zip(segments, excused, strict=True):
        if not toks:
            continue
        opening = saved or bool(_OPENING & set(toks))
        mentions = list(days_of(toks))
        mentions += [
            (i, _WEEKDAYS, "entre semana")
            for i in range(len(toks) - 1)
            if toks[i] == "entre" and toks[i + 1] == "semana"
        ]
        #: every position a day mention covers («lunes a viernes»: three)
        day_at = frozenset(i + k for i, _, said in mentions for k in range(len(said.split())))
        # a claim must be about being open; days alone allow only a range
        only_ranges = claim and not opening and not _is_bare(toks, day_at)
        if only_ranges and not mentions:
            continue
        facts = _clock_facts(toks, opening=opening, day_at=day_at, saved=saved)
        if only_ranges:
            facts = [(i, f) for i, f in facts if f.kind == "range"]
        else:
            facts += _vague_facts(toks, claim=claim)
        facts = [(i, f) for i, f in facts if i not in excluded]
        some_day = _of_some_day(toks)
        items: list[tuple[int, list[str] | TimeFact]] = [(i, d) for i, d, _ in mentions]
        items += facts
        items.sort(key=lambda item: item[0])
        # «9 a 6 de lunes a viernes, sábados 9 a 12»: with the times first, a comma after the
        # days starts the next group
        trailing = bool(facts) and all(min(i for i, _ in facts) < i for i, _, _ in mentions)
        commas = [i for i, t in enumerate(toks) if t == ","] if trailing else []
        runs: list[set[str]] = []
        placed: list[tuple[int, TimeFact, int]] = []
        previous_was_day, last = False, 0
        for position, item in items:
            if isinstance(item, TimeFact):
                placed.append((position, item, len(runs) - 1))
                previous_was_day = False
                continue
            if previous_was_day and any(last < c < position for c in commas):
                previous_was_day = False
            last = position
            if not previous_was_day:
                runs.append(set())
            runs[-1].update(item)
            previous_was_day = True
        for position, fact, run in placed:
            if negated and negated(toks, position):
                continue
            days = runs[max(run, 0)] if runs else set()
            out.append(replace(fact, days=frozenset(days), some_day=some_day and not days))
    return tuple(out)


def _crosses_midnight(entry: TimeFact) -> bool:
    return entry.kind == "range" and 0 not in entry.last and max(entry.last) < min(entry.first)


def _within(minute: int, entry: TimeFact) -> bool:
    for start in entry.first:
        for end in entry.last:
            close = end if end > start else end + _DAY_MINUTES
            if start <= minute <= close or start <= minute + _DAY_MINUTES <= close:
                return True
    return False


def _proves(entry: TimeFact, fact: TimeFact) -> bool:
    """Whether what `entry` states makes `fact` true."""
    if fact.kind == "range":
        return entry.kind == "range" and bool(fact.first & entry.first and fact.last & entry.last)
    if fact.kind == "start":
        return entry.kind in ("range", "start") and bool(fact.first & entry.first)
    if fact.kind == "end":
        return entry.kind in ("range", "end") and bool(fact.last & entry.last)
    if fact.kind == "at":
        if entry.kind == "range":
            return any(_within(m, entry) for m in fact.first)
        return entry.kind == "all_day" or bool(fact.first & (entry.first | entry.last))
    proofs = {
        "all_day": ("all_day",),
        "all_night": ("all_day", "all_night"),
        "dawn": ("all_day", "all_night", "dawn"),
        "late": ("all_day", "all_night", "dawn", "late"),
    }[fact.kind]
    if entry.kind in proofs:
        return True
    if fact.kind == "late" and entry.kind in ("range", "end"):
        if entry.last and all(end >= LATE_CLOSING or end == 0 for end in entry.last):
            return True
    return fact.kind in ("dawn", "late") and _crosses_midnight(entry)


def supported(fact: TimeFact, saved: Sequence[TimeFact], brief: Sequence[TimeFact]) -> bool:
    """`fact` is true on every day it speaks of (its own, else every open day) by the saved
    hours, or the brief states it for its days."""
    if saved:
        everyday = frozenset().union(*(e.days for e in saved))
        targets = fact.days or everyday
        if fact.some_day or not targets:
            if any(_proves(e, fact) for e in saved):
                return True
        elif all(
            any(_proves(e, fact) for e in saved if not e.days or d in e.days) for d in targets
        ):
            return True
    stating = [e for e in brief if _proves(e, fact)]
    if not stating:
        return False
    if not fact.days or any(not e.days for e in stating):
        return True
    return fact.days <= frozenset().union(*(e.days for e in stating))


__all__ = ["TimeFact", "supported", "time_facts"]
