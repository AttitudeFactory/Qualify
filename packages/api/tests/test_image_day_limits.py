"""The image says the owner's days with their hour or last day, or it does not say them
(m-25397970): the correction that already exists asks for it, and if it fails again the text goes
out and the owner is told. With the style on or off."""

from __future__ import annotations

from dataclasses import replace
from types import SimpleNamespace
from typing import Any

import pytest
from qualify_creative.enums import ContentKind

from qualify_api.creative.image_pipeline import layer_run
from qualify_api.creative.image_pipeline.base import BaseScene
from qualify_api.creative.image_pipeline.compose_run import _with_its_days
from qualify_api.creative.image_pipeline.layer import FREE_IDEA, BusinessFacts, write_layers
from qualify_api.creative.image_pipeline.program_title import PROGRAM_TITLE_SUFFIX
from qualify_api.creative.image_pipeline.style_notices import LEFT_OUT_PARAM, left_out_notices

from .test_creative_media_byteplus import _brief
from .test_image_layer import (  # noqa: F401 - `no_ledger` is autouse
    FakeClient,
    _request,
    _response,
    _run,
    _slide,
    no_ledger,
)
from .test_image_layer_run import _stage
from .test_image_style_run import no_generation, on  # noqa: F401 - autouse
from .test_style_lost_sentences import _all, _lost, _notes, _written

TOPIC = "Atendemos de martes a viernes\nlos sábados hasta las 2 p. m."
WRONG = "Atendemos de martes a viernes y los sábados"
SENTENCE = "Atendemos de martes a viernes · los sábados hasta las 2 p. m."


def _idea(**over: Any) -> Any:
    return _request(piece_type=FREE_IDEA, products=(), **{"topic": TOPIC, **over})


def _layer(**over: Any) -> Any:
    texts = {"title": "Ven a visitarnos", "subtitle": WRONG, "call_phrase": "Te esperamos"}
    return _response([_slide(**{"price_product_id": "", **texts, **over})])


def _texts(result: Any) -> tuple[Any, ...]:
    return tuple(getattr(result.specs[0], slot) for slot in ("title", "subtitle", "call_phrase"))


def test_the_correction_is_asked_for_once_and_says_what_is_missing() -> None:
    result, client = _run(_idea(), _layer(), _layer(subtitle="Atendemos de martes a viernes"))
    assert _texts(result) == ("Ven a visitarnos", "Atendemos de martes a viernes", "Te esperamos")
    assert result.repairs == 1 and len(client.requests) == 2
    asked = client.requests[1]["messages"][-1]["content"][0]["content"]
    assert f"subtitle: it says «sabados» without the limit in «{SENTENCE}»" in asked
    assert "an hour never goes in a free text, so name no day here" in asked
    assert result.days_left_out == {0: [SENTENCE]}  # Saturday is still not there


def test_when_it_fails_again_only_that_text_goes_out() -> None:
    result, client = _run(_idea(), _layer(), _layer())
    assert _texts(result) == ("Ven a visitarnos", None, "Te esperamos")
    assert len(client.requests) == 2 and result.days_left_out == {0: [SENTENCE]}
    assert result.program_titled == [] and result.failed == {}


def test_a_title_gives_its_place_to_one_of_the_program_s() -> None:
    wrong = {"title": "Te esperamos de martes a sábado", "subtitle": "Los sábados, menos horas"}
    result, _client = _run(_idea(), _layer(**wrong), _layer(**wrong))
    assert _texts(result) == ("Les contamos", None, "Te esperamos")
    assert result.program_titled == [0] and result.failed == {}


def test_with_one_turn_only_nothing_more_is_asked() -> None:
    result, client = _run(replace(_idea(), once=True), _layer())
    assert _texts(result) == ("Ven a visitarnos", None, "Te esperamos")
    assert len(client.requests) == 1


def test_a_last_day_may_be_written() -> None:
    topic = "20 % de descuento en tortas hasta el viernes"
    wrong, right = "Tortas con descuento este viernes", "Tortas con descuento hasta el viernes"
    result, client = _run(_idea(topic=topic), _layer(subtitle=wrong), _layer(subtitle=right))
    asked = client.requests[1]["messages"][-1]["content"][0]["content"]
    assert "say that last day as it is there, or name no day here" in asked
    assert _texts(result)[1] == right and result.days_left_out == {}


@pytest.mark.parametrize(
    ("topic", "subtitle"),
    [
        (TOPIC, "Atendemos de martes a viernes"),
        ("Los sábados, domicilios en 24 horas", "Domicilios los sábados"),
        ("Abierto 24 horas los sábados", "Abierto los sábados"),
        ("Pide el lunes y llega en 2 horas", "Pide el lunes"),
        ("Taller de pan el sábado a las 10 a. m.", "Taller de pan este sábado"),
        ("Domingo de tango\norquesta en vivo", "Este domingo, con orquesta en vivo"),
    ],
)
def test_the_other_pieces_ask_for_nothing_more(topic: str, subtitle: str) -> None:
    result, client = _run(_idea(topic=topic), _layer(subtitle=subtitle))
    assert _texts(result)[1] == subtitle
    assert len(client.requests) == 1 and result.days_left_out == {}


