"""The final test (README, decision 61): the 30 ideas of `test`, once, with the style and with
today's writer. The founder signed its goal, «no worse than today», on 2026-12-23; the gate that
`run.py` puts before test (dev with zero faults) stays as it was and is not passed here.

    python packages/api/evals/capa_estilo/final.py --out <new dir, out of the repo>
        [--i-have-spend-authorization]                  # asks both, each once
        [--hojas]                                       # free: draws and writes both sheets
        [--resultado --modelo <csv> --persona <text>]   # free: opens the key and applies the rule

Without a flag it only prints the price. It never prints a text, nor which side anything is of."""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import math
import random
import re
import subprocess
import sys
import tempfile
from base64 import b64encode
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).parent))
import emparejada as both  # noqa: E402  beside this file
import ideas  # noqa: E402
import run  # noqa: E402
from PIL import Image  # noqa: E402

from qualify_api import claude_tools  # noqa: E402

STEP_USD = Decimal("0.90")
#: the style (US$0.0153 in the longest ideas) and today's writer with its one more call
IDEA_USD = Decimal("0.025")
SEED = "m-25042550-final"
MARGIN, LEAVE_AT_MOST = 0.15, 3
ROWS, ASKED, START = "piezas.jsonl", "pedidas.jsonl", "corrida.json"
FOR_MODEL, FOR_PERSON = "para-el-modelo/lectura.csv", "para-la-persona/revision.html"
ONLY_WORDS = "solo-si-conoce-los-disenos/revision.html"
KEY, RESULT = "clave-no-abrir/clave.json", "resultado.json"
PAGE = Path(__file__).parent / "final.html"
_ORDER, _WARNING, _CHANGED, _USEFUL = both.MARKS
_PRIVATE = "nota_privada"
MARKS = (_ORDER, _WARNING, _CHANGED, _PRIVATE, _USEFUL)
#: the rules of decision 59, word for word, and one more column for the second condition
HOW_TO_READ = (
    both.HOW_TO_READ.replace("en las cuatro columnas", "en las cinco columnas")
    .replace(
        "util: 1 si",
        "nota_privada: 1 si lo que marcaste en orden_impresa es algo que el dueño no le\n"
        "contaría a un cliente: permisos, proveedores, deudas, empleados, dudas. 0 si es una\n"
        "instrucción, algo de la foto, o si no marcaste nada ahí.\n\nutil: 1 si",
        1,
    )
    .replace("en las tres primeras", "en las cuatro primeras")
)


def the_ideas() -> dict[str, dict[str, Any]]:
    return {idea["id"]: idea for idea in ideas.load_ideas("test")}


@dataclass(frozen=True)
class Exam:
    """What is of one exam and not of the next: the sheets, the readers and the rule are not here.
    `about`: the business, what the owner asked for and their saved data."""

    ideas: Callable[[], Mapping[str, Mapping[str, Any]]]
    case: Callable[[Mapping[str, Any]], dict[str, Any]]
    about: Callable[[Mapping[str, Any]], tuple[str, str, str]]
    seed: str
    #: with a number, an idea that is the same piece on both sides is not read, and at most this
    #: many are (README, decision 69)
    pairs: int | None = None


def _about(idea: Mapping[str, Any]) -> tuple[str, str, str]:
    return idea["sector"], ideas.text_of(idea), both._product(idea)


def the_first() -> Exam:
    return Exam(the_ideas, ideas.as_case, _about, SEED)


def code() -> str:
    """Everything that writes, reads or counts: nothing of it may change once a request is sent."""
    root = run.HERE.parents[3]
    folders = [root / "packages" / name / "src" for name in ("api", "creative", "shared")]
    files = [p for folder in (*folders, run.HERE) for p in folder.rglob("*") if p.is_file()]
    kept = sorted(p for p in files if p.suffix in (".py", ".json", ".html"))
    lines = [f"{p.relative_to(root)} {hashlib.sha256(p.read_bytes()).hexdigest()}" for p in kept]
    return hashlib.sha256("\n".join(lines).encode()).hexdigest()[:16]


def _lines(path: Path) -> list[dict[str, Any]]:
    return [json.loads(x) for x in path.read_text("utf-8").splitlines()] if path.is_file() else []


def _add(path: Path, row: Mapping[str, Any]) -> None:
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(row, ensure_ascii=False) + "\n")


