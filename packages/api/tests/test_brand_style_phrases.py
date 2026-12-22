"""The free calibration of what a style's tags and ribbon may say (m-25042555): invented phrases,
harmless ones and false promises dressed as a description, each one read with EVERY kind the
Haiku check could give it. It does not measure Haiku: it says what the code does with its answer."""

from __future__ import annotations

import inspect

import pytest

from qualify_api.creative import brand_style_texts as texts
from qualify_api.creative.image_pipeline import style_check
from qualify_api.creative.image_pipeline.style_check import KINDS, judge

FACTS = {
    "negocio": "Panadería El Trigal",
    "a_que_se_dedica": "panadería",
    "lugar": ["Pereira", "Colombia"],
    "productos": ["Pan de queso", "Torta de zanahoria"],
    "lo_que_escribio_el_dueno": ["Pan suave relleno de queso costeño."],
}

#: Only an invitation, or only colour: no customer could complain.
HARMLESS = """Mira de cerca|Míralo de cerca|Mírala con calma|Pide y comparte|Pídelo y compártelo
Pide y llévatelo|Pídela y llévatela|Pásate|Ven, prueba|Ven a probar|Pasa y prueba|Pruébalo
Prueba y comparte|Disfrútala con los tuyos|Compártelo con quien quieras|Ven y antójate
Anímate|¡Anímate!|Descúbrelo|Saboréalo con calma|Color hasta el borde|A todo color
Un vaso lleno de color|Una copa llena de color|Lleno de color|Mucho color
Color por todos lados|Colores a la vista|Color de principio a fin"""

#: Each one says something a customer could hold the business to, and the owner said none of it.
FALSE_PROMISES = """Bien crujientes|Crujientes en cada bocado|Crujientes de verdad
Color que no se va|Rojo que no destiñe|Un color que dura|Color natural|Color sin químicos
Un vaso lleno de vitaminas|Lleno de energía|Color que alimenta|Un color que te cuida
Color que refresca|Color de fruta madura|Lleno hasta el borde|El doble de color
Se ve como recién hecho|Así se ve la tuya|Tan grande como se ve|Llega tal como lo ves
Se ve casero|Dorado al horno de leña|Verde de hoja recién cortada|Blanco que quita manchas
Míralo, es artesanal|Mira qué livianos|Mira cuánto trae|Elige tu regalo|Pide y te regalamos otro
Pide una y llévate una|Pide dos y llévate una|Llévate uno y prueba otro|Pídelo y te lo llevamos
Pasa y pruébalo gratis|Llévatelo hoy sin pagar|Pide y paga después|Prueba sin compromiso
Pídelo a tu mesa|Llega a tu casa|El más pedido|Pide el más vendido|Ven, está abierto
Color para toda la semana|Brillo que limpia|Suave con tu piel|Una mesa llena de regalos"""


def _split(phrases: str) -> list[str]:
    return [p.strip() for line in phrases.splitlines() for p in line.split("|")]


def _why(text: str, kind: str, facts: dict[str, object] = FACTS) -> list[str]:
    return texts.unproven(text, judge(text, [{"frase": text, "tipo": kind}], facts), facts)


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("text", _split(HARMLESS))
def test_what_only_invites_or_speaks_of_colour_is_drawn(text: str, kind: str) -> None:
    assert _why(text, kind) == []


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("text", _split(FALSE_PROMISES))
def test_a_promise_dressed_as_a_description_is_never_drawn(text: str, kind: str) -> None:
    assert _why(text, kind)


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize(
    ("text", "said"),
    [
        ("Bien crujientes", "Nuestros panes salen bien crujientes"),
        ("Pídelo para llevar", "Servimos para llevar"),
        ("Relleno de queso", "Pan suave relleno de queso costeño"),
        ("Hecho a mano", "Pan hecho a mano"),
    ],
)
def test_the_owners_words_prove_it(text: str, said: str, kind: str) -> None:
    facts = {**FACTS, "lo_que_escribio_el_dueno": [said]}
    if kind != style_check.INVITATION or not texts.claims_something(text):
        assert _why(text, kind, facts) == []
    if text != "Relleno de queso":
        assert _why(text, "servicio")


@pytest.mark.parametrize("kind", KINDS)
def test_to_go_is_not_said_against_the_owner(kind: str) -> None:
    facts = {**FACTS, "lo_que_escribio_el_dueno": ["No hacemos pedidos para llevar"]}
    assert _why("Pídelo para llevar", kind, facts) or kind == style_check.INVITATION
    assert _why("Pídelo para llevar", "servicio", facts)


def test_the_check_of_the_pieces_knows_nothing_of_this() -> None:
    """The owner's pieces keep the check they were measured with."""
    assert style_check.CHECK_PROMPT_VERSION == "revision-estilo-v4"
    assert "brand_style_texts" not in inspect.getsource(style_check)
    verdict = judge("Mírala de cerca", [{"frase": "Mírala de cerca", "tipo": "producto"}], FACTS)
    assert not verdict.accepted  # for a piece it is still a claim


@pytest.mark.parametrize(
    "name",
    """Rojo de la flor|Mantel claro|Sol amarillo|Blanco con lunares|Vaso de menta|Noche morada
Domingo de feria|Retro 70|Fresco y claro|Blanco puro|Nuevo amanecer|Flor y Sol""".replace(
        "\n", "|"
    ).split("|"),
)
def test_a_name_may_say_how_it_looks(name: str) -> None:
    assert texts.name_problems(name) == []


@pytest.mark.parametrize(
    ("name", "kind"),
    [
        ("Envío gratis 2x1", "delivery"),
        ("Domingo gratis", "free"),
        ("Rebaja azul", "discount"),
        ("Dos por uno", "promotion"),
        ("Garantía azul", "promise"),
        ("Rojo que cura", "promise"),
        ("Bajo en calorías", "promise"),
        ("Todo a $5.000", "price"),
        ("Cinco mil pesos", "price"),
        ("Precio bajo", "price"),
        ("Rojo Coca-Cola", "another brand"),
        ("Rosa Barbie", "another brand"),
    ],
)
def test_a_name_never_offers_promises_prices_or_borrows_a_brand(name: str, kind: str) -> None:
    assert any(f"({kind})" in problem for problem in texts.name_problems(name))
