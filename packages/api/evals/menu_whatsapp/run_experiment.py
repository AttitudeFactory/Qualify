"""«Arma mi menú»: the fictional businesses of `cases.json` through the production service,
scored by `qualify_api.evals.menu_proposal`. A case's `page` goes in as a web page with no
network. It spends real money, so it is run by hand, never in CI:

    just eval-menu-whatsapp --env-file .env --label base --cap-usd 1.00
"""

from __future__ import annotations

import argparse
import html
import json
import os
import sys
from collections.abc import Callable
from dataclasses import asdict
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from qualify_api import claude_tools
from qualify_api.evals.menu_proposal import load_cases, score
from qualify_api.whatsapp.menus import propose_ai
from qualify_api.whatsapp.menus.import_ai import (
    IMPORT_MODEL,
    FetchedPage,
    ImportSource,
    ImportUnavailable,
    SourceUnsupported,
)
from qualify_api.whatsapp.menus.starter import StarterFacts

HERE = Path(__file__).resolve().parent


def _load_env(path: str | None) -> None:
    if not path or not Path(path).exists():
        return
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        name, sep, value = line.partition("=")
        if sep and name.strip() and not name.strip().startswith("#"):
            os.environ.setdefault(name.strip(), value.strip().strip('"').strip("'"))


def _fetch(page: str) -> Callable[[str], FetchedPage]:
    body = f"<html><body><p>{html.escape(page)}</p></body></html>".encode()
    return lambda url: FetchedPage(url, "text/html", "utf-8", body)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env-file")
    parser.add_argument("--label", required=True)
    parser.add_argument("--cap-usd", type=Decimal, default=Decimal("1.00"))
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
        if spent() + propose_ai.PROPOSE_BUDGET_USD > args.cap_usd:
            print(f"{spent()} USD spent: the next case could pass the cap", file=sys.stderr)
            capped = True
            break
        page = case.get("page", "")
        before = spent()
        try:
            proposal = propose_ai.propose_menu(
                case["description"],
                facts=StarterFacts(**case["facts"]),
                source=ImportSource(url="https://ejemplo.com") if page else None,
                fetch=_fetch(page),
                attribution=claude_tools.Attribution.no_business(propose_ai.FEATURE),
            )
        except (ImportUnavailable, SourceUnsupported) as exc:
            row = {"id": case["id"], "ok": False, "error": f"{type(exc).__name__}: {exc}"}
        else:
            row = {
                "id": case["id"],
                **score(case, proposal),
                "warnings": [asdict(w) for w in proposal.warnings],
                "source_steps": sorted(proposal.source_steps),
                "definition": proposal.definition.model_dump(mode="json"),
                "form": proposal.form_draft,
            }
        row["cost_usd"] = str(spent() - before)
        rows.append(row)
        shown = {k: v for k, v in row.items() if k not in ("definition", "form")}
        print(json.dumps(shown, ensure_ascii=False))

    summary = {
        "label": args.label,
        "prompt_version": propose_ai.PROMPT_VERSION,
        "model": IMPORT_MODEL.label,
        "model_revisions": sorted({r.model_revision or "" for r in records}),
        "when": datetime.now(UTC).isoformat(timespec="seconds"),
        "cases": len(rows),
        "capped": capped,
        "ok": sum(row["ok"] for row in rows),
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
