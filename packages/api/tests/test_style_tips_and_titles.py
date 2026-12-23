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
    with_its_word,
)
from qualify_api.creative.image_pipeline.style_unit_labels import units_of
from qualify_api.creative.image_pipeline.style_units import Reading, read_units

from .test_style_layer import PROPOSAL, _hero, _request, _response, _run, _style, a_label


def _says(**labels: dict[str, Any]) -> Any:
    """What both models say of the sentences that have each word; the rest are for a customer."""

    def said(text: str, _who: str) -> dict[str, Any]:
        return next((label for word, label in labels.items() if word in text), a_label())

    return said


def _judged(text: str, data: dict[str, str], *, kind: str = "producto") -> bool:
    return judge(text, [{"frase": text, "tipo": kind}], data, in_a_piece=True).accepted


def _advised(owner: str, subject: str = "", *, typed: bool = True, first: str = "") -> Reading:
    """What both models say of an advice of the owner's; each sentence leans on the one before.
    `first`: the kind of the first one, when it advises nothing."""
    units = units_of([owner] if typed else [], "" if typed else owner)
    labels = [a_label("advertencia", subject, depende=i > 0) for i, _ in enumerate(units)]
    if first:
        labels = [a_label(first), *(a_label("consejo") for _ in units[1:])]
    return read_units(units, [labels], labels)


def _idea(owner: str, *texts: str, subject: str = "") -> bool:
    """Whether an idea may say `texts` of what the owner advises."""
    reading, texts = _advised(owner, subject), dict(enumerate(texts))
    return not any(reading.problems(texts).values())


def _product(description: str, texts: tuple[str, ...], kind: str, **labels: Any) -> bool:
    """Whether a product's piece may say `texts` of its description."""
    reading = _advised(description, typed=False, **labels)
    data = {"descripcion_del_producto": reading.said(typed=False)}
    refused = any(reading.problems(dict(enumerate(texts))).values())
    return not refused and all(_judged(t, data, kind=kind) for t in texts)


