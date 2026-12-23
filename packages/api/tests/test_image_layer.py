"""m-25017283: the layer stage — one Claude call per piece with its photos, answered with
the `escribir_capa` tool and turned into validated `LayerSpec`s. No datum comes from the
model: info values are the saved business data, a price is a catalog product id with a
price. A broken slide gets one repair turn, then the catalog's fallbacks."""

from __future__ import annotations

import threading
from decimal import Decimal
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

import anthropic
import httpx2
import pytest
from qualify_creative.layer_spec import InfoKind

from qualify_api import claude_tools
from qualify_api.creative import pipeline
from qualify_api.creative.image_pipeline import layer
from qualify_api.creative.image_pipeline.layer import (
    CAROUSEL,
    PRODUCT_PROMOTION,
    BusinessFacts,
    CatalogProduct,
    LayerError,
    LayerRequest,
    SlideInput,
    layer_enabled,
    write_layers,
)

TENANT, BRAND = uuid4(), uuid4()
PRODUCT = CatalogProduct(uuid4(), "Shawarma mixto", has_price=True)
NO_PRICE = CatalogProduct(uuid4(), "Limonada", has_price=False)
PHOTO = b"\xff\xd8 a jpeg"
SEEN = {
    "subject_box": [0.3, 0.4, 0.8, 0.9],
    "logo_in_photo": False,
    "base_has_invented_text": False,
}


def _slide(**over: Any) -> dict[str, Any]:
    raw = {
        "position": 0,
        "foto": SEEN,
        "layout_id": "plate",
        "anchor": "top_left",
        "container_color": "surface",
        "accent_word": -1,
        "title": "Tu shawarma, recién hecho",
        "subtitle": "",
        "call_phrase": "Pídelo por WhatsApp",
        "info_blocks": [],
        "price_product_id": str(PRODUCT.product_id),
        "highlight_kind": "none",
        "highlight_icon_id": "none",
        "highlight_word": "",
    }
    raw.update(over)
    return raw


def _response(slides: list[dict[str, Any]] | None, use_id: str = "toolu_1") -> Any:
    content = (
        [
            SimpleNamespace(
                type="tool_use", name=layer.LAYER_TOOL, input={"slides": slides}, id=use_id
            )
        ]
        if slides is not None
        else [SimpleNamespace(type="text", text="no")]
    )
    usage = SimpleNamespace(
        input_tokens=2_000,
        output_tokens=300,
        cache_read_input_tokens=0,
        cache_creation_input_tokens=0,
    )
    return SimpleNamespace(
        id="msg_1", usage=usage, model="claude-sonnet-5-5", stop_reason="tool_use", content=content
    )


class FakeClient:
    def __init__(self, *responses: Any) -> None:
        self.responses = list(responses)
        self.requests: list[dict[str, Any]] = []
        self.messages = SimpleNamespace(create=self._create)

    def _create(self, **kwargs: Any) -> Any:
        self.requests.append(kwargs)
        return self.responses.pop(0)


@pytest.fixture(autouse=True)
def no_ledger(monkeypatch: pytest.MonkeyPatch) -> list[Any]:
    rows: list[Any] = []
    monkeypatch.setattr(claude_tools, "_consumption_sink", rows.append)
    return rows


def _request(count: int = 1, **over: Any) -> LayerRequest:
    values: dict[str, Any] = {
        "tenant_id": TENANT,
        "brand_id": BRAND,
        "format": "4:5",
        "piece_type": PRODUCT_PROMOTION if count == 1 else CAROUSEL,
        "slides": tuple(SlideInput(position=p, photo=PHOTO) for p in range(count)),
        "topic": "Shawarma mixto",
        "facts": BusinessFacts(location="C.C. Las Palmas, local 5", contact="+57 300 123 4567"),
        "products": (PRODUCT, NO_PRICE),
    }
    values.update(over)
    return LayerRequest(**values)


def _run(request: LayerRequest, *responses: Any) -> tuple[layer.LayerResult, FakeClient]:
    client = FakeClient(*responses)
    return write_layers(request, api_key="k", client_factory=lambda _key: client), client


