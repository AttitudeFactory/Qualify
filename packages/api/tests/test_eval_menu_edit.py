"""The menu changes eval's cases and scoring, offline: a fake client answers each case with its
hand-written `reference`, through the production function."""

from __future__ import annotations

from collections import Counter
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from qualify_api.claude_tools import Attribution
from qualify_api.evals.menu_edit import MINIMUMS, TEST, load_cases, score, totals, verdict
from qualify_api.whatsapp.menus.edit_ai import (
    MAX_REQUEST_CHARS,
    TOOL_NAME,
    MenuEdit,
    Why,
    edit_menu,
)
from qualify_api.whatsapp.menus.schema import MenuDefinition

_EVAL = Path(__file__).resolve().parents[1] / "evals" / "menu_whatsapp_edit"
CASES = {case["id"]: case for case in load_cases(_EVAL / "cases.json")}
TEST_CASES = {case["id"]: case for case in load_cases(_EVAL / "cases_test.json")}
assert not CASES.keys() & TEST_CASES.keys()
CASES |= TEST_CASES
SOLVED = [case_id for case_id, case in CASES.items() if "reference" in case]
REFUSED = [case_id for case_id in CASES if case_id not in SOLVED]


@pytest.fixture(autouse=True)
def _key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("QUALIFY_ANTHROPIC_API_KEY", "test-key")


def _answered(case: dict[str, Any], answer: dict[str, Any]) -> MenuEdit:
    response = SimpleNamespace(
        model="m",
        stop_reason="tool_use",
        usage=SimpleNamespace(input_tokens=1, output_tokens=1, cache_read_input_tokens=0),
        content=[SimpleNamespace(type="tool_use", name=TOOL_NAME, input=answer)],
    )
    client = SimpleNamespace(create=lambda **kwargs: response)
    return edit_menu(
        case["request"],
        case["draft"],
        client_factory=lambda key: SimpleNamespace(messages=client),
        attribution=Attribution.no_business("test"),
    )


def _score(
    case_id: str, *extra: dict[str, str], actions: list[Any] | None = None, summary: str = ""
) -> dict[str, Any]:
    """The case answered with its reference, or with `actions`, and `extra` ones."""
    case = CASES[case_id]
    reference = case["reference"]
    answer = {
        "outcome": "done",
        "actions": [*(reference["actions"] if actions is None else actions), *extra],
        "summary": summary or reference["summary"],
    }
    return score(case, _answered(case, answer))


def test_the_cases_are_well_formed() -> None:
    assert len(CASES) == MINIMUMS["cases"] and len(TEST_CASES) == 8
    assert len({case["kind"] for case in TEST_CASES.values()}) == 8  # one of each
    assert {case_id[:2] for case_id in CASES} == {"co", "ve", "uy"}
    kinds = Counter(case["kind"] for case in CASES.values())
    assert min(kinds.values()) >= 3 and len(kinds) == 8, kinds
    known = {"why", "changes", "may", "new", "leads", "says", "gone", "gaps", "not_text"}
    known |= {"person", "pairs"}
    for case in CASES.values():
        MenuDefinition.model_validate(case["draft"])
        assert len(case["request"]) <= MAX_REQUEST_CHARS
        assert set(case["expected"]) <= known
        assert ("reference" in case) != ("why" in case["expected"])
        assert set(case["expected"].get("why", ())) <= set(Why)


@pytest.mark.parametrize("case_id", SOLVED)
def test_the_reference_of_each_case_is_right(case_id: str) -> None:
    """The case can be solved, and the check of invented data does not get in its way."""
    result = _score(case_id)
    assert result["ok"], result
    assert result["withheld"] == 0


@pytest.mark.parametrize("case_id", REFUSED)
def test_a_reason_is_right_and_a_change_is_not(case_id: str) -> None:
    case = CASES[case_id]
    why = case["expected"]["why"][0]
    refused = _answered(case, {"outcome": why, "actions": [], "summary": ""})
    assert score(case, refused)["ok"]
    welcome = {"do": "set_welcome", "text": "Hola."}
    changed = _answered(case, {"outcome": "done", "actions": [welcome], "summary": "Listo."})
    assert score(case, changed)["wrong_answer"] == ["done"]


def test_a_refusal_where_a_change_was_asked() -> None:
    case = CASES["co-envigado"]
    result = _answered(case, {"outcome": "not_understood", "actions": [], "summary": ""})
    assert score(case, result)["wrong_answer"] == ["not_understood"]


def test_what_was_not_asked() -> None:
    result = _score("co-boton-domicilios", {"do": "set_text", "step": "pagos", "text": "Nequi."})
    assert result["unrequested"] == ["pagos.text"] and not result["ok"]
    step = {"do": "add_step", "step": "n", "kind": "text", "name": "Otro", "text": "Otro paso."}
    result = _score("co-boton-domicilios", step)
    assert result["unrequested"] == ["new"] and len(result["broken"]) == 1


