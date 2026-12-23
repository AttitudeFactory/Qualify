"""`just wa-menu-report` (m-25389304): the pure report, offline."""

from __future__ import annotations

from typing import Any

import pytest

from qualify_api.whatsapp.menus.report import NumberFacts, build_report
from qualify_api.whatsapp.menus.starter import StarterFacts, build_starter_menu

_SUMMARY = {
    "kind": "order_summary",
    "body": "Total {total}",
    "confirm_next": "person",
    "add_more_next": "start",
    "cancel_next": "bye",
}
_PERSON = {"kind": "handoff", "message": "Te paso", "reason": "order"}
_FORM = {"kind": "flow", "body": "Pide aquí", "cta": "Pedir", "title": "Formulario"}


def _definition(nodes: dict[str, Any], **entry: Any) -> dict[str, Any]:
    return {"entry": entry, "nodes": nodes, "start_node": "start"}


def _buttons(*targets: str) -> dict[str, Any]:
    options = [{"id": t, "label": t, "next": t} for t in targets]
    return {"kind": "buttons", "body": "¿Qué hacemos?", "options": options}


def _text(title: str, next: str | None = None) -> dict[str, Any]:
    return {"kind": "text", "body": "SECRETO 0414-1234567", "title": title, "next": next}


# A food shop that takes the order inside the menu.
FOOD = _definition(
    {
        "start": {
            "kind": "products",
            "body": "Elige",
            "next_after_pick": "total",
        },
        "total": _SUMMARY,
        "person": _PERSON,
        "bye": _text("Pedido cancelado"),
    }
)
# A travel agency: a form behind a command, nothing else.
TRAVEL = _definition(
    {"start": _buttons("hours"), "hours": _text("Horario", "start"), "form": _FORM},
    commands=[{"name": "cotizar", "hint": "Pedir precio", "node": "form"}],
)
# A realtor: only information, one dead end and one step nobody reaches.
REALTOR = _definition(
    {"start": _buttons("where"), "where": _text("Ubicación"), "old": _text("Promo vieja")}
)


def _report(definition: Any, **facts: Any) -> str:
    facts.setdefault("menu_name", "Principal")
    facts.setdefault("version", 3)
    return "\n".join(build_report(definition, NumberFacts(**facts)).lines)


def test_order_by_menu_with_a_qr_missing() -> None:
    out = _report(FOOD, methods=((True, False), (False, False), (False, True)))
    assert "«Principal», versión 3" in out
    assert "Cómo pide un cliente: pedido por menú\n" in out
    assert "Respuestas que terminan la conversación: Pedido cancelado" in out
    assert (
        "Formas de pago activas: 3 (con QR: 1, sin QR: 2; al recibir y sin QR a propósito: 1)"
        in out
    )
    assert "Paso de pago después del pedido: sí" in out
    assert "Formulario de pedido publicado: no" in out
    assert "subir el QR de 1 forma de pago" in out


def test_order_by_form_through_a_command() -> None:
    out = _report(TRAVEL, form="en vivo", methods=((True, False),))
    assert "Cómo pide un cliente: formulario\n" in out
    assert "Formulario de pedido publicado: sí, en vivo" in out
    assert "Pasos a los que nadie llega: ninguno" in out
    assert "Paso de pago después del pedido: sí" in out
    assert out.endswith("No falta nada.")


@pytest.mark.parametrize(
    "facts",
    [
        {"paused": True},
        {"connected": False},
        {"methods": ()},
        {"form": None},
        {"form_has_products": False},
    ],
)
def test_the_form_asks_no_payment_when_it_cannot(facts: dict[str, Any]) -> None:
    base = {"form": "en vivo", "methods": ((True, False),)}
    assert "Paso de pago después del pedido: no" in _report(TRAVEL, **base | facts)


def test_both_ways_and_nothing_missing() -> None:
    both = _definition(
        {**FOOD["nodes"], "form": _FORM, "bye": _text("Adiós", "start")},
        keywords={"formulario": "form"},
    )
    out = _report(both, form="fijo", methods=((False, True),))
    assert "Cómo pide un cliente: pedido por menú y formulario" in out
    assert out.endswith("No falta nada.")


def test_no_way_to_order_dead_ends_and_unreachable_steps() -> None:
    out = _report(REALTOR)
    assert "Cómo pide un cliente: no puede pedir" in out
    assert "Respuestas que terminan la conversación: Ubicación" in out
    assert "Pasos a los que nadie llega: Promo vieja" in out
    assert "agregar en el menú una forma de pedir" in out
    assert "agregar una forma de pago" in out