def test_the_switch_is_off_by_default() -> None:
    assert not layer_enabled({})
    assert not layer_enabled({"QUALIFY_IMAGE_LAYER": "1"})
    assert layer_enabled({"QUALIFY_IMAGE_LAYER": "on"})


def test_one_call_writes_a_valid_layer_with_the_photo_and_books_the_business(no_ledger) -> None:
    result, client = _run(_request(), _response([_slide()]))
    spec = result.specs[0]
    assert spec.layout_id.value == "plate" and spec.price_ref.product_id == PRODUCT.product_id
    assert result.failed == {} and result.invented_text == [] and len(client.requests) == 1
    request = client.requests[0]
    images = [b for b in request["messages"][0]["content"] if b["type"] == "image"]
    assert len(images) == 1 and images[0]["source"]["type"] == "base64"
    assert request["tools"][0]["name"] == "escribir_capa"
    assert "temperature" not in request and "top_p" not in request
    assert [r.attribution.feature for r in no_ledger] == ["capa-de-texto"]
    assert no_ledger[0].attribution.tenant_id == TENANT


def test_a_carousel_is_one_call_with_all_its_photos() -> None:
    slides = [
        _slide(position=0),
        _slide(position=1, layout_id="band", anchor="bottom", price_product_id=""),
        _slide(
            position=2,
            layout_id="brand_fill",
            anchor="none",
            title="Te esperamos hoy",
            price_product_id="",
            info_blocks=["contact"],
            container_color="accent",
        ),
    ]
    result, client = _run(_request(3), _response(slides))
    assert len(client.requests) == 1
    assert sum(b["type"] == "image" for b in client.requests[0]["messages"][0]["content"]) == 3
    assert [result.specs[p].carousel.role.value for p in range(3)] == ["cover", "body", "closing"]
    closing = result.specs[2]
    assert closing.info_blocks[0].label == "Pedidos"
    assert closing.info_blocks[0].value == "+57 300 123 4567"  # the saved datum, verbatim


def test_a_price_the_model_points_at_is_only_a_priced_catalog_product() -> None:
    bad = _slide(price_product_id=str(NO_PRICE.product_id))
    good = _slide(price_product_id="")
    result, client = _run(_request(), _response([bad]), _response([good], "toolu_2"))
    assert result.specs[0].price_ref is None and result.repairs == 1
    repair = client.requests[1]["messages"][-1]["content"][0]
    assert repair["type"] == "tool_result" and "with a price" in repair["content"]


def test_an_info_block_without_saved_data_is_refused() -> None:
    raw = _slide(
        layout_id="brand_fill",
        anchor="none",
        title="Te esperamos en el local",  # «festivo» is a day claim (REGLAS-001)
        price_product_id="",
        info_blocks=["hours"],
    )
    fixed = {**raw, "info_blocks": []}
    result, _ = _run(_request(piece_type="free_idea"), _response([raw]), _response([fixed], "t2"))
    assert result.specs[0].info_blocks == ()


def test_a_slide_still_broken_after_its_repair_drops_phrase_then_subtitle() -> None:
    long_phrase = _slide(call_phrase="Escríbenos hoy mismo por WhatsApp y pide")
    result, _ = _run(_request(), _response([long_phrase]), _response([long_phrase], "t2"))
    assert result.specs[0].call_phrase is None and result.specs[0].title


def test_a_slide_that_cannot_be_saved_has_no_layer_never_a_guessed_one() -> None:
    label = _slide(title="Promoción")
    result, _ = _run(_request(), _response([label]), _response([label], "t2"))
    assert 0 not in result.specs and "label" in result.failed[0]


def test_invented_text_in_a_seedream_base_is_reported_for_one_regeneration() -> None:
    raw = _slide(foto={**SEEN, "base_has_invented_text": True})
    result, _ = _run(_request(), _response([raw]))
    assert result.invented_text == [0]


def test_the_owner_s_photo_is_never_invented() -> None:
    raw = _slide(foto={**SEEN, "base_has_invented_text": True})
    request = _request(slides=(SlideInput(0, PHOTO, owner_photo=True),))
    result, _ = _run(request, _response([raw]))
    assert result.invented_text == [] and not result.specs[0].photo.base_has_invented_text


