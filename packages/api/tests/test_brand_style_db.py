"""`db`-marked tests of the brand's style tables (m-25192165, ADR 52 §2.1 and §2.4, 0201)
against the compose Postgres: tenant and brand isolation, immutable versions, an append-only
log, one pointer per brand that stays coherent under concurrency, and the media lock of 0200
extended to the style's assets. Every test makes its own brands."""

from __future__ import annotations

import json
import os
import threading
from collections.abc import Callable
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from qualify_creative.brand_system.render_gate import PieceReport
from qualify_creative.brand_system.validator import VALIDATOR_VERSION, BrandContext
from qualify_shared.db.admin import admin_session
from qualify_shared.db.session import tenant_session
from sqlalchemy import create_engine, func, select, text
from sqlalchemy.exc import DBAPIError, IntegrityError, ProgrammingError

from qualify_api.catalog.business_media import BusinessMediaService
from qualify_api.catalog.business_media_models import BusinessMedia
from qualify_api.catalog.models import BrandProduct, ProductMedia
from qualify_api.catalog.service import CatalogService, MediaInUse
from qualify_api.creative import brand_style
from qualify_api.creative import brand_style_models as orm
from qualify_api.tenancy.models import Brand, Tenant

pytestmark = pytest.mark.db

TENANT_A = UUID("a0000000-0000-4000-8000-000025192165")
TENANT_B = UUID("b0000000-0000-4000-8000-000025192165")
_SAMPLE = Path(__file__).parents[2] / "creative/tests/fixtures/brand_style_compiled.library_v1.json"
TABLES = (
    "brand_style_rounds",
    "brand_style_versions",
    "brand_style_favorites",
    "brand_style_activations",
    "brand_style_active",
    "brand_style_asset_refs",
)


def _brand(tenant_id: UUID) -> UUID:
    with admin_session() as session:
        if session.get(Tenant, tenant_id) is None:
            session.add(
                Tenant(
                    id=tenant_id,
                    name=f"style-{tenant_id}",
                    country="CO",
                    timezone="America/Bogota",
                    currency="COP",
                )
            )
            session.flush()
        brand = Brand(tenant_id=tenant_id, name=f"style-{uuid4()}")
        session.add(brand)
        session.flush()
        return brand.id


@pytest.fixture
def brand() -> UUID:
    return _brand(TENANT_A)


def _doc(image: str | None = None) -> dict:
    """A real `ported_v0` document with its own name, optionally drawing one image."""
    doc = json.loads(_SAMPLE.read_text("utf-8"))["document"]
    doc["name"] = f"Estilo {uuid4().hex[:8]}"
    if image:
        doc["background"]["layers"] = [{"kind": "pattern_image", "image": image}]
    return doc


def _proposal() -> dict:
    """A real `v1` proposal, as the AI writes one."""
    face = {"family": "Archivo", "weight": 600}
    return {
        "id": "sample-navy",
        "name": f"Azul {uuid4().hex[:8]}",
        "style_family": "clásico cálido",
        "rationale": "Un azul profundo que deja ver bien el pan y el precio.",
        "colors": {
            "background": "#0b1f3a",
            "background_alt": "#10294a",
            "surface": "#fff6e0",
            "on_surface": "#0b1f3a",
            "ink": "#ffffff",
            "accent": "#ffd200",
            "on_accent": "#1a1a1a",
            "shadow": "#000000",
            "pop": "#2b5c99",
        },
        "typography": {"display": face, "body": face, "label": face},
        "background": {"variant": "rays"},
        "components": {
            "tag": {"variant": "tilted_block"},
            "headline": {"variant": "two_tone_stacked"},
            "price": {"variant": "flag"},
            "stamp": {"variant": "circle_ring", "ink": "on_surface"},
            "ticker": {"ink": "on_accent"},
            "product_frame": {"variant": "disc"},
        },
        "tone": {
            "voice": "Cercano y sencillo, como en el mostrador.",
            "tags": {"product_hero": "Recién hecho", "story": "Ven a probar"},
        },
        "recipes": {
            "product_hero": "product_hero.side",
            "product_alt": "product_hero.center",
            "story": "story.full_photo",
        },
    }


