"""m-25192166: a new piece drawn with the brand's active style. Off, or with no style, nothing
changes; on, one recipe with its texts is measured, drawn and pinned; whatever fails becomes
today's piece over the same photo, with its reason stored and nothing paid twice. Offline: the
vendor, Claude and the render service are fakes, and the business's data comes from `Context`."""

from __future__ import annotations

import base64
import copy
import json
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime
from decimal import Decimal
from types import SimpleNamespace
from typing import Any
from uuid import UUID, uuid4

import pytest
from qualify_creative.brand_system.render_gate import PieceReport
from qualify_creative.enums import AdImageMode, ContentFormat, ContentKind
from qualify_creative.layer_spec import LayerSpec
from qualify_creative.render.brand_still import (
    BrandStillJobFailed,
    BrandStillRefused,
    BrandStillRequest,
    ComposedBrandStill,
)

from qualify_api import claude_tools
from qualify_api.creative import pipeline
from qualify_api.creative.brand_references import BrandReferencesSet
from qualify_api.creative.brand_style import ActiveStyle, StyleAssetGone, StyleVersion
from qualify_api.creative.image_pipeline import style_run
from qualify_api.creative.image_pipeline.compose_run import RenderWait
from qualify_api.creative.image_pipeline.layer import BusinessFacts, CatalogProduct
from qualify_api.creative.image_pipeline.style_context import STYLE_FALLBACK_PARAM, StyleFacts
from qualify_api.creative.image_pipeline.style_layer import (
    StyleLayerRequest,
    StyleLayerResult,
    write_style_texts,
)
from qualify_api.creative.media import MediaOutcome, MediaUsage, TextStyle
from qualify_api.creative.pipeline import CheckpointRouter

from .test_creative_media_byteplus import (
    BUDGET,
    COPY,
    SEEDREAM_MODEL,
    TENANT_ID,
    MemoryStore,
    _brief,
    _kit,
)
from .test_image_layer_run import Composer, JsonCheckpoints, Writer, _wire
from .test_own_photo import Gallery, _own_brief
from .test_style_layer import PROPOSAL, FakeClient, _ported, _response
from .test_v9_flyer_consumer import (  # noqa: F401 - `no_generation` is autouse
    PHOTO,
    Capture,
    _producer,
    no_generation,
)

KEY = f"t/{TENANT_ID}/catalog/p/photo.jpg"
LOGO = f"t/{TENANT_ID}/brand/logo.png"
CUT = f"t/{TENANT_ID}/cutouts/c.webp"
LOGO_BYTES = b"\x89PNG\r\n\x1a\n the brand's logo"
CUT_BYTES = b"RIFF0000WEBP the product, cut out"
CHAIR = CatalogProduct(UUID(int=4), "Silla Nogal", has_price=True, price_text="$22.000")
FACTS = BusinessFacts(location="Calle 10 #4-20", hours="8 am a 6 pm", payment="Nequi")
HERO: dict[str, Any] = {
    "receta": "product_hero",
    "product__title": {"linea_1": "Silla Nogal", "linea_2": "para leer"},
    "product__description": "Con asiento ancho y respaldo curvo.",
    "product__stamp": {"grande": "45", "chico": "cm"},
}


def _style(**over: Any) -> ActiveStyle:
    values: dict[str, Any] = {
        "version_id": uuid4(),
        "name": "Azul taller",
        "style_family": "retro",
        "schema_version": "v1",
        "library_version": 2,
        "doc": copy.deepcopy(PROPOSAL),
        "since": datetime(2026, 1, 1, tzinfo=UTC),
    }
    return ActiveStyle(**{**values, **over})


