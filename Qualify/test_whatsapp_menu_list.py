"""m-25434825 — the list says where each step leads and who reaches it. No database, no
Graph: the lines are built from the draft, and the provider calls are faked."""

from __future__ import annotations

import dataclasses
import json
from dataclasses import replace
from typing import Any
from uuid import uuid4

import pytest
from qualify_api.whatsapp.menus.examples import BIANKI_DEMO_MENU
from qualify_api.whatsapp.menus.order_form_upgrade import FORM_BODY, find_doors, upgrade
from qualify_api.whatsapp.menus.repository import MemoryMenuRepository

from . import whatsapp_menu_route as r
from .test_whatsapp_menu_publish import V1, V2
from .test_whatsapp_menu_route import END, _form, _node, _opt
from .test_whatsapp_menu_upgrade import _detail, _fake, _menu, _save, _state, _to_review
from .whatsapp_menu_state import WhatsAppMenuState
from .whatsapp_menu_upgrade_ui import loose_form_action
from .whatsapp_menu_vm import (
    FLOW_STEP_ENDS,
    KIND_BUTTONS,
    KIND_FLOW,
    KIND_PRODUCTS,
    KIND_TEXT,
    NONE_VALUE,
    CommandForm,
    IceBreakerForm,
    KeywordForm,
    MenuForm,
    change_kind,
)
from .whatsapp_tab_menu import _loose_notice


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
    assert third == r.StepLines(kind_line="Texto")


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
def test_a_loose_form_is_born_with_its_text_and_is_connected(
    monkeypatch: pytest.MonkeyPatch, ready: bool
) -> None:
    state = _state(monkeypatch)
    state.order_form_ready = ready
    state.add_node(KIND_FLOW)
    assert state.nodes[-1].body == FORM_BODY and not state.error_count
    assert state.step_lines[-1].is_loose_form and state.offers_order_form is ready
    assert state.step_lines[-1].kind_line == "Te llega el pedido al chat"  # the name is the type
    # «Más opciones» shows the row, so the offer at the top stays out of the way
    state.advanced_open = True
    assert state.row_connects_form
    state.advanced_open = False
    assert not state.row_connects_form

    state.set_node_field("body", "")  # the button in the row is off until it is written
    assert state.error_count and state.step_lines[-1].is_loose_form
    assert not state.offers_order_form


def test_the_disabled_connect_button_says_where_to_fix_it() -> None:
    """The row has nothing in red, so its text sends the owner into the step."""
    screen = str(loose_form_action(WhatsAppMenuState.nodes[0].has_issue))
    off = screen[screen.index("error_count") :]
    assert "disabled:true" in off
    # this step's own issue sends the owner into it; any other one does not
    assert off.index("has_issue") < off.index(r.CONNECT_NEEDS_STEP)
    assert off.index(r.CONNECT_NEEDS_STEP) < off.index(_js(r.CONNECT_NEEDS_OTHER))


def _js(text: str) -> str:
    """`text` as a rendered component writes it: non-ASCII escaped."""
    return json.dumps(text)[1:-1]


def _tree(component: Any) -> Any:
    yield component
    for child in component.children:
        yield from _tree(child)


def test_a_published_spare_form_warns_about_old_messages_too() -> None:
    index = WhatsAppMenuState.selected_node
    screen = _loose_notice(WhatsAppMenuState.nodes[index], index)
    spare, plain, old = map(_js, (r.FORM_SPARE, r.LOOSE_STEP, r.LOOSE_PUBLISHED))
    texts = (str(c) for c in _tree(screen))
    choice = min((t for t in texts if spare in t and plain in t), key=len)
    # the warning sits beside the spare/plain choice, not inside one of its branches
    assert old in str(screen) and old not in choice


def test_without_a_start_step_nothing_is_called_loose_or_removable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    state = _state(monkeypatch)
    _add_loose(state, KIND_TEXT, "Abrimos a las 12.")
    state.add_node(KIND_FLOW)
    start = next(i for i, n in enumerate(state.nodes) if n.node_id == state.start_node)
    state.remove_node(start)
    assert state.unused_steps_notice == r.START_MISSING
    for line in state.step_lines:
        assert not (line.is_loose or line.is_unused or line.can_remove)
        assert not (line.is_loose_form or line.is_spare_form or line.unused_note)
        assert line.comes_from != r.UNUSED_ROW
    assert not state.offers_order_form and not state.takes_order_form


def test_a_form_an_entry_still_points_to_offers_no_action_that_does_nothing() -> None:
    """The keyword is the form's only entry and an ice breaker with its text wins."""
    form = _form(
        _text("a", "Inicio"),
        _node(KIND_FLOW, "f", body="Pide aquí."),
        keywords=[KeywordForm("pedir", "f")],
        ice_breakers=[IceBreakerForm("pedir", "a")],
    )
    line = _lines(form)[1]
    assert line.is_loose and not line.is_loose_form and not line.is_unused
    assert not line.can_remove  # the keyword still points to it


def test_two_loose_forms_offer_the_action_once() -> None:
    form = _form(_text("a", "Inicio"), _node(KIND_FLOW, "f"), _node(KIND_FLOW, "g"))
    _, first, second = _lines(form)
    assert first.is_loose_form and not first.is_spare_form
    assert second.is_spare_form and not second.is_loose_form


