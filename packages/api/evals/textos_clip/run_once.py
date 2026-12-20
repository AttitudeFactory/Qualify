"""«Mejorar con IA» the words of a Clip (m-25367364): the cost and the quality of ONE
suggestion, on the 24 FICTIONAL cases of `cases.json` (8 per target, half dev and half test;
no client material). Three modes, run by hand, never from CI:

    # free and offline: the cases' shape (24, 8 per target, dev/test halves)
    PYTHONUTF8=1 uv run --no-sync python packages/api/evals/textos_clip/run_once.py --check-cases

    # free: Anthropic's token counter over the real prompt and tool of every case
    PYTHONUTF8=1 uv run --no-sync python packages/api/evals/textos_clip/run_once.py \
        --env-file .env --count-tokens

    # paid, ONCE (needs the owner's written OK in session): one real call through the
    # service with its US$0.02 reservation, on one case (`--case`, default guion-01)
    PYTHONUTF8=1 uv run --no-sync python packages/api/evals/textos_clip/run_once.py \
        --env-file .env --live-once --case guion-01

Only `QUALIFY_ANTHROPIC_API_KEY` is read from `--env-file` (nothing else of the file enters
the process: Langfuse stays off, and the consumption sink is an in-memory recorder, so
nothing is booked to a database). The live mode goes through `ClipTextService` with an
in-memory ledger and the service's own client (`max_retries=0`): one call, never retried.

`score` is the offline scorer of the thresholds the plan fixes (the script fits in 95 % or
more, the on-screen text never over 120, no invented figure, no banned word, nothing in
English); «7 of 10 usable» is the owner's blind reading and is not scored here. The record of
a live run goes to `docs/modelos-generativos/` as `TEXTOS-CLIP-001`.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

from qualify_creative.enums import EmojiPolicy
from qualify_creative.schemas import BrandKit, ToneAxes

from qualify_api import claude_tools
from qualify_api.creative import character_line_ai as cl
from qualify_api.creative import clip_text_ai as ct
from qualify_api.creative.suggestion_ledger import MemorySuggestionLedger

CASES_FILE = Path(__file__).with_name("cases.json")
#: A made-up business: nothing here comes from a client.
TENANT = UUID("e7a10000-0000-4000-8000-000025367364")
BRAND = UUID("e7a10000-0000-4000-8000-0000253673b0")
#: English words an owner of a small Spanish-speaking business would not want read aloud
#: or shown (the measure «nada en inglés» is checked against this short list).
ENGLISH_WORDS = re.compile(
    r"\b(?:delivery|brunch|take\s?away|snack|healthy|free|sale|combo\s?pack|stock|"
    r"drive|fresh|menu\s?day|happy\s?hour|shop|store|new|best|like|follow)\b",
    re.IGNORECASE,
)


def with_private_cases(data: dict[str, Any], path: Path) -> dict[str, Any]:
    """`data` plus the cases (and brands) of a LOCAL file in the same shape, for anonymized
    real texts. Such a file lives under `private/` (git-ignored) and is never committed."""
    extra = json.loads(path.read_text(encoding="utf-8"))
    return {
        **data,
        "brands": {**data["brands"], **extra.get("brands", {})},
        "cases": [*data["cases"], *extra["cases"]],
    }


def load_cases(path: Path = CASES_FILE) -> dict[str, Any]:
    """The cases file, checked: 24 cases, 8 per target, half of each in dev and in test."""
    data = json.loads(path.read_text(encoding="utf-8"))
    cases = data["cases"]
    ids = [case["id"] for case in cases]
    assert len(ids) == len(set(ids)) == 24, "24 distinct cases"
    for target in ct.ClipTextTarget:
        of_target = [case for case in cases if case["target"] == target.value]
        assert len(of_target) == 8, f"8 {target.value} cases"
        assert sum(1 for case in of_target if case["split"] == "dev") == 4
        assert sum(1 for case in of_target if case["split"] == "test") == 4
    for case in cases:
        assert case["brand"] in data["brands"], case["id"]
        if case["target"] == ct.ClipTextTarget.AVATAR_SCRIPT.value:
            assert case["seconds"] and 1 <= case["seconds"] <= 30, case["id"]
    return data


def kit_of(brand: dict[str, Any]) -> BrandKit:
    formal, sober, technical, brief = brand["tone"]
    return BrandKit(
        brand_id=BRAND,
        positioning=brand["positioning"],
        audience=brand["audience"],
        tone_axes=ToneAxes(
            formal_casual=formal,
            sober_enthusiastic=sober,
            technical_plain=technical,
            brief_elaborate=brief,
        ),
        banned_words=tuple(brand["banned_words"]),
        forbidden_claims=tuple(brand["forbidden_claims"]),
        emoji_policy=EmojiPolicy(brand["emoji_policy"]),
    )


def ask_of(case: dict[str, Any]) -> ct.ClipTextAsk:
    return ct.ClipTextAsk(
        target=ct.ClipTextTarget(case["target"]),
        text=case["text"],
        about=case["about"],
        product_id=uuid4() if case["product"] else None,
        draft_id=uuid4(),
        seconds=case["seconds"],
    )


def product_of(case: dict[str, Any]) -> cl.LineProduct | None:
    raw = case["product"]
    if not raw:
        return None
    return cl.LineProduct(
        name=raw["name"], category=raw["category"], description=raw["description"]
    )


class _Reads:
    def __init__(self, case: dict[str, Any], brand: dict[str, Any]) -> None:
        self._case, self._brand = case, brand

    def product(self, **_kw: Any) -> cl.LineProduct | None:
        return product_of(self._case)

    def draft_title(self, **_kw: Any) -> str:
        return ""

    def kit(self, **_kw: Any) -> BrandKit:
        return kit_of(self._brand)

    def brand_name(self, **_kw: Any) -> str:
        return str(self._brand["name"])


def score(case: dict[str, Any], brand: dict[str, Any], texts: tuple[str, ...]) -> dict[str, Any]:
    """The offline thresholds over what came back: per text, whether the script fits its
    seconds, the on-screen text's length, figures not in the owner's material, banned words
    and English words."""
    kit = kit_of(brand)
    product = product_of(case)
    material = "\n".join(
        [
            case["text"],
            case["about"],
            product.name if product else "",
            product.description if product else "",
        ]
    )
    rows = []
    for text in texts:
        rows.append(
            {
                "chars": len(text),
                "fits": (
                    ct.script_seconds(text) <= int(case["seconds"] or 0)
                    if case["target"] == "avatar_script"
                    else len(text) <= ct.on_screen_max_chars(case["seconds"])
                    if case["target"] == "on_screen"
                    else None
                ),
                "over_120": len(text) > 120 if case["target"] == "on_screen" else None,
                "invented_figure": ct.invented_figure(text, material) or None,
                "banned_word": [
                    word
                    for word in kit.banned_words
                    if re.search(rf"\b{re.escape(word)}\b", text, re.I)
                ]
                or None,
                "english": ENGLISH_WORDS.findall(text) or None,
            }
        )
    return {"case": case["id"], "texts": list(texts), "rows": rows}


def count_tokens(data: dict[str, Any]) -> dict[str, Any]:
    """Anthropic's free token counter over exactly what the service sends, per case."""
    client = cl.no_retry_client(claude_tools.api_key_from_env())
    price_in, price_out = claude_tools.PRICES[ct.TEXT_MODEL.model_id]
    per_case: dict[str, Any] = {}
    for case in data["cases"]:
        ask = ask_of(case)
        brand = data["brands"][case["brand"]]
        counted = client.messages.count_tokens(
            model=ct.TEXT_MODEL.model_id,
            system=ct.SYSTEM_PROMPTS[ask.target],
            messages=[
                {
                    "role": "user",
                    "content": ct.render_request(
                        ask,
                        kit=kit_of(brand),
                        brand_name=brand["name"],
                        product=product_of(case),
                        draft_title="",
                    ),
                }
            ],
            tools=[ct.text_tool(ask.target)],
        )
        tokens = int(counted.input_tokens)
        per_case[case["id"]] = {
            "input_tokens": tokens,
            "input_usd": tokens * price_in / 1_000_000,
            "worst_usd_at_max_tokens": (tokens * price_in + ct.MAX_TOKENS * price_out) / 1_000_000,
        }
    worst = max(row["worst_usd_at_max_tokens"] for row in per_case.values())
    return {"cases": per_case, "worst_usd": worst, "reservation_usd": str(ct.TEXT_MAX_USD)}


