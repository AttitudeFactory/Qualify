"""A day that an image says without the hour or the last day that its owner put to it
(m-25397970): of «Atendemos de martes a viernes. Los sábados hasta las 2 p. m.», the image that
says «Atendemos de martes a viernes y los sábados» sends somebody to a closed door.

`text_rules` checks that what is written is in what the owner said; this one, that a day is not
written without what limits it. The unit is the owner's sentence, or its line: a limit is of every
day named with it, and one that starts a line («hasta las 2 p. m.») is of the line before.

Only a limit whose absence makes somebody believe something false counts:

- the hours of the business, in words about being open («atendemos los sábados de 9 a 2», «cerramos
  el lunes a las 6») or in a timetable with nothing else in it («Lunes a viernes de 9 a 6»);
- where something ends, in any sentence: «hasta» with an hour or a last day («2x1 los martes hasta
  el 30 de junio»).

When an event, a class or a show starts is not one («Domingo de tango desde las 8 p. m.»): without
its hour the image says less, and nothing false. Nor are «24 horas», «hasta tarde» and the time that
things take («en 24 horas»).
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Iterator, Sequence
from dataclasses import dataclass, replace

from qualify_creative.layer_spec import hours_claims as hours
from qualify_creative.layer_spec.hours_claims import TimeFact, supported, time_facts
from qualify_creative.layer_spec.text_rules import (
    DAYS,
    NEGATIONS,
    _claim_days,
    _mask,
    _negated,
    claims_in,
    normalise,
)

_Mention = tuple[int, list[str], str]

_BREAK = re.compile(r"[·;!?¡¿|•]|\.(?=\s|$)")
#: «hasta el mediodía» is «hasta mediodía»
_NOON = re.compile(r"\b(hasta|desde) el (?=medio ?dia\b)")
_WEEKDAYS = list(DAYS[:5])
_EVERY_DAY = (
    "todos los dias",
    "cada dia",
    "toda la semana",
    "los 7 dias",
    "los siete dias",
    "a diario",
    "diariamente",
    "cada noche",
    "todas las noches",
)
#: before «mañana», it is a part of the day
_THE_MORNING = frozenset("la las esta cada tu una buena de".split())
#: between «hasta» and the day
_ARTICLES = frozenset("el la los las este esta proximo del de dia mismo".split())
#: what an image may say for «hasta el viernes»
_BEFORE = frozenset({"hasta", "antes"})
_IT_ENDS = frozenset(
    "termina terminan acaba acaban vence vencen finaliza finalizan ultimo ultimos".split()
)
_CLOSED = frozenset("cerrado cerrada cerrados cerradas cerramos".split())
#: a last day that is not one of the week
_LAST = frozenset({"fin", "final", "fines", "finales", "navidad", "ano", *hours._MONTHS})
#: words about the hours of the business
_ATTENDS = hours._OPEN_PLAINLY | frozenset("abriremos atenderemos cerraremos".split())
#: beside those, an event has its own time; what is handed over has the business's
_EVENTS = (hours._ACTIVITIES - {"entrega", "entregas"}) | frozenset(
    "musica tango funcion funciones fiesta fiestas presentacion estreno torneo orquesta".split()
)
#: what takes a day out of the hours, and says no other thing
_BUT = frozenset("excepto salvo menos incluso incluidos incluidas".split())
_KEPT = 4  # letters of a word that says something


@dataclass(frozen=True)
class DayLimit:
    """What the owner put to some days: an hour (`time`) or a last day (`until`)."""

    days: frozenset[str]
    sentence: str
    words: frozenset[str]
    time: TimeFact | None = None
    until: str = ""
    #: it is in words about the hours of the business
    attends: bool = False


@dataclass(frozen=True)
class LostLimit:
    """A day of a text (`said`) and the owner's sentence with the limit that the image leaves
    out. `dated`: the limit is a last day, which a free text may say; an hour never."""

    said: str
    sentence: str
    dated: bool


def _clauses(text: str) -> list[list[str]]:
    """The words of each part of a text, with its hours as `hours_claims` reads them: the dots of
    «2 p. m.» end nothing."""
    plain = hours._MERIDIEM.sub(
        lambda m: f" {m[1] or m[2]}m ", hours._DOTTED_TIME.sub(r"\1:\2", text)
    )
    plain = _NOON.sub(r"\1 ", plain)
    return [toks for part in _BREAK.split(plain) if (toks := hours._TOKEN.findall(part))]


def _dates(toks: Sequence[str]) -> Iterator[_Mention]:
    """«el 24 de diciembre», «24 y 31 de diciembre»."""
    for i, word in enumerate(toks):
        if word not in hours._MONTHS or i < 2 or toks[i - 1] != "de":
            continue
        j = i - 2
        while j >= 0 and toks[j].isdigit() and len(toks[j]) <= 2:
            yield j, [f"{int(toks[j])} {word}"], f"{toks[j]} de {word}"
            j -= 2 if j > 0 and toks[j - 1] in ("y", ",") else j + 1


def _days_in(toks: Sequence[str]) -> list[_Mention]:
    """The days that `text_rules` reads, and also today, tomorrow, every day and the dates."""
    found = list(_claim_days(toks))
    for phrase in _EVERY_DAY:
        words = phrase.split()
        for i in range(len(toks) - len(words) + 1):
            if list(toks[i : i + len(words)]) == words:
                found.append((i, list(DAYS), phrase))
    for i, word in enumerate(toks):
        if word == "hoy" or (word == "manana" and (i == 0 or toks[i - 1] not in _THE_MORNING)):
            found.append((i, [word], word))
        if word == "semana" and i and toks[i - 1] == "entre":
            found.append((i - 1, _WEEKDAYS, "entre semana"))
    return sorted([*found, *_dates(toks)], key=lambda mention: mention[0])


def _times(
    toks: Sequence[str], left_out: Callable[[Sequence[str], int], bool] = lambda *_: False
) -> tuple[TimeFact, ...]:
    """Every time of a part, as those of the owner's are read, with its days."""
    return time_facts(" ".join(toks), days_of=_days_in, negated=left_out)