def test_no_tool_call_twice_is_a_layer_error() -> None:
    with pytest.raises(LayerError):
        _run(_request(), _response(None), _response(None))


def _run_then_sigterm(request: LayerRequest, *responses: Any) -> tuple[Any, FakeClient]:
    """m-25382874: the signal arrives while the first call is in flight."""
    client, stop = FakeClient(*responses), threading.Event()
    create = client.messages.create

    def create_then_sigterm(**kwargs: Any) -> Any:
        response = create(**kwargs)
        stop.set()
        return response

    client.messages.create = create_then_sigterm
    run = pipeline.Preparation(TENANT, BRAND, 1, "generation", BRAND, 1)
    run.stop = stop
    with pipeline.preparing(run):
        try:
            return write_layers(request, api_key="k", client_factory=lambda _k: client), client
        except LayerError as exc:
            return exc, client


def test_a_stopping_worker_still_nudges_a_layer_in_progress() -> None:
    """m-25382874: a piece already started is never delivered without its text."""
    outcome, client = _run_then_sigterm(_request(), _response(None), _response([_slide()]))
    assert len(client.requests) == 2 and set(outcome.specs) == {0}


def test_a_stopping_worker_still_repairs_a_layer_in_progress() -> None:
    promo = _slide(title="Martes de shawarma 2x1")
    result, client = _run_then_sigterm(_request(), _response([promo]), _response([_slide()], "t2"))
    assert len(client.requests) == 2 and result.repairs == 1
    assert result.specs[0].title == "Tu shawarma, recién hecho"


def test_a_photo_over_5_mb_is_not_sent() -> None:
    request = _request(slides=(SlideInput(0, b"x" * 5_000_000),))
    with pytest.raises(LayerError):
        _run(request)


# -- review fixes (capa-v2) -----------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "Abrimos de martes a domingo",
        "Todos los días contigo",
        "Abierto 24 horas",
        "Ahora con 20% de descuento",
        "Bebida gratis con tu combo",
        "Domicilio a toda la ciudad",
        "Envío sin costo",
        "Shawarma 2x1",
        "Abierto hoy hasta tarde",
        "Estamos abiertos",
        "Cerrado los lunes",
        "Te esperamos el sábado",
    ],
)
def test_a_claim_not_in_the_brief_or_the_saved_data_asks_for_repair(text: str) -> None:
    assert layer.unsupported_claims(text, _request())


@pytest.mark.parametrize(
    ("text", "over"),
    [
        ("100% natural", {}),
        ("500 g de pollo", {}),
        ("Tu shawarma, al momento", {}),
        ("Martes de shawarma 2x1", {"topic": "Martes de 2x1 en shawarma"}),
        ("Domicilio en tu barrio", {"scene": "Pedido a domicilio en moto"}),
        ("Te esperamos, abrimos hoy", {"facts": BusinessFacts(hours="Lunes a sábado, 11 a 9")}),
        ("Envíos a toda la ciudad", {"topic": "Hacemos envíos a toda la ciudad"}),
        # the approved hook and invitation, and the catalog's product names, are sources
        ("Pide a domicilio", {"cta": "Pide a domicilio por WhatsApp"}),
        ("Martes de 2x1", {"hook": "Este martes, 2x1 en shawarmas"}),
        (
            "Tu Combo Domingo",
            {"products": (CatalogProduct(uuid4(), "Combo Domingo", has_price=True),)},
        ),
        # plain language, not a claim
        ("Cielo abierto", {}),
        ("Recién abierto el horno", {}),
        ("Tu sábado sabe mejor", {}),
        ("Para tus domingos en familia", {}),
    ],
)
def test_what_the_brief_or_the_saved_data_says_is_no_claim(text: str, over: Any) -> None:
    assert layer.unsupported_claims(text, _request(**over)) == []


