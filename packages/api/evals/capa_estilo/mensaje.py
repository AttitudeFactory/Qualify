"""The marker and the judge of the message inside a scene, alone, over dev cases (README, decision
66), as the product of ONE commit has them, in three whole runs.

    python packages/api/evals/capa_estilo/mensaje.py --producto <commit> --out <out of the repo>
        --corrida 1|2|3 [--i-have-spend-authorization]   # each case once
        --resultado                                      # free: the bar over the runs

Without a flag it only prints the price. Both models answer again in every run. A run is not paid
for when one before it already decided that the bar is missed. The cases and their grade are of the
exam (`mensaje_casos.json`, `grade`), never of the product that is measured. How the runs before
were counted is in the commits 83a15b33c (decision 63) and b325f7e7f (decision 65)."""

from __future__ import annotations

import argparse
import json
import os
import statistics
import sys
import threading
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from decimal import Decimal
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).parent))
import final  # noqa: E402  beside this file
import mezcladas  # noqa: E402
import run  # noqa: E402

from qualify_api import claude_tools  # noqa: E402
from qualify_api.evals import ledger  # noqa: E402

#: what one run may spend: a stop for a bug, not a budget
STEP_USD = Decimal("3")
CASE_USD = Decimal("0.12")
#: sentences at the same time
AT_ONCE = 4
CASES = Path(__file__).parent / "mensaje_casos.json"
#: what the product has to ask in both calls; with another model it stops
MODEL = "claude-sonnet-5-6"
#: a run, as measured in decision 65: US$0.245 the marker and US$0.232 the judge
QUOTE_USD = Decimal("0.45"), Decimal("0.55")
RUNS = 3
RIGHT, MISSED, WRONG, CHANGED = "bien", "no_abrio", "mal", "cambio"
OPENS, SAME = "opens", "same"
#: in each run
AT_LEAST, NO_COMMA_AT_LEAST = 12, 5
#: of the new ones that must open: the average of the three runs
NEW_AT_LEAST, NEW_OPEN = 12, 15
PASSES, FAILS, UNFINISHED, UNKNOWN = "PASA", "NO PASA", "INCOMPLETA", "SIN CONCLUIR"
OPEN, NO_COMMA, FREE, NEW = "abre", "abre-sin-coma", "libre", "nuevo"
NOTE = "mensaje"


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


