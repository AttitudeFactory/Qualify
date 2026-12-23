"""What the blind grading of the style's texts asked for (m-25042550): an owner's tip said between
two texts, a seal that explains itself, no loose opening hours and no title that promises a content
the piece does not have."""

from __future__ import annotations

import copy
from typing import Any

import pytest
from qualify_creative.brand_system.ported_v0 import BrandVisualSystem

from qualify_api.creative.image_pipeline.layer import BUSINESS_INFO, FREE_IDEA, BusinessFacts
from qualify_api.creative.image_pipeline.style_check import judge
from qualify_api.creative.image_pipeline.style_layer import (
    data_behind,
    drawable_document,
    offers,
    refilled,
    still_stands,
)
from qualify_api.creative.image_pipeline.style_text_rules import (
    about_visiting,
    announces,
    unnamed_measure,
)

from .test_style_layer import PROPOSAL, _check, _hero, _request, _response, _run, _style

TIP = "con esta sequía riega tus helechos dos veces por semana y límpiales las hojas, no de noche"


def _judged(text: str, data: dict[str, str], *beside: str) -> bool:
    return judge(text, [{"frase": text, "tipo": "producto"}], data, beside=beside).accepted


def _wrote(text: str) -> dict[str, str]:
    return {"lo_que_escribio_el_dueno": text}


@pytest.mark.parametrize(
    ("owner", "title", "text"),
    [
        (TIP, "Riega tus helechos", "Dos veces por semana."),
        (
            "lava la lana con agua fría y jabón suave",
            "Lava la lana",
            "Con agua fría y jabón suave.",
        ),
        ("engrasa la cadena de tu bici en seco", "Engrasa la cadena", "En seco."),
        ("guarda el pan en una bolsa de tela", "Guarda el pan", "En una bolsa de tela."),
        (
            "riega el cactus temprano, no al mediodía",
            "Riega el cactus",
            "Temprano, no al mediodía.",
        ),
    ],
)
def test_a_tip_can_be_said_between_two_texts(owner: str, title: str, text: str) -> None:
    data = _wrote(owner)
    assert _judged(title, data, text) and _judged(text, data, title)
    if "con esta sequía" not in owner:
        assert not _judged(title, data, "Para tu casa.")  # and never without the rest


@pytest.mark.parametrize(
    ("owner", "text", "beside"),
    [
        # what a customer can hold the business to says its condition in the same sentence
        ("Envío gratis en compras desde 80.000", "Envío gratis", "En compras desde 80.000"),
        ("10 % de descuento pagando en efectivo", "10 % de descuento", "Pagando en efectivo"),
        ("Clase de prueba para nuevos clientes", "Clase de prueba", "Para nuevos clientes"),
        ("Cambiamos tu aceite en la sede norte", "Cambiamos tu aceite", "En la sede norte"),
        ("Atendemos con cita los sábados", "Atendemos los sábados", "Con cita"),
        ("Encarga tu torta con 3 días de anticipación", "Encarga tu torta", "Con 3 días"),
        ("Pan sin azúcar para celíacos con receta propia", "Pan sin azúcar", "Con receta propia"),
        ("Dale el jarabe a tu hijo con dosis del médico", "Dale el jarabe", "Con dosis del médico"),
        # the other text says something else, denies it, or has another number
        ("riega el cactus los lunes, no al mediodía", "Riega el cactus", "Los lunes, al mediodía"),
        ("riega el cactus 2 veces por semana", "Riega el cactus", "3 veces por semana"),
        ("lava la lana con agua fría", "Lava la lana", "Con bebidas frías"),
        # neither text can prove what the owner did not say
        ("lava la lana con agua fría", "Lava la seda", "Con agua fría"),
        ("lava la lana con agua fría", "Lava la lana y brilla", "Con agua fría"),
    ],
)
def test_what_is_not_a_tip_or_is_not_said_stays_out(owner: str, text: str, beside: str) -> None:
    assert not _judged(text, _wrote(owner), beside)


def test_only_what_the_owner_typed_or_describes_is_a_tip() -> None:
    said, rest = "Muestras de tela", "Con el catálogo"
    for key, true in (("lo_que_escribio_el_dueno", True), ("rubro", False)):
        assert _judged(said, {key: "Muestras de tela con el catálogo"}, rest) is true


@pytest.mark.parametrize(
    ("owner", "text", "true"),
    [
        ("engrasa la cadena de tu bici", "Engrasa la cadena", True),
        ("con este frío abriga a tu gato", "Abriga a tu gato", True),
        ("con este cupón llévate dos tazas", "Llévate dos tazas", False),
        ("engrasa la cadena con guantes", "Engrasa la cadena", False),
        ("riega el cactus 2 veces por semana", "Riega el cactus", False),
        ("si llueve guarda el cactus", "Guarda el cactus", False),
    ],
)
def test_whose_it_is_and_the_weather_may_be_left_out(owner: str, text: str, true: bool) -> None:
    assert _judged(text, _wrote(owner)) is true


