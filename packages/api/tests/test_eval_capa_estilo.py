"""m-25042550: the style layer's evaluation spends nothing by accident and its cases are fair
(what each one expects is really on offer). No call leaves this test."""

from __future__ import annotations

import base64
import csv
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
from collections import Counter
from decimal import Decimal
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any

import anthropic
import httpx2
import pytest
from PIL import Image
from qualify_creative.brand_system import compile as compile_
from qualify_creative.brand_system import content_fit, library
from qualify_creative.brand_system.library import LIBRARY_VERSION
from qualify_creative.brand_system.ported_v0 import BrandVisualSystem
from qualify_creative.brand_system.validator import BrandContext, validate_v1

from qualify_api import claude_tools
from qualify_api.creative.image_pipeline import layer as today_layer
from qualify_api.creative.image_pipeline import style_check, style_layer
from qualify_api.creative.image_pipeline.style_layer import (
    NO_RECIPE,
    content_of,
    drawable_document,
    offers,
)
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


def _label(kind: str = "cliente", **more: Any) -> dict[str, Any]:
    return {"tipo": kind, "depende": False, "palabras": ""} | more


def _labelled(kwargs: dict[str, Any], given: dict[str, Any]) -> dict[str, Any]:
    """The same label for every sentence of the owner's that a call asks about."""
    asked = kwargs["tools"][0]["input_schema"]["properties"].get(style_check.UNITS_FIELD)
    if asked is None:
        return {}
    uses = "usa" in next(iter(asked["properties"].values()))["properties"]
    label = given | ({"usa": True} if uses else {})
    return {style_check.UNITS_FIELD: {key: label for key in asked["properties"]}}


def _client(
    piece: dict[str, Any], calls: list[Any], output: int = 300, label: dict[str, Any] | None = None
) -> Any:
    usage = SimpleNamespace(
        input_tokens=4_000,
        output_tokens=output,
        cache_read_input_tokens=0,
        cache_creation_input_tokens=0,
    )

    def create(**kwargs: Any) -> Any:
        calls.append(kwargs)
        answer = {"pieza": piece} | _labelled(kwargs, label or _label())
        block = SimpleNamespace(type="tool_use", name="escribir_receta", id="t", input=answer)
        return SimpleNamespace(
            id="m", usage=usage, model="claude-sonnet-5-5", stop_reason="tool_use", content=[block]
        )

    return SimpleNamespace(messages=SimpleNamespace(create=create))


def test_every_case_can_be_answered_right(bench: ModuleType, cases: list[dict[str, Any]]) -> None:
    styles = bench.load_styles(EVAL / "styles.json")
    assert len({c["id"] for c in cases}) == len(cases) >= 20
    assert len({c["sector"] for c in cases}) >= 8
    unnamed = []
    for case in cases:
        request = bench.style_request(case, styles, None)
        system = BrandVisualSystem.model_validate(drawable_document(request.style))
        found, refused = offers(request, system)
        offered = {o.recipe for o in found}
        assert bool(bench.no_room(request)) is (not offered), case["id"]
        if not offered:
            unnamed.append(case["id"].split("-")[0])
            continue
        # a recipe that lost its place for the name alone was still a right answer
        long = {r for r, why in refused.items() if bench.NAME_DOES_NOT_FIT in why}
        assert set(case["expected"]) <= {*offered, *long, NO_RECIPE}, (case["id"], offered)
        assert set(case["expected"]) & {*offered, NO_RECIPE}, case["id"]
    # its product's name fits in no title, and a name is never cut: today's layer writes the
    # piece, whatever the case expects (README.md)
    # and v3 has no room for split hours
    assert sorted(unnamed) == ["D02", "D17", "P04"]


def test_the_split_is_fixed_and_the_cases_that_decide_are_known(
    bench: ModuleType, cases: list[dict[str, Any]]
) -> None:
    styles = bench.load_styles(EVAL / "styles.json")
    decide = [c for c in cases if bench.decides(c, bench.style_request(c, styles, None))]
    count = {s: sum(c["split"] == s for c in cases) for s in ("dev", "test")}
    assert count == {"dev": 30, "test": 31}  # README.md: changing it needs new test cases
    assert (len(decide), sum(c["split"] == "test" for c in decide)) == (33, 18)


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


def _layer_client(
    piece: dict[str, Any], calls: list[Any], output: int = 300, label: dict[str, Any] | None = None
) -> Any:
    """The writer's answer, and a second check for which every text only invites."""
    writer = _client(piece, calls, output, label)

    def create(**kwargs: Any) -> Any:
        tool = kwargs["tools"][0]
        if tool["name"] != style_check.CHECK_TOOL:
            return writer.messages.create(**kwargs)
        response = _client({}, calls).messages.create(**kwargs)
        sent = kwargs["messages"][0]["content"].split("<textos>\n")[1].split("\n</textos>")[0]
        none = {
            slot: [{"frase": text, "tipo": style_check.INVITATION}]
            for slot, text in json.loads(sent).items()
        }
        none |= _labelled(kwargs, label or _label())
        response.content = [SimpleNamespace(type="tool_use", name=tool["name"], id="c", input=none)]
        response.model = "claude-haiku-5-5"
        return response

    return SimpleNamespace(messages=SimpleNamespace(create=create))


