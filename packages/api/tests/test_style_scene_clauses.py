"""A scene that carries a fact (m-25042550): only the part for the customer is printed, in the
owner's words, and only when it says alone what it says in its sentence. The labels are simulated:
only a paid run says whether the models give the right ones."""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from qualify_api.creative.image_pipeline import style_layer, style_run
from qualify_api.creative.image_pipeline.style_layer import left_out
from qualify_api.creative.image_pipeline.style_notices import (
    WARNING_IN_SCENE_TEXT,
    fallback_text,
    left_out_notices,
)
from qualify_api.creative.image_pipeline.style_scene_clauses import clauses_in, stands_alone
from qualify_api.creative.image_pipeline.style_unit_labels import MAX_UNITS, units_of
from qualify_api.creative.image_pipeline.style_units import Reading, read_units, says_whole

from .test_image_style_run import (  # noqa: F401 - `on` and `no_generation` are autouse
    SCENE,
    Context,
    Scene,
    _generic,
    _missed,
    _my_photo,
    idea_scene,
    no_generation,
    on,
)
from .test_style_layer import _run, _style, a_label
from .test_style_units import _idea

HONEY = "Un frasco de miel y su cuchara de madera, solo para mayores de un año"
TABLE = "Una mesa de madera y unas velas encendidas, y los lunes la segunda copa va por la casa"
FOR_THEM = a_label()
EVAL = Path(__file__).parents[1] / "evals" / "capa_estilo"


def _reading(text: str, facts: tuple[int, ...], said: str, **kinds: Any) -> Reading:
    """`facts`: the places of the clauses for the customer; the rest are of the scene."""
    units = units_of([text], "", scene=True)
    fact = kinds.get("fact") or FOR_THEM
    labels = [
        fact if i in facts else a_label("escena", said if i == 0 else unit.text)
        for i, unit in enumerate(units)
    ]
    return read_units(units, [labels], labels)


def _printed(reading: Reading) -> list[str]:
    return [" ".join(g.parts) for g in reading.groups if g.typed and g.readable]


# -- the cut -------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "parts"),
    [
        (HONEY, ["Un frasco de miel y su cuchara de madera", "solo para mayores de un año"]),
        (
            TABLE,
            [
                "Una mesa de madera y unas velas encendidas",
                "los lunes la segunda copa va por la casa",
            ],
        ),
        ("Una terraza; abrimos a las 5.", ["Una terraza", "abrimos a las 5."]),
        ("Una taza de café en la mesa.", ["Una taza de café en la mesa."]),
        ("Un café a $4,500 en la barra", ["Un café a $4,500 en la barra"]),
        (
            "Un aviso que dice «hoy, 2x1» en la puerta",
            ["Un aviso que dice «hoy, 2x1» en la puerta"],
        ),
        ("Una mesa (blanca, larga) al sol", ["Una mesa (blanca, larga) al sol"]),
    ],
)
def test_a_comma_or_a_semicolon_parts_a_scene(text: str, parts: list[str]) -> None:
    assert [text[a:b] for a, b in clauses_in(text)] == parts
    units = units_of([text], "", scene=True)
    assert [u.text for u in units] == parts
    assert [u.place for u in units] == list(range(len(parts)))
    assert {u.whole for u in units} == ({text} if len(parts) > 1 else {""})
    assert [u.text for u in units_of([text], "")] == [text]  # what is not a scene is not cut


