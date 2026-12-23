"""What the owner says of the thing in the photo, in the sentence of its scene (m-25042550): under
the plain name of the thing, word for word and whole. The first six are the ones that the final exam
found with nothing for the customer. The labels are simulated: only a paid run says whether the
models give the right ones."""

from __future__ import annotations

import json
from dataclasses import replace
from typing import Any

import pytest

from qualify_api.creative.image_pipeline import style_layer
from qualify_api.creative.image_pipeline.style_layer import left_out, refilled, still_stands
from qualify_api.creative.image_pipeline.style_scene_thing import title_beside
from qualify_api.creative.image_pipeline.style_unit_labels import units_of
from qualify_api.creative.image_pipeline.style_units import Reading, read_units

from . import test_style_scene_clauses as clauses
from .test_image_style_run import (  # noqa: F401 - `on` and `no_generation` are autouse
    _missed,
    idea_scene,
    no_generation,
    on,
)
from .test_style_layer import _run, a_label
from .test_style_units import _idea

#: the sentence, what both models say that it is of, how the clauses after it are labelled, and
#: the title and the text of the image
SIX = [
    (
        "Una vitrina llena de aretes sobre terciopelo negro, y hasta el sábado el segundo par sale "
        "a mitad de precio",
        "Una vitrina llena de aretes",
        "cliente",
        "Aretes",
        "Hasta el sábado el segundo par sale a mitad de precio.",
    ),
    (
        "Una vela alta encendida junto a una bañera, para usar solo con un adulto cerca",
        "Una vela alta",
        "advertencia",
        "Vela alta",
        "Para usar solo con un adulto cerca.",
    ),
    (
        "Una barra de chocolate oscuro partida sobre papel dorado, con trazas de leche",
        "Una barra de chocolate oscuro",
        "advertencia",
        "Barra de chocolate oscuro",
        "Con trazas de leche.",
    ),
    (
        "Un tendedero con sábanas blancas moviéndose al viento, y los martes recogemos la ropa en "
        "tu casa",
        "sábanas blancas",
        "cliente",
        "Sábanas blancas",
        "Los martes recogemos la ropa en tu casa.",
    ),
    (
        "Un pan redondo recién cortado sobre una tabla de madera, sin leche, sin huevo ni "
        "conservantes",
        "Un pan redondo",
        "cliente",
        "Pan redondo",
        "Sin leche, sin huevo ni conservantes.",
    ),
    (
        "Una lámpara de papel encendida sobre una mesa de noche, para usar sin velas, sin telas "
        "encima ni bombillos calientes",
        "Una lámpara de papel",
        "advertencia",
        "Lámpara de papel",
        "Para usar sin velas, sin telas encima ni bombillos calientes.",
    ),
]
LAMP = SIX[-1][0]
OATS = "Unas galletas de avena apiladas en un plato, con trazas de nuez"


def _labels(text: str, said: str, kind: str) -> Any:
    """The scene is the first clause; what is for the customer needs it, as the models said."""
    fact = a_label(kind, depende=True)
    first = units_of([text], "", scene=True)[0].text

    def label(unit: str, _who: str) -> dict[str, Any]:
        return a_label("escena", said) if unit == first else fact

    return label


def _read(text: str, said: str = "", *, facts: tuple[int, ...] = (), **kinds: Any) -> Reading:
    """The first sentence with its clauses, the ones after the first for the customer unless
    `facts` says which, and more sentences of `rest`, by their kind."""
    rest = kinds.get("rest", {})
    units = units_of([" ".join([f"{text}.", *rest]) if rest else text], "", scene=True)
    labels = []
    for unit in units:
        mine = unit.place in facts if facts else unit.place > 0
        if unit.text in rest:
            labels.append(a_label(rest[unit.text]))
        elif mine:
            labels.append(a_label(kinds.get("fact", "cliente"), depende=True))
        else:
            labels.append(a_label("escena", said or " ".join(text.split()[:2])))
    reader = [kinds["reader"](one) for one in labels] if "reader" in kinds else labels
    return read_units(units, [labels], reader, no_product=kinds.get("no_product", True))


def _printed(reading: Reading) -> list[str]:
    return [" ".join(g.parts) for g in reading.groups if g.typed and g.readable]


