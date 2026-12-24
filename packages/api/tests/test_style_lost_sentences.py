"""What the paid dev round found lost of what the owner typed (m-25042550): a sentence cut in the
notice, a day of theirs refused as invented, a sentence that today's design leaves out without a
word, a private note offered for the publication, and the place of the photo printed as a title."""

from __future__ import annotations

import random
import re
from collections.abc import Callable
from dataclasses import replace
from types import SimpleNamespace
from typing import Any

import pytest
from qualify_creative.brand_system.ported_v0 import BrandVisualSystem

from qualify_api.creative.image_pipeline import style_layer, style_run
from qualify_api.creative.image_pipeline.style_check import Claim, TextVerdict
from qualify_api.creative.image_pipeline.style_layer import (
    OwnerWords,
    _read_again,
    _rules_with,
    _units,
    drawable_document,
    left_out,
    still_stands,
    warnings_unsaid,
)
from qualify_api.creative.image_pipeline.style_notices import (
    LEFT_OUT_PARAM,
    before_the_review,
    left_out_notices,
    style_notice,
)
from qualify_api.creative.image_pipeline.style_scene_clauses import stands_alone
from qualify_api.creative.image_pipeline.style_units import (
    _to_write,
    read_units,
    without_its_place,
)

from .test_image_style_run import (  # noqa: F401 - `on` and `no_generation` are autouse
    _generic,
    _missed,
    idea_scene,
    no_generation,
    on,
)
from .test_style_layer import _run, a_label
from .test_style_units import _idea

Label = Callable[[str, str], dict[str, Any]]
TABLE = "Una mesa con manteles de lino y velas encendidas"
OFFER = "los lunes la segunda copa va por la casa"
NOTE = "Ojo, todavía nos deben el pedido de filtros."
CHLORINE = "El cloro mata a los peces."
TIP = "Cambia solo un tercio del agua de la pecera."
CAT = "un gato gris encima de un libro abierto"


def _all(*label: Any) -> Label:
    return lambda _text, _who: a_label(*label)


def _by(kinds: dict[str, Any]) -> Label:
    """`kinds`: the label of the sentences that begin so, or the writer's and the reader's."""

    def label(text: str, who: str) -> dict[str, Any]:
        found = next((kind for said, kind in kinds.items() if text.startswith(said)), "cliente")
        kind = found if isinstance(found, str) else found[who != "writer"]
        return a_label(kind, "")

    return label


def _written(
    topic: str, text: str, label: Label, title: str = "Un rato|para ti", *, scene: bool = True
) -> tuple[Any, Any, Any]:
    request, piece = _idea(topic, title, text)
    request = replace(request, scene_words=scene)
    result, client = _run(request, piece, piece, labels=label)
    return request, result, client


# -- a day, a date, a number or an hour of theirs ----------------------------------------------


@pytest.mark.parametrize(
    "said",
    [
        "Los lunes la segunda copa va por la casa",
        "El sábado 14 de febrero hay música en vivo",
        "Hasta el domingo la docena trae 13 panes",
        "Hasta el 14 de febrero la docena trae 13 panes",
    ],
)
@pytest.mark.parametrize("scene", [True, False])
def test_the_day_that_they_typed_for_the_piece_is_a_fact_in_their_words(
    said: str, scene: bool
) -> None:
    request, result, _client = _written(said, said, _all("cliente"), scene=scene)
    assert result.written["idea.text"] == said, result.why_dropped
    assert still_stands(request, result.recipe, result.written, result.phrases, result.labels)


def _parted(topic: str, scene: str, said: str) -> tuple[Any, Any]:
    """A scene and what the customer reads of it in one sentence, that the writer prints alone."""

    def label(text: str, _who: str) -> dict[str, Any]:
        return a_label("escena", scene) if text.startswith(scene) else a_label()

    printed = f"{said[0].upper()}{said[1:]}."
    request, result, _client = _written(topic, printed, label, "Un rato|para ti")
    return result, left_out(request, result.recipe, result.content, result.labels)


def test_a_day_beside_the_scene_is_a_fact_of_theirs_too() -> None:
    result, left = _parted(f"Una mesa de madera, y {OFFER}", "Una mesa de madera", OFFER)
    assert result.written["idea.text"] == f"{OFFER[0].upper()}{OFFER[1:]}.", result.why_dropped
    assert left == []


@pytest.mark.parametrize(
    "scene",
    [
        "Una mesa con productos seleccionados",
        "Una mesa con manteles y reserva previa",
        "Una mesa con tarjetas de socio",
        "Una mesa con manteles de lino",
        "Una torta con fresas",
        "Una mesa con reservas",
        "Un café con tu desayuno",
        "Un café con la compra de una torta",
    ],
)
def test_what_goes_with_the_thing_may_be_a_condition(scene: str) -> None:
    """Nobody tells a cloth from a card of member: the offer is not printed without it, and with
    nothing else for the customer it is today's piece, that tells the whole sentence."""
    assert not stands_alone(scene, OFFER, "")
    topic = f"{scene}, y {OFFER}"
    label = lambda text, _who: a_label("escena", scene) if text.startswith(scene) else a_label()  # noqa: E731
    _request, result, _client = _written(topic, OFFER, label, "Un rato|para ti")
    assert result.recipe is None and "copa" not in str(result.content)
    assert style_run._LEFT_FOR_GOOD[result.fallback_reason] == style_run.FACT_IN_SCENE
    words = OwnerWords(owner_words=(topic,), scene_words=True)
    [left] = warnings_unsaid(words, [result.labels], ["Un rato para ti"])
    assert left["text"] == topic
    [note] = left_out_notices([SimpleNamespace(params={LEFT_OUT_PARAM: [left]})])
    assert f"«{topic}»" in note


@pytest.mark.parametrize(
    ("typed", "text"),
    [
        (OFFER, "Los martes la segunda copa va por la casa."),
        (OFFER, "Los lunes y los martes la segunda copa va por la casa."),
        # an hour is only what they saved, whoever typed it
        ("El concierto empieza a las 7 p. m.", "El concierto empieza a las 7 p. m."),
        ("El concierto empieza a las 7 p. m.", "El concierto empieza a las 8 p. m."),
        ("Este viernes a las 8 p. m. tocan 2 bandas", "Este viernes a las 8 p. m. tocan 2 bandas"),
        ("Estamos los domingos desde las 9 a. m.", "Estamos los domingos desde las 9 a. m."),
        ("La docena trae 13 panes", "La docena trae 14 panes."),
        # it does not go from one sentence to another
        ("Los lunes hay sopa. El café es de Nariño.", "Los lunes el café es de Nariño."),
        ("El concierto empieza a las 7 p. m. Hay sopa.", "Hay sopa a las 7 p. m."),
        # when the business is open is only what they saved
        ("Abrimos los lunes", "Abrimos los lunes"),
        ("Atendemos los sábados a las 8 a. m.", "Atendemos los sábados a las 8 a. m."),
        ("Los sábados hasta las 2 p. m.", "Los sábados hasta las 2 p. m."),
        ("Nuestro horario empieza a las 8 a. m.", "Nuestro horario empieza a las 8 a. m."),
        # and a price, only that of the catalog
        ("Los lunes el café cuesta $5.000", "Los lunes el café cuesta $5.000"),
        ("Los lunes el café cuesta $5.000", "Los lunes el café cuesta $4.000"),
    ],
)
def test_any_other_day_hour_or_price_is_still_refused(typed: str, text: str) -> None:
    _request, result, _client = _written(typed, text, _all("cliente"))
    printed = (result.written or {}).get("idea.text")
    if printed is None:
        assert "idea.text" in result.why_dropped
    else:  # one of theirs, whole, in its place
        assert printed != text and printed.casefold().rstrip(".") in typed.casefold()


