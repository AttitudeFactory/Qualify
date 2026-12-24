"""A line break of the owner's on one line (m-25042550): it is « · », whatever the words. When one
of its block denies or limits it is not even printed: the owner reads it as they typed it."""

from __future__ import annotations

import json
import random
from dataclasses import replace
from types import SimpleNamespace
from typing import Any

import pytest

from qualify_api.creative.image_pipeline import style_layer, style_run
from qualify_api.creative.image_pipeline.style_layer import product_doubts_left_out
from qualify_api.creative.image_pipeline.style_notices import fallback_text, left_out_notices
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
    "excepto salvo menos libre libres apto apta aptos prohibido prohibida evitar evita ❌ ✅ 🚫 "
    "cero contraindicado agotada cerrado excluye excluidos carece free 0% ×"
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
    assert sentences_in(f"Pan xx{word}\nhoy") == [f"Pan xx{word} · hoy"]
    # another thing begins in capitals or in figures
    assert sentences_in(f"Pan {case(word)}\nHoy") == [f"Pan {case(word)} · Hoy"]
    assert sentences_in(f"Pan {case(word)}\n12") == [f"Pan {case(word)} · 12"]


@pytest.mark.parametrize(
    ("typed", "said"),
    [
        ("una linterna\nrepelente", "una linterna · repelente"),
        ("Café de\nla casa", "Café de la casa"),
        (
            "Domicilios hasta la una\nAlmuerzos desde las 12",
            "Domicilios hasta la una · Almuerzos desde las 12",
        ),
        ("Talla U\nAzul", "Talla U · Azul"),
        # a line that only parts two things is not printed twice
        ("Pan\n·\nCafé", "Pan · Café"),
        ("Pan\n-\nCafé", "Pan · Café"),
        ("Pan\n•\nCafé", "Pan · Café"),
        ("Pan\n— · —\nCafé\n---", "Pan · Café"),
        ("Es para él\ngratis hoy", "Es para él · gratis hoy"),
        ("Café y mucho más\nAbrimos a las 8", "Café y mucho más · Abrimos a las 8"),
        ("Lleva:\npan,\ncafé;\nleche", "Lleva: pan, café; leche"),
        ("Combo\n\nPan\n- Café", "Combo · Pan · Café"),
        ("Una sorpresa…\nven hoy", "Una sorpresa… ven hoy"),
        ("Pan ·\nCafé -\nLeche", "Pan · Café - Leche"),
        # no list has every word that denies: the dot keeps the things apart
        ("Escaso gluten\nLeche entera, huevo y maní", "Escaso gluten · Leche entera, huevo y maní"),
        ("Combo 2 × 1\nMartes", "Combo 2 × 1 · Martes"),
        # a mark parts the blocks, and in none of these there is a break beside the word
        ("Nota:\nno apto para niños", "Nota: no apto para niños"),
        ("No contiene:\n- gluten\n- lactosa", "No contiene: gluten · lactosa"),
    ],
)
def test_any_other_block_is_joined(typed: str, said: str) -> None:
    assert sentences_in(typed) == [said]
    assert says_whole(typed, [said]) and says_whole(said, [typed])


def test_a_bar_alone_in_its_line_parts_as_the_line_does() -> None:
    assert sentences_in("Pan\n|\nCafé") == ["Pan · Café"]


