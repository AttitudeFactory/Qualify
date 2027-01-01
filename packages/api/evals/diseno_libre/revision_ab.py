"""Paired A/B of the REVIEW instruction of «Diseño libre»: one first design and one drawing per
case, then two review chains from them. A is the product's `REVIEW`; B adds the block of
`criterios_impeccable.txt` (from Impeccable, see NOTICE-impeccable.md). A person votes each pair
blind in `pares.html`; `clave-no-abrir.json` says which side is which.

The recorded run of 2026-12-30 (DISENOLIBRE-REVISION-001) used `diseno-libre-v2`: its A is not
today's `REVIEW`, and its block went right after «coherencia con la marca.».

It SPENDS MONEY like `run.py`, whose cases, drawing and paid call it uses. Without
`--i-have-spend-authorization` it only quotes. `--budget-usd` caps every run of this test, in its
own ledger, holds left by failed calls included. Each arm gets the product's per-piece cap, counted
from the answers saved in this --out (the first design counts in both): a failed call or another
--out takes nothing from it. A case buys only while the money left pays what both arms can still
cost, so the total never shrinks a call. An arm's own answers do: B's prompt is a little longer, so
a late review of B can get a little less room than the same review of A.

    python packages/api/evals/diseno_libre/revision_ab.py --cases <cases.json>        # free
    python packages/api/evals/diseno_libre/revision_ab.py --create-ledger             # once, free
    python packages/api/evals/diseno_libre/revision_ab.py --cases <cases.json> --out <dir> \
        --i-have-spend-authorization
"""

from __future__ import annotations

import argparse
import hashlib
import html
import importlib.util
import json
import random
import shutil
import sys
import threading
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from decimal import Decimal
from functools import partial
from pathlib import Path
from types import ModuleType
from typing import Any

from qualify_api import claude_tools
from qualify_api.creative.image_pipeline.free_prompt import (
    MAX_REVIEWS,
    MODEL,
    PIECE_USD,
    PROMPT_VERSION,
    REVIEW,
    Order,
    first_turn,
    review_turn,
)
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


bench = _beside("eval_diseno_libre_run")

LEDGER = "diseno_libre_revision_ab"
BUDGET_USD = Decimal("7.50")
EXTRA = HERE / "criterios_impeccable.txt"
ARMS = ("A", "B")
SIDES = ("izquierda", "derecha")
#: the block goes between these two sentences of the product's `REVIEW`
BEFORE, AFTER = "ni la marca de su envase.", "Di en pocas líneas qué falla"

_PAGE = """<!doctype html>
<html lang="es"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Pares para votar</title>
<style>body{font-family:sans-serif;margin:16px}div{display:flex;gap:16px;align-items:flex-start}
figure{margin:0;flex:1;max-width:430px}img{width:100%}</style></head>
<body><h1>Pares para votar</h1>
<p>En cada par, elige la pieza que te parece mejor, o di que están iguales.</p>
<!-- pairs -->
</body></html>
"""


class PairPurse(Purse):
    """The ledger of this test: `--budget-usd` counts every entry of it. The per-piece cap does
    not: `run.hold` asks `booked` what the piece already cost, and here that is `piece`, set before
    each call from the answers saved in this --out."""

    piece: Decimal = Decimal(0)

    def booked(self, what: str) -> list[Decimal]:
        return [self.piece]


def saved_usd(*folders: Path) -> Decimal:
    """What the answers saved under `folders` cost: no hold of a failed call, no other --out."""
    found = (saved for folder in folders for saved in folder.rglob("round*.json"))
    return sum((Decimal(json.loads(p.read_text("utf-8"))["usd"]) for p in found), Decimal(0))