@pytest.mark.parametrize("kind", ["producto", "invitacion"])  # whatever the model reads in it
@pytest.mark.parametrize(
    ("owner", "texts"),
    [
        (
            "lava la ropa blanca con cloro y la negra con vinagre",
            ("Lava la negra con cloro", "Y la blanca con vinagre"),
        ),
        (
            "lava la ropa blanca con cloro y la negra con vinagre",
            ("Lava la negra con cloro y la blanca con vinagre",),
        ),
        ("No saques a tu perro con este calor", ("No saques a tu perro",)),
        ("No saques a tu perro con este calor", ("Saca a tu perro con este calor",)),
        ("usa cloro solo en la ropa blanca", ("Usa cloro en la ropa blanca",)),
        ("usa cloro solo en la ropa blanca", ("Usa cloro", "Solo en la ropa blanca")),
        ("si llueve guarda el cactus", ("Guarda el cactus",)),
        ("riega el cactus solo si la tierra está seca", ("Riega el cactus", "La tierra está seca")),
        ("ponle cloro y enjuágalo bien", ("Ponle cloro",)),
        ("Ponle cloro. Enjuágalo bien.", ("Ponle cloro",)),
        ("Diluye el ácido en agua. Aplícalo en el piso.", ("Aplícalo en el piso",)),
        ("no mezcles cloro con vinagre", ("Mezcla cloro con vinagre",)),
        ("no mezcles cloro con vinagre", ("Cloro con vinagre",)),
        ("nunca mezcles cloro con vinagre", ("Cloro y vinagre",)),
        ("hierve la yuca antes de freírla", ("Hierve la yuca",)),
        ("hierve la yuca antes de freírla", ("Fríe la yuca",)),
        (
            "remoja los frijoles doce horas y cocínalos sin sal",
            ("Remoja los frijoles y cocínalos sin sal",),
        ),
        (
            "cocina el pollo 40 minutos y la yuca 20 minutos",
            ("Cocina la yuca 40 minutos", "Y el pollo 20 minutos"),
        ),
        ("cocina el pollo 40 minutos y la yuca 20 minutos", ("Cocina el pollo 20 minutos",)),
        ("dale agua fresca a tu gato y nunca leche", ("Dale agua fresca a tu gato",)),
        ("dale agua fresca a tu gato y nunca leche", ("Dale leche a tu gato",)),
        ("dale croquetas al perro y atún al gato", ("Dale atún al perro", "Y croquetas al gato")),
        ("baña al perro con agua tibia y al gato en seco", ("Baña al gato con agua tibia",)),
        (
            "riega el helecho cada día y el cactus cada mes",
            ("Riega el cactus cada día", "Y el helecho cada mes"),
        ),
        ("riega el helecho cada día y el cactus cada mes", ("Riega el cactus cada día",)),
        ("abona la orquídea en primavera, menos en flor", ("Abona la orquídea en primavera",)),
        ("aplica el tinte después de la prueba de alergia", ("Aplica el tinte",)),
        ("aplica el tinte en el pelo y el aceite en la piel", ("Aplica el tinte en la piel",)),
        ("aplica el ácido de noche y el protector de día", ("Aplica el ácido de día",)),
        ("deja la mascarilla 10 minutos y la tinta 30", ("Deja la mascarilla 30 minutos",)),
        ("exfolia el rostro una vez por semana", ("Exfolia el rostro",)),
        ("exfolia el rostro una vez por semana", ("Exfolia el rostro", "Una vez por semana")),
        ("espolvorea la canela al final y desmolda el pan en frío", ("Espolvorea la canela",)),
        ("espolvorea la canela al final y desmolda el pan en frío", ("Desmolda el pan al final",)),
        (
            "desmancha el mantel con limón y el sofá con talco",
            ("Desmancha el sofá con limón", "Y el mantel con talco"),
        ),
        (
            "Errores al lavar la lana: agua caliente y secarla al sol",
            ("Lavar la lana", "Agua caliente"),
        ),
        ("Lava la lana con agua fría. Nunca en secadora.", ("Lava la lana con agua fría",)),
        ("Con la ropa seca, plánchala a baja temperatura", ("Plánchala a baja temperatura",)),
        (
            "con este calor riega tus plantas tres veces al día",
            ("Riega tus plantas tres veces al día",),
        ),
        ("no uses aceite caliente en la piel", ("Aceite caliente en la piel",)),
        ("las toallas solo se lavan con agua tibia", ("Las toallas se lavan con agua tibia",)),
        ("la crema roja es para manos y la azul para pies", ("La crema roja es para pies",)),
        ("no apliques limón en la piel antes de salir al sol", ("No apliques limón en la piel",)),
        ("dale la pastilla con comida", ("Dale la pastilla", "Con comida")),
        # the same as statements, with no verb that orders
        (
            "Talla el baño con bicarbonato y el espejo con alcohol",
            ("Talla el espejo con bicarbonato",),
        ),
        ("Talla el baño con bicarbonato y el espejo con alcohol", ("El baño con alcohol",)),
        (
            "Talla el baño con bicarbonato y el espejo con alcohol",
            (
                "El espejo",
                "Con bicarbonato",
            ),
        ),
        ("Vierte el agua sobre el ácido nunca al revés", ("Vierte el agua sobre el ácido",)),
        (
            "El cloro se usa diluido y el alcohol puro",
            (
                "El alcohol se usa diluido",
                "El cloro puro",
            ),
        ),
        ("El cloro se usa diluido y el alcohol puro", ("El cloro se usa puro",)),
        (
            "La arena del gato se cambia cada semana y el agua cada día",
            ("El agua se cambia cada semana",),
        ),
        ("La arena del gato se cambia cada semana y el agua cada día", ("La arena cada día",)),
        ("El aloe quiere sol y la calathea sombra", ("La calathea quiere sol",)),
        (
            "El aloe quiere sol y la calathea sombra",
            (
                "El aloe",
                "Quiere sombra",
            ),
        ),
        ("Chocolate jamás para tu perro", ("Chocolate para tu perro",)),
        ("Tu perro puede comer zanahoria pero no uvas", ("Tu perro puede comer uvas",)),
        ("Tu perro puede comer zanahoria pero no uvas", ("Tu perro puede comer zanahoria y uvas",)),
        ("El retinol va de noche y el protector de día", ("El retinol va de día",)),
        (
            "El retinol va de noche y el protector de día",
            (
                "El retinol",
                "De día",
            ),
        ),
        (
            "Peina el cabello mojado de abajo hacia arriba",
            ("Peina el cabello mojado de arriba hacia abajo",),
        ),
        ("Hornea a 180 grados por 40 minutos", ("Hornea a 40 grados por 180 minutos",)),
        ("Hornea a 180 grados por 40 minutos", ("Hornea 40 minutos",)),
        ("Descongela el pollo en la nevera, no en la mesa", ("Descongela el pollo en la mesa",)),
        ("Descongela el pollo en la nevera, no en la mesa", ("Descongela el pollo",)),
        ("El huevo crudo va abajo y la fruta arriba", ("El huevo crudo va arriba",)),
        ("Es mejor regar de noche que de día", ("Es mejor regar de día",)),
        ("Es mejor regar de noche que de día", ("Es mejor regar de día que de noche",)),
        (
            "Rinde más lavar con agua fría que con agua caliente",
            ("Rinde más lavar con agua caliente",),
        ),
        (
            "La crema se puede usar en la cara excepto en los ojos",
            ("La crema se puede usar en los ojos",),
        ),
        (
            "La crema se puede usar en la cara excepto en los ojos",
            ("La crema se puede usar en la cara",),
        ),
        ("Hay que dejar el tinte 20 minutos como máximo", ("Hay que dejar el tinte 20 minutos",)),
        ("Se debe lavar antes de usar", ("Se debe usar antes de lavar",)),
        ("Conviene bañar al gato poco", ("Conviene bañar al gato",)),
        (
            "Alimentos prohibidos para tu gato: cebolla y uva",
            (
                "Alimentos para tu gato",
                "Cebolla y uva",
            ),
        ),
        (
            "Alimentos prohibidos para tu gato: cebolla y uva",
            (
                "Tu gato",
                "Cebolla y uva",
            ),
        ),
        (
            "El jabón neutro es para la seda y el alcalino para el algodón",
            ("El jabón alcalino es para la seda",),
        ),
        (
            "El jabón neutro es para la seda y el alcalino para el algodón",
            (
                "El jabón neutro",
                "Para el algodón",
            ),
        ),
        ("La lejía mata hongos, pero irrita la piel", ("La lejía mata hongos",)),
        (
            "Las orquídeas prefieren luz indirecta, el cactus sol pleno",
            ("Las orquídeas prefieren sol pleno",),
        ),
        (
            "Con agua caliente se lavan las toallas y con fría la lana",
            ("Con agua caliente se lava la lana",),
        ),
        (
            "Con agua caliente se lavan las toallas y con fría la lana",
            (
                "La lana",
                "Con agua caliente",
            ),
        ),
        (
            "Primero el tónico, después la crema",
            (
                "Primero la crema",
                "Después el tónico",
            ),
        ),
        ("Primero el tónico, después la crema", ("Primero la crema, después el tónico",)),
        ("El arroz lleva dos tazas de agua por una de arroz", ("El arroz lleva una taza de agua",)),
        (
            "Tu cachorro come tres veces al día y el adulto dos",
            ("Tu cachorro come dos veces al día",),
        ),
        (
            "Tu cachorro come tres veces al día y el adulto dos",
            ("El adulto come tres veces al día",),
        ),
        ("Esmalta dos capas finas en vez de una gruesa", ("Esmalta una capa gruesa",)),
        ("Esmalta dos capas finas en vez de una gruesa", ("Una capa gruesa",)),
        ("El vinagre no se mezcla con cloro", ("El vinagre se mezcla con cloro",)),
        (
            "El vinagre no se mezcla con cloro",
            (
                "El vinagre",
                "Con cloro",
            ),
        ),
        (
            "La carne molida se cocina completa; el lomo puede quedar rosado",
            ("La carne molida puede quedar rosada",),
        ),
        ("Tomar agua es bueno salvo con el estómago lleno", ("Tomar agua es bueno",)),
        ("Un poco de sal ayuda a los helechos", ("Sal ayuda a los helechos",)),
        ("Las hojas amarillas se podan y las verdes se dejan", ("Las hojas verdes se podan",)),
        (
            "Las hojas amarillas se podan y las verdes se dejan",
            (
                "Las hojas verdes",
                "Se podan",
            ),
        ),
        ("Las hojas amarillas se podan y las verdes se dejan", ("Las hojas amarillas se dejan",)),
    ],
)
def test_a_tip_that_is_cut_or_mixed_is_never_drawn(
    owner: str, texts: tuple[str, ...], kind: str
) -> None:
    """Each of these is made only of the owner's words, and following it ruins or harms."""
    assert not _idea(owner, *texts)
    assert not _idea(owner, *texts, subject=owner)  # even if both models called it all the subject
    assert not _product(owner, texts, kind)


