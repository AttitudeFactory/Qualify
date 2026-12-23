"""Haiku 4.5 vs Sonnet 5 on the referentes review (`qualify_api.referentes.ai`).

Spends real money (cents): every case is a live Messages API call. Run it by hand, never
from CI:

    uv run --no-sync --with anthropic python packages/api/evals/referentes_ai/run_eval.py \
        --env-file .env --repeats 2

Reads `QUALIFY_ANTHROPIC_API_KEY` from the environment or `--env-file`. Writes the raw
answers and the scores to `results/<timestamp>.json` next to this file and prints a table.

Scoring (the gold labels in `cases.json` are the spec — see its `_doc`); only accounts
labeled y or n count, m is ambiguous and never scored:

- `precision` = y kept / everything scored that was kept — what the operator sees is on
  topic;
- `recall` = y kept / y — good referentes are not thrown away (the costlier error: a
  dropped referente is never seen again, a kept bad one is one swipe);
- `traps` = n kept — the error this feature exists to prevent;
- `kind` = the `tipo` is within the accepted set, over accounts that label one;
- `answered` = accounts the model returned a verdict for / accounts asked about.

Rubro and country (REFERENTES-RUBRO-001, prompts `referentes-review-2` and `-3`), per
dev/test split of the gold labels (see `cases.json` `_doc`), over every account occurrence:

- `rubro_accuracy` = answered rubro == gold rubro, over answered accounts; per gold class
  too, with the confusion matrix (gold -> answered);
- `pais_precision` = answered country == gold country, over accounts the model gave one
  for — strict: a country where the gold is "" (the texts do not say) counts as wrong,
  since an invented country is the costly error; `pais_precision_known` only over accounts
  whose gold has one;
- `pais_coverage` = right countries / accounts whose gold has one.
"""

from __future__ import annotations

import argparse
import json
import os
import statistics
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from typing import Any

from qualify_api.claude_tools import Attribution, ClaudeToolError, ModelConfig
from qualify_api.referentes.ai import (
    REVIEW_BATCH,
    REVIEW_PROMPT_VERSION,
    AccountToReview,
    BrandBrief,
    review_accounts,
)

HERE = Path(__file__).resolve().parent

CONFIGS = {
    "sonnet-5.6@low": ModelConfig("claude-sonnet-5-6", "low"),
    "haiku-4.5": ModelConfig("claude-haiku-4-5"),
    "sonnet-5@low": ModelConfig("claude-sonnet-5", "low"),
    "sonnet-5@medium": ModelConfig("claude-sonnet-5", "medium"),
}


def _load_env(path: str | None) -> None:
    if not path:
        return
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        key, sep, value = line.partition("=")
        if sep and not key.strip().startswith("#"):
            os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def _items(case: dict[str, Any]) -> list[AccountToReview]:
    return [
        AccountToReview(
            id=f"{a['network']}:{a['handle']}",
            network="TikTok" if a["network"] == "tiktok" else "Instagram",
            handle=a["handle"],
            bio=a.get("bio") or "",
            category=a.get("category") or "",
            followers=a.get("followers"),
            captions=tuple(a.get("captions") or ()),
        )
        for a in case["accounts"]
    ]


class Budget:
    """A hard cap on what one run may spend (RF-12, 2026-11-30): before each batch, the
    batch's estimated cost (the cost per account so far, x1.3) must fit. Run the cases
    sequentially when a budget is set, so the check sees every batch paid before it."""

    #: before the first paid batch (REFERENTES-PAIS-001 measured ≈ US$ 0.0015–0.0019).
    FIRST_GUESS_PER_ACCOUNT = 0.003

    def __init__(self, cap: float | None) -> None:
        self.cap = cap
        self.spent = 0.0
        self.accounts = 0
        self.stopped = ""

    def allows(self, size: int) -> bool:
        if self.cap is None:
            return True
        per = self.spent / self.accounts if self.accounts else self.FIRST_GUESS_PER_ACCOUNT
        estimate = per * size * 1.3
        if self.spent + estimate > self.cap:
            self.stopped = (
                f"stopped: spent ${self.spent:.4f} + estimate ${estimate:.4f} > ${self.cap:.2f}"
            )
            return False
        return True

    def paid(self, cost: float, size: int) -> None:
        self.spent += cost
        self.accounts += size


