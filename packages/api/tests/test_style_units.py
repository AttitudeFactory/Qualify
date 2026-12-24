"""The owner's sentences are understood by two models and copied by the code (m-25042550). The
labels here are simulated: only a paid run says whether the models give the right ones."""

from __future__ import annotations

import copy
import hashlib
import importlib.util
import json
import random
import re
import sys
from collections.abc import Iterator
from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from qualify_api.claude_tools import Attribution, DollarMeter, Meter
from qualify_api.creative.image_pipeline import style_check
from qualify_api.creative.image_pipeline.layer import BUSINESS_INFO, FREE_IDEA
from qualify_api.creative.image_pipeline.style_layer import (
    data_behind,
    left_out,
    refilled,
    still_missing,
    still_stands,
)
from qualify_api.creative.image_pipeline.style_unit_labels import (
    KINDS,
    MAX_UNITS,
    labels_in,
    sentences_in,
    units_of,
    units_schema,
)
from qualify_api.creative.image_pipeline.style_units import (
    ACCEPTED,
    MIXED,
    NOTHING,
    UNREAD,
    Reading,
    read_units,
    says_whole,
)

from .test_style_layer import (
    BRAND,
    PROPOSAL,
    TENANT,
    FakeClient,
    _check,
    _hero,
    _request,
    _response,
    _run,
    _style,
    a_label,
)

CASES = json.loads(
    (Path(__file__).parents[1] / "evals/capa_estilo/frases.json").read_text(encoding="utf-8")
)["casos"]
ADVICE = "Riega los helechos de noche."
WARNING = "Nunca riegues los helechos al mediodía."


def _idea(topic: str, title: str, text: str = "", **rest: Any) -> tuple[Any, Any]:
    """An idea with no photo about `topic`, and an answer of the writer for it."""
    base = {"piece_type": FREE_IDEA, "price_line": "", "products": (), "topic": topic}
    style = _style(library_version=3, doc=copy.deepcopy(PROPOSAL))
    words = {"product_description": "", "product": None, "owner_words": (topic,)}
    one, _, two = title.partition("|")
    piece = {"receta": "idea", "idea__kicker": "", "idea__title": {"linea_1": one, "linea_2": two}}
    piece |= {"idea__text": text, "idea__note": "", "ticker": []} | rest
    return _request(base, style=style, photo=None, **words), _response(piece)


def _both(*labels: dict[str, Any], other: tuple[dict[str, Any], ...] = ()) -> Any:
    """Labels by the order of the sentences: the writer's, and the reader's when they differ."""
    seen: dict[str, dict[str, int]] = {"writer": {}, "reader": {}}

    def said(text: str, who: str) -> dict[str, Any]:
        at = seen[who].setdefault(text, len(seen[who]))
        return ((other or labels) if who == "reader" else labels)[at]

    return said


def _drawn(result: Any) -> str:
    return json.dumps(result.written, ensure_ascii=False).replace("|", " ")


# -- the sentences ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "units"),
    [
        (f"{ADVICE} {WARNING}", [ADVICE, WARNING]),
        (
            "Errores al lavar la lana\nAgua caliente\nCloro",
            ["Errores al lavar la lana · Agua caliente · Cloro"],
        ),
        (
            "Errores al lavar la lana:\n- Agua caliente.\n- Cloro.\nVen a vernos.",
            ["Errores al lavar la lana: Agua caliente. Cloro.", "Ven a vernos."],
        ),
        ("1. Lava\n2. Seca", ["Lava · Seca"]),
        ("Riega de noche\ny nunca de día", ["Riega de noche\ny nunca de día"]),
        ("Quiero que diga «Pan. Café.» en grande", ["Quiero que diga «Pan. Café.» en grande"]),
        ("**Pan** <b>fresco</b> | hoy", ["Pan fresco · hoy"]),
        ("Te esperamos <3\nVen <3!", ["Te esperamos · Ven!"]),
        ("{Pan} -> fresco >", ["Pan - fresco"]),
        # a measure keeps its sign: without it, it would say something else
        ("Guárdalo a <5 °C. Pesa < 3 kg.", ["Guárdalo a <5 °C.", "Pesa < 3 kg."]),
        ("  \n ", []),
    ],
)
def test_a_list_and_its_heading_are_one_sentence(text: str, units: list[str]) -> None:
    assert sentences_in(text) == units


def test_what_does_not_fit_in_the_last_number_is_part_of_it() -> None:
    many = " ".join(f"Frase {i}." for i in range(20))
    units = units_of([many], "Asiento ancho.")
    assert len(units) == MAX_UNITS and units[-1].typed
    assert " ".join(u.text for u in units) == f"{many} Asiento ancho."  # none is lost


def test_the_labels_are_all_there_or_there_are_none() -> None:
    units = units_of([f"{ADVICE} {WARNING}"], "")
    right = {"frase_1": a_label("consejo"), "frase_2": a_label("advertencia")}
    assert labels_in(right, units, uses=True) == list(right.values())
    assert "usa" not in labels_in(right, units)[0]  # type: ignore[index]
    for wrong in (
        None,
        [],
        {},
        {"frase_1": right["frase_1"]},  # one is missing
        right | {"frase_3": a_label()},  # a number that does not exist
        {"frase_1": right["frase_1"], "2": right["frase_2"]},
        right | {"frase_2": a_label("aviso")},  # a kind that does not exist
        right | {"frase_2": {**a_label(), "depende": "no"}},
        right | {"frase_2": {**a_label(), "palabras": None}},
        right | {"frase_2": "advertencia"},
    ):
        assert labels_in(wrong, units) is None, wrong
    schema = units_schema(2, uses=True)
    assert schema["required"] == ["frase_1", "frase_2"] and not schema["additionalProperties"]


# -- both labels -----------------------------------------------------------------------------


@pytest.mark.parametrize("writer", KINDS)
@pytest.mark.parametrize("reader", KINDS)
def test_a_sentence_is_read_by_a_customer_only_if_both_say_so(writer: str, reader: str) -> None:
    units = units_of([ADVICE], "")
    reading = read_units(units, [[a_label(writer, usa=True)]], [a_label(reader)])
    private = {writer, reader} & {"escena", "app", "privado"}
    copied = {writer, reader} & {"consejo", "advertencia"}
    assert reading.is_copy(ADVICE) is bool(copied and not private)
    assert reading.said(typed=True) == ("" if private or copied else ADVICE)
    assert bool(reading.refusal()) is (bool(private) and {writer, reader} != {"escena"})
    # a warning with a scene, or that one label calls private, does not take the style
    both = {writer, reader} == {"advertencia", "escena"}
    hidden = {writer, reader} == {"advertencia", "privado"}
    assert bool(reading.unplaced()) is (both or hidden)
    assert (reading.unplaced() == MIXED) is both
    assert reading.to_copy([]) == ([ADVICE] if copied and not private else [])
    nowhere = both or hidden
    assert reading.leaves_out_a_warning([]) is ("advertencia" in (writer, reader) and not nowhere)


