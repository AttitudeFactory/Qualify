"""Of an order to us, the style never prints only the part that is for the customer (m-25042550):
the thing that it is said of may be in the rest. The piece is today's, that reads all of it."""

from __future__ import annotations

from typing import Any

import pytest

from qualify_api.creative.image_pipeline import style_run
from qualify_api.creative.image_pipeline.style_notices import (
    FACT_IN_SCENE_TEXT,
    fallback_text,
    left_out_notices,
)
from qualify_api.creative.image_pipeline.style_units import CUT_FROM_AN_ORDER

from .test_image_style_run import (  # noqa: F401 - `on` and `no_generation` are autouse
    _generic,
    _missed,
    idea_scene,
    no_generation,
    on,
)
from .test_style_layer import _run, a_label
from .test_style_units import _idea

LAMPS = "Una foto de los faroles de vidrio y cuenta que "
DEAL = "los jueves llevas 3 y pagas 2"


def _order(asked: str, others: dict[str, str] | None = None) -> Any:
    def label(text: str, _who: str) -> dict[str, Any]:
        kind = next((k for said, k in (others or {}).items() if text.startswith(said)), "")
        return a_label(kind) if kind else a_label("app", asked)

    return label


def _written(topic: str, asked: str, title: str, others: dict[str, str] | None = None) -> Any:
    request, piece = _idea(topic, title, "")
    return _run(request, piece, piece, labels=_order(asked, others))


@pytest.mark.parametrize(
    ("before", "asked"),
    [
        (LAMPS, DEAL),
        (LAMPS, "el envío va gratis"),
        (LAMPS, "no se pueden mojar"),
        ("Muéstrame los faroles en el patio, y que diga que ", DEAL),
        ("Pon los faroles encendidos y escribe ", "20% de descuento hasta el domingo"),
        ("Los faroles sobre una mesa larga. Haz la foto de noche y avisa que ", DEAL),
    ],
)
def test_a_part_of_an_order_is_never_printed_alone(before: str, asked: str) -> None:
    result, client = _written(before + asked, asked, "Los jueves|llevas 3 y pagas 2")
    assert result.recipe is None and result.fallback_reason == CUT_FROM_AN_ORDER
    assert len(client.requests) == 1  # it is known from the first answer


@pytest.mark.parametrize(
    "before",
    [
        "Que se lea ",
        "Que diga: ",
        "Pon: ",
        "Poné ",
        "Pónle a la imagen ",
        "Escribe en la foto: ",
        "El título debe ser ",
        "Quiero una imagen que diga que ",
        "Hazme una publicación con el texto ",
        "Avisa a mis clientes que ",
        "Cuéntale a la gente que ",
    ],
)
def test_an_order_that_only_asks_to_write_keeps_the_style(before: str) -> None:
    result, _client = _written(f"{before}{DEAL}", DEAL, "Los jueves|llevas 3 y pagas 2")
    assert result.recipe == "idea", result.fallback_reason
    assert "llevas 3 y pagas 2" in str(result.content)


def test_what_says_nothing_to_a_customer_keeps_the_style() -> None:
    result, _client = _written("Que salga un farol encima de una silla", "un farol", "Un farol|")
    assert result.recipe == "idea", result.fallback_reason


def test_two_sentences_are_not_one() -> None:
    """The order to write is whole, and the one about the photo is another."""
    topic = f"Los faroles sobre una mesa. Que diga: {DEAL}"
    others = {"Los faroles": "escena"}
    result, _client = _written(topic, DEAL, "Los jueves|llevas 3 y pagas 2", others)
    assert result.recipe == "idea", result.fallback_reason


def test_with_something_private_today_s_writer_never_reads_it() -> None:
    note = "El vidriero nos cobró de más"
    result, _client = _written(
        f"{LAMPS}{DEAL}. {note}", DEAL, "Los jueves|llevas 3 y pagas 2", {note: "privado"}
    )
    assert result.recipe == "idea" and "vidriero" not in str(result.content)


def test_the_owner_reads_why_and_what_to_do(monkeypatch) -> None:
    outcome = idea_scene(monkeypatch, LAMPS + DEAL, _order(DEAL), answers=2, idea__kicker="").make()
    assert outcome.failure is None and _generic(outcome)
    assert _missed(outcome) == style_run.FACT_IN_SCENE  # and never «try again»: it ends the same
    assert fallback_text(outcome.media[0].params) == FACT_IN_SCENE_TEXT
    assert left_out_notices(outcome.media) == ()
