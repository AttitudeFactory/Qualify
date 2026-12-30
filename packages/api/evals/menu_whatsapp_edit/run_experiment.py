"""«Pídele un cambio a la IA»: the fictional requests of `cases.json` through the production
function, scored by `qualify_api.evals.menu_edit`. It saves no menu. It spends real money, so it
is run by hand, never in CI:

    just eval-menu-whatsapp-cambios --env-file .env --label base --cap-usd 1.50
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
from qualify_api.evals.menu_edit import load_cases, score, totals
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


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env-file")
    parser.add_argument("--label", required=True)
    parser.add_argument("--cap-usd", type=Decimal, default=Decimal("1.50"))
    parser.add_argument("--only", help="run the cases whose id starts with this")
    args = parser.parse_args()
    _load_env(args.env_file)
    records: list[Any] = []
    claude_tools.configure_consumption_sink(records.append)

    def spent() -> Decimal:
        return sum((r.cost_usd for r in records), Decimal(0))

    rows: list[dict[str, Any]] = []
    capped = False
    for case in load_cases(HERE / "cases.json"):
        if args.only and not case["id"].startswith(args.only):
            continue
        if spent() + edit_ai.EDIT_BUDGET_USD > args.cap_usd:
            print(f"{spent()} USD spent: the next case could pass the cap", file=sys.stderr)
            capped = True
            break
        before = spent()
        row: dict[str, Any] = {"id": case["id"], "kind": case["kind"]}
        try:
            result = edit_ai.edit_menu(
                case["request"],
                case["draft"],
                attribution=claude_tools.Attribution.no_business(edit_ai.FEATURE),
            )
        except ImportUnavailable as exc:
            row |= {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
        else:
            row |= {
                **score(case, result),
                "refusal": str(result.refusal or ""),
                "says": result.summary,
                "actions": [f"{type(a).__name__} {a}" for a in result.actions],
            }
        row["cost_usd"] = str(spent() - before)
        rows.append(row)
        print(json.dumps(row, ensure_ascii=False))

    summary = {
        "label": args.label,
        "prompt_version": edit_ai.PROMPT_VERSION,
        "model": IMPORT_MODEL.label,
        "model_revisions": sorted({r.model_revision or "" for r in records}),
        "when": datetime.now(UTC).isoformat(timespec="seconds"),
        "capped": capped,
        **totals(rows),
        "total_usd": str(spent()),
    }
    out = HERE / "results" / f"{args.label}.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(
        json.dumps({"summary": summary, "rows": rows}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 1 if capped else 0


if __name__ == "__main__":
    raise SystemExit(main())