def test_an_invented_promotion_gets_its_repair_turn() -> None:
    promo = _slide(title="Martes de shawarma 2x1")
    result, client = _run(_request(), _response([promo]), _response([_slide()], "t2"))
    assert result.repairs == 1 and result.specs[0].title == "Tu shawarma, recién hecho"
    assert "2x1" in client.requests[1]["messages"][-1]["content"][0]["content"]


@pytest.mark.parametrize(
    "foto", [{"logo_in_photo": False}, "a box", {**SEEN, "subject_box": ["x", 1, 1, 1]}]
)
def test_a_malformed_photo_answer_goes_to_repair_not_dropping_the_other_layers(foto: Any) -> None:
    slides = [_slide(position=0, foto=foto), _slide(position=1, price_product_id="")]
    fixed = [_slide(position=0), _slide(position=1, price_product_id="")]
    request = _request(2, piece_type=CAROUSEL)
    slides[1].update(layout_id="brand_fill", anchor="none", container_color="accent")
    fixed[1].update(layout_id="brand_fill", anchor="none", container_color="accent")
    result, client = _run(request, _response(slides), _response(fixed, "t2"))
    assert set(result.specs) == {0, 1} and result.failed == {} and result.repairs == 1
    assert "malformed answer" in client.requests[1]["messages"][-1]["content"][0]["content"]


@pytest.mark.parametrize(
    ("size", "tokens"),
    [((1280, 1600), 1532), ((1280, 1280), 1533), ((1080, 1920), 1532), ((1248, 1664), 1532)],
)
def test_image_tokens_follow_the_documented_vision_rule(size: tuple[int, int], tokens: int):
    """Anthropic vision docs: ≈ w×h/750 after scaling to ≤1,568 px and ≤~1.15 MP."""
    assert layer.image_tokens(*size) == tokens
    assert layer.image_tokens(400, 500) == 267  # a small image is not scaled
    assert layer.image_tokens(None, None) == layer.VISION_TOKEN_CEILING


def test_the_repair_turn_bound_grows_by_the_answer_it_re_sends(monkeypatch) -> None:  # noqa: ANN001
    ceilings: list[int] = []
    real = layer.create_turn

    def spy(*args: Any, **kwargs: Any) -> Any:
        ceilings.append(kwargs["input_ceiling"])
        return real(*args, **kwargs)

    monkeypatch.setattr(layer, "create_turn", spy)
    bad = _slide(title="Promoción")
    budget = claude_tools.DollarMeter(layer.LAYER_BUDGET_USD)
    client = FakeClient(_response([bad]), _response([_slide()], "t2"))
    write_layers(_request(), api_key="k", client_factory=lambda _k: client, budget=budget)
    # the first answer billed 300 output tokens: the repair re-sends them, plus our note
    assert 300 + 100 < ceilings[1] - ceilings[0] < 300 + 100 + 400
    assert budget.overruns == 0


# -- capa-v3: the repair causes of CAPA-002 made impossible or visible ----------------------


def _tool_and_text(request: LayerRequest) -> tuple[dict[str, Any], str]:
    # a second answer for the repair turn when the first does not fit this piece
    _, client = _run(request, _response([_slide()]), _response([_slide()], "t2"))
    sent = client.requests[0]
    return sent["tools"][0], sent["messages"][0]["content"][-1]["text"]


def _slide_schema(tool: dict[str, Any]) -> dict[str, Any]:
    return tool["input_schema"]["properties"]["slides"]["items"]["properties"]


def test_only_products_with_a_price_can_be_a_price_reference() -> None:
    tool, text = _tool_and_text(_request())
    assert _slide_schema(tool)["price_product_id"]["enum"] == ["", str(PRODUCT.product_id)]
    assert str(NO_PRICE.product_id) not in text  # an unpriced product has no id at all
    assert "Limonada (sin precio guardado" in text


def test_a_product_promotion_is_offered_no_data_blocks() -> None:
    """Its layouts (plate, band, scrim) take none: CAPA-002 put blocks on `band` 6 times."""
    tool, text = _tool_and_text(_request())
    assert _slide_schema(tool)["info_blocks"]["items"]["enum"] == ["none"]
    table = text.split("Diseños de esta pieza")[1].split("Datos guardados")[0]
    assert "- band:" in table and "info_blocks vacío" in table and "info_card" not in table


