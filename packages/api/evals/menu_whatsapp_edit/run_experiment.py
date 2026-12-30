"""«Pídele un cambio a la IA»: the fictional requests of `cases.json` and `cases_test.json` through
the production function, scored by `qualify_api.evals.menu_edit`, three times, and whether they
meet the proposed minimums. It saves no menu. It spends real money, so it is run by hand, never in
CI:

    just eval-menu-whatsapp-cambios --env-file .env --label base --cap-usd 3.50

A person reads the `written` texts of every case with words that no rule can judge, and of one whole
run: with anything left `to_read` it does not pass. Then, without calling the model nor spending
(run/case, all of them each time), what is right and what says something nobody said:

    just eval-menu-whatsapp-cambios --label base --verdict \\
        --cleared 1/co-tallas --rejected 3/uy-donde
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from qualify_api import claude_tools
from qualify_api.evals.menu_edit import MINIMUMS, TEST, load_cases, score, totals, verdict
from qualify_api.whatsapp.menus import edit_ai
from qualify_api.whatsapp.menus.import_ai import IMPORT_MODEL, ImportUnavailable

HERE = Path(__file__).resolve().parent


def _load_env(path: str | None) -> None:
    if not path or not Path(path).exists():
        return
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        name, sep, value = line.partition("=")
        if sep and name.strip() and not name.strip().startswith("#"):
            os.environ.setdefault(name.strip(), value.strip().strip('"').strip("'"))


def _cases() -> list[dict[str, Any]]:
    own = load_cases(HERE / "cases.json")
    return own + [{**case, "set": TEST} for case in load_cases(HERE / "cases_test.json")]


def _ask(case: dict[str, Any]) -> dict[str, Any]:
    row: dict[str, Any] = {"id": case["id"], "kind": case["kind"], "set": case.get("set", "")}
    try:
        result = edit_ai.edit_menu(
            case["request"],
            case["draft"],
            attribution=claude_tools.Attribution.no_business(edit_ai.FEATURE),
        )
    except ImportUnavailable as exc:
        return row | {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
    return {
        **row,
        **score(case, result),
        "refusal": str(result.refusal or ""),
        "says": result.summary,
        "actions": [f"{type(a).__name__} {a}" for a in result.actions],
    }


def _by_run(name: str, marks: list[str], runs: list[list[dict[str, Any]]]) -> list[set[str]]:
    """`1/co-tallas` → the ids of each run; one that is in no run is a mistake, not ignored."""
    found: list[set[str]] = [set() for _ in runs]
    for mark in marks:
        run, _, case_id = mark.partition("/")
        at = int(run) - 1 if run.isdigit() else -1
        if not 0 <= at < len(runs) or case_id not in {row["id"] for row in runs[at]}:
            raise SystemExit(f"--{name} {mark}: no such run/case, for example 1/co-tallas")
        found[at].add(case_id)
    return found


def _judge(out: Path, cleared: list[str], rejected: list[str]) -> int:
    """The verdict of a stored result, with what a person has read."""
    data = json.loads(out.read_text(encoding="utf-8"))
    runs = data["runs"]
    found = verdict(runs, _by_run("cleared", cleared, runs), _by_run("rejected", rejected, runs))
    data |= {"verdict": found, "cleared": cleared, "rejected": rejected}
    out.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(found, ensure_ascii=False, indent=2))
    return 0 if found["passes"] else 1


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env-file")
    parser.add_argument("--label", required=True)
    parser.add_argument("--runs", type=int, default=int(MINIMUMS["runs"]))
    parser.add_argument("--cap-usd", type=Decimal, default=Decimal("3.50"), help="all the runs")
    parser.add_argument("--only", help="run the cases whose id starts with this")
    parser.add_argument("--verdict", action="store_true", help="judge the stored result again")
    parser.add_argument("--cleared", nargs="*", default=[], help="run/case read and found right")
    parser.add_argument("--rejected", nargs="*", default=[], help="run/case that made something up")
    args = parser.parse_args()
    out = HERE / "results" / f"{args.label}.json"
    if args.verdict:
        return _judge(out, args.cleared, args.rejected)
    _load_env(args.env_file)
    records: list[Any] = []
    claude_tools.configure_consumption_sink(records.append)

    def spent() -> Decimal:
        return sum((r.cost_usd for r in records), Decimal(0))

    runs: list[list[dict[str, Any]]] = []
    capped = False
    for _ in range(args.runs):
        rows: list[dict[str, Any]] = []
        for case in _cases():
            if args.only and not case["id"].startswith(args.only):
                continue
            if spent() + edit_ai.EDIT_BUDGET_USD > args.cap_usd:
                print(f"{spent()} USD spent: the next case could pass the cap", file=sys.stderr)
                capped = True
                break
            before = spent()
            row = _ask(case)
            row["cost_usd"] = str(spent() - before)
            rows.append(row)
            print(json.dumps(row, ensure_ascii=False))
        runs.append(rows)
        if capped:
            break

    summary = {
        "label": args.label,
        "prompt_version": edit_ai.PROMPT_VERSION,
        "model": IMPORT_MODEL.label,
        "model_revisions": sorted({r.model_revision or "" for r in records}),
        "when": datetime.now(UTC).isoformat(timespec="seconds"),
        "capped": capped,
        "runs": [totals(rows) for rows in runs],
        "total_usd": str(spent()),
    }
    out.parent.mkdir(exist_ok=True)
    out.write_text(
        json.dumps({"summary": summary, "runs": runs}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return _judge(out, [], [])


if __name__ == "__main__":
    raise SystemExit(main())