def live_once(data: dict[str, Any], case_id: str) -> dict[str, Any]:
    case = next(c for c in data["cases"] if c["id"] == case_id)
    brand = data["brands"][case["brand"]]
    booked: list[claude_tools.ClaudeConsumption] = []
    claude_tools.configure_consumption_sink(booked.append)
    ledger = MemorySuggestionLedger(
        subject_cap=ct.SUBJECT_DAILY_SUGGESTIONS, business_cap=ct.BUSINESS_DAILY_SUGGESTIONS
    )
    service = ct.ClipTextService(reads=_Reads(case, brand), ledger=ledger, env={ct.SWITCH: "on"})
    result: dict[str, Any] = {"started_at": datetime.now(UTC).isoformat(), "case": case_id}
    try:
        got = service.suggest(
            tenant_id=TENANT,
            brand_id=BRAND,
            user_id=uuid4(),
            subject_key=uuid4(),
            request_key="eval-1",
            ask=ask_of(case),
        )
        result.update(outcome="ok", cost_usd=str(got.cost_usd), score=score(case, brand, got.texts))
    except ct.ClipTextRefused as exc:
        result.update(outcome=exc.code, detail=str(exc))
    for row in booked:
        result.setdefault("bookings", []).append(
            {
                "model_revision": row.model_revision,
                "input_tokens": row.input_tokens,
                "output_tokens": row.output_tokens,
                "cost_usd": str(row.cost_usd),
                "prompt_version": row.attribution.prompt_version,
            }
        )
    result["ledger_spent_usd"] = str(ledger.spent_usd)
    assert Decimal(result["ledger_spent_usd"]) <= ct.TEXT_MAX_USD
    return result


