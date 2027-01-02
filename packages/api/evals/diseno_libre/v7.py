"""DISENOLIBRE v7, an EVAL ONLY, to compare with `diseno-libre-v6` on the same frozen requests.
Before the design, a cheap call proposes 4 composition directions and the code, with no model, keeps
the one most different from the pieces made before. The design, its reviews, the drawing, the paid
call and the ledger are `run.py`'s.

It SPENDS MONEY (Claude Sonnet 5.6 and Opus 5.6). Without `--i-have-spend-authorization` it only
quotes. `--budget-usd` caps every run on `run.py`'s ledger together, v6's included: for at most
US$7 more, pass what the quote says is spent plus 7. A piece has the same US$0.75, exploration
included. Pieces are made one at a time, in the order of `cases.json`, then the extra takes of
`--repeat ID:N`. A piece with a row in `results.jsonl` is never made again.

    python packages/api/evals/diseno_libre/v7.py --cases <cases.json> --repeat 05:2      # free
    python packages/api/evals/diseno_libre/v7.py --cases <cases.json> --out <dir> --repeat 05:2 \
        --budget-usd <total> --i-have-spend-authorization
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import sys
import threading
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from decimal import Decimal
from pathlib import Path
from types import ModuleType
from typing import Any

from qualify_api import claude_tools
from qualify_api.claude_tools import SCHEMA_FAILED_STOP_REASON, ModelConfig
from qualify_api.creative.image_pipeline.free_prompt import MODEL, PIECE_USD, brief
from qualify_api.evals.ledger import Purse, one_try_client

HERE = Path(__file__).parent


def _beside(name: str) -> ModuleType:
    """`run.py`, next to this file: the cases, the drawing and the paid call are its own."""
    spec = importlib.util.spec_from_file_location(name, HERE / "run.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module  # its dataclasses look themselves up
    spec.loader.exec_module(module)
    return module


bench = _beside("eval_diseno_libre_v7_run")

VERSION = "diseno-libre-v7-eval"
EXPLORER = ModelConfig("claude-sonnet-5-6", effort="medium")
EXPLORE_TOKENS = 8_000
#: a new direction is set against this many of the ones chosen before
LAST = 6
PROPOSED = 4
FAILED_STOPS = ("refusal", "max_tokens", SCHEMA_FAILED_STOP_REASON)
EXPLORE_SYSTEM = """Eres director de arte. Propón 4 direcciones de composición claramente \
distintas entre sí para esta pieza de Instagram. Todavía no la diseñes: en cada dirección di dónde \
va cada elemento, con las opciones dadas, y resume la idea en una o dos frases."""
EXPLORE_ASK = "Propón las 4 direcciones."
HEADING = "Composición de esta pieza (respétala):"
#: slot -> (its name for the design model, value -> how the design model reads it)
SLOTS: dict[str, tuple[str, dict[str, str]]] = {
    "titular": (
        "Titular",
        {
            "arriba": "arriba",
            "en_el_medio": "en el medio",
            "abajo": "abajo",
            "en_un_lado": "en un lado",
        },
    ),
    "logo": (
        "Logo",
        {
            "arriba_izquierda": "arriba a la izquierda",
            "arriba_derecha": "arriba a la derecha",
            "abajo": "abajo",
            "dentro_de_la_escena": "dentro de la escena",
        },
    ),
    "producto": (
        "Producto",
        {
            "sale_del_borde": "sale del borde",
            "centrado": "centrado",
            "enmarcado": "enmarcado",
            "dentro_de_una_escena": "dentro de una escena",
        },
    ),
    "fondo": (
        "Fondo",
        {
            "de_un_color": "de un solo color",
            "dos_campos": "dos campos de color",
            "patron": "un patrón",
            "escena": "una escena",
        },
    ),
    "precio": (
        "Precio",
        {
            "etiqueta": "en una etiqueta",
            "franja": "en una franja",
            "texto_suelto": "como texto suelto",
            "junto_al_producto": "junto al producto",
        },
    ),
}

#: slot -> value, and the free text `idea`, which is never scored
Direction = dict[str, str]


# -- the directions ------------------------------------------------------------------------


def slots_for(case: Mapping[str, Any]) -> list[str]:
    """What this request can fill: no price without a price, no product without a photo."""
    without = set()
    if "precio" not in case["facts"]:
        without.add("precio")
    if not case["assets"]:
        without.add("producto")
    return [slot for slot in SLOTS if slot not in without]


def schema_for(slots: Sequence[str]) -> dict[str, Any]:
    fields: dict[str, Any] = {s: {"type": "string", "enum": list(SLOTS[s][1])} for s in slots}
    fields["idea"] = {"type": "string"}
    one = {
        "type": "object",
        "properties": fields,
        "required": list(fields),
        "additionalProperties": False,
    }
    return {
        "type": "object",
        "properties": {"direcciones": {"type": "array", "items": one}},
        "required": ["direcciones"],
        "additionalProperties": False,
    }


def read_directions(text: str, slots: Sequence[str]) -> list[Direction]:
    """The schema again, here, plus the count it cannot ask for. `ValueError` otherwise."""
    found = json.loads(text)
    directions = found.get("direcciones") if isinstance(found, dict) else None
    if not isinstance(directions, list) or len(directions) != PROPOSED:
        raise ValueError(f"not {PROPOSED} directions")
    for one in directions:
        if not isinstance(one, dict) or set(one) != {*slots, "idea"}:
            raise ValueError("a direction with other fields than asked")
        if not all(isinstance(value, str) for value in one.values()):
            raise ValueError("a value that is not text")
        if any(one[slot] not in SLOTS[slot][1] for slot in slots):
            raise ValueError("a value outside its options")
    return directions


def distance(a: Direction, b: Direction) -> int:
    """How many of the slots both have are different."""
    return sum(a[slot] != b[slot] for slot in SLOTS if slot in a and slot in b)


def score(candidate: Direction, recent: Sequence[Direction]) -> int:
    """Its distance to the closest of `recent`; with no history every candidate is worth 0."""
    return min((distance(candidate, past) for past in recent), default=0)


def far_enough(candidate: Direction, recent: Sequence[Direction]) -> bool:
    """Differs from EVERY one of `recent` in at least 60% of the slots they share (rounded up)."""
    return all(
        5 * distance(candidate, past) >= 3 * sum(s in candidate and s in past for s in SLOTS)
        for past in recent
    )


def needs_more(candidates: Sequence[Direction], recent: Sequence[Direction]) -> bool:
    """The gate: there is a history and no candidate is far enough from all of it."""
    return bool(recent) and not any(far_enough(one, recent) for one in candidates)


def choose(candidates: Sequence[Direction], recent: Sequence[Direction], seed: str) -> int:
    """The index of the highest score. `seed` breaks a tie, the same way every time."""
    scores = [score(one, recent) for one in candidates]
    tied = [index for index, found in enumerate(scores) if found == max(scores)]
    return tied[int(hashlib.sha256(seed.encode()).hexdigest(), 16) % len(tied)]


def direction_block(chosen: Direction) -> dict[str, Any]:
    """What the design model reads, in the first turn and in every review."""
    lines = [
        f"- {label}: {values[chosen[slot]]}"
        for slot, (label, values) in SLOTS.items()
        if slot in chosen
    ]
    return {"type": "text", "text": "\n".join([HEADING, *lines, f"- Idea: {chosen['idea']}"])}


def explore_turn(brand: Any, case: dict[str, Any]) -> list[dict[str, Any]]:
    """The v6 brief without the brand's reference pieces: nothing made before is seen."""
    wanted = replace(bench.order(brand, case), examples=[])
    return [*brief(wanted), {"type": "text", "text": EXPLORE_ASK}]