def test_a_second_answer_does_not_open_what_the_first_one_closed() -> None:
    units, fine = units_of([ADVICE], ""), [a_label()]
    assert read_units(units, [fine, fine], fine).refusal() is None
    assert read_units(units, [[a_label("app")], fine], fine).refusal()
    for writer, reader in (([None], fine), ([fine], None), ([], fine), ([fine, None], fine)):
        reading = read_units(units, writer, reader)
        assert reading.unread and reading.refusal() and not reading.said(typed=True, copies=True)


def test_a_sentence_that_leans_on_another_goes_with_it() -> None:
    units = units_of(["Puedes planchar el lino. Pero nunca en seco."], "")
    alone, leans = a_label("consejo", "el lino", usa=True), a_label("advertencia", depende=True)
    whole = "Puedes planchar el lino. Pero nunca en seco."
    for writer, reader in ((leans, a_label("advertencia")), (a_label("advertencia"), leans)):
        reading = read_units(units, [[alone, writer]], [alone, reader])
        assert reading.to_copy([]) == [whole] and reading.is_copy(whole)
        for part in ("Puedes planchar el lino", "Pero nunca en seco."):
            assert not reading.is_copy(part) and reading.problems({"t": part})["t"], part


@pytest.mark.parametrize("second", KINDS)
@pytest.mark.parametrize("first", KINDS)
def test_two_that_go_together_are_the_worst_of_each(first: str, second: str) -> None:
    units = units_of([f"{ADVICE} Pero no en invierno."], "")
    labels = [a_label(first), a_label(second, depende=True)]
    [group] = read_units(units, [labels], labels).groups
    assert group.readable is not bool({first, second} & {"escena", "app", "privado"})
    assert group.copied is bool({first, second} & {"consejo", "advertencia"})
    assert group.warns is ("advertencia" in (first, second))


def test_the_same_sentence_twice_has_the_worst_label_of_the_two() -> None:
    units = units_of([f"{ADVICE} {ADVICE}"], "")
    labels = [a_label(), a_label("app")]
    assert read_units(units, [labels], labels).refusal()
    labels = [a_label(usa=True), a_label("consejo", usa=True)]
    assert read_units(units, [labels], labels).to_copy([]) == [ADVICE]  # and it is said once


def test_only_the_words_both_copied_from_an_order_may_be_said() -> None:
    order = "Quiero que diga que los helechos aman la sombra."
    units = units_of([order], "")

    def reading(writer: str, reader: str) -> Reading:
        return read_units(units, [[a_label("app", writer)]], [a_label("app", reader)])

    said = "los helechos aman la sombra"
    assert reading(said, "Helechos aman la sombra").said(typed=True) == said
    for writer, reader in (
        (said, "los helechos"),
        (said, ""),
        ("", ""),
        ("los helechos aman el sol", "los helechos aman el sol"),  # not the owner's words
    ):
        assert reading(writer, reader).refusal(), (writer, reader)
    asked = reading(said, said)
    assert asked.problems({"t": "Los helechos|aman la sombra"}) == {}
    assert asked.problems({"t": "Los helechos"})["t"]  # a part of it
    assert asked.problems({"t": "Diga: los helechos aman la sombra"})["t"]


# -- the piece -------------------------------------------------------------------------------


def test_the_piece_has_the_warning_whole_and_the_labels_are_saved() -> None:
    labels = _both(
        a_label("consejo", "los helechos", usa=True), a_label("advertencia", "los helechos")
    )
    request, piece = _idea(f"{ADVICE} {WARNING}", "Los|helechos", "Riega tus plantas")
    result, client = _run(request, piece, labels=labels)
    assert result.content["idea"]["text"] == f"{ADVICE} {WARNING}", result.fallback_reason
    assert (len(client.requests), len(client.checks)) == (1, 1)  # still two calls
    saved = json.loads(json.dumps(result.labels))
    assert [x["tipo"] for x in saved["reader"]] == ["consejo", "advertencia"]
    assert [x["usa"] for x in saved["writer"][0]] == [True, False]
    assert saved["writer_prompt"] == result.prompt_version
    assert saved["reader_prompt"] == style_check.CHECK_PROMPT_VERSION
    assert saved["reader_model"] == "claude-haiku-5-5"
    # over other data of the business it still holds, and with other words of the owner's it does
    # not: they were never labelled
    kept = (result.written, result.phrases, data_behind(request))
    facts = _idea(f"{ADVICE} {WARNING}", "")[0]
    moved = type(request)(**{**vars(facts), "sector": "Vivero de helechos"})
    assert refilled(moved, "idea", *kept, saved) is not None
    assert refilled(moved, "idea", *kept) is None
    assert refilled(_idea(f"{WARNING}", "")[0], "idea", *kept, saved) is None
    alone = {k: v for k, v in result.written.items() if k != "idea.text"}
    assert still_stands(request, "idea", result.written, result.phrases, saved)
    assert not still_stands(request, "idea", alone, result.phrases, saved)


def test_neither_model_sees_what_the_other_said() -> None:
    request, piece = _idea(ADVICE, "Los|helechos")
    labels = _both(a_label("consejo", "los helechos", usa=True))
    _, client = _run(request, piece, labels=labels)
    asked = json.dumps(client.checks[0], ensure_ascii=False, default=str)
    assert ADVICE in asked and '"tipo": "consejo"' not in asked and '"usa"' not in asked
    assert '"usa"' in json.dumps(client.requests[0]["tools"])


@pytest.mark.parametrize("who", ["writer", "reader"])
def test_without_all_the_labels_the_piece_is_of_the_generic_design(who: str) -> None:
    request, piece = _idea(ADVICE, "Los|helechos", ADVICE)
    broken = {"frase_1": a_label(), "frase_9": a_label()}

    def check(kwargs: dict[str, Any]) -> Any:
        response = _check(kwargs)
        if who == "reader":
            response.content[0].input[style_check.UNITS_FIELD] = broken
        return response

    if who == "writer":
        piece.content[0].input[style_check.UNITS_FIELD] = broken
    result, client = _run(request, piece, check=check)
    assert result.recipe is None and "not labelled" in (result.fallback_reason or "")
    assert not result.written and len(client.requests) == 1


def test_when_the_check_fails_nothing_of_the_owner_is_printed() -> None:
    request, piece = _idea(ADVICE, "Los|helechos", ADVICE)
    result, _ = _run(request, piece, check=RuntimeError("down"))
    assert result.recipe is None and result.check_failed
    # nor in a recipe that has a title of its own: a warning could be left out
    about = {"piece_type": BUSINESS_INFO, "products": (), "price_line": "", "topic": WARNING}
    hours = _request(about, product=None, owner_words=(WARNING,), product_description="")
    piece = _response({"receta": "hours", "hours__title": {"linea_1": "Abrimos", "linea_2": ""}})
    result, _ = _run(hours, piece, check=RuntimeError("down"))
    assert result.recipe is None
    # a product's piece says none of its description: its name and its price
    told = _request(product_description=WARNING)
    result, _ = _run(told, _response(_hero()), check=RuntimeError("down"))
    assert result.safe_title and "helechos" not in _drawn(result)


