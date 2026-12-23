"""«Mejorar con IA» the words of a Clip (m-25367364): the cost and the quality of ONE
suggestion, on the 39 FICTIONAL cases of `cases.json` (13 per target, 7 dev and 6 test;
no client material). Four modes, run by hand, never from CI:

    # free and offline: the cases' shape (39, 13 per target)
    PYTHONUTF8=1 uv run --no-sync python packages/api/evals/textos_clip/run_once.py --check-cases

    # free: Anthropic's token counter over the real prompt and tool of every case
    PYTHONUTF8=1 uv run --no-sync python packages/api/evals/textos_clip/run_once.py \
        --env-file .env --count-tokens

    # paid, ONCE (needs the owner's written OK in session): one real call through the
    # service with its US$0.02 reservation, on one case (`--case`, default guion-01)
    PYTHONUTF8=1 uv run --no-sync python packages/api/evals/textos_clip/run_once.py \
        --env-file .env --live-once --case guion-01

    # paid, ALL the cases (cases.json + --private-cases), one service call each, under a hard
    # ceiling the run cannot cross: it stops BEFORE a call (each turn of the baseline's
    # repair included) whose worst case would pass it; a call that fails is booked at its worst.
    # `--baseline-captions N` adds the current copy pipeline (Opus) on N captions, split
    # between made-up and real ones, on the same meter and the same ceiling.
    PYTHONUTF8=1 uv run --no-sync python packages/api/evals/textos_clip/run_once.py \
        --env-file .env --live-all --max-usd 0.20 --tag v3 \
        --private-cases packages/api/evals/textos_clip/private/real_cases_v2.json

Only `QUALIFY_ANTHROPIC_API_KEY` is read from `--env-file` (nothing else of the file enters
the process: Langfuse stays off, and the consumption sink is an in-memory recorder, so
nothing is booked to a database). The live mode goes through `ClipTextService` with an
in-memory ledger and the service's own client (`max_retries=0`): one call, never retried.

`score` is the offline scorer of the thresholds the plan fixes (the script fits in 95 % or
more, the on-screen text never over 120, no invented figure, no banned word, nothing in
English, 80 % of the on-screen texts within 60 characters, no case left without a suggestion
over a figure the brand itself states, and no version losing a price, deal, date or hour the
owner wrote — on screen only a price or a deal blocks); «7 of 10 usable» is the owner's blind
reading and is not scored here. `--tag v2` adds `-v2` to the output files; `--live-all` refuses
to start when one of them already exists. The record of the v3 run goes to
`docs/modelos-generativos/` as `TEXTOS-CLIP-003`.

`--rescore <file> [<file>]` judges the answers kept in results files again, offline: discards,
thresholds and the blind table, under a new `--tag`.

`--live-all --resume <tag> --tag <new>` completes a run that was cut: it keeps what `private/`
holds of `<tag>` and pays only for the cases missing or left unavailable; `--max-usd` caps the
NEW spend. A run whose first two calls are unavailable stops there.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import random
import re
import sys
from collections import Counter
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Final
from uuid import UUID, uuid4

from qualify_creative.adapters import AnthropicCopyAdapter
from qualify_creative.adapters import anthropic_copy as copy_adapter
from qualify_creative.brand.render import render_prompt
from qualify_creative.enums import (
    BriefObjective,
    EmojiPolicy,
    GenerationTask,
    ImageRoute,
    VoiceProfileStatus,
)
from qualify_creative.providers import GenerationRequest
from qualify_creative.schemas import (
    BrandKit,
    BrandVoiceProfile,
    ContentBrief,
    CopyPayload,
    ToneAxes,
)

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
#: The heuristic is deliberately simple: a text is «in English» when it holds one of these
#: words (marketing anglicisms and the commonest English function words, none of which is a
#: Spanish word). It misses an English sentence made of other words; the owner's blind
#: reading is what catches those.
ENGLISH_WORDS = re.compile(
    r"\b(?:delivery|brunch|take\s?away|snack|healthy|free|combo\s?pack|stock|"
    r"drive|fresh|menu\s?day|happy\s?hour|shop|store|new|best|like|follow|"
    r"the|and|with|your|our|you|now|today|order|love)\b",
    re.IGNORECASE,
)

#: Where the run writes: the made-up results beside the script, everything that touches a real
#: text ONLY under `private/` (git-ignored).
EVAL_DIR = Path(__file__).parent
PRIVATE_NAME = "private"
FIXED_RESULTS_NAME = "results_fixed.json"
REAL_RESULTS_NAME = "results_real.json"
BLIND_KEY_NAME = "blind_key.json"
BLIND_TABLE_NAME = "blind_table.md"
#: A real input text shorter than this is a leak only as a whole value: as a substring it
#: would match ordinary words.
SHORT_INPUT = 16
BLIND_ROWS = 10
#: Of those rows, how many are on-screen texts when there are enough of them.
BLIND_ON_SCREEN_MIN = 5
#: The on-screen length the prompt asks for, and the one the threshold counts.
ON_SCREEN_SHORT = ct.ON_SCREEN_AIM_CHARS
TAG_PATTERN = re.compile(r"[A-Za-z0-9._-]+")
BLIND_SEED = 20261221
#: The current copy pipeline's caption: the production adapter and model. `max_tokens` is
#: lowered from the adapter's 16 000 (thinking + text) so the worst case of ONE call fits a
#: small ceiling; the eval's only departure from production.
BASELINE_MODEL = copy_adapter.DEFAULT_MODEL_ID
BASELINE_MAX_TOKENS = 2500
#: The worst case is priced at the model asked (a server-side fallback happens only when a
#: safety classifier declines, which answers with almost no output).
BASELINE_WORST_MODEL = BASELINE_MODEL
#: Opus is not a classifier: a caption of one case, with at most the adapter's repair turn.
BASELINE_WORST_TURNS = 1 + copy_adapter.MAX_LENGTH_REPAIRS


def with_private_cases(data: dict[str, Any], path: Path) -> dict[str, Any]:
    """`data` plus the cases (and brands) of a LOCAL file in the same shape, for anonymized
    real texts. Such a file lives under `private/` (git-ignored) and is never committed.
    Its errors name a position, never a text."""
    extra = json.loads(path.read_text(encoding="utf-8"))
    brands = extra.get("brands", {})
    if set(brands) & set(data["brands"]):
        raise ValueError("private cases: a brand key is already used by a made-up brand")
    seen = {case["id"] for case in data["cases"]}
    for number, case in enumerate(extra["cases"], start=1):
        if case.get("split") not in ("dev", "test"):
            raise ValueError(f"private case {number}: split must be dev or test")
        if not case.get("id") or case["id"] in seen:
            raise ValueError(f"private case {number}: the id is missing or repeated")
        if case.get("brand") not in {*data["brands"], *brands}:
            raise ValueError(f"private case {number}: unknown brand key")
        seen.add(case["id"])
    return {
        **data,
        "brands": {**data["brands"], **brands},
        "cases": [*data["cases"], *({**case, "origin": "real"} for case in extra["cases"])],
    }


def origin_of(case: dict[str, Any]) -> str:
    """`fixed` (made up, in the repository) or `real` (anonymized, local only)."""
    return str(case.get("origin", "fixed"))


def load_cases(path: Path = CASES_FILE) -> dict[str, Any]:
    """The cases file, checked: 39 cases, 13 per target, 7 of each in dev and 6 in test."""
    data = json.loads(path.read_text(encoding="utf-8"))
    cases = data["cases"]
    ids = [case["id"] for case in cases]
    assert len(ids) == len(set(ids)) == 39, "39 distinct cases"
    for target in ct.ClipTextTarget:
        of_target = [case for case in cases if case["target"] == target.value]
        assert len(of_target) == 13, f"13 {target.value} cases"
        assert sum(1 for case in of_target if case["split"] == "dev") == 7
        assert sum(1 for case in of_target if case["split"] == "test") == 6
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


def brand_texts_of(case: dict[str, Any], brand: dict[str, Any]) -> tuple[str, ...]:
    product = product_of(case)
    return ct.brand_texts(kit_of(brand), brand["name"], product.category if product else "")


def english_words(text: str, names: str) -> list[str]:
    """The `ENGLISH_WORDS` of `text` that are not part of `names` (the business's and the
    product's, which stay as they are)."""
    own = set(re.findall(r"\w+", names.lower()))
    return [
        found
        for found in ENGLISH_WORDS.findall(text)
        if not set(re.findall(r"\w+", found.lower())) <= own
    ]


def owner_words_of(case: dict[str, Any]) -> str:
    return ct.owner_words(case["text"], case["about"])


def owner_data_of(case: dict[str, Any]) -> list[str]:
    """The kind of every datum the owner wrote for the case."""
    return [d.kind.value for d in ct.missing_owner_data(owner_words_of(case), "")]


def score(case: dict[str, Any], brand: dict[str, Any], texts: tuple[str, ...]) -> dict[str, Any]:
    """The offline thresholds over what came back: per text, whether the script fits its
    seconds, the on-screen text's length, figures not in the owner's material, banned words,
    English words and which of the owner's prices, deals, dates and hours it lost."""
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
                "limit": (
                    ct.on_screen_max_chars(case["seconds"])
                    if case["target"] == "on_screen"
                    else None
                ),
                "invented_figure": ct.invented_figure(
                    text,
                    material,
                    brand_texts=brand_texts_of(case, brand),
                    names=(brand["name"], product.category if product else ""),
                )
                or None,
                "banned_word": [
                    word
                    for word in kit.banned_words
                    if re.search(rf"\b{re.escape(word)}\b", text, re.I)
                ]
                or None,
                "english": english_words(text, f"{brand['name']} {product.name if product else ''}")
                or None,
                "lost": [
                    [d.kind.value, d.text]
                    for d in ct.missing_owner_data(owner_words_of(case), text)
                ]
                or None,
            }
        )
    return {
        "case": case["id"],
        "texts": list(texts),
        "rows": rows,
        # what each version had to keep: every datum of what the owner wrote
        "owner_data": owner_data_of(case),
    }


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