class Context:
    """Stands for `DbStyleContext`, counting what it is asked."""

    def __init__(self, style: StyleVersion | None, **over: Any) -> None:
        self.style = style
        self.cut = over.get("cut")
        self.gone = over.get("gone", False)
        self.asked: list[str] = []

    def style_of(self, tenant: UUID, brand: UUID, draft: UUID) -> StyleVersion | None:
        self.asked.append("style_of")
        return self.style

    def version(self, tenant: UUID, brand: UUID, version_id: UUID) -> StyleVersion:
        self.asked.append(f"version {version_id}")
        assert self.style is not None
        return replace(self.style, version_id=version_id)

    def facts(self, tenant: UUID, brand: UUID, product: UUID | None) -> StyleFacts:
        self.asked.append("facts")
        return StyleFacts("muebles", "Asiento de 45 cm, ancho, con respaldo curvo.", "COP")

    def files(self, tenant: UUID, brand: UUID, ids: list[str]) -> dict[str, str]:
        if self.gone:
            raise StyleAssetGone(ids[0])
        return dict.fromkeys(ids, KEY)

    def cutout(self, tenant: UUID, brand: UUID, key: str) -> Any:
        self.asked.append("cutout")
        return self.cut


def _report(recipe: str, fmt: str, **over: Any) -> PieceReport:
    layout = {
        "logo": (400, 300, 200, 80),
        "product": None,
        "photo": None,
        "smallest_text_px": 40,
        "texts": [],
        "overlaps": [],
        "ornaments": [],
    }
    values = {
        "piece": recipe,
        "price_drawn": True,
        "smallest_text_scale": 1,
        "format": fmt,
        "layout": layout,
    }
    return PieceReport.model_validate({**values, **over})


class Still:
    """Stands for the render service: `script` says what each call answers."""

    def __init__(self, *script: Any, fmt: str = "4:5") -> None:
        self.script, self.fmt = list(script), fmt
        self.requests: list[BrandStillRequest] = []
        self.assets: list[dict[str, bytes]] = []

    def __call__(self, request: BrandStillRequest, read_asset: Any) -> ComposedBrandStill:
        self.requests.append(request)
        self.assets.append({i: read_asset(i)[0] for i in _ids(request.content)})
        step = self.script.pop(0) if self.script else {}
        if isinstance(step, Exception):
            raise step
        return ComposedBrandStill(
            job_id=request.job_id(),
            object_key="render/x.png",
            png=b"styled:" + request.job_id().encode()[:12],
            width=1080,
            height=1350,
            report={},
            piece_report=_report(request.recipe, self.fmt, **step),
            provenance={"engine_revision": 7},
        )


def _ids(node: Any) -> list[str]:
    if isinstance(node, dict):
        return [i for value in node.values() for i in _ids(value)]
    if isinstance(node, list):
        return [i for value in node for i in _ids(value)]
    return [node.removeprefix("asset://")] if str(node).startswith("asset://") else []


class Claude:
    """The real `write_style_texts` over a fake client: one answer per call."""

    def __init__(self, *answers: Any) -> None:
        self.client = FakeClient(*answers)
        self.requests: list[StyleLayerRequest] = []

    def __call__(self, request: StyleLayerRequest, *, budget: Any) -> StyleLayerResult:
        self.requests.append(request)
        return write_style_texts(
            request, api_key="k", budget=budget, client_factory=lambda _key: self.client
        )


class Priced(Writer):
    """Today's layer writer, with the catalog price the piece asks for."""

    def __call__(self, request: Any, *, budget: Any) -> Any:
        result = super().__call__(request, budget=budget)
        if not request.price_line:
            return result
        priced = next(p for p in request.products if p.has_price)
        ref = {"price_ref": {"product_id": str(priced.product_id)}}
        specs = {
            p: LayerSpec.model_validate({**s.model_dump(mode="json"), **ref})
            for p, s in result.specs.items()
        }
        return replace(result, specs=specs)