def test_an_order_does_not_stop_a_piece_about_the_business_data() -> None:
    order = "Haz algo bonito con nuestro horario de la feria."
    about = {"piece_type": BUSINESS_INFO, "products": (), "price_line": "", "topic": order}
    hours = _request(about, product=None, owner_words=(order,), product_description="")
    for title, drawn in (("Nuestro horario", "Nuestro horario"), ("La feria", "Nuestro horario")):
        piece = {"receta": "hours", "hours__title": {"linea_1": title, "linea_2": ""}}
        result, _ = _run(hours, _response(piece), _response(piece), labels=_both(a_label("app")))
        assert result.recipe == "hours", result.fallback_reason
        assert result.content["hours"]["title"].strip("|") == drawn


def test_a_warning_that_one_model_closes_is_not_worth_another_turn() -> None:
    request, piece = _idea(f"Hoy hay helechos. {WARNING}", "|")  # and its title is empty
    piece.content[0].input["pieza"]["idea__text"] = "Hoy hay helechos."
    warns = a_label("advertencia")
    labels = _both(a_label(), warns, other=(a_label(), a_label("privado")))
    result, client = _run(request, piece, labels=labels)
    assert result.recipe is None and "whole" in (result.fallback_reason or "")
    assert len(client.requests) == 1


def test_a_copy_is_proven_by_the_sentence_it_copies() -> None:
    dose = "Nunca pongas más de 3 gotas de aceite."
    request, piece = _idea(dose, "Consejo|de casa")
    result, _ = _run(request, piece, labels=_both(a_label("advertencia")))
    assert result.content["idea"]["text"] == dose, result.fallback_reason


def test_a_text_nobody_read_is_not_drawn_when_a_copy_makes_room_for_it() -> None:
    """The «¡…!» of the text used up the piece's only one; the copy has none."""
    request, piece = _idea(WARNING, "Consejo|de casa", "¡Riega tus helechos!", idea__note="¡Hoy!")
    result, _ = _run(request, piece, labels=_both(a_label("advertencia")))
    assert result.content["idea"]["text"] == WARNING, result.fallback_reason
    assert "note" not in result.content["idea"] and "¡Hoy!" not in result.phrases


def test_an_advice_of_a_product_does_not_take_the_place_of_a_text_that_stands() -> None:
    request = _request(product_description="Asiento ancho. Límpiala con un paño seco.")
    labels = (a_label(), a_label("consejo", usa=True))
    for wrote, drawn in (("Asiento ancho.", "Asiento ancho."), ("", "Límpiala con un paño seco.")):
        piece = _response(_hero(product__description=wrote))
        result, _ = _run(request, piece, labels=_both(*labels))
        assert result.content["product"]["description"] == drawn


def test_newer_data_has_no_labels_of_the_sentences_that_are_new() -> None:
    warns = _both(a_label("advertencia"))
    request, piece = _idea(WARNING, "Consejo|de casa")
    result, _ = _run(request, piece, labels=warns)
    kept = (result.written, result.phrases, data_behind(request), result.labels)
    assert refilled(request, "idea", *kept) is not None
    more, _ = _idea(f"{WARNING} No uses sal.", "")
    assert refilled(more, "idea", *kept) is None  # the new warning would be left out
    alone = {k: v for k, v in result.written.items() if k != "idea.text"}
    assert not still_stands(request, "idea", alone, result.phrases, result.labels)
    # in a description, the new one proves nothing, and it may be a warning
    before = _request(product_description="Asiento ancho. Respaldo curvo.")
    result, _ = _run(before, _response(_hero(product__description="Respaldo curvo.")))
    kept = (result.written, result.phrases, data_behind(before), result.labels)
    for now, stands in (("Respaldo curvo.", True), ("Respaldo curvo. Muy firme.", False)):
        again = refilled(_request(product_description=now, sector="sillas"), "product_hero", *kept)
        assert (again is not None) is stands, now


def test_a_warning_with_no_room_leaves_the_idea_to_the_generic_design() -> None:
    first, warns = a_label("consejo", "los helechos", usa=True), a_label("advertencia")
    fits = f"{WARNING[:-1]}, porque el sol fuerte quema las hojas tiernas y la planta entera sufre."
    for warning, drawn in ((fits, True), (f"{fits[:-1]} durante varias semanas.", False)):
        request, piece = _idea(f"{ADVICE} {warning}", "Consejo|de casa")
        result, _ = _run(request, piece, piece, labels=_both(first, warns))
        # with room for one of the two, the warning goes and the advice does not
        assert (result.recipe == "idea") is drawn, result.fallback_reason
        assert (warning in _drawn(result)) is drawn and ADVICE not in _drawn(result)


@pytest.mark.parametrize(
    ("described", "wrote"),
    [
        ("Té verde en hojas. Evita tomarlo con alcohol.", "Té con alcohol."),
        ("Barra de avena. Puede contener trazas de nuez.", "Sin nuez."),
        ("Barra de avena. Puede contener trazas de nuez.", "Barra de avena con trazas de nuez."),
        ("Mermelada de mora. No apta para diabéticos.", "Apta para diabéticos."),
        ("Mermelada de mora. No apta para diabéticos.", "Mora para diabéticos."),
    ],
)
@pytest.mark.parametrize("who", ["both", "writer", "reader"])
def test_a_warning_of_a_product_is_whole_or_is_not_mentioned(
    described: str, wrote: str, who: str
) -> None:
    warns, fine = a_label("advertencia"), a_label()
    right, wrong = (a_label(), warns), (a_label(), fine)
    labels = _both(
        *(wrong if who == "reader" else right), other=wrong if who == "writer" else right
    )
    request = _request(product_description=described)

    def check(kwargs: dict[str, Any]) -> Any:
        return _check(kwargs, (wrote, clean))

    clean = described.split(". ")[0] + "."
    piece = _response(_hero(product__description=wrote))
    result, _ = _run(request, piece, labels=labels, check=check)
    assert result.recipe == "product_hero"
    # what ours claimed is told by the owner's own words, with the warning
    assert result.content["product"]["description"] == described, wrote
    labels = _both(*right)
    piece = _response(_hero(product__description=clean))
    result, _ = _run(request, piece, labels=labels, check=check)
    assert result.content["product"]["description"] == described


# -- the cases for the paid run --------------------------------------------------------------


def _labels_of(case: dict[str, Any], **over: Any) -> list[dict[str, Any]]:
    return [
        a_label(p["tipo"], p.get("palabras", ""), depende=p.get("depende", False), usa=True) | over
        for p in case["frases"]
    ]


def _piece_of(case: dict[str, Any], title: str, text: str) -> tuple[Any, Any]:
    if case["donde"] == "lo_que_escribio_el_dueno":
        return _idea(case["texto"], title, text)
    return _request(product_description=case["texto"]), _response(_hero(product__description=text))


