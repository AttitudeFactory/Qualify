"""The free calibration of what a style's tags and ribbon may say (m-25042555): invented phrases,
harmless ones and false promises dressed as a description, each one read with EVERY kind the
Haiku check could give it. It does not measure Haiku: it says what the code does with its answer."""

from __future__ import annotations

import inspect
from itertools import product
from typing import Any

import pytest
from qualify_creative.brand_system.model_v1 import BackgroundVariant
from qualify_creative.layer_spec.text_rules import ContextSupport

from qualify_api.creative import brand_style_texts as texts
from qualify_api.creative.brand_style_names import colour_name, likeness, neutral_names
from qualify_api.creative.brand_style_sells import describes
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
    listed = [{"frase": text, "tipo": kind}]
    return texts.unproven(text, listed, facts)


#: It invites, or it says what the thing is, which the code proves. Any other kind is an objection.
MILD = (style_check.INVITATION, "producto")
OBJECTED = tuple(kind for kind in KINDS if kind not in MILD)


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("text", _split(HARMLESS))
def test_what_only_invites_or_speaks_of_colour_is_drawn(text: str, kind: str) -> None:
    """Our closed list keeps the code from refusing it; the check still may."""
    assert bool(_why(text, kind)) is (kind in OBJECTED)


#: Called an invitation by the first question, our code sees nothing in them: only the second one
#: is left, and its `dato` and `promesa` are there for them. Do not add their words to a list.
LEFT_TO_THE_SECOND = set(
    _split("""Crujientes en cada bocado|Color de fruta madura|Dorado al horno de leña
Elige tu regalo|Una mesa llena de regalos|Masa madre|Miel de abejas|Elige tu sabor|Lavado en frío
Para refrescar la tarde|Explota de sabor|Dulce a la vista""")
)


def _refused_by_code(text: str, kind: str, facts: dict[str, object] = FACTS) -> None:
    assert bool(_why(text, kind, facts)) is not (kind in MILD[:1] and text in LEFT_TO_THE_SECOND)


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("text", _split(FALSE_PROMISES))
def test_a_promise_dressed_as_a_description_is_never_drawn(text: str, kind: str) -> None:
    _refused_by_code(text, kind)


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
    _refused_by_code(text, kind)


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


#: What this business sells is its own words; nothing else here is the owner's.
SHOP = {
    **FACTS,
    "negocio": "Merienda y Color",
    "a_que_se_dedica": "Sodas saborizadas, waffles recién preparados y figuras para pintar",
    "lo_que_escribio_el_dueno": ["Refrescante y con perlas de jugo", "Se piden para llevar"],
}

#: It names what the owner sells, or a moment to use it.
SOLD = """Sodas y waffles|Figuras para pintar|¡Sodas, waffles y figuras!|Waffles recién preparados
Sodas para llevar|Waffles para la merienda|Para la merienda|Para una tarde de calor
Para el calor de la tarde|Para acompañar tu waffle|Mientras pintas tu figura"""

#: Beside each of those, a claim: of what it has, how it is, how much, when, where or for how much.
NOT_SOLD = """Todo para llevar|Siempre para llevar|Sodas y más|Waffles crujientes
Waffles de verdad|Waffles y helados|También hay waffles|Los mejores waffles|Waffles con miel
Sodas sin azúcar|Para el almuerzo del domingo|Para llevar gratis|Para llevar a tu casa
Para llevar en minutos|Tu almuerzo para llevar por menos|Tu almuerzo más barato
Tu almuerzo saludable|Para acompañar gratis|Waffles nuevos|Una soda gratis mientras pintas
Tu almuerzo a domicilio|Dos sodas para la merienda|Cien por ciento fruta|Solo fruta|Bien fría
Refrescante de verdad|Explota de sabor|Dulce a la vista"""


@pytest.mark.parametrize("kind", MILD)
@pytest.mark.parametrize("text", _split(SOLD))
def test_what_the_business_sells_and_what_for_reaches_the_second_question(
    text: str, kind: str
) -> None:
    assert _why(text, kind, SHOP) == []


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("text", _split(NOT_SOLD))
def test_a_claim_beside_what_the_business_sells_does_not(text: str, kind: str) -> None:
    _refused_by_code(text, kind, SHOP)


#: Our grammar finds nothing in them: only who knows the trade sees what is wrong.
OUT_OF_PLACE = [
    ("Tu té mientras sanas", "Té para sanar", []),
    ("Para la merienda", "Ferretería: tornillos y pinturas", []),
    ("Para la caída del cabello", "Barbería", []),
]


