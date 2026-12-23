"""`just wa-menu-report` (m-25389304): the pure report, offline."""

from __future__ import annotations

from typing import Any

from qualify_api.whatsapp.menus.report import NumberFacts, build_report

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
    assert "Opciones sin salida: Pedido cancelado" in out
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
    assert "Paso de pago después del pedido: no" in out
    assert out.endswith("No falta nada.")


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
    assert "Opciones sin salida: Ubicación" in out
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
