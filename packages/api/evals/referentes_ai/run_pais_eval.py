"""The COUNTRY of an account by AI (RF-12, m-25119986, prompt `referentes-review-4`).

Spends real money (cents): every batch is a live Messages API call. Run it by hand, never
from CI, with a hard budget:

    uv run --no-sync --with anthropic python packages/api/evals/referentes_ai/run_pais_eval.py \
        --env-file .env --split dev --budget-usd 0.15

Reads `QUALIFY_ANTHROPIC_API_KEY` from the environment or `--env-file`. The gold is
`pais_cases.json` (its `_doc` has the labeling rules): real accounts of the local base, each
reviewed for a Colombian brand of its rubro (`brands`), so a model that copies the brand's
country shows up as errors on the Venezuelan and foreign accounts.

Batches run one after another; before each one the runner estimates its cost from what
the previous ones cost per account (x1.3) and STOPS if it would pass `--budget-usd`. The cap is
an estimate: the last batch may land slightly over it, and a batch whose answer fails after it
was paid is not counted — keep a margin.

Scores (per split), over the accounts the model answered — the country it gave AFTER
`verify_country` (`claimed` = before):

- `precision` = right countries / countries given — strict: a country where the gold is ""
  is wrong. The bar is 0.95 (REFERENTES-RUBRO-001 measured 0.82 with version 3);
- per class (CO, VE, UY, otro = any other country, "" = no se sabe): precision and recall;
- `coverage` = right countries / accounts whose gold has one;
- `dropped_by_code` = countries the model claimed and `verify_country` dropped, split into
  the ones that were wrong (the check saved them) and right (the check cost them);
- `sightings` = the same precision for the free `sightings` source of RF-04 (the country of
  the searches that surfaced the account), for comparison.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from qualify_api.claude_tools import Attribution, ClaudeToolError, ModelConfig
from qualify_api.referentes.ai import (
    REVIEW_BATCH,
    REVIEW_EFFORT,
    REVIEW_MODEL,
    REVIEW_PROMPT_VERSION,
    AccountToReview,
    BrandBrief,
    review_accounts,
)

HERE = Path(__file__).resolve().parent

#: Classes of the report: Qualify's three markets, any other country, and «no se sabe».
MARKETS = ("CO", "VE", "UY")
OTHER = "otro"
UNKNOWN = ""
CLASSES = (*MARKETS, OTHER, UNKNOWN)

#: Cost guess per account before the first batch has been paid (REFERENTES-RUBRO-001:
#: ≈ US$ 0.0013 per account with version 3; doubled to stay on the safe side).
FIRST_GUESS_PER_ACCOUNT = 0.003


def _load_env(path: str | None) -> None:
    if not path:
        return
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        key, sep, value = line.partition("=")
        if sep and not key.strip().startswith("#"):
            os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def account_id(account: dict[str, Any]) -> str:
    return f"{account['network']}:{account['handle']}"


def to_review(account: dict[str, Any]) -> AccountToReview:
    return AccountToReview(
        id=account_id(account),
        network="TikTok" if account["network"] == "tiktok" else "Instagram",
        handle=account["handle"],
        name=account.get("name") or "",
        bio=account.get("bio") or "",
        category=account.get("category") or "",
        followers=account.get("followers"),
        captions=tuple(account.get("captions") or ()),
        hashtags=tuple(account.get("hashtags") or ()),
    )


def klass(code: str) -> str:
    """The report class of a country code."""
    if not code:
        return UNKNOWN
    return code if code in MARKETS else OTHER


def score(
    accounts: list[dict[str, Any]], answers: dict[str, dict[str, Any]], *, field: str = "country"
) -> dict[str, Any]:
    """Country scores of `answers[id][field]` against the gold of `accounts` (answered only)."""
    given = right = known = known_right = 0
    per: dict[str, dict[str, int]] = {c: {"said": 0, "said_ok": 0, "gold": 0} for c in CLASSES}
    wrong: list[str] = []
    for account in accounts:
        answer = answers.get(account_id(account))
        if answer is None:
            continue
        gold, said = account["pais"], answer.get(field) or ""
        known += bool(gold)
        per[klass(gold)]["gold"] += 1
        per[klass(said)]["said"] += 1
        ok = said == gold
        per[klass(said)]["said_ok"] += ok
        if said:
            given += 1
            right += ok
        if gold and ok:
            known_right += 1
        if not ok:
            wrong.append(f"{account_id(account)}: {said or '-'} (gold {gold or '-'})")
    per_class = {
        (c or "no se sabe"): {
            "precision": round(v["said_ok"] / v["said"], 3) if v["said"] else None,
            "recall": round(v["said_ok"] / v["gold"], 3) if v["gold"] else None,
            "said": v["said"],
            "gold": v["gold"],
        }
        for c, v in per.items()
    }
    return {
        "n": sum(1 for a in accounts if account_id(a) in answers),
        "given": given,
        "precision": round(right / given, 3) if given else None,
        "coverage": round(known_right / known, 3) if known else None,
        "per_class": per_class,
        "wrong": wrong,
    }


def dropped_by_code(accounts: list[dict[str, Any]], answers: dict[str, dict[str, Any]]) -> dict:
    saved = cost = 0
    ids: list[str] = []
    for account in accounts:
        answer = answers.get(account_id(account))
        if not answer or not answer["claimed"] or answer["country"]:
            continue
        if answer["claimed"] == account["pais"]:
            cost += 1
            ids.append(f"{account_id(account)}: {answer['claimed']} — check COST it")
        else:
            saved += 1
            ids.append(f"{account_id(account)}: {answer['claimed']} — check saved it")
    return {"saved": saved, "cost": cost, "ids": ids}


def run(
    cases: dict[str, Any], split: str, config: ModelConfig, api_key: str, budget: float
) -> dict[str, Any]:
    brands = {b["id"]: BrandBrief(**b["brand"]) for b in cases["brands"]}
    chosen = [a for a in cases["accounts"] if split == "all" or a["split"] == split]
    answers: dict[str, dict[str, Any]] = {}
    spent = 0.0
    paid_accounts = 0
    stopped = ""
    errors: list[str] = []
    started = time.time()
    for brand_id, brief in brands.items():
        items = [to_review(a) for a in chosen if a["brand"] == brand_id]
        for start in range(0, len(items), REVIEW_BATCH):
            batch = items[start : start + REVIEW_BATCH]
            per_account = spent / paid_accounts if paid_accounts else FIRST_GUESS_PER_ACCOUNT
            estimate = per_account * len(batch) * 1.3
            if spent + estimate > budget:
                stopped = (
                    f"stopped before a batch of {len(batch)} ({brand_id}): spent "
                    f"${spent:.4f} + estimate ${estimate:.4f} > budget ${budget:.2f}"
                )
                break
            try:
                reviews, stats = review_accounts(
                    brief,
                    batch,
                    api_key=api_key,
                    config=config,
                    attribution=Attribution.no_business("eval-referentes-pais"),
                )
            except ClaudeToolError as exc:
                errors.append(str(exc))
                continue
            spent += stats.cost_usd
            paid_accounts += len(batch)
            for r in reviews:
                answers[r.id] = {
                    "country": r.country,
                    "claimed": r.claimed_country,
                    "evidence": r.country_evidence,
                    "rubro": r.rubro,
                    "reason": r.reason,
                }
            print(f"  {brand_id}: {len(batch)} accounts, ${stats.cost_usd:.4f} (now ${spent:.4f})")
        if stopped:
            break
    sightings = {account_id(a): {"country": a.get("sightings_country") or ""} for a in chosen}
    return {
        "split": split,
        "model": config.model_id,
        "effort": config.effort,
        "prompt_version": REVIEW_PROMPT_VERSION,
        "accounts": len(chosen),
        "answered": len(answers),
        "cost_usd": round(spent, 5),
        "cost_per_account_usd": round(spent / paid_accounts, 6) if paid_accounts else None,
        "seconds": round(time.time() - started, 1),
        "stopped": stopped,
        "errors": errors,
        "score": score(chosen, answers),
        "score_claimed": score(chosen, answers, field="claimed"),
        "dropped_by_code": dropped_by_code(chosen, answers),
        "sightings": score(chosen, sightings),
        "answers": answers,
    }


def _print(result: dict[str, Any]) -> None:
    s, c = result["score"], result["score_claimed"]
    print(
        f"\nsplit={result['split']} answered={result['answered']}/{result['accounts']} "
        f"precision={s['precision']} (claimed {c['precision']}) coverage={s['coverage']} "
        f"given={s['given']} ${result['cost_usd']} (${result['cost_per_account_usd']}/cuenta)"
    )
    for name, v in s["per_class"].items():
        print(
            f"  {name:11} precision={v['precision']} recall={v['recall']} "
            f"said={v['said']} gold={v['gold']}"
        )
    d = result["dropped_by_code"]
    print(f"  verify_country dropped: {d['saved']} wrong, {d['cost']} right")
    print(f"  sightings (free) precision={result['sightings']['precision']}")
    for line in s["wrong"]:
        print(f"  wrong: {line}")
    if result["stopped"]:
        print(f"  {result['stopped']}")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--env-file")
    parser.add_argument("--split", choices=("dev", "test", "all"), default="dev")
    parser.add_argument("--budget-usd", type=float, required=True, help="hard cap for this run")
    args = parser.parse_args()
    _load_env(args.env_file)
    api_key = os.environ.get("QUALIFY_ANTHROPIC_API_KEY", "").strip()
    if not api_key:
        print("QUALIFY_ANTHROPIC_API_KEY is not set", file=sys.stderr)
        return 2
    cases = json.loads((HERE / "pais_cases.json").read_text(encoding="utf-8"))
    config = ModelConfig(REVIEW_MODEL, REVIEW_EFFORT)
    result = run(cases, args.split, config, api_key, args.budget_usd)
    _print(result)
    out = HERE / "results" / f"pais-{args.split}-{datetime.now():%Y%m%d-%H%M%S}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\nwrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