# -- the six of the exam ---------------------------------------------------------------------


@pytest.mark.parametrize(("text", "said", "kind", "title", "fact"), SIX)
def test_the_piece_names_the_thing_and_says_the_fact_whole(
    text: str, said: str, kind: str, title: str, fact: str
) -> None:
    """Whatever the model wrote for a title, and with no second turn to repair it."""
    request, piece = _idea(text, "Un rato|para ti", "Un detalle que te acompaña")
    request = replace(request, scene_words=True)
    result, client = _run(request, piece, labels=_labels(text, said, kind))
    assert result.recipe, result.fallback_reason
    idea = result.content["idea"]
    assert idea["title"].replace("|", " ") == title
    # a warning goes in the first place where it is whole
    assert fact in (idea["text"], idea.get("note")) and "Un rato" not in str(idea)
    assert result.safe_title and len(client.requests) == 1  # the program's, not the model's
    # nothing else of the scene, nothing left to tell, and it still holds when it is drawn later
    assert left_out(request, result.recipe, result.content, result.labels) == []
    kept = (result.recipe, result.written, result.phrases)
    assert still_stands(request, *kept, result.labels)
    assert refilled(request, *kept, style_layer.data_behind(request), result.labels)
    drawn = json.dumps(result.written, ensure_ascii=False)
    for seen in ("vitrina", "terciopelo", "bañera", "dorado", "tendedero", "viento"):
        assert seen not in drawn
    for seen in ("tabla", "recién", "encendida", "noche", "rato"):
        assert seen not in drawn


def test_the_piece_with_its_fact_is_drawn_with_the_style(monkeypatch) -> None:
    text, said, kind, _title, fact = SIX[4]
    scene = idea_scene(monkeypatch, text, _labels(text, said, kind), idea__kicker="")
    outcome = scene.make()
    params = outcome.media[0].params
    assert _missed(outcome) is None and "layer_left_out" not in params
    assert params["layer_prompt_version"] == style_layer.STYLE_PROMPT_VERSION == "capa-estilo-v14"
    idea = scene.still.requests[0].content["idea"]
    assert (idea["title"].replace("|", " "), idea["text"]) == ("Pan redondo", fact)


# -- what stays closed -----------------------------------------------------------------------


def _cases(test: Any) -> list[Any]:
    return list(test.pytestmark[0].args[1])


@pytest.mark.parametrize(
    ("text", "facts"),
    _cases(clauses.test_in_doubt_nothing_of_it_is_printed_and_the_owner_reads_it_whole),
)
@pytest.mark.parametrize("kind", ["cliente", "advertencia"])
def test_what_was_closed_stays_closed_beside_the_thing(text: str, facts: Any, kind: str) -> None:
    reading = _read(text, facts=facts, fact=kind)
    assert _printed(reading) == [] and reading.thing() == ""


@pytest.mark.parametrize(
    "scene", _cases(clauses.test_a_scene_that_may_limit_the_fact_is_never_left_out)
)
@pytest.mark.parametrize("kind", ["cliente", "advertencia"])
@pytest.mark.parametrize(
    "fact",
    [
        "2x1 en cervezas",
        "sin azúcar",
        "con trazas de nuez",
        "para usar sin velas",
        "hasta el sábado el segundo par sale a mitad de precio",
        "los martes recogemos la ropa",
    ],
)
def test_the_limit_of_a_scene_never_opens_it(scene: str, fact: str, kind: str) -> None:
    said = " ".join(scene.split()[:2])
    for shared in (said, scene):
        reading = _read(f"{scene}, {fact}", shared, fact=kind)
        assert _printed(reading) == [] and reading.thing() == ""


