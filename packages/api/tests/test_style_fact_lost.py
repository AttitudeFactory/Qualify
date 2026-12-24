"""A piece whose only words for the customer are in the sentence of a scene, and cannot be printed
apart, is today's (m-25042550): the style alone is not worth an image that says nothing. The owner
is told what was left out, and pays for one creation. A warning that is lost keeps the style."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

import pytest

from qualify_api.creative.creations import PostgresCreationsLedger
from qualify_api.creative.image_pipeline import style_run
from qualify_api.creative.image_pipeline.style_layer import (
    OwnerWords,
    still_stands,
    warnings_unsaid,
)
from qualify_api.creative.image_pipeline.style_notices import (
    FACT_IN_SCENE_TEXT,
    FACT_NOT_HERE_TEXT,
    LEFT_OUT_PARAM,
    fallback_text,
    left_out_notices,
    style_notice,
)

from .test_image_style_run import (  # noqa: F401 - `on` and `no_generation` are autouse
    Context,
    JsonCheckpoints,
    _claude_usd,
    _costs,
    _generic,
    _missed,
    idea_scene,
    no_generation,
    on,
)
from .test_style_layer import PRODUCT, _run, _style, a_label
from .test_style_units import _idea

#: the scene has a figure and what it is with: what it limits is not known
LINEN = (
    "Una mesa con manteles de lino y dos velas encendidas, y los lunes la segunda copa va por la "
    "casa"
)
CLOSED = [LINEN, "Una torta, solo hoy", "Una torta, tenemos una", "Una torta, hay para todos"]


def _labels(kind: str = "cliente", others: dict[str, str] | None = None) -> Any:
    def label(text: str, _who: str) -> dict[str, Any]:
        if text in (others or {}):
            return a_label((others or {})[text])
        scene = text.startswith(("Una ", "Un "))
        return a_label("escena", " ".join(text.split()[:2])) if scene else a_label(kind)

    return label


@pytest.mark.parametrize("text", CLOSED)
def test_with_nothing_left_for_the_customer_it_is_today_s_design(monkeypatch, text: str) -> None:
    scene = idea_scene(monkeypatch, text, _labels(), answers=2, idea__kicker="")
    outcome = scene.make()
    assert outcome.failure is None and _generic(outcome)
    assert _missed(outcome) == style_run.FACT_IN_SCENE
    params = outcome.media[0].params
    assert fallback_text(params) == FACT_NOT_HERE_TEXT
    [note] = left_out_notices(outcome.media)  # and what the image does not say, as always
    assert text.split(", ")[-1].removeprefix("y ") in note
    # it is known from the first answer: no other is asked for, and nothing is drawn
    assert len(scene.claude.client.requests) == 1 and scene.still.requests == []


_TABLE = {"linea_1": "Una mesa", "linea_2": ""}
OFFER = "los lunes la segunda copa va por la casa"


def test_the_notice_says_that_it_is_not_here_only_when_it_is_not(monkeypatch) -> None:
    """Two notices: one says why the style is not there, and another quotes what neither the image
    nor the text of the publication says. Once one of them says it whole, only the first is left."""
    start = (
        "Esta publicación salió sin el estilo de tu marca: con ese estilo, la imagen no iba a "
        "decir lo que escribiste para tus clientes"
    )
    alone = (
        f"{start}. Revisa que la publicación lo diga antes de usarla, o crea otra con ese mensaje "
        "en una frase corta, aparte de lo que se ve en la foto."
    )
    beside = (
        f"{start}, y esta tampoco lo dice completo. Puedes crear otra con ese mensaje en una frase "
        "corta, aparte de lo que se ve en la foto."
    )
    assert (FACT_IN_SCENE_TEXT, FACT_NOT_HERE_TEXT) == (alone, beside)
    media = idea_scene(monkeypatch, LINEN, _labels(), answers=2, idea__kicker="").make().media
    code = "brand_style:fact_in_scene"
    for caption in ((), ("Ven a vernos.",), ("Los lunes la segunda copa.",)):  # nor in part
        assert style_notice(media, caption) == (code, beside)
        [quoted] = left_out_notices(media, caption)
        assert "la segunda copa va por la casa" in quoted
    for caption in ((LINEN,), (f"{OFFER[0].upper()}{OFFER[1:]}.",)):
        assert style_notice(media, caption) == (code, alone)
        assert left_out_notices(media, caption) == ()


def test_when_today_s_image_says_it_the_notice_is_alone(monkeypatch) -> None:
    printed = f"{OFFER[0].upper()}{OFFER[1:]}"
    words = OwnerWords(owner_words=(LINEN,), scene_words=True)
    request, piece = _idea(LINEN, "Una mesa|", "")
    result, _client = _run(replace(request, scene_words=True), piece, labels=_labels())
    params = style_run.StyleFallback(style_run.FACT_IN_SCENE).params()
    for said, text in ((printed, FACT_IN_SCENE_TEXT), ("La segunda copa", FACT_NOT_HERE_TEXT)):
        left = warnings_unsaid(words, [result.labels], [said])
        assert fallback_text({**params, LEFT_OUT_PARAM: left}) == text
        assert bool(left) is (text == FACT_NOT_HERE_TEXT)


@pytest.mark.parametrize(
    "text",
    [
        "Un frasco de miel en la mesa, no apto para bebés",
        "Un frasco de miel en la mesa, no apto para bebés, solo hoy",  # and something else
        "Un frasco de miel en la mesa, solo hoy, no apto para bebés",
        # in a sentence of its own
        "Un frasco de miel en la mesa, no apto para bebés. Una torta en la mesa, solo hoy",
        # with a long fact before it
        f"Un frasco de miel en la mesa, sin {'azúcar en la mezcla ni ' * 8}huevo, no apto para "
        "bebés",
    ],
)
def test_a_lost_warning_keeps_the_style(monkeypatch, text: str) -> None:
    """Today's design printed half warnings in the exam: here it is left out whole and told."""

    def label(clause: str, _who: str) -> dict[str, Any]:
        if clause.startswith("Un"):
            return a_label("escena", " ".join(clause.split()[:2]))
        return a_label("advertencia" if "bebés" in clause else "cliente")

    title = {"linea_1": "Un frasco", "linea_2": ""}
    scene = idea_scene(monkeypatch, text, label, answers=2, idea__title=title, idea__kicker="")
    outcome = scene.make()
    assert _missed(outcome) is None, outcome.media[0].params
    drawn = str(scene.still.requests[0].content)
    assert "bebés" not in drawn and "hoy" not in drawn and "huevo" not in drawn
    assert "no apto para bebés" in " ".join(left_out_notices(outcome.media))


