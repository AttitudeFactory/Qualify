"""`db`-marked tests of the brand's style in a generation (m-25192166): what `DbStyleContext`
reads, which style a piece takes, and a produced piece stored with every pin — against Postgres,
with the vendor, Claude and the render service faked (`test_image_style_run.Scene`)."""

from __future__ import annotations

import copy
import json
from dataclasses import replace
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

import pytest
from qualify_shared.db.session import tenant_session
from sqlalchemy import func, select, text

from qualify_api.catalog.models import BrandProduct
from qualify_api.creative import brand_style, pipeline
from qualify_api.creative import models as orm
from qualify_api.creative.brand_style_models import BrandStyleRound
from qualify_api.creative.fsm import DRAFTING, GENERATED
from qualify_api.creative.image_pipeline.compose_run import RenderWait
from qualify_api.creative.image_pipeline.style_context import (
    STYLE_FALLBACK_PARAM,
    STYLE_TEXT_STEPS,
    DbStyleContext,
)
from qualify_api.creative.media import MediaOutcome, MediaUsage
from qualify_api.creative.service import PostgresContentRepository, UsageWrite

from . import test_content_service as content
from .test_brand_style_db import _ai, _brand, _render
from .test_creative_media_byteplus import SEEDREAM_MODEL, MemoryStore
from .test_image_style_run import (
    HERO,
    LOGO_BYTES,
    Scene,
    Still,
    _claude_usd,
    _report,
    flyer,
    on,  # noqa: F401 - autouse
)
from .test_piece_media_refs_db import _photo, _product_photo, _tombstone
from .test_piece_style_db import (
    _cutout,
    _draft,
    _file,
    _finish,
    _layers,
    _pins,
    _styled,
    _use,
    _version,
    world,  # noqa: F401 - a fixture
)
from .test_style_layer import PROPOSAL, _response
from .test_text_edit import Composer
from .test_text_edit_db import Business, _service
from .test_v9_flyer_consumer import PHOTO, no_generation  # noqa: F401 - autouse

pytestmark = pytest.mark.db

CONTEXT = DbStyleContext()


def _library_style(w: Business, library: int = 1) -> UUID:
    """An AI version of the library, in use."""
    with tenant_session(w.tenant) as session:
        round_ = BrandStyleRound(
            tenant_id=w.tenant,
            brand_id=w.brand,
            request_key=str(uuid4()),
            trigger="owner_more_options",
            requested_n=4,
            input_fingerprint="f",
            model_id="m",
            prompt_version="p",
            pricing_table_version="v",
            quoted_usd=0,
        )
        session.add(round_)
        session.flush()
        round_id = round_.id
    doc = {**copy.deepcopy(PROPOSAL), "name": f"Azul {uuid4().hex[:8]}"}
    render = _render(doc, library)
    if library == 3:  # its gate also wants each layout measured, and the story of a product
        priced = {**render.priced, "product_story": True}
        reports = [_report(p, "9:16" if p.endswith("story") else "4:5") for p in priced]
        render = replace(render, reports=reports, priced=priced)
    new = replace(_ai(round_id, doc), library_version=library, render=render)
    version = brand_style.save_version(tenant_id=w.tenant, brand_id=w.brand, version=new)
    _use(w, version)
    return version


def _chair(w: Business) -> tuple[UUID, str]:
    """The catalog product of the piece, with its photo: `(product, key)`."""
    product, _media, key = _product_photo(w.tenant, w.brand)
    with tenant_session(w.tenant) as session:
        row = session.get(BrandProduct, product)
        row.name, row.description = "Silla Nogal", "Mide 45 cm, asiento ancho, respaldo curvo."
        row.price_amount, row.price_currency = Decimal("22000"), "COP"
    return product, key


def _scene(monkeypatch: pytest.MonkeyPatch, w: Business, key: str) -> Scene:
    """The fakes of the offline tests over this business's own rows."""
    monkeypatch.setenv("QUALIFY_BRAND_STYLE", "on")
    brief = flyer(product_keys=(key,)).model_copy(update={"brand_id": w.brand})
    scene = Scene(monkeypatch, _response(copy.deepcopy(HERO)), brief=brief)
    logo = f"t/{w.tenant}/brand/logo.png"
    scene.kit = scene.kit.model_copy(update={"logo_asset_key": logo})
    scene.files.files |= {key: PHOTO, logo: LOGO_BYTES}
    scene.producer._style_context = scene.producer._layer_context = None
    scene.tenant, scene.draft = w.tenant, _draft(w)
    return scene