def digest_of(brand: Any, case: dict[str, Any]) -> str:
    """v6's digest and what this variant adds to it."""
    added = [VERSION, EXPLORER.label, EXPLORE_TOKENS, EXPLORE_SYSTEM, EXPLORE_ASK, HEADING, SLOTS]
    said = f"{bench._digest(brand, case)}|{json.dumps(added)}"
    return hashlib.sha256(said.encode()).hexdigest()[:16]


# -- the pieces and their history ----------------------------------------------------------


@dataclass(frozen=True)
class Piece:
    #: its `id` names the folder, the ledger key and the row
    case: dict[str, Any]
    #: the case of `cases.json`
    base: str
    take: int = 1


def plan(
    cases: list[dict[str, Any]], only: Sequence[str] | None, repeats: Sequence[str]
) -> list[Piece]:
    """The cases in their order, then the extra takes of each `ID:N`."""
    by_id = {case["id"]: case for case in cases}
    unknown = set(only or ()) - set(by_id)
    if unknown:
        raise ValueError(f"no such case: {', '.join(sorted(unknown))}")
    pieces = [Piece(case, case["id"]) for case in cases if not only or case["id"] in only]
    for item in repeats:
        base, _, count = item.partition(":")
        if base not in by_id or not count.isdecimal() or int(count) < 1:
            raise ValueError(f"--repeat {item!r}: a case id, a colon and how many extra takes")
        for take in range(2, 2 + int(count)):
            pieces.append(Piece({**by_id[base], "id": f"{base}-toma{take}"}, base, take))
    names = [piece.case["id"] for piece in pieces]
    if len(set(names)) != len(names):
        raise ValueError("two pieces would share a folder: give each case one --repeat")
    return pieces