# -- which one goes alone --------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "alone"),
    [
        (HONEY, "solo para mayores de un año"),
        (TABLE, "los lunes la segunda copa va por la casa"),
        ("Una copa de vino en la barra, solo para mayores de edad", "solo para mayores de edad"),
        ("Una terraza iluminada, abrimos hasta las 10", "abrimos hasta las 10"),
        ("Una torta de chocolate, domicilio gratis", "domicilio gratis"),
        ("Unos helados en la barra, y los martes 2x1", "los martes 2x1"),
        ("Una mesa y unas arepas, 2x1 hoy", "2x1 hoy"),
        ("Una terraza y sus plantas, no abrimos los lunes", "no abrimos los lunes"),
        ("Una sala y unos cojines, te esperamos este sábado", "te esperamos este sábado"),
        (
            "Una sala y cojines, los viernes hay música en vivo",
            "los viernes hay música en vivo",
        ),
        ("Una vitrina de panes, enviamos a todo el país", "enviamos a todo el país"),
        ("Una vitrina de panes, de lunes a viernes atendemos", "de lunes a viernes atendemos"),
    ],
)
def test_the_part_for_the_customer_goes_alone(text: str, alone: str) -> None:
    said = " ".join(text.split()[:2])
    reading = _reading(text, (1,), said)
    assert _printed(reading) == [alone] and reading.subject() == said
    assert list(reading.unsaid([alone]).values()) == []  # the scene is left out in silence


@pytest.mark.parametrize(
    ("text", "facts"),
    [
        ("Una mesa sin flores, velas ni globos", (1,)),  # the «sin» reaches the list
        ("Una mesa sin manteles, abrimos hasta las 10", (1,)),
        ("Una torta con fresas, cuesta $20.000", (1,)),  # what costs that?
        ("Una torta, los lunes la hacemos sin azúcar", (1,)),
        ("Un frasco de miel, no apto para bebés", (1,)),  # what is not apt?
        ("Una bandeja de galletas, contienen nueces", (1,)),
        ("Una mesa con helados, a mitad de precio", (1,)),
        ("Un pan, un café y una torta a $5", (1,)),  # a list
        ("Una terraza, y hoy la segunda va gratis", (1,)),  # the second what?
        ("Si llueve en la terraza, abrimos hasta las 10", (1,)),  # a condition
        ("Los lunes en la barra, domicilio gratis", (1,)),
        ("Solo en la terraza, abrimos hasta las 10", (1,)),
        ("Una terraza, abrimos hasta las 10, solo con reserva", (1,)),
        ("Una terraza, abrimos hasta las 10, en el centro", (1,)),  # the place may be of the fact
        ("Una sala, abrimos a las 5, unas velas, cerramos a las 9", (1, 3)),  # not together
        ("Una torta, solo hoy", (1,)),
        ("Una torta, la mitad va gratis", (1,)),  # half of what?
        ("Una torta, tenemos una", (1,)),
        ("Una torta, hay para todos", (1,)),
        ("Una torta, y los domingos hacemos por encargo", (1,)),
        ("Una torta, para ellos también hay", (1,)),
    ],
)
def test_in_doubt_nothing_of_it_is_printed_and_the_owner_reads_it_whole(
    text: str, facts: tuple[int, ...]
) -> None:
    said = " ".join(text.split()[:2])
    reading = _reading(text, facts, said)
    assert _printed(reading) == []
    assert list(reading.unsaid(["Un rato para ti"]).values()) == [(text,)]


@pytest.mark.parametrize(
    "scene",
    [
        "Una terraza los lunes",
        "Una terraza en diciembre",
        "Una terraza de noche",
        "Una terraza a las 5",
        "Una mesa de 4",
        "Una mesa de cuatro",
        "Una jarra de $20.000",
        "Una fiesta de mayores de 18 años",
        "Una fiesta de adultos",
        "Una mesa si llueve",
        "Una mesa desde el balcón",
        "Una mesa hasta el fondo",
        "Una mesa por encargo",
        "Una mesa con dos copas",
        "Una mesa para el almuerzo",
        "Una mesa solo de socios",
        "Una mesa sin mantel",
    ],
)
def test_a_scene_that_may_limit_the_fact_is_never_left_out(scene: str) -> None:
    """«Una terraza los lunes, 2x1 en cervezas» without its day is another offer."""
    for text, facts in ((f"{scene}, 2x1 en cervezas", (1,)), (f"2x1 en cervezas, {scene}", (0,))):
        reading = _reading(text, facts, " ".join(scene.split()[:2]))
        assert _printed(reading) == []
        assert list(reading.unsaid(["Un rato para ti"]).values()) == [(text,)]


