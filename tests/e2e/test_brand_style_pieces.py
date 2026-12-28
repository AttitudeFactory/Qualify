"""m-25192166: a business's publications with the style of its brand, on a phone and a computer.

Every image is made by the real code and the real render service (`packages/render`,
`QUALIFY_RENDER_URL`); only the paid models are simulated (`stubs/brand_style_fakes.py`). The
business, its product, its photo and its two styles are invented here. Start the render
service first (`just render-up`; `just up` does not start it).

    QUALIFY_RENDER_URL=http://127.0.0.1:<port> just e2e tests/e2e/test_brand_style_pieces.py
"""

from __future__ import annotations

import copy
import hashlib
import io
import json
import os
import re
import sys
import tempfile
import time
import urllib.request
from collections.abc import Iterator
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import pytest

from .conftest import FAKE_ENV, STUBS_DIR, expect
from .test_piece_ad_destination import _business

RENDER = os.environ.get("QUALIFY_RENDER_URL", "http://localhost:3200")
#: What steers the simulated models: this run's own file, or the one an app already running with
#: `QUALIFY_E2E_FAKE_STYLE` reads (with `QUALIFY_E2E_BASE_URL` and `QUALIFY_E2E_OBJECTS_DIR`).
_GIVEN = os.environ.get("QUALIFY_E2E_FAKE_STYLE")
CONTROL = Path(_GIVEN or f"{tempfile.mkdtemp(prefix='qualify-e2e-style-')}/control.json")

CHANGE = "Cambiar el texto de la imagen"
WITHOUT = "Esta publicación salió sin el estilo de tu marca"


def _steer(**values: str) -> None:
    CONTROL.write_text(json.dumps(values))


@pytest.fixture(scope="module", autouse=True)
def simulated() -> Iterator[None]:
    """Before the app boots: it inherits this environment."""
    if os.environ.get("QUALIFY_E2E_BASE_URL") and not _GIVEN:
        pytest.skip("that app must run with QUALIFY_E2E_FAKE_STYLE (the simulated models)")
    try:
        urllib.request.urlopen(f"{RENDER}/health", timeout=3)  # noqa: S310 — localhost
    except OSError:
        pytest.skip(f"the render service is not running at {RENDER} (`just render-up`)")
    _steer(switch="off", texts="ok")
    os.environ.update(FAKE_ENV, QUALIFY_E2E_FAKE_STYLE=str(CONTROL), QUALIFY_RENDER_URL=RENDER)
    sys.path.insert(0, str(STUBS_DIR))
    import brand_style_fakes

    brand_style_fakes.install()
    yield


# -- an invented business ------------------------------------------------------------------


def _drawing(size: tuple[int, int], draw: Any, fmt: str) -> bytes:
    from PIL import Image, ImageDraw

    image = Image.new("RGBA", size, (0, 0, 0, 0))
    draw(ImageDraw.Draw(image))
    out = io.BytesIO()
    image.save(out, fmt, **({"lossless": True} if fmt == "WEBP" else {}))
    return out.getvalue()


def _logo(d: Any) -> None:
    d.rounded_rectangle((0, 0, 599, 239), 60, fill=(255, 210, 0, 255))
    d.ellipse((40, 50, 180, 190), fill=(11, 42, 74, 255))
    d.text((210, 85), "TALLER", fill=(11, 42, 74, 255), font_size=80)


def _chair(d: Any) -> None:
    wood, dark = (150, 85, 45, 255), (110, 60, 30, 255)
    d.rounded_rectangle((180, 40, 720, 520), 90, fill=wood)
    d.rounded_rectangle((250, 110, 650, 440), 60, fill=(214, 168, 120, 255))
    d.rounded_rectangle((120, 560, 780, 700), 50, fill=wood)
    for x in (150, 690):
        d.rectangle((x, 680, x + 60, 1080), fill=dark)
    for x in (270, 580):
        d.rectangle((x, 500, x + 50, 600), fill=dark)


_BLUE = {
    "background": "#0b2a4a",
    "background_alt": "#123a63",
    "surface": "#ffffff",
    "on_surface": "#0b2a4a",
    "ink": "#ffffff",
    "accent": "#ffd200",
    "on_accent": "#1a1a1a",
    "shadow": "#000000",
    "pop": "#2b5c99",
}
_GREEN = {**_BLUE, "background": "#1c4a2b", "background_alt": "#27653b", "on_surface": "#1c4a2b"}


