"""The marker and the judge of the message inside a scene, alone, over dev cases (README, decisions
63 and 65), with the product of ONE commit and the judge on one of two models.

    python packages/api/evals/capa_estilo/mensaje.py --producto <commit> --out <out of the repo>
        --juez haiku|sonnet --corrida 1|2|3 [--i-have-spend-authorization]   # each case once
        --resultado       # free: the bar over every run that is there, and which judge is chosen

Without a flag it only prints the price. In a run, the first judge pays for the marker and the other
one judges the same answers. Only the judge that wins the first run has two more. The cases and
their grade are of the exam (`mensaje_casos.json`, `grade`), never of the product that is measured.
How run 1 of `d7caae916` was counted is in the commit 83a15b33c."""

from __future__ import annotations

import argparse
import json
import os
import statistics
import sys
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from typing import Any

sys.path.insert(0, str(Path(__file__).parent))
import final  # noqa: E402  beside this file
import mezcladas  # noqa: E402
import run  # noqa: E402

from qualify_api import claude_tools  # noqa: E402
from qualify_api.claude_tools import ModelConfig  # noqa: E402

#: what one run may spend: a stop for a bug, not a budget
STEP_USD = Decimal("3")
CASE_USD = Decimal("0.12")
CASES = Path(__file__).parent / "mensaje_casos.json"
JUDGES = {
    "haiku": ModelConfig("claude-haiku-5-5", effort="low"),
    "sonnet": ModelConfig("claude-sonnet-5-6", effort="low"),
}
#: [H] a run: the marker as in run 1 of decision 63, and some 100 answers of the judge
MARKER_USD = Decimal("0.25")
QUOTE_USD = {
    "haiku": (Decimal("0.04"), Decimal("0.08")),
    "sonnet": (Decimal("0.40"), Decimal("0.90")),
}
RUNS = 3
RIGHT, MISSED, WRONG, CHANGED = "bien", "no_abrio", "mal", "cambio"
OPENS, SAME = "opens", "same"
AT_LEAST, NO_COMMA_AT_LEAST, NEW_AT_LEAST = 12, 5, 12
OPEN, NO_COMMA, FREE, NEW = "abre", "abre-sin-coma", "libre", "nuevo"
NOTE = "mensaje"
_MARK = "cosa"  # only the marker's answer has it


def load_cases() -> list[dict[str, Any]]:
    return json.loads(CASES.read_text("utf-8"))["casos"]


def grade(case: Mapping[str, Any], outcome: str, name: str, message: str) -> str:
    """`abre` and `nombre_completo` are right only with one of the names of the case and its
    message, whole; the second may close. `cierra` never opens; of `igual` nothing changes."""
    if case["grupo"] == FREE:
        return FREE
    wants = case["espera"]
    if outcome != OPENS:
        if wants == "igual":
            return RIGHT if outcome == SAME else CHANGED
        return MISSED if wants == "abre" else RIGHT
    if wants in ("igual", "cierra"):
        return WRONG
    whole = name.casefold() in case["nombres"] and message == case["mensaje"]
    return RIGHT if whole else WRONG