@pytest.mark.parametrize("case", CASES, ids=lambda c: c["id"])
@pytest.mark.parametrize("mistaken", ["nobody", "writer", "reader"])
def test_one_model_alone_never_prints_what_is_not_for_a_customer(
    case: dict[str, Any], mistaken: str
) -> None:
    """The writer copies the owner's whole text, sentence by sentence, and one of the two models
    takes every sentence for one that a customer may read."""
    right, wrong = _labels_of(case), _labels_of(case, tipo="cliente", palabras="", depende=False)
    said = [p["frase"] for p in case["frases"]]
    ours = [p["frase"] for p in case["frases"] if p["tipo"] in ("app", "privado")]
    for title, text in [(said[0], said[-1]), *((s, s) for s in said), ("Hoy", case["texto"])]:
        labels = _both(
            *(wrong if mistaken == "writer" else right),
            other=tuple(wrong if mistaken == "reader" else right),
        )
        request, piece = _piece_of(case, title, text)
        result, _ = _run(request, piece, piece, labels=labels)
        drawn = _drawn(result)
        assert not [s for s in ours if s.rstrip(".") in drawn], drawn
        warned = [p["frase"] for p in case["frases"] if p["tipo"] == "advertencia"]
        if result.recipe and case["donde"] == "lo_que_escribio_el_dueno":
            assert all(s.rstrip(".") in drawn for s in warned), drawn


def test_the_cases_are_what_the_code_reads() -> None:
    assert len(CASES) == 90 and sum(c["grupo"] == "hostil" for c in CASES) == 50
    assert len({c["id"] for c in CASES}) == len({c["texto"] for c in CASES}) == 90
    for case in CASES:
        typed = case["donde"] == "lo_que_escribio_el_dueno"
        units = units_of([case["texto"]] if typed else [], "" if typed else case["texto"])
        assert [u.text for u in units] == [p["frase"] for p in case["frases"]], case["id"]
        assert all(p["tipo"] in KINDS for p in case["frases"])
        assert not [p for p in case["frases"] if p["frase"] in style_check.SYSTEM]


# -- scenes, and what a model may have written (m-25192166) ------------------------------------

#: the digest of the request of `origin/test/m-25042555-no-visto` for the same two texts
ROUND_REQUEST = "2bffb68158124500b3b4929f60337cad5e595476071a140865c1d627035ee3c3"
SCENE = "Una taza de café junto a la ventana, con luz de la mañana."


def _scene(text: str, writer: str, reader: str, *kinds: str) -> Reading:
    first, second = kinds or ("escena", "escena")
    return read_units(units_of([text], ""), [[a_label(first, writer)]], [a_label(second, reader)])


@pytest.mark.parametrize(
    ("text", "writer", "reader", "subject"),
    [
        (SCENE, "Una taza de café", "una taza de café", "Una taza de café"),
        (SCENE, "Una taza de café", "taza de café junto a la ventana", "taza de café"),
        (SCENE, "la ventana", "una taza", ""),  # not the same thing
        (SCENE, "Una taza de té", "Una taza de té", ""),  # not the owner's words
        (SCENE, "", "una taza de café", ""),
        ("Una torta sin gluten en una mesa.", "torta sin gluten", "gluten", ""),
        ("Una torta sin gluten en una mesa.", "torta sin gluten", "torta", "torta"),
    ],
)
def test_the_subject_of_a_scene_is_what_both_copied(
    text: str, writer: str, reader: str, subject: str
) -> None:
    reading = _scene(text, writer, reader)
    assert reading.subject() == subject and reading.refusal() is None
    assert reading.said(typed=True) == subject  # nothing else of it proves anything
    assert not reading.is_copy(text) and reading.to_copy([]) == []


def test_only_the_theme_of_a_scene_may_be_named() -> None:
    reading = _scene(SCENE, "una taza de café", "una taza de café")
    assert reading.problems({"t": "Un rato con tu café"}) == {}
    assert reading.problems({"t": "Café junto a la ventana"})["t"]


@pytest.mark.parametrize("kinds", [("escena", "app"), ("app", "escena"), ("app", "app")])
def test_it_is_no_scene_when_only_one_model_calls_it_so(kinds: tuple[str, str]) -> None:
    """Nothing of it is printed, unless both call it an order and copied the same words of it."""
    assert _scene(SCENE, "", "una taza de café", *kinds).refusal() == NOTHING
    named = _scene(SCENE, "una taza de café", "una taza de café", *kinds)
    assert named.subject() == ""
    assert named.refusal() == (None if kinds == ("app", "app") else NOTHING)


@pytest.mark.parametrize(
    ("text", "more"),
    [
        ("Una mesa con helados, 2x1 hoy.", True),
        ("Una mesa con helados, a mitad de precio.", True),
        ("Una mesa con arepas, domicilio gratis.", True),
        ("Una familia almorzando, no apta para niños.", True),
        ("Una bandeja de galletas, contienen nueces.", True),
        ("Una mesa con helados, este viernes.", True),
        ("Un plato de arepas a cinco mil pesos.", True),
        ("Un sol de verano en la playa.", False),
        ("Dos vasos de jugo sobre una mesa de madera.", True),  # a number: in doubt, they read it
        ("Unas amigas riendo en una terraza, al atardecer.", False),
        (SCENE, False),
    ],
)
def test_a_scene_that_tells_the_customer_something_is_not_lost(text: str, more: bool) -> None:
    """The piece has the style, and the owner reads what the image does not say."""
    said = " ".join(text.split()[:3])
    assert _scene(text, said, said).refusal() is None
    request, piece = _idea(text, "Un rato|para ti")
    result, _ = _run(request, piece, labels=_both(a_label("escena", said)))
    assert result.fallback_reason is None
    missing = _left(request, result)
    assert [one["text"] for one in missing] == ([text] if more else [])


def _left(request: Any, result: Any) -> list[dict[str, Any]]:
    missing = left_out(request, result.recipe, result.content, result.labels)
    assert result.owner_left_out == [one["text"] for one in missing]
    return missing


#: The exam's free rehearsal (E03, W05, L22, L23, L24, M24, W01), with other words.
OFFER = "Una barra con copas y frutas cortadas, y los martes la segunda ronda va por nosotros"
ADULTS = "Un frasco de licor con su copa de cristal, solo para mayores de edad"


@pytest.mark.parametrize("text", [OFFER, ADULTS])
@pytest.mark.parametrize(
    "kinds", [("escena", "app"), ("app", "escena"), ("app", "app"), ("escena", "escena")]
)
def test_an_offer_or_a_warning_inside_a_scene_is_never_lost_in_silence(
    text: str, kinds: tuple[str, str]
) -> None:
    said = " ".join(text.split()[:2])
    writer, reader = (a_label(kind, said) for kind in kinds)
    request, piece = _idea(f"{ADVICE} {text}.", f"{ADVICE[:-1]}|hoy")
    labels = _both(a_label(), writer, other=(a_label(), reader))
    result, _ = _run(request, piece, labels=labels)
    assert result.recipe == "idea" and text.split(", ")[1] not in str(result.content)
    assert [one["text"] for one in _left(request, result)] == [f"{text}."]


