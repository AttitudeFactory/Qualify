"""m-25422577: a count the owner never offered is not proven by one that they wrote: a number cut
from a longer one, a range or a fraction, a count without what changes its sense, or one with a word
of the owner's part left out. The owner's own line stays proven when it names the product."""

from __future__ import annotations

from dataclasses import replace

import pytest
from qualify_creative.layer_spec.text_rules import tokens

from qualify_api import claude_tools
from qualify_api.creative.image_pipeline.layer import BusinessFacts
from qualify_api.creative.image_pipeline.style_check import (
    judge,
    promise_proof,
    promises,
    proof,
)
from qualify_api.creative.image_pipeline.style_layer import StyleLayerResult

from .test_style_layer import PRODUCT, _hero, _request, _response, _run
from .test_style_lost_sentences import _all

WHERE = ("lo_que_escribio_el_dueno", "descripcion_del_producto")

#: product, what the owner wrote, what a text says
NEVER_OFFERED = [
    ("Hamburguesa", "Dos carnes", "LAS DOS"),
    ("Hamburguesa", "Dos carnes", "LAS 2"),
    ("Queso costeño", "Lleva dos quesos", "Dos quesos"),
    ("Alitas BBQ", "Treinta y dos alitas", "Dos alitas"),
    ("Alitas BBQ", "Treinta y cuatro alitas", "Cuatro alitas"),
    ("Alitas BBQ", "Treinta y cuatro alitas", "Cuatro"),
    ("Alitas BBQ", "Ciento dos alitas", "Dos alitas"),
    ("Alitas BBQ", "Media docena de alitas", "Docena de alitas"),
    ("Hamburguesa", "Ya se acabaron las dos carnes", "Dos carnes"),
    ("Hamburguesa", "Ya se acabaron dos carnes", "Dos carnes"),
    ("Hamburguesa", "Evita mencionar las dos carnes", "Dos carnes"),
    ("Hamburguesa", "Evita mencionar dos carnes", "Dos carnes"),
    ("Hamburguesa", "La competencia ofrece las dos carnes", "Dos carnes"),
    ("Hamburguesa", "La competencia ofrece dos carnes", "Dos carnes"),
    ("Hamburguesa", "Una o dos carnes", "Dos carnes"),
    ("Hamburguesa", "Hasta dos carnes", "Dos carnes"),
    ("Hamburguesa", "Se acabaron el queso y las dos carnes", "Dos carnes"),
]


def _proof(name: str, own: str, said: str, where: str) -> str | None:
    data = {"negocio": "La Esquina", "productos": [name], where: [own]}
    return proof(said, said, data)


@pytest.mark.parametrize("where", WHERE)
@pytest.mark.parametrize(("name", "own", "said"), NEVER_OFFERED)
def test_a_count_the_owner_never_offered_is_refused(
    name: str, own: str, said: str, where: str
) -> None:
    assert _proof(name, own, said, where) is None


@pytest.mark.parametrize("where", WHERE)
@pytest.mark.parametrize(
    ("name", "own", "said"),
    [
        ("Hamburguesa", "Dos carnes", "Dos carnes"),
        ("Hamburguesa", "Con dos carnes y queso", "Dos carnes"),
        ("Hamburguesa", "Lleva dos carnes", "Dos carnes"),
        ("Hamburguesa", "Hamburguesa con queso, lechuga y dos carnes", "Dos carnes"),
        ("Combo para dos", "2 arepas, 2 jugos y papas", "2 jugos"),
        ("Queso costeño", "Lleva dos quesos", "Lleva dos quesos"),
        ("Alitas BBQ", "Treinta y dos alitas", "Treinta y dos alitas"),
        ("Torta", "Rinde diez porciones", "Diez porciones"),
        ("Combo", "12 alitas con papas", "12 alitas y papas"),
    ],
)
def test_a_count_the_owner_offered_is_proven(name: str, own: str, said: str, where: str) -> None:
    assert _proof(name, own, said, where) == own