def review_with(extra: str, review: str = REVIEW) -> str:
    """`review` with `extra` between what to look at and what to answer. Nothing else changes."""
    boundary = f"{BEFORE} {AFTER}"
    if review.count(boundary) != 1:
        raise ValueError(f"REVIEW changed: «{boundary}» is not in it exactly once")
    if not extra.strip():
        raise ValueError("the extra block is empty")
    return review.replace(boundary, f"{BEFORE}\n\n{extra.strip()}\n\n{AFTER}")


def turn(
    review: str, wanted: Order, document: str, drawing: bytes | None, problems: Sequence[str]
) -> list[dict[str, Any]]:
    """The product's review turn with `review` where it says `REVIEW`. No global is touched."""
    *content, last = review_turn(wanted, document, drawing, problems)
    if not last["text"].endswith(REVIEW):
        raise ValueError("review_turn no longer ends with REVIEW")
    return [*content, {**last, "text": last["text"].removesuffix(REVIEW) + review}]


#: (document, round) -> (its problems, its PNG when it was drawn)
Look = Callable[[str, int], tuple[list[str], Path | None]]


@dataclass
class Chain:
    """Where one design stands: what `run.run_case` keeps in its locals."""

    document: str = ""
    problems: list[str] = field(default_factory=list)
    png: Path | None = None
    final: tuple[int, Path] | None = None
    current: int = 0
    approved_round: int | None = None
    stopped: str = ""
    calls: list[dict[str, Any]] = field(default_factory=list)
    violations: list[list[str]] = field(default_factory=list)
    drawing: float = 0.0

    def fork(self) -> Chain:
        return replace(self, calls=list(self.calls), violations=list(self.violations))

    def take(self, number: int, answer: dict[str, Any] | None, look: Look) -> bool:
        """What `run.run_case` does with answer `number`; False when the chain is over.
        No answer: the piece cap refused the call."""
        if answer is None:
            self.stopped = "piece_cap"
            return False
        self.calls.append(answer)
        if answer["stop_reason"] in ("refusal", "max_tokens"):
            self.stopped = answer["stop_reason"]
            return False
        document, approved = bench.read_answer(answer["text"])
        if document is None:
            # a yes to a page with problems is no approval; with nothing better, it is asked again
            if approved and self.problems and not self.final:
                return True
            if approved and not self.problems:
                self.approved_round = self.current
            self.stopped = "" if approved else "no_html"
            return False
        self.document, self.current = document, number
        started = time.monotonic()
        self.problems, self.png = look(document, number)
        self.drawing += time.monotonic() - started
        self.violations.append(self.problems)
        if self.png and not self.problems:
            self.final = (number, self.png)
        return True

    def row(self) -> dict[str, Any]:
        """This arm as a piece: the first design and its own reviews."""
        kept = ("usd", "seconds", "tokens", "max_tokens", "stop_reason")
        return {
            "status": "ok" if self.final else "failed",
            "stopped": self.stopped,
            "approved": self.approved_round is not None,
            "approved_round": self.approved_round,
            "final_round": self.final[0] if self.final else None,
            "rounds": len(self.calls),
            "models_served": sorted({c["model_served"] for c in self.calls if c["model_served"]}),
            "usd": str(sum((Decimal(c["usd"]) for c in self.calls), Decimal(0))),
            "seconds": round(sum(c["seconds"] for c in self.calls) + self.drawing, 1),
            "calls": [{key: call[key] for key in kept} for call in self.calls],
            "violations": self.violations,
        }