class Scene:
    """One producer with its fakes, and the pieces it makes."""

    def __init__(
        self,
        monkeypatch: pytest.MonkeyPatch,
        *answers: Any,
        context: Context | None = None,
        still: Still | None = None,
        brief: Any = None,
        products: tuple[CatalogProduct, ...] = (CHAIR,),
        kit: Any = None,
    ) -> None:
        self.patch = monkeypatch
        self.files = MemoryStore({KEY: PHOTO, LOGO: LOGO_BYTES, CUT: CUT_BYTES})
        self.vendor = Capture()
        self.producer = _producer(self.files, seedream=self.vendor)
        monkeypatch.setattr(self.producer, "_text_style", lambda *args: TextStyle())
        self.claims: list[dict[str, Any]] = []
        self.layer = Priced()
        self.composer: Composer = _wire(self.producer, self.layer, self.claims)
        self.producer._layer_context = lambda *args: (FACTS, products)
        self.producer._own_photo_refs = Gallery()
        self.context = context if context is not None else Context(_style())
        self.producer._style_context = self.context
        self.claude = Claude(*(answers or (_response(copy.deepcopy(HERO)),)))
        self.producer._style_writer = self.claude
        self.still = still or Still()
        self.producer._style_composer = self.still
        self.brief = brief or flyer()
        self.kit = kit or _kit().model_copy(update={"logo_asset_key": LOGO})
        self.draft, self.tenant = uuid4(), TENANT_ID

    def make(self) -> Any:
        refs = BrandReferencesSet(block_version=9)
        self.producer._preflight_brand_references(self.brief, self.kit, refs)
        return self.producer.produce(
            tenant_id=self.tenant,
            draft_id=self.draft,
            brief=self.brief,
            kit=self.kit,
            copy=COPY,
            budget=BUDGET,
            brand_references=refs,
        )

    def in_queue(self, rows: JsonCheckpoints) -> Any:
        """One preparation pass, as after a restart: a new router over the same steps."""
        router = self.producer._router
        inner = router.router if isinstance(router, CheckpointRouter) else router
        self.producer._router = CheckpointRouter(inner, rows, self.files)
        self.patch.setattr(pipeline, "PipelineStore", lambda: rows)
        run = pipeline.Preparation(TENANT_ID, self.draft, 1, "generation", uuid4(), 1)
        with pipeline.preparing(run):
            return self.make()


def flyer(fmt: ContentFormat = ContentFormat.FEED_4_5, **media: Any) -> Any:
    values = {
        "product_keys": (KEY,),
        "ad_mode": AdImageMode.PRODUCT,
        "price_line": "$22.000",
        "brand_application_version": 2,
        "resource_plan_version": 2,
    }
    brief = _brief(ContentKind.STATIC_FLYER, fmt, **{**values, **media})
    return brief.model_copy(update={"product_ref": "Silla Nogal"})