def test_an_hour_of_a_private_note_is_never_printed() -> None:
    note = "El proveedor llega a las 7 p. m."
    label = _by({"El proveedor": "privado"})
    _request, result, _client = _written(f"Hoy hay sopa. {note}", note, label)
    assert "idea.text" not in (result.written or {})


def test_a_sentence_with_an_hour_is_quoted_whole(monkeypatch) -> None:
    said = "Estamos los domingos desde las 9 a. m."
    request, result, _client = _written(said, said, _all("cliente"))
    [left] = left_out(request, result.recipe, result.content, result.labels)
    assert left["text"] == said and "domingos" not in str(result.content)


@pytest.mark.parametrize(
    ("said", "free"),
    [
        ("Hasta el domingo la docena trae 13 panes", True),
        ("Hasta el domingo a las siete la docena trae 13 panes", False),
        ("Hasta el domingo en la noche la docena trae 13 panes", False),
        ("Hasta el domingo estamos en la feria", False),
        ("Hasta el domingo te esperamos en la feria", False),
        ("Hasta el domingo está abierto el patio", False),
        ("Hasta el domingo hay servicio de mesa", False),
        ("Hasta el domingo hay turnos", False),
        ("Hasta el domingo abrimos el patio", False),
        ("Hasta el domingo atendemos en el patio", False),
        ("Hasta el domingo cerramos el patio", False),
        ("Hasta el domingo hay horario especial", False),
        ("Hasta agotar la bandeja la docena trae 13 panes", False),
    ],
)
def test_only_a_day_is_free_and_never_beside_when_they_open(said: str, free: bool) -> None:
    request, _piece = _idea(said, "Un rato|para ti", "")
    label = [a_label()]
    rules = _rules_with(
        request, BrandVisualSystem.model_validate(drawable_document(request.style)), None
    ).labelled(read_units(_units(request), [label], label))
    until = "Hasta el domingo" if "domingo" in said else "Hasta agotar"
    lacks = TextVerdict(False, (Claim(until, None),), ("it is not in the data",))
    assert rules.proven(said, lacks) is free
    # what they did not write so, or a claim of anything else, needs its proof
    assert not rules.proven(said.replace("Hasta", "Desde"), lacks)
    assert not rules.proven(said, replace(lacks, claims=(Claim("trae 13", None),)))
    assert not rules.proven(said, replace(lacks, why=(*lacks.why, "it promises something")))


# -- a sentence that prints only for its day goes with everything else, or not at all ------------

SOUP, CLASS = "Los lunes hay sopa", "Los sábados hay clase"
MEMBERS, BOOKING = "Solo para socios", "Solo con reserva"


def _fits_but(
    monkeypatch: pytest.MonkeyPatch, request: Any, result: Any, *narrow: str
) -> dict[str, str]:
    """The texts of the piece when those slots have no room in the drawing; {} when it goes to
    today's design."""

    def problems(_document: Any, _recipe: str, content: Any) -> list[str]:
        return [path for path in narrow if style_layer._at(content, path)]

    monkeypatch.setattr(style_run, "content_problems", problems)
    plan = SimpleNamespace(document=drawable_document(request.style), request=request)
    texts = {
        "recipe": result.recipe,
        "written": result.written,
        "phrases": result.phrases,
        "labels": result.labels,
    }
    content, broken, _no_room = style_run._fitted(plan, texts, dict(result.content))
    said = {path: style_layer._at(content, path) for path in result.written}
    return {} if broken else {path: text for path, text in said.items() if text}


@pytest.mark.parametrize(("said", "limit"), [(SOUP, MEMBERS), (CLASS, BOOKING)])
@pytest.mark.parametrize("first", [True, False])
@pytest.mark.parametrize("kind", ["cliente", "consejo", "advertencia", ("cliente", "privado")])
def test_a_dated_sentence_never_goes_without_its_limit(
    said: str, limit: str, first: bool, kind: Any
) -> None:
    topic = f"{said}. {limit}." if first else f"{limit}. {said}."
    request, result, _client = _written(topic, f"{said}.", _by({limit: kind}))
    printed = str(result.written or "")
    assert said not in printed or limit in printed
    if result.recipe and said not in printed:
        left = left_out(request, result.recipe, result.content, result.labels)
        assert f"{said}." in [one["text"] for one in left]


def test_with_all_that_they_typed_in_the_image_it_goes(monkeypatch) -> None:
    topic = f"{SOUP}. {MEMBERS}."
    request, piece = _idea(topic, "Un rato|para ti", f"{SOUP}.", idea__note=MEMBERS)
    result, _client = _run(request, piece, piece, labels=_all("cliente"))
    assert result.written["idea.text"] == f"{SOUP}.", result.why_dropped
    assert result.written["idea.note"] == MEMBERS
    assert left_out(request, result.recipe, result.content, result.labels) == []
    assert still_stands(request, result.recipe, result.written, result.phrases, result.labels)
    # the limit has no room in the drawing: the day goes out too, and the piece keeps its style
    left = {path: text for path, text in result.written.items() if path != "idea.note"}
    assert not still_stands(request, result.recipe, left, result.phrases, result.labels)
    texts = _fits_but(monkeypatch, request, result, "idea.note")
    assert texts.keys() == {"idea.title", "ticker"} and "sopa" not in str(texts)


def test_the_order_of_their_sentences_does_not_matter() -> None:
    topic = f"{MEMBERS}. Hasta el domingo la docena trae 13 panes. Trae tu taza."
    text = "Trae tu taza. Hasta el domingo la docena trae 13 panes."
    _request, result, _client = _written(topic, text, _all("cliente"))
    assert "domingo" not in str(result.written)


def test_a_dated_title_without_its_limit_is_no_title(monkeypatch) -> None:
    topic = f"{SOUP}. {MEMBERS}."
    request, piece = _idea(topic, "Los lunes|hay sopa", "", idea__note=MEMBERS)
    result, _client = _run(request, piece, piece, labels=_all("cliente"))
    assert result.written["idea.title"] == "Los lunes|hay sopa", result.why_dropped
    assert _fits_but(monkeypatch, request, result, "idea.note") == {}
    _request, result, _client = _written(topic, "", _all("cliente"), "Los lunes|hay sopa")
    assert SOUP not in str(result.written).replace("|", " ")


@pytest.mark.parametrize(
    "note", ["El proveedor nos falló.", "Ponle fondo azul.", "Una mesa con manteles."]
)
def test_what_is_not_for_the_customer_does_not_hold_it_back(note: str) -> None:
    label = _by({"El prov": "privado", "Ponle": "app", "Una mesa": "escena"})
    _request, result, _client = _written(f"{SOUP}. {note}", f"{SOUP}.", label)
    assert result.written["idea.text"] == f"{SOUP}.", result.why_dropped


@pytest.mark.parametrize(
    ("said", "title"),
    [
        ("Taller el sábado de 3 a 5", "Taller el sábado|de 3 a 5"),
        ("Los domingos no trabajamos", "Los domingos|no trabajamos"),
    ],
)
def test_what_was_printed_before_stays_whole(monkeypatch, said: str, title: str) -> None:
    _as_before(monkeypatch)
    _request, before, _client = _written(said, said, _all("cliente"))
    monkeypatch.undo()
    _request, now, _client = _written(said, said, _all("cliente"))
    assert now.written == before.written