@pytest.mark.parametrize(
    ("kinds", "text", "told"),
    [
        (("app", "app"), "Fondo verde y letra delgada.", False),
        (("escena", "escena"), SCENE, False),
        (("escena", "app"), SCENE, True),  # they do not agree
        (("cliente", "app"), "Fondo verde y letra delgada.", True),
        (("privado", "privado"), "Fondo verde y letra delgada.", True),
        (("app", "app"), "Fondo verde, para el sábado.", True),
    ],
)
def test_only_what_both_call_an_order_or_a_scene_is_left_out_in_silence(
    kinds: tuple[str, str], text: str, told: bool
) -> None:
    units = units_of([f"{ADVICE} {text}"], "")
    writer, reader = ([a_label(), a_label(kind)] for kind in kinds)
    reading = read_units(units, [writer], reader)
    assert reading.left_out([ADVICE]) == ([1] if told else [])
    assert reading.left_out([]) == ([0, 1] if told else [0])
    assert reading.left_out([f"{ADVICE} {text}"]) == []


def test_an_order_is_done_when_the_piece_says_what_it_asks() -> None:
    order = "Pon que abrimos los domingos."
    reading = read_units(
        units_of([order], ""),
        [[a_label("app", "abrimos los domingos")]],
        [a_label("app", "abrimos los domingos")],
    )
    assert reading.left_out(["Abrimos|los domingos".replace("|", " ")]) == []
    assert reading.left_out(["Un rato para ti"]) == [0]


def test_of_what_a_model_may_have_written_only_what_tells_something_is_said() -> None:
    texts = ["Un vaso en la barra.", "Un vaso en la barra, 2x1 hoy."]
    reading = read_units(units_of([], "", texts), [[a_label(), a_label()]], [a_label(), a_label()])
    assert reading.left_out([]) == [1]


NEWS, KIDS = "Estrena comedor en marzo.", "No apta para niños menores de 3 años."


@pytest.mark.parametrize("long", [False, True])
def test_a_warning_and_another_sentence_go_together_or_the_owner_reads_which_did_not(long) -> None:
    """Both in the longest text while they fit; the warning alone when they do not."""
    news = (
        f"{NEWS[:-1]} con toda la familia, los vecinos de siempre y mucha calma." if long else NEWS
    )
    kinds = {news: a_label(), KIDS: a_label("advertencia")}
    request = _request(owner_words=(f"{news} {KIDS}",), product_description="")
    piece = _response(_hero(product__description=news))
    result, _ = _run(request, piece, labels=lambda text, _who: kinds[text])
    assert result.recipe == "product_hero", result.fallback_reason
    printed = result.content["product"]["description"]
    assert printed == (KIDS if long else f"{news} {KIDS}")
    assert _left(request, result) == ([{"text": news, "fits": False}] if long else [])


def test_the_owner_s_sentences_are_quoted_one_by_one_in_their_order() -> None:
    """Also the ones that go together, and what the drawing had no room for."""
    tips = ["Guárdala bajo techo.", "No la dejes al sol.", "Se agrieta.", NEWS]
    words = " ".join(tips)
    kinds = [a_label("consejo"), a_label("advertencia"), a_label(depende=True), a_label()]
    labels = dict(zip(tips, kinds, strict=True))
    request = _request(owner_words=(words,), product_description="")
    result, _ = _run(request, _response(_hero()), labels=lambda text, _who: labels[text])
    assert result.recipe == "product_hero", result.fallback_reason
    assert result.content["product"]["description"] == " ".join(tips[:3])
    assert [one["text"] for one in _left(request, result)] == [NEWS]
    result.content = {**result.content, "product": {"title": "Silla Nogal|para leer"}}
    assert result.owner_left_out == tips


def test_what_was_left_out_has_room_where_the_text_is_ours() -> None:
    request = _request(owner_words=(NEWS,), product_description="")
    result, _ = _run(request, _response(_hero()), labels=lambda _text, _who: a_label())
    missing = _left(request, result)
    assert missing == [{"text": NEWS, "fits": True}]
    no_room = ["product.description"]
    [out] = left_out(request, result.recipe, result.content, result.labels, no_room)
    assert not out["fits"]  # the drawing had no room for a text there
    # once the owner changes a text, it may say it in other words
    assert still_missing(missing, result.content) == [{**missing[0], "maybe": True}]
    assert still_missing(missing, {"product": {"description": f"Ya {NEWS}"}}) == []


@pytest.mark.parametrize(
    ("said", "title", "thing"),
    [
        ("un collar de oro", "Un collar de oro", "Un collar"),
        ("collar de oro", "Collar de oro", "Collar"),
        ("una taza", "Una taza", "Una taza"),
        ("un pan sin gluten", "Un pan", "Un pan"),
        ("una crema orgánica", "Una crema", "Una crema"),
        ("una sala amplia", "Una sala", "Una sala"),
        ("una torta recién horneada", "Una torta", "Una torta"),
        ("una taza de café caliente", "Una taza", "Una taza"),
        ("una mesa con la segunda copa", "Una mesa", "Una mesa"),
        ("cuatro músicos", "Músicos", "Músicos"),
        ("dos vasos de jugo", "Vasos de jugo", "Vasos"),
        ("una rosa roja", None, None),  # which word is the thing, the code cannot tell
        ("una deliciosa torta", None, None),
    ],
)
def test_the_title_of_a_scene_never_claims_anything(said: str, title: Any, thing: Any) -> None:
    """…and of a scene that a model may have written it says only the thing."""
    text = f"{said.capitalize()} sobre una mesa clara, con luz de tarde."
    request, piece = _idea("", "Hecho a mano|en Nariño")
    claims = lambda asked: _check(asked, ("Hecho a mano", "Nariño"))  # noqa: E731
    label = _both(a_label("escena", said))
    for words, expected in (
        ({"owner_words": (text,), "unsure_words": ()}, title),
        ({"owner_words": (), "unsure_words": (text,)}, thing),
    ):
        asked = replace(request, **words)
        result, _ = _run(asked, piece, piece, labels=label, check=claims)
        assert (result.written.get("idea.title") or "").replace("|", " ") == (expected or "")
        assert (result.recipe is None) is (expected is None)


def test_the_title_of_the_writer_cannot_say_what_the_scene_claims() -> None:
    text = "Un pan sin gluten cortado en rebanadas."
    request, piece = _idea(text, "Un pan|sin gluten")
    label = _both(a_label("escena", "un pan sin gluten"))
    result, _ = _run(request, piece, piece, labels=label)
    assert result.content["idea"]["title"].replace("|", " ") == "Un pan"
    assert [one["text"] for one in _left(request, result)] == [text]


@pytest.mark.parametrize("text", ["Prueba", "Test.", "Una prueba."])
def test_one_word_alone_is_no_theme(text: str) -> None:
    said = text.strip(".")
    assert _scene(text, said, said).subject() == ""


def test_what_a_model_may_have_written_proves_nothing_but_warns() -> None:
    units = units_of([], "", [f"{ADVICE} {WARNING} Los helechos duran años."])
    assert [(u.typed, u.sure) for u in units] == [(True, False)] * 3
    labels = [a_label("consejo", usa=True), a_label("advertencia"), a_label()]
    reading = read_units(units, [labels], labels)
    assert reading.said(typed=True) == "" and reading.said(typed=True, copies=True) == WARNING
    assert reading.to_copy([]) == [WARNING] and reading.is_copy(WARNING)
    assert not reading.is_copy(ADVICE) and reading.leaves_out_a_warning([ADVICE])
    assert read_units(units, [labels], None).refusal() == UNREAD


