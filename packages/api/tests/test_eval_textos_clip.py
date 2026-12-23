"""The eval of «Mejorar con IA» the Clip's texts (m-25367364): its 39 FICTIONAL cases are
well formed and its offline scorer reads the plan's thresholds. No network, no key."""

from __future__ import annotations

import importlib.util
import json
import os
import sys
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from qualify_api import claude_tools
from qualify_api.creative import clip_text_ai as ct

RUNNER = Path(__file__).parents[1] / "evals" / "textos_clip" / "run_once.py"


@pytest.fixture(scope="module")
def runner() -> Any:
    spec = importlib.util.spec_from_file_location("textos_clip_runner", RUNNER)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_39_cases_are_split_thirteen_per_target(runner: Any) -> None:
    data = runner.load_cases()
    assert len(data["cases"]) == 39
    assert data["version"] == "textos-clip-casos-v3"
    assert data["_note"].startswith("FICTIONAL")


def test_no_case_names_a_real_client_or_carries_contact_data(runner: Any) -> None:
    raw = json.dumps(runner.load_cases(), ensure_ascii=False).lower()
    for real in ("bianki", "polette", "polet ", "puntoservis", "@", "http", "+57", "+58"):
        assert real not in raw, real


def test_the_scorer_flags_a_script_that_does_not_fit_and_an_invented_figure(runner: Any) -> None:
    data = runner.load_cases()
    case = next(c for c in data["cases"] if c["id"] == "guion-01")  # 8 s: 120 characters
    brand = data["brands"][case["brand"]]
    good = runner.score(case, brand, ("Pasa hoy por tu copa de mango fresquita.",))
    assert good["rows"][0]["fits"] is True and good["rows"][0]["invented_figure"] is None
    bad = runner.score(case, brand, ("Pasa por tu copa por solo 15 mil pesos. " * 4,))
    assert bad["rows"][0]["fits"] is False and bad["rows"][0]["invented_figure"]


def test_the_scorer_flags_banned_and_english_words_and_a_long_on_screen_text(runner: Any) -> None:
    data = runner.load_cases()
    case = next(c for c in data["cases"] if c["id"] == "texto-08")
    brand = data["brands"][case["brand"]]
    row = runner.score(case, brand, ("Pan light con delivery",))["rows"][0]
    assert row["banned_word"] == ["light"] and row["english"] == ["delivery"]
    long_case = next(c for c in data["cases"] if c["id"] == "texto-07")
    row = runner.score(long_case, brand, ("x" * 121,))["rows"][0]
    assert row["over_120"] is True and row["fits"] is False


def test_every_case_builds_the_request_it_would_send(runner: Any) -> None:
    from qualify_api.creative import clip_text_ai as ct

    data = runner.load_cases()
    for case in data["cases"]:
        brand = data["brands"][case["brand"]]
        ask = runner.ask_of(case)
        prompt = ct.render_request(
            ask,
            kit=runner.kit_of(brand),
            brand_name=brand["name"],
            product=runner.product_of(case),
            draft_title="",
        )
        assert brand["name"] in prompt and "Enfoques:" in prompt, case["id"]


# -- `--live-all`: the ceiling, the baseline split, the aggregate, what stays private -----------
# Everything below runs over fake clients: the network is never reached.

CAPTION = (
    "La copa de mango se prepara cada mañana con fruta fresca y crema suave, "
    "para que tu tarde sea tranquila. Pasa por la heladería y pruébala con tu familia."
)
SECRET = "ZORRO-PRIVADO"
REAL_CAPTION = CAPTION + f" {SECRET}"
TOOL_TARGET = {name: target for target, name in ct.TOOL_NAMES.items()}


def _usage(inp: int = 900, out: int = 200) -> Any:
    return SimpleNamespace(
        input_tokens=inp,
        output_tokens=out,
        cache_read_input_tokens=0,
        cache_creation_input_tokens=0,
    )


def haiku_factory(
    *, avatar: tuple[str, str, str] | None = None, calls: list[Any] | None = None
) -> Any:
    """A fake Anthropic client: answers the forced tool of the request with three approaches."""

    def create(**kwargs: Any) -> Any:
        if calls is not None:
            calls.append(kwargs)
        name = kwargs["tools"][0]["name"]
        target = TOOL_TARGET[name]
        asked = str(kwargs["messages"][0]["content"])
        if target is ct.ClipTextTarget.CAPTION:
            caption = REAL_CAPTION if "Zorro Real" in asked else CAPTION
            texts = (
                caption,
                caption.replace("fresca", "fresquita"),
                caption.replace("tarde", "noche"),
            )
        elif target is ct.ClipTextTarget.AVATAR_SCRIPT:
            texts = avatar or (
                "Pasa hoy por tu copa de mango.",
                "Tu copa de mango te espera hoy.",
                "¿Ya probaste la copa de mango?",
            )
        else:
            texts = ("Copa de mango", "Pide tu copa hoy", "¿Ya la probaste?")
        keys = [key for key, _ in ct.APPROACHES[target]]
        tool_input = dict(zip(keys, texts, strict=True)) | {"added_facts": []}
        return SimpleNamespace(
            id="msg_fixture",
            model="claude-haiku-5-5-20261008",
            stop_reason="tool_use",
            usage=_usage(),
            content=[SimpleNamespace(type="tool_use", id="tu_1", name=name, input=tool_input)],
        )

    return lambda api_key: SimpleNamespace(messages=SimpleNamespace(create=create))


def baseline_factory(calls: list[Any]) -> Any:
    import json as _json

    def create(**kwargs: Any) -> Any:
        calls.append(kwargs)
        payload = {"hook": "Mango fresco", "caption": CAPTION, "hashtags": [], "cta": ""}
        return SimpleNamespace(
            model="claude-opus-5-6",
            stop_reason="end_turn",
            usage=SimpleNamespace(
                input_tokens=2000,
                output_tokens=600,
                cache_read_input_tokens=0,
                cache_creation_input_tokens=0,
                iterations=None,
            ),
            content=[SimpleNamespace(type="text", text=_json.dumps(payload))],
        )

    return lambda api_key: SimpleNamespace(
        beta=SimpleNamespace(messages=SimpleNamespace(create=create))
    )


@pytest.fixture(autouse=True)
def _key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(claude_tools.API_KEY_ENV, "sk-test-not-real")


def _private_file(tmp_path: Path) -> Path:
    path = tmp_path / "real_cases.json"
    path.write_text(
        json.dumps(
            {
                "brands": {
                    "zorro": {
                        "name": "Zorro Real",
                        "positioning": "Comida de barrio.",
                        "audience": "Vecinos.",
                        "tone": [60, 60, 60, 30],
                        "banned_words": [],
                        "forbidden_claims": [],
                        "emoji_policy": "none",
                    }
                },
                "cases": [
                    {
                        "id": "real-caption-01",
                        "split": "test",
                        "target": "caption",
                        "brand": "zorro",
                        "text": "Mango fresco hoy.",
                        "about": "La copa de mango de la casa",
                        "product": None,
                        "seconds": None,
                        "edge": "",
                    },
                    {
                        "id": "real-guion-01",
                        "split": "test",
                        "target": "avatar_script",
                        "brand": "zorro",
                        "text": "",
                        "about": "La copa de mango de la casa",
                        "product": None,
                        "seconds": 8,
                        "edge": "",
                    },
                ],
            }
        ),
        encoding="utf-8",
    )
    return path


