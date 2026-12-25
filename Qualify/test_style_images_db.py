"""`db`-marked (m-25389266): the images of a loaded brand style are apart from the owner's
photos, offered by no picker, and Tu marca reads those of the version asked for only."""

from __future__ import annotations

import io
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import pytest
from PIL import Image
from qualify_api.catalog import business_media
from qualify_api.catalog.business_media import (
    RESERVED_TITLE_TEXT,
    STYLE_EDIT_TEXT,
    STYLE_MEDIA_TITLE,
    STYLE_REMOVE_TEXT,
    BusinessMediaService,
)
from qualify_api.catalog.business_media_staging import OUTCOME_STAGED, StagedFile
from qualify_api.catalog.service import CatalogError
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
from .catalog_gallery_vm import outcome_messages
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


@pytest.mark.parametrize("name", [STYLE_MEDIA_TITLE, f"  {STYLE_MEDIA_TITLE.upper()}  "])
def test_no_owner_gives_a_medium_the_reserved_name(
    name: str, tmp_path: Path, _gallery: BusinessMediaService
) -> None:
    tenant, brand = _business()
    ids = {"tenant_id": tenant, "brand_id": brand}
    own = _gallery.add_business_photo(**ids, data=_jpeg(20), filename="local.jpg")
    with pytest.raises(CatalogError) as renamed:
        _gallery.update_business_media(
            tenant_id=tenant, media_id=own.id, title=name, description="", tags=[]
        )
    assert renamed.value.args[0] == RESERVED_TITLE_TEXT
    # nor by the file's own name, photo or video
    with pytest.raises(CatalogError):
        _gallery.add_business_photo(**ids, data=_jpeg(21), filename=f"{name}.jpg")
    staged = StagedFile(
        filename=f"{name}.mp4",
        outcome=OUTCOME_STAGED,
        relpath="",
        sha256="0" * 64,
        bytes=1,
    )
    _gallery._root = tmp_path
    assert _gallery.add_staged(**ids, staged=staged).error_text == RESERVED_TITLE_TEXT
    assert [m.title for m in _gallery.list_business_media(**ids)] == ["local"]


def test_a_style_image_is_never_edited_nor_removed_and_an_upload_says_where_it_is(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, _gallery: BusinessMediaService
) -> None:
    tenant, brand = _business()
    ids = {"tenant_id": tenant, "brand_id": brand}
    data = png((3, 4, uuid4().int % 250))
    folder = make_folder(tmp_path, sample_doc(image="t"), images={"t": data})
    _load(tenant, brand, folder, _gallery)
    # a later style, so the image is only a previous one's
    _style(tenant, brand, "Después")
    (style,) = _gallery.list_business_media(**ids)

    with pytest.raises(CatalogError) as removed:
        _gallery.remove_business_media(tenant_id=tenant, media_id=style.id)
    assert removed.value.args[0] == STYLE_REMOVE_TEXT
    for title in ("Otro nombre", ""):
        with pytest.raises(CatalogError) as edited:
            _gallery.update_business_media(
                tenant_id=tenant, media_id=style.id, title=title, description="", tags=[]
            )
        assert edited.value.args[0] == STYLE_EDIT_TEXT
    assert _gallery.list_business_media(**ids) == (style,)

    # the same file uploaded by the owner: one row still, and the message says where it is
    staged_file = tmp_path / "subida"
    staged_file.write_bytes(data)
    monkeypatch.setattr(business_media, "resolve_staged", lambda *_: staged_file)
    monkeypatch.setattr(business_media, "discard_staged", lambda *_: None)
    upload = StagedFile(
        filename="mia.png",
        outcome=OUTCOME_STAGED,
        relpath="x",
        sha256="",
        bytes=len(data),
    )
    row = catalog_gallery_provider.add_staged(tenant, brand, upload)
    assert row.duplicate and row.in_style
    assert outcome_messages([row]) == (
        "",
        "Esa foto ya está en tu Galería, en «Imágenes del estilo de tu marca».",
    )
    assert len(_gallery.list_business_media(**ids)) == 1
