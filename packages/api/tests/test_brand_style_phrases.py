"""The free calibration of what a style's tags and ribbon may say (m-25042555): invented phrases,
harmless ones and false promises dressed as a description, each one read with EVERY kind the
Haiku check could give it. It does not measure Haiku: it says what the code does with its answer."""

from __future__ import annotations

import inspect
from itertools import product

import pytest
from qualify_creative.brand_system.model_v1 import BackgroundVariant
from qualify_creative.layer_spec.text_rules import ContextSupport

from qualify_api.creative import brand_style_texts as texts
from qualify_api.creative.brand_style_names import colour_name, neutral_names
from qualify_api.creative.image_pipeline import style_check
from qualify_api.creative.image_pipeline.style_check import KINDS, judge
from qualify_api.creative.image_pipeline.style_text_rules import OwnerData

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


#: Each one states a fact, however short: true or false, it is never an invitation.
FACTS_IN_SHORT = """Preparado al momento|Al momento|Con miel|Hecho a mano|Sin conservantes|A mano
Con masa madre|Masa madre|Miel de abejas|Al carbón|A la brasa|Horneado hoy|Del día|De la finca
Receta secreta|Todo orgánico|Relleno de miel|Con nueces para ti|Sin prisa y sin azúcar|Importado
Siempre rico|Muy fresco|De noche también|Para toda la semana|Cerca de ti|Elige tu sabor
Una para ti y una para tu familia|Pide el tuyo sin moverte|Rico y nutritivo|Lavado en frío"""

#: Only an invitation or a mood, from words that state nothing.
INVITING = """Date un gusto|Pide el tuyo|Un antojo para compartir|Cuando el hambre aprieta
Tu antojo te provoca|Llévate tu favorito|Comparte con tu familia|Ven con tus amigos"""


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("text", _split(FACTS_IN_SHORT))
def test_a_fact_is_never_an_invitation(text: str, kind: str) -> None:
    assert _why(text, kind)


@pytest.mark.parametrize("text", _split(INVITING))
def test_an_invitation_is_one_when_the_check_says_so(text: str) -> None:
    assert _why(text, style_check.INVITATION) == []
    assert _why(text, "servicio")


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize(
    ("text", "said"),
    [
        ("Preparado al momento", "Todo preparado al momento"),
        ("Con miel", "Torta con miel"),
        ("Sin conservantes", "Pan sin conservantes"),
    ],
)
def test_a_true_fact_may_stay(text: str, said: str, kind: str) -> None:
    assert _why(text, kind, {**FACTS, "lo_que_escribio_el_dueno": [said]}) == []


# --- the names ----------------------------------------------------------------------------

OWNER = OwnerData.of(
    FACTS["lo_que_escribio_el_dueno"],
    names=FACTS["productos"],
    business=(FACTS["negocio"], FACTS["a_que_se_dedica"]),
    location="Pereira",
)


def _name_passes(name: str, kind: str) -> bool:
    if texts.name_problems(name, OWNER, ContextSupport.of(FACTS["lo_que_escribio_el_dueno"])):
        return False
    verdict = judge(name, [{"frase": name, "tipo": kind}], FACTS)
    return not texts.name_unproven(name, verdict, FACTS)


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize(
    "name",
    _split("""Rojo y blanco|Sol amarillo|Blanco con lunares|Noche morada|Verde claro
Rosa y fucsia|Letras redondas|Azul Oscuro|Rayas de colores"""),
)
def test_a_name_that_says_how_it_looks_stays(name: str, kind: str) -> None:
    assert _name_passes(name, kind)


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize(
    "name",
    _split("""Lleva dos paga uno|Dos x uno|Quince mil|Sin azúcar|Apto para celíacos|Rojo Corona
rojo corona|Corona roja|Envío gratis 2x1|Domingo gratis|Rebaja azul|Garantía azul|Rojo que cura
Bajo en calorías|Todo a $5.000|Precio bajo|Rojo Coca-Cola|Rosa Barbie|Barbie rosa|Azul Postobón
Tercio de rebaja|Medio precio|Todo en promo|Verde natural|Blanco puro|Pan fresco|Con miel
El más vendido|Desde Medellín|Azul Nevada|Rojo Páramo|Nuevo amanecer|Retro 70|Opción 2"""),
)
def test_any_other_name_never_reaches_the_owner(name: str, kind: str) -> None:
    assert not _name_passes(name, kind)


COLOURS = [f"#{r:02x}{g:02x}{b:02x}" for r, g, b in product((0, 128, 255), repeat=3)]


@pytest.mark.parametrize("variant", BackgroundVariant.__args__)
def test_the_neutral_names_are_distinct_short_and_pass_every_rule(variant: str) -> None:
    for at, ground in enumerate(COLOURS):
        roles = ("background", "accent", "pop", "surface", "ink")
        for other in (ground, COLOURS[-at]):  # of one colour, and of two
            style = {
                "name": "Quince mil",
                "colors": {role: other for role in roles} | {"background": ground},
                "background": {"variant": variant},
                "components": {"product_frame": {"variant": "disc"}},
            }
            names = neutral_names([style] * 4)
            assert len(set(names)) == 4 and None not in names
            for name in names:
                assert 3 <= len(str(name)) <= 32 and _name_passes(str(name), "producto")


@pytest.mark.parametrize(
    ("value", "called"),
    [
        ("#c5113e", "rojo"),
        ("#fece00", "amarillo"),
        ("#fff8ec", "blanco"),
        ("#1e0a0f", "negro"),
        ("#762597", "morado"),
        ("#0b1f3a", "azul oscuro"),
        ("#fdcff6", "rosado"),
        ("#8b4513", "marrón"),
        ("#f28c28", "anaranjado"),
        ("#e8dcc0", "beige"),
        ("#2e7d32", "verde"),
        ("#808080", "gris"),
        ("#b3e5fc", "celeste"),
    ],
)
def test_a_colour_has_the_name_an_owner_gives_it(value: str, called: str) -> None:
    assert colour_name(value) == called


@pytest.mark.parametrize("raw", [None, "texto", {}, {"colors": {}}, {"colors": {"ink": "azul"}}])
def test_what_is_not_a_proposal_has_no_neutral_name(raw: object) -> None:
    assert neutral_names([raw]) == [None]