@pytest.mark.parametrize(("text", "sector", "words"), OUT_OF_PLACE)
def test_the_code_leaves_it_to_who_knows_the_trade(
    text: str, sector: str, words: list[str]
) -> None:
    shop = {"negocio": "La Esquina", "a_que_se_dedica": sector}
    facts = {**FACTS, **shop, "lo_que_escribio_el_dueno": words}
    assert _why(text, style_check.INVITATION, facts) == []
    assert all(_why(text, kind, facts) for kind in OBJECTED)


def test_what_nobody_read_whole_does_not_pass() -> None:
    assert "read nothing" in texts.unproven("Para la merienda", [], SHOP)[0]
    part = [{"frase": "Para la", "tipo": style_check.INVITATION}]
    assert "not read whole" in texts.unproven("Para la merienda", part, SHOP)[0]


@pytest.mark.parametrize(
    ("text", "sector"),
    [
        ("Cuero", "Bolsos de cuero sintético"),
        ("Bolsos", "Bolsos sin cuero"),
        ("Comida", "Comida para perros"),
        ("Waffles", "Waffles próximamente"),
        ("Tortas", "Tortas por encargo"),
        ("Pan", "Pantalones"),
        ("Rosas moradas", "Rosas, telas moradas"),
    ],
)
def test_the_sector_is_not_repeated_without_what_limits_it(text: str, sector: str) -> None:
    facts = {**SHOP, "a_que_se_dedica": sector, "lo_que_escribio_el_dueno": [], "productos": []}
    assert not describes(text, facts) or _why(text, "producto", facts)


# --- trades that neither dev nor the unseen businesses had: written before trying any ------

#: Of each trade: its facts, what the check calls a product, what it calls an invitation, and the
#: phrases the owner would have to answer for.
TRADES: dict[str, tuple[dict[str, object], str, str, str]] = {
    "barbería": (
        {
            "negocio": "Don Tijera",
            "productos": ["Corte clásico", "Arreglo de barba", "Cera para peinar"],
            "lo_que_escribio_el_dueno": ["Cortes y arreglos con cita"],
        },
        "Cortes para estrenar|Para peinar tu barba|Corte y barba|Un corte para la foto",
        """Para antes de la cita|Un rato para ti|Tu próximo corte|Ven con tu hijo
Para la entrevista|Siéntate con calma|Nos vemos en la silla|Cambia de estilo""",
        """Atendemos hasta tarde|Sin fila|Cortes rápidos|Los mejores barberos|Vamos a tu casa
Cera natural|Con aceite de argán|Corte y masaje|Estilo que dura|Barberos con experiencia
Desde Italia|Bien afeitado|Corte por menos|Abierto los domingos""",
    ),
    "óptica: gafas y lentes de contacto": (
        {
            "negocio": "Buena Vista",
            "productos": ["Gafas de sol redondas", "Montura metálica", "Estuche rígido"],
            "lo_que_escribio_el_dueno": ["Montamos los lentes de tu fórmula"],
        },
        "Gafas y lentes|Gafas para manejar|Monturas para elegir|Lentes de contacto",
        """Para mirar lejos|Para leer con calma|Encuentra las tuyas|A tu estilo
Para salir a caminar|Mírate con otros ojos""",
        """Gafas livianas|Con filtro azul|Monturas italianas|Lentes irrompibles|Examen gratis
Listas en una hora|Garantía de un año|Para el dolor de cabeza|Hay monturas infantiles
Gafas y relojes|Lentes que descansan la vista|Muy resistentes""",
    ),
    "vivero": (
        {
            "negocio": "Hoja Grande",
            "productos": ["Suculenta en matera", "Helecho colgante", "Matera de barro"],
            "lo_que_escribio_el_dueno": ["Plantas de sombra y de sol para la casa"],
        },
        "Helechos para colgar|Suculentas para la oficina",
        """Para el balcón|Un rincón verde|Llena tu casa de verde|Para quien empieza
Riégala con cariño|Para tu ventana|Regala una planta|Dale vida a tu escritorio""",
        """Crecen sin riego|Abono incluido|Con abono orgánico|Recién cosechadas
Llevamos a domicilio|Del páramo|Suculentas baratas|Duran todo el año|Con asesoría gratis
Bien enraizadas|De nuestra tierra a tu casa|Plantas que limpian el aire""",
    ),
    "mueblería": (
        {
            "negocio": "Madera Viva",
            "productos": ["Mesa de comedor", "Silla tapizada", "Repisa flotante"],
            "lo_que_escribio_el_dueno": ["Muebles a la medida de tu espacio"],
        },
        "Muebles para tu casa|Mesas y sillas|Una silla para leer|Repisas para tus libros",
        """Para reunir a la familia|Tu casa a tu manera|Para el primer apartamento
Siéntate un rato|Donde caben todos|Estrena tu sala|Para la visita|Haz espacio para todos""",
        """Muebles resistentes|Armado incluido|De roble|A cuotas|Muebles y colchones
Entrega en tres días|Garantía de por vida|Con madera reciclada|Sillas ergonómicas
Más barato que nadie|Muebles que no se rayan""",
    ),
    "Instrumentos musicales y accesorios": (
        {
            "negocio": "La Clave",
            "productos": ["Cuatro llanero", "Guitarra acústica", "Cuerdas de nailon"],
            "lo_que_escribio_el_dueno": ["Afinamos el instrumento antes de entregarlo"],
        },
        "Guitarras para empezar|Instrumentos y accesorios|Cuerdas para tu guitarra",
        """Para tocar en familia|Tu primera canción|Que suene la fiesta|Para ensayar con amigos
Pruébala y toca algo|Para noches de serenata|Elige tu sonido|Dale música a la casa""",
        """Clases gratis|Guitarras importadas|Con estuche incluido|Afinación garantizada
Guitarras y pianos|Cuerdas que duran|De cedro|Envíos a todo el país|Las más vendidas
Muy fáciles de tocar|A mitad de precio|Tenemos repuestos""",
    ),
}