def gives_an_hour(text: str) -> bool:
    """Whether a text says a time of the day («los sábados hasta las 2», «a las 5 p. m.»)."""
    clock = ("range", "start", "end", "at")
    facts = (fact for toks in _clauses(normalise(text)) for fact in _times(toks))
    return any(fact.kind in clock for fact in facts)


def _about_hours(toks: Sequence[str], before: bool) -> tuple[list[bool], bool]:
    """Which words of a part are about the hours of the business, clause by clause (commas), and
    whether what goes after it still is. `before`: whether what goes before it is. Those words open
    it; a clause with only days and times goes on with it, and one about anything else ends it."""
    out: list[bool] = []
    start = 0
    for end in (*(i for i, word in enumerate(toks) if word == ","), len(toks)):
        words = set(toks[start:end])
        if words & _EVENTS:
            before = False
        elif words & _ATTENDS:
            before = True
        elif not words & _BUT:
            before = before and _is_bare(toks[start:end])
        out += [before] * (end - start + 1)
        start = end + 1
    return out, before


def _ends_at(toks: Sequence[str], i: int) -> bool:
    """Whether the time at `i` is after «hasta»."""
    return "hasta" in [word for word in toks[max(0, i - 3) : i] if word not in ("a", "de")][-2:]


def _hours_in(toks: Sequence[str], about: Sequence[bool]) -> dict[TimeFact, bool]:
    """The times of a part that limit its days, and whether they are the business's hours."""
    ours = {fact: True for fact in _times(toks, lambda _, i: not about[i])}
    ends = {fact: False for fact in _times(toks, lambda some, i: not _ends_at(some, i))}
    ends |= {f: False for f in _times(toks) if f.kind == "range" and "hasta" in f.words.split()}
    clock = ("range", "start", "end", "at")
    return {fact: is_ours for fact, is_ours in (ends | ours).items() if fact.kind in clock}