def test_a_clause_that_a_model_says_depends_goes_with_nobody() -> None:
    text = "Una terraza iluminada, abrimos hasta las 10"
    assert _printed(_reading(text, (1,), "Una terraza", fact=a_label(depende=True))) == []
    # who may take it is said whole whatever it is said of
    leans = a_label("advertencia", depende=True)
    assert _printed(_reading(HONEY, (1,), "Un frasco", fact=leans)) == [HONEY.split(", ")[1]]


def test_the_two_models_have_to_agree_on_each_clause() -> None:
    units = units_of([TABLE], "", scene=True)
    writer = [a_label("escena", "Una mesa"), a_label()]
    for reader in (
        [a_label("escena", "Una mesa"), a_label("app")],
        [a_label("escena", "Una mesa"), a_label("escena", "la segunda copa")],
        [a_label(), a_label()],
    ):
        reading = read_units(units, [writer], reader)
        assert _printed(reading) == []
        assert list(reading.unsaid(["Un rato para ti"]).values()) == [(TABLE,)]


def test_a_sentence_all_of_the_scene_or_all_for_the_customer_is_as_it_was() -> None:
    whole = _reading(SCENE, (), "Una taza de café")
    assert _printed(whole) == [] and whole.subject() == "Una taza de café"
    assert whole.unsaid(["Un rato con tu café"]) == {}
    told = "Abrimos a las 5, y los lunes hay música en vivo"
    assert _printed(_reading(told, (0, 1), "")) == [told]


def test_a_scene_is_never_named_after_where_or_with_what_it_is() -> None:
    text = "Con luz de tarde, una taza de café"
    units = units_of([text], "", scene=True)
    labels = [a_label("escena", "luz de tarde"), a_label("escena", "una taza de café")]
    assert read_units(units, [labels], labels).subject() == "una taza de café"


def test_what_nobody_labelled_is_quoted_whole_once() -> None:
    reading = read_units(units_of([TABLE], "", scene=True), [None], None)
    [group] = reading.groups
    assert group.parts == (TABLE,) and group.warns and not group.readable


def test_with_too_many_clauses_the_sentences_stay_whole_and_closed() -> None:
    """The cap of the labels is the same: a scene that does not fit in it prints no mixture."""
    many = " ".join(f"Una mesa número {n}, abrimos a las {n}." for n in range(1, MAX_UNITS))
    units = units_of([many], "", scene=True)
    assert len(units) <= MAX_UNITS and all(u.closed and not u.whole for u in units)
    assert (
        _printed(read_units(units, *([[a_label()] * len(units)],), [a_label()] * len(units))) == []
    )


@pytest.mark.parametrize("after", ["", "unas velas en la barra", "en el centro"])
def test_what_follows_a_fact_only_describes_when_it_names_another_thing(after: str) -> None:
    assert stands_alone("Una sala", "abrimos a las 5", after) is (after != "en el centro")


@pytest.mark.parametrize(
    ("before", "clause"),
    [
        ("Solo en la terraza", "abrimos hasta las 10"),
        ("Ni una mesa vacía", "abrimos hasta las 10"),
        ("Cuando llueve", "abrimos hasta las 10"),
        ("Para una fiesta", "enviamos a todo el país"),
        ("Hoy en la barra", "domicilio gratis"),
        ("Una torta", "abrimos para ella"),
        ("Una torta", "te esperamos con otra"),
        ("Una torta", "enviamos la misma a todo el país"),
        ("Una torta", "los lunes abrimos también"),
    ],
)
def test_what_goes_before_may_say_when_or_of_what_a_fact_is(before: str, clause: str) -> None:
    assert not stands_alone(before, clause, "")
    assert stands_alone("Una torta", "abrimos hasta las 10", "")


# -- on the piece ------------------------------------------------------------------------------


def _labels(kind: str, said: str) -> Any:
    def label(text: str, _who: str) -> dict[str, Any]:
        return a_label("escena", said) if text.startswith(said) else a_label(kind)

    return label


