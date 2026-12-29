"""m-25436058: an address proves a claim only when the claim says its words in one run and in the
saved order, without dropping what after them makes it another place."""

from __future__ import annotations

import pytest

from qualify_api.creative.image_pipeline.style_check import judge, proof

KEYS = pytest.mark.parametrize("key", ["direccion", "lugar"])


def _data(key: str, own: str, **more: str) -> dict[str, object]:
    return {"negocio": "Casa Lola", "productos": ["Hamburguesa Doble"], key: own, **more}


def _judged(data: dict[str, object], text: str, listed: list[tuple[str, str]]) -> list[bool]:
    """What `judge` says, for any text and for a text of a piece, of `text` split as `listed`."""
    phrases = [{"frase": phrase, "tipo": kind} for phrase, kind in listed]
    return [judge(text, phrases, data, in_a_piece=piece).accepted for piece in (False, True)]


def _accepted(key: str, own: str, said: str) -> list[bool]:
    """What `proof` and `judge` say of `said`."""
    data = _data(key, own)
    return [proof(said, said, data) == own] + _judged(data, said, [(said, "producto")])


@KEYS
@pytest.mark.parametrize(
    ("own", "said"),
    [
        ("Calle 10 # 7", "Calle 7 # 10"),
        ("Piso 2 local 3", "Piso 3, local 2"),
        ("Calle 12 sur #45-10", "Calle 12 #45-10"),
        ("Calle 12 Norte # 4-20", "Calle 12 # 4-20"),
        ("Carrera 7 bis # 10-20", "Carrera 7 # 10-20"),
        ("Carrera 7 B", "Carrera 7"),
        ("Calle 10 A", "Calle 10"),
        ("Calle 12 #45-10 sureste", "Calle 12 #45-10"),
        ("Calle 12 suroccidente", "Calle 12"),
        ("Calle 12 Nte", "Calle 12"),
        ("Calle 12 norte", "Calle 12"),
        ("Carrera 7 bis", "Carrera 7"),
        ("Calle 10 N 7-20", "Calle 10 # 7-20"),
    ],
)
def test_an_address_reordered_or_cut_is_refused(key: str, own: str, said: str) -> None:
    assert _accepted(key, own, said) == [False, False, False]


@KEYS
@pytest.mark.parametrize(
    ("own", "said", "more", "listed"),
    [
        (
            "Calle 10 A",
            "Ven a la Calle 10",
            {},
            [("Ven a la", "invitacion"), ("Calle 10", "producto")],
        ),
        (
            "Calle 10 A",
            "Calle 10, de 8 a 6",
            {"horario": "8 a 6"},
            [("Calle 10", "producto"), ("de 8 a 6", "producto")],
        ),
        (
            "Calle 10 sur con Carrera 7 sur",
            "Calle 10 con Carrera 7 sur",
            {},
            [("Calle 10", "producto"), ("Carrera 7 sur", "producto")],
        ),
    ],
)
def test_a_qualifier_is_not_borrowed_from_elsewhere_in_the_sentence(
    key: str, own: str, said: str, more: dict[str, str], listed: list[tuple[str, str]]
) -> None:
    assert _judged(_data(key, own, **more), said, listed) == [False, False]


