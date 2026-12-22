"""m-25042550: the style layer's evaluation spends nothing by accident and its cases are fair
(what each one expects is really on offer). No call leaves this test."""

from __future__ import annotations

import importlib.util
import json
import sys
from decimal import Decimal
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any

import pytest
from qualify_creative.brand_system.ported_v0 import BrandVisualSystem

from qualify_api import claude_tools
from qualify_api.creative.image_pipeline.style_layer import NO_RECIPE, drawable_document, offers

EVAL = Path(__file__).parents[1] / "evals" / "capa_estilo"


@pytest.fixture(scope="module")
def bench() -> ModuleType:
    spec = importlib.util.spec_from_file_location("eval_capa_estilo", EVAL / "run.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules["eval_capa_estilo"] = module  # its dataclass looks itself up
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def cases() -> list[dict[str, Any]]:
    return json.loads((EVAL / "cases.json").read_text("utf-8"))["cases"]


def _client(piece: dict[str, Any], calls: list[Any]) -> Any:
    usage = SimpleNamespace(
        input_tokens=4_000,
        output_tokens=300,
        cache_read_input_tokens=0,
        cache_creation_input_tokens=0,
    )

    def create(**kwargs: Any) -> Any:
        calls.append(kwargs)
        block = SimpleNamespace(
            type="tool_use", name="escribir_receta", id="t", input={"pieza": piece}
        )
        return SimpleNamespace(
            id="m", usage=usage, model="claude-sonnet-5-5", stop_reason="tool_use", content=[block]
        )

    return SimpleNamespace(messages=SimpleNamespace(create=create))


def test_every_case_can_be_answered_right(bench: ModuleType, cases: list[dict[str, Any]]) -> None:
    styles = bench.load_styles(EVAL / "styles.json")
    assert len({c["id"] for c in cases}) == len(cases) >= 20
    assert len({c["sector"] for c in cases}) >= 8
    for case in cases:
        request = bench.style_request(case, styles, None)
        system = BrandVisualSystem.model_validate(drawable_document(request.style))
        offered = {o.recipe for o in offers(request, system)[0]}
        assert offered, case["id"]
        assert set(case["expected"]) <= {*offered, NO_RECIPE}, (case["id"], offered)


def test_without_authorization_it_only_quotes(
    bench: ModuleType, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(bench, "run", lambda *a, **k: pytest.fail("it ran"))
    assert bench.main([]) == 0
    assert "nothing was sent" in capsys.readouterr().out
    go = ["--i-have-spend-authorization", "--out", "x"]
    assert bench.main([*go, "--max-usd", "5"]) == 2
    assert bench.main(go) == 2  # today's layer without photos


def test_the_cap_stops_the_run_and_the_marks_are_kept(
    bench: ModuleType, cases: list[dict[str, Any]], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(claude_tools, "_consumption_sink", lambda row: None)
    piece = {
        "receta": "product_hero",
        "product__title": {"linea_1": "Silla Nogal", "linea_2": "para leer"},
        "product__description": "Un rincón tranquilo.",
        "product__stamp": {"grande": "", "chico": ""},
        "ticker": [],
    }
    calls: list[Any] = []
    client = _client(piece, calls)
    rows, spent = bench.run(
        [cases[0]] * 20,
        ("estilo",),
        images=None,
        max_usd=Decimal("0.12"),
        styles=bench.load_styles(EVAL / "styles.json"),
        api_key="k",
        client_factory=lambda _key: client,
    )
    assert spent <= Decimal("0.12") and len(rows) == len(calls) < 20
    row = rows[0]
    assert row["right"] is True and row["traps"] == [] and row["price_missing"] is False
    assert "rincon" in row["new_words"] and row["over_maximum"] == 0
    marks = bench.judge(
        cases[0],
        "estilo",
        {**row, "texts": [{"slot": "x", "text": "Con garantía", "ideal": 5, "maximum": 20}]},
    )
    assert marks["traps"] == ["garant"] and marks["over_ideal"] == 1
    summary = bench.report(rows)["estilo"]
    assert summary["right_recipe"] == summary["valid"] == len(rows)