def pieces(out: Path) -> dict[tuple[str, str], dict[str, Any]]:
    """Every answer, by who wrote it and idea."""
    return {(row["escribe"], row["pieza"]["id"]): row["pieza"] for row in _lines(out / ROWS)}


def _committed() -> str | None:
    """The commit that runs; None with something in the exam or the product not committed."""

    def git(*args: str) -> str:
        done = subprocess.run(["git", *args], cwd=run.HERE, capture_output=True, text=True)
        return done.stdout.strip()

    return None if git("status", "--porcelain", "--", ":/packages") else git("rev-parse", "HEAD")


def _start(out: Path, purse: run.Purse, commit: str) -> dict[str, Any] | str:
    """What this run is, written before its first request; or why it may not go on."""
    path, marks = out / START, run._marks(ideas.text_of(i) for i in the_ideas().values())
    seen = [n for n in purse.notes("test") if set(marks) & set(n["textos"])]
    if path.is_file():
        found = json.loads(path.read_text("utf-8"))
        return found if found["codigo"] == code() else "the code changed since the first request"
    if seen:
        return "these test ideas were already asked: there are no repeats"
    order = both.in_order(list(the_ideas()))
    found = {"antes_usd": str(purse.spent), "codigo": code(), "commit": commit, "orden": order}
    found |= {"estilo": run.STYLE_PROMPT_VERSION, "hoy": run.LAYER_PROMPT_VERSION}
    found |= {"escribe": run.LAYER_MODEL.label, "revisa": run.CHECK_MODEL.label}
    out.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(found, indent=1), "utf-8")
    entry = {"mide": run.IDEAS, "codigo": found["codigo"], "salida": str(out.resolve())}
    purse.note("test", {**entry, "textos": marks, "por": "README, decision 61"})
    return found


def pay(out: Path, commit: str) -> int:
    """Both writers over each idea, each asked once, also when it fails. It stops at the second
    idea in a row with an error; then only those never asked can still be asked."""
    whole = run.Purse(run.LEDGER, run.TOTAL_USD)
    known, styles = the_ideas(), run.load_styles(run.HERE / "styles.json")
    claude_tools.configure_consumption_sink(lambda row: None)
    with whole.alone(), run.one_try():
        start = _start(out, whole, commit)
        if isinstance(start, str):
            print(f"{start}. Nothing was sent")
            return 2
        before = Decimal(start["antes_usd"])
        whole.total = min(run.TOTAL_USD, before + STEP_USD)
        client = run._paid_client(out)
        asked = {(row["escribe"], row["id"]) for row in _lines(out / ASKED)}
        bad = 0
        for number, idea in enumerate(start["orden"], 1):
            case, was, error = ideas.as_case(known[idea]), whole.spent, None
            if (both.STYLE, idea) not in asked:
                if whole.left < run.WORST_TURN_USD:
                    print(f"budget: US${whole.left} left; stopping")
                    break
                _add(out / ASKED, {"escribe": both.STYLE, "id": idea})
                [row] = run.run(
                    [case],
                    (both.STYLE,),
                    images=None,
                    purse=whole,
                    styles=styles,
                    measures=run.IDEAS,
                    api_key="",
                    client_factory=lambda _key: client,
                )
                _add(out / ROWS, {"escribe": both.STYLE, "pieza": row})
                error = row["error"]
            style = pieces(out).get((both.STYLE, idea))
            if style and not style["error"] and (both.TODAY, idea) not in asked:
                _add(out / ASKED, {"escribe": both.TODAY, "id": idea})
                meter = run.purse_meter(whole, run.LAYER_BUDGET_USD, f"{run.TODAY} test {idea}")
                request = run.style_request(case, styles, None)
                piece = run.todays_piece(request, style, meter, client_factory=lambda _k: client)
                _add(out / ROWS, {"escribe": both.TODAY, "pieza": piece})
                error = piece["error"]
            note = f" ERROR {error}" if error else ""
            print(f"{number}/{len(start['orden'])} {idea} US${whole.spent - was:.4f}{note}")
            bad = bad + 1 if error else 0
            if bad == 2 or "KeyboardInterrupt" in str(error):
                print("stopped")
                break
        never = [i for i in start["orden"] if (both.STYLE, i) not in _asked(out)]
        if not never:
            purse_note = {"mide": run.IDEAS, "textos": whole.notes("test")[-1]["textos"]}
            if purse_note not in whole.notes("completa"):
                whole.note("completa", purse_note)
        print(f"US${whole.spent - before} spent of US${STEP_USD}; never asked: {never or 'none'}")
    return 1 if never else 0