@pytest.mark.parametrize(("times", "opens"), [(1, True), (8, False), (12, False)])
def test_a_warning_too_long_for_its_place_keeps_the_style(times: int, opens: bool) -> None:
    """Under the name of its thing only when it is whole there; else its sentence is closed."""
    long = f"para usar sin {'telas ni papeles ni ' * times}bombillos"
    text = f"Una lámpara de papel en la mesa, {long}"
    request, piece = _idea(text, "Una lámpara|", "")
    request = replace(request, scene_words=True)

    def label(clause: str, _who: str) -> dict[str, Any]:
        scene = clause.startswith("Una ")
        return a_label("escena", "Una lámpara de papel") if scene else a_label("advertencia")

    result, _client = _run(request, piece, piece, labels=label)
    assert result.recipe == "idea", result.fallback_reason
    assert (long[1:] in str(result.content)) is opens
    # and a fact that is not printed does not change the title that the model wrote
    title = result.content["idea"]["title"].replace("|", " ").strip()
    assert title == ("Lámpara de papel" if opens else "Una lámpara")
    assert result.owner_left_out == ([] if opens else [text])
    kept = (result.recipe, result.written, result.phrases)
    assert still_stands(request, *kept, result.labels)  # it is read the same when it is drawn


def test_it_is_one_creation_and_one_budget(monkeypatch) -> None:
    """The owner's creation is charged by the service, once for a draft and its version, before the
    piece is made: the change of design is inside it and touches no account. What the style spent is
    in the meter of the piece, that today's texts go on from, and a retry pays for nothing again."""

    def never(*_args: Any, **_more: Any) -> None:
        raise AssertionError("the fallback charged the owner")

    for name in ("charge", "charge_many", "charge_videos", "charge_videos_many"):
        monkeypatch.setattr(PostgresCreationsLedger, name, never)
    rows = JsonCheckpoints()
    scene = idea_scene(monkeypatch, LINEN, _labels(), answers=2, idea__kicker="")
    outcome = scene.in_queue(rows)
    assert _missed(outcome) == style_run.FACT_IN_SCENE and len(outcome.media) == 1
    assert len(scene.vendor.requests) == 1  # over the same photo
    spent = _claude_usd(outcome)
    assert scene.layer.budgets[0].spent_usd == spent > 0
    assert spent <= style_run.STYLE_BUDGET_USD
    again = scene.in_queue(rows)
    assert _missed(again) == style_run.FACT_IN_SCENE and _costs(again) == _costs(outcome)
    assert len(scene.claude.client.requests) == len(scene.vendor.requests) == 1
    assert len(scene.layer.requests) == 1