def test_a_closing_mark_ends_the_block() -> None:
    assert sentences_in("No contiene gluten.\nLeche entera\ny huevo") == [
        "No contiene gluten.",
        "Leche entera · y huevo",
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
    "Cero gluten\nLeche entera, huevo y maní",
    "0% gluten\nLeche entera",
    "× Gluten\nLeche",
    "Contraindicado en embarazo\nAdultos mayores: media dosis",
    "Gluten free\nLeche entera",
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


@pytest.mark.parametrize(
    "part", ["<br>", "<BR/>", "</p><p>", " | ", "\t", "  ", " \t ", "     ", "\u00a0 "]
)
def test_what_the_drawing_drops_parts_as_a_line_does(part: str) -> None:
    assert sentences_in(f"No contiene gluten{part}Leche entera") == [
        "No contiene gluten\nLeche entera"
    ]
    assert sentences_in(f"Pan{part}Café") == ["Pan · Café"]


@pytest.mark.parametrize(
    ("typed", "said"),
    [
        ("  Pan\t", ["Pan"]),
        ("1.  Pan\n2.\tCafé", ["Pan · Café"]),
        ("-  Pan\n•\tCafé", ["Pan · Café"]),
        ("😊  Ven hoy", ["😊 Ven hoy"]),
        ("Vale $  20.000", ["Vale $ 20.000"]),
        ("Pan  $20.000\nCafé  $5.000", ["Pan · $20.000 · Café · $5.000"]),
        ("Pan fresco.  Ven hoy", ["Pan fresco.", "Ven hoy"]),
    ],
)
def test_a_wide_gap_parts_two_things_only_between_them(typed: str, said: list[str]) -> None:
    assert sentences_in(typed) == said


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
    [
        ("Tampoco\ndejes la madera al sol.", "advertencia"),
        ("Hoy no\nabrimos", "cliente"),
        ("Una mesa de madera\nsin flores", "escena"),
        ("Haz algo alegre\nno pongas precios", "app"),
    ],
)
def test_a_warning_or_all_that_they_typed_leaves_the_piece_to_today_s_design(
    monkeypatch, text: str, kind: str
) -> None:
    label = a_label(kind, "la madera" if kind == "advertencia" else "")
    scene = idea_scene(monkeypatch, text, lambda _text, _who: label, answers=2)
    outcome = scene.make()
    assert _missed(outcome) == style_run.SENTENCE_IN_LINES
    # nothing is paid for when all that they typed is in lines
    assert scene.claude.client.requests == [] and scene.still.requests == []
    said = text.removesuffix(".").replace("\n", " / ")
    assert f"tu frase «{said}» está escrita en varios renglones" in fallback_text(
        outcome.media[0].params
    )


def test_the_models_read_it_as_one_sentence() -> None:
    request, piece = _idea(f"La madera dura años.\n{DOUBTS[1]}", "Un rato|para ti")
    seen: list[str] = []

    def label(text: str, _who: str) -> dict[str, Any]:
        seen.append(text)
        return a_label()

    _run(replace(request, scene_words=True), piece, piece, labels=label)
    assert set(seen) == {"La madera dura años.", DOUBTS[1]}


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
        if not any(c.isalnum() for c in words[0]):  # what is after a sign that begins a line
            words[0] += "Pan"
        breaks = set(chance.sample(range(1, len(words)), chance.randint(1, min(3, len(words) - 1))))
        line = chance.choice(["\n", "\r\n", "\n\n", "\n- ", ",\n", "<br>", "\t", "   "])
        typed = words[0]
        for i, word in enumerate(words[1:], 1):
            typed += (line if i in breaks else " ") + word
        yield typed, words


def _spoken(said: str) -> list[str]:
    return [word.strip(",") for word in said.split() if word != "·"]


def test_a_block_with_one_of_those_words_and_a_break_is_never_printed() -> None:
    for typed, words in _blocks(7, limited=True):
        [said] = sentences_in(typed)
        assert "\n" in said and _spoken(said) == words, typed
        idea, scene, saved = _readings(typed)
        for reading in (idea, scene, saved):
            assert not any(g.tells or g.says or g.subject for g in reading.groups), typed
        assert list(idea.unsaid([]).values()) == list(scene.unsaid([]).values()) == [(said,)]
        assert saved.of_the_product_in_doubt([]) == [said]
        assert not saved.can_print_the_description()


def test_without_them_the_words_and_their_order_never_change() -> None:
    for typed, words in _blocks(11, limited=False):
        [said] = sentences_in(typed)
        assert "\n" not in said and _spoken(said) == words, typed
        assert sentences_in(said) == [said]
        for reading in _readings(typed):
            assert [g.parts for g in reading.groups if g.tells] == [(said,)]


#: words that deny and are in no list of ours
UNKNOWN = "escaso carente zero vetado inapto".split()


def _printed_as(lines: list[str]) -> str:
    """The lines in their order, as the rule says, written apart from the module."""
    out = lines[0]
    for before, line in zip(lines, lines[1:], strict=False):
        wrapped = before.split()[-1].casefold() in WRAPPED and line[0].islower()
        goes_on = wrapped or before.endswith((",", "…", "·"))
        out += (" " if goes_on else " · ") + line
    return out


