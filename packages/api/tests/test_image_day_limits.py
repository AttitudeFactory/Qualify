"""The image says the owner's days with their hour or last day, or it does not say them
(m-25397970): the correction that already exists asks for it, and if it fails again the text goes
out and the owner is told. With the style on or off."""

from __future__ import annotations

import json
from dataclasses import replace
from decimal import Decimal
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

import pytest
from qualify_creative.enums import ContentKind, SlideSource
from qualify_creative.schemas import CarouselSlide

from qualify_api.claude_tools import DollarMeter
from qualify_api.creative.image_pipeline import layer_run
from qualify_api.creative.image_pipeline.base import BaseScene
from qualify_api.creative.image_pipeline.compose_run import (
    _with_its_days,
    compose_slides,
    require_price_drawn,
)
from qualify_api.creative.image_pipeline.layer import (
    FREE_IDEA,
    LAYER_BUDGET_USD,
    BusinessFacts,
    CatalogProduct,
    write_layers,
)
from qualify_api.creative.image_pipeline.program_title import PROGRAM_TITLE_SUFFIX
from qualify_api.creative.image_pipeline.style_notices import LEFT_OUT_PARAM, left_out_notices
from qualify_api.creative.media import _Saver

from .test_creative_media_byteplus import _brief
from .test_image_compose_run import ON, _kit, _producer
from .test_image_layer import (  # noqa: F401 - `no_ledger` is autouse
    FakeClient,
    _request,
    _response,
    _run,
    _slide,
    no_ledger,
)
from .test_image_layer_run import COPY, DRAFT, TENANT_ID, Composer, _stage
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


@pytest.mark.parametrize(
    "worse",
    [
        {"title": "Un título tan largo que no cabe " * 4, "subtitle": ""},
        {"subtitle": "Atendemos los sábados con descuento"},
        {"title": "Abierto los sábados", "subtitle": ""},
        {"layout_id": "info_card", "subtitle": ""},  # with no data
        None,
    ],
)
def test_a_correction_that_is_worse_is_not_taken(worse: dict[str, Any] | None) -> None:
    fixed = _response(None) if worse is None else _layer(**worse)
    result, client = _run(_idea(), _layer(), fixed)
    assert _texts(result) == ("Ven a visitarnos", None, "Te esperamos")
    assert len(client.requests) == 2 and result.failed == {} and result.spare is None
    assert result.days_left_out == {0: [SENTENCE]}


def test_a_day_that_only_the_correction_names_is_told_too() -> None:
    first = _layer(title="Un título tan largo que no cabe " * 4, subtitle="")
    result, _client = _run(_idea(), first, _layer())
    assert _texts(result) == ("Ven a visitarnos", None, "Te esperamos")
    assert result.days_left_out == {0: [SENTENCE]} and result.spare is None


def test_with_no_room_for_the_rewrite_the_correction_is_not_asked_for() -> None:
    client = FakeClient(_layer())
    budget = DollarMeter(LAYER_BUDGET_USD, spent_usd=LAYER_BUDGET_USD - Decimal("0.10"))
    result = write_layers(_idea(), api_key="k", client_factory=lambda _key: client, budget=budget)
    assert len(client.requests) == 1 and result.days_left_out == {0: [SENTENCE]}
    assert _texts(result) == ("Ven a visitarnos", None, "Te esperamos")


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
        ("Domingo de tango desde las 8 p. m.", "Domingo de tango"),
        ("Música en vivo los viernes desde las 8", "Música en vivo los viernes"),
    ],
)
def test_the_other_pieces_ask_for_nothing_more(topic: str, subtitle: str) -> None:
    result, client = _run(_idea(topic=topic), _layer(subtitle=subtitle))
    assert _texts(result)[1] == subtitle
    assert len(client.requests) == 1 and result.days_left_out == {}