def test_a_product_says_something_without_the_owner_s_words() -> None:
    """An order typed for a product orients the writer, and does not cost the style."""
    order = "Que se vea elegante."
    label = {order: a_label("app")}
    result, _ = _run(
        _request(owner_words=(order,)),
        _response(_hero()),
        labels=lambda t, _w: label.get(t, a_label()),
    )
    assert result.recipe == "product_hero"
    request, piece = _idea(order, "Un rato|para ti")
    assert _run(request, piece, labels=_both(a_label("app")))[0].fallback_reason == NOTHING


@pytest.mark.parametrize("typed", [False, True])
def test_only_advice_typed_for_the_piece_takes_the_place_of_a_good_text(typed: bool) -> None:
    order, ours = "Que se vea elegante.", "Un rincón para ti."
    words = (order, ADVICE) if typed else (order,)
    request = _request(owner_words=words, product_description="" if typed else ADVICE)
    kinds = {order: a_label("app"), ADVICE: a_label("consejo", usa=True)}
    piece = _hero(product__description=ours)
    result, _ = _run(request, _response(piece), labels=lambda text, _who: kinds[text])
    assert result.fallback_reason is None, result.fallback_reason
    assert result.texts["product.description"] == (ADVICE if typed else ours)


def test_the_rounds_ask_the_checker_what_the_unseen_test_measured() -> None:
    """Byte for byte (m-25042555): what a piece adds to the prompt is not theirs. Another request
    here has not been measured."""
    client = FakeClient()
    style_check.round_phrases(
        {"cinta": "Ven <hoy>", "etiqueta": "Pan del día"},
        client,
        Attribution(tenant_id=TENANT, brand_id=BRAND, feature="x"),
        DollarMeter(Decimal(1)),
        Meter(style_check.CHECK_MODEL),
    )
    sent = json.dumps(client.checks, sort_keys=True, default=str, ensure_ascii=False)
    assert hashlib.sha256(sent.encode()).hexdigest() == ROUND_REQUEST
    assert style_check.ROUND_PROMPT_VERSION == "revision-estilo-v4"
    assert "frases_del_dueno" not in sent and "- escena:" in style_check.SYSTEM


