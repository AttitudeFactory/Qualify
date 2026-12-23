"""Proposed brand styles for the browser tests (m-25042557): a business with its logo and one
product, and rounds that went through the real worker, queue and tables. Claude, the checks and
the render are the stubs of `packages/api/tests/test_brand_style_rounds_db.py`; the drawings are
plain coloured cards kept in the harness's fake bucket."""

from __future__ import annotations

import io
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from uuid import UUID, uuid4

NAMES = ("Neón morado", "Ola clara", "Crema suave", "Retro rosa")
_COLOURS = ((46, 16, 78), (214, 236, 246), (250, 243, 226), (233, 120, 150))


def _card(colour: tuple[int, int, int], size: tuple[int, int]) -> bytes:
    from PIL import Image, ImageDraw

    image = Image.new("RGB", size, colour)
    draw = ImageDraw.Draw(image)
    ink = (255, 255, 255) if sum(colour) < 400 else (30, 30, 40)
    w, h = size
    draw.ellipse((w * 0.2, h * 0.3, w * 0.8, h * 0.3 + w * 0.6), fill=ink)
    draw.rectangle((w * 0.1, h * 0.08, w * 0.7, h * 0.14), fill=ink)
    draw.rectangle((w * 0.1, h * 0.85, w * 0.5, h * 0.9), fill=ink)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def _doors(tenant: UUID) -> Any:
    from packages.api.tests import test_brand_style_rounds_db as rounds_db

    rounds_db.TENANT = tenant  # its helpers work on one business: this one
    return rounds_db


def brand_of(tenant: UUID) -> UUID:
    from qualify_api.tenancy.models import Brand
    from qualify_shared.db.session import tenant_session
    from sqlalchemy import select

    with tenant_session(tenant) as session:
        found = session.scalar(select(Brand.id).order_by(Brand.created_at))
    assert found is not None
    return found


def give_material(tenant: UUID, *, product: bool = True, reviewed: bool = False) -> None:
    """The logo (and one product with its photo) a round needs. `reviewed`: the photo has its
    approved cutout, so a round can be asked for without choosing it."""
    from qualify_shared.db.session import tenant_session
    from sqlalchemy import text

    brand = brand_of(tenant)
    with tenant_session(tenant) as session:
        session.execute(
            text("UPDATE brand_kits SET logo_asset_key = :logo WHERE brand_id = :b"),
            {"logo": f"t/{tenant}/uploads/logo-{brand}.png", "b": brand},
        )
    if product:
        rounds_db = _doors(tenant)
        photo = rounds_db._product(
            brand,
            "Arepa de queso",
            0,
            description="Arepa asada rellena de queso.",
            price_amount=Decimal("9000"),
            price_currency="COP",
        )
        if reviewed:
            rounds_db._cutout(brand, photo, "approved")


def complete_brand(tenant: UUID, user: UUID, *, complete: bool = True, spoken: bool) -> None:
    """The brand itself: without `complete` Crear says «Completa tu marca», and without
    `spoken` (its «Tu voz y tono» was never saved), «Tu marca todavía no tiene su voz»."""
    from qualify_api.creative.brand_kit_store import BrandKitStore
    from qualify_api.creative.brand_service import BrandKitService
    from qualify_api.creative.voice_service import VoiceProfileService

    ids = {"tenant_id": tenant, "brand_id": brand_of(tenant)}
    kits, voices = BrandKitService(), VoiceProfileService()
    kit = kits.get_kit(**ids)
    assert kit is not None
    examples = type(kit.do_examples)(["Arepas calientes, como en casa."] if complete else [])
    kits.upsert_kit(**ids, kit=kit.model_copy(update={"do_examples": examples}), user_id=user)
    if complete and voices.active_profile(**ids) is None:
        voices.adopt_from_kit(**ids, user_id=user)
    BrandKitStore().set_document_key(
        **ids, document="connect", key="voice_configured", value=spoken
    )


def show_photos(tenant: UUID, objects_dir: Path, *, cut: bool = False) -> None:
    """The files of the catalogue's photos, for the pages that show them; `cut`: with an approved
    cutout from now on."""
    from qualify_shared.db.session import tenant_session
    from sqlalchemy import text

    if cut:
        with tenant_session(tenant) as session:
            media = session.execute(text("SELECT id FROM product_media LIMIT 1")).scalar_one()
        _doors(tenant)._cutout(brand_of(tenant), media, "approved")
    with tenant_session(tenant) as session:
        keys = session.scalars(
            text(
                "SELECT object_key FROM product_media "
                "UNION SELECT object_key FROM product_media_cutouts"
            )
        ).all()
    for key in keys:
        path = objects_dir / key
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(_card((196, 120, 60), (1080, 1080)))


