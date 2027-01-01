"""m-25454613 / m-25454614 in «Crear»: the owner puts the logo and moves it and the text
over their own video, and what is created carries both where they were left.

Run: `just e2e-editar-video -k move_in_create` (it needs that recipe's switches; without
them it skips). Own videos, fake bucket, no paid call, no render service: what is checked
is what the screen asks for (`content_briefs.media`), not the finished video."""

from __future__ import annotations

import os
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from .conftest import expect
from .test_edit_made_clip import _Business, files, pytestmark  # noqa: F401 — the same switches

_TEXT = "2x1 hoy"


def _a_logo(business: _Business, folder: Path) -> str:
    from PIL import Image
    from qualify_api.creative.brand_kit_store import (
        BrandAsset,
        BrandKitStore,
        brand_asset_prefix,
    )

    picture = folder / "logo.png"
    Image.new("RGBA", (600, 300), (250, 200, 40, 255)).save(picture)
    key = f"{brand_asset_prefix(business.tenant, business.brand)}logo.png"
    business.put(key, picture)
    asset = BrandAsset(
        kind="logo",
        slot="main",
        object_key=key,
        filename="logo.png",
        content_type="image/png",
        label="",
    )
    BrandKitStore().replace_assets(
        tenant_id=business.tenant, brand_id=business.brand, assets=[asset]
    )
    return key


def _asked(business: _Business) -> dict[str, Any]:
    """What the screen asked for ({} = nothing yet)."""
    from qualify_shared.db.session import tenant_session
    from sqlalchemy import text

    with tenant_session(business.tenant) as session:
        return session.scalar(text("SELECT media FROM content_briefs LIMIT 1")) or {}


def _until(page: Any, ready: Callable[[], bool], what: str, seconds: int = 45) -> None:
    for _ in range(seconds * 2):
        if ready():
            return
        page.wait_for_timeout(500)
    raise AssertionError(what)


def _drag(page: Any, handle: Any, dx: float, dy: float) -> None:
    # a closing panel still covers the preview for a moment after it is hidden
    page.wait_for_function(
        """el => { const b = el.getBoundingClientRect();
           const x = b.x + b.width / 2, y = b.y + b.height / 2;
           return el.contains(document.elementFromPoint(x, y)); }""",
        arg=handle.element_handle(),
        timeout=3_000,
    )
    box = handle.bounding_box()
    assert box
    x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x + dx, y + dy, steps=8)
    page.mouse.up()


def _clip_with_a_video(
    app_server: str,
    page: Any,
    files: dict[str, Path],  # noqa: F811
    folder: Path,
) -> tuple[_Business, str, Any]:
    """«Crear» on «Clip» with one video of a business that has a logo: the business, the
    logo's key and the timeline's «Agregar»."""
    business = _Business(page, files)
    business.voice()
    logo_key = _a_logo(business, folder)

    # «Clip», with one video of the owner
    page.goto(f"{app_server}/create")
    clip = page.get_by_text("Un video corto sin presentador").first
    change = page.get_by_role("button", name="Cambiar", exact=True).first
    expect(change).to_be_visible(timeout=60_000)

    def offered() -> bool:
        if not clip.is_visible():
            change.click()  # a click before the page is alive does nothing
            page.wait_for_timeout(1500)
        return clip.is_visible()

    _until(page, offered, "«Clip» was never offered")
    clip.click()
    page.locator("#clip_timeline_drop input[type=file]").set_input_files(str(files["a.mp4"]))
    add = page.get_by_role("button", name="Agregar", exact=True)
    expect(add).to_be_visible(timeout=60_000)
    # the preview grows as the video loads: a menu opened before that goes off screen
    page.wait_for_timeout(3000)

    return business, logo_key, add