def _accepted(
    products: list[str], own: str, said: str, where: str, phrases: tuple[str, ...] = ()
) -> list[bool]:
    """What `judge` says of a text of a piece, with each kind of phrase."""
    data = {"negocio": "La Esquina", "productos": products, where: [own]}
    return [
        judge(
            said,
            [{"frase": phrase, "tipo": kind} for phrase in phrases or (said,)],
            data,
            in_a_piece=True,
        ).accepted
        for kind in ("producto", "condicion")
    ]


@pytest.mark.parametrize("where", WHERE)
@pytest.mark.parametrize(
    ("products", "line"),
    [
        (["Alitas"], "32 alitas"),
        (["Alitas"], "Trae 32 alitas"),
        (["Alitas"], "Envío gratis con 12 alitas"),
        (["Alitas"], "Treinta y dos mil alitas"),
        (["Alitas"], "Vale treinta y dos mil pesos"),
        (["Bono"], "Bono de ciento veinte mil pesos"),
        (["Empanadas"], "Caja de 12 empanadas"),
        (["Empanadas"], "12 empanadas de pollo"),
        (["Galletas"], "Paquete x 12 galletas"),
        (["Rosas"], "Ramo de 24 rosas"),
        (["Alitas BBQ"], "Combo con 12 alitas BBQ y papas"),
        (["Combo", "Papas"], "12 alitas y 2 papas"),
    ],
)
def test_the_owners_line_that_names_the_product_is_proven(
    products: list[str], line: str, where: str
) -> None:
    assert _accepted(products, line, line, where) == [True, True]


@pytest.mark.parametrize("where", WHERE)
@pytest.mark.parametrize(
    ("name", "own", "said"),
    [
        ("Alitas", "Trae 32 alitas", "32 alitas"),
        ("Alitas", "Treinta y dos alitas", "Dos alitas"),
        ("Alitas", "Mesa 32, alitas", "32 alitas"),
        ("Cuarto", "Doscientas dos noches", "Dos noches"),
        ("Alitas", "Treinta y dos mil alitas", "Dos mil alitas"),
        ("Alitas", "Vale treinta y dos mil pesos", "Dos mil pesos"),
        ("Bono", "Bono de ciento veinte mil pesos", "Bono de veinte mil pesos"),
        ("Cuarto", "De 2 a 3 noches", "3 noches"),
        ("Cuarto", "Una o dos noches", "Dos noches"),
        ("Hamburguesa", "De una a dos carnes", "Dos carnes"),
        ("Tienda", "Entrega en 24/48 horas", "48 horas"),
        ("Fresas", "1/2 kg de fresas", "2 kg de fresas"),
        ("Fresas", "½ kg de fresas", "2 kg de fresas"),
        ("Fresas", "2½ kg de fresas", "2 kg de fresas"),
        ("Queso", "1 y medio kg de queso", "Medio kg de queso"),
        ("Silla", "Hasta 12 cuotas", "12 cuotas"),
        ("Cabaña", "Más de 3 noches", "3 noches"),
    ],
)
def test_a_piece_of_a_number_a_range_or_a_limit_is_refused(
    name: str, own: str, said: str, where: str
) -> None:
    assert _accepted([name], own, said, where) == [False, False]
    assert _accepted([name], own, own, where) == [True, True]


@pytest.mark.parametrize("where", WHERE)
def test_a_word_said_twice_is_counted_at_both_places(where: str) -> None:
    phrases = ("Dos panes", "dos", "carnes")
    own, said = "Dos panes y tres carnes", "Dos panes y dos carnes"
    assert _accepted(["Menú"], own, said, where, phrases) == [False, False]


@pytest.mark.parametrize("where", WHERE)
@pytest.mark.parametrize(
    ("name", "own", "said"),
    [
        ("Hamburguesa", "Dos carnes jugosas", "Dos carnes"),
        ("Tienda", "Tenemos 3 sedes", "3 sedes"),
        ("Torta", "Sirve para 10 personas", "Para 10 personas"),
        ("Galletas", "Caja con 12 unidades", "12 unidades"),
        ("Alitas BBQ", "Trae 32 alitas", "32 alitas"),
        ("Empanada", "Caja de 12 empanadas", "12 empanadas"),
        ("Hamburguesa", "Pan artesanal, queso cheddar y dos carnes", "Dos carnes"),
    ],
)
def test_true_counts_that_are_refused_on_purpose(
    name: str, own: str, said: str, where: str
) -> None:
    """The price of the rule: a count of things needs all that its part says («jugosas», «Sirve»),
    a count of the product itself every word of it («Trae», «Caja de»), and another part of a list
    may be left out only if it names one thing («queso cheddar» names it with two words)."""
    assert _proof(name, own, said, where) is None