class Shop:
    """The business behind the page: its styles, its files and its publications."""

    def __init__(self, tenant: UUID, user: UUID) -> None:
        from qualify_api.creative import composition
        from qualify_api.tenancy.models import Brand
        from qualify_shared.db.session import tenant_session
        from sqlalchemy import select

        self.tenant, self.user = tenant, user
        self.session = tenant_session
        with tenant_session(tenant) as session:
            self.brand = session.scalar(select(Brand.id))
        self.service = composition.production_content_service()
        self._catalog()
        self._kit()

    def _put(self, key: str, data: bytes) -> str:
        path = Path(os.environ["QUALIFY_OBJECT_STORE_DIR"]) / key
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return key

    def _catalog(self) -> None:
        import brand_style_fakes
        from qualify_api.catalog.models import BrandProduct, ProductMedia
        from sqlalchemy import text

        self.product, medium, cutout = uuid4(), uuid4(), uuid4()
        photo = brand_style_fakes.PHOTO.read_bytes()
        key = f"t/{self.tenant}/uploads/catalog/{self.product}/{medium}.jpg"
        self.photo = self._put(key, photo)
        cut = f"seasonal/{self.tenant}/{self.brand}/recortes/{cutout}-1.webp"
        self._put(cut, _drawing((900, 1100), _chair, "WEBP"))
        with self.session(self.tenant) as session:
            session.add(
                BrandProduct(
                    id=self.product,
                    tenant_id=self.tenant,
                    brand_id=self.brand,
                    name="Silla Nogal",
                    slug="silla-nogal",
                    description="Asiento de 45 cm, ancho, con respaldo curvo.",
                    price_amount=Decimal("22000"),
                    price_currency="COP",
                )
            )
            session.flush()
            session.add(
                ProductMedia(
                    id=medium,
                    tenant_id=self.tenant,
                    brand_id=self.brand,
                    product_id=self.product,
                    object_key=key,
                    media_type="image",
                    content_type="image/jpeg",
                )
            )
            session.flush()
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
                    "request": str(cutout),
                    "t": self.tenant,
                    "b": self.brand,
                    "p": self.product,
                    "m": medium,
                    "source": key,
                    "key": cut,
                },
            )

    def _kit(self) -> None:
        from qualify_api.creative.brand_service import BrandKitService

        kits = BrandKitService()
        kit = kits.get_kit(tenant_id=self.tenant, brand_id=self.brand)
        logo = self._put(f"t/{self.tenant}/brand/logo.png", _drawing((600, 240), _logo, "PNG"))
        kits.upsert_kit(
            tenant_id=self.tenant,
            brand_id=self.brand,
            kit=kit.model_copy(update={"logo_asset_key": logo}),
            user_id=self.user,
        )

    def use_style(self, name: str, colors: dict[str, str]) -> UUID:
        """The owner chose this style: it is the one in use from now on."""
        from qualify_api.creative import brand_style
        from qualify_api.creative.brand_style_models import BrandStyleRound

        from packages.api.tests.test_brand_style_db import _ai
        from packages.api.tests.test_style_layer import PROPOSAL

        with self.session(self.tenant) as session:
            round_ = BrandStyleRound(
                tenant_id=self.tenant,
                brand_id=self.brand,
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
        doc = {**copy.deepcopy(PROPOSAL), "name": name, "colors": colors}
        version = brand_style.save_version(
            tenant_id=self.tenant, brand_id=self.brand, version=_ai(round_id, doc)
        )
        brand_style.activate(
            tenant_id=self.tenant,
            brand_id=self.brand,
            version_id=version,
            kind="choose",
            request_key=str(uuid4()),
            actor_user_id=self.user,
        )
        return version

    def make(self, fmt: Any = None, *, own_photo: bool = False, price: str = "$22.000") -> UUID:
        """A new publication, from the brief to the stored image."""
        from qualify_api.catalog.models import ProductMedia
        from qualify_creative.enums import (
            AdImageMode,
            BriefObjective,
            ContentFormat,
            ContentKind,
            ImageRoute,
        )
        from qualify_creative.schemas import ContentBrief, MediaInputs
        from sqlalchemy import select

        media: dict[str, Any] = {"ad_mode": AdImageMode.PRODUCT}
        if own_photo:
            with self.session(self.tenant) as session:
                medium = session.scalar(select(ProductMedia.id))
            media = {"ad_mode": AdImageMode.OWN_PHOTO, "own_photo_ref": f"p:{medium}"}
        brief = ContentBrief(
            brand_id=self.brand,
            objective=BriefObjective.SALE,
            topic="Silla para leer",
            product_ref="Silla Nogal",
            image_route=ImageRoute.TEMPLATE_ONLY,
            kind=ContentKind.STATIC_FLYER,
            format=fmt or ContentFormat.FEED_4_5,
            variants=1,
            media=MediaInputs(
                product_keys=(self.photo,),
                price_line=price,
                brand_application_version=2,
                resource_plan_version=2,
                **media,
            ),
        )
        draft = self.service.create_draft(
            tenant_id=self.tenant, brand_id=self.brand, brief=brief, user_id=self.user
        )
        self.wait(draft)
        return draft

    def detail(self, draft: UUID) -> Any:
        return self.service.get_draft(tenant_id=self.tenant, draft_id=draft)

    def wait(self, draft: UUID, revision: int = 1) -> Any:
        for _ in range(180):
            found = self.detail(draft)
            if found.status != "drafting" and found.revision >= revision:
                assert found.status == "generated", (found.failure_reason, found.failure_detail)
                return found
            time.sleep(1)
        raise AssertionError("the publication was not made in time")

    def image(self, draft: UUID) -> tuple[str, dict[str, Any], str]:
        """`(key, params, sha256 of the stored file)` of the publication's image."""
        [item] = self.detail(draft).media
        data = (Path(os.environ["QUALIFY_OBJECT_STORE_DIR"]) / item.object_key).read_bytes()
        # without what the text checker read: it is kept for the next time, also when it refuses
        params = {k: v for k, v in item.params.items() if k != "text_checks"}
        return item.object_key, params, hashlib.sha256(data).hexdigest()

    def pins(self, draft: UUID) -> list[tuple[Any, ...]]:
        from qualify_api.creative.models import PieceLayer
        from sqlalchemy import select

        with self.session(self.tenant) as session:
            layers = session.scalars(
                select(PieceLayer)
                .where(PieceLayer.draft_id == draft)
                .order_by(PieceLayer.created_at)
            )
            return [(x.style_version_id, x.recipe_variant_id, x.cutout_id) for x in layers]


# -- the page --------------------------------------------------------------------------------


class Screen:
    def __init__(self, page: Any, base: str, width: int) -> None:
        self.page, self.base, self.width, self.shots = page, base, width, 0

    def open(self, draft: UUID) -> None:
        self.page.goto(f"{self.base}/drafts/{draft}")
        expect(self.page.locator(".q-rv-stage img").first).to_be_visible(timeout=60_000)
        self.loaded()

    def loaded(self) -> str:
        """The image is painted; its address."""
        self.page.wait_for_function(
            "() => { const i = document.querySelector('.q-rv-stage img');"
            " return i && i.complete && i.naturalWidth > 0 }",
            timeout=60_000,
        )
        overflow = self.page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
        assert overflow <= 0, f"{overflow}px wider than a screen of {self.width}px"
        return self.page.locator(".q-rv-stage img").first.get_attribute("src")

    def shot(self, name: str, at: Any = None) -> None:
        target = os.environ.get("QUALIFY_E2E_SHOTS")
        if not target:
            return
        if at is not None:
            at.scroll_into_view_if_needed()
        self.page.wait_for_timeout(700)
        self.shots += 1
        folder = Path(target)
        folder.mkdir(parents=True, exist_ok=True)
        self.page.screenshot(path=str(folder / f"{self.width}-{self.shots:02d}-{name}.png"))

    def whole(self, shape: str) -> None:
        """The image is seen whole, named by its real shape, and «Aprobar» can be tapped."""
        self.loaded()
        box, real = self.page.locator(".q-rv-stage img").first.evaluate(
            "i => [i.getBoundingClientRect(), [i.naturalWidth, i.naturalHeight]]"
        )
        assert abs(box["width"] / box["height"] - real[0] / real[1]) < 0.01, (box, real)
        expect(self.page.locator(".q-rv-stage .q-rv-mediabar")).to_contain_text(shape)
        self.page.get_by_role("button", name=re.compile("^Aprobar")).first.click(trial=True)

    def write(self, **texts: str) -> None:
        """«Cambiar textos»: opens the form when it is closed and writes in its fields."""
        if self.page.get_by_role("button", name=CHANGE, exact=True).is_visible():
            self.page.get_by_role("button", name=CHANGE, exact=True).click()
        for label, value in texts.items():
            field = self.page.get_by_role("textbox", name=label, exact=True)
            field.fill(value)
            field.blur()
        self.page.wait_for_timeout(800)

    def save(self) -> None:
        self.page.get_by_role("button", name="Guardar texto", exact=True).click()

    def another_version(self) -> None:
        self.page.get_by_role("button", name="Pedir otra versión", exact=True).click()
        self.page.get_by_role("button", name="Sí, pedir otra versión", exact=True).click()


@pytest.mark.parametrize("width", [375, 1280], ids=["telefono", "computador"])
def test_the_whole_journey(app_server: str, context: Any, width: int) -> None:
    from qualify_creative.enums import ContentFormat

    page, tenant, user, _email = _business(app_server, context)
    page.set_viewport_size({"width": width, "height": 812 if width < 500 else 900})
    shop, screen = Shop(tenant, user), Screen(page, app_server, width)

    # before the style: today's look
    _steer(switch="off", texts="ok")
    old = shop.make()
    assert shop.image(old)[1]["composer"] == "layer_still"

    blue = shop.use_style("Azul taller", _BLUE)
    _steer(switch="on", texts="ok")
    product, story = shop.make(), shop.make(ContentFormat.STORY_9_16, price="")
    square, mine = shop.make(ContentFormat.FEED_1_1), shop.make(own_photo=True)

    feed, tall = "Publicación 4:5", "Historia 9:16"
    for draft, name, shape in (
        (product, "producto-4x5", feed),
        (story, "historia", tall),
        (mine, "mi-foto", feed),
    ):
        assert shop.image(draft)[1]["composer"] == "brand_still", name
        assert shop.pins(draft)[0][0] == blue
        screen.open(draft)
        expect(page.get_by_text(WITHOUT)).to_have_count(0)
        # the style's letter and colours, whatever the kit has
        expect(page.get_by_text("de siempre")).to_have_count(0)
        screen.whole(shape)
        screen.shot(name, page.locator(".q-rv-stage img").first)
        screen.shot(
            f"{name}-aprobar", page.get_by_role("button", name=re.compile("^Aprobar")).first
        )

    # no design of the style for a square one: said before «Aprobar», with what to do
    screen.open(square)
    notice = page.get_by_text(WITHOUT)
    expect(notice).to_be_visible()
    expect(notice).to_contain_text("Puedes usarla así")
    screen.whole("Publicación cuadrada 1:1")
    screen.shot("cuadrada-con-aviso", notice)

    # «Cambiar textos»: a claim nobody saved is refused, and nothing changes
    before = shop.image(product)
    screen.open(product)
    screen.write(Texto="Envío gratis a todo el país.")
    screen.shot("cambiar-textos", page.get_by_role("button", name="Guardar texto"))
    screen.save()
    refused = page.get_by_text("no está en los datos de tu negocio")
    expect(refused).to_be_visible(timeout=60_000)
    screen.shot("texto-rechazado", refused)
    assert shop.image(product) == before
    # one the design cannot draw: the image stays too
    screen.write(**{"Texto": "Con asiento ancho y respaldo curvo.", "Título, línea 1": ""})
    screen.write(**{"Título, línea 2": ""})
    screen.save()
    empty = page.get_by_text("Título: este diseño lo necesita")
    expect(empty).to_be_visible(timeout=60_000)
    assert shop.image(product) == before

    # the brand changes its style, and the publication keeps its own
    green = shop.use_style("Verde patio", _GREEN)
    painted = screen.loaded()
    screen.write(**{"Título, línea 1": "Tu Silla Nogal", "Título, línea 2": "para leer"})
    screen.save()
    expect(page.get_by_text("Listo, cambiamos el texto de tu imagen.")).to_be_visible(
        timeout=90_000
    )
    page.wait_for_function(
        "src => document.querySelector('.q-rv-stage img')?.getAttribute('src') !== src",
        arg=painted,
    )
    screen.loaded()
    after = shop.image(product)
    assert after[2] != before[2] and after[1]["layer_source"] == "owner_edit"
    first, second = shop.pins(product)
    assert first == second and second[0] == blue != green
    screen.shot("textos-cambiados", page.locator(".q-rv-stage img").first)

    # approving it: the stored file is the one approved
    page.get_by_role("button", name=re.compile("^Aprobar")).first.click()
    expect(page.get_by_text("Aprobada. Todavía no se publica.")).to_be_visible(timeout=60_000)
    screen.shot("aprobada", page.get_by_text("Aprobada. Todavía no se publica."))
    assert shop.detail(product).status == "approved" and shop.image(product) == after
    from qualify_api.planner.draft_post_reader import DraftPostReader

    ready = DraftPostReader().get_publishable(tenant_id=tenant, post_id=product)
    assert [item.object_key for item in ready.media] == [after[0]]

    # another version of an old publication, and of one with a style no longer in use
    screen.open(old)
    screen.another_version()
    shop.wait(old, revision=2)
    screen.open(old)
    assert shop.image(old)[1]["composer"] == "layer_still"
    expect(page.get_by_text(WITHOUT)).to_have_count(0)
    screen.shot("otra-version-de-una-vieja")
    screen.open(mine)
    screen.another_version()
    shop.wait(mine, revision=2)
    screen.open(mine)
    assert shop.image(mine)[1]["composer"] == "brand_still" and shop.pins(mine)[-1][0] == blue
    screen.shot("otra-version-con-estilo")

    # a new version that cannot use the style: the one before stays, and it is said
    _steer(switch="on", texts="down")
    kept = shop.image(mine)
    screen.open(mine)
    screen.another_version()
    shop.wait(mine, revision=3)
    expect(page.get_by_text("No se pudo crear la nueva versión.")).to_be_visible(timeout=60_000)
    expect(page.get_by_text("Tu nueva versión está lista")).to_have_count(0)
    note = page.get_by_text("Se mantiene la versión anterior")
    expect(note).to_be_visible()
    expect(note).to_contain_text("no pudimos usar el estilo de tu marca")
    screen.shot("se-queda-la-anterior", note)
    assert shop.image(mine) == kept
    # a new publication: today's look, and why
    missed = shop.make()
    screen.open(missed)
    expect(page.get_by_text(WITHOUT)).to_contain_text("esta vez no pudimos usarlo")
    screen.shot("sin-estilo-esta-vez", page.get_by_text(WITHOUT))

    # the switch goes off with a publication open: its words can still be changed
    screen.open(story)
    screen.write()
    _steer(switch="off", texts="ok")
    shown = shop.image(story)
    fields = page.locator("input[aria-label]:visible")
    screen.shot("historia-abierta-al-apagar", fields.first)
    screen.write(**{"Título, línea 1": "Tu Silla Nogal"})
    screen.save()
    expect(page.get_by_text("Listo, cambiamos el texto de tu imagen.")).to_be_visible(
        timeout=90_000
    )
    now = shop.image(story)
    assert now[2] != shown[2] and now[1]["composer"] == "brand_still"
    assert shop.pins(story)[-1] == shop.pins(story)[0]
    screen.loaded()
    screen.shot("historia-cambiada-apagado", page.locator(".q-rv-stage img").first)
    # and what is made from now on has today's look
    plain = shop.make()
    assert shop.image(plain)[1]["composer"] == "layer_still"
    screen.open(plain)
    expect(page.get_by_text("sin el estilo de tu marca")).to_have_count(0)
    # another version of one that has the style says it lost it, and the way back is real
    screen.open(mine)
    screen.another_version()
    shop.wait(mine, revision=4)
    screen.open(mine)
    assert shop.image(mine)[1]["composer"] == "layer_still"
    lost = page.get_by_text("Esta versión salió sin el estilo de tu marca")
    expect(lost).to_contain_text("volver a la versión anterior")
    screen.shot("otra-version-apagado", lost)
    painted = screen.loaded()
    page.get_by_role("button", name=re.compile("^Versión 2")).click()
    page.wait_for_function(
        "src => document.querySelector('.q-rv-stage img')?.getAttribute('src') !== src",
        arg=painted,
    )
    expect(lost).to_have_count(0)
    screen.whole(feed)
    screen.shot("volver-a-la-anterior")
    page.get_by_role("button", name=re.compile("^Aprobar")).first.click()
    expect(page.get_by_text("Aprobada. Todavía no se publica.")).to_be_visible(timeout=60_000)
    assert shop.detail(mine).status == "approved" and shop.image(mine) == kept
    page.close()


def test_the_limits_of_the_text_check_say_what_to_do(app_server: str, context: Any) -> None:
    """The three sentences on a phone, and the way out that each one names."""
    from qualify_api import consumption
    from qualify_api.creative.image_pipeline import style_checked_texts, style_text_edit
    from qualify_api.creative.models import ImageAsset
    from sqlalchemy import select

    page, tenant, user, _email = _business(app_server, context)
    page.set_viewport_size({"width": 375, "height": 812})
    shop, screen = Shop(tenant, user), Screen(page, app_server, 375)
    shop.use_style("Azul taller", _BLUE)
    _steer(switch="on", texts="ok")
    draft = shop.make()
    before = shop.image(draft)

    def paid(times: int, of: UUID) -> None:
        with shop.session(tenant) as session:
            for _ in range(times):
                consumption.reserve(
                    session,
                    tenant_id=tenant,
                    brand_id=shop.brand,
                    operation=style_checked_texts.FEATURE,
                    provider=consumption.ANTHROPIC,
                    model_id="m",
                    idempotency_key=str(uuid4()),
                    metadata={"draft_id": str(of)},
                )

    def refused(said: str, name: str) -> None:
        screen.save()
        notice = page.get_by_text(said, exact=True)
        expect(notice).to_be_visible(timeout=60_000)
        screen.shot(name, notice)
        assert shop.image(draft) == before

    screen.open(draft)
    expect(
        page.get_by_text(
            re.compile(
                r"\d\d (ene|feb|mar|abr|may|jun|jul|ago|sep|oct|nov|dic) "
                r"\d{4}, \d\d:\d\d"
            )
        ).first
    ).to_be_visible()
    # another tap is asking about the same words
    with shop.session(tenant) as session:
        asset = session.scalar(select(ImageAsset.id).where(ImageAsset.draft_id == draft))
    style_checked_texts.claim(
        tenant,
        asset,
        {"product__description": "Una silla ancha."},
        draft_id=draft,
        brand_id=shop.brand,
        seconds=300,
    )
    screen.write(Texto="Una silla ancha.")
    refused(style_text_edit.BEING_CHECKED_TEXT, "se-esta-revisando")
    paid(19, draft)
    screen.write(Texto="Con respaldo curvo.")
    refused(style_text_edit.PUBLICATION_LIMIT_TEXT, "limite-de-la-publicacion")
    paid(40, uuid4())
    refused(style_text_edit.BUSINESS_LIMIT_TEXT, "limite-del-negocio")

    # «Cancelar» leaves it ready to be approved, and a text that goes away is not a check
    page.get_by_role("button", name="Cancelar", exact=True).click()
    page.get_by_role("button", name=re.compile("^Aprobar")).first.click(trial=True)
    screen.write(Texto="")
    screen.save()
    expect(page.get_by_text("Listo, cambiamos el texto de tu imagen.")).to_be_visible(
        timeout=90_000
    )
    assert shop.image(draft) != before


def test_a_long_title_is_never_cut_in_silence(app_server: str, context: Any) -> None:
    """On a phone: what is pasted stays whole, the field says it is too long before saving, and a
    title of the whole length it announces is drawn."""
    page, tenant, user, _email = _business(app_server, context)
    page.set_viewport_size({"width": 375, "height": 812})
    shop, screen = Shop(tenant, user), Screen(page, app_server, 375)
    shop.use_style("Azul taller", _BLUE)
    _steer(switch="on", texts="ok")
    draft = shop.make()
    before = shop.image(draft)
    screen.open(draft)
    screen.write()
    field = page.get_by_role("textbox", name="Título, línea 2", exact=True)
    warning = page.get_by_text("Es muy largo: quítale algunas letras.", exact=True)
    expect(warning).to_have_count(0)
    pasted = "silla de madera para leer en la terraza " * 5
    pasted = pasted.strip()
    field.fill("")
    field.click()
    page.keyboard.insert_text(pasted)  # as a paste: the browser would apply a `maxlength`
    counter = page.get_by_text(re.compile(rf"^{len(pasted)}/\d+$"))
    expect(counter).to_be_visible(timeout=30_000)
    expect(field).to_have_value(pasted)
    expect(warning).to_be_visible()
    screen.shot("titulo-muy-largo", warning)
    limit = int(counter.inner_text().split("/")[1])
    assert limit < len(pasted)
    screen.save()
    expect(
        page.get_by_text(f"Título, línea 2: admite como máximo {limit} caracteres.")
    ).to_be_visible(timeout=60_000)
    expect(field).to_have_value(pasted)
    assert shop.image(draft) == before

    screen.write(**{"Título, línea 2": pasted[:limit].strip()})
    expect(warning).to_have_count(0)
    screen.shot("titulo-justo", field)
    screen.save()
    expect(page.get_by_text("Listo, cambiamos el texto de tu imagen.")).to_be_visible(
        timeout=90_000
    )
    assert shop.image(draft) != before
    screen.open(draft)
    screen.shot("titulo-justo-dibujado", page.locator(".q-rv-stage img").first)
    page.close()
