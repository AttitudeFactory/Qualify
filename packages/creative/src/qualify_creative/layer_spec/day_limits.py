"""A day that an image says without the hour or the last day that its owner put to it
(m-25397970): of «Atendemos de martes a viernes. Los sábados hasta las 2 p. m.», the image that
says «Atendemos de martes a viernes y los sábados» sends somebody to a closed door.

`text_rules` checks that what is written is in what the owner said; this one, that a day is not
written without what limits it. A limit is only of its own day, the one that it is joined to.

Only a limit whose absence makes somebody believe something false counts:

- the hours of the business, in a closed form: «atendemos», «abrimos», «abierto», «horario» or
  «cerramos» joined to the day and its hour by nothing but small words («atendemos los sábados de 9
  a 2», «hoy abrimos a las 10»). With anything else between them («abrimos nuestra nueva sede el
  sábado a las 10») it is not one: a case that is missed is what the image said before, and a wrong
  one spoils a good image;
- where something ends, whatever it is: «hasta» with a last day, which is of that day alone («20 %
  menos hasta el viernes»), or with an hour, which is of the day joined to it by small words («los
  sábados hasta las 2 p. m.»). Any other day of the sentence stays: «Hallacas para el 24 de
  diciembre, encargos hasta el 20 de diciembre».

A day that the same sentence also gives with no limit is not limited.

When an event, a class or a show starts is not one («Domingo de tango desde las 8 p. m.»): without
its hour the image says less, and nothing false. Nor are «24 horas», «hasta tarde» and the time that
things take («en 24 horas»). A day inside a name is no day («Café Domingo», «Santo Domingo»).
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
#: the words that open the closed form of the business's hours
_ATTENDS = frozenset(
    "atendemos abrimos abierto abierta abiertos abiertas horario horarios cerramos".split()
)
_OPEN = frozenset("abierto abierta abiertos abiertas".split())
#: what may be between one of them and the day, with the days, the times and the punctuation
_SMALL = (
    hours._FILLER - frozenset("ven pasa entrada entera santa santo muy altas cualquier".split())
    | hours._WRITTEN_HOURS.keys()
    | hours._MONTHS
    | frozenset(
        "m partir proximo proximos excepto salvo menos incluso incluidos solamente "
        "unicamente tambien siempre estamos".split()
    )
)
_DETERMINERS = frozenset("el la los las un una unos unas su sus tu tus".split())
#: after the hours, what goes on about them; any other word may be what opens («abrimos el sábado a
#: las 10 nuestra nueva sede»)
_LINKS = frozenset("en por con para sin y e o pero previa segun cerrado cerrados".split())
#: what may be between a day and its «hasta», and between two days that share it
_TO_ITS_END = _SMALL - frozenset(
    "estamos que y e excepto salvo menos incluso incluidos entre".split()
)
_AND = frozenset("y e a al de los las el la".split())
#: before a day, a word that makes a name of it, however it is written
_NAMING = frozenset(
    "cafe santo santa san don dona calle avenida av carrera plaza plazoleta parque barrio sector "
    "edificio villa restaurante bar hotel tienda panaderia pizzeria combo menu club".split()
)
_DAY_WORD = r"(?:lunes|martes|mi[eé]rcoles|jueves|viernes|s[aá]bados?|domingos?)"
_NAMED_DAY = re.compile(rf"\b({'|'.join(sorted(_NAMING))}) {_DAY_WORD}\b")
#: «Rincón Domingo»: both with a capital, and not all in capitals
_CAPITAL_DAY = re.compile(
    r"\b([A-ZÁÉÍÓÚÑ]\w*)(\s+)(?:Lunes|Martes|Mi[eé]rcoles|Jueves|Viernes|S[aá]bados?|Domingos?)\b"
)
_A_DAY = re.compile(_DAY_WORD)
#: in the place of a name: a word that is not small and that `_says` does not count
_NAME = "nom"
#: beside those, an event has its own time; what is handed over has the business's
_EVENTS = (hours._ACTIVITIES - {"entrega", "entregas"}) | frozenset(
    "musica tango funcion funciones fiesta fiestas presentacion estreno torneo orquesta".split()
)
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


def _names_in(names: Iterable[str]) -> list[str]:
    """Some names as they may be written: whole, and a day in them with the word beside it («Santo
    Domingo» of «Calle 5, Santo Domingo Norte»)."""
    out: list[str] = []
    for name in names:
        words = hours._TOKEN.findall(plain := normalise(name))
        out += [plain] if words else []
        for i, word in enumerate(words):
            if _A_DAY.fullmatch(word):
                pairs = (words[max(0, i - 1) : i + 1], words[i : i + 2])
                out += [" ".join(p) for p in pairs if len(p) == 2 and not _SMALL & set(p) - {word}]
    return sorted((name for name in out if name[:1].isalnum()), key=len, reverse=True)


def _plain(text: str, names: Sequence[str]) -> str:
    """A text normalised, with a word of no meaning in the place of the names (`_names_in`) and of
    each day that is part of one."""

    def unnamed(found: re.Match[str]) -> str:
        word = normalise(found[1])
        kept = word in _SMALL | _ATTENDS or _A_DAY.fullmatch(word)
        return found[0] if kept else f"{found[1]}{found[2]}{_NAME}"

    plain = _NAMED_DAY.sub(rf"\1 {_NAME}", normalise(_CAPITAL_DAY.sub(unnamed, text)))
    for name in names:
        plain = re.sub(rf"(?<!\w){re.escape(name)}(?!\w)", _NAME, plain)
    return plain


def _times(
    toks: Sequence[str],
    left_out: Callable[[Sequence[str], int], bool] = lambda *_: False,
    days_of: Callable[[Sequence[str]], list[_Mention]] = _days_in,
) -> tuple[TimeFact, ...]:
    """Every time of a part, as those of the owner's are read, with its days."""
    return time_facts(" ".join(toks), days_of=days_of, negated=left_out)


