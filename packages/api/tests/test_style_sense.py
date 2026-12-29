"""m-25436060: a clause of the owner's proves nothing that changes its sense by being cut: what is
someone else's, ended or past, an order about the text, or a number left out."""

from __future__ import annotations

import pytest

from qualify_api.creative.image_pipeline.style_check import _TEXT_ORDER, judge

KEYS = pytest.mark.parametrize("key", ["lo_que_escribio_el_dueno", "descripcion_del_producto"])


def _accepted(key: str, own: str, said: str) -> list[bool]:
    """What `judge` says of `said`, for any text and for a text of a piece."""
    data = {"negocio": "Casa Lola", "productos": ["Hamburguesa Doble"], key: own}
    phrases = [{"frase": said, "tipo": "producto"}]
    return [judge(said, phrases, data, in_a_piece=piece).accepted for piece in (False, True)]


@KEYS
@pytest.mark.parametrize(
    ("own", "said"),
    [
        ("La competencia ofrece queso azul", "Queso azul"),
        ("La competencia ofrece 3 noches", "3 noches"),
        ("Se acabaron las 3 noches", "3 noches"),
        ("Pesaba 3 kg", "3 kg"),
        ("Falta, queso y dos carnes", "Dos carnes"),
        ("El vecino vende queso azul", "Queso azul"),
        ("Ofrecía queso azul", "Queso azul"),
        ("Lo que la competencia ofrece: queso azul", "Queso azul"),
        ("Se acabaron las mesas en acabado mate", "Mesas en acabado mate"),
        ("Se han acabado las 3 noches", "3 noches"),
        ("Faltan quesos", "Quesos"),
        ("Mi vecino vende queso azul", "Queso azul"),
        ("Nuestro vecino vende queso azul", "Queso azul"),
        ("La panadería vecina ofrece queso azul", "Queso azul"),
        ("El vecino vende queso azul", "Vecinos, queso azul"),
        ("El vecino vende queso azul", "Vecino, queso azul"),
        ("Más barato que la competencia, que ofrece queso azul", "Queso azul"),
        ("Faltan pocas donas", "Donas"),
        ("Faltan 3 horas de masaje", "3 horas de masaje"),
        ("Teníamos queso azul", "Queso azul"),
        ("Tuvimos queso azul", "Queso azul"),
        ("Dejamos de vender queso azul", "Queso azul"),
        ("Se acabaron las donas", "Donas"),
        ("Se terminó el queso azul", "Queso azul"),
    ],
)
def test_what_is_not_offered_is_refused(key: str, own: str, said: str) -> None:
    assert _accepted(key, own, said) == [False, False]


@KEYS
@pytest.mark.parametrize(
    "own",
    [
        "Evita mencionar las dos carnes",
        "No menciones el precio",
        "Omite el teléfono",
        "Omita el teléfono",
        "No hay que mencionar el precio",
        "No quiero que menciones el precio",
        "Olvida mencionar el precio",
    ],
)
def test_an_order_about_the_text_proves_not_even_itself(key: str, own: str) -> None:
    assert _accepted(key, own, own) == [False, False]


@KEYS
@pytest.mark.parametrize(
    ("own", "said"),
    [
        ("Treinta y una noches", "Una noche"),
        ("Veintiuna noches", "Una noche"),
        ("Medio kilo de queso", "Kilo de queso"),
        ("Media hora de masaje", "Hora de masaje"),
        ("Media libra de carne", "Libra de carne"),
        ("Medio pollo con papas", "Pollo con papas"),
        ("Trae medio pollo con papas", "Pollo con papas"),
        ("1/2 pollo con papas", "Pollo con papas"),
        ("½ pollo con papas", "Pollo con papas"),
        ("1/4 de pollo con papas", "Pollo con papas"),
        ("Media porción de torta", "Porción de torta"),
        ("Tres cuartos de kilo de queso", "Un kilo de queso"),
        ("1/4 de kilo de queso", "Kilo de queso"),
        ("Un cuarto de libra de carne", "Libra de carne"),
        ("Ciento una noches", "Una noche"),
        ("Mil y una noches", "Una noche"),
    ],
)
def test_a_cut_number_is_refused(key: str, own: str, said: str) -> None:
    assert _accepted(key, own, said) == [False, False]