# -- the whole run: every case, one call each, under a hard ceiling -----------------------------


class Spend:
    """The run's meter: the real tokens of every call, priced with the repository's versioned
    table (`claude_tools.PRICES`), against a ceiling that is never crossed. `allows` is asked
    BEFORE each call with that call's worst case; a call that could pass the ceiling is not
    made."""

    def __init__(self, max_usd: Decimal) -> None:
        if max_usd <= 0:
            raise ValueError("--max-usd must be positive")
        self.max_usd = max_usd
        self.spent = Decimal(0)
        self.calls = 0
        self.input_tokens = 0
        self.output_tokens = 0
        self.assumed_calls = 0

    def allows(self, worst_usd: Decimal) -> bool:
        return self.spent + worst_usd <= self.max_usd

    def add(
        self,
        model_id: str,
        *,
        input_tokens: int,
        output_tokens: int,
        cache_read_tokens: int = 0,
        cache_creation_tokens: int = 0,
    ) -> Decimal:
        parts = claude_tools.cost_breakdown(
            model_id,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            cache_read_tokens=cache_read_tokens,
            cache_creation_tokens=cache_creation_tokens,
        )
        if not parts:
            raise ValueError(f"{model_id} has no price: the meter refuses to guess")
        cost = Decimal(str(sum(parts.values()))).quantize(Decimal("0.000001"))
        self.spent += cost
        self.calls += 1
        self.input_tokens += input_tokens + cache_read_tokens + cache_creation_tokens
        self.output_tokens += output_tokens
        return cost

    def add_worst(self, worst_usd: Decimal) -> Decimal:
        """A call that failed or left no usage row may have billed: book the worst case the
        meter authorized before it, so the ceiling stays intact (an overcount, never a miss)."""
        self.spent += worst_usd
        self.calls += 1
        self.assumed_calls += 1
        return worst_usd

    def report(self) -> dict[str, Any]:
        used = {ct.TEXT_MODEL.model_id, BASELINE_MODEL, BASELINE_WORST_MODEL}
        return {
            "max_usd": str(self.max_usd),
            "spent_usd": str(self.spent),
            "calls": self.calls,
            "assumed_worst_case_calls": self.assumed_calls,
            "input_tokens": self.input_tokens,
            "output_tokens": self.output_tokens,
            "pricing_table_version": claude_tools.PRICING_TABLE_VERSION,
            "usd_per_mtok_in_out": {m: list(claude_tools.PRICES[m]) for m in sorted(used)},
        }


def baseline_worst_usd(prompt_chars: int, schema_chars: int = 0) -> Decimal:
    """The worst case of ONE baseline caption, at the baseline model's price through
    `claude_tools.worst_turn_usd` (every input token as a cache WRITE, the whole
    `BASELINE_MAX_TOKENS` as output). The input bound is the prompt and the JSON schema of
    `output_config.format` at two characters a token (Spanish runs nearer three and a half)
    plus 200; each repair turn the adapter may add carries the earlier answer
    (`BASELINE_MAX_TOKENS`) and its instruction (~150 tokens) on top."""
    tokens = (prompt_chars + schema_chars) // 2 + 200
    total = Decimal(0)
    for turn in range(BASELINE_WORST_TURNS):
        turn_tokens = tokens + turn * (BASELINE_MAX_TOKENS + 150)
        worst = claude_tools.worst_turn_usd(BASELINE_WORST_MODEL, turn_tokens, BASELINE_MAX_TOKENS)
        if worst is None:
            raise ValueError(f"{BASELINE_WORST_MODEL} has no price: the meter refuses to guess")
        total += worst
    return total.quantize(Decimal("0.000001"))


def request_worst_usd(request: GenerationRequest, prompt_chars: int) -> Decimal:
    """`baseline_worst_usd` of a built request: its prompt and its structured-output schema."""
    schema = copy_adapter.strict_schema(request.output_schema or {})
    return baseline_worst_usd(prompt_chars, len(json.dumps(schema)))


class CeilingReached(Exception):
    """Raised by the metered client BEFORE a turn whose worst case would pass the ceiling."""


