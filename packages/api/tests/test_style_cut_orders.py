"""Of an order to us, the style never prints only the part that is for the customer (m-25042550):
the thing that it is said of may be in the rest. The piece is today's, that reads all of it."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from qualify_api.creative.image_pipeline import style_run
from qualify_api.creative.image_pipeline.style_layer import OwnerWords, warnings_unsaid
from qualify_api.creative.image_pipeline.style_notices import (
    FACT_NOT_HERE_TEXT,
    LEFT_OUT_PARAM,
    fallback_text,
    kept_reason,
    kept_step,
    left_out_notices,
)
from qualify_api.creative.image_pipeline.style_units import CUT_FROM_AN_ORDER

from .test_image_style_run import (  # noqa: F401 - `on` and `no_generation` are autouse
    Context,
    _generic,
    _missed,
    _style,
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
        # the photo is of something that is also a word of the orders to write
        ("Una foto de los letreros y di que ", DEAL),
        ("Una foto de los recuerdos y di que ", DEAL),
        ("Una foto de las piezas y di que ", DEAL),
        ("Una imagen del letrero y di que ", DEAL),
        ("Muestra los recuerdos y di que ", DEAL),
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
        "Crea una imagen que diga ",
        "Haz un post que diga ",
        "Publica que ",
        "Texto principal: ",
        "Prepárame un afiche con el texto ",
        "Haz una publicación de ",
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
    assert fallback_text(outcome.media[0].params) == FACT_NOT_HERE_TEXT
    [note] = left_out_notices(outcome.media)
    assert note  # what of it the owner reads: below


def _todays(printed: str, asked: str = DEAL, **more: str) -> tuple[list[Any], tuple[str, ...]]:
    result, _client = _written(LAMPS + asked, asked, "Los jueves|llevas 3 y pagas 2", more)
    words = OwnerWords(owner_words=(LAMPS + asked,), scene_words=True)
    left = warnings_unsaid(words, [result.labels], [printed])
    return left, left_out_notices([SimpleNamespace(params={LEFT_OUT_PARAM: left})])


def test_an_offer_that_the_image_leaves_out_is_quoted() -> None:
    _left, [note] = _todays("Faroles de vidrio")
    assert note == (
        f"No pusimos en la imagen esto que escribiste: «{LAMPS}{DEAL}». Agrega la parte para tus "
        "clientes al texto de la publicación con «Editar texto»."
    )


def test_an_offer_that_it_may_say_is_only_to_check() -> None:
    _left, [note] = _todays("Jueves de faroles: 3 por el precio de 2")
    assert note == (
        f"Revisa que la imagen diga completo esto: «{DEAL}». Si falta, agrégalo al texto de la "
        "publicación con «Editar texto»."
    )
    assert _todays(DEAL.capitalize()) == ([], ())  # and nothing once it says it


def test_a_warning_that_an_order_asks_for_is_told_too() -> None:
    asked = "no se pueden mojar"
    [one], [note] = _todays("Faroles de vidrio", asked)
    assert "maybe" not in one and note.startswith("No pusimos en la imagen")
    [one], [note] = _todays("Cuida tus faroles: no los mojes", asked)
    assert note.startswith(f"Revisa que la imagen diga completo esto: «{asked}».")


# -- another version of a piece that already has the style ---------------------------------------


class Before(Context):
    """The queue has what the two models said of the version before."""

    saved: Any = None

    def labels(self, *_args: Any) -> Any:
        self.asked.append("labels")
        return self.saved


def _again(monkeypatch, topic: str, label: Any, saved: Any, **over: Any) -> Any:
    context = Before(_style(library_version=3), shows=True)
    context.saved = saved
    return idea_scene(monkeypatch, topic, label, context=context, idea__kicker="", **over)


def test_another_version_that_would_be_cut_costs_nothing_and_the_one_before_stays(
    monkeypatch,
) -> None:
    saved = _written(LAMPS + DEAL, DEAL, "Los jueves|llevas 3 y pagas 2")[0].labels
    scene = _again(monkeypatch, LAMPS + DEAL, _order(DEAL), saved)
    outcome = scene.make(revision=2)
    assert outcome.media == () and outcome.cause == "brand_style:fact_in_scene"
    assert outcome.usage == () and scene.vendor.requests == [] and scene.claude.requests == []
    assert outcome.detail == kept_reason("fact_in_scene", "") != ""
    assert outcome.detail == (
        "con el estilo de tu marca no iba a salir completo lo que escribiste para tus clientes"
    )
    # the one before is not recommended without looking, and never «inténtalo de nuevo»
    assert kept_step(outcome.cause) == (
        "Revisa que esta lo diga completo, o crea otra con ese mensaje en una frase aparte."
    )


@pytest.mark.parametrize("saved", [None, {}, {"units": ["of other words"], "writer": []}])
def test_without_what_was_read_before_the_new_version_comes_out(monkeypatch, saved: Any) -> None:
    """Nothing told it before paying: the piece that was paid for is delivered, with the style."""
    title = {"linea_1": "Los jueves", "linea_2": "llevas 3 y pagas 2"}
    scene = _again(monkeypatch, LAMPS + DEAL, _order(DEAL), saved, idea__title=title)
    outcome = scene.make(revision=2)
    assert outcome.failure is None and _missed(outcome) is None and len(outcome.media) == 1
    assert left_out_notices(outcome.media) == (
        f"Revisa que la imagen diga completo esto: «{LAMPS}{DEAL}». Si falta, agrégalo al texto "
        "de la publicación con «Editar texto».",
    )


def test_a_new_piece_never_asks_for_what_was_read_before(monkeypatch) -> None:
    scene = _again(monkeypatch, LAMPS + DEAL, _order(DEAL), None, answers=2)
    assert _missed(scene.make()) == style_run.FACT_IN_SCENE
    assert "labels" not in scene.context.asked


@pytest.mark.parametrize(
    "before",
    [
        "Muestra el letrero y di que ",
        "Una foto con mi gente y di que ",
        "Que salga mi letrero y avisa que ",
    ],
)
def test_a_thing_to_show_is_not_an_order_that_only_writes(before: str) -> None:
    result, _client = _written(before + DEAL, DEAL, "Los jueves|llevas 3 y pagas 2")
    assert result.recipe is None and result.fallback_reason == CUT_FROM_AN_ORDER


@pytest.mark.parametrize(
    "before",
    ["Diles a todos que ", "Informa que ", "Hola, pon que ", "Muestra el texto y di que "],
)
def test_who_it_is_told_to_keeps_the_style(before: str) -> None:
    result, _client = _written(before + DEAL, DEAL, "Los jueves|llevas 3 y pagas 2")
    assert result.recipe == "idea", result.fallback_reason
