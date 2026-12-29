"""m-25434925: «Siguiente» in Crear stays in «Qué decir» while its mandatory context is empty,
says so next to the button and under the field, and takes the owner to it; on a phone the field
is in sight. The «Usar mi foto» case needs the text layer: `QUALIFY_IMAGE_LAYER=on pytest <file>`.
"""

from __future__ import annotations

import os
import re

import pytest

from .conftest import OBJECTS_DIR, expect
from .style_fixtures import complete_brand, give_material, show_photos, visit

_SIZES = pytest.mark.parametrize("size", [(360, 740), (1280, 800)], ids=["360", "1280"])
# the field (and, with `selector`, the line under it) whole, between the step's head and what is
# drawn over the step (foot, assistant)
_IN_SIGHT = """(selector) => {
  const f = document.getElementById('q-context-field').getBoundingClientRect();
  const last = selector ? document.querySelector(selector).getBoundingClientRect() : f;
  const top = document.querySelector('.q-step-head').getBoundingClientRect().bottom;
  const foot = document.querySelector('.q-step-slot').getBoundingClientRect();
  const bottom = Math.min(innerHeight, foot.height ? foot.top : innerHeight,
    document.querySelector('main.q-panel').getBoundingClientRect().bottom);
  return f.top >= top - 1 && last.bottom <= bottom + 1;
}"""
_ERROR = "#q-context-field-error"
_LAYER = os.environ.get("QUALIFY_IMAGE_LAYER", "").strip().lower() == "on"


def _in_sight(page, selector: str = "") -> None:  # noqa: ANN001
    page.wait_for_function(_IN_SIGHT, arg=selector, timeout=10_000)  # once the step settles


def _unscrolled(page) -> None:  # noqa: ANN001
    # the step's settle brings the panel back to the top
    page.wait_for_function("document.querySelector('main.q-panel').scrollTop === 0")


def _to_say(app_server: str, page, query: str = "") -> None:  # noqa: ANN001
    """Crear, on «Imagen», at its step «Qué decir»."""
    sound = page.get_by_role("button", name="Ahora no")  # comes up over the head, when it wants
    page.add_locator_handler(sound, lambda: sound.click())
    visit(page, app_server + "/create" + query)
    expect(page.locator(".q-step-count").first).to_be_visible(timeout=30_000)
    image = page.locator("main.q-panel").get_by_text("Imagen", exact=True).locator("visible=true")
    more = page.get_by_text("Cambiar", exact=True).locator("visible=true")
    expect(image.or_(more).first).to_be_visible(timeout=15_000)
    if not image.count():
        more.first.click()
    image.last.click()
    page.get_by_role("button", name="Siguiente").click()
    expect(page.locator("#q-context-field")).to_be_visible()


@_SIZES
@pytest.mark.parametrize("complete", [False, True], ids=["brand-incomplete", "brand-complete"])
def test_siguiente_asks_for_the_context(
    app_server: str, signed_up_page, size: tuple[int, int], complete: bool
) -> None:  # noqa: ANN001
    page, tenant = signed_up_page, signed_up_page._qualify_e2e_tenant_id
    page.set_viewport_size({"width": size[0], "height": size[1]})
    give_material(tenant)
    show_photos(tenant, OBJECTS_DIR)
    if complete:
        complete_brand(tenant, page._qualify_e2e_user_id, spoken=True)
    _to_say(app_server, page)
    step = page.locator(".q-step-count").first
    said = step.inner_text()
    reason = page.locator("#q-step-reason-page")
    field = page.locator("#q-context-field")
    expect(reason).to_have_text("")
    _unscrolled(page)
    _in_sight(page)
    # named by its visible title, not by the example inside it
    expect(page.get_by_role("textbox", name="Describe la escena")).to_be_visible()

    page.get_by_role("button", name="Siguiente").click()
    expect(reason).to_have_text(re.compile(r"\S"))
    expect(field).to_be_focused()
    expect(step).to_have_text(said)
    error = page.locator(_ERROR)
    expect(error).to_be_visible()
    expect(error).to_have_text(reason.text_content())
    expect(field).to_have_attribute("aria-invalid", "true")
    expect(field).to_have_attribute("aria-describedby", _ERROR[1:])
    _in_sight(page, _ERROR)

    page.wait_for_timeout(1000)  # the focus is held a moment after the tap
    field.blur()
    page.get_by_role("button", name="Siguiente").click()  # still missing: there again
    expect(field).to_be_focused()

    field.press_sequentially("El almuerzo de hoy")
    expect(reason).to_have_text("")
    expect(page.locator(_ERROR)).to_have_count(0)
    expect(field).to_have_attribute("aria-invalid", "false")
    field.blur()
    page.get_by_role("button", name="Siguiente").click()
    expect(step).not_to_have_text(said)


def test_with_the_keyboard_up_the_field_and_its_reason_are_in_sight(
    app_server: str, signed_up_page
) -> None:  # noqa: ANN001
    """360 × 400: what a phone leaves above its keyboard."""
    page = signed_up_page
    page.set_viewport_size({"width": 360, "height": 740})
    _to_say(app_server, page)
    page.wait_for_timeout(1500)  # the step's own focus and scroll are done, as for a person
    page.set_viewport_size({"width": 360, "height": 400})
    page.get_by_role("button", name="Siguiente").click()
    expect(page.locator("#q-context-field")).to_be_focused()
    expect(page.locator(_ERROR)).to_be_visible()
    expect(page.locator(".q-step-slot")).to_be_hidden()  # the foot steps aside, as everywhere
    page.wait_for_timeout(1000)  # the focus is held a moment, then the scroll stays
    _in_sight(page, _ERROR)


@pytest.mark.skipif(not _LAYER, reason="«Usar mi foto» needs QUALIFY_IMAGE_LAYER=on")
def test_with_one_photo_the_field_is_whole_and_asks_what_the_switch_asks(
    app_server: str, signed_up_page
) -> None:  # noqa: ANN001
    from qualify_shared.db.session import tenant_session
    from sqlalchemy import text

    page, tenant = signed_up_page, signed_up_page._qualify_e2e_tenant_id
    page.set_viewport_size({"width": 360, "height": 740})
    give_material(tenant)
    show_photos(tenant, OBJECTS_DIR)
    with tenant_session(tenant) as session:
        product = session.execute(text("SELECT id FROM brand_products")).scalar_one()
    _to_say(app_server, page, f"?producto={product}")
    switch = page.get_by_role("switch", name="Usar mi foto")
    expect(switch).not_to_be_checked()
    _unscrolled(page)
    _in_sight(page)

    switch.click()
    expect(page.get_by_role("textbox", name="¿Qué dice tu publicación?")).to_be_visible()
    page.locator("#q-context-field").fill("")
    page.locator("#q-context-field").blur()
    page.wait_for_timeout(1000)
    page.get_by_role("button", name="Siguiente").click()
    expect(page.locator(_ERROR)).to_have_text(
        "Escribe qué dice tu publicación: es lo único obligatorio."
    )