def gives_an_hour(text: str) -> bool:
    """Whether a text says a time of the day («los sábados hasta las 2», «a las 5 p. m.»)."""
    clock = ("range", "start", "end", "at")
    facts = (fact for toks in _clauses(normalise(text)) for fact in _times(toks))
    return any(fact.kind in clock for fact in facts)


def _about_hours(toks: Sequence[str], before: bool) -> tuple[list[bool], bool]:
    """Which words of a part are the business's hours: those joined by nothing but small words to
    one that opens them (`_ATTENDS`), before it only in its clause. And whether what goes after the
    part still is, as `before` says of it."""
    n = len(toks)
    out = [False] * n
    clause_of = [sum(word == "," for word in toks[:i]) for i in range(n)]
    eventful = {clause_of[i] for i, word in enumerate(toks) if word in _EVENTS}

    def small(i: int) -> bool:
        named = toks[i] == "atencion" and list(toks[max(0, i - 2) : i]) == ["horario", "de"]
        return named or not toks[i].isalpha() or toks[i] in _SMALL or bool(_A_DAY.match(toks[i]))

    def opens(i: int) -> bool:
        noun = toks[i] in _OPEN and i and not small(i - 1)  # «concurso abierto»
        return toks[i] in _ATTENDS and clause_of[i] not in eventful and not noun

    def starts(i: int) -> int:
        """Where the words before the one at `i` start, when they are all small in the clause."""
        j = i
        while j and small(j - 1) and toks[j - 1] not in (",", "que"):
            j -= 1
        return j if not j or toks[j - 1] in (",", "que") else i

    start = 0 if before else None
    for i in range(n):
        if opens(i):
            start = starts(i) if start is None else start
        elif start is not None and not small(i):
            if not _opens_it(toks, i):
                out[start:i] = [True] * (i - start)
            start = None
    if start is not None:
        out[start:] = [True] * (n - start)
    return out, start is not None


def _opens_it(toks: Sequence[str], i: int) -> bool:
    """Whether the word at `i`, after some hours, may be what opens and not more about them."""
    j = i
    while j and toks[j - 1] in _DETERMINERS:
        j -= 1
    return toks[i] not in _LINKS and j > 0 and toks[j - 1] not in _LINKS | {",", ":", "(", "-"}


def _joined_to(toks: Sequence[str], end: int) -> list[_Mention]:
    """The days before the «hasta» at `end`, joined to it by nothing but small words."""
    days = {}
    for mention in _days_in(toks[:end]):
        days |= dict.fromkeys(range(mention[0], mention[0] + len(mention[2].split())), mention)
    found: list[_Mention] = []
    i = end - 1
    while i >= 0:
        if i in days:
            found.append(days[i])
            i = days[i][0]
        elif not (toks[i] in _AND if found else toks[i] in _TO_ITS_END or toks[i][0].isdigit()):
            break
        i -= 1
    return found


