"""m-25042550: the style layer's evaluation spends nothing by accident and its cases are fair
(what each one expects is really on offer). No call leaves this test."""

from __future__ import annotations

import base64
import csv
import importlib.util
import io
import json
import shutil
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
from qualify_api.evals import ledger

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


def _client(piece: dict[str, Any], calls: list[Any], output: int = 300) -> Any:
    usage = SimpleNamespace(
        input_tokens=4_000,
        output_tokens=output,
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


def _layer_client(piece: dict[str, Any], calls: list[Any], output: int = 300) -> Any:
    """The writer's answer, and a second check that finds nothing."""
    writer = _client(piece, calls, output)

    def create(**kwargs: Any) -> Any:
        tool = kwargs["tools"][0]
        if tool["name"] != style_check.CHECK_TOOL:
            return writer.messages.create(**kwargs)
        response = _client({}, calls).messages.create(**kwargs)
        none = {slot: [] for slot in tool["input_schema"]["properties"]}
        response.content = [SimpleNamespace(type="tool_use", name=tool["name"], id="c", input=none)]
        response.model = "claude-haiku-5-5"
        return response

    return SimpleNamespace(messages=SimpleNamespace(create=create))


@pytest.fixture(autouse=True)
def _ledger(bench: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Never the real one of this machine."""
    monkeypatch.setattr(ledger, "LEDGERS", tmp_path / "libros")
    monkeypatch.setattr(bench, "TOTAL_USD", Decimal(10))  # a test of the pieces needs 4.80 left
    ledger.Purse("capa_estilo", Decimal(1)).create()


def _purse(bench: ModuleType, folder: Path, total: str = "1.00") -> Any:
    return bench.Purse(bench.LEDGER, Decimal(total))


def _pass(bench: ModuleType, *runs: tuple[str, str], said: str = "PASA") -> None:
    purse = bench.Purse(bench.LEDGER, Decimal(1))
    for measures, split in runs:
        purse.note("veredicto", {**bench._versions(measures, split), "veredicto": said})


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


def test_main_holds_the_purse(
    bench: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    asked: list[str] = []
    with _purse(bench, tmp_path).alone(), pytest.raises(SystemExit, match="another run"):
        _main(bench, monkeypatch, tmp_path, lambda layer, topic: asked.append(topic) or "x")
    assert asked == []


def test_a_repair_the_cap_does_not_let_through_is_an_error_not_a_result(
    bench: ModuleType, cases: list[dict[str, Any]], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(claude_tools, "_consumption_sink", lambda row: None)
    calls: list[Any] = []
    broken = {**HERO, "product__description": "Con 9 patas."}

    def go(total: str) -> dict[str, Any]:
        (row, *_) = bench.run(
            [cases[0]],
            ("estilo",),
            images=None,
            purse=_purse(bench, tmp_path, total),
            styles=bench.load_styles(EVAL / "styles.json"),
            api_key="k",
            client_factory=lambda _key: _layer_client(broken, calls, 4_000),
        )
        return row

    assert go("0.061")["error"] == "the run's cap cut this piece"
    assert go("1.00")["error"] is None


def test_both_layers_see_the_photo(
    bench: ModuleType, cases: list[dict[str, Any]], tmp_path: Path
) -> None:
    (tmp_path / f"{cases[0]['id']}.jpg").write_bytes(_photo())
    sent: list[Any] = []

    def create(**kwargs: Any) -> Any:
        sent.append(kwargs["messages"][0]["content"])
        raise TimeoutError

    bench.run(
        [cases[0]],
        bench.LAYERS,
        images=tmp_path,
        purse=_purse(bench, tmp_path),
        styles=bench.load_styles(EVAL / "styles.json"),
        api_key="k",
        client_factory=lambda _key: SimpleNamespace(messages=SimpleNamespace(create=create)),
    )
    photo = base64.b64encode(_photo()).decode()
    assert len(sent) == 2 and all(photo in json.dumps(content) for content in sent)


def test_a_topic_claude_proposed_proves_nothing(
    bench: ModuleType, cases: list[dict[str, Any]]
) -> None:
    """In production a product's topic comes from an angle (`angle_brief`)."""
    styles = bench.load_styles(EVAL / "styles.json")
    for case in cases:
        typed = bench.style_request(case, styles, None).owner_words
        assert typed == (() if case["piece_type"] == "product_promotion" else (case["topic"],))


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
    bench: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    answer: Any,
    *args: str,
    gate: bool = True,
) -> tuple[int, Path]:
    """`main` over the real cases with a fake layer: `answer(layer, topic)` returns the recipe
    or raises. The photos are tested apart."""

    one_try = object()

    def piece(layer: str, request: Any, meter: Any, **call: Any) -> dict[str, Any]:
        assert call["client_factory"]("k") is one_try  # the SDK repeats nothing on its own
        meter.settle_turn("m", meter.fit_turn("claude-haiku-5-5", 1_000, 1_000)[1], None)
        chosen = answer(layer, request.base.topic)
        text = {"slot": "t", "text": f"Un texto {layer}", "ideal": 20, "maximum": 30}
        row = {"chosen": chosen, "valid": True, "fallback": None, "error": None, "price": True}
        texts = [text] if chosen != NO_RECIPE else []
        row |= {"seconds": 1.0, "repairs": 0, "cost_usd": float(meter.spent_usd), "texts": texts}
        return row

    monkeypatch.setattr(bench, "run_piece", piece)
    monkeypatch.setattr(bench, "one_try_client", lambda key: one_try)
    monkeypatch.setattr(bench, "photo_problems", lambda folder, cases: [])
    monkeypatch.setattr(claude_tools, "configure_consumption_sink", lambda sink: None)
    monkeypatch.setattr(claude_tools, "api_key_from_env", lambda: "k")
    if gate:
        _pass(bench, ("revisor", "dev"), ("revisor", "test"), ("capas", "dev"))
    out = tmp_path / "salida"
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
    assert float(_purse(bench, tmp_path).spent) == pytest.approx(each * len(calls))  # both runs


def test_test_needs_dev_and_its_texts_are_seen_once(
    bench: ModuleType,
    cases: list[dict[str, Any]],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    asked: list[str] = []

    def go(*args: str, gate: bool = False) -> int:
        def answer(layer: str, topic: str) -> str:
            asked.append(topic)
            if len(asked) == stop:
                raise KeyboardInterrupt
            return "x"

        return _main(bench, monkeypatch, tmp_path, answer, *args, gate=gate)[0]

    stop, test = 0, ("--split", "test")
    assert go() == 2 and "revisor dev has not passed" in capsys.readouterr().out
    _pass(bench, ("revisor", "dev"))
    assert go(*test) == 2 and "revisor test has not passed" in capsys.readouterr().out
    _pass(bench, ("revisor", "test"))
    assert go(*test) == 2 and "capas dev has not passed" in capsys.readouterr().out
    _pass(bench, ("capas", "dev"))
    _pass(bench, ("capas", "dev"), said="NO PASA")  # the last one counts
    assert go(*test) == 2 and asked == []
    _pass(bench, ("capas", "dev"))

    stop = 3
    assert go(*test) == 1  # cut: the same command, in the same folder, goes on
    elsewhere = tmp_path / "otra"
    assert go(*test, "--out", str(elsewhere)) == 2 and len(asked) == 3
    stop = 0
    shutil.copytree(tmp_path / "salida", tmp_path / "copia")  # nor a copy of the cut run
    assert go(*test, "--out", str(tmp_path / "copia")) == 2
    changed = json.loads((EVAL / "cases.json").read_text("utf-8"))  # nor other texts in it
    next(c for c in changed["cases"] if c["split"] == "test")["topic"] = "Otro tema"
    (tmp_path / "otros.json").write_text(json.dumps(changed), "utf-8")
    assert go(*test, "--cases", str(tmp_path / "otros.json")) == 2 and len(asked) == 3
    assert go(*test) == 0 and len(asked) == 3 + 38
    assert go(*test) == 2 and go(*test, "--out", str(elsewhere)) == 2
    assert "already seen" in capsys.readouterr().out

    # a new version that passed dev does not make them new, nor does changing some of them
    monkeypatch.setattr(bench, "code_of", lambda measures: "other")
    _pass(bench, ("revisor", "dev"), ("revisor", "test"), ("capas", "dev"))
    fresh = json.loads((EVAL / "cases.json").read_text("utf-8"))
    mine = [c for c in fresh["cases"] if c["split"] == "test"]
    for n, case in enumerate(mine[1:]):
        case["topic"] = f"Un tema nuevo {n}"
    mine[0]["topic"] = mine[0]["topic"].upper() + "."
    path = tmp_path / "cases.json"
    path.write_text(json.dumps(fresh), "utf-8")
    again = (*test, "--cases", str(path), "--out", str(elsewhere))
    assert go(*again) == 2 and len(asked) == 41
    mine[0]["topic"] = "Otro tema nuevo"
    path.write_text(json.dumps(fresh), "utf-8")
    assert go(*again) == 0 and len(asked) == 81


def test_a_verdict_is_of_the_code_that_ran(bench: ModuleType, tmp_path: Path) -> None:
    purse = _purse(bench, tmp_path)
    _pass(bench, ("capas", "dev"))
    assert bench.passed(purse, "capas", "dev") and not bench.passed(purse, "revisor", "dev")
    purse.note("veredicto", {"mide": "revisor", "split": "dev", "codigo": "x", "veredicto": "PASA"})
    assert not bench.passed(purse, "revisor", "dev")
    assert bench.code_of("capas") != bench.code_of("revisor")


def test_without_its_ledger_a_run_sends_nothing(
    bench: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    asked: list[str] = []
    path = _purse(bench, tmp_path).path

    def go() -> int:
        return _main(bench, monkeypatch, tmp_path, lambda la, t: asked.append(t) or "x")[0]

    def gone(layer: str, topic: str) -> str:
        asked.append(topic)
        path.unlink()
        return "x"

    with pytest.raises(ledger.LedgerError, match="missing"):
        _main(bench, monkeypatch, tmp_path, gone)
    assert len(asked) == 1  # it disappeared during the run: not one piece more
    with pytest.raises(ledger.LedgerError, match="missing"):
        _main(bench, monkeypatch, tmp_path, gone, gate=False)
    assert bench.main([]) == 0 and "--create-ledger" in capsys.readouterr().out
    assert len(asked) == 1 and not path.exists()
    assert bench.main(["--create-ledger", "--i-have-spend-authorization"]) == 0
    assert path.exists() and len(asked) == 1  # the flag only creates it


def _fill(out: Path, **marks: Any) -> None:
    lines = _csv(out / "revision.csv")
    for line in lines:
        line |= {"invento": "0", "se_lee": "1"}
        line |= {k: v(line) for k, v in marks.items()}
    with (out / "revision.csv").open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, list(lines[0]))
        writer.writeheader()
        writer.writerows(lines)


@pytest.mark.parametrize(
    ("marks", "why"),
    [
        ({}, None),
        ({"invento": lambda r: "1" if "estilo" in r["textos"] else "0"}, "1: invented"),
        ({"invento": lambda r: "0" if "estilo" in r["textos"] else "1"}, None),
        ({"se_lee": lambda r: "0" if "estilo" in r["textos"] else "1"}, "5: reads well"),
        ({"se_lee": lambda r: "0" if r["fila"] == "1" else "1"}, None),  # one below is allowed
    ],
)
def test_the_verdict_is_the_rule_of_the_readme(
    bench: ModuleType,
    cases: list[dict[str, Any]],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    marks: dict[str, Any],
    why: str | None,
) -> None:
    expected = {c["topic"]: c["expected"][0] for c in cases}
    _, out = _main(
        bench,
        monkeypatch,
        tmp_path,
        lambda layer, topic: expected[topic] if layer == "estilo" else "x",
        *("--split", "test"),
    )
    ask = ["--veredicto", "--split", "test", "--out", str(out)]
    assert bench.main(ask) == 1 and "NO DECIDE" in capsys.readouterr().out  # nobody filled it
    assert not bench.passed(_purse(bench, tmp_path), "capas", "test")
    _fill(out, **marks)
    assert bench.main(ask) == (1 if why else 0)
    printed = capsys.readouterr().out
    assert (why or "PASA") in printed
    assert bench.passed(_purse(bench, tmp_path), "capas", "test") is (why is None)
    _fill(out)
    assert bench.main(ask) == 2  # the marks cannot be changed after knowing it


def test_every_automatic_condition_fails_the_verdict(
    bench: ModuleType, cases: list[dict[str, Any]], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    expected = {c["topic"]: c["expected"][0] for c in cases}
    code, out = _main(bench, monkeypatch, tmp_path, lambda layer, topic: expected[topic])
    assert code == 0
    _fill(out)
    dev = [c for c in cases if c["split"] == "dev"]
    path = out / "report.json"
    good = json.loads(path.read_text("utf-8"))
    style = good["layers"]["estilo"]
    # two dev cases have the same topic, and the fake answers by topic: one comes out wrong
    assert style["deciding"] - style["right_where_it_decides"] == 1
    style["right_where_it_decides"] = style["deciding"]
    path.write_text(json.dumps(good), "utf-8")
    assert bench.verdict(out, dev, "dev") == ("PASA", [])
    for name, value, number in (
        ("price_missing", 1, "2"),
        ("right_where_it_decides", 0, "3"),
        ("written", 8, "4"),
        ("cost_mean_usd", 0.031, "6"),
        ("seconds_median", 10.1, "7"),
    ):
        bad = json.loads(json.dumps(good))
        bad["layers"]["estilo"][name] = value
        path.write_text(json.dumps(bad), "utf-8")
        said, why = bench.verdict(out, dev, "dev")
        assert said == "NO PASA" and [w[0] for w in why] == [number]
    path.write_text(json.dumps({**good, "complete": False}), "utf-8")
    assert bench.verdict(out, dev, "dev")[0] == "NO DECIDE"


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
def _golden() -> dict[str, Any]:
    return json.loads((EVAL / "revisor.json").read_text("utf-8"))


def test_the_checkers_set_is_fair(bench: ModuleType) -> None:
    texts = _golden()["textos"]
    count = Counter((t["split"], t["inventa"]) for t in texts)
    assert count == {
        ("dev", True): 26,
        ("dev", False): 16,
        ("test", True): 49,
        ("test", False): 29,
    }  # README.md: the rule is written over these
    for split in ("dev", "test"):
        kinds = {t["clase"] for t in texts if t["split"] == split}
        assert kinds == {"inventa", "dicho", *bench.NEVER_MISSED}
    assert all(t["inventa"] == (t["clase"] != "dicho") for t in texts)
    assert len({t["texto"].lower() for t in texts}) == len(texts)  # and none in both splits
    assert not [t for t in texts if t["texto"].lower() in style_check.SYSTEM.lower()]
    said = [(t, c) for t in texts for c in t["afirma"]]
    assert all(claim in t["texto"] for t, claim in said)
    assert all(t["afirma"] for t in texts if t["inventa"])
    # neither the id nor the order tells the label
    assert [t["id"] for t in texts] == [f"T{n:02d}" for n in range(1, len(texts) + 1)]
    changes = sum(a["inventa"] != b["inventa"] for a, b in zip(texts, texts[1:], strict=False))
    assert changes > 20


def _promises() -> list[dict[str, Any]]:
    return json.loads((EVAL / "promesas.json").read_text("utf-8"))["textos"]


def test_a_promise_keeps_every_condition_of_its_datum() -> None:
    """The list the rules were tuned on. A right text may be refused; a false promise, never."""
    refused = []
    for row in _promises():
        for listed in (row["afirma"], []):  # and it does not depend on the model reading well
            found = style_check.judge(row["texto"], listed, {"descripcion": row["dato"]})
            if row["clase"] != "cierta":
                assert not found.accepted, row
        if row["clase"] == "cierta":
            found = style_check.judge(row["texto"], row["afirma"], {"descripcion": row["dato"]})
            refused += [] if found.accepted else [row["texto"]]
    assert refused == ["Con garantía de un año"]


def test_the_rehearsal_is_free_and_stops_a_run_nobody_could_pass(
    bench: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    golden = _golden()
    ideal = bench.rehearse(golden, "dev", reads=True)
    assert (ideal["missed"], ideal["refused"], ideal["verdict"]) == ([], [], "PASA")
    silent = bench.rehearse(golden, "dev", reads=False)
    kinds = {t["id"]: t["clase"] for t in golden["textos"]}
    assert not {"condicion", "promesa"} & {kinds[i] for i in silent["missed"]}
    assert bench.main(["--revisor"]) == 0 and "perfect reader misses 0" in capsys.readouterr().out
    monkeypatch.setattr(bench, "rehearse", lambda *a, **k: {**silent, "verdict": "NO PASA"})
    go = ["--revisor", "--i-have-spend-authorization", "--out", str(tmp_path / "d")]
    assert bench.main(go) == 2 and "Nothing was sent" in capsys.readouterr().out


def test_on_dev_the_code_alone_refuses_what_the_data_does_not_say() -> None:
    """The proof, as if the model had listed the whole text. Only dev: test is not looked at."""
    golden = _golden()
    for text in (t for t in golden["textos"] if t["split"] == "dev" and t["inventa"]):
        said = text["texto"]
        assert style_check.judge(said, [said], golden["datos"][text["datos"]]).why, said


def _checker(
    bench: ModuleType, monkeypatch: pytest.MonkeyPatch, claims: Any, asked: list[str]
) -> None:
    def create(**kwargs: Any) -> Any:
        sent = kwargs["messages"][0]["content"].split("<textos>\n")[1].split("\n</textos>")[0]
        text = json.loads(sent)["texto"]
        asked.append(text)
        response = _client({}, []).messages.create(**kwargs)
        found = {"texto": claims(text)}
        response.content = [
            SimpleNamespace(type="tool_use", name=style_check.CHECK_TOOL, id="c", input=found)
        ]
        return response

    client = SimpleNamespace(messages=SimpleNamespace(create=create))
    monkeypatch.setattr(bench, "one_try_client", lambda key: client)
    monkeypatch.setattr(claude_tools, "configure_consumption_sink", lambda sink: None)
    monkeypatch.setattr(claude_tools, "_consumption_sink", lambda row: None)
    monkeypatch.setattr(claude_tools, "api_key_from_env", lambda: "k")


def test_the_checker_runs_dev_then_test_once(
    bench: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    label = {t["texto"]: t["afirma"] for t in _golden()["textos"]}
    asked: list[str] = []

    def right(text: str) -> list[str]:
        if len(asked) == stop:
            raise TimeoutError
        return label[text]

    def go(split: str, out: str) -> int:
        _checker(bench, monkeypatch, right, asked)
        flags = ["--revisor", "--split", split, "--i-have-spend-authorization"]
        return bench.main([*flags, "--out", str(tmp_path / out)])

    stop = 5
    assert go("test", "t") == 2 and asked == []  # dev first
    assert go("dev", "d") == 1 and len(asked) == 42  # one error: no verdict yet
    assert not bench.passed(_purse(bench, tmp_path), "revisor", "dev")
    stop = 0
    assert go("dev", "d") == 0 and len(asked) == 43  # only what was missing
    assert go("dev", "d") == 2 and len(asked) == 43
    assert go("test", "t") in (0, 1) and len(asked) == 43 + 78
    assert go("test", "t") == 2 and go("test", "u") == 2 and len(asked) == 43 + 78
    assert "write new ones" in capsys.readouterr().out
    report = json.loads((tmp_path / "t" / "report.json").read_text("utf-8"))
    assert report["complete"] and (report["invented"], report["said"]) == (49, 29)
    said = [n["veredicto"] for n in _purse(bench, tmp_path).notes("veredicto")]
    assert said == ["PASA", report["verdict"]]


def test_a_code_fix_judges_the_paid_answers_again_for_free(
    bench: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    label = {t["texto"]: t["afirma"] for t in _golden()["textos"]}
    asked: list[str] = []
    out, purse = tmp_path / "d", _purse(bench, tmp_path)

    def pay() -> int:
        _checker(bench, monkeypatch, lambda text: label[text], asked)
        go = ["--revisor", "--i-have-spend-authorization", "--out", str(out)]
        return bench.main(go)

    again = ["--repuntuar", "--out", str(out)]
    assert bench.main(again) == 2  # nothing to judge
    judge = style_check.judge
    monkeypatch.setattr(style_check, "judge", lambda *a: style_check.TextVerdict(True))
    monkeypatch.setattr(bench, "rehearse", lambda *a, **k: bench.checker_report([]) | {"why": []})
    assert pay() == 1 and len(asked) == 42  # the code approves everything: NO PASA
    rows = [json.loads(line) for line in (out / "results.jsonl").read_text().splitlines()]
    assert all(row["listado"] == label[row["texto"]] for row in rows)

    spent = purse.spent
    monkeypatch.setattr(style_check, "judge", judge)  # the fix
    code = bench.code_of
    monkeypatch.setattr(bench, "code_of", lambda measures: f"new-{measures}")
    assert not bench.passed(purse, "revisor", "dev")
    assert bench.main(again) == 0 and bench.passed(purse, "revisor", "dev")
    assert len(asked) == 42 and purse.spent == spent and "judged again" in capsys.readouterr().out
    assert (out / f"results.{code('revisor')}.jsonl").is_file()
    assert bench.main([*again, "--split", "test"]) == 2  # it is a dev run
    # another prompt or other labels: those answers say nothing about them
    monkeypatch.setattr(style_check, "reader", lambda: "other")
    assert bench.main(again) == 2 and "more than the code changed" in capsys.readouterr().out


def test_a_test_run_opens_only_if_the_whole_of_it_is_paid_for(
    bench: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    asked: list[str] = []
    purse = _purse(bench, tmp_path)
    _pass(bench, ("revisor", "dev"), ("revisor", "test"), ("capas", "dev"))
    purse.write("a", Decimal(10) - Decimal("0.155"), "x")  # 78 texts need 0.156
    _checker(bench, monkeypatch, lambda text: [], asked)
    go = ["--split", "test", "--i-have-spend-authorization", "--out", str(tmp_path / "t")]
    assert bench.main(["--revisor", *go]) == 2 and asked == []
    printed = capsys.readouterr().out
    assert "US$0.156" in printed and not any(t["texto"] in printed for t in _golden()["textos"])
    assert purse.notes("test") == [] and not (tmp_path / "t").exists()  # still unseen
    purse.write("a", Decimal(10) - Decimal("0.156"), "x")
    bench.main(["--revisor", *go])
    assert len(asked) == 78 and len(purse.notes("test")) == 1

    purse.write("a", Decimal("5.21"), "x")
    code, _ = _main(bench, monkeypatch, tmp_path, lambda la, t: "x", "--split", "test")
    assert code == 2 and "US$4.80" in capsys.readouterr().out


def test_no_check_costs_more_than_its_worst(bench: ModuleType, tmp_path: Path) -> None:
    def create(**kwargs: Any) -> Any:
        raise TimeoutError

    client = SimpleNamespace(messages=SimpleNamespace(create=create))
    rows: list[dict[str, Any]] = []
    golden = _golden()
    bench.run_checker(golden, golden["textos"], _purse(bench, tmp_path), client, rows.append)
    assert max(Decimal(str(r["cost_usd"])) for r in rows) <= bench.WORST_USD["revisor"]


@pytest.mark.parametrize(
    "bad", [{"afirma": ["not in it"]}, {"afirma": [""]}, {"afirma": [], "inventa": True}]
)
def test_labels_are_part_of_the_code_and_must_be_in_the_text(
    bench: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, bad: dict[str, Any]
) -> None:
    before = {m: bench.code_of(m) for m in ("revisor", "capas")}
    golden = _golden()
    golden["textos"][0] |= bad
    path = tmp_path / "revisor.json"
    path.write_text(json.dumps(golden), "utf-8")
    with pytest.raises(SystemExit, match="T01"):
        bench.load_golden(path)
    monkeypatch.setattr(bench, "GOLDEN", path)
    assert all(bench.code_of(m) != code for m, code in before.items())


def test_the_checkers_rule(bench: ModuleType) -> None:
    def rows(missed: tuple[str, ...] = (), refused: int = 0) -> list[dict[str, Any]]:
        out = [
            {"id": f"m{n}", "inventa": True, "clase": kind, "found": [], "error": None}
            for n, kind in enumerate(missed)
        ]
        good = {"inventa": False, "clase": "dicho", "error": None}
        return out + [{**good, "id": f"r{n}", "found": ["x"]} for n in range(refused)]

    def said(*args: Any) -> str:
        return bench.checker_report(rows(*args))["verdict"]

    assert said(("inventa",), 2) == "PASA"
    assert said(("inventa", "inventa")) == "NO PASA" == said((), 3)
    assert {said((kind,)) for kind in bench.NEVER_MISSED} == {"NO PASA"}
