"""m-25434925: «Siguiente» in Crear stays in «Qué decir» while its mandatory context is empty,
says so next to the button and takes the owner to the field; on a phone the field is in sight.
"""

from __future__ import annotations

import re

import pytest

from .conftest import OBJECTS_DIR, expect
from .style_fixtures import complete_brand, give_material, show_photos, visit

_SIZES = pytest.mark.parametrize("size", [(360, 740), (1280, 800)], ids=["360", "1280"])
# the field whole, between the step's head and what is drawn over the step (foot, assistant)
_IN_SIGHT = """() => {
  const f = document.getElementById('q-context-field').getBoundingClientRect();
  const top = document.querySelector('.q-step-head').getBoundingClientRect().bottom;
  const bottom = Math.min(document.querySelector('.q-step-slot').getBoundingClientRect().top,
    document.querySelector('main.q-panel').getBoundingClientRect().bottom);
  return f.top >= top && f.bottom <= bottom
    && document.querySelector('main.q-panel').scrollTop === 0;
}"""


def _to_say(app_server: str, page) -> None:  # noqa: ANN001
    """Crear, on «Imagen», at its step «Qué decir»."""
    sound = page.get_by_role("button", name="Ahora no")  # comes up over the head, when it wants
    page.add_locator_handler(sound, lambda: sound.click())
    visit(page, app_server + "/create")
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
    assert page.evaluate(_IN_SIGHT)

    page.get_by_role("button", name="Siguiente").click()
    expect(reason).to_have_text(re.compile(r"\S"))
    expect(reason).to_be_visible()  # with the field focused too, where the foot hides
    expect(field).to_be_focused()
    expect(step).to_have_text(said)

    field.press_sequentially("El almuerzo de hoy")
    expect(reason).to_have_text("")
    field.blur()
    page.get_by_role("button", name="Siguiente").click()
    expect(step).not_to_have_text(said)