def _hours_in(
    toks: Sequence[str], about: Sequence[bool]
) -> Iterator[tuple[TimeFact, list[_Mention], bool]]:
    """The times of a part that limit its days, those days, and whether they are the business's
    hours."""
    theirs = [mention for mention in _days_in(toks) if about[mention[0]]]
    clock = {"range", "end"}
    if _ATTENDS & set(toks):  # without it, the line goes on with the one before
        clock |= {"start", "at"}
    ours: set[str] = set()
    for fact in _times(toks, lambda _, i: not about[i], lambda _: theirs):
        if fact.kind in clock and fact.days:
            ours.add(fact.words)
            yield fact, [mention for mention in theirs if fact.days >= set(mention[1])], True
    for end in (i for i, word in enumerate(toks) if word == "hasta"):
        if not (days := _joined_to(toks, end)):
            continue
        after = _times(toks, lambda _, i, end=end: not end < i <= end + 3, lambda _, d=days: d)
        before = _times(toks, lambda _, i, end=end: not end - 4 <= i < end, lambda _, d=days: d)
        ends = [fact for fact in after if fact.kind == "end"]
        ends += [fact for fact in before if "hasta" in fact.words.split()]
        yield from ((fact, days, False) for fact in ends if fact.words not in ours)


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


def _parts(sentences: Iterable[str], names: Sequence[str] = ()) -> list[tuple[str, list[str]]]:
    """The parts of some sentences, each with the sentence, and a bare time with what it limits."""
    parts: list[tuple[str, list[str]]] = []
    for sentence in sentences:
        for toks in _clauses(_plain(sentence, names)):
            if parts and _goes_on(toks) and _days_in(parts[-1][1]):
                before, words = parts[-1]
                whole = before if before == sentence else f"{before} {sentence}"
                parts[-1] = whole, [*words, ",", *toks]
            else:
                parts.append((sentence, toks))
    return parts


def _read(
    sentences: Iterable[str], names: Sequence[str] = ()
) -> tuple[list[DayLimit], list[tuple[frozenset[str], frozenset[str]]]]:
    """The limits of what the owner wrote, and the days that they gave with none, each with the
    words of its part."""
    limits: list[DayLimit] = []
    free: list[tuple[frozenset[str], frozenset[str]]] = []
    free_in: dict[str, set[str]] = {}
    ours = False
    for sentence, toks in _parts(sentences, names):
        days, words = _days_in(toks), _says(toks)
        about, ours = _about_hours(toks, ours)
        is_open = bool(set(toks) & (hours._OPEN_PLAINLY - {"atencion"}))
        limited: set[int] = set()
        for fact, mentions, is_ours in _hours_in(toks, about):
            if own := frozenset(day for _, some, _ in mentions for day in some):
                time = replace(fact, days=own)
                limits.append(DayLimit(own, sentence, words, time, attends=is_ours or is_open))
                limited |= {mention[0] for mention in mentions}
        for at, until in _last_days(toks, days):
            if last := [frozenset(some) for i, some, _ in days if i == at]:
                limits.append(DayLimit(last[0], sentence, words, until=until))
                limited.add(at)
        if rest := frozenset(day for i, some, _ in days if i not in limited for day in some):
            free.append((rest, words))
            free_in.setdefault(sentence, set()).update(rest)
    # a day that the same sentence also gives alone may be that one
    kept = (replace(one, days=one.days - free_in.get(one.sentence, set())) for one in limits)
    return [one for one in kept if one.days], free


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
    names: Iterable[str] = (),
) -> list[LostLimit]:
    """The days of `text` that the owner's `sentences` limit and the image does not. `beside`: the
    image's other texts; `hours_shown`: the saved hours, when the image prints them. A day that the
    owner also gave with no limit is of the sentence that shares more words with the text. `names`:
    of the brand, its products and its address, where a day is no day."""
    names = _names_in(names)
    mentions = [
        (days, said, _says(toks), bool(hours._OPEN_PLAINLY & set(toks)))
        for toks in _clauses(_plain(text, names))
        for _, days, said in _days_in(toks)
    ]
    if not mentions:
        return []
    limits, free = _read(sentences, names)
    if not limits:
        return []
    shown = [toks for one in (text, *beside) for toks in _clauses(_plain(one, names))]
    times = [fact for toks in shown for fact in _times(toks)]
    until = {day for toks in shown for day in _until_in(toks)}
    saved = claims_in(hours_shown, abbreviations=True).times if hours_shown else ()

    def is_said(limit: DayLimit, day: str) -> bool:
        if limit.time is None:
            return limit.until in until
        return supported(replace(limit.time, days=frozenset({day})), saved, times)

    out: dict[tuple[str, str], LostLimit] = {}
    for days, said, words, is_open in mentions:
        for day in days:
            lost = [one for one in limits if day in one.days and not is_said(one, day)]
            if not lost:
                continue
            closest = max(lost, key=lambda one: len(words & one.words))
            other = max((len(words & its) for some, its in free if day in some), default=-1)
            mine = len(words & closest.words)
            if other > mine or (other == mine and not (is_open and closest.attends)):
                continue  # in doubt it is the other one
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