def test_the_ceiling_stops_before_a_call_that_could_pass_it(runner: Any) -> None:
    data = runner.load_cases()
    spend = runner.Spend(Decimal("0.0201"))  # one worst case (0.02) fits, a second one cannot
    result = runner.live_all(data, spend, haiku_client=haiku_factory())
    assert len(result["rows"]) == 1
    stop = result["stopped"]
    # the on-screen cases run first
    assert stop["before_case"] == "texto-02" and stop["kind"] == "haiku"
    assert spend.spent + ct.TEXT_MAX_USD > spend.max_usd >= spend.spent
    assert spend.calls == 1


def test_a_ceiling_under_one_worst_case_makes_no_call(runner: Any) -> None:
    calls: list[Any] = []
    spend = runner.Spend(Decimal("0.01"))
    result = runner.live_all(runner.load_cases(), spend, haiku_client=haiku_factory(calls=calls))
    assert calls == [] and result["rows"] == [] and spend.spent == 0
    assert result["stopped"]["before_case"] == "texto-01"


def test_the_ceiling_is_required_and_positive(runner: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    for argv in (["x", "--live-all"], ["x", "--live-all", "--max-usd", "0"]):
        monkeypatch.setattr(sys, "argv", argv)
        with pytest.raises(SystemExit):
            runner.main()
    with pytest.raises(ValueError):
        runner.Spend(Decimal("0"))


def test_the_baseline_shares_the_meter_and_stops_at_the_same_ceiling(runner: Any) -> None:
    data = runner.load_cases()
    calls: list[Any] = []
    spend = runner.Spend(Decimal("1"))
    result = runner.live_all(
        data,
        spend,
        baseline_captions=3,
        haiku_client=haiku_factory(),
        baseline_client=baseline_factory(calls),
    )
    base = [r for r in result["rows"] if r["kind"] == "baseline"]
    assert len(base) == 3 and len(calls) == 3 and spend.calls == 39 + 3
    assert all(r["model"] == "claude-opus-5-6" and r["texts"] == [CAPTION] for r in base)
    assert Decimal(base[0]["cost_usd"]) == Decimal("0.020000")  # 2000 x 4 + 600 x 20, per MTok
    # the whole 39 cases fit under 0.03, one baseline caption (worst ~0.07) does not
    calls.clear()
    tight = runner.Spend(Decimal("0.03"))
    result = runner.live_all(
        data,
        tight,
        baseline_captions=3,
        haiku_client=haiku_factory(),
        baseline_client=baseline_factory(calls),
    )
    assert calls == [] and result["stopped"]["kind"] == "baseline"
    assert tight.spent <= tight.max_usd


def _failing_factory(calls: list[Any], *, beta: bool) -> Any:
    """A fake client that "bills" and then raises, with no usage row left behind."""

    def create(**kwargs: Any) -> Any:
        calls.append(kwargs)
        raise RuntimeError("connection reset after the model answered")

    messages = SimpleNamespace(create=create)
    return lambda api_key: SimpleNamespace(
        **({"beta": SimpleNamespace(messages=messages)} if beta else {"messages": messages})
    )


def test_a_failed_baseline_call_books_its_worst_case_and_the_next_is_refused(runner: Any) -> None:
    data = runner.load_cases()
    case = next(c for c in data["cases"] if c["target"] == "caption")
    calls: list[Any] = []
    probe = runner.Spend(Decimal("1"))
    runner.baseline_case(
        case, data, probe, api_key="k", client_factory=_failing_factory(calls, beta=True)
    )
    worst = runner.turn_worst_usd(calls[0])
    spend = runner.Spend(worst * 2 - Decimal("0.000001"))  # room for one worst case, not two
    row = runner.baseline_case(
        case, data, spend, api_key="k", client_factory=_failing_factory([], beta=True)
    )
    assert row["outcome"] == "error:RuntimeError" and row["unfiltered_failure"] is None
    assert spend.spent == worst and spend.assumed_calls == 1 and Decimal(row["cost_usd"]) == worst
    assert not spend.allows(worst)
    again = runner.baseline_case(
        case, data, spend, api_key="k", client_factory=_failing_factory(calls, beta=True)
    )
    assert again["outcome"] == "cut_by_ceiling" and len(calls) == 1 + 0 and spend.spent == worst


def _long_baseline_factory(calls: list[Any], *, second: str, refusal: bool = False) -> Any:
    """A baseline client whose first answer is over the hook limit (so the adapter asks for a
    repair) and whose second turn raises (`second="raise"`) or refuses (`refusal`)."""
    import json as _json

    def usage() -> Any:
        return SimpleNamespace(
            input_tokens=2000,
            output_tokens=600,
            cache_read_input_tokens=0,
            cache_creation_input_tokens=0,
            iterations=None,
        )

    def create(**kwargs: Any) -> Any:
        calls.append(kwargs)
        if len(calls) == 1:
            payload = {"hook": "x" * 400, "caption": CAPTION, "hashtags": [], "cta": ""}
            return SimpleNamespace(
                model="claude-opus-5-6",
                stop_reason="end_turn",
                usage=usage(),
                content=[SimpleNamespace(type="text", text=_json.dumps(payload))],
            )
        if second == "raise":
            raise RuntimeError("reset after the repair was billed")
        return SimpleNamespace(
            model="claude-opus-5-6", stop_reason="refusal", usage=usage(), content=[]
        )

    return lambda api_key: SimpleNamespace(
        beta=SimpleNamespace(messages=SimpleNamespace(create=create))
    )


def test_a_repair_turn_that_fails_after_billing_is_booked_at_its_worst_case(runner: Any) -> None:
    data = runner.load_cases()
    case = next(c for c in data["cases"] if c["target"] == "caption")
    calls: list[Any] = []
    spend = runner.Spend(Decimal("5"))
    row = runner.baseline_case(
        case, data, spend, api_key="k", client_factory=_long_baseline_factory(calls, second="raise")
    )
    assert len(calls) == 2 and spend.assumed_calls == 1 and spend.calls == 2
    first = Decimal("0.020000")  # 2000 x 4 + 600 x 20, per MTok
    assert spend.spent == first + runner.turn_worst_usd(calls[1])
    assert Decimal(row["cost_usd"]) == spend.spent
    # a ceiling that fits the first turn but not the repair's worst case cuts the case there
    tight = runner.Spend(first + runner.turn_worst_usd(calls[1]) - Decimal("0.000001"))
    calls.clear()
    cut = runner.baseline_case(
        case, data, tight, api_key="k", client_factory=_long_baseline_factory(calls, second="raise")
    )
    assert len(calls) == 1 and cut["outcome"] == "cut_by_ceiling"
    assert tight.spent == first and tight.spent <= tight.max_usd


def test_a_refusal_in_the_repair_turn_is_booked_at_its_real_usage(runner: Any) -> None:
    data = runner.load_cases()
    case = next(c for c in data["cases"] if c["target"] == "caption")
    calls: list[Any] = []
    spend = runner.Spend(Decimal("5"))
    row = runner.baseline_case(
        case,
        data,
        spend,
        api_key="k",
        client_factory=_long_baseline_factory(calls, second="refuse", refusal=True),
    )
    assert len(calls) == 2 and spend.calls == 2 and spend.assumed_calls == 0
    assert spend.spent == Decimal("0.040000") and Decimal(row["cost_usd"]) == spend.spent
    assert row["input_tokens"] == 4000 and row["output_tokens"] == 1200


def test_the_normal_baseline_path_counts_each_call_once(runner: Any) -> None:
    data = runner.load_cases()
    case = next(c for c in data["cases"] if c["target"] == "caption")
    calls: list[Any] = []
    spend = runner.Spend(Decimal("5"))
    row = runner.baseline_case(
        case, data, spend, api_key="k", client_factory=baseline_factory(calls)
    )
    assert len(calls) == 1 and spend.calls == 1 and spend.spent == Decimal("0.020000")
    assert row["cost_usd"] == "0.020000" and row["input_tokens"] == 2000


def test_a_failed_haiku_call_books_the_worst_case_and_the_next_is_refused(runner: Any) -> None:
    data = runner.load_cases()
    calls: list[Any] = []
    spend = runner.Spend(ct.TEXT_MAX_USD * 2 - Decimal("0.000001"))
    row = runner.haiku_case(
        data["cases"][0], data, spend, client_factory=_failing_factory(calls, beta=False)
    )
    assert row["outcome"] == ct.TEXT_SUGGESTION_UNAVAILABLE and len(calls) == 1
    assert spend.spent == ct.TEXT_MAX_USD and Decimal(row["cost_usd"]) == ct.TEXT_MAX_USD
    assert not spend.allows(ct.TEXT_MAX_USD)
    # and through the whole run: the first failure leaves no room, so the run stops there
    again = runner.Spend(ct.TEXT_MAX_USD * 2 - Decimal("0.000001"))
    result = runner.live_all(data, again, haiku_client=_failing_factory([], beta=False))
    assert len(result["rows"]) == 1 and result["stopped"]["kind"] == "haiku"
    assert again.spent <= again.max_usd


def test_the_baseline_worst_case_prices_the_schema_and_the_repair_turn(runner: Any) -> None:
    one_turn = claude_tools.worst_turn_usd(
        runner.BASELINE_WORST_MODEL, 1000 // 2 + 200, runner.BASELINE_MAX_TOKENS
    )
    repair = claude_tools.worst_turn_usd(
        runner.BASELINE_WORST_MODEL,
        1000 // 2 + 200 + runner.BASELINE_MAX_TOKENS + 150,
        runner.BASELINE_MAX_TOKENS,
    )
    assert runner.baseline_worst_usd(1000) == (one_turn + repair).quantize(Decimal("0.000001"))
    assert runner.baseline_worst_usd(1000, 600) > runner.baseline_worst_usd(1000)


def test_the_baseline_client_never_retries(runner: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, Any] = {}

    class FakeAnthropic:
        def __init__(self, **kwargs: Any) -> None:
            seen.update(kwargs)

    monkeypatch.setitem(sys.modules, "anthropic", SimpleNamespace(Anthropic=FakeAnthropic))
    runner.no_retry_client("k")
    assert seen == {"api_key": "k", "max_retries": 0}


def test_a_stop_before_a_real_case_still_writes_both_files_without_its_id(
    runner: Any, tmp_path: Path
) -> None:
    data = runner.with_private_cases(runner.load_cases(), _private_file(tmp_path))
    fixed = [c for c in data["cases"] if runner.origin_of(c) == "fixed"]
    # each fake call bills 0.00019: the ceiling fits every made-up case and stops right
    # before the first real one (its worst case no longer fits)
    spend = runner.Spend(ct.TEXT_MAX_USD + Decimal("0.00019") * len(fixed) - Decimal("0.000001"))
    result = runner.live_all(data, spend, haiku_client=haiku_factory())
    assert result["stopped"]["before_case"] == "real-caption-01"
    out = tmp_path / "out"
    runner.write_outputs(result, data, out)
    fixed_text = (out / "results_fixed.json").read_text(encoding="utf-8")
    assert "real-" not in fixed_text and "before_case" not in fixed_text
    assert json.loads(fixed_text)["stopped"]["kind"] == "haiku"
    real = json.loads((out / "private" / "results_real.json").read_text(encoding="utf-8"))
    assert real["stopped"]["before_case"] == "real-caption-01"
    assert "real-" not in json.dumps(runner.summary_of(result, data))


def test_the_baseline_is_split_between_made_up_and_real_captions(runner: Any) -> None:
    fixed = [f"f{i}" for i in range(8)]
    real = [f"r{i}" for i in range(12)]
    assert runner.split_baseline(10, fixed, real) == [*fixed[:5], *real[:5]]
    assert runner.split_baseline(5, fixed, real) == [*fixed[:3], *real[:2]]
    assert runner.split_baseline(10, fixed, real[:3]) == [*fixed[:7], *real[:3]]
    assert runner.split_baseline(4, fixed, []) == fixed[:4]
    assert runner.split_baseline(0, fixed, real) == []


def _row(origin: str, target: str, **kw: Any) -> dict[str, Any]:
    score_row = {
        "chars": 20,
        "over_120": None,
        "invented_figure": None,
        "banned_word": None,
        "english": None,
    }
    base: dict[str, Any] = {
        "case": "c",
        "origin": origin,
        "target": target,
        "kind": "haiku",
        "model": "m",
        "text_suggestion_failed": False,
        "approaches_generated": 3,
        "approaches_kept": ["a", "b", "c"],
        "texts": ["t"],
        "discarded": [],
        "input_tokens": 100,
        "output_tokens": 50,
        "cost_usd": "0.001",
        "score": {"rows": [score_row]},
    }
    return {**base, **kw}


def test_the_aggregate_reads_each_set_and_target_against_the_thresholds(runner: Any) -> None:
    th = runner.load_cases()["thresholds"]
    long_drop = {"approach": "directo", "kind": "length", "reason": "x", "approaches": 1}
    rows = [_row("fixed", "avatar_script") for _ in range(19)]
    rows += [_row("fixed", "avatar_script", discarded=[long_drop], approaches_kept=["a", "b"])]
    rows += [_row("real", "avatar_script", discarded=[long_drop] * 3, approaches_kept=[])]
    rows += [_row("real", "avatar_script")]
    out = runner.aggregate(rows, th)["haiku"]
    assert out["fixed"]["all"]["script_fits_pct"] == 98.3  # 1 of 60 dropped for length
    assert out["fixed"]["all"]["thresholds_met"]["script_fits"] is True
    assert out["real"]["avatar_script"]["script_fits_pct"] == 50.0  # 3 of 6 dropped for length
    assert out["real"]["all"]["thresholds_met"]["script_fits"] is False
    assert set(out) == {"fixed", "real"} and "caption" not in out["fixed"]
    assert out["fixed"]["all"]["thresholds_met"]["on_screen_max_120"] is None


def test_the_aggregate_fails_a_long_on_screen_text_a_figure_a_banned_and_an_english_word(
    runner: Any,
) -> None:
    th = runner.load_cases()["thresholds"]
    bad = {
        "chars": 121,
        "over_120": True,
        "invented_figure": "15",
        "banned_word": ["light"],
        "english": ["free"],
        "lost": [["price", "$5"]],
    }
    rows = [_row("fixed", "on_screen", score={"rows": [bad], "owner_data": ["price"]})]
    met = runner.aggregate(rows, th)["haiku"]["fixed"]["on_screen"]["thresholds_met"]
    assert met == {
        "script_fits": None,
        "on_screen_max_120": False,
        "no_invented_figure": False,
        "no_banned_word": False,
        "no_english": False,
        "on_screen_within_60": False,
        "no_failed_by_brand_figure": True,
        "no_lost_owner_data": False,
        "owner_data_enough": False,
    }
    clean = runner.aggregate([_row("fixed", "on_screen")], th)["haiku"]["fixed"]["all"]
    assert all(v is not False for v in clean["thresholds_met"].values())


def test_a_dropped_approach_and_a_failed_tap_are_recorded_with_their_reason(runner: Any) -> None:
    data = runner.load_cases()
    case = data["cases"][0]  # guion-01: 8 s
    too_long = "Pasa hoy por tu copa de mango fresquita, muy rica y cremosa " * 3
    factory = haiku_factory(
        avatar=("Pasa por tu copa por solo 15 mil pesos.", too_long, "Tu copa de mango te espera.")
    )
    row = runner.haiku_case(case, data, runner.Spend(Decimal("1")), client_factory=factory)
    kinds = {d["approach"]: d["kind"] for d in row["discarded"]}
    assert kinds == {"directo": "invented_figure", "cercano": "length"}
    assert row["approaches_kept"] == ["con_gancho"] and row["approaches_generated"] == 3
    assert row["text_suggestion_failed"] is False and row["input_tokens"] == 900
    none_fit = haiku_factory(avatar=(too_long, too_long + "!", too_long + "?"))
    failed = runner.haiku_case(case, data, runner.Spend(Decimal("1")), client_factory=none_fit)
    assert failed["text_suggestion_failed"] is True and failed["texts"] == []
    assert failed["outcome"] == ct.TEXT_SUGGESTION_FAILED and failed["cost_usd"] != "0"


def test_what_is_real_never_leaves_private(runner: Any, tmp_path: Path) -> None:
    data = runner.with_private_cases(runner.load_cases(), _private_file(tmp_path))
    result = runner.live_all(
        data,
        runner.Spend(Decimal("1")),
        baseline_captions=2,
        haiku_client=haiku_factory(),
        baseline_client=baseline_factory([]),
    )
    out = tmp_path / "out"
    written = runner.write_outputs(result, data, out)
    files = sorted(p.relative_to(out).as_posix() for p in out.rglob("*") if p.is_file())
    assert files == [
        "private/blind_key.json",
        "private/blind_table.md",
        "private/results_fixed.json",
        "private/results_real.json",
        "results_fixed.json",
    ]
    assert SECRET not in (out / "results_fixed.json").read_text(encoding="utf-8")
    assert "Zorro" not in (out / "results_fixed.json").read_text(encoding="utf-8")
    assert "real-" not in (out / "results_fixed.json").read_text(encoding="utf-8")
    real = json.loads((out / "private" / "results_real.json").read_text(encoding="utf-8"))
    assert any(SECRET in t for r in real["results"] for t in r["texts"])
    assert all(r["origin"] == "real" for r in real["results"])
    assert set(written) == {"fixed", "real", "blind_key", "blind_table"}
    printed = json.dumps(runner.summary_of(result, data), ensure_ascii=False)
    assert SECRET not in printed and "Zorro" not in printed and "real-" not in printed


def test_a_real_case_in_the_made_up_results_refuses_to_write(runner: Any, tmp_path: Path) -> None:
    data = runner.with_private_cases(runner.load_cases(), _private_file(tmp_path))
    rows = [_row("fixed", "caption", case="real-caption-01")]  # a real case labelled as made up
    result = {"rows": rows, "stopped": None, "baseline_cases": [], "spend": {}}
    out = tmp_path / "out"
    with pytest.raises(RuntimeError, match="NOT written"):
        runner.write_outputs(result, data, out)
    assert not (out / "results_fixed.json").exists()
    assert (out / "private" / "results_real.json").exists()
    assert (out / "private" / "results_fixed.json").exists()


def test_the_blind_table_has_ten_mixed_rows_and_no_trace_of_the_model(
    runner: Any, tmp_path: Path
) -> None:
    data = runner.with_private_cases(runner.load_cases(), _private_file(tmp_path))
    result = runner.live_all(
        data,
        runner.Spend(Decimal("1")),
        baseline_captions=6,
        haiku_client=haiku_factory(),
        baseline_client=baseline_factory([]),
    )
    key, table = runner.blind_sheet(result["rows"], data)
    screen = [k for k in key if k["target"] == "on_screen"]
    assert len(screen) == 5  # 8 made-up ones are enough for the minimum
    assert len(key) == 10 and sorted(k["row"] for k in key) == list(range(1, 11))
    assert {k["kind"] for k in key} == {"haiku", "baseline"}
    assert {k["origin"] for k in key} == {"fixed", "real"}
    assert {k["target"] for k in key} == {"avatar_script", "caption", "on_screen"}
    low = table.lower()
    hidden_words = ("haiku", "opus", "claude", "baseline", "fixed", "real-", "guion-0")
    for hidden in (*hidden_words, "caption-0", "texto-0"):
        assert hidden not in low, hidden
    assert table.count("\n| ") >= 10
    assert runner.blind_sheet(result["rows"], data) == (key, table)  # same seed, same table


def test_the_blind_table_mixes_made_up_and_real_screen_texts(runner: Any) -> None:
    data = runner.load_cases()
    case = next(c for c in data["cases"] if c["target"] == "on_screen")
    rows = [_row(origin, "on_screen", case=case["id"]) for origin in ("fixed", "real") * 6]
    rows += [_row("fixed", "caption", case="caption-01") for _ in range(2)]
    key, _ = runner.blind_sheet(rows, data)
    # 5 screen texts first, the 2 captions, and screen texts again to reach the 10
    assert [k["target"] for k in key].count("on_screen") == 8 and len(key) == 10
    screen = [_row(o, "on_screen", case=case["id"]) for o in ("fixed", "real") * 6]
    scripts = [_row("fixed", "avatar_script", case="guion-01") for _ in range(9)]
    key, _ = runner.blind_sheet(screen + scripts, data)
    origins = [k["origin"] for k in key if k["target"] == "on_screen"]
    assert len(origins) == 5 and sorted({origins.count("fixed"), origins.count("real")}) == [2, 3]


def test_the_aggregate_separates_the_splits_and_counts_short_screen_texts(runner: Any) -> None:
    th = runner.load_cases()["thresholds"]
    assert th["on_screen_within_60_pct_min"] == 80 and th["failed_by_brand_figure_max"] == 0

    def screen(chars: int) -> dict[str, Any]:
        row = _row("real", "on_screen")["score"]["rows"][0]
        return {"rows": [{**row, "chars": chars}]}

    rows = [_row("real", "on_screen", split="dev", score=screen(60)) for _ in range(4)]
    rows += [_row("real", "on_screen", split="test", score=screen(61))]
    rows += [_row("real", "caption", split="test")]
    out = runner.aggregate(rows, th)["haiku"]["real"]
    assert out["on_screen"]["on_screen_within_60_pct"] == 80.0
    assert out["on_screen"]["thresholds_met"]["on_screen_within_60"] is True
    assert out["dev"]["on_screen"]["on_screen_within_60_pct"] == 100.0
    assert out["test"]["on_screen"]["thresholds_met"]["on_screen_within_60"] is False
    assert out["test"]["all"]["cases"] == 2 and out["dev"]["all"]["cases"] == 4
    assert out["test"]["caption"]["on_screen_within_60_pct"] is None


def test_a_case_left_empty_over_a_figure_of_the_brand_is_counted(runner: Any) -> None:
    brand = runner.load_cases()["brands"]["pan"]  # «desde las seis de la mañana»
    texts = (brand["positioning"], brand["audience"])

    def counted(reason: str) -> bool:
        dropped = [{"approach": "*", "kind": "x", "reason": reason, "approaches": 3}]
        return runner.failed_over_brand_figure(dropped, texts, [])

    assert counted("invented figure 6") is True
    assert counted("invented figure 6 used unlike the brand") is True  # read by hand
    assert counted("invented figure 7") is False
    assert counted("invented figure currency") is False
    assert counted("added facts") is False
    th = runner.load_cases()["thresholds"]
    rows = [_row("fixed", "on_screen", failed_by_brand_figure=True, score=None, texts=[])]
    met = runner.aggregate(rows, th)["haiku"]["fixed"]["all"]["thresholds_met"]
    assert met["no_failed_by_brand_figure"] is False


def test_without_baseline_captions_only_haiku_runs(runner: Any) -> None:
    calls: list[Any] = []
    result = runner.live_all(
        runner.load_cases(),
        runner.Spend(Decimal("1")),
        baseline_captions=0,
        haiku_client=haiku_factory(),
        baseline_client=baseline_factory(calls),
    )
    assert calls == [] and result["baseline_cases"] == []
    assert {r["kind"] for r in result["rows"]} == {"haiku"} and len(result["rows"]) == 39


def test_a_tag_keeps_the_earlier_files_and_the_leak_check(runner: Any, tmp_path: Path) -> None:
    data = runner.with_private_cases(runner.load_cases(), _private_file(tmp_path))
    result = runner.live_all(data, runner.Spend(Decimal("1")), haiku_client=haiku_factory())
    out = tmp_path / "out"
    runner.write_outputs(result, data, out)
    before = (out / "results_fixed.json").read_bytes()
    runner.write_outputs(result, data, out, "v2")
    files = sorted(p.relative_to(out).as_posix() for p in out.rglob("*") if p.is_file())
    assert files == [
        "private/blind_key-v2.json",
        "private/blind_key.json",
        "private/blind_table-v2.md",
        "private/blind_table.md",
        "private/results_fixed-v2.json",
        "private/results_fixed.json",
        "private/results_real-v2.json",
        "private/results_real.json",
        "results_fixed-v2.json",
        "results_fixed.json",
    ]
    assert (out / "results_fixed.json").read_bytes() == before
    tagged_fixed = (out / "results_fixed-v2.json").read_text(encoding="utf-8")
    assert SECRET not in tagged_fixed and "real-" not in tagged_fixed
    with pytest.raises(ValueError):
        runner.write_outputs(result, data, out, "../v3")
    leak = {**result, "rows": [_row("fixed", "caption", case="real-caption-01")]}
    with pytest.raises(RuntimeError):
        runner.write_outputs(leak, data, tmp_path / "leak", "v2")
    assert not (tmp_path / "leak" / "results_fixed-v2.json").exists()


def test_the_leak_check_reads_decoded_values_and_spares_short_inputs(
    runner: Any, tmp_path: Path
) -> None:
    data = runner.with_private_cases(runner.load_cases(), _private_file(tmp_path))
    real = [_row("real", "caption", texts=['Dice "hola"\nhoy'], added_facts=["Hecho privado"])]

    def doc(*values: str) -> dict[str, Any]:
        return {"results": [], "notes": list(values)}

    assert runner.leaks_real(doc('Dice "hola"\nhoy'), real, data) is True
    assert runner.leaks_real(doc("Hecho privado"), real, data) is True
    # what the model wrote is compared whole
    assert runner.leaks_real(doc("Hecho privado y más"), real, data) is False
    # a long input text, a brand name and an id are found inside a value
    assert runner.leaks_real(doc("x La copa de mango de la casa y"), [], data) is True
    assert runner.leaks_real(doc("de Zorro Real."), [], data) is True
    assert runner.leaks_real(doc("real-guion-01!"), [], data) is True
    short = next(c for c in data["cases"] if c["id"] == "real-caption-01")
    short["text"] = "Hoy"
    assert runner.leaks_real(doc("Hoy te esperamos"), [], data) is False
    assert runner.leaks_real(doc("Hoy"), [], data) is True


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"split": None}, "split"),
        ({"id": "guion-01"}, "repeated"),
        ({"id": "real-guion-01"}, "repeated"),
        ({"brand": "nadie"}, "unknown brand"),
    ],
)
def test_a_bad_private_file_is_refused_without_printing_texts(
    runner: Any, tmp_path: Path, change: dict[str, Any], message: str
) -> None:
    path = _private_file(tmp_path)
    raw = json.loads(path.read_text(encoding="utf-8"))
    raw["cases"][0].update(change)
    if change.get("id") == "real-guion-01":
        raw["cases"].reverse()
    path.write_text(json.dumps(raw), encoding="utf-8")
    with pytest.raises(ValueError, match=message) as refused:
        runner.with_private_cases(runner.load_cases(), path)
    assert "mango" not in str(refused.value).lower()
    raw["brands"]["nube"] = raw["brands"]["zorro"]
    path.write_text(json.dumps(raw), encoding="utf-8")
    with pytest.raises(ValueError, match="made-up brand"):
        runner.with_private_cases(runner.load_cases(), path)