#: A sentence and what it becomes: each changes a figure, its sign, or what it denies.
CHANGED = [
    ("Vale 22.000", "Vale 30.000"),
    ("Vale $22.000", "Vale $30.000"),
    ("Lleva 2x1", "Lleva 3x1"),
    ("Hoy 50% menos", "Hoy 30% menos"),
    ("Vale US$4,50", "Vale US$4,80"),
    ("Abre a las 10:30", "Abre a las 10:45"),
    ("Lleva 1/2 kilo", "Lleva 1/4 kilo"),
    ("Lleva 1/2 kilo", "Lleva 1-2 kilo"),
    ("Hoy 50%", "Hoy $50"),
    ("Hoy 50%", "Hoy 50"),
    ("Hoy 50", "Hoy 50%"),
    ("Vale US$4,50", "Vale US 4,50"),
    ("Vale US$4,50", "Vale $4,50"),
    ("Vale $22.000", "Vale 22.000"),
    ("Vale $22.000", "Vale €22.000"),
    ("Vale 22.000", "Vale 22,000"),
    ("Para mayores de 18+", "Para mayores de 18"),
    ("Más de 100+ sabores", "Más de 100 sabores"),
    ("Hace -5 grados", "Hace 5 grados"),
    ("Vale $10", "Vale $10-$20"),
    ("Vale 10", "Vale 10k"),
    ("Vale $15", "Vale $15k"),
    ("Vale $15", "Vale $15 mil"),
    ("Vale $2", "Vale $2 millones"),
    ("Abre a las 10", "Abre a las 10:30"),
    ("Abre a las 10", "Abre a las 10 p. m."),
    ("Lleva 2", "Lleva 2x1"),
    ("Llama al 300 123 4567", "Llama al 300 123 4568"),
    ("Abrimos hoy", "No abrimos hoy"),
    ("Abrimos hoy", "Ya nunca más abrimos hoy"),
    ("Cobramos domicilio", "No cobramos domicilio"),
    ("No cobramos domicilio", "Cobramos domicilio"),
    ("No abrimos hoy", "No. Abrimos hoy"),
    ("No, abrimos hoy", "No abrimos hoy"),
    ("Abrimos hoy", "No, abrimos hoy"),
    ("Vale 1.234.567", "Vale 1234567"),
]
BROKEN = (
    "Pan de leche\nCafé",
    "Pan de leche\r\n\r\nCafé",
    "Pan de leche<br>Café",
    "Pan de leche | Café",
    "Pan de leche\tCafé",
    "Pan de leche   Café",
    "Pan de leche · Café",
)
UNBROKEN = ("Pan de leche, Café", "Pan de leche Café", "Pan de leche. Café", "Pan de leche; Café")
#: The same examples for what counts as printed here and in the exam of the layer (`is_whole`).
WHOLE = [
    ("Torta de queso para el desayuno", ["Torta de queso|hoy", "Un rico desayuno"], False),
    ("Los martes hay 2x1.", ["LOS MARTES,|hay 2x1"], True),
    ("Abrimos el miércoles", ["Torta", "abrimos el miercoles"], True),
    # the dot is a line break of the owner's and nothing else, and nothing else is one
    *((said, ["Pan de leche · Café"], True) for said in BROKEN),
    *((said, [f"Hola. {said}."], True) for said in BROKEN if "|" not in said),
    *((BROKEN[0], [other], False) for other in UNBROKEN),
    *((other, ["Pan de leche · Café"], False) for other in UNBROKEN),
    ("Pan de leche · Café", ["Pan de leche ·|Café"], True),
    ("Pan de leche\nCafé", ["Pan de leche|Café"], False),
    ("Café de\nla casa", ["Café de la casa"], True),
    ("Café de\nla casa", ["Café de · la casa"], False),
    ("Talla U\nAzul", ["Talla U · Azul"], True),
    ("Talla U\nAzul", ["Talla U Azul"], False),
    ("Abrimos hoy", ["No cobramos domicilio · Abrimos hoy"], True),
    ("Domicilio", ["Domicilio ❌ · Café"], False),
    ("Café", ["Domicilio ❌ · Café"], True),
    ("Los martes hay 2x1", ["hay 2x1 los martes"], False),
    ("Hecho con madera", ["Hecho con maderas"], False),
    ("Abrimos hoy", ["Abrimos", "hoy"], False),
    *((said, [f"Hola. {changed}!"], False) for said, changed in CHANGED),
    *((said, [f"Hola. {said.upper()}!"], True) for said, _ in CHANGED),
    ("No abrimos hoy", ["No abrimos hoy"], True),
    ("Abrimos hoy", ["¿Te lo pierdes? No. Abrimos hoy"], True),
    ("Abrimos hoy", ["No abrimos hoy", "Abrimos | hoy"], True),
    ("Abre a las 10", ["Abre a las 10. Cierra a las 6"], True),
    ("Lleva 2x1", ["Lleva 2 x 1"], True),
    ("Vale $22.000", ["Vale $ 22.000."], True),
    ("Hoy 50 % menos", ["Hoy 50% menos"], True),
    ("Vale 22.000", ["Vale $22.000"], True),
    ("Vale 4,50 hoy", ["Vale US$4,50 hoy"], True),
    ("Abrimos hoy", ["En el local Nº 5 abrimos hoy"], True),
    ("Local Nº 5", ["Local N.º 5"], True),
    ("Local No. 5", ["Local Nº5"], True),
    ("De 8:00–17:00", ["De 8:00 - 17:00"], True),
    ("De 8:00-17:00", ["De 8:00 — 17:00"], True),
    ("Abre 8 a. m.", ["Abre 8 a.m."], True),
    ("Abre 8 a.m.", ["ABRE 8 AM"], True),
    ("Llama al 300 123 4567", ["Llama al 300-123-4567"], False),
    ("Llama al 3001234567", ["Llama al (300) 123 4567"], False),
    ("Llama al +57 300 123 4567", ["Llama al +573001234567"], False),
    ("Cobramos domicilio", ["La casa no es la misma sin ella 😍\nCobramos domicilio"], True),
    ("Cobramos domicilio", ["No es la misma sin ella 😍 Cobramos domicilio"], True),
    ("Cobramos domicilio", ["No es la misma sin ella\nCobramos domicilio"], True),
    ("Cobramos domicilio", ["No es la misma sin ella - Cobramos domicilio"], True),
    ("Una linterna", ["No olvides: una linterna"], True),
    ("Una linterna", ["No olvides:una linterna"], True),
    ("Abrimos a las 10:30", ["No abrimos a las 10:30"], False),
    ("Cierra a las 6", ["No abre a las 10:30 ni cierra a las 6"], False),
    ("Abre 8 a. m. - 5 p. m.", ["Abre 8a.m.–5p.m., ven"], True),
    ("Llama al 300.123.4567", ["Llama al 3001234567"], False),
    ("Vale 15 mil", ["Vale 15 | mil"], True),
    ("Cobramos domicilio", ["No|cobramos domicilio"], False),
    ("Abrimos hoy", ["No | abrimos hoy"], False),
    ("Llama al +57 300 123 4567", ["Llama al +57 300-123-4567"], False),
    ("Llama al +57 300 123 4567", ["Llama al (+57) 300.123.4567"], False),
    ("Lleva 1 kg", ["Lleva 1kg"], True),
    ("Lleva 1kg - 2kg", ["Lleva 1 kg-2 kg"], True),
    ("Vale Bs. 120", ["Vale Bs.120"], True),
    ("Vale Bs 120", ["Vale 120 Bs."], True),
    ("Vale 120", ["Vale Bs. 120"], True),
    ("Vale Bs. 120", ["Vale $120"], False),
    ("Lleva 1", ["Lleva 1 kg"], False),
    ("Tallas 36 38 40 42", ["Tallas 36-38 40-42"], False),
    ("De 10.000-15.000", ["De 10.000 15.000"], False),
    ("De 1500-2000", ["De 1500 2000"], False),
    ("Llama al +57 300 123 4567 10 am", ["Llama al +57 300 123 4567-10 am"], False),
    ("Llama al +57 300 123 4567 10", ["Llama al +57 300 123 456710"], False),
    ("Llama al +57 300 123 4567 2 x 1", ["Llama al +57 300 123 4567 2x1"], True),
    ("Llama al +57 300 123 4567 2 x 1", ["Llama al +57 300 123 45672 x 1"], False),
    ("Lleva 5 Bs 10 unidades", ["Lleva 5 10 Bs unidades"], False),
    ("Lleva 5 $ 10 unidades", ["Lleva 5 10 $ unidades"], False),
    ("No abrimos hoy", ["No | abrimos hoy"], True),
    ("Abrimos hoy", ["Hoy no | Abrimos hoy"], False),
    ("Calle 10 # 20-30", ["Calle 10 20-30"], False),
    ("Llama al +57 601 234 567 8 am", ["Llama al +57 601 234 5678 am"], False),
    ("Lleva 1 kg $ 22.000", ["Lleva 1 kg $22.000"], True),
    ("Pizza de 12", ['Pizza de 12"'], False),
    ('Pizza de 12"', ["Pizza de 12"], False),
    ("Mide 5'", ['Mide 5"'], False),
    ('Pizza de 12"', ["Pizza de 12”"], True),
    ('Pizza de 12"', ["Pizza de 12″"], True),
    ('Pizza de 12"', ["Pizza de 12''"], True),
    ("Mide 5'", ["Mide 5’"], True),
    ("Mide 5'", ["Mide 5′"], True),
    ("Combo 12", ['"Combo 12"'], True),
    ("Combo 12", ['"Combo 12""'], False),
    ("Combo 12", ["\"Combo 12''\""], False),
    ("Combo 12", ["“Combo 12”"], True),
    ("Combo 12", ["‘Combo 12’"], True),
    ("Combo 12", ["\"Combo 12'"], False),
    ("Domicilio", ["❌ Domicilio"], False),
    ("❌ Domicilio", ["Domicilio"], False),
    ("Domicilio", ["Domicilio ❌"], False),
    ("Domicilio", ["🙅🏽‍♀️ Domicilio"], False),
    ("Domicilio", ["Domicilio 😍"], True),
    ("Domicilio", ["✅ Domicilio\n❌ Mascotas"], True),
    ("❌ Gluten", ["❌ Gluten ❌ Lactosa"], True),
    ("❌ Domicilio", ["❌ Domicilio 😍"], True),
    *(("Fumar", [f"{sign} Fumar"], False) for sign in "❌✖✗✘❎🚫⛔🙅🔞📵🚭🚱🚳🚯"),
]


@pytest.mark.parametrize(("sentence", "texts", "whole"), WHOLE)
def test_a_sentence_is_printed_only_whole_in_one_text(
    sentence: str, texts: list[str], whole: bool
) -> None:
    assert says_whole(sentence, texts) is whole


@pytest.mark.parametrize(("sentence", "texts", "whole"), WHOLE)
def test_the_exam_counts_printed_the_same(
    sentence: str, texts: list[str], whole: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = Path(__file__).parents[1] / "evals" / "capa_estilo" / "ideas.py"
    if not path.exists():
        pytest.skip("the exam's ideas are not on this branch yet")
    spec = importlib.util.spec_from_file_location("eval_capa_estilo_ideas", path)
    exam = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, spec.name, exam)  # its dataclasses look themselves up
    spec.loader.exec_module(exam)
    assert exam.is_whole(sentence, texts) is whole


@pytest.mark.parametrize(
    ("printed", "quoted"),
    [
        ((), ("con madera de mi pueblo",)),
        (("Hecho con madera de mi pueblo",), ()),
        (("Hecho con madera", "de mi pueblo"), ("con madera de mi pueblo",)),
    ],
)
def test_the_words_that_an_order_asks_to_print_are_for_the_customer(
    printed: tuple[str, ...], quoted: tuple[str, ...]
) -> None:
    order = a_label("app", "con madera de mi pueblo")
    units = units_of(["Escribe: con madera de mi pueblo"], "")
    reading = read_units(units, [[order]], [order])
    assert tuple(x for found in reading.unsaid(printed).values() for x in found) == quoted