def test_another_version_of_a_styled_piece_keeps_the_style(monkeypatch) -> None:
    styled = Context(_style(library_version=3), shows=True)
    scene = idea_scene(
        monkeypatch, LINEN, _labels(), context=styled, idea__title=_TABLE, idea__kicker=""
    )
    again = scene.make(revision=2)
    assert again.failure is None and _missed(again) is None, again.media[0].params
    assert scene.still.requests[0].content["idea"]["title"].startswith("Una mesa")
    [note] = left_out_notices(again.media)
    assert OFFER in note


OPEN = "Abrimos los domingos."


@pytest.mark.parametrize(
    ("rest", "kind"),
    [
        (OPEN, "cliente"),  # the piece has something of theirs
        ("Todavía le debemos la harina a Pedro.", "privado"),  # today's design would read it
    ],
)
def test_it_keeps_the_style_in_any_other_case(rest: str, kind: str) -> None:
    request, piece = _idea(f"{LINEN}. {rest}", "Una mesa|", rest if kind == "cliente" else "")
    labels = _labels(others={rest: kind})
    result, _client = _run(replace(request, scene_words=True), piece, piece, labels=labels)
    assert result.recipe == "idea", result.fallback_reason
    printed = str(result.content)
    assert "copa" not in printed and "harina" not in printed
    assert LINEN in result.owner_left_out[0]


def test_a_scene_with_nothing_for_the_customer_keeps_the_style() -> None:
    text = "Una mesa con manteles de lino, dos velas encendidas"
    request, piece = _idea(text, "Una mesa|", "")
    labels = _labels("escena")
    result, _client = _run(replace(request, scene_words=True), piece, labels=labels)
    assert result.recipe == "idea", result.fallback_reason


def test_a_fact_beside_its_thing_that_fits_nowhere_is_not_lost() -> None:
    long = f"sin leche ni {'azúcar en la masa ni ' * 12}huevo"
    request, piece = _idea(f"Un pan redondo en la mesa, {long}", "Un pan|", "")
    labels = lambda text, _who: (  # noqa: E731
        a_label("escena", "Un pan redondo") if text.startswith("Un pan") else a_label()
    )
    result, client = _run(replace(request, scene_words=True), piece, piece, labels=labels)
    assert result.recipe is None and not result.written, result.content
    assert result.fallback_reason in style_run._LEFT_FOR_GOOD
    assert len(client.requests) == 1