def run_pair(
    client: Any,
    brand: Any,
    case: dict[str, Any],
    folder: Path,
    purse: PairPurse,
    draw: Callable[[str, tuple[int, int], Path], None],
    reviews: dict[str, str],
    digest: str,
) -> dict[str, Chain]:
    """One first design, then one chain per arm from that answer and its drawing."""
    case_id, size = case["id"], bench.SIZES[case["format"]]
    assets = {"logo": bench.data_uri(brand.logo)}
    assets |= {a["name"]: bench.data_uri(a["path"]) for a in case["assets"]}
    faces = bench.fonts_css(brand.fonts)
    wanted = bench.order(brand, case)
    shared = folder / "primera"

    def look(where: Path, document: str, number: int) -> tuple[list[str], Path | None]:
        page = bench.build_page(document, case["facts"], assets)
        problems, png = list(page.problems), where / f"round{number}.png"
        if page.unsafe:
            (where / f"round{number}.rejected.txt").write_text(document, "utf-8")
            return problems, None
        try:
            draw(bench.with_files(page, assets, faces), size, png)
        except bench.NotDrawn as exc:
            problems.append(f"el diseño no se pudo dibujar, hazlo más simple ({exc})")
            return problems, None
        return problems, png

    def answer(
        where: Path, number: int, tag: str, content: list[dict[str, Any]], inputs: str
    ) -> dict[str, Any] | None:
        saved = where / f"round{number}.json"
        if saved.is_file():
            found = json.loads(saved.read_text("utf-8"))
            if found["inputs"] != inputs:
                raise SystemExit(f"{where} holds answers to other inputs: use another --out")
            return found
        # what the case can still cost, from its answers: a hold left behind only lowers `left`
        if purse.left < 2 * PIECE_USD - saved_usd(folder):
            raise bench.OutOfBudget()
        purse.piece = saved_usd(*{shared, where})
        try:
            return bench.ask(client, content, purse, tag, saved, inputs, threading.Event())
        except bench.PieceCap:
            return None

    shared.mkdir(parents=True, exist_ok=True)
    first = Chain()
    opening = answer(shared, 0, case_id, first_turn(wanted), digest)
    going = first.take(0, opening, partial(look, shared))
    chains = {}
    for arm in ARMS:
        where = folder / arm
        where.mkdir(exist_ok=True)
        inputs = hashlib.sha256(f"{digest}|{reviews[arm]}".encode()).hexdigest()[:16]
        chain = chains[arm] = first.fork()
        for number in range(1, 1 + MAX_REVIEWS if going else 1):
            drawing = chain.png.read_bytes() if chain.png else None
            content = turn(reviews[arm], wanted, chain.document, drawing, chain.problems)
            said = answer(where, number, f"{case_id}+{arm}", content, inputs)
            if not chain.take(number, said, partial(look, where)):
                break
    return chains


def publish(out: Path, case_id: str, finals: dict[str, Path | None], rng: random.Random) -> None:
    """The final PNG of each arm under a side name. The sides of a case are drawn once."""
    key_file = out / "clave-no-abrir.json"
    key = json.loads(key_file.read_text("utf-8")) if key_file.is_file() else {}
    if case_id not in key:
        key[case_id] = dict(zip(SIDES, rng.sample(ARMS, len(ARMS)), strict=True))
        bench._save(key_file, key)
    pairs = out / "pares"
    pairs.mkdir(exist_ok=True)
    for side in SIDES:  # written by side, so the file times say nothing about the arm
        target, final = pairs / f"{case_id}-{side}.png", finals[key[case_id][side]]
        target.unlink(missing_ok=True)
        if final:
            shutil.copyfile(final, target)


def write_page(out: Path, rows: list[dict[str, Any]]) -> None:
    """`pares.html`: each pair side by side. Nothing in it says which chain made which."""
    pairs = []
    for row in rows:
        sides = ""
        for side in SIDES:
            name = f"pares/{row['id']}-{side}.png"
            shown = f'<img src="{name}" alt="">' if (out / name).is_file() else "<p>Sin pieza</p>"
            sides += f"<figure><figcaption>{side.capitalize()}</figcaption>{shown}</figure>"
        pairs.append(
            f"<section><h2>{row['id']}</h2><p>{html.escape(row['request'])}</p>"
            f"<div>{sides}</div></section>"
        )
    (out / "pares.html").write_text(_PAGE.replace("<!-- pairs -->", "\n".join(pairs)), "utf-8")