def test_a_produced_piece_is_stored_with_every_pin(world, monkeypatch) -> None:  # noqa: F811
    w = world["a"]
    version = _library_style(w)
    _product, key = _chair(w)
    scene = _scene(monkeypatch, w, key)
    outcome = scene.make()
    assert outcome.failure is None
    _finish(w, scene.draft, *outcome.media)
    [layer] = _layers(w, scene.draft)
    assert layer.style_version_id == version and layer.recipe_library_version == 1
    assert (layer.layout_id, layer.recipe_variant_id) == ("product_hero", "product_hero.side")
    assert layer.spec["content"]["product"]["price"]["amount"] == "22.000"
    with tenant_session(w.tenant) as session:
        params = session.scalar(
            select(orm.ImageAsset.params).where(orm.ImageAsset.draft_id == scene.draft)
        )
    assert params["composer"] == "brand_still" and params["compose_engine_revision"] == 7


def test_a_piece_that_missed_its_style_says_why_in_its_row(world, monkeypatch) -> None:  # noqa: F811
    w = world["a"]
    version = _library_style(w)
    _product, key = _chair(w)
    scene = _scene(monkeypatch, w, key)
    del scene.files.files[scene.kit.logo_asset_key]  # the brand's logo is not there any more
    scene.brief = scene.brief.model_copy(
        update={"media": scene.brief.media.model_copy(update={"brand_logo_in_scene": True})}
    )
    _finish(w, scene.draft, *scene.make().media)
    with tenant_session(w.tenant) as session:
        params = session.scalar(
            select(orm.ImageAsset.params).where(orm.ImageAsset.draft_id == scene.draft)
        )
    missed = params[STYLE_FALLBACK_PARAM]
    assert missed["code"] == "file_missing" and missed["style_version_id"] == str(version)
    assert _layers(w, scene.draft)[0].style_version_id is None
    # «Pedir otra versión» tries the brand's style again
    assert CONTEXT.style_of(w.tenant, w.brand, scene.draft).version_id == version


def test_which_style_a_piece_takes(world) -> None:  # noqa: F811
    w = world["a"]
    new = _draft(w)
    assert CONTEXT.style_of(w.tenant, w.brand, new) is None
    before = _draft(w)  # made while the brand had no style: it keeps its look
    _finish(w, before, _file(w, before, composer="layer_still", pins={}))
    first, second = _version(w), _version(w)
    _use(w, first)
    assert CONTEXT.style_of(w.tenant, w.brand, new).version_id == first
    styled, _ = _styled(w, first)
    _use(w, second)
    assert CONTEXT.style_of(w.tenant, w.brand, new).version_id == second
    assert CONTEXT.style_of(w.tenant, w.brand, styled).version_id == first  # the piece's own
    assert CONTEXT.style_of(w.tenant, w.brand, before) is None


def test_the_files_of_the_style_are_the_brand_s_own_and_still_there(world) -> None:  # noqa: F811
    a, b = world["a"], world["b"]
    photo, gone, foreign = _photo(a.tenant, a.brand), _photo(a.tenant, a.brand), _photo(*b[:2])
    _tombstone(a.tenant, gone)
    _product, media, key = _product_photo(a.tenant, a.brand)
    found = CONTEXT.files(a.tenant, a.brand, [str(photo), str(media)])
    assert found[str(photo)].endswith("photo.jpg") and found[str(media)] == key
    sister = _brand(a.tenant)  # another brand of the same business
    of_sister = [_photo(a.tenant, sister), _product_photo(a.tenant, sister)[1]]
    for missing in (gone, foreign, *of_sister, uuid4(), "logo"):
        with pytest.raises(brand_style.StyleAssetGone):
            CONTEXT.files(a.tenant, a.brand, [str(missing)])


