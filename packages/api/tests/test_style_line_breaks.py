"""A line break of the owner's on one line (m-25042550): joined only when no word of its block
denies or limits; otherwise nobody chooses for the owner, who reads it as they typed it."""

from __future__ import annotations

import json
import random
from dataclasses import replace
from typing import Any

import pytest

from qualify_api.creative.image_pipeline import style_run
from qualify_api.creative.image_pipeline.style_layer import product_doubts_left_out
from qualify_api.creative.image_pipeline.style_unit_labels import KINDS, sentences_in, units_of
from qualify_api.creative.image_pipeline.style_units import Reading, read_units, says_whole

from .test_image_style_run import (  # noqa: F401 - `on` and `no_generation` are autouse
    Context,
    Scene,
    _missed,
    idea_scene,
    no_generation,
    on,
)
from .test_style_layer import _run, _style, a_label
from .test_style_units import _idea

#: the closed lists of the ticket, and the other forms of their words
LIMITS = (
    "no sí si ni sin solo sólo solamente únicamente nunca jamás tampoco nada nadie ningún ninguna "
    "excepto salvo menos libre libres apto apta aptos prohibido prohibida evitar evita ❌ ✅ 🚫"
).split()
WRAPPED = (
    "con de del a al en por para y e o u que el la los las un una su sus tu tus hasta desde entre "
    "muy es son se lo"
).split()
THINGS = "abrimos cobramos hoy lunes pan café gluten leche domicilio 3 2x1 gratis torta huevo más"
CASES = [str.lower, str.upper, str.capitalize]


def _readings(typed: str, kind: str = "cliente") -> list[Reading]:
    """An idea, the scene of a photo and a product's description, as both models label them."""
    found = []
    for units in (units_of([typed], ""), units_of([typed], "", scene=True), units_of([], typed)):
        labels = [a_label(kind, unit.text) for unit in units]
        found.append(read_units(units, [labels], labels))
    return found


# -- what is joined --------------------------------------------------------------------------


@pytest.mark.parametrize("word", WRAPPED)
@pytest.mark.parametrize("case", CASES)
def test_a_line_that_ends_no_sentence_goes_on(word: str, case: Any) -> None:
    assert sentences_in(f"Pan {case(word)}\nhoy") == [f"Pan {case(word)} hoy"]
    # only whole words: «xxde» does not end in «de»
    assert sentences_in(f"Pan xx{word}\nhoy") == [f"Pan xx{word}, hoy"]


@pytest.mark.parametrize(
    ("typed", "said"),
    [
        ("una linterna\nrepelente", "una linterna, repelente"),
        ("Café de\nNariño", "Café de Nariño"),
        ("Es para él\ngratis hoy", "Es para él, gratis hoy"),
        ("Café y mucho más\nAbrimos a las 8", "Café y mucho más, Abrimos a las 8"),
        ("Lleva:\npan,\ncafé;\nleche", "Lleva: pan, café; leche"),
        ("Combo\n\nPan\n- Café", "Combo, Pan, Café"),
        ("Una sorpresa…\nven hoy", "Una sorpresa… ven hoy"),
        # a mark parts the blocks, and in none of these there is a break beside the word
        ("Nota:\nno apto para niños", "Nota: no apto para niños"),
        ("No contiene:\n- gluten\n- lactosa", "No contiene: gluten, lactosa"),
    ],
)
def test_any_other_block_is_joined(typed: str, said: str) -> None:
    assert sentences_in(typed) == [said]
    assert says_whole(typed, [said]) and says_whole(said, [typed])


def test_a_closing_mark_ends_the_block() -> None:
    assert sentences_in("No contiene gluten.\nLeche entera\ny huevo") == [
        "No contiene gluten.",
        "Leche entera, y huevo",
    ]


# -- what is not ------------------------------------------------------------------------------

DOUBTS = [
    "gluten no\ncontiene leche",
    "gluten no\nmaní sí\nleche no\nhuevo sí",
    "No contiene gluten\nLeche entera, huevo y maní",
    "café solo\ncafé con leche",
    "Hoy no\nabrimos",
    "No\nMañana sí",
    "Hoy no...\nabrimos",
    "Sin azúcar,\nleche entera",
    "Sin azúcar\n\nleche entera",
    "Pan\nleche\nno gluten",
    "- Pan sin gluten\n- Leche entera",
    "Gluten ❌\nLeche",
    "✅ Gluten\nLeche",
    "Nota:\nno apto para niños\nmenores de 3 años",
    # only the items of a list say how far a heading reaches
    "No contiene:\ngluten\nLeche entera",
    "No contiene:\n- gluten\nLeche entera",
]


@pytest.mark.parametrize("typed", DOUBTS)
@pytest.mark.parametrize("kind", KINDS)
def test_a_block_that_denies_or_limits_is_never_joined(typed: str, kind: str) -> None:
    [said] = sentences_in(typed)
    assert "\n" in said and sentences_in(said) == [said]  # it is read again the same
    idea, scene, saved = _readings(typed, kind)
    for reading in (idea, scene):
        assert list(reading.unsaid(["Un rato para ti"]).values()) == [(said,)]
    told = [*saved.product_warnings_missing([]), *saved.of_the_product_in_doubt([])]
    assert told == [said]
    for reading in (idea, scene, saved):
        [group] = reading.groups
        assert not group.tells and not group.says and not group.subject
        assert not reading.said(typed=True, copies=True) + reading.said(typed=False, copies=True)
        assert reading.to_copy([]) == [] and reading.subjects() == []
    assert not saved.can_print_the_description()