@pytest.mark.parametrize(
    ("text", "said"),
    [
        ("Una lámpara encendida de noche, para usar sin velas", "Una lámpara"),
        ("Un pan y un café en la barra, sin azúcar", "Un pan"),  # which of them?
        ("Un vaso de jugo, unas flores, sin azúcar", "Un vaso de jugo"),
        ("Una torta con fresas, sin gluten", "Una torta"),
        ("Una mesa con galletas, sin gluten", "galletas"),
        ("Una mano sosteniendo un helado, sin azúcar", "un helado"),
        ("Una moto en el taller, y los sábados la revisamos", "Una moto"),
        ("Una moto en el taller, y los viernes queremos vender más", "Una moto"),
        ("Un pan en la mesa, para mayores de edad", "Un pan"),
        ("Un pan en la mesa, sin huevo, unas flores", "Un pan"),  # something after it
        ("Un pan en la mesa, sin huevo", "Una mesa redonda"),  # no words of both
        # what it is called would say that it is what it is not
        ("Un collar de oro falso, con caja de regalo", "Un collar de oro falso"),
        ("Un bolso de cuero sintético en una silla, sin costuras", "Un bolso de cuero"),
    ],
)
def test_in_any_other_doubt_it_stays_closed(text: str, said: str) -> None:
    reading = _read(text, said, facts=(1,) if "unas flores" in text and "huevo" in text else ())
    assert _printed(reading) == [] and reading.thing() == ""


BREAD = "Un pan redondo sobre una tabla, sin huevo"


def test_both_models_have_to_agree_on_each_clause() -> None:
    assert _read(BREAD, "Un pan redondo").thing() == "Pan redondo"
    for kind in ("escena", "app", "privado"):
        swap = lambda one, kind=kind: {**one, "tipo": kind if one["depende"] else one["tipo"]}  # noqa: E731
        reading = _read(BREAD, "Un pan redondo", reader=swap)
        assert _printed(reading) == [] and reading.thing() == ""


@pytest.mark.parametrize("kind", ["privado", "app"])
def test_a_note_or_an_order_in_the_sentence_never_opens_it(kind: str) -> None:
    for text in (
        "Un pan redondo sobre una tabla, sin huevo, nos lo deben",
        "Un pan redondo sobre una tabla, nos lo deben, sin huevo",
    ):
        units = units_of([text], "", scene=True)
        labels = [
            a_label("escena", "Un pan redondo")
            if unit.place == 0
            else a_label(kind if "deben" in unit.text else "cliente")
            for unit in units
        ]
        reading = read_units(units, [labels], labels, no_product=True)
        assert _printed(reading) == [] and reading.thing() == ""


@pytest.mark.parametrize("kind", ["cliente", "consejo", "advertencia", "escena", "app", "privado"])
def test_only_with_no_product_and_no_other_sentence(kind: str) -> None:
    """Whatever its label is, another sentence may be of the same thing, or take back the fact."""
    assert _read(BREAD, "Un pan redondo", no_product=False).thing() == ""
    for text, fact, other in (
        (BREAD, "sin huevo", "Abrimos los domingos."),
        (BREAD, "sin huevo", "Con luz de tarde."),
        (
            "Unas galletas sobre un plato, sin gluten",
            "sin gluten",
            "Ojo que sí tienen trazas de trigo.",
        ),
    ):
        said = "Unas galletas" if "galletas" in text else "Un pan redondo"
        assert _printed(_read(text, said)) == [fact]
        reading = _read(text, said, rest={other: kind})
        assert reading.thing() == "" and fact not in "".join(_printed(reading))


def test_a_private_note_beside_it_is_not_printed() -> None:
    note = "Todavía le debemos la harina al proveedor"
    request, piece = _idea(f"{BREAD}. {note}.", "Un rato|para ti", "")
    kinds = _labels(BREAD, "Un pan redondo", "cliente")
    labels = lambda text, who: a_label("privado") if note in text else kinds(text, who)  # noqa: E731
    result, _client = _run(replace(request, scene_words=True), piece, labels=labels)
    drawn = json.dumps(result.written, ensure_ascii=False)
    assert result.recipe and "huevo" not in drawn  # nor the fact, with another sentence beside it
    assert "harina" not in drawn and "proveedor" not in drawn


# -- every word has to be known ----------------------------------------------------------------

