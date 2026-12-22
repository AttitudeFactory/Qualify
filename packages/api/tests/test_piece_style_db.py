"""`db`-marked tests of a piece that remembers the brand style it was drawn with (m-25192166,
ADR 52 §2.4 and §2.7, migration 0208) against the compose Postgres: who may pin a version, a
pinned version keeps its photos, a styled piece is never stored without its style, a
`layer_still` one behaves as before, its approval is of what the owner saw, and what is
published is the approved file, byte for byte."""

from __future__ import annotations

import asyncio
import hashlib
import importlib.util
import io
import os
from collections.abc import Iterator
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from types import ModuleType, SimpleNamespace
from uuid import UUID, uuid4

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from fastapi.testclient import TestClient
from qualify_creative.enums import ContentKind
from qualify_shared.db.session import tenant_session
from qualify_shared.objects.gate import ObjectGate
from sqlalchemy import create_engine, func, select, text
from sqlalchemy.engine import Connection
from sqlalchemy.exc import DBAPIError, IntegrityError

from qualify_api.creative import brand_style
from qualify_api.creative import models as orm
from qualify_api.creative.brand_style_models import BrandStyleRound
from qualify_api.creative.fsm import APPROVED, DRAFTING, GENERATED
from qualify_api.creative.image_pipeline import text_edit
from qualify_api.creative.layer_store import LayerWriteRefused, append_layer, leaf_of
from qualify_api.creative.media import LayerWrite, MediaWrite
from qualify_api.creative.service import PostgresContentRepository, UsageWrite, VariantWrite
from qualify_api.creative.service import _brief_row as brief_row
from qualify_api.http import public_media_routes
from qualify_api.http.app import create_app
from qualify_api.planner.draft_post_reader import DraftPostReader
from qualify_api.planner.executor import EventExecutor
from qualify_api.planner.publishable import NotPublishable
from qualify_api.publishing.media_token import MediaTokenStore
from qualify_api.publishing.repository import MemoryPublishAttemptRepository
from qualify_api.publishing.service import ConnectionTarget, PublishService

from .test_base_photos_db import _still
from .test_brand_style_db import _ai, _brand, _doc, _proposal, _save
from .test_creative_media_byteplus import MemoryStore, _brief
from .test_piece_media_refs_db import (
    _discard,
    _photo,
    _product_photo,
    _provision,
    _tombstone,
)
from .test_public_media_routes import FakeRedis
from .test_publishing_service import FakePublishClient
from .test_text_edit import Composer
from .test_text_edit_db import Business, _approve, _event, _seen, _service, _shown, _state

pytestmark = pytest.mark.db

_MIGRATION = (
    Path(__file__).resolve().parents[3]
    / "migrations/postgres/versions/0208_piece_layers_style_version.py"
)
JPEG = b"\xff\xd8\xff\xe0 the still the owner approved"


@pytest.fixture
def world(monkeypatch: pytest.MonkeyPatch) -> dict[str, Business]:
    """Two fresh businesses per test."""
    monkeypatch.setenv("QUALIFY_IMAGE_LAYER", "on")
    return {
        name: Business(tenant, *_provision(tenant))
        for name, tenant in (("a", uuid4()), ("b", uuid4()))
    }


def _version(w: Business, image: UUID | None = None) -> UUID:
    """A hand-ported style of the business's brand, optionally drawing one photo."""
    return _save(w.brand, _doc(f"asset://{image}" if image else None), tenant=w.tenant)


def _pins(version: UUID | None, **over: object) -> dict[str, object]:
    return {"style_version_id": version, "recipe_variant_id": "product_hero", **over}


def _file(w: Business, draft: UUID, *, composer: str, pins: dict, position: int = 0) -> MediaWrite:
    """One composed still as a generation hands it over."""
    still = _still(w.tenant, draft, position)
    return replace(
        still,
        params={
            **still.params,
            "composer": composer,
            "base_sha256": hashlib.sha256(b"base").hexdigest(),
        },
        layer=LayerWrite(
            spec={"layout_id": "product_hero", "title": "Recién hecho"},
            spec_sha256="a" * 64,
            layout_id="product_hero",
            layout_version=1,
            model_id="claude-test",
            prompt_version="estilo-v1",
            **pins,
        ),
    )


