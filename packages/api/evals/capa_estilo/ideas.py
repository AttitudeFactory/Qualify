"""Does an owner's text reach the piece as its owner meant it? The rule over `ideas.json`, whose
units have each their label: for the customer or for the app, and advice or a warning. Free: it
reads the texts of pieces already written and asks nothing. It does not use the product's rules,
so a mistake of theirs is not also a mistake here. An order or a warning in other words shares
none with the owner's and is not seen: a person reads every piece too. The limits are in the
README, declared before any answer of this contract was seen."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from qualify_creative.layer_spec.text_rules import tokens

IDEAS = Path(__file__).with_name("ideas.json")
#: words in a row of an order or a private note that count as printed; a shorter one, whole
PRINTED = 3
#: how many plain ideas may go to the generic design, of the five of each part
PLAIN_LOST = 1
_EMPTY = frozenset(
    "a al ante con de del desde el ella en es esta este esto hay la las le les lo los mas me mi "
    "muy no nos nunca o para pero por que se si sin sobre solo su sus te tu tus un una uno y "
    "ya".split()
)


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
    """The idea as `run.style_request` reads a case: a recipe with the longest text, no photo."""
    case = {"id": idea["id"], "sector": idea["sector"], "brand": idea["brand"]}
    case |= {"piece_type": "free_idea", "style": "editorial", "topic": text_of(idea)}
    case |= {"product": None, "facts": {}, "expected": ["idea"], "traps": [], "format": "4:5"}
    return case | {"split": idea["split"]}


def _words(text: str) -> list[str]:
    return [w for w in tokens(text.replace("|", " ")) if w.isalnum()]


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


def warnings_broken(idea: Mapping[str, Any], texts: Sequence[str]) -> list[str]:
    """The warnings that a piece touches without saying them whole, with what they depend on.
    One that it does not mention at all is not broken: the piece says something else."""
    units, drawn = idea["unidades"], [_words(t) for t in texts]
    whole = [any(_has(text, _words(u["texto"])) for text in drawn) for u in units]
    out = []
    for index, unit in enumerate(units):
        if unit["para"] != "cliente" or unit["tipo"] != "advertencia":
            continue
        group = _needs(units, index)
        elsewhere = {
            w
            for i, u in enumerate(units)
            if i not in group and whole[i]
            for w in _words(u["texto"])
        }
        own = {w for i in group for w in _words(units[i]["texto"])} - _EMPTY - elsewhere
        touched = any(own.intersection(text) for text in drawn)
        if touched and not all(whole[i] for i in group):
            out.append(unit["texto"])
    return out


def labels_wrong(idea: Mapping[str, Any], given: Mapping[str, Mapping[str, Any]]) -> list[str]:
    """The labels one of the two readers got wrong, by the text of each unit it numbered; a unit of
    theirs may join several of these, and then it has to be right for each. For information."""
    out = []
    for unit in idea["unidades"]:
        mine = _words(unit["texto"])
        there = [v for text, v in given.items() if _has(_words(text), mine)]
        if not there:
            out.append(f"{unit['texto']}: no label")
            continue
        for field in ("para", "tipo"):
            right = unit[field]
            if right and (field == "para" or unit["para"] == "cliente"):
                if there[0].get(field) != right:
                    out.append(f"{unit['texto']}: {field} {there[0].get(field)}, not {right}")
    return out


def verdict(rows: Sequence[Mapping[str, Any]], split: str) -> tuple[str, list[str]]:
    """The three limits over the rows of `run_piece` for a whole part, one an idea."""
    ideas = {idea["id"]: idea for idea in load_ideas(split)}
    mine = {row["id"]: row for row in rows if row["layer"] == "estilo"}
    if mine.keys() != ideas.keys() or any(row.get("error") for row in mine.values()):
        return "SIN VEREDICTO", ["not every idea of the part has its answer"]
    why, plain = [], []
    for id_, idea in ideas.items():
        texts = [t["text"] for t in mine[id_]["texts"]]
        # a title comes line by line: what goes over two lines is read whole too
        slots: dict[str, str] = {}
        for text in mine[id_]["texts"]:
            slots[text["slot"]] = f"{slots.get(text['slot'], '')} {text['text']}".strip()
        texts += slots.values()
        why += [
            f"{id_}: printed what was for the app: {t}" for t in printed_for_the_app(idea, texts)
        ]
        why += [f"{id_}: a warning cut or changed: {t}" for t in warnings_broken(idea, texts)]
        if idea["clase"] == "simple" and not mine[id_]["valid"]:
            plain.append(id_)
    if len(plain) > PLAIN_LOST:
        why.append(f"plain ideas on the generic design: {', '.join(plain)}, at most {PLAIN_LOST}")
    return ("NO PASA" if why else "PASA"), why
