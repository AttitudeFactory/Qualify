"""m-25436060: a clause of the owner's proves nothing that changes its sense by being cut: what is
someone else's, ended or past, an order about the text, or a number left out."""

from __future__ import annotations

import pytest

from qualify_api.creative.image_pipeline.style_check import judge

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
        ("Quita el queso azul", "Queso azul"),
        ("Se acabaron las donas", "Donas"),
        ("Se terminó el queso azul", "Queso azul"),
    ],
)
def test_what_is_not_offered_is_refused(key: str, own: str, said: str) -> None:
    assert _accepted(key, own, said) == [False, False]


@KEYS
@pytest.mark.parametrize(
    "own", ["Evita mencionar las dos carnes", "No menciones el precio", "Omite el teléfono"]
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
    ],
)
def test_what_is_clearly_true_stays_proven(key: str, own: str, said: str | None) -> None:
    assert _accepted(key, own, said or own) == [True, True]