def _brand_context(doc: dict) -> BrandContext:
    """Every image the document names counts as the brand's for the validator: whether it
    still exists is what activating checks."""
    images = {
        layer["image"].removeprefix("asset://")
        for layer in doc["background"].get("layers", [])
        if isinstance(layer, dict) and layer.get("image")
    }
    return BrandContext(
        business_name="Negocio",
        product_names=[],
        places=[],
        has_second_price=False,
        image_ids=images,
    )


def _render(doc: dict, library: int | None = None) -> brand_style.RenderGate:
    pieces = list(doc["recipes"])
    return brand_style.RenderGate(
        doc_sha256=brand_style.doc_sha256(doc),
        library_version=library,
        reports=[PieceReport(piece=p, price_drawn=True, smallest_text_scale=1) for p in pieces],
        priced=dict.fromkeys(pieces, True),
    )


def _new(doc: dict) -> brand_style.NewStyleVersion:
    return brand_style.NewStyleVersion(
        origin="ported",
        schema_version="ported_v0",
        doc=doc,
        brand=_brand_context(doc),
        render=_render(doc),
        pipeline_version="test",
    )


def _ai(round_id: UUID | None, doc: dict, **extra: object) -> brand_style.NewStyleVersion:
    return brand_style.NewStyleVersion(
        origin="ai_proposal",
        schema_version="v1",
        library_version=1,
        doc=doc,
        brand=_brand_context(doc),
        render=_render(doc, library=1),
        pipeline_version="test",
        round_id=round_id,
        model_id="m",
        prompt_version="p",
        **extra,
    )


def _save(brand_id: UUID, doc: dict | None = None, *, tenant: UUID = TENANT_A) -> UUID:
    return brand_style.save_version(
        tenant_id=tenant, brand_id=brand_id, version=_new(doc or _doc())
    )


def _activate(
    brand_id: UUID,
    version_id: UUID,
    *,
    kind: str = "choose",
    key: str | None = None,
    tenant: UUID = TENANT_A,
) -> UUID:
    return brand_style.activate(
        tenant_id=tenant,
        brand_id=brand_id,
        version_id=version_id,
        kind=kind,
        request_key=key or str(uuid4()),
        actor_user_id=None,
    )


def _favorite(brand_id: UUID, version_id: UUID, on: bool = True) -> None:
    brand_style.set_favorite(
        tenant_id=TENANT_A,
        brand_id=brand_id,
        version_id=version_id,
        favorite=on,
        user_id=None,
    )


def _log(brand_id: UUID) -> list[orm.BrandStyleActivation]:
    with tenant_session(TENANT_A) as session:
        rows = session.scalars(
            select(orm.BrandStyleActivation)
            .where(orm.BrandStyleActivation.brand_id == brand_id)
            .order_by(orm.BrandStyleActivation.created_at)
        ).all()
        session.expunge_all()
        return list(rows)


def _active(brand_id: UUID) -> tuple[UUID, UUID] | None:
    with tenant_session(TENANT_A) as session:
        row = session.get(orm.BrandStyleActive, (TENANT_A, brand_id))
        return None if row is None else (row.version_id, row.activation_id)


def _count(table: str, brand_id: UUID, *, tenant: UUID = TENANT_A) -> int:
    with tenant_session(tenant) as session:
        return session.execute(
            text(f"SELECT count(*) FROM {table} WHERE brand_id = :b"), {"b": brand_id}
        ).scalar_one()


def _as_owner(tenant: UUID, sql: str, **params: object) -> None:
    engine = create_engine(os.environ["QUALIFY_MIGRATION_DSN"])
    try:
        with engine.begin() as conn:
            conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(tenant)})
            conn.execute(text(sql), params)
    finally:
        engine.dispose()


def _app_refused(sql: str, **params: object) -> None:
    with pytest.raises(ProgrammingError, match="permission denied"):
        with tenant_session(TENANT_A) as session:
            session.execute(text(sql), params)


def _round(brand_id: UUID, key: str) -> UUID:
    with tenant_session(TENANT_A) as session:
        row = orm.BrandStyleRound(
            tenant_id=TENANT_A,
            brand_id=brand_id,
            request_key=key,
            trigger="owner_more_options",
            requested_n=4,
            input_fingerprint="f",
            model_id="m",
            prompt_version="p",
            pricing_table_version="v",
            quoted_usd=0,
        )
        session.add(row)
        session.flush()
        return row.id