def _draft(w: Business) -> UUID:
    draft_id = uuid4()
    brief = _brief(ContentKind.STATIC_FLYER).model_copy(update={"brand_id": w.brand})
    with tenant_session(w.tenant) as session:
        row = brief_row(w.tenant, w.user, brief)
        session.add(row)
        session.flush()
        session.execute(
            text(
                "INSERT INTO content_drafts (id, tenant_id, brief_id, brand_id, status, category)"
                " VALUES (:d, :t, :brief, :b, 'drafting', 'galeria')"
            ),
            {"d": draft_id, "t": w.tenant, "brief": row.id, "b": w.brand},
        )
    return draft_id


def _finish(w: Business, draft: UUID, *media: MediaWrite) -> UUID:
    """The generation's one write; the id of its only text."""
    PostgresContentRepository().finish_generation(
        tenant_id=w.tenant,
        draft_id=draft,
        brand_id=w.brand,
        new_status=GENERATED,
        failure_reason=None,
        variants=(
            VariantWrite(
                ordinal=0,
                copy={"hook": "Hola", "caption": "Ven hoy", "cta": "Pide ya", "hashtags": []},
                fidelity={},
                model_id="claude-test",
                model_revision="",
            ),
        ),
        usage=(),
        spent_usd=Decimal(0),
        media=media,
    )
    with tenant_session(w.tenant) as session:
        return session.scalar(select(orm.CopyVariant.id).where(orm.CopyVariant.draft_id == draft))


def _styled(w: Business, version: UUID | None = None) -> tuple[UUID, UUID]:
    """A generated piece drawn with the brand's style: `(draft, variant)`."""
    draft = _draft(w)
    pins = _pins(version or _version(w))
    return draft, _finish(w, draft, _file(w, draft, composer="brand_still", pins=pins))


def _layers(w: Business, draft: UUID) -> list[orm.PieceLayer]:
    with tenant_session(w.tenant) as session:
        rows = session.scalars(
            select(orm.PieceLayer)
            .where(orm.PieceLayer.draft_id == draft)
            .order_by(orm.PieceLayer.position, orm.PieceLayer.created_at)
        ).all()
        session.expunge_all()
        return list(rows)


# -- what the piece keeps ------------------------------------------------------------------


def test_a_piece_keeps_the_style_it_was_drawn_with(world) -> None:
    w = world["a"]
    version = _version(w)
    draft, _ = _styled(w, version)
    brand_style.activate(
        tenant_id=w.tenant,
        brand_id=w.brand,
        version_id=_version(w),  # another style in use now
        kind="choose",
        request_key=str(uuid4()),
        actor_user_id=None,
    )
    [layer] = _layers(w, draft)
    assert layer.style_version_id == version
    assert (layer.layout_id, layer.recipe_variant_id) == ("product_hero", "product_hero")
    assert layer.recipe_library_version is None and layer.cutout_id is None
    pinned = brand_style.style_version(tenant_id=w.tenant, brand_id=w.brand, version_id=version)
    assert pinned.version_id == version and pinned.schema_version == "ported_v0"
    assert pinned.library_version is None and pinned.doc["recipes"]


def test_any_version_is_read_by_its_own_brand_only(world) -> None:
    a, b = world["a"], world["b"]
    version = _version(a)  # never active
    other = _brand(a.tenant)  # another brand of the same business
    assert brand_style.active_style(tenant_id=a.tenant, brand_id=a.brand) is None
    for tenant, brand, wanted in (
        (b.tenant, b.brand, version),
        (b.tenant, a.brand, version),
        (a.tenant, other, version),
        (a.tenant, a.brand, uuid4()),
    ):
        with pytest.raises(brand_style.StyleVersionNotFound):
            brand_style.style_version(tenant_id=tenant, brand_id=brand, version_id=wanted)


def test_a_library_style_keeps_its_variant_and_library(world) -> None:
    w = world["a"]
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
    version = brand_style.save_version(
        tenant_id=w.tenant, brand_id=w.brand, version=_ai(round_id, _proposal())
    )
    draft = _draft(w)
    side = _pins(version, recipe_variant_id="product_hero.side")
    for library in (None, 2):  # not the version's own library
        with pytest.raises(LayerWriteRefused, match="library"):
            pins = {**side, "recipe_library_version": library}
            _finish(w, draft, _file(w, draft, composer="brand_still", pins=pins))
    pins = {**side, "recipe_library_version": 1}
    _finish(w, draft, _file(w, draft, composer="brand_still", pins=pins))
    [layer] = _layers(w, draft)
    assert (layer.recipe_variant_id, layer.recipe_library_version) == ("product_hero.side", 1)