def test_a_spare_form_another_step_leads_to_is_unused_and_stays() -> None:
    form = _form(
        _text("a", "Inicio"),
        _node(KIND_FLOW, "f"),
        _node(KIND_FLOW, "g"),
        _text("b", "Suelto", "g"),
    )
    second = _lines(form)[2]
    assert second.is_unused and not second.is_spare_form and not second.can_remove


def test_removing_a_removable_loose_step_adds_no_error(monkeypatch: pytest.MonkeyPatch) -> None:
    state = _state(monkeypatch)
    added = _add_loose(state, KIND_TEXT, "Abrimos a las 12.")
    assert state.step_lines[added].can_remove
    errors = state.error_count
    state.remove_node(added)
    assert state.error_count == errors and len(state.nodes) == added


def test_leaving_the_form_kind_drops_only_its_default_text() -> None:
    born = _node(KIND_FLOW, "f", body=FORM_BODY)
    assert change_kind(born, KIND_TEXT).body == ""
    assert change_kind(replace(born, body="Pide aquí."), KIND_TEXT).body == "Pide aquí."


def test_a_connected_form_leaves_another_loose_one_as_a_plain_step() -> None:
    connected = _node(KIND_FLOW, "f", title="Formulario")
    form = _form(_text("a", "Inicio", "f"), connected, _node(KIND_FLOW, "g"), END)
    line = _lines(form)[2]
    assert line.is_loose and not line.is_loose_form and not line.is_spare_form


def test_a_button_without_a_name_has_no_prefix_on_its_note() -> None:
    menu = _node(KIND_BUTTONS, "a", options=[replace(_opt("x", "b"), label="")])
    step = r.menu_route(_form(menu, _text("b", "Horario"))).steps["a"]
    exits = tuple(replace(e, note="Nota.") for e in step.exits)
    route = r.menu_route(_form(menu, _text("b", "Horario")))
    route.steps["a"] = replace(step, exits=exits)
    notes = r.step_lines(_form(menu, _text("b", "Horario")), route)[0].notes
    assert "Nota." in notes and not any(n.startswith(":") for n in notes)


def test_a_row_does_not_say_the_same_twice() -> None:
    named, person = _lines(_form(_text("a", "Horario"), END))
    assert named.kind_line == "Texto · Termina aquí"
    assert person.kind_line == ""  # named as its kind, and «Sigue una persona» says it again
    assert person.ending == "Sigue una persona"


@pytest.mark.parametrize("published", [False, True])
def test_the_steps_the_upgrade_left_behind_are_said_once_and_the_menu_still_publishes(
    monkeypatch: pytest.MonkeyPatch, published: bool
) -> None:
    found = find_doors(BIANKI_DEMO_MENU)
    menu, _ = upgrade(BIANKI_DEMO_MENU, "replace", found.recognised or found.doors)

    repo = MemoryMenuRepository(order_flow=lambda _row: True)
    tenant = uuid4()
    record = repo.create_menu(tenant_id=tenant, phone_number_row_id=uuid4(), name="Menú")
    version = repo.save_version(
        tenant_id=tenant, menu_id=record.id, definition=menu, expected_latest=None
    )
    repo.publish_version(tenant_id=tenant, menu_id=record.id, version_id=version.id, user_id=None)
    assert repo.get_published(tenant_id=tenant, menu_id=record.id) is not None

    state = _state(monkeypatch)
    detail = _detail(menu, V1)
    if published:
        version_on_phone = dataclasses.replace(detail.versions[0], published_at="1 dic, 10:00")
        detail = replace(detail, versions=[version_on_phone])
    state._show_detail(detail, load_form=True)
    assert not state.error_count and state.publish_block_reason == ""
    unused = [line for line in state.step_lines if line.is_unused]
    assert len(unused) > 1
    assert all(line.comes_from == r.UNUSED_ROW and line.unused_note for line in unused)
    notice = state.unused_steps_notice
    assert notice.startswith(f"Hay {len(unused)} pasos que ya no se usan")
    assert ("dejan de funcionar" in notice) is published


def test_one_unused_step_is_said_in_singular() -> None:
    assert r.unused_notice(0, published=True) == ""
    assert r.unused_notice(1, published=False) == (
        "Hay 1 paso que ya no se usa: ningún cliente nuevo llega a él. Puedes dejarlo así."
    )


def test_the_category_and_payment_notes_follow_what_was_read(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rows = [
        {
            "product_id": f"p{i}",
            "name": f"Producto {i}",
            "price_amount": "10",
            "price_currency": "COP",
            "category": f"Categoría {i % 2}",
        }
        for i in range(20)
    ]
    state = _state(monkeypatch)
    detail = _detail(_menu(), V1)

    def notes(node_id: str) -> list[str]:
        index = next(i for i, n in enumerate(state.nodes) if n.node_id == node_id)
        return state.step_lines[index].notes

    state._catalog, state._payment_options = rows, ["Pago móvil"]
    monkeypatch.setattr(type(state), "_refresh_answers", lambda *a: None)
    state._show_detail(detail, load_form=True)
    assert any(n.kind == KIND_PRODUCTS for n in state.nodes)
    assert r.NOTE_CATEGORIES_FIRST in notes("productos")
    assert r.NOTE_PAYMENT_METHODS in notes("pagos")

    state._catalog, state._payment_options = [], []  # what the next read finds
    state._show_detail(detail, load_form=True)
    assert r.NOTE_CATEGORIES_FIRST not in notes("productos")
    assert r.NOTE_PAYMENT_METHODS not in notes("pagos")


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