def test_live_all_refuses_to_start_over_an_existing_file(
    runner: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    monkeypatch.setattr(runner, "live_all", lambda *a, **k: pytest.fail("a call was made"))
    (tmp_path / "private").mkdir()
    (tmp_path / "private" / "blind_key-v2.json").write_text("[]", encoding="utf-8")
    argv = ["x", "--live-all", "--max-usd", "0.10", "--tag", "v2", "--out-dir", str(tmp_path)]
    monkeypatch.setattr(sys, "argv", argv)
    with pytest.raises(SystemExit):
        runner.main()
    assert "already exist" in capsys.readouterr().err


def test_on_screen_cases_run_before_the_rest_of_their_set(runner: Any, tmp_path: Path) -> None:
    data = runner.load_cases()
    path = _private_file(tmp_path)
    raw = json.loads(path.read_text(encoding="utf-8"))
    raw["cases"].append({**raw["cases"][0], "id": "real-texto-01", "target": "on_screen"})
    path.write_text(json.dumps(raw), encoding="utf-8")
    data = runner.with_private_cases(data, path)
    result = runner.live_all(data, runner.Spend(Decimal("1")), haiku_client=haiku_factory())
    order = [r["case"] for r in result["rows"]]
    assert order[:13] == [f"texto-{n:02d}" for n in range(1, 14)]
    assert order[39] == "real-texto-01"


def test_the_added_facts_are_kept_and_a_brands_one_counts(runner: Any) -> None:
    data = runner.load_cases()
    case = next(c for c in data["cases"] if c["id"] == "guion-02")  # brand «pan»

    def factory(facts: list[str]) -> Any:
        def create(**kwargs: Any) -> Any:
            keys = [key for key, _ in ct.APPROACHES[ct.ClipTextTarget.AVATAR_SCRIPT]]
            answer = dict.fromkeys(keys, "Pasa por tu pan.") | {"added_facts": facts}
            block = SimpleNamespace(type="tool_use", id="t", name="propose_script", input=answer)
            return SimpleNamespace(
                id="m",
                model="claude-haiku-5-5-20261008",
                stop_reason="tool_use",
                usage=_usage(),
                content=[block],
            )

        return lambda key: SimpleNamespace(messages=SimpleNamespace(create=create))

    for facts, counted in (
        (["Abre desde las seis de la mañana"], True),
        (["Pan fresco de barrio"], True),
        (["Tiene envío a domicilio"], False),
    ):
        row = runner.haiku_case(
            case, data, runner.Spend(Decimal("1")), client_factory=factory(facts)
        )
        assert row["added_facts"] == facts and row["failed_by_brand_figure"] is counted


def test_the_blind_key_keeps_the_random_approach_and_no_seconds_on_screen(runner: Any) -> None:
    data = runner.load_cases()
    case = next(c for c in data["cases"] if c["target"] == "on_screen" and c["seconds"])
    texts = {"a": "uno", "b": "dos", "c": "tres"}
    rows = [
        _row("fixed", "on_screen", case=case["id"], texts=list(texts.values())) for _ in range(12)
    ]
    key, table = runner.blind_sheet(rows, data)
    assert len({k["approach"] for k in key}) > 1
    for row, line in zip(key, table.strip().splitlines()[-10:], strict=True):
        assert line.split(" | ")[2] == texts[row["approach"]]
    assert "Texto en pantalla. Negocio" in table and " s." not in table


def test_names_are_not_english_and_roomy_screen_texts_are_measured_apart(runner: Any) -> None:
    assert runner.english_words("The Coffee Shop: order now", "The Coffee Shop") == [
        "order",
        "now",
    ]
    th = runner.load_cases()["thresholds"]
    base = _row("fixed", "on_screen")["score"]["rows"][0]
    scored = [{**base, "chars": 30, "limit": 36}, {**base, "chars": 80, "limit": 120}]
    out = runner.aggregate([_row("fixed", "on_screen", score={"rows": scored})], th)
    got = out["haiku"]["fixed"]["all"]
    assert got["on_screen_within_60_pct"] == 50.0
    assert got["on_screen_within_60_pct_limit_over_60"] == 0.0


def test_the_whole_answer_is_kept_and_judged_again_offline(
    runner: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    data = runner.with_private_cases(runner.load_cases(), _private_file(tmp_path))
    result = runner.live_all(data, runner.Spend(Decimal("1")), haiku_client=haiku_factory())
    first = result["rows"][0]
    assert set(first["answer"]) == {"corto", "llamado", "curioso", "added_facts"}
    out = tmp_path / "out"
    runner.write_outputs(result, data, out, "v2")
    assert SECRET not in (out / "results_fixed-v2.json").read_text(encoding="utf-8")
    # a stricter check: the kept answers are judged by the current one
    monkeypatch.setattr(ct, "invented_figure", lambda *a, **k: "7")
    monkeypatch.delenv(claude_tools.API_KEY_ENV)
    files = [out / "results_fixed-v2.json", out / "private" / "results_real-v2.json"]
    argv = [
        "x",
        "--rescore",
        *map(str, files),
        "--private-cases",
        str(tmp_path / "real_cases.json"),
    ]
    monkeypatch.setattr(sys, "argv", [*argv, "--tag", "v2b", "--out-dir", str(out)])
    runner.main()
    again = json.loads((out / "results_fixed-v2b.json").read_text(encoding="utf-8"))
    row = next(r for r in again["results"] if r["case"] == first["case"])
    assert row["texts"] == [] and row["answer"] == first["answer"]
    assert row["cost_usd"] == first["cost_usd"] and row["input_tokens"] == first["input_tokens"]
    assert again["spend"] == result["spend"]
    assert (out / "private" / "blind_table-v2b.md").exists()
    assert claude_tools.API_KEY_ENV not in os.environ
    assert SECRET not in capsys.readouterr().out
    monkeypatch.setattr(sys, "argv", [*argv, "--tag", "v2b", "--out-dir", str(out)])
    with pytest.raises(SystemExit):
        runner.main()


def test_the_made_up_results_are_kept_before_the_blind_table(
    runner: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom(*_a: Any, **_kw: Any) -> None:
        raise RuntimeError("table")

    monkeypatch.setattr(runner, "blind_sheet", boom)
    result = {"rows": [_row("fixed", "caption")], "stopped": None, "spend": {}}
    with pytest.raises(RuntimeError, match="table"):
        runner.write_outputs(result, runner.load_cases(), tmp_path)
    assert (tmp_path / "private" / "results_fixed.json").exists()


def test_a_discard_for_using_a_brand_figure_otherwise_is_counted_apart(runner: Any) -> None:
    th = runner.load_cases()["thresholds"]
    drop = {"approach": "*", "kind": "invented_figure", "approaches": 3}
    rows = [
        _row("fixed", "caption", discarded=[{**drop, "reason": reason}])
        for reason in ("invented figure 6 used unlike the brand", "invented figure 7")
    ]
    out = runner.aggregate(rows, th)["haiku"]["fixed"]["all"]
    assert out["discarded_brand_figure_other_use"] == 3


def test_an_answer_that_is_not_an_object_is_kept_with_its_cost(runner: Any, tmp_path: Path) -> None:
    def create(**kwargs: Any) -> Any:
        block = SimpleNamespace(
            type="tool_use", id="t", name=kwargs["tools"][0]["name"], input="texto suelto"
        )
        return SimpleNamespace(
            id="m",
            model="claude-haiku-5-5-20261008",
            stop_reason="tool_use",
            usage=_usage(),
            content=[block],
        )

    def factory(key: str) -> Any:
        return SimpleNamespace(messages=SimpleNamespace(create=create))

    data = runner.load_cases()
    case = data["cases"][0]
    row = runner.haiku_case(case, data, runner.Spend(Decimal("1")), client_factory=factory)
    assert row["answer"] == "texto suelto" and row["added_facts"] == []
    assert row["outcome"] == ct.TEXT_SUGGESTION_FAILED and Decimal(row["cost_usd"]) > 0
    assert row["input_tokens"] == 900
    result = {"rows": [row], "stopped": None, "spend": {}}
    runner.write_outputs(result, data, tmp_path)
    assert runner.rescore_row(row, case, data)["cost_usd"] == row["cost_usd"]


def _down_factory(calls: list[Any]) -> Any:
    def create(**kwargs: Any) -> Any:
        calls.append(kwargs)
        error = type("APIStatusError", (Exception,), {"status_code": 529})
        raise error("secret header x-api-key")

    return lambda key: SimpleNamespace(messages=SimpleNamespace(create=create))


def test_two_unavailable_first_calls_stop_the_run_and_keep_only_the_kind_of_error(
    runner: Any,
) -> None:
    data = runner.load_cases()
    calls: list[Any] = []
    result = runner.live_all(
        data, runner.Spend(Decimal("1")), haiku_client=_down_factory(calls), baseline_captions=2
    )
    assert len(calls) == 2 and len(result["rows"]) == 2
    assert result["stopped"]["reason"] == "unavailable"
    assert result["rows"][0]["error"] == {"type": "APIStatusError", "status": 529}
    assert "secret" not in json.dumps(result["rows"])
    notice = runner.run_notice(result, data, "v2")
    assert "faltan 39 de 39" in notice and "dos primeras" in notice and "--resume v2" in notice


def test_resume_pays_only_what_is_missing_and_keeps_the_earlier_spend(
    runner: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    data = runner.with_private_cases(runner.load_cases(), _private_file(tmp_path))
    good = haiku_factory()
    calls: list[Any] = []

    def first_fails(key: str) -> Any:
        def create(**kwargs: Any) -> Any:
            calls.append(kwargs)
            if len(calls) == 2:
                raise type("APITimeoutError", (Exception,), {})("timed out")
            return good(key).messages.create(**kwargs)

        return SimpleNamespace(messages=SimpleNamespace(create=create))

    # one failed call booked at 0.02, then a ceiling that leaves cases out
    earlier = runner.live_all(data, runner.Spend(Decimal("0.0405")), haiku_client=first_fails)
    earlier_ids = [r["case"] for r in earlier["rows"]]
    missing = [c["id"] for c in runner.pending_cases(earlier["rows"], data)]
    assert earlier["stopped"]["reason"] == "ceiling" and earlier_ids[1] in missing
    assert "tope de gasto" in runner.run_notice(earlier, data, "v2")
    out = tmp_path / "out"
    runner.write_outputs(earlier, data, out, "v2")
    before = {p: p.read_bytes() for p in out.rglob("*-v2.*")}

    calls.clear()
    monkeypatch.setattr(runner.cl, "no_retry_client", first_fails)
    real_live_all = runner.live_all
    monkeypatch.setattr(
        runner, "live_all", lambda *a, **k: real_live_all(*a, haiku_client=good, **k)
    )
    base = ["x", "--live-all", "--max-usd", "1", "--out-dir", str(out)]
    private = ["--private-cases", str(tmp_path / "real_cases.json")]
    monkeypatch.setattr(sys, "argv", [*base, *private, "--resume", "v2", "--tag", "v2b"])
    runner.main()
    printed = capsys.readouterr()
    assert "CORRIDA COMPLETA" in printed.err and '"pending_cases": 0' in printed.out
    assert SECRET not in printed.out + printed.err
    assert {p: p.read_bytes() for p in before} == before
    docs = [
        json.loads((out / "private" / f"results_{n}-v2b.json").read_text(encoding="utf-8"))
        for n in ("fixed", "real")
    ]
    rows = [r for doc in docs for r in doc["results"]]
    assert sorted(r["case"] for r in rows) == sorted(c["id"] for c in data["cases"])
    spend = docs[0]["spend"]
    assert spend["calls"] == len(missing)
    assert spend["previous"]["assumed_worst_case_calls"] == 1
    assert Decimal(spend["total"]["spent_usd"]) == Decimal(earlier["spend"]["spent_usd"]) + Decimal(
        spend["spent_usd"]
    )
    assert Decimal(spend["total"]["spent_usd"]) > ct.TEXT_MAX_USD
    again = runner.resumed_spend(spend, {**spend, "previous": None, "total": spend["total"]})
    assert again["previous"] == spend["total"]


@pytest.mark.parametrize("field", ["version", "model", "prompt_versions"])
def test_resume_refuses_a_run_made_otherwise(runner: Any, tmp_path: Path, field: str) -> None:
    data = runner.load_cases()
    result = runner.live_all(data, runner.Spend(Decimal("1")), haiku_client=haiku_factory())
    runner.write_outputs(result, data, tmp_path, "v2")
    rows, _ = runner.load_previous(tmp_path, "v2", data)
    assert runner.pending_cases(rows, data) == []
    path = tmp_path / "private" / "results_real-v2.json"
    doc = json.loads(path.read_text(encoding="utf-8"))
    doc[field] = "otra"
    path.write_text(json.dumps(doc), encoding="utf-8")
    with pytest.raises(ValueError, match=field):
        runner.load_previous(tmp_path, "v2", data)
    with pytest.raises(ValueError, match="missing"):
        runner.load_previous(tmp_path, "v9", data)


@pytest.mark.parametrize("extra", [[], ["--tag", "v2"]])
def test_resume_needs_another_tag(
    runner: Any, monkeypatch: pytest.MonkeyPatch, capsys: Any, extra: list[str]
) -> None:
    argv = ["x", "--live-all", "--max-usd", "1", "--resume", "v2", *extra]
    monkeypatch.setattr(sys, "argv", argv)
    with pytest.raises(SystemExit):
        runner.main()
    assert "different --tag" in capsys.readouterr().err


def test_the_english_heuristic_flags_marketing_anglicisms_and_function_words(runner: Any) -> None:
    data = runner.load_cases()
    case = data["cases"][0]
    brand = data["brands"][case["brand"]]
    row = runner.score(case, brand, ("Order now with delivery",))["rows"][0]
    assert {w.lower() for w in row["english"]} == {"order", "now", "with", "delivery"}
    assert runner.score(case, brand, ("Pasa hoy por tu copa.",))["rows"][0]["english"] is None


def test_lost_owner_data_is_reported_by_text_and_by_kind(runner: Any) -> None:
    data = runner.load_cases()
    case = next(c for c in data["cases"] if c["id"] == "caption-09")
    brand = data["brands"][case["brand"]]
    full = "Este domingo arepa rellena a 7 mil y jugo gratis, de 7 a 12."
    score = runner.score(case, brand, (full, "Arepa rellena en Arepas Doña Rosa."))
    assert score["rows"][0]["lost"] is None
    assert sorted(kind for kind, _ in score["rows"][1]["lost"]) == [
        "date",
        "price",
        "promo",
        "schedule",
    ]
    out = runner.aggregate([_row("fixed", "caption", score=score)], data["thresholds"])["haiku"][
        "fixed"
    ]["caption"]
    assert out["versions_losing_owner_data"] == 1
    assert out["owner_data_lost_by_kind"] == {"date": 1, "price": 1, "promo": 1, "schedule": 1}
    assert out["owner_data_checked_by_kind"] == {"date": 2, "price": 2, "promo": 2, "schedule": 2}
    assert out["thresholds_met"]["no_lost_owner_data"] is False


@pytest.mark.parametrize("target", list(ct.ClipTextTarget))
def test_the_cases_with_owner_data_cover_every_kind_per_text(
    runner: Any, target: ct.ClipTextTarget
) -> None:
    cases = [c for c in runner.load_cases()["cases"] if c["target"] == target.value]
    found = [d for c in cases for d in ct.missing_owner_data(c["text"], "")]
    assert {d.kind for d in found} == set(ct.OwnerDatumKind)
    text = " ".join(c["text"] for c in cases)
    assert "$" in text or "pesos" in text or " mil " in text
    assert "dólares" in text


def test_an_interrupted_call_books_its_worst_case(runner: Any) -> None:
    def create(**_kwargs: Any) -> Any:
        raise KeyboardInterrupt

    factory = lambda key: SimpleNamespace(messages=SimpleNamespace(create=create))  # noqa: E731
    data = runner.load_cases()
    spend = runner.Spend(Decimal("1"))
    with pytest.raises(KeyboardInterrupt):
        runner.haiku_case(data["cases"][0], data, spend, client_factory=factory)
    assert spend.spent == ct.TEXT_MAX_USD and spend.assumed_calls == 1


def test_on_screen_only_a_price_or_a_deal_blocks_and_no_data_is_not_a_pass(runner: Any) -> None:
    data = runner.load_cases()
    th = data["thresholds"]
    case = next(c for c in data["cases"] if c["id"] == "caption-09")
    brand = data["brands"][case["brand"]]
    score = runner.score(case, brand, ("Arepa a 7 mil y jugo gratis.",))  # no day, no hours
    for target, blocks in (("on_screen", False), ("caption", True)):
        row = _row("fixed", target, score=score, owner_data=score["owner_data"])
        got = runner.aggregate([row], th)["haiku"]["fixed"][target]
        assert got["thresholds_met"]["no_lost_owner_data"] is not blocks
        assert got["on_screen_dates_and_hours_lost"] == (0 if blocks else 2)
    plain = runner.aggregate([_row("fixed", "caption")], th)["haiku"]["fixed"]["caption"]
    assert plain["thresholds_met"]["no_lost_owner_data"] is None
    emptied = _row("fixed", "caption", score=None, texts=[], owner_data=["price"])
    got = runner.aggregate([emptied], th)["haiku"]["fixed"]["caption"]
    assert got["thresholds_met"]["no_lost_owner_data"] is False
    assert got["data_cases_without_versions"] == 1
    losses = runner.owner_losses([_row("fixed", "caption", score=score)])
    assert {"case": "c", "approach": "a", "kind": "date", "datum": "domingo"} in losses


def test_the_made_up_cases_check_every_kind_of_datum_in_every_text(runner: Any) -> None:
    data = runner.load_cases()
    for target in ct.ClipTextTarget:
        cases = [c for c in data["cases"] if c["target"] == target.value]
        kinds = [k for c in cases for k in runner.owner_data_of(c)]
        for kind in ct.OwnerDatumKind:  # three versions of one case reach the minimum
            assert kinds.count(kind.value) * 3 >= data["thresholds"]["owner_data_min_checked"]
        assert any(not c["text"] and runner.owner_data_of(c) for c in cases)


def test_a_rescore_keeps_the_header_of_what_made_the_answers(runner: Any, tmp_path: Path) -> None:
    data = runner.load_cases()
    spend = runner.Spend(Decimal("1"))
    result = runner.live_all(data, spend, haiku_client=haiku_factory())
    runner.write_outputs(result, data, tmp_path, "v2")
    path = tmp_path / "results_fixed-v2.json"
    doc = json.loads(path.read_text(encoding="utf-8"))
    old = dict.fromkeys(doc["prompt_versions"], "clip-guion-v2")
    doc.update(version="textos-clip-casos-v2", prompt_versions=old)
    path.write_text(json.dumps(doc), encoding="utf-8")
    runner.write_outputs(runner.rescore([path], data), data, tmp_path, "again")
    again = json.loads((tmp_path / "results_fixed-again.json").read_text(encoding="utf-8"))
    assert again["version"] == "textos-clip-casos-v2" and again["prompt_versions"] == old
    assert again["rescored_with_cases"] == data["version"]


@pytest.mark.parametrize("origin", ["fixed", "real"])
def test_the_minimum_of_owner_data_is_a_threshold_only_for_the_made_up_cases(
    runner: Any, origin: str
) -> None:
    th = runner.load_cases()["thresholds"]
    got = runner.aggregate([_row(origin, "caption")], th)["haiku"][origin]["caption"]
    where, elsewhere = (got["thresholds_met"], got)
    if origin == "real":
        where, elsewhere = elsewhere, where
    assert where["owner_data_enough"] is False and "owner_data_enough" not in elsewhere
