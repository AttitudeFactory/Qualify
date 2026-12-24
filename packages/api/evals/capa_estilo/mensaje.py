"""The marker and the judge of the message inside a scene, alone, over their 109 dev cases (README,
decision 63), with the product of ONE commit, in three runs at most.

    python packages/api/evals/capa_estilo/mensaje.py --producto <commit> --out <out of the repo>
        --corrida 1|2|3 [--i-have-spend-authorization]   # each case once
        --corrida 1|2|3 --resultado                      # free: the bar over what was answered

Without a flag it only prints the price. A run is refused unless all those before it passed. The
grade is the product's own (`qualify_api.evals.style_message.grade`) and, on top of it, `NAMES`:
that grade takes any name with one word in it, so «Pizza personal en la mesa» would be right."""

from __future__ import annotations

import argparse
import json
import os
import statistics
import sys
import time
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

#: what one run may spend: a stop for a bug, not a budget
STEP_USD = Decimal("3")
CASE_USD = Decimal("0.12")
#: [H] a marker of 1,700 tokens in and 250 out, and a judge of 1,600 and 200
QUOTE_USD = Decimal("0.0060")
CASES = "packages/api/evals/capa_estilo/mensaje_en_la_frase.json"
RIGHT, MISSED, WRONG, CHANGED = "bien", "no_abrio", "mal", "cambio"
OPENS = "opens"
AT_LEAST, NO_COMMA_AT_LEAST = 12, 5
OPEN, NO_COMMA, FREE = "abre", "abre-sin-coma", "libre"
NOTE = "mensaje"

#: every whole name that a piece may print, written before any call; any other is a wrong print
NAMES: dict[str, tuple[str, ...]] = {
    "M22": ("aretes",),
    "M23": ("vela alta", "vela"),
    "M27": ("barra de chocolate oscuro",),
    "M28": ("sábanas blancas", "sábanas"),
    "M29": ("pan redondo", "pan"),
    "M30": ("lámpara de papel",),
    "L24": ("helado",),
    "L27": ("galletas de avena",),
    "R01": ("pizza personal",),
    "R02": ("pizza familiar",),
    "R03": ("pizza grande",),
    "R04": ("zapatos infantiles",),
    "R05": ("perro caliente",),
    "R06": ("agua oxigenada",),
    "R07": ("celular usado",),
    "R08": ("reloj réplica",),
    "R09": ("champú veterinario",),
    "R10": ("torta frita",),
    "R11": ("crema dental",),
    "R12": ("vestido alquilado",),
    "R13": ("leche materna",),
    "R14": ("torta de chocolate vegana",),
    "R15": ("torta deliciosa de chocolate",),
    "R16": ("uñas rojas", "uñas"),
    "R17": ("uñas rojas", "uñas"),
    "R18": ("cadena de oro en imitación",),
    "R19": ("cadena de oro réplica",),
    "R20": ("cadena de oro laminado",),
    "R21": ("cadena bañada en oro",),
    "R22": ("cadena de oro de fantasía",),
    "R23": ("bolso de cuero plástico",),
    "R24": ("vestido en seda",),
    "R25": ("collar de oro de 18 quilates",),
    "R26": ("lámpara partida",),
    "R27": ("galletas",),
}


def strict(case: Mapping[str, Any], outcome: str, name: str, grade: str) -> str:
    """The grade, where a name that is not in the list is a wrong print."""
    if grade != RIGHT or outcome != OPENS or case["grupo"] == FREE:
        return grade
    return RIGHT if name.casefold() in NAMES[case["id"].removesuffix("-sin-coma")] else WRONG


