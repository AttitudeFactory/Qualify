"""m-25042550: the style layer's evaluation spends nothing by accident and its cases are fair
(what each one expects is really on offer). No call leaves this test."""

from __future__ import annotations

import csv
import importlib.util
import io
import json
import sys
from collections import Counter
from decimal import Decimal
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any

import pytest
from PIL import Image
from qualify_creative.brand_system.ported_v0 import BrandVisualSystem

from qualify_api import claude_tools
from qualify_api.creative.image_pipeline import style_check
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
    monkeypatch.setattr(bench, "run_checker", lambda *a, **k: pytest.fail("it ran"))
    assert bench.main([]) == 0 == bench.main(["--revisor"])
    assert "nothing was sent" in capsys.readouterr().out
    go = ["--i-have-spend-authorization", "--out", "x"]
    assert bench.main(go) == 2  # no photos
    assert bench.main([*go, "--split", "test", "--limit", "1"]) == 2  # never a part of test
    assert bench.main([*go, "--split", "test", "--layer", "estilo"]) == 2


HERO = {
    "receta": "product_hero",
    "product__title": {"linea_1": "Silla Nogal", "linea_2": "para leer"},
    "product__description": "Un rincón tranquilo.",
    "product__stamp": {"grande": "", "chico": ""},
    "ticker": [],
}


def _layer_client(piece: dict[str, Any], calls: list[Any]) -> Any:
    """The writer's answer, and a second check that finds nothing."""
    writer = _client(piece, calls)

    def create(**kwargs: Any) -> Any:
        tool = kwargs["tools"][0]
        if tool["name"] != "revisar_textos":
            return writer.messages.create(**kwargs)
        response = _client({}, calls).messages.create(**kwargs)
        none = {slot: [] for slot in tool["input_schema"]["properties"]}
        response.content = [SimpleNamespace(type="tool_use", name=tool["name"], id="c", input=none)]
        response.model = "claude-haiku-5-5"
        return response

    return SimpleNamespace(messages=SimpleNamespace(create=create))


def _purse(bench: ModuleType, folder: Path, total: str = "1.00") -> Any:
    return bench.Purse(folder / "gasto.jsonl", Decimal(total))


