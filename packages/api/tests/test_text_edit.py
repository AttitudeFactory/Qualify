"""m-25017288: the owner's words on a piece's image — what is refused, what the recompose
is made of. Offline: the compositor is a fake, the store is memory, no model anywhere."""

from __future__ import annotations

import hashlib
from typing import Any
from uuid import UUID, uuid4

import pytest
from qualify_creative.layer_spec.schema import LayerSpec
from qualify_creative.render.client import RenderServiceError
from qualify_creative.render.layer_compose import (
    ComposedStill,
    ComposeJobFailed,
    LayerComposeRequest,
    LayerRefused,
)

from qualify_api.creative.image_pipeline import text_edit

from .test_creative_media_byteplus import MemoryStore, _brief, _kit
from .test_image_layer_run import SEEN
from .test_v9_flyer_consumer import PHOTO

TENANT, DRAFT = uuid4(), uuid4()
BASE_KEY = f"t/{TENANT}/generated/{DRAFT}/r1/base/slide-1.jpg"
PRICE = "$ 18.000"


def spec(**over: Any) -> dict[str, Any]:
    return LayerSpec.model_validate(
        {
            "layout_id": "plate",
            "format": "4:5",
            "photo": {**SEEN, "base_has_invented_text": False},
            "anchor": "top_left",
            "title": "Tu shawarma, recién hecho",
            "accent_word": 1,
            **over,
        }
    ).model_dump(mode="json")


def slide(layer: dict[str, Any], **params: Any) -> text_edit._Slide:
    return text_edit._Slide(
        brand_id=uuid4(),
        version_id=uuid4(),
        revision=1,
        brief_id=uuid4(),
        position=0,
        asset_id=uuid4(),
        params={"catalog_price_label": PRICE, "price_status": "matches", **params},
        leaf_id=uuid4(),
        parent_id=None,
        spec=layer,
        model_id="claude-test",
        prompt_version="capa-v1",
        base_key=BASE_KEY,
        base_sha256=hashlib.sha256(PHOTO).hexdigest(),
    )


class Composer:
    """The render service: `script` says what each call does."""

    def __init__(self, *script: str) -> None:
        self.requests: list[LayerComposeRequest] = []
        self.script = list(script)

    def __call__(self, request: LayerComposeRequest, read_media: Any) -> ComposedStill:
        self.requests.append(request)
        assert read_media(request.base_key) == PHOTO
        step = self.script.pop(0) if self.script else "ok"
        if step == "refuse_price":
            raise LayerRefused({"slot": "price", "reason": "price_does_not_fit"}, "no")
        if step == "refuse":
            raise LayerRefused({"slot": "title", "reason": "word_too_wide"}, "no")
        if step == "transient":
            raise ComposeJobFailed("render_error", 500, "crashed")
        if step == "outage":
            raise ConnectionError("down")
        if step == "fatal":
            raise RenderServiceError("unauthorized", 401, "no")
        dropped = {"drop_price": ["price"], "drop_subtitle": ["subtitle"]}.get(step, [])
        layout = str(request.spec["layout_id"])
        return ComposedStill(
            job_id=request.job_id(),
            object_key=request.object_key(),
            png=PHOTO,
            width=1080,
            height=1350,
            layout_requested=layout,
            layout_rendered=layout,
            anchor=None,
            fallbacks=(),
            report={"layout_rendered": layout, "dropped_slots": dropped},
            stored=False,
            provenance={"engine_revision": 4},
        )


class Producer:
    def __init__(self, composer: Composer, store: MemoryStore | None = None) -> None:
        self._store = store or MemoryStore({BASE_KEY: PHOTO})
        self._layer_composer = composer

    def _brand_name(self, tenant_id: UUID, brand_id: UUID) -> str:
        return "Marca"

    def _logo(self, kit: Any, key: str | None = None) -> bytes | None:
        return None


def compose(
    producer: Producer, made_of: text_edit._Slide, texts: dict[str, str]
) -> tuple[str, dict[str, Any]]:
    layer = text_edit._new_layer(made_of, texts, _kit())
    assert layer is not None
    return text_edit._compose(
        producer,
        tenant_id=TENANT,
        draft_id=DRAFT,
        slide=made_of,
        layer=layer,
        layer_id=uuid4(),
        kit=_kit(),
        brief=_brief(__import__("qualify_creative").enums.ContentKind.STATIC_FLYER),
    )


def test_the_new_words_keep_everything_the_owner_did_not_type() -> None:
    old = spec(price_ref={"product_id": str(uuid4())})
    layer = text_edit._new_layer(slide(old), {"title": "  Hoy   sí hay shawarma "}, _kit())
    assert layer is not None and layer.spec["title"] == "Hoy sí hay shawarma"
    assert layer.spec["accent_word"] is None  # chosen for the old words
    kept = ("layout_id", "photo", "anchor", "price_ref", "format")
    assert all(layer.spec[name] == old[name] for name in kept)


