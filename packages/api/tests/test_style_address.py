"""m-25436058: an address proves a claim only when the claim says its words in one run and in the
saved order, without dropping what after them makes it another place."""

from __future__ import annotations

import pytest

from qualify_api.creative.image_pipeline.style_check import judge, mixed, proof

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


VERBATIM = [
    "Calle 10 # 7, a una cuadra del parque",
    "Calle 12, Sur",
    "Calle 12 (sur) #45-10",
    "Calle 12 - sur",
    "Carrera 7, Norte # 5",
    "Calle 10 del sur",
    "Carrera 15 # 93-60, local 201",
    "Calle 45 A # 12-30, apto 502, torre 3",
    "Diagonal 25 F bis # 9-12",
    "Transversal 5 E # 3-40 este",
    "Avenida 4 con calle 11, Edificio Andino, piso 2",
    "Carrera 43 A N° 1 Sur - 100",
    "Calle 8 # 3-14, a 50 metros del terminal",
    "Carrera 5 entre calles 8 y 9, frente a la plaza",
    "Barrio La Concordia, calle 4 con carrera 6, esquina",
    "Avenida Libertador, Centro Comercial Sambil, nivel feria, local 12",
    "Calle 14 entre carreras 22 y 23, casa 22-45",
    "Avenida 19 de Abril, edificio Don Pedro, piso 1, apto 1-B",
    "Urbanización Las Acacias, vereda 3, casa 7",
    "Carrera 8 con calle 5, diagonal a la iglesia",
    "Avenida 18 de Julio 1234, apto 301",
    "Bulevar Artigas 1825 bis",
    "Colonia 892 esquina Andes",
    "Rambla República del Perú 1015, frente a la playa",
    "Camino Maldonado 5600, km 8",
    "Calle 72 # 10-07 Norte, oficina 401",
    "Calle 5 # 3-20, Cúcuta, Norte de Santander",
    "Carrera 27 # 36-14 o local 3",
    "Calle 10 A # 5-25, e interior 4",
    "Manzana 4 casa 12, barrio El Prado",
    "Calle 30 sur # 25-10, a dos cuadras del metro",
]


@KEYS
@pytest.mark.parametrize("prefix", ["", "Estamos en ", "Visítanos: "])
@pytest.mark.parametrize("own", VERBATIM)
def test_an_address_copied_word_for_word_is_proven(key: str, prefix: str, own: str) -> None:
    said = prefix + own
    assert _judged(_data(key, own), said, [(said, "producto")]) == [True, True]


@KEYS
@pytest.mark.parametrize(
    ("own", "said"),
    [
        ("Calle 12 Norte de Cali", "Calle 12"),
        ("Avenida 6 Norte de Cali", "Avenida 6"),
    ],
)
def test_the_north_of_a_city_is_not_dropped(key: str, own: str, said: str) -> None:
    assert _accepted(key, own, said) == [False, False, False]


@KEYS
def test_punctuation_is_not_skipped_to_find_a_qualifier(key: str) -> None:
    """The «a» of «a domicilio» is not the letter of «Calle 10 A»."""
    data = _data(key, "Calle 10 A", entregas="a domicilio")
    listed = [("Calle 10", "producto"), ("a domicilio", "invitacion")]
    assert _judged(data, "Calle 10, a domicilio", listed) == [False, False]


ABBREVIATED = [
    "Cra. 7 # 45-10",
    "Cl. 10 # 7-20",
    "Av. Italia 2020",
    "Calle 10 No. 7-20",
    "Cra. 7 No. 45-10",
    "Carrera 7 A bis No. 45-10, Cali",
    "Calle 10 Nº. 7",
    "Dg. 25 # 9-12",
    "Diag. 25 # 9-12",
    "Tv. 45 # 3-20",
    "Tv. 45 No. 3-20",
    "Transv. 5 E con Calle 3",
    "Bv. Artigas 1825",
    "Avda. Libertador 1200",
    "Calle 10 Nro. 7-20",
    "Calle 10 Núm. 7-20",
    "Estamos en la Cra. 7 # 45-10",
]


@KEYS
@pytest.mark.parametrize("own", ABBREVIATED)
def test_the_period_of_an_abbreviation_does_not_cut_the_address(key: str, own: str) -> None:
    """m-25446249: said as saved, it was refused."""
    assert _accepted(key, own, own) == [True, True, True]


