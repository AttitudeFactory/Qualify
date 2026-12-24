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
    warnings_unsaid,
)
from qualify_api.creative.image_pipeline.style_notices import (
    FACT_IN_SCENE_TEXT,
    FACT_NOT_HERE_TEXT,
    LEFT_OUT_PARAM,
    STYLE_FALLBACK_PARAM,
    before_the_review,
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


def test_the_quote_does_not_ask_again_who_it_is_for(monkeypatch) -> None:
    """The notice beside it already took it as a message for their customers."""
    media = idea_scene(monkeypatch, LINEN, _labels(), answers=2, idea__kicker="").make().media
    assert "para tus clientes" in style_notice(media)[1]
    [quoted] = left_out_notices(media)
    step = "al texto de la publicación con «Editar texto»."
    # and the scene is not for the publication's text
    part = "agrega la parte para tus clientes"
    assert quoted.endswith(f"». A{part[1:]} {step}") and "Si es para" not in quoted
    crear = before_the_review(quoted, "Revisar", "Otra versión", "Pedir", "Pendientes")
    assert crear.endswith(f"». Toca «Revisar» y {part} {step}")
    # with any other reason nobody said it, and it asks as before
    params = {**media[0].params, STYLE_FALLBACK_PARAM: {"code": "no_recipe", "detail": ""}}
    [asked] = left_out_notices([replace(media[0], params=params)])
    assert asked.endswith(f"». Si es para tus clientes, agrégalo {step}")


@pytest.mark.parametrize(("more", "others"), [("", False), (" Abrimos los domingos.", True)])
def test_a_lost_warning_says_that_others_went_only_when_they_did(
    monkeypatch, more: str, others: bool
) -> None:
    """A text of ours that went with it is not one of their sentences."""
    text = f"Un frasco de miel en la mesa, no apto para bebés.{more}"
    honey = {"linea_1": "Un frasco de miel", "linea_2": ""}

    def label(clause: str, _who: str) -> dict[str, Any]:
        if clause.startswith("Un "):
            return a_label("escena", "Un frasco de miel")
        return a_label("cliente" if "domingos" in clause else "advertencia")

    scene = idea_scene(
        monkeypatch, text, label, answers=3, idea__title=honey, idea__text="Ideal para tu bebé"
    )
    outcome = scene.make()
    assert _missed(outcome) is None, outcome.media[0].params
    first = left_out_notices(outcome.media)[0]
    assert "no apto para bebés" in first
    assert ("Por eso quitamos otras frases." in first) is others, first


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


def test_a_new_version_comes_out_when_its_style_cannot_be_read(monkeypatch) -> None:
    class Unreadable(Context):
        def shows_style(self, *_args: Any) -> bool:
            raise RuntimeError("the database is away")

    context = Unreadable(_style(library_version=3))
    scene = idea_scene(
        monkeypatch, LINEN, _labels(), context=context, idea__title=_TABLE, idea__kicker=""
    )
    again = scene.make(revision=2)
    assert again.failure is None and _missed(again) is None, again.failure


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
    [
        "con trazas de maní",
        "contiene lactosa",
        "no contiene maní",
        "no apto para bebés",
        "no es apta para celíacos",
        "no son aptas para niños",
        "no se recomienda en el embarazo",
        "no se debe ingerir",
        "cuidado con la llama",
        "es inflamable",
        "fuera del alcance de niños",
        "contiene 5 % de alcohol",
        "contiene 30 mg de cafeína",
        "contiene 3 nueces",
        "contiene el 5,5% de alcohol",
        "no contiene azúcar ni gluten",
    ],
)
def test_allergen_or_safety_words_keep_the_style_whatever_their_label(
    monkeypatch, fact: str
) -> None:
    text = f"Una mesa con manteles de lino y dos velas, {fact}"
    scene = idea_scene(monkeypatch, text, _labels(), answers=2, idea__title=_TABLE, idea__kicker="")
    outcome = scene.make()
    assert _missed(outcome) is None, outcome.media[0].params
    assert fact in " ".join(left_out_notices(outcome.media))


@pytest.mark.parametrize("fact", ["no contiene azúcar", "contiene 6 galletas", "contienen 2 velas"])
def test_what_only_counts_or_has_no_sugar_is_no_caution(monkeypatch, fact: str) -> None:
    text = f"Una mesa con manteles de lino y dos velas, {fact}"
    scene = idea_scene(monkeypatch, text, _labels(), answers=2, idea__title=_TABLE, idea__kicker="")
    assert _missed(scene.make()) == style_run.FACT_IN_SCENE


def test_a_warning_joined_to_a_private_one_gives_no_false_reason(monkeypatch) -> None:
    text = "Una mesa con dos velas. No apta para celíacos. Ojo que la batidora toca maní."

    def label(clause: str, who: str) -> dict[str, Any]:
        if clause.startswith("Una"):
            return a_label("escena", "Una mesa")
        if "batidora" in clause:
            return a_label("privado" if who == "writer" else "advertencia", depende=True)
        return a_label("advertencia")

    scene = idea_scene(monkeypatch, text, label, answers=2, idea__title=_TABLE, idea__kicker="")
    outcome = scene.make()
    assert _missed(outcome) is None, outcome.media[0].params
    said = " ".join(left_out_notices(outcome.media))
    assert "No apta para celíacos" in said and "misma frase" not in said, said