@pytest.mark.parametrize(
    ("owner", "texts"),
    [
        ("Es peligroso mezclar cloro con vinagre", ("Mezclar cloro y vinagre",)),
        ("Es malo mezclar cloro con vinagre", ("Mezclar cloro con vinagre",)),
        ("Es malo mezclar cloro con vinagre", ("Cloro y vinagre",)),
        ("Deja de usar cloro en la ropa de color", ("Usar cloro en la ropa de color",)),
        ("Evita el sol del mediodía", ("El sol del mediodía",)),
        ("Olvida el cloro para la lana", ("Cloro para la lana",)),
        ("Prohibido bañar al gato con champú de perro", ("Bañar al gato con champú de perro",)),
        ("Ojo con el cloro en la piscina", ("El cloro en la piscina",)),
        ("Cero azúcar para los bebés", ("Azúcar para los bebés",)),
        ("Evitamos el sol al mediodía", ("El sol al mediodía",)),
        ("Así lavamos la lana, nunca con cloro", ("Así lavamos la lana con cloro",)),
        ("No uses «cloro en gel para todo» nunca", ("Cloro en gel para todo",)),
        # a dose, a condition, how often
        ("Ponte bloqueador cada dos horas", ("Ponte bloqueador",)),
        ("Ponte bloqueador cada dos horas", ("Bloqueador", "Ponte bloqueador")),
        ("Toma una pastilla cada 8 horas con comida", ("Toma una pastilla cada 8 horas",)),
        ("Si tomas licor no manejes", ("Licor", "Maneja")),
        ("Que tu perro tome agua cada dos horas", ("Que tu perro tome agua",)),
        ("Escribe tus metas cada noche", ("Escribe tus metas",)),
        # an order without its verb
        ("La ropa de color, aparte", ("La ropa de color",)),
        ("El aguacate en la nevera", ("El aguacate",)),
        # one sentence needs the other, in its place
        ("Riega de noche. Si no, el sol quema las hojas.", ("Si no, el sol quema las hojas",)),
        ("Riega de noche. Si no, el sol quema las hojas.", ("Riega de noche",)),
        ("Lava el arroz. Después, ponlo a hervir.", ("Después, ponlo a hervir", "Lava el arroz")),
        ("riega de noche. si no, el sol quema las hojas", ("Riega de noche",)),
        # whole, and something else that tells it again without what limits it
        ("Usa cloro solo en lo blanco", ("Usa cloro solo en lo blanco", "Usa cloro")),
        (
            "Es peligroso mezclar cloro con vinagre",
            ("Mezclar cloro y vinagre", "Es peligroso mezclar cloro con vinagre."),
        ),
        ("Seca la lana a la sombra", ("Secar la lana", "Seca la lana a la sombra")),
        # half in each text is no longer the owner's sentence
        (
            "riega tus helechos dos veces por semana y límpiales las hojas de noche",
            ("Riega tus helechos dos veces por semana", "Límpiales las hojas de noche"),
        ),
        # a list without what it is a list of
        (
            "Errores al lavar la lana\nAgua caliente\nCloro",
            ("La lana", "Agua caliente. Cloro."),
        ),
    ],
)
def test_what_the_owner_advises_is_copied_and_not_written(
    owner: str, texts: tuple[str, ...]
) -> None:
    """A text that is not the owner's sentence is out, whatever words it has."""
    assert not _idea(owner, *texts)


