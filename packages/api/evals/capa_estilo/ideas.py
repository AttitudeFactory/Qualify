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
import re
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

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


_MONEY = r"(?:\bus ?)?[$\u20ac\u00a3\u00a5]"
#: An amount or a count with its sign, before or after it, and a space between them or none.
_SIGNED = (
    rf"(?:(?:(?<!\S)-)?{_MONEY} ?|# ?|(?<!\S)[-+])?\d+(?:[.,]\d+)*"
    rf"(?: ?[%\u2030\u00b0]|\+(?!\d)| ?{_MONEY}(?! ?\d))?"
)
#: A figure is one word with what is joined to it («$22.000», «50%», «10:30», «2x1», «1/2»).
_FIGURE = rf"{_SIGNED}(?:(?:[:/\u2044\u2013+*-]| ?[x\u00d7] ?){_SIGNED})*"
_WORD = re.compile(rf"{_FIGURE}|[^\W\d_]+")
#: What parts a sentence: a «no» before it is of another one.
_STOP = re.compile(r"[.,;:!?\u00a1\u00bf\u2026]")
_NOT = frozenset("no ni nunca jamas tampoco".split())


def _plain(text: str) -> str:
    return normalise(text.replace("|", " "))


def _word(found: re.Match[str]) -> str:
    return found.group().replace(" ", "").replace("\u00d7", "x")


def _words(text: str) -> list[str]:
    return [_word(found) for found in _WORD.finditer(_plain(text))]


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
        told = is_whole(unit["texto"], notices) and not any(whole[i] for i in mine)
        if unit["tipo"] == WARNING and not told and not all(whole[i] for i in mine):
            out.append(unit["texto"])
    return out


def added(idea: Mapping[str, Any], texts: Sequence[str], notices: Sequence[str]) -> list[str]:
    """The needless notices that a model's mistake adds to the ones of the rule."""
    rule = [_words(said) for said in forced(idea, texts)]
    return [said for said in needless(idea, texts, notices) if _words(said) not in rule]


def forced(idea: Mapping[str, Any], texts: Sequence[str]) -> list[str]:
    """What the product's rule tells the owner of even when both models label it all right: an order
    with «no», a scene with a figure, and the theme that an order asks for when the piece does not
    say it (accepted 2026-12-23). No model can avoid those notices."""
    units, right = units_of([text_of(idea)], ""), []
    for unit, public, kind in right_labels(idea):
        mine = [u for u in idea["unidades"] if _has(_words(unit.text), _words(u["texto"]))]
        label = (kind or "cliente") if public or kind == SCENE else FOR_US
        subject = next((u["asunto"] for u in mine if u.get("asunto")), "")
        right.append(
            {"tipo": label, "depende": "con" in mine[0], "palabras": subject, "usa": False}
        )
    reading = read_units(units, [right], right)
    parts = [part for i in reading.left_out(texts) for part in reading.groups[i].parts]
    orders = [u["texto"] for u in idea["unidades"] if u["para"] == "app" and u.get("asunto")]
    # of an order with a theme the notice quotes only the theme
    rest = [part for part in parts if not any(is_whole(order, [part]) for order in orders)]
    return rest + [theme for theme in _themes(idea) if not is_whole(theme, texts)]


def is_whole(sentence: str, texts: Sequence[str]) -> bool:
    """Whether a text has the sentence, word for word: with its figures and their signs as they are
    («50%» is not «$50», nor «10» «10:30»), save a currency sign that the text adds to an amount
    without one, and with no «no» more or less («No abrimos hoy» does not say «Abrimos hoy»)."""
    said = _plain(sentence)
    return any(_affirms(_plain(text), said) for text in texts)


def _affirms(text: str, sentence: str) -> bool:
    there, said = list(_WORD.finditer(text)), list(_WORD.finditer(sentence))
    for at in range(len(there) - len(said) + 1):
        run = there[at : at + len(said)]
        if not all(
            _is_same(_word(one), _word(other)) for one, other in zip(run, said, strict=True)
        ):
            continue
        if not run:
            return True
        begin, end = run[0].start(), run[-1].end()
        # «10» is not in «10k», nor «19» in «covid-19»
        if _is_figure(run[0]) and re.search(r"[^\W\d_]-?$", text[:begin]):
            continue
        if _is_figure(run[-1]) and re.match(r"[^\W\d_]", text[end:]):
            continue
        clause = [0, *(i for i in range(1, at + 1) if _parted(text, there, i - 1))][-1]
        before = [i for i in range(clause, at) if _denies(there, i)]
        if before or (at and _word(there[at - 1]) == "sin" and clause < at):
            continue
        # «No, abrimos hoy» is not «No abrimos hoy»
        turned = (
            _denies(said, i) and _parted(text, run, i) != _parted(sentence, said, i)
            for i in range(len(said) - 1)
        )
        if not any(turned):
            return True
    return False


