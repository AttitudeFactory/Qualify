"""`db`-marked (m-25389266): the images of a loaded brand style are apart from the owner's
photos, offered by no picker, and Tu marca reads those of the version asked for only."""

from __future__ import annotations

import io
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import pytest
from PIL import Image
from qualify_api.catalog.business_media import BusinessMediaService
from qualify_api.creative import brand_style_load
from qualify_api.tenancy.models import Brand, Tenant
from qualify_shared.db.session import tenant_session

from packages.api.tests.test_brand_style_load import (  # noqa: F401 — `storage` is a fixture
    FakeRender,
    make_folder,
    png,
    sample_doc,
    storage,
)
from packages.api.tests.test_brand_style_load_db import FakeGate

from . import brand_style_provider, catalog_gallery_provider, gen_gallery_pick_provider
from .auth_state import AuthState
from .catalog_choose_state import CatalogChooseState
from .test_brand_style_db import _business, _style

pytestmark = pytest.mark.db


@pytest.fixture(autouse=True)
def _gallery(monkeypatch: pytest.MonkeyPatch) -> BusinessMediaService:
    service = BusinessMediaService(gate=FakeGate(), staging_root=Path("/unused"))
    monkeypatch.setattr(catalog_gallery_provider, "_service", lambda: service)
    monkeypatch.setattr(gen_gallery_pick_provider, "list_products", lambda *_: [])
    return service


def _jpeg(shade: int) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (40, 40), (shade, shade, shade)).save(buffer, format="JPEG")
    return buffer.getvalue()


def _load(tenant: UUID, brand: UUID, folder: Path, service: BusinessMediaService) -> UUID:
    with tenant_session(tenant) as session:
        named = f"{session.get(Tenant, tenant).name}/{session.get(Brand, brand).name}"
    result = brand_style_load.load_style(
        tenant_id=tenant,
        brand_id=brand,
        folder=folder,
        source="carpeta de prueba",
        loaded_by="pruebas",
        apply=True,
        confirm_target=brand_style_load.read_target().confirmation,
        confirm_business=named,
        announce=lambda _: None,
        render_client=FakeRender(),
        media_service=lambda: service,
    )
    assert result.version_id is not None
    return result.version_id


async def test_style_images_are_apart_and_never_offered(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, _gallery: BusinessMediaService
) -> None:
    (tenant, brand), (other, other_brand) = _business(), _business()
    own = _gallery.add_business_photo(
        tenant_id=tenant, brand_id=brand, data=_jpeg(10), filename="local.jpg"
    )
    folder = make_folder(
        tmp_path, sample_doc(image="trama"), images={"trama": png((1, 2, uuid4().int % 250))}
    )
    loaded = _load(tenant, brand, folder, _gallery)

    snapshot = catalog_gallery_provider.load_gallery(tenant, brand)
    assert [item.media_id for item in snapshot.items] == [str(own.id)]
    assert [i.label for i in snapshot.style_items] == ["Imagen 1 de 1 del estilo de tu marca"]
    # «Elegir de tu Galería» of Crear and the Clip
    business, _ = gen_gallery_pick_provider.gallery_choices(tenant, brand)
    assert [c.token for c in business] == [f"n:{own.id}"]

    # `?elegir=1&medios=n:<id>` does not bring one in
    style_id = next(
        m.id
        for m in _gallery.list_business_media(tenant_id=tenant, brand_id=brand)
        if m.id != own.id
    )
    auth = AuthState()
    auth.session_tenant_id = str(tenant)

    async def get_state(_self: Any, _cls: type) -> Any:
        return auth

    monkeypatch.setattr(CatalogChooseState, "get_state", get_state)
    monkeypatch.setattr(
        CatalogChooseState, "_query", lambda _: {"medios": f"n:{style_id},n:{own.id}"}
    )
    monkeypatch.setattr("Qualify.catalog_choose_state.list_products", lambda *_: [])
    state = CatalogChooseState()
    await CatalogChooseState.resume.fn(state)
    assert state.chosen == [f"n:{own.id}"]

    # Tu marca: only what the version asked for draws, and only to its own business
    images = brand_style_provider.load_style_images(tenant, loaded)
    assert len(images) == 1 and images[0].src.startswith("/r2media/")
    assert brand_style_provider.load_style_images(tenant, _style(tenant, brand, "Sin")) == []
    assert brand_style_provider.load_style_images(other, loaded) == []
    assert catalog_gallery_provider.load_gallery(other, other_brand).style_items == ()