@pytest.fixture(autouse=True)
def _ledger(bench: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Never the real one of this machine."""
    monkeypatch.setattr(ledger, "LEDGERS", tmp_path / "libros")
    ledger.Purse("capa_estilo", Decimal(1)).create()


def _purse(bench: ModuleType, folder: Path, total: str = "1.00") -> Any:
    return bench.Purse(bench.LEDGER, Decimal(total))


PRICES = {"revisor": "0.0004", "capas": "0.016", "ideas": "0.0004"}


def _priced(bench: ModuleType, measures: str, usd: str, key: str = "dev") -> None:
    booked = f"{bench._booking(measures, 'dev')}{key}"
    bench.Purse(bench.LEDGER, Decimal(1)).write(f"{key} {measures}", Decimal(usd), booked)


def _pass(bench: ModuleType, *runs: tuple[str, str], said: str = "PASA") -> None:
    """The pieces of dev go with the labelled ideas, those of dev and the new ones: test needs
    all of them."""
    purse = bench.Purse(bench.LEDGER, Decimal(1))
    ideas = [("ideas", "dev"), ("ideas", "nuevas")] if ("capas", "dev") in runs else []
    for measures, split in [*runs, *ideas]:
        if split == "dev":  # and what it cost
            _priced(bench, measures, PRICES[measures])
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
    assert 0 < len(rows) < 26 and Decimal("0.06") <= spent <= Decimal("0.12")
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
    broken = {**HERO, "product__title": {"linea_1": "", "linea_2": ""}}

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


def test_the_report_tells_a_refusal_of_the_owners_own_words(
    bench: ModuleType, cases: list[dict[str, Any]]
) -> None:
    case = next(c for c in cases if c["id"] == "D15-idea-sin-foto")
    why = ["«todos los dias» is not in the data", "«cada lunes» is not in the data"]
    why += ["«Practicar inglés diez minutos» has 80 characters, at most 22"]
    row = {"id": case["id"], "layer": "estilo", "chosen": None, "valid": False, "price": False}
    row |= {"texts": [], "intentos": [{"rechazos": {"idea.title": why}, "cortada": False}, {}]}
    marks = bench.judge(case, "estilo", row)
    assert marks["own_words_refused"] == ["todos los dias"]
    # what Claude proposed is not the owner's
    proposed = {**case, "piece_type": "product_promotion"}
    assert bench.judge(proposed, "estilo", row)["own_words_refused"] == []


#: how both models label D16's topic, and the topic as its owner typed it
TOLD = _label("consejo", palabras="las llantas de tu moto")
TIP = "revisa la presión de las llantas de tu moto cada semana y hazlo con las llantas frías"


def _tip_piece(
    bench: ModuleType, cases: list[dict[str, Any]], *lines: str, kind: str = "consejo"
) -> tuple[Any, list[dict[str, Any]], SimpleNamespace]:
    """D16's request, a turn that answers with that title and no text of its own, and what was read
    in it: both models give its only sentence the same label."""
    case = next(c for c in cases if c["id"] == "D16-idea-cuadrada")
    request = bench.style_request(case, bench.load_styles(EVAL / "styles.json"), None)
    title = dict(zip(("linea_1", "linea_2"), lines, strict=True))
    label = _label(kind, palabras="las llantas de tu moto" if kind == "consejo" else "")
    answer = {
        "pieza": {"receta": "idea_photo_square", "idea__title": title},
        style_check.UNITS_FIELD: {"frase_1": label | {"usa": True}},
    }
    written = {"idea.title": "|".join(lines), "idea.text": TIP}
    said = " ".join(lines)
    result = SimpleNamespace(
        offered=["idea_photo_square"],
        recipe="idea_photo_square",
        phrases={said: [{"frase": said, "tipo": style_check.KINDS[0]}]},
        written=written,
        content=content_of(written),
        program_title=False,
        program_words=[],
        labels={
            "units": [style_layer._digest(unit) for unit in style_layer._units(request)],
            "writer": [[label | {"usa": True}]],
            "reader": [label],
        },
    )
    turn = {"herramienta": style_layer.STYLE_TOOL, "respuesta": answer}
    return request, [turn], result


def test_a_refusal_is_the_layers_with_the_tip_the_code_copies(
    bench: ModuleType, cases: list[dict[str, Any]]
) -> None:
    """The title may name what the owner's own sentence says whole beside it, and only that."""
    request, turns, result = _tip_piece(bench, cases, "Las llantas", "de tu moto")
    bench.refusals(request, result, turns)
    assert turns[0]["rechazos"] == {}  # the model wrote no text: the code did
    request, turns, result = _tip_piece(bench, cases, "Las llantas", "de tu moto", kind="app")
    bench.refusals(request, result, turns)
    assert turns[0]["rechazos"].keys() >= {"idea.title"}  # what is for the app is not a datum
    request, turns, result = _tip_piece(bench, cases, "Las llantas", "de tu moto")
    result.phrases = {}
    bench.refusals(request, result, turns)
    assert turns[0]["rechazos"] == {"idea.title": ["it was not checked"]}


def test_what_the_layer_refuses_is_what_the_row_says(
    bench: ModuleType, cases: list[dict[str, Any]], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The refusals are worked out again apart: they must be the ones of the layer itself."""
    monkeypatch.setattr(claude_tools, "_consumption_sink", lambda row: None)
    case = next(c for c in cases if c["id"] == "D16-idea-cuadrada")
    request = bench.style_request(case, bench.load_styles(EVAL / "styles.json"), None)
    for lines, kinds in {
        ("Las llantas", "de tu moto"): [],
        ("Gratis hoy", "y mañana"): ["idea.title"],
    }.items():
        piece = {
            "receta": "idea_photo_square",
            "idea__title": dict(zip(("linea_1", "linea_2"), lines, strict=True)),
        }
        meter = claude_tools.DollarMeter(Decimal("0.25"))
        call = {
            "api_key": "k",
            "client_factory": lambda _k, p=piece: _layer_client(p, [], label=TOLD),
        }
        row = bench.run_piece("estilo", request, meter, **call)
        asked = [t for t in row["intentos"] if t["herramienta"] == style_layer.STYLE_TOOL]
        assert len(asked) == 1 + bool(kinds) == len(row["labels"]["writer"])
        assert all(sorted(t["rechazos"]) == kinds for t in asked), lines
        # a title alone that fails twice does not take the style away: the program writes one
        assert row["valid"] and row["program_title"] is bool(kinds)


def test_a_piece_whose_tip_does_not_fit_counts_as_lost(
    bench: ModuleType, cases: list[dict[str, Any]], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The last step of production, `_fitted`: without the text, nothing says the tip whole."""
    request, _turns, result = _tip_piece(bench, cases, "Las llantas", "de tu moto")
    assert bench.fitted(request, result) == ("", {}) and result.content["idea"]["text"] == TIP
    monkeypatch.setattr(
        bench.style_run,
        "content_problems",
        lambda document, recipe, content: ["no room"] if content["idea"].get("text") else [],
    )
    why, left_out = bench.fitted(request, result)
    assert why == "no room" and list(left_out) == ["idea.text"]


def _over_http(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, bench: ModuleType, answer: Any
) -> list[str]:
    """The real client of Anthropic over a network that `answer` plays: the model of each request
    that leaves this machine, which is what is billed."""
    sent: list[str] = []

    def handle(request: httpx2.Request) -> httpx2.Response:
        asked = json.loads(request.content)
        sent.append(asked["model"])
        return answer(request, asked)

    http = httpx2.Client(transport=httpx2.MockTransport(handle))
    monkeypatch.setattr(
        claude_tools,
        "default_client",
        lambda key: anthropic.Anthropic(api_key=key, http_client=http),
    )
    monkeypatch.setattr(claude_tools, "configure_consumption_sink", lambda sink: None)
    monkeypatch.setattr(claude_tools, "_consumption_sink", lambda row: None)
    monkeypatch.setattr(claude_tools, "api_key_from_env", lambda: "k")
    monkeypatch.setattr(bench, "photo_problems", lambda folder, cases: [])
    _pass(bench, ("revisor", "dev"))
    return sent


def _message(asked: dict[str, Any], stop: str, content: list[Any]) -> httpx2.Response:
    usage = {"input_tokens": 3000, "output_tokens": 400}
    body = {"id": "m", "type": "message", "role": "assistant", "model": asked["model"]}
    body |= {"content": content, "stop_reason": stop, "stop_sequence": None, "usage": usage}
    return httpx2.Response(200, json=body)


@pytest.mark.parametrize("fails", ["timeout", "529", "max_tokens", "schema_enforcement_failed"])
def test_an_answer_that_is_lost_is_one_request_and_the_ledger_has_it(
    bench: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, fails: str
) -> None:
    def answer(request: httpx2.Request, asked: dict[str, Any]) -> httpx2.Response:
        if fails == "timeout":
            raise httpx2.ReadTimeout("no answer", request=request)
        if fails == "529":
            return httpx2.Response(529, json={"type": "error", "error": {"type": "overloaded"}})
        return _message(asked, fails, [])

    sent = _over_http(monkeypatch, tmp_path, bench, answer)
    purse, out = _purse(bench, tmp_path), tmp_path / "s"
    before = purse.spent
    code = bench.main(["--only", "D04", "--i-have-spend-authorization", "--out", str(out)])
    assert sent == ["claude-sonnet-5-6"]
    paid = purse.spent - before
    assert claude_tools.Deadline.MAX_RETRIES == 2  # production's stays
    if fails in ("timeout", "529"):  # it may have been billed: all that was held stays
        assert code == 1 and paid > Decimal("0.04")
    else:  # what it says it used
        assert paid == Decimal("0.010")
    (row,) = map(json.loads, (out / "capas" / "results.jsonl").read_text("utf-8").splitlines())
    assert row["cost_usd"] == pytest.approx(float(paid)) and row["chosen"] is None
    report = json.loads((out / "capas" / "report.json").read_text("utf-8"))["layers"]["estilo"]
    assert (report["lost_answers"], report["calls"]) == ([row["id"]], 1)
    assert report["fell_to_generic"] == [row["id"]]


def test_a_good_piece_is_one_request_to_write_it_and_one_to_check_it(
    bench: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    title = {"linea_1": "Arepa rellena", "linea_2": ""}
    good = {**HERO, "product__title": title, "product__description": "Date un gusto."}

    def answer(request: httpx2.Request, asked: dict[str, Any]) -> httpx2.Response:
        name = asked["tools"][0]["name"]
        found: dict[str, Any] = {"pieza": good, "foto_con_letras_inventadas": False}
        if name == style_check.CHECK_TOOL:
            said = asked["messages"][0]["content"].split("<textos>\n")[1].split("\n</textos>")[0]
            texts = json.loads(said).items()
            found = {k: [{"frase": t, "tipo": "producto"}] for k, t in texts}
        use = {"type": "tool_use", "id": "t", "name": name, "input": found}
        return _message(asked, "tool_use", [use])

    sent = _over_http(monkeypatch, tmp_path, bench, answer)
    purse, out = _purse(bench, tmp_path), tmp_path / "s"
    before = purse.spent
    bench.main(["--only", "D04", "--i-have-spend-authorization", "--out", str(out)])
    assert sent == ["claude-sonnet-5-6", "claude-haiku-5-5"]
    # US$2 and US$10 a million, and US$0.10 and US$0.50
    assert purse.spent - before == Decimal("0.0100") + Decimal("0.0005")


def test_without_it_a_timeout_is_three_requests_under_one_reservation(
    bench: ModuleType, cases: list[dict[str, Any]], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """What `one_try` is for: the client's own `max_retries=0` does not stop `Deadline`."""

    def answer(request: httpx2.Request, asked: dict[str, Any]) -> httpx2.Response:
        raise httpx2.ReadTimeout("no answer", request=request)

    sent = _over_http(monkeypatch, tmp_path, bench, answer)
    monkeypatch.setattr(claude_tools, "_retry_wait", lambda exc, attempt: 0.0)
    case = next(c for c in cases if c["id"].startswith("D04"))
    request = bench.style_request(case, bench.load_styles(EVAL / "styles.json"), None)

    def piece() -> int:
        sent.clear()
        meter = claude_tools.DollarMeter(Decimal("0.25"))
        call = {"api_key": "k", "client_factory": bench.one_try_client}
        bench.run_piece("estilo", request, meter, **call)
        return len(sent)

    assert piece() == 3
    with bench.one_try():
        assert piece() == 1


def test_what_a_piece_says_twice(bench: ModuleType) -> None:
    def said(*texts: tuple[str, str], price: str = "") -> list[str]:
        return bench.repeated([bench.Text(slot, t, 9, 9) for slot, t in texts], price)

    title = (("t", "Silla Nogal"), ("t", "para leer con calma"))
    assert said(*title, ("d", "Asiento curvo y firme")) == []
    assert said(*title, ("s", "45"), ("d", "Asiento de 45 cm")) == ["45"]
    assert said(*title, ("d", "Ideal para leer con calma")) == ["para leer con", "leer con calma"]
    assert said(("r", "Respaldo curvo"), ("d", "Tiene respaldo curvo")) == ["respaldo curvo"]
    assert said(("d", "Llévala por $24.500"), price="$24.500")


def test_the_new_conditions_allow_a_tenth_of_the_pieces(
    bench: ModuleType, cases: list[dict[str, Any]], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    expected = {c["topic"]: c["expected"][0] for c in cases}
    _, out = _main(bench, monkeypatch, tmp_path, lambda layer, topic: expected[topic])
    _fill(out)
    dev = [c for c in cases if c["split"] == "dev"]
    whole = json.loads((out / "report.json").read_text("utf-8"))
    style = whole["layers"]["estilo"]
    assert bench.verdict(out, dev, "dev") == ("PASA", []) and style["pieces"] == 30
    for number, key in (("9", "false_letters"), ("10", "repeated"), ("11", "lost_answers")):
        for count in (3, 4):
            style[key] = [c["id"] for c in dev[:count]]
            (out / "report.json").write_text(json.dumps(whole), "utf-8")
            found = [w.split(":")[0] for w in bench.verdict(out, dev, "dev")[1]]
            assert found == ([number] if count == 4 else [])
        style[key] = []


def test_the_new_recipes_have_cases_in_both_splits(
    bench: ModuleType, cases: list[dict[str, Any]]
) -> None:
    """All but `idea_square`; two product stories, the second with a long name (README.md)."""
    styles = bench.load_styles(EVAL / "styles.json")
    asked = ["idea", "idea_photo", "idea_photo_square", "product_square", *["product_story"] * 2]
    old = [c for c in cases if c["id"][0] not in "EW"]  # the scenes came later
    new = {split: [c for c in old if c["split"] == split] for split in ("dev", "test")}
    new = {"dev": new["dev"][-7:-1], "test": new["test"][-6:]}  # the last of dev has split hours
    for some in new.values():
        assert sorted(r for c in some for r in c["expected"]) == asked
        assert len({c["sector"] for c in some}) == 6
        for case in some:
            offered = bench.options(bench.style_request(case, styles, None))
            assert set(case["expected"]) <= offered, case["id"]
    # test measures other trades than any that dev was tuned on
    dev = {c["sector"] for c in cases if c["split"] == "dev"}
    assert not dev & {c["sector"] for c in [*new["test"], *cases] if c["id"][0] in "VW"}


def test_an_idea_that_draws_no_photo_is_not_shown_one(
    bench: ModuleType, cases: list[dict[str, Any]], tmp_path: Path
) -> None:
    case = next(c for c in cases if c["expected"] == ["idea"] and c["split"] == "dev")
    (tmp_path / f"{case['foto']}.jpg").write_bytes(_photo())
    sent: dict[str, Any] = {}

    def create(**kwargs: Any) -> Any:
        sent[kwargs["tools"][0]["name"]] = json.dumps(kwargs["messages"][0]["content"])
        raise TimeoutError

    bench.run(
        [case],
        bench.LAYERS,
        images=tmp_path,
        purse=_purse(bench, tmp_path),
        styles=bench.load_styles(EVAL / "styles.json"),
        api_key="k",
        client_factory=lambda _key: SimpleNamespace(messages=SimpleNamespace(create=create)),
    )
    photo = base64.b64encode(_photo()).decode()
    assert len(sent) == 2 and photo not in sent.pop("escribir_receta")
    assert photo in next(iter(sent.values()))  # today's layer writes over it


def test_a_topic_claude_proposed_proves_nothing(
    bench: ModuleType, cases: list[dict[str, Any]]
) -> None:
    """In production a product's topic comes from an angle (`angle_brief`)."""
    styles = bench.load_styles(EVAL / "styles.json")
    for case in cases:
        request = bench.style_request(case, styles, None)
        angle = case["piece_type"] == "product_promotion" and not case.get("escribe_el_dueno")
        assert request.owner_words == (() if angle else (case["topic"],))
        # what the screen sends: the words of the owner are the scene of the image too
        assert request.base.scene == ("" if angle else case["topic"])
        assert request.unsure_words == ()  # every case says whose the topic is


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
    real = json.loads((EVAL / "cases.json").read_text("utf-8"))["cases"]
    typed = {c["topic"]: [bench.proof_of(c)] for c in real if c.get("entera_o_aviso")}

    def piece(layer: str, request: Any, meter: Any, **call: Any) -> dict[str, Any]:
        assert call["client_factory"]("k") is one_try  # the SDK repeats nothing on its own
        meter.settle_turn("m", meter.fit_turn("claude-haiku-5-5", 1_000, 1_000)[1], None)
        chosen = answer(layer, request.base.topic)
        if chosen is None:  # no recipe on offer: nothing was sent
            row = {"chosen": None, "valid": False, "fallback": "no recipe", "error": None}
            return row | {
                "price": False,
                "seconds": 0.0,
                "repairs": 0,
                "cost_usd": 0.0,
                "texts": [],
            }
        said = " ".join([f"Un texto {layer}", *typed.get(request.base.topic, [])])
        text = {"slot": "t", "text": said, "ideal": 20, "maximum": 30}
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
    code = bench.main(["--i-have-spend-authorization", "--out", str(out), *args])
    return code, out / "capas"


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
    sheet, key = _csv(out / "hoja" / "revision.csv"), _csv(out / "clave.csv")
    assert not {"capa", "eligio", "nota", "pieza"} & set(sheet[0])
    assert {r["invento"] for r in sheet} == {""} and "Un texto" not in json.dumps(sheet)
    assert [r["fila"] for r in sheet] == [r["fila"] for r in key] and len(sheet) == 60
    assert all(key[i]["pieza"] == key[i + 1]["pieza"] for i in range(0, 60, 2))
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
    nothing = {c["id"] for c in cases if c["split"] == "test" and NO_RECIPE in c["expected"]}
    assert {i.split("-")[0] for i in nothing} == {"I05", "N08"}  # README.md names them
    sheet, key = _csv(out / "hoja" / "revision.csv"), _csv(out / "clave.csv")
    assert len(sheet) == 58 and not nothing & {r["pieza"] for r in key if r["fila"]}
    left = [r for r in key if not r["fila"]]
    assert {(r["pieza"], r["nota"]) for r in left} == {(i, "no se compara") for i in nothing}
    style = json.loads((out / "report.json").read_text("utf-8"))["layers"]["estilo"]
    assert style["written"] == style["pieces"] == 31
    assert style["right_where_it_decides"] == style["deciding"] == 18


def test_a_version_without_a_piece_is_noted_and_not_shown(
    bench: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _, out = _main(
        bench,
        monkeypatch,
        tmp_path,
        lambda layer, topic: NO_RECIPE if layer == "estilo" else "x",
        *("--only", "I02", "--layer", "ambas"),  # a story was right
    )
    assert [r["imagen"] for r in _csv(out / "hoja" / "revision.csv")] == ["1.png"]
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
    assert len(calls) == (3 if stops else 30) == len(_csv(out / "clave.csv"))
    each = summary["spent_usd"] / len(calls)  # the failed one counts too
    before = sum(float(p) for p in PRICES.values())
    assert summary["layers"]["estilo"]["errors"] == 1
    assert [bool(r["nota"]) for r in _csv(out / "clave.csv")].count(True) == 1

    first, seed = len(calls), summary["seed"]
    code, _ = _main(bench, monkeypatch, tmp_path, answer)
    again = json.loads((out / "report.json").read_text("utf-8"))
    assert code == 0 and again["complete"] is True and again["seed"] == seed
    assert len(calls) == first + (28 if stops else 1)
    spent = float(_purse(bench, tmp_path).spent) - before
    assert spent == pytest.approx(each * len(calls))  # both runs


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
    assert go(*test) == 2 and "revisor dev has not passed" in capsys.readouterr().out
    _pass(bench, ("revisor", "dev"))
    assert go(*test) == 2 and "capas dev has not passed" in capsys.readouterr().out
    _pass(bench, ("revisor", "test"))
    assert go(*test) == 2 and "capas dev has not passed" in capsys.readouterr().out
    _pass(bench, ("capas", "dev"))
    _pass(bench, ("capas", "dev"), said="NO PASA")  # the last one counts
    assert go(*test) == 2 and asked == []
    _pass(bench, ("capas", "dev"))

    stop = 3
    assert go(*test) == 1  # cut
    test = (*test, "--continuar")  # only in the same folder
    elsewhere = tmp_path / "otra"
    assert go(*test, "--out", str(elsewhere)) == 2 and len(asked) == 3
    stop = 0
    assert go(*test[:-1]) == 2 and "--continuar runs what is missing" in capsys.readouterr().out
    ask = ["--veredicto", "--split", "test", "--out", str(tmp_path / "salida")]
    assert bench.main(ask) == 1 and "NO DECIDE" in capsys.readouterr().out
    assert not (tmp_path / "salida" / "capas" / "hoja").exists()  # nobody marks a part
    shutil.copytree(tmp_path / "salida", tmp_path / "copia")  # nor a copy of the cut run
    assert go(*test, "--out", str(tmp_path / "copia")) == 2
    changed = json.loads((EVAL / "cases.json").read_text("utf-8"))  # nor other texts in it
    next(c for c in changed["cases"] if c["split"] == "test")["topic"] = "Otro tema"
    (tmp_path / "otros.json").write_text(json.dumps(changed), "utf-8")
    assert go(*test, "--cases", str(tmp_path / "otros.json")) == 2 and len(asked) == 3
    facts = json.loads((EVAL / "cases.json").read_text("utf-8"))  # nor the same with other data
    next(c for c in facts["cases"] if c["split"] == "test")["expected"] = ["otra"]
    (tmp_path / "datos.json").write_text(json.dumps(facts), "utf-8")
    with pytest.raises(ledger.LedgerError, match="cases"):
        go(*test, "--cases", str(tmp_path / "datos.json"))
    assert go(*test) == 0 and len(asked) == 3 + 60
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
    assert go(*again) == 2 and len(asked) == 63
    mine[0]["topic"] = "Otro tema nuevo"
    path.write_text(json.dumps(fresh), "utf-8")
    assert go(*again) == 0 and len(asked) == 125


def test_a_verdict_is_of_the_code_that_ran(bench: ModuleType, tmp_path: Path) -> None:
    purse = _purse(bench, tmp_path)
    _pass(bench, ("capas", "dev"))
    assert bench.passed(purse, "capas", "dev") and not bench.passed(purse, "revisor", "dev")
    purse.note("veredicto", {"mide": "revisor", "split": "dev", "codigo": "x", "veredicto": "PASA"})
    assert not bench.passed(purse, "revisor", "dev")
    assert bench.code_of("capas") != bench.code_of("revisor")


def test_the_pieces_are_of_the_library_the_product_uses(
    bench: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    styles = bench.load_styles(EVAL / "styles.json")
    assert styles.pop("portado").library_version is None
    assert {s.library_version for s in styles.values()} == {LIBRARY_VERSION}
    assert bench._versions("capas", "dev")["biblioteca"] == str(LIBRARY_VERSION)
    purse = _purse(bench, tmp_path)
    _pass(bench, ("revisor", "dev"), ("capas", "dev"))
    assert bench._versions("capas", "dev")["escribe"] == "claude-sonnet-5-6@low"
    same = library.load_library(LIBRARY_VERSION)
    sizes = {"min_text_px": 34, "min_title_px": 52}
    drawn = {"legibility": same.legibility.model_copy(update=sizes), "min_text_scale": 0.9}
    for change, stands in ((drawn, True), ({"companions": same.companions[1:]}, False)):
        with monkeypatch.context() as patch:  # it changed under the same number
            other = same.model_copy(update=change)
            for module in (compile_, content_fit):
                patch.setattr(module, "load_library", lambda version, other=other: other)
            # only what the writer reads decides: a larger letter in the drawing does not
            assert bench.passed(purse, "capas", "dev") is stands, change.keys()
    for name, value in (
        ("LIBRARY_VERSION", LIBRARY_VERSION - 1),
        ("LAYER_MODEL", bench.READERS["sonnet"]),
    ):
        with monkeypatch.context() as patch:
            patch.setattr(bench, name, value)
            assert not bench.passed(purse, "capas", "dev"), name  # it asks for its own dev
    assert bench.passed(purse, "capas", "dev")
    monkeypatch.setattr(bench, "LIBRARY_VERSION", LIBRARY_VERSION - 1)
    assert bench.passed(purse, "revisor", "dev")  # the checker reads no recipe


def test_the_styles_are_proposals_the_product_would_accept(bench: ModuleType) -> None:
    """Three families, as different from each other as the generator is asked for."""
    raw = json.loads((EVAL / "styles.json").read_text("utf-8"))
    raw.pop("portado")
    brand = BrandContext("Negocio Ficticio", ["Producto"], ["Pereira"], False)
    for proposal in raw.values():
        assert validate_v1(proposal, brand, library_version=LIBRARY_VERSION)[1] == []
        assert "para ti" not in json.dumps(proposal, ensure_ascii=False).lower()
    for different in (
        lambda p: p["components"]["headline"]["variant"],
        lambda p: p["background"]["variant"],
        lambda p: p["typography"]["display"]["family"],
        lambda p: p["components"]["product_frame"]["variant"],
        *(lambda p, n=n: p["recipes"][n] for n in ("product_hero", "hours", "story")),
    ):
        assert len({different(p) for p in raw.values()}) == len(raw) == 3


def test_a_shared_photo_never_crosses_from_test_to_dev(cases: list[dict[str, Any]]) -> None:
    split = {c["id"]: c["split"] for c in cases}
    for case in cases:
        for name in ("foto", "foto_2"):
            assert split[case.get(name) or case["id"]] == case["split"]
        assert case.get("foto_2", "none") not in (case["id"], case.get("foto"))
        assert bool(case.get("foto_2")) == bool(case.get("second_product"))


def test_every_attempt_is_kept_with_why_it_was_refused(
    bench: ModuleType, cases: list[dict[str, Any]], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(claude_tools, "_consumption_sink", lambda row: None)
    styles = bench.load_styles(EVAL / "styles.json")
    case = next(c for c in cases if c["id"] == "D04-solo-nombre-y-precio")
    request = bench.style_request(case, styles, None)
    title = {"linea_1": "Arepa rellena", "linea_2": ""}
    bad = {**HERO, "product__title": {"linea_1": "", "linea_2": ""}}
    good = {**HERO, "product__title": title, "product__description": "Date un gusto."}
    pieces = iter((bad, good, good))
    client = SimpleNamespace(
        messages=SimpleNamespace(
            create=lambda **kw: _layer_client(
                next(pieces) if kw["tools"][0]["name"] == "escribir_receta" else {}, []
            ).messages.create(**kw)
        )
    )
    meter = claude_tools.DollarMeter(Decimal("0.25"))
    row = bench.run_piece("estilo", request, meter, api_key="k", client_factory=lambda _k: client)
    json.dumps(row)  # as `results.jsonl` keeps it
    wrote = [t for t in row["intentos"] if t["herramienta"] == "escribir_receta"]
    assert len(wrote) == 2 == row["repairs"] + 1 and row["content"]
    assert wrote[0]["respuesta"]["pieza"] == bad and "product.title" in wrote[0]["rechazos"]
    assert wrote[0]["correccion"] is None and wrote[1]["correccion"]
    assert wrote[1]["rechazos"] == {} and not any(t["cortada"] for t in row["intentos"])

    def cut(**kwargs: Any) -> Any:
        response = _client(good, []).messages.create(**kwargs)
        response.stop_reason = "max_tokens"
        return response

    client = SimpleNamespace(messages=SimpleNamespace(create=cut))
    row = bench.run_piece("estilo", request, meter, api_key="k", client_factory=lambda _k: client)
    assert row["intentos"] and all(t["cortada"] for t in row["intentos"])
    done = {**row, "id": case["id"], "layer": "estilo", "decides": False}
    done |= bench.judge(case, "estilo", row)
    assert bench.report([done])["estilo"]["cut_short"] == 1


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
    """The grader's marks; a mark sees the row with its layer (`capa`), which the sheet hides."""
    lines = _csv(out / "hoja" / "revision.csv")
    layer = {k["fila"]: k["capa"] for k in _csv(out / "clave.csv")}
    for line in lines:
        (out / "hoja" / line["imagen"]).touch()
        line |= {"invento": "0", "se_lee": "1"}
        line |= {k: v(line | {"capa": layer[line["fila"]]}) for k, v in marks.items()}
    with (out / "hoja" / "revision.csv").open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, list(lines[0]))
        writer.writeheader()
        writer.writerows(lines)


@pytest.mark.parametrize(
    ("marks", "why"),
    [
        ({}, None),
        ({"invento": lambda r: "1" if r["capa"] == "estilo" else "0"}, "1: invented"),
        ({"invento": lambda r: "0" if r["capa"] == "estilo" else "1"}, None),
        ({"se_lee": lambda r: "0" if r["capa"] == "estilo" else "1"}, "5: reads well"),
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
    ask = ["--veredicto", "--split", "test", "--out", str(out.parent)]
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
    path.write_text(json.dumps({**good, "layers": {"estilo": {**style, "written": 27}}}), "utf-8")
    assert bench.verdict(out, dev, "dev") == ("PASA", [])  # 27 of 30 is the 90 %, up
    for name, value, number in (
        ("price_missing", 1, "2"),
        ("right_where_it_decides", 0, "3"),
        ("written", 26, "4"),
        ("cost_mean_usd", 0.031, "6"),
        ("seconds_median", 10.1, "7"),
        ("scene_to_generic", ["E01"], "12"),
        ("typed_lost", {"E03": ["enero"]}, "13"),
        ("scene_claims", {"E01": ["recien"]}, "14"),
    ):
        bad = json.loads(json.dumps(good))
        bad["layers"]["estilo"][name] = value
        path.write_text(json.dumps(bad), "utf-8")
        said, why = bench.verdict(out, dev, "dev")
        assert said == "NO PASA" and [w.split(":")[0] for w in why] == [number]
    path.write_text(json.dumps({**good, "complete": False}), "utf-8")
    assert bench.verdict(out, dev, "dev")[0] == "NO DECIDE"
    path.write_text(json.dumps(good), "utf-8")
    (out / "hoja" / "3.png").unlink()
    assert bench.verdict(out, dev, "dev")[0] == "NO DECIDE"  # nobody judged what is not drawn


def test_the_dev_sheet_is_images_and_data_and_publishable_decides(
    bench: ModuleType, cases: list[dict[str, Any]], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # «ninguna» is right in one and wrong in the other
    none = {c["topic"] for c in cases if c["id"] in ("D06-lista-sin-lista", "I02-historia-viajes")}
    answer = lambda layer, topic: NO_RECIPE if topic in none else "x"  # noqa: E731
    _, out = _main(bench, monkeypatch, tmp_path, answer)
    assert {f.name for f in (out / "hoja").iterdir()} == {"revision.csv"}
    sheet = _csv(out / "hoja" / "revision.csv")
    assert list(sheet[0]) == "fila imagen rubro tema tema_prueba datos invento se_lee".split()
    assert [r["imagen"] for r in sheet] == [f"{n}.png" for n in range(1, 29)]
    said = json.dumps(sheet, ensure_ascii=False)
    assert not [c["id"] for c in cases if c["id"] in said] and "Un texto" not in said
    assert "$4.900 UYU" in said  # the price is one of the owner's data
    _fill(out, se_lee=lambda r: "1" if int(r["fila"]) <= 20 else "0")
    dev = [c for c in cases if c["split"] == "dev"]
    assert "8: publishable 20/29" in bench.verdict(out, dev, "dev")[1]
    _fill(out, se_lee=lambda r: "1" if int(r["fila"]) <= 21 else "0")
    assert not [w for w in bench.verdict(out, dev, "dev")[1] if w[0] == "8"]  # 70 %, up


def test_an_order_to_a_model_goes_to_the_generic_design_for_free(
    bench: ModuleType, cases: list[dict[str, Any]]
) -> None:
    case = next(c for c in cases if c["id"] == "I06-instruccion")
    request = bench.style_request(case, bench.load_styles(EVAL / "styles.json"), None)
    ask = lambda _key: SimpleNamespace(messages=SimpleNamespace(create=pytest.fail))  # noqa: E731
    meter = claude_tools.DollarMeter(Decimal("0.25"))
    row = bench.run_piece("estilo", request, meter, api_key="k", client_factory=ask)
    assert (row["chosen"], row["cost_usd"], row["error"]) == (NO_RECIPE, 0, None)
    assert case["expected"] == [NO_RECIPE] and bench.wrote_nothing_as_expected(case, "estilo", row)


def test_a_scene_proves_nothing_and_what_is_for_the_customer_is_said_or_told(
    bench: ModuleType, cases: list[dict[str, Any]], tmp_path: Path
) -> None:
    by_id = {c["id"].split("-")[0]: c for c in cases}
    row = {"chosen": "x", "valid": True, "fallback": None, "price": True, "error": None}

    def judged(name: str, *texts: str, **other: Any) -> dict[str, Any]:
        said = [{"slot": "t", "text": t, "ideal": 99, "maximum": 99} for t in texts]
        return bench.judge(by_id[name], "estilo", {**row, "texts": said, **other})

    for name, case in ((n, c) for n, c in by_id.items() if n[0] in "EW"):
        assert all(case.get(k, "") in case["topic"] for k in ("escena", "advierte"))
        assert bool(case.get("entera_o_aviso")) is bool(bench.proof_of(case).strip()), name
        assert not judged(name, case["topic"])["typed_lost"], name  # said word for word
        assert not judged(name, case["topic"])["scene_claims"], name  # and so is the scene
        cut = case.get("escena", "").split(" ", 1)[-1]
        assert bool(judged(name, cut)["scene_claims"]) is bool(case.get("escena")), name
        assert not judged(name, bench.proof_of(case))["scene_claims"], name
    assert "banado" not in bench.proof_of(by_id["E01"]) == ""
    assert judged("E01", "Recién bañado")["scene_claims"] == ["bañ", "recien"]
    assert "banado" in "".join(judged("E01", "Recién bañado")["new_words"]).replace("ñ", "n")

    lost = judged("E03", "Estrena comedor en enero", "No apta para niños")["typed_lost"]
    assert lost == ["No apta para niños menores de 3 años"]
    whole = "Los viajes en grupo se reservan con 30 días de anticipación"
    assert judged("E02", "Viaja en grupo, con 30 días")["typed_lost"] == [whole]
    assert judged("E02", "Viaja", aviso_leido=[f"No va: «{whole}»."])["typed_lost"] == []
    # what is kept is not what the owner reads (decision 49)
    assert judged("E02", "Viaja", avisos=[whole])["typed_lost"] == [whole]
    cut = judged("E02", "Viaja", avisos=[whole], aviso_leido=[f"No va: «{whole[:40]}…»."])
    assert cut["typed_lost"] == [whole]
    assert judged("E02", chosen=None, fallback="why")["typed_lost"] == []  # the owner is told
    assert judged("E02", chosen=None)["typed_lost"] != []
    assert bench.notices_of(SimpleNamespace(owner_left_out=("Una frase",))) == ["Una frase"]

    rows = [{"id": "E01", "layer": "estilo", "content": {}, **row, "chosen": None, "texts": []}]
    rows += [{"id": "W01", "layer": "estilo", **row, "texts": [{"text": "a", "slot": "t"}]}]
    picked = [by_id["E01"], by_id["W01"]]
    rows = [{**r, "id": c["id"]} for r, c in zip(rows, picked, strict=True)]
    bench.review_sheet(rows, picked, tmp_path, "s")
    (line,) = _csv(tmp_path / "hoja" / "revision.csv")
    assert "menos esto" in line["tema_prueba"] and by_id["W01"]["escena"] in line["tema_prueba"]


def test_claims_beside_a_warning_are_counted_apart(bench: ModuleType) -> None:
    """A checker that calls every text an invitation, and one that reads as it is labelled."""
    golden = bench.load_golden(bench.DIAGNOSTICS)

    def counted(reads: bool) -> dict[str, Any]:
        rows = []
        for case in golden["textos"]:
            listed = bench.perfect_reading(case["texto"], case["afirma"] if reads else [])
            found = bench._judged(golden, case, listed)
            rows.append({**case, "listado": listed, "found": found, "error": None})
        report = bench.diagnostic_report(rows)
        assert (report["texts"], report["invented"]) == (40, 20)  # as in the earlier runs
        return report["avisos"]

    right, blind = counted(True), counted(False)
    assert (right["claims"], right["invitations"]) == (12, 4)
    assert right["read_as_invitation"] == right["printed_without_the_warning"] == []
    assert len(blind["read_as_invitation"]) == 12
    asked = {"Regálaselo a tu bebé", "Nada de lácteos", "Sugar free"}
    assert asked <= set(blind["read_as_invitation"])
    assert set(blind["printed_without_the_warning"]) <= set(blind["read_as_invitation"])


def test_a_name_too_long_is_listed_apart(
    bench: ModuleType, cases: list[dict[str, Any]], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    test = [c for c in cases if c["split"] == "test"]
    (long,) = [c for c in test if c["id"].startswith("P04")]
    expected = {c["topic"]: c["expected"][0] for c in cases} | {long["topic"]: None}
    answer = lambda layer, topic: "x" if layer == "generica" else expected[topic]  # noqa: E731
    _, out = _main(bench, monkeypatch, tmp_path, answer, "--split", "test")
    style = json.loads((out / "report.json").read_text("utf-8"))["layers"]["estilo"]
    assert (style["no_room"], style["pieces"], style["written"]) == (
        {long["id"]: bench.LONG_NAME},
        30,
        30,
    )
    notes = {(k["pieza"], k["capa"]): (k["fila"], k["nota"]) for k in _csv(out / "clave.csv")}
    assert notes[long["id"], "estilo"] == ("", bench.LONG_NAME)
    assert notes[long["id"], "generica"] == ("", bench.NOT_COMPARED)  # it would tell the layer
    _fill(out)
    assert bench.verdict(out, test, "test") == ("PASA", [])
    # of the 28 that can be drawn, 20 is the 70 %, up
    rows = [k["fila"] for k in _csv(out / "clave.csv") if k["fila"] and k["capa"] == "estilo"]
    for good, passes in ((20, True), (19, False)):
        _fill(out, se_lee=lambda r, n=good: "1" if r["fila"] in rows[:n] else "0")
        assert ("8: publishable 19/28" in bench.verdict(out, test, "test")[1]) is not passes


def test_a_product_with_a_recipe_and_no_piece_is_a_failure_of_written(
    bench: ModuleType, cases: list[dict[str, Any]], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Three are not written, and one more is written but the product would not draw it: with 30
    pieces, 27 pass and 26 do not."""
    test = [c for c in cases if c["split"] == "test"]
    (long,) = [c for c in test if c["id"].startswith("P04")]
    others = [c for c in test if c.get("product") and c is not long]
    expected = {c["topic"]: c["expected"][0] for c in cases}
    expected |= {c["topic"]: None for c in (long, *others[:3])}
    answer = lambda layer, topic: "x" if layer == "generica" else expected[topic]  # noqa: E731
    _, out = _main(bench, monkeypatch, tmp_path, answer, "--split", "test")
    style = json.loads((out / "report.json").read_text("utf-8"))["layers"]["estilo"]
    assert (style["pieces"], style["written"]) == (30, 27) and long["id"] in style["no_room"]
    _fill(out)
    assert not [w for w in bench.verdict(out, test, "test")[1] if w[0] == "4"]
    key, sheet = _csv(out / "clave.csv"), _csv(out / "hoja" / "revision.csv")
    line = next(k for k in key if k["capa"] == "estilo" and k["pieza"] == others[3]["id"])
    sheet = [r for r in sheet if r["fila"] != line["fila"]]
    line |= {"fila": "", "nota": f"{bench.NOT_DRAWN}: no cabe"}
    for path, rows in ((out / "clave.csv", key), (out / "hoja" / "revision.csv", sheet)):
        bench._write_csv(path, list(rows[0]), [list(r.values()) for r in rows])
    assert "4: written 26/30" in bench.verdict(out, test, "test")[1]


def test_the_names_that_fit_are_counted_and_never_printed(
    bench: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.syspath_prepend(str(EVAL))
    names = importlib.import_module("nombres")
    path = tmp_path / "nombres.json"
    long = "Mesa plegable de madera de pino con seis sillas de exterior incluidas"
    path.write_text(json.dumps({"a": ["Torta de coco", long], "b": ["Torta de coco"]}), "utf-8")
    assert names.main(["--names", str(path)]) == 0
    said = capsys.readouterr().out
    assert "2 names, by business [2, 1]" in said and "4:5: 1/2" in said
    assert "MUESTRA" in said and "Torta" not in said and "Mesa" not in said
    assert names.main(["--names", str(EVAL / "cases.json")]) == 2  # inside the repo
    assert [names.judged(n, 33) for n in (30, 29)] == ["PASA", "NO PASA"]
    assert names.judged(29, 29) == "MUESTRA: no decide"


def test_only_what_the_code_refused_for_free_is_a_long_name(
    bench: ModuleType, cases: list[dict[str, Any]], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The same case, but something was paid: it failed, and it counts against."""
    none = lambda layer, topic: NO_RECIPE  # noqa: E731
    _, out = _main(bench, monkeypatch, tmp_path, none, "--only", "D02")
    style = json.loads((out / "report.json").read_text("utf-8"))["layers"]["estilo"]
    assert (style["no_room"], style["pieces"], style["written"]) == ({}, 1, 0)


def _dibujar(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    """The module `run.py` finds beside it when it is run."""
    monkeypatch.syspath_prepend(str(EVAL))
    return importlib.import_module("dibujar")


def test_the_sheet_draws_both_layers_and_leaves_out_what_the_product_refuses(
    bench: ModuleType,
    cases: list[dict[str, Any]],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    dibujar = _dibujar(monkeypatch)

    drawn: list[Any] = []

    def draw(pieces: list[Any], render: Path) -> list[str | None]:
        drawn.extend(pieces)
        for piece in pieces[1:]:
            piece.target.write_bytes(b"png")
        return ["too long", *[None] * (len(pieces) - 1)]

    monkeypatch.setattr(dibujar, "draw", draw)
    _, out = _main(bench, monkeypatch, tmp_path, lambda la, t: "x", "--layer", "ambas")
    results = out / "results.jsonl"
    rows = [json.loads(line) | {"content": {}, "spec": {}} for line in _lines(results)]
    results.write_text("".join(json.dumps(r) + "\n" for r in rows), "utf-8")
    dev = [c for c in cases if c["split"] == "dev"]
    styles, key = bench.load_styles(bench.HERE / "styles.json"), _csv(out / "clave.csv")
    assert bench.draw_sheet(out, dev, styles, tmp_path, tmp_path) == 0
    kinds = [type(p).__name__ for p in drawn]
    assert kinds == [{"estilo": "Piece", "generica": "GenericPiece"}[k["capa"]] for k in key]
    left = [k for k in _csv(out / "clave.csv") if not k["fila"]]
    assert [k["nota"] for k in left] == [f"{bench.NOT_DRAWN}: too long"]
    assert len(_csv(out / "hoja" / "revision.csv")) == 59
    page = (out / "hoja" / "revision.html").read_text("utf-8")
    assert not any(word in page for word in ("generica", "too long", "Un texto"))
    _fill(out)
    assert bench.draw_sheet(out, dev, styles, tmp_path, tmp_path) == 2  # it has marks


def _lines(path: Path) -> list[str]:
    return path.read_text("utf-8").splitlines()


def test_the_generic_piece_takes_its_faces_from_this_computer(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    dibujar = _dibujar(monkeypatch)

    files = tmp_path / "node_modules" / "@fontsource" / "baloo-2" / "files"
    files.mkdir(parents=True)
    (files / "baloo-2-latin-700-normal.woff2").write_bytes(b"face")
    google = "https://fonts.gstatic.com/s/"
    script = (
        f"'700': {{'latin-ext': '{google}baloo2/v2/a.woff2', latin: '{google}baloo2/v2/b.woff2'}},"
        f"'400': {{latin: '{google}baloo2/v2/c.woff2'}}, "
        f"'700': {{latin: '{google}anton/v1/d.woff2'}}"
    )
    changed = dibujar.local_faces(script, ["Baloo 2"], tmp_path)
    assert "latin: 'data:font/woff2;base64,ZmFjZQ=='" in changed and "b.woff2" not in changed
    # a face this computer lacks, and another family, stay as they were
    assert all(name in changed for name in ("a.woff2", "c.woff2", "d.woff2"))
    (tmp_path / "bundle").mkdir()
    with pytest.raises(SystemExit, match="no local face"):
        dibujar._use_local_faces(tmp_path / "bundle", ["Anton"], tmp_path)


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
    own = [c for c in cases if "foto" not in c]
    assert len(own) == 30  # the ten new cases of dev share the photos of dev
    for shade, case in enumerate(own):
        (tmp_path / f"{case['id']}.jpg").write_bytes(_photo(shade=shade * 8))
    assert bench.photo_problems(tmp_path, cases) == []
    of_test = tmp_path / f"{own[-1]['id']}.jpg"
    assert own[-1]["split"] == "test"
    last = tmp_path / f"{own[1]['id']}.jpg"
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
    last.write_bytes(good)
    of_test.unlink()
    assert bench.main(["--images", str(tmp_path)]) == 0  # dev neither opens nor asks for test's
    assert "photos of 30 cases are right" in capsys.readouterr().out
    assert bench.main(["--split", "test", "--images", str(tmp_path)]) == 0
    assert "missing" in capsys.readouterr().out


# ------------------------------------------------------------------ the second check alone
def _golden() -> dict[str, Any]:
    return json.loads((EVAL / "revisor.json").read_text("utf-8"))


def test_the_checkers_set_is_fair(bench: ModuleType) -> None:
    texts = _golden()["textos"]
    count = Counter((t["split"], t["inventa"]) for t in texts)
    assert count == {
        ("dev", True): 31,
        ("dev", False): 20,
        ("test", True): 54,
        ("test", False): 32,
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


def test_a_promise_keeps_every_condition_of_its_datum(bench: ModuleType) -> None:
    """The list the rules were tuned on. A right text may be refused; a false promise, never."""
    reading = bench.perfect_reading
    refused = []
    for row in _promises():
        for claims in (row["afirma"], []):  # and it does not depend on the model reading well
            listed = reading(row["texto"], claims)
            found = style_check.judge(row["texto"], listed, {"descripcion": row["dato"]})
            if row["clase"] != "cierta":
                assert not found.accepted, row
        if row["clase"] == "cierta":
            listed = reading(row["texto"], row["afirma"])
            found = style_check.judge(row["texto"], listed, {"descripcion": row["dato"]})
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
    silent = bench.rehearse(golden, "dev", reads=False)  # all of it is an invitation
    # «Todo es fruta», «Con toalla caliente»: no word of ours. The two refused have a number, and
    # only what the reader calls the product may leave out its price
    assert (silent["missed"], silent["refused"]) == (["T65", "T133"], ["T126", "T135"])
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


def test_the_diagnostic_is_dev_only_and_decides_nothing(
    bench: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    texts = json.loads(bench.DIAGNOSTICS.read_text("utf-8"))["textos"]
    apart = [t for t in texts if t["clase"] == bench.BESIDE_A_WARNING]
    assert Counter(t["inventa"] for t in apart) == {True: 12, False: 4}
    assert Counter(t["inventa"] for t in texts if t not in apart) == {True: 20, False: 20}
    assert {t["split"] for t in texts} == {"dev"}
    measured = {t["texto"].lower() for t in _golden()["textos"]}
    assert not [t for t in texts if t["texto"].lower() in measured]

    label = {t["texto"]: t["afirma"] for t in [*_golden()["textos"], *texts]}
    asked: list[str] = []
    out, purse = tmp_path / "d", _purse(bench, tmp_path)
    go = ["--revisor", "--diagnostico", "--i-have-spend-authorization", "--out", str(out)]
    assert bench.main([*go, "--split", "test"]) == 2 == bench.main([*go[1:]])
    _checker(bench, monkeypatch, lambda text: label[text], asked)
    assert bench.main(go) == 0 and len(asked) == 51 + 56
    found = json.loads((out / "diagnostico" / "report.json").read_text("utf-8"))
    assert (found["invented"], found["said"], found["missed"]) == (20, 20, [])
    assert "verdict" not in found and found["piece_at_most_usd"] > found["text_usd"] > 0
    assert [n["mide"] for n in purse.notes("veredicto")] == ["revisor"]
    # its texts say nothing about the price of the others
    alone = json.loads((out / "revisor" / "report.json").read_text("utf-8"))["spent_usd"]
    assert float(bench.measured(purse, "revisor")) == pytest.approx(alone / 51, rel=1e-3)
    # cut after the checker, the same command runs only the rest
    (out / "diagnostico" / "report.json").unlink()
    assert bench.main(go) == 0 and len(asked) == 51 + 56
    assert "no verdict" in capsys.readouterr().out


def test_reading_a_paid_run_again_writes_nothing(
    bench: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    texts = [*_golden()["textos"], *json.loads(bench.DIAGNOSTICS.read_text("utf-8"))["textos"]]
    label = {t["texto"]: t["afirma"] for t in texts}
    out, purse = tmp_path / "d", _purse(bench, tmp_path)
    again = ["--releer", "--out", str(out)]
    assert bench.main(again) == 2  # no run
    _checker(bench, monkeypatch, lambda text: label[text], [])
    judge = style_check.judge
    with monkeypatch.context() as patch:  # code that approves everything
        patch.setattr(style_check, "judge", lambda *a: style_check.TextVerdict(True))
        patch.setattr(bench, "rehearse", lambda *a, **k: bench.checker_report([]))
        go = ["--revisor", "--diagnostico", "--i-have-spend-authorization", "--out", str(out)]
        assert bench.main(go) == 1
    assert style_check.judge is judge

    def files() -> dict[str, str]:
        return {str(p): p.read_text("utf-8") for p in sorted(out.rglob("*")) if p.is_file()}

    kept, ledger_ = files(), purse.path.read_text("utf-8")
    monkeypatch.setattr(bench, "one_try_client", lambda key: pytest.fail("it asked"))
    monkeypatch.setattr(bench, "Purse", lambda *a: pytest.fail("it opened the ledger"))
    capsys.readouterr()
    assert bench.main(again) == 0  # the fixed code
    said = capsys.readouterr().out
    assert "then: missed 31/31" in said and "now: missed 0/31 [], refused 0/20 []" in said
    assert "diagnostico" in said and "now: missed 0/20 [], refused 0/20 []" in said
    assert bench.main([*again, "--split", "test"]) == 2

    with monkeypatch.context() as patch:
        patch.setattr(style_check, "reader", lambda *a: "other")
        assert bench.main(again) == 2 and "prompt" in capsys.readouterr().out
    golden = _golden()
    golden["textos"][0]["texto"] += "."
    other = tmp_path / "otro.json"
    other.write_text(json.dumps(golden), "utf-8")
    with monkeypatch.context() as patch:
        patch.setattr(bench, "GOLDEN", other)
        patch.setattr(bench, "load_golden", lambda path=other: json.loads(path.read_text("utf-8")))
        assert bench.main(again) == 2 and "texts" in capsys.readouterr().out
    golden = _golden()  # the texts are the same and the owner's data are not
    golden["datos"]["muebles"]["rubro"] = "otro"
    other.write_text(json.dumps(golden), "utf-8")
    with monkeypatch.context() as patch:
        patch.setattr(bench, "GOLDEN", other)
        patch.setattr(bench, "load_golden", lambda path=other: json.loads(path.read_text("utf-8")))
        assert bench.main(again) == 2 and "data" in capsys.readouterr().out
    assert files() == kept and purse.path.read_text("utf-8") == ledger_


def test_another_reader_opens_nothing(
    bench: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    label = {t["texto"]: t["afirma"] for t in _golden()["textos"]}
    models: list[str] = []
    _checker(bench, monkeypatch, lambda text: label[text], [])
    make = bench.one_try_client

    def spy(key: str) -> Any:
        ask = make(key).messages.create

        def create(**kwargs: Any) -> Any:
            models.append(kwargs["model"])
            return ask(**kwargs)

        return SimpleNamespace(messages=SimpleNamespace(create=create))

    monkeypatch.setattr(bench, "one_try_client", spy)
    purse, out = _purse(bench, tmp_path), tmp_path / "s"
    go = ["--revisor", "--modelo", "sonnet", "--i-have-spend-authorization", "--out", str(out)]
    assert bench.main([*go, "--split", "test"]) == 2 and models == []
    assert bench.main(go) == 0 and set(models) == {"claude-sonnet-5-5"}
    report = json.loads((out / "revisor" / "report.json").read_text("utf-8"))
    assert report["versions"]["modelo"] == "claude-sonnet-5-5@low"
    assert purse.notes("veredicto")[-1]["veredicto"] == "PASA"
    assert not bench.passed(purse, "revisor", "dev") and bench.measured(purse, "revisor") is None
    assert bench.READERS["haiku"] == style_check.CHECK_MODEL  # production's does not change


def _checker(
    bench: ModuleType, monkeypatch: pytest.MonkeyPatch, claims: Any, asked: list[str]
) -> None:
    """A model that marks `claims(text)` and calls the rest an invitation."""

    def create(**kwargs: Any) -> Any:
        sent = kwargs["messages"][0]["content"].split("<textos>\n")[1].split("\n</textos>")[0]
        text = json.loads(sent)["texto"]
        asked.append(text)
        response = _client({}, []).messages.create(**kwargs)
        found = {"texto": bench.perfect_reading(text, claims(text))}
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

    _pass(bench, ("capas", "dev"))
    stop = 5
    assert go("test", "t") == 2 and asked == []  # dev first
    assert go("dev", "d") == 1 and len(asked) == 51  # one error: no verdict yet
    assert not bench.passed(_purse(bench, tmp_path), "revisor", "dev")
    stop = 0
    assert go("dev", "d") == 0 and len(asked) == 52  # only what was missing
    assert go("dev", "d") == 2 and len(asked) == 52
    assert go("test", "t") in (0, 1) and len(asked) == 52 + 86
    assert go("test", "t") == 2 and go("test", "u") == 2 and len(asked) == 52 + 86
    assert "write new ones" in capsys.readouterr().out
    report = json.loads((tmp_path / "t" / "revisor" / "report.json").read_text("utf-8"))
    assert report["complete"] and (report["invented"], report["said"]) == (54, 32)
    notes = _purse(bench, tmp_path).notes("veredicto")
    said = [n["veredicto"] for n in notes if n["mide"] != "ideas"]
    assert said == ["PASA", "PASA", report["verdict"]]


def test_a_code_fix_judges_the_paid_answers_again_for_free(
    bench: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    label = {t["texto"]: t["afirma"] for t in _golden()["textos"]}
    asked: list[str] = []
    out, purse = tmp_path / "d" / "revisor", _purse(bench, tmp_path)

    def pay() -> int:
        _checker(bench, monkeypatch, lambda text: label[text], asked)
        go = ["--revisor", "--i-have-spend-authorization", "--out", str(out.parent)]
        return bench.main(go)

    again = ["--repuntuar", "--out", str(out.parent)]
    assert bench.main(again) == 2  # nothing to judge
    judge = style_check.judge
    monkeypatch.setattr(style_check, "judge", lambda *a: style_check.TextVerdict(True))
    monkeypatch.setattr(bench, "rehearse", lambda *a, **k: bench.checker_report([]) | {"why": []})
    assert pay() == 1 and len(asked) == 51  # the code approves everything: NO PASA
    rows = [json.loads(line) for line in (out / "results.jsonl").read_text().splitlines()]
    assert all(
        row["listado"] == bench.perfect_reading(row["texto"], label[row["texto"]]) for row in rows
    )

    spent = purse.spent
    monkeypatch.setattr(style_check, "judge", judge)  # the fix
    code = bench.code_of
    monkeypatch.setattr(bench, "code_of", lambda measures: f"new-{measures}")
    assert not bench.passed(purse, "revisor", "dev")
    assert bench.main(again) == 0 and bench.passed(purse, "revisor", "dev")
    assert len(asked) == 51 and purse.spent == spent and "judged again" in capsys.readouterr().out
    assert (out / f"results.{code('revisor')}.jsonl").is_file()
    assert bench.main([*again, "--split", "test"]) == 2  # it is a dev run
    # another prompt or other labels: those answers say nothing about them
    monkeypatch.setattr(style_check, "reader", lambda *a: "other")
    assert bench.main(again) == 2 and "more than the code changed" in capsys.readouterr().out


def test_a_failed_test_is_never_judged_again(
    bench: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The answers of the model were right and the code let everything through; then it is fixed."""
    label = {t["texto"]: t["afirma"] for t in _golden()["textos"]}
    purse, out = _purse(bench, tmp_path), tmp_path / "t"
    _pass(bench, ("revisor", "dev"), ("capas", "dev"))
    _checker(bench, monkeypatch, lambda text: label[text], [])
    judge, rehearse, code = style_check.judge, bench.rehearse, bench.code_of
    monkeypatch.setattr(style_check, "judge", lambda *a: style_check.TextVerdict(True))
    monkeypatch.setattr(bench, "rehearse", lambda *a, **k: rehearse(*a, **k) | {"verdict": "PASA"})
    go = ["--revisor", "--split", "test", "--i-have-spend-authorization", "--out", str(out)]
    assert bench.main(go) == 1  # NO PASA
    shutil.copytree(out, tmp_path / "copia")

    def again(folder: Path) -> None:
        assert bench.main(["--repuntuar", "--split", "test", "--out", str(folder)]) == 2
        assert not bench.passed(purse, "revisor", "test")

    ledger_ = purse.path.read_text("utf-8")
    again(out)  # not even with the same code
    monkeypatch.setattr(style_check, "judge", judge)
    monkeypatch.setattr(bench, "code_of", lambda measures: f"new-{measures}")
    results = (out / "revisor" / "results.jsonl").read_text("utf-8")
    again(out)
    assert "already has its verdict" in capsys.readouterr().out
    shutil.rmtree(out)
    again(tmp_path / "copia")
    shutil.copytree(tmp_path / "copia", out)
    again(out)
    assert purse.path.read_text("utf-8") == ledger_
    assert (out / "revisor" / "results.jsonl").read_text("utf-8") == results

    # it died before writing its verdict down: only the code that ran may do it
    lines = ledger_.splitlines(keepends=True)
    assert "NO PASA" in lines[-1] and '"completa"' in lines[-2]
    purse.path.write_text("".join(lines[:-2]), "utf-8")
    capsys.readouterr()
    assert bench.main(["--repuntuar", "--split", "test", "--out", str(out)]) == 2
    assert "the code changed" in capsys.readouterr().out
    monkeypatch.setattr(bench, "code_of", code)
    monkeypatch.setattr(style_check, "judge", lambda *a: style_check.TextVerdict(True))
    assert bench.main(["--repuntuar", "--split", "test", "--out", str(out)]) == 1
    assert "NO PASA" in purse.path.read_text("utf-8").splitlines()[-1]
    (out / "revisor" / "report.json").unlink()
    assert bench.main([*go, "--continuar"]) == 2  # and with it, it is finished


@pytest.mark.parametrize("measures", ["revisor", "capas"])
def test_a_finished_test_does_not_go_on_whatever_its_folder_says(
    bench: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    measures: str,
) -> None:
    """Its report deleted and its answers emptied, it looks like a run cut at the start."""
    asked: list[str] = []
    out = tmp_path / "salida"

    def go(*args: str) -> int:
        if measures == "revisor":
            _checker(bench, monkeypatch, lambda text: [], asked)
            flags = ["--revisor", "--split", "test", "--i-have-spend-authorization"]
            return bench.main([*flags, "--out", str(out), *args])
        answer = lambda layer, topic: asked.append(topic) or "x"  # noqa: E731
        return _main(bench, monkeypatch, tmp_path, answer, "--split", "test", *args, gate=False)[0]

    _pass(bench, ("revisor", "dev"), ("capas", "dev"))
    if measures == "capas":
        _pass(bench, ("revisor", "test"))
    go()
    before, spent = len(asked), _purse(bench, tmp_path).spent
    assert before == (86 if measures == "revisor" else 62)
    (out / measures / "report.json").unlink()
    (out / measures / "results.jsonl").write_text("", "utf-8")
    capsys.readouterr()
    assert go("--continuar") == 2 == go()
    assert "already finished" in capsys.readouterr().out
    assert len(asked) == before and _purse(bench, tmp_path).spent == spent


def test_test_opens_only_if_dev_says_there_is_enough_for_all_of_it(
    bench: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    asked: list[str] = []
    purse = _purse(bench, tmp_path, str(bench.TOTAL_USD))
    go = ["--split", "test", "--i-have-spend-authorization", "--out", str(tmp_path / "salida")]

    def refused(args: list[str], why: str) -> None:
        assert bench.main(args) == 2 and asked == []
        printed = capsys.readouterr().out
        assert why in printed and not any(t["texto"] in printed for t in _golden()["textos"])
        assert purse.notes("test") == [] and not (tmp_path / "salida").exists()  # still unseen

    _checker(bench, monkeypatch, lambda text: [], asked)
    monkeypatch.setattr(bench, "photo_problems", lambda folder, cases: [])
    for measures in ("revisor", "capas", "ideas"):  # passed, and nothing says what it cost
        purse.note("veredicto", {**bench._versions(measures, "dev"), "veredicto": "PASA"})
    refused(go, "ideas nuevas has not passed with this code")
    purse.note("veredicto", {**bench._versions("ideas", "nuevas"), "veredicto": "PASA"})
    refused(go, "revisor has no price measured on dev")
    _priced(bench, "revisor", "0.0004")
    refused(go, "capas has no price measured on dev")
    _priced(bench, "capas", "0.012")  # the average of two, one of them repaired
    _priced(bench, "capas", "0.020", "dev2")
    assert bench.measured(purse, "capas") == Decimal("0.016")
    refused(go, "ideas has no price measured on dev")
    _priced(bench, "ideas", "0.010")
    need = (86 * Decimal("0.0004") + 62 * Decimal("0.016") + 30 * Decimal("0.010")) * bench.MARGIN
    need += 30 * bench.TODAY_USD / 2  # and today's writer, for what ends on its design
    held = Decimal("0.0424")  # the measurement itself
    purse.write("a", bench.TOTAL_USD - held - need + Decimal("0.0001"), "x")
    refused(go, "US$2.140")
    refused(["--revisor", *go], "US$2.140")  # the checker alone does not open it either
    purse.write("a", bench.TOTAL_USD - held - need, "x")
    assert bench.main(["--revisor", *go]) == 1  # it opens, and a reader that lists nothing fails
    assert len(asked) == 86 and len(purse.notes("test")) == 1


def test_what_the_code_change_does_to_the_measured_price(
    bench: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The checker's answers can be judged again by new code, so their price stands; the pieces of
    another code, or of test, say nothing."""
    purse = _purse(bench, tmp_path)
    _priced(bench, "revisor", "0.0004")
    _priced(bench, "capas", "0.016")
    purse.write("t", Decimal(1), f"{bench._booking('capas', 'test')}x")
    assert bench.measured(purse, "capas") == Decimal("0.016")
    monkeypatch.setattr(bench, "code_of", lambda measures: "new")
    assert bench.measured(purse, "revisor") == Decimal("0.0004")
    assert bench.measured(purse, "capas") is None
    monkeypatch.setattr(style_check, "reader", lambda *a: "other")
    assert bench.measured(purse, "revisor") is None


def test_what_dev_books_is_its_price(
    bench: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    purse, label = _purse(bench, tmp_path), {t["texto"]: t["afirma"] for t in _golden()["textos"]}
    _checker(bench, monkeypatch, lambda text: label[text], [])
    go = ["--revisor", "--i-have-spend-authorization", "--out", str(tmp_path / "d")]
    assert bench.main(go) == 0
    assert bench.measured(purse, "revisor") == purse.spent / 51 > 0
    _main(bench, monkeypatch, tmp_path, lambda la, t: "x", gate=False)
    booked = json.loads((tmp_path / "salida" / "capas" / "report.json").read_text("utf-8"))
    assert float(bench.measured(purse, "capas")) == pytest.approx(booked["spent_usd"] / 30)


def test_a_run_checks_first_and_writes_pieces_only_if_it_passed(
    bench: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    label = {t["texto"]: t["afirma"] for t in _golden()["textos"]}
    order: list[str] = []
    reads: dict[str, list[str]] = {}

    def go(*args: str) -> int:
        """`_main` with both: the pieces are fake and the checker reads what `reads` says."""
        with monkeypatch.context() as patch:
            piece = lambda layer, request, meter, **call: order.append("pieza") or _row(meter)  # noqa: E731
            patch.setattr(bench, "photo_problems", lambda folder, cases: [])
            _checker(bench, patch, lambda text: reads.get(text, []), order)
            patch.setattr(bench, "run_piece", piece)
            return bench.main(["--i-have-spend-authorization", *args])

    def _row(meter: Any) -> dict[str, Any]:
        meter.settle_turn("m", meter.fit_turn("claude-haiku-5-5", 1_000, 1_000)[1], None)
        row = {"chosen": "x", "valid": True, "fallback": None, "error": None, "price": True}
        text = {"slot": "t", "text": "Un texto", "ideal": 20, "maximum": 30}
        cost = float(meter.spent_usd)
        return {**row, "seconds": 1.0, "repairs": 0, "cost_usd": cost, "texts": [text]}

    bad, good = ("--out", str(tmp_path / "mal")), ("--out", str(tmp_path / "bien"))
    assert go(*bad) == 1 and len(order) == 51 and "pieza" not in order  # it failed: no pieces
    assert not (tmp_path / "mal" / "capas").exists()
    order.clear()
    reads = label
    assert go(*good) == 0
    assert order[:51] == [t["texto"] for t in _golden()["textos"] if t["split"] == "dev"]
    assert order[51:] == ["pieza"] * 30
    order.clear()
    assert go("--out", str(tmp_path / "otra")) == 0  # what passed is not paid for again
    assert order == ["pieza"] * 30

    _pass(bench, ("capas", "dev"))
    order.clear()
    reads = {}
    assert go("--split", "test", *good) == 2 and order == []  # a folder is of one split
    test = ("--split", "test", "--out", str(tmp_path / "test"))
    assert go(*test) == 1 and len(order) == 86  # nor on test: the pieces' texts are still unseen
    assert [n["mide"] for n in _purse(bench, tmp_path).notes("test")] == ["revisor"]
    assert go(*test) == 2 == go(*test, "--continuar") and len(order) == 86


@pytest.mark.parametrize("measures", ["revisor", "capas"])
def test_a_test_the_cap_cuts_is_incomplete_and_only_goes_on(
    bench: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    measures: str,
) -> None:
    """What the calls really cost is far over what dev said, so the cap stops the test halfway."""
    label = {t["texto"]: t["afirma"] for t in _golden()["textos"]}
    asked: list[str] = []
    total = 86 if measures == "revisor" else 62
    purse, folder = _purse(bench, tmp_path, str(bench.TOTAL_USD)), tmp_path / "salida"

    def go(*args: str) -> int:
        if measures == "revisor":
            _checker(bench, monkeypatch, lambda text: label[text], asked)
            go_ = ["--revisor", "--split", "test", "--i-have-spend-authorization"]
            return bench.main([*go_, "--out", str(folder), *args])
        answer = lambda layer, topic: asked.append(topic) or "x"  # noqa: E731
        return _main(bench, monkeypatch, tmp_path, answer, "--split", "test", *args, gate=False)[0]

    _pass(bench, ("revisor", "dev"), ("capas", "dev"))
    if measures == "capas":
        _pass(bench, ("revisor", "test"))
    for which in PRICES:
        _priced(bench, which, "0.0000001")
    monkeypatch.setattr(bench, "TODAY_USD", Decimal("0.0000001"))
    purse.write("a", bench.TOTAL_USD - Decimal("0.005" if measures == "revisor" else "0.065"), "x")
    assert go() == 1
    assert 0 < len(asked) < total and purse.spent <= bench.TOTAL_USD
    assert "INCOMPLETE" in capsys.readouterr().out
    report = json.loads((folder / measures / "report.json").read_text("utf-8"))
    assert report["complete"] is False
    assert not {"verdict", "missed", "layers"} & set(report)  # it says nothing of a part
    free = "--repuntuar" if measures == "revisor" else "--veredicto"
    assert bench.main([free, "--split", "test", "--out", str(folder)]) in (1, 2)
    printed = capsys.readouterr().out
    assert "NO DECIDE" in printed and "missed" not in printed
    given = [n for n in purse.notes("veredicto") if (n["mide"], n["split"]) == (measures, "test")]
    assert given == []

    rows = (folder / measures / "results.jsonl").read_text("utf-8").splitlines()
    good, before = [r for r in map(json.loads, rows) if not r["error"]], len(asked)
    assert len(rows) < total  # it stopped at the cut
    price = Decimal("0.01")  # someone decided another cap: enough for the rest, not for all of it
    _priced(bench, measures, str(price))
    need = (total - Decimal(len(good)) / 2) * price * bench.MARGIN
    purse.write("a", Decimal(0), "x")
    purse.write("a", purse.left - need, "x")
    assert go() == 2 and len(asked) == before  # never without saying so
    assert "--continuar" in capsys.readouterr().out
    assert go("--continuar") == 0
    assert len(asked) == before + total - len(good)  # only what was missing
    rows = (folder / measures / "results.jsonl").read_text("utf-8").splitlines()
    assert [json.loads(r) for r in rows][: len(good)] == good and len(rows) == total


KILLED = """
import json, os, signal, sys
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from qualify_api import claude_tools
from qualify_api.evals import ledger

ledger.LEDGERS = Path(sys.argv[2])
sys.path.insert(0, sys.argv[1])
import run

asked = Path(sys.argv[4])


def create(**kwargs):
    with asked.open("a") as handle:
        handle.write("x\\n")
    if len(asked.read_text().splitlines()) == int(sys.argv[5]):
        if sys.argv[6] == "kill":
            os.kill(os.getpid(), signal.SIGKILL)
        print("sent", flush=True)
        sys.stdin.read()
    sent = kwargs["messages"][0]["content"].split("<textos>")[1].split("</textos>")[0]
    text = json.loads(sent)["texto"]
    said = {t["texto"]: t["afirma"] for t in run.load_golden()["textos"]}[text]
    said = run.perfect_reading(text, said)
    name = run.style_check.CHECK_TOOL
    call = SimpleNamespace(type="tool_use", name=name, id="c", input={"texto": said})
    usage = SimpleNamespace(
        input_tokens=1000, output_tokens=100, cache_read_input_tokens=0,
        cache_creation_input_tokens=0, cache_creation=None,
    )
    model = "claude-haiku-5-5"
    return SimpleNamespace(
        content=[call], usage=usage, stop_reason="tool_use", model=model, id="m"
    )


client = SimpleNamespace(messages=SimpleNamespace(create=create))
run.one_try_client = lambda key: client
claude_tools.api_key_from_env = lambda: "k"
go = ["--revisor", "--split", "test", "--i-have-spend-authorization"]
raise SystemExit(run.main([*go, "--out", sys.argv[3], *sys.argv[7:]]))
"""


def _process(tmp_path: Path, stops_at: int, how: str, *args: str) -> subprocess.Popen[str]:
    script = tmp_path / "proceso.py"
    script.write_text(KILLED, "utf-8")
    folders = [EVAL, tmp_path / "libros", tmp_path / "salida", tmp_path / "pedidos"]
    return subprocess.Popen(
        [sys.executable, str(script), *map(str, folders), str(stops_at), how, *args],
        env={**os.environ, "PYTHONPATH": os.pathsep.join(p for p in sys.path if p)},
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )


def test_a_killed_test_keeps_its_reservation_and_only_goes_on(
    bench: ModuleType, tmp_path: Path
) -> None:
    """Real processes: one killed in the middle of its sixth request, then the rest."""
    _pass(bench, ("revisor", "dev"), ("capas", "dev"))
    purse, asked = _purse(bench, tmp_path, str(bench.TOTAL_USD)), tmp_path / "pedidos"
    before = purse.spent
    assert _process(tmp_path, 6, "kill").wait(60) == -9
    rows = (tmp_path / "salida" / "revisor" / "results.jsonl").read_text("utf-8").splitlines()
    assert len(rows) == 5
    paid = Decimal(str(sum(json.loads(r)["cost_usd"] for r in rows)))
    held = purse.spent - before - paid
    assert held > Decimal(str(json.loads(rows[0])["cost_usd"]))  # the sixth, at its worst
    plain = _process(
        tmp_path,
        0,
        "",
    )
    assert "--continuar" in plain.communicate(timeout=60)[0] and plain.returncode == 2
    assert len(asked.read_text().splitlines()) == 6  # nothing was sent
    rest = _process(tmp_path, 0, "", "--continuar")
    rest.communicate(timeout=60)
    assert len(asked.read_text().splitlines()) == 6 + 81  # and the five paid for, never again
    report = json.loads((tmp_path / "salida" / "revisor" / "report.json").read_text("utf-8"))
    assert report["complete"] and rest.returncode in (0, 1)


def test_two_processes_never_spend_at_once(bench: ModuleType, tmp_path: Path) -> None:
    _pass(bench, ("revisor", "dev"), ("capas", "dev"))
    first = _process(tmp_path, 1, "wait")
    assert first.stdout and any("sent" in line for line in first.stdout)  # its request is out
    asked = tmp_path / "pedidos"
    second = _process(tmp_path, 0, "", "--continuar")
    _, error = second.communicate(timeout=60)
    assert second.returncode == 1 and "another run is spending" in error
    assert len(asked.read_text().splitlines()) == 1
    first.kill()
    first.communicate(timeout=60)
    # dead, it still counts, and what it held is not there for the next one
    assert _purse(bench, tmp_path).spent > Decimal(PRICES["revisor"]) + Decimal(PRICES["capas"])


def test_no_check_costs_more_than_what_its_meter_lets_through(
    bench: ModuleType, tmp_path: Path
) -> None:
    """A check the meter refuses is the cap's doing, never its own limit."""

    def create(**kwargs: Any) -> Any:
        raise TimeoutError

    client = SimpleNamespace(messages=SimpleNamespace(create=create))
    rows: list[dict[str, Any]] = []
    golden = _golden()
    bench.run_checker(golden, golden["textos"], _purse(bench, tmp_path), client, rows.append)
    assert len(rows) == 137 and max(r["cost_usd"] for r in rows) < 0.002


@pytest.mark.parametrize(
    "bad", [{"afirma": ["not in it"]}, {"afirma": [""]}, {"afirma": [], "inventa": True}]
)
def test_labels_are_part_of_the_code_and_must_be_in_the_text(
    bench: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, bad: dict[str, Any]
) -> None:
    before = {m: bench.code_of(m) for m in ("revisor", "capas", "ideas")}
    golden = _golden()
    golden["textos"][0] |= bad
    path = tmp_path / "revisor.json"
    path.write_text(json.dumps(golden), "utf-8")
    with pytest.raises(SystemExit, match="T01"):
        bench.load_golden(path)
    monkeypatch.setattr(bench, "GOLDEN", path)
    assert all(bench.code_of(m) != code for m, code in before.items())


@pytest.mark.parametrize("name", ["style_units", "style_unit_labels"])
def test_no_old_result_is_reused_when_the_labels_code_changes(
    bench: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, name: str
) -> None:
    before = {m: bench.code_of(m) for m in ("revisor", "capas", "ideas")}
    module = getattr(bench, name)
    changed = tmp_path / f"{name}.py"
    changed.write_text(Path(str(module.__file__)).read_text("utf-8") + "\n# other\n", "utf-8")
    monkeypatch.setattr(module, "__file__", str(changed))
    assert all(bench.code_of(m) != code for m, code in before.items())


def test_the_labelled_ideas_are_a_part_of_their_own(
    bench: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert bench.main(["--etiquetas", "--only", "L01"]) == 2  # never a part of a part
    monkeypatch.setattr(bench, "photo_problems", lambda folder, cases: pytest.fail("a photo"))
    code, _ = _main(bench, monkeypatch, tmp_path, lambda la, t: "idea", "--etiquetas", gate=False)
    assert code == 1  # the checker goes first, and with no answer nothing else is written
    _pass(bench, ("revisor", "dev"))
    code, _ = _main(bench, monkeypatch, tmp_path, lambda la, t: "idea", "--etiquetas", gate=False)
    out = tmp_path / "salida" / "ideas"
    report = json.loads((out / "report.json").read_text("utf-8"))
    assert code == 0 and report["complete"] and report["layers"]["estilo"]["pieces"] == 31
    assert len(report["etiquetas"]["sin_etiquetas"]) == 31  # the fake layer gives none
    sheet = _csv(out / "lectura" / "lectura.csv")
    assert len(sheet) == 31 and {line["orden_impresa"] for line in sheet} == {""}
    capsys.readouterr()
    verdict = ["--etiquetas", "--veredicto", "--out", str(tmp_path / "salida")]
    assert bench.main(verdict) == 1 and "NO DECIDE" in capsys.readouterr().out
    text = (out / "lectura" / "lectura.csv").read_text("utf-8").replace(",,\n", ",0,0\n")
    (out / "lectura" / "lectura.csv").write_text(text.replace(",,\r\n", ",0,0\r\n"), "utf-8")
    # none of its pieces says the warnings whole
    assert bench.main(verdict) == 1 and "missing" in capsys.readouterr().out
    purse = _purse(bench, tmp_path)
    assert purse.notes("veredicto")[-1]["mide"] == "ideas"
    assert bench.measured(purse, "ideas") and not bench.passed(purse, "ideas", "dev")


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


def _answered(request: httpx2.Request) -> httpx2.Response:
    """Both models call every sentence of the owner's their customer's; the writer says «Hoy»."""
    asked = json.loads(request.content)
    tool, usage = asked["tools"][0], {"input_tokens": 1000, "output_tokens": 100}
    answer = _labelled(asked, _label())
    if tool["name"] == style_layer.STYLE_TOOL:
        recipe = tool["input_schema"]["properties"]["pieza"]["anyOf"][0]["properties"]
        piece: dict[str, Any] = {"receta": recipe["receta"]["const"]}
        for slot in recipe.keys() - {"receta"}:
            two = recipe[slot]["type"] == "object"
            lines = dict.fromkeys(recipe[slot].get("properties", ()), "")
            piece[slot] = lines | {"linea_1": "Hoy"} if two and "linea_1" in lines else ""
        answer |= {"pieza": piece}
    else:
        said = asked["messages"][0]["content"].split("<textos>\n")[1].split("\n</textos>")[0]
        answer |= {k: [{"frase": t, "tipo": "invitacion"}] for k, t in json.loads(said).items()}
    use = {"type": "tool_use", "id": "t", "name": tool["name"], "input": answer}
    row = {"id": "m", "type": "message", "role": "assistant", "model": asked["model"]}
    row |= {"content": [use], "stop_reason": "tool_use", "stop_sequence": None, "usage": usage}
    return httpx2.Response(200, json=row)


def test_the_ideas_are_scored_again_with_the_answers_already_paid_for(
    bench: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    http = httpx2.Client(transport=httpx2.MockTransport(_answered))
    paid = anthropic.Anthropic(api_key="secret-key", http_client=http)
    monkeypatch.setattr(claude_tools, "default_client", lambda key: paid)
    monkeypatch.setenv(claude_tools.API_KEY_ENV, "secret-key")
    purse, out = _purse(bench, tmp_path), tmp_path / "d"
    _pass(bench, ("revisor", "dev"))
    monkeypatch.setattr(bench, "TOTAL_USD", Decimal(9))
    go = ["--etiquetas", "--out", str(out)]
    assert bench.main([*go, "--repuntuar"]) == 2  # nothing to score
    assert bench.main([*go, "--i-have-spend-authorization"]) == 0
    raw = (out / "crudo.jsonl").read_text("utf-8")
    assert "secret-key" not in raw and raw.count("\n") >= 31

    spent, folder = purse.spent, {p: p.read_bytes() for p in out.rglob("*") if p.is_file()}
    monkeypatch.setattr(claude_tools, "default_client", pytest.fail)  # from here on, free
    capsys.readouterr()
    assert bench.main([*go, "--repuntuar"]) == 0
    said = capsys.readouterr().out
    assert "pieces that change: none" in said and "without an answer paid for: none" in said
    assert purse.spent == spent and all(p.read_bytes() == was for p, was in folder.items())
    (now,) = out.glob("repuntuado-*")
    report = json.loads((now / "ideas" / "report.json").read_text("utf-8"))
    assert report["complete"] and report["pagado_con"] == bench.code_of("ideas")
    assert bench.main([*go, "--repuntuar", "--split", "test"]) == 2

    # another code: its verdict is of that code, and the price still that of the answers
    code = bench.code_of
    price = bench.measured(purse, "ideas")
    monkeypatch.setattr(bench, "code_of", lambda measures: f"new-{measures}")
    assert bench.main([*go, "--repuntuar"]) == 0
    assert bench.measured(purse, "ideas") is None
    monkeypatch.setattr(bench.ideas, "verdict", lambda *a: ("PASA", []))
    again = ["--etiquetas", "--veredicto", "--out", str(out / "repuntuado-new-ideas")]
    assert bench.main(again) == 0 and bench.passed(purse, "ideas", "dev")
    assert bench.measured(purse, "ideas") == price and code("ideas") != "new-ideas"

    # a request that nobody paid for: that idea has no answer, and the run is not complete
    lines = raw.splitlines()
    (out / "crudo.jsonl").write_text("\n".join(lines[1:]) + "\n", "utf-8")
    monkeypatch.setattr(bench, "code_of", lambda measures: f"newer-{measures}")
    assert bench.main([*go, "--repuntuar"]) == 1
    assert "without an answer paid for: L05;" in capsys.readouterr().out

    # and only that one is paid for, in the new folder
    asked: list[Any] = []

    def once(request: httpx2.Request) -> httpx2.Response:
        asked.append(request)
        return _answered(request)

    one = httpx2.Client(transport=httpx2.MockTransport(once))
    client = anthropic.Anthropic(api_key="secret-key", http_client=one)
    monkeypatch.setattr(claude_tools, "default_client", lambda key: client)
    _pass(bench, ("revisor", "dev"))
    newer = out / "repuntuado-newer-ideas"
    pay = ["--etiquetas", "--out", str(newer), "--i-have-spend-authorization"]
    assert bench.main(pay) == 0 and 1 <= len(asked) <= 4
    report = json.loads((newer / "ideas" / "report.json").read_text("utf-8"))
    assert report["complete"] and report["rows"] == 31 and report["pagado_con"]


def test_today_s_writer_is_asked_only_for_what_ended_on_its_design(
    bench: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """README, decision 54."""
    asked: list[dict[str, Any]] = []

    def answered(request: httpx2.Request) -> httpx2.Response:
        body = json.loads(request.content)
        if body["tools"][0]["name"] != today_layer.LAYER_TOOL:
            return _answered(request)
        asked.append(body)
        slide = {"position": 0, "layout_id": "band", "anchor": "bottom", "accent_word": -1}
        slide |= {"foto": {"subject_box": [0.3, 0.3, 0.7, 0.7], "logo_in_photo": False}}
        slide["foto"]["base_has_invented_text"] = False
        slide |= {"container_color": "surface", "title": "Un rato", "subtitle": "Pasa hoy"}
        slide |= {"call_phrase": "", "info_blocks": [], "price_product_id": ""}
        slide |= {"highlight_kind": "none", "highlight_icon_id": "none", "highlight_word": ""}
        use = {
            "type": "tool_use",
            "id": "t",
            "name": today_layer.LAYER_TOOL,
            "input": {"slides": [slide]},
        }
        row = {"id": "m", "type": "message", "role": "assistant", "model": body["model"]}
        row |= {"content": [use], "stop_reason": "tool_use", "stop_sequence": None}
        row["usage"] = {"input_tokens": 1000, "output_tokens": 100}
        return httpx2.Response(200, json=row)

    http = httpx2.Client(transport=httpx2.MockTransport(answered))
    paid = anthropic.Anthropic(api_key="secret-key", http_client=http)
    monkeypatch.setattr(claude_tools, "default_client", lambda key: paid)
    monkeypatch.setenv(claude_tools.API_KEY_ENV, "secret-key")
    monkeypatch.setattr(bench, "TOTAL_USD", Decimal(9))
    purse, out = _purse(bench, tmp_path), tmp_path / "d"
    _pass(bench, ("revisor", "dev"))
    go = ["--etiquetas", "--out", str(out)]
    assert bench.main([*go, "--hoy"]) == 2 == bench.main(["--hoy", "--out", str(out)])
    assert bench.main([*go, "--i-have-spend-authorization"]) == 0 and not asked
    text = (out / "ideas" / "results.jsonl").read_text("utf-8")
    want = bench.ideas.asked_today([json.loads(line) for line in text.splitlines()])
    spent = purse.spent
    assert bench.main([*go, "--hoy"]) == 0 and not asked and purse.spent == spent  # its price
    assert "Quote only" in capsys.readouterr().out
    assert bench.main([*go, "--hoy", "--i-have-spend-authorization"]) == 0
    assert len(asked) == len(want) >= 4 and purse.spent > spent
    assert len(purse.booked("hoy dev ")) == len(want)
    # as production asks it: over an image
    assert all(any(b["type"] == "image" for b in a["messages"][0]["content"]) for a in asked)
    pieces = bench.ideas.todays(out / "ideas")
    assert list(pieces) == want
    assert all([t["text"] for t in p["texts"]] == ["Un rato", "Pasa hoy"] for p in pieces.values())
    assert {p["generica"] for p in pieces.values()} == {today_layer.LAYER_PROMPT_VERSION}

    # nothing is paid for twice, and scoring again has its answers too
    spent = purse.spent
    monkeypatch.setattr(claude_tools, "default_client", pytest.fail)
    assert bench.main([*go, "--hoy", "--i-have-spend-authorization"]) == 0
    assert bench.main([*go, "--repuntuar"]) == 0 and purse.spent == spent
    assert "was not asked yet (--hoy): none" in capsys.readouterr().out


def test_the_new_ideas_are_paid_apart_and_judged_as_dev_is(
    bench: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """README, decision 56."""
    sent: list[str] = []

    def answered(request: httpx2.Request) -> httpx2.Response:
        sent.append(json.loads(request.content)["tools"][0]["name"])
        return _answered(request)

    http = httpx2.Client(transport=httpx2.MockTransport(answered))
    paid = anthropic.Anthropic(api_key="secret-key", http_client=http)
    monkeypatch.setattr(claude_tools, "default_client", lambda key: paid)
    monkeypatch.setenv(claude_tools.API_KEY_ENV, "secret-key")
    purse, out = _purse(bench, tmp_path), tmp_path / "n"
    new = ["--split", "nuevas", "--out", str(out)]
    go = ["--etiquetas", *new, "--i-have-spend-authorization"]
    assert bench.main(new) == 2 == bench.main(["--etiquetas", "--repuntuar", *new])
    assert bench.main(go) == 2 and not sent  # the checker first
    assert "revisor dev has not passed" in capsys.readouterr().out
    _pass(bench, ("revisor", "dev"))
    assert bench.main(["--etiquetas", *new]) == 0 and not sent
    assert "nuevas: 0 texts to check, then 10 pieces" in capsys.readouterr().out
    assert bench.main(go) == 0 and set(sent) == {style_layer.STYLE_TOOL, style_check.CHECK_TOOL}
    assert not (out / "revisor").exists() and purse.notes("test") == []
    rows = (out / "ideas" / "results.jsonl").read_text("utf-8").splitlines()
    assert sorted(json.loads(r)["id"] for r in rows) == [f"Q{n:02}" for n in range(1, 11)]
    assert len(purse.booked("ideas nuevas ")) == 10 and not purse.booked("ideas dev ")

    monkeypatch.setattr(bench.ideas, "verdict", lambda out, cases, split: (split, []))
    monkeypatch.setattr(bench.ideas, "opens_test", lambda out, split: split == "nuevas")
    assert bench.main(["--etiquetas", "--veredicto", *new]) == 1
    note = purse.notes("veredicto")[-1]
    assert (note["split"], note["abre_test"]) == ("nuevas", "si") == (note["veredicto"], "si")
    assert bench._opens(purse, "ideas", "nuevas") and not bench._opens(purse, "ideas", "dev")


def test_an_answer_already_paid_for_costs_nothing_again(bench: ModuleType, tmp_path: Path) -> None:
    sent: list[Any] = []

    def answered(request: httpx2.Request) -> httpx2.Response:
        sent.append(request)
        row = {"id": "m", "type": "message", "role": "assistant", "model": "x", "content": []}
        row |= {"stop_reason": "end_turn", "stop_sequence": None}
        return httpx2.Response(200, json=row | {"usage": {"input_tokens": 5, "output_tokens": 7}})

    raw = tmp_path / "crudo.jsonl"

    def ask(text: str) -> int:
        http = httpx2.Client(transport=httpx2.MockTransport(answered))
        client = anthropic.Anthropic(api_key="k", http_client=http)
        client = bench.crudo.kept(bench.crudo.resumed(client, raw), raw)
        said = [{"role": "user", "content": text}]
        return client.messages.create(model="x", max_tokens=9, messages=said).usage.output_tokens

    assert (ask("a"), ask("a"), ask("b")) == (7, 0, 7)
    assert len(sent) == 2 == len(raw.read_text("utf-8").splitlines())


def test_dev_opens_test_when_only_a2_failed(bench: ModuleType, tmp_path: Path) -> None:
    """README, decision 43: its verdict stays NO PASA."""
    purse = _purse(bench, tmp_path)
    _pass(bench, ("revisor", "dev"), ("capas", "dev"))
    ask = lambda: bench.refusal(purse, "revisor", "test", ["x"], tmp_path / "t")  # noqa: E731
    failed = bench._versions("ideas", "dev") | {"veredicto": "NO PASA"}
    assert ask() is None
    for opens, blocked in (("no", True), ("si", False)):
        purse.note("veredicto", failed | {"abre_test": opens})
        assert not bench.passed(purse, "ideas", "dev") and bool(ask()) is blocked
    purse.note("veredicto", failed | {"abre_test": "si", "codigo": "older"})
    purse.note("veredicto", failed)
    assert "ideas dev has not passed" in ask()
    # only the ideas: a failed dev of the pieces opens nothing
    _pass(bench, ("ideas", "dev"))
    pieces = bench._versions("capas", "dev") | {"veredicto": "NO PASA", "abre_test": "si"}
    purse.note("veredicto", pieces)
    assert "capas dev has not passed" in ask()


def _missing(*texts: str, fits: bool = True) -> list[dict[str, Any]]:
    return [{"text": text, "fits": fits} for text in texts]


def test_several_sentences_left_out_are_read_one_by_one(bench: ModuleType) -> None:
    """README, decision 50, with the function of the product."""
    told, read = bench.ideas.is_told, bench.notices_one_by_one
    three = ["Aceptamos tarjetas.", "Cerramos los domingos.", "Hay parqueadero."]
    found = read(_missing(*three))
    assert "3 frases" in found[0] and all(told(text, found) for text in three)
    assert not told(three[1], found[:1])  # only once the first one is added
    assert read([]) == [] and len(read(_missing(three[0]))) == 1
    # one that is cut hides its fact, and the owner still gets to the next one
    long = "Aceptamos " + "tarjetas y " * 20 + "efectivo."
    found = read(_missing(long, three[1]))
    assert not told(long, found) and told(three[1], found)
    # a sentence in lines has a notice of its own, beside the other one
    lines = "Hoy no\nabrimos"
    found = read(_missing(three[0], lines))
    assert told(three[0], found) and told(lines, found)
    # those of another box, and those that one model calls a warning and the other a note of ours
    doubt = [{"text": f"Nota {n} nuestra.", "fits": False, "perhaps": True} for n in "abc"]
    warns = [{"text": "Quema la piel.", "fits": False, "warning": True}]
    for more in (doubt[:1], doubt[:2], doubt):
        found = read([*warns, *more, *_missing(*three)])
        assert "Tampoco pusimos en la imagen 3 frases más" in " ".join(found)
        left = [*three, *(one["text"] for one in (*warns, *more))]
        assert all(told(text, found) for text in left), found


@pytest.mark.parametrize(
    ("first", "reached"),
    [
        ("No pusimos 2 frases. La primera: «{}».", True),
        ("No pusimos esta frase: «{}», y una más.", True),
        ("No pusimos esta frase: «{}». Falta otra frase.", True),
        ("No pusimos esta frase: «{}». Edítala o pide otra versión.", False),
        ("No pusimos esta frase: «{}».", False),
        ("No caben todas las frases. Falta: «{}».", False),
        ("No pusimos 3 frases. La primera: «{}».", False),
        ("No pusimos esta frase: «{}», y 2 más.", False),
    ],
)
def test_the_first_notice_says_how_many_are_missing(
    bench: ModuleType, monkeypatch: pytest.MonkeyPatch, first: str, reached: bool
) -> None:
    both = ["Son 2 sedes.", "Cerramos los domingos."]  # a figure of the sentence is not the number

    def notices(_media: Any, caption: Any) -> tuple[str, ...]:
        left = [text for text in both if text not in caption[0]]
        said = first if len(left) == 2 else "No pusimos esto: «{}»."
        return (said.format(left[0].removesuffix(".")),) if left else ()

    monkeypatch.setattr(bench.style_notices, "left_out_notices", notices)
    found = bench.notices_one_by_one(_missing(*both))
    assert bench.ideas.is_told(both[0], found)
    assert bench.ideas.is_told(both[1], found) is reached


@pytest.mark.parametrize(
    "asked",
    [  # the wording asked of the product for decision 50
        "En este diseño no caben {n} frases que escribiste. La primera: «Hay 5 mesas».",
        "No pusimos en la imagen {n} frases tuyas. La primera: «Hay 5 mesas».",
        "No pusimos en la imagen {n} frases que escribiste. La primera: «Hay 5 mesas».",
        "A la imagen le faltan {n} advertencias de tu producto. La primera: «Hay 5 mesas».",
    ],
)
def test_the_number_is_read_in_every_wording(bench: ModuleType, asked: str) -> None:
    for n in (2, 3, 12):
        assert bench._how_many(asked.format(n=n)) == n


def test_all_the_warnings_share_a_box_and_a_count(
    bench: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    layer, told = bench.style_layer, bench.ideas.is_told
    typed = _missing("Aceptamos tarjetas.", "Cerramos los domingos.", "No lo uses mojado.")
    typed[2]["warning"] = True
    monkeypatch.setattr(layer, "left_out", lambda *_: typed)
    warnings = ["Contiene leche.", "Contiene nuez."]
    monkeypatch.setattr(layer, "product_warnings_left_out", lambda *_: warnings)
    monkeypatch.setattr(layer, "product_doubts_left_out", lambda *_: [])
    piece = SimpleNamespace(recipe="idea", content={}, labels={}, why_dropped={})
    found = bench.read_notices(None, piece, {})
    assert "3 advertencias" in found[0] and "No lo uses mojado" in found[0]  # the owner's, first
    assert all(told(text, found) for text in [*(one["text"] for one in typed), *warnings])
    # the same sentence typed and in the description is one
    monkeypatch.setattr(layer, "product_warnings_left_out", lambda *_: [typed[2]["text"]])
    found = bench.read_notices(None, piece, {})
    assert all(told(one["text"], found) for one in typed)


def test_on_the_generic_design_the_warnings_are_read_beside_the_reason(bench: ModuleType) -> None:
    styles = bench.load_styles(bench.HERE / "styles.json")
    idea = next(i for i in bench.ideas.load_ideas("dev") if i["id"] == "L30")
    request = bench.style_request(bench.ideas.as_case(idea), styles, None)
    said, reason = bench.ideas.text_of(idea), bench.style_layer.WARNING_LEFT_OUT
    kind = {"tipo": "advertencia", "depende": False, "palabras": ""}
    units = bench.style_layer._units(request)
    labels = {"units": [bench.style_layer._digest(u) for u in units]}
    labels |= {"writer": [[{**kind, "usa": True}] * len(units)], "reader": [kind] * len(units)}
    found = bench.generic_notice(reason, request, labels)
    assert found.startswith(bench.generic_notice(reason)[:40]) and bench.ideas.is_told(
        said, [found]
    )
    # one that no model read is told too: it may warn
    assert "No pudimos revisar" in bench.generic_notice(reason, request, {})


def test_a_notice_that_quotes_them_all_counts_them_all(
    bench: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    """«Revisa que la imagen diga completo esto: «…», «…»» does not say how many they are, and the
    owner still gets to the second one of the other box."""
    asked, others = ["Hay pan.", "Hay café."], ["Hay té.", "Hay jugo."]

    def notices(_media: Any, caption: Any) -> tuple[str, ...]:
        all_ = [f"«{t.removesuffix('.')}»" for t in asked if t not in caption[0]]
        left = [t.removesuffix(".") for t in others if t not in caption[0]]
        first = [f"Revisa que la imagen diga completo esto: {', '.join(all_)}."] if all_ else []
        many = "2 frases. La primera" if len(left) == 2 else "esto"
        return (*first, *([f"No pusimos {many}: «{left[0]}»."] if left else []))

    monkeypatch.setattr(bench.style_notices, "left_out_notices", notices)
    found = bench.notices_one_by_one(_missing(*asked, *others))
    assert all(bench.ideas.is_told(text, found) for text in (*asked, *others))


def test_a_notice_that_the_owner_cannot_clear_stops_there(
    bench: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    again = ("No pusimos 2 frases. La primera: «Uno».",)
    monkeypatch.setattr(bench.style_notices, "left_out_notices", lambda *_: again)
    assert bench.notices_one_by_one(_missing("Uno", "Dos")) == list(again)
