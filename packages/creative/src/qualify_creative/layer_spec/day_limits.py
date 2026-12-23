"""A day that an image says without the hour or the last day that its owner put to it
(m-25397970): of «Atendemos de martes a viernes. Los sábados hasta las 2 p. m.», the image that
says «Atendemos de martes a viernes y los sábados» sends somebody to a closed door.

`text_rules` checks that what is written is in what the owner said; this one, that a day is not
written without what limits it. The unit is the owner's sentence, or its line: a limit is of every
day named with it, and one that starts a line («hasta las 2 p. m.») is of the line before.

What limits a day: until when, from when or between which hours («hasta las 2», «de 9 a 2»), an
hour of opening or closing, and a last day («hasta el viernes», «vence el 30 de junio»). What does
not, for nobody finds a closed door: «24 horas», «hasta tarde», a time that things take («en 24
horas») and when an event starts («el taller es el sábado a las 10»).
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass, replace

from qualify_creative.layer_spec import hours_claims as hours
from qualify_creative.layer_spec.hours_claims import TimeFact, supported, time_facts
from qualify_creative.layer_spec.text_rules import (
    DAYS,
    NEGATIONS,
    _claim_days,
    _mask,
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
_UNTIL = frozenset({"hasta", "antes"})
_IT_ENDS = frozenset(
    "termina terminan acaba acaban vence vencen finaliza finalizan ultimo ultimos".split()
)
_CLOSED = frozenset("cerrado cerrada cerrados cerradas cerramos".split())
#: a last day that is not one of the week
_LAST = frozenset({"fin", "final", "fines", "finales", "navidad", "ano", *hours._MONTHS})
#: an event has its own time; what is handed over has the business's
_EVENTS = hours._ACTIVITIES - {"entrega", "entregas"}
_KEPT = 4  # letters of a word that says something


@dataclass(frozen=True)
class DayLimit:
    """What the owner put to some days: an hour (`time`) or a last day (`until`)."""

    days: frozenset[str]
    sentence: str
    words: frozenset[str]
    time: TimeFact | None = None
    until: str = ""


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


def _times(toks: Sequence[str]) -> tuple[TimeFact, ...]:
    """Every time of a part, as those of the owner's are read, with its days."""
    return time_facts(" ".join(toks), days_of=_days_in, negated=lambda *_: False)


def _limits_a_day(fact: TimeFact, toks: Sequence[str], days: Sequence[_Mention]) -> bool:
    words = set(toks)
    opening = bool(words & hours._OPEN_PLAINLY)
    if fact.kind == "end":
        return True
    if fact.kind in ("range", "start"):
        return opening or not words & _EVENTS
    if fact.kind == "at":  # «el sábado a las 10»: when it starts, unless it is about being open
        at = frozenset(i + k for i, _, said in days for k in range(len(said.split())))
        return opening or bool(words & {"antes", "despues"}) or hours._is_bare(toks, at)
    return False


def _last_days(toks: Sequence[str], days: Sequence[_Mention]) -> list[tuple[int, str]]:
    """Each last day that a part gives, and where: «hasta el viernes», «vence el viernes»."""
    if _IT_ENDS & set(toks):
        return [(i, _end(mention)) for mention in days for i in [mention[0]]]
    at = {mention[0]: mention for mention in days}
    found: list[tuple[int, str]] = []
    for i, word in enumerate(toks):
        # «cerrado hasta el lunes»: from then on it is open
        if word not in _UNTIL or (_CLOSED | NEGATIONS) & set(toks[:i]):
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


def _goes_on(toks: Sequence[str]) -> bool:
    """«hasta las 2 p. m.», «de 9 a 2», «9 a 2», on its own line or after a full stop."""
    return hours._is_bare(toks, frozenset()) and not _days_in(toks)


def _read(
    sentences: Iterable[str],
) -> tuple[list[DayLimit], list[tuple[frozenset[str], frozenset[str]]]]:
    """The limits of what the owner wrote, and the days that they gave with none, each with the
    words of its part."""
    parts: list[tuple[str, list[str]]] = []
    for sentence in sentences:
        for toks in _clauses(normalise(sentence)):
            if parts and _goes_on(toks) and _days_in(parts[-1][1]):
                before, words = parts[-1]
                whole = before if before == sentence else f"{before} {sentence}"
                parts[-1] = whole, [*words, *toks]
            else:
                parts.append((sentence, toks))
    limits: list[DayLimit] = []
    free: list[tuple[frozenset[str], frozenset[str]]] = []
    for sentence, toks in parts:
        days, words = _days_in(toks), _says(toks)
        mine = [
            DayLimit(fact.days, sentence, words, time=fact)
            for fact in _times(toks)
            if fact.days and _limits_a_day(fact, toks, days)
        ]
        for at, until in _last_days(toks, days):
            # «el domingo es su día, pide antes del viernes»: Friday is not the end of Sunday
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
    until = {day for toks in shown for _, day in _last_days(toks, _days_in(toks))}
    until |= {_end(m) for toks in shown for m in _days_in(toks) if " " in m[2] and len(m[1]) > 1}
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


__all__ = ["LostLimit", "lost_limits"]