def test_free_ideas_with_data_are_offered_their_blocks_and_info_card() -> None:
    tool, text = _tool_and_text(_request(piece_type=layer.FREE_IDEA))
    assert set(_slide_schema(tool)["info_blocks"]["items"]["enum"]) == {"location", "contact"}
    assert "- info_card:" in text and "info_card; si es un aviso" in text


def test_band_in_1x1_says_subtitle_or_call_phrase() -> None:
    _, text = _tool_and_text(_request(format="1:1"))
    assert "en 1:1 subtitle O call_phrase, nunca los dos" in text
    assert "title ideal 20, máx. 30" in text  # band 1:1 title: two thirds of 30


def test_info_card_shows_the_block_limit_that_applies_to_the_slide() -> None:
    """Over a photo an info_card keeps a photo strip: 4:5 takes 3 blocks, not 4 (schema)."""
    _, with_photo = _tool_and_text(_request(piece_type=layer.BUSINESS_INFO))
    assert "- info_card:" in with_photo and "info_blocks 1-3 (" in with_photo
    no_photo = _request(piece_type=layer.BUSINESS_INFO, slides=(SlideInput(0, None),))
    _, text = _tool_and_text(no_photo)
    assert "info_blocks 1-4 (" in text


def test_business_info_without_saved_data_is_written_as_a_free_idea() -> None:
    request = _request(piece_type=layer.BUSINESS_INFO, facts=BusinessFacts())
    assert layer.effective_request(request).piece_type == layer.FREE_IDEA
    _, text = _tool_and_text(request)
    assert "«Información de tu negocio»" not in text and "- plate:" in text
    kept = _request(piece_type=layer.BUSINESS_INFO)
    assert layer.effective_request(kept) is kept


def test_a_script_title_font_lowers_the_plate_title_in_the_table_and_the_check() -> None:
    """2026-11-15: with a script brand face a plate title fits 24 characters, not 28."""
    script = _request(title_font="Pacifico")
    _, text = _tool_and_text(script)
    assert "- plate: title ideal 16, máx. 24" in text
    _, plain = _tool_and_text(_request(title_font="Poppins"))
    assert "- plate: title ideal 18, máx. 28" in plain
    title = "Tu shawarma, bien caliente"  # 26 characters: fine in Poppins, too long in script
    with pytest.raises(ValueError, match="at most 24 with the brand's script title font"):
        layer.spec_from_answer(_slide(title=title), script, script.slides[0])
    assert layer.spec_from_answer(_slide(title=title), _request(), _request().slides[0])


def test_a_script_plate_title_takes_24_characters_not_25() -> None:
    script = _request(title_font="Dancing Script")
    fits = "Tu shawarma de la semana"  # exactly 24
    assert len(fits) == 24
    assert layer.spec_from_answer(_slide(title=fits), script, script.slides[0]).title == fits
    with pytest.raises(ValueError, match="25 characters, at most 24"):
        layer.spec_from_answer(_slide(title=fits + "s"), script, script.slides[0])


def test_business_info_takes_info_card_only() -> None:
    request = _request(piece_type=layer.BUSINESS_INFO)
    _, text = _tool_and_text(request)
    assert "«Información de tu negocio»: info_card" in text
    with pytest.raises(ValueError, match="is not one of info_card"):
        layer.spec_from_answer(_slide(), request, request.slides[0])


def test_a_priced_piece_carries_its_price_once_where_the_catalog_says() -> None:
    """m-25040499 (reviews of 2026-11-16): a single image carries its price; a carousel on one
    development slide, never on the cover; a missing or second price is a problem the repair
    turn fixes (`piece_price_problems`, the same rule the compositor applies)."""
    request = _request(price_line="$12.000")
    result, client = _run(
        request, _response([_slide(price_product_id="")]), _response([_slide()], "toolu_2")
    )
    assert result.repairs == 1 and result.specs[0].price_ref is not None
    assert "price goes on this image" in str(client.requests[1]["messages"][-1]["content"])
    with pytest.raises(ValueError, match="is not the price of this piece"):
        layer.spec_from_answer(
            _slide(price_product_id=str(NO_PRICE.product_id)), request, request.slides[0]
        )
    gallery = _request(count=3, price_line="$12.000")
    with pytest.raises(ValueError, match="never on the cover"):
        layer.spec_from_answer(_slide(), gallery, gallery.slides[0])
    assert layer.spec_from_answer(_slide(position=1), gallery, gallery.slides[1]).price_ref
    # no price line: nothing required, nothing placed
    plain = _request()
    assert layer.spec_from_answer(_slide(price_product_id=""), plain, plain.slides[0])