# -- who may pin a version -----------------------------------------------------------------


def _insert(w: Business, draft: UUID, **pins: object) -> None:
    """A layer straight into the table, past every rule of the writer."""
    with tenant_session(w.tenant) as session:
        version = session.scalar(
            select(orm.PieceVersion.id).where(orm.PieceVersion.draft_id == draft)
        )
        session.add(
            orm.PieceLayer(
                tenant_id=w.tenant,
                brand_id=w.brand,
                draft_id=draft,
                version_id=version,
                position=5,
                layout_id="product_hero",
                layout_version=1,
                spec={},
                spec_sha256="b" * 64,
                source="model",
                model_id="m",
                prompt_version="p",
                pipeline_version="test",
                **pins,
            )
        )


def test_nobody_else_can_pin_a_version(world) -> None:
    a, b = world["a"], world["b"]
    foreign = _version(a)
    sibling = _save(_brand(b.tenant), tenant=b.tenant)  # the same business, another brand
    draft, _ = _styled(b)
    for version in (foreign, sibling, uuid4()):
        with pytest.raises(IntegrityError, match="fk_piece_layers_style_version"):
            _insert(b, draft, **_pins(version))
        with pytest.raises(LayerWriteRefused, match="not the brand's"):
            _styled(b, version)


@pytest.mark.parametrize(
    ("pins", "refused_by"),
    [
        ({"recipe_variant_id": "product_hero"}, "ck_piece_layers_style_recipe"),
        ({"recipe_library_version": 1}, "ck_piece_layers_style_only"),
        ({"style_version_id": "own"}, "ck_piece_layers_style_recipe"),
        ({"style_version_id": "own", "recipe_variant_id": ""}, "ck_piece_layers_recipe_values"),
    ],
)
def test_a_recipe_goes_with_a_style_and_never_alone(world, pins: dict, refused_by: str) -> None:
    w = world["a"]
    version = _version(w)
    draft, _ = _styled(w, version)
    pins = {name: version if value == "own" else value for name, value in pins.items()}
    with pytest.raises(IntegrityError, match=refused_by):
        _insert(w, draft, **pins)


# -- a styled piece is never stored without its style --------------------------------------


@pytest.mark.parametrize("missing", ["layer", "style", "recipe", "composer", "spec"])
def test_a_styled_piece_is_never_stored_without_its_style(world, missing: str) -> None:
    w = world["a"]
    draft, version = _draft(w), _version(w)
    good = _file(w, draft, composer="brand_still", pins=_pins(version))
    bad = {
        "layer": replace(good, layer=None),
        "style": replace(good, layer=replace(good.layer, style_version_id=None)),
        "recipe": replace(good, layer=replace(good.layer, recipe_variant_id=None)),
        "composer": replace(good, params={**good.params, "composer": "layer_still"}),
        "spec": replace(good, layer=replace(good.layer, spec_sha256="not a hash")),
    }[missing]
    with pytest.raises((LayerWriteRefused, IntegrityError)):
        _finish(w, draft, bad)
    with tenant_session(w.tenant) as session:
        assert session.get(orm.ContentDraft, draft).status == DRAFTING
        for table in (orm.PieceVersion, orm.ImageAsset, orm.CopyVariant, orm.PieceLayer):
            count = select(func.count()).select_from(table).where(table.draft_id == draft)
            assert session.scalar(count) == 0, table.__tablename__
    _finish(w, draft, good)  # the same generation, written right, goes in
    assert _layers(w, draft)[0].style_version_id == version


def test_one_styled_slide_is_enough_to_refuse_the_whole_piece(world) -> None:
    w = world["a"]
    draft = _draft(w)
    plain = _file(w, draft, composer="layer_still", pins={})
    broken = _file(w, draft, composer="brand_still", pins={}, position=1)
    with pytest.raises(LayerWriteRefused):
        _finish(w, draft, plain, broken)
    assert _layers(w, draft) == []


def test_a_layer_still_piece_is_still_kept_without_its_layer(world) -> None:
    w = world["a"]
    draft = _draft(w)
    still = _file(w, draft, composer="layer_still", pins={})
    _finish(w, draft, replace(still, layer=replace(still.layer, spec_sha256="not a hash")))
    assert _state(w, draft).status == GENERATED and _layers(w, draft) == []

    draft = _draft(w)
    _finish(w, draft, _file(w, draft, composer="layer_still", pins={}))
    [layer] = _layers(w, draft)
    assert (
        layer.style_version_id,
        layer.recipe_variant_id,
        layer.recipe_library_version,
        layer.cutout_id,
    ) == (None, None, None, None)


