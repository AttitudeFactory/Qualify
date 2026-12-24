"""A warning that begins with its thing keeps today's design: with the style it is printed whole,
also with what the photo is to show (m-25042550). Every example is invented."""

from __future__ import annotations

from typing import Any

import pytest

from qualify_api.creative.image_pipeline import style_run
from qualify_api.creative.image_pipeline.style_notices import (
    WARNING_WITH_THING_TEXT,
    fallback_text,
    kept_reason,
    left_out_notices,
)
from qualify_api.creative.image_pipeline.style_units import WITH_ITS_THING

from .test_image_style_run import (  # noqa: F401 - `on` and `no_generation` are autouse
    _generic,
    _missed,
    _style,
    idea_scene,
    no_generation,
    on,
)
from .test_style_cut_orders import Before
from .test_style_layer import _run, a_label
from .test_style_units import _idea

GLUE = "Unos tarros de pegante en la repisa que no se dejen al sol"


def _label(thing: str, private: str = "") -> Any:
    def label(text: str, _who: str) -> dict[str, Any]:
        if private and text.startswith(private):
            return a_label("privado")
        return a_label("advertencia", thing)

    return label


def _written(topic: str, thing: str, private: str = "") -> Any:
    request, piece = _idea(topic, "Pegante|", f"{topic}.")
    return _run(request, piece, piece, labels=_label(thing, private))


@pytest.mark.parametrize(
    ("topic", "thing"),
    [
        (GLUE, "tarros de pegante"),
        ("La repisa con los tarros y que no se dejen al sol", "la repisa"),
        ("Pegante en la mesa del taller, no apto para niños", "pegante"),
        # the labels do not tell it from one that only warns
        ("El pegante es inflamable", "pegante"),
    ],
)
def test_it_keeps_today_s_design(topic: str, thing: str) -> None:
    result, client = _written(topic, thing)
    assert result.recipe is None and result.fallback_reason == WITH_ITS_THING
    assert len(client.requests) == 1  # it is known from the first answer


@pytest.mark.parametrize(
    ("topic", "thing"),
    [
        ("No dejes el pegante al sol", "pegante"),
        ("Ojo: el pegante es inflamable", "pegante"),
        ("Mantén el pegante lejos de los niños", "pegante"),
    ],
)
def test_one_that_begins_by_warning_keeps_the_style(topic: str, thing: str) -> None:
    result, _client = _written(topic, thing)
    assert result.recipe == "idea", result.fallback_reason
    assert topic in str(result.content)


def test_with_something_private_today_s_writer_never_reads_it() -> None:
    note = "El proveedor nos cobró de más"
    result, _client = _written(f"{GLUE}. {note}", "tarros de pegante", note)
    assert result.fallback_reason != WITH_ITS_THING and "proveedor" not in str(result.content)


def test_the_owner_reads_why_and_what_to_do(monkeypatch) -> None:
    label = _label("tarros de pegante")
    outcome = idea_scene(monkeypatch, GLUE, label, answers=2, idea__kicker="").make()
    assert outcome.failure is None and _generic(outcome)
    code = style_run.WARNING_WITH_THING
    assert _missed(outcome) == code  # and never «try again»: it ends the same
    params = outcome.media[0].params
    start = "Esta publicación salió sin el estilo de tu marca: no supimos qué parte de tu frase es"
    assert WARNING_WITH_THING_TEXT == (
        f"{start} la advertencia. Revisa que la publicación la diga, o crea otra que empiece por "
        "ella, como «No apto para niños»."
    )
    # beside the box that quotes the warning, it does not ask to check it again
    assert fallback_text(params) == (
        f"{start} la advertencia. Puedes crear otra que empiece por ella, como «No apto para "
        "niños»."
    )
    [note] = left_out_notices(outcome.media)
    assert note == (
        f"No pusimos en la imagen esta advertencia tuya: «{GLUE}». Agrega la parte para tus "
        "clientes al texto de la publicación con «Editar texto»."
    )
    assert kept_reason(code, "") == "no supimos qué parte de tu frase es la advertencia"


def test_another_version_costs_nothing_and_the_one_before_stays(monkeypatch) -> None:
    label = _label("tarros de pegante")
    context = Before(_style(library_version=3), shows=True)
    context.saved = _written(GLUE, "tarros de pegante")[0].labels
    scene = idea_scene(monkeypatch, GLUE, label, context=context, idea__kicker="")
    outcome = scene.make(revision=2)
    assert outcome.media == () and outcome.cause == "brand_style:warning_with_thing"
    assert outcome.usage == () and scene.vendor.requests == [] and scene.claude.requests == []
    # with nothing known before paying, the piece that was paid for is delivered
    context.saved = None
    delivered = scene.make(revision=2)
    assert delivered.failure is None and _missed(delivered) is None