def test_the_piece_price_problem_is_added_to_a_slide_s_own() -> None:
    """Review 3: a slide already broken keeps its problem; the price one is appended."""
    request = _request(price_line="$12.000")
    broken_slide = _slide(price_product_id="", layout_id="nope")
    result, client = _run(request, _response([broken_slide]), _response([_slide()], "toolu_2"))
    repair = str(client.requests[1]["messages"][-1]["content"])
    assert "nope is not one of" in repair and "price goes on this image" in repair
    assert result.specs[0].price_ref is not None


@pytest.mark.parametrize("layout_id", ["scrim", "photo_only", "brand_fill", "highlight_circle"])
def test_a_priced_image_takes_only_a_layout_that_prints_the_price(layout_id: str) -> None:
    """m-25042541 (B5): the layouts without a price are refused, so Claude rewrites."""
    bad = _slide(layout_id=layout_id, price_product_id="")
    result, client = _run(
        _request(price_line="$12.000"), _response([bad]), _response([_slide()], "toolu_2")
    )
    repair = str(client.requests[1]["messages"][-1]["content"])
    assert f"{layout_id} is not one of plate, band" in repair
    assert result.specs[0].layout_id.value == "plate" and result.specs[0].price_ref


def test_a_priced_image_never_gets_a_layer_without_a_price_layout() -> None:
    bad = _slide(layout_id="scrim", anchor="bottom", price_product_id="")
    result, _ = _run(_request(price_line="$12.000"), _response([bad]), _response([bad], "t2"))
    assert 0 not in result.specs and "scrim is not one of" in result.failed[0]


def test_only_a_priced_image_is_offered_fewer_layouts() -> None:
    _, priced = _tool_and_text(_request(price_line="$12.000"))
    _, plain = _tool_and_text(_request())
    assert "- scrim:" not in priced and "del preferido al último: plate, band." in priced
    assert "- scrim:" in plain and "del preferido al último: plate, band, scrim." in plain


def test_the_price_goes_only_on_an_image_that_gets_a_layer() -> None:
    """m-25042541: a gallery's own photos get no layer. No development slide to draw it:
    the cover; no cover either: nowhere."""

    def slots(*positions: int) -> tuple[int, ...]:
        return layer.price_slots(_request(count=4, price_line="$12.000", positions=positions))

    assert slots(0, 1, 2, 3) == (1, 2)
    assert slots(0, 2) == (2,)
    assert slots(0, 3) == (0,)
    assert slots(3) == ()


@pytest.mark.parametrize("kind", ["location", "hours", "payment"])
@pytest.mark.parametrize(
    ("fmt", "length", "offered"),
    [
        ("1:1", 44, True),
        ("1:1", 45, False),
        ("1:1", 61, False),
        ("4:5", 45, True),
        ("4:5", 60, True),
        ("4:5", 61, False),
    ],
)
def test_the_length_limit_of_a_data_block(kind: str, fmt: str, length: int, offered: bool) -> None:
    value = ("Calle Uno " * 7)[: length - 1] + "x"
    request = _request(
        piece_type=layer.BUSINESS_INFO, format=fmt, facts=BusinessFacts(**{kind: value})
    )
    tool, _ = _tool_and_text(request)
    assert (kind in _slide_schema(tool)["info_blocks"]["items"]["enum"]) == offered
    assert request.facts.value(InfoKind(kind)) == value  # never cut