UNTIL_THE_20TH = "Hallacas para el 24 de diciembre, encargos hasta el 20 de diciembre"
MOTHER_S_DAY = "Celebra a mamá este domingo: reserva hasta el sábado"
#: The sentences of the reviews and of the browser: the owner's, the image's, the business's name
#: and address, and whether the image may not say it like that.
REVIEWED = [
    (TOPIC, WRONG, "", "", True),
    ("Atendemos de martes a viernes\nlos sábados de 9 a 2", "Ven el sábado", "", "", True),
    ("20 % de descuento hasta el viernes", "Descuento este viernes", "", "", True),
    ("Hoy abrimos hasta las 3 p. m.", "Hoy abrimos", "", "", True),
    ("Domingo de tango desde las 8 p. m.", "Domingo de tango", "", "", False),
    ("Música en vivo los viernes desde las 8", "Música en vivo los viernes", "", "", False),
    ("Domingo de tango, entrada libre", "Domingo de tango", "", "", False),
    ("Los viernes 2x1", "Los viernes, 2x1", "", "", False),
    ("Ven a Café Domingo y pide hasta las 8 p. m.", "Café Domingo", "Café Domingo", "", False),
    ("Café Domingo abre hasta las 8 p. m.", "Café Domingo", "Café Domingo", "", False),
    ("Café Domingo abre hasta las 8 p. m.", "Café Domingo", "", "", False),
    ("Domicilios en Santo Domingo hasta las 9", "En Santo Domingo", "", "", False),
    ("Alto Domingo, hasta las 9 p. m.", "En alto domingo", "", "Local 5, Alto Domingo", False),
    ("Abrimos nuestra nueva sede el sábado a las 10", "Nueva sede este sábado", "", "", False),
    ("Atención: este sábado sorteo a las 5", "Sorteo este sábado", "", "", False),
    (UNTIL_THE_20TH, "Para el 24 de diciembre", "", "", False),
    (UNTIL_THE_20TH, "Para el 20 de diciembre", "", "", True),
    (MOTHER_S_DAY, "Celebra a mamá el domingo", "", "", False),
    (MOTHER_S_DAY, "Celebra a mamá el sábado", "", "", True),
    ("Hoy es nuestro aniversario, estamos abiertos hasta las 11", "Hoy cumplimos", "", "", False),
    ("Hoy, estamos abiertos hasta las 11", "Hoy te esperamos", "", "", False),
    ("Domicilios hoy hasta las 11", "Domicilios hoy", "", "", True),
]


@pytest.mark.parametrize(("topic", "said", "brand", "address", "limited"), REVIEWED)
@pytest.mark.parametrize("slot", ["title", "subtitle"])
def test_what_the_reviews_found(
    topic: str, said: str, brand: str, address: str, limited: bool, slot: str
) -> None:
    if slot == "title" and len(said) > 28:
        said = "De martes a sábado"
    request = _idea(topic=topic, brand_name=brand, facts=BusinessFacts(location=address or None))
    layer = _layer(**{"subtitle": "", slot: said})
    result, client = _run(request, *[layer] * (1 + limited))
    assert len(client.requests) == 1 + limited and result.failed == {}
    assert (getattr(result.specs[0], slot) == said) is not limited
    assert bool(result.days_left_out) is limited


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
    assert note.startswith("No pusimos en la imagen esto que escribiste: «")
    assert note.endswith(
        "hasta las 2 p. m.». A medias podría confundir. Si es para tus clientes, agrégalo al "
        "texto de la publicación con «Editar texto»."
    )
    assert _told(outcome, TOPIC) == ()  # it is there already


def test_the_caption_may_say_the_hours_in_other_words() -> None:
    outcome = _piece(TOPIC, _layer(), _layer())
    assert _told(outcome, "Ven a vernos.\nLos sábados cerramos a las 2 p. m.") == ()
    assert len(_told(outcome, "Ven a vernos el sábado")) == 1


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


# -- the whole piece: it comes out as it does today ----------------------------------------------

PRICED = CatalogProduct(uuid4(), "Shawarma mixto", has_price=True, price_text="$18.000")
HOURS = "Mar-Vie 9-18, sáb 9-14"


def _made(
    *answers: list[dict[str, Any]], script: dict[int, list[str]] | None = None, price: str = ""
) -> tuple[dict[int, Any], FakeClient, Composer]:
    """A piece of as many images as the first answer has, by the real writer and compositor."""
    count, composer = len(answers[0]), Composer(script)
    client = FakeClient(*map(_response, answers))
    producer = _producer(composer)

    def writer(request: Any, *, budget: Any) -> Any:
        factory = lambda _key: client  # noqa: E731
        return write_layers(request, api_key="k", client_factory=factory, budget=budget)

    producer._layer_writer = writer
    products = (PRICED,) if price else ()
    producer._layer_context = lambda *_: (BusinessFacts(hours=HOURS), products)
    several: dict[str, Any] = {}
    if count > 1:
        slide = CarouselSlide(source=SlideSource.GENERATED)
        several = {"slides": tuple(slide for _ in range(count))}
    brief = _brief(ContentKind.CAROUSEL if several else ContentKind.STATIC_FLYER, **several)
    media = brief.media.model_copy(update={"price_line": price})
    ref = PRICED.name if price else None
    brief = brief.model_copy(update={"topic": TOPIC, "media": media, "product_ref": ref})
    outcome = layer_run.run_layer_stage(
        producer,
        tenant_id=TENANT_ID,
        draft_id=DRAFT,
        revision=1,
        brief=brief,
        copy=COPY,
        brand="Korner",
        scenes={p: BaseScene(b"photo", "p") for p in range(count)},
        regenerate=lambda _position: None,
        price_line=price,
        gallery=count > 1,
        slide_count=count if count > 1 else None,
        env=ON,
    )
    made = compose_slides(
        producer,
        outcome=outcome,
        tenant_id=TENANT_ID,
        draft_id=DRAFT,
        revision=1,
        kit=_kit(),
        brand_name="Korner",
        logo_key=None,
        save=_Saver(producer._store, TENANT_ID, DRAFT, 1),
        env=ON,
    )
    require_price_drawn(outcome, made)
    return made, client, composer


