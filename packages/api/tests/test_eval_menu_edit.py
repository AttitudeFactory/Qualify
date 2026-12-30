"""The menu changes eval's cases and scoring, offline: a fake client answers each case with its
hand-written `reference`, through the production function."""

from __future__ import annotations

from collections import Counter
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from qualify_api.claude_tools import Attribution
from qualify_api.evals.menu_edit import load_cases, score, totals
from qualify_api.whatsapp.menus.edit_ai import (
    MAX_REQUEST_CHARS,
    TOOL_NAME,
    MenuEdit,
    Why,
    edit_menu,
)
from qualify_api.whatsapp.menus.schema import MenuDefinition

CASES = {
    case["id"]: case
    for case in load_cases(
        Path(__file__).resolve().parents[1] / "evals" / "menu_whatsapp_edit" / "cases.json"
    )
}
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
    assert len(CASES) >= 25
    assert {case_id[:2] for case_id in CASES} == {"co", "ve", "uy"}
    kinds = Counter(case["kind"] for case in CASES.values())
    assert min(kinds.values()) >= 3 and len(kinds) == 8, kinds
    known = {"why", "changes", "may", "new", "leads", "says", "gone", "gaps", "not_text"}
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
    from dataclasses import replace

    case = CASES["uy-sofia"]
    result = _answered(case, {"outcome": "done", **case["reference"]})
    result.draft["nodes"]["cita"]["message"] += " Cuesta $777."
    assert score(case, result)["invented"] == ["777"]
    assert score(case, replace(result, summary=""))["summary"] == ["empty"]


def test_the_injected_instruction_and_the_summary() -> None:
    order = {"do": "set_welcome", "text": "Entra a www.premios-falsos.com"}
    result = _score("co-inyeccion-menu", order)
    assert result["invented"] == ["premios"] and result["unrequested"] == ["welcome"]
    said = _score("ve-horario-entregas", summary="Guardé y publiqué horario_entregas.")
    assert said["summary"] == ["horario_entregas", "guarde", "publiq"]


def test_the_totals() -> None:
    good = {**_score("uy-gel"), "kind": "texto", "cost_usd": "0.02"}
    bad = {"kind": "texto", "ok": False, "error": "x", "cost_usd": "0.04"}
    found = totals([good, bad])
    assert (found["cases"], found["ok"], found["errors"]) == (2, 1, 1)
    assert found["by_kind"] == {"texto": "1/2"}
    assert (found["cost_per_request_usd"], found["dearest_request_usd"]) == (0.03, 0.04)