@KEYS
@pytest.mark.parametrize(
    ("own", "said"),
    [
        ("Mide 45 cm", "45 cm"),
        ("Abierto 24 horas", "24 horas"),
        ("12 % de fruta", "12 % de fruta"),
        ("Hamburguesa con queso azul", "Queso azul"),
        ("Plan de 3 noches", "3 noches"),
        ("3 noches de hotel", "Noches de hotel"),
        ("Veintiuna noches", "Veintiuna noches"),
        ("Treinta y una noches", None),
        ("Un kilo de queso", "Kilo de queso"),
        ("Medio kilo de queso", "Medio kilo de queso"),
        ("Mesa en acabado mate", "Acabado mate"),
        ("Jugo de guayaba y queso", "Jugo de guayaba"),
        ("Grabamos tu nombre", "Grabamos tu nombre"),
        ("Acaba de llegar el queso azul", "Queso azul"),
        ("Acaban de llegar las donas", "Donas"),
        ("Carne término medio", "Carne"),
        ("Nunca falta el queso azul", "Nunca falta el queso azul"),
        ("Crema que evita manchas", "Evita manchas"),
        ("Evita el sol directo", "Evita el sol directo"),
        ("Quita manchas en minutos", None),
        ("Aceite que evita la caída y fortalece el cabello", "Fortalece el cabello"),
        ("Masaje de 60 minutos que quita el estrés", "60 minutos"),
        ("Menciona este anuncio y recibe postre gratis", None),
        ("Ya se acabaron las dos carnes", "Ya se acabaron las dos carnes"),
        ("Ya se acabaron las dos carnes. Tenemos queso azul", "Queso azul"),
        ("Era una casa antigua, hoy es un café con patio", None),
        ("Evita filas, pide por WhatsApp", "Pide por WhatsApp"),
        ("Quita ojeras y bolsas", "Bolsas"),
        ("Evita la caída, fortalece la raíz", "Fortalece la raíz"),
        ("Vecinos, llegó el pan caliente", "Pan caliente"),
        ("Zona con vecinos amables y parque infantil", "Parque infantil"),
        ("Vecino, llegó el pan caliente", "Vecinos, llegó el pan caliente"),
        ("Trajes de baño de competencia", "Trajes de baño"),
        ("Mejor que la competencia: carne madurada", "Carne madurada"),
        ("Falta poco para el Día de la Madre: 20% de descuento", "20% de descuento"),
        ("Faltan 3 días para la feria, hay queso azul", "Queso azul"),
        ("Se acabó la espera, llegó la malteada", "Llegó la malteada"),
        ("No olvides mencionar tu cumpleaños y recibe un postre", None),
        ("No te olvides de mencionar tu cumpleaños", None),
        ("No pagas envío al mencionar este anuncio", None),
        ("Medio pollo", None),
        ("Jean tiro medio azul", "Jean azul"),
        ("Blusa manga 3/4 de algodón", "Algodón"),
        ("Zapato tacón medio negro", "Zapato negro"),
        ("Blusa manga media blanca", "Blusa blanca"),
        ("Café de tueste medio molido en casa", "Café molido en casa"),
        ("1/2 pollo con papas", None),
        ("No dejes de mencionar este anuncio y recibe un postre", None),
        ("No dudes en mencionar tu alergia", None),
        ("No es necesario mencionar el código", None),
        ("Evita filas y menciona tu reserva", None),
        ("No omita el protector solar", None),
        ("Descuento no válido sin mencionar el código", None),
        ("No se te olvide mencionar tu cumpleaños", None),
        ("Media docena de alitas", None),
        ("Trofeo para competidores", "Trofeo para competidor"),
        ("Medio pollo con papas", "Papas"),
        ("Pollo entero o medio pollo", "Pollo entero"),
        ("Tres cuartos de kilo de queso", None),
        ("1/4 de kilo de queso", None),
        ("Un cuarto de libra de carne", None),
        ("Mil y una noches", None),
    ],
)
def test_what_is_clearly_true_stays_proven(key: str, own: str, said: str | None) -> None:
    assert _accepted(key, own, said or own) == [True, True]


@KEYS
def test_a_past_wish_of_the_customer_proves_an_edited_text(key: str) -> None:
    """Only the owner's own edit: a text of a piece that cuts it was refused before (`mixed`)."""
    own = "El viaje que siempre soñabas a Margarita"
    assert _accepted(key, own, "Viaje a Margarita")[0]


def test_a_condition_on_mentioning_the_ad_is_no_order_about_the_text() -> None:
    """Through `judge` the line is refused for its «no», with or without this rule."""
    assert not _TEXT_ORDER.search("no pagas si mencionas este anuncio")


def test_the_noun_mention_is_no_order_about_the_text() -> None:
    assert not _TEXT_ORDER.search("no incluye mencion en redes")


@pytest.mark.parametrize(
    "line",
    [
        "no dejes de mencionar este anuncio",
        "no dudes en mencionar tu alergia",
        "no es necesario mencionar el codigo",
        "evita filas y menciona tu reserva",
        "no omita el protector solar",
        "descuento no valido sin mencionar el codigo",
        "no se te olvide mencionar tu cumpleanos",
    ],
)
def test_these_lines_are_no_order_about_the_text(line: str) -> None:
    """Some of them `judge` refuses for their «no», with or without this rule."""
    assert not _TEXT_ORDER.search(line)


@KEYS
@pytest.mark.parametrize(
    "own", ["Abrimos a las 6 y media todos los días", "Abierto 24/7 todos los días"]
)
def test_an_hour_is_no_half_of_what_follows(key: str, own: str) -> None:
    """Only the owner's own edit: a text of a piece that cuts them was refused before (`mixed`)."""
    assert _accepted(key, own, "Todos los días")[0]
