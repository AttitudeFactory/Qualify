"""m-25434825 — the list says where each step leads and who reaches it. No database, no
Graph: the lines are built from the draft, and the provider calls are faked."""

from __future__ import annotations

import dataclasses
from dataclasses import replace
from typing import Any

import pytest

from . import whatsapp_menu_route as r
from .test_whatsapp_menu_publish import V1, V2
from .test_whatsapp_menu_route import END, _form, _node, _opt
from .test_whatsapp_menu_upgrade import _detail, _fake, _menu, _save, _state, _to_review
from .whatsapp_menu_vm import (
    FLOW_STEP_ENDS,
    KIND_BUTTONS,
    KIND_FLOW,
    KIND_TEXT,
    NONE_VALUE,
    CommandForm,
    IceBreakerForm,
    KeywordForm,
    MenuForm,
)


def _lines(form: MenuForm) -> list[r.StepLines]:
    return r.step_lines(form, r.menu_route(form))


def _text(node_id: str, title: str, target: str = NONE_VALUE) -> Any:
    return _node(KIND_TEXT, node_id, title=title, next=target)


def test_a_row_names_two_steps_and_counts_the_rest_the_open_step_names_all() -> None:
    options = [_opt(f"o{i}", f"n{i}") for i in range(4)]
    menu = _node(KIND_BUTTONS, "a", title="Saludo", options=options)
    titles = ["Ver productos", "Horario", "Envíos", "Pagos"]
    first, second, *_ = _lines(
        _form(menu, *[_text(f"n{i}", title) for i, title in enumerate(titles)])
    )
    assert first.leads_to == "Lleva a: Ver productos, Horario y 2 más"
    assert first.all_leads_to == "Lleva a: Ver productos, Horario, Envíos, Pagos"
    assert first.comes_from == "Llegan desde: Cuando te escriben"
    assert second.comes_from == "Llegan desde: Saludo"
    assert second.ending == "Termina aquí"


def test_keywords_are_grouped_and_a_long_question_is_cut_only_in_the_row() -> None:
    question = "¿Hacen envíos a domicilio los fines de semana y los días feriados?"
    steps = [_text("a", "Inicio", "b"), _text("b", "Envíos")]
    two = _form(*steps, keywords=[KeywordForm("pedido", "b"), KeywordForm("envío", "b")])
    assert _lines(two)[1].comes_from == "Llegan desde: palabras clave «pedido», «envío», Inicio"

    many = replace(
        two,
        keywords=[KeywordForm(w, "b") for w in ("pedido", "envío", "moto")],
        ice_breakers=[IceBreakerForm(question, "b")],
        commands=[CommandForm("envios", "d", "b")],
    )
    line = _lines(many)[1]
    assert line.comes_from == "Llegan desde: 3 palabras clave, pregunta inicial «" + (
        r.excerpt(question) + "» y 2 más"
    )
    assert "…" in line.comes_from
    assert question in line.all_comes_from and "«pedido», «envío», «moto»" in line.all_comes_from


def test_a_broken_target_is_said_and_no_id_is_shown() -> None:
    options = [_opt("x", "gone_1a2b"), _opt("y", "")]
    menu = _node(KIND_BUTTONS, "a_9f8e", title="Saludo", options=options)
    (line,) = _lines(_form(menu))
    assert line.broken == "Falta elegir a dónde lleva" and line.leads_to == ""
    assert "1a2b" not in str(line) and "9f8e" not in str(line)


def test_a_way_back_and_a_step_without_an_id() -> None:
    form = _form(_text("a", "Inicio", "b"), _text("b", "Horario", "a"), _text("", "Sin id"))
    first, second, third = _lines(form)
    assert first.leads_to == "Lleva a: Horario"
    assert (second.returns, second.leads_to) == ("Vuelve a Inicio", "")
    assert third == r.StepLines()


def test_no_screen_text_counts_twice_or_promises_payment_data() -> None:
    texts = [r.FALLBACK_FIELD, r.NOTE_FALLBACK, r.FALLBACK_UNSET, FLOW_STEP_ENDS]
    assert not any("dos veces" in text or "datos" in text for text in texts)


def _add_loose(state: Any, kind: str, body: str) -> int:
    state.add_node(kind)
    state.set_node_field("body", body)
    return len(state.nodes) - 1


def test_editing_a_field_or_a_destination_refreshes_the_lines(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    state = _state(monkeypatch)
    added = _add_loose(state, KIND_TEXT, "Abrimos a las 12.")
    assert state.step_lines[added].is_loose

    state.set_node_field("title", "Horario")
    start = next(i for i, n in enumerate(state.nodes) if n.node_id == state.start_node)
    state.select_node(start)
    state.set_option_field(0, "next", state.nodes[added].node_id)
    assert "Horario" in state.step_lines[start].leads_to
    assert not state.step_lines[added].is_loose
    state.select_node(added)
    state.set_node_field("title", "Cuándo abrimos")
    assert "Cuándo abrimos" in state.step_lines[start].leads_to
    assert len(state.step_lines) == len(state.nodes)


def test_only_a_published_loose_step_warns_about_old_messages(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def orphan(data: dict[str, Any]) -> None:
        data["nodes"]["suelto"] = {"kind": "text", "body": "Hola."}

    state = _state(monkeypatch, orphan)
    assert "suelto" not in state.published_step_ids
    detail = _detail(_menu(orphan), V2, V1)
    newest, old = detail.versions
    detail = replace(
        detail, versions=[newest, dataclasses.replace(old, published_at="1 dic, 10:00")]
    )
    state._show_detail(detail, load_form=True)
    index = next(i for i, n in enumerate(state.nodes) if n.node_id == "suelto")
    assert state.step_lines[index].is_loose and "suelto" in state.published_step_ids


@pytest.mark.parametrize("ready", [True, False])
def test_a_loose_form_is_connected_not_removed(
    monkeypatch: pytest.MonkeyPatch, ready: bool
) -> None:
    state = _state(monkeypatch)
    state.order_form_ready = ready
    state.add_node(KIND_FLOW)
    assert state.error_count  # no text yet: the button is off until it is written
    assert state.step_lines[-1].is_loose_form and not state.offers_order_form
    state.set_node_field("body", "Pide aquí.")
    assert state.step_lines[-1].is_loose_form and state.offers_order_form is ready
    assert state.step_lines[-1].ending == "Te llega el pedido al chat"


def test_a_second_loose_form_is_a_plain_loose_step() -> None:
    connected = _node(KIND_FLOW, "f", title="Formulario")
    form = _form(_text("a", "Inicio", "f"), connected, _node(KIND_FLOW, "g"), END)
    lines = _lines(form)
    assert lines[2].is_loose and not lines[2].is_loose_form


async def test_using_the_form_reuses_the_loose_step(monkeypatch: pytest.MonkeyPatch) -> None:
    def loose_form(data: dict[str, Any]) -> None:
        data["nodes"]["mio"] = {"kind": "flow", "body": "Mi texto.", "cta": "Pedir"}

    state = _state(monkeypatch, loose_form)
    saved = _fake(monkeypatch)
    _to_review(state)
    await _save(state)
    forms = [i for i, n in saved[0]["nodes"].items() if n["kind"] == "flow"]
    assert forms == ["mio"]
    index = next(i for i, n in enumerate(state.nodes) if n.node_id == "mio")
    assert not state.step_lines[index].is_loose