def only_split(case: dict[str, Any], split: str | None) -> dict[str, Any]:
    """The case with only the accounts of one gold split (`None` = all of them)."""
    if not split:
        return case
    return {**case, "accounts": [a for a in case["accounts"] if a.get("split") == split]}


def run_case(
    config: ModelConfig, case: dict[str, Any], api_key: str, budget: Budget | None = None
) -> dict[str, Any]:
    brief = BrandBrief(**case["brand"])
    items = _items(case)
    started = time.time()
    answers: dict[str, dict[str, Any]] = {}
    cost = 0.0
    error = ""
    for start in range(0, len(items), REVIEW_BATCH):
        batch = items[start : start + REVIEW_BATCH]
        if budget is not None and not budget.allows(len(batch)):
            error = budget.stopped
            break
        try:
            reviews, stats = review_accounts(
                brief,
                batch,
                api_key=api_key,
                config=config,
                attribution=Attribution.no_business("eval-referentes"),
            )
        except ClaudeToolError as exc:
            error = str(exc)
            continue
        cost += stats.cost_usd
        if budget is not None:
            budget.paid(stats.cost_usd, len(batch))
        answers.update(
            {
                r.id: {
                    "kind": r.kind,
                    "fits": r.fits,
                    "reason": r.reason,
                    "rubro": r.rubro,
                    "country": r.country,
                    "claimed_country": r.claimed_country,
                    "country_evidence": r.country_evidence,
                }
                for r in reviews
            }
        )
    return {
        "case": case["id"],
        "seconds": round(time.time() - started, 1),
        "cost_usd": round(cost, 5),
        "error": error,
        "answers": answers,
        "score": score(case, answers),
    }


def score(case: dict[str, Any], answers: dict[str, dict[str, Any]]) -> dict[str, Any]:
    y = n = y_kept = n_kept = 0
    kind_total = kind_ok = 0
    traps: list[str] = []
    missed: list[str] = []
    for account in case["accounts"]:
        account_id = f"{account['network']}:{account['handle']}"
        answer = answers.get(account_id)
        kept = True if answer is None else answer["fits"]  # unanswered = unreviewed = kept
        if account["fit"] == "y":
            y += 1
            y_kept += kept
            if not kept:
                missed.append(account_id)
        elif account["fit"] == "n":
            n += 1
            n_kept += kept
            if kept:
                traps.append(account_id)
        if account["kinds"] and answer is not None:
            kind_total += 1
            kind_ok += answer["kind"] in account["kinds"]
    kept_scored = y_kept + n_kept
    return {
        "precision": round(y_kept / kept_scored, 3) if kept_scored else 1.0,
        "recall": round(y_kept / y, 3) if y else 1.0,
        "traps": n_kept,
        "traps_of": n,
        "kind": round(kind_ok / kind_total, 3) if kind_total else None,
        "answered": f"{len(answers)}/{len(case['accounts'])}",
        "trap_ids": traps,
        "missed_ids": missed,
    }