def test_the_saved_hours_on_the_same_image_say_it() -> None:
    card = {"layout_id": "info_card", "anchor": "none", "info_blocks": ["hours"]}
    said = "Te esperamos el sábado"
    card |= {"title": said, "subtitle": "", "call_phrase": ""}
    drawn = ((said, "Mar a vie 9-18, sáb 9-14", 1), ("Les contamos", "Mar a sáb 9-18", 2))
    for title, hours, turns in drawn:
        request = _idea(facts=BusinessFacts(hours=hours))
        result, client = _run(request, *[_layer(**card)] * turns)
        assert len(client.requests) == turns, result.failed
        assert result.specs[0].title == title


# -- the stage and the notice ------------------------------------------------------------------


def _piece(topic: str, *answers: Any, typed: tuple[str, ...] | None = None) -> Any:
    def writer(request: Any, *, budget: Any) -> Any:
        factory = lambda _key: client  # noqa: E731
        return write_layers(request, api_key="k", client_factory=factory, budget=budget)

    client, brief = FakeClient(*answers), _brief(ContentKind.STATIC_FLYER)
    media = brief.media.model_copy(update={"topic_typed": typed})
    brief = brief.model_copy(update={"topic": topic, "media": media, "product_ref": None})
    scenes = {0: BaseScene(b"a", "p0")}
    more = {"brief": brief, "scenes": scenes, "gallery": False, "slide_count": None}
    return _stage(writer, [], None, **more)  # type: ignore[arg-type]


def _told(outcome: Any, caption: str = "") -> tuple[str, ...]:
    params = {"compose_dropped_slots": []}
    params = _with_its_days(params, outcome.layers[0], outcome.days.get(0, ()))
    return left_out_notices([SimpleNamespace(params=params)], [caption])


def test_without_a_style_the_owner_is_told_by_the_same_notice() -> None:
    outcome = _piece(TOPIC, _layer(), _layer())
    assert outcome.layers[0].spec["subtitle"] is None
    [note] = _told(outcome)
    assert "No pusimos en la imagen esto que escribiste" in note and "2 p. m" in note
    assert "al texto de la publicación con «Editar texto»" in note
    assert _told(outcome, TOPIC) == ()  # it is there already


def test_a_piece_without_the_problem_has_no_notice() -> None:
    outcome = _piece(TOPIC, _layer(subtitle="Pasa a conocernos"))
    assert outcome.days == {} and _told(outcome) == ()


def test_a_sentence_of_a_proposal_s_is_not_told_as_the_owner_s() -> None:
    outcome = _piece(TOPIC, _layer(), _layer(), typed=())
    assert outcome.layers[0].spec["subtitle"] is None and _told(outcome) == ()


def test_what_the_checkpoint_keeps_is_the_same() -> None:
    wrong = {"title": "Ven este sábado"}
    result, _client = _run(_idea(), _layer(**wrong), _layer(**wrong))
    again = layer_run._result_from_json(layer_run._result_json(result))
    assert again.days_left_out == result.days_left_out == {0: [SENTENCE]}
    assert again.program_titled == [0]
    layer = layer_run._layer_write(again, 0)
    assert layer is not None and layer.prompt_version.endswith(PROGRAM_TITLE_SUFFIX)
    plain, _client = _run(_idea(topic="Pan"), _layer(subtitle=""))
    assert not {"days_left_out", "program_titled"} & layer_run._result_json(plain).keys()


# -- with the style ----------------------------------------------------------------------------


@pytest.mark.parametrize("label", ["cliente", "consejo"])
@pytest.mark.parametrize(
    ("topic", "text"),
    [
        (TOPIC, WRONG),
        ("Atendemos los sábados hasta las 2 p. m.", "Te esperamos el sábado"),
        ("Tortas de maíz los martes hasta el 30 de junio.", "Tortas de maíz los martes"),
        ("Tortas de maíz hasta el viernes.", "Tortas de maíz el viernes"),
        ("Hoy abrimos hasta las 3 p. m.", "Hoy abrimos"),
    ],
)
def test_the_style_never_did_it(topic: str, text: str, label: str) -> None:
    _request, result, _client = _written(topic, text, _all(label))
    assert result.written.get("idea.text") in (None, topic)


def test_a_piece_that_lost_the_style_is_told_once(monkeypatch: pytest.MonkeyPatch) -> None:
    outcome = _lost(monkeypatch, TOPIC, _all("cliente"))
    assert len(_notes(outcome)) == len(outcome.media[0].params[LEFT_OUT_PARAM]) == 1