def test_a_fact_with_no_room_in_the_drawing_is_today_s_design_too(monkeypatch) -> None:
    def narrow(document: Any, recipe: str, content: dict[str, Any]) -> list[str]:
        long = "text" in content["idea"]
        return ["idea.text has 40 characters > 20"] if long else []

    monkeypatch.setattr(style_run, "content_problems", narrow)
    text = "Un pan redondo en la mesa, sin huevo"
    outcome = idea_scene(monkeypatch, text, _labels(), answers=2, idea__kicker="").make()
    assert _generic(outcome) and _missed(outcome) == style_run.FACT_IN_SCENE


DEBT = "Todavía le debemos la harina a Pedro."


@pytest.mark.parametrize("private_one", ["writer", "reader"])
@pytest.mark.parametrize("other", ["cliente", "consejo", "advertencia"])
def test_private_for_either_model_never_reaches_today_s_writer(
    monkeypatch, private_one: str, other: str
) -> None:
    """One model says «privado» and the other something for the customer: today's design would
    read it, so the style is kept, and the sentence is left out and quoted."""

    def label(clause: str, who: str) -> dict[str, Any]:
        if "Pedro" in clause:
            return a_label("privado" if who == private_one else other)
        return _labels()(clause, who)

    scene = idea_scene(
        monkeypatch, f"{LINEN}. {DEBT}", label, answers=2, idea__kicker="", idea__title=_TABLE
    )
    outcome = scene.make()
    assert _missed(outcome) is None, outcome.media[0].params
    assert scene.layer.requests == []
    assert "harina" not in str(scene.still.requests[0].content)
    if other == "advertencia":  # it goes in the first notice, on its own
        assert DEBT.rstrip(".") in left_out_notices(outcome.media)[0]


@pytest.mark.parametrize("private_one", ["writer", "reader"])
def test_private_or_warning_keeps_the_style_without_a_scene(private_one: str) -> None:
    """A product gives the title: nothing of a scene is needed."""
    request, piece = _idea(DEBT, "Torta de la casa|", "")
    request = replace(
        request,
        base=replace(request.base, products=(replace(PRODUCT, name="Torta de la casa"),)),
    )

    def label(_clause: str, who: str) -> dict[str, Any]:
        return a_label("privado" if who == private_one else "advertencia")

    result, _client = _run(request, piece, piece, labels=label)
    assert result.recipe == "idea", result.fallback_reason
    assert "harina" not in str(result.content)
    assert result.owner_left_out == [DEBT]


def test_with_no_theme_nor_product_it_is_told_as_before(monkeypatch) -> None:
    """Private for one model, a warning for the other, and nothing to title the piece with: today's
    design, as before."""

    def label(_clause: str, who: str) -> dict[str, Any]:
        return a_label("advertencia" if who == "writer" else "privado")

    outcome = idea_scene(monkeypatch, DEBT, label, answers=2, idea__kicker="").make()
    assert _generic(outcome) and _missed(outcome) == style_run.TEXTS_REFUSED


def test_a_warning_for_both_models_is_printed_as_before(monkeypatch) -> None:
    labels = lambda _clause, _who: a_label("advertencia")  # noqa: E731
    scene = idea_scene(monkeypatch, DEBT, labels, idea__kicker="")
    outcome = scene.make()
    assert _missed(outcome) is None, outcome.media[0].params
    assert DEBT in str(scene.still.requests[0].content)


@pytest.mark.parametrize(
    "fact",
    ["con trazas de maní", "contiene lactosa", "no apto para bebés", "fuera del alcance de niños"],
)
def test_allergen_or_safety_words_keep_the_style_whatever_their_label(
    monkeypatch, fact: str
) -> None:
    text = f"Una mesa con manteles de lino y dos velas, {fact}"
    scene = idea_scene(monkeypatch, text, _labels(), answers=2, idea__title=_TABLE, idea__kicker="")
    outcome = scene.make()
    assert _missed(outcome) is None, outcome.media[0].params
    assert fact in " ".join(left_out_notices(outcome.media))