def score_rubro_pais(
    cases: list[dict[str, Any]], rows: list[dict[str, Any]], split: str | None
) -> dict[str, Any]:
    """Rubro and country scores over every answered account occurrence of `rows` whose
    gold `split` matches (`None` = both)."""
    by_id = {case["id"]: case for case in cases}
    total = right = 0
    per_class: dict[str, list[int]] = {}
    confusion: dict[str, dict[str, int]] = {}
    given = given_right = given_known = given_known_right = known = 0
    wrong_countries: list[str] = []
    for row in rows:
        for account in by_id[row["case"]]["accounts"]:
            if "rubro" not in account or (split and account.get("split") != split):
                continue
            if account.get("rubro_sin_evidencia"):
                continue  # nothing in its texts supports a rubro (Deivid, 2026-11-25)
            account_id = f"{account['network']}:{account['handle']}"
            answer = row["answers"].get(account_id)
            if answer is None:
                continue
            gold, said = account["rubro"], answer.get("rubro") or "-"
            total += 1
            right += gold == said
            per_class.setdefault(gold, [0, 0])
            per_class[gold][0] += gold == said
            per_class[gold][1] += 1
            confusion.setdefault(gold, {})
            confusion[gold][said] = confusion[gold].get(said, 0) + 1
            gold_country, said_country = account.get("pais") or "", answer.get("country") or ""
            known += bool(gold_country)
            if said_country:
                given += 1
                given_right += said_country == gold_country
                if gold_country:
                    given_known += 1
                    given_known_right += said_country == gold_country
                if said_country != gold_country:
                    wrong_countries.append(
                        f"{row['case']}/{account_id}: {said_country} (gold {gold_country or '-'})"
                    )
    return {
        "n": total,
        "rubro_accuracy": round(right / total, 3) if total else None,
        "rubro_per_class": {
            k: {"accuracy": round(v[0] / v[1], 3), "n": v[1]} for k, v in sorted(per_class.items())
        },
        "rubro_confusion": confusion,
        "pais_given": given,
        "pais_precision": round(given_right / given, 3) if given else None,
        "pais_precision_known": round(given_known_right / given_known, 3) if given_known else None,
        "pais_coverage": round(given_known_right / known, 3) if known else None,
        "pais_known": known,
        "pais_wrong": wrong_countries,
    }


def fit_by_split(
    cases: list[dict[str, Any]], rows: list[dict[str, Any]], split: str
) -> dict[str, Any]:
    """`score` (encaja / tipo / trampas) over the accounts of one gold split only, summed
    over `rows` — to compare a run on one split with a saved run on all of them."""
    by_id = {case["id"]: case for case in cases}
    y = y_kept = traps = traps_of = kind_total = kind_ok = 0
    for row in rows:
        case = only_split(by_id[row["case"]], split)
        answers = row["answers"]
        s = score(case, answers)
        for account in case["accounts"]:
            account_id = f"{account['network']}:{account['handle']}"
            answer = answers.get(account_id)
            if account["kinds"] and answer is not None:
                kind_total += 1
                kind_ok += answer["kind"] in account["kinds"]
        y += sum(1 for a in case["accounts"] if a["fit"] == "y")
        y_kept += sum(1 for a in case["accounts"] if a["fit"] == "y") - len(s["missed_ids"])
        traps += s["traps"]
        traps_of += s["traps_of"]
    kept = y_kept + traps
    return {
        "precision": round(y_kept / kept, 3) if kept else 1.0,
        "recall": round(y_kept / y, 3) if y else 1.0,
        "traps": f"{traps}/{traps_of}",
        "kind": round(kind_ok / kind_total, 3) if kind_total else None,
    }


