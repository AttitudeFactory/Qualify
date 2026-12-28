"""The reader of the data in a Clip's texts (m-25367364), by table: what the owner wrote,
what a version says, what it lost; and what the figure check accepts. No network."""

from __future__ import annotations

import pytest

from qualify_api.creative import clip_text_ai as ct
from qualify_api.creative.clip_text_data import owner_words, read_data

#: (owner, version, the data the version lost as `(kind, as the owner wrote it)`)
SAME = [
    # money
    ("Corte 8 dólares", "Corte a $8"),
    ("Corte $8", "Corte a 8 dólares"),
    ("Corte $8", "Corte a 8 pesos"),
    ("Corte 8 dólares", "Corte a US$8"),
    ("A $8.50", "Por 8,50 dólares"),
    ("Almuerzo a 7 mil", "Almuerzo por $7.000"),
    ("Almuerzo a 25.000", "Almuerza por veinticinco mil pesos"),
    ("Casa en 1,5 millones", "Casa en 1.500.000"),
    ("Casa en un millón y medio", "Casa en $1.500.000"),
    ("Lote a dos millones quinientos mil", "Lote a 2.500.000"),
    ("Jean 89.990", "Jean a $89.990"),
    ("Empanadas a 2000", "Empanadas por $2.000"),
    ("Almuerzos 15.000 domicilios gratis", "Almuerzos a 15 mil y domicilio gratis"),
    # deals
    ("Hoy 2x1", "Dos por uno hoy"),
    ("Hoy 2x1", "Dos copas por el precio de una"),
    ("Hoy 2x1", "Lleva dos copas por el precio de uno"),
    ("Lleva 3 y paga 2", "Lleve tres y pague dos"),
    ("Lleva 3 y paga 2", "Lleves 3 y pagas 2"),
    ("Lleva 3 y paga 2", "Te llevas tres y pagas dos"),
    ("Lleva 3 y paga 2", "Compra 3 y paga 2"),
    ("Lleva 3 y paga 2", "Compre tres y pague dos"),
    ("Lleva 3 y paga 2", "Llévate 3 y paga solo 2"),
    ("Lleva 3 y paga 2", "Lleva tres y paga solamente dos"),
    ("Compra 2 y lleva 3", "Lleva tres y paga dos"),
    ("Mitad de precio", "Con 50% de descuento"),
    ("Domicilio sin costo", "Domicilio gratis"),
    ("20% de descuento", "veinte por ciento menos"),
    # hours
    ("Abrimos a mediodía", "Abrimos a las 12"),
    ("Abrimos a las 12", "Abrimos a medio día"),
    ("Abrimos 6 pm", "Abrimos a las 18:00"),
    ("Abrimos 18:00", "Abrimos a las seis de la tarde"),
    ("De 8 a 5", "De 8:00 a 17:00"),
    ("De 8 a 5", "De ocho de la mañana a cinco de la tarde"),
    ("Abrimos 6:30", "Abrimos a las seis y media"),
    ("Abrimos 6:30", "Abrimos a las 6:30: arepas rellenas"),
    ("Abrimos 6:30", "Horario:6:30"),
    ("Hasta las 8:30 pm", "Abierto de 12 a 8:30 pm"),
    # dates
    ("El 1 de mayo", "El primero de mayo"),
    ("El 1 mayo", "El 1 de mayo"),
    ("El 15 agosto", "El agosto 15"),
    ("El 15 de agosto", "Este 15/08"),
    ("Del 10 al 15 de agosto", "Desde el 10 hasta el 15 de agosto"),
    ("Lunes a sábado", "De lunes a sábado"),
    ("El sábado", "De lunes a sábado"),
    # not data
    ("Tallas de 6 a 12", "Todas las tallas"),
    ("Mesa de 4 a 6 personas", "Reserva tu mesa"),
    ("Mesa de 4 a 6", "Reserva tu mesa"),
    ("Las hacemos una por una", "Hechas a mano"),
    ("Ya van 15.000 clientes", "Ven a vernos"),
    ("Local 1200, calle 45", "Ven a vernos"),
    ("Carrera 7.500", "Ven a vernos"),
    ("Tel. 300.123.456", "Escríbenos"),
    ("Código 4.500 y modelo 2.000", "Pregunta por él"),
    ("Motor 1.600", "Revisamos tu motor"),
    ("Apto # 1.200", "Ven a vernos"),
    ("Batería de 5.000 mAh y 1.000 ml", "Ven a verla"),
    ("Moto 1.000 cc", "Ven a verla"),
    ("Lote de 1.200 m2", "Ven a verlo"),
    ("Bolsa de 1.000 g y bulto de 1.000 kg", "Ven a verlos"),
    ("Mil gracias y mil amores", "Gracias"),
    ("Horneamos desde 1990", "Pan de siempre"),
]