def test_the_same_words_are_no_change() -> None:
    old = spec(subtitle="Con papas")
    typed = {"title": old["title"], "subtitle": "Con papas"}
    assert text_edit._new_layer(slide(old), typed, _kit()) is None


def test_an_optional_text_can_be_removed() -> None:
    layer = text_edit._new_layer(slide(spec(subtitle="Con papas")), {"subtitle": ""}, _kit())
    assert layer is not None and layer.spec["subtitle"] is None


@pytest.mark.parametrize(
    ("texts", "said"),
    [
        ({"title": ""}, "no puede quedar vacío"),
        ({"title": "Shawarma a $18.000"}, "no escribas precios"),
        ({"title": "Pide al 300 123 4567"}, "no escribas teléfonos"),
        ({"title": "Abrimos 8:00"}, "no escribas horas"),
        ({"title": "Ven YA MISMO HOYOTE"}, "mayúsculas"),
        ({"title": "a" * 200}, "como máximo"),
    ],
)
def test_words_that_cannot_go_on_the_image_are_said_why(texts: dict[str, str], said: str) -> None:
    with pytest.raises(text_edit.TextEditRefused, match=said):
        text_edit._new_layer(slide(spec()), texts, _kit())


def test_the_brand_s_forbidden_words_hold_on_the_image_too() -> None:
    kit = _kit().model_copy(update={"banned_words": ("barato",)})
    with pytest.raises(text_edit.TextEditRefused, match="«barato»"):
        text_edit._new_layer(slide(spec()), {"title": "Rico y barato"}, kit)


def test_it_is_composed_over_the_same_photo_with_the_price_already_printed() -> None:
    composer = Composer()
    producer = Producer(composer)
    made_of = slide(spec(price_ref={"product_id": str(uuid4())}), own_photo_key="kept")
    key, params = compose(producer, made_of, {"title": "Hoy sí hay"})
    [request] = composer.requests
    assert request.price_text == PRICE  # what the caption says, not the catalog of today
    assert request.base_sha256 == made_of.base_sha256 and request.base_key == BASE_KEY
    assert key in producer._store.files and BASE_KEY in producer._store.files
    assert params["catalog_price_label"] == PRICE and params["printed"]["price"] is True
    assert params["layer_source"] == "owner_edit" and params["own_photo_key"] == "kept"


@pytest.mark.parametrize(
    ("step", "said"),
    [
        ("refuse_price", text_edit.PRICE_DOES_NOT_FIT_TEXT),
        ("drop_price", text_edit.PRICE_DOES_NOT_FIT_TEXT),
        ("refuse", text_edit.DOES_NOT_FIT_TEXT),
        ("drop_subtitle", text_edit.DOES_NOT_FIT_TEXT),
        ("outage", text_edit.UNAVAILABLE_TEXT),
        ("fatal", text_edit.UNAVAILABLE_TEXT),
    ],
)
def test_a_compose_that_cannot_keep_the_words_or_the_price_writes_nothing(
    step: str, said: str
) -> None:
    producer = Producer(Composer(step))
    made_of = slide(spec(price_ref={"product_id": str(uuid4())}, subtitle="Con papas"))
    with pytest.raises(text_edit.TextEditRefused) as refused:
        compose(producer, made_of, {"title": "Hoy sí hay"})
    assert str(refused.value) == said
    assert list(producer._store.files) == [BASE_KEY]


def test_a_failed_render_is_a_new_job() -> None:
    composer = Composer("transient")
    compose(Producer(composer), slide(spec()), {"title": "Hoy sí hay"})
    first, second = composer.requests
    assert first.job_id() != second.job_id()


def test_a_priced_image_without_its_price_label_is_not_drawn() -> None:
    composer = Composer()
    made_of = slide(spec(price_ref={"product_id": str(uuid4())}), catalog_price_label="")
    with pytest.raises(text_edit.TextEditRefused):
        compose(Producer(composer), made_of, {"title": "Hoy sí hay"})
    assert composer.requests == []


@pytest.mark.parametrize("files", [{}, {BASE_KEY: b"another photo"}])
def test_without_the_photo_it_was_written_over_nothing_is_drawn(
    files: dict[str, bytes],
) -> None:
    composer = Composer()
    producer = Producer(composer, MemoryStore(files))
    with pytest.raises(text_edit.TextEditRefused) as refused:
        compose(producer, slide(spec()), {"title": "Hoy sí hay"})
    assert str(refused.value) == text_edit.PHOTO_GONE_TEXT and composer.requests == []


def test_off_no_image_is_offered(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("QUALIFY_IMAGE_LAYER", raising=False)
    monkeypatch.delenv("QUALIFY_IMAGE_LAYER_TENANTS", raising=False)
    assert text_edit.text_slides(None, tenant_id=TENANT, draft_id=DRAFT) == ()
