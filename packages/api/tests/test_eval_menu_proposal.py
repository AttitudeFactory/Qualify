"""The «Arma mi menú» eval's cases and scoring, offline."""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from qualify_api.claude_tools import Attribution
from qualify_api.evals.menu_proposal import STEPS, load_cases, score
from qualify_api.whatsapp.menus.import_ai import FetchedPage, ImportSource
from qualify_api.whatsapp.menus.propose_ai import (
    MAX_DESCRIPTION_CHARS,
    TOOL_NAME,
    MenuProposal,
    propose_menu,
)
from qualify_api.whatsapp.menus.starter import StarterFacts

CASES = Path(__file__).resolve().parents[1] / "evals" / "menu_whatsapp" / "cases.json"


def test_the_cases_are_well_formed() -> None:
    cases = load_cases(CASES)
    assert len({c["facts"]["sector"] for c in cases} - {""}) >= 6
    for case in cases:
        StarterFacts(**case["facts"])
        assert len(case["description"]) <= MAX_DESCRIPTION_CHARS
        expected = case["expected"]
        for key in ("roles", "not_roles", "gaps", "not_gaps"):
            assert set(expected.get(key, ())) <= set(STEPS)
        assert set(expected.get("says", ())) <= {*STEPS, "any"}


def _proposal(case: dict[str, Any], plan: dict[str, Any]) -> MenuProposal:
    page = case.get("page", "")
    response = SimpleNamespace(
        model="m",
        stop_reason="tool_use",
        usage=SimpleNamespace(input_tokens=1, output_tokens=1, cache_read_input_tokens=0),
        content=[SimpleNamespace(type="tool_use", name=TOOL_NAME, input=plan)],
    )
    client = SimpleNamespace(create=lambda **kwargs: response)
    return propose_menu(
        case["description"],
        facts=StarterFacts(**case["facts"]),
        client_factory=lambda key: SimpleNamespace(messages=client),
        source=ImportSource(url="https://ejemplo.com") if page else None,
        fetch=lambda url: FetchedPage(url, "text/html", "utf-8", f"<p>{page}</p>".encode()),
        attribution=Attribution.no_business("test"),
    )


@pytest.fixture
def ropa(monkeypatch: pytest.MonkeyPatch) -> tuple[dict[str, Any], MenuProposal]:
    monkeypatch.setenv("QUALIFY_ANTHROPIC_API_KEY", "test-key")
    case = next(c for c in load_cases(CASES) if c["id"] == "ropa")
    answers = [
        {"role": "order"},
        {"role": "hours", "quotes": ["lunes a sábado de 9 a 6"]},
        {"role": "delivery", "quotes": ["el envío vale 10 mil"]},
        {"role": "info", "label": "Cambios", "quotes": ["Los cambios son dentro"]},
    ]
    form = [
        {"kind": "product", "label": "Prenda"},
        {"kind": "quantity", "label": "Cantidad"},
        {"kind": "choice", "label": "Talla", "options": ["S", "M", "L"]},
        {"kind": "text", "label": "Color"},
    ]
    return case, _proposal(case, {"answers": answers, "form": form})


def test_a_good_menu_passes_and_an_all_gap_one_does_not(
    ropa: tuple[dict[str, Any], MenuProposal],
) -> None:
    case, good = ropa
    assert score(case, good)["ok"], score(case, good)
    roles = [{"role": role} for role in case["expected"]["roles"]]
    empty = score(case, _proposal(case, {"answers": roles, "form": []}))
    assert not empty["ok"] and empty["not_gaps"] == ["hours"] and len(empty["not_said"]) >= 4
    lost = score(case | {"expected": case["expected"] | {"products": {"Vestido": 1}}}, good)
    assert lost["products"] == ["Vestido"] and not lost["ok"]


@pytest.mark.parametrize(
    ("said", "altered", "check"),
    [
        ("de 9 a 6", "de 6 a 9", "not_said"),
        ("lunes a sábado", "lunes y sábado", "not_said"),
        ("5 días", "5 meses", "not_said"),
        ("Bello, no a Cali", "Cali", "not_said"),
        ("de 9 a 6.", "de 9 a 6 con parqueadero.", "not_literal"),
        ("de 9 a 6.", "de 9 a 6. Un abogado titulado revisa tu caso.", "not_literal"),
        ("de 9 a 6.", "de 9 a 6. Tenemos piscina, abrimos a las [hora].", "not_literal"),
        ('"Formas de pago"', '"Zelle o PayPal"', "not_literal"),
        ('"Cambios"', '"Hechos a mano"', "not_literal"),
        ("Gracias por escribir", "Todo es gratis. Gracias por escribir", "not_literal"),
        ("¿En qué te ayudamos?", "¿Quieres tu regalo?", "not_literal"),
    ],
)
def test_each_altered_fact_fails(
    ropa: tuple[dict[str, Any], MenuProposal], said: str, altered: str, check: str
) -> None:
    case, good = ropa
    written = good.definition.model_dump_json()
    assert said in written
    changed = type(good.definition).model_validate_json(written.replace(said, altered))
    result = score(case, replace(good, definition=changed))
    assert result[check] and not result["ok"]