def test_the_product_s_words_and_its_approved_cutout(world) -> None:  # noqa: F811
    w = world["a"]
    product, key = _chair(w)
    facts = CONTEXT.facts(w.tenant, w.brand, product)
    assert facts.product_description.startswith("Mide 45 cm") and facts.currency_code == "COP"
    assert CONTEXT.facts(w.tenant, w.brand, uuid4()).product_description == ""
    other = world["b"]
    asked = [product, uuid4(), _chair(other)[0]]
    assert CONTEXT.descriptions(w.tenant, w.brand, asked) == {product: facts.product_description}
    assert CONTEXT.descriptions(w.tenant, _brand(w.tenant), asked) == {}
    assert CONTEXT.cutout(w.tenant, w.brand, key) is None  # no cutout, or not approved
    cutout = _cutout(w)
    with tenant_session(w.tenant) as session:
        source = session.scalar(
            text("SELECT source_object_key FROM product_media_cutouts WHERE id = :c"),
            {"c": cutout},
        )
    assert CONTEXT.cutout(w.tenant, w.brand, source).id == cutout
    assert CONTEXT.cutout(w.tenant, w.brand, "uploads/another.jpg") is None


def test_a_version_whose_photo_was_removed_is_not_pinned(world) -> None:  # noqa: F811
    """The owner removed the photo while the piece was being drawn: nothing is stored, and the
    caller records the spend (`service._finish_brief`)."""
    w = world["a"]
    photo = _photo(w.tenant, w.brand)
    version, draft = _version(w, photo), _draft(w)
    still = _file(w, draft, composer="brand_still", pins=_pins(version))
    _tombstone(w.tenant, photo)  # free: no piece and no active style draws it
    with pytest.raises(brand_style.StyleAssetGone):
        _finish(w, draft, still)
    with tenant_session(w.tenant) as session:
        count = select(func.count()).select_from(orm.ImageAsset)
        assert session.scalar(count.where(orm.ImageAsset.draft_id == draft)) == 0


# -- the queue, on its own tables ------------------------------------------------------------


def _pass(scene: Scene, revision: int = 1) -> Any:
    """One preparation of the worker: the lease, the steps and the versions are Postgres's."""
    store = pipeline.PipelineStore()
    run = store.acquire(scene.tenant, scene.draft, revision, "generation")
    assert run is not None
    router = scene.producer._router
    inner = router.router if isinstance(router, pipeline.CheckpointRouter) else router
    scene.producer._router = pipeline.CheckpointRouter(inner, store, scene.files)
    try:
        with pipeline.preparing(run):
            return scene.make(revision)
    finally:
        store.release(run, completed=False)


def _queued(w: Business, scene: Scene, revision: int = 1) -> None:
    with tenant_session(w.tenant) as session:
        session.execute(
            text(
                "INSERT INTO creative_pipeline_runs"
                " (tenant_id, draft_id, revision, phase, pipeline_version)"
                " VALUES (:t, :d, :r, 'generation', 'test')"
            ),
            {"t": w.tenant, "d": scene.draft, "r": revision},
        )


def test_a_retry_draws_the_price_the_catalog_has_now(world, monkeypatch) -> None:  # noqa: F811
    w = world["a"]
    _library_style(w)
    product, key = _chair(w)
    scene = _scene(monkeypatch, w, key)
    scene.still.script = [ConnectionError("down")]
    _queued(w, scene)
    with pytest.raises(RenderWait):
        _pass(scene)
    with tenant_session(w.tenant) as session:
        session.get(BrandProduct, product).price_amount = Decimal("30000")
    outcome = _pass(scene)
    [write] = outcome.media
    assert write.layer.spec["content"]["product"]["price"]["amount"] == "30.000"
    assert write.params["catalog_price_label"] == "$30.000"
    assert len(scene.claude.requests) == len(scene.vendor.requests) == 1
    _finish(w, scene.draft, write)
    assert _layers(w, scene.draft)[0].spec["content"]["product"]["price"]["amount"] == "30.000"