def run(
    client: Any,
    brand: Any,
    cases: list[dict[str, Any]],
    out: Path,
    purse: PairPurse,
    review_b: str,
    draw: Callable[[str, tuple[int, int], Path], None],
    rng: random.Random | None = None,
) -> int:
    reviews = dict(zip(ARMS, (REVIEW, review_b), strict=True))
    shas = {arm: hashlib.sha256(text.encode()).hexdigest() for arm, text in reviews.items()}
    rng = rng or random.SystemRandom()
    out.mkdir(parents=True, exist_ok=True)
    results = out / "results.jsonl"
    lines = results.read_text("utf-8").splitlines() if results.is_file() else []
    rows = [json.loads(line) for line in lines]
    done = {row["id"]: row for row in rows}
    try:
        for case in cases:
            case_id, digest = case["id"], bench._digest(brand, case)
            if case_id in done:
                if (done[case_id]["inputs"], done[case_id]["review_sha256"]) != (digest, shas):
                    raise SystemExit(f"{out} has {case_id} from other inputs: use another --out")
                print(f"{case_id}: already done")
                continue
            folder = out / "trabajo-no-abrir" / case_id
            try:
                chains = run_pair(client, brand, case, folder, purse, draw, reviews, digest)
            except bench.OutOfBudget:
                print(f"{case_id}: the money left does not pay the worst of this case. Stopped")
                return 1
            finals = {arm: c.final[1] if c.final else None for arm, c in chains.items()}
            publish(out, case_id, finals, rng)
            row = {
                "id": case_id,
                "format": case["format"],
                "request": case["request"],
                "model": MODEL.model_id,
                "effort": MODEL.effort,
                "prompt_version": PROMPT_VERSION,
                "pricing_version": bench.PRICING_VERSION,
                "review_sha256": shas,
                "inputs": digest,
                "usd": str(saved_usd(folder)),
                "usd_first": str(saved_usd(folder / "primera")),
                "arms": {arm: chain.row() for arm, chain in chains.items()},
            }
            with results.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(row, ensure_ascii=False) + "\n")
            rows.append(row)
            print(f"{case_id}: done, US${row['usd']}")  # nothing per arm: the vote is blind
    finally:
        write_page(out, rows)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--cases", type=Path, help="cases.json, outside the repo")
    parser.add_argument("--out", type=Path)
    parser.add_argument("--only", nargs="*", help="case ids")
    parser.add_argument("--budget-usd", type=Decimal, default=BUDGET_USD)
    parser.add_argument("--extra", type=Path, default=EXTRA, help="the block B adds to REVIEW")
    parser.add_argument("--create-ledger", action="store_true", help="once per machine; free")
    parser.add_argument("--i-have-spend-authorization", action="store_true")
    args = parser.parse_args(argv)
    purse = PairPurse(LEDGER, args.budget_usd)
    if args.create_ledger:
        purse.create()
        print(f"{purse.path}: US${purse.spent} spent. Nothing was sent")
        return 0
    if args.cases is None:
        print("--cases is required")
        return 2
    review_b = review_with(args.extra.read_text("utf-8"))
    brand, cases = bench.load_cases(args.cases)
    if args.only:
        unknown = set(args.only) - {c["id"] for c in cases}
        if unknown:
            print(f"no such case: {', '.join(sorted(unknown))}")
            return 2
        cases = [c for c in cases if c["id"] in args.only]
    left = f"US${purse.left:.4f} left" if purse.path.is_file() else "no ledger (--create-ledger)"
    print(
        f"{len(cases)} cases, {MODEL.label}, at most US${PIECE_USD} an arm with the first design "
        f"counted in both: US${2 * PIECE_USD} a case, US${2 * PIECE_USD * len(cases)} at worst; "
        f"{left} of US${args.budget_usd} for every run of this test"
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
        return run(client, brand, cases, args.out, purse, review_b, bench.render)


if __name__ == "__main__":
    raise SystemExit(main())
