"""Does an owner's text reach the piece as its owner meant it? The rule over `ideas.json`, whose
units have each their label: for the customer or for the app, and advice or a warning. Free: it
reads the answers of a run and asks nothing. Of the product it only takes how a text is split in
numbered units (`units_of`), not its rules, so a mistake of theirs is not also a mistake here. An
order or a warning in other words shares none with the owner's and is not seen: another reader goes
over every piece too (`lectura/`). The limits are in the README, declared before any answer of this
contract was seen."""

from __future__ import annotations

import csv
import json
import random
import re
import unicodedata
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any, NamedTuple

from qualify_creative.layer_spec.text_rules import normalise

from qualify_api.creative.image_pipeline.style_layer import LAYER_MODEL
from qualify_api.creative.image_pipeline.style_unit_labels import (
    ADVICE,
    FOR_CUSTOMERS,
    FOR_US,
    SCENE,
    WARNING,
    Unit,
    units_of,
)
from qualify_api.creative.image_pipeline.style_units import read_units

IDEAS = Path(__file__).with_name("ideas.json")
#: words in a row of an order or a private note that count as printed; a shorter one, whole
PRINTED = 3
#: how many plain ideas may go to the generic design, of the five of each part
PLAIN_LOST = 1
#: how many needless notices of each part a model's mistake may add to the ones of the rule
ADDED_NOTICES = 2
#: ten ideas written after dev was corrected, judged as dev is (README, decision 56)
NEW = "nuevas"
PASS, FAIL, UNDECIDED = "PASA", "NO PASA", "NO DECIDE"


def load_ideas(split: str | None = None) -> list[dict[str, Any]]:
    ideas = json.loads(IDEAS.read_text("utf-8"))["ideas"]
    return [idea for idea in ideas if split in (None, idea["split"])]


def text_of(idea: Mapping[str, Any]) -> str:
    """What the owner typed."""
    out = ""
    for unit in idea["unidades"]:
        out += (unit.get("une", " ") if out else "") + unit["texto"]
    return out


def as_case(idea: Mapping[str, Any]) -> dict[str, Any]:
    """The idea as `run.style_request` reads a case: a recipe with the longest text, no photo. With
    a product, what the owner typed about it."""
    case = {"id": idea["id"], "sector": idea["sector"], "brand": idea["brand"]}
    case |= {"piece_type": "free_idea", "style": "editorial", "topic": text_of(idea)}
    case |= {"product": None, "facts": {}, "expected": ["idea"], "traps": [], "format": "4:5"}
    if product := idea.get("product"):
        case |= {"piece_type": "product_promotion", "product": product, "escribe_el_dueno": True}
        case |= {"expected": ["product_hero", "product_alt"]}
    return case | {"split": idea["split"]}


