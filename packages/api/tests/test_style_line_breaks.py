"""What a line break of the owner's is on one line (m-25042550): a comma, a wrapped line, or two
facts that nobody chooses between."""

from __future__ import annotations

import json
import random
from typing import Any

import pytest

from qualify_api.creative.image_pipeline import style_run
from qualify_api.creative.image_pipeline.style_unit_labels import sentences_in, units_of
from qualify_api.creative.image_pipeline.style_units import read_units, says_whole

from .test_image_style_run import (  # noqa: F401 - `on` and `no_generation` are autouse
    _missed,
    idea_scene,
    no_generation,
    on,
)
from .test_style_layer import a_label

#: the closed list of the ticket
WORDS = (
    "no sin ni solo solamente con de del a al en por para y e o u que si el la los las un una su "
    "sus tu tus hasta desde entre más menos muy es son se lo"
).split()
DENIES = {"no", "sin", "ni", "nunca", "tampoco", "jamás", "nadie", "ningún"}


@pytest.mark.parametrize("word", WORDS)
@pytest.mark.parametrize("case", [str.lower, str.upper, str.capitalize])
def test_a_line_that_cannot_end_there_goes_on(word: str, case: Any) -> None:
    assert sentences_in(f"Hoy {case(word)}\nabrimos") == [f"Hoy {case(word)} abrimos"]
    # only whole words: «casino» does not end in «no»
    assert sentences_in(f"Hoy xx{word}\nabrimos") == [f"Hoy xx{word}, abrimos"]


@pytest.mark.parametrize(
    ("typed", "said"),
    [
        ("Hoy no\nabrimos", "Hoy no abrimos"),
        ("HOY NO\nABRIMOS", "HOY NO ABRIMOS"),
        ("Los lunes no\nhay domicilio", "Los lunes no hay domicilio"),
        ("Hoy no\nmañana sí", "Hoy no mañana sí"),
        ("Hoy no\n¡Ven mañana!", "Hoy no, ¡Ven mañana!"),
        ("Crema sin\nazúcar y sin\ngluten", "Crema sin azúcar y sin gluten"),
        ("Todos los días menos\n- lunes\n- martes", "Todos los días menos lunes, martes"),
        ("Café de\nNariño", "Café de Nariño"),
        ("Es para él\ngratis hoy", "Es para él, gratis hoy"),
        ("Hoy sí\nabrimos", "Hoy sí, abrimos"),
        ("Hoy no:\nabrimos mañana", "Hoy no: abrimos mañana"),
        ("No\nMañana sí", "No, Mañana sí"),
        ("NO\nMAÑANA SÍ", "NO, MAÑANA SÍ"),
        ("No cerramos nunca\nVen hoy", "No cerramos nunca, Ven hoy"),
    ],
)
def test_the_lines_that_say_one_thing(typed: str, said: str) -> None:
    assert sentences_in(typed) == [said]
    assert says_whole(typed, [said]) and says_whole(said, [typed])


def test_no_alone_is_an_answer() -> None:
    assert sentences_in("¿Abren hoy?\nNo\nMañana sí") == ["¿Abren hoy?", "No, Mañana sí"]
    assert not says_whole("No\nMañana sí", ["No Mañana sí"])


TWO_FACTS = [
    "Hoy no\nabrimos mañana",
    "Los lunes no\natendemos los martes",
    "Hoy no\nAbrimos",
    "Hoy no\n\nabrimos",
    "Hoy no\n- abrimos",
    "No\nabrimos los lunes",
    "Hoy\nno\nabrimos",
    "Hoy no 😢\nabrimos",
    "Hoy tampoco\nabrimos",
    "Casi nunca\ncerramos",
    "Crema\nsin\ngluten",
    "Café solo\nAbrimos hoy",
    "Lleva uno más\ngratis el domicilio",
]


@pytest.mark.parametrize("typed", TWO_FACTS)
def test_two_readings_with_different_facts_are_not_printed(typed: str) -> None:
    [said] = sentences_in(typed)
    assert "\n" in said and sentences_in(said) == [said]  # it is read again the same
    for units in (units_of([typed], ""), units_of([typed], "", scene=True), units_of([], typed)):
        [unit] = units
        assert unit.closed
        reading = read_units(units, [[a_label()]], [a_label()])
        assert not any(group.tells for group in reading.groups)
    reading = read_units(units_of([typed], ""), [[a_label()]], [a_label()])
    assert list(reading.unsaid(["Un rato para ti"]).values()) == [(said,)]


@pytest.mark.parametrize("fix", ["Hoy no abrimos mañana", "Hoy no, abrimos mañana"])
def test_the_owner_says_which_and_the_notice_goes(fix: str) -> None:
    assert says_whole(TWO_FACTS[0], [f"Hola. {fix}."])
    assert not says_whole(TWO_FACTS[0], ["Hoy abrimos mañana"])


def test_the_piece_leaves_it_out_and_quotes_it(monkeypatch) -> None:
    text = f"La madera dura años.\n{TWO_FACTS[0]}"
    scene = idea_scene(monkeypatch, text, lambda _text, _who: a_label(), answers=2)
    outcome = scene.make()
    assert _missed(outcome) is None, outcome.media[0].params
    drawn = json.dumps(scene.still.requests[0].content, ensure_ascii=False)
    assert "abrimos" not in drawn
    left = [one["text"] for one in outcome.media[0].params["layer_left_out"]]
    assert TWO_FACTS[0] in left


def test_a_warning_with_two_readings_asks_to_check_that_it_is_said(monkeypatch) -> None:
    """The rule of a warning of theirs that cannot go: today's design, and no other call."""
    text = "Tampoco\ndejes la madera al sol."
    label = a_label("advertencia", "la madera")
    scene = idea_scene(monkeypatch, text, lambda _text, _who: label, answers=2)
    outcome = scene.make()
    assert _missed(outcome) == style_run.WARNING_LEFT_OUT
    assert len(scene.claude.client.requests) == 1 and scene.still.requests == []


def test_a_break_anywhere_never_turns_a_fact_around() -> None:
    """Sentences of random words with those of the list, broken in one to three places."""
    chance = random.Random(7)
    things = (
        "abrimos cobramos hoy mañana lunes pan café gluten domicilio 3 2x1 gratis torta".split()
    )
    listed = [*WORDS, "nunca", "tampoco", "jamás", "nadie", "ningún"]
    doubts = 0
    for _ in range(6000):
        words = [chance.choice(listed if chance.random() < 0.45 else things) for _ in range(7)]
        case = chance.choice([str.lower, str.upper])
        words = [case(word) for word in words]
        breaks = sorted(chance.sample(range(1, 7), chance.randint(1, 3)))
        typed = "".join(
            word if i == 0 else ("\n" if i in breaks else " ") + word
            for i, word in enumerate(words)
        )
        [said] = sentences_in(typed)
        assert (
            sentences_in(said) == [said] and says_whole(typed, [said]) and says_whole(said, [typed])
        )
        if "\n" in said:
            doubts += 1
            continue
        assert [w.strip(",") for w in said.split()] == words
        for i, word in enumerate(said.split()):
            if word.endswith(","):
                bare = word.strip(",").lower()
                assert i + 1 in breaks
                assert bare not in DENIES or bare == "no" and "sí" in said.lower(), typed
    assert 100 < doubts < 5000