def _photo(brand_id: UUID) -> UUID:
    media_id = uuid4()
    with tenant_session(TENANT_A) as session:
        session.add(
            BusinessMedia(
                id=media_id,
                tenant_id=TENANT_A,
                brand_id=brand_id,
                media_type="image",
                object_key=f"gallery/{TENANT_A}/{media_id}/photo.jpg",
                content_type="image/jpeg",
                width=1080,
                height=1350,
                pipeline_version="gallery-ingest-v1",
            )
        )
    return media_id


def _product_photo(brand_id: UUID) -> tuple[UUID, UUID]:
    product_id, media_id = uuid4(), uuid4()
    with tenant_session(TENANT_A) as session:
        session.add(
            BrandProduct(
                id=product_id,
                tenant_id=TENANT_A,
                brand_id=brand_id,
                name=f"Copa {product_id.hex[:6]}",
                slug=f"copa-{product_id.hex}",
            )
        )
        session.flush()
        session.add(
            ProductMedia(
                id=media_id,
                tenant_id=TENANT_A,
                brand_id=brand_id,
                product_id=product_id,
                media_type="image",
                object_key=f"t/{TENANT_A}/uploads/catalog/{product_id}/{media_id}.jpg",
                content_type="image/jpeg",
            )
        )
    return product_id, media_id


def _catalog() -> CatalogService:
    return CatalogService(store=object())  # type: ignore[arg-type]  # rows only


def _tombstone(media_id: UUID) -> None:
    with tenant_session(TENANT_A) as session:
        session.execute(
            text("UPDATE business_media SET deleted_at = now() WHERE id = :m"), {"m": media_id}
        )


class _Deleted:
    objects = 0
    bytes = 0


class _Gate:
    def delete_gallery_media(self, tenant_id: UUID, media_id: UUID) -> _Deleted:
        return _Deleted()


def _gallery() -> BusinessMediaService:
    return BusinessMediaService(gate=_Gate(), staging_root=Path("/unused"))


def test_another_business_sees_and_touches_nothing(brand: UUID) -> None:
    photo = _photo(brand)
    version = _save(brand, _doc(f"asset://{photo}"))
    _round(brand, str(uuid4()))
    _activate(brand, version)
    _favorite(brand, version)
    brand_b = _brand(TENANT_B)
    for table in TABLES:
        assert _count(table, brand) > 0, table
        assert _count(table, brand, tenant=TENANT_B) == 0, table
    with pytest.raises(brand_style.StyleVersionNotFound):
        _activate(brand, version, tenant=TENANT_B)
    with pytest.raises(brand_style.StyleVersionNotFound):
        _activate(brand_b, version, tenant=TENANT_B)
    with pytest.raises(ProgrammingError, match="row-level security"):
        with tenant_session(TENANT_B) as session:
            session.execute(
                text(
                    "INSERT INTO brand_style_favorites (tenant_id, brand_id, version_id)"
                    " VALUES (:t, :b, :v)"
                ),
                {"t": TENANT_A, "b": brand, "v": version},
            )
    with pytest.raises(IntegrityError):  # its own tenant_id, A's brand: the key refuses
        _save(brand, tenant=TENANT_B)


def test_the_active_style_and_the_history_are_the_brand_s_alone(brand: UUID) -> None:
    other, brand_b = _brand(TENANT_A), _brand(TENANT_B)
    assert brand_style.active_style(tenant_id=TENANT_A, brand_id=brand) is None
    first_doc, second_doc = _doc(), _doc()
    first, second = _save(brand, first_doc), _save(brand, second_doc)
    one, two = _activate(brand, first), _activate(brand, second)

    active = brand_style.active_style(tenant_id=TENANT_A, brand_id=brand)
    history = brand_style.style_history(tenant_id=TENANT_A, brand_id=brand)
    assert [(h.activation_id, h.version_id, h.name, h.kind) for h in history] == [
        (two, second, second_doc["name"], "choose"),
        (one, first, first_doc["name"], "choose"),
    ]
    assert history[0].activated_at > history[1].activated_at
    assert (active.version_id, active.doc, active.since) == (
        second,
        second_doc,
        history[0].activated_at,
    )
    for tenant, asked in ((TENANT_A, other), (TENANT_B, brand), (TENANT_B, brand_b)):
        assert brand_style.active_style(tenant_id=tenant, brand_id=asked) is None
        assert brand_style.style_history(tenant_id=tenant, brand_id=asked) == ()