def test_a_retry_that_leaves_the_style_records_what_it_spent(world, monkeypatch) -> None:  # noqa: F811
    w = world["a"]
    _library_style(w)
    _product, key = _chair(w)
    scene = _scene(monkeypatch, w, key)
    scene.still.script = [ConnectionError("down")]
    _queued(w, scene)
    with pytest.raises(RenderWait):
        _pass(scene)
    del scene.files.files[scene.kit.logo_asset_key]
    first = _pass(scene)
    scene.files.files[scene.kit.logo_asset_key] = LOGO_BYTES  # it is back: too late
    again = _pass(scene)
    for outcome in (first, again):
        assert outcome.media[0].params[STYLE_FALLBACK_PARAM]["code"] == "file_missing"
        assert _claude_usd(outcome) == scene.layer.budgets[0].spent_usd > 0
    assert len(scene.claude.requests) == 1


# -- another version of a styled piece --------------------------------------------------------


def _asked_again(w: Business, draft: UUID) -> None:
    PostgresContentRepository().bump_revision(tenant_id=w.tenant, draft_id=draft)
    with tenant_session(w.tenant) as session:
        session.get(orm.ContentDraft, draft).status = DRAFTING


def test_the_styled_piece_stays_when_its_new_version_misses_the_style(world, monkeypatch) -> None:  # noqa: F811
    w = world["a"]
    _library_style(w)
    _product, key = _chair(w)
    scene = _scene(monkeypatch, w, key)
    scene.claude.client.responses.append(_response(copy.deepcopy(HERO)))
    _finish(w, scene.draft, *scene.make().media)
    assert CONTEXT.shows_style(w.tenant, scene.draft)
    before = _shown_file(w, scene.draft)
    _asked_again(w, scene.draft)
    scene.producer._style_composer = Still({"price_drawn": False})
    outcome = scene.make(revision=2)
    assert outcome.media == () and outcome.cause == "brand_style:drawing_refused"
    service = _service(Composer(), MemoryStore({}))
    paid = [
        UsageWrite(
            provider=u.provider,
            model_id=u.model_id,
            unit=u.unit,
            input_tokens=u.input_tokens,
            output_tokens=u.output_tokens,
            cache_read_tokens=0,
            cache_creation_tokens=0,
            cost_usd=u.cost_usd,
            paid_by="platform",
            pricing_table_version="v",
        )
        for u in outcome.usage
    ]
    service._keep_previous_version(
        tenant_id=w.tenant,
        draft=service._repo.get_draft(tenant_id=w.tenant, draft_id=scene.draft),
        usage=paid,
        spent=outcome.spent_usd,
        detail=outcome.detail,
        cause=outcome.cause,
    )
    assert _shown_file(w, scene.draft) == before
    with tenant_session(w.tenant) as session:
        draft = session.get(orm.ContentDraft, scene.draft)
        assert (draft.status, draft.failure_reason) == (GENERATED, None)
        assert "no pudimos usar el estilo de tu marca" in draft.failure_detail
        missed = session.scalar(
            select(orm.PieceVersion).where(
                orm.PieceVersion.draft_id == scene.draft, orm.PieceVersion.revision == 2
            )
        )
        assert (missed.status, missed.failure_reason) == ("failed", outcome.cause)
        assert missed.spent_usd == round(outcome.spent_usd, 6)
        booked = session.scalar(
            select(func.count())
            .select_from(orm.CreativeUsageEvent)
            .where(orm.CreativeUsageEvent.draft_id == scene.draft)
        )
        assert booked == len(paid) == 3  # the photo, the texts and their check
    # and asked once more, it is drawn with the style it had
    _asked_again(w, scene.draft)
    assert CONTEXT.shows_style(w.tenant, scene.draft)
    assert CONTEXT.style_of(w.tenant, w.brand, scene.draft).version_id == (
        _layers(w, scene.draft)[0].style_version_id
    )