@pytest.mark.parametrize(
    ("text", "kind", "said"),
    [(HONEY, "advertencia", "Un frasco de miel"), (TABLE, "cliente", "Una mesa")],
)
def test_the_piece_says_the_fact_and_not_the_scene(monkeypatch, text, kind, said) -> None:
    fact = text.split(", ", 1)[1].removeprefix("y ")
    title = {"linea_1": said, "linea_2": ""}
    texts = {"idea__title": title, "idea__kicker": "", "idea__text": fact}
    scene = idea_scene(monkeypatch, text, _labels(kind, said), **texts)
    outcome = scene.make()
    assert _missed(outcome) is None, outcome.media[0].params
    drawn = json.dumps(scene.still.requests[0].content, ensure_ascii=False).replace("|", " ")
    begun = fact[0].upper() + fact[1:]  # it begins its text: that letter, and no other
    assert f'"{begun}' in drawn and fact not in drawn
    assert says_whole(fact, [begun])
    assert "cuchara" not in drawn and "madera" not in drawn and "velas" not in drawn
    assert "layer_left_out" not in outcome.media[0].params
    assert len(scene.claude.client.requests) == 1


def test_a_text_that_is_no_fact_of_a_scene_keeps_its_first_letter(monkeypatch) -> None:
    """The capital is only of what was in the middle of a sentence."""
    typed = "los lunes la segunda copa va por la casa"
    title = {"linea_1": "Un rato", "linea_2": "para ti"}
    texts = {"idea__title": title, "idea__kicker": "", "idea__text": typed}
    scene = idea_scene(monkeypatch, typed, lambda _text, _who: a_label(), **texts)
    outcome = scene.make()
    assert _missed(outcome) is None, outcome.media[0].params
    assert outcome.media[0].params["layer_dropped"] == {}
    assert f'"{typed}' in json.dumps(scene.still.requests[0].content, ensure_ascii=False)


def test_the_text_of_a_fact_stands_when_it_is_read_again() -> None:
    fact = TABLE.split(", y ")[1]
    request, piece = _idea(TABLE, "Una mesa|", fact)
    request = replace(request, scene_words=True)
    result, _client = _run(request, piece, labels=_labels("cliente", "Una mesa"))
    assert result.written["idea.text"] == fact[0].upper() + fact[1:], result.fallback_reason
    assert style_layer.still_stands(
        request, result.recipe, result.written, result.phrases, result.labels
    )
    assert left_out(request, result.recipe, result.content, result.labels) == []


@pytest.mark.parametrize("scene", ["Una mesa de 4", "Una mesa a las 5pm"])
def test_a_figure_in_the_scene_is_a_limit_by_itself(scene: str) -> None:
    assert not stands_alone(scene, "abrimos hasta las 10", "")


def test_a_fact_in_doubt_is_in_the_notice_with_its_whole_sentence(monkeypatch) -> None:
    text = "Una torta con fresas en la mesa, cuesta $20.000"
    title = {"linea_1": "Una torta", "linea_2": ""}
    scene = idea_scene(
        monkeypatch, text, _labels("cliente", "Una torta"), idea__title=title, idea__kicker=""
    )
    outcome = scene.make()
    # the style would leave nothing for the customer: it is today's piece
    assert _generic(outcome) and _missed(outcome) == style_run.FACT_IN_SCENE
    assert scene.still.requests == []
    [missing] = outcome.media[0].params["layer_left_out"]
    assert missing["text"] == text and len(scene.claude.client.requests) == 1
    [said] = left_out_notices(outcome.media)
    assert f"«{text}»" in said


NUTS = "Una mesa con galletas con trazas de nuez"  # one clause: a model reads the scene
CLAUSES = "Un frasco de miel en la mesa, no apto para bebés"
LINES = "Tampoco\nla comas con nuez"
CLEAN = "La madera dura años."
UNSAFE = "Galletas para todos.", "Postres sin gluten.", "Son aptas.", "Llevan nuez y avena."


def _mixed_labels(said: str = "") -> Any:
    def label(text: str, who: str) -> dict[str, Any]:
        text = text.removesuffix(".")
        if text == NUTS:
            return a_label("escena" if who == "writer" else "advertencia")
        if text.startswith("Un frasco"):
            return a_label("escena", said)
        return a_label("advertencia" if text in (LINES, "no apto para bebés") else "cliente")

    return label


