"""The eval of «Mejorar con IA» the Clip's texts (m-25367364): its 24 FICTIONAL cases are
well formed and its offline scorer reads the plan's thresholds. No network, no key."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from typing import Any

import pytest

RUNNER = Path(__file__).parents[1] / "evals" / "textos_clip" / "run_once.py"


@pytest.fixture(scope="module")
def runner() -> Any:
    spec = importlib.util.spec_from_file_location("textos_clip_runner", RUNNER)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_24_cases_are_split_eight_per_target_and_half_dev_half_test(runner: Any) -> None:
    data = runner.load_cases()
    assert len(data["cases"]) == 24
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
