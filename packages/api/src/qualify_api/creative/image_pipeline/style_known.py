"""Whether something of the owner's is surely missing from an image (ADR 52, m-25042550).

`style_units.not_told` compares their own words, and another writer may say the same with others.
Here is what makes it sure: a figure that is not there however it is written, an offer beside texts
that offer nothing, or no word in common but the name of the thing. Pure functions."""

from __future__ import annotations

import re
from collections.abc import Collection, Iterable, Mapping
from typing import Any

from qualify_creative.layer_spec.text_rules import normalise

from qualify_api.creative.image_pipeline.style_check import offers_in, stated_words

_MONTHS = (
    "enero febrero marzo abril mayo junio julio agosto septiembre octubre noviembre diciembre"
).split()
_WORTH = {
    word: value
    for value, words in {
        **dict(
            enumerate(
                "cero|un uno una|dos|tres|cuatro|cinco|seis|siete|ocho|nueve|diez|once|doce|trece"
                "|catorce|quince|dieciseis|diecisiete|dieciocho|diecinueve|veinte"
                "|veintiun veintiuno veintiuna|veintidos|veintitres|veinticuatro|veinticinco"
                "|veintiseis|veintisiete|veintiocho|veintinueve|treinta".split("|")
            )
        ),
        **dict(
            zip(range(40, 100, 10), "cuarenta cincuenta sesenta setenta ochenta noventa".split())
        ),
        100: "cien ciento",
        200: "doscientos doscientas",
        300: "trescientos trescientas",
        400: "cuatrocientos cuatrocientas",
        500: "quinientos quinientas",
        600: "seiscientos seiscientas",
        700: "setecientos setecientas",
        800: "ochocientos ochocientas",
        900: "novecientos novecientas",
    }.items()
    for word in words.split()
}
#: «5 mil», «5k», «5 lucas»
_TIMES = {"mil": 1000, "k": 1000, "luca": 1000, "lucas": 1000, "millon": 10**6, "millones": 10**6}
_NUMBER = re.compile(r"\d+(?:[.,]\d{3})+(?!\d)|\d+|[a-z]+")
_PHONE = re.compile(r"\d(?:[ .()/-]{0,2}\d){6,}")
#: the year of a date with its month in figures: another text may leave it out
_YEAR = re.compile(r"(?<=\d[/-])20\d\d\b")
#: a figure said in a way that is not compared: «a mitad de precio», «la segunda», «una docena»
_LOOSE = re.compile(
    r"\b(?:mitad|medi[oa]s?|cuart[oa]s?|docenas?|doble|triple|duplica\w*|par|pareja|trio"
    r"|primer[oa]?|segund[oa]|tercer[oa]?|ambos|ambas)\b"
)
#: days or hours said as another span: «cada 7 días», «cada semana»
_DAYS = re.compile(r"\b(?:dias|horas|meses)\b")
_SPAN = re.compile(r"\b(?:semana\w*|quincena\w*|mes|mensual\w*|ano|anual\w*|todo el dia)\b")
_HOUR = re.compile(
    r"\blas? (\d{1,2})\b|\b(\d{1,2})(?=(?:[:.]\d\d)? ?(?:[ap]\. ?m|[ap]m\b|h\b|hs\b|horas\b"
    r"|de la (?:manana|tarde|noche)))|\b(\d{1,2})(?=:\d\d)"
)
#: what is given in words that `offers_in` does not have: «te regalamos la segunda», «no pagas»
_GIVES = re.compile(
    r"\b(?:regal\w+|obsequi\w*|(?:no|sin) (?:pag|cobr)\w*|la casa|menos|mitad|doble|bonific\w*"
    r"|gan(?:a|as|ate)|(?:llev|pag)\w+ (?:\d|un[oa]?\b|dos|tres)|inclu\w+)"
)
#: one span or hour said two ways, each with its figure: «24 horas» and «un día»
_EQUAL = (
    (
        (re.compile(r"\b(?:24|veinticuatro) ?(?:horas|hs|h)\b"), {24}),
        (re.compile(r"\b(?:un|1) dia\b"), {1}),
    ),
    (
        (re.compile(r"\b(?:60|sesenta) min\w*"), {60}),
        (re.compile(r"\b(?:una|1) hora\b"), {1}),
    ),
    (
        (re.compile(r"\b(?:a|las) (?:12|doce)\b(?![.,:]?\d)"), {12}),
        (re.compile(r"\bmedio ?dia\b"), set()),
    ),
)


def _said_otherwise(mine: str, texts: str) -> set[int] | None:
    """The figures of theirs that the texts say in another way (`_EQUAL`); None without any."""
    found: set[int] | None = None
    for pair in _EQUAL:
        for (said, figures), (there, _) in (pair, pair[::-1]):
            if said.search(mine) and there.search(texts):
                found = (found or set()) | figures
    return found