def test_a_refused_style_leaves_no_row(brand: UUID) -> None:
    doc = _doc()
    version = _new(doc)
    bad = brand_style.NewStyleVersion(**{**version.__dict__, "render": _render(_doc())})
    with pytest.raises(brand_style.StyleRefused):
        brand_style.save_version(tenant_id=TENANT_A, brand_id=brand, version=bad)
    assert _count("brand_style_versions", brand) == 0
    proposal = _ai(_round(brand, str(uuid4())), _proposal())  # a v1 drawn with another library
    drawn_elsewhere = brand_style.NewStyleVersion(
        **{**proposal.__dict__, "render": _render(proposal.doc, library=2)}
    )
    with pytest.raises(brand_style.StyleRefused, match="another library"):
        brand_style.save_version(tenant_id=TENANT_A, brand_id=brand, version=drawn_elsewhere)
    assert _count("brand_style_versions", brand) == 0
    stored = brand_style.save_version(tenant_id=TENANT_A, brand_id=brand, version=version)
    with tenant_session(TENANT_A) as session:
        row = session.get(orm.BrandStyleVersion, stored)
        assert row.validator_version == VALIDATOR_VERSION
        assert row.gate_report["doc_sha256"] == row.doc_sha256


def test_one_brand_cannot_use_another_brand_s_version(brand: UUID) -> None:
    other = _brand(TENANT_A)
    version = _save(brand)
    with pytest.raises(brand_style.StyleVersionNotFound):
        _activate(other, version)
    with pytest.raises(brand_style.StyleVersionNotFound):
        _favorite(other, version)
    with pytest.raises(IntegrityError):  # and the key refuses it without the service
        with tenant_session(TENANT_A) as session:
            session.execute(
                text(
                    "INSERT INTO brand_style_favorites (tenant_id, brand_id, version_id)"
                    " VALUES (:t, :b, :v)"
                ),
                {"t": TENANT_A, "b": other, "v": version},
            )


def test_a_version_is_immutable(brand: UUID) -> None:
    version = _save(brand)
    _app_refused("UPDATE brand_style_versions SET name = 'x' WHERE id = :v", v=version)
    _app_refused("DELETE FROM brand_style_versions WHERE id = :v", v=version)
    with pytest.raises(IntegrityError, match="immutable"):  # even the owner role
        _as_owner(TENANT_A, "UPDATE brand_style_versions SET name = 'x' WHERE id = :v", v=version)


def test_the_same_document_is_one_version(brand: UUID) -> None:
    doc = _doc()
    first = _save(brand, doc)
    assert _save(brand, dict(reversed(list(doc.items())))) == first
    assert _save(_brand(TENANT_A), doc) != first  # per brand
    with tenant_session(TENANT_A) as session:
        row = session.get(orm.BrandStyleVersion, first)
        assert (row.name, row.style_family, row.font_families) == (
            doc["name"],
            "clásico cálido",
            ["Archivo", "Unbounded"],
        )


def test_an_ai_proposal_needs_its_round_and_model(brand: UUID) -> None:
    round_id = _round(brand, str(uuid4()))
    brand_style.save_version(tenant_id=TENANT_A, brand_id=brand, version=_ai(round_id, _proposal()))
    with pytest.raises(IntegrityError, match="ck_brand_style_versions_round"):
        brand_style.save_version(tenant_id=TENANT_A, brand_id=brand, version=_ai(None, _proposal()))


def test_a_round_request_key_is_unique_per_business(brand: UUID) -> None:
    key = str(uuid4())
    _round(brand, key)
    with pytest.raises(IntegrityError, match="uq_brand_style_rounds_request"):
        _round(brand, key)


def test_going_back_is_a_new_activation(brand: UUID) -> None:
    first, second = _save(brand), _save(brand)
    _activate(brand, first)
    _activate(brand, second)
    back = _activate(brand, first, kind="rollback")
    assert [(r.version_id, r.previous_version_id, r.kind) for r in _log(brand)] == [
        (first, None, "choose"),
        (second, first, "choose"),
        (first, second, "rollback"),
    ]
    assert _active(brand) == (first, back)