def remember(history: list[dict[str, Any]], name: str, chosen: Direction) -> None:
    """Once per piece, in the order they were chosen."""
    if all(entry["id"] != name for entry in history):
        history.append({"id": name, "direction": chosen})


def load_history(out: Path, names: Sequence[str]) -> list[dict[str, Any]]:
    """`history.json`, plus any direction saved by a run that was cut before writing it there."""
    path = out / "history.json"
    history = json.loads(path.read_text("utf-8"))["pieces"] if path.is_file() else []
    for name in names:
        saved = out / name / "direction.json"
        if saved.is_file() and (chosen := json.loads(saved.read_text("utf-8"))["chosen"]):
            remember(history, name, chosen)
    return history


def explore(
    client: Any,
    brand: Any,
    piece: Piece,
    folder: Path,
    purse: Purse,
    digest: str,
    history: Sequence[dict[str, Any]],
    seed: str,
) -> dict[str, Any]:
    """The content of `direction.json`: what was proposed and what the code kept. Each paid answer
    is saved before it is read, so a cut buys nothing twice. `chosen` is None when a call gave no
    usable directions."""
    name, slots = piece.case["id"], slots_for(piece.case)
    past = [entry for entry in history if entry["id"] != name][-LAST:]
    recent = [entry["direction"] for entry in past]
    call = bench.Call(
        EXPLORER,
        EXPLORE_SYSTEM,
        VERSION,
        EXPLORE_TOKENS,
        EXPLORE_TOKENS,
        {"type": "json_schema", "schema": schema_for(slots)},
    )
    candidates: list[Direction] = []
    calls: list[dict[str, Any]] = []
    failed, fired = "", False
    for number in range(2):
        saved = folder / f"explore{number}.json"
        if saved.is_file():
            answer = json.loads(saved.read_text("utf-8"))
            if answer["inputs"] != digest:
                raise SystemExit(f"{folder} holds answers to other inputs: use another --out")
        else:
            content = explore_turn(brand, piece.case)
            try:
                answer = bench.ask(
                    client, content, purse, name, saved, digest, threading.Event(), call
                )
            except bench.PieceCap:
                failed = "piece_cap"
                break
        calls.append(answer)
        if answer["stop_reason"] in FAILED_STOPS:  # before the text is read
            failed = answer["stop_reason"]
            break
        try:
            candidates += read_directions(answer["text"], slots)
        except ValueError as exc:
            failed = f"invalid directions ({exc})"
            break
        if number or not needs_more(candidates, recent):
            break
        fired = True
    index = None if failed else choose(candidates, recent, seed)
    kept = ("usd", "seconds", "tokens", "max_tokens", "stop_reason")
    return {
        "version": VERSION,
        "inputs": digest,
        "case": piece.base,
        "take": piece.take,
        "explore_model": EXPLORER.label,
        "design_model": MODEL.label,
        "models_served": sorted({c["model_served"] for c in calls if c["model_served"]}),
        "seed": seed,
        "against": [entry["id"] for entry in past],
        "candidates": candidates,
        "scores": [score(one, recent) for one in candidates],
        "gate_fired": fired,
        "chosen_index": index,
        "chosen": None if index is None else candidates[index],
        "failed": failed,
        "calls": [{key: one[key] for key in kept} for one in calls],
    }


# -- the run -------------------------------------------------------------------------------