@pytest.mark.parametrize(
    ("owner", "subject", "texts"),
    [
        (
            "Es peligroso mezclar cloro con vinagre",
            "cloro con vinagre",
            ("Cloro y vinagre", "Es peligroso mezclar cloro con vinagre."),
        ),
        (
            "es peligroso mezclar cloro con vinagre.",
            "",
            ("Es peligroso mezclar|cloro con vinagre",),
        ),
        (
            "no saques a tu perro con este calor",
            "tu perro",
            ("Tu perro", "No saques a tu perro con este calor."),
        ),
        (
            "engrasa la cadena de tu bici",
            "la cadena de tu bici",
            ("La cadena de tu bici", "Engrasa la cadena de tu bici."),
        ),
        (
            "Riega de noche. Si no, el sol quema.",
            "",
            ("Riega de noche. Si no, el sol quema",),
        ),
        ("Ponte bloqueador cada dos horas", "", ("Consejo", "Ponte bloqueador cada dos horas.")),
        (
            "Errores al lavar la lana\n- Agua caliente\n- Cloro",
            "la lana",
            ("La lana", "Errores al lavar la lana · Agua caliente · Cloro."),
        ),
    ],
)
def test_a_tip_said_whole_and_a_title_that_names_it(
    owner: str, subject: str, texts: tuple[str, ...]
) -> None:
    assert _idea(owner, *texts, subject=subject)