def _figures(text: str, *, theirs: bool) -> set[int]:
    """Each number of a normalised text, in figures or in letters. A lone «un» counts only in what
    the owner reads (not `theirs`): in their sentence it is an article."""
    found: set[int] = set()
    words = _NUMBER.findall(text)
    total, now, spoken, lone = 0, None, False, False

    def close() -> None:
        nonlocal total, now, spoken, lone
        if (now is not None or total) and not (lone and theirs):
            found.add(total + (now or 0))
        total, now, spoken, lone = 0, None, False, False

    for i, word in enumerate(words):
        value = _WORTH.get(word)
        if value == 100 and i and words[i - 1] == "por":  # «20 por ciento»
            value = None
        if word[0].isdigit():
            close()
            now = int(re.sub(r"\D", "", word))
        elif value is not None:
            joined = i > 0 and words[i - 1] == "y"
            after_ten = now is not None and joined and 30 <= now % 100 and not now % 10
            after_hundred = bool(now) and not joined and not now % 100 and value < 100
            if spoken and ((after_ten and value < 10) or after_hundred):
                now, lone = (now or 0) + value, False
            elif total and now is None and not joined:  # «cinco mil doscientos»
                now, spoken = value, True
            else:
                close()
                now, spoken, lone = value, True, value == 1
        elif word in _TIMES and (now is not None or word == "mil"):
            total, now, lone = total + (now or 1) * _TIMES[word], None, False
        elif word == "y" and spoken and now is not None and now % 100 >= 30:
            continue
        else:
            close()
    close()
    return found


def _hours(text: str) -> set[int]:
    return {int(next(filter(None, one))) % 12 for one in _HOUR.findall(text)}


def lacks_a_figure(said: str, there: str, whole: str = "") -> bool:
    """Whether a number of theirs is surely not in the texts: not in another shape («1.500»,
    «1500», «mil quinientos»), nor at another clock («18:00», «6 p. m.»). In doubt it is.
    `whole`: the sentence that `said` is a part of."""
    mine, texts = _YEAR.sub("", normalise(said)), normalise(there)
    if set(_LOOSE.findall(texts)) - set(_LOOSE.findall(normalise(f"{said} {whole}"))):
        return False
    if _DAYS.search(mine) and set(_SPAN.findall(texts)) - set(_SPAN.findall(mine)):
        return False
    digits = re.sub(r"\D", "", texts)
    for run in _PHONE.findall(mine):
        if re.sub(r"\D", "", run) in digits:
            mine = mine.replace(run, " ")
    printed = _figures(texts, theirs=False) | {0} | (_said_otherwise(mine, texts) or set())
    printed |= {i + 1 for i, month in enumerate(_MONTHS) if re.search(rf"\b{month}\b", texts)}
    hours, shown = _hours(mine), _hours(texts)
    return any(
        n not in printed and not (n < 24 and n % 12 in hours & shown)
        for n in _figures(mine, theirs=True)
    )


def _gives(text: str) -> bool:
    """Whether a text offers something, but for an amount of money alone."""
    return any(" " not in one and not one[0].isdigit() for one in offers_in(text))


def _shared(said: str, there: str, about: str) -> bool:
    """Whether two texts have a word in common, however it ends («mojar», «mojes»), but for those
    of `about`."""
    texts, thing = stated_words(there), stated_words(about)

    def among(word: str, others: Collection[str]) -> bool:
        return any(min(len(word), len(one)) >= 3 and _begins(word, one) for one in others)

    return any(
        (word in texts or among(word, texts)) and not (word in thing or among(word, thing))
        for word in stated_words(said)
    )


def _begins(one: str, other: str) -> bool:
    return one.startswith(other) or other.startswith(one)


def as_known(
    entry: Mapping[str, Any],
    texts: Iterable[str],
    about: Iterable[str] = (),
    *,
    ours: bool = True,
) -> dict[str, Any]:
    """An entry of what an image leaves out (`style_units.not_told`) with `maybe` when nobody knows
    it for sure. It is sure when a figure of theirs is not there; when it is an offer and the texts
    offer nothing; or when a warning, an order to us or a sentence that no model read has no word
    there but those of its thing (`about`). With the style a warning is whole or not there at all,
    and of anything else our texts only say what its words prove; not once the owner writes them
    (`ours`). `days` is of a piece that never was to have the style."""
    one = {key: value for key, value in entry.items() if key != "maybe"}
    proven = ours and not entry.get("todays")
    warns = entry.get("warning") or entry.get("product")
    if not entry["text"] or entry.get("days") or (warns and proven):
        return one
    said, there = str(entry["text"]), " ".join(texts)
    if entry.get("rest"):  # what both models say is for the customer or, once it is there, the rest
        said = " ".join(entry["rest"]) if entry.get("image") else str(entry["agreed"])
    said = str(entry.get("mixed") or "") or said
    # of a scene with something else that nobody knows how to part, it may be of the scene
    theirs = entry.get("mixed") != "" or entry.get("image")
    if theirs and lacks_a_figure(said, there, str(entry["text"])):
        return one
    if _said_otherwise(normalise(said), normalise(there)) is not None:
        return one | {"maybe": True}
    shared = _shared(said, there, " ".join(about))
    if _gives(said):
        sure = not (_gives(there) or _GIVES.search(normalise(there))) or (proven and not shared)
    else:
        asked = any(entry.get(kind) for kind in ("unread", "for_us", "asked"))
        sure = bool(proven or warns or asked) and not shared
    return one if sure else one | {"maybe": True}


def still_known(
    entry: Mapping[str, Any], texts: Collection[str], before: Collection[str]
) -> dict[str, Any]:
    """The same once the owner changes a text. `before`: the texts that the image had: of an entry
    that was sure beside them, the words that they share are only those of its thing."""
    return as_known(entry, texts, () if entry.get("maybe") else before, ours=False)


__all__: Collection[str] = ["as_known", "lacks_a_figure", "still_known"]
