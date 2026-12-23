"""m-25017288: the owner's words on a piece's image — what is refused, what the recompose
is made of. Offline: the compositor is a fake, the store is memory, no model anywhere."""

from __future__ import annotations

import hashlib
import time
from types import SimpleNamespace
from typing import Any
from uuid import UUID, uuid4

import pytest
from qualify_creative.brand_system.ported_v0 import BrandVisualSystem
from qualify_creative.brand_system.slots import read_recipe
from qualify_creative.layer_spec.schema import LayerSpec, catalog
from qualify_creative.render.client import RemotionRenderClient, RenderServiceError
from qualify_creative.render.layer_compose import (
    ComposedStill,
    ComposeJobFailed,
    LayerComposeRequest,
    LayerRefused,
)
from qualify_shared.objects.gate import ObjectNotFound

from qualify_api.creative.image_pipeline import style_text_edit, text_edit
from qualify_api.creative.image_pipeline.style_layer import drawable_document

from .test_creative_media_byteplus import MemoryStore, _brief, _kit
from .test_image_layer_run import SEEN
from .test_image_style_run import _style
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
        #: run once while the first still is being drawn
        self.during: Any = None

    def __call__(self, request: LayerComposeRequest, read_media: Any) -> ComposedStill:
        self.requests.append(request)
        assert read_media(request.base_key) == PHOTO
        if self.during is not None:
            during, self.during = self.during, None
            during()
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
        dropped = {
            "drop_price": ["price"],
            "drop_subtitle": ["subtitle"],
            "drop_call_phrase": ["call_phrase"],
        }.get(step, [])
        layout = str(request.spec["layout_id"])
        rendered = "photo_only" if step == "fall_back_to_photo_only" else layout
        return ComposedStill(
            job_id=request.job_id(),
            object_key=request.object_key(),
            png=PHOTO,
            width=1080,
            height=1350,
            layout_requested=layout,
            layout_rendered=rendered,
            anchor=None,
            fallbacks=(),
            report={"layout_rendered": rendered, "dropped_slots": dropped},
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
        (
            {"title": "Abrimos 8:00"},
            "aquí no van horas. Escríbelas en el texto de la publicación, con «Editar texto».",
        ),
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
    made_of = slide(
        spec(price_ref={"product_id": str(uuid4())}), own_photo_key="kept", price_shared="yes"
    )
    key, params = compose(producer, made_of, {"title": "Hoy sí hay"})
    [request] = composer.requests
    assert request.price_text == PRICE  # what the caption says, not the catalog of today
    assert request.base_sha256 == made_of.base_sha256 and request.base_key == BASE_KEY
    assert key in producer._store.files and BASE_KEY in producer._store.files
    assert params["catalog_price_label"] == PRICE and params["printed"]["price"] is True
    assert params["layer_source"] == "owner_edit" and params["own_photo_key"] == "kept"
    assert params["price_shared"] == "yes"


def test_a_warning_the_image_lacked_leaves_its_notice_once_it_says_it() -> None:
    """Of a piece without the brand's style (`style_missed`)."""
    warns = [
        {"text": text, "fits": False, "warning": True, "todays": True}
        for text in ("Contiene maní.", "No la dejes al sol.")
    ]
    made_of = slide(spec(), layer_left_out=warns)
    _key, params = compose(Producer(Composer()), made_of, {"subtitle": "Contiene maní"})
    assert params["layer_left_out"] == warns[1:]
    _key, params = compose(Producer(Composer()), made_of, {"title": "Hoy sí hay"})
    assert params["layer_left_out"] == warns
    made_of = slide(spec(), layer_left_out=warns[:1])
    _key, params = compose(Producer(Composer()), made_of, {"subtitle": "Contiene maní"})
    assert "layer_left_out" not in params


def test_what_the_edited_image_says_is_kept_for_the_notice_of_another_one() -> None:
    """m-25397970: the hours that another image left out may be on this one now."""
    made_of = slide(spec(), layer_says={"texts": ["Tu shawarma"], "hours": ""})
    _key, params = compose(Producer(Composer()), made_of, {"title": "Hoy sí hay"})
    assert "Hoy sí hay" in params["layer_says"]["texts"]
    _key, params = compose(Producer(Composer()), slide(spec()), {"title": "Hoy sí hay"})
    assert "layer_says" not in params


@pytest.mark.parametrize(
    ("step", "said"),
    [
        ("refuse_price", text_edit.PRICE_DOES_NOT_FIT_TEXT),
        ("drop_price", text_edit.PRICE_DOES_NOT_FIT_TEXT),
        ("refuse", text_edit.DOES_NOT_FIT_TEXT),
        ("drop_subtitle", text_edit._NOT_DRAWN_TEXT["subtitle"]),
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


def test_a_render_that_fails_is_not_tried_again_while_the_owner_waits() -> None:
    composer = Composer("transient")
    with pytest.raises(text_edit.TextEditRefused) as refused:
        compose(Producer(composer), slide(spec()), {"title": "Hoy sí hay"})
    assert str(refused.value) == text_edit.UNAVAILABLE_TEXT and len(composer.requests) == 1


def test_the_render_waits_are_short(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, Any] = {}

    def fake(
        client: Any, request: Any, *, read_media: Any, timeout_seconds: float, renew_failed: bool
    ) -> None:
        seen.update(client=client, wait=timeout_seconds, renew=renew_failed)

    monkeypatch.setattr(text_edit, "compose_layer", fake)
    producer = SimpleNamespace(_remotion=SimpleNamespace(client=RemotionRenderClient("http://r")))
    text_edit._bounded_composer(producer)(None, None)
    assert seen["wait"] == text_edit.RENDER_WAIT_SECONDS <= 30 and seen["renew"]
    assert seen["client"]._timeout == text_edit.RENDER_REQUEST_SECONDS <= 15


@pytest.mark.parametrize("before", [[], ["call_phrase"]])
def test_an_invitation_that_would_not_be_drawn_is_refused(before: list[str]) -> None:
    made_of = slide(spec(call_phrase="Pide ya"), compose_dropped_slots=before)
    producer = Producer(Composer("drop_call_phrase"))
    with pytest.raises(text_edit.TextEditRefused, match="invitación a comprar no cabe"):
        compose(producer, made_of, {"call_phrase": "Pídelo hoy"})
    assert list(producer._store.files) == [BASE_KEY]


def test_a_text_left_as_it_was_and_never_drawn_does_not_block_the_change() -> None:
    made_of = slide(spec(call_phrase="Pide ya"), compose_dropped_slots=["call_phrase"])
    compose(Producer(Composer("drop_call_phrase")), made_of, {"title": "Hoy sí hay"})


def test_a_fallback_design_without_room_for_a_text_does_not_lose_it_silently() -> None:
    made_of = slide(spec(subtitle="Con papas"), compose_layout_rendered="plate")
    producer = Producer(Composer("fall_back_to_photo_only"))
    with pytest.raises(text_edit.TextEditRefused, match="no cabe en la imagen"):
        compose(producer, made_of, {"title": "Hoy sí hay"})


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


@pytest.mark.parametrize(
    ("error", "said"),
    [
        (FileNotFoundError("k"), text_edit.PHOTO_GONE_TEXT),
        (ObjectNotFound("k"), text_edit.PHOTO_GONE_TEXT),
        (ConnectionError("storage down"), text_edit.PHOTO_UNREADABLE_TEXT),
        (RuntimeError("throttled"), text_edit.PHOTO_UNREADABLE_TEXT),
    ],
)
def test_only_a_missing_photo_is_said_to_be_gone(error: Exception, said: str) -> None:
    class Store(MemoryStore):
        def read(self, key: str) -> bytes:
            raise error

    composer = Composer()
    with pytest.raises(text_edit.TextEditRefused) as refused:
        compose(Producer(composer, Store()), slide(spec()), {"title": "Hoy sí hay"})
    assert str(refused.value) == said and composer.requests == []


def test_off_no_image_is_offered(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("QUALIFY_IMAGE_LAYER", raising=False)
    monkeypatch.delenv("QUALIFY_IMAGE_LAYER_TENANTS", raising=False)
    assert text_edit.text_slides(None, None, tenant_id=TENANT, draft_id=DRAFT) == ()


# -- approving without saying what was seen (m-25384385) -------------------------------


@pytest.mark.parametrize("composer", ["layer_still", "brand_still"])
def test_a_missing_seen_is_refused_only_for_composed_stills(composer: str) -> None:
    draft = SimpleNamespace(active_version_id=None)

    def asset(params: dict) -> SimpleNamespace:
        return SimpleNamespace(position=0, object_key="t/x/1.jpg", version_id=None, params=params)

    stills = [asset({"composer": composer})]
    with pytest.raises(text_edit.ApprovalUnseen) as refused:
        text_edit._require_seen(draft, stills, None)
    assert refused.value.detail == text_edit.SEEN_CHANGED_TEXT
    text_edit._require_seen(draft, stills, text_edit.images_seen(stills))
    for without in ([], [asset({})], [asset({"composer": "video_text"})]):
        text_edit._require_seen(draft, without, None)
        text_edit._require_seen(draft, without, "")


@pytest.mark.parametrize("composer", ["layer_still", "brand_still"])
def test_a_screen_that_saw_only_the_cover_approves_no_changed_carousel(composer: str) -> None:
    draft = SimpleNamespace(active_version_id=None)

    def asset(position: int, **params: str) -> SimpleNamespace:
        return SimpleNamespace(
            position=position,
            object_key=f"t/x/{position}.jpg",
            version_id=None,
            params={"composer": composer, **params},
        )

    single, carousel = [asset(0)], [asset(0), asset(1)]
    assert text_edit.cover_seen(single) == (text_edit.images_seen(single), single[0])
    token, still = text_edit.cover_seen(carousel)
    assert token.startswith(text_edit.COVER_ONLY) and still is None
    text_edit._require_seen(draft, carousel, token)
    edited = [asset(0), asset(1, layer_source=text_edit.OWNER_EDIT)]
    for seen, shown, said in (
        (token, edited, text_edit.OPEN_IT_TEXT),
        (token, single, text_edit.SEEN_CHANGED_TEXT),
        (token, [asset(0), asset(2)], text_edit.SEEN_CHANGED_TEXT),
    ):
        with pytest.raises(text_edit.ApprovalUnseen) as refused:
            text_edit._require_seen(draft, shown, seen)
        assert refused.value.detail == said


def test_an_unchanged_carousel_of_an_older_shape_matches_its_own_card() -> None:
    """No composer, no object key, no version: the card and the gate read the same rows."""
    draft = SimpleNamespace(active_version_id=None)
    rows = [
        SimpleNamespace(
            position=n, object_key=None, media_url=f"m/{n}.jpg", version_id=None, params=None
        )
        for n in (1, 0)
    ]
    text_edit._require_seen(draft, rows, text_edit.cover_seen(rows[::-1])[0])


@pytest.mark.parametrize("unit", ["a", "a.", "ab-"])
def test_a_huge_text_is_refused_on_its_length_at_once(unit: str) -> None:
    """Some of the rules take seconds over a very long text: the length is asked first."""
    huge = (unit * 100_000)[:100_000]
    started = time.monotonic()
    with pytest.raises(text_edit.TextEditRefused, match="Título: admite como máximo"):
        text_edit._new_layer(slide(spec()), dict.fromkeys(text_edit.SLOTS, huge), _kit())
    assert time.monotonic() - started < 1


@pytest.mark.parametrize("unit", ["a", "a.", "ab-"])
def test_a_huge_text_on_a_styled_image_is_refused_at_once(unit: str) -> None:
    system = BrandVisualSystem.model_validate(drawable_document(_style()))
    slots = read_recipe(system, "product_hero")
    design = style_text_edit.Design(_style(), drawable_document(_style()), system, slots)
    made_of = slide({"content": {"product": {"title": "Silla|Nogal"}}})
    huge = (unit * 100_000)[:100_000]
    texts = {f.name: huge for f in style_text_edit.fields(design, made_of.spec)}
    started = time.monotonic()
    with pytest.raises(text_edit.TextEditRefused, match="admite como máximo"):
        # no producer and no brief: it is refused before anything is read
        style_text_edit.new_edit(
            None,
            tenant_id=TENANT,
            draft_id=DRAFT,
            slide=made_of,
            design=design,
            texts=texts,
            kit=_kit(),
            brief=None,
        )
    assert texts and time.monotonic() - started < 1


def test_a_printed_title_over_the_limit_stays_when_another_text_changes() -> None:
    """A script face takes fewer characters than the layer does: the field shows that limit,
    and what is already printed can still be kept."""
    long = "Tu shawarma, recién hecho"
    made_of = slide(spec(title=long, call_phrase="Pide ya"))
    kit = _kit().model_copy(update={"font_heading": catalog()["script_families"][0]})
    offered = {s.name: s for s in text_edit._slots(made_of.spec, kit.typeface)}
    assert len(long) > offered["title"].max_chars
    layer = text_edit._new_layer(made_of, {"title": long, "call_phrase": "Pide hoy"}, kit)
    assert layer is not None and layer.spec["title"] == long
    with pytest.raises(text_edit.TextEditRefused, match="Título: admite como máximo"):
        text_edit._new_layer(made_of, {"title": long + "!"}, kit)