@pytest.fixture(autouse=True)
def on(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("QUALIFY_IMAGE_LAYER", "on")
    monkeypatch.setenv("QUALIFY_BRAND_STYLE", str(TENANT_ID))
    monkeypatch.setattr(style_run, "to_meta_jpeg", lambda data: data)
    monkeypatch.setattr(claude_tools, "_consumption_sink", lambda row: None)  # no database


def _missed(outcome: Any) -> str | None:
    return (outcome.media[0].params.get(STYLE_FALLBACK_PARAM) or {}).get("code")


def _generic(outcome: Any) -> bool:
    [write] = outcome.media
    return write.params["composer"] == "layer_still" and write.layer.style_version_id is None


# -- the styled piece ----------------------------------------------------------------------


def test_a_new_image_is_drawn_with_the_style_and_keeps_every_pin(monkeypatch) -> None:
    scene = Scene(monkeypatch)
    outcome = scene.make()
    assert outcome.failure is None
    [write] = outcome.media
    layer, version = write.layer, scene.context.style
    assert write.params["composer"] == "brand_still" and _missed(outcome) is None
    assert (layer.layout_id, layer.layout_version) == ("product_hero", 1)
    assert layer.style_version_id == version.version_id
    assert (layer.recipe_variant_id, layer.recipe_library_version) == ("product_hero.side", 2)
    assert layer.prompt_version == "capa-estilo-v2" and layer.model_id == "claude-sonnet-5-5"
    assert write.model_id == SEEDREAM_MODEL  # the photo's, not the text's
    # the price is the catalog's, whole; the photo and the logo are named by their bytes
    drawn = scene.still.requests[0].content
    assert drawn["product"]["price"] == {"amount": "22.000", "symbol": "$", "code": "COP"}
    assert set(scene.still.assets[0].values()) == {PHOTO, LOGO_BYTES}
    assert {f["role"] for f in layer.spec["files"].values()} == {"photo", "logo"}
    assert layer.spec["content"] == drawn
    # today's layer was neither asked nor drawn
    assert scene.layer.requests == [] and scene.composer.requests == []
    assert scene.files.files[write.object_key].startswith(b"styled:")
    # the choice and its check are booked with the piece
    models = [u.model_id for u in outcome.usage]
    assert models.count("claude-sonnet-5-5") == models.count("claude-haiku-5-5") == 1


def test_two_photos_are_two_render_jobs(monkeypatch) -> None:
    jobs = set()
    version = uuid4()
    for photo in (PHOTO, PHOTO + b"other"):
        scene = Scene(monkeypatch, context=Context(_style(version_id=version)))
        scene.draft = UUID(int=9)
        monkeypatch.setattr(
            scene.vendor,
            "generate",
            _answering(scene.vendor, photo),
        )
        scene.make()
        jobs.add(scene.still.requests[0].job_id())
    assert len(jobs) == 2


def _answering(vendor: Capture, photo: bytes) -> Callable[..., Any]:
    real = vendor.generate

    def generate(request: Any, *, api_key: Any) -> Any:
        return replace(real(request, api_key=api_key), payload={"images": [photo]})

    return generate


def test_a_ported_style_has_no_library(monkeypatch) -> None:
    blocks = [
        {"type": "logo", "box": [0.06, 0.04, 0.2, 0.1], "slot": "brand.logo"},
        {"type": "product", "box": [0.1, 0.45, 0.8, 0.4]},
        {
            "type": "text_stack",
            "box": [0.08, 0.15, 0.84, 0.28],
            "items": [
                {"type": "headline", "slot": "product.title", "size": 120},
                {"type": "price", "slot": "product.price", "size": 110},
            ],
        },
    ]
    style = _ported(product_hero={"format": "4:5", "blocks": blocks})
    answer = {k: HERO[k] for k in ("receta", "product__title")}
    still = Still({"layout": None})  # measured only for the styles of a library
    scene = Scene(monkeypatch, _response(answer), context=Context(style), still=still)
    [write] = scene.make().media
    assert write.params["composer"] == "brand_still"
    assert write.layer.recipe_library_version is None


def test_the_approved_cutout_is_drawn_and_shown_to_claude(monkeypatch) -> None:
    cut = SimpleNamespace(
        id=uuid4(), object_key=CUT, is_outline=False, source_object_key=KEY, outline=None
    )
    scene = Scene(monkeypatch, context=Context(_style(), cut=cut))
    [write] = scene.make().media
    assert write.layer.cutout_id == cut.id
    assert scene.still.requests[0].content["product"]["cutout"] is True
    assert set(scene.still.assets[0].values()) == {CUT_BYTES, LOGO_BYTES}
    shown = scene.claude.requests[0].base.slides[0]
    assert shown.photo == CUT_BYTES and shown.owner_photo
    assert len(scene.vendor.requests) == 1  # the scene is still generated: the founder's call


def test_a_piece_over_the_owners_own_place_keeps_its_photo(monkeypatch) -> None:
    cut = SimpleNamespace(
        id=uuid4(), object_key=CUT, is_outline=False, source_object_key=KEY, outline=None
    )
    scene = Scene(
        monkeypatch,
        context=Context(_style(), cut=cut),
        brief=flyer(background_key=KEY, ad_mode=AdImageMode.BOTH),
    )
    [write] = scene.make().media
    assert write.layer.cutout_id is None and "cutout" not in scene.context.asked


def test_my_photo_takes_the_style_with_no_image_model(monkeypatch) -> None:
    brief = _own_brief().model_copy(update={"product_ref": "Silla Nogal"})
    answer = {k: v for k, v in HERO.items()}
    redrawn = SimpleNamespace(
        id=uuid4(), object_key=CUT, is_outline=False, source_object_key=KEY, outline=None
    )
    scene = Scene(
        monkeypatch, _response(answer), brief=brief, context=Context(_style(), cut=redrawn)
    )
    outcome = scene.make()
    assert outcome.failure is None and scene.vendor.requests == []
    [write] = outcome.media
    assert write.params["composer"] == "brand_still" and write.ai_generated is False
    assert (
        write.params["own_photo_key"] == KEY and write.base_media_ref == brief.media.own_photo_ref
    )
    # a cutout redrawn by an image model is not the owner's photo
    assert write.layer.cutout_id is None
    assert {f["key"] for f in write.layer.spec["files"].values()} == {KEY, LOGO}


def test_a_logo_inside_the_scene_is_still_drawn_by_the_style(monkeypatch) -> None:
    scene = Scene(monkeypatch, brief=flyer(brand_logo_in_scene=True))
    scene.make()
    assert LOGO_BYTES in scene.still.assets[0].values()


def test_invented_letters_make_the_photo_again_once(monkeypatch) -> None:
    answer = _response(copy.deepcopy(HERO), foto_con_letras_inventadas=True)
    scene = Scene(monkeypatch, answer)
    outcome = scene.make()
    assert outcome.failure is None and _missed(outcome) is None
    assert len(scene.vendor.requests) == 2 and len(scene.claims) == 1
    assert len(scene.claude.requests) == 1  # the texts stay


# -- nothing changes without it ------------------------------------------------------------


def _facts_of(scene: Scene, outcome: Any) -> str:
    """Everything a piece leaves behind."""
    return json.dumps(
        [
            [
                {k: v for k, v in vars(w).items() if k not in ("layer", "base")}
                | {"layer": w.layer and w.layer.as_json()}
                for w in outcome.media
            ],
            [vars(u) for u in outcome.usage],
            sorted((k, base64.b64encode(v).decode()) for k, v in scene.files.files.items()),
            [r.params for r in scene.vendor.requests],
        ],
        default=str,
    )


@pytest.mark.parametrize("why", ["off", "other tenant", "no style"])
def test_without_a_style_the_piece_is_today_s(monkeypatch, why: str) -> None:
    if why != "no style":
        monkeypatch.setenv("QUALIFY_BRAND_STYLE", "off" if why == "off" else str(uuid4()))
    scene = Scene(monkeypatch, context=Context(None))
    scene.draft = UUID(int=9)
    seen = _facts_of(scene, scene.make())

    from qualify_api.creative.image_pipeline import compose

    monkeypatch.setattr(compose, "plan_style", lambda *a, **k: None)  # the code before
    before = Scene(monkeypatch, context=Context(None))
    before.draft = scene.draft
    assert seen == _facts_of(before, before.make())
    assert scene.context.asked == (["style_of"] if why == "no style" else [])
    assert scene.claude.requests == [] and scene.still.requests == []
    assert STYLE_FALLBACK_PARAM not in seen


def test_off_saves_no_step_in_the_queue(monkeypatch) -> None:
    monkeypatch.delenv("QUALIFY_BRAND_STYLE")
    rows = JsonCheckpoints()
    scene = Scene(monkeypatch)
    scene.in_queue(rows)
    assert style_run.STYLE_DECISION_STEP not in rows.rows and scene.context.asked == []


@pytest.mark.parametrize("kind", ["carousel", "reel"])
def test_a_gallery_and_a_reel_have_no_style(monkeypatch, kind: str) -> None:
    brief = flyer(carousel=True) if kind == "carousel" else flyer()
    if kind == "reel":
        brief = brief.model_copy(update={"format": ContentFormat.REELS_9_16})
    plan = style_run.plan_style(
        SimpleNamespace(),
        tenant_id=TENANT_ID,
        draft_id=uuid4(),
        brief=brief,
        copy=COPY,
        brand_name="Taller",
        logo_key=None,
    )
    assert plan is None


# -- every failure is today's piece ---------------------------------------------------------


def test_a_square_piece_has_no_recipe_and_nothing_is_paid_for_it(monkeypatch) -> None:
    scene = Scene(monkeypatch, brief=flyer(ContentFormat.FEED_1_1))
    outcome = scene.make()
    assert _generic(outcome) and _missed(outcome) == style_run.NO_RECIPE
    assert scene.claude.requests == [] and len(scene.vendor.requests) == 1


def test_a_price_too_long_is_found_before_any_paid_call(monkeypatch) -> None:
    asked: list[int] = []
    long = "$1.122.000.000.000"
    chair = replace(CHAIR, price_text=long)
    scene = Scene(monkeypatch, products=(chair,), brief=flyer(price_line=long))
    real = style_run.content_problems

    def measured(*args: Any) -> list[str]:
        asked.append(len(scene.vendor.requests) + len(scene.claude.requests))
        return real(*args)

    monkeypatch.setattr(style_run, "content_problems", measured)
    outcome = scene.make()
    assert _generic(outcome) and _missed(outcome) == style_run.DOES_NOT_FIT
    assert asked and set(asked) == {0} and scene.claude.requests == []


@pytest.mark.parametrize("what", ["style photo", "logo", "cutout"])
def test_a_missing_file_is_found_before_the_photo_is_paid(monkeypatch, what: str) -> None:
    doc = copy.deepcopy(PROPOSAL)
    cut = None
    if what == "style photo":
        doc["background"] = {"variant": "pattern", "image": f"asset://{uuid4()}"}
    if what == "cutout":
        cut = SimpleNamespace(
            id=uuid4(), object_key="gone", is_outline=False, source_object_key=KEY, outline=None
        )
    context = Context(_style(doc=doc), gone=what == "style photo", cut=cut)
    scene = Scene(monkeypatch, context=context)
    if what == "logo":
        del scene.files.files[LOGO]
        scene.brief = flyer(brand_logo_in_scene=True)
    outcome = scene.make()
    assert outcome.failure is None and _generic(outcome)
    assert _missed(outcome) == style_run.FILE_MISSING and scene.claude.requests == []


def test_refused_texts_leave_today_s_piece_with_its_whole_budget(monkeypatch) -> None:
    scene = Scene(monkeypatch, _response(None), _response(None))
    outcome = scene.make()
    assert _generic(outcome) and _missed(outcome) == style_run.TEXTS_REFUSED
    assert len(scene.vendor.requests) == 1  # over the same photo
    spent = sum((u.cost_usd for u in outcome.usage if "claude" in u.model_id), Decimal(0))
    assert scene.layer.budgets[0].spent_usd == spent > 0  # charged to the piece's one cap


@pytest.mark.parametrize(
    ("answers", "code", "calls"),
    [
        ([BrandStillRefused("invalid_parameters", 422, "no")], "render_failed", 1),
        ([BrandStillJobFailed("render_error", 500, "crash")] * 3, "render_failed", 3),
        ([{"price_drawn": False}], "drawing_refused", 1),
        ([{"smallest_text_scale": 0.2}] * 2, "drawing_refused", 2),
    ],
)
def test_a_bad_drawing_is_today_s_piece(
    monkeypatch: pytest.MonkeyPatch, answers: list[Any], code: str, calls: int
) -> None:
    hero = [_response(copy.deepcopy(HERO)) for _ in range(2)]
    scene = Scene(monkeypatch, *hero, still=Still(*answers))
    outcome = scene.make()
    assert _generic(outcome) and _missed(outcome) == code
    assert len(scene.still.requests) == calls and len(scene.vendor.requests) == 1


def test_a_drawing_with_small_text_is_written_once_more(monkeypatch) -> None:
    shorter = {**copy.deepcopy(HERO), "product__title": {"linea_1": "Silla", "linea_2": "Nogal"}}
    scene = Scene(
        monkeypatch,
        _response(copy.deepcopy(HERO)),
        _response(shorter),
        still=Still({"smallest_text_scale": 0.2}),
    )
    outcome = scene.make()
    [write] = outcome.media
    assert write.params["composer"] == "brand_still"
    assert write.layer.prompt_version == "capa-estilo-v2+reescritura"
    assert "shrank" in scene.claude.requests[1].base.rewrite_note
    assert scene.still.requests[1].content["product"]["title"] == "Silla|Nogal"


def test_a_recipe_where_the_price_does_not_fit_is_chosen_again(monkeypatch) -> None:
    """Checked before the drawing: the first choice is never sent to the render service."""
    price = "$22.000.000.000"  # one recipe of the two takes 9 characters, the other 16
    other = {k: v for k, v in HERO.items() if k != "product__stamp"} | {"receta": "product_alt"}
    scene = Scene(
        monkeypatch,
        _response(copy.deepcopy(HERO)),
        _response(other),
        products=(replace(CHAIR, price_text=price),),
        brief=flyer(price_line=price),
    )
    [write] = scene.make().media
    assert write.layer.recipe_variant_id == "product_hero.center"
    assert [r.recipe for r in scene.still.requests] == ["product_alt"]


def test_an_unknown_error_is_today_s_piece(monkeypatch) -> None:
    scene = Scene(monkeypatch)

    def broken(*args: Any) -> Any:
        raise RuntimeError("the brand's own words")

    monkeypatch.setattr(style_run, "_fitted", broken)
    outcome = scene.make()
    assert _generic(outcome) and _missed(outcome) == style_run.FAILED
    assert "own words" not in json.dumps(outcome.media[0].params[STYLE_FALLBACK_PARAM])


def test_a_file_that_cannot_be_stored_fails_as_today(monkeypatch) -> None:
    scene = Scene(monkeypatch)

    def keep(tenant: UUID, key: str, data: bytes, content_type: str) -> bool:
        scene.files.write(key, data)
        return not data.startswith(b"styled:")

    monkeypatch.setattr(scene.files, "keep", keep, raising=False)
    outcome = scene.make()
    assert outcome.failure is not None and scene.layer.requests == []


# -- the queue ------------------------------------------------------------------------------


def test_a_replay_pays_nothing_twice(monkeypatch) -> None:
    rows = JsonCheckpoints()
    scene = Scene(monkeypatch)
    first = scene.in_queue(rows)
    again = scene.in_queue(rows)
    assert len(scene.claude.requests) == len(scene.vendor.requests) == 1
    assert len(scene.still.requests) == 1
    assert again.media[0].object_key == first.media[0].object_key
    assert again.media[0].layer == first.media[0].layer
    assert again.media[0].params == first.media[0].params
    assert [u.cost_usd for u in again.usage] == [u.cost_usd for u in first.usage]


def test_a_replay_of_a_fallback_pays_nothing_twice(monkeypatch) -> None:
    rows = JsonCheckpoints()
    scene = Scene(
        monkeypatch, still=Still(*[BrandStillJobFailed("render_error", 500, "crash")] * 3)
    )
    first = scene.in_queue(rows)
    again = scene.in_queue(rows)
    assert _missed(first) == _missed(again) == style_run.RENDER_FAILED
    assert len(scene.claude.requests) == len(scene.layer.requests) == 1
    assert len(scene.vendor.requests) == 1 and len(scene.still.requests) == 3
    assert scene.layer.budgets[0].spent_usd > 0


def test_a_style_changed_in_the_middle_does_not_change_the_piece(monkeypatch) -> None:
    rows = JsonCheckpoints()
    scene = Scene(monkeypatch, still=Still(ConnectionError("down")))
    decided = scene.context.style.version_id
    with pytest.raises(RenderWait):
        scene.in_queue(rows)
    scene.context.style = _style()  # the owner activates another one while the piece waits
    outcome = scene.in_queue(rows)
    assert outcome.media[0].layer.style_version_id == decided
    assert len(scene.claude.requests) == len(scene.vendor.requests) == 1


@pytest.mark.parametrize("before", ["no style", "no recipe"])
def test_the_decision_is_taken_once(monkeypatch, before: str) -> None:
    rows = JsonCheckpoints()
    brief = flyer() if before == "no style" else flyer(ContentFormat.FEED_1_1)
    context = Context(None if before == "no style" else _style())
    scene = Scene(monkeypatch, context=context, brief=brief)
    first = scene.in_queue(rows)
    context.style, scene.brief = _style(), flyer(brief.format)
    again = scene.in_queue(rows)
    assert _generic(again) and _missed(first) == _missed(again)
    assert context.asked.count("style_of") == 1 and scene.claude.requests == []


def test_a_call_left_in_flight_is_never_paid_again(monkeypatch) -> None:
    rows = JsonCheckpoints()
    rows.rows[style_run.STYLE_TEXT_STEPS[0]] = {
        "request": {},
        "job_id": None,
        "result": None,
        "error": "in_flight",
    }
    scene = Scene(monkeypatch)
    outcome = scene.in_queue(rows)
    assert scene.claude.requests == [] and _missed(outcome) == style_run.TEXTS_REFUSED


# -- the spend of a piece whose style cannot be pinned ----------------------------------------


@pytest.mark.parametrize("styled", [True, False])
def test_a_refused_pin_keeps_the_spend_recorded(monkeypatch, styled: bool) -> None:
    """`record_layers` refuses the whole write, usage included: the failure records it again.
    Any other piece fails as it always did."""
    from qualify_api.creative.layer_store import LayerWriteRefused

    from . import test_content_service as content

    class Refusing(content.InMemoryRepository):
        def finish_generation(self, **kw: Any) -> None:
            if kw.get("media"):
                raise LayerWriteRefused("slide 0 pins a style that is not the brand's")
            super().finish_generation(**kw)

    [media] = Scene(monkeypatch).make().media
    if not styled:
        media = replace(media, layer=replace(media.layer, style_version_id=None))
    spent = MediaUsage(
        provider="seedream",
        model_id=SEEDREAM_MODEL,
        unit="piece",
        quantity=1,
        cost_usd=Decimal("0.04"),
    )
    service, repo, _ = content.make_service(
        router=content.FakeRouter([content.ok_outcome(content.copy_dict("Hola"))]),
        kit=content.make_kit(),
        voice=content.make_voice(),
        media=content.FakeMedia(MediaOutcome(media=(media,), usage=(spent,))),
        repo=Refusing(),
    )
    brief = content.make_brief(variants=1, kind=ContentKind.STATIC_FLYER)
    draft = repo.seed_draft(brief)
    service.run_generation(tenant_id=content.TENANT_ID, draft_id=draft)
    assert repo.drafts[draft].status == "failed" and repo.media.get(draft) is None
    booked = [u.cost_usd for u in repo.usage if u.model_id == SEEDREAM_MODEL]
    assert booked == ([Decimal("0.04")] if styled else [])
    assert (repo.spend_added >= Decimal("0.04")) is styled