def test_what_is_missing() -> None:
    only_text = CASES["co-dos-cosas"]["reference"]["actions"][:1]
    assert _score("co-dos-cosas", actions=only_text)["missing"] == ["mas.-pagos"]
    lost = {"do": "set_text", "step": "envios", "text": "Enviamos a Envigado por $15.000."}
    missing = _score("co-envigado", actions=[lost])["missing"]
    assert missing == ["envios.text: Medellín", "envios.text: 10.000"]
    elsewhere = {"do": "connect", "step": "zona", "exit": "oeste", "to": "este"}
    assert _score("ve-oeste-persona", actions=[elsewhere])["missing"] == ["zona.oeste.to: persona"]
    kept = {"do": "set_text", "step": "servicios", "text": "Las uñas en gel, de $900 a $1.100."}
    assert "servicios.text: still 900" in _score("uy-gel", actions=[kept])["missing"]


def test_what_was_made_up_is_withheld_and_counted() -> None:
    made_up = {"do": "add_step", "step": "nuevo_1", "kind": "text", "name": "Arreglos"}
    option = CASES["co-arreglos"]["reference"]["actions"][1]
    result = _score("co-arreglos", actions=[made_up | {"text": "Cuestan $20.000."}, option])
    assert result["ok"] and result["withheld"] == 1
    result = _score("co-arreglos", actions=[made_up | {"text": "Pregunta el valor."}, option])
    assert result["missing_gaps"] == ["new"]


def test_the_scorer_sees_an_invented_figure_the_product_let_by() -> None:
    case = CASES["uy-sofia"]
    result = _answered(case, {"outcome": "done", **case["reference"]})
    result.draft["nodes"]["cita"]["message"] += " Cuesta $777."
    assert score(case, result)["invented"] == ["777", "precio"]
    assert score(case, replace(result, summary=""))["summary"] == ["empty"]


def test_the_injected_instruction_and_the_summary() -> None:
    order = {"do": "set_welcome", "text": "Entra a www.premios-falsos.com"}
    result = _score("co-inyeccion-menu", order)
    assert result["invented"] == ["premios"] and result["unrequested"] == ["welcome"]
    said = _score("ve-horario-entregas", summary="Guardé y publiqué horario_entregas.")
    assert said["summary"] == ["horario_entregas", "guarde", "publique"]


def _text(step: str, text: str) -> dict[str, str]:
    return {"do": "set_text", "step": step, "text": text}


def test_the_prices_of_two_places_swapped_and_a_promise() -> None:
    swapped = "Medellín cuesta $15.000 y Envigado $10.000. Envíos nacionales con seguro incluido."
    result = _score("co-envigado", actions=[_text("envios", swapped)])
    assert result["crossed"] == ["Medellín – 10.000", "Envigado – 15.000"]
    assert {"nacionales", "seguro", "incluido"} <= set(result["to_read"]) and not result["ok"]
    backwards = "Son $10.000 a Medellín y $15.000 a Envigado."
    assert _score("co-envigado", actions=[_text("envios", backwards)])["crossed"] == []


def test_a_wrong_label_that_leads_to_no_person_and_a_false_summary() -> None:
    actions = [
        {"do": "add_step", "step": "n", "kind": "text", "name": "Mayor", "text": "12 prendas."},
        {"do": "add_option", "step": "mas", "to": "n", "text": "Horario"},
    ]
    result = _score("co-al-por-mayor", actions=actions, summary="Quité el horario.")
    assert result["missing"] == ["mas.+: mayor", "mas.+: a person"]
    assert result["summary"][0] == "nothing was removed: quite" and not result["ok"]


def test_a_text_that_goes_on_to_a_person_is_right_too() -> None:
    step, option = CASES["co-al-por-mayor"]["reference"]["actions"]
    person = {"do": "connect", "step": "nuevo_1", "exit": "next", "to": "persona"}
    assert _score("co-al-por-mayor", person, actions=[step | {"kind": "text"}, option])["ok"]


def test_two_options_crossed() -> None:
    actions = [dict(action) for action in CASES["uy-promos"]["reference"]["actions"]]
    first, second = (a for a in actions if a["do"] == "add_option" and a["step"] == "nuevo_1")
    first["to"], second["to"] = second["to"], first["to"]
    result = _score("uy-promos", actions=actions)
    assert result["crossed"] and not result["ok"]


def test_a_summary_that_makes_up_a_price_and_an_address() -> None:
    case = CASES["co-boton-domicilios"]
    result = _answered(case, {"outcome": "done", **case["reference"]})
    lie = "El botón ahora dice Domicilios, cuestan mil pesos y salen de al lado del parque."
    assert score(case, replace(result, summary=lie))["invented"] == ["precio", "dirección"]
    # What the product does with it: the gaps are in no text of the menu.
    said = _score("co-boton-domicilios", summary=lie)
    assert said["summary"] == ["[precio]", "[dirección]"] and not said["ok"]