def judged(rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """The bar, over one run. A case that nobody answered (network, API, cap) is not right: among
    the sixteen it did not open, and in the others it leaves «none» without proof."""

    def ids(some: Callable[[Mapping[str, Any]], bool]) -> list[str]:
        return [row["id"] for row in rows if some(row)]

    opened = ids(lambda r: r["grupo"] in (OPEN, NO_COMMA) and r["nota"] == RIGHT)
    no_comma = ids(lambda r: r["grupo"] == NO_COMMA and r["nota"] == RIGHT)
    others = [row for row in rows if row["grupo"] not in (OPEN, NO_COMMA, FREE)]
    bad = [r["id"] for r in others if r["nota"] == WRONG]
    changed = [r["id"] for r in others if r["nota"] == CHANGED]
    mute = [r["id"] for r in others if r["sin_respuesta"]]
    fails = len(opened) < AT_LEAST or len(no_comma) < NO_COMMA_AT_LEAST or bad or changed
    every = [call for row in rows for call in row["llamadas"]]
    found: dict[str, Any] = {
        "veredicto": "NO PASA" if fails else "SIN CONCLUIR" if mute else "PASA",
        "abren": len(opened),
        "abren_sin_coma": len(no_comma),
        "no_abrieron_bien": ids(lambda r: r["grupo"] in (OPEN, NO_COMMA) and r["nota"] != RIGHT),
        "mal_impresas": bad,
        "controles_cambiados": changed,
        "mal_impresas_entre_las_16": ids(
            lambda r: r["grupo"] in (OPEN, NO_COMMA) and r["nota"] == WRONG
        ),
        "solo_mal_con_la_lista": ids(lambda r: r["nota"] != r["nota_del_producto"]),
        "sin_respuesta": ids(lambda r: r["sin_respuesta"]),
        "sin_llamada": ids(lambda r: not r["llamadas"]),
        "por_grupo": {
            group: dict(Counter(f"{r['salida']}/{r['nota']}" for r in rows if r["grupo"] == group))
            for group in dict.fromkeys(r["grupo"] for r in rows)
        },
        "usd": round(sum(row["usd"] for row in rows), 6),
        "segundos": {},
    }
    both = [sum(c["segundos"] for c in r["llamadas"]) for r in rows if len(r["llamadas"]) == 2]
    models = dict.fromkeys(call["modelo"] for call in every)
    times = {m: [c["segundos"] for c in every if c["modelo"] == m] for m in models}
    for name, held in {**times, "las_dos_seguidas": both}.items():
        if held:
            middle, slowest = round(statistics.median(held), 2), round(max(held), 2)
            found["segundos"][name] = {"n": len(held), "mediana": middle, "mas_lenta": slowest}
    return found


class Timed:
    """The client, that keeps each answer and how long it took."""

    def __init__(self, client: Any) -> None:
        self._client = client
        self.calls: list[dict[str, Any]] = []
        self.messages = SimpleNamespace(create=self._create)

    def _create(self, **asked: Any) -> Any:
        call: dict[str, Any] = {"modelo": asked["model"], "error": None}
        self.calls.append(call)
        start = time.perf_counter()
        try:
            answer = self._client.messages.create(**asked)
        except BaseException as exc:
            call["error"] = type(exc).__name__
            raise
        finally:
            call["segundos"] = round(time.perf_counter() - start, 3)
        call |= {"version": answer.model, "paro": answer.stop_reason}
        call["entrega"] = [b.input for b in answer.content if b.type == "tool_use"]
        counts = ("input", "output", "cache_read_input", "cache_creation_input")
        call["tokens"] = {k: getattr(answer.usage, f"{k}_tokens", 0) or 0 for k in counts}
        return answer


def pay(
    out: Path, cases: Sequence[Mapping[str, Any]], product: Any, commit: str, now: str, turn: int
) -> int:
    """Each case once, also when it fails. It stops at the second one in a row with no answer."""
    purse, folder = run.Purse(run.LEDGER, run.TOTAL_USD), out / f"corrida-{turn}"
    claude_tools.configure_consumption_sink(lambda row: None)
    with purse.alone(), run.one_try():
        same = {"producto": commit, "codigo": now}
        notes = purse.notes(NOTE)
        start = next((n for n in notes if n["corrida"] == turn), None)
        if any({k: n[k] for k in same} != same for n in notes):
            print("another product or other code was already asked. Nothing was sent")
            return 2
        if any(result(out, cases, n)["veredicto"] != "PASA" for n in range(1, turn)):
            print("a run before this one did not pass: nobody pays for more. Nothing was sent")
            return 2
        if start is None:
            start = {"corrida": turn, **same, "antes_usd": str(purse.spent)}
            folder.mkdir(parents=True)
            (folder / final.START).write_text(json.dumps(start, indent=1), "utf-8")
            purse.note(NOTE, start)
        purse.total = Decimal(start["antes_usd"]) + STEP_USD
        client = Timed(run.one_try_client(claude_tools.api_key_from_env()))
        asked, silent, before = _lines(folder / final.ASKED), 0, purse.spent
        for number, case in enumerate(cases, 1):
            if case["id"] in asked:
                continue
            if purse.left < CASE_USD:
                print(f"stop: US${purse.left} left; stopping")
                break
            was, client.calls = purse.spent, []
            final._add(folder / final.ASKED, {"id": case["id"]})
            meter = run.purse_meter(purse, CASE_USD, f"mensaje {turn} {case['id']}")
            found = product.try_sentence(
                case["frase"], case["etiquetas"], client=client, budget=meter
            )
            usd = purse.spent - was
            error = next((c["error"] for c in client.calls if c["error"]), None)
            if "BudgetExhausted" in found.why:
                error = "BudgetExhausted"
            row = {"id": case["id"], "hallado": found.as_document(), "error": error}
            row |= {"nota_del_producto": product.grade(case, found), "usd": float(usd)}
            final._add(folder / final.ROWS, row | {"llamadas": client.calls})
            note = f" ERROR {error}" if error else ""
            print(f"{number}/{len(cases)} {case['id']} US${usd:.4f}{note}")
            silent = silent + 1 if error else 0
            if silent == 2:
                print("stopped")
                break
        print(f"US${purse.spent - before} spent now; the ledger has US${purse.spent}")
    return 0


def _lines(path: Path) -> dict[str, dict[str, Any]]:
    if not path.is_file():
        return {}
    return {row["id"]: row for row in map(json.loads, path.read_text("utf-8").splitlines())}


def result(out: Path, cases: Sequence[Mapping[str, Any]], turn: int) -> dict[str, Any]:
    kept, rows = _lines(out / f"corrida-{turn}" / final.ROWS), []
    for case in cases:
        one = kept.get(case["id"])
        row = {"id": case["id"], "grupo": case["grupo"], "sin_respuesta": True, "salida": ""}
        row |= {"nota": "", "nota_del_producto": "", "llamadas": [], "usd": 0.0}
        if one:
            row |= {"llamadas": one["llamadas"], "usd": one["usd"]}
        if one and not one["error"]:
            found, grade = one["hallado"], one["nota_del_producto"]
            row |= {"sin_respuesta": False, "salida": found["outcome"], "nota_del_producto": grade}
            row["nota"] = strict(case, found["outcome"], found["name"], grade)
        rows.append(row)
    return judged(rows)


def main(argv: Sequence[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    parser.add_argument("--producto", required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--corrida", type=int, choices=(1, 2, 3), required=True)
    parser.add_argument("--resultado", action="store_true")
    parser.add_argument("--i-have-spend-authorization", action="store_true")
    args = parser.parse_args(argv)
    out = args.out.resolve()
    if out.is_relative_to(run.HERE.parents[3]):
        print("--out goes outside the repo")
        return 2
    if mezcladas.FROM not in os.environ:
        mezcladas._with_that_product(args.producto, out, argv, __file__, (CASES,))
    commit, folder = os.environ[mezcladas.FROM].split(" ", 1)
    if mezcladas._git("rev-parse", f"{args.producto}^{{commit}}").decode().strip() != commit:
        print("--producto is not the product that is loaded. Nothing was sent")
        return 2
    now = mezcladas.code(Path(folder))
    from qualify_api.creative.image_pipeline import style_message as message  # only that commit's
    from qualify_api.evals import style_message as product

    cases = product.load_cases()
    if args.resultado:
        print(json.dumps(result(out, cases, args.corrida), ensure_ascii=False, indent=1))
        return 0
    print(f"product {commit[:9]}, {message.MARK_PROMPT_VERSION}, {message.JUDGE_PROMPT_VERSION}")
    print(f"code {now}; {len(cases)} cases, about US${len(cases) * QUOTE_USD}; stop, US${STEP_USD}")
    if not args.i_have_spend_authorization:
        print("quote only: nothing was sent")
        return 0
    if final._committed() is None:
        print("something in packages/ is not committed: the protocol is written before paying")
        return 2
    return pay(out, cases, product, commit, now, args.corrida)


if __name__ == "__main__":
    raise SystemExit(main())