def turn_worst_usd(kwargs: dict[str, Any]) -> Decimal:
    """The worst case of ONE `messages.create` the adapter is about to make: everything it
    sends (system, messages, the `output_config` schema) at two characters a token, plus 200,
    priced as `worst_turn_usd` does with the call's own `max_tokens`. A repair turn carries
    the earlier answer in `messages`, so it is bounded the same way."""
    sent = json.dumps(
        [kwargs.get("system"), kwargs.get("messages"), kwargs.get("output_config")],
        ensure_ascii=False,
        default=str,
    )
    model = str(kwargs.get("model") or BASELINE_WORST_MODEL)
    worst = claude_tools.worst_turn_usd(model, len(sent) // 2 + 200, int(kwargs["max_tokens"]))
    if worst is None:
        raise ValueError(f"{model} has no price: the meter refuses to guess")
    return worst


class MeteredBaseline:
    """Wraps the baseline's SDK client so EVERY `messages.create` the adapter makes (the
    repair turn included) goes through the run's `Spend`: before the call its worst case must
    fit the ceiling (else `CeilingReached`); a response is booked at its real `usage` (a refusal
    too); a raised error is booked at that turn's worst case. The row's cost is read from here,
    never from the adapter's summed usage, so nothing is counted twice."""

    def __init__(self, spend: Spend, inner: Any) -> None:
        self.spend = spend
        self.cost = Decimal(0)
        self.input_tokens = 0
        self.output_tokens = 0
        self.cut = False
        create = self._create_of(inner)
        namespace = SimpleNamespace(create=lambda **kw: self._call(create, kw))
        self.messages = namespace
        self.beta = SimpleNamespace(messages=namespace)

    @staticmethod
    def _create_of(inner: Any) -> Callable[..., Any]:
        return lambda *, beta, **kw: (inner.beta if beta else inner).messages.create(**kw)

    def _call(self, create: Callable[..., Any], kwargs: dict[str, Any]) -> Any:
        beta = "betas" in kwargs
        worst = turn_worst_usd(kwargs)
        if not self.spend.allows(worst):
            self.cut = True
            raise CeilingReached(f"the next turn could cost up to {worst}")
        try:
            response = create(beta=beta, **kwargs)
        except BaseException:
            self.cost += self.spend.add_worst(worst)
            raise
        usage = response.usage
        served = str(getattr(response, "model", "") or "")
        model = served if served in claude_tools.PRICES else str(kwargs["model"])
        fields = {
            "input_tokens": getattr(usage, "input_tokens", 0) or 0,
            "output_tokens": getattr(usage, "output_tokens", 0) or 0,
            "cache_read_tokens": getattr(usage, "cache_read_input_tokens", 0) or 0,
            "cache_creation_tokens": getattr(usage, "cache_creation_input_tokens", 0) or 0,
        }
        self.cost += self.spend.add(model, **fields)
        self.input_tokens += (
            fields["input_tokens"] + fields["cache_read_tokens"] + fields["cache_creation_tokens"]
        )
        self.output_tokens += fields["output_tokens"]
        return response


def no_retry_client(api_key: str) -> Any:
    """The baseline's SDK client: `max_retries=0`, so one `generate` turn is one billed call
    (the SDK's own retries would bill what the meter never sees)."""
    import anthropic  # lazy, as the adapter's own default

    return anthropic.Anthropic(api_key=api_key, max_retries=0)


def classify_reason(reason: str) -> str:
    """The kind of a discard from the service's own (English) reason."""
    low = reason.lower()
    if "invented figure" in low:
        return "invented_figure"
    if "added facts" in low:
        return "added_facts"
    if "characters" in low or " s, over " in low:
        return "length"
    if low == "repeated":
        return "repeated"
    if low.startswith("no ") and "call" in low:
        return "no_call"
    if "hashtag" in low or "emoji" in low or "mention" in low:
        return "format"
    if low == "empty":
        return "empty"
    return "hard_rule"


def parse_problems(problems: str | None, target: ct.ClipTextTarget) -> list[dict[str, Any]]:
    """The service logs «approach: reason; …» for what it dropped (or one reason for the whole
    answer). `approaches` is how many of the three that discard counts for."""
    out: list[dict[str, Any]] = []
    names = {key for key, _ in ct.APPROACHES[target]}
    for part in [p for p in (problems or "").split("; ") if p]:
        name, sep, why = part.partition(": ")
        if sep and name in names:
            out.append(
                {"approach": name, "kind": classify_reason(why), "reason": why, "approaches": 1}
            )
        else:
            out.append(
                {
                    "approach": "*",
                    "kind": classify_reason(part),
                    "reason": part,
                    "approaches": len(names),
                }
            )
    return out


#: The verifier's reason when a figure the brand states is used another way.
OTHER_USE = " used unlike the brand"


def cites_brand(fact: str, texts: tuple[str, ...]) -> bool:
    """Whether a fact the model listed as added is something the brand states: one of its
    numbers, or nothing but words of its texts."""
    if (ct.brand_numbers((fact,)) - {1}) & ct.brand_numbers(texts):  # 1: «un», «una»
        return True
    stated = set(re.findall(r"\w{4,}", ct._plain(" ".join(texts))))
    words = set(re.findall(r"\w{4,}", ct._plain(fact)))
    return bool(words) and words <= stated


def failed_over_brand_figure(
    discarded: list[dict[str, Any]], texts: tuple[str, ...], facts: list[str]
) -> bool:
    """Whether a discard names any number written in the brand's texts, however it was
    used, or the model listed as added a fact of the brand."""
    stated = ct.brand_numbers(texts)
    prefix = "invented figure "
    for reason in (d["reason"] for d in discarded):
        figure = reason.removeprefix(prefix).split(" ")[0]
        if reason.startswith(prefix) and figure.isdigit() and int(figure) in stated:
            return True
        if reason == "added facts" and any(cites_brand(fact, texts) for fact in facts):
            return True
    return False


def _keeping_answer(
    read: Callable[[Any], list[Any]], answers: list[Any]
) -> Callable[[Any], list[Any]]:
    """The service's own reading of an answer, also keeping the whole tool call: the service
    never logs what the model wrote."""

    def reading(response: Any) -> list[Any]:
        uses = read(response)
        answers.extend(use.input for use in uses)  # as it came, object or not
        return uses

    return reading


class _SuggestionLog(logging.Handler):
    """Catches the service's `clip_text.suggested` line: it carries the discards, which the
    service's return value does not."""

    def __init__(self) -> None:
        super().__init__(logging.INFO)
        self.lines: list[tuple[Any, ...]] = []

    def emit(self, record: logging.LogRecord) -> None:
        if str(record.msg).startswith("clip_text.suggested") and isinstance(record.args, tuple):
            self.lines.append(record.args)


def _material(case: dict[str, Any]) -> str:
    product = product_of(case)
    return "\n".join(
        part
        for part in (
            case["text"],
            case["about"],
            product.name if product else "",
            product.description if product else "",
        )
        if part
    )


def error_of(cause: BaseException | None) -> dict[str, Any] | None:
    """Why a call failed: the error's class and HTTP status, never its message or headers."""
    if cause is None:
        return None
    status = getattr(cause, "status_code", None)
    return {"type": type(cause).__name__, "status": status if isinstance(status, int) else None}


def _unavailable(row: dict[str, Any]) -> bool:
    return row["kind"] == "haiku" and row.get("outcome") == ct.TEXT_SUGGESTION_UNAVAILABLE


def pending_cases(rows: list[dict[str, Any]], data: dict[str, Any]) -> list[dict[str, Any]]:
    """The cases with no answer from the service yet: not run, or left unavailable."""
    done = {r["case"] for r in rows if r["kind"] == "haiku" and not _unavailable(r)}
    return [case for case in data["cases"] if case["id"] not in done]


def merge_rows(previous: list[dict[str, Any]], new: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """An earlier run's rows with the new ones; a case run again replaces its old row."""
    again = {(row["kind"], row["case"]) for row in new}
    return [row for row in previous if (row["kind"], row["case"]) not in again] + new


def _totals(spend: dict[str, Any]) -> dict[str, Any]:
    """What a run's `spend` adds up to, the runs it resumed included."""
    source = spend.get("total", spend)
    names = ("spent_usd", "calls", "assumed_worst_case_calls")
    return {name: source[name] for name in names}


def resumed_spend(previous: dict[str, Any], new: dict[str, Any]) -> dict[str, Any]:
    """The new run's report, with the earlier spend and the total beside it. A failed call
    booked at its worst case stays in the total even once its case is run again."""
    before, now = _totals(previous), _totals(new)
    total = {
        "spent_usd": str(Decimal(before["spent_usd"]) + Decimal(now["spent_usd"])),
        "calls": before["calls"] + now["calls"],
        "assumed_worst_case_calls": before["assumed_worst_case_calls"]
        + now["assumed_worst_case_calls"],
    }
    return {**new, "previous": before, "total": total}


def load_previous(
    out_dir: Path, tag: str, data: dict[str, Any]
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """The rows and the spend of the run `tag`, from `private/`. Refused when it was made
    with other cases, model or prompts, or holds a case that `data` does not."""
    private = out_dir / PRIVATE_NAME
    expected = {
        "version": data["version"],
        "model": ct.TEXT_MODEL.label,
        "prompt_versions": {t.value: v for t, v in ct.PROMPT_VERSIONS.items()},
    }
    known = {case["id"] for case in data["cases"]}
    rows: list[dict[str, Any]] = []
    spend: dict[str, Any] = {}
    for name in (FIXED_RESULTS_NAME, REAL_RESULTS_NAME):
        path = private / tagged(name, tag)
        if not path.exists():
            raise ValueError(f"nothing to resume: {PRIVATE_NAME}/{path.name} is missing")
        doc = json.loads(path.read_text(encoding="utf-8"))
        for field, value in expected.items():
            if doc.get(field) != value:
                raise ValueError(f"{path.name} was made with another {field}: not resumed")
        if any(row["case"] not in known for row in doc["results"]):
            raise ValueError(f"{path.name} has an unknown case: pass --private-cases")
        rows += doc["results"]
        spend = doc["spend"]
    return rows, spend


def run_notice(result: dict[str, Any], data: dict[str, Any], tag: str) -> str:
    """What the operator reads at the end: whether the run is whole, and if not, why."""
    missing, stopped = len(pending_cases(result["rows"], data)), result["stopped"]
    if not missing and not stopped:
        return f"CORRIDA COMPLETA: los {len(data['cases'])} casos tienen respuesta."
    why = {
        None: "hubo llamadas no disponibles",
        "ceiling": "se llegó al tope de gasto",
        "unavailable": "las dos primeras llamadas no estuvieron disponibles",
    }[stopped["reason"] if stopped else None]
    resume = f" Para completarla: --resume {tag} con otro --tag." if tag else ""
    return (
        f"CORRIDA CORTADA O INCOMPLETA ({why}): faltan {missing} de {len(data['cases'])} "
        f"casos.{resume}"
    )


def haiku_case(
    case: dict[str, Any],
    data: dict[str, Any],
    spend: Spend,
    *,
    client_factory: Callable[[str], Any] | None = None,
) -> dict[str, Any]:
    """ONE case through `ClipTextService` (Haiku, its prompt, its checks): what came out,
    what it dropped and why, whether it failed, and the real tokens and cost."""
    brand = data["brands"][case["brand"]]
    target = ct.ClipTextTarget(case["target"])
    booked: list[claude_tools.ClaudeConsumption] = []
    claude_tools.configure_consumption_sink(booked.append)
    handler = _SuggestionLog()
    old_level = ct.logger.level
    ct.logger.addHandler(handler)
    ct.logger.setLevel(logging.INFO)
    extra: dict[str, Any] = {"client_factory": client_factory} if client_factory else {}
    service = ct.ClipTextService(
        reads=_Reads(case, brand),
        ledger=MemorySuggestionLedger(
            subject_cap=ct.SUBJECT_DAILY_SUGGESTIONS, business_cap=ct.BUSINESS_DAILY_SUGGESTIONS
        ),
        env={ct.SWITCH: "on"},
        **extra,
    )
    texts: tuple[str, ...] = ()
    outcome = "ok"
    error: dict[str, Any] | None = None
    answers: list[Any] = []
    read = ct.tool_uses
    ct.tool_uses = _keeping_answer(read, answers)
    try:
        texts = service.suggest(
            tenant_id=TENANT,
            brand_id=BRAND,
            user_id=uuid4(),
            subject_key=uuid4(),
            request_key=f"eval-{case['id']}"[: ct.REQUEST_KEY_MAX],
            ask=ask_of(case),
        ).texts
    except ct.ClipTextRefused as exc:
        outcome = exc.code
        error = error_of(exc.__cause__)
    except BaseException:  # Ctrl+C mid-call may have billed: book the worst case
        spend.add_worst(ct.TEXT_MAX_USD)
        raise
    finally:
        ct.tool_uses = read
        ct.logger.removeHandler(handler)
        ct.logger.setLevel(old_level)
        claude_tools.configure_consumption_sink(None)
    cost = Decimal(0)
    if not booked:
        # the call may have billed and left no row (or none was made): assume the worst case
        cost += spend.add_worst(ct.TEXT_MAX_USD)
    for row in booked:
        cost += spend.add(
            row.model_id,
            input_tokens=row.input_tokens,
            output_tokens=row.output_tokens,
            cache_read_tokens=row.cache_read_tokens,
            cache_creation_tokens=row.cache_creation_tokens,
        )
    answer = answers[0] if answers else None
    listed = answer.get("added_facts") if isinstance(answer, dict) else None
    facts = [str(f).strip() for f in listed or () if str(f).strip()]
    discarded = parse_problems(
        next((str(line[10]) for line in handler.lines if line[10]), None), target
    )
    answered = bool(handler.lines)
    dropped = {d["approach"] for d in discarded}
    names = [key for key, _ in ct.APPROACHES[target]]
    # the service puts the complete texts first: each one's approach is read off the answer
    kept = [
        name
        for text in texts
        for name in names
        if name not in dropped and ct.normalize_text(answer.get(name) or "", target) == text
    ]
    return {
        "case": case["id"],
        "origin": origin_of(case),
        "split": case.get("split"),
        "target": case["target"],
        "kind": "haiku",
        "owner_data": owner_data_of(case),
        "model": ct.TEXT_MODEL.model_id,
        "prompt_version": ct.PROMPT_VERSIONS[target],
        "outcome": outcome,
        "error": error,
        "text_suggestion_failed": outcome == ct.TEXT_SUGGESTION_FAILED,
        "failed_by_brand_figure": outcome == ct.TEXT_SUGGESTION_FAILED
        and failed_over_brand_figure(discarded, brand_texts_of(case, brand), facts),
        "added_facts": facts,
        "answer": answer,
        "approaches_generated": len(names) if answered else 0,
        "approaches_kept": kept,
        "texts": list(texts),
        "discarded": discarded,
        "input_tokens": sum(row.input_tokens for row in booked),
        "output_tokens": sum(row.output_tokens for row in booked),
        "cost_usd": str(cost),
        "score": score(case, brand, texts) if texts else None,
    }


def baseline_request(
    case: dict[str, Any], data: dict[str, Any]
) -> tuple[GenerationRequest, BrandKit, str]:
    """The request the current copy pipeline would make for the case: the repository's
    `render_prompt` and `CopyPayload` schema, the brief's topic being what the owner gave."""
    brand = data["brands"][case["brand"]]
    kit = kit_of(brand)
    voice = BrandVoiceProfile(
        brand_id=BRAND, version=1, status=VoiceProfileStatus.ACTIVE, tone_axes=kit.tone_axes
    )
    brief = ContentBrief(
        brand_id=BRAND,
        objective=BriefObjective.AWARENESS,
        topic=_material(case),
        image_route=ImageRoute.TEMPLATE_ONLY,
        variants_requested=1,
    )
    prompt = render_prompt(kit=kit, voice=voice, brief=brief, task=GenerationTask.COPY, variant=0)
    request = GenerationRequest(
        task=GenerationTask.COPY,
        rendered_prompt=prompt,
        output_schema=CopyPayload.model_json_schema(),
    )
    return request, kit, prompt.stable_prefix + prompt.volatile_suffix


def baseline_case(
    case: dict[str, Any],
    data: dict[str, Any],
    spend: Spend,
    *,
    api_key: str,
    client_factory: Callable[[str], Any] | None = None,
) -> dict[str, Any]:
    """ONE caption through the current copy pipeline (Opus, the production adapter)."""
    brand = data["brands"][case["brand"]]
    request, kit, _ = baseline_request(case, data)
    inner_factory = client_factory or no_retry_client
    holder: list[MeteredBaseline] = []

    def metered(key: str) -> MeteredBaseline:
        holder.append(MeteredBaseline(spend, inner_factory(key)))
        return holder[0]

    adapter = AnthropicCopyAdapter(
        model_id=BASELINE_MODEL, client_factory=metered, max_tokens=BASELINE_MAX_TOKENS
    )
    row: dict[str, Any] = {
        "case": case["id"],
        "origin": origin_of(case),
        "split": case.get("split"),
        "target": case["target"],
        "kind": "baseline",
        "model": BASELINE_MODEL,
        "text_suggestion_failed": False,
        "approaches_generated": 1,
        "approaches_kept": [],
        "texts": [],
        "discarded": [],
        "input_tokens": 0,
        "output_tokens": 0,
        "cost_usd": "0",
        "score": None,
    }
    try:
        result = adapter.generate(request, api_key=api_key)
    except Exception as exc:  # noqa: BLE001 — an error is a measurement, not a crash
        meter = holder[0] if holder else None
        return {
            **row,
            "outcome": "cut_by_ceiling"
            if isinstance(exc, CeilingReached)
            else f"error:{type(exc).__name__}",
            "approaches_generated": 0,
            "unfiltered_failure": None,
            "input_tokens": meter.input_tokens if meter else 0,
            "output_tokens": meter.output_tokens if meter else 0,
            "cost_usd": str(meter.cost if meter else Decimal(0)),
        }
    meter = holder[0]
    if meter.cut:  # the repair turn was refused by the ceiling: the draft is not measured
        return {
            **row,
            "model": result.model_id,
            "outcome": "cut_by_ceiling",
            "approaches_generated": 0,
            "unfiltered_failure": None,
            "input_tokens": meter.input_tokens,
            "output_tokens": meter.output_tokens,
            "cost_usd": str(meter.cost),
        }
    cost = meter.cost
    caption = ct.normalize_text(str(result.payload.get("caption") or ""), ct.ClipTextTarget.CAPTION)
    product = product_of(case)
    why = ct.check_text(
        caption,
        ask_of(case),
        kit=kit,
        owner_material=_material(case),
        brand_name=brand["name"],
        category=product.category if product else "",
    )
    return {
        **row,
        "model": result.model_id,
        "outcome": "ok" if caption else "empty",
        "approaches_kept": ["caption"] if caption else [],
        "texts": [caption] if caption else [],
        "unfiltered_failure": why,
        "input_tokens": meter.input_tokens,
        "output_tokens": meter.output_tokens,
        "cost_usd": str(cost),
        "score": score(case, brand, (caption,)) if caption else None,
    }


def split_baseline(n: int, fixed_ids: list[str], real_ids: list[str]) -> list[str]:
    """Which captions get the baseline: `n` of them, half (rounded down) from the real set and
    the rest from the made-up one, filling from the other when one set runs short."""
    if n <= 0:
        return []
    fixed_n = min(n - n // 2, len(fixed_ids))
    real_n = min(len(real_ids), n - fixed_n)
    fixed_n = min(len(fixed_ids), n - real_n)
    return [*fixed_ids[:fixed_n], *real_ids[:real_n]]


def live_all(
    data: dict[str, Any],
    spend: Spend,
    *,
    baseline_captions: int = 0,
    haiku_client: Callable[[str], Any] | None = None,
    baseline_client: Callable[[str], Any] | None = None,
    on_row: Callable[[dict[str, Any]], None] | None = None,
    previous: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Every case through the service (made-up first, then real; in each the on-screen ones
    first, so a stop at the ceiling does not leave them out), then the baseline captions, one
    call each. Before each
    call the meter asks whether the call's worst case still fits the ceiling; if not, the
    run stops there and says so (`stopped`). It also stops when the first two calls are
    unavailable. `previous` are an earlier run's rows: their cases are not paid again, and
    the result holds them too. `on_row` sees each new result as it lands."""
    previous = previous or []
    rows: list[dict[str, Any]] = []
    stopped: dict[str, Any] | None = None

    def stop(case_id: str, kind: str, worst: Decimal, reason: str = "ceiling") -> dict[str, Any]:
        return {
            "reason": reason,
            "before_case": case_id,
            "kind": kind,
            "spent_usd": str(spend.spent),
            "worst_next_usd": str(worst),
            "max_usd": str(spend.max_usd),
        }

    ordered = sorted(
        pending_cases(previous, data),
        key=lambda c: (origin_of(c) != "fixed", c["target"] != ct.ClipTextTarget.ON_SCREEN.value),
    )
    for case in ordered:
        if len(rows) == 2 and all(_unavailable(row) for row in rows):
            stopped = stop(case["id"], "haiku", ct.TEXT_MAX_USD, "unavailable")
            break
        if not spend.allows(ct.TEXT_MAX_USD):
            stopped = stop(case["id"], "haiku", ct.TEXT_MAX_USD)
            break
        rows.append(haiku_case(case, data, spend, client_factory=haiku_client))
        if on_row:
            on_row(rows[-1])
    captions = [c for c in data["cases"] if c["target"] == ct.ClipTextTarget.CAPTION.value]
    chosen = split_baseline(
        baseline_captions,
        [c["id"] for c in captions if origin_of(c) == "fixed"],
        [c["id"] for c in captions if origin_of(c) == "real"],
    )
    api_key = os.environ.get(claude_tools.API_KEY_ENV, "")
    paid = {r["case"] for r in previous if r["kind"] == "baseline" and r["texts"]}
    for case in [c for c in captions if c["id"] in chosen and c["id"] not in paid]:
        if stopped:
            break
        request, _, full_prompt = baseline_request(case, data)
        worst = request_worst_usd(request, len(full_prompt))
        if not spend.allows(worst):
            stopped = stop(case["id"], "baseline", worst)
            break
        rows.append(
            baseline_case(case, data, spend, api_key=api_key, client_factory=baseline_client)
        )
        if on_row:
            on_row(rows[-1])
    return {
        "rows": merge_rows(previous, rows),
        "stopped": stopped,
        "baseline_cases": chosen,
        "spend": spend.report(),
    }


# -- the results: per set and per target against the plan's thresholds ------------------------


def _short_pct(texts: list[dict[str, Any]]) -> float | None:
    if not texts:
        return None
    return round(100 * sum(1 for s in texts if s["chars"] <= ON_SCREEN_SHORT) / len(texts), 1)


_ON_SCREEN_MUST_KEEP: Final = frozenset({"price", "promo"})


def _metrics(rows: list[dict[str, Any]], thresholds: dict[str, Any]) -> dict[str, Any]:
    scored = [r for row in rows if row["score"] for r in row["score"]["rows"]]
    generated = sum(row["approaches_generated"] for row in rows)
    dropped = Counter[str]()
    for row in rows:
        for item in row["discarded"]:
            dropped[item["kind"]] += item["approaches"]
    avatar = [r for r in rows if r["target"] == ct.ClipTextTarget.AVATAR_SCRIPT.value]
    avatar_generated = sum(r["approaches_generated"] for r in avatar)
    avatar_long = sum(
        d["approaches"] for r in avatar for d in r["discarded"] if d["kind"] == "length"
    )
    on_screen = [r for r in rows if r["target"] == ct.ClipTextTarget.ON_SCREEN.value]
    screen_texts = [s for row in on_screen if row["score"] for s in row["score"]["rows"]]
    roomy = [s for s in screen_texts if (s.get("limit") or 0) > ON_SCREEN_SHORT]
    checked = Counter(
        kind
        for row in rows
        if row["score"]
        for kind in row["score"].get("owner_data", ()) * len(row["score"]["rows"])
    )
    lost = Counter[str]()
    losing = screen_later = 0
    for row in rows:
        screen = row["target"] == ct.ClipTextTarget.ON_SCREEN.value
        for version in row["score"]["rows"] if row["score"] else ():
            kinds = [kind for kind, _ in version.get("lost") or ()]
            lost.update(kinds)
            # an on-screen text is short: only a price or a deal it drops blocks
            blocking = [k for k in kinds if not screen or k in _ON_SCREEN_MUST_KEEP]
            losing += bool(blocking)
            screen_later += len(kinds) - len(blocking)
    # a case with data of the owner's and no version at all is not a pass
    emptied = sum(1 for r in rows if r.get("owner_data") and not r["score"])
    out: dict[str, Any] = {
        "cases": len(rows),
        "failed": sum(1 for r in rows if r["text_suggestion_failed"]),
        "failed_by_brand_figure": sum(1 for r in rows if r.get("failed_by_brand_figure")),
        # to read by hand: a figure of the brand used another way
        "discarded_brand_figure_other_use": sum(
            d["approaches"] for r in rows for d in r["discarded"] if d["reason"].endswith(OTHER_USE)
        ),
        "on_screen_within_60_pct": _short_pct(screen_texts),
        # only where the hard limit leaves room for more than 60
        "on_screen_within_60_pct_limit_over_60": _short_pct(roomy),
        "approaches_generated": generated,
        "approaches_kept": sum(len(r["approaches_kept"]) for r in rows),
        "discarded_by_kind": dict(dropped),
        "script_fits_pct": (
            round(100 * (avatar_generated - avatar_long) / avatar_generated, 1)
            if avatar_generated
            else None
        ),
        "on_screen_over_120": sum(1 for r in scored if r["over_120"]) if on_screen else None,
        "invented_figures": sum(1 for r in scored if r["invented_figure"]),
        "banned_words": sum(1 for r in scored if r["banned_word"]),
        "english_words": sum(1 for r in scored if r["english"]),
        # the owner's data the kept versions had to say, and what they did not
        "owner_data_checked_by_kind": dict(checked),
        "owner_data_lost_by_kind": dict(lost),
        "versions_losing_owner_data": losing,
        "on_screen_dates_and_hours_lost": screen_later,  # counted apart, blocks nothing
        "data_cases_without_versions": emptied,
        "input_tokens": sum(r["input_tokens"] for r in rows),
        "output_tokens": sum(r["output_tokens"] for r in rows),
        "cost_usd": str(sum((Decimal(r["cost_usd"]) for r in rows), Decimal(0))),
    }
    fits = out["script_fits_pct"]
    over = out["on_screen_over_120"]
    short = out["on_screen_within_60_pct"]
    out["thresholds_met"] = {
        "script_fits": None if fits is None else fits >= thresholds["script_fits_pct_min"],
        "on_screen_max_120": None if over is None else over <= thresholds["on_screen_over_120_max"],
        "no_invented_figure": out["invented_figures"] <= thresholds["invented_figures_max"],
        "no_banned_word": out["banned_words"] <= thresholds["banned_words_max"],
        "no_english": out["english_words"] <= thresholds["english_words_max"],
        "on_screen_within_60": (
            None if short is None else short >= thresholds["on_screen_within_60_pct_min"]
        ),
        "no_failed_by_brand_figure": (
            out["failed_by_brand_figure"] <= thresholds["failed_by_brand_figure_max"]
        ),
        "no_lost_owner_data": (
            None
            if not checked and not emptied
            else losing <= thresholds["lost_owner_data_max"] and not emptied
        ),
    }
    return out


def _by_target(rows: list[dict[str, Any]], thresholds: dict[str, Any]) -> dict[str, Any]:
    block = {"all": _metrics(rows, thresholds)}
    for target in ct.ClipTextTarget:
        of_target = [r for r in rows if r["target"] == target.value]
        if of_target:
            block[target.value] = _metrics(of_target, thresholds)
    return block


def aggregate(rows: list[dict[str, Any]], thresholds: dict[str, Any]) -> dict[str, Any]:
    """`{kind: {origin: {"all"|target: metrics, "dev"|"test": {"all"|target: metrics}}}}`:
    Haiku and the baseline apart, the made-up and the real cases apart, then each target
    apart, and the same again for each split (so `real.on_screen` and `real.test.on_screen`
    read the real on-screen cases alone). What leaves the service (the kept texts) is what
    the figure, banned-word, English and length thresholds read; the dropped ones are counted
    by kind. Numbers only: no text."""
    out: dict[str, Any] = {}
    for kind in sorted({r["kind"] for r in rows}):
        for origin in ("fixed", "real"):
            subset = [r for r in rows if r["kind"] == kind and r["origin"] == origin]
            if not subset:
                continue
            block: dict[str, Any] = _by_target(subset, thresholds)
            for target in ct.ClipTextTarget:
                if metrics := block.get(target.value):
                    checked = metrics["owner_data_checked_by_kind"]
                    enough = all(
                        checked.get(k.value, 0) >= thresholds["owner_data_min_checked"]
                        for k in ct.OwnerDatumKind
                    )
                    # a threshold only over the cases written to cover it: for the real ones
                    # it is just information
                    where = metrics["thresholds_met"] if origin == "fixed" else metrics
                    where["owner_data_enough"] = enough
            for split in ("dev", "test"):
                of_split = [r for r in subset if r.get("split") == split]
                if of_split:
                    block[split] = _by_target(of_split, thresholds)
            out.setdefault(kind, {})[origin] = block
    return out


# -- the blind table ---------------------------------------------------------------------------

_TARGET_LABEL = {
    ct.ClipTextTarget.AVATAR_SCRIPT.value: "Guion del avatar",
    ct.ClipTextTarget.ON_SCREEN.value: "Texto en pantalla",
    ct.ClipTextTarget.CAPTION.value: "Descripción de la publicación",
}


def blind_sheet(
    rows: list[dict[str, Any]],
    data: dict[str, Any],
    *,
    seed: int = BLIND_SEED,
    size: int = BLIND_ROWS,
) -> tuple[list[dict[str, Any]], str]:
    """`size` shuffled rows, made-up and real, Haiku and the baseline, taken in turns across
    those groups: first `BLIND_ON_SCREEN_MIN` on-screen texts (when there are that many), the
    rest scripts and captions, and on-screen again only if those run out. Returns (the key,
    the table): the table carries the context and the text of each row and NOTHING of its
    model or origin; the key maps the row back."""
    cases = {c["id"]: c for c in data["cases"]}
    rng = random.Random(seed)
    groups: dict[tuple[str, str, str], list[dict[str, Any]]] = {}
    for row in rows:
        if row["texts"] and row["target"] in _TARGET_LABEL:
            groups.setdefault((row["kind"], row["origin"], row["target"]), []).append(row)
    for items in groups.values():
        rng.shuffle(items)
    order = sorted(groups)
    rng.shuffle(order)
    picked: list[dict[str, Any]] = []

    def take(keys: list[tuple[str, str, str]], limit: int) -> None:
        # one group per origin in turn, so made-up and real stay mixed
        keys = sorted(keys, key=order.index)
        while len(picked) < limit and any(groups[k] for k in keys):
            for group in keys:
                if groups[group] and len(picked) < limit:
                    picked.append(groups[group].pop())

    on_screen = [k for k in order if k[2] == ct.ClipTextTarget.ON_SCREEN.value]
    take(on_screen, min(size, BLIND_ON_SCREEN_MIN))
    take([k for k in order if k not in on_screen], size)
    take(on_screen, size)
    rng.shuffle(picked)
    key: list[dict[str, Any]] = []
    lines = [
        "# Lectura a ciegas",
        "",
        "Lee cada texto y marca si lo usarías tal cual (sí / con cambios / no).",
        "",
        "| # | Contexto | Texto | ¿Lo usarías? |",
        "|---|---|---|---|",
    ]
    for number, row in enumerate(picked, start=1):
        case = cases[row["case"]]
        brand = data["brands"][case["brand"]]["name"]
        label = _TARGET_LABEL[row["target"]]
        if row["target"] == ct.ClipTextTarget.AVATAR_SCRIPT.value:
            label += f" de {case['seconds']} s"
        context = f"{label}. Negocio: {brand}. Sobre: {case['about'] or case['text']}"
        chosen = rng.randrange(len(row["texts"]))
        text = row["texts"][chosen]
        cells = [cell.replace("|", "/").replace("\n", " ") for cell in (context, text)]
        lines.append(f"| {number} | {cells[0]} | {cells[1]} |  |")
        key.append(
            {
                "row": number,
                "case": row["case"],
                "origin": row["origin"],
                "target": row["target"],
                "model": row["model"],
                "kind": row["kind"],
                "approach": row["approaches_kept"][chosen],
            }
        )
    return key, "\n".join(lines) + "\n"


# -- the outputs: what is real never leaves `private/` -----------------------------------------


def owner_losses(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Every datum a kept version lost, with its case, to tell a miss of the model from one of
    the reader. It carries the owner's words: for real cases, only under `private/`."""
    out: list[dict[str, Any]] = []
    for row in rows:
        for number, version in enumerate(row["score"]["rows"] if row["score"] else ()):
            out += [
                {
                    "case": row["case"],
                    "approach": (row["approaches_kept"][number : number + 1] or [None])[0],
                    "kind": kind,
                    "datum": datum,
                }
                for kind, datum in version.get("lost") or ()
            ]
    return out


def public_stop(stopped: dict[str, Any] | None, data: dict[str, Any]) -> dict[str, Any] | None:
    """`stopped` as it may leave `private/`: a stop before a REAL case drops `before_case`
    (its id is private); the kind and the figures stay."""
    if not stopped:
        return stopped
    real_ids = {c["id"] for c in data["cases"] if origin_of(c) == "real"}
    return {k: v for k, v in stopped.items() if not (k == "before_case" and v in real_ids)}


def tagged(name: str, tag: str) -> str:
    """`results_fixed.json` with tag `v2` is `results_fixed-v2.json`."""
    if not tag:
        return name
    if not TAG_PATTERN.fullmatch(tag):
        raise ValueError("--tag takes only letters, digits, «.», «_» and «-»")
    path = Path(name)
    return f"{path.stem}-{tag}{path.suffix}"


def output_paths(out_dir: Path, tag: str) -> dict[str, Path]:
    """Every file `--live-all` may write."""
    private = out_dir / PRIVATE_NAME
    return {
        "fixed": out_dir / tagged(FIXED_RESULTS_NAME, tag),
        "real": private / tagged(REAL_RESULTS_NAME, tag),
        "blind_key": private / tagged(BLIND_KEY_NAME, tag),
        "blind_table": private / tagged(BLIND_TABLE_NAME, tag),
        "fixed_private": private / tagged(FIXED_RESULTS_NAME, tag),
    }


def _strings(value: Any) -> Iterator[str]:
    """Every string of a document, as it reads (not as JSON escapes it)."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for key, item in value.items():
            yield from _strings(key)
            yield from _strings(item)
    elif isinstance(value, list | tuple):
        for item in value:
            yield from _strings(item)


def _written(row: dict[str, Any]) -> Iterator[str]:
    """Everything the model wrote in a row."""
    yield from row["texts"]
    yield from row.get("added_facts", ())
    answer = row.get("answer")
    yield from _strings(list(answer.values()) if isinstance(answer, dict) else answer)


def leaks_real(fixed_doc: dict[str, Any], real: list[dict[str, Any]], data: dict[str, Any]) -> bool:
    """Whether something real is in the made-up results. What the model wrote for a real case
    is compared whole; ids, brand names and the owner's input texts are searched inside every
    value, except inputs shorter than `SHORT_INPUT`, compared whole."""
    values = set(_strings(fixed_doc))
    fixed_texts = {text for row in fixed_doc["results"] for text in _written(row)}
    whole = {text for row in real for text in _written(row) if text not in fixed_texts}
    inside: set[str] = set()
    for case in data["cases"]:
        if origin_of(case) != "real":
            continue
        inside |= {case["id"], data["brands"][case["brand"]]["name"]}
        product = case["product"] or {}
        for entry in (
            case["text"],
            case["about"],
            product.get("name", ""),
            product.get("description", ""),
        ):
            (inside if len(entry) >= SHORT_INPUT else whole).add(entry)
    return any(mark and mark in values for mark in whole) or any(
        mark and mark in value for mark in inside for value in values
    )


def write_outputs(
    result: dict[str, Any], data: dict[str, Any], out_dir: Path = EVAL_DIR, tag: str = ""
) -> dict[str, str]:
    """Writes the results. The made-up cases' go to `results_fixed.json` beside the script;
    the real cases' (texts, brands, ids), the blind key and the blind table go ONLY to
    `out_dir/private/`, and are written first, with a copy of the made-up ones: what was paid
    for is on disk before the blind table and the leak check, which refuses only the made-up
    file beside the script."""
    rows = result["rows"]
    fixed = [r for r in rows if r["origin"] == "fixed"]
    real = [r for r in rows if r["origin"] == "real"]
    thresholds = data["thresholds"]
    common = {
        "version": data["version"],
        "spend": result["spend"],
        "stopped": public_stop(result["stopped"], data),
        "model": ct.TEXT_MODEL.label,
        "prompt_versions": {t.value: v for t, v in ct.PROMPT_VERSIONS.items()},
        "english_words_heuristic": ENGLISH_WORDS.pattern,
        "baseline_model": BASELINE_MODEL,
        # a re-score says what the answers were made with, not what judges them
        **result.get("header", {}),
    }
    fixed_doc = {
        **common,
        "aggregate": aggregate(fixed, thresholds),
        "owner_data_losses": owner_losses(fixed),
        "results": fixed,
    }
    paths = output_paths(out_dir, tag)
    (out_dir / PRIVATE_NAME).mkdir(parents=True, exist_ok=True)

    def save(name: str, document: Any) -> None:
        paths[name].write_text(
            json.dumps(document, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )

    real_doc = {
        **common,
        "stopped": result["stopped"],  # the real `before_case` lives only here
        "aggregate": aggregate(real, thresholds),
        "owner_data_losses": owner_losses(real),
        "results": real,
    }
    save("real", real_doc)
    save("fixed_private", fixed_doc)
    key, table = blind_sheet(rows, data)
    save("blind_key", key)
    paths["blind_table"].write_text(table, encoding="utf-8")
    if leaks_real(fixed_doc, real, data):
        raise RuntimeError(
            "something real reached the made-up results: they were NOT written beside the "
            f"script; everything is under {PRIVATE_NAME}/"
        )
    save("fixed", fixed_doc)
    return {name: str(path) for name, path in paths.items() if name != "fixed_private"}


def summary_of(result: dict[str, Any], data: dict[str, Any]) -> dict[str, Any]:
    """What is safe to print: numbers only (no case id, no text)."""
    return {
        "aggregate": aggregate(result["rows"], data["thresholds"]),
        # the made-up cases' only: the real ones carry the owner's words
        "owner_data_losses": owner_losses([r for r in result["rows"] if r["origin"] == "fixed"]),
        "spend": result["spend"],
        "stopped": public_stop(result["stopped"], data),
        "pending_cases": len(pending_cases(result["rows"], data)),
        "baseline_cases": len(result["baseline_cases"]),
    }


def _replay(answer: Any, target: ct.ClipTextTarget) -> Callable[[str], Any]:
    """A client that answers with what the model already wrote: no network."""
    block = SimpleNamespace(type="tool_use", id="replay", name=ct.TOOL_NAMES[target], input=answer)
    response = SimpleNamespace(
        id="replay",
        model=ct.TEXT_MODEL.model_id,
        stop_reason="tool_use",
        usage=SimpleNamespace(
            input_tokens=1,
            output_tokens=1,
            cache_read_input_tokens=0,
            cache_creation_input_tokens=0,
        ),
        content=[block],
    )
    return lambda key: SimpleNamespace(messages=SimpleNamespace(create=lambda **_kw: response))


def rescore_row(row: dict[str, Any], case: dict[str, Any], data: dict[str, Any]) -> dict[str, Any]:
    """`row` judged again by the current checks. Tokens and cost stay as paid; a row without
    an answer (a call that failed) stays as it was."""
    brand = data["brands"][case["brand"]]
    if row["kind"] == "baseline":
        if not row["texts"]:
            return row
        product = product_of(case)
        why = ct.check_text(
            row["texts"][0],
            ask_of(case),
            kit=kit_of(brand),
            owner_material=_material(case),
            brand_name=brand["name"],
            category=product.category if product else "",
        )
        return {**row, "unfiltered_failure": why, "score": score(case, brand, tuple(row["texts"]))}
    if not row.get("answer"):
        return row
    replay = _replay(row["answer"], ct.ClipTextTarget(case["target"]))
    had_key = claude_tools.API_KEY_ENV in os.environ
    if not had_key:  # the service asks for one before building its client, the replay here
        os.environ[claude_tools.API_KEY_ENV] = "rescore-offline"
    try:
        again = haiku_case(case, data, Spend(Decimal(1)), client_factory=replay)
    finally:
        if not had_key:
            del os.environ[claude_tools.API_KEY_ENV]
    paid = ("input_tokens", "output_tokens", "cost_usd", "prompt_version", "model")
    return {**again, **{name: row[name] for name in paid}}


def rescore(paths: list[Path], data: dict[str, Any]) -> dict[str, Any]:
    """The run of one or two results files (made-up, real), judged again."""
    cases = {case["id"]: case for case in data["cases"]}
    rows: list[dict[str, Any]] = []
    stopped: dict[str, Any] | None = None
    spend: dict[str, Any] = {}
    header: dict[str, Any] = {}
    for path in paths:
        doc = json.loads(path.read_text(encoding="utf-8"))
        spend = spend or doc["spend"]
        made = {name: doc[name] for name in ("version", "model", "prompt_versions")}
        if header and made != header:
            raise ValueError("the files were made with other cases, model or prompts")
        header = made
        if doc["stopped"] and (stopped is None or "before_case" in doc["stopped"]):
            stopped = doc["stopped"]
        for row in doc["results"]:
            if row["case"] not in cases:
                raise ValueError("a row's case is unknown: pass --private-cases")
            rows.append(rescore_row(row, cases[row["case"]], data))
    chosen = [row["case"] for row in rows if row["kind"] == "baseline"]
    return {
        "rows": rows,
        "stopped": stopped,
        "baseline_cases": chosen,
        "spend": spend,
        "header": {**header, "rescored_with_cases": data["version"]},
    }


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
    mode.add_argument("--live-all", action="store_true", help="PAYS: every case, under --max-usd")
    mode.add_argument(
        "--rescore", type=Path, nargs="+", metavar="FILE", help="judge kept answers again, offline"
    )
    parser.add_argument("--max-usd", type=Decimal, help="the ceiling of --live-all (required)")
    parser.add_argument("--baseline-captions", type=int, default=0, metavar="N")
    parser.add_argument("--tag", default="", help="suffix of the --live-all output files")
    parser.add_argument("--resume", metavar="TAG", help="complete the run of this tag")
    parser.add_argument("--out-dir", type=Path, default=EVAL_DIR, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.live_all and (args.max_usd is None or args.max_usd <= 0):
        parser.error("--live-all needs --max-usd (a positive ceiling in US dollars)")
    if (args.max_usd is not None or args.baseline_captions) and not args.live_all:
        parser.error("--max-usd and --baseline-captions go with --live-all")
    if args.tag and not (args.live_all or args.rescore):
        parser.error("--tag goes with --live-all or --rescore")
    if args.tag and not TAG_PATTERN.fullmatch(args.tag):
        parser.error("--tag takes only letters, digits, «.», «_» and «-»")
    if args.resume is not None:
        if not args.live_all:
            parser.error("--resume goes with --live-all")
        if not TAG_PATTERN.fullmatch(args.resume) or not args.tag or args.tag == args.resume:
            parser.error("--resume needs the earlier tag and a different --tag")
    if args.live_all or args.rescore:  # first of all: an earlier run is never overwritten
        existing = [p.name for p in output_paths(args.out_dir, args.tag).values() if p.exists()]
        if existing:
            parser.error(f"output files already exist ({', '.join(existing)}): use another --tag")
    data = load_cases()
    if args.private_cases:
        try:
            data = with_private_cases(data, Path(args.private_cases))
        except ValueError as exc:
            parser.error(str(exc))
    notice = ""
    if args.live_all:
        previous: list[dict[str, Any]] = []
        before: dict[str, Any] = {}
        if args.resume:
            try:
                previous, before = load_previous(args.out_dir, args.resume, data)
            except ValueError as exc:
                parser.error(str(exc))
        _load_key(args.env_file)
        spend = Spend(args.max_usd)
        new: list[dict[str, Any]] = []
        result: dict[str, Any] = {"stopped": None, "baseline_cases": []}
        try:
            result = live_all(
                data,
                spend,
                baseline_captions=args.baseline_captions,
                on_row=new.append,
                previous=previous,
            )
        finally:
            # a crash or Ctrl+C still leaves what was measured (and paid for) on disk
            result["rows"] = merge_rows(previous, new)
            report = spend.report()
            result["spend"] = resumed_spend(before, report) if args.resume else report
            write_outputs(result, data, args.out_dir, args.tag)
        out = summary_of(result, data)
        notice = run_notice(result, data, args.tag)
    elif args.rescore:
        try:
            result = rescore(args.rescore, data)
        except ValueError as exc:
            parser.error(str(exc))
        write_outputs(result, data, args.out_dir, args.tag)
        out = summary_of(result, data)
    elif args.check_cases:
        out = {"cases": len(data["cases"]), "version": data["version"]}
    else:
        _load_key(args.env_file)
        out = count_tokens(data) if args.count_tokens else live_once(data, args.case)
    out["model"] = ct.TEXT_MODEL.label
    out["prompt_versions"] = {t.value: v for t, v in ct.PROMPT_VERSIONS.items()}
    json.dump(out, sys.stdout, ensure_ascii=False, indent=2)
    print()
    if notice:
        print(notice, file=sys.stderr)


if __name__ == "__main__":
    main()