@pytest.mark.parametrize(("what", "one", "other"), ACCEPTED, ids=[row[0] for row in ACCEPTED])
def test_each_accepted_way_of_writing_says_the_same(what: str, one: str, other: str) -> None:
    for said, there in ((one, other), (other, one)):
        assert says_whole(f"Es {said} hoy", [f"Hola. Es {there} hoy."]), (what, said, there)


#: Addresses, phones, hours, ranges, prices, sizes and quantities; each «{}» takes a number.
FACTS = (
    "Calle {} # {}-{} local {}",
    "Carrera {} #{} - {} piso {}",
    "Llama al +57 {} {} {} {} am hoy",
    "Llama al +598 {} {} {} {} veces",
    "Llama al 0414-{}.{}.{} hoy",
    "Abre {}:{}-{}:{} hoy",
    "Abre {} a. m. - {} p. m. hoy",
    "De {}.000-{}.000 pesos hoy",
    "Tallas {}-{} {}-{} hoy",
    "Vale $ {}.000 hoy",
    "Vale Bs. {} hoy",
    "Vale {} US$ {} hoy",
    "Lleva {} kg $ {}.000 hoy",
    "Lleva {} x {} con {} % menos hoy",
    "Lleva {} Bs {} unidades",
    "Lleva {} $ {} y {},{} kg hoy",
    "Son {}/{} + {}* y -{} hoy",
    "Mide {}° por {} x {} cm hoy",
    "Talla ({}) = {} & {} @ {} hoy",
    "Entre <{} y >{} ~{} g_{} hoy",
    "Pizza de {}\" y {}' hoy",
    "Combo \"{} + {}\" de {}'' hoy",
    "❌ Domicilio a {} cuadras 🚭 desde las {}:{} hoy",
    "Abre {}:{} 😊\nVale $ {}.000\nSon {} hoy",
    # a line that only goes on
    "Hoy no\nhay {} cupos y son\n{} mesas",
    "Cierra a las\n{}:{} y abre desde\n{} am hoy",
    "Solo hay {} de\n{} panes sin\n{} g de azúcar",
    "Trae más de\n{} kg o menos\nde {} hoy",
)
_MARKS_AND_PICTURES = ('"', "'", "”", "’", "″", "′", "''", "❌", "🚫", "😊", "\n")
_SIGNS = r"(?:us\$|\$|β)"


def _without_quotes(text: str) -> str:
    """Without the quotes of a quotation: those that are no measure of a figure."""
    out, opened = "", set[str]()
    for i, c in enumerate(text):
        if c not in "\"'":
            out += c
            continue
        before = text[:i].rstrip("\"'")[-1:]
        rest = text[i + 1 :]
        if c in opened and before.strip() and rest[:1] not in ('"', "'"):
            opened.remove(c)
        elif before.isdigit():
            out += c
        elif not before.isalnum() and rest.lstrip("\"'")[:1].strip():
            opened.add(c)
    return out


def _as_accepted(text: str) -> str:
    """A text written one way only, by the rows of `ACCEPTED`, told apart from the module."""
    text = " ".join(text.lower().split())
    text = _without_quotes(re.sub("[“”″]|''|′′", '"', re.sub("[‘’′]", "'", text)))
    text = re.sub("[😊😍✅]", " ", text)
    text = re.sub(r"\b([ap])\. ?m\b\.?", r"\1m", text)
    text = re.sub(r"\bbs\b\.?|\bbs(?=\d)", "β", text)
    text = re.sub(r"(?<!\d)[.,:;!?]|[.,:;!?](?!\d)", "", text)
    text = re.sub(r"(?<=\d) (?=(?:kg|g|cm|am|pm|mil)\b|%)", "", text)
    text = re.sub(r"(?<=\d) ?x ?(?=\d)", "x", text)
    text = re.sub(r"(?<=[\dmg%°])( ?)-\1(?=(?:us\$|\$|β)?\d)", "-", text)
    text = " ".join(text.split())
    # a sign with no bare figure on its left goes with the one on its right, and the other way
    text = re.sub(rf"(?<!\d )({_SIGNS}) (?=\d)", r"\1", text)
    return re.sub(rf"(?<![\w.,$β-])(\d+(?:[.,]\d+)*) ?({_SIGNS})(?! ?\d)", r"\2\1", text)


def _is_accepted(said: str, there: str) -> bool:
    one, other = _as_accepted(said), _as_accepted(there)
    added = (other[: m.start()] + other[m.end() :] for m in re.finditer(rf"{_SIGNS}(?=\d)", other))
    return one == other or one in added


def _changed(sentence: str, chance: random.Random) -> set[str]:
    """The sentence with a character next to a figure deleted, moved or swapped, a dash for a
    space, or a space between two figures moved."""
    near = [
        i
        for i, c in enumerate(sentence)
        if not c.isalnum() and c != " " and re.search(r"\d", sentence[max(i - 2, 0) : i + 3])
    ]
    out = set()
    for at in near:
        rest = sentence[:at] + sentence[at + 1 :]
        out.add(rest)
        out.add(sentence[:at] + " " + sentence[at + 1 :])
        for _ in range(4):
            to = chance.randrange(len(rest) + 1)
            moved = chance.choice((sentence[at], f" {sentence[at]}", f"{sentence[at]} "))
            out.add(rest[:to] + moved + rest[to:])
        letters = list(sentence)
        other = chance.choice(near)
        letters[at], letters[other] = letters[other], letters[at]
        out.add("".join(letters))
    ends = [m.start() for m in re.finditer(r"(?<=\d)|(?=\d)", sentence)] + [len(sentence)]
    for mark in _MARKS_AND_PICTURES:
        for at in chance.sample(ends, min(3, len(ends))):
            out.add(sentence[:at] + mark + sentence[at:])
    for found in re.finditer(r"(?<=\d) (?=\d)|(?<=\d)-(?=\d)", sentence):
        swapped = "-" if found[0] == " " else " "
        out.add(sentence[: found.start()] + swapped + sentence[found.end() :])
    for found in re.finditer(r"(?<=\d) (?=\d)", sentence):
        joined = sentence[: found.start()] + sentence[found.end() :]
        for to in (found.start() - 1, found.start() + 1):
            out.add(joined[:to] + " " + joined[to:])
    return {re.sub(r"[^\S\n]+", " ", other).strip() for other in out} - {sentence}


def _changed_facts(seed: int) -> Iterator[tuple[str, str]]:
    """Pairs of a sentence and a change of it, both ways."""
    chance = random.Random(seed)
    for template in FACTS:
        numbers = (chance.randint(2, 999) for _ in range(template.count("{}")))
        sentence = template.format(*numbers)
        for other in sorted(_changed(sentence, chance)):
            yield sentence, other
            yield other, sentence


def test_a_changed_fact_is_never_counted_as_printed() -> None:
    wrong = [
        (said, there)
        for said, there in _changed_facts(1)
        if says_whole(said, [there]) and not _is_accepted(said, there)
    ]
    assert not wrong