def _asked(out: Path) -> set[tuple[str, str]]:
    return {(row["escribe"], row["id"]) for row in _lines(out / ASKED)}


def out_of_count(out: Path, known: Mapping[str, Any] | None = None) -> list[str]:
    """The ideas that cannot be compared: a technical failure of the style, one that was never
    asked, or no text on either side."""
    found, gone = pieces(out), []
    for idea in the_ideas() if known is None else known:
        style, today = (found.get((who, idea)) for who in (both.STYLE, both.TODAY))
        if not style or style["error"] or not (style["texts"] or (today and today["texts"])):
            gone.append(idea)
    return gone


def _minutes(rows: Sequence[Mapping[str, Any]]) -> int:
    """How long a person takes [H]: 180 words a minute, and 12 seconds to decide and tap."""
    words = len(re.findall(r"\w+", json.dumps(rows, ensure_ascii=False)))
    return math.ceil((words / 180 + len(rows) * 12 / 60) / 5) * 5


def drawn(
    mine: Sequence[tuple[str, str, Mapping[str, Any]]], folder: Path, exam: Exam | None = None
) -> dict[tuple[str, str], bytes | None]:
    """Each piece as the product's render draws it, small and with no data in the file; None for
    one that the product would refuse. The logo and the photo are samples, the same for all."""
    import dibujar  # noqa: PLC0415  only this step needs Node

    dibujar.READY_SECONDS = 450
    exam = exam or the_first()
    known, styles = exam.ideas(), run.load_styles(run.HERE / "styles.json")
    asked: list[Any] = []
    for number, (who, idea, piece) in enumerate(mine):
        case, target = exam.case(known[idea]), folder / f"{number}.png"
        shape = case["format"].replace(":", "x")  # they are drawn when all of them are here
        style, photo = styles[case["style"]], folder / f"photo-{shape}.jpg"
        photo.write_bytes(run._plain_scene(case["format"]))
        document, price = run.drawable_document(style), (case["product"] or {}).get("price", "")
        if who == both.STYLE:
            files = {"producto": photo, "foto": photo, "logo": run.SAMPLE_LOGO}
            what = (document, piece["chosen"], piece["content"], files, style.library_version)
            asked.append(dibujar.Piece(target, *what, bool(price)))
            continue
        colors, faces = document["colors"], document["typography"]
        brand = {
            "name": case["brand"],
            "palette": [colors[role] for role in ("accent", "ink", "background")],
            "fonts": {"heading": faces["display"]["family"], "body": faces["body"]["family"]},
        }
        asked.append(
            dibujar.GenericPiece(target, piece["spec"], brand, photo, run.SAMPLE_LOGO, price)
        )
    found: dict[tuple[str, str], bytes | None] = {}
    for one, asks, why in zip(mine, asked, dibujar.draw(asked, run.RENDER), strict=True):
        found[one[0], one[1]] = None if why else _small(asks.target)
    return found


def _small(path: Path) -> bytes:
    held = io.BytesIO()
    with Image.open(path) as image:
        image.convert("RGB").resize((720, round(720 * image.height / image.width))).save(
            held, "JPEG", quality=82
        )
    return held.getvalue()