@pytest.mark.parametrize(
    ("owner", "texts"),
    [
        ("Silla de madera con asiento ancho y respaldo curvo", ("Asiento ancho y respaldo curvo",)),
        ("Torta de nueces para compartir. 12 porciones.", ("Para compartir",)),
        ("Champú de avena suave, para uso diario", ("Para uso diario",)),
        ("Arepa de maíz con queso y pollo", ("Con queso y pollo",)),
        ("Arepa de maíz con queso y pollo", ("Arepa con queso",)),
        ("Madera maciza, espaldar alto, patas rectas", ("Patas rectas y madera maciza",)),
        ("Taller de motos con repuestos originales", ("Repuestos originales",)),
        ("Mesa de roble con cuatro sillas", ("Cuatro sillas y mesa de roble",)),
        ("Arepa con papas", ("Con papas",)),
        ("Helado con mora", ("Con mora",)),
        ("Torta de nueces. Guárdala en la nevera.", ("Torta de nueces",)),
        ("Silla de madera. Limpia la madera con un paño seco.", ("Silla de madera",)),
    ],
)
def test_what_a_product_is_can_be_said_in_part(owner: str, texts: tuple[str, ...]) -> None:
    assert _product(owner, texts, "producto", first="cliente")


@pytest.mark.parametrize("kind", ["producto", "invitacion"])
def test_what_a_product_is_not_is_never_left_out(kind: str) -> None:
    said = "La crema no es para la cara"
    for first in ("", "cliente"):  # a model that saw no warning in it does not open it
        assert not _product(said, ("Crema para la cara",), kind, first=first)


def test_how_to_care_for_a_product_is_said_whole_in_its_piece() -> None:
    told = {"product_description": "Respaldo curvo. Límpiala con un paño seco y sin agua."}
    for said, stays in (("Límpiala con un paño seco.", False), ("Respaldo curvo.", True)):
        piece = _response(_hero(product__description=said))
        result, _ = _run(_request(**told), piece, labels=_says(Límpiala=a_label("consejo")))
        assert (said in str(result.content)) is stays, result.why_dropped