def test_whatever_the_words_the_lines_are_printed_in_order_or_quoted() -> None:
    chance, known = random.Random(29), [w for w in LIMITS if w.isalpha()]
    printed = 0
    for at in range(4000):
        pool = [*THINGS.split(), *WRAPPED, *UNKNOWN, *(known if at % 3 == 0 else ())]
        lines = [
            " ".join(chance.choice(pool) for _ in range(chance.randint(1, 4)))
            + chance.choice(["", "", "", ",", "…", " ·"])
            for _ in range(chance.randint(2, 4))
        ]
        part = chance.choice(["\n", "\r\n", "\n\n", "<br/>", "\t", "  ", " | "])
        typed = part.join(lines)
        [said] = sentences_in(typed)
        idea, scene, saved = _readings(typed)
        if "\n" in said:
            assert said.split("\n") == lines, typed
            assert list(idea.unsaid([]).values()) == list(scene.unsaid([]).values()) == [(said,)]
            assert saved.of_the_product_in_doubt([]) == [said]
        else:
            assert said == _printed_as(lines), typed
            assert idea.groups[0].tells and not idea.unsaid([said]) and says_whole(typed, [said])
            # a comma, a full stop or a space of ours is not what they wrote
            if " · " in said and "," not in typed:
                assert not any(says_whole(typed, [said.replace(" · ", x)]) for x in (", ", " "))
            printed += 1
    assert 2500 < printed < 3900


@pytest.mark.parametrize(
    ("title", "text"),
    [
        ("Pan · Café|para ti", ""),  # parts of two of them
        ("Un rato|para ti", "Leche entera · Abrimos hoy."),  # two sentences of theirs
        ("Un rato|para ti", "Pan de leche, Café · de olla."),  # it was moved
    ],
)
def test_a_model_neither_moves_the_dots_nor_joins_with_them(title: str, text: str) -> None:
    typed = "Pan de leche\nCafé de olla. Leche entera. Abrimos hoy."
    request, piece = _idea(typed, title, text)
    result, _ = _run(request, piece, piece, labels=lambda _text, _who: a_label())
    whole = "Pan de leche · Café de olla."
    printed = json.dumps(result.content, ensure_ascii=False).replace(whole, "")
    assert " · " not in printed  # but in their own, that may be there in the place of the refused
    request, piece = _idea(typed, "Un rato|para ti", whole)
    result, _ = _run(request, piece, piece, labels=lambda _text, _who: a_label())
    assert whole in json.dumps(result.content, ensure_ascii=False)


def test_the_two_lines_of_a_title_keep_the_dot() -> None:
    request, piece = _idea("Pan de leche\nCafé de olla", "Pan de leche|café de olla")
    result, client = _run(request, piece, piece, labels=lambda _text, _who: a_label())
    assert result.content["idea"]["title"] == "Pan de leche ·|Café de olla"
    assert len(client.requests) == 1
    assert next(style_layer._two_lines("Pan de leche · Café", 14)) == "Pan de leche ·|Café"
    assert not any("|·" in way for way in style_layer._two_lines("Pan · Café · Té", 20))


def test_the_title_of_a_scene_keeps_the_dot_too(monkeypatch) -> None:
    text = "Café de la casa\nTostado cada semana. La madera dura años."
    title = {"linea_1": "Café de la casa", "linea_2": "Tostado cada semana"}
    scene = idea_scene(monkeypatch, text, lambda _one, _who: a_label(), idea__title=title)
    scene.make()
    [drawn] = scene.still.requests
    assert drawn.content["idea"]["title"] == "Café de la casa ·|Tostado cada semana"


def test_an_order_in_lines_is_not_asked_for_on_the_image(monkeypatch) -> None:
    text = "La madera dura años.\nHaz algo alegre\nno pongas precios"
    scene = idea_scene(
        monkeypatch, text, lambda one, _who: a_label("app" if "Haz" in one else "cliente")
    )
    outcome = scene.make()
    [left] = [x for x in outcome.media[0].params["layer_left_out"] if "\n" in x["text"]]
    assert left["order"] and left["text"] == "Haz algo alegre\nno pongas precios"
    done = "Revisa que la publicación lo cumpla."
    assert left_out_notices(outcome.media)[0] == (
        "No pusimos en la imagen esta frase tuya: «Haz algo alegre / no pongas precios». La "
        f"leímos como un pedido para nosotros. {done}"
    )
    media = [SimpleNamespace(params={"layer_left_out": [{**left, "maybe": True}]})]
    assert left_out_notices(media) == (  # the image may have its words
        "Leímos esto como un pedido para nosotros: «Haz algo alegre / no pongas precios». " + done,
    )