# -- derived layers ------------------------------------------------------------------------


def test_an_edit_keeps_the_style_of_its_slide(world) -> None:
    w = world["a"]
    version = _version(w)
    draft, _ = _styled(w, version)
    layer = _file(w, draft, composer="brand_still", pins=_pins(version)).layer
    with tenant_session(w.tenant) as session:
        active = session.get(orm.ContentDraft, draft).active_version_id
        root = leaf_of(session, version_id=active, position=0)
        for wrong in (
            replace(layer, style_version_id=_version(w)),
            replace(layer, style_version_id=None, recipe_variant_id=None),
            replace(layer, recipe_library_version=1),
            replace(layer, cutout_id=uuid4()),
        ):
            with pytest.raises(LayerWriteRefused, match="keeps the style"):
                append_layer(session, parent=root, layer=wrong, source="model")
        other = replace(layer, recipe_variant_id="product_alt")
        append_layer(session, parent=root, layer=other, source="model")
    first, second = _layers(w, draft)
    assert second.parent_layer_id == first.id and second.style_version_id == version
    assert second.recipe_variant_id == "product_alt"


# -- the cutout of a styled slide ------------------------------------------------------------


def _cutout(w: Business) -> UUID:
    """An approved cutout of a product photo of the brand."""
    product, media, key = _product_photo(w.tenant, w.brand)
    cutout = uuid4()
    with tenant_session(w.tenant) as session:
        session.execute(
            text(
                "INSERT INTO product_media_cutouts (id, tenant_id, brand_id, product_id,"
                " source_media_id, source_object_key, version, method, key_color, trigger,"
                " status, object_key, model_id, prompt_version, pipeline_version,"
                " pricing_table_version, quoted_usd, request_key, approved_at)"
                " VALUES (:id, :t, :b, :p, :m, :source, 1, 'seedream_key', 'green', 'owner',"
                " 'approved', :key, 'm', 'p', 'test', 'v', 0, :request, now())"
            ),
            {
                "id": cutout,
                "t": w.tenant,
                "b": w.brand,
                "p": product,
                "m": media,
                "source": key,
                "key": f"seasonal/{w.tenant}/{w.brand}/recortes/{cutout}-1.webp",
                "request": str(cutout),
            },
        )
    return cutout


def test_a_slide_and_its_edits_keep_the_approved_cutout(world) -> None:
    w = world["a"]
    version, cutout, draft = _version(w), _cutout(w), _draft(w)
    still = _file(w, draft, composer="brand_still", pins=_pins(version, cutout_id=cutout))
    _finish(w, draft, still)
    [root] = _layers(w, draft)
    assert root.cutout_id == cutout
    with tenant_session(w.tenant) as session:
        active = session.get(orm.ContentDraft, draft).active_version_id
        leaf = leaf_of(session, version_id=active, position=0)
        append_layer(session, parent=leaf, layer=still.layer, source="model")
    _root, edited = _layers(w, draft)
    assert edited.parent_layer_id == root.id and edited.cutout_id == cutout


def test_a_cutout_needs_a_style(world) -> None:
    w = world["a"]
    cutout = _cutout(w)  # approved: only the missing style is wrong
    draft, _ = _styled(w)
    with pytest.raises(IntegrityError, match="ck_piece_layers_style_only"):
        _insert(w, draft, cutout_id=cutout)
    _insert(w, draft, **_pins(_version(w), cutout_id=cutout))


# -- the media of a pinned version ---------------------------------------------------------


def _use(w: Business, version: UUID) -> None:
    brand_style.activate(
        tenant_id=w.tenant,
        brand_id=w.brand,
        version_id=version,
        kind="choose",
        request_key=str(uuid4()),
        actor_user_id=None,
    )