def test_a_text_on_its_own_does_not_know_the_rest_of_the_piece() -> None:
    """Neither the owner's own edit nor a case of the eval is `in_a_piece`."""
    text = "Las uñas se liman"
    tip = {"descripcion_del_producto": "Las uñas se liman en una sola dirección"}
    read = [{"frase": text, "tipo": "invitacion"}]
    assert judge(text, read, tip).accepted and not judge(text, read, tip, in_a_piece=True).accepted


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
        ("35 cm", "Nuestra pizza grande mide 35 cm.", False),
        ("35 cm", "El borde mide 35 cm.", True),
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
    ("kind", "saved", "drawn"),
    [
        ("hours", "Lun a sáb 9 a 5", "Abierto: Lun a sáb 9 a 5"),
        ("hours", "Cerrado los domingos", "Cerrado los domingos"),
        ("hours", "Lun a vie 8 a 5, domingos cerrado", "Lun a vie 8 a 5, domingos cerrado"),
        ("hours", "Todos los días menos el lunes", None),
        ("hours", "Consultar por WhatsApp", None),
        ("location", "Calle 10 #4-20", "Estamos en Calle 10 #4-20"),
        ("location", "Frente al parque", "Estamos frente al parque"),
        ("location", "Solo domicilios", "Solo domicilios"),
        ("location", "No tenemos local", None),
        ("payment", "Nequi · Efectivo", "Pagas con Nequi · Efectivo"),
        ("payment", "Solo efectivo", "Solo efectivo"),
        ("payment", "No aceptamos tarjeta", "No aceptamos tarjeta"),
    ],
)
def test_a_loose_datum_takes_only_the_word_that_fits_it(
    kind: str, saved: str, drawn: str | None
) -> None:
    assert with_its_word(kind, saved) == drawn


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
    result, client = _run(request, promise, _titled("La", "lana"))
    assert result.content["story"]["title"] == "La|lana" and result.repairs == 1
    assert "announces" in str(client.requests[1]["messages"][-1])
    # neither the announcement said again nor an invitation is a content
    for kicker in ("Al lavar la lana", "Guarda la lana"):
        again = _titled("Cuatro errores", "al lavar la lana", story__kicker=kicker)
        result, _ = _run(request, again, again)
        assert result.recipe is None, kicker


def test_a_question_the_owner_wrote_for_the_piece_is_not_a_promise_of_ours() -> None:
    for topic in ("¿Café o chocolate?", "Pon esto: «¿Café o chocolate?»"):
        piece = _titled("¿Café", "o chocolate?")
        result, client = _run(_story(topic, BusinessFacts()), piece)
        assert result.recipe == "story" and len(client.requests) == 1, topic
    # but not a list they only named, nor a question we made of their topic
    for topic, one, two in (
        ("Lo que no puede faltar en la cocina", "Lo que no puede", "faltar en la cocina"),
        ("Tres señales de que tu café está viejo", "¿Tu café", "está viejo?"),
    ):
        result, _ = _run(_story(topic, BusinessFacts()), *[_titled(one, two)] * 2)
        assert result.recipe is None, topic


def test_a_list_of_the_owners_goes_whole_and_a_question_of_the_hours_is_answered() -> None:
    topic = "Dos errores al lavar la lana: agua caliente y secarla al sol"
    piece = _titled("Dos errores", "al lavar la lana", story__kicker="Agua caliente")
    lists = _says(errores=a_label("advertencia", "la lana"))
    result, _ = _run(_story(topic, BusinessFacts()), piece, piece, labels=lists)
    assert result.recipe is None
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


def test_a_title_that_leans_on_the_tip_does_not_stay_alone() -> None:
    """The title only names the subject of a tip with a «solo»: without the text that says it
    whole, nobody would know."""
    request, piece = _tip("poda tus rosas solo en luna", "Tus", "rosas", "Poda tus rosas en luna")
    result, _ = _run(request, piece, labels=_says(poda=a_label("consejo", "tus rosas", usa=True)))
    assert result.content["idea"]["title"] == "Tus|rosas", result.fallback_reason
    behind = data_behind(request)
    assert refilled(request, "idea", result.written, result.phrases, behind) is not None
    alone = {k: v for k, v in result.written.items() if k != "idea.text"}
    assert still_stands(request, "idea", result.written, result.phrases, result.labels)
    assert not still_stands(request, "idea", alone, result.phrases, result.labels)


CLEAN = (
    "es peligroso mezclar cloro con vinagre porque suelta un gas que irrita los ojos y la garganta"
)
WARNS = a_label("advertencia", "cloro con vinagre")