def test_a_repeated_request_moves_nothing(brand: UUID) -> None:
    first, second = _save(brand), _save(brand)
    key = str(uuid4())
    activation = _activate(brand, first, key=key)
    assert _activate(brand, first, key=key) == activation
    later = _activate(brand, second)
    assert _activate(brand, first, key=key) == activation  # a late retry does not go back
    assert _active(brand) == (second, later)
    assert len(_log(brand)) == 2
    with pytest.raises(brand_style.RequestKeyReused):
        _activate(brand, second, key=key)


def _together(*jobs: Callable[[], object]) -> list[BaseException]:
    barrier, errors = threading.Barrier(len(jobs)), []

    def run(job: Callable[[], object]) -> None:
        barrier.wait()
        try:
            job()
        except BaseException as exc:  # noqa: BLE001 — reported to the test
            errors.append(exc)

    threads = [threading.Thread(target=run, args=(job,)) for job in jobs]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    return errors


def test_concurrent_activations_stay_in_one_line(brand: UUID) -> None:
    versions = [_save(brand) for _ in range(4)]
    assert _together(*(lambda v=v: _activate(brand, v) for v in versions)) == []
    log = _log(brand)
    assert [r.previous_version_id for r in log] == [None] + [r.version_id for r in log[:-1]]
    assert _active(brand) == (log[-1].version_id, log[-1].id)


def test_a_double_tap_is_one_activation(brand: UUID) -> None:
    version, key = _save(brand), str(uuid4())
    assert _together(*[lambda: _activate(brand, version, key=key)] * 3) == []
    assert len(_log(brand)) == 1


def test_the_log_only_grows_and_the_pointer_follows_it(brand: UUID) -> None:
    first, second = _save(brand), _save(brand)
    activation = _activate(brand, first)
    _app_refused("UPDATE brand_style_activations SET kind = 'choose' WHERE id = :a", a=activation)
    _app_refused("DELETE FROM brand_style_activations WHERE id = :a", a=activation)
    _app_refused("DELETE FROM brand_style_active WHERE brand_id = :b", b=brand)
    with pytest.raises(IntegrityError, match="fk_brand_style_active_activation"):
        with tenant_session(TENANT_A) as session:  # a version the log row does not name
            session.execute(
                text("UPDATE brand_style_active SET version_id = :v WHERE brand_id = :b"),
                {"v": second, "b": brand},
            )


def test_the_active_style_keeps_its_photos(brand: UUID) -> None:
    photo = _photo(brand)
    product_id, product_media = _product_photo(brand)
    styled = _save(brand, _doc(f"asset://{photo}"))
    product_styled = _save(brand, _doc(f"asset://{product_media}"))
    plain = _save(brand)  # no assets
    _activate(brand, styled)
    service = _gallery()
    with pytest.raises(
        MediaInUse, match="la usa un estilo de tu marca, actual o anterior"
    ) as refused:
        service.remove_business_media(tenant_id=TENANT_A, media_id=photo)
    assert refused.value.holders == ()
    with pytest.raises(IntegrityError):  # the trigger, without the service
        _tombstone(photo)

    _activate(brand, product_styled)  # the first photo is free again, this one held
    with pytest.raises(MediaInUse, match="estilo de tu marca"):
        _catalog().remove_media(tenant_id=TENANT_A, product_id=product_id, media_id=product_media)
    with pytest.raises(IntegrityError):
        with tenant_session(TENANT_A) as session:
            session.execute(text("DELETE FROM product_media WHERE id = :m"), {"m": product_media})
    service.remove_business_media(tenant_id=TENANT_A, media_id=photo)

    _activate(brand, plain)
    _catalog().remove_media(tenant_id=TENANT_A, product_id=product_id, media_id=product_media)
    before = _log(brand)
    for gone in (styled, product_styled):  # going back to a style that lost its photo
        with pytest.raises(brand_style.StyleAssetGone):
            _activate(brand, gone, kind="rollback")
        with pytest.raises(brand_style.StyleAssetGone):
            _favorite(brand, gone)
    assert len(_log(brand)) == len(before)
    assert _active(brand)[0] == plain


def test_a_favorite_keeps_its_photo_until_unmarked(brand: UUID) -> None:
    photo = _photo(brand)
    version = _save(brand, _doc(f"asset://{photo}"))
    unheld = _photo(brand)
    _save(brand, _doc(f"asset://{unheld}"))
    _tombstone(unheld)  # neither active nor favorite: it holds nothing
    _favorite(brand, version)
    _favorite(brand, version)
    assert _count("brand_style_favorites", brand) == 1
    with pytest.raises(IntegrityError):
        _tombstone(photo)
    _favorite(brand, version, on=False)
    _favorite(brand, version, on=False)
    _tombstone(photo)