def test_a_pinned_version_keeps_its_photos_while_the_piece_needs_them(world) -> None:
    w = world["a"]
    discarded, published, unused = (_photo(w.tenant, w.brand) for _ in range(3))
    pieces = {}
    for photo in (discarded, published, unused):
        version = _version(w, photo)
        _use(w, version)
        if photo != unused:
            pieces[photo] = _styled(w, version)[0]
    _use(w, _version(w))  # none of them is the active style now

    _tombstone(w.tenant, unused)  # no piece: free as before
    for photo in pieces:
        with pytest.raises(IntegrityError, match="is used by brand_style"):
            _tombstone(w.tenant, photo)

    _discard(w.tenant, pieces[discarded])
    _tombstone(w.tenant, discarded)
    event = _event(w, pieces[published], datetime.now(UTC), status="published")
    with pytest.raises(IntegrityError):
        _tombstone(w.tenant, published)
    with tenant_session(w.tenant) as session:
        session.execute(
            text("UPDATE calendar_events SET scheduled_at = :at, updated_at = :at WHERE id = :e"),
            {"at": datetime.now(UTC) - timedelta(days=31), "e": event},
        )
    _tombstone(w.tenant, published)  # 30 days after it went out, as the piece's own photo


# -- approving and publishing --------------------------------------------------------------


def test_a_styled_piece_changed_after_it_was_seen_is_not_approved(world) -> None:
    w = world["a"]
    service = _service(Composer(), MemoryStore())
    draft, variant = _styled(w)
    seen = _seen(service, w, draft)
    assert seen  # the approval has something to compare
    with tenant_session(w.tenant) as session:
        asset = session.scalar(select(orm.ImageAsset).where(orm.ImageAsset.draft_id == draft))
        asset.object_key = asset.media_url = f"t/{w.tenant}/generated/{draft}/r1/another.jpg"
    for stale in (seen, ""):
        with pytest.raises(text_edit.ApprovalUnseen):
            _approve(service, w, draft, variant, seen=stale)
    assert _state(w, draft).status == GENERATED
    _approve(service, w, draft, variant)
    assert _state(w, draft).status == APPROVED


def test_layer_still_never_redraws_a_styled_piece(world) -> None:
    """Changing its words with the pinned style comes with m-25192166's next step."""
    w = world["a"]
    store, composer = MemoryStore(), Composer()
    service = _service(composer, store)
    draft, variant = _styled(w)
    _approve(service, w, draft, variant)
    before = _state(w, draft)
    assert _shown(service, w, draft) == ()
    with pytest.raises(text_edit.TextEditRefused, match=text_edit.NOT_NOW_TEXT):
        service.edit_image_text(
            tenant_id=w.tenant,
            draft_id=draft,
            position=0,
            layer_id=_layers(w, draft)[0].id,
            texts={"title": "Otro título"},
            user_id=w.user,
        )
    assert composer.requests == [] and _state(w, draft) == before


class _Gate(MemoryStore):
    """The pieces' store read through the real `ObjectGate`."""

    def open(self, key: str) -> io.BytesIO:
        return io.BytesIO(self.files[key])


def _published_bytes(w: Business, draft: UUID, store: _Gate) -> tuple[bytes, dict]:
    """The calendar's own path: what is publishable → the publisher → the link Meta opens."""
    client, gate, tokens = FakePublishClient(), ObjectGate(store), MediaTokenStore(FakeRedis())
    target = ConnectionTarget(ig_user_id="ig", status="active", platform="instagram")

    class Factory:
        async def client_for(self, **ids: UUID) -> FakePublishClient:
            return client

    class Linker:
        def link(self, *, tenant_id: UUID, object_key: str, content_type: str) -> str:
            token = tokens.issue(
                tenant_id=tenant_id, object_key=object_key, content_type=content_type
            )
            return f"/public/media/{token}"

    publisher = PublishService(
        repository=MemoryPublishAttemptRepository(),
        gate=gate,
        connections=SimpleNamespace(read=lambda **ids: target),
        client_factory=Factory(),
        media_linker=Linker(),
    )
    executor = EventExecutor(
        repository=None,
        posts=DraftPostReader(),
        publisher=publisher,
        attempts=None,
        lock=None,
    )
    event = SimpleNamespace(
        tenant_id=w.tenant,
        brand_id=w.brand,
        post_id=draft,
        connection_id=w.connection,
        output_port=None,
        destination="post",
    )
    post = executor._publishable(event)
    assert not isinstance(post, NotPublishable), post
    asyncio.run(executor._start(event, post, "key"))
    [sent] = client.image_container_calls
    app = create_app(configure_production=False)
    app.dependency_overrides[public_media_routes.get_media_token_store] = lambda: tokens
    app.dependency_overrides[public_media_routes.get_public_media_gate] = lambda: gate
    answer = TestClient(app).get(sent["image_url"])
    assert answer.status_code == 200
    return answer.content, sent