def test_a_new_version_whose_style_cannot_be_pinned_keeps_the_piece_and_its_spend(
    world,  # noqa: F811
) -> None:
    """The whole write is refused, usage included; the version that failed carries the spend."""
    w, other = world["a"], world["b"]
    draft, _ = _styled(w)
    before = _shown_file(w, draft)
    _asked_again(w, draft)
    foreign = _file(w, draft, composer="brand_still", pins=_pins(_version(other)))
    photo = MediaUsage(
        provider="seedream",
        model_id=SEEDREAM_MODEL,
        unit="piece",
        quantity=1,
        cost_usd=Decimal("0.04"),
    )
    service, _repo, _ = content.make_service(
        router=content.FakeRouter([content.ok_outcome(content.copy_dict("Hola"))] * 3),
        kit=content.make_kit(),
        voice=content.make_voice(),
        media=content.FakeMedia(MediaOutcome(media=(foreign,), usage=(photo,))),
        repo=PostgresContentRepository(),
    )
    service.run_generation(tenant_id=w.tenant, draft_id=draft)
    assert _shown_file(w, draft) == before
    with tenant_session(w.tenant) as session:
        row = session.get(orm.ContentDraft, draft)
        assert row.status == GENERATED and "Se mantiene la versión anterior" in row.failure_detail
        failed = session.scalar(
            select(orm.PieceVersion).where(
                orm.PieceVersion.draft_id == draft, orm.PieceVersion.revision == 2
            )
        )
        assert failed.status == "failed" and failed.spent_usd >= Decimal("0.04")
        event = orm.CreativeUsageEvent
        booked = select(event.cost_usd).where(event.draft_id == draft)
        assert session.scalars(booked.where(event.model_id == SEEDREAM_MODEL)).all() == [
            Decimal("0.04")
        ]


def _shown_file(w: Business, draft: UUID) -> str:
    with tenant_session(w.tenant) as session:
        return session.scalar(
            select(orm.ImageAsset.object_key)
            .join(orm.ContentDraft, orm.ContentDraft.active_version_id == orm.ImageAsset.version_id)
            .where(orm.ContentDraft.id == draft)
        )


def test_a_piece_without_the_style_shows_none(world) -> None:  # noqa: F811
    w = world["a"]
    draft = _draft(w)
    assert not CONTEXT.shows_style(w.tenant, draft)  # nothing made yet
    _finish(w, draft, _file(w, draft, composer="layer_still", pins={}))
    assert not CONTEXT.shows_style(w.tenant, draft)


def test_what_counts_is_the_version_the_owner_sees(world) -> None:  # noqa: F811
    """Made with the style, and again with the switch off: that one has today's look."""
    w = world["a"]
    draft, _ = _styled(w)
    assert CONTEXT.shows_style(w.tenant, draft)
    _asked_again(w, draft)
    _finish(w, draft, _file(w, draft, composer="layer_still", pins={}))
    assert not CONTEXT.shows_style(w.tenant, draft)
    assert CONTEXT.style_of(w.tenant, w.brand, draft) is None


def test_what_was_read_of_the_words_of_an_earlier_version(world) -> None:  # noqa: F811
    """The last version before the one asked for whose texts were written, of this business only."""
    w, other = world["a"], world["b"]
    draft = _draft(w)
    first, second = STYLE_TEXT_STEPS[:2]
    rows = [
        (1, first, {"labels": {"units": ["one"]}}),
        (2, first, {"labels": {"units": ["two"]}}),
        (2, second, {"labels": {"units": ["two again"]}}),
        (3, first, {"labels": None}),  # nothing typed
        (4, first, None),  # it never answered
        (5, first, {"labels": {"units": ["five"]}}),
    ]
    with tenant_session(w.tenant) as session:
        for revision in range(1, 6):
            session.execute(
                text(
                    "INSERT INTO creative_pipeline_runs"
                    " (tenant_id, draft_id, revision, phase, pipeline_version)"
                    " VALUES (:t, :d, :r, 'generation', 'test')"
                ),
                {"t": w.tenant, "d": draft, "r": revision},
            )
        for revision, step, result in rows:
            session.execute(
                text(
                    "INSERT INTO creative_pipeline_steps"
                    " (tenant_id, draft_id, revision, phase, step, request, result)"
                    " VALUES (:t, :d, :r, 'generation', :s, '{}', CAST(:v AS jsonb))"
                ),
                {
                    "t": w.tenant,
                    "d": draft,
                    "r": revision,
                    "s": step,
                    "v": None if result is None else json.dumps(result),
                },
            )
    assert CONTEXT.labels(w.tenant, draft, 1) is None
    assert CONTEXT.labels(w.tenant, draft, 2) == {"units": ["one"]}
    # the steps go down: the last one asked for is the one that counts
    assert CONTEXT.labels(w.tenant, draft, 5) == {"units": ["two again"]}
    assert CONTEXT.labels(other.tenant, draft, 5) is None