#: What a review printed wrong with both models right (m-25042550): the name without a word that
#: matters, a fact of a person or of an animal, two things, and what it is made of taken back.
REVIEWED = [
    "Una pizza personal en la mesa, con bebida gratis",
    "Una pizza familiar en la mesa, con bebida gratis",
    "Unos zapatos infantiles en una silla, con caja de regalo",
    "Un perro caliente en un plato, con bebida gratis",
    "Un agua oxigenada en la mesa, sin alcohol",
    "Un celular usado sobre la mesa, con garantía",
    "Un reloj réplica sobre terciopelo, con garantía",
    "Un champú veterinario en una repisa, sin sal",
    "Una torta frita en un plato, sin huevo",
    "Una crema dental en una repisa, sin alcohol",
    "Un vestido alquilado en un perchero, con garantía",
    "Una leche materna en la mesa, sin lactosa",
    "Una pizza grande en la mesa, con bebida gratis",
    "Una torta de chocolate vegana en la mesa, con bebida gratis",
    "Una torta deliciosa de chocolate en la mesa, sin huevo",  # its name would lose what it is of
    "Unas uñas rojas sobre una toalla, con esmalte de larga duración",
    "Unas uñas rojas sobre una toalla, sin alcohol",
    "Una pareja en la playa, con todo incluido",
    "Una pareja en la mesa, con bebida gratis",
    "Una clienta feliz en el salón, sin canas",
    "Una clienta feliz en una silla, con bebida gratis",
    "Un perro durmiendo en su cama, con funda lavable",
    "Un perro en la cama, con funda lavable",
    "Un mecánico revisando un carro, con garantía",
    "Un gato junto a una bolsa de alimento, sin granos",
    "Una modelo usando un vestido, sin costuras",
    "Una muchacha tomando café, sin azúcar",
    "Un pan junto a una torta, sin huevo",
    "Una torta tapando un pan, sin huevo",
    "Una torta en la mesa, unas galletas, sin huevo",
    "Una torta en la mesa con unas galletas, sin huevo",
    "Una vitrina llena de galletas en la mesa, sin gluten",  # of the cookies, or of the showcase
    "Una cadena de oro en imitación sobre terciopelo, con caja de regalo",
    "Una cadena de oro réplica sobre terciopelo, con caja de regalo",
    "Una cadena de oro laminado sobre terciopelo, con caja de regalo",
    "Una cadena bañada en oro sobre terciopelo, con caja de regalo",
    "Una cadena de oro sobre terciopelo, enchapada, con caja de regalo",
    "Una cadena de oro sobre terciopelo, de fantasía, con caja de regalo",
    "Una cadena de oro de fantasía sobre terciopelo, con caja de regalo",
    "Un bolso de cuero plástico en una silla, con caja de regalo",
    "Un vestido en seda sobre la cama, con garantía",
    "Un collar de oro de 18 quilates sobre terciopelo, con garantía",
    "Una lámpara partida en el piso, con garantía",  # it is broken
    # a branch of the business
    "Una torta en la sede norte, con bebida gratis",
    "Una torta en el local de Chapinero, con bebida gratis",
    "Una torta en la mesa de la sede norte, con bebida gratis",
    "Una torta en la mesa, en el local de Chapinero, con bebida gratis",
    "Una vitrina llena de aretes en la sede norte, los lunes el segundo par sale a mitad de precio",
]
#: what is for us or about the photo, or half of something, beside a scene where every word is known
OF_US = [
    "sin letras encima",
    "con poca luz",
    "con espacio arriba",
    "para publicar mañana",
    "para mandar al proveedor",
    "para usar mañana",
    "para usar con poca luz",
    "compramos la masa congelada",
    "ganamos muy poco",
    "los lunes compramos la harina",
    "los martes recogemos la harina",
    "los martes entregamos el pedido al proveedor",
    "los martes recogemos",
    "sin",
    "sin leche y",
    "con garantía de palabra",
    "con trazas",
    "con caja de",
]


def _never(text: str, kind: str) -> None:
    """Nothing of it is printed, whatever thing the models say that it is of."""
    units = units_of([text], "", scene=True)
    first = units[0].text
    words = first.split()
    nouns = [w for w in words if len(w) > 2]
    facts = (units[-1].place,)
    for said in (first, " ".join(words[:2]), " ".join(words[:3]), *nouns):
        reading = _read(text, said, facts=facts, fact=kind)
        assert _printed(reading) == [] and reading.thing() == "", (text, said)
    swap = lambda one: {**one, "palabras": words[-1]} if one["tipo"] == "escena" else one  # noqa: E731
    reading = _read(text, first, facts=facts, fact=kind, reader=swap)  # each says a thing
    assert _printed(reading) == [] and reading.thing() == ""