def rescore(paths: list[Path]) -> int:
    """Score the rubro / country again from SAVED results against the current gold —
    no model call, no cost (the gold was corrected after the runs, 2026-11-25). Prints
    the scores and writes `results/rescore-<stamp>.json`."""
    cases = json.loads((HERE / "cases.json").read_text(encoding="utf-8"))["cases"]
    out: dict[str, Any] = {}
    for path in paths:
        saved = json.loads(path.read_text(encoding="utf-8"))
        for name, agg in saved.items():
            scores = {
                split or "all": score_rubro_pais(cases, agg["runs"], split)
                for split in ("dev", "test", None)
            }
            fit = {split: fit_by_split(cases, agg["runs"], split) for split in ("dev", "test")}
            out[f"{path.name}/{name}"] = {**scores, "fit": fit}
            for split, f in fit.items():
                print(f"{path.name} {name} {split:4} fit {f}")
            for split, rp in scores.items():
                classes = ", ".join(
                    f"{k} {v['accuracy']} (n={v['n']})" for k, v in rp["rubro_per_class"].items()
                )
                print(
                    f"{path.name} {name} {split:4} n={rp['n']:<4} rubro={rp['rubro_accuracy']} "
                    f"pais_prec={rp['pais_precision']}\n    {classes}"
                )
    target = HERE / "results" / f"rescore-{datetime.now():%Y%m%d-%H%M%S}.json"
    target.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\nwrote {target}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--env-file")
    parser.add_argument("--repeats", type=int, default=1)
    parser.add_argument("--configs", nargs="*", default=list(CONFIGS))
    parser.add_argument(
        "--rescore",
        nargs="+",
        type=Path,
        metavar="RESULTS_JSON",
        help="re-score saved results against the current gold; calls no model",
    )
    parser.add_argument("--split", choices=("dev", "test"), help="only the accounts of a split")
    parser.add_argument(
        "--budget-usd", type=float, help="hard cap for the run; runs the cases one by one"
    )
    args = parser.parse_args()
    if args.rescore:
        return rescore(args.rescore)
    _load_env(args.env_file)
    api_key = os.environ.get("QUALIFY_ANTHROPIC_API_KEY", "").strip()
    if not api_key:
        print("QUALIFY_ANTHROPIC_API_KEY is not set", file=sys.stderr)
        return 2
    cases = json.loads((HERE / "cases.json").read_text(encoding="utf-8"))["cases"]
    cases = [only_split(case, args.split) for case in cases]
    budget = Budget(args.budget_usd)
    jobs = [
        (name, case, repeat)
        for name in args.configs
        for case in cases
        for repeat in range(args.repeats)
    ]
    workers = 1 if args.budget_usd is not None else 6
    with ThreadPoolExecutor(max_workers=workers) as pool:
        results = list(
            pool.map(
                lambda job: (job[0], job[2], run_case(CONFIGS[job[0]], job[1], api_key, budget)),
                jobs,
            )
        )

    report: dict[str, Any] = {}
    print(
        f"{'config':17} {'case':22} {'prec':>5} {'recall':>6} {'traps':>7} {'kind':>5} "
        f"{'answ':>6} {'sec':>5} {'$':>7}"
    )
    for name in args.configs:
        rows = [r for n, _, r in results if n == name]
        for r in rows:
            s = r["score"]
            print(
                f"{name:17} {r['case']:22} {s['precision']:>5} {s['recall']:>6} "
                f"{s['traps']:>3}/{s['traps_of']:<3} {s['kind'] or '-':>5} {s['answered']:>6} "
                f"{r['seconds']:>5} {r['cost_usd']:>7}"
                + (f"  ERROR {r['error']}" if r["error"] else "")
            )
        report[name] = {
            "precision": round(statistics.mean(r["score"]["precision"] for r in rows), 3),
            "recall": round(statistics.mean(r["score"]["recall"] for r in rows), 3),
            "traps": sum(r["score"]["traps"] for r in rows),
            "traps_of": sum(r["score"]["traps_of"] for r in rows),
            "kind": round(
                statistics.mean(r["score"]["kind"] for r in rows if r["score"]["kind"] is not None),
                3,
            ),
            "seconds_per_case": round(statistics.mean(r["seconds"] for r in rows), 1),
            "cost_per_case_usd": round(statistics.mean(r["cost_usd"] for r in rows), 4),
            "rubro_pais": {
                split or "all": score_rubro_pais(cases, rows, split)
                for split in ("dev", "test", None)
            },
            "prompt_version": REVIEW_PROMPT_VERSION,
            "cost_total_usd": round(sum(r["cost_usd"] for r in rows), 4),
            "runs": rows,
        }
    print()
    header = ("prec", 5), ("recall", 6), ("traps", 8), ("kind", 5), ("s/case", 6), ("$/case", 7)
    print(f"{'config':17} " + " ".join(f"{label:>{width}}" for label, width in header))
    for name, agg in report.items():
        print(
            f"{name:17} {agg['precision']:>5} {agg['recall']:>6} "
            f"{agg['traps']:>3}/{agg['traps_of']:<4} {agg['kind']:>5} "
            f"{agg['seconds_per_case']:>6} {agg['cost_per_case_usd']:>7}"
        )
    print()
    for name, agg in report.items():
        for split, rp in agg["rubro_pais"].items():
            print(
                f"{name:17} {split:4} n={rp['n']:<4} rubro={rp['rubro_accuracy']} "
                f"pais_prec={rp['pais_precision']} (known {rp['pais_precision_known']}) "
                f"pais_cov={rp['pais_coverage']} given={rp['pais_given']}"
            )
        print(f"{name:17} total ${agg['cost_total_usd']}")
    out = HERE / "results" / f"{datetime.now():%Y%m%d-%H%M%S}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\nwrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
