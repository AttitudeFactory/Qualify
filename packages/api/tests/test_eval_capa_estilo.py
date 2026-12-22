"""m-25042550: the style layer's evaluation spends nothing by accident and its cases are fair
(what each one expects is really on offer). No call leaves this test."""

from __future__ import annotations

import csv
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


def test_the_split_is_fixed_and_the_cases_that_decide_are_known(
    bench: ModuleType, cases: list[dict[str, Any]]
) -> None:
    styles = bench.load_styles(EVAL / "styles.json")
    decide = [
        c for c in cases if bench.options(bench.style_request(c, styles, None)) - set(c["expected"])
    ]
    count = {s: sum(c["split"] == s for c in cases) for s in ("dev", "test")}
    assert count == {"dev": 10, "test": 20}  # README.md: changing it needs new test cases
    assert (len(decide), sum(c["split"] == "test" for c in decide)) == (19, 13)


def test_the_generic_layer_gets_the_same_information(
    bench: ModuleType, cases: list[dict[str, Any]]
) -> None:
    request = bench.style_request(cases[0], bench.load_styles(EVAL / "styles.json"), None)
    generic = bench.generic_request(request)
    assert cases[0]["sector"] in generic.topic
    assert cases[0]["product"]["description"].rstrip(".") in generic.topic
    assert (generic.facts, generic.products) == (request.base.facts, request.base.products)
    assert request.base.topic == cases[0]["topic"]  # the style's layer has its own fields


def test_without_authorization_it_only_quotes(
    bench: ModuleType, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(bench, "run", lambda *a, **k: pytest.fail("it ran"))
    assert bench.main([]) == 0
    assert "nothing was sent" in capsys.readouterr().out
    go = ["--i-have-spend-authorization", "--out", "x"]
    assert bench.main([*go, "--max-usd", "5"]) == 2
    assert bench.main(go) == 2  # today's layer without photos
    assert bench.main([*go, "--split", "test", "--limit", "1"]) == 2  # never a part of test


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
    assert summary["valid"] == summary["not_deciding"] == len(rows) and summary["deciding"] == 0


def _main(
    bench: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, answer: Any, *args: str
) -> tuple[int, Path]:
    """`main` over the real cases with a fake layer: `answer(layer, id)` returns or raises."""
    photos, out = tmp_path / "fotos", tmp_path / "salida"
    photos.mkdir(exist_ok=True)
    for case in json.loads((EVAL / "cases.json").read_text("utf-8"))["cases"]:
        (photos / f"{case['id']}.jpg").write_bytes(b"jpeg")

    def piece(layer: str, request: Any, meter: Any, **call: Any) -> dict[str, Any]:
        meter.charge(Decimal("0.01"))
        chosen = answer(layer, request.base.topic)
        text = {"slot": "t", "text": f"Un texto {layer}", "ideal": 20, "maximum": 30}
        row = {"chosen": chosen, "valid": True, "fallback": None, "error": None, "price": True}
        return {**row, "seconds": 1.0, "repairs": 0, "cost_usd": 0.01, "texts": [text]}

    monkeypatch.setattr(bench, "run_piece", piece)
    monkeypatch.setattr(bench, "TEST_RUNS", tmp_path / "corridas.json")
    if not bench.TEST_RUNS.exists():
        bench.TEST_RUNS.write_text("[]", "utf-8")
    monkeypatch.setattr(claude_tools, "configure_consumption_sink", lambda sink: None)
    monkeypatch.setattr(claude_tools, "api_key_from_env", lambda: "k")
    go = ["--i-have-spend-authorization", "--images", str(photos), "--out", str(out)]
    return bench.main([*go, *args]), out


def _csv(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def test_the_sheet_does_not_say_the_layer_and_its_order_is_random(
    bench: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    code, out = _main(bench, monkeypatch, tmp_path, lambda layer, topic: "x")
    assert code == 0
    sheet, key = _csv(out / "revision.csv"), _csv(out / "clave.csv")
    assert not {"capa", "eligio"} & set(sheet[0]) and {r["invento"] for r in sheet} == {""}
    assert [r["fila"] for r in sheet] == [r["fila"] for r in key] and len(sheet) == 20
    assert all(r["textos"] == f"Un texto {k['capa']}" for r, k in zip(sheet, key, strict=True))
    assert all(sheet[i]["pieza"] == sheet[i + 1]["pieza"] for i in range(0, 20, 2))
    printed = capsys.readouterr().out
    assert "estilo:" not in printed and "generica" not in printed
    firsts = {tuple(bench._shuffled(str(seed), "P01", list(bench.LAYERS)))[0] for seed in range(20)}
    assert firsts == set(bench.LAYERS)


@pytest.mark.parametrize("stops", [False, True])
def test_an_error_is_a_failed_row_and_the_reports_are_always_written(
    bench: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, stops: bool
) -> None:
    calls: list[str] = []

    def answer(layer: str, topic: str) -> str:
        calls.append(layer)
        if len(calls) == 3:
            raise KeyboardInterrupt if stops else ConnectionError("down")
        return "x"

    code, out = _main(bench, monkeypatch, tmp_path, answer)
    summary = json.loads((out / "report.json").read_text("utf-8"))
    assert code == 1 and summary["complete"] is False
    assert len(calls) == (3 if stops else 20) == len(_csv(out / "revision.csv"))
    assert summary["spent_usd"] == pytest.approx(0.01 * len(calls))  # the failed one too
    assert sum(layer["errors"] for layer in summary["layers"].values()) == 1
    assert [bool(r["error"]) for r in _csv(out / "clave.csv")].count(True) == 1


def test_an_api_error_inside_the_style_layer_is_an_error_too(
    bench: ModuleType, cases: list[dict[str, Any]]
) -> None:
    def create(**kwargs: Any) -> Any:
        raise TimeoutError("slow")

    rows, spent = bench.run(
        [cases[0], cases[1]],
        bench.LAYERS,
        images=None,
        max_usd=Decimal("1"),
        styles=bench.load_styles(EVAL / "styles.json"),
        api_key="k",
        client_factory=lambda _key: SimpleNamespace(messages=SimpleNamespace(create=create)),
    )
    assert len(rows) == 4 and all("TimeoutError" in r["error"] for r in rows)
    assert spent > 0 and bench.report(rows)["estilo"]["errors"] == 2


def test_test_runs_once_per_prompt_version(
    bench: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    def fine(layer: str, topic: str) -> str:
        return "x"

    assert _main(bench, monkeypatch, tmp_path, fine, "--split", "test")[0] == 0
    assert _main(bench, monkeypatch, tmp_path, fine, "--split", "test")[0] == 2
    assert _main(bench, monkeypatch, tmp_path, fine)[0] == 0  # dev, as often as needed