def _load_key(env_file: str | None) -> None:
    if env_file:
        for line in Path(env_file).read_text(encoding="utf-8").splitlines():
            name, sep, value = line.partition("=")
            if sep and name.strip() == claude_tools.API_KEY_ENV:
                os.environ.setdefault(name.strip(), value.strip().strip('"').strip("'"))
    if not os.environ.get(claude_tools.API_KEY_ENV):
        raise SystemExit(f"{claude_tools.API_KEY_ENV} is not set (use --env-file)")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env-file")
    parser.add_argument("--case", default="guion-01")
    parser.add_argument("--private-cases", help="a local cases file (never committed)")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check-cases", action="store_true")
    mode.add_argument("--count-tokens", action="store_true")
    mode.add_argument("--live-once", action="store_true")
    args = parser.parse_args()
    data = load_cases()
    if args.private_cases:
        data = with_private_cases(data, Path(args.private_cases))
    if args.check_cases:
        out: dict[str, Any] = {"cases": len(data["cases"]), "version": data["version"]}
    else:
        _load_key(args.env_file)
        out = count_tokens(data) if args.count_tokens else live_once(data, args.case)
    out["model"] = ct.TEXT_MODEL.label
    out["prompt_versions"] = {t.value: v for t, v in ct.PROMPT_VERSIONS.items()}
    json.dump(out, sys.stdout, ensure_ascii=False, indent=2)
    print()


if __name__ == "__main__":
    main()
