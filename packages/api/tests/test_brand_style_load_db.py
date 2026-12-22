"""`db`-marked tests of loading a brand's existing style (m-25042546, ADR 52 §2.9) against the
compose Postgres: idempotent, one brand only, and nothing active when a step fails. The render
service and the bucket are fakes."""

from __future__ import annotations

from pathlib import Path
from uuid import UUID, uuid4

import pytest
from botocore.exceptions import EndpointConnectionError
from qualify_shared.db.admin import admin_session
from qualify_shared.db.session import tenant_session
from sqlalchemy import text

from qualify_api.catalog.business_media import BusinessMediaService
from qualify_api.creative import brand_style, brand_style_load
from qualify_api.tenancy.models import Brand, Tenant

from .test_brand_style_load import FakeRender, make_folder, png, sample_doc, storage  # noqa: F401

pytestmark = pytest.mark.db

TENANT_A = UUID("a0000000-0000-4000-8000-000025042546")
TENANT_B = UUID("b0000000-0000-4000-8000-000025042546")


class FakeGate:
    def __init__(self) -> None:
        self.keys: list[str] = []

    def put_gallery_media(self, tenant_id, media_id, filename, fileobj, content_type) -> str:
        self.keys.append(f"gallery/{tenant_id}/{media_id}/{filename}")
        return self.keys[-1]

    def delete_gallery_media(self, tenant_id, media_id) -> None:
        return None


def _brand(tenant_id: UUID) -> UUID:
    with admin_session() as session:
        if session.get(Tenant, tenant_id) is None:
            session.add(
                Tenant(
                    id=tenant_id,
                    name=f"style-load-{tenant_id}",
                    country="CO",
                    timezone="America/Bogota",
                    currency="COP",
                )
            )
            session.flush()
        brand = Brand(tenant_id=tenant_id, name=f"Marca {uuid4().hex[:8]}")
        session.add(brand)
        session.flush()
        return brand.id


def _named(tenant_id: UUID, brand_id: UUID) -> str:
    with admin_session() as session:
        brand = session.get(Brand, brand_id)
        return f"{session.get(Tenant, tenant_id).name}/{brand.name}"


def _load(
    brand_id: UUID,
    folder: Path,
    gate: FakeGate,
    *,
    tenant: UUID = TENANT_A,
    render: FakeRender | None = None,
    apply: bool = True,
) -> brand_style_load.LoadResult:
    return brand_style_load.load_style(
        tenant_id=tenant,
        brand_id=brand_id,
        folder=folder,
        source="carpeta de prueba",
        loaded_by="pruebas",
        apply=apply,
        confirm_target=brand_style_load.read_target().confirmation,
        confirm_business=_named(tenant, brand_id),
        announce=lambda _: None,
        render_client=render or FakeRender(),
        media_service=lambda: BusinessMediaService(gate=gate, staging_root=Path("/unused")),
    )


def _counts(brand_id: UUID, *, tenant: UUID = TENANT_A) -> dict[str, int]:
    tables = (
        "business_media",
        "brand_style_versions",
        "brand_style_activations",
        "brand_style_active",
    )
    with tenant_session(tenant) as session:
        return {
            t: session.execute(
                text(f"SELECT count(*) FROM {t} WHERE brand_id = :b"), {"b": brand_id}
            ).scalar_one()
            for t in tables
        }