def test_hours_too_long_to_show_still_refuse_another_hour() -> None:
    hours = "Lun a vie 8 a. m. a 12 p. m. y 2 p. m. a 6 p. m.; sáb 9 a. m. a 1 p. m."
    request = _request(format="1:1", facts=BusinessFacts(hours=hours))
    assert request.facts.available(60) == []
    assert layer.unsupported_claims("Abrimos hasta las 11 p. m.", request)


@pytest.mark.parametrize(("fmt", "offered"), [("4:5", True), ("1:1", False)])
def test_a_data_block_is_offered_only_when_its_value_fits(fmt: str, offered: bool) -> None:
    """m-25017300: 1:1 holds 44 characters, the other formats 60."""
    hours = "Lun a vie 8 a. m. a 12 p. m. y 2 p. m. a 6 p. m."  # 49 characters
    request = _request(piece_type=layer.BUSINESS_INFO, format=fmt, facts=BusinessFacts(hours=hours))
    written = layer.effective_request(request).piece_type == layer.BUSINESS_INFO
    assert written == offered
    tool, _ = _tool_and_text(request)
    assert ("hours" in _slide_schema(tool)["info_blocks"]["items"]["enum"]) == offered
    # the full value still backs a claim
    assert layer.unsupported_claims("Abrimos de 2 p. m. a 6 p. m.", request) == []


# -- one deadline for the whole layer (m-25382874) ----------------------------------------


class Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds


class SlowClient(FakeClient):
    """Each attempt takes its seconds on the fake clock; past its timeout, it times out."""

    def __init__(self, clock: Clock, *attempts: tuple[float, Any]) -> None:
        super().__init__()
        self.clock, self.attempts, self.timeouts = clock, list(attempts), []

    def _create(self, **kwargs: Any) -> Any:
        self.requests.append(kwargs)
        seconds, outcome = self.attempts.pop(0)
        timeout = kwargs["timeout"].read
        self.timeouts.append(timeout)
        self.clock.now += min(seconds, timeout)
        if seconds > timeout:
            raise anthropic.APITimeoutError(request=_HTTP)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


_HTTP = SimpleNamespace(method="POST", url="https://api.anthropic.com/v1/messages")


def _overloaded(**headers: str) -> Exception:
    response = SimpleNamespace(status_code=529, headers=headers, request=_HTTP)
    return anthropic.APIStatusError("overloaded", response=response, body=None)


def _write(client: SlowClient, clock: Clock) -> layer.LayerResult:
    return write_layers(
        _request(), api_key="k", client_factory=lambda _k: client, clock=clock, sleep=clock.sleep
    )


_PROMO = _slide(subtitle="Hoy con 2x1")  # a claim nothing supports: it asks for a repair


def test_three_slow_calls_stop_at_the_deadline() -> None:
    clock = Clock()
    client = SlowClient(clock, (500, None), (500, None), (500, None), (500, None))
    with pytest.raises(anthropic.APITimeoutError):
        _write(client, clock)
    assert client.timeouts[:2] == [80.0, 80.0] and client.timeouts[2] < 80
    assert len(client.requests) == 3 and clock.now <= layer.LAYER_DEADLINE_SECONDS


def test_slow_first_call_and_nudge_leave_the_repair_what_is_left() -> None:
    clock = Clock()
    client = SlowClient(
        clock,
        (75, _response(None)),
        (75, _response([_PROMO])),
        (75, _response([_slide()], "t2")),
    )
    result = _write(client, clock)
    assert client.timeouts == [80.0, 80.0, 80.0] and not result.specs[0].subtitle
    assert result.repairs == 1 and clock.now == 225


def test_a_slow_first_call_skips_the_repair_and_keeps_the_best_answer() -> None:
    clock = Clock()
    client = SlowClient(clock, (100, None), (100, None), (60, _response([_PROMO])))
    result = _write(client, clock)
    assert len(client.requests) == 3 and result.repairs == 0
    assert clock.now > layer.LAYER_DEADLINE_SECONDS - layer.LAYER_MIN_TURN_SECONDS
    assert not result.specs[0].subtitle  # trimmed, as when a repair fails