# -- what today's design does not say -----------------------------------------------------------


def _lost(monkeypatch: pytest.MonkeyPatch, topic: str, label: Label) -> Any:
    """A piece whose title the style refuses twice: it ends in today's design."""
    title = {"linea_1": "El mejor", "linea_2": "del país"}
    texts = {"idea__title": title, "idea__text": "", "idea__kicker": ""}
    outcome = idea_scene(monkeypatch, topic, label, answers=2, **texts).make()
    assert _generic(outcome) and _missed(outcome), outcome.media[0].params
    return outcome


def _notes(outcome: Any, caption: str = "") -> tuple[str, ...]:
    return left_out_notices(outcome.media, [caption])


def test_a_sentence_for_the_customer_is_counted_and_quoted(monkeypatch) -> None:
    lines = "Para tu primera clase trae:\nun delantal de tela gruesa\ndos pinceles"
    outcome = _lost(monkeypatch, lines, _all("consejo", "dos pinceles"))
    [note] = _notes(outcome)
    assert note.startswith("Revisa que la imagen diga lo importante de: «")  # it may say it
    assert "un delantal de tela gruesa" in note and "Si falta algo para tus clientes, a" in note
    assert "Puedes usarla así o pedir otra versión" in style_notice(outcome.media)[1]


def test_all_of_them_one_by_one_and_none_that_is_not_for_a_customer(monkeypatch) -> None:
    kinds = {
        "Hoy hay": "cliente",
        "Los lunes": "cliente",
        "Ponle": "app",
        "El proveedor": "privado",
    }
    topic = "Hoy hay sopa. Los lunes hay caldo de pollo. Ponle fondo azul. El proveedor nos falló."
    outcome = _lost(monkeypatch, topic, _by(kinds))
    said = [entry["text"] for entry in outcome.media[0].params[LEFT_OUT_PARAM]]
    assert said == ["Hoy hay sopa.", "Los lunes hay caldo de pollo."]
    [note] = _notes(outcome)
    assert note == (  # today's writer may have said them in other words
        "Revisa que la imagen diga lo importante de estas frases: «Los lunes hay caldo de pollo», "
        "«Hoy hay sopa». Si falta algo para tus clientes, agrégalo al texto de la publicación con "
        "«Editar texto»."
    )
    [note] = _notes(outcome, "Los lunes hay caldo de pollo.")
    assert "«Hoy hay sopa»" in note
    assert _notes(outcome, " ".join(said)) == ()


def test_a_private_sentence_that_goes_with_an_advice_is_never_quoted(monkeypatch) -> None:
    def label(text: str, who: str) -> dict[str, Any]:
        if text.startswith("Engrasa"):
            return a_label("consejo", "la cadena")
        return a_label("privado", "", depende=who == "writer")

    topic = "Engrasa la cadena después de cada lluvia. Esto me lo dijo mi hermano."
    [note] = _notes(_lost(monkeypatch, topic, label))
    assert "«Engrasa la cadena después de cada lluvia»" in note and "hermano" not in note


@pytest.mark.parametrize(
    ("topic", "kind", "said"),
    [
        ("Cuatro músicos en una esquina, con dos tambores", "escena", "Cuatro músicos"),
        (f"Que salga {CAT}", "app", CAT),
        ("El proveedor nos falló", "privado", ""),
    ],
)
def test_what_is_not_for_a_customer_is_left_out_without_a_word(topic, kind, said) -> None:
    request, result, _client = _written(topic, "", _all(kind, said))
    words = OwnerWords.of(request)
    assert warnings_unsaid(words, [result.labels], ["Un rato para ti"]) == []
    # until both models read it, only they know
    assert warnings_unsaid(words, [], ["Un rato para ti"])[0]["unread"]


def test_the_warnings_go_before_the_rest(monkeypatch) -> None:
    topic = f"{TIP} {CHLORINE}"
    outcome = _lost(monkeypatch, topic, _by({"El cloro": "advertencia", "Cambia": "consejo"}))
    first, second = _notes(outcome)
    assert CHLORINE[:-1] in first and TIP[:-1] in second


# -- a note that may be only for us ----------------------------------------------------------------


@pytest.mark.parametrize("ours", ["privado", "app"])
@pytest.mark.parametrize("writer_warns", [True, False])
def test_in_doubt_the_notice_never_orders_to_publish_it(
    monkeypatch, ours: str, writer_warns: bool
) -> None:
    kinds = ("advertencia", ours) if writer_warns else (ours, "advertencia")
    outcome = _lost(monkeypatch, NOTE, _by({"Ojo": kinds, "todavía": kinds}))
    [note] = _notes(outcome)
    assert note == (
        f"No pusimos en la imagen esta frase tuya: «{NOTE[:-1]}». Si es una advertencia para tus "
        "clientes, agrégala al texto de la publicación con «Editar texto»; si no, déjalo así."
    )
    here = before_the_review(note, "Revisar y aprobar", "", "", "")
    assert here.endswith(
        "Si es una advertencia para tus clientes, toca «Revisar y aprobar» y agrégala al texto de "
        "la publicación con «Editar texto»; si no, déjalo así."
    )


def test_a_warning_that_both_read_stays_one_beside_it(monkeypatch) -> None:
    kinds = {"Ojo": ("app", "advertencia"), "todavía": "privado", "El cloro": "advertencia"}
    outcome = _lost(monkeypatch, f"{NOTE} {CHLORINE}", _by(kinds))
    sure, doubt = _notes(outcome)
    assert sure.startswith(f"No pusimos en la imagen esta advertencia tuya: «{CHLORINE[:-1]}».")
    assert NOTE[:-1] in doubt and "si no, déjalo así" in doubt


MANI = "Contiene maní, el proveedor nos lo cambió"


@pytest.mark.parametrize(
    ("topic", "kinds", "quoted"),
    [
        (MANI, {"el proveedor": "privado"}, "Contiene maní"),
        ("El proveedor lo cambió, contiene maní", {"El proveedor": "privado"}, "contiene maní"),
        (
            "Una mesa con pan, contiene maní, el proveedor lo cambió",
            {"Una mesa": "escena", "el proveedor": "privado"},
            "contiene maní",
        ),
        # it cannot be told apart: it only calls the attention, or something else would be lost
        ("Ojo, el proveedor nos lo cambió", {"el proveedor": "privado"}, ""),
        ("Contiene maní, hay sopa, el proveedor nos falló", {"el proveedor": "privado"}, ""),
    ],
)
def test_a_warning_that_both_read_is_firm_beside_something_private(
    monkeypatch, topic: str, kinds: dict[str, Any], quoted: str
) -> None:
    said = {"Contiene": "advertencia", "contiene": "advertencia", "Ojo": "advertencia", **kinds}
    [note] = _notes(_lost(monkeypatch, topic, _by(said)))
    assert f"«{quoted or topic}»" in note
    assert ("esta advertencia tuya" in note) is bool(quoted)
    assert ("si no, déjalo así" in note) is not quoted
    assert _notes(_lost(monkeypatch, topic, _by(said)), f"{(quoted or topic).capitalize()}.") == ()