def _image(position: int = 0, priced: bool = False, **over: Any) -> dict[str, Any]:
    texts = {"title": "Ven a visitarnos", "subtitle": "Te esperamos", "call_phrase": ""}
    ref = str(PRICED.product_id) if priced else ""
    return _slide(position=position, **{**texts, "price_product_id": ref, **over})


def _closing(**over: Any) -> dict[str, Any]:
    fill = {"layout_id": "brand_fill", "anchor": "none", "subtitle": "", "container_color": "none"}
    return _image(2, **{**fill, **over})


def _notes_of(made: dict[int, Any], caption: str = "") -> tuple[str, ...]:
    return left_out_notices([SimpleNamespace(params=s.params) for s in made.values()], [caption])


@pytest.mark.parametrize("price", ["", "$18.000"])
@pytest.mark.parametrize("refused", ["refuse_price", "refuse"])
def test_a_corrected_image_that_cannot_be_drawn_gives_way_to_the_first(
    price: str, refused: str
) -> None:
    wrong = [_image(priced=bool(price), subtitle=WRONG)]
    fixed = [_image(priced=bool(price), title="De martes a viernes", subtitle="")]
    made, client, composer = _made(wrong, fixed, script={0: [refused]}, price=price)
    assert made[0].layer.spec["title"] == "Ven a visitarnos"
    assert made[0].layer.spec["subtitle"] is None
    assert len(client.requests) == 2 and len(composer.requests) == 2  # nothing more is paid
    assert len(_notes_of(made)) == 1
    made, _client, _composer = _made(wrong, fixed, price=price)
    assert made[0].layer.spec["title"] == "De martes a viernes"


@pytest.mark.parametrize("price", ["", "$18.000"])
@pytest.mark.parametrize("again", [False, True])
def test_the_rewrite_of_a_refused_image_may_be_corrected_for_its_days(
    price: str, again: bool
) -> None:
    fine, wrong, fixed = (
        [_image(priced=bool(price), **over)]
        for over in ({}, {"subtitle": WRONG}, {"title": "De martes a viernes"})
    )
    script = {0: ["refuse", "refuse"] if again else ["refuse"]}
    made, client, composer = _made(fine, wrong, fixed, script=script, price=price)
    said = "Ven a visitarnos" if again else "De martes a viernes"
    assert made[0].layer.spec["title"] == said
    assert bool(made[0].layer.spec["price_ref"]) is bool(price)
    assert len(client.requests) == 3 and len(composer.requests) == 2 + again
    assert len(_notes_of(made)) == 1


def test_a_correction_that_gives_up_the_price_is_not_taken() -> None:
    wrong, fixed = [_image(priced=True, subtitle=WRONG)], [_image()]
    made, client, _composer = _made(wrong, fixed, price="$18.000")
    assert made[0].layer.spec["price_ref"] and made[0].layer.spec["subtitle"] is None
    assert len(client.requests) == 2


@pytest.mark.parametrize("price", ["", "$18.000"])
def test_a_carousel_comes_out_whole_and_with_its_price_once(price: str) -> None:
    priced = bool(price)
    first = [_image(), _image(1, priced, subtitle=WRONG), _closing()]
    made, client, _composer = _made(first, [_image(1, subtitle="Pasa")], price=price)
    asked = client.requests[1]["messages"][-1]["content"][0]["content"]
    assert "imagen 1" in asked and "imagen 0" not in asked and "imagen 2" not in asked
    assert [bool(s.layer.spec["price_ref"]) for s in made.values()] == [False, priced, False]
    assert made[1].layer.spec["subtitle"] == (None if priced else "Pasa")
    assert len(_notes_of(made)) == 1


def test_another_image_of_the_carousel_may_say_the_hours() -> None:
    first = [_image(), _image(1, subtitle=WRONG), _closing()]
    made, _client, _composer = _made([*first[:2], _closing(info_blocks=["hours"])], [first[1]])
    assert made[1].layer.spec["subtitle"] is None and _notes_of(made) == ()
    made, _client, _composer = _made(first, [first[1]])
    assert len(_notes_of(made)) == 1
    assert _notes_of(made, "Sábados: hasta las 2 p. m.") == ()


def test_a_replay_keeps_what_the_correction_replaced() -> None:
    fixed = _layer(title="De martes a viernes", subtitle="")
    result, _client = _run(_idea(), _layer(), fixed)
    assert result.spare is not None and result.spare.specs[0].title == "Ven a visitarnos"
    again = layer_run._result_from_json(json.loads(json.dumps(layer_run._result_json(result))))
    assert again.spare is not None and again.spare.specs == result.spare.specs
    assert again.spare.days_left_out == {0: [SENTENCE]}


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