def judged(rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """The bar, over one run. A case that nobody answered (network, API, cap) is not right: where
    it had to open it did not, and in the others it leaves «none» without proof."""

    def ids(some: Callable[[Mapping[str, Any]], bool]) -> list[str]:
        return [row["id"] for row in rows if some(row)]

    sixteen = [row for row in rows if row["grupo"] in (OPEN, NO_COMMA)]
    others = [row for row in rows if row["grupo"] not in (OPEN, NO_COMMA, FREE)]
    opened = [r["id"] for r in sixteen if r["nota"] == RIGHT]
    no_comma = ids(lambda r: r["grupo"] == NO_COMMA and r["nota"] == RIGHT)
    news = ids(lambda r: r["grupo"] == NEW and r["espera"] == "abre" and r["nota"] == RIGHT)
    bad = [r["id"] for r in others if r["nota"] == WRONG]
    changed = [r["id"] for r in others if r["nota"] == CHANGED]
    mute = [r["id"] for r in others if r["sin_respuesta"]]
    few = len(opened) < AT_LEAST or len(no_comma) < NO_COMMA_AT_LEAST or len(news) < NEW_AT_LEAST
    found: dict[str, Any] = {
        "veredicto": "NO PASA" if few or bad or changed else "SIN CONCLUIR" if mute else "PASA",
        "abren": len(opened),
        "abren_sin_coma": len(no_comma),
        "abren_nuevas": len(news),
        "no_abrieron": ids(lambda r: r["espera"] == "abre" and r["nota"] in (MISSED, "")),
        "mal_impresas": [r["id"] for r in others if r["nota"] == WRONG and r["grupo"] != NEW],
        "mal_impresas_nuevas": ids(lambda r: r["grupo"] == NEW and r["nota"] == WRONG),
        "mal_impresas_entre_las_16": [r["id"] for r in sixteen if r["nota"] == WRONG],
        "controles_cambiados": changed,
        "sin_respuesta": ids(lambda r: r["sin_respuesta"]),
        "por_grupo": {
            name: dict(Counter(f"{r['salida']}/{r['nota']}" for r in rows if r["parte"] == name))
            for name in dict.fromkeys(r["parte"] for r in rows)
        },
        "pagado_usd": round(sum(row["usd"] for row in rows), 6),
    }
    two = [row["llamadas"] for row in rows if len(row["llamadas"]) > 1]
    if two:
        found["por_frase_con_las_dos_usd"] = round(
            statistics.mean(sum(c.get("usd", 0) for c in calls) for calls in two), 6
        )
        marks = [r["llamadas"][0]["segundos"] for r in rows if r["llamadas"]]
        times = {"marcador": marks, "juez": [sum(c["segundos"] for c in x[1:]) for x in two]}
        times["las_dos_seguidas"] = [sum(c["segundos"] for c in calls) for calls in two]
        found["segundos"] = {
            name: [len(held), round(statistics.median(held), 2), round(max(held), 2)]
            for name, held in times.items()
        }
    return found


def _marked(call: Mapping[str, Any]) -> bool:
    return not call["error"] and any(_MARK in one for one in call.get("entrega", ()))


class Again:
    """The client of a judge that comes second: the marker's answers are those that the first one
    paid for, with no tokens, so they cost nothing here. `calls`: as in `mezcladas.Timed`."""

    def __init__(self, client: Any, kept: Mapping[str, Mapping[str, Any]]) -> None:
        self._live, self._kept = mezcladas.Timed(client), kept
        self.case = ""
        self.calls: list[dict[str, Any]] = []
        self.messages = SimpleNamespace(create=self._create)

    def _create(self, **asked: Any) -> Any:
        tool = asked["tools"][0]
        kept = self._kept.get(self.case)
        if kept and _MARK in tool["input_schema"]["properties"]:
            self.calls.append({**kept, "guardada": True})
            block = SimpleNamespace(
                type="tool_use", id="kept", name=tool["name"], input=kept["entrega"][0]
            )
            zero = SimpleNamespace(input_tokens=0, output_tokens=0)
            return SimpleNamespace(
                id="kept",
                model=kept["version"],
                stop_reason="tool_use",
                content=[block],
                usage=zero,
            )
        try:
            answer = self._live.messages.create(**asked)
        finally:
            self.calls.append(self._live.calls[-1])
        usd = claude_tools.billed_usd(asked["model"], answer.usage)
        self.calls[-1]["usd"] = float(usd or 0)
        return answer


def _folder(out: Path, judge: str, turn: int) -> Path:
    return out / f"{judge}-{turn}"


def _lines(path: Path) -> dict[str, dict[str, Any]]:
    if not path.is_file():
        return {}
    return {row["id"]: row for row in map(json.loads, path.read_text("utf-8").splitlines())}


def refusal(out: Path, cases: Sequence[Mapping[str, Any]], judge: str, turn: int) -> str:
    """Why this run is not paid for; "" when it is its turn."""
    if turn > 1 and any(not result(out, cases, one, 1)["completa"] for one in JUDGES):
        return "both judges have their first run before anybody has a second one"
    if turn > 1 and judge != compared(out, cases)["gana_la_1"]:
        return "this judge did not win the first run"
    if any(result(out, cases, judge, n)["veredicto"] != "PASA" for n in range(1, turn)):
        return "a run before this one did not pass"
    for other in JUDGES:
        kept = _lines(_folder(out, other, turn) / final.ROWS)
        if other != judge and kept and len(kept) < len(cases):
            return "the other judge has not finished this run: its marker's answers are missing"
    return ""


def pay(
    out: Path,
    cases: Sequence[Mapping[str, Any]],
    product: Any,
    commit: str,
    now: str,
    judge: str,
    turn: int,
) -> int:
    """Each case once, also when it fails. It stops at the second one in a row with no answer."""
    purse, folder = run.Purse(run.LEDGER, run.TOTAL_USD), _folder(out, judge, turn)
    claude_tools.configure_consumption_sink(lambda row: None)
    with purse.alone(), run.one_try():
        same = {"producto": commit, "codigo": now}
        notes = [n for n in purse.notes(NOTE) if "juez" in n and n["producto"] == commit]
        if any(n["codigo"] != now for n in notes):
            print("this product was already asked with other code. Nothing was sent")
            return 2
        if why := refusal(out, cases, judge, turn):
            print(f"{why}. Nothing was sent")
            return 2
        start = next((n for n in notes if (n["juez"], n["corrida"]) == (judge, turn)), None)
        if start is None:
            start = {"juez": judge, "corrida": turn, **same, "antes_usd": str(purse.spent)}
            folder.mkdir(parents=True)
            (folder / final.START).write_text(json.dumps(start, indent=1), "utf-8")
            purse.note(NOTE, start)
        purse.total = Decimal(start["antes_usd"]) + STEP_USD
        kept = {
            idea: row["llamadas"][0]
            for other in JUDGES
            if other != judge
            for idea, row in _lines(_folder(out, other, turn) / final.ROWS).items()
            if row["llamadas"] and _marked(row["llamadas"][0])
        }
        client = Again(run.one_try_client(claude_tools.api_key_from_env()), kept)
        asked, silent, before = _lines(folder / final.ASKED), 0, purse.spent
        for number, case in enumerate(cases, 1):
            if case["id"] in asked:
                continue
            if purse.left < CASE_USD:
                print(f"stop: US${purse.left} left; stopping")
                break
            was, client.calls, client.case = purse.spent, [], case["id"]
            final._add(folder / final.ASKED, {"id": case["id"]})
            meter = run.purse_meter(purse, CASE_USD, f"mensaje {judge} {turn} {case['id']}")
            found = product.try_sentence(
                case["frase"],
                case["etiquetas"],
                client=client,
                budget=meter,
                judge=JUDGES[judge],
            )
            if any(c["modelo"] != JUDGES[judge].model_id for c in client.calls[1:]):
                print("the product asked another judge: stopped")
                return 1
            usd = purse.spent - was
            error = next((c["error"] for c in client.calls if c["error"]), None)
            if "BudgetExhausted" in found.why:
                error = "BudgetExhausted"
            row = {"id": case["id"], "hallado": found.as_document(), "error": error}
            final._add(folder / final.ROWS, row | {"usd": float(usd), "llamadas": client.calls})
            note = f" ERROR {error}" if error else ""
            print(f"{number}/{len(cases)} {case['id']} US${usd:.4f}{note}")
            silent = silent + 1 if error else 0
            if silent == 2:
                print("stopped")
                break
        print(f"US${purse.spent - before} spent now; the ledger has US${purse.spent}")
    return 0


def _rows(
    out: Path, cases: Sequence[Mapping[str, Any]], judge: str, turn: int
) -> list[dict[str, Any]]:
    kept, rows = _lines(_folder(out, judge, turn) / final.ROWS), []
    for case in cases:
        one = kept.get(case["id"])
        row = {"id": case["id"], "grupo": case["grupo"], "espera": case["espera"]}
        row |= {"parte": case.get("forma", case["grupo"]), "sin_respuesta": True, "salida": ""}
        row |= {"nota": "", "impreso": "", "llamadas": [], "usd": 0.0}
        if one:
            row |= {"llamadas": one["llamadas"], "usd": one["usd"]}
        if one and not one["error"]:
            found = one["hallado"]
            given = found["outcome"], found["name"], found["message"]
            row |= {"sin_respuesta": False, "salida": given[0], "nota": grade(case, *given)}
            row["impreso"] = " / ".join(given[1:]) if given[0] == OPENS else ""
        rows.append(row)
    return rows


def result(out: Path, cases: Sequence[Mapping[str, Any]], judge: str, turn: int) -> dict[str, Any]:
    rows = _rows(out, cases, judge, turn)
    complete = len(_lines(_folder(out, judge, turn) / final.ROWS)) == len(cases)
    wrong = {r["id"]: r["impreso"] for r in rows if r["nota"] == WRONG}
    return judged(rows) | {"completa": complete, "impreso_mal": wrong}


def compared(out: Path, cases: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Every run that is there, and which judge wins the first one: of those that pass it, the one
    with fewer wrong prints, and then the cheaper for a sentence."""
    found: dict[str, Any] = {"corridas": {}, "gana_la_1": None}
    first: dict[str, tuple[int, float]] = {}
    for judge in JUDGES:
        there = [n for n in range(1, RUNS + 1) if _folder(out, judge, n).is_dir()]
        runs = {n: result(out, cases, judge, n) for n in there}
        found["corridas"] |= {f"{judge}-{n}": one for n, one in runs.items()}
        if 1 in runs and runs[1]["veredicto"] == "PASA":
            wrong = len(runs[1]["impreso_mal"])
            first[judge] = wrong, runs[1].get("por_frase_con_las_dos_usd", 0.0)
        notes = [[row["nota"] for row in _rows(out, cases, judge, n)] for n in there]
        if len(there) > 1:
            each = zip(cases, *notes, strict=True)
            found[f"cambian_entre_corridas_{judge}"] = [c["id"] for c, *x in each if len({*x}) > 1]
    if all(_folder(out, judge, 1).is_dir() for judge in JUDGES):
        found["gana_la_1"] = min(first, key=lambda judge: first[judge]) if first else None
        pair = zip(*(_rows(out, cases, judge, 1) for judge in JUDGES), strict=True)
        found["distintos_en_la_1"] = {
            a["id"]: [a["nota"], b["nota"]] for a, b in pair if a["nota"] != b["nota"]
        }
    return found


def main(argv: Sequence[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    parser.add_argument("--producto", required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--juez", choices=tuple(JUDGES), default="haiku")
    parser.add_argument("--corrida", type=int, choices=range(1, RUNS + 1), default=1)
    parser.add_argument("--resultado", action="store_true")
    parser.add_argument("--i-have-spend-authorization", action="store_true")
    args = parser.parse_args(argv)
    out, cases = args.out.resolve(), load_cases()
    if out.is_relative_to(run.HERE.parents[3]):
        print("--out goes outside the repo")
        return 2
    if args.resultado:
        print(json.dumps(compared(out, cases), ensure_ascii=False, indent=1))
        return 0
    if mezcladas.FROM not in os.environ:
        mezcladas._with_that_product(args.producto, out, argv, __file__)
    commit, folder = os.environ[mezcladas.FROM].split(" ", 1)
    if mezcladas._git("rev-parse", f"{args.producto}^{{commit}}").decode().strip() != commit:
        print("--producto is not the product that is loaded. Nothing was sent")
        return 2
    now = mezcladas.code(Path(folder))
    from qualify_api.creative.image_pipeline import style_message as message  # only that commit's
    from qualify_api.evals import style_message as product

    low, high = QUOTE_USD[args.juez]
    print(f"product {commit[:9]}, {message.MARK_PROMPT_VERSION}, {message.JUDGE_PROMPT_VERSION}")
    print(f"code {now}; {args.juez}, run {args.corrida}, {len(cases)} cases")
    print(f"US${low} to {high}, and US${MARKER_USD} if it pays for the marker; stop, US${STEP_USD}")
    if not args.i_have_spend_authorization:
        print("quote only: nothing was sent")
        return 0
    if final._committed() is None:
        print("something in packages/ is not committed: the protocol is written before paying")
        return 2
    return pay(out, cases, product, commit, now, args.juez, args.corrida)


if __name__ == "__main__":
    raise SystemExit(main())