LOST = [
    ("Corte 8 dólares", "Corte a 8 pesos", [("price", "8 dólares")]),
    ("A $8.50", "Por $8", [("price", "$8.50")]),
    ("A $8.50", "Por $8.90", [("price", "$8.50")]),
    ("Casa en 2 millones", "Casa en 2 mil", [("price", "2 millones")]),
    ("Jean 89.990", "Jean nuevo", [("price", "89.990")]),
    ("Empanadas a 2000", "Empanadas ricas", [("price", "2000")]),
    ("Almuerzos 15.000 domicilios gratis", "Domicilio gratis", [("price", "15.000")]),
    ("Compra 2 y lleva 3", "Ven ya", [("promo", "Compra 2 y lleva 3")]),
    ("Mitad de precio", "Ven ya", [("promo", "Mitad de precio")]),
    ("Sin costo", "Ven ya", [("promo", "Sin costo")]),
    ("Hoy 2x1", "Lleva 3 y paga 2", [("promo", "2x1")]),
    ("El 15 agosto", "El 16 de agosto", [("date", "15 agosto")]),
    ("Agosto 15", "Pronto", [("date", "Agosto 15")]),
    ("Del 10 al 15 de agosto", "El 15 de agosto", [("date", "10 al 15 de agosto")]),
    ("Del 10 al 15 de agosto", "Del 11 al 15 de agosto", [("date", "10 al 15 de agosto")]),
    ("Lunes a sábado", "Los lunes", [("date", "Lunes a sábado")]),
    ("De 8 a 5", "De 8 a 6", [("schedule", "8 a 5")]),
    ("De 8 a 5", "Desde las 8", [("schedule", "8 a 5")]),
    ("Abrimos 6 pm", "Abrimos 6 am", [("schedule", "6 pm")]),
    ("Atendemos de 6 a 8", "Ven", [("schedule", "6 a 8")]),
    ("Sábado de 7 a 12", "El sábado", [("schedule", "7 a 12")]),
]


def _missing(owner: str, version: str) -> list[tuple[str, str]]:
    return [(d.kind.value, d.text) for d in ct.missing_owner_data(owner, version)]


@pytest.mark.parametrize(("owner", "version"), SAME)
def test_a_correct_version_loses_nothing(owner: str, version: str) -> None:
    assert _missing(owner, version) == []


@pytest.mark.parametrize(("owner", "version", "lost"), LOST)
def test_what_a_version_lost_is_listed(
    owner: str, version: str, lost: list[tuple[str, str]]
) -> None:
    assert _missing(owner, version) == lost


def test_a_range_is_one_datum() -> None:
    assert [f.kind.value for f in read_data("Del 10 al 15 de agosto, de 8 a 5")] == [
        "date",
        "schedule",
    ]


def test_the_owners_words_are_their_text_or_what_the_video_is_about() -> None:
    assert owner_words("Copa a 8 mil", "Promo 2x1") == "Copa a 8 mil"
    assert owner_words("  ", "Promo 2x1") == "Promo 2x1"


# -- the figure check compares the same data --------------------------------------------------


def _figure(text: str, owner: str, positioning: str = "Pan de barrio.") -> str:
    stated = ct.brand_texts(None, positioning)
    return ct.invented_figure(text, owner, brand_texts=stated)


@pytest.mark.parametrize(
    ("text", "owner"),
    [
        ("Almuerzo a $7.000", "almuerzo 7 mil"),
        ("Corte a $8", "corte 8 dólares"),
        ("Corte a 8 pesos", "corte $8"),
        ("Casa en $1.500.000", "casa en 1,5 millones"),
        ("Jean a $89.990", "jean 89.990"),
        ("Abrimos a las 18:00", "abrimos 6 pm"),
        ("De 8:00 a 17:00", "de 8 a 5"),
        ("Abrimos a las 12", "abrimos a mediodía"),
        ("Corte a 8 dólares", "corte a 8"),
    ],
)
def test_the_owners_datum_written_another_way_is_accepted(text: str, owner: str) -> None:
    assert _figure(text, owner) == ""


@pytest.mark.parametrize(
    ("text", "owner", "positioning"),
    [
        ("Corte a 8 pesos", "corte 8 dólares", "Pan de barrio."),
        ("Por $8.90", "a $8.50", "Pan de barrio."),
        ("Por $8", "a $8.50", "Pan de barrio."),
        ("Casa en 3 millones", "casa en 2 millones", "Pan de barrio."),
        ("Jean 89.990", "jean nuevo", "Jean 89.990"),
        ("Jean a 89.990", "jean nuevo", "Jean a 89.990"),
    ],
)
def test_a_price_that_is_not_the_owners_is_refused(text: str, owner: str, positioning: str) -> None:
    assert _figure(text, owner, positioning)


@pytest.mark.parametrize("text", ["Horneamos desde 1990", "Familia panadera desde 1990"])
def test_a_year_that_is_not_round_is_a_since_year(text: str) -> None:
    assert _figure(text, "pan", "Negocio familiar desde 1990") == ""


def test_a_round_number_after_desde_may_be_a_price() -> None:
    assert _figure("Empanadas desde 2000", "pan", "Contigo desde 2000")
    assert _figure("Contigo desde 2000", "pan", "Contigo desde 2000") == ""


def test_a_time_next_to_a_colon_is_one_time_for_the_figure_check_too() -> None:
    assert _figure("Abrimos a las 6:30: arepas", "arepas", "Abrimos a las 6:30.") == ""


@pytest.mark.parametrize("text", ["Marca 6:30:15", "Va 2:1:3"])
def test_a_longer_chain_of_colons_is_not_a_time(text: str) -> None:
    assert read_data(text) == []


def test_what_the_video_is_about_adds_to_the_text_without_repeating() -> None:
    lost = ct.missing_owner_data("Arepas a $5", "Ven por tus arepas.", about="A $5 y hoy 2x1")
    assert [(d.kind.value, d.text) for d in lost] == [("price", "$5"), ("promo", "2x1")]
    assert ct.missing_owner_data("", "Ven.", about="Promo 2x1")[0].text == "2x1"