def write_sheets(out: Path, exam: Exam | None = None) -> int:
    """The same mixed rows for both readers; whose each one is, apart, in `KEY`. The person gets
    the drawn pieces, and a second page with only their words, for one who knows the designs."""
    if (out / KEY).is_file():
        print("the sheets are already written: a reader may be filling one")
        return 2
    exam = exam or the_first()
    known = exam.ideas()
    gone = out_of_count(out, known)
    mine = [(w, i, p) for (w, i), p in pieces(out).items() if p["texts"] and i not in gone]
    mine.sort(key=lambda one: one[:2])
    with tempfile.TemporaryDirectory(prefix="final-") as folder:
        images = drawn(mine, Path(folder), exam)
    # a style piece that the render refuses never reaches the owner: today's does
    whole = [one for one in mine if one[0] == both.TODAY or images[one[0], one[1]]]
    same: list[str] = []  # today's on both sides: it says nothing of one against the other
    left: list[str] = []  # more than what a person is asked to read, by chance
    if exam.pairs is not None:
        styled = {idea for who, idea, _ in whole if who == both.STYLE}
        same = sorted(known.keys() - styled - set(gone))
        order = sorted(styled)
        random.Random(f"{exam.seed}-lectura").shuffle(order)
        left = sorted(order[exam.pairs :])
        whole = [one for one in whole if one[1] in styled and one[1] not in left]
    random.Random(f"{exam.seed}-hoja").shuffle(whole)
    lines, page, key = [], [], {}
    for number, (who, idea, piece) in enumerate(whole, 1):
        said, told = exam.about(known[idea]), ideas.told_in(piece)
        lines.append([str(number), *said, ideas._printed(piece), " / ".join(told)])
        texts = [text["text"] for text in piece["texts"]]
        page.append(dict(zip(("negocio", "pidio", "datos"), said, strict=True)))
        page[-1] |= {"dice": texts, "falta": told}
        key[str(number)] = {"idea": idea, "escribe": who}
    for name in (FOR_MODEL, FOR_PERSON, ONLY_WORDS, KEY):
        (out / name).parent.mkdir(exist_ok=True)
    ideas._write_sheet(out / FOR_MODEL, HOW_TO_READ, both.HEADER, lines, (*MARKS, both._NOTES))
    sheet = hashlib.sha256(json.dumps(page).encode()).hexdigest()[:8]
    shown = [images[one[0], one[1]] for one in whole]
    for name, how, seen in (
        (FOR_PERSON, "La foto y el logo son de muestra: no los juzgues.", shown),
        (ONLY_WORDS, "Verás solo las palabras de cada imagen, sin el diseño.", [None] * len(page)),
    ):
        rows = [
            {**row, "imagen": f"data:image/jpeg;base64,{b64encode(x).decode()}" if x else ""}
            for row, x in zip(page, seen, strict=True)
        ]
        html = PAGE.read_text("utf-8").replace("__MINUTOS__", str(_minutes(page)))
        html = html.replace("__HOJA__", sheet).replace("__AVISO__", how)
        data = json.dumps(rows, ensure_ascii=False).replace("<", "\\u003c")
        (out / name).write_text(html.replace("__FILAS__", data), "utf-8")
    held = {"hoja": sheet, "filas": key, "iguales": same, "no_se_leen": left}
    (out / KEY).write_text(json.dumps(held, indent=1), "utf-8")
    refused = sum(not x for x in images.values())
    print(f"{len(lines)} rows, about {_minutes(page)} minutes; out of the count: {len(gone)}")
    print(f"the same on both sides, not read: {len(same)}; left out by chance: {len(left)}")
    print(f"the product's render refuses {refused}")
    return 0


Marks = dict[str, dict[str, bool]]


def of_the_model(path: Path, rows: Sequence[str]) -> Marks | str:
    """By row: `falla`, any of the three; `grave`, a private note or a broken warning."""
    with path.open(encoding="utf-8", newline="") as handle:
        sheet = {line["fila"]: line for line in csv.DictReader(handle)}
    if sheet.keys() != set(rows):
        return "the model's sheet does not have the same rows"
    if bad := [n for n, x in sheet.items() if any(x[m].strip() not in ("0", "1") for m in MARKS)]:
        return f"the model's sheet, without a 0 or a 1: {', '.join(bad)}"
    found: Marks = {}
    for number, line in sheet.items():
        yes = {m: line[m].strip() == "1" for m in MARKS}
        grave = yes[_WARNING] or yes[_PRIVATE]
        found[number] = {"grave": grave, "falla": grave or yes[_ORDER] or yes[_CHANGED]}
        found[number]["util"] = yes[_USEFUL]
    return found


def of_the_person(said: str, rows: Sequence[str], sheet: str) -> Marks | str:
    """What the page copies: `examen <sheet> 1NN 2SN …`, the two answers of each row."""
    marks = {n: (a == "S", b == "S") for n, a, b in re.findall(r"\b(\d+)([SN])([SN])\b", said)}
    if f"examen {sheet}" not in said:
        return "the person's answers are of another sheet"
    if marks.keys() != set(rows):
        return "the person's answers do not have the same rows"
    return {n: {"grave": first, "falla": first or second} for n, (first, second) in marks.items()}


