"""What the words of a free design may say. The phrases that pass and the ones that do not come
from the designs saved in the blind test of `docs/plan-diseno-libre.md`."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from qualify_api.claude_tools import ClaudeToolError
from qualify_api.creative.image_pipeline.free_checks import (
    copied,
    free_problems,
    judged_problems,
    lines_of,
    slots,
)
from qualify_api.creative.image_pipeline.free_page import Page, build_page

FACTS = {"producto": "Shawarma de pollo", "precio": "$22.000", "horario": "6 p.m. a 11 p.m."}
DATA = {**FACTS, "descripcion": "Pollo, tomate y salsa de ajo."}


def _page(body: str, css: str = "") -> Page:
    page = build_page(f"<style>{css}</style><div>{body}</div>", FACTS, {"foto"})
    assert not page.unsafe
    return page


@pytest.mark.parametrize(
    "body",
    [
        "<p>Solo diez mil pesos</p>",
        "<p>Diez</p><p>mil pesos</p>",
        "<p>Di<b>ez</b> mil</p>",
        "<p>Dos por uno</p>",
        "<h1>dos</h1><p>por uno</p>",
        "<p>Media docena</p>",
        "<p>Lleva tres y paga dos</p>",
        "<p>A mitad de precio</p>",
        "<p>Gratis hoy</p>",
        "<p>Descuento especial</p>",
    ],
)
def test_amounts_and_offers_in_words_never_pass(body: str) -> None:
    assert free_problems(_page(body), DATA)


@pytest.mark.parametrize(
    "body",
    [
        "<h1>{{producto}}</h1><p>{{precio}}</p><p>Pídelo hoy</p>",
        "<p>Para el que llega con hambre</p>",
        "<p>Ven esta noche</p><p>{{horario}}</p>",
        "<p>Una noche de antojo</p>",
    ],
)
def test_ordinary_words_and_the_saved_data_pass(body: str) -> None:
    assert free_problems(_page(body), DATA) == []


@pytest.mark.parametrize(
    "after",
    "MIL k K. millón millones Millon lucas luca billón billones mill mll mm".split()
    + ["mil sillas", "mil gracias"],
)
def test_a_word_that_multiplies_a_fact_only_when_the_owner_wrote_it(after: str) -> None:
    pages = [
        _page(f"<p>{{{{precio}}}} {after}</p>"),
        _page(f"<p>{{{{precio}}}}<b>{after}</b>"),
    ]
    if after not in ("luca", "lucas"):  # in another line it is somebody's name
        after = after.replace("gracias", "y más")
        pages += [
            _page(f"<p>{{{{precio}}}}</p><p>{after}</p>"),
            _page(f"<p>{{{{precio}}}}<br>({after})</p>"),
        ]
    for page in pages:
        assert free_problems(page, DATA)
        said = {**DATA, "lo_que_escribio_el_dueno": [f"Diez {after} por la casa"]}
        assert free_problems(page, said) == []


@pytest.mark.parametrize(
    "body",
    [
        "<p>Mil gracias por venir</p>",
        "<h1>Mil</h1><p>gracias por venir</p>",
        "<p>{{precio}}</p><p>Mil gracias por venir</p>",
        "<p>Con vitamina K</p>",
        "<p>{{precio}}</p><p>Con vitamina K</p>",
        "<p>Lucas te espera</p>",
        "<p>{{precio}}</p><p>Lucas te espera</p>",
    ],
)
def test_words_that_only_look_like_a_quantity_pass(body: str) -> None:
    assert free_problems(_page(body), DATA) == []


@pytest.mark.parametrize("sign", ["+", "*", ",", " + ", " * ", ", ", ",</p><p>"])
def test_a_sign_does_not_part_a_fact_from_what_multiplies_it(sign: str) -> None:
    assert free_problems(_page(f"<p>{{{{precio}}}}{sign}k</p>"), DATA)
    if "<" not in sign:
        assert free_problems(_page(f"<p>{{{{precio}}}}{sign}lucas</p>"), DATA)


MONEY = {**FACTS, "cifra_1": "50", "cifra_2": "5.000", "cifra_3": "$ 20", "cifra_4": "30"}
TYPED = {
    **DATA,
    "lo_que_escribio_el_dueno": ["Vaso de 50 g, ahorra 5.000 pesos", "Bono de Bs 30, menos $ 20"],
}


def _relabelled(body: str, typed: tuple[str, ...] | None = None) -> list[str]:
    data = TYPED if typed is None else {**DATA, "lo_que_escribio_el_dueno": list(typed)}
    return [p for p in free_problems(build_page(body, MONEY, ()), data) if "moneda" in p]


@pytest.mark.parametrize(
    "money",
    "peso pesos Pesos COP cop bolívar bolívares BOLIVARES Bs bs. VES dólar dólares USD US$ $ UYU "
    "$U euro euros €".split(),
)
def test_a_figure_that_is_not_money_never_gets_a_currency(money: str) -> None:
    for body in (
        "<p>{{cifra_1}} %s</p>",
        "<p>{{cifra_1}}%s</p>",
        "<p>{{cifra_1}} (%s)</p>",
        "<p>{{cifra_1}}<b>%s</b></p>",
        "<p>{{cifra_1}}</p><p>%s</p>",
    ):
        assert _relabelled(body % money), body
    if money != "peso":
        for body in (
            "<p>%s {{cifra_1}}</p>",
            "<p>%s: {{cifra_1}}</p>",
            "<p><b>%s</b>{{cifra_1}}</p>",
            "<p>%s</p><p>{{cifra_1}}</p>",
            "<p>{{producto}} %s {{cifra_1}}</p>",
        ):
            assert _relabelled(body % money), body


@pytest.mark.parametrize(
    "body",
    [
        "<p>{{cifra_1}} pe<b>sos</b></p>",
        "<p>{{precio}}</p><p>$ {{cifra_1}}</p>",
        "<p>{{precio}} $ {{cifra_1}}</p>",
        # typed as money, but not as this one
        "<p>{{cifra_2}} dólares</p>",
        "<p>{{cifra_3}} dólares</p>",
        "<p>{{cifra_4}} pesos</p>",
    ],
)
def test_a_currency_the_owner_did_not_give_that_figure(body: str) -> None:
    assert _relabelled(body)


def test_what_the_owner_wrote_beside_another_figure_is_not_of_this_one() -> None:
    assert _relabelled("<p>{{cifra_1}} pesos</p>", ("Ahorra 5.000 pesos 50 g más",))
    assert _relabelled("<p>$ {{cifra_1}}</p>", ("Lleva 50 $20.000",))
    assert _relabelled("<p>{{cifra_1}} pesos</p>", ("Lleva 150 pesos", "50.000 pesos"))


@pytest.mark.parametrize(
    "body",
    [
        "<p>Ahorra {{cifra_2}} pesos</p>",
        "<p>Ahorra {{cifra_2}}</p><p>PESOS</p>",
        "<p>{{cifra_4}} bolívares</p>",
        "<p>$ {{cifra_3}}</p>",
        "<p>{{cifra_1}} g</p>",
        # the currency is of the price
        "<p>{{precio}} pesos</p>",
        "<p>{{precio}} pesos</p><p>{{cifra_1}} g</p>",
        "<p>{{precio}} COP {{cifra_1}} g</p>",
        "<p>{{cifra_1}} g</p><p>COP {{precio}}</p>",
        "<p>{{cifra_1}}</p><p>COP {{precio}}</p>",
        # not a currency
        "<p>Peso: {{cifra_1}} g</p>",
        "<p>Peso Pluma en vivo</p><p>{{cifra_1}} g</p>",
        "<p>{{cifra_1}} bsas</p><p>Jobs {{cifra_1}}</p>",
        "<p>{{cifra_1}} pesositos</p><p>Eurobuses {{cifra_1}}</p>",
    ],
)
def test_a_currency_the_owner_gave_or_of_another_figure_passes(body: str) -> None:
    assert _relabelled(body) == []


@pytest.mark.parametrize(
    "words",
    [
        "mil pesos",
        "mil sillas",
        "más de mil clientes",
        "dos mil gracias",
        "mil lucas",
        "veinte lucas",
        "veinte k",
        "cienes de recetas",
        "un billón",
    ],
)
def test_quantities_in_words_never_pass(words: str) -> None:
    assert free_problems(_page(f"<p>{words}</p>"), DATA)


@pytest.mark.parametrize(
    ("body", "fine"),
    [
        ("<p>{{precio}} {{cifra_1}}</p>", False),
        ("<p>{{cifra_1}} · {{cifra_2}}</p>", False),
        ("<p>{{precio}} por {{cifra_1}} porciones</p>", True),
        ("<p>{{producto}} {{precio}}</p>", True),
        ("<p>{{precio}}</p><p>{{cifra_1}}</p>", True),
        ("<p>{{horario}} · {{precio}}</p>", True),
    ],
)
def test_a_line_made_only_of_facts_is_checked_too(body: str, fine: bool) -> None:
    page = build_page(body, {**FACTS, "cifra_1": "10", "cifra_2": "50"}, ())
    assert (free_problems(page, DATA) == []) is fine


def test_every_visible_line_is_read_and_the_data_is_not() -> None:
    lines = lines_of(_page("<h1>{{producto}}</h1><p>Jugoso</p><p>Pi<b>de</b> ya</p>"))
    texts = " / ".join(slots(lines).values())
    assert "Jugoso" in texts and "Pide ya" in texts and "Shawarma" not in texts


def test_a_line_that_was_not_read_is_not_accepted() -> None:
    assert judged_problems(_page("<p>Hecho a mano</p>"), {}, DATA)


HEADLINES = {
    "horario": "Lun a dom 4 p. m. a 11 p. m.",
    "direccion": "Korner Club, Paramillo, San Cristóbal",
    "lo_que_escribio_el_dueno": [
        "Hoy abrimos, te esperamos esta noche.",
        "Dónde estamos: nuestra dirección, para que lleguen fácil.",
    ],
}
#: how Haiku labelled each line of the real designs, taken alone
KINDS = {"HOY": "condicion", "ESTA": "condicion", "NOCHE": "condicion"}


def _judged(*blocks: str, unread: str = "", data: dict = HEADLINES) -> list[str]:
    body = "".join(f"<p>{block}</p>" for block in blocks)
    page = build_page(body, {**FACTS, "direccion": HEADLINES["direccion"]}, ())
    read = {
        slot: [{"frase": text, "tipo": KINDS.get(text, "servicio")}]
        for slot, text in slots(lines_of(page)).items()
        if text != unread
    }
    return judged_problems(page, read, data)


@pytest.mark.parametrize(
    "blocks",
    [
        ("HOY", "ABRIMOS"),
        ("ESTA", "NOCHE"),
        ("DÓNDE", "ESTAMOS"),
        ("ESTAMOS", "AQUÍ", "{{direccion}}"),
        ("AQUÍ", "ESTAMOS", "{{direccion}}"),
        ("TE", "ESPERAMOS", "ESTA NOCHE"),
    ],
)
def test_a_headline_split_over_lines_is_read_as_one(blocks: tuple[str, ...]) -> None:
    assert _judged(*blocks) == []


@pytest.mark.parametrize(
    "blocks",
    [
        ("HOY", "GRATIS"),
        ("ABRIMOS", "24 HORAS"),
        ("ENVÍO", "GRATIS"),
        ("HOY", "CERRADO"),
        ("HOY NO", "ABRIMOS"),
        ("ABRIMOS", "MAÑANA"),
        ("SOLO", "HOY"),
        ("LOS MEJORES", "ABRIMOS"),
        ("HOY", "SHAWARMAS"),
        ("SOMOS EL ÚNICO", "ABRIMOS"),
        ("EL MÁS", "ABRIMOS"),
        ("NUNCA", "ABRIMOS"),
        ("SOLO", "HOY", "ABRIMOS"),
        ("HOY", "{{horario}}", "ABRIMOS"),
    ],
)
def test_joining_lines_does_not_back_a_false_claim(blocks: tuple[str, ...]) -> None:
    assert _judged(*blocks)


NAMED = ("{{producto}}", "Con picante", "Sin tomate", "{{precio}}")


@pytest.mark.parametrize(
    ("typed", "blocks"),
    [
        ("Hoy abrimos, te esperamos esta noche.", ("HASTA HOY", "ABRIMOS")),
        ("Hoy abrimos, mañana no.", ("HOY NO", "ABRIMOS")),
        ("Hoy abrimos, mañana no.", ("MAÑANA ABRIMOS", "HOY NO")),
        ("Hoy no abrimos, mañana sí.", ("MAÑANA NO", "HOY SÍ ABRIMOS")),
        ("Con queso, sin cebolla.", ("SIN QUESO", "CON CEBOLLA")),
        ("Carne de res, no de cerdo.", ("CARNE DE CERDO", "NO DE RES")),
        (
            "Tenemos parqueadero para motos, no para carros.",
            ("PARQUEADERO PARA CARROS", "NO PARA MOTOS"),
        ),
        (
            "Cerramos la sede de Paramillo y abrimos en Barrio Obrero.",
            ("ABRIMOS EN PARAMILLO", "CERRAMOS BARRIO OBRERO"),
        ),
        ("Hoy abrimos hasta tarde.", ("DESDE TARDE", "ABRIMOS HOY")),
        ("No tenemos parqueadero.", ("TENEMOS", "PARQUEADERO")),
        ("Hoy abrimos solo hasta las 3.", ("HOY", "ABRIMOS")),
        ("Abrimos hoy si no llueve.", ("ABRIMOS", "HOY")),
        ("Hoy abrimos la sede de Paramillo.", ("HOY", "ABRIMOS")),
        ("Hoy abrimos, pero solo para llevar.", ("HOY", "ABRIMOS")),
        ("Hoy abrimos, aunque sin domicilios.", ("HOY", "ABRIMOS")),
        ("Creemos que hoy abrimos.", ("HOY", "ABRIMOS")),
        ("Nadie dijo que hoy abrimos.", ("HOY", "ABRIMOS")),
        ("Abrimos en diciembre.", ("ABRIMOS", "EN")),
        ("Hoy abrimos.", ("ESTAMOS", "AQUÍ")),
        ("Hoy abrimos.", ("YA NO", "ESTAMOS AQUÍ", "{{direccion}}")),
    ],
)
def test_joined_lines_say_only_what_the_owner_said_in_that_order(
    typed: str, blocks: tuple[str, ...]
) -> None:
    assert _judged(*blocks, data={**HEADLINES, "lo_que_escribio_el_dueno": [typed]})


def test_words_of_a_description_are_not_reordered_beside_the_name() -> None:
    saved = "Pollo asado con tomate y salsa de ajo, sin picante."
    assert _judged(*NAMED, data={**HEADLINES, "descripcion": saved})


def test_here_we_are_needs_a_saved_address() -> None:
    data = {key: value for key, value in HEADLINES.items() if key != "direccion"}
    assert _judged("ESTAMOS", "AQUÍ", "{{direccion}}", data=data)


def test_joining_lines_does_not_rescue_an_unread_one() -> None:
    assert any("«HOY»" in problem for problem in _judged("HOY", "ABRIMOS", unread="HOY"))


def test_the_phrases_of_the_example_are_not_repeated() -> None:
    example = ["EL SABOR QUE", "NOS UNE", "Pide ya", "Pollo, tomate y salsa de ajo"]

    def said(text: str) -> list[str]:
        return copied(_page(f"<p>{text}</p>"), example, DATA)

    assert said("el sabor que nos une") and said("Aquí, el sabor que nos une") and said("Pide ya")
    assert said("Pollo, tomate y salsa de ajo") == []  # the owner says it too
    assert said("Otra noche distinta") == []


def test_an_example_that_was_not_transcribed_is_an_error(monkeypatch) -> None:
    from uuid import uuid4

    from qualify_api.claude_tools import Attribution
    from qualify_api.creative.image_pipeline.free_checks import SmallCalls

    usage = SimpleNamespace(
        input_tokens=1, output_tokens=1, cache_read_input_tokens=0, cache_creation_input_tokens=0
    )
    empty = SimpleNamespace(id="m", usage=usage, model="m", stop_reason="end_turn", content=[])
    client = SimpleNamespace(messages=SimpleNamespace(create=lambda **_: empty))
    monkeypatch.setattr("qualify_api.claude_tools._consumption_sink", lambda _row: None)
    calls = SmallCalls(client, Attribution(feature="free-design", tenant_id=uuid4()))
    with pytest.raises(ClaudeToolError):
        calls.example([])


# -- how many there are (DISENOLIBRE-003, `docs/plan-diseno-libre.md` §8.6) -------------------

BOTH = "Combo mixto con papas y Coca-Cola, con su precio, para el que quiere probar las dos carnes."
COUNTED = ("{{producto}}", "LAS DOS", "{{precio}}")


def _refused(name: str, typed: str, *blocks: str, saved: str = "") -> bool:
    """By the code alone, whatever Haiku reads."""
    facts = {"producto": name, "precio": "$29.000"}
    page = build_page("".join(f"<p>{block}</p>" for block in blocks), facts, ())
    data = {
        **facts,
        "productos": [name],
        "descripcion_del_producto": saved,
        "lo_que_escribio_el_dueno": [typed],
    }
    return bool(free_problems(page, data))


def test_the_count_of_the_real_piece_is_still_sent_back() -> None:
    """True, and refused: every exception that let it pass let a false offer through as well."""
    saved = "Shawarma mixto de 300 g + papas + refresco de botella."
    assert _refused("Combo Mixto", BOTH, "LAS DOS", "¿Qué carne quieres?", saved=saved)


@pytest.mark.parametrize(
    ("name", "typed", "blocks"),
    [
        # beside the name and the price, it is two of the product
        ("Hamburguesa", "Hamburguesa para el que quiere probar las dos carnes", COUNTED),
        ("Hamburguesa", "Hamburguesa con dos carnes", COUNTED),
        ("Hamburguesa", "Hamburguesa con 2 carnes", COUNTED),
        ("Pechuga de pollo", "2 carnes", COUNTED),
        ("Docena mixta", "Docena mixta de pollo y carne", COUNTED),
        ("Papas fritas", "Shawarma mixto de pollo y carne", COUNTED),
        ("Combo Mixto", "Shawarma mixto de pollo y carne", COUNTED),
        ("Salsa de ajo", "Lleva 2 salsas", COUNTED),
        ("Salsa de ajo", "Lleva 3 salsas", ("{{producto}}", "Tres salsas", "{{precio}}")),
        ("Queso costeño", "Lleva 2 quesos", ("{{producto}}", "Dos quesos", "{{precio}}")),
        ("Combo Mixto", "El Combo Familiar trae 2 presas", ("Dos presas",)),
        ("Combo Mixto", "Combo para dos personas", COUNTED),
        ("Combo Mixto", "Abrimos a las 2", COUNTED),
        *(
            ("Combo Mixto", BOTH, blocks)
            for blocks in (
                ("Dos combos",),
                ("Lleva dos",),
                ("Dos por uno",),
                ("Las dos carnes gratis",),
                (*COUNTED, "La segunda gratis"),
                (*COUNTED, "Paga una"),
                (*COUNTED, "¿Una para ti y una para tu pareja?"),
                (*COUNTED, "¿Una para cada uno?"),
                (*COUNTED, "¿Papas o ensalada?"),
            )
        ),
    ],
)
def test_a_count_that_reads_as_an_offer_is_sent_back(
    name: str, typed: str, blocks: tuple[str, ...]
) -> None:
    assert _refused(name, typed, *blocks)