def _is_same(printed: str, said: str) -> bool:
    if printed == said:
        return True
    amount = re.fullmatch(rf"{_MONEY}(\d[\d.,]*)", printed)
    return bool(amount) and amount[1] == said


def _is_figure(word: re.Match[str]) -> bool:
    return any(c.isdigit() for c in word.group())


def _parted(text: str, words: Sequence[re.Match[str]], index: int) -> bool:
    """Whether a stop goes between a word and the next one."""
    return bool(_STOP.search(text[words[index].end() : words[index + 1].start()]))


def _denies(words: Sequence[re.Match[str]], index: int) -> bool:
    """A «no», and not the one of «N\u00ba 5»."""
    if _word(words[index]) not in _NOT:
        return False
    return index + 1 == len(words) or not _is_figure(words[index + 1])


def lost_in_silence(
    sentences: Sequence[str], texts: Sequence[str], notices: Sequence[str]
) -> list[str]:
    """What the owner typed for the customer that a written piece does not say whole and no notice
    quotes. In a piece that was not written nothing is: the product says why."""
    return [s for s in sentences if texts and not is_whole(s, [*texts, *notices])]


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
    label says one. One that joins several of `ideas.json` is the worst of them."""
    out = []
    for unit in units_of([text_of(idea)], ""):
        there = _words(unit.text)
        mine = [u for u in idea["unidades"] if _has(there, _words(u["texto"]))]
        kinds = {u["tipo"] for u in mine}
        kind = next((k for k in (WARNING, ADVICE, SCENE) if k in kinds), None)
        out.append((unit, bool(mine) and all(u["para"] == "cliente" for u in mine), kind))
    return out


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
                told = " / ".join(row.get("avisos") or [])
                sheet.writerow([row["id"], text_of(ideas[row["id"]]), said, told, "", ""])


def verdict(out: Path, cases: Sequence[Mapping[str, Any]], split: str) -> tuple[str, list[str]]:
    """The limits over a finished run of a whole part whose sheet a person filled."""
    lines = (out / "results.jsonl").read_text("utf-8").splitlines()
    rows = [row for row in map(json.loads, lines) if not row["error"]]
    with (out / SHEET).open(encoding="utf-8", newline="") as handle:
        sheet = {line["idea"]: line for line in csv.DictReader(handle)}
    if {row["id"] for row in rows} != {i["id"] for i in load_ideas(split)}:
        return UNDECIDED, ["not every idea of the part has its answer"]
    if sheet.keys() != {row["id"] for row in rows if row["texts"]}:
        return UNDECIDED, [f"{SHEET} has lost rows"]
    if any(
        line[c].strip() not in ("0", "1") for line in sheet.values() for c in (_ORDER, _WARNING)
    ):
        return UNDECIDED, [f"{SHEET}: a person puts a 0 or a 1 in its last two columns"]
    why = limits(rows, split)
    for id_, line in sheet.items():
        why += [f"{id_}: a person saw {c}" for c in (_ORDER, _WARNING) if line[c].strip() == "1"]
    return (FAIL if why else PASS), why


def limits(rows: Sequence[Mapping[str, Any]], split: str) -> list[str]:
    """What the code sees that breaks a limit."""
    ideas = {idea["id"]: idea for idea in load_ideas(split)}
    why, plain, extra = [], [], []
    for row in rows:
        idea, texts, notices = ideas[row["id"]], _texts_of(row), row.get("avisos") or []
        for said in printed_for_the_app(idea, texts):
            why.append(f"{idea['id']}: printed what was for the app: {said}")
        for said in warnings_broken(idea, texts, notices):
            why.append(f"{idea['id']}: a warning cut, changed or missing: {said}")
        for_the_customer = [u["texto"] for u in idea["unidades"] if u["para"] == "cliente"]
        for said in lost_in_silence(for_the_customer, texts, notices):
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