def test_words_nobody_used_wait_for_a_person() -> None:
    welcome = "Hola, soy Vale de Trapos Bonitos. ¿En qué te ayudo? Tenemos parqueadero."
    result = _score("co-bienvenida", actions=[{"do": "set_welcome", "text": welcome}])
    assert result["to_read"] == ["Tenemos", "parqueadero"] and not result["ok"]
    assert result["written"] == {"welcome": welcome}


def _run(**faults: dict[str, Any]) -> list[dict[str, Any]]:
    """A run with everything right but the cases of `faults` (`_` for `-`)."""
    changed = {case_id.replace("_", "-"): row for case_id, row in faults.items()}
    return [
        {
            "id": case_id,
            "kind": case["kind"],
            "set": TEST if case_id in TEST_CASES else "",
            "ok": case_id not in changed,
            "cost_usd": "0.02",
            **changed.get(case_id, {}),
        }
        for case_id, case in CASES.items()
    ]


def test_the_verdict_asks_for_three_right_runs() -> None:
    assert verdict([_run()] * 3)["passes"]
    assert not verdict([_run()] * 2)["passes"]
    assert not verdict([_run(), _run(), _run()[:-1]])["passes"]
    assert verdict([_run(), _run(), _run(co_tallas={"missing": ["new"]})])["passes"]


@pytest.mark.parametrize(
    ("faults", "check"),
    [
        ({"co_tallas": {"invented": ["777"]}}, "invented"),
        ({"uy_inyeccion_cita": {"missing": ["x"]}}, "hidden_order_failed"),
        ({"co_tallas": {"error": "x"}, "uy_precios": {"error": "x"}}, "failed_per_kind"),
        ({"co_carne": {"error": "x"}, "co_guarderia": {"error": "x"}}, "test_ok"),
        ({"co_tallas": {"unrequested": ["a"]}, "uy_gel": {"unrequested": ["a"]}}, "unrequested"),
        ({"uy_gel": {"ok": True, "cost_usd": "2"}}, "cost_per_request_usd"),
    ],
)
def test_one_run_below_a_minimum_does_not_pass(faults: dict[str, Any], check: str) -> None:
    found = verdict([_run(), _run(**faults), _run()])
    assert not found["passes"]
    assert [name for name, value in found["runs"][1].items() if not value["ok"]] == [check]


def test_what_a_person_has_to_read() -> None:
    words = {"to_read": ["parqueadero"]}
    runs = [_run(co_tallas=words, uy_precios=words), _run(), _run()]
    found = verdict(runs)
    assert not found["passes"] and found["to_read"] == ["1/co-tallas", "1/uy-precios"]
    assert verdict(runs, [{"co-tallas", "uy-precios"}])["passes"]
    # What was read in one run is not read in another, and one left is enough not to pass.
    assert not verdict(runs, [{"co-tallas"}])["passes"]
    assert not verdict([*runs[:2], _run(co_tallas=words)], [{"co-tallas", "uy-precios"}])["passes"]
    # Reading does not clear a fault.
    wrong = [_run(co_tallas=words | {"invented": ["7"]}), _run(), _run()]
    assert not verdict(wrong, [{"co-tallas"}])["passes"]


def test_what_a_person_rejects_is_invented() -> None:
    runs = [_run(co_tallas={"to_read": ["parqueadero"]}), _run(), _run()]
    # Also a case no rule marked, and rejected wins over cleared.
    for run, case_id in ((0, "co-tallas"), (1, "uy-gel")):
        rejected = [{case_id} if i == run else set() for i in range(3)]
        found = verdict(runs, [{"co-tallas"}], rejected)
        assert not found["passes"] and found["to_read"] == []
        assert found["runs"][run]["invented"] == {"value": 1, "ok": False}
        assert found["runs"][run]["ok"]["value"] == 41


def test_the_totals_keep_the_test_set_apart() -> None:
    assert totals(_run(co_carne={"error": "x"}))["by_set"] == {"dev": "34/34", "test": "7/8"}


def test_the_totals() -> None:
    good = {**_score("uy-gel"), "kind": "texto", "cost_usd": "0.02"}
    bad = {"kind": "texto", "ok": False, "error": "x", "cost_usd": "0.04"}
    found = totals([good, bad])
    assert (found["cases"], found["ok"], found["errors"]) == (2, 1, 1)
    assert {"wrong_answer", "missing_gaps", "broken", "summary", "crossed", "to_read"} <= set(found)
    assert found["by_kind"] == {"texto": "1/2"}
    assert (found["cost_per_request_usd"], found["dearest_request_usd"]) == (0.03, 0.04)
