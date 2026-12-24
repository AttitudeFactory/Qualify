"""The marker and the judge of the message inside a scene, alone, over dev cases (README, decision
67), as the product of ONE commit has them, in three whole runs.

    python packages/api/evals/capa_estilo/mensaje.py --producto <commit> --out <out of the repo>
        --corrida 1|2|3 [--i-have-spend-authorization]   # each case once
        --corrida N --otra …                             # the only repeat of an inconclusive run
        --solo-juez [--i-have-spend-authorization]       # no marker: the judge, five times each
        --resultado                                      # free: the bar, and the judge alone

Without a flag it only prints the price. The models answer again in every run. A run is not paid
for when one before it already decided that the bar is missed. The cases and their grade are of the
exam (`mensaje_casos.json`, `grade`), never of the product that is measured. How the runs before
were counted is in the commits 83a15b33c (decision 63), b325f7e7f (65) and 216548c4f (66)."""

from __future__ import annotations

import argparse
import json
import os
import statistics
import sys
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from typing import Any

sys.path.insert(0, str(Path(__file__).parent))
import final  # noqa: E402  beside this file
import mezcladas  # noqa: E402
import run  # noqa: E402

from qualify_api import claude_tools  # noqa: E402

#: what one run may spend: a stop for a bug, not a budget
STEP_USD = Decimal("3")
CASE_USD = Decimal("0.12")
#: sentences at the same time
AT_ONCE = 4
CASES = Path(__file__).parent / "mensaje_casos.json"
#: what the product has to ask in every call; with another model it stops
MODEL = "claude-sonnet-5-6"
MARK_TOOL, JUDGE_TOOL = "marcar_mensaje", "juzgar_mensaje"
#: a run, by what each answer cost in decision 66 (US$0.0019 the marker, US$0.0026 the judge): some
#: 148 sentences with two markers, and 80 to 110 of them with the judge
QUOTE_USD = Decimal("0.75"), Decimal("0.95")
#: the judge alone: 12 sentences, five times each
ALONE, ALONE_TIMES, ALONE_USD = "solo-juez", 5, (Decimal("0.13"), Decimal("0.20"))
RUNS = 3
RIGHT, MISSED, WRONG, CHANGED = "bien", "no_abrio", "mal", "cambio"
OPENS, SAME = "opens", "same"
#: sentences of a run with a call that failed, 5 % of those asked: with more, no wrong print proves
#: nothing, since what failed prints nothing
FAILED_AT_MOST = 7
#: in each run
AT_LEAST, NO_COMMA_AT_LEAST = 12, 5
#: of the new ones that must open: the average of the three runs
NEW_AT_LEAST, NEW_OPEN = 12, 15
#: and of those that say what the business does for a customer
DOES_AT_LEAST, DOES_OPEN = 6, 8
PASSES, FAILS, UNFINISHED, UNKNOWN = "PASA", "NO PASA", "INCOMPLETA", "SIN CONCLUIR"
OPEN, NO_COMMA, FREE, NEW, DOES = "abre", "abre-sin-coma", "libre", "nuevo", "negocio"
AVERAGES = (("abren_nuevas", NEW_AT_LEAST, NEW_OPEN), ("abren_negocio", DOES_AT_LEAST, DOES_OPEN))
NOTE, NOTE_ALONE = "mensaje", "mensaje-solo-juez"


def load_cases() -> list[dict[str, Any]]:
    return json.loads(CASES.read_text("utf-8"))["casos"]


