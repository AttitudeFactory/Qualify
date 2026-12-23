"""What the paid dev round found lost of what the owner typed (m-25042550): a sentence cut in the
notice, a day of theirs refused as invented, a sentence that today's design leaves out without a
word, a private note offered for the publication, and the place of the photo printed as a title."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from typing import Any

import pytest

from qualify_api.creative.image_pipeline.style_layer import (
    OwnerWords,
    _read_again,
    _units,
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
from qualify_api.creative.image_pipeline.style_units import read_units, without_its_place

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
CAT = "un gato dormido encima de un libro abierto"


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
        "El concierto empieza a las 7 p. m.",
        "Este viernes a las 8 p. m. tocan 2 bandas",
        "Hasta el domingo la docena trae 13 panes",
    ],
)
@pytest.mark.parametrize("scene", [True, False])
def test_what_they_typed_for_the_piece_is_a_fact_in_their_words(said: str, scene: bool) -> None:
    request, result, _client = _written(said, said, _all("cliente"), scene=scene)
    assert result.written["idea.text"] == said, result.why_dropped
    assert still_stands(request, result.recipe, result.written, result.phrases, result.labels)


def test_a_day_beside_the_scene_is_a_fact_of_theirs_too() -> None:
    def label(text: str, _who: str) -> dict[str, Any]:
        return a_label("escena", "Una mesa con manteles de lino") if text == TABLE else a_label()

    printed = f"{OFFER[0].upper()}{OFFER[1:]}."
    request, result, client = _written(
        f"{TABLE}, y {OFFER}", printed, label, "Una mesa|con manteles"
    )
    assert result.written["idea.text"] == printed, result.why_dropped
    assert len(client.requests) == 1
    assert left_out(request, result.recipe, result.content, result.labels) == []


@pytest.mark.parametrize(
    ("typed", "text"),
    [
        (OFFER, "Los martes la segunda copa va por la casa."),
        (OFFER, "Los lunes y los martes la segunda copa va por la casa."),
        ("El concierto empieza a las 7 p. m.", "El concierto empieza a las 8 p. m."),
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
    assert "idea.text" in result.why_dropped and "idea.text" not in (result.written or {})


def test_an_hour_of_a_private_note_is_never_printed() -> None:
    note = "El proveedor llega a las 7 p. m."
    label = _by({"El proveedor": "privado"})
    _request, result, _client = _written(f"Hoy hay sopa. {note}", note, label)
    assert "idea.text" not in (result.written or {})


@pytest.mark.parametrize(
    ("scene", "alone"),
    [
        ("Una mesa con manteles de lino", True),
        ("Una torta con fresas", True),
        ("Una mesa con reserva", False),
        ("Un café con tu desayuno", False),
        ("Un café con la compra de una torta", False),
        ("Con manteles y velas", False),
        ("Una mesa con reservas", False),
        ("Una mesa con sus velas", False),
    ],
)
def test_the_things_of_a_scene_do_not_limit_the_fact(scene: str, alone: bool) -> None:
    assert stands_alone(scene, OFFER, "") is alone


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
    assert "un delantal de tela gruesa" in note and "Si es para tus clientes, agrég" in note
    assert "Puedes usarla así o pedir otra versión" in style_notice(outcome.media)[1]


def test_all_of_them_one_by_one_and_none_that_is_not_for_a_customer(monkeypatch) -> None:
    kinds = {
        "Hoy hay": "cliente",
        "Los lunes": "cliente",
        "Ponle": "app",
        "El proveedor": "privado",
    }
    topic = "Hoy hay sopa. Los lunes la copa va gratis. Ponle fondo azul. El proveedor nos falló."
    outcome = _lost(monkeypatch, topic, _by(kinds))
    said = [entry["text"] for entry in outcome.media[0].params[LEFT_OUT_PARAM]]
    assert said == ["Hoy hay sopa.", "Los lunes la copa va gratis."]
    [note] = _notes(outcome)
    assert "No pusimos en la imagen 2 frases que escribiste. La primera: «Los lunes" in note
    [note] = _notes(outcome, "Los lunes la copa va gratis.")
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


def test_no_text_stays_because_of_the_doubt() -> None:
    """For the rest of the piece it is a warning as any other."""
    request, _piece = _idea(NOTE, "Un rato|para ti", "")
    [unit] = _read_again(request, None).groups
    labels = [a_label("privado")], [a_label("advertencia")]
    reading = read_units(_units(request), [labels[0]], labels[1])
    [group] = reading.groups
    assert group.perhaps == unit.parts and group.warns and not group.readable
    assert reading.refusal() and reading.leaves_out_a_warning([])


# -- the thing, and not where the photo has it --------------------------------------------


@pytest.mark.parametrize(
    ("topic", "said", "kind", "title", "printed"),
    [
        (
            f"Que salga {CAT}",
            CAT,
            "app",
            "Un gato dormido encima|de un libro abierto",
            "Un gato dormido",
        ),
        (
            "Una taza de café en la mesa de madera",
            "Una taza de café",
            "escena",
            "Una taza de café|en la mesa",
            "Una taza de café",
        ),
        (
            "Un frasco de miel con su cuchara de madera",
            "Un frasco de miel con su cuchara de madera",
            "escena",
            "Un frasco de miel|con su cuchara",
            "Un frasco de miel",
        ),
    ],
)
def test_a_title_names_the_thing_and_not_its_place(topic, said, kind, title, printed) -> None:
    request, result, client = _written(topic, "", _all(kind, said), title)
    assert result.written["idea.title"].replace("|", " ") == printed, result.why_dropped
    assert len(client.requests) == len(client.checks) == 1  # no repair
    assert left_out(request, result.recipe, result.content, result.labels) == []
    assert still_stands(request, result.recipe, result.written, result.phrases, result.labels)


@pytest.mark.parametrize(
    ("topic", "said"),
    [
        ("Que salga un pan sin gluten", "un pan sin gluten"),
        ("Que salga una crema orgánica", "una crema orgánica"),
        ("Que salga un frasco de miel", "un frasco de miel"),
        ("Que salga una torta de chocolate con nueces", "una torta de chocolate con nueces"),
        ("Que salga café en polvo", "café en polvo"),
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


def test_a_sentence_for_the_customer_is_never_cut() -> None:
    topic = "Una fiesta en la terraza"
    _request, result, _client = _written(topic, "", _all("cliente"), "Una fiesta|en la terraza")
    assert result.written["idea.title"] == "Una fiesta|en la terraza"


@pytest.mark.parametrize(
    ("text", "thing"),
    [
        ("Unas galletas de avena apiladas en un plato azul", "Unas galletas de avena"),
        ("Una lámpara junto a la cama", "Una lámpara"),
        ("Un florero al lado de una ventana", "Un florero"),
        ("Un pan sobre una tabla", "Un pan"),
        ("Un pan sin gluten", ""),
        ("Un taller sobre el barro", ""),
        ("Pollo al horno", ""),
        ("En la mesa", ""),
    ],
)
def test_only_what_says_where_it_is_goes_out(text: str, thing: str) -> None:
    assert without_its_place(text) == thing