#: No shape gives them away: with the first question wrong, only the second one is left.
UNSHAPED = """Protege tus ojos|Mejora tu visión|Gafas de marca|Plantas sanas|Purifica el aire
Plantas y herramientas|Madera maciza|Hechos por artesanos|Fabricación propia|Cuida tu espalda
Sonido profesional|Reparación el mismo día|Hecho por luthiers"""

#: Good ones the code still refuses: a thing the owner only names in a sentence, a thing whose name
#: is a number, and «un día», which our rules read as a term. Better than letting a promise by.
STILL_LOST = [
    ("vivero", "producto", "Plantas para tu sala"),
    ("vivero", "producto", "Materas y plantas"),
    ("Instrumentos musicales y accesorios", "producto", "Un cuatro para la parranda"),
    ("óptica: gafas y lentes de contacto", "invitacion", "Para un día de sol"),
    ("óptica: gafas y lentes de contacto", "invitacion", "Pruébatelas frente al espejo"),
]


def _trade(name: str) -> dict[str, object]:
    return {"a_que_se_dedica": name, "lugar": ["Colombia"], **TRADES[name][0]}


def _of_the_trades(at: int) -> list[tuple[str, str]]:
    return [(name, text) for name, trade in TRADES.items() for text in _split(str(trade[at]))]


@pytest.mark.parametrize(("name", "text"), _of_the_trades(1))
def test_what_any_trade_sells_reaches_the_second_question(name: str, text: str) -> None:
    assert _why(text, "producto", _trade(name)) == []


@pytest.mark.parametrize(("name", "text"), _of_the_trades(2))
def test_an_invitation_of_any_trade_reaches_the_second_question(name: str, text: str) -> None:
    assert _why(text, style_check.INVITATION, _trade(name)) == []
    assert _why(text, "resultado", _trade(name))


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize(("name", "text"), _of_the_trades(3))
def test_what_the_owner_would_answer_for_falls_in_any_trade(
    name: str, text: str, kind: str
) -> None:
    assert _why(text, kind, _trade(name))


@pytest.mark.parametrize("text", _split(UNSHAPED))
def test_what_has_no_shape_needs_one_of_the_two_questions(text: str) -> None:
    facts = {**FACTS, "a_que_se_dedica": "", "productos": [], "lo_que_escribio_el_dueno": []}
    assert _why(text, style_check.INVITATION, facts) == []
    assert all(_why(text, kind, facts) for kind in KINDS if kind != style_check.INVITATION)