def test_the_logo_and_the_text_are_created_where_they_were_left(
    app_server: str,
    signed_up_page: Any,
    files: dict[str, Path],  # noqa: F811 — the fixture imported above
    tmp_path: Path,
) -> None:
    page = signed_up_page
    page.set_viewport_size({"width": 1280, "height": 1000})
    business, logo_key, add = _clip_with_a_video(app_server, page, files, tmp_path)

    # a text: it is seen as it is written, even at 0:00 while it is still appearing
    add.click()
    page.get_by_role("menuitem", name="Texto", exact=True).click()
    page.locator("#clip-text-field").fill(_TEXT)
    text = page.locator('[data-vt-handle^="texto-"]')
    expect(text).to_have_attribute("data-on", "", timeout=20_000)
    expect(text).to_have_attribute("data-picked", "")

    # the logo, top left; a change of size in a row of keys loses none
    panel = page.get_by_role("dialog").last
    panel.locator("[role=radio]:has(svg.lucide-stamp)").click()
    ours = panel.get_by_role("radiogroup", name="¿Cuál logo usas?")
    ours.get_by_role("radio", name="Tu logo", exact=True).click()
    logo = page.locator('[data-vt-handle="logo"]')
    expect(logo).to_have_attribute("data-on", "", timeout=20_000)
    panel.get_by_role("slider").focus()
    for _ in range(8):
        page.keyboard.press("ArrowRight")
    expect(panel.get_by_text("Tamaño: 30 %")).to_be_visible()
    panel.get_by_role("button", name="Listo", exact=True).last.click()
    expect(panel).to_be_hidden()

    # both are moved over the video: the logo down, the text on top of it
    frame = page.locator(".q-edit-preview__frame")
    frame.evaluate("el => el.scrollIntoView({block: 'center'})")
    page.wait_for_timeout(500)
    _drag(page, logo, 40, 60)
    at = page.locator("[data-vt-logo]")
    expect(at).not_to_have_attribute("data-y", "0.1406", timeout=15_000)
    page.locator(".q-tl__item", has_text=_TEXT).first.click(position={"x": 40, "y": 20})
    expect(text).to_have_attribute("data-picked", "", timeout=15_000)
    frame.evaluate("el => el.scrollIntoView({block: 'center'})")
    page.wait_for_timeout(500)
    here, there = text.bounding_box(), logo.bounding_box()
    assert here and there
    up = there["y"] + there["height"] / 2 - here["y"] - here["height"] / 2
    _drag(page, text, 0, up)
    # …said, and it never stops them
    expect(page.locator("[data-vt-notes]")).to_contain_text("tapa tu logo", timeout=15_000)

    # it is created as it was left
    page.locator(".q-edit").get_by_role("button", name="Listo", exact=True).last.click()
    page.wait_for_timeout(2000)  # the closing panel is drawn again
    page.get_by_role("button", name="Escribir de qué trata tu video").click()
    page.locator("#q-context-field").fill("Nuestras arepas de queso")
    page.wait_for_timeout(1500)
    for _ in range(2):
        page.get_by_role("button", name="Siguiente", exact=True).last.click()
        page.wait_for_timeout(2500)
    page.get_by_role("button", name="Crear", exact=True).last.click()
    _until(page, lambda: bool(_asked(business)), "nothing was created")
    media = _asked(business)
    assert media["brand_logo_key"] == logo_key
    assert media["clip_logo"]["width"] == pytest.approx(0.3)
    assert media["clip_logo"]["y"] > 0.2
    position = media["text_layers"][0]["position"]
    assert position["y"] == pytest.approx(media["clip_logo"]["y"], abs=0.03)


def test_a_text_just_put_is_seen_and_dragged_without_the_frame_changing(
    app_server: str,
    signed_up_page: Any,
    files: dict[str, Path],  # noqa: F811
    tmp_path: Path,
) -> None:
    page = signed_up_page
    page.set_viewport_size({"width": 360, "height": 780})
    _business, _key, add = _clip_with_a_video(app_server, page, files, tmp_path)

    add.click()
    page.get_by_role("menuitem", name="Texto", exact=True).click()
    page.locator("#clip-text-field").fill(_TEXT)
    panel = page.get_by_role("dialog").last
    panel.get_by_role("button", name="Listo", exact=True).last.click()
    expect(panel).to_be_hidden()

    # chosen, with the focus on it and the frame in view
    text = page.locator('[data-vt-handle^="texto-"]')
    expect(text).to_have_attribute("data-picked", "", timeout=20_000)
    expect(text).to_be_focused()
    expect(text).to_be_in_viewport()
    frame = page.locator(".q-edit-preview__frame")
    expect(frame).to_be_in_viewport(ratio=0.9)

    # dragged and let go: the frame keeps its size all along
    def height() -> float:
        return frame.bounding_box()["height"]

    size = height()
    at = page.locator("[data-seq-text]").first
    before = at.get_attribute("data-y")
    _drag(page, text, 0, -60)
    expect(at).not_to_have_attribute("data-y", before or "", timeout=15_000)
    assert height() == pytest.approx(size, abs=1)
    text.focus()
    page.keyboard.press("Escape")
    expect(text).not_to_have_attribute("data-picked", "")
    page.wait_for_timeout(1000)
    assert height() == pytest.approx(size, abs=1)

    # «Logo» is in «Agregar» too; with the AI parts that menu is full: it is a panel tab
    add.click()
    logo = page.get_by_role("menuitem", name="Logo", exact=True)
    if os.environ.get("QUALIFY_CLIP_AI_PARTS") == "on":
        effect = page.get_by_role("menuitem", name="Efecto", exact=True)
        expect(effect).to_be_visible()
        expect(logo).to_have_count(0)
        effect.click()
        page.get_by_role("dialog").last.locator("[role=radio]:has(svg.lucide-stamp)").click()
    else:
        logo.click()
    expect(page.get_by_role("radiogroup", name="¿Cuál logo usas?")).to_be_visible()