@KEYS
@pytest.mark.parametrize(
    ("own", "said"),
    [
        ("Calle 10 # 7", "Calle 10 # 7"),
        ("Piso 2 local 3", "Piso 2 local 3"),
        ("Calle 12 sur #45-10", "Calle 12 sur #45-10"),
        ("Calle 10 # 7", "Estamos en la Calle 10 # 7"),
        ("Calle 10 # 7", "Visítanos: Calle 10 # 7"),
        ("Calle 10 # 7, Barrio Centro", "Calle 10 # 7, Barrio Centro"),
        ("Calle 10 # 7, Barrio Centro", "Barrio Centro"),
        ("Calle 10 #5-20 Barrio Centro", "Calle 10 #5-20 Barrio Centro"),
        ("Avenida Italia 3456 esquina Comercio", "Avenida Italia 3456 esquina Comercio"),
        ("Avenida Italia 3456 esquina Comercio", "Avenida Italia 3456"),
        ("Italia 3456 y Comercio", "Italia 3456"),
        ("Calle 10 # 7, tienda 5", "Nuestra tienda: Calle 10 # 7, tienda 5"),
        ("Sede Norte, Calle 100 # 7", "Nuestra sede: Calle 100 # 7"),
        ("Barrio el Centro", "Barrio Centro"),
        ("Calle 5 # 3-20, Cúcuta, Norte de Santander", "Calle 5 # 3-20, Cúcuta"),
        ("Calle 5 # 3-20, Cúcuta, Norte de Santander", "Estamos en Cúcuta"),
        ("Calle 10 #5-20, piso 2, Barrio Centro", "Calle 10 #5-20, piso 2, Barrio Centro"),
        ("Calle 10 #5-20, Barrio Centro", "Calle 10 #5-20, Barrio Centro"),
        ("Centro Comercial Andino, local 214", "Centro Comercial Andino, local 214"),
    ],
)
def test_an_address_said_as_saved_is_proven(key: str, own: str, said: str) -> None:
    assert _accepted(key, own, said) == [True, True, True]


@pytest.mark.parametrize(
    ("own", "said"),
    [
        ("Calle 10 #5-20 Barrio Centro", "Calle 10 #5-20"),
        ("Calle 10 #5-20 Barrio Centro", "Calle 10 #5-20, Barrio Centro"),
        ("Calle 10 con Carrera 7", "Calle 10, Carrera 7"),
        ("Calle 10 N° 7-20", "Calle 10 # 7-20"),
        ("Calle 10 Nro 7-20", "Calle 10 # 7-20"),
        ("Calle 10 número 7-20", "Calle 10 # 7-20"),
    ],
)
def test_a_saved_address_takes_other_punctuation(own: str, said: str) -> None:
    """Only `direccion`: in `lugar` a number keeps the word after it, so these are refused
    there with or without the address rule."""
    assert _accepted("direccion", own, said) == [True, True, True]


@KEYS
def test_an_invitation_apart_does_not_refuse_the_address(key: str) -> None:
    said = "Ven y visítanos en Italia 3456 y Comercio"
    data = _data(key, "Italia 3456 y Comercio")
    assert _judged(data, said, [("Ven", "invitacion")]) == [True, True]


@KEYS
@pytest.mark.parametrize(
    ("own", "said"),
    [
        ("Calle 10 #5-20, piso 2, Barrio Centro", "Calle 10 #5-20, Barrio Centro"),
        ("Calle 10 #5-20, Barrio Centro", "Barrio Centro, Calle 10 #5-20"),
        ("Centro Comercial Andino, local 214", "Local 214, Centro Comercial Andino"),
        ("Calle 10 #5-20 Barrio Centro", "Barrio Centro, Calle 10 #5-20"),
        ("Calle 12 # 45-10 local 3, Cali", "Calle 12 # 45-10, Cali"),
    ],
)
def test_a_harmless_cut_or_reorder_is_refused_on_purpose(key: str, own: str, said: str) -> None:
    """The accepted cost (m-25436058): words cannot tell these from a change of place, so they
    are refused."""
    assert _accepted(key, own, said) == [False, False, False]


@KEYS
def test_an_address_with_the_business_name_in_it_is_proven_in_full(key: str) -> None:
    """By `proof`: `judge` refuses it with or without the address rule."""
    own = "Calle 10 # 7 frente a Casa Lola local 2"
    assert proof(own, own, _data(key, own)) == own


@pytest.mark.parametrize("key", ["direccion", "lugar"])
def test_a_text_that_ends_in_an_introduction_is_read(key: str) -> None:
    """It raised: there is no word after the last one."""
    data = {"negocio": "Casa Lola", "productos": ["Torta"], key: "Calle 10 # 7, tienda 5"}
    assert not judge("Pide la tuya", [{"frase": "Pide la tuya", "tipo": "monto"}], data).accepted
    assert proof("Tienda", "Tienda", data)