@pytest.mark.parametrize(
    ("text", "owner", "true"),
    [
        ("Encárgala con 3 días de anticipación", "Se encarga con 3 días de anticipación.", True),
        ("Encárgala hoy mismo con 1 día", "Se encarga con 3 días de anticipación.", False),
        ("Encárgala para mañana", "Se encarga con 3 días de anticipación.", False),
        ("Cámbialo", "Cambia de color.", False),  # a return, not what the thing does
        ("Devuélvelo sin costo", "Devuelve el brillo.", False),
        ("Va al centro de la mesa", "Torta de coco.", True),
        ("Estamos en el centro", "Torta de coco.", False),
        ("Ponla en el centro comercial", "Torta de coco.", False),
        ("Consejo", "Torta de coco.", True),
        ("Consejo médico", "Torta de coco.", False),
    ],
)
def test_the_owners_verb_with_its_pronoun_and_what_states_nothing(
    text: str, owner: str, true: bool
) -> None:
    kind = "producto" if text != "Va al centro de la mesa" else "invitacion"
    listed = [{"frase": text, "tipo": kind}]
    assert judge(text, listed, {"descripcion_del_producto": owner}).accepted is true


@pytest.mark.parametrize(
    ("seal", "owner", "loose"),
    [
        ("40 cm", "Tapa redonda de 40 cm.", True),
        ("40 cm", "Alto total: 40 cm. Tapa de vidrio.", True),
        ("40 cm", "Base de 40 cm y tapa de vidrio.", True),
        ("40 centímetros", "Base de 40 cm.", True),
        ("2 kg", "Aguanta 2 kg por entrepaño.", True),
        ("6 horas", "Batería de 6 horas.", True),
        ("280 g", "Rellena de carne. 280 g.", False),
        ("280 g", "Frasco de 280 g.", False),
        ("280 gramos", "Peso neto: 280 g", False),
        ("40 cm", "Mide 40 cm.", False),
        ("500 g", "Café Alto Cerro 500 g", False),  # its product's name
        ("12 porciones", "Molde alto para 12 porciones", False),
        ("300 ml", "Botella con tapa de 300 ml", False),
    ],
)
def test_a_measure_that_does_not_say_of_what(seal: str, owner: str, loose: bool) -> None:
    assert unnamed_measure(seal, [owner], ["Café Alto Cerro 500 g"]) is loose


def test_a_seal_that_measures_a_part_gives_way_to_the_owners_words() -> None:
    told = {"product_description": "Asiento de 45 cm y respaldo curvo."}
    result, client = _run(_request(**told), _response(_hero(product__description="")))
    assert result.recipe == "product_hero" and len(client.requests) == 1
    assert "stamp" not in result.content["product"]
    assert result.content["product"]["description"] == told["product_description"]
    assert "does not say what it measures" in result.why_dropped["product.stamp"]
    # a text that already names the part stays
    piece = _hero(product__description="Con respaldo curvo.")
    result, _ = _run(_request(**told), _response(piece))
    assert result.content["product"]["description"] == "Con respaldo curvo."


def _story(topic: str, facts: BusinessFacts, **base: Any) -> Any:
    doc = copy.deepcopy(PROPOSAL)
    doc["recipes"] |= {"story": "story.half_photo"}
    values = {"piece_type": FREE_IDEA, "format": "9:16", "price_line": "", "products": ()}
    values |= {"topic": topic, "facts": facts} | base
    style = _style(library_version=3, doc=doc)
    words = {"product_description": "", "product": None, "owner_words": (topic,)}
    return _request(values, style=style, **words)


def _hours_of(request: Any) -> Any:
    system = BrandVisualSystem.model_validate(drawable_document(request.style))
    [story] = [o for o in offers(request, system)[0] if o.recipe == "story"]
    return story.server.get("story.hours")


def test_loose_hours_only_when_the_idea_is_about_visiting_and_with_their_word() -> None:
    facts = BusinessFacts(hours="8 a. m. a 6 p. m.")
    assert _hours_of(_story("Cómo cuidar tus helechos", facts)) is None
    assert _hours_of(_story("Ven a conocer los helechos", facts)) == "Abierto: 8 a. m. a 6 p. m."
    said = BusinessFacts(hours="Atendemos de 8 a 6")
    assert _hours_of(_story("Ven a conocer los helechos", said)) == "Atendemos de 8 a 6"
    # too long with its word: left out, never alone
    long = BusinessFacts(hours="Lunes a viernes de 8 a. m. a 6 p. m. y sábados")
    assert _hours_of(_story("Ven a conocer los helechos", long)) is None