def test_what_is_published_is_the_approved_file(world) -> None:
    w = world["a"]
    store, composer = _Gate(), Composer()
    service = _service(composer, store)
    version = _version(w)
    draft, variant = _styled(w, version)
    [asset] = service._repo.media_for(tenant_id=w.tenant, draft_id=draft)
    store.write(asset.object_key, JPEG)
    _approve(service, w, draft, variant)
    files = dict(store.files)
    _use(w, _version(w))  # the brand changes its style after the approval

    published, sent = _published_bytes(w, draft, store)

    assert published == JPEG
    assert "Ven hoy" in sent["caption"]
    assert store.files == files and composer.requests == []  # nothing was drawn again
    assert _layers(w, draft)[0].style_version_id == version


# -- the migration -------------------------------------------------------------------------


def _migration() -> ModuleType:
    spec = importlib.util.spec_from_file_location("migration_0208", _MIGRATION)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def owner() -> Iterator[Connection]:
    """The migration's own role, in a transaction that is never committed."""
    engine = create_engine(os.environ["QUALIFY_MIGRATION_DSN"])
    try:
        with engine.connect() as conn:
            outer = conn.begin()
            try:
                yield conn
            finally:
                outer.rollback()
    finally:
        engine.dispose()


def _schema(conn: Connection) -> set[tuple]:
    """What 0208 touches: columns, constraints, indexes and the function's text."""
    rows = conn.execute(
        text(
            "SELECT 'column', attname::text, format_type(atttypid, atttypmod) FROM pg_attribute"
            " WHERE attrelid = 'piece_layers'::regclass AND attnum > 0 AND NOT attisdropped"
            " UNION ALL SELECT 'constraint', conname, pg_get_constraintdef(oid) FROM pg_constraint"
            " WHERE conrelid = 'piece_layers'::regclass"
            " UNION ALL SELECT 'index', indexname::text, indexdef FROM pg_indexes"
            " WHERE tablename = 'piece_layers'"
            " UNION ALL SELECT 'function', proname::text, prosrc FROM pg_proc"
            " WHERE proname IN ('brand_style_version_holds_media', 'media_ref_holders')"
        )
    ).all()
    return {tuple(row) for row in rows}


def test_the_migration_goes_down_and_up_again(owner: Connection) -> None:
    migration = _migration()
    owner.execute(
        text(
            "UPDATE piece_layers SET style_version_id = NULL, recipe_variant_id = NULL,"
            " recipe_library_version = NULL, cutout_id = NULL WHERE style_version_id IS NOT NULL"
        )
    )
    up = _schema(owner)
    with Operations.context(MigrationContext.configure(owner)):
        migration.downgrade()
        down = _schema(owner)
        migration.upgrade()
        assert _schema(owner) == up
        migration.downgrade()
        assert _schema(owner) == down
    gone = {name for kind, name, _ in up - down if kind == "column"}
    assert gone == {"style_version_id", "recipe_variant_id", "recipe_library_version"}
    [body] = [b for kind, name, b in down if name == "brand_style_version_holds_media"]
    assert "piece_layers" not in body and "brand_style_favorites" in body


def test_the_downgrade_never_loses_which_style_a_piece_has(world, owner: Connection) -> None:
    _styled(world["a"])
    with Operations.context(MigrationContext.configure(owner)):
        with pytest.raises(DBAPIError, match="downgrade 0208 refused"):
            _migration().downgrade()


def test_the_spend_of_a_refused_piece_is_the_caller_s_to_record(world) -> None:
    """The write is one transaction: a refused styled piece takes its usage rows with it, so
    whoever draws with a style records the spend again when it fails the piece."""
    w = world["a"]
    draft = _draft(w)
    usage = UsageWrite(
        provider="anthropic",
        model_id="m",
        unit="token",
        input_tokens=1,
        output_tokens=1,
        cache_read_tokens=0,
        cache_creation_tokens=0,
        cost_usd=Decimal("0.01"),
        paid_by="platform",
        pricing_table_version="v1",
    )
    with pytest.raises(LayerWriteRefused):
        PostgresContentRepository().finish_generation(
            tenant_id=w.tenant,
            draft_id=draft,
            brand_id=w.brand,
            new_status=GENERATED,
            failure_reason=None,
            variants=(),
            usage=(usage,),
            spent_usd=Decimal("0.01"),
            media=(_file(w, draft, composer="brand_still", pins={}),),
        )
    with tenant_session(w.tenant) as session:
        events = orm.CreativeUsageEvent
        count = select(func.count()).select_from(events).where(events.draft_id == draft)
        assert session.scalar(count) == 0