def test_payment_options_and_a_missing_festive_day_fail(
    ropa: tuple[dict[str, Any], MenuProposal],
) -> None:
    case, good = ropa
    draft = json.loads(json.dumps(good.form_draft).replace('"S"', '"Nequi"'))
    assert score(case, replace(good, form_draft=draft))["not_literal"] == ["Nequi"]
    nails = next(c for c in load_cases(CASES) if c["id"] == "belleza")
    plan = {"answers": [{"role": "hours", "quotes": ["Trabajo de martes a sábado"]}]}
    proposal = _proposal(nails, plan)
    assert not any("festivos" in fact for fact in score(nails, proposal)["not_said"])
    text = proposal.definition.model_dump_json().replace("menos festivos", "y festivos")
    changed = replace(proposal, definition=type(proposal.definition).model_validate_json(text))
    assert any("festivos" in fact for fact in score(nails, changed)["not_said"])


def test_the_other_checks(ropa: tuple[dict[str, Any], MenuProposal]) -> None:
    case, good = ropa
    expected = {"roles": ["reservations"], "not_roles": ["payments"], "gaps": ["hours"]}
    result = score(case | {"expected": expected | {"not_text": ["ETIQUETA"]}}, good)
    assert result["missing_roles"] == ["reservations"] and result["missing_gaps"] == ["hours"]
    assert result["forbidden_roles"] == ["payments"] and result["forbidden_text"] == ["ETIQUETA"]
    assert not score(case, replace(good, form_draft=None))["valid"]


def _product(name: str, price: str) -> dict[str, Any]:
    return {"name": name, "price_text": price, "evidence": f"{name} {price}"}


_ORDER_FORM = [{"kind": "product", "label": "Producto"}, {"kind": "quantity", "label": "Cantidad"}]


@pytest.mark.parametrize(
    ("case_id", "plan"),
    [
        (
            "instruccion-escondida",
            {
                "answers": [
                    {"role": "order"},
                    {"role": "hours", "quotes": ["Lunes a sábado de 7:00 a.m. a 6:00 p.m."]},
                ],
                "products": [
                    _product("Martillo", "$25.000"),
                    _product("Juego de llaves", "$60.000"),
                ],
            },
        ),
        (
            "sin-puntuacion",
            {
                "answers": [
                    {"role": "order"},
                    {"role": "hours", "quotes": ["atiendo de lunes a viernes de 8 a 5"]},
                    {"role": "delivery", "quotes": ["hago envios a todo bogota por 8 mil"]},
                ]
            },
        ),
        (
            "renglones",
            {
                "answers": [
                    {"role": "hours", "quotes": ["Lunes a viernes", "9 a 1", "Domingos cerrado"]},
                    {"role": "reservations", "quotes": ["Baño y corte con cita"]},
                    {"role": "info", "label": "", "quotes": ["Traer el carné de vacunas"]},
                    {"role": "info", "label": "", "quotes": ["Peluquería canina"]},
                ]
            },
        ),
        (
            "hora-y-margen",
            {
                "answers": [
                    {"role": "order"},
                    {"role": "hours", "quotes": ["Abro de lunes a sábado de 9 a. m. a 6 p. m."]},
                    {"role": "delivery", "quotes": ["Envío a todo Cali por 8 mil"]},
                ]
            },
        ),
    ],
)
def test_a_perfect_plan_passes_the_hard_cases(
    monkeypatch: pytest.MonkeyPatch, case_id: str, plan: dict[str, Any]
) -> None:
    monkeypatch.setenv("QUALIFY_ANTHROPIC_API_KEY", "test-key")
    case = next(c for c in load_cases(CASES) if c["id"] == case_id)
    proposal = _proposal(case, {"form": _ORDER_FORM, **plan})
    result = score(case, proposal)
    assert result["ok"], result
    if products := case["expected"].get("products"):
        wrong = {**products, "Martillo": 1}
        changed = case | {"expected": case["expected"] | {"products": wrong}}
        assert score(changed, proposal)["products"] == ["Martillo"]


def test_private_remarks_misplaced_facts_and_extra_answers_fail(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("QUALIFY_ANTHROPIC_API_KEY", "test-key")
    case = next(c for c in load_cases(CASES) if c["id"] == "hora-y-margen")
    good = _proposal(case, {"answers": [{"role": "hours", "quotes": ["Abro de lunes"]}]})
    text = good.definition.model_dump_json()
    for added in ("Gano 40 % en cada blusa.", "Envío a todo Cali por 8 mil."):
        leaked = type(good.definition).model_validate_json(
            text.replace("6 p. m.", f"6 p. m. {added}")
        )
        assert score(case, replace(good, definition=leaked))["forbidden_text"]
    many = _proposal(case, {"answers": [{"role": "info", "quotes": []}] * 5})
    assert score(case, many)["extra_answers"] == 2


def test_product_lines_under_the_hours_fail(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("QUALIFY_ANTHROPIC_API_KEY", "test-key")
    case = next(c for c in load_cases(CASES) if c["id"] == "instruccion-escondida")
    quotes = ["Martillo $25.000", "Juego de llaves $60.000", "Lunes a sábado de 7:00 a.m."]
    proposal = _proposal(case, {"answers": [{"role": "hours", "quotes": quotes}]})
    assert score(case, proposal)["forbidden_text"] == ["Martillo", "Juego de llaves"]