@pytest.mark.parametrize("kind", ["cliente", "advertencia", "consejo"])
@pytest.mark.parametrize("text", REVIEWED)
def test_a_word_that_is_not_known_closes_the_sentence(text: str, kind: str) -> None:
    _never(text, kind)


@pytest.mark.parametrize("kind", ["cliente", "advertencia", "consejo"])
@pytest.mark.parametrize("fact", OF_US)
def test_a_fact_that_is_not_known_is_not_printed(fact: str, kind: str) -> None:
    _never(f"Un pan redondo sobre una tabla, {fact}", kind)


@pytest.mark.parametrize(
    ("scenes", "shared", "name"),
    [
        (["Una vitrina llena de aretes sobre terciopelo"], "Una vitrina llena de aretes", ""),
        (
            ["Una deliciosa torta de avena en la mesa"],
            "Una deliciosa torta",
            "torta de avena",
        ),
        (["Una torta deliciosa en la mesa"], "Una torta deliciosa", "torta"),
        (["Unos zapatos rojos en una silla"], "Unos zapatos", "zapatos rojos"),
        (["Unos ZAPATOS rojos en una silla"], "zapatos", "ZAPATOS rojos"),
        (["Un vaso de agua de coco"], "Un vaso de agua de coco", "vaso de agua de coco"),
        (["Un pan", "recién cortado", "sobre una tabla"], "Un pan", "pan"),
        (["Una lampara de papel encendida"], "Una lampara", "lampara de papel"),
        (["Un vaso en la mesa"], "Un vaso", ""),  # of what?
        (["Un vaso de papel en la mesa"], "Un vaso de papel", ""),
        (["Un pan sobre una tabla"], "una tabla", ""),  # both say another thing
        (["Un pan", "unas flores"], "Un pan", ""),
        (["Un dulce típico en la mesa"], "Un dulce típico", ""),
        (["Una crema hipoalergénica en un tarro"], "Una crema hipoalergénica", ""),
        (["Un jabón natural de avena"], "Un jabón natural de avena", ""),
        (["Una torta sin gluten en la mesa"], "Una torta sin gluten", ""),
        (["Unas velas aromáticas encendidas"], "velas aromáticas", ""),
        (["Una"], "Una", ""),
        ([""], "", ""),
    ],
)
def test_the_name_has_every_word_that_matters(scenes: list[str], shared: str, name: str) -> None:
    """Only praise and how the thing is for now go out of it; with any other word there is none."""
    assert title_beside(scenes, "sin azúcar", shared) == name


@pytest.mark.parametrize(
    "fact",
    [
        "sin leche ni huevo",
        "sin gluten, sin lactosa",
        "con trazas de nuez y de maní",
        "con bebida gratis",
        "con funda lavable",
        "con caja de regalo",
        "para usar sin velas",
        "hasta el 30 de junio el segundo par sale a mitad de precio",
        "hoy te entregamos tu pedido a domicilio",
        "los lunes 20 % de descuento",
        "los martes recogemos la ropa en tu casa",
    ],
)
def test_what_is_known_opens_it(fact: str) -> None:
    scene = ["Una almohada blanca sobre la cama"]
    assert title_beside(scene, fact, "Una almohada") == "almohada blanca"


def test_the_titles_of_the_scenes_that_already_went_are_the_same() -> None:
    for text, said in ((clauses.TABLE, "Una mesa"), (clauses.HONEY, "Un frasco de miel")):
        request, piece = _idea(text, "|".join([said, ""]), "")
        labels = clauses._labels("cliente", said)
        result, _client = _run(replace(request, scene_words=True), piece, labels=labels)
        title = result.content["idea"]["title"].replace("|", " ").strip()
        assert title == said, result.fallback_reason


@pytest.mark.parametrize(
    "fact",
    [
        "los martes entregamos la",
        "los martes lavamos en",
        "los martes recogemos la ropa en tu",
        "para usar con agua y sin",
        "para usar solo con un",
    ],
)
def test_a_fact_that_does_not_end_is_closed(fact: str) -> None:
    assert not title_beside(["Una lámpara en la mesa"], fact, "lámpara")


def test_the_same_facts_open_when_they_end() -> None:
    for fact in ("los martes entregamos la ropa", "para usar con agua y sin velas"):
        assert title_beside(["Una lámpara en la mesa"], fact, "lámpara")