def judged(rows: Sequence[Mapping[str, Any]], complete: bool = True) -> dict[str, Any]:
    """The bar of one run. A case that nobody answered (network, API, cap) is not right: where it
    had to open it did not, and in the others it leaves «none» without proof."""

    def ids(some: Callable[[Mapping[str, Any]], bool]) -> list[str]:
        return [row["id"] for row in rows if some(row)]

    sixteen = (OPEN, NO_COMMA)
    opened = ids(lambda r: r["grupo"] in sixteen and r["nota"] == RIGHT)
    no_comma = ids(lambda r: r["grupo"] == NO_COMMA and r["nota"] == RIGHT)
    news = ids(lambda r: r["grupo"] == NEW and r["espera"] == "abre" and r["nota"] == RIGHT)
    bad = ids(lambda r: r["nota"] == WRONG)
    changed = ids(lambda r: r["nota"] == CHANGED)
    mute = ids(lambda r: r["sin_respuesta"] and r["espera"] != "abre" and r["grupo"] != FREE)
    few = len(opened) < AT_LEAST or len(no_comma) < NO_COMMA_AT_LEAST
    if bad or changed:
        says = FAILS
    elif not complete:
        says = UNFINISHED
    else:
        says = FAILS if few else UNKNOWN if mute else PASSES
    found: dict[str, Any] = {
        "veredicto": says,
        "abren": len(opened),
        "abren_sin_coma": len(no_comma),
        "abren_nuevas": len(news),
        "no_abrieron": ids(lambda r: r["espera"] == "abre" and r["nota"] in (MISSED, "")),
        "mal_impresas": {r["id"]: r["impreso"] for r in rows if r["nota"] == WRONG},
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


def _folder(out: Path, turn: int) -> Path:
    return out / f"corrida-{turn}"


def _lines(path: Path) -> dict[str, dict[str, Any]]:
    if not path.is_file():
        return {}
    return {row["id"]: row for row in map(json.loads, path.read_text("utf-8").splitlines())}


def refusal(out: Path, cases: Sequence[Mapping[str, Any]], turn: int) -> str:
    """Why this run is not paid for; "" when it is its turn."""
    before = [result(out, cases, n) for n in range(1, turn)]
    if any(one["veredicto"] != PASSES for one in before):
        return "a run before this one did not pass"
    if _short(before):
        return "the average of the new ones cannot get to the bar any more"
    return ""


def _short(runs: Sequence[Mapping[str, Any]]) -> bool:
    """Whether the average of the new ones is under the bar, also if those left open them all."""
    most = sum(one["abren_nuevas"] for one in runs) + NEW_OPEN * (RUNS - len(runs))
    return most < NEW_AT_LEAST * RUNS


class Shared(ledger.Purse):
    """The purse of a run whose sentences are asked at the same time: one line at a time."""

    def __init__(self, name: str, total: Decimal) -> None:
        super().__init__(name, total)
        self._lock = threading.RLock()

    def _entries(self) -> list[dict[str, Any]]:
        with self._lock:
            return super()._entries()

    def _append(self, entry: Mapping[str, Any]) -> None:
        with self._lock:
            super()._append(entry)


def pay(
    out: Path,
    cases: Sequence[Mapping[str, Any]],
    product: Any,
    commit: str,
    now: str,
    turn: int,
) -> int:
    """Each case once, also when it fails, a few at the same time. It stops at the second one in
    a row with no answer, and those that were going end."""
    purse, folder = Shared(run.LEDGER, run.TOTAL_USD), _folder(out, turn)
    claude_tools.configure_consumption_sink(lambda row: None)
    with purse.alone(), run.one_try():
        same = {"producto": commit, "codigo": now}
        notes = [n for n in purse.notes(NOTE) if n["producto"] == commit]
        if any(n["codigo"] != now for n in notes):
            print("this product was already asked with other code. Nothing was sent")
            return 2
        if why := refusal(out, cases, turn):
            print(f"{why}. Nothing was sent")
            return 2
        start = next((n for n in notes if n["corrida"] == turn), None)
        if start is None:
            start = {"corrida": turn, **same, "antes_usd": str(purse.spent)}
            folder.mkdir(parents=True)
            (folder / final.START).write_text(json.dumps(start, indent=1), "utf-8")
            purse.note(NOTE, start)
        purse.total = Decimal(start["antes_usd"]) + STEP_USD
        live = run.one_try_client(claude_tools.api_key_from_env())

        def ask(case: Mapping[str, Any]) -> dict[str, Any]:
            client = mezcladas.Timed(live)
            meter = run.purse_meter(purse, CASE_USD, f"mensaje {turn} {case['id']}")
            found = product.try_sentence(
                case["frase"], case["etiquetas"], client=client, budget=meter
            )
            error = next((c["error"] for c in client.calls if c["error"]), None)
            if "BudgetExhausted" in found.why:
                error = "BudgetExhausted"
            row = {"id": case["id"], "hallado": found.as_document(), "error": error}
            usd = float(meter.spent_usd + meter.reserved_usd)
            return row | {"usd": usd, "llamadas": client.calls}

        asked, silent, before = _lines(folder / final.ASKED), 0, purse.spent
        waiting = [case for case in cases if case["id"] not in asked]
        done, stop, warm, going = len(asked), "", False, set[Future[dict[str, Any]]]()
        with ThreadPoolExecutor(AT_ONCE) as pool:
            while going or (waiting and not stop):
                # one by one until both prompts are in the cache: together, each would write them
                while waiting and not stop and len(going) < (AT_ONCE if warm else 1):
                    if purse.left < CASE_USD * AT_ONCE:
                        stop = f"US${purse.left} left"
                        break
                    case = waiting.pop(0)
                    final._add(folder / final.ASKED, {"id": case["id"]})
                    going.add(pool.submit(ask, case))
                ended, going = wait(going, return_when=FIRST_COMPLETED)
                for one in ended:
                    row = one.result()
                    final._add(folder / final.ROWS, row)
                    done, warm = done + 1, warm or len(row["llamadas"]) > 1
                    note = f" ERROR {row['error']}" if row["error"] else ""
                    print(f"{done}/{len(cases)} {row['id']} US${row['usd']:.4f}{note}")
                    silent = silent + 1 if row["error"] else 0
                    if silent == 2:
                        stop = "two in a row with no answer"
                    if any(call["modelo"] != MODEL for call in row["llamadas"]):
                        stop = "the product asked another model"
        print(f"US${purse.spent - before} spent now; the ledger has US${purse.spent}")
        if stop:
            print(f"stopped: {stop}")
    return 1 if stop else 0


def _rows(out: Path, cases: Sequence[Mapping[str, Any]], turn: int) -> list[dict[str, Any]]:
    kept, rows = _lines(_folder(out, turn) / final.ROWS), []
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


def result(out: Path, cases: Sequence[Mapping[str, Any]], turn: int) -> dict[str, Any]:
    asked = _lines(_folder(out, turn) / final.ASKED)
    return judged(_rows(out, cases, turn), len(asked) == len(cases))


def whole(out: Path, cases: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """The bar over the runs that are there: each one passes, and so does the average of the new
    ones."""
    there = [n for n in range(1, RUNS + 1) if _folder(out, n).is_dir()]
    runs = [result(out, cases, n) for n in there]
    says = [one["veredicto"] for one in runs]
    if FAILS in says or (UNFINISHED not in says and _short(runs)):
        verdict = FAILS
    elif UNKNOWN in says:
        verdict = UNKNOWN
    else:
        verdict = PASSES if says == [PASSES] * RUNS else UNFINISHED
    notes = [[row["nota"] for row in _rows(out, cases, n)] for n in there]
    found: dict[str, Any] = {"veredicto": verdict, "corridas": dict(zip(there, runs, strict=True))}
    if runs:
        news = [one["abren_nuevas"] for one in runs]
        found["abren_nuevas_en_promedio"] = round(statistics.mean(news), 2)
        each = zip(cases, *notes, strict=True)
        found["cambian_entre_corridas"] = [c["id"] for c, *x in each if len({*x}) > 1]
        found["pagado_usd"] = round(sum(one["pagado_usd"] for one in runs), 6)
    return found


def main(argv: Sequence[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    parser.add_argument("--producto", required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--corrida", type=int, choices=range(1, RUNS + 1), default=1)
    parser.add_argument("--resultado", action="store_true")
    parser.add_argument("--i-have-spend-authorization", action="store_true")
    args = parser.parse_args(argv)
    out, cases = args.out.resolve(), load_cases()
    if out.is_relative_to(run.HERE.parents[3]):
        print("--out goes outside the repo")
        return 2
    if args.resultado:
        print(json.dumps(whole(out, cases), ensure_ascii=False, indent=1))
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

    low, high = QUOTE_USD
    print(f"product {commit[:9]}, {message.MARK_PROMPT_VERSION}, {message.JUDGE_PROMPT_VERSION}")
    print(f"code {now}; run {args.corrida}, {len(cases)} cases")
    print(
        f"US${low} to {high} a run, US${low * RUNS} to {high * RUNS} the three; stop, US${STEP_USD}"
    )
    if not args.i_have_spend_authorization:
        print("quote only: nothing was sent")
        return 0
    if final._committed() is None:
        print("something in packages/ is not committed: the protocol is written before paying")
        return 2
    return pay(out, cases, product, commit, now, args.corrida)


if __name__ == "__main__":
    raise SystemExit(main())