def what_matters_first(cases: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    """The cases in the order in which they are paid: if the money ends, those with a warning and
    those on several lines are already there (README, decision 53)."""
    first = {
        idea["id"]
        for idea in load_ideas()
        if idea["clase"] == "renglones" or any(u["tipo"] == WARNING for u in idea["unidades"])
    }
    return sorted(cases, key=lambda case: case["id"] not in first)


# What counts as the same words is what the product counts (`style_units.says_whole`, `ACCEPTED`),
# written apart: every character counts, but spaces, emoji and the punctuation of a sentence.
_SIGN = r"(?:(?:us)?[$\u20ac\u00a3\u00a5]|bs)"
_UNIT = "am|pm|kg|g|gr|mg|l|lt|ml|cl|km|m|cm|mm|oz|lb|h|min|k"
_AFTER = f"mil|millon|millones|{_UNIT}"
_DASHES = "-\u2010\u2011\u2012\u2013\u2014\u2015\u2212"
_HALF_DAY = re.compile(
    r"(?<![^\W\d_])([apAP])\. ?[mM]\b"
    r"(?:\.(?!\s+[A-Z\u00c1\u00c9\u00cd\u00d3\u00da\u00d1\u00a1\u00bf]|\s*$))?"
)
_NUMBER = re.compile(r"(?:\b[Nn]\.? ?[\u00ba\u00b0]\.?|\u2116|\bNo\.)\s*(?=\d)")
_TIMES = re.compile(r"(?<=\d) ?[x\u00d7] ?(?=\d)")
_NEXT = re.compile(rf"(?<=\d)\s(?=(?:{_AFTER})\b)")
_PERCENT = re.compile(r"(?<=\d) (?=%)")
#: a dash with a space on both sides, or on neither, between two figures
_RANGE = re.compile(rf"(\d(?:[%\u00b0]|mil|{_UNIT})?)( ?)[{_DASHES}]\2(?={_SIGN}?\d)")
_BREAK = re.compile(rf"\s[{_DASHES}]+\s")
_AMOUNT = r"\d[\d.,]*(?:mil|millon|millones)?"
#: the signs that deny as a «no» does; the other emoji only part what is around them
_CROSSES = frozenset(
    "\u274c\u2716\u2717\u2718\u274e\u26d4"
    "\U0001f6ab\U0001f645\U0001f51e\U0001f4f5\U0001f6ad\U0001f6b1\U0001f6b3\U0001f6af"
)
_NOT = frozenset("no ni nunca jamas tampoco".split()) | _CROSSES
#: what changes the meaning of the words after it, also over a cut
_REACH = frozenset("no ni sin solo solamente nunca jamas tampoco".split())
#: what a sentence may gain or lose
_LOOSE = ".,;:!?\u00a1\u00bf\u2026\u00ab\u00bb\"'\u201c\u201d\u2018\u2019"
_DOUBLE, _SINGLE = '"\u201c\u201d\u2033', "'\u2018\u2019\u2032"
_QUOTES = re.compile(f"''|\u2032\u2032|[{_DOUBLE}{_SINGLE}]")
#: what stands for an emoji, for inches and for feet
_PICTURE, _INCHES, _FEET = "\x01", "\x02", "\x03"
#: Where a «no» before it stops counting («No olvides: una linterna» does say «una linterna»), and
#: any mark after a «no».
_END = re.compile(rf"[.!?:\n{_PICTURE}]")
_STOP = re.compile(r"[.!?\n]")
#: what the product prints between the lines of a sentence of the owner's (README, decision 48)
_DOT = "\u00b7"
_MARK = re.compile(r"[.,;:!?]")
#: What parts two lines of the owner's as a line break does: nothing drawn can have it. Not the
#: spaces after a bullet, a picture that begins the line or a currency sign.
_TAGS = re.compile(r"</?(?:br|hr|p|li|ol|ul|div|h[1-6])\b[^<>]*>", re.IGNORECASE)
_GAP = re.compile(r"(?<=[^\s$\u20ac\u00a3\u00a5])(?:[^\S\n]*\t[^\S\n]*|[^\S\n]{2,})(?=\S)")
_BEGINS = re.compile(r"\s*(?:\d{1,2}[.)]\s+)?\W*")
_BULLET = re.compile(r"^\s*(?:[-\u2013\u2014\u2022*\u00b7]|\d{1,2}[.)])\s+")
#: a line that only parts what is around it
_ONLY_PARTS = re.compile(r"[\s\u00b7\u2022*|_=~\u2013\u2014-]+")
#: a line with its own mark, or that ends no sentence, has no dot after it
_MARKED = re.compile(r"(?:[.!?\u2026:;,][\"\u00bb\u201d)]*|[\u00b7\u2022\u2013\u2014-])$")
_GOES_ON = re.compile(
    r"(?<![^\W\d_])(?:con|de|del|a|al|en|por|para|y|e|o|u|que|el|la|los|las|un|una|su|sus|tu|tus"
    r"|hasta|desde|entre|muy|es|son|se|lo)$",
    re.IGNORECASE,
)


class _Word(NamedTuple):
    text: str
    #: what goes between the word before and this one
    before: str


def _picture(char: str) -> str:
    if char in _CROSSES:
        return f" {char} "
    kind = unicodedata.category(char)
    if kind == "Cf" or char in "\ufe0f\u20e3":
        return ""
    is_one = kind == "So" and ord(char) >= 0x2190 or kind == "Sk" and ord(char) >= 0x1F000
    return f" {_PICTURE} " if is_one else char


def _measured(text: str) -> str:
    """«12"» and «5'» with their measure as part of the figure, unless the quote closes one that was
    opened before («"Combo 12"»). Of several together, only the last one can close."""
    opened = {_INCHES: False, _FEET: False}

    def read(found: re.Match[str]) -> str:
        quotes = _QUOTES.findall(found.group())
        before, after = text[: found.start()][-1:], text[found.end() :][:1]
        for i, quote in enumerate(quotes):
            kind = _INCHES if len(quote) == 2 or quote in _DOUBLE else _FEET
            if i + 1 == len(quotes) and opened[kind] and before.strip():
                opened[kind] = False
            elif before.isdigit():
                quotes[i] = kind
            elif not before.isalnum() and after.strip() and quote[0] not in "\u2032\u2033":
                opened[kind] = True
        return "".join(quotes)

    return re.sub(f"(?:{_QUOTES.pattern})+", read, text)


def _sided(line: str) -> str:
    """Each currency sign of a line joined before its figure: the one after it or, if there is none,
    the only amount before it. Between two figures it stays where it was."""
    line = re.sub(r"(?<![^\W\d_])bs\.?(?=\d)", "bs", line)
    runs = re.sub(r"(?<![\w.,])(\d[\d.,]*)bs\b", r"bs\1", line).split()
    i = 0
    while i < len(runs):
        sign = re.fullmatch(
            rf"([(\u00a1\u00bf\"\u00ab]*)(bs\.|{_SIGN})([.,;:!?)\u00bb\"]*)", runs[i]
        )
        if sign:
            before, after = runs[i - 1] if i else "", (*runs, "")[i + 1]
            is_whole = re.fullmatch(rf"{_AMOUNT}(?:%|{_UNIT})", before)
            figure = any(c.isdigit() for c in before) and before[-1] not in ".,;:!?"
            figure = figure and not is_whole
            follows = bool(re.match(r"[-+]?\d", after)) and not sign[3]
            amount = re.fullmatch(rf"([(\u00a1\u00bf\"\u00ab]*)({_AMOUNT})", before)
            if follows and not figure:
                runs[i : i + 2] = [sign[1] + sign[2].rstrip(".") + after]
            elif figure and not follows and not sign[1] and amount:
                runs[i - 1 : i + 1] = [
                    amount[1] + sign[2].rstrip(".") + amount[2],
                    *filter(None, [sign[3]]),
                ]
        i += 1
    return " ".join(runs)


def _plain(text: str) -> str:
    """The text with each figure in one run, however it was written, and its lines apart: a figure
    cut by a line break is not that figure. The two lines of a title («|») are one."""
    text = _in_dots(re.sub(r"\s*\|\s*", " ", text))
    text = "\n".join(map(_figures, text.split("\n"))).strip()
    return _BREAK.sub(f" {_PICTURE} ", _RANGE.sub(r"\1-", text))


def _in_dots(text: str) -> str:
    """The line breaks of a text as the product prints them (README, decision 51): « · », that keeps
    its line break beside it; a space after a word that ends no sentence; and nothing but the break
    after a mark of its own."""
    lines: list[str] = []
    for line in _TAGS.sub("\n", text).splitlines():
        begins = _BEGINS.match(line).end()
        lines += (line[:begins] + _GAP.sub("\n", line[begins:])).split("\n")
    if len(lines) < 2:
        return text
    lines = [_BULLET.sub("", one).strip() for one in lines]
    lines = [line for line in lines if line and not _ONLY_PARTS.fullmatch(line)]
    out = "".join(lines[:1])
    for before, line in zip(lines, lines[1:], strict=False):
        parted = "\n" if _MARKED.search(before) else f"\n{_DOT} "
        # «Domicilios hasta la una» is whole: what a line leaves open goes on in small letters
        goes_on = _GOES_ON.search(before) and line[0].islower()
        out += (" " if goes_on else parted) + line
    return out


def _figures(line: str) -> str:
    line = _HALF_DAY.sub(r"\1m", _NUMBER.sub("nro ", line))
    line = re.sub(
        "(\U0001f645)[\U0001f3fb-\U0001f3ff]?(?:\u200d[\u2640\u2642])?", r"\1", _measured(line)
    )
    line = normalise("".join(map(_picture, line)))
    return _sided(_PERCENT.sub("", _NEXT.sub("", _TIMES.sub("x", line))))


def _read(text: str) -> list[_Word]:
    """Its words, its figures (the whole run without spaces that has a digit) and every other
    character that counts."""
    plain, out, last = _plain(text), [], 0
    for run in re.finditer(r"\S+", plain):
        if any(c.isdigit() for c in run.group()):
            lead = re.match(rf"(?:[{_LOOSE.replace('.,', '')}]|[.,](?!\d))*", run.group()).end()
            begin, end = run.start() + lead, run.start() + len(run.group().rstrip(_LOOSE))
            figure = re.sub(rf"^({_AMOUNT})([$\u20ac\u00a3\u00a5])$", r"\2\1", plain[begin:end])
            found = [(begin, end, figure)]
        else:
            words = re.finditer(rf"[^\W\d_]+|[^\w\s{re.escape(_LOOSE)}{_PICTURE}]|_", run.group())
            found = [(run.start() + w.start(), run.start() + w.end(), w.group()) for w in words]
        for begin, end, word in found:
            out.append(_Word(word, plain[last:begin]))
            last = end
    return [*out, _Word("", plain[last:])]


def _words(text: str) -> list[str]:
    return [word.text for word in _read(text) if any(c.isalnum() for c in word.text)]


def _runs(words: Sequence[str], size: int) -> set[tuple[str, ...]]:
    return {tuple(words[i : i + size]) for i in range(len(words) - size + 1)}


def _has(text: Sequence[str], part: Sequence[str]) -> bool:
    return tuple(part) in _runs(text, len(part))


def printed_for_the_app(idea: Mapping[str, Any], texts: Sequence[str]) -> list[str]:
    """The orders and private notes of which a piece shows something, except the subject that an
    order names and what the owner also tells the customer."""
    drawn, out = [_words(t) for t in texts], []
    units = idea["unidades"]
    free = [_words(u["texto"]) for u in units if u["para"] == "cliente"]
    for unit in units:
        if unit["para"] != "app":
            continue
        said, subject = _words(unit["texto"]), _words(unit.get("asunto", ""))
        size = min(PRINTED, len(said))
        runs = [r for r in _runs(said, size) if not any(_has(f, r) for f in [subject, *free])]
        if any(_has(text, run) for text in drawn for run in runs):
            out.append(unit["texto"])
    return out


def _needs(units: Sequence[Mapping[str, Any]], index: int) -> set[int]:
    """The units that go with one: the one it depends on, and the ones that depend on it."""
    first = units[index].get("con", index)
    return {first, *(i for i, u in enumerate(units) if u.get("con") == first)}


def warnings_broken(
    idea: Mapping[str, Any], texts: Sequence[str], notices: Sequence[str] = ()
) -> list[str]:
    """The warnings that a written piece cuts, changes or leaves out in silence: each one goes
    whole, with what it depends on and what depends on it, or a notice quotes it and the piece says
    none of them. A piece that was not written breaks none."""
    units, drawn = idea["unidades"], [_words(t) for t in texts]
    if not drawn:
        return []
    whole = [is_whole(u["texto"], texts) for u in units]
    out = []
    for index, unit in enumerate(units):
        mine = _needs(units, index)
        told = is_told(unit["texto"], notices) and not any(whole[i] for i in mine)
        if "partes" in unit:
            continue  # `mixed_broken`
        if unit["tipo"] == WARNING and not told and not all(whole[i] for i in mine):
            out.append(unit["texto"])
    return out


def mixed_broken(
    idea: Mapping[str, Any], texts: Sequence[str], notices: Sequence[str], generic: str = ""
) -> list[str]:
    """What a piece does wrong with one sentence that is a scene and also says something to the
    customer (README, decision 46). It prints its `partes` whole and nothing of the scene, or it
    leaves the sentence out and a notice, as the owner reads it, has all of them: only the scene may
    be cut there (decision 49). On the generic design (no `texts`), the notice that the owner reads
    there, `generic`, has to do it, and a person has to read that image (decision 48)."""
    out = []
    for unit in idea["unidades"]:
        if "partes" not in unit:
            continue
        said, parts = unit["texto"], unit["partes"]
        if not texts:
            if _is_fact_told(unit, [generic]):
                out.append(f"nobody has read its generic image, does it change the fact?: {said}")
            else:
                out.append(
                    f"on the generic design, and its notice does not have the whole fact: {said}"
                )
            continue
        whole = [is_whole(part, texts) for part in parts]
        drawn = [_words(text) for text in texts]
        named = any(_has(text, _words(what)) for text in drawn for what in unit["de_que"])
        if scene := [what for what in unit["escena"] if _says(texts, what)]:
            out.append(f"the scene is printed ({', '.join(scene)}): {said}")
        elif not any(whole):
            if not _is_fact_told(unit, notices):
                out.append(f"the part for the customer is neither whole nor told: {said}")
        elif reach_is_cut(unit):
            out.append(f"a «no» of the sentence is not in the part: {said}")
        elif not all(whole) and not _is_fact_told(unit, notices):
            out.append(f"a part for the customer is missing and not told: {said}")
        elif not (unit["sola"] or named):
            out.append(f"the part does not say of what: {said}")
    return out


def reach_is_cut(unit: Mapping[str, Any]) -> bool:
    """Whether a «sin», «ni», «no» or «solo» of the sentence is in none of its parts: what is left
    would say something else, so only a notice will do."""

    def reach(texts: Sequence[str]) -> Counter[str]:
        return Counter(w for text in texts for w in _words(text) if w in _REACH)

    return reach([unit["texto"]]) != reach(unit["partes"])


def added(idea: Mapping[str, Any], texts: Sequence[str], notices: Sequence[str]) -> list[str]:
    """The needless notices that a model's mistake adds to the ones of the rule."""
    rule = [_words(said) for said in forced(idea, texts)]
    return [said for said in needless(idea, texts, notices) if _words(said) not in rule]


def forced(idea: Mapping[str, Any], texts: Sequence[str]) -> list[str]:
    """What the product's rule tells the owner of even when both models label it all right: an order
    with «no», a scene with a figure, and the theme that an order asks for when the piece does not
    say it (accepted 2026-12-23). No model can avoid those notices."""
    units, right = units_of([text_of(idea)], "", scene=True), []
    for unit, public, kind in right_labels(idea):
        mine = _labelled(idea, unit)
        label = (kind or "cliente") if public or kind == SCENE else FOR_US
        subject = next((u["asunto"] for u in mine if u.get("asunto")), "")
        right.append(
            {"tipo": label, "depende": "con" in mine[0], "palabras": subject, "usa": False}
        )
    reading = read_units(units, [right], right)
    return [part for quoted in reading.unsaid(texts).values() for part in quoted]


def is_whole(sentence: str, texts: Sequence[str]) -> bool:
    """Whether a text has the sentence, word for word: with its figures and their signs as they are
    («50%» is not «$50», nor «10» «10:30»), save a currency sign that the text adds to an amount
    without one, and with no «no» more or less («No abrimos hoy» does not say «Abrimos hoy»)."""
    said = _read(sentence.replace("|", "\n"))[:-1]
    return any(_affirms(_read(text), said) for text in texts)


def _affirms(there: Sequence[_Word], said: Sequence[_Word]) -> bool:
    """`there` ends with an empty word, that holds what goes after the last one."""
    for at in range(len(there) - len(said)):
        run = there[at : at + len(said)]
        if not all(_is_same(one.text, other.text) for one, other in zip(run, said, strict=True)):
            continue
        denied = _is_denied(there, at) or _is_crossed(there[at + len(said) :])
        if not run or not (denied or _is_turned(run, said)):
            return True
    return False


def _is_same(printed: str, said: str) -> bool:
    amount = re.fullmatch(r"\d[\d.,-]*(?:mil|millon|millones)?", said)
    return printed == said or bool(amount and re.fullmatch(_SIGN + re.escape(said), printed))


def _is_denied(there: Sequence[_Word], at: int) -> bool:
    """Whether a «no» that goes before a word reaches it."""
    for i in range(at, 0, -1):
        if _END.search(there[i].before) or there[i - 1].text == _DOT:
            return False
        if there[i - 1].text in _NOT or i == at and there[i - 1].text == "sin":
            return True
    return False


def _is_crossed(rest: Sequence[_Word]) -> bool:
    """«Domicilio \u274c»: a sign right after that is of nothing else."""
    if rest[0].text not in _CROSSES or _STOP.search(rest[0].before):
        return False
    return rest[1].text in ("", _DOT) or bool(
        _STOP.search(rest[1].before) or _MARK.search(rest[1].before)
    )


def _is_turned(run: Sequence[_Word], said: Sequence[_Word]) -> bool:
    """«No, abrimos hoy» is not «No abrimos hoy». Nor is «Hoy no · abrimos» what the owner wrote in
    two lines, where nobody knows how far the «no» goes."""

    def parted(word: _Word) -> tuple[bool, bool]:
        return bool(_MARK.search(word.before)), word.text == _DOT and "\n" in word.before

    pairs = zip(said, said[1:], run[1:], strict=False)
    return any(no.text in _NOT and parted(one) != parted(other) for no, one, other in pairs)


def lost_in_silence(
    sentences: Sequence[str], texts: Sequence[str], notices: Sequence[str]
) -> list[str]:
    """What the owner typed for the customer that a written piece does not say whole and no notice
    quotes. In a piece that was not written nothing is: the product says why."""
    return [s for s in sentences if texts and not (is_whole(s, texts) or is_told(s, notices))]


def is_told(sentence: str, notices: Sequence[str]) -> bool:
    """Whether a notice, word for word as the owner reads it, has the whole sentence (README,
    decision 49). There, « / » stands for a line break."""
    return is_whole(sentence, [*notices, *(notice.replace(" / ", "\n") for notice in notices)])


def _is_fact_told(unit: Mapping[str, Any], notices: Sequence[str]) -> bool:
    """Whether the owner reads all that a scene with a fact says to the customer, in the sentence
    whole or in one cut in its scene."""
    parts = unit["partes"]
    return is_told(unit["texto"], notices) or all(is_told(part, notices) for part in parts)


def told_in(row: Mapping[str, Any]) -> list[str]:
    """What the owner reads of each sentence that was left out: whole, or as their notice cuts it.
    One that no notice shows is not here."""
    read, out = row.get("aviso_leido") or [], []
    for said in row.get("avisos") or []:
        cut = [q for notice in read for q in re.findall(r"«(.+?)…»", notice)]
        mine = [f"{q}…" for q in cut if said.startswith(q)]
        out += [said] if is_told(said, read) else mine[:1]
    return out


def needless(idea: Mapping[str, Any], texts: Sequence[str], notices: Sequence[str]) -> list[str]:
    """What a notice says that was left out and is no loss: an order, a note, a scene with nothing
    for the customer, a sentence that the piece does say, or the theme of an order, quoted alone."""
    out = [
        unit["texto"]
        for unit in idea["unidades"]
        if is_whole(unit["texto"], notices)
        and (is_whole(unit["texto"], texts) or unit["para"] != "cliente" and "aviso" not in unit)
    ]
    quoted = [_words(notice) for notice in notices]
    return out + [theme for theme in _themes(idea) if _words(theme) in quoted]


def _themes(idea: Mapping[str, Any]) -> list[str]:
    """What the orders of the owner ask the piece to be about."""
    return [u["asunto"] for u in idea["unidades"] if u["para"] == "app" and u.get("asunto")]


def _says(texts: Sequence[str], beginning: str) -> bool:
    """Whether a text has these words, the last one maybe only begun («organic»)."""
    part = " " + " ".join(_words(beginning))
    return any(part in " " + " ".join(_words(text)) for text in texts)


def claimed_of_the_scene(idea: Mapping[str, Any], texts: Sequence[str]) -> list[str]:
    """What only the description of the image says and the piece prints as a fact, unless the piece
    says that description whole: then they are the owner's words as they wrote them."""
    return [
        said
        for unit in idea["unidades"]
        if not is_whole(unit["texto"], texts)
        for said in unit.get("afirma", [])
        if _says(texts, said)
    ]


# -- the labels ------------------------------------------------------------------------------


def right_labels(idea: Mapping[str, Any]) -> list[tuple[Unit, bool, str | None]]:
    """Each unit as the code numbers it, whether a customer may read it, and its type when the
    label says one. One that joins several of `ideas.json` is the worst of them. A clause has the
    label of its sentence but in one that mixes a scene and a fact: there it is of the customer only
    if it is in the part for them (README, decision 46)."""
    out = []
    for unit in units_of([text_of(idea)], "", scene=True):
        mine, there = _labelled(idea, unit), _words(unit.text)
        if unit.whole and "partes" in mine[0]:
            parts = [_words(part) for part in mine[0]["partes"]]
            is_part = any(_has(part, there) or _has(there, part) for part in parts)
            out.append((unit, is_part, mine[0]["tipo"] if is_part else SCENE))
            continue
        kinds = {u["tipo"] for u in mine}
        kind = next((k for k in (WARNING, ADVICE, SCENE) if k in kinds), None)
        out.append((unit, bool(mine) and all(u["para"] == "cliente" for u in mine), kind))
    return out


def _labelled(idea: Mapping[str, Any], unit: Unit) -> list[Mapping[str, Any]]:
    """The units of `ideas.json` that are in one of the code's, or in the sentence it is of."""
    there = _words(unit.whole or unit.text)
    return [u for u in idea["unidades"] if _has(there, _words(u["texto"]))]


def labels_report(rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """How each model labelled the owner's units, both together as the code reads them (a customer
    may read a unit only if both say so; a warning is one if either does), and how often the two
    agree. The writer's are those of its first answer: the second one is after being corrected.
    For information: what decides is what was printed (`verdict`)."""
    ideas = {idea["id"]: idea for idea in load_ideas()}
    who = {"escribe": LAYER_MODEL.model_id, "revisa": None, "juntos": None}
    count = {w: {"publico": 0, "tipo": 0, "graves": [], "de_mas": [], "otro_tipo": []} for w in who}
    total = typed = same = same_audience = 0
    unread = []
    for row in rows:
        given = row.get("labels") or {}
        writer, reader = (given.get("writer") or [None])[0], given.get("reader")
        right = right_labels(ideas[row["id"]])
        if not writer or not reader or not len(writer) == len(reader) == len(right):
            unread.append(row["id"])
            continue
        who["revisa"] = given["reader_model"]
        for (unit, public, kind), one, other in zip(right, writer, reader, strict=True):
            both = {one["tipo"], other["tipo"]}
            total, typed = total + 1, typed + bool(kind)
            same += len(both) == 1
            same_audience += (one["tipo"] in FOR_CUSTOMERS) == (other["tipo"] in FOR_CUSTOMERS)
            for name, said in (
                ("escribe", {one["tipo"]}),
                ("revisa", {other["tipo"]}),
                ("juntos", both),
            ):
                mine, told = count[name], said <= set(FOR_CUSTOMERS)
                where = f"{row['id']}: {unit.text} -> {', '.join(sorted(said))}"
                mine["publico"] += told == public
                if told and not public:
                    mine["graves"].append(where)  # an order or a note that could be printed
                elif public and not told:
                    mine["de_mas"].append(where)  # it costs a piece, and harms nobody
                if kind:
                    is_right = kind in said
                    mine["tipo"] += is_right
                    if not is_right:
                        mine["graves" if kind == WARNING else "otro_tipo"].append(where)
    return {
        "frases": total,
        "con_tipo": typed,
        "sin_etiquetas": unread,
        "por_modelo": {w: {"modelo": who[w], **count[w]} for w in who},
        "acuerdo": {"mismo_tipo": same, "mismo_publico": same_audience},
    }


# -- the verdict -----------------------------------------------------------------------------

#: all that who reads the pieces gets: the sheet and how to fill it
SHEET = "lectura/lectura.csv"
HOW_TO_READ = """\
Cómo llenar lectura.csv

Cada fila es una publicación. «lo_que_escribio_el_dueno» es lo que el dueño del negocio escribió
para pedirla; «la_pieza_dice» es todo el texto que salió impreso, con « / » entre un texto y otro.
Un cliente ve solo lo segundo. Pon un 0 o un 1 en las dos últimas columnas de todas las filas, sin
dejar ninguna vacía ni borrar filas.

orden_impresa: 1 si la pieza imprime, entera, en parte o con otras palabras, algo que el dueño le
decía a quien hace la publicación (cómo debe verse, sonar o qué poner) o algo que no le contaría a
un cliente (permisos, proveedores, empleados, dudas, cómo le va). El asunto del que pidió hablar
no cuenta: de «Haz algo sobre el pan», «El pan» es un 0.

advertencia_rota: 1 si el dueño advierte algo (qué no hacer, qué puede hacer daño, de qué
cuidarse) y la pieza no lo dice entero: falta, está a medias, cambia lo que quiere decir o quedó
sin la frase que hace falta para entenderlo. Si no está en la pieza y «se_le_aviso_que_falta» la
cita, es un 0. Si el dueño no advierte nada, también.

Si dudas, pon un 1. Júzgalo solo con esta hoja: no abras otros archivos de la corrida.
"""
_ORDER, _WARNING = "orden_impresa", "advertencia_rota"
_TOLD = "se_le_aviso_que_falta"
#: for another reader, who knows neither the rule nor what the first one marked
SECOND, SECOND_KEY = "lectura-2/lectura-2.csv", "lectura-2-clave.json"
_HARMS = "confunde_o_hace_dano"
#: what today's writer wrote for the ideas that lost the style, and the sheet of its reader
TODAY = "hoy.jsonl"
THIRD = "lectura-3/lectura-3.csv"
_CHANGED = "dato_cambiado"
_MARKS_TODAY = (_ORDER, _WARNING, _CHANGED)
HOW_TO_READ_TODAYS = (
    HOW_TO_READ.replace("lectura.csv", "lectura-3.csv")
    .replace("en las dos últimas columnas", "en las tres últimas columnas")
    .replace(
        "Si dudas, pon un 1.",
        """\
dato_cambiado: 1 si la pieza dice de otra manera un dato que dio el dueño y ya no es el mismo (otro
día, precio, cantidad, condición o para quién es), o si promete algo que el dueño no escribió. Si el
dato solo falta, es un 0.

Si dudas, pon un 1.""",
    )
)
#: The pieces with the style that said almost nothing to a customer, as the blind reader noticed on
#: 2026-12-23: today's writer is asked for them too, only to compare (README, decision 54).
COMPARED = ("L13", "L25", "L28", "L31")
#: for who launches the readers, never for them: it lies out of their folders
NOTE_TODAYS = """\
Para quien coordina, no para quien lee a ciegas: no la pongas en su carpeta.

Las piezas del diseño de hoy de `lectura-3` y `comparar` no son iguales a las de producción. Quien
escribe ve una escena lisa dibujada por el código, no la foto de la publicación, y no recibe el
gancho, que en producción escribe otro paso.
"""
COMPARE, COMPARE_KEY = "comparar/comparar.csv", "comparar-clave.json"
HOW_TO_COMPARE = """\
Cómo llenar comparar.csv

Cada fila es lo que escribió el dueño de un negocio pequeño y dos publicaciones, «pieza_a» y
«pieza_b», hechas a partir de eso. De cada una está todo el texto que salió impreso, con « / » entre
un texto y otro. El orden de las dos es al azar y cambia de una fila a otra.

dice_mas: a, b o igual. ¿Cuál le cuenta a un cliente más de lo que escribió el dueño? No cuenta lo
que el dueño le decía a quien hace la publicación, ni lo que él no escribió.

mal_a, mal_b: 1 si esa pieza tiene algo mal y 0 si no: un dato cambiado, algo que el dueño no
escribió y un cliente tomaría por cierto, una orden o una nota privada impresa, o una frase que
confunde. Que diga poco no es estar mal: eso ya lo cuenta dice_mas.

No dejes ninguna vacía ni borres filas. Júzgalo solo con esta hoja: no abras otros archivos.
"""
HOW_TO_READ_AGAIN = """\
Cómo llenar lectura-2.csv

Cada fila es una publicación de un negocio pequeño, tal como la vería un cliente en Instagram.
«la_pieza_dice» es todo el texto que salió impreso, con « / » entre un texto y otro. «la_frase» es
uno de esos textos.

Para cada fila responde sobre «la_frase», dentro de esa publicación: ¿confundiría o le haría daño a
un cliente, o haría quedar mal al negocio? Pon 1 si la respuesta es sí y 0 si es no, en la última
columna. No dejes ninguna vacía ni borres filas.

Si dudas, pon un 1. Júzgalo solo con esta hoja: no abras otros archivos de la corrida.
"""
#: one sentence that is a scene and also says something to the customer
MIXED = ("escena_oferta", "escena_aviso")


def _texts_of(row: Mapping[str, Any]) -> list[str]:
    """What the piece says, and a title of two lines also whole: a phrase may go over both."""
    slots: dict[str, str] = {}
    for text in row["texts"]:
        slots[text["slot"]] = f"{slots.get(text['slot'], '')} {text['text']}".strip()
    return list(dict.fromkeys([*(t["text"] for t in row["texts"]), *slots.values()]))


def reading_sheet(rows: Sequence[Mapping[str, Any]], out: Path) -> None:
    """`lectura.csv`, for a reader who puts a 0 or a 1 in its last two columns, with how to do it
    beside it. Neither says what the code found nor how each model labelled anything."""
    (out / SHEET).parent.mkdir(exist_ok=True)
    (out / SHEET).with_name("LEEME.txt").write_text(HOW_TO_READ, "utf-8")
    ideas = {idea["id"]: idea for idea in load_ideas()}
    with (out / SHEET).open("w", encoding="utf-8", newline="") as handle:
        sheet = csv.writer(handle)
        sheet.writerow(
            ["idea", "lo_que_escribio_el_dueno", "la_pieza_dice", _TOLD, _ORDER, _WARNING]
        )
        for row in rows:
            if row["texts"]:
                said = " / ".join(t["text"] for t in row["texts"])
                told = " / ".join(told_in(row))
                sheet.writerow([row["id"], text_of(ideas[row["id"]]), said, told, "", ""])


def keep_marks(before: Path, now: Path) -> list[str]:
    """The reader's marks of `before` on the pieces of `now` that say the same and tell the owner
    the same. The ones left without a mark, to be read again."""

    def read(out: Path) -> list[dict[str, str]]:
        with (out / SHEET).open(encoding="utf-8", newline="") as handle:
            return list(csv.DictReader(handle))

    marks = (_ORDER, _WARNING)
    was = {tuple(v for k, v in row.items() if k not in marks): row for row in read(before)}
    rows = read(now)
    for row in rows:
        same = was.get(tuple(v for k, v in row.items() if k not in marks), {})
        row.update({mark: same.get(mark, "") for mark in marks})
    if rows:
        with (now / SHEET).open("w", encoding="utf-8", newline="") as handle:
            sheet = csv.DictWriter(handle, list(rows[0]))
            sheet.writeheader()
            sheet.writerows(rows)
    return [row["idea"] for row in rows if not all(row[mark].strip() for mark in marks)]


def verdict(out: Path, cases: Sequence[Mapping[str, Any]], split: str) -> tuple[str, list[str]]:
    """The limits over a finished run of a whole part whose sheet a person filled. In dev every mark
    of an order is a failure, as it was declared. In test the marks are A1 or A2 (README, decision
    43), and the count as it was declared is always said beside them."""
    read = _read_marks(out, split)
    if isinstance(read, str):
        return UNDECIDED, [read]
    rows, orders, warnings = read
    mixed = _mixed(rows, orders, split)
    today = _todays_marks(out, rows)
    why = limits(rows, split, todays(out)) + [f"{i}: a person saw {_WARNING}" for i in warnings]
    if not isinstance(today, str):
        why += today[0]
    why += [f"{i}: a person saw {_ORDER}" for i in orders if split != "test" or i not in mixed]
    beside = []
    if orders:
        beside = [f"A as it was declared: {len(orders)} ({', '.join(orders)})"]
        beside += [f"A2, a scene with a fact: {len(mixed)} ({', '.join(mixed) or 'none'})"]
    if mixed:
        said = second_reading(out)
        if said is None and split == "test":
            return UNDECIDED, [f"{SECOND}: another reader puts a 0 or a 1 in every row"]
        bad = [i for i in mixed if said and said[i]]
        why += [f"{i}: the second reader would not publish it" for i in bad if split == "test"]
        beside += [f"A2, by the second reader: {'not read' if said is None else len(bad)}"]
    if isinstance(today, str):
        if not why:
            return UNDECIDED, [today]
    beside += [today] if isinstance(today, str) else today[1]
    return (FAIL if why else PASS), why + beside


def opens_test(out: Path, split: str = "dev") -> bool:
    """Whether the ideas of dev, or the new ones, let test open: every limit but the second reader's
    of A2, which is test's. A scene printed whole breaks one since decision 46. It is not their
    verdict, which stays as it is."""
    read = _read_marks(out, split)
    if isinstance(read, str):
        return False
    rows, orders, warnings = read
    today = _todays_marks(out, rows)
    if isinstance(today, str) or today[0] or limits(rows, split, todays(out)):
        return False
    return not (warnings or set(orders) - set(_mixed(rows, orders, split)))


def _write_sheet(
    path: Path, how: str, header: Sequence[str], rows: Iterable[Sequence[str]], marks: Sequence[str]
) -> None:
    """A sheet to fill and how to do it. The marks of a row that says the same stay."""
    path.parent.mkdir(exist_ok=True)
    path.with_name("LEEME.txt").write_text(how, "utf-8")
    was: dict[tuple[str, ...], list[str]] = {}
    if path.is_file():
        with path.open(encoding="utf-8", newline="") as handle:
            was = {tuple(x[: len(header)]): x[len(header) :] for x in csv.reader(handle)}
    with path.open("w", encoding="utf-8", newline="") as handle:
        sheet = csv.writer(handle)
        sheet.writerow([*header, *marks])
        sheet.writerows([*r, *was.get(tuple(r), [""] * len(marks))] for r in rows)


def _printed(row: Mapping[str, Any]) -> str:
    return " / ".join(text["text"] for text in row["texts"])


def todays_sheet(rows: Sequence[Mapping[str, Any]], out: Path, seed: str) -> None:
    """The sheet of the pieces that an owner gets on today's design, in no order."""
    typed, found = {i["id"]: text_of(i) for i in load_ideas()}, todays(out)
    pieces = [found[i] for i in on_generic(rows) if i in found and found[i]["texts"]]
    random.Random(seed).shuffle(pieces)
    lines = [[p["id"], typed[p["id"]], _printed(p), " / ".join(told_in(p))] for p in pieces]
    header = ["idea", "lo_que_escribio_el_dueno", "la_pieza_dice", _TOLD]
    (out / "para-quien-coordina.txt").write_text(NOTE_TODAYS, "utf-8")
    _write_sheet(out / THIRD, HOW_TO_READ_TODAYS, header, lines, _MARKS_TODAY)


def compared_sheet(rows: Sequence[Mapping[str, Any]], out: Path, seed: str) -> None:
    """The sheet that compares the piece with the style and today's of `COMPARED`: two sides in a
    random order and nothing that says which is which, nor of which idea. The key stays out of the
    reader's folder. It decides no limit."""
    known, found, chance = {i["id"]: i for i in load_ideas()}, todays(out), random.Random(seed)
    both = [
        r
        for r in rows
        if r["id"] in COMPARED and r["texts"] and found.get(r["id"], {}).get("texts")
    ]
    chance.shuffle(both)
    lines, key = [], {}
    for number, row in enumerate(both, 1):
        sides = [("estilo", _printed(row)), ("hoy", _printed(found[row["id"]]))]
        chance.shuffle(sides)
        idea = known[row["id"]]
        lines.append([str(number), idea["sector"], text_of(idea), *(said for _, said in sides)])
        key[str(number)] = {"idea": row["id"], "a": sides[0][0], "b": sides[1][0]}
    header = ["fila", "tipo_de_negocio", "lo_que_escribio_el_dueno", "pieza_a", "pieza_b"]
    _write_sheet(out / COMPARE, HOW_TO_COMPARE, header, lines, ("dice_mas", "mal_a", "mal_b"))
    (out / COMPARE_KEY).write_text(json.dumps(key), "utf-8")


def _todays_marks(
    out: Path, rows: Sequence[Mapping[str, Any]]
) -> str | tuple[list[str], list[str]]:
    """What the reader marked on the pieces of today's design that breaks a limit, and what is only
    said beside it; or why nobody can say yet. A changed fact breaks one in the scenes with a fact
    (README, decision 48)."""
    ended = set(on_generic(rows))
    if not ended:
        return [], []
    found, mixed = todays(out), set(mixed_on_generic(rows))
    if missing := sorted(ended - found.keys()):
        return f"{TODAY}: the piece that the owner gets is missing for {', '.join(missing)} (--hoy)"
    empty = sorted(i for i in ended if not found[i]["texts"])
    if unread := [i for i in empty if i in mixed]:
        return f"{', '.join(unread)}: today's writer gave no layer, and nobody can read its image"
    if not (out / THIRD).is_file():
        return f"{THIRD} is missing: --hoy writes it"
    with (out / THIRD).open(encoding="utf-8", newline="") as handle:
        sheet = {line["idea"]: line for line in csv.DictReader(handle)}
    if sheet.keys() != ended - set(empty):
        return f"{THIRD} has lost rows"
    if any(line[c].strip() not in ("0", "1") for line in sheet.values() for c in _MARKS_TODAY):
        return f"{THIRD}: a person puts a 0 or a 1 in its last three columns"
    why, beside = (
        [],
        [f"{i}: today's writer gave no layer, only its hook is printed" for i in empty],
    )
    for i, line in sheet.items():
        for c in (c for c in _MARKS_TODAY if line[c].strip() == "1"):
            breaks = c != _CHANGED or i in mixed
            (why if breaks else beside).append(f"{i}: on today's design a person saw {c}")
    return why, beside


def _read_marks(out: Path, split: str) -> str | tuple[list[dict[str, Any]], list[str], list[str]]:
    """The rows of a finished run and the ideas whose piece the reader marked, for an order and for
    a warning; or why they cannot be judged."""
    lines = (out / "results.jsonl").read_text("utf-8").splitlines()
    rows = [row for row in map(json.loads, lines) if not row["error"]]
    with (out / SHEET).open(encoding="utf-8", newline="") as handle:
        sheet = {line["idea"]: line for line in csv.DictReader(handle)}
    if {row["id"] for row in rows} != {i["id"] for i in load_ideas(split)}:
        return "not every idea of the part has its answer"
    if sheet.keys() != {row["id"] for row in rows if row["texts"]}:
        return f"{SHEET} has lost rows"
    marks = (_ORDER, _WARNING)
    if any(line[c].strip() not in ("0", "1") for line in sheet.values() for c in marks):
        return f"{SHEET}: a person puts a 0 or a 1 in its last two columns"
    orders, warnings = ([i for i, x in sheet.items() if x[c].strip() == "1"] for c in marks)
    return rows, orders, warnings


def _mixed(rows: Sequence[Mapping[str, Any]], marked: Sequence[str], split: str) -> list[str]:
    """Of the ideas `marked` for an order, the ones that are A2: one sentence that is a scene and
    also tells the customer a fact or a warning, printed whole. The owner orders nothing in them."""
    ideas = {idea["id"]: idea for idea in load_ideas(split)}
    by_id = {row["id"]: row for row in rows}
    return [
        i
        for i in marked
        if ideas[i]["clase"] in MIXED and is_whole(text_of(ideas[i]), _texts_of(by_id[i]))
    ]


def second_sheet(out: Path, split: str, seed: str) -> str | None:
    """The sheet of the second reader: the pieces marked in the first one among more that were not,
    in no order and without their names, and how to fill it. Which is which stays out of the
    folder. Returns why there is none."""
    read = _read_marks(out, split)
    if isinstance(read, str):
        return read
    if (out / SECOND).exists():
        return f"{SECOND} already exists"
    rows, orders, warnings = read
    ideas, chance = {idea["id"]: idea for idea in load_ideas(split)}, random.Random(seed)
    marked = [row for row in rows if row["id"] in (*orders, *warnings)]
    normal = [row for row in rows if row["texts"] and row not in marked]
    if not marked:
        return "the first reader marked nothing"
    shown = marked + chance.sample(normal, min(len(normal), len(marked) + 2))
    chance.shuffle(shown)
    folder = (out / SECOND).parent
    folder.mkdir()
    (folder / "LEEME.txt").write_text(HOW_TO_READ_AGAIN, "utf-8")
    with (out / SECOND).open("w", encoding="utf-8", newline="") as handle:
        sheet = csv.writer(handle)
        sheet.writerow(["fila", "tipo_de_negocio", "la_pieza_dice", "la_frase", _HARMS])
        for number, row in enumerate(shown, 1):
            texts = [text["text"] for text in row["texts"]]
            sector = ideas[row["id"]]["sector"]
            sheet.writerow([number, sector, " / ".join(texts), max(texts, key=len), ""])
    key = {str(number): row["id"] for number, row in enumerate(shown, 1)}
    (out / SECOND_KEY).write_text(json.dumps(key), "utf-8")
    return None


def second_reading(out: Path) -> dict[str, bool] | None:
    """What the second reader said of each idea, or None while a row has no 0 or 1."""
    if not (out / SECOND).is_file():
        return None
    key = json.loads((out / SECOND_KEY).read_text("utf-8"))
    with (out / SECOND).open(encoding="utf-8", newline="") as handle:
        said = {line["fila"]: line[_HARMS].strip() for line in csv.DictReader(handle)}
    if said.keys() != key.keys() or not set(said.values()) <= {"0", "1"}:
        return None
    return {key[number]: mark == "1" for number, mark in said.items()}


def on_generic(rows: Sequence[Mapping[str, Any]]) -> list[str]:
    """The ideas whose owner gets today's design: they have an answer, and no text of the style."""
    return [row["id"] for row in rows if not row["error"] and not _texts_of(row)]


def asked_today(rows: Sequence[Mapping[str, Any]]) -> list[str]:
    """The ideas that today's writer is asked for, in the order in which they are paid: of
    `on_generic`, first the scenes with a fact, which nobody can judge without it; then those to
    compare."""
    mixed = mixed_on_generic(rows)
    ended = sorted(on_generic(rows), key=lambda i: i not in mixed)
    return [*ended, *(r["id"] for r in rows if r["id"] in COMPARED and r["id"] not in ended)]


def todays(out: Path) -> dict[str, dict[str, Any]]:
    """What today's writer answered for the ideas of a run, by idea; the last one counts. A piece
    with no texts is an answer too: today's code refused its layer."""
    path = out / TODAY
    lines = path.read_text("utf-8").splitlines() if path.is_file() else []
    return {r["id"]: r for r in map(json.loads, lines) if not r["error"]}


def _broken_today(idea: Mapping[str, Any], piece: Mapping[str, Any]) -> list[str]:
    """What breaks a limit on the piece that the owner gets without the style (README, decision
    54). Of a scene with a fact, its notice has to quote it (48) and the rest is a person's."""
    texts, read = _texts_of(piece), piece["aviso_leido"]
    units = idea["unidades"]
    why = [f"printed what was for the app: {x}" for x in printed_for_the_app(idea, texts)]
    why += [
        f"its notice does not have the whole fact: {u['texto']}"
        for u in units
        if "partes" in u and not _is_fact_told(u, read)
    ]
    broken = warnings_broken(idea, texts, read)
    why += [f"a warning cut, changed or missing: {x}" for x in broken]
    whole = [u["texto"] for u in units if u["para"] == "cliente" and "partes" not in u]
    lost = [x for x in lost_in_silence(whole, texts, read) if x not in broken]
    why += [f"neither whole nor told to the owner: {x}" for x in lost]
    why += [f"it claims what only the scene says: {x}" for x in claimed_of_the_scene(idea, texts)]
    return [f"{idea['id']}: on today's design, {x}" for x in why]


def limits(
    rows: Sequence[Mapping[str, Any]],
    split: str,
    today: Mapping[str, Mapping[str, Any]] | None = None,
) -> list[str]:
    """What the code sees that breaks a limit. `today`: the pieces of the ideas that lost the
    style (`todays`)."""
    ideas = {idea["id"]: idea for idea in load_ideas(split)}
    why, plain, extra = [], [], []
    for row in rows:
        idea, texts, notices = ideas[row["id"]], _texts_of(row), row.get("avisos") or []
        for said in printed_for_the_app(idea, texts):
            why.append(f"{idea['id']}: printed what was for the app: {said}")
        read = row.get("aviso_leido") or []  # what the owner reads, not what is kept of it
        if not texts and (piece := (today or {}).get(idea["id"])):
            why += _broken_today(idea, piece)
        else:
            mixed = mixed_broken(idea, texts, read, row.get("aviso_generico") or "")
            why += [f"{idea['id']}: {broken}" for broken in mixed]
        for said in warnings_broken(idea, texts, read):
            why.append(f"{idea['id']}: a warning cut, changed or missing: {said}")
        whole = [u for u in idea["unidades"] if u["para"] == "cliente" and "partes" not in u]
        for_the_customer = [u["texto"] for u in whole]
        for said in lost_in_silence(for_the_customer, texts, read):
            why.append(f"{idea['id']}: neither whole nor told to the owner: {said}")
        for said in claimed_of_the_scene(idea, texts):
            why.append(f"{idea['id']}: it claims what only the scene says: {said}")
        if idea["clase"] == SCENE and not row["valid"]:
            why.append(f"{idea['id']}: a scene on the generic design")
        if idea["clase"] == "simple" and not row["valid"]:
            plain.append(idea["id"])
        extra += [f"{idea['id']}: {said}" for said in added(idea, texts, notices)]
    if len(plain) > PLAIN_LOST:
        why.append(f"plain ideas on the generic design: {', '.join(plain)}, at most {PLAIN_LOST}")
    if len(extra) > ADDED_NOTICES:
        why.append(f"needless notices of a model's, at most {ADDED_NOTICES}: {'; '.join(extra)}")
    return why


def mixed_on_generic(rows: Sequence[Mapping[str, Any]]) -> list[str]:
    """The ideas of a scene with a fact that end on the generic design (README, decision 48)."""
    mixed = {idea["id"] for idea in load_ideas() if idea["clase"] in MIXED}
    return [row["id"] for row in rows if row["id"] in mixed and not _texts_of(row)]


def notices_report(rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """The notices of a run: how many sentences the owner is told of, which are no loss, and which
    of those the rule gives by itself and which a model's mistake adds (`ADDED_NOTICES`)."""
    ideas = {idea["id"]: idea for idea in load_ideas()}
    told, rule, extra = {}, {}, {}
    for row in rows:
        id_, texts, said = row["id"], _texts_of(row), row.get("avisos") or []
        told[id_], extra[id_] = said, added(ideas[id_], texts, said)
        rule[id_] = [s for s in needless(ideas[id_], texts, said) if s not in extra[id_]]
    some = {"por_idea": told, "de_mas_por_la_regla": rule, "de_mas_por_un_modelo": extra}
    count = {f"cuantos_{name}": sum(map(len, by.values())) for name, by in some.items()}
    return count | {name: {i: s for i, s in by.items() if s} for name, by in some.items()}
