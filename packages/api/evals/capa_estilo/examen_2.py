"""The second final exam (README, decision 69): 30 ideas that nobody has opened, once, the style
against today's design, with the product of ONE commit.

    python packages/api/evals/capa_estilo/examen_2.py --producto <commit>
        --ideas <json> --out <new dir, out of the repo>
        [--i-have-spend-authorization]                  # asks both writers, each once
        [--hojas]                                       # free: draws and writes both sheets
        [--resultado --modelo <csv> --persona <text>]   # free: opens the key and applies the rule

Without a flag it only prints the price: of the ideas, it looks at nothing but their hash. It never
prints one, nor a text, nor which side anything is of. The sheets, the readers and the rule are
those of `final.py`; the product is taken from git into a folder beside `--out` (`mezcladas.py`)."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import random
import subprocess
import sys
from collections.abc import Mapping, Sequence
from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).parent))
import emparejada as both  # noqa: E402  beside this file
import final  # noqa: E402
import ideas  # noqa: E402
import mezcladas  # noqa: E402
import run  # noqa: E402

from qualify_api import claude_tools  # noqa: E402
from qualify_api.creative.image_pipeline import layer_run  # noqa: E402

IDEAS_SHA = "886fc3b9b4b3e3c80152b81394e298c231f45b80d96ea9c60c06937f0a1ef96e"
HOW_MANY = 30
#: at most 56 texts for one person: the style's and today's of each
PAIRS = 28
SEED = "m-25042550-final-2"
#: a stop, not a budget: the dearest piece of each side in the runs below, 30 times
STEP_USD = Decimal("1.20")
#: measured: the style over pieces with their photo (dev, 37) and today's writer (74)
LOW_USD, HIGH_USD = Decimal("0.0182"), Decimal("0.0243")
NOTE = "examen_2"
#: the product reads here what its render can draw
TEMPLATES = "packages/render/templates"
#: all that an idea gives to the product. What else it has (the recipe that it expects, its traps,
#: which part warns or is the photo) is of who wrote it, and nothing here reads it
GIVEN = ("id", "sector", "brand", "topic", "style", "format", "product", "facts")


def the_ideas(path: Path) -> dict[str, dict[str, Any]]:
    held = path.read_bytes()
    if hashlib.sha256(held).hexdigest() != IDEAS_SHA:
        raise SystemExit("these are not the ideas of the protocol. Nothing was sent")
    found = {one["id"]: one for one in json.loads(held)["cases"]}
    if len(found) != HOW_MANY:
        raise SystemExit(f"{len(found)} ideas, not {HOW_MANY}. Nothing was sent")
    return found


def as_case(idea: Mapping[str, Any]) -> dict[str, Any]:
    """Only what the owner gave. The kind of piece is the one the product gives it: it makes no
    `business_info`, whose ideas are free ideas of a business with saved data."""
    case = {key: idea.get(key) for key in GIVEN} | {"split": ideas.NEW}
    case |= {"facts": idea.get("facts") or {}, "expected": [], "traps": []}
    case |= {"escribe_el_dueno": bool(idea.get("escribe_el_dueno")), "piece_type": ""}
    case["piece_type"] = run.PRODUCT_PROMOTION if case["product"] else run.FREE_IDEA
    if case["piece_type"] != layer_run.piece_type(run.brief_of(case), gallery=False):
        raise ValueError("the product gives it another kind of piece")
    return case


def about(idea: Mapping[str, Any]) -> tuple[str, str, str]:
    data = [both._product(idea), *(idea.get("facts") or {}).values()]
    return idea["sector"], idea["topic"], " · ".join(filter(None, data))


def request_of(
    case: dict[str, Any], styles: dict[str, run.ActiveStyle], _photo: bytes | None
) -> run.StyleLayerRequest:
    """As `style_run._prepare`: every piece has its photo, which both writers see (here, the same
    plain scene), and none has the photo of a second product."""
    request = run.style_request(case, styles, run._plain_scene(case["format"]))
    return replace(request, photo="asset://foto", extra={})


def exam_of(known: Mapping[str, dict[str, Any]]) -> final.Exam:
    return final.Exam(lambda: known, as_case, about, SEED, PAIRS)


def wrong(known: Mapping[str, dict[str, Any]], styles: dict[str, run.ActiveStyle]) -> list[str]:
    """The ideas that cannot be asked, found while nothing has been paid. It says which, not what
    they say."""
    out = []
    for name, idea in known.items():
        try:
            case = as_case(idea)
            shape = case["format"] in ("4:5", "1:1", "9:16")
            fine = shape and all(isinstance(text, str) for text in about(idea))
            run.no_room(request_of(case, styles, None))
            json.dumps(case)
        except Exception as exc:  # noqa: BLE001  its message could have the text
            out.append(f"{name} ({type(exc).__name__})")
        else:
            out += [] if fine else [name]
    return out


def other_render(commit: str) -> bool:
    """Whether the code that draws here is not the one of that commit."""
    asked = ["git", "diff", "--quiet", commit, "--", ":/packages/render", ":!*.md"]
    return subprocess.run(asked, cwd=run.HERE.parents[3]).returncode != 0


def _start(
    out: Path, purse: run.Purse, known: Mapping[str, Any], commit: str, now: str
) -> dict[str, Any] | str:
    path = out / final.START
    if path.is_file():
        found = json.loads(path.read_text("utf-8"))
        same = (found["codigo"], found["producto"]) == (now, commit)
        return found if same else "the code changed since the first request"
    if any(note["ideas"] == IDEAS_SHA for note in purse.notes(NOTE)):
        return "these ideas were already asked: there are no repeats"
    order = sorted(known)
    random.Random(SEED).shuffle(order)
    found = {"antes_usd": str(purse.spent), "codigo": now, "producto": commit, "orden": order}
    found |= {"ideas": IDEAS_SHA, "estilo": run.STYLE_PROMPT_VERSION}
    found |= {"hoy": run.LAYER_PROMPT_VERSION, "escribe": run.LAYER_MODEL.label}
    found |= {"revisa": run.CHECK_MODEL.label, "revision": run.CHECK_PROMPT_VERSION}
    out.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(found, indent=1), "utf-8")
    purse.note(NOTE, {"ideas": IDEAS_SHA, "producto": commit, "salida": str(out.resolve())})
    return found


def pay(out: Path, known: Mapping[str, dict[str, Any]], commit: str, now: str) -> int:
    """Both writers over each idea, each asked once, also when it fails. It stops at the second
    idea in a row with an error; then only those never asked can still be asked."""
    purse, styles = (
        run.Purse(run.LEDGER, run.TOTAL_USD),
        run.load_styles(run.HERE / "styles.json"),
    )
    if bad_ones := wrong(known, styles):
        print(f"these ideas cannot be asked: {', '.join(bad_ones)}. Nothing was sent")
        return 2
    claude_tools.configure_consumption_sink(lambda row: None)
    with purse.alone(), run.one_try():
        start = _start(out, purse, known, commit, now)
        if isinstance(start, str):
            print(f"{start}. Nothing was sent")
            return 2
        before = Decimal(start["antes_usd"])
        purse.total = before + STEP_USD
        client, asked, bad = run._paid_client(out), final._asked(out), 0
        for number, idea in enumerate(start["orden"], 1):
            if (both.STYLE, idea) in asked:
                continue
            # the longest turn of each writer: an idea is never left with one side
            if purse.left < 2 * run.WORST_TURN_USD:
                print(f"budget: US${purse.left} left; stopping")
                break
            case, was = as_case(known[idea]), purse.spent
            final._add(out / final.ASKED, {"escribe": both.STYLE, "id": idea})
            [row] = run.run(
                [case],
                (both.STYLE,),
                images=None,
                purse=purse,
                styles=styles,
                measures=run.IDEAS,
                request_of=request_of,
                api_key="",
                client_factory=lambda _key: client,
            )
            final._add(out / final.ROWS, {"escribe": both.STYLE, "pieza": row})
            error = row["error"]
            if not error:
                final._add(out / final.ASKED, {"escribe": both.TODAY, "id": idea})
                meter = run.purse_meter(purse, run.LAYER_BUDGET_USD, f"{run.TODAY} {NOTE} {idea}")
                request = request_of(case, styles, None)
                piece = run.todays_piece(request, row, meter, client_factory=lambda _k: client)
                final._add(out / final.ROWS, {"escribe": both.TODAY, "pieza": piece})
                error = piece["error"]
            note = f" ERROR {error}" if error else ""
            print(f"{number}/{len(start['orden'])} {idea} US${purse.spent - was:.4f}{note}")
            bad = bad + 1 if error else 0
            if bad == 2 or "KeyboardInterrupt" in str(error):
                print("stopped")
                break
        never = [i for i in start["orden"] if (both.STYLE, i) not in final._asked(out)]
        print(f"US${purse.spent - before} spent of US${STEP_USD}; never asked: {never or 'none'}")
    return 1 if never else 0


def write_sheets(out: Path, known: Mapping[str, dict[str, Any]]) -> int:
    asked = {idea for who, idea in final._asked(out) if who == both.STYLE}
    if never := sorted(known.keys() - asked):
        print(f"never asked: {', '.join(never)}. The sheets are written once, with all of them")
        return 2
    done = final.write_sheets(out, exam_of(known))
    if not done:  # what the product would have asked for again, and is not asked here
        found = [row["fallback"] or "" for (who, _), row in final.pieces(out).items() if who]
        print(f"texts that did not fit: {sum('do not fit' in why for why in found)}")
    return done


def main(argv: Sequence[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    parser.add_argument("--producto", required=True)
    parser.add_argument("--ideas", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--hojas", action="store_true")
    parser.add_argument("--resultado", action="store_true")
    parser.add_argument("--modelo", type=Path)
    parser.add_argument("--persona", type=Path)
    parser.add_argument("--i-have-spend-authorization", action="store_true")
    args = parser.parse_args(argv)
    if args.out.resolve().is_relative_to(run.HERE.parents[3]):
        print("--out goes outside the repo")
        return 2
    if hashlib.sha256(args.ideas.read_bytes()).hexdigest() != IDEAS_SHA:
        print("these are not the ideas of the protocol. Nothing was sent")
        return 2
    if mezcladas.FROM not in os.environ:
        beside = args.out.resolve().parent
        mezcladas._with_that_product(args.producto, beside, argv, __file__, (TEMPLATES,))
    commit, folder = os.environ[mezcladas.FROM].split(" ", 1)
    if mezcladas._git("rev-parse", f"{args.producto}^{{commit}}").decode().strip() != commit:
        print("--producto is not the product that is loaded. Nothing was sent")
        return 2
    if not (Path(folder) / TEMPLATES).is_dir():
        print(f"{folder} has no {TEMPLATES}: nothing could be drawn. Nothing was sent")
        return 2
    if other_render(commit):
        print("packages/render is not the one of --producto. Nothing was sent")
        return 2
    now = mezcladas.code(Path(folder))
    if args.hojas:
        return write_sheets(args.out, the_ideas(args.ideas))
    if args.resultado:
        exam = exam_of(the_ideas(args.ideas))
        return final.result(args.out, args.modelo, args.persona, exam)
    print(f"product {commit[:9]}, {run.STYLE_PROMPT_VERSION}, code {now}")
    print(
        f"{HOW_MANY} ideas, US${HOW_MANY * LOW_USD} to {HOW_MANY * HIGH_USD}, it stops at ", end=""
    )
    print(f"US${STEP_USD}")
    if not args.i_have_spend_authorization:
        print("quote only: nothing was sent")
        return 0
    if final._committed() is None:
        print("something in packages/ is not committed: the protocol is written before paying")
        return 2
    return pay(args.out, the_ideas(args.ideas), commit, now)


if __name__ == "__main__":
    raise SystemExit(main())
