"""m-25436058: an address proves a claim only when the claim says its words in one run and in the
saved order, without dropping what after them makes it another place."""

from __future__ import annotations

import pytest

from qualify_api.creative.image_pipeline.style_check import judge, proof


def _data(own: str) -> dict[str, object]:
    return {"negocio": "Casa Lola", "productos": ["Hamburguesa Doble"], "direccion": own}


def _accepted(own: str, said: str) -> list[bool]:
    """What `proof` and `judge`, for any text and for a text of a piece, say of `said`."""
    phrases = [{"frase": said, "tipo": "producto"}]
    return [proof(said, said, _data(own)) == own] + [
        judge(said, phrases, _data(own), in_a_piece=piece).accepted for piece in (False, True)
    ]


@pytest.mark.parametrize(
    ("own", "said"),
    [
        ("Calle 10 # 7", "Calle 7 # 10"),
        ("Piso 2 local 3", "Piso 3, local 2"),
        ("Calle 12 sur #45-10", "Calle 12 #45-10"),
        ("Carrera 7 B", "Carrera 7"),
        ("Calle 10 A", "Calle 10"),
    ],
)
def test_an_address_reordered_or_cut_is_refused(own: str, said: str) -> None:
    assert _accepted(own, said) == [False, False, False]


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
        ("Calle 10 #5-20 Barrio Centro", "Calle 10 #5-20"),
        ("Calle 10 #5-20 Barrio Centro", "Calle 10 #5-20, Barrio Centro"),
        ("Avenida Italia 3456 esquina Comercio", "Avenida Italia 3456 esquina Comercio"),
        ("Avenida Italia 3456 esquina Comercio", "Avenida Italia 3456"),
        ("Italia 3456 y Comercio", "Italia 3456"),
        ("Calle 10 #5-20, piso 2, Barrio Centro", "Calle 10 #5-20, piso 2, Barrio Centro"),
        ("Calle 10 #5-20, Barrio Centro", "Calle 10 #5-20, Barrio Centro"),
        ("Centro Comercial Andino, local 214", "Centro Comercial Andino, local 214"),
    ],
)
def test_an_address_said_as_saved_is_proven(own: str, said: str) -> None:
    assert _accepted(own, said) == [True, True, True]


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
def test_a_harmless_cut_or_reorder_is_refused_on_purpose(own: str, said: str) -> None:
    """The accepted cost (m-25436058): words cannot tell these from a change of place, so they
    are refused."""
    assert _accepted(own, said) == [False, False, False]


def test_an_address_with_the_business_name_in_it_is_proven_in_full() -> None:
    """By `proof`: `judge` refuses it with or without the address rule."""
    own = "Calle 10 # 7 frente a Casa Lola local 2"
    assert proof(own, own, _data(own)) == own
