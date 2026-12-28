"""What the words of a free design may say. The phrases that pass and the ones that do not come
from the designs saved in the blind test of `docs/plan-diseno-libre.md`."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from qualify_api.claude_tools import ClaudeToolError
from qualify_api.creative.image_pipeline.free_checks import (
    copied,
    counts_of,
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
    lines = {"linea_1": ("Hecho a mano",)}
    assert judged_problems(lines, {}, DATA)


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


# -- how many there are (DISENOLIBRE-003) ---------------------------------------------------

BOTH = "Combo mixto con papas y Coca-Cola, con su precio, para el que quiere probar las dos carnes."


def _counted(*blocks: str, typed: str = BOTH, saved: str = "Shawarma mixto de 300 g") -> bool:
    """Whether the page passes the rules and, with the phrases Haiku read then, the verdict."""
    facts = {"producto": "Combo Mixto", "precio": "$29.000"}
    page = build_page("".join(f"<p>{block}</p>" for block in blocks), facts, ())
    data = {
        **facts,
        "productos": ["Combo Mixto"],
        "descripcion_del_producto": saved,
        "lo_que_escribio_el_dueno": [typed],
    }
    lines = lines_of(page)
    read = {
        slot: [{"frase": text, "tipo": "invitacion" if "?" in text else "producto"}]
        for slot, text in slots(lines).items()
    }
    judged = judged_problems(lines, read, data, counts_of(page, data))
    return not (page.problems or free_problems(page, data) or judged)


@pytest.mark.parametrize(
    "blocks",
    [
        ("LAS DOS",),
        ("{{producto}}", "LAS DOS", "{{precio}}"),
        ("LAS DOS", "¿Qué carne quieres?"),
        ("LAS DOS", "CARNES"),
        ("LAS<b> DOS</b>",),
        ("Las dos carnes",),
        ("Dos carnes",),
        ("¡Prueba las dos!",),
        ("LAS DOS", "LAS DOS", "¿Qué carne quieres?"),  # its shadow behind, as in DISENOLIBRE-003
        ("Prueba las dos carnes", "¿Qué carne prefieres?"),
    ],
)
def test_a_count_the_owner_gave_passes(blocks: tuple[str, ...]) -> None:
    assert _counted(*blocks)


@pytest.mark.parametrize(
    ("said", "typed", "saved"),
    [
        ("Las dos carnes", "Combo mixto con 2 carnes", ""),
        ("LAS DOS", "Combo mixto trae las dos carnes y papas.", ""),
        ("LAS DOS", "Dos carnes", "Dos carnes y papas"),
        ("LAS DOS", "Combo mixto de pollo y carne", ""),
        ("LAS DOS", "Combo mixto lleva 2 carnes", ""),
        ("LAS DOS", "Haz algo bonito", "Shawarma mixto de pollo y carne."),
        ("LAS DOS", BOTH, "Shawarma mixto de 300 g + papas + refresco de botella."),
    ],
)
def test_it_may_be_in_figures_in_the_product_or_as_a_pair(
    said: str, typed: str, saved: str
) -> None:
    assert _counted(said, typed=typed, saved=saved)


@pytest.mark.parametrize(
    "blocks",
    [
        ("2x1",),
        ("Dos por uno",),
        ("Lleva dos",),
        ("Las dos sedes",),
        ("A las dos",),
        ("Abierto de las dos a las cinco",),
        ("Dos combos",),
        ("Los dos",),
        ("Tres carnes",),
        ("Dos",),
        ("Dos mil",),
        ("Dos pesos",),
        ("Las dos salsas",),
        ("LAS DOS en una sede",),
        ("Las dos al precio de una",),
        ("Las dos carnes gratis",),
        ("LAS DOS {{precio}}",),
        ("La segunda gratis",),
        ("LAS DOS", "por uno"),
        ("LAS DOS", "por el precio de una"),
        ("LAS DOS", "La segunda gratis"),
        ("LAS DOS", "a mitad de precio"),
        ("LAS DOS", "Paga una"),
        ("Lleva", "las dos"),
        ("LAS DOS", "mil pesos"),
        ("LAS DOS", "salsas"),
        ("LAS DOS", "sedes"),
        ("LAS DOS", "carnes gratis"),
        ("LAS DOS", "de la tarde"),
        ("Abrimos a", "LAS DOS"),
        ("Las dos en un solo precio",),
        ("Las dos carnes en un mismo precio",),
        ("Las dos carnes en un solo combo",),  # true, and sent back: the tail is not of the shape
        ("Las dos en un combo",),
        ("Las dos en un precio",),
        ("Las dos en una carnes",),
        ("Las dos juntas",),
        ("Combo", "LAS DOS"),
        ("Combos", "LAS DOS"),
        ("Papas", "LAS DOS"),
        ("LAS DOS", "a solo {{precio}}"),
        ("LAS DOS", "¿Qué carne quieres?", "por el precio de una"),
        ("DOS CARNES", "UN PRECIO"),
        ("LAS DOS", "CARNES", "dobles"),
    ],
)
def test_the_same_number_of_something_else_or_to_sell_does_not(blocks: tuple[str, ...]) -> None:
    assert not _counted(*blocks)


@pytest.mark.parametrize(
    ("said", "typed"),
    [
        ("LAS DOS", "Haz algo bonito"),
        ("LAS DOS", "Shawarma mixto"),
        ("LAS DOS", "Shawarma mixto de pollo, carne y cerdo"),
        ("LAS DOS", "Shawarma mixto de pollo y carne y cerdo"),
        ("LAS DOS", "Shawarma mixto de pollo o carne"),
        ("LAS DOS", "Elige una de las dos carnes"),
        ("LAS DOS", "Usa las dos fotos"),
        ("LAS DOS", "Combo para dos personas"),
        ("LAS DOS", "Abrimos a las 2"),
        ("Dos carnes", "Lleva dos carnes por el precio de una"),
        ("Dos carnes", "No digas las dos carnes"),
        ("Dos carnes", "¿Las dos carnes?"),
        ("Dos carnes", "Los martes van las dos carnes"),
        ("Las dos carnes", "Para socios, las dos carnes"),
        ("LAS DOS", "Prueba las dos carnes. Los lunes no van las dos"),
        ("Dos carnes", "Combo mixto. Con dos carnes cuesta 35.000"),
        ("LAS DOS", "Combo mixto. Con dos carnes cuesta 35.000"),
        ("Dos carnes", "Trae dos carnes por $5.000 más"),
        ("Dos carnes", "Combo mixto con pollo. Trae dos carnes por $5.000 más"),
        ("Dos carnes", "Las dos carnes van aparte"),
        ("Dos carnes", "Combo mixto con pollo. Las dos carnes van aparte"),
        ("Las dos carnes", "Combo mixto trae una carne, el Combo Familiar trae las dos carnes"),
        ("LAS DOS", "Combo mixto trae una carne, el Combo Familiar trae las dos carnes"),
        ("Las dos carnes", "Jamás pongas las dos carnes"),
        ("Las dos carnes", "Quita las dos carnes del texto"),
        ("Dos carnes", "Máximo dos carnes"),
        ("Dos carnes", "Mínimo dos carnes"),
        ("Dos carnes", "Casi dos carnes"),
        ("Dos carnes", "Antes traía dos carnes"),
        ("Dos carnes", "Próximamente dos carnes"),
        ("Las dos carnes", "Antes traía las dos carnes, ahora viene de pollo"),
        ("Dos salsas", "Dos salsas incluidas en el combo familiar"),
        ("LAS DOS", "Shawarma mixto con dos salsas y una carne"),
        ("Dos hamburguesas", "Las dos hamburguesas cuestan 50.000"),
        ("Dos hamburguesas", "Dos hamburguesas a 30.000"),
        ("Dos presas", "El Combo Familiar trae 2 presas"),
        ("LAS DOS", "Combo: 2 presas de pollo"),
        ("LAS DOS", "Imagen con dos platos sobre la mesa"),
        ("LAS DOS", "Imagen con dos shawarmas y fondo rojo"),
        ("Las dos carnes", "Las 12 y 2 carnes"),
        ("Dos carnes", "1/2 carnes"),
        ("Dos carnes", "Las primeras dos carnes"),
        ("Las dos carnes", "No, las dos carnes"),
        ("LAS DOS", "Shawarma mixto de pollo y carne vegetal"),
        ("LAS DOS", "El shawarma mixto de pollo y carne se acabó"),
        ("LAS DOS", "Combo familiar, para el que quiere probar las dos carnes"),
        ("LAS DOS", "Combo mixto con recargo, para el que quiere probar las dos carnes"),
    ],
)
def test_what_the_owner_limits_denies_or_counts_of_another_thing_proves_nothing(
    said: str, typed: str
) -> None:
    assert not _counted(said, typed=typed)


@pytest.mark.parametrize(
    ("said", "saved", "more"),
    [
        ("LAS DOS", "Shawarma mixto con dos salsas y una carne", {}),
        ("Dos salsas", "Dos salsas por $4.000", {}),
        ("Dos salsas", "Dos salsas adicionales por $4.000", {}),
        # it counts one thing in one text, and another text has something to say of it
        ("LAS DOS", "Dos carnes", {"lo_que_escribio_el_dueno": ["Ya no las trae"]}),
        ("LAS DOS", "Dos carnes", {"lo_que_escribio_el_dueno": ["Con una salsa"]}),
        ("LAS DOS", "Dos carnes", {"lo_que_escribio_el_dueno": ["Solo carne de res"]}),
        ("LAS DOS", "Dos carnes", {"lo_que_escribio_el_dueno": ["Dos salsas"]}),
        ("LAS DOS", "Dos carnes", {"lo_que_vende": "2 presas"}),
        # nobody says of which product
        ("LAS DOS", "Dos carnes", {"productos": ["Combo Mixto", "Combo Familiar"]}),
    ],
)
def test_a_count_of_the_description_needs_the_other_texts_to_agree(
    said: str, saved: str, more: dict
) -> None:
    from qualify_api.creative.image_pipeline.free_counts import owners_counts

    data = {"productos": ["Combo Mixto"], "descripcion_del_producto": saved, **more}
    assert owners_counts(said, data) == {}
    assert owners_counts("LAS DOS", {**data, "descripcion_del_producto": "Dos carnes"}) or more


@pytest.mark.parametrize(
    "blocks",
    [
        ("LAS DOS", "por", "{{precio}}"),
        ("LAS DOS", "solo", "{{precio}}"),
        ("LAS DOS", "a", "{{precio}}"),
        ("LAS DOS", "por solo {{precio}}"),
        ("LAS DOS", "{{precio}}", "cada una"),
        ("{{producto}}", "LAS DOS", "por persona"),
        ("LAS DOS", "a precio especial"),
        ("LAS DOS", "incluidas"),
        ("LAS DOS", "con", "todo"),
        ("LAS DOS", "de siempre"),
        ("LAS DOS", "gaseosas"),
        ("LAS DOS", "papas"),
        ("LAS DOS", "de res"),
        ("Dos carnes", "cada una de {{producto}}"),
        ("Abierto", "hasta", "las dos"),
        ("Hoy", "LAS DOS"),
        ("Nos vemos", "LAS DOS"),
        ("Cerramos", "LAS DOS"),
        ("Te esperamos", "LAS DOS"),
        ("Almuerzo", "LAS DOS"),
        ("Horario", "LAS DOS"),
        ("Llévate", "LAS DOS"),
        ("Pide", "LAS DOS"),
        ("Ordena", "LAS DOS", "{{precio}}"),
        ("Prueba", "LAS DOS"),
        ("LAS DOS", "COCA-COLAS"),
        ("LAS DOS", "PAPAS", "{{precio}}"),
        ("Una", "LAS DOS"),
        ("Una bebida", "LAS DOS"),
        ("Bebidas", "LAS DOS"),
        ("Dos carnes", "dos bebidas"),
        ("Dos carnes", "y dos bebidas"),
        ("Dos carnes", "Bebidas"),
        ("Ahorra", "LAS DOS"),
        ("Aprovecha", "LAS DOS"),
        ("Bono", "LAS DOS"),
        ("LAS DOS", "van por la casa"),
        ("LAS DOS", "invita la casa"),
        ("LAS DOS", "sin costo"),
        ("LAS DOS", "incluida la bebida"),
        ("LAS DOS", "la otra va por cuenta nuestra"),
        ("LAS DOS", "un solo precio"),
        ("LAS DOS", "al mismo precio"),
        ("LAS DOS", "por ese precio"),
        ("LAS DOS", "al precio de siempre"),
        ("LAS DOS", "valen {{precio}}"),
        ("LAS DOS", "DOBLE"),
        ("DOBLE", "LAS DOS"),
        ("LAS DOS", "para ti y tu pareja"),
    ],
)
def test_a_count_beside_another_thing_is_sent_back(blocks: tuple[str, ...]) -> None:
    assert not _counted(*blocks)


@pytest.mark.parametrize(
    ("said", "typed"),
    [
        ("Las dos carnes", "Quita las dos carnes del menu"),
        ("Dos carnes", "Con dos carnes cuesta 35.000"),
        ("LAS DOS", "Con dos colores fuertes"),
        ("Los dos", "Llegamos en dos minutos"),
        ("LAS DOS", "1 o 2 carnes"),
        ("Dos alitas", "12 alitas y 2 salsas"),
        ("Dos carnes", "Las dos carnes, pero el cliente las paga aparte"),
    ],
)
def test_an_owners_text_of_another_shape_proves_no_count(said: str, typed: str) -> None:
    assert not _counted(said, typed=typed, saved="")


#: the words that DISENOLIBRE-003 read and sent, in its order for the «Combo Mixto»
CASE = {
    "rubro": "Restaurante de shawarma",
    "precio": "$29.000",
    "horario": "Lun a dom 4 p. m. a 11 p. m.",
    "productos": ["Combo Mixto"],
    "descripcion_del_producto": "Shawarma mixto de 300 g + papas + refresco de botella.",
    "lo_que_escribio_el_dueno": [BOTH],
}


def _owners(*lines: str, **more: Any) -> dict[str, str]:
    from qualify_api.creative.image_pipeline.free_counts import owners_counts

    return owners_counts("\n".join(lines), CASE | more)


def test_the_real_page_that_was_sent_back_passes() -> None:
    page = ("LAS DOS", "LAS DOS", "¿Qué carne quieres?", "…", "…", "…", "…")
    assert _owners(*page) == {"LAS DOS": "dos"}
    # one line more, wherever it is: only the CSS says what is seen beside what
    assert _owners(*page, "¿Vienes con tu pareja?") == {}


@pytest.mark.parametrize(
    "beside",
    [
        "¿Una para ti y una para tu pareja?",
        "¿Una para cada uno?",
        "¿Vienes con tu pareja?",
        "¿Para compartir en pareja?",
        "¿Papas o ensalada?",
        "¿Coca-Cola o Pepsi?",
        "¿Nos vemos hoy?",
        "¿A qué hora abrimos?",
        "¿Con qué salsa lo quieres?",
        "¿Cuántas te damos?",
        "¿Una bebida o dos?",
        "¿Por el mismo precio?",
        "¿Carne o pollo?",  # this order does not say which two
        "PIDELO HOY",
    ],
)
def test_beside_a_count_only_facts_and_which_meat(beside: str) -> None:
    assert _owners(beside, "LAS DOS", "…") == _owners("…", "LAS DOS", beside, "…") == {}
    assert not _counted("{{producto}}", beside, "LAS DOS", "{{precio}}", saved="")
    assert not _counted("{{producto}}", "LAS DOS", beside, "{{precio}}", saved="")


def test_which_of_the_two_meats_when_the_product_has_both() -> None:
    both = {"descripcion_del_producto": "Shawarma mixto de pollo y carne"}
    both["lo_que_escribio_el_dueno"] = ["Haz algo bonito"]
    assert _owners("¿Carne o pollo?", "LAS DOS", **both)
    assert not _owners("¿Carne o cerdo?", "LAS DOS", **both)


@pytest.mark.parametrize(
    ("said", "typed", "name"),
    [
        ("Dos quesos", "Lleva 2 quesos", "Queso costeño"),
        ("Diez quesos", "Lleva 10 quesos", "Queso costeño"),
        ("Tres salsas", "Lleva 3 salsas", "Salsa de ajo"),
        ("LAS DOS", "Lleva 2 salsas", "Salsa de ajo"),
        ("Los dos", "Lleva 2 sabores", "Helado"),
        ("LAS DOS", "Shawarma mixto de pollo y carne", "Combo Mixto"),
        ("LAS DOS", "Shawarma mixto de pollo y carne", "Papas fritas"),
        ("LAS DOS", "Shawarma mixto de carne y res", "Shawarma mixto"),
        # the shared rules of the style accept these by themselves
        ("Dos quesos", "Lleva dos quesos", "Queso costeño"),
        ("Dos salsas", "Lleva dos salsas", "Salsa de ajo"),
        ("Las dos salsas", "Dos salsas", "Salsa de ajo"),
        ("LAS DOS", "Lleva dos salsas", "Salsa de ajo"),
        ("LAS DOS", "Lleva dos salsas y papas", "Combo Mixto"),
        ("Tres sabores", "Tres sabores", "Helado"),
        ("LAS DOS", "Dos carnes", "Bandeja de carnes"),
        ("LAS DOS", "Lleva dos carnes", "Combo Mixto"),
    ],
)
def test_only_the_meats_of_the_product_are_counted(said: str, typed: str, name: str) -> None:
    more = {"productos": [name], "lo_que_escribio_el_dueno": [typed]}
    assert _owners(said, **more, descripcion_del_producto="") == {}


@pytest.mark.parametrize(
    "more",
    [
        {"productos": ["Combo Mixto", "Combo Familiar"]},
        {"lo_que_vende": "Shawarma de pollo $18.000, Shawarma de carne $20.000"},
        # true, and sent back: the text that names the meats is not of the shape
        {"descripcion_del_producto": "Shawarma mixto de pollo y carne, papas y refresco"},
        {"descripcion_del_producto": "Shawarma mixto de pollo y carne con papas y refresco 400 ml"},
        {"descripcion_del_producto": "Solo de pollo"},
    ],
)
def test_another_text_that_names_a_meat_or_a_number_leaves_it_unproven(more: dict) -> None:
    assert _owners("LAS DOS")
    assert _owners("LAS DOS", **more) == {}
    assert _owners("LAS DOS", lo_que_vende="comida árabe")