def _two(first: str, second: str = "") -> dict[str, str]:
    return {"linea_1": first, "linea_2": second}


@pytest.mark.parametrize("unsafe", ["", *UNSAFE])
def test_a_warning_that_nobody_can_print_does_not_take_the_style(monkeypatch, unsafe: str) -> None:
    """The theme of the scene is the title and no other sentence of theirs stays, whatever it says;
    nothing more is paid for."""
    typed = f"{CLAUSES}. {CLEAN} {unsafe}".strip()
    title = _two(*(["Postres", "sin gluten"] if "gluten" in unsafe else ["La madera"]))
    texts = {"idea__title": title, "idea__kicker": "", "idea__text": unsafe or CLEAN}
    scene = idea_scene(monkeypatch, typed, _mixed_labels("Un frasco de miel"), **texts)
    outcome = scene.make()
    params = outcome.media[0].params
    assert _missed(outcome) is None, params
    assert len(scene.claude.client.requests) == 1
    content = scene.still.requests[0].content
    assert content["idea"]["title"].replace("|", " ") == "Un frasco de miel"
    drawn = json.dumps(content, ensure_ascii=False).casefold()
    for word in ("nuez", "bebés", "gluten", "todos", "aptas", "madera", "años"):
        assert word not in drawn
    left = params["layer_left_out"]
    [entry] = [one for one in left if one.get("warning")]
    assert entry["text"].removesuffix(".") == CLAUSES and entry["removed"]
    assert {CLEAN, unsafe} - {""} == {one["text"] for one in left} - {entry["text"]}
    first = left_out_notices(outcome.media)[0]
    assert "esta advertencia tuya" in first and CLAUSES in first


@pytest.mark.parametrize("warning", [NUTS, LINES])
def test_with_no_theme_nor_product_no_other_sentence_is_the_title(monkeypatch, warning) -> None:
    title = {"idea__title": _two("La madera"), "idea__kicker": ""}
    scene = idea_scene(monkeypatch, f"{warning}. {CLEAN}", _mixed_labels(), answers=2, **title)
    outcome = scene.make()
    assert _generic(outcome) and scene.still.requests == []
    assert _missed(outcome) in (style_run.WARNING_IN_SCENE, style_run.SENTENCE_IN_LINES)
    assert len(scene.claude.client.requests) == 1


def test_a_scene_with_its_warning_alone_keeps_the_style_with_its_theme(monkeypatch) -> None:
    texts = {"idea__title": _two("Un frasco", "de miel"), "idea__kicker": ""}
    texts["idea__text"] = "Para toda la familia."
    scene = idea_scene(monkeypatch, CLAUSES, _mixed_labels("Un frasco de miel"), **texts)
    outcome = scene.make()
    assert _missed(outcome) is None, outcome.media[0].params
    content = scene.still.requests[0].content
    assert content["idea"]["title"].replace("|", " ") == "Un frasco de miel"
    assert "familia" not in json.dumps(content, ensure_ascii=False)


@pytest.mark.parametrize("beside", ["", " Galletas para todos."])
def test_with_nothing_left_to_print_it_is_today_s_design(monkeypatch, beside: str) -> None:
    """The first answer has the labels, so it is paid for; nothing after it is."""
    scene = idea_scene(monkeypatch, f"{NUTS}.{beside}", _mixed_labels(), answers=2)
    outcome = scene.make()
    assert _generic(outcome) and _missed(outcome) == style_run.WARNING_IN_SCENE
    params = dict(outcome.media[0].params)
    assert fallback_text(params).endswith(
        "no pudimos separarla. Puedes crear otra con la advertencia en una frase aparte."
    )
    assert params.pop("layer_left_out") and fallback_text(params) == WARNING_IN_SCENE_TEXT
    assert scene.still.requests == [] and len(scene.claude.client.requests) == 1
    styled = Context(_style(library_version=3), shows=True)
    scene = idea_scene(monkeypatch, NUTS, _mixed_labels(), context=styled, answers=2)
    kept = scene.make(revision=2)
    assert kept.media == () and kept.cause == "brand_style:warning_in_scene"