def test_a_style_cannot_draw_what_is_not_the_brand_s(brand: UUID) -> None:
    other_photo = _photo(_brand(TENANT_A))
    for asset in (f"asset://{other_photo}", f"asset://{uuid4()}", "asset://not-an-id"):
        version = _save(brand, _doc(asset))
        with pytest.raises(brand_style.StyleAssetGone):
            _activate(brand, version)
    assert _active(brand) is None
    assert _count("brand_style_asset_refs", brand) == 0


def test_removing_a_photo_waits_for_an_activation_in_flight(brand: UUID) -> None:
    photo = _photo(brand)
    version = _save(brand, _doc(f"asset://{photo}"))
    outcome: list[BaseException] = []

    def remove() -> None:
        try:
            _gallery().remove_business_media(tenant_id=TENANT_A, media_id=photo)
        except BaseException as exc:  # noqa: BLE001 — reported to the test
            outcome.append(exc)

    thread = threading.Thread(target=remove)
    with tenant_session(TENANT_A) as session:  # the activation, not yet committed
        brand_style._activate(
            session,
            tenant_id=TENANT_A,
            brand_id=brand,
            version_id=version,
            kind="choose",
            request_key=str(uuid4()),
            actor_user_id=None,
        )
        thread.start()
        thread.join(timeout=1)
        assert thread.is_alive()  # «Quitar» waits for the commit
    thread.join(timeout=30)
    assert [type(e) for e in outcome] == [MediaInUse]


def test_deleting_a_brand_takes_its_style_with_it(brand: UUID) -> None:
    round_id = _round(brand, str(uuid4()))
    photo = _photo(brand)  # live, drawn by the active and by the favorite version
    first = _save(brand, _doc(f"asset://{photo}"))
    proposal = _proposal()
    proposal["background"] = {"variant": "pattern", "image": f"asset://{photo}"}
    child = _ai(round_id, proposal, parent_version_id=first)
    child = brand_style.NewStyleVersion(
        **{**child.__dict__, "brand": _brand_context(_doc(f"asset://{photo}"))}
    )
    second = brand_style.save_version(tenant_id=TENANT_A, brand_id=brand, version=child)
    _activate(brand, first)
    _activate(brand, second)
    _favorite(brand, first)
    _as_owner(TENANT_A, "DELETE FROM brands WHERE id = :b", b=brand)
    for table in TABLES:
        assert _count(table, brand) == 0, table
    with tenant_session(TENANT_A) as session:
        assert session.scalar(select(func.count()).where(Brand.id == brand)) == 0
        assert session.get(BusinessMedia, photo) is None


def test_a_reference_cannot_name_another_brand_s_photo(brand: UUID) -> None:
    other = _brand(TENANT_A)  # the same business
    version = _save(brand)
    for column, media_id, key in (
        ("business_media_id", _photo(other), "fk_brand_style_asset_refs_business"),
        ("product_media_id", _product_photo(other)[1], "fk_brand_style_asset_refs_product"),
    ):
        with pytest.raises(IntegrityError, match=key):
            with tenant_session(TENANT_A) as session:
                session.execute(
                    text(
                        "INSERT INTO brand_style_asset_refs"
                        f" (tenant_id, brand_id, style_version_id, {column})"
                        " VALUES (:t, :b, :v, :m)"
                    ),
                    {"t": TENANT_A, "b": brand, "v": version, "m": media_id},
                )


def test_while_the_brand_exists_only_the_style_rows_free_its_photo(brand: UUID) -> None:
    photo = _photo(brand)
    _activate(brand, _save(brand, _doc(f"asset://{photo}")))
    with pytest.raises(DBAPIError):
        _as_owner(TENANT_A, "DELETE FROM business_media WHERE id = :m", m=photo)
    for table in (
        "brand_style_active",
        "brand_style_activations",
        "brand_style_favorites",
        "brand_style_versions",
        "brand_style_rounds",
    ):
        _as_owner(TENANT_A, f"DELETE FROM {table} WHERE brand_id = :b", b=brand)
    assert _count("brand_style_asset_refs", brand) == 0
    _as_owner(TENANT_A, "DELETE FROM business_media WHERE id = :m", m=photo)