@pytest.mark.parametrize("part", ["<br>", "<BR/>", "</p><p>", " | "])
def test_what_the_drawing_drops_parts_as_a_line_does(part: str) -> None:
    assert sentences_in(f"No contiene gluten{part}Leche entera") == [
        "No contiene gluten\nLeche entera"
    ]
    assert sentences_in(f"Pan{part}Café") == ["Pan, Café"]


@pytest.mark.parametrize(
    "fix", ["Gluten no, contiene leche", "Gluten no contiene leche", "Gluten: no. Contiene leche"]
)
def test_the_owner_writes_it_on_one_line_and_the_notice_goes(fix: str) -> None:
    assert says_whole(DOUBTS[0], [f"Hola. {fix}."])
    assert not says_whole(DOUBTS[0], ["Contiene leche"])


def test_the_piece_leaves_it_out_and_quotes_it(monkeypatch) -> None:
    text = f"La madera dura años.\n{DOUBTS[4]}"
    scene = idea_scene(monkeypatch, text, lambda _text, _who: a_label(), answers=2)
    outcome = scene.make()
    assert _missed(outcome) is None, outcome.media[0].params
    drawn = json.dumps(scene.still.requests[0].content, ensure_ascii=False)
    assert "abrimos" not in drawn
    left = [one["text"] for one in outcome.media[0].params["layer_left_out"]]
    assert DOUBTS[4] in left


@pytest.mark.parametrize(
    ("text", "kind"),
    [("Tampoco\ndejes la madera al sol.", "advertencia"), ("Hoy no\nabrimos", "cliente")],
)
def test_a_warning_or_all_that_they_typed_leaves_the_piece_to_today_s_design(
    monkeypatch, text: str, kind: str
) -> None:
    label = a_label(kind, "la madera" if kind == "advertencia" else "")
    scene = idea_scene(monkeypatch, text, lambda _text, _who: label, answers=2)
    outcome = scene.make()
    assert _missed(outcome) == style_run.SENTENCE_IN_LINES
    assert len(scene.claude.client.requests) == 1 and scene.still.requests == []


def test_the_models_read_it_as_one_sentence() -> None:
    request, piece = _idea(DOUBTS[1], "Un rato|para ti")
    seen: list[str] = []

    def label(text: str, _who: str) -> dict[str, Any]:
        seen.append(text)
        return a_label()

    _run(replace(request, scene_words=True), piece, piece, labels=label)
    assert set(seen) == {DOUBTS[1]}


def test_the_product_s_description_is_told_too() -> None:
    request, piece = _idea("Un café para la tarde.", "Un rato|para ti")
    request = replace(request, product_description=f"Pan fresco.\n{DOUBTS[2]}")
    result, _client = _run(request, piece, piece, labels=lambda _text, _who: a_label())
    assert "Leche" not in json.dumps(result.content, ensure_ascii=False)
    assert product_doubts_left_out(request, result.content, result.labels) == [DOUBTS[2]]


@pytest.mark.parametrize("kind", ["cliente", "advertencia"])
def test_the_piece_of_a_product_keeps_its_style_and_the_owner_reads_it(monkeypatch, kind) -> None:
    scene = Scene(monkeypatch, context=Context(_style(library_version=3)))
    scene.context.description = f"Asiento ancho.\n{DOUBTS[2]}"
    scene.claude.client.labels = lambda text, _who: a_label(kind if "Leche" in text else "cliente")
    [image] = scene.make().media
    assert "Leche" not in json.dumps(image.layer.spec["content"], ensure_ascii=False)
    [left] = image.params["layer_left_out"]
    assert left["product"] and left["text"] == DOUBTS[2]


# -- anywhere -----------------------------------------------------------------------------------


def _blocks(seed: int, limited: bool) -> Any:
    """Random words with their breaks, in ideas and descriptions."""
    chance = random.Random(seed)
    for _ in range(3000):
        pool = [*THINGS.split(), *WRAPPED]
        words = [chance.choice(pool) for _ in range(chance.randint(2, 8))]
        if limited:
            for at in chance.sample(range(len(words)), chance.randint(1, 2)):
                words[at] = chance.choice(LIMITS)
        words = [chance.choice(CASES)(word) for word in words]
        breaks = set(chance.sample(range(1, len(words)), chance.randint(1, min(3, len(words) - 1))))
        line = chance.choice(["\n", "\r\n", "\n\n", "\n- ", ",\n", "<br>"])
        typed = words[0]
        for i, word in enumerate(words[1:], 1):
            typed += (line if i in breaks else " ") + word
        yield typed, words


def test_a_block_with_one_of_those_words_and_a_break_is_never_printed() -> None:
    for typed, words in _blocks(7, limited=True):
        [said] = sentences_in(typed)
        assert "\n" in said and [w.strip(",") for w in said.split()] == words, typed
        idea, scene, saved = _readings(typed)
        for reading in (idea, scene, saved):
            assert not any(g.tells or g.says or g.subject for g in reading.groups), typed
        assert list(idea.unsaid([]).values()) == list(scene.unsaid([]).values()) == [(said,)]
        assert saved.of_the_product_in_doubt([]) == [said]
        assert not saved.can_print_the_description()


def test_without_them_the_words_and_their_order_never_change() -> None:
    for typed, words in _blocks(11, limited=False):
        [said] = sentences_in(typed)
        assert "\n" not in said and [w.strip(",") for w in said.split()] == words, typed
        assert sentences_in(said) == [said]
        for reading in _readings(typed):
            assert [g.parts for g in reading.groups if g.tells] == [(said,)]