def visit(page, url: str) -> None:  # noqa: ANN001
    """Load `url` once the connection of the page before is closed. Loaded at once, Reflex may
    see the new connection first, take the tab for a copy of itself and give it a new token:
    the session is lost and the page goes to /login (seen in 1 of 20 loads)."""
    page.goto("about:blank")
    page.wait_for_timeout(300)
    page.goto(url)


def own_photo(tenant: UUID, objects_dir: Path, *, size: tuple[int, int] = (1080, 1350)) -> None:
    """A photo of the business (not of a product) in its Galería, with its file."""
    from qualify_api.catalog.business_media_models import BusinessMedia
    from qualify_shared.db.session import tenant_session

    media_id, brand = uuid4(), brand_of(tenant)
    key = f"gallery/{tenant}/{media_id}/photo.jpg"
    path = objects_dir / key
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(picture_file(size)["buffer"])
    with tenant_session(tenant) as session:
        session.add(
            BusinessMedia(
                id=media_id,
                tenant_id=tenant,
                brand_id=brand,
                media_type="image",
                object_key=key,
                content_type="image/jpeg",
                width=size[0],
                height=size[1],
                bytes=path.stat().st_size,
                pipeline_version="e2e",
            )
        )


def saved(tenant: UUID, table: str) -> int:
    from qualify_shared.db.session import tenant_session
    from sqlalchemy import text

    assert table in {"brand_products", "product_media", "product_media_cutouts"}
    with tenant_session(tenant) as session:
        return session.execute(text(f"SELECT count(*) FROM {table}")).scalar_one()  # noqa: S608


def picture_file(size: tuple[int, int], name: str = "foto.jpg") -> dict[str, Any]:
    """What a page's file input takes."""
    from PIL import Image

    buffer = io.BytesIO()
    Image.open(io.BytesIO(_card((196, 120, 60), size))).convert("RGB").save(buffer, format="JPEG")
    return {"name": name, "mimeType": "image/jpeg", "buffer": buffer.getvalue()}


def ask_round(tenant: UUID) -> Any:
    """A round asked for and waiting for its worker."""
    return _doors(tenant)._ask(brand_of(tenant))


def load_style(tenant: UUID) -> str:
    """The brand uses a style that was loaded by hand (`ported_v0`). Its name."""
    from qualify_api.creative import brand_style

    from packages.api.tests import test_brand_style_db as styles

    brand, doc = brand_of(tenant), styles._doc()
    version = brand_style.save_version(tenant_id=tenant, brand_id=brand, version=styles._new(doc))
    styles._activate(brand, version, tenant=tenant)
    return doc["name"]


def count_rounds(tenant: UUID) -> int:
    from qualify_shared.db.session import tenant_session
    from sqlalchemy import text

    with tenant_session(tenant) as session:
        return session.execute(text("SELECT count(*) FROM brand_style_rounds")).scalar_one()


def finish_round(tenant: UUID, asked: Any, objects_dir: Path, *, count: int = 4) -> list[UUID]:
    """The worker finishes `asked` with `count` options; 0: it fails. Their ids, in order."""
    from packages.api.tests import test_brand_style_rounds as offline

    stand = _doors(tenant).Stand()
    stand.claude.answer = [
        offline.proposal(n, name=NAMES[n - 1], rationale=f"Ronda {uuid4().hex}")
        for n in range(1, count + 1)
    ]

    turn = {"n": 0}

    def draw(request: Any, _read_asset: Any) -> Any:
        piece = request.recipe
        index = turn["n"] // 3 % len(_COLOURS)
        turn["n"] += 1
        size = (1080, 1920) if "story" in str(piece) else (1080, 1350)
        return SimpleNamespace(
            piece_report=offline.measured(piece), png=_card(_COLOURS[index], size)
        )

    kept = stand.objects.put_media

    def put(tenant_id: UUID, key: str, file: Any, content_type: str) -> None:
        # in the bucket before the round is stored: the page reads it at once
        kept(tenant_id, key, file, content_type)
        path = objects_dir / key
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(stand.objects.files[key])

    stand.objects.put_media = put
    # an approved cutout lives outside `t/`, which is all the stub opens
    opened = stand.objects.open_object
    stand.objects.open_object = lambda owner, key: (
        io.BytesIO(offline.picture(500)) if "/recortes/" in key else opened(owner, key)
    )
    stand.executor._draw = draw
    done = stand.work(asked)
    return [a.version_id for a in done.accepted]