def _last_days(
    toks: Sequence[str], days: Sequence[_Mention], *, shown: bool = False
) -> list[tuple[int, str]]:
    """Each last day that a part gives, and where: «hasta el viernes». `shown`: also in the other
    words that a customer reads it in («vence el viernes», «antes del viernes»)."""
    if shown and _IT_ENDS & set(toks):
        return [(mention[0], _end(mention)) for mention in days]
    at = {mention[0]: mention for mention in days}
    found: list[tuple[int, str]] = []
    for i, word in enumerate(toks):
        # «cerrado hasta el lunes»: from then on it is open
        if word not in (_BEFORE if shown else ("hasta",)) or (_CLOSED | NEGATIONS) & set(toks[:i]):
            continue
        j = i + 1
        while j < len(toks) and toks[j] in _ARTICLES and j not in at:
            j += 1
        if j in at:
            found.append((j, _end(at[j])))
        elif j < len(toks) and (
            toks[j] in _LAST or (toks[j].isdigit() and toks[j - 1] in ("el", "dia"))
        ):
            if not any(abs(j - k) <= 1 for k, _ in found) and toks[j + 1 : j + 2] != ["%"]:
                found.append((j, " ".join(w for w in toks[j:] if w not in _ARTICLES)[:20]))
    return found


def _end(mention: _Mention) -> str:
    """The last day of a mention: «martes a viernes» ends on Friday."""
    return mention[1][-1]


def _says(toks: Sequence[str]) -> frozenset[str]:
    """The words of a part that tell it from another: not its days, its hours nor «abrimos»."""
    dull = hours._FILLER | hours._OPENING | hours._WRITTEN_HOURS.keys() | set(DAYS)
    named = {w for _, _, said in _days_in(toks) for w in said.split()}
    return frozenset(
        w.removesuffix("s")[:6]
        for w in toks
        if w.isalpha() and len(w) >= _KEPT and w not in dull and w not in named
    )


def _is_bare(toks: Sequence[str]) -> bool:
    """Whether some words say only days and times («los sábados de 8 a. m. a 12 m.»)."""
    words = [w for i, w in enumerate(toks) if w != "m" or not i or not toks[i - 1][0].isdigit()]
    at = frozenset(i + k for i, _, said in _days_in(words) for k in range(len(said.split())))
    return hours._is_bare(words, at)


def _goes_on(toks: Sequence[str]) -> bool:
    """«hasta las 2 p. m.», «de 9 a 2», «9 a 2», on its own line or after a full stop."""
    return _is_bare(toks) and not _days_in(toks)


def _parts(sentences: Iterable[str]) -> list[tuple[str, list[str]]]:
    """The parts of some sentences, each with the sentence, and a bare time with what it limits."""
    parts: list[tuple[str, list[str]]] = []
    for sentence in sentences:
        for toks in _clauses(normalise(sentence)):
            if parts and _goes_on(toks) and _days_in(parts[-1][1]):
                before, words = parts[-1]
                whole = before if before == sentence else f"{before} {sentence}"
                parts[-1] = whole, [*words, *toks]
            else:
                parts.append((sentence, toks))
    return parts