def test_a_slow_first_call_without_the_tool_is_not_nudged() -> None:
    clock = Clock()
    client = SlowClient(clock, (100, None), (100, None), (60, _response(None)))
    with pytest.raises(LayerError, match="did not call"):
        _write(client, clock)
    assert len(client.requests) == 3


def test_a_repair_cut_by_the_deadline_keeps_the_first_answer() -> None:
    clock = Clock()
    client = SlowClient(clock, (60, _response([_PROMO])), (500, None), (500, None), (500, None))
    result = _write(client, clock)
    assert result.specs[0].title == _PROMO["title"] and not result.specs[0].subtitle
    assert clock.now <= layer.LAYER_DEADLINE_SECONDS


def test_a_529_storm_retries_twice_and_gives_up() -> None:
    clock = Clock()
    client = SlowClient(clock, *[(1, _overloaded())] * 4)
    with pytest.raises(anthropic.APIStatusError):
        _write(client, clock)
    assert len(client.requests) == 1 + claude_tools.Deadline.MAX_RETRIES and clock.now < 10


def test_a_529_is_retried_and_a_wait_past_the_deadline_is_not() -> None:
    clock = Clock()
    result = _write(SlowClient(clock, (1, _overloaded()), (1, _response([_slide()]))), clock)
    assert result.failed == {}
    client = SlowClient(Clock(), (1, _overloaded(**{"retry-after": "600"})))
    with pytest.raises(anthropic.APIStatusError):
        _write(client, client.clock)
    assert len(client.requests) == 1 and client.clock.now == 1


def test_the_layers_own_client_leaves_the_retries_to_the_deadline() -> None:
    assert layer._layer_client("k").max_retries == 0


def test_retried_calls_are_booked_reserved_and_sent_like_one(no_ledger) -> None:  # noqa: ANN001
    """Through the real SDK: the retries the interceptor makes under a deadline leave one
    ledger row with its cost and business, one settled reservation, and the same bytes."""
    bodies: list[bytes] = []
    answer = {
        "id": "msg_9",
        "type": "message",
        "role": "assistant",
        "model": "claude-sonnet-5-5",
        "stop_reason": "tool_use",
        "content": [
            {
                "type": "tool_use",
                "id": "t",
                "name": "escribir_capa",
                "input": {"slides": [_slide()]},
            }
        ],
        "usage": {"input_tokens": 2_000, "output_tokens": 300},
    }

    def handler(request: httpx2.Request) -> httpx2.Response:
        bodies.append(request.content)
        if len(bodies) < 3:
            return httpx2.Response(529, json={"type": "error"})
        return httpx2.Response(200, json=answer)

    client = anthropic.Anthropic(
        api_key="k",
        max_retries=0,
        http_client=anthropic.DefaultHttpxClient(transport=httpx2.MockTransport(handler)),
    )
    budget = claude_tools.DollarMeter(layer.LAYER_BUDGET_USD)
    result = write_layers(
        _request(),
        api_key="k",
        client_factory=lambda _k: client,
        budget=budget,
        sleep=lambda _s: None,
    )
    assert len(bodies) == 3 and len(set(bodies)) == 1 and b"timeout" not in bodies[0]
    (row,) = no_ledger
    assert row.attribution.tenant_id == TENANT and row.attribution.brand_id == BRAND
    assert row.cost_usd > 0 and row.response_id == "msg_9"
    assert result.stats.turns == 1 and budget.reserved_usd == 0
    assert float(budget.spent_usd) == pytest.approx(result.stats.cost_usd)


def test_a_call_that_never_answers_keeps_its_one_reservation(no_ledger) -> None:  # noqa: ANN001
    clock = Clock()
    budget = claude_tools.DollarMeter(layer.LAYER_BUDGET_USD)
    client = SlowClient(clock, *[(1, _overloaded())] * 3)
    with pytest.raises(anthropic.APIStatusError):
        write_layers(
            _request(),
            api_key="k",
            client_factory=lambda _k: client,
            budget=budget,
            clock=clock,
            sleep=clock.sleep,
        )
    assert no_ledger == [] and budget.reserved_usd == 0
    assert 0 < budget.spent_usd < Decimal("0.10")  # one turn's worst case, not three