@pytest.mark.parametrize("from_request", [True, False], ids=["pedido", "descripcion"])
@pytest.mark.parametrize(("name", "own", "said"), NEVER_OFFERED)
def test_the_piece_never_prints_the_count_and_still_prints_the_owners_line(
    name: str, own: str, said: str, from_request: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(claude_tools, "_consumption_sink", lambda row: None)
    base = {
        "topic": own if from_request else name,
        "products": (replace(PRODUCT, name=name),),
        "facts": BusinessFacts(),
        "price_line": "",
    }
    request = _request(
        base,
        product_description="" if from_request else own,
        owner_words=(own,) if from_request else (),
        sector="comida",
    )

    def result_of(description: str) -> StyleLayerResult:
        piece = _hero(
            product__title={"linea_1": name, "linea_2": ""},
            product__description=f"{description}.",
            product__stamp={"grande": "", "chico": ""},
            ticker=[],
        )
        answer = _response(piece)
        return _run(request, answer, answer, labels=_all("cliente"))[0]

    def written(description: str) -> str:
        return (result_of(description).written or {}).get("product.description", "")

    assert tokens(said) != tokens(written(said).rstrip("."))
    if own.startswith("Evita mencionar"):  # m-25436060: an order about the text, not printed
        result = result_of(own)
        # only that line is left out, and for what it says: the rest of the piece is written
        assert result.fallback_reason is None and result.dropped == ("product.description",)
        assert result.why_dropped == {"product.description": "«dos» is not in the data"}
    elif own != "Hasta dos carnes":  # a deadline word: this line was not printed before either
        assert tokens(written(own).rstrip(".")) == tokens(own)


def _judged(name: str, owner: list[str], text: str, phrases: list[str], where: str) -> bool:
    data = {"negocio": "La Esquina", "productos": [name], where: owner}
    listed = [{"frase": phrase, "tipo": "producto"} for phrase in phrases]
    return judge(text, listed, data, in_a_piece=True).accepted


@pytest.mark.parametrize("where", WHERE)
@pytest.mark.parametrize(
    ("name", "text"),
    [
        ("Torta", "Torta para 10 personas. Lleva 10 velas"),
        ("Empanadas", "Caja de 12 empanadas de pollo. Caja de 12 empanadas de carne"),
        ("Alitas", "12 alitas picantes. 12 alitas dulces"),
        ("Hamburguesa", "Sencilla: 2 carnes jugosas. Doble: 2 carnes ahumadas"),
        ("Bolso", "3 bolsillos internos. 3 bolsillos externos"),
        ("Apto", "2 habitaciones amplias. 2 habitaciones con baño"),
        ("Torta", "Rinde 10 porciones. Trae 10 velas"),
    ],
)
def test_a_number_said_in_two_sentences_is_proven_in_each(name: str, text: str, where: str) -> None:
    assert _judged(name, [text], text, text.split(". "), where)


@pytest.mark.parametrize("where", WHERE)
def test_two_saved_values_joined_by_a_line_break_are_proven(where: str) -> None:
    values = ["12 alitas picantes", "12 alitas dulces"]
    data = {"negocio": "La Esquina", "productos": ["Alitas"], where: values}
    listed = [{"frase": value, "tipo": "producto"} for value in values]
    assert judge("\n".join(values), listed, data).accepted


@pytest.mark.parametrize("where", WHERE)
def test_two_sentences_of_which_one_is_true_are_refused(where: str) -> None:
    text = "12 alitas picantes. 12 alitas dulces"
    owner = ["12 alitas picantes"]
    assert not _judged("Alitas", owner, text, text.split(". "), where)


#: product, what the owner saved, a promise that leaves out its condition
WITHOUT_ITS_CONDITION = [
    ("Combo", [promise, f"{promise} {condition}"], promise)
    for promise, condition in (
        ("2 gaseosas gratis", "los martes"),
        ("2 gaseosas gratis", "solo en Cali"),
        ("Envío gratis con dos hamburguesas", "en Cali"),
        ("Descuento del 20 % en 2 combos", "los lunes"),
    )
] + [
    (
        "Silla",
        ["12 cuotas sin interés", "Hasta 12 cuotas sin interés con tarjeta Visa"],
        "12 cuotas sin interés",
    ),
    ("Silla", ["Garantía de 12 meses", "Garantía de 12 meses si guardas la factura"], None),
]


@pytest.mark.parametrize("order", ["as saved", "reversed", "one value"])
@pytest.mark.parametrize(("name", "owner", "said"), WITHOUT_ITS_CONDITION)
def test_a_promise_never_loses_its_condition(
    name: str, owner: list[str], said: str | None, order: str
) -> None:
    said = said or owner[0]
    values = {"as saved": owner, "reversed": owner[::-1], "one value": [". ".join(owner)]}[order]
    data = {"negocio": "La Esquina", "productos": [name], WHERE[0]: values}
    assert promise_proof(said, data) is None
    assert promise_proof(said, data, said) is None
    assert not _judged(name, values, said, [said], WHERE[0])


@pytest.mark.parametrize("where", WHERE)
@pytest.mark.parametrize(
    "line",
    [
        "Envío gratis con 12 alitas",
        "Gratis la salsa con 12 alitas",
        "Lleva 2 alitas y te damos 1 gaseosa gratis",
        "20 % de descuento en 2 alitas",
    ],
)
def test_a_promise_read_without_its_text_is_proven_by_the_owners_line(
    line: str, where: str
) -> None:
    """As `free_checks` asks: the sentence has lost the product's name, and no text is given."""
    data = {"negocio": "La Esquina", "productos": ["Alitas"], where: [line]}
    sentences = promises(line, ["Alitas"])
    assert sentences
    assert all(promise_proof(sentence, data) for sentence in sentences)


@pytest.mark.parametrize("where", WHERE)
def test_a_promise_read_without_its_text_still_needs_the_whole_number(where: str) -> None:
    own, said = "Envío gratis con treinta y dos alitas", "Envío gratis con dos alitas"
    data = {"negocio": "La Esquina", "productos": ["Alitas"], where: [own]}
    (sentence,) = promises(said, ["Alitas"])
    assert promise_proof(sentence, data) is None


@pytest.mark.parametrize(
    ("name", "owner", "split"),
    [
        ("Cabaña", ["Más de 2 noches con desayuno", "Una o dos noches"], "\n"),
        ("Cabaña", ["Más de 2 noches con desayuno", "Una o dos noches"], ". "),
        ("Alitas", ["12 alitas", "12 empanadas"], ". "),
    ],
)
def test_a_line_that_is_the_owners_needs_no_other_proof(
    name: str, owner: list[str], split: str
) -> None:
    data = {"negocio": "La Esquina", "productos": [name], WHERE[0]: owner}
    text = split.join(owner)
    for phrases in (owner, [text]):
        listed = [{"frase": phrase, "tipo": "producto"} for phrase in phrases]
        assert judge(text, listed, data, in_a_piece=True).accepted


def _listed_verdict(
    name: str, owner: list[str], text: str, phrases: list[str], field: str = WHERE[0]
) -> bool:
    data = {"negocio": "La Esquina", "productos": [name], field: owner}
    listed = [{"frase": phrase, "tipo": "producto"} for phrase in phrases]
    return judge(text, listed, data).accepted


@pytest.mark.parametrize("join", ["\n", " "])
@pytest.mark.parametrize(
    "value",
    [
        "Arepas x 2\n1 gaseosa",
        "Combo para 2\n2 hamburguesas\n1 gaseosa",
        "Lleva 3 y paga 2\n3 colores",
        "Talla 12\n3 colores",
        "Cupos: 20\n8 clases",
        "Combo para dos\nDos carnes y papas",
    ],
)
def test_no_number_goes_across_the_owners_line_break(value: str, join: str) -> None:
    lines = value.split("\n")
    assert _listed_verdict("Arepas", [value], join.join(lines), lines)


def test_two_values_on_two_lines_are_not_one_number() -> None:
    lines = ["Arepas x 2", "1 gaseosa"]
    assert _listed_verdict("Arepas", lines, "\n".join(lines), lines)


@pytest.mark.parametrize(("own", "said"), [("1 1/2 kg", "1/2 kg"), ("1 500 g", "500 g")])
def test_one_number_in_digits_is_not_cut(own: str, said: str) -> None:
    assert not _listed_verdict("Queso", [own], said, [said])


@pytest.mark.parametrize(
    ("name", "owner", "said"),
    [
        (
            "Hamburguesa",
            ["Ya se acabaron las dos carnes", "Dos carnes. Solo los martes"],
            "Dos carnes",
        ),
        ("Alitas", ["Trae 32 alitas", "32 alitas. Válido solo en Cali"], "32 alitas"),
        ("Cabaña", ["Hasta 3 noches", "3 noches. Solo en enero"], "3 noches"),
    ],
)
def test_a_line_the_next_one_limits_is_no_proof_by_itself(
    name: str, owner: list[str], said: str
) -> None:
    assert not _listed_verdict(name, owner, said, [said])


@pytest.mark.parametrize(
    ("own", "said"),
    [
        ("Calle 10 #5-20 Barrio Centro", "Calle 10 #5-20, Barrio Centro"),
        ("Calle 10 #5-20 Barrio Centro", "Calle 10 #5-20"),
    ],
)
def test_an_address_may_be_punctuated_or_shortened(own: str, said: str) -> None:
    assert _listed_verdict("Local", [own], said, [said], "direccion")


@pytest.mark.parametrize("said", ["Calle 10 #5", "Calle 10 #20", "Calle 1 #5-20"])
def test_a_number_of_an_address_is_whole(said: str) -> None:
    assert not _listed_verdict("Local", ["Calle 10 #5-20 Barrio Centro"], said, [said], "direccion")


def test_each_sentence_of_one_phrase_is_proven_apart() -> None:
    """By `proof`: `judge` also claims each number, which hides what the phrase proves."""
    owner = ["12 alitas", "Combo de 12 alitas y treinta y dos alitas dulces"]
    text = "12 alitas. Dos alitas dulces"
    data = {"negocio": "La Esquina", "productos": ["Alitas"], WHERE[0]: owner}
    assert proof(text, text, data) is None


def test_a_promise_counts_in_the_clause_that_limits_it() -> None:
    text = "Para los pedidos de 2 combos envío gratis"
    data = {
        "negocio": "La Esquina",
        "productos": ["Combo"],
        WHERE[0]: ["Envío gratis. Para pedidos de 2 combos"],
    }
    (sentence,) = promises(text, ["Combo"])
    assert promise_proof(sentence, data, text)


@pytest.mark.parametrize(
    ("name", "owner", "text", "said", "field"),
    [
        # a verb with its pronoun
        ("Torta", ["La torta se encarga con dos capas"], "Encárgala con dos capas", None, WHERE[0]),
        # the number of a name is no count
        ("Combo 2", ["Trae papas"], "Combo 2 trae papas", None, WHERE[0]),
        # money is no count of things
        (
            "Bono",
            ["El bono especial vale treinta mil pesos"],
            "Vale treinta mil pesos",
            None,
            WHERE[0],
        ),
        # what the field implies needs no other word of it
        ("Crédito", ["Addi 4 pagos"], "4 pagos", None, "formas_de_pago"),
        # the limit that the sentence says
        (
            "Alitas",
            ["Trae 10 alitas", "10 alitas en Cali"],
            "Son 10 alitas en Cali",
            "10 alitas",
            WHERE[0],
        ),
    ],
)
def test_what_a_count_does_not_have_to_repeat(
    name: str, owner: list[str], text: str, said: str | None, field: str
) -> None:
    assert _listed_verdict(name, owner, text, [said or text], field)


def test_what_ran_out_is_not_offered() -> None:
    assert not _listed_verdict("Cabaña", ["Agotadas las 3 noches"], "3 noches", ["3 noches"])