def _read(
    sentences: Iterable[str],
) -> tuple[list[DayLimit], list[tuple[frozenset[str], frozenset[str]]]]:
    """The limits of what the owner wrote, and the days that they gave with none, each with the
    words of its part."""
    parts = _parts(sentences)
    limits: list[DayLimit] = []
    free: list[tuple[frozenset[str], frozenset[str]]] = []
    # with nothing but days and times («Te esperamos» says nothing else) it is a timetable
    ours = all(
        all(_about_hours(toks, True)[0]) or not (_says(toks) or _days_in(toks)) for _, toks in parts
    )
    for sentence, toks in parts:
        days, words = _days_in(toks), _says(toks)
        about, ours = _about_hours(toks, ours)
        mine = [
            DayLimit(fact.days, sentence, words, time=fact, attends=is_ours)
            for fact, is_ours in _hours_in(toks, about).items()
            if fact.days
        ]
        for at, until in _last_days(toks, days):
            # «el domingo es su día, pide hasta el viernes»: Friday is not the end of Sunday
            own = until in DAYS
            named = {
                day
                for i, some, _ in days
                if i <= at and not (own and "," in toks[i:at])
                for day in some
            }
            if named:
                mine.append(DayLimit(frozenset(named), sentence, words, until=until))
        limits += mine
        every = frozenset(day for _, some, _ in days for day in some)
        if rest := every - frozenset().union(*(limit.days for limit in mine)):
            free.append((rest, words))
    return limits, free


def _until_in(toks: Sequence[str]) -> set[str]:
    """The last days that a customer reads in a part: «de lunes a viernes» ends on Friday."""
    days = _days_in(toks)
    ranges = {_end(mention) for mention in days if " " in mention[2] and len(mention[1]) > 1}
    return ranges | {day for _, day in _last_days(toks, days, shown=True)}


def lost_limits(
    text: str,
    sentences: Iterable[str],
    *,
    beside: Iterable[str] = (),
    hours_shown: str = "",
    product_names: Iterable[str] = (),
) -> list[LostLimit]:
    """The days of `text` that the owner's `sentences` limit and the image does not. `beside`: the
    image's other texts; `hours_shown`: the saved hours, when the image prints them. A day that the
    owner also gave with no limit is of the sentence that shares more words with the text."""
    names = list(product_names)
    mentions = [
        (days, said, _says(toks))
        for toks in _clauses(_mask(normalise(text), names))
        for _, days, said in _days_in(toks)
    ]
    if not mentions:
        return []
    limits, free = _read(sentences)
    if not limits:
        return []
    shown = [toks for one in (text, *beside) for toks in _clauses(_mask(normalise(one), names))]
    times = [fact for toks in shown for fact in _times(toks)]
    until = {day for toks in shown for day in _until_in(toks)}
    saved = claims_in(hours_shown, abbreviations=True).times if hours_shown else ()

    def is_said(limit: DayLimit, day: str) -> bool:
        if limit.time is None:
            return limit.until in until
        return supported(replace(limit.time, days=frozenset({day})), saved, times)

    out: dict[tuple[str, str], LostLimit] = {}
    for days, said, words in mentions:
        for day in days:
            lost = [one for one in limits if day in one.days and not is_said(one, day)]
            if not lost:
                continue
            closest = max(lost, key=lambda one: len(words & one.words))
            other = max((len(words & its) for some, its in free if day in some), default=-1)
            if other > len(words & closest.words):
                continue
            found = LostLimit(said, closest.sentence, closest.time is None)
            out.setdefault((said, closest.sentence), found)
    return list(out.values())


def limits_are_told(sentence: str, texts: Iterable[str], hours_shown: Iterable[str] = ()) -> bool:
    """Whether a customer reads elsewhere in the publication (`texts`, by sentence, and the saved
    hours of its images) every limit that the owner put to the days of a `sentence`, in any words.
    An end of anything but the business's hours is told beside a word of that same thing."""
    limits, _free = _read([sentence])
    parts = [(toks, _says(toks)) for _, toks in _parts(texts)]
    saved = [claims_in(one, abbreviations=True).times for one in hours_shown if one]

    def is_told(limit: DayLimit) -> bool:
        if limit.attends and limit.time and any(supported(limit.time, one, ()) for one in saved):
            return True
        there = [t for t, said in parts if limit.attends or not limit.words or limit.words & said]
        if limit.time is None:
            return any(limit.until in _until_in(toks) for toks in there)
        return supported(limit.time, (), [f for toks in there for f in _times(toks, _negated)])

    return bool(limits) and all(map(is_told, limits))


__all__ = ["LostLimit", "gives_an_hour", "limits_are_told", "lost_limits"]