def test_loading_twice_gives_one_version_and_one_activation(tmp_path: Path) -> None:
    brand, neighbour, stranger = _brand(TENANT_A), _brand(TENANT_A), _brand(TENANT_B)
    folder = make_folder(tmp_path, sample_doc(image="trama"), images={"trama": png()})
    gate = FakeGate()
    assert _load(brand, folder, gate, apply=False).version_id is None
    assert set(_counts(brand).values()) == {0} and gate.keys == []

    first = _load(brand, folder, gate)
    again = _load(brand, folder, gate)
    assert first.active and not first.already_loaded
    assert again.already_loaded and again.version_id == first.version_id
    assert set(_counts(brand).values()) == {1} and len(gate.keys) == 1
    assert set(_counts(neighbour).values()) == {0}
    assert set(_counts(stranger, tenant=TENANT_B).values()) == {0}

    active = brand_style.active_style(tenant_id=TENANT_A, brand_id=brand)
    image = active.doc["background"]["layers"][0]["image"]
    with tenant_session(TENANT_A) as session:
        media = session.execute(
            text("SELECT id FROM business_media WHERE brand_id = :b"), {"b": brand}
        ).scalar_one()
        origin, report = session.execute(
            text("SELECT origin, gate_report FROM brand_style_versions WHERE id = :v"),
            {"v": first.version_id},
        ).one()
        kind = session.execute(
            text("SELECT kind FROM brand_style_activations WHERE brand_id = :b"), {"b": brand}
        ).scalar_one()
    assert image == f"asset://{media}"
    with tenant_session(TENANT_A) as session:
        title = session.execute(
            text("SELECT title FROM business_media WHERE id = :m"), {"m": media}
        ).scalar_one()
    assert title == "Imagen del estilo de tu marca"
    assert (origin, kind) == ("ported", "admin_load")
    assert report["load"]["source"] == "carpeta de prueba"
    assert report["load"]["loaded_by"] == "pruebas"
    assert len(report["load"]["source_sha256"]) == 64


def test_a_brand_of_another_business_is_refused(tmp_path: Path) -> None:
    brand = _brand(TENANT_A)
    _brand(TENANT_B)
    gate = FakeGate()
    with pytest.raises(brand_style_load.LoadRefused, match="not of that business"):
        _load(brand, make_folder(tmp_path, sample_doc()), gate, tenant=TENANT_B)
    assert set(_counts(brand).values()) == {0} and gate.keys == []


def test_a_render_failure_half_way_writes_nothing(tmp_path: Path) -> None:
    brand = _brand(TENANT_A)
    doc = sample_doc(image="trama")
    folder = make_folder(tmp_path, doc, images={"trama": png()})
    last = [r for r in doc["recipes"] if r != "hours"][-1]
    gate = FakeGate()
    with pytest.raises(brand_style_load.LoadRefused, match="render"):
        _load(brand, folder, gate, render=FakeRender(fail_on=last))
    assert set(_counts(brand).values()) == {0} and gate.keys == []


@pytest.mark.parametrize("apply", [False, True])
def test_a_full_gallery_is_refused_before_anything_is_written(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, apply: bool
) -> None:
    brand = _brand(TENANT_A)
    monkeypatch.setattr(BusinessMediaService, "free_places", lambda self, **_: (3, 0))
    folder = make_folder(tmp_path, sample_doc(image="trama"), images={"trama": png()})
    gate = FakeGate()
    with pytest.raises(brand_style_load.LoadRefused, match="room for 0"):
        _load(brand, folder, gate, apply=apply)
    assert set(_counts(brand).values()) == {0} and gate.keys == []


def test_a_bucket_failure_is_one_sentence_and_leaves_no_style(tmp_path: Path) -> None:
    class Unreachable(FakeGate):
        def put_gallery_media(self, *_: object) -> str:
            raise EndpointConnectionError(endpoint_url="https://invented.example")

    brand = _brand(TENANT_A)
    folder = make_folder(tmp_path, sample_doc(image="trama"), images={"trama": png()})
    with pytest.raises(brand_style_load.LoadRefused, match="^storage: could not save"):
        _load(brand, folder, Unreachable())
    assert set(_counts(brand).values()) == {0}


def test_a_failure_after_the_images_says_which_were_saved(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(**_: object) -> None:
        raise RuntimeError("secret detail")

    brand = _brand(TENANT_A)
    folder = make_folder(tmp_path, sample_doc(image="trama"), images={"trama": png()})
    with monkeypatch.context() as patch:
        patch.setattr(brand_style, "activate", broken)
        with pytest.raises(brand_style_load.LoadRefused) as refused:
            _load(brand, folder, FakeGate())
    message = str(refused.value)
    assert "Already saved in the Galería: trama.png; nothing was activated" in message
    assert "does not duplicate" in message and "secret detail" not in message
    assert _load(brand, folder, FakeGate()).active
    assert _counts(brand)["business_media"] == 1