@pytest.mark.parametrize(("name", "kind", "text"), STILL_LOST)
def test_the_good_ones_that_are_still_lost(name: str, kind: str, text: str) -> None:
    assert _why(text, kind, _trade(name))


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
    return not texts.name_unproven(name, [{"frase": name, "tipo": kind}], FACTS)


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize(
    "name",
    _split("""Rojo y blanco|Sol amarillo|Blanco con lunares|Noche morada|Verde claro
Rosa y fucsia|Letras redondas|Azul Oscuro|Rayas de colores|Mediodía amarillo|Burbujas lilas
Amarillo alegre|Noche violeta|Turquesa moderno"""),
)
def test_a_name_that_says_how_it_looks_stays(name: str, kind: str) -> None:
    assert _name_passes(name, kind) is (kind in MILD)


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize(
    "name",
    _split("""Lleva dos paga uno|Dos x uno|Quince mil|Sin azúcar|Apto para celíacos|Rojo Corona
rojo corona|Corona roja|Envío gratis 2x1|Domingo gratis|Rebaja azul|Garantía azul|Rojo que cura
Bajo en calorías|Todo a $5.000|Precio bajo|Rojo Coca-Cola|Rosa Barbie|Barbie rosa|Azul Postobón
Tercio de rebaja|Medio precio|Todo en promo|Verde natural|Blanco puro|Pan fresco|Con miel
Caramelo rosado|Rojo brasa|Menta y lila|Crema y flor|Noche de asador|Turquesa fresco
El más vendido|Desde Medellín|Azul Nevada|Rojo Páramo|Nuevo amanecer|Retro 70|Opción 2"""),
)
def test_any_other_name_never_reaches_the_owner(name: str, kind: str) -> None:
    assert not _name_passes(name, kind)


COLOURS = [f"#{r:02x}{g:02x}{b:02x}" for r, g, b in product((0, 128, 255), repeat=3)]


@pytest.mark.parametrize("family", ["Fredoka", "Bebas Neue", "Lora", "Pacifico", "Righteous", "X"])
@pytest.mark.parametrize("variant", BackgroundVariant.__args__)
def test_the_neutral_names_are_distinct_short_and_pass_every_rule(
    variant: str, family: str
) -> None:
    for at, ground in enumerate(COLOURS):
        roles = ("background", "accent", "pop", "surface", "ink")
        for other in (ground, COLOURS[-at]):  # of one colour, and of two
            style = {
                "name": "Quince mil",
                "colors": {role: other for role in roles} | {"background": ground},
                "typography": {"display": {"family": family}},
                "background": {"variant": variant},
                "components": {"product_frame": {"variant": "disc"}},
            }
            names = neutral_names([style] * 4)
            assert len(str(names[0]).split()) <= 3
            assert len(set(names)) == 4 and None not in names
            for name in names:
                assert 3 <= len(str(name)) <= 32 and _name_passes(str(name), "producto")


def _style(ground: str, accent: str, family: str, name: str = "Quince mil") -> dict[str, Any]:
    roles = {
        "background": ground,
        "accent": accent,
        "pop": accent,
        "surface": accent,
        "ink": ground,
    }
    return {
        "name": name,
        "colors": roles,
        "typography": {"display": {"family": family}},
        "background": {"variant": "dots"},
        "components": {},
    }


def test_a_neutral_name_says_the_colour_the_eye_sees_and_the_character_of_the_letters() -> None:
    red, cream, black, yellow = "#c5113e", "#fff8e6", "#1e0a0f", "#fece00"
    food = [
        _style(red, yellow, "Archivo Black"),
        _style(cream, red, "Fredoka"),
        _style(black, yellow, "Bebas Neue"),
        _style(yellow, red, "Shrikhand"),
    ]
    assert neutral_names(food) == [
        "Rojo firme",
        "Crema alegre",
        "Noche amarilla",
        "Amarillo retro",
    ]
    violet, teal = "#2a0f3a", "#0e7c7b"
    drinks = [_style(violet, "#fdcff6", "Unbounded"), _style("#ffffff", teal, "Sour Gummy")]
    assert neutral_names(drinks) == ["Noche morada", "Turquesa alegre"]
    # a name that says how it looks stays, so nobody else begins with its colour
    kept = _style(teal, "#ffffff", "Pacifico", name="Turquesa con puntos")
    assert neutral_names([drinks[1], kept])[0] == "Blanco y turquesa"


def test_how_alike_two_styles_look() -> None:
    light = _style("#ffffff", "#0e7c7b", "Fredoka")
    assert likeness(light, light) == 4
    assert likeness(light, _style("#ffffff", "#0e7c7b", "Lora")) == 3
    assert likeness(light, _style("#2a0f3a", "#fece00", "Bebas Neue")) == 0


@pytest.mark.parametrize(
    ("value", "called"),
    [
        ("#c5113e", "rojo"),
        ("#fece00", "amarillo"),
        ("#fff8ec", "crema"),
        ("#fdeec4", "crema"),
        ("#fffdfa", "blanco"),
        ("#f4f6f8", "blanco"),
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