def test_paused_menu_and_number_without_business() -> None:
    out = _report(FOOD, paused=True, has_business=False)
    assert "(en pausa)" in out
    assert "Paso de pago después del pedido: no" in out
    assert "quitar la pausa del menú" in out
    assert "asignar un negocio al número" in out


def test_no_published_menu() -> None:
    out = _report(None, menu_name=None)
    assert "Menú publicado: no" in out
    assert "Falta publicar un menú" in out


def test_message_texts_never_appear() -> None:
    for definition in (FOOD, TRAVEL, REALTOR):
        out = _report(definition)
        assert "SECRETO" not in out and "0414" not in out and "¿Qué hacemos?" not in out


def test_an_unreadable_definition_is_reported_without_quoting_it() -> None:
    broken = {"nodes": {"start": {"kind": "old", "body": "SECRETO"}}, "start_node": "start"}
    report = build_report(broken, NumberFacts(menu_name="Principal", version=1))
    out = "\n".join(report.lines)
    assert report.unreadable
    assert "No se pudo leer" in out and "revisar el menú publicado" in out
    assert "SECRETO" not in out


def test_a_disconnected_number_is_never_complete() -> None:
    out = _report(TRAVEL, form="fijo", methods=((True, False),), connected=False)
    assert "Número conectado: no" in out
    assert out.endswith("Falta volver a conectar el número.")


def test_answers_that_end_the_conversation_are_not_missing() -> None:
    out = _report(FOOD, form="fijo", methods=((True, False),))
    assert "Respuestas que terminan la conversación: Pedido cancelado" in out
    assert out.endswith("Falta poner el formulario de pedido en el menú.")


def test_order_by_menu_needs_products_on_sale() -> None:
    out = _report(FOOD, methods=((True, False),), products_on_sale=False)
    assert "Cómo pide un cliente: no puede pedir: no hay productos a la venta" in out
    assert "Paso de pago después del pedido: no" in out
    assert "poner productos a la venta" in out


def test_order_by_menu_needs_a_products_step() -> None:
    nodes = {"start": _buttons("total"), "total": _SUMMARY, "person": _PERSON}
    nodes["bye"] = _text("Adiós")
    nodes["total"] = {**_SUMMARY, "add_more_next": "start"}
    out = _report(_definition(nodes), methods=((True, False),))
    assert "Cómo pide un cliente: no puede pedir\n" in out
    assert "Paso de pago después del pedido: no" in out


def test_a_form_step_without_a_sendable_form_is_not_a_way() -> None:
    out = _report(TRAVEL)
    assert "Cómo pide un cliente: no puede pedir: formulario (no disponible)" in out
    assert "publicar el formulario de pedido" in out


def test_the_persona_handoff_is_reached_by_typing() -> None:
    nodes = {**REALTOR["nodes"], "persona": {**_PERSON, "title": "Hablar con alguien"}}
    out = _report(_definition(nodes))
    assert "Pasos a los que nadie llega: Promo vieja\n" in out


def test_a_disconnected_number_runs_no_payment_step() -> None:
    out = _report(FOOD, methods=((True, False),), connected=False)
    assert "Paso de pago después del pedido: no" in out


def test_a_live_form_needs_something_to_sell() -> None:
    empty = _report(TRAVEL, form="en vivo", methods=((True, False),), form_has_products=False)
    assert "sí, en vivo, pero no se puede usar: no hay productos disponibles" in empty
    assert "Cómo pide un cliente: no puede pedir: formulario (no disponible)" in empty
    assert empty.endswith("Falta poner productos a la venta.")
    stocked = _report(TRAVEL, form="en vivo", methods=((True, False),))
    assert "Cómo pide un cliente: formulario\n" in stocked
    fixed = _report(TRAVEL, form="fijo", methods=((True, False),), form_has_products=False)
    assert "Cómo pide un cliente: formulario\n" in fixed
    assert fixed.endswith("No falta nada.")


def test_an_answer_with_methods_to_pick_does_not_end_the_conversation() -> None:
    old = build_starter_menu(StarterFacts()).model_dump(mode="json")
    new = build_starter_menu(StarterFacts()).model_dump(mode="json")
    new["nodes"]["pagos"]["offers_payment_data"] = True
    ends = "Respuestas que terminan la conversación: "

    def line(definition: Any, *methods: tuple[bool, bool]) -> str:
        out = _report(definition, methods=methods)
        return next(ln for ln in out.splitlines() if ln.startswith(ends))

    assert "Formas de pago" not in line(new, (True, False))
    assert "Formas de pago" in line(new)  # none active
    assert "Formas de pago" in line(old, (True, False))