@KEYS
def test_an_abbreviated_address_with_a_sentence_after_it(key: str) -> None:
    said = "Cra. 7 # 45-10"
    data = _data(key, f"{said}. Envíos a todo Cali")
    assert proof(said, said, data) == data[key]
    assert _judged(data, said, [(said, "producto")]) == [True, True]


@pytest.mark.parametrize(
    ("own", "said"),
    [("Cra. 7 # 45-10", "Cra 7 # 45-10"), ("Cra 7 # 45-10", "Cra. 7 # 45-10")],
)
def test_the_period_may_be_on_either_side(own: str, said: str) -> None:
    """Only `direccion`, as in `test_a_saved_address_takes_other_punctuation`."""
    assert _accepted("direccion", own, said) == [True, True, True]


@KEYS
@pytest.mark.parametrize(
    ("own", "said"),
    [
        ("Cra. 7 # 45-10", "Cra. 45 # 7-10"),
        ("Cl. 10 # 7", "Cl. 7 # 10"),
        ("Cl. 12 sur #45-10", "Cl. 12 #45-10"),
        ("Cra. 7 # 45-10", "Cl. 7 # 45-10"),
        ("Cra. 7 bis", "Cra. 7"),
        ("Calle 10 No. 7-20", "Calle 7 No. 10-20"),
        ("Calle 12 sur No. 45-10", "Calle 12 No. 45-10"),
        ("Av. 6 Norte", "Av. 6"),
    ],
)
def test_an_abbreviated_address_reordered_or_cut_is_refused(key: str, own: str, said: str) -> None:
    assert _accepted(key, own, said) == [False, False, False]


@KEYS
def test_a_line_break_after_an_abbreviation_still_separates(key: str) -> None:
    own = "Cerveza en cl\n2 pizzas"
    assert proof("cl 2 pizzas", "cl 2 pizzas", _data(key, own)) is None


@pytest.mark.parametrize(
    ("key", "own", "said"),
    [
        (
            "lo_que_escribio_el_dueno",
            "Habitación sobre la Av. Desayuno incluido",
            "Habitación con desayuno incluido",
        ),
        (
            "lo_que_escribio_el_dueno",
            "Balcón sobre la Av. Desayuno incluido",
            "Balcón incluido",
        ),
        ("lo_que_vende", "Balcón sobre la Av. Desayuno incluido", "Balcón incluido"),
        ("lo_que_vende", "Queso fresco, sede Av. Pan integral", "Queso integral"),
        ("lo_que_escribio_el_dueno", "Queso fresco, sede Av. Pan integral", "Queso integral"),
        (
            "lo_que_vende",
            "Cerveza artesanal de treinta y tres cl. 2 pizzas dulces",
            "Pizzas artesanales",
        ),
        ("lo_que_vende", "Sedes: Cra. 7 # 45-10 y Cl. 9 # 20-30", "Cra. 9 # 20-30"),
        ("lo_que_escribio_el_dueno", "Sedes: Cra. 7 # 45-10 y Cl. 9 # 20-30", "Cra. 9 # 20-30"),
        (
            "lo_que_escribio_el_dueno",
            "Envíos gratis hasta la Cl. 80 desde la Cra. 7",
            "Envíos gratis hasta la Cra. 80 desde la Cl. 7",
        ),
    ],
)
def test_outside_an_address_an_abbreviation_still_ends_the_sentence(
    key: str, own: str, said: str
) -> None:
    """The owner's other values are split at every period: nothing crosses it."""
    data = _data(key, own)
    assert proof(said, said, data) is None
    assert _judged(data, said, [(said, "producto")]) == [False, False]


@pytest.mark.parametrize(
    ("key", "own", "said"),
    [
        ("lo_que_vende", "Local en la Av. Pan integral", "Pan integral"),
        ("lo_que_escribio_el_dueno", "Abrimos en la Av. Cerrado los lunes", "Cerrado los lunes"),
        (
            "lo_que_escribio_el_dueno",
            "Incluye diag. 2 revisiones gratis",
            "2 revisiones gratis",
        ),
        (
            "lo_que_escribio_el_dueno",
            "Talla única num. 36 pares disponibles",
            "36 pares disponibles",
        ),
    ],
)
def test_what_follows_an_abbreviation_is_a_sentence_of_its_own(
    key: str, own: str, said: str
) -> None:
    assert proof(said, said, _data(key, own)) == own


