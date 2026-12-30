"""m-25434837: where a test conversation is on the menu, for every kind of step, and that asking
for it changes nothing of what `step` answers."""

from __future__ import annotations

from collections.abc import Sequence
from decimal import Decimal

import pytest

from qualify_api.whatsapp.menus.engine import (
    MAX_UNKNOWN_ATTEMPTS,
    PAYMENT_NODE_ID,
    PAYMENT_ROW_PREFIX,
    PRODUCT_ROW_PREFIX,
    CatalogItem,
    Inbound,
    MenuPlace,
    PaymentOption,
    ThreadMenuState,
    step,
    step_with_place,
)
from qualify_api.whatsapp.menus.schema import MenuDefinition

CATALOG = [CatalogItem("p1", "Arepa", Decimal(5000), "COP", "Arepas")]
CASH = PaymentOption(id="m1", name="Efectivo", instructions="En el local")


def _menu(**nodes: object) -> MenuDefinition:
    options = [
        {"id": "o_horario", "label": "Horario", "next": "horario"},
        {"id": "o_lista", "label": "Más", "next": "lista"},
        {"id": "o_pedir", "label": "Pedir", "next": "productos"},
    ]
    summary = {"confirm_next": "gracias", "add_more_next": "productos", "cancel_next": "horario"}
    return MenuDefinition.model_validate(
        {
            "start_node": "inicio",
            "entry": {
                "keywords": {
                    "hola": "inicio",
                    "horario": "horario",
                    "asesor": "persona",
                    "formulario": "form",
                    "cadena": "intro",
                }
            },
            "nodes": {
                "inicio": {"kind": "buttons", "body": "¿Qué quieres?", "options": options},
                "lista": {
                    "kind": "list",
                    "body": "Elige",
                    "button_label": "Ver",
                    "sections": [
                        {
                            "title": "Dudas",
                            "rows": [{"id": "r1", "title": "Horario", "next": "horario"}],
                        }
                    ],
                },
                "horario": {"kind": "text", "body": "Abrimos a las 8."},
                "intro": {"kind": "text", "body": "Un momento.", "next": "horario"},
                "productos": {
                    "kind": "products",
                    "body": "Elige",
                    "button_label": "Ver",
                    "next_after_pick": "resumen",
                },
                "resumen": {"kind": "order_summary", "body": "Total: {total}", **summary},
                "gracias": {"kind": "text", "body": "Gracias.", "next": "direccion"},
                "direccion": {
                    "kind": "collect",
                    "prompt": "¿Cómo te llamas?",
                    "field": "nombre",
                    "validation": "text",
                    "next": "persona",
                },
                "persona": {"kind": "handoff", "message": "Te atiende alguien.", "reason": "x"},
                "form": {"kind": "flow", "body": "Pide aquí", "cta": "Pedir"},
                **nodes,
            },
        }
    )


MENU = _menu()


class Chat:
    """The customer's moves, one after the other, and where each one leaves the chat."""

    def __init__(
        self,
        menu: MenuDefinition = MENU,
        methods: Sequence[PaymentOption] = (),
        catalog: Sequence[CatalogItem] = CATALOG,
    ) -> None:
        self.menu, self.methods, self.catalog = menu, methods, catalog
        self.state, self.place = ThreadMenuState(), None

    def __call__(self, inbound: Inbound | str) -> MenuPlace | None:
        if isinstance(inbound, str):
            inbound = Inbound.text(inbound)
        how = {"catalog": self.catalog, "payment_methods": self.methods}
        plain = step(self.menu, self.state, inbound, **how)
        result, self.place = step_with_place(
            self.menu, self.state, inbound, previous=self.place, **how
        )
        assert result == plain
        self.state = result.state
        return self.place

    def confirm(self) -> MenuPlace | None:
        self("hola")
        self(Inbound.button_reply("o_pedir"))
        self(Inbound.list_reply(f"{PRODUCT_ROW_PREFIX}p1"))
        assert self.place == MenuPlace("resumen")
        return self("Confirmar")