def make_piece(
    client: Any,
    brand: Any,
    piece: Piece,
    out: Path,
    purse: Purse,
    draw: Any,
    history: list[dict[str, Any]],
) -> dict[str, Any]:
    """The direction, then `run.run_case` with it. Its row; `usd` counts the exploration too."""
    name = piece.case["id"]
    folder = out / name
    folder.mkdir(parents=True, exist_ok=True)
    digest = digest_of(brand, piece.case)
    saved = folder / "direction.json"
    if saved.is_file():
        record = json.loads(saved.read_text("utf-8"))
        if record["inputs"] != digest:
            raise SystemExit(f"{folder} holds a direction for other inputs: use another --out")
    else:
        seed = f"{out.resolve().name}:{piece.base}:{piece.take}"
        record = explore(client, brand, piece, folder, purse, digest, history, seed)
        bench._save(saved, record)
    chosen = record["chosen"]
    if chosen:
        remember(history, name, chosen)
        bench._save(out / "history.json", {"version": VERSION, "pieces": history})
        row = bench.run_case(
            client,
            brand,
            piece.case,
            out,
            purse,
            draw,
            threading.Event(),
            digest,
            [direction_block(chosen)],
        )
    else:  # never designed without a direction
        booked = purse.booked(bench.piece_what(name, folder, digest))
        row = {
            "id": name,
            "format": piece.case["format"],
            "status": "not_made",
            "reason": f"no direction: {record['failed']}",
            "rounds": 0,
            "inputs": digest,
            "usd": str(sum(booked, Decimal(0))),
            "seconds": 0.0,
        }
    explored = record["calls"]
    return row | {
        "version": VERSION,
        "case": piece.base,
        "take": piece.take,
        "direction": chosen,
        "gate_fired": record["gate_fired"],
        "usd_exploration": str(sum((Decimal(c["usd"]) for c in explored), Decimal(0))),
        "seconds": round(row["seconds"] + sum(c["seconds"] for c in explored), 1),
    }


def run(
    client: Any,
    brand: Any,
    pieces: Sequence[Piece],
    out: Path,
    purse: Purse,
    draw: Any = bench.render,
) -> int:
    out.mkdir(parents=True, exist_ok=True)
    results = out / "results.jsonl"
    lines = results.read_text("utf-8").splitlines() if results.is_file() else []
    done = {json.loads(line)["id"] for line in lines}
    history = load_history(out, [piece.case["id"] for piece in pieces])
    for piece in pieces:  # one at a time: each direction depends on the ones before
        name = piece.case["id"]
        if name in done:
            print(f"{name}: already done")
            continue
        try:
            row = make_piece(client, brand, piece, out, purse, draw, history)
        except bench.OutOfBudget:
            print(f"{name}: the total budget does not pay for the next call. Stopped")
            return 1
        except Exception as exc:  # noqa: BLE001 — a fault of the machine, not a design
            print(f"{name}: {type(exc).__name__}: {exc}. Run again to resume")
            return 1
        with results.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")
        gate = ", gate fired" if row["gate_fired"] else ""
        print(f"{name}: {row['status']}, {row['rounds']} design calls, US${row['usd']}{gate}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--cases", type=Path, help="cases.json, outside the repo")
    parser.add_argument("--out", type=Path)
    parser.add_argument("--only", nargs="*", help="case ids")
    parser.add_argument(
        "--repeat",
        action="append",
        default=[],
        metavar="ID:N",
        help="N extra takes of a case, after the list",
    )
    parser.add_argument("--budget-usd", type=Decimal, default=bench.BUDGET_USD)
    parser.add_argument("--i-have-spend-authorization", action="store_true")
    args = parser.parse_args(argv)
    if args.cases is None:
        print("--cases is required")
        return 2
    brand, cases = bench.load_cases(args.cases)
    try:
        pieces = plan(cases, args.only, args.repeat)
    except ValueError as exc:
        print(exc)
        return 2
    purse = Purse(bench.LEDGER, args.budget_usd)
    money = (
        f"US${purse.spent} spent, US${purse.left:.4f} left of US${args.budget_usd}"
        if purse.path.is_file()
        else "no ledger yet (run.py --create-ledger)"
    )
    print(f"{len(pieces)} pieces, one at a time: {' '.join(p.case['id'] for p in pieces)}")
    print(
        f"directions {EXPLORER.label}, design {MODEL.label}; at most US${PIECE_USD} a piece, "
        f"US${PIECE_USD * len(pieces)} at worst; ledger {bench.LEDGER}, shared with run.py: {money}"
    )
    if not args.i_have_spend_authorization:
        print("quote only: nothing was sent")
        return 0
    if args.out is None or args.out.resolve().is_relative_to(HERE.resolve().parents[3]):
        print("--out is required, outside the repo")
        return 2
    if not bench.CHROME.is_file():
        print(f"no Chrome at {bench.CHROME}. Nothing was sent")
        return 2
    claude_tools.configure_consumption_sink(lambda row: None)  # no ledger row from an eval
    with purse.alone():
        client = one_try_client(claude_tools.api_key_from_env())
        return run(client, brand, pieces, args.out, purse)


if __name__ == "__main__":
    raise SystemExit(main())