@pytest.mark.parametrize(
    "advice", ["Guarda la planta lejos de la Av. 18 de Julio", "Usa cl. 5, con agua"]
)
def test_advice_with_an_abbreviation_said_as_written_is_not_mixed(advice: str) -> None:
    data = {"negocio": "Casa Lola", "lo_que_escribio_el_dueno": advice}
    assert mixed(advice, data) is None


@KEYS
@pytest.mark.parametrize("own", ABBREVIATED)
def test_periods_take_nothing_from_an_address(key: str, own: str) -> None:
    """What is accepted with no period in the abbreviations is accepted with them."""
    plain = own.replace(". ", " ")
    assert _accepted(key, plain, plain) == [True, True, True]
    assert _accepted(key, own, own) == [True, True, True]


def _phrases_of(data: dict[str, object], text: str, phrases: list[str]) -> list[bool]:
    return _judged(data, text, [(phrase, "producto") for phrase in phrases])


@pytest.mark.parametrize(
    ("text", "parking"),
    [
        ("Parqueadero, Tv. 45 No. 3-20", "Parqueadero"),
        ("Parqueadero en la Tv. 45 No. 3-20", "Parqueadero"),
        ("Tv. 45 No. 3-20, Con parqueadero", "Con parqueadero"),
    ],
)
def test_a_door_number_does_not_lend_its_no(text: str, parking: str) -> None:
    address = "Tv. 45 No. 3-20"
    data = _data("direccion", address, lo_que_vende="No tenemos parqueadero")
    assert proof(parking, text, data) is None
    assert _phrases_of(data, text, [address, parking]) == [False, False]
    assert _phrases_of(data, text, [text]) == [False, False]


@pytest.mark.parametrize("between", [", ", "\n"])
def test_a_door_number_does_not_lend_its_no_to_a_denial(between: str) -> None:
    address, bread = "Tv. 45 No. 3-20", "Pan sin gluten"
    text = f"{address}{between}{bread}"
    data = _data("direccion", address, lo_que_vende="No tenemos pan sin gluten")
    assert proof(bread, text, data) is None
    assert _phrases_of(data, text, [address, bread]) == [False, False]


@KEYS
@pytest.mark.parametrize(
    "said",
    ["Sin parqueadero", "Sin parqueadero gratis", "Sin parqueadero en la Cra. 7 No. 45-10"],
)
def test_a_door_number_is_not_the_denial_of_what_follows(key: str, said: str) -> None:
    data = _data(key, "Cra. 7 No. 45-10, parqueadero gratis")
    assert proof(said, said, data) is None
    assert _phrases_of(data, said, [said]) == [False, False]


@pytest.mark.parametrize(
    "text",
    [
        "Envío gratis, Av. Italia 2020",
        pytest.param(
            "Av. Italia 2020, Envío gratis",
            marks=pytest.mark.xfail(
                strict=True,
                reason="as with «Italia 2020»: the sentence says «Italia», so the limit is kept",
            ),
        ),
    ],
)
def test_a_limit_beside_an_address_is_kept(text: str) -> None:
    data = _data("direccion", "Av. Italia 2020", lo_que_vende="Envío gratis solo en Italia")
    assert proof("Envío gratis", text, data) is None
    assert _phrases_of(data, text, ["Envío gratis", "Av. Italia 2020"]) == [False, False]


@pytest.mark.parametrize(
    ("key", "own", "said"),
    [
        ("direccion", "Cra. 7 No. 45-10, parqueadero gratis", "Parqueadero gratis"),
        ("lugar", "Cra. 7 No. 45-10, parqueadero gratis", "Parqueadero gratis"),
        ("direccion", "Cra. 7 No. 45-10, Cali", "Estamos en Cali"),
        ("direccion", "Cra. 7 No. 45-10, Cali", "Cali"),
        ("direccion", "Calle 10 No. 7-20, Barrio Centro", "Barrio Centro"),
        ("direccion", "Calle 10 No. 7-20 Local 3", "Local 3"),
        ("direccion", "Calle 10 No. 7-20, envíos gratis", "Envíos gratis"),
    ],
)
def test_what_is_beside_an_abbreviated_address_is_still_proven(
    key: str, own: str, said: str
) -> None:
    assert _accepted(key, own, said) == [True, True, True]