def test_a_scene_with_a_warning_and_something_private_keeps_the_style() -> None:
    topic = "Una mesa con pan, contiene maní, el proveedor lo cambió"

    def label(text: str, _who: str) -> dict[str, Any]:
        if text.startswith("Una mesa"):
            return a_label("escena", "Una mesa con pan")
        return a_label("advertencia" if "maní" in text else "privado")

    request, result, _client = _written(topic, "", label)
    [left] = left_out(request, result.recipe, result.content, result.labels)
    assert left["text"] == "contiene maní" and left["warning"] and "perhaps" not in left


def test_no_text_stays_because_of_the_doubt() -> None:
    """It is a warning that nobody can print: with no theme nor product there is no title."""
    request, _piece = _idea(NOTE, "Un rato|para ti", "")
    [unit] = _read_again(request, None).groups
    labels = [a_label("privado")], [a_label("advertencia")]
    reading = read_units(_units(request), [labels[0]], labels[1])
    [group] = reading.groups
    assert group.perhaps == unit.parts and group.warns and not group.readable
    assert reading.refusal() and reading.unplaced() and reading.lacks_a_warning([])


# -- the thing, and not where the photo has it --------------------------------------------


def test_a_title_names_the_thing_and_not_its_place() -> None:
    title = "Un gato gris encima|de un libro abierto"
    request, result, client = _written(f"Que salga {CAT}", "", _all("app", CAT), title)
    assert result.written["idea.title"].replace("|", " ") == "Un gato gris", result.why_dropped
    assert len(client.requests) == len(client.checks) == 1  # no repair
    assert left_out(request, result.recipe, result.content, result.labels) == []
    assert still_stands(request, result.recipe, result.written, result.phrases, result.labels)


def test_a_title_that_could_not_be_drawn_is_written_again_as_before() -> None:
    title = "Un gato gris encima|de un libro"  # not what they asked, whole
    _request, result, client = _written(f"Que salga {CAT}", "", _all("app", CAT), title)
    assert len(client.requests) == 2 and "idea.title" not in (result.written or {})


@pytest.mark.parametrize(
    ("topic", "said"),
    [
        ("Que salga un pan sin gluten", "un pan sin gluten"),
        ("Que salga una crema orgánica", "una crema orgánica"),
        ("Que salga un frasco de miel", "un frasco de miel"),
        ("Que salga una torta de chocolate con nueces", "una torta de chocolate con nueces"),
        ("Que salga café en polvo", "café en polvo"),
        ("Que salga una torta encima de nueces picadas", "una torta encima de nueces picadas"),
        ("Que salga un pan con su relleno de nueces", "un pan con su relleno de nueces"),
        (
            "Que salga cerveza en la playa para mayores de edad",
            "cerveza en la playa para mayores de edad",
        ),
        ("Que salga descuento en la segunda copa", "descuento en la segunda copa"),
        # they say more after the words that both models gave
        ("Que salga pan junto a la caja para socios", "pan junto a la caja"),
        ("Que salga una crema para manos", "una crema para manos"),
        ("Que salga un libro sobre el mar", "un libro sobre el mar"),
        ("Ponle el título Un café en la playa", "Un café en la playa"),
        ("Escribe «Un café en la playa»", "Un café en la playa"),
    ],
)
def test_what_defines_the_thing_or_was_asked_in_words_is_whole(topic: str, said: str) -> None:
    title = f"{said[0].upper()}{said[1:]}"
    words = title.split()
    half = (len(words) + 1) // 2
    title = f"{' '.join(words[:half])}|{' '.join(words[half:])}"
    _request, result, _client = _written(topic, "", _all("app", said), title)
    assert result.written["idea.title"].replace("|", " ").casefold() == said.casefold()


@pytest.mark.parametrize(
    "order",
    [
        "Que no salga {}",
        "No quiero que salga {}",
        "Que nunca se vea {}",
        "Que salga {}, no un perro",
    ],
)
def test_an_order_that_denies_gives_no_title(order: str) -> None:
    topic = order.format(CAT)
    label = lambda text, _who: a_label("app", CAT if CAT in text else "")  # noqa: E731
    title = "Un gato gris encima|de un libro abierto"
    for one in (title, "Un gato|gris"):
        _request, result, _client = _written(topic, "", label, one)
        assert "gato" not in str(result.written).casefold()


def test_the_words_that_they_ask_to_write_may_deny() -> None:
    _request, result, _client = _written(
        "Escribe «No es un taller»", "", _all("app", "No es un taller"), "No es|un taller"
    )
    assert result.written["idea.title"] == "No es|un taller"


def test_a_sentence_for_the_customer_is_never_cut() -> None:
    topic = "Una fiesta en la terraza"
    _request, result, _client = _written(topic, "", _all("cliente"), "Una fiesta|en la terraza")
    assert result.written["idea.title"] == "Una fiesta|en la terraza"


@pytest.mark.parametrize(
    ("text", "thing"),
    [
        ("Una lámpara junto a la cama", "Una lámpara"),
        ("Un florero al lado de una ventana", "Un florero"),
        ("Un gato debajo de la mesa", "Un gato"),
        ("Un pan delante del horno", "Un pan"),
        ("Un pan detrás de una taza azul", "Un pan"),
        ("Una torre al fondo del valle", "Una torre"),
        # it may be what it is, or on condition of what
        ("Un pan sobre una tabla", ""),
        ("Una taza de café en la mesa", ""),
        ("Un frasco de miel con su cuchara", ""),
        ("Un pan con su relleno de nueces", ""),
        ("Cerveza en la playa para mayores de edad", ""),
        ("Descuento en la segunda copa", ""),
        ("Un pan junto a la caja para socios", ""),
        ("Un pan junto a la caja sin fila", ""),
        ("Un pan junto a la caja con cupón", ""),
        ("Un pan junto a la caja solo hoy", ""),
        ("Un pan junto a la caja hasta agotar", ""),
        ("Un pan junto a la caja desde mañana", ""),
        ("Un pan junto a la caja de más de cinco", ""),
        ("Un pan junto a la caja 2", ""),
        ("Un pan junto a la caja a $5.000", ""),
        ("Un pan junto a la caja los lunes", ""),
        ("Un pan junto a la caja al atardecer", ""),
        ("Un florero puesto encima de una mesa", ""),
        ("Un pan encima de", ""),
        ("Un pan sin gluten", ""),
        # without its article, or with another «de», it may be what the thing has
        ("Una torta encima de nueces picadas", ""),
        ("Una torta encima de una cama de nueces", ""),
        ("Una torta al lado del pan de nueces", ""),
        ("Una torta junto a nueces", ""),
        ("Una torta debajo de su relleno", ""),
        ("Una torre al fondo", ""),
        ("Un taller sobre el barro", ""),
        ("Pollo al horno", ""),
        ("Junto a la mesa", ""),
    ],
)
def test_only_what_says_where_it_is_goes_out(text: str, thing: str) -> None:
    assert without_its_place(text) == thing


# -- whatever they write, beside what the rules said before the days and the cut ----------------

