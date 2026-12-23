"""A piece whose only words for the customer are in the sentence of a scene, and cannot be printed
apart, is today's (m-25042550): the style alone is not worth an image that says nothing. The owner
is told what was left out, and pays for one creation."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

import pytest

from qualify_api.creative.creations import PostgresCreationsLedger
from qualify_api.creative.image_pipeline import style_run
from qualify_api.creative.image_pipeline.style_notices import (
    FACT_IN_SCENE_TEXT,
    WARNING_IN_SCENE_TEXT,
    fallback_text,
    kept_cause,
    kept_reason,
    kept_step,
    left_out_notices,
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
from .test_style_layer import _run, _style, a_label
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
    assert fallback_text(params) == FACT_IN_SCENE_TEXT
    [note] = left_out_notices(outcome.media)  # and what the image does not say, as always
    assert text.split(", ")[-1].removeprefix("y ") in note
    # it is known from the first answer: no other is asked for, and nothing is drawn
    assert len(scene.claude.client.requests) == 1 and scene.still.requests == []


def test_with_a_warning_its_own_reason_is_told(monkeypatch) -> None:
    scene = idea_scene(monkeypatch, "Una torta, tiene maní", _labels("advertencia"), answers=2)
    outcome = scene.make()
    assert _generic(outcome) and _missed(outcome) == style_run.WARNING_IN_SCENE
    params = {k: v for k, v in outcome.media[0].params.items() if k != "layer_left_out"}
    assert fallback_text(params) == WARNING_IN_SCENE_TEXT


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


def test_a_styled_piece_stays_when_its_new_version_would_say_nothing(monkeypatch) -> None:
    styled = Context(_style(library_version=3), shows=True)
    scene = idea_scene(monkeypatch, LINEN, _labels(), context=styled, answers=2)
    kept = scene.make(revision=2)
    assert kept.media == () and kept.cause == "brand_style:fact_in_scene"
    assert kept_step(kept_cause(style_run.FACT_IN_SCENE, "")) == "Puedes seguir con ella."
    reason = kept_reason(style_run.FACT_IN_SCENE, "")
    assert reason == "con ese diseño la imagen no decía lo que escribiste para tus clientes"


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