def test_a_warning_in_lines_alone_is_not_paid_for(monkeypatch) -> None:
    scene = idea_scene(monkeypatch, LINES, _mixed_labels(), answers=2)
    outcome = scene.make()
    assert _missed(outcome) == style_run.SENTENCE_IN_LINES
    assert scene.claude.client.requests == [] == scene.still.requests


@pytest.mark.parametrize("other", ["app", "privado"])
def test_a_warning_alone_that_cannot_be_read_stays_as_it_was(monkeypatch, other: str) -> None:
    """Nobody says that it is of a scene: today's design, as before."""
    kinds = {"writer": other, "reader": "advertencia"}
    label = lambda text, who: a_label() if text == CLEAN else a_label(kinds[who])  # noqa: E731
    scene = idea_scene(monkeypatch, f"No la comas con nuez. {CLEAN}", label, answers=2)
    outcome = scene.make()
    assert _generic(outcome) and _missed(outcome) == style_run.TEXTS_REFUSED


def test_the_fact_of_a_long_scene_is_in_the_notice(monkeypatch) -> None:
    fact = "los lunes la segunda copa va por la casa"
    text = f"Una mesa con manteles de lino{', unas flores en agua' * 6}, dos copas, y {fact}"
    labels = lambda one, _who: a_label() if one == fact else a_label("escena", one)  # noqa: E731
    texts = {"idea__title": _two("Una mesa"), "idea__kicker": ""}
    outcome = idea_scene(monkeypatch, text, labels, **texts).make()
    assert _generic(outcome) and _missed(outcome) == style_run.FACT_IN_SCENE
    [said] = left_out_notices(outcome.media)
    assert f"«…, {fact}»" in said


# -- the requests ------------------------------------------------------------------------------


def _asked(text: str, **more: Any) -> str:
    request, piece = _idea(text, "Un rato|para ti")
    said = " ".join(text.split()[:2])
    label = lambda _text, _who: a_label("escena", said)  # noqa: E731
    result, client = _run(replace(request, **more), piece, piece, labels=label)
    assert left_out(request, result.recipe, result.content, result.labels) is not None
    return json.dumps([client.requests, client.checks], ensure_ascii=False, default=str)


def test_only_a_scene_with_more_than_one_clause_changes_the_requests() -> None:
    one = "Una taza de café junto a la ventana. Un pan en la mesa."
    assert _asked(one, scene_words=True) == _asked(one)
    assert _asked(SCENE, scene_words=True) != _asked(SCENE)
    described = {"owner_words": (one,), "product_description": "Tela suave, con forro."}
    assert _asked(one, scene_words=True, **described) == _asked(one, **described)


def test_every_other_scene_is_sent_as_it_was() -> None:
    """The requests are written from the units, and they are the same without a second clause."""
    cases = json.loads((EVAL / "frases.json").read_text())["casos"]
    texts = [case["texto"] for case in cases]
    cut = 0
    for text in texts:
        before, now = units_of([text], ""), units_of([text], "", scene=True)
        assert (now != before) is any(len(clauses_in(u.text)) > 1 for u in before)
        cut += now != before
    assert 0 < cut < len(texts)


@pytest.mark.parametrize("own_photo", [False, True])
def test_only_what_describes_the_scene_is_cut(monkeypatch, own_photo: bool) -> None:
    """Over the owner's own photo the screen asks what the piece says, and nothing is cut."""
    if own_photo:
        brief = _my_photo()
        media = brief.media.model_copy(update={"topic_typed": (TABLE,)})
        brief = brief.model_copy(update={"topic": TABLE, "media": media})
        scene = Scene(monkeypatch, brief=brief, context=Context(_style(library_version=3)))
        scene.claude.client.labels = lambda _text, _who: a_label()
    else:
        scene = idea_scene(monkeypatch, TABLE, _labels("cliente", "Una mesa"), answers=2)
    scene.make()
    assert scene.claude.requests[0].scene_words is not own_photo