@pytest.mark.parametrize(
    ("brief", "visiting"),
    [
        ("Este domingo sí abrimos", True),
        ("Haz tu pedido por la tarde", True),
        ("Encarga la torta con tiempo", True),
        ("Reserva tu mesa", True),
        ("Dónde estamos", True),
        ("Cómo cuidar tus helechos", False),
        ("Cinco errores al lavar la lana", False),
        ("Revisa el freno de tu bici", False),
    ],
)
def test_what_a_brief_about_visiting_says(brief: str, visiting: bool) -> None:
    assert about_visiting([brief]) is visiting


@pytest.mark.parametrize(
    ("title", "promises"),
    [
        ("Cinco errores al lavar la lana", True),
        ("Lo que debes saber de la lana", True),
        ("¿Tu lana se encoge?", True),
        ("Cómo lavar la lana", True),
        ("Por qué se encoge la lana", True),
        ("El secreto de la lana", True),
        ("Los mejores trucos para la lana", True),
        ("Lavar la lana", False),
        ("Lava la lana con agua fría", False),
        ("Cuando llueve, guarda la lana", False),
        ("Tu bici lista para rodar", False),
        ("Que tu lana dure", False),
        ("A un paso de tu casa", False),
    ],
)
def test_what_a_title_announces(title: str, promises: bool) -> None:
    assert announces(title) is promises


def _titled(one: str, two: str, **rest: str) -> Any:
    title = {"linea_1": one, "linea_2": two}
    piece = {"receta": "story", "story__kicker": "", "story__title": title, "ticker": []}
    return _response(piece | {"story__ticker": []} | rest)


def test_a_title_that_promises_what_the_piece_does_not_have_is_written_again() -> None:
    request = _story("Cuatro errores al lavar la lana", BusinessFacts())
    promise = _titled("Cuatro errores", "al lavar la lana")
    result, client = _run(request, promise, _titled("Lavar", "la lana"))
    assert result.content["story"]["title"] == "Lavar|la lana" and result.repairs == 1
    assert "announces" in str(client.requests[1]["messages"][-1])
    # neither the announcement said again nor an invitation is a content
    for kicker in ("Al lavar la lana", "Guarda la lana"):
        again = _titled("Cuatro errores", "al lavar la lana", story__kicker=kicker)
        result, _ = _run(request, again, again)
        assert result.recipe is None, kicker


def test_a_title_that_promises_stays_when_the_piece_gives_one_of_its_items() -> None:
    topic = "Dos errores al lavar la lana: agua caliente y secarla al sol"
    piece = _titled("Dos errores", "al lavar la lana", story__kicker="Agua caliente")
    result, client = _run(_story(topic, BusinessFacts()), piece)
    assert result.content["story"]["title"] == "Dos errores|al lavar la lana"
    assert len(client.requests) == 1
    # an hours recipe answers its own question
    about = {"piece_type": BUSINESS_INFO, "products": (), "price_line": ""}
    hours = _request({**about, "topic": "¿Cuándo abrimos?"}, product=None)
    title = {"linea_1": "¿Cuándo", "linea_2": "abrimos?"}
    result, _ = _run(hours, _response({"receta": "hours", "hours__title": title}))
    assert result.recipe == "hours" and result.repairs == 0


def test_a_title_cut_in_a_bad_place_is_cut_again_for_free() -> None:
    one, two = "Lava", "la lana con agua fría y jabón"
    request = _story("lava la lana con agua fría y jabón", BusinessFacts())
    result, client = _run(request, _titled(one, two))
    lines = result.content["story"]["title"].split("|")
    assert " ".join(lines) == f"{one} {two}" and len(client.requests) == 1
    assert max(map(len, lines)) < len(two)


def test_a_text_that_leaned_on_another_goes_with_it() -> None:
    """The kicker said the rest of the tip: without it the title is half a tip."""
    topic = "lava la lana con jabón suave"
    request = _story(topic, BusinessFacts())
    piece = _titled("Lava", "la lana", story__kicker="Con jabón suave")
    claims = ("Lava la lana", "Con jabón suave")
    result, _ = _run(request, piece, check=lambda k: _check(k, claims))
    assert result.recipe == "story" and result.written["story.kicker"] == "Con jabón suave"
    behind = data_behind(request)
    assert refilled(request, "story", result.written, result.phrases, behind) is not None
    alone = {k: v for k, v in result.written.items() if k != "story.kicker"}
    assert still_stands(request, "story", result.written, result.phrases)
    assert not still_stands(request, "story", alone, result.phrases)