SCENES = (
    "una mesa con manteles",
    "una mesa con productos seleccionados",
    "un pan con su relleno de nueces",
    CAT,
    "un florero junto a la cama",
    "un florero junto a la caja para socios",
    "una taza de café al lado de una ventana",
    "cerveza en la playa para mayores de edad",
    "un taller sobre el barro",
    "una torre al fondo del valle",
    "descuento en la segunda copa",
)
FACTS = (
    OFFER,
    "hasta el domingo la docena trae 13 panes",
    "hasta el 14 de febrero hay música en vivo",
    "desde el viernes la torta lleva 2 velas",
    "el concierto empieza a las 7 p. m.",
    "hasta el sábado a las 8 p. m. tocan 2 bandas",
    "estamos los domingos desde las 9 a. m.",
    "hasta el domingo te esperamos en la feria",
    "hasta el martes hay turnos",
    "abrimos los lunes",
    "hay sopa de pollo",
    "con reserva previa",
    "hasta el lunes el café cuesta $5.000",
    "hasta el jueves domicilio gratis",
)
OURS = ("ponle fondo azul", "el proveedor nos falló", "contiene maní", "ojo")
KINDS = ("cliente", "consejo", "advertencia", "app", "privado", "escena")


def _random_case(rnd: random.Random) -> tuple[str, str, str, Label]:
    """What the owner typed, the title and the text that the writer gives, and what each model
    says of each clause: nearly always the same, and right."""
    kinds: dict[str, tuple[str, str]] = {}
    sentences = []
    for _ in range(rnd.randint(1, 2)):
        clauses = []
        for _ in range(rnd.randint(1, 3)):
            pool, kind = rnd.choice(((SCENES, "escena"), (FACTS, "cliente"), (OURS, "")))
            clause = rnd.choice(pool)
            if pool is SCENES and rnd.random() < 0.4:
                kinds[f"que salga {clause}"] = ("app", clause)
                clauses.append(f"que salga {clause}")
                continue
            right = {"ponle": "app", "el prov": "privado"}.get(clause[:7].strip(), "advertencia")
            if clause.startswith("ponle"):
                right = "app"
            kinds[clause] = (kind or right, clause if kind == "escena" else "")
            clauses.append(clause)
        joined = rnd.choice((", ", ", y ", " ")).join(clauses)
        sentences.append(f"{joined[0].upper()}{joined[1:]}.")
    topic = " ".join(sentences)
    seed = rnd.random()

    def label(text: str, who: str) -> dict[str, Any]:
        said = text.casefold().removesuffix(".")
        kind, words = next((v for k, v in kinds.items() if said in (k, f"y {k}")), ("cliente", ""))
        found = random.Random(f"{seed} {said} {who}")
        return a_label(found.choice(KINDS) if found.random() < 0.08 else kind, words)

    named = [words for _, words in kinds.values() if words] or ["un rato para ti"]
    title = rnd.choice(named).split()
    half = (len(title) + 1) // 2
    title = f"{title[0].capitalize()} {' '.join(title[1:half])}".strip(), " ".join(title[half:])
    text = rnd.choice((*sentences, *sentences, topic, rnd.choice(FACTS).capitalize(), ""))
    if rnd.random() < 0.3:
        text = f"{rnd.choice(list(kinds)).capitalize()}."
    return topic, "|".join(title), text, label


def _random_texts(seed: int) -> tuple[str, dict[str, str]]:
    topic, title, text, label = _random_case(random.Random(seed))
    _request, result, _client = _written(topic, text, label, title)
    written = result.written or {}
    return topic, {k: v for k, v in written.items() if isinstance(v, str) and v}