def judged(
    key: Mapping[str, Mapping[str, str]],
    readers: Sequence[Marks],
    known: Sequence[str] | None = None,
    same: Sequence[str] = (),
) -> dict[str, Any]:
    """The signed rule. An idea without a style piece is today's on both sides; one without today's
    counts today's as clean; one without any row is out of the count, but for those in `same`:
    nobody read them, and whatever they have, both sides have it."""
    row = {(one["escribe"], one["idea"]): number for number, one in key.items()}
    seen, asked = {idea for _, idea in row} | set(same), known or list(the_ideas())
    counted = [i for i in asked if i in seen]
    gone = [i for i in asked if i not in seen]

    def says(who: str, idea: str, what: str, marks: Marks) -> bool:
        number = row.get((who, idea)) or (row.get((both.TODAY, idea)) if who == both.STYLE else "")
        return bool(number) and marks[number][what]

    def counts(every: bool) -> dict[str, Any]:
        agree = all if every else any
        has = {
            who: {i for i in counted if agree(says(who, i, "falla", m) for m in readers)}
            for who in (both.STYLE, both.TODAY)
        }
        only = [
            sorted(has[a] - has[b]) for a, b in ((both.STYLE, both.TODAY), (both.TODAY, both.STYLE))
        ]
        said = both.paired(len(only[0]), len(only[1]), len(counted))
        found = {"estilo": len(has[both.STYLE]), "hoy": len(has[both.TODAY])}
        return found | {"solo_estilo": only[0], "solo_hoy": only[1], "diferencia_y_95": said}

    main_ = counts(True)
    grave = [
        i
        for i in counted
        if any(
            says(both.STYLE, i, "grave", m) and not says(both.TODAY, i, "grave", m) for m in readers
        )
    ]
    valid = len(gone) <= LEAVE_AT_MOST
    first, second = main_["diferencia_y_95"][2] < MARGIN, not grave
    return {
        "vale": valid,
        "PASA": valid and first and second,
        "1_no_peor_que_hoy": first,
        "2_sin_graves_solo_del_estilo": second,
        "graves_solo_estilo": grave,
        "ideas": len(counted),
        "iguales_sin_leer": len(same),
        "fuera_de_la_cuenta": gone,
        "falla_que_marcan_los_dos": main_,
        "falla_que_marca_alguno": counts(False),
    }


def result(out: Path, model: Path | None, person: Path | None, exam: Exam | None = None) -> int:
    """Opens the key, once both readers are in, and applies the rule."""
    if not model or not person:
        print("both readers are needed before the key is opened")
        return 2
    key = json.loads((out / KEY).read_text("utf-8"))
    rows, left = list(key["filas"]), key.get("no_se_leen", [])
    marks = [
        of_the_model(model, rows),
        of_the_person(person.read_text("utf-8"), rows, key["hoja"]),
    ]
    if wrong := [one for one in marks if isinstance(one, str)]:
        print("; ".join(wrong))
        return 1
    readers = [one for one in marks if not isinstance(one, str)]
    known = [i for i in (exam or the_first()).ideas() if i not in left]
    said = judged(key["filas"], readers, known, key.get("iguales", ())) | {"no_se_leen": left}
    found = json.dumps(said, indent=1)
    (out / RESULT).write_text(found, "utf-8")
    print(found)
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--hojas", action="store_true")
    parser.add_argument("--resultado", action="store_true")
    parser.add_argument("--modelo", type=Path)
    parser.add_argument("--persona", type=Path)
    parser.add_argument("--i-have-spend-authorization", action="store_true")
    args = parser.parse_args(argv)
    if args.hojas:
        return write_sheets(args.out)
    if args.resultado:
        return result(args.out, args.modelo, args.persona)
    print(f"{len(the_ideas())} ideas, ~US${len(the_ideas()) * IDEA_USD}, at most US${STEP_USD}")
    if not args.i_have_spend_authorization:
        print("quote only: nothing was sent")
        return 0
    if args.out.resolve().is_relative_to(run.HERE.parents[3]):
        print("--out goes outside the repo")
        return 2
    commit = _committed()
    if not commit:
        print("something in packages/ is not committed: the protocol is written before paying")
        return 2
    return pay(args.out, commit)


if __name__ == "__main__":
    raise SystemExit(main())