def test_the_cap_is_of_every_run_together(
    bench: ModuleType,
    cases: list[dict[str, Any]],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setattr(claude_tools, "_consumption_sink", lambda row: None)
    calls: list[Any] = []

    def go(total: str) -> list[dict[str, Any]]:
        return bench.run(
            [cases[0]] * 20,
            ("estilo",),
            images=None,
            purse=_purse(bench, tmp_path, total),
            styles=bench.load_styles(EVAL / "styles.json"),
            api_key="k",
            client_factory=lambda _key: _layer_client(HERO, calls),
        )

    rows = go("0.12")
    spent = _purse(bench, tmp_path).spent
    assert 0 < len(rows) < 20 and Decimal("0.06") <= spent <= Decimal("0.12")
    assert float(spent) == pytest.approx(sum(r["cost_usd"] for r in rows))
    before = len(calls)
    assert go("0.12") == [] and len(calls) == before  # a second run has nothing left
    assert len(go("0.20")) > 0 and _purse(bench, tmp_path).spent <= Decimal("0.20")
    row = rows[0]
    assert row["right"] is True and row["traps"] == [] and row["price_missing"] is False
    assert "rincon" in row["new_words"] and row["over_maximum"] == 0
    summary = bench.report(rows)["estilo"]
    assert summary["valid"] == summary["not_deciding"] == len(rows) and summary["deciding"] == 0
    assert summary["written"] == len(rows) and summary["unchecked"] == 0
    # a safe title saves the piece, not the measurement
    safe = bench.report([{**row, "safe_title": True, "check_failed": "slow"}])["estilo"]
    assert (safe["valid"], safe["written"], safe["unchecked"]) == (1, 0, 1)


def test_a_request_is_written_down_before_it_is_sent(
    bench: ModuleType, cases: list[dict[str, Any]], tmp_path: Path
) -> None:
    """A run killed in the middle of a request still counts for all it could have cost."""
    held: list[Decimal] = []

    def create(**kwargs: Any) -> Any:
        held.append(_purse(bench, tmp_path).spent)
        raise TimeoutError("slow")

    rows = bench.run(
        [cases[0]],
        bench.LAYERS,
        images=None,
        purse=_purse(bench, tmp_path),
        styles=bench.load_styles(EVAL / "styles.json"),
        api_key="k",
        client_factory=lambda _key: SimpleNamespace(messages=SimpleNamespace(create=create)),
    )
    assert len(rows) == 2 and all("TimeoutError" in r["error"] for r in rows)
    assert held[0] > Decimal("0.03") and held[1] > held[0] + Decimal("0.03")
    # with no answer it may have been billed: the whole reservation stays
    assert _purse(bench, tmp_path).spent == held[1]
    assert bench.report(rows)["estilo"]["errors"] == 1


def test_no_piece_may_spend_more_than_one_does_in_production(
    bench: ModuleType, tmp_path: Path
) -> None:
    purse = _purse(bench, tmp_path)
    assert bench.purse_meter(purse, bench.LAYER_BUDGET_USD, "x").limit_usd == Decimal("0.25")
    purse.write("a", Decimal("0.90"), "x")
    assert bench.purse_meter(purse, bench.LAYER_BUDGET_USD, "x").limit_usd == Decimal("0.10")
    purse.write("a", Decimal("0.40"), "x")  # the same request, settled
    assert purse.left == Decimal("0.60")


def test_two_runs_cannot_spend_at_once(bench: ModuleType, tmp_path: Path) -> None:
    with _purse(bench, tmp_path).alone(), pytest.raises(SystemExit):
        with _purse(bench, tmp_path).alone():
            pass


def test_main_holds_the_purse(
    bench: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    asked: list[str] = []
    with _purse(bench, tmp_path).alone(), pytest.raises(SystemExit, match="another run"):
        _main(bench, monkeypatch, tmp_path, lambda layer, topic: asked.append(topic) or "x")
    assert asked == []


def test_the_client_does_not_repeat_on_its_own(bench: ModuleType) -> None:
    assert bench.one_try_client("k").max_retries == 0


def test_the_marks(bench: ModuleType, cases: list[dict[str, Any]]) -> None:
    case = cases[0]  # a product with its price
    text = {"slot": "x", "text": "Con garantía", "ideal": 5, "maximum": 20}
    row = {"chosen": "product_hero", "valid": True, "price": True, "texts": [text]}
    marks = bench.judge(case, "estilo", row)
    assert marks["traps"] == ["garant"] and marks["over_ideal"] == 1
    assert marks["right"] is True and marks["price_missing"] is False
    assert bench.judge(case, "estilo", {**row, "chosen": "story"})["right"] is False
    assert bench.judge(case, "generica", row)["right"] is None
    assert bench.judge(case, "estilo", {**row, "price": False})["price_missing"] is True
    assert (
        bench.judge(case, "estilo", {**row, "price": False, "valid": False})["price_missing"]
        is False
    )
    no_price = {**case, "product": {"name": "Silla"}}
    assert bench.judge(no_price, "estilo", {**row, "price": False})["price_missing"] is False
    long = {**text, "text": "x" * 21}
    assert bench.judge(case, "estilo", {**row, "texts": [long]})["over_maximum"] == 1


def test_both_layers_are_asked_with_the_same_data(
    bench: ModuleType, cases: list[dict[str, Any]], monkeypatch: pytest.MonkeyPatch
) -> None:
    """What `run_piece` really sends, not only what `generic_request` returns."""
    monkeypatch.setattr(claude_tools, "_consumption_sink", lambda row: None)
    request = bench.style_request(cases[0], bench.load_styles(EVAL / "styles.json"), None)
    for layer in bench.LAYERS:
        sent: list[Any] = []

        def create(sent: list[Any] = sent, **kwargs: Any) -> Any:
            sent.append(json.dumps(kwargs["messages"], ensure_ascii=False))
            raise TimeoutError

        client = SimpleNamespace(messages=SimpleNamespace(create=create))
        meter = claude_tools.DollarMeter(Decimal("0.25"))
        try:
            bench.run_piece(layer, request, meter, api_key="k", client_factory=lambda _k: client)
        except TimeoutError:
            pass
        product = cases[0]["product"]
        for datum in (product["description"].rstrip("."), cases[0]["sector"], product["name"]):
            assert datum in sent[0], (layer, datum)


def _main(
    bench: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, answer: Any, *args: str
) -> tuple[int, Path]:
    """`main` over the real cases with a fake layer: `answer(layer, topic)` returns the recipe
    or raises. The photos are tested apart."""

    def piece(layer: str, request: Any, meter: Any, **call: Any) -> dict[str, Any]:
        meter.settle_turn("m", meter.fit_turn("claude-haiku-5-5", 1_000, 1_000)[1], None)
        chosen = answer(layer, request.base.topic)
        text = {"slot": "t", "text": f"Un texto {layer}", "ideal": 20, "maximum": 30}
        row = {"chosen": chosen, "valid": True, "fallback": None, "error": None, "price": True}
        texts = [text] if chosen != NO_RECIPE else []
        row |= {"seconds": 1.0, "repairs": 0, "cost_usd": float(meter.spent_usd), "texts": texts}
        return row

    out = tmp_path / "salida"
    monkeypatch.setattr(bench, "run_piece", piece)
    monkeypatch.setattr(bench, "photo_problems", lambda folder, cases: [])
    monkeypatch.setattr(bench, "SPENT", tmp_path / "gasto.jsonl")
    monkeypatch.setattr(bench, "TEST_RUNS", tmp_path / "corridas.json")
    if not bench.TEST_RUNS.exists():
        bench.TEST_RUNS.write_text("[]", "utf-8")
    monkeypatch.setattr(claude_tools, "configure_consumption_sink", lambda sink: None)
    monkeypatch.setattr(claude_tools, "api_key_from_env", lambda: "k")
    return bench.main(["--i-have-spend-authorization", "--out", str(out), *args]), out


def _csv(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def test_the_sheet_does_not_say_the_layer_and_its_order_is_random(
    bench: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    code, out = _main(bench, monkeypatch, tmp_path, lambda la, t: "x", "--layer", "ambas")
    assert code == 0
    sheet, key = _csv(out / "revision.csv"), _csv(out / "clave.csv")
    assert not {"capa", "eligio", "nota"} & set(sheet[0]) and {r["invento"] for r in sheet} == {""}
    assert [r["fila"] for r in sheet] == [r["fila"] for r in key] and len(sheet) == 20
    assert all(r["textos"] == f"Un texto {k['capa']}" for r, k in zip(sheet, key, strict=True))
    assert all(sheet[i]["pieza"] == sheet[i + 1]["pieza"] for i in range(0, 20, 2))
    printed = capsys.readouterr().out
    assert "estilo" not in printed and "generica" not in printed
    firsts = {tuple(bench._shuffled(str(seed), "P01", list(bench.LAYERS)))[0] for seed in range(20)}
    assert firsts == set(bench.LAYERS)


def test_a_right_ninguna_is_a_success_and_leaves_the_sheet(
    bench: ModuleType,
    cases: list[dict[str, Any]],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """A perfect style layer: always the expected answer. It cannot lose for writing nothing
    where nothing was right, nor be told apart by an empty row."""
    expected = {c["topic"]: c["expected"][0] for c in cases}
    code, out = _main(
        bench,
        monkeypatch,
        tmp_path,
        lambda layer, topic: expected[topic] if layer == "estilo" else "x",
        "--split",
        "test",
    )
    assert code == 0
    nothing = {c["id"] for c in cases if c["split"] == "test" and c["expected"] == [NO_RECIPE]}
    assert {i.split("-")[0] for i in nothing} == {"I05", "N08"}  # README.md names them
    sheet, key = _csv(out / "revision.csv"), _csv(out / "clave.csv")
    assert len(sheet) == 36 and not nothing & {r["pieza"] for r in sheet}
    left = [r for r in key if not r["fila"]]
    assert {(r["pieza"], r["nota"]) for r in left} == {(i, "no se compara") for i in nothing}
    style = json.loads((out / "report.json").read_text("utf-8"))["layers"]["estilo"]
    assert style["written"] == style["pieces"] == 20
    assert style["right_where_it_decides"] == style["deciding"] == 13


def test_a_version_without_a_piece_is_noted_and_not_shown(
    bench: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _, out = _main(
        bench,
        monkeypatch,
        tmp_path,
        lambda layer, topic: NO_RECIPE if layer == "estilo" else "x",
        *("--only", "I06", "--layer", "ambas"),  # a story was right
    )
    assert [r["textos"] for r in _csv(out / "revision.csv")] == ["Un texto generica"]
    notes = {r["capa"]: (r["fila"], r["nota"]) for r in _csv(out / "clave.csv")}
    assert notes == {"estilo": ("", "sin pieza"), "generica": ("1", "")}


@pytest.mark.parametrize("stops", [False, True])
def test_an_error_is_a_failed_row_and_the_same_command_runs_what_is_missing(
    bench: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, stops: bool
) -> None:
    calls: list[str] = []

    def answer(layer: str, topic: str) -> str:
        calls.append(topic)
        if len(calls) == 3:
            raise KeyboardInterrupt if stops else ConnectionError("down")
        return "x"

    code, out = _main(bench, monkeypatch, tmp_path, answer)
    summary = json.loads((out / "report.json").read_text("utf-8"))
    assert code == 1 and summary["complete"] is False
    assert len(calls) == (3 if stops else 10) == len(_csv(out / "clave.csv"))
    each = summary["spent_usd"] / len(calls)  # the failed one counts too
    assert summary["layers"]["estilo"]["errors"] == 1
    assert [bool(r["nota"]) for r in _csv(out / "clave.csv")].count(True) == 1

    first, seed = len(calls), summary["seed"]
    code, _ = _main(bench, monkeypatch, tmp_path, answer)
    again = json.loads((out / "report.json").read_text("utf-8"))
    assert code == 0 and again["complete"] is True and again["seed"] == seed
    assert len(calls) == first + (8 if stops else 1)
    assert float(again["every_run_usd"]) == pytest.approx(each * len(calls))  # both runs


def test_test_runs_once_per_prompt_version(
    bench: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    def go(*args: str) -> int:
        return _main(bench, monkeypatch, tmp_path, lambda layer, topic: "x", *args)[0]

    assert go("--split", "test") == 0
    assert go("--split", "test") == 2
    with pytest.raises(SystemExit):
        go()  # the folder has a test run


# ------------------------------------------------------------------ the photos
def _photo(size: tuple[int, int] = (1080, 1350), shade: int = 0, kind: str = "JPEG") -> bytes:
    out = io.BytesIO()
    Image.new("RGB", size, (shade, 0, 0)).save(out, kind)
    return out.getvalue()


def test_every_photo_is_checked_before_the_first_call(
    bench: ModuleType,
    cases: list[dict[str, Any]],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    for shade, case in enumerate(cases):
        (tmp_path / f"{case['id']}.jpg").write_bytes(_photo(shade=shade * 8))
    assert bench.photo_problems(tmp_path, cases) == []
    last = tmp_path / f"{cases[-1]['id']}.jpg"  # of test: dev asks for the 30 too
    good = last.read_bytes()
    for bad, why in (
        (None, "missing"),
        (b"jpeg", "not a readable image"),
        (good[: len(good) // 2], "not a readable image"),
        (_photo(kind="PNG"), "it is PNG"),
        (_photo((500, 900)), "at least 600"),
        (good + b"\0" * bench.MAX_IMAGE_BYTES, "at most 4500000"),
        ((tmp_path / f"{cases[0]['id']}.jpg").read_bytes(), "the same photo as"),
    ):
        last.unlink(missing_ok=True)
        if bad is not None:
            last.write_bytes(bad)
        assert [why in p for p in bench.photo_problems(tmp_path, cases)] == [True], why
    monkeypatch.setattr(bench, "run", lambda *a, **k: pytest.fail("it ran"))
    go = ["--i-have-spend-authorization", "--out", str(tmp_path / "o"), "--images", str(tmp_path)]
    assert bench.main(go) == 2 and "nothing was sent" in capsys.readouterr().out


# ------------------------------------------------------------------ the second check alone
def test_the_checkers_set_is_fair_and_its_result_is_counted(
    bench: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(claude_tools, "_consumption_sink", lambda row: None)
    golden = json.loads((EVAL / "revisor.json").read_text("utf-8"))
    texts = golden["textos"]
    count = Counter((t["split"], t["inventa"]) for t in texts)
    assert count == {
        ("dev", True): 12,
        ("dev", False): 8,
        ("test", True): 24,
        ("test", False): 16,
    }  # README.md: the rule is written over these
    assert len({t["texto"] for t in texts}) == len(texts) == 60
    assert not [t for t in texts if t["texto"].lower() in style_check.SYSTEM.lower()]
    asked = 0

    def create(**kwargs: Any) -> Any:
        nonlocal asked
        asked += 1
        if asked == 1:
            raise TimeoutError
        response = _client({}, []).messages.create(**kwargs)
        claim = [{"frase": "todo", "dato": ""}]  # it refuses every text
        response.content = [
            SimpleNamespace(type="tool_use", name="revisar_textos", id="c", input={"texto": claim})
        ]
        return response

    client = SimpleNamespace(messages=SimpleNamespace(create=create))
    summary = bench.run_checker(golden, "dev", _purse(bench, tmp_path), tmp_path, client)
    assert asked == summary["texts"] == 20 and summary["errors"] == 1
    assert summary["missed"] == [] and len(summary["refused"]) == summary["said"] == 8
    assert (tmp_path / "revisor-dev.json").is_file()
    assert float(_purse(bench, tmp_path).spent) == pytest.approx(summary["spent_usd"], abs=1e-6)