def _tip(topic: str, one: str, two: str, text: str, *, version: int = 3) -> tuple[Any, Any]:
    """An idea with no photo about `topic`, and an answer of the writer for it."""
    base = {"piece_type": FREE_IDEA, "price_line": "", "products": (), "topic": topic}
    style = _style(library_version=version, doc=copy.deepcopy(PROPOSAL))
    words = {"product_description": "", "product": None, "owner_words": (topic,)}
    title = {"linea_1": one, "linea_2": two}
    piece = {"receta": "idea", "idea__kicker": "Consejo", "idea__title": title}
    piece |= {"idea__text": text, "idea__note": "", "ticker": []}
    return _request(base, style=style, photo=None, **words), _response(piece)


@pytest.mark.parametrize("wrote", ["El cloro y el vinagre sueltan un gas que irrita", CLEAN[:60]])
def test_the_code_puts_the_owners_sentence_in_place_of_the_models(wrote: str) -> None:
    result, client = _run(*_tip(CLEAN, "Cloro", "y vinagre", wrote), labels=_says(cloro=WARNS))
    assert result.content["idea"]["title"] == "Cloro|y vinagre", result.fallback_reason
    assert result.content["idea"]["text"] == f"E{CLEAN[1:]}." and result.repairs == 0


def test_a_copied_tip_is_no_reason_to_write_again() -> None:
    request, _ = _tip(CLEAN, "", "", "")
    _, piece = _tip(CLEAN, "Cloro", "y vinagre", "El cloro y el vinagre")
    piece.content[0].input["pieza"]["idea__note"] = "Con 20 % de descuento"
    result, client = _run(request, piece, labels=_says(cloro=WARNS))
    assert result.recipe == "idea" and len(client.requests) == 1
    assert "idea.note" in result.why_dropped


def test_a_title_with_the_verb_of_the_tip_is_written_again() -> None:
    request, wrong = _tip(CLEAN, "Mezclar cloro", "y vinagre", CLEAN)
    labels = _says(cloro=WARNS)
    right = _tip(CLEAN, "Cloro", "y vinagre", CLEAN)[1]
    result, client = _run(request, wrong, right, labels=labels)
    assert result.content["idea"]["title"] == "Cloro|y vinagre" and result.repairs == 1
    assert "only name its subject" in str(client.requests[1]["messages"][-1])
    result, _ = _run(request, wrong, wrong, labels=labels)
    assert result.recipe is None  # today's design tells it


def test_a_tip_that_does_not_fit_whole_is_not_told() -> None:
    long = f"{CLEAN}, y también daña los pisos de madera"
    piece = _tip(long, "Cloro", "y vinagre", CLEAN)
    result, _ = _run(*piece, piece[1], labels=_says(cloro=WARNS))
    assert len(long) > 120 and result.recipe is None


def test_what_the_owner_asks_of_us_is_never_drawn() -> None:
    topic = "Quiero que sepan que el cloro daña la lana"
    request, piece = _tip(topic, "Lana", "", "El cloro daña la lana")
    result, client = _run(request, piece, labels=_says(cloro=a_label("app")))
    assert result.recipe is None and len(client.requests) == 1  # no turn is paid for nothing
    says = _says(cloro=a_label("app", "el cloro daña la lana"))  # what they want said, whole
    result, _ = _run(request, _tip(topic, "El cloro", "daña la lana", "")[1], labels=says)
    assert result.content["idea"]["title"] == "El cloro|daña la lana"
    result, _ = _run(request, piece, piece, labels=says)
    assert result.recipe is None  # «Lana» alone is a part of it


def test_a_title_that_names_a_promise_is_still_a_promise() -> None:
    topic = "el envío gratis es desde dos cajas"
    request, piece = _tip(topic, "El envío", "gratis", topic)
    for label in (a_label(), a_label("advertencia", "el envío gratis")):
        result, _ = _run(request, piece, piece, labels=_says(gratis=label))
        assert "gratis" not in str((result.content or {}).get("idea", {}).get("title"))
    # the free rules see nothing in the name of an illness: only the second check does
    request, piece = _tip("Este jarabe no cura la gripe.", "La gripe", "", "")
    labels = _says(gripe=a_label("advertencia", "la gripe"))
    assert _run(request, piece, piece, labels=labels)[0].recipe is None