def test_each_step_that_waits_for_an_answer() -> None:
    chat = Chat()
    assert chat("hola") == MenuPlace("inicio")
    assert chat(Inbound.button_reply("o_lista")) == MenuPlace("lista")
    assert chat("hola") == MenuPlace("inicio")
    assert chat(Inbound.button_reply("o_pedir")) == MenuPlace("productos")
    assert chat(Inbound.list_reply(f"{PRODUCT_ROW_PREFIX}p1")) == MenuPlace("resumen")
    assert chat("Confirmar") == MenuPlace("direccion")  # the text before it does not wait


def test_a_final_step_is_the_place() -> None:
    chat = Chat()
    chat("hola")
    assert chat(Inbound.button_reply("o_horario")) == MenuPlace("horario")
    assert chat.state.node_id is None
    assert chat("cadena") == MenuPlace("horario")  # the last of a chain, not the first


def test_a_keyword_jumps_from_any_step() -> None:
    chat = Chat()
    chat("hola")
    chat(Inbound.button_reply("o_lista"))
    assert chat("horario") == MenuPlace("horario")
    assert chat("asesor") == MenuPlace("persona")
    assert chat.state.paused


def test_a_form_is_its_step_and_nothing_is_sent_for_the_customer() -> None:
    chat = Chat()
    assert chat("formulario") == MenuPlace("form")
    assert chat.state.node_id == "form" and not chat.state.order


def test_an_empty_catalog_is_the_step_of_the_products() -> None:
    chat = Chat(catalog=())
    chat("hola")
    assert chat(Inbound.button_reply("o_pedir")) == MenuPlace("productos")
    assert chat.state.node_id is None


def test_the_payment_question_is_the_step_before_the_person() -> None:
    chat = Chat(methods=[CASH])
    assert chat.confirm() == MenuPlace("direccion")
    asks = MenuPlace("direccion", asks_payment=True)
    assert chat("Ana") == asks
    assert chat.state.node_id == PAYMENT_NODE_ID
    assert chat("no sé") == asks  # asked again
    assert chat(Inbound.button_reply(f"{PAYMENT_ROW_PREFIX}m1")) == MenuPlace("persona")


def test_the_payment_question_right_after_the_summary() -> None:
    nodes = MENU.model_dump(mode="json")["nodes"]
    chat = Chat(_menu(resumen={**nodes["resumen"], "confirm_next": "persona"}), [CASH])
    assert chat.confirm() == MenuPlace("resumen", asks_payment=True)
    assert chat("horario") == MenuPlace("horario")


def test_the_payment_question_after_a_text_that_does_not_wait() -> None:
    nodes = MENU.model_dump(mode="json")["nodes"]
    chat = Chat(_menu(gracias={**nodes["gracias"], "next": "persona"}), [CASH])
    assert chat.confirm() == MenuPlace("gracias", asks_payment=True)


@pytest.mark.parametrize("asks", [False, True])
def test_a_person_who_is_not_a_step_leaves_it_where_it_was(asks: bool) -> None:
    menu = _menu()
    before = MenuPlace("horario", asks_payment=asks)
    lost = ThreadMenuState(node_id="inicio", attempts=MAX_UNKNOWN_ATTEMPTS)
    result, place = step_with_place(menu, lost, Inbound.text("xyz"), previous=before)
    assert result.state.paused and place == MenuPlace("horario")


def test_without_an_answer_there_is_no_new_place() -> None:
    paused = ThreadMenuState(paused=True)
    assert step_with_place(MENU, paused, Inbound.text("hola"))[1] is None
    before = MenuPlace("persona")
    assert step_with_place(MENU, paused, Inbound.text("hola"), previous=before)[1] == before


def test_a_real_chat_keeps_nothing_of_it() -> None:
    result = step(MENU, ThreadMenuState(), Inbound.text("hola"))
    assert set(vars(result.state)) == {"node_id", "context", "paused", "attempts"}