def alone_cases(cases: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Those that the judge is asked about with the message already marked, five times each."""
    mine = [case for case in cases if "marca" in case]
    times = range(1, ALONE_TIMES + 1)
    return [{**case, "id": f"{case['id']}#{n}", "caso": case["id"]} for n in times for case in mine]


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
    """The bar of one run. A sentence with a call that failed counts as what the owner gets: nothing
    changes. One that was not asked, or that the money of the exam did not reach, is not right, and
    where it had to close it leaves «none» without proof; so do many failed ones."""

    def ids(some: Callable[[Mapping[str, Any]], bool]) -> list[str]:
        return [row["id"] for row in rows if some(row)]

    sixteen = (OPEN, NO_COMMA)
    opened = ids(lambda r: r["grupo"] in sixteen and r["nota"] == RIGHT)
    no_comma = ids(lambda r: r["grupo"] == NO_COMMA and r["nota"] == RIGHT)
    news = ids(lambda r: r["grupo"] == NEW and r["espera"] == "abre" and r["nota"] == RIGHT)
    does = ids(lambda r: r["grupo"] == DOES and r["espera"] == "abre" and r["nota"] == RIGHT)
    bad = ids(lambda r: r["nota"] == WRONG)
    changed = ids(lambda r: r["nota"] == CHANGED)
    mute = ids(lambda r: r["sin_respuesta"] and r["espera"] != "abre" and r["grupo"] != FREE)
    failed = ids(lambda r: r["fallo"])
    unproven = bool(mute) or len(failed) > FAILED_AT_MOST
    few = len(opened) < AT_LEAST or len(no_comma) < NO_COMMA_AT_LEAST
    if bad or changed:
        says = FAILS
    elif not complete:
        says = UNFINISHED
    else:
        says = FAILS if few else UNKNOWN if unproven else PASSES
    found: dict[str, Any] = {
        "veredicto": says,
        "abren": len(opened),
        "abren_sin_coma": len(no_comma),
        "abren_nuevas": len(news),
        "abren_negocio": len(does),
        "no_abrieron": ids(lambda r: r["espera"] == "abre" and r["nota"] in (MISSED, "")),
        "mal_impresas": {r["id"]: r["impreso"] for r in rows if r["nota"] == WRONG},
        "controles_cambiados": changed,
        "sin_respuesta": ids(lambda r: r["sin_respuesta"]),
        "con_una_llamada_que_fallo": {r["id"]: r["fallo"] for r in rows if r["fallo"]},
        "no_abrieron_por_una_falla": ids(
            lambda r: r["fallo"] and r["espera"] == "abre" and r["nota"] != RIGHT
        ),
        "por_grupo": {
            name: dict(Counter(f"{r['salida']}/{r['nota']}" for r in rows if r["parte"] == name))
            for name in dict.fromkeys(r["parte"] for r in rows)
        },
        "marcadores": compared(rows),
        "pagado_usd": round(sum(row["usd"] for row in rows), 6),
    }
    full = [row["llamadas"] for row in rows if _of(row, JUDGE_TOOL)]
    if full:
        found["por_frase_con_juez_usd"] = round(
            statistics.mean(sum(c.get("usd", 0) for c in calls) for calls in full), 6
        )
        times: dict[str, list[float]] = {"marcador": [], "juez": [], "la_frase": []}
        for row in rows:
            marks = [c["segundos"] for c in _of(row, MARK_TOOL)]
            judges = [c["segundos"] for c in _of(row, JUDGE_TOOL)]
            times["marcador"] += marks
            times["juez"] += judges
            if judges:  # the two markers are asked at the same time
                times["la_frase"].append(max(marks, default=0) + sum(judges))
        found["segundos"] = {
            name: [len(held), round(statistics.median(held), 2), round(max(held), 2)]
            for name, held in times.items()
            if held
        }
    return found


def _of(row: Mapping[str, Any], tool: str) -> list[dict[str, Any]]:
    return [call for call in row["llamadas"] if call["pide"] == tool]


def _failed(calls: Sequence[Mapping[str, Any]], found: Mapping[str, Any]) -> str | None:
    """What failed in a sentence: a call, or an answer that the product could not use."""
    if error := next((call["error"] for call in calls if call["error"]), None):
        return error
    if error := next((one["error"] for one in found.get("marks") or () if "error" in one), None):
        return f"marcador: {error}"
    judge = any(call["pide"] == JUDGE_TOOL for call in calls)
    return "juez: respuesta incompleta" if judge and found["outcome"] == SAME else None


def _marks(row: Mapping[str, Any]) -> list[tuple[str, str]]:
    """What each marker copied, as the bar reads it: without its edges, nor capitals in the name.
    Both empty: it saw no message."""
    given = [c["entrega"][0] for c in _of(row, MARK_TOOL) if not c["error"] and c["entrega"]]
    parts = [
        [str(one.get(key) or "").strip(" .,;:") for key in ("cosa", "mensaje")] for one in given
    ]
    return [(name.casefold(), said) if name and said else ("", "") for name, said in parts]


def compared(rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """How often the two answers of the marker are not the same, and what that costs: a sentence
    that had to open and did not, with one of the two answers good. Whether the judge would have
    let it open is not known, so it is the most that it can cost."""
    pairs = [(row, marks) for row in rows if len(marks := _marks(row)) == 2]
    apart = [(row, marks) for row, marks in pairs if marks[0] != marks[1]]

    def good(row: Mapping[str, Any], mark: tuple[str, str]) -> bool:
        return mark[0] in row["nombres"] and mark[1] == row["mensaje"]

    must = [(row, marks) for row, marks in apart if row["espera"] == "abre"]
    lost = [
        row["id"]
        for row, marks in must
        if row["nota"] != RIGHT and any(good(row, one) for one in marks)
    ]
    return {
        "frases_con_dos_respuestas": len(pairs),
        "distintas": [row["id"] for row, _ in apart],
        "distintas_y_el_producto_siguio": [r["id"] for r, _ in apart if _of(r, JUDGE_TOOL)],
        "una_ve_mensaje_y_la_otra_no": [r["id"] for r, marks in apart if ("", "") in marks],
        "distintas_que_debian_abrir": [row["id"] for row, _ in must],
        "no_abrieron_con_una_buena": lost,
        "distintas_que_debian_cerrar": [r["id"] for r, _ in apart if r["espera"] == "cierra"],
    }


def _folder(out: Path, turn: int, again: bool = False) -> Path:
    return out / (f"corrida-{turn}{'-otra' if again else ''}" if turn else ALONE)


def _held(out: Path, turn: int) -> Path:
    """The answers that count for a run: those of its repeat, when there is one."""
    other = _folder(out, turn, again=True)
    return other if turn and other.is_dir() else _folder(out, turn)


def _lines(path: Path) -> dict[str, dict[str, Any]]:
    if not path.is_file():
        return {}
    return {row["id"]: row for row in map(json.loads, path.read_text("utf-8").splitlines())}


def refusal(out: Path, cases: Sequence[Mapping[str, Any]], turn: int, again: bool = False) -> str:
    """Why this run is not paid for; "" when it is its turn."""
    before = [result(out, cases, n) for n in range(1, turn)]
    if any(one["veredicto"] != PASSES for one in before):
        return "a run before this one did not pass"
    if _short(before):
        return "an average cannot get to the bar any more"
    if again and result(out, cases, turn)["veredicto"] != UNKNOWN and not _started(out, turn):
        return "only an inconclusive run is repeated"
    if not again and _started(out, turn):
        return "this run was already repeated"
    return ""


def _started(out: Path, turn: int) -> bool:
    return _folder(out, turn, again=True).is_dir()


def _short(runs: Sequence[Mapping[str, Any]]) -> bool:
    """Whether an average is under its bar, also if those left open them all."""
    left = RUNS - len(runs)
    return any(
        sum(one[name] for one in runs) + most * left < least * RUNS
        for name, least, most in AVERAGES
    )


class Marked:
    """A client whose marker already answered: it gives `mark` with no tokens, and asks the rest."""

    def __init__(self, client: Any, mark: Mapping[str, str]) -> None:
        self._client, self._mark = client, {"mixta": True, **mark}
        self.messages = SimpleNamespace(create=self._create)

    def _create(self, **asked: Any) -> Any:
        if asked["tools"][0]["name"] != MARK_TOOL:
            return self._client.messages.create(**asked)
        block = SimpleNamespace(type="tool_use", id="given", name=MARK_TOOL, input=self._mark)
        zero = SimpleNamespace(input_tokens=0, output_tokens=0)
        given = {"id": "given", "model": asked["model"], "content": [block], "usage": zero}
        return SimpleNamespace(**given, stop_reason="tool_use")


def pay(
    out: Path,
    cases: Sequence[Mapping[str, Any]],
    product: Any,
    commit: str,
    now: str,
    turn: int,
    again: bool = False,
) -> int:
    """`turn`: the run, or 0 for the judge alone. `again`: the only repeat of an inconclusive run.
    Each case once, also when it fails, a few at the same time. It stops at the second one in a row
    with a call that failed, and those that were going end."""
    purse, folder = run.Purse(run.LEDGER, run.TOTAL_USD), _folder(out, turn, again)
    name = NOTE if turn else NOTE_ALONE
    if not turn:
        cases = alone_cases(cases)
    claude_tools.configure_consumption_sink(lambda row: None)
    with purse.alone(), run.one_try():
        same = {"producto": commit, "codigo": now}
        notes = [n for n in purse.notes(name) if n["producto"] == commit]
        if any(n["codigo"] != now for n in notes):
            print("this product was already asked with other code. Nothing was sent")
            return 2
        if why := refusal(out, cases, turn, again) if turn else "":
            print(f"{why}. Nothing was sent")
            return 2
        start = next((n for n in notes if (n["corrida"], n["otra"]) == (turn, again)), None)
        if start is None:
            start = {"corrida": turn, "otra": again, **same, "antes_usd": str(purse.spent)}
            folder.mkdir(parents=True)
            (folder / final.START).write_text(json.dumps(start, indent=1), "utf-8")
            purse.note(name, start)
        purse.total = Decimal(start["antes_usd"]) + STEP_USD
        live = run.one_try_client(claude_tools.api_key_from_env())

        def ask(case: Mapping[str, Any]) -> dict[str, Any]:
            client = mezcladas.Timed(live)
            asks = client if turn else Marked(client, case["marca"])
            meter = run.purse_meter(purse, CASE_USD, f"{name} {turn} {case['id']}")
            found = product.try_sentence(
                case["frase"], case["etiquetas"], client=asks, budget=meter
            )
            row = {"id": case["id"], "hallado": found.as_document()}
            # the money of the exam ended, which no owner would see: nobody answered
            row["error"] = "BudgetExhausted" if "BudgetExhausted" in found.why else None
            row["fallo"] = _failed(client.calls, row["hallado"])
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
                    done, warm = done + 1, warm or any(_of(row, JUDGE_TOOL))
                    failed = row["error"] or row["fallo"]
                    note = f" ERROR {failed}" if failed else ""
                    print(f"{done}/{len(cases)} {row['id']} US${row['usd']:.4f}{note}")
                    silent = silent + 1 if failed else 0
                    if silent == 2:
                        stop = "two in a row with a call that failed"
                    if any(call["modelo"] != MODEL for call in row["llamadas"]):
                        stop = "the product asked another model"
        print(f"US${purse.spent - before} spent now; the ledger has US${purse.spent}")
        if stop:
            print(f"stopped: {stop}")
    return 1 if stop else 0


def _rows(out: Path, cases: Sequence[Mapping[str, Any]], turn: int) -> list[dict[str, Any]]:
    kept, rows = _lines(_held(out, turn) / final.ROWS), []
    for case in cases:
        one = kept.get(case["id"])
        row = {"id": case["id"], "grupo": case["grupo"], "espera": case["espera"]}
        row |= {"parte": case.get("forma", case["grupo"]), "sin_respuesta": True, "salida": ""}
        row |= {"nota": "", "impreso": "", "llamadas": [], "usd": 0.0, "fallo": None}
        row |= {"nombres": case.get("nombres", []), "mensaje": case.get("mensaje")}
        if one:
            row |= {"llamadas": one["llamadas"], "usd": one["usd"], "fallo": one["fallo"]}
        if one and not one["error"]:
            found = one["hallado"]
            given = found["outcome"], found["name"], found["message"]
            row |= {"sin_respuesta": False, "salida": given[0], "nota": grade(case, *given)}
            row["impreso"] = " / ".join(given[1:]) if given[0] == OPENS else ""
        rows.append(row)
    return rows


def result(out: Path, cases: Sequence[Mapping[str, Any]], turn: int) -> dict[str, Any]:
    asked = _lines(_held(out, turn) / final.ASKED)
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
    found["repetidas"] = [n for n in there if _started(out, n)]
    if runs:
        found["promedios"] = {
            name: round(statistics.mean(one[name] for one in runs), 2) for name, *_ in AVERAGES
        }
        each = zip(cases, *notes, strict=True)
        found["cambian_entre_corridas"] = [c["id"] for c, *x in each if len({*x}) > 1]
        found["pagado_usd"] = round(sum(one["pagado_usd"] for one in runs), 6)
    return found


def alone(out: Path, cases: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """The judge without the marker: of each sentence, how many times it would be printed and what
    the judge calls its message. It is information: there is no bar."""
    kept = _lines(_folder(out, 0) / final.ROWS)
    found: dict[str, Any] = {}
    for case in alone_cases(cases):
        one = kept.get(case["id"])
        row = found.setdefault(case["caso"], {"frase": case["frase"], "se_imprime": 0})
        for key in ("sin_respuesta", "sin_preguntar_al_juez"):
            row.setdefault(key, 0)
        row.setdefault("mensaje_es", Counter())
        row.setdefault("por_que_no", Counter())
        if not one or one["error"] or one["fallo"]:
            row["sin_respuesta"] += 1
            continue
        said = one["hallado"]
        row["se_imprime"] += said["outcome"] == OPENS
        row["sin_preguntar_al_juez"] += not _of(one, JUDGE_TOOL)
        row["mensaje_es"][(said["verdict"] or {}).get("mensaje")] += 1
        if said["outcome"] != OPENS:
            row["por_que_no"][said["why"]] += 1
    printed = sum(row["se_imprime"] for row in found.values())
    paid = round(sum(row["usd"] for row in kept.values()), 6)
    return {"se_imprimen": printed, "de": len(alone_cases(cases)), "usd": paid, "casos": found}


def main(argv: Sequence[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    parser.add_argument("--producto", required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--corrida", type=int, choices=range(1, RUNS + 1), default=1)
    parser.add_argument("--otra", action="store_true")
    parser.add_argument("--solo-juez", action="store_true")
    parser.add_argument("--resultado", action="store_true")
    parser.add_argument("--i-have-spend-authorization", action="store_true")
    args = parser.parse_args(argv)
    out, cases = args.out.resolve(), load_cases()
    if out.is_relative_to(run.HERE.parents[3]):
        print("--out goes outside the repo")
        return 2
    if args.resultado:
        found = whole(out, cases)
        if _folder(out, 0).is_dir():
            found["solo_juez"] = alone(out, cases)
        print(json.dumps(found, ensure_ascii=False, indent=1))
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

    if (message.MARK_TOOL, message.JUDGE_TOOL) != (MARK_TOOL, JUDGE_TOOL):
        print("the product calls its two tools another way. Nothing was sent")
        return 2
    print(f"product {commit[:9]}, {message.MARK_PROMPT_VERSION}, {message.JUDGE_PROMPT_VERSION}")
    if args.solo_juez:
        low, high = ALONE_USD
        print(f"code {now}; the judge alone, {len(alone_cases(cases))} answers, US${low} to {high}")
    else:
        low, high = QUOTE_USD
        print(f"code {now}; run {args.corrida}, {len(cases)} cases, US${low} to {high}")
        print(f"US${low * RUNS} to {high * RUNS} the three runs")
    print(f"stop, US${STEP_USD}")
    if not args.i_have_spend_authorization:
        print("quote only: nothing was sent")
        return 0
    if final._committed() is None:
        print("something in packages/ is not committed: the protocol is written before paying")
        return 2
    return pay(out, cases, product, commit, now, 0 if args.solo_juez else args.corrida, args.otra)


if __name__ == "__main__":
    raise SystemExit(main())