def _as_before(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(style_layer._Rules, "proven", lambda _self, _text, found: found.accepted)
    monkeypatch.setattr(style_layer, "_only_the_thing", lambda *_args: None)
    monkeypatch.setattr(style_layer, "_dated_alone", lambda *_args: set())


def test_only_a_day_of_theirs_or_a_shorter_title_is_new(monkeypatch) -> None:
    now = [_random_texts(seed) for seed in range(600)]
    _as_before(monkeypatch)
    dated = shorter = 0
    for seed, (topic, texts) in enumerate(now):
        _topic, before = _random_texts(seed)
        for slot, text in texts.items():
            if text == before.get(slot):
                continue
            said, old = text.replace("|", " "), before.get(slot, "").replace("|", " ")
            if old.startswith(f"{said} "):
                shorter += 1
                assert without_its_place(old) == said, (topic, old, said)
            elif before or slot == "idea.text":
                dated += 1
                assert said.removesuffix(".") in topic and re.search("domingo|febrero|viern", said)
    assert dated and shorter


DATED = (
    SOUP,
    CLASS,
    "Hasta el domingo la docena trae 13 panes",
    "El 14 de febrero hay música en vivo",
    "Este viernes la segunda copa va por la casa",
)
LIMITS = (
    MEMBERS,
    BOOKING,
    "Solo en la sede del centro",
    "No incluye la bebida",
    "Cupos limitados",
    "Hasta agotar existencias",
    "Trae tu taza",
)
NOTES = ("El proveedor nos falló", "Ponle fondo azul", "Una mesa con manteles")


def _limited(seed: int, narrow: Callable[..., dict[str, str]]) -> tuple[Any, ...]:
    """Two or three sentences with a limit in any position, in a piece where some texts have no
    room: what the owner typed for the customer, as some label says, and what is printed before and
    after that."""
    rnd = random.Random(f"limits {seed}")
    said = [rnd.choice(DATED), rnd.choice(LIMITS)]
    if rnd.random() < 0.6:
        said.append(rnd.choice([one for one in (*DATED, *LIMITS, *NOTES) if one not in said]))
    rnd.shuffle(said)
    right = {"El prov": "privado", "Ponle f": "app", "Una mes": "escena"}
    kinds = {}
    for one in said:
        kind = right.get(one[:7], rnd.choice(("cliente", "cliente", "consejo", "advertencia")))
        kinds[one] = tuple(rnd.choice(KINDS) if rnd.random() < 0.08 else kind for _ in range(2))
    topic = " ".join(f"{one}." for one in said)
    some = rnd.sample(said, rnd.randint(1, len(said)))
    body = rnd.choice((topic, " ".join(f"{one}." for one in some), f"{said[0]}."))
    kicker, note = (rnd.choice((*said, "", "")) for _ in range(2))
    words = rnd.choice(("Un rato para ti", *said)).split()
    half = (len(words) + 1) // 2
    title = f"{' '.join(words[:half])}|{' '.join(words[half:])}"
    request, piece = _idea(topic, title, body, idea__kicker=kicker, idea__note=note)
    result, _client = _run(request, piece, piece, labels=_by(kinds))
    slots = [path for path in result.written or {} if path != "idea.title"]
    out = rnd.sample(slots, rnd.randint(0, len(slots)))
    typed = [one for one in said if {*kinds[one]} & {"cliente", "consejo", "advertencia"}]
    drawn = {path: text for path, text in (result.written or {}).items() if text}
    return topic, typed, drawn, narrow(request, result, *out) if drawn else {}


def test_no_dated_sentence_is_printed_without_the_rest(monkeypatch) -> None:
    def narrow(*args: Any) -> dict[str, str]:
        return _fits_but(monkeypatch, *args)

    now = [_limited(seed, narrow) for seed in range(400)]
    _as_before(monkeypatch)
    printed = newly = 0
    for seed, (topic, typed, *pieces) in enumerate(now):
        before = _limited(seed, narrow)[2:]
        for texts, old in zip(pieces, before, strict=True):
            said, main = (" · ".join(map(str, x.values())).replace("|", " ") for x in (texts, old))
            if any(one in said for one in DATED if one in topic):
                printed += 1
                newly += any(one in said and one not in main for one in DATED if one in topic)
                assert all(one in said for one in typed), (topic, texts)
    assert printed and newly


# -- a «no» of theirs is printed or told, whatever the models and our lists read in it ------------

ORDERS = (
    "Que se lea {}",
    "Que se lean estas palabras: {}",
    "Que ponga {}",
    "Que diga {}",
    "El titular debe ser {}",
    "El título debe decir {}",
    "El texto debe ser {}",
    "Escribe {}",
    "Pon {}",
    "Ponle «{}»",
    "Que salga {}",
    "Rotula con {}",
    "Resalta {}",
)
DENIED = (
    "No apto para niños",
    "No incluye domicilio",
    "Sin gluten no",
    "No válido los festivos",
    "Nunca se entrega en domingo",
    "Sin devoluciones",
    "Ni cambios ni devoluciones",
)


def _printed_or_told(topic: str, limits: list[str], texts: list[str], told: list[Any]) -> bool:
    said = [*texts, *(str(one["text"]) for one in told)]
    return all(any(limit.casefold() in one.casefold() for one in said) for limit in limits)


def _denied_case(seed: int) -> tuple[str, list[str], tuple[list[str], list[Any]], list[Any]]:
    """Orders with a «no» in the words to write, and what each model gives of them: right, cut, or
    another kind for us. The texts and what is told of the piece with the style, and what is told
    when the same one falls to today's design."""
    rnd = random.Random(f"denied {seed}")
    limits = rnd.sample(DENIED, rnd.randint(1, 2))
    said = [rnd.choice(ORDERS).format(limit) for limit in limits]
    given: dict[tuple[str, str], tuple[str, str]] = {}
    for one, limit in zip(said, limits, strict=True):
        words = limit.split()
        cut = rnd.choice((limit, limit, limit, " ".join(words[1:]), " ".join(words[:2]), ""))
        for who in ("writer", "reader"):
            other = rnd.random() < 0.15
            kind = rnd.choice(("escena", "privado")) if other else "app"
            given[one[:12], who] = (kind, rnd.choice(words) if rnd.random() < 0.1 else cut)
    if len({one[:12] for one in said}) < len(said):
        said, limits = said[:1], limits[:1]
    both = {one: {given[one[:12], who][0] for who in ("writer", "reader")} for one in said}
    if rnd.random() < 0.4:
        said.insert(rnd.randint(0, len(said)), rnd.choice(("Hoy hay sopa", "Ponle fondo azul")))
    topic = ". ".join(said) + "."

    def label(text: str, who: str) -> dict[str, Any]:
        kind = "app" if text.startswith("Ponle fondo") else "cliente"
        return a_label(*given.get((text[:12], who), (kind, "")))

    title = rnd.choice((limits[0], "Un rato para ti")).split()
    half = (len(title) + 1) // 2
    title = f"{' '.join(title[:half])}|{' '.join(title[half:])}"
    text = rnd.choice(("", f"{limits[-1]}.", "Hoy hay sopa."))
    request, result, _client = _written(topic, text, label, title)
    fallen = warnings_unsaid(OwnerWords.of(request), [result.labels], [])
    styled: tuple[list[str], list[Any]] = [], fallen
    if result.recipe:
        texts = [str(x).replace("|", " ") for x in result.written.values()]
        styled = texts, left_out(request, result.recipe, result.content, result.labels)
    # one that both call private is their own note, and never offered for the publication
    known = [
        x for x in limits if not any(x in one and both.get(one) == {"privado"} for one in said)
    ]
    return topic, known, styled, fallen


def test_no_sentence_with_a_no_is_lost_in_silence() -> None:
    printed = 0
    for seed in range(400):
        topic, limits, (texts, told), fallen = _denied_case(seed)
        assert _printed_or_told(topic, limits, texts, told), (topic, texts, told)
        assert _printed_or_told(topic, limits, [], fallen), (topic, fallen)
        printed += any(limit in " ".join(texts) for limit in limits)
        for entries in (told, fallen):  # and each instruction is in the last box, and only there
            media = [SimpleNamespace(params={LEFT_OUT_PARAM: entries})]
            *others, last = left_out_notices(media) or [""]
            for one in (str(x["text"]).rstrip(".") for x in entries if x.get("for_us")):
                assert f"«{one}»" in last and one not in " ".join(others), (topic, last)
        # nor is a limit printed as its contrary
        for one in texts:
            assert one.strip(".").casefold() not in ("apto para niños", "incluye domicilio")
    assert printed


@pytest.mark.parametrize(
    "order",
    [
        "Que se lea {}",
        "El titular debe ser {}",
        "Que ponga {}",
        "Escribe {}",
        "Pon {}",
        "Que salga {}",
        "Resalta {}",
    ],
)
def test_the_words_that_they_ask_for_keep_their_no(order: str, monkeypatch) -> None:
    said = "No apto para niños"
    topic = order.format(said)
    request, result, _client = _written(topic, "", _all("app", said), "No apto|para niños")
    assert result.written["idea.title"] == "No apto|para niños", result.why_dropped
    assert left_out(request, result.recipe, result.content, result.labels) == []
    [note] = _notes(_lost(monkeypatch, topic, _all("app", said)))
    assert f"«{said}»" in note


def test_the_no_that_a_model_leaves_out_is_not_left_out_of_the_title(monkeypatch) -> None:
    topic, cut = "Que se lea No apto para niños", _all("app", "apto para niños")
    _request, result, _client = _written(topic, "", cut, "Apto para|niños")
    assert "niños" not in str(result.written)
    assert f"«{topic}»" in " ".join(_notes(_lost(monkeypatch, topic, cut)))


@pytest.mark.parametrize(
    ("topic", "told"),
    [
        ("Sin personas en la foto", False),
        ("Que no se vea nadie en la imagen", False),
        ("Un fondo sin adornos", False),
        ("Que en la foto se lea No apto para niños", True),
        ("Que no salga un gato", True),
        ("Una mesa sin mantel", True),
    ],
)
@pytest.mark.parametrize("kind", ["app", "escena"])
def test_only_a_no_about_the_photo_itself_is_silent(monkeypatch, topic, told, kind) -> None:
    notes = _notes(_lost(monkeypatch, topic, _all(kind, "")))
    assert notes == (
        (
            f"Tomamos esta frase como una indicación para nosotros: «{topic}». Si es para tus "
            "clientes, agrégala al texto de la publicación con «Editar texto».",
        )
        if told
        else ()
    )


NO_PEOPLE, NO_CLOTH = "Que no salga gente", "Una mesa sin mantel"
CLOSED = "No abrimos los lunes"


def test_an_instruction_goes_last_and_out_of_the_queue(monkeypatch) -> None:
    label = _by({"Que no": "app", "Una mesa": "escena", "Contiene": "advertencia"})
    topic = f"{NO_PEOPLE}. {CLOSED}. {NO_CLOTH}. Hoy hay sopa. Contiene maní."
    outcome = _lost(monkeypatch, topic, label)
    warned, queue, ours = _notes(outcome)
    assert "advertencia" in warned and "«Contiene maní»" in warned
    assert queue.startswith(
        f"Revisa que la imagen diga lo importante de estas frases: «{CLOSED}», «Hoy hay sopa»."
    )
    assert ours == (
        f"Tomamos estas frases como indicaciones para nosotros: «{NO_PEOPLE}», «{NO_CLOTH}». Si "
        "alguna es para tus clientes, agrégala al texto de la publicación con «Editar texto»."
    )
    crear = before_the_review(
        ours, "Revisar y aprobar", "Pedir otra versión", "Regenerar", "Por aprobar"
    )
    assert crear.endswith(
        "Si alguna es para tus clientes, toca «Revisar y aprobar» y agrégala al texto de la "
        "publicación con «Editar texto»."
    )
    # one that the caption says is not there any more
    [ours] = _notes(outcome, f"{CLOSED}. Hoy hay sopa. Contiene maní. {NO_CLOTH}.")
    assert ours.startswith(f"Tomamos esta frase como una indicación para nosotros: «{NO_PEOPLE}».")
    assert _notes(outcome, topic) == ()


def test_the_queue_alone_does_not_go_on_from_the_instructions(monkeypatch) -> None:
    label = _by({"Que no": "app"})
    queue, ours = _notes(_lost(monkeypatch, f"{NO_PEOPLE}. {CLOSED}.", label))
    assert queue.startswith(f"Revisa que la imagen diga lo importante de: «{CLOSED}».")
    assert NO_PEOPLE in ours and CLOSED not in ours and NO_PEOPLE not in queue


def test_with_the_style_it_goes_where_the_others_do() -> None:
    label = _by({"Que no": "app"})
    request, result, _client = _written(f"{NO_PEOPLE}. {CLOSED}.", "", label)
    missing = left_out(request, result.recipe, result.content, result.labels)
    for fits, where in ((True, "con «Cambiar el texto de la imagen»"), (False, "al texto de la")):
        entries = [{**one, "fits": fits} for one in missing]
        queue, ours = left_out_notices([SimpleNamespace(params={LEFT_OUT_PARAM: entries})])
        assert (
            CLOSED in queue and f"«{NO_PEOPLE}». Si es para tus clientes, agrégala {where}" in ours
        )


def test_many_instructions_are_never_cut() -> None:
    said = [f"Que no salga {what} en la mesa del comedor de la casa" for what in "abcdefgh"]
    entries = [{"text": one, "fits": False, "for_us": True} for one in said]
    [note] = left_out_notices([SimpleNamespace(params={LEFT_OUT_PARAM: entries})])
    shown = [one for one in said if f"«{one}»" in note]
    assert note.count("Que no salga") == len(shown) < len(said)
    assert f"» y {len(said) - len(shown)} frases más. Si alguna es para" in note


def test_what_is_private_in_a_sentence_with_a_no_is_not_quoted(monkeypatch) -> None:
    order, note = "Que se lea No apto para niños", "el proveedor nos falló"
    label = _by({"Que se lea": "app", "el prov": "privado"})
    [said] = _notes(_lost(monkeypatch, f"{order}, {note}", label))
    assert order in said and "proveedor" not in said


# -- what the browser showed of these notices ------------------------------------------------------

PER_PERSON = "No más de 2 por persona"
OF_THE_PHOTO = (
    "Que no salga gente en la foto",
    "Que no salga gente en la imagen",
    "Que no salga gente",
    "Sin personas en la imagen",
    "No pongas flores de fondo",
)
FOR_NOBODY = (("app", "app"), ("escena", "escena"), ("app", "escena"), ("app", "privado"))


@pytest.mark.parametrize("order", OF_THE_PHOTO)
@pytest.mark.parametrize("kinds", FOR_NOBODY)
def test_an_instruction_about_the_photo_has_its_own_box(order: str, kinds: Any) -> None:
    label = _by({PER_PERSON[:6]: "cliente", order[:6]: kinds})
    request, result, _client = _written(f"{order}. {PER_PERSON}.", "Ven a vernos.", label)
    missing = left_out(request, result.recipe, result.content, result.labels)
    queue, ours = left_out_notices([SimpleNamespace(params={LEFT_OUT_PARAM: missing})])
    assert queue == (
        f"No pusimos en la imagen esto que escribiste: «{PER_PERSON}». Si es para tus clientes, "
        "agrégalo con «Cambiar el texto de la imagen»."
    )
    assert ours.startswith(f"Tomamos esta frase como una indicación para nosotros: «{order}».")


@pytest.mark.parametrize("order", OF_THE_PHOTO)
@pytest.mark.parametrize("kinds", [("cliente", "app"), ("app", "cliente"), "cliente"])
def test_a_limit_never_waits_behind_an_instruction(monkeypatch, order: str, kinds: Any) -> None:
    label = _by({PER_PERSON[:6]: "cliente", order[:6]: kinds})
    topic = f"{order}. Hoy hay sopa. {PER_PERSON}."
    request, result, _client = _written(topic, "Ven a vernos.", label)
    missing = left_out(request, result.recipe, result.content, result.labels)
    [styled] = left_out_notices([SimpleNamespace(params={LEFT_OUT_PARAM: missing})])
    assert "3 frases" in styled and f"La primera: «{PER_PERSON}»" in styled
    first, *others = _notes(_lost(monkeypatch, topic, label))  # its figure is surely not there
    assert first.startswith(f"No pusimos en la imagen esto que escribiste: «{PER_PERSON}».")
    assert any(f"«{order}»" in note for note in others)
    # once the others are added, the instruction is quoted: it is never silent
    [last] = _notes(_lost(monkeypatch, topic, label), f"Hoy hay sopa. {PER_PERSON}.")
    assert f"«{order}»" in last


def test_a_limit_that_names_the_photo_keeps_its_place(monkeypatch) -> None:
    limit = "No incluye los muebles de la foto"
    [note] = _notes(_lost(monkeypatch, f"Ven a vernos. {limit}.", _all("cliente")))
    assert f"estas frases: «{limit}», «Ven a vernos»" in note


@pytest.mark.parametrize("kind", ["cliente", "advertencia", "consejo"])
@pytest.mark.parametrize("order", ["Que se lea {}", "Que en la foto se lea: «{}»", "Que diga {}"])
def test_an_order_taken_for_a_sentence_prints_only_its_words(order: str, kind: str) -> None:
    said = "No apto para niños"
    topic = order.format(said)
    request, result, _client = _written(topic, f"{topic}.", _all(kind))
    printed = " ".join(map(str, result.written.values()))
    assert "se lea" not in printed and "diga" not in printed.casefold()
    left = left_out(request, result.recipe, result.content, result.labels) if result.recipe else []
    told = [one["text"] for one in left]
    assert f"{said}." in printed or told == [said] or not result.recipe
    if kind == "advertencia":
        assert result.written["idea.text"] == f"{said}."


@pytest.mark.parametrize(
    "topic", ["Que se lea bien el precio", "Que se lea en grande No apto para niños"]
)
def test_when_the_words_are_not_sure_nothing_is_printed(topic: str) -> None:
    request, result, _client = _written(topic, f"{topic}.", _all("cliente"))
    assert "se lea" not in str(result.written)
    if result.recipe:
        left = left_out(request, result.recipe, result.content, result.labels)
        assert [one["text"] for one in left] == [topic]


def test_what_the_owner_says_to_a_customer_is_not_an_order() -> None:
    for said in ("Queremos que se lea más en casa", "Escribe tu nombre y participa"):
        request, result, _client = _written(said, f"{said}.", _all("cliente"))
        assert result.written["idea.text"] == f"{said}."


# -- an order to write is cut only at its first words ----------------------------------------------

#: the only words that may be taken from the sentence of the owner's, written here again on purpose
OPENINGS = {
    *(
        f"que {verb}{photo}"
        for verb in ("se lea", "se lean", "diga", "digan", "ponga", "pongan")
        for photo in ("", " en la foto", " en la imagen", " en la fotografía")
    ),
    *(
        f"que en la {photo} {verb}"
        for verb in ("se lea", "se lean", "diga", "digan", "ponga", "pongan")
        for photo in ("foto", "imagen", "fotografía")
    ),
    *(
        f"{verb}{photo}"
        for verb in ("escribe", "pon", "ponle", "agrega", "coloca")
        for photo in (" en la foto", " en la imagen", " en la fotografía")
    ),
}


def _only_words(text: str) -> list[str]:
    return re.findall(r"\w+", text.casefold())


@pytest.mark.parametrize("kind", ["cliente", "advertencia"])
@pytest.mark.parametrize(
    ("order", "said", "cut"),
    [
        ("Que diga {}", "Solo para socios: Copa gratis", "Copa gratis"),
        ("Que diga {}", "No apto para niños: Contiene alcohol", "Contiene alcohol"),
        ("Que se lea {}", "Lunes: Hay sopa", "Hay sopa"),
        ("Que en la foto se lea: {}", "Lunes: Hay sopa", "Hay sopa"),
        ("Escribe en la imagen: {}", "Solo para socios: Copa gratis", "Copa gratis"),
    ],
)
def test_what_goes_before_a_colon_of_theirs_is_never_cut(
    order: str, said: str, cut: str, kind: str, monkeypatch
) -> None:
    topic = order.format(said)
    for text in (cut, said, topic):
        request, result, _client = _written(topic, f"{text}.", _all(kind))
        left = left_out(request, result.recipe, result.content, result.labels)
        printed = result.written.get("idea.text")
        assert printed == f"{said}." or [one["text"] for one in left] == [said], (text, printed)
        assert printed in (None, f"{said}.", f"{cut}.")
    [note] = _notes(_lost(monkeypatch, topic, _all(kind)))
    assert f"«{said}»" in note


@pytest.mark.parametrize("kind", ["cliente", "advertencia"])
def test_the_order_is_never_printed_with_its_words(kind: str) -> None:
    topic = 'Que diga "Hay sopa"'
    request, result, _client = _written(topic, f"{topic}.", _all(kind))
    left = left_out(request, result.recipe, result.content, result.labels)
    if kind == "advertencia":
        assert result.written["idea.text"] == "Hay sopa." and not left
    else:
        assert "idea.text" not in result.written and [one["text"] for one in left] == ["Hay sopa"]
    _request, result, _client = _written(topic, "Hay sopa.", _all(kind))
    assert result.written["idea.text"] == "Hay sopa."


@pytest.mark.parametrize("kind", ["cliente", "advertencia"])
@pytest.mark.parametrize(
    "said",
    [
        "Escribe: Hola y te enviamos el menú",
        "Pon: Quiero y participa",
        "Escribe «Quiero» y te contamos",
        "Pon un corazón si te gusta",
        "Agrega: Yo quiero",
        "Coloca: Presente",
        "Escribe en la foto qué te parece",
        "Escribe en la foto Quiero y te contamos",
    ],
)
def test_a_call_to_the_customer_is_printed_whole(said: str, kind: str) -> None:
    assert _to_write(said) is None
    request, result, _client = _written(said, f"{said}.", _all(kind))
    assert result.written["idea.text"] == f"{said}.", result.why_dropped
    assert left_out(request, result.recipe, result.content, result.labels) == []


def test_a_call_with_a_word_in_capitals_is_quoted_whole() -> None:
    """An older rule keeps capitals out of the image: it is told, and never cut."""
    said = "Escribe «QUIERO» y te contamos"
    request, result, _client = _written(said, f"{said}.", _all("cliente"))
    assert "QUIERO" not in str(result.written)
    left = left_out(request, result.recipe, result.content, result.labels)
    assert [one["text"] for one in left] == [said]


@pytest.mark.parametrize("kind", ["cliente", "advertencia"])
def test_with_the_photo_right_there_it_is_an_order_to_write(kind: str) -> None:
    topic, said = "Escribe en la foto: No apto para niños", "No apto para niños"
    for text in (topic, said):
        request, result, _client = _written(topic, f"{text}.", _all(kind))
        left = left_out(request, result.recipe, result.content, result.labels)
        assert "Escribe" not in str(result.written)
        assert result.written.get("idea.text") == f"{said}." or [x["text"] for x in left] == [said]


BEGIN = (
    *("Que se lea", "Que se lean", "Que diga", "Que ponga", "Que en la foto se lea", "Pon"),
    *("Que diga en la imagen", "Escribe", "Escribe en la foto", "Ponle en la imagen", "¡Que diga"),
    *(
        "Agrega en la foto",
        "Coloca",
        "Coloca en la imagen",
        "Que en el letrero diga",
        "Que se lea en grande",
        "Que se lean estas palabras",
        "❌ Que diga",
    ),
)
PIECES = (
    *("Solo para socios", "No apto para niños", "Lunes", "Hay sopa", "Copa gratis", "en la foto"),
    *("Hasta el 14 de febrero", "Con compra mínima de 2", "A las 8:00", "sin gluten", "ponga"),
    *("«Copa gratis»", '"Hoy no hay pan"', "“Los martes”", "En la imagen", "Escribe", "🚫", "❌"),
)


def _an_order(rnd: random.Random) -> str:
    joints = (": ", ": ", " ", " · ", ", ")
    said = rnd.choice(PIECES)
    for _ in range(rnd.randint(0, 3)):
        said += rnd.choice(joints) + rnd.choice(PIECES)
    if rnd.random() < 0.2:
        said = rnd.choice(("«{}»", '"{}"', "“{}”")).format(said)
    return rnd.choice(BEGIN) + rnd.choice((" ", " ", ": ", ":", " : ")) + said


def test_the_words_taken_and_the_words_kept_are_the_sentence() -> None:
    cut = whole = 0
    for seed in range(20_000):
        topic = _an_order(random.Random(f"order {seed}"))
        said = _to_write(topic)
        if not said:
            whole += said == ""
            continue
        cut += 1
        assert said in topic, topic
        at = topic.rindex(said)
        taken, after = topic[:at], topic[at + len(said) :]
        assert _only_words(taken) + _only_words(said) == _only_words(topic), (topic, said)
        assert " ".join(_only_words(taken)) in OPENINGS, (topic, said)
        # and of the signs only the colon and the quotes: a «❌» says «no»
        assert not re.sub(r"[\w\s:.«»“”\"]", "", taken + after), (topic, said)
    assert cut > 1000 and whole > 1000


def test_no_order_with_a_colon_is_lost_in_silence() -> None:
    printed = quoted = 0
    for seed in range(300):
        rnd = random.Random(f"colon {seed}")
        topic = _an_order(rnd)
        said = _to_write(topic) or topic
        kind = rnd.choice(("cliente", "advertencia"))
        text = rnd.choice((topic, said, said.rpartition(": ")[2], "Ven a vernos"))
        request, result, _client = _written(topic, f"{text}.", _all(kind))
        if result.recipe:
            told = left_out(request, result.recipe, result.content, result.labels)
        else:
            told = warnings_unsaid(OwnerWords.of(request), [result.labels], [])
        texts = [str(x).replace("|", " ") for x in result.written.values()] if result.recipe else []
        want = _only_words(said)
        whole = [_only_words(one) for one in (*texts, *(str(x["text"]) for x in told))]
        assert any(want == one[: len(want)] for one in whole), (topic, kind, texts, told)
        quoted += bool(told)
        printed += not told
    assert printed and quoted
