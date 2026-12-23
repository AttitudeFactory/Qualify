"""m-25394059: on a phone, the first tap on «Guardar texto» (or «Cancelar») under the picture
counts while a field has the focus. Without `q-rv-editbar` on their row, the press blurred the
field, the bottom bar came back over the button and took the tap.

Same requirements as `test_brand_style_pieces.py` (the render service, simulated models).
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import pytest

from .conftest import expect
from .test_brand_style_pieces import _BLUE, CHANGE, Shop, _steer, simulated  # noqa: F401
from .test_piece_ad_destination import _business


def _shot(page: Any, name: str) -> None:
    if target := os.environ.get("QUALIFY_E2E_SHOTS"):
        Path(target).mkdir(parents=True, exist_ok=True)
        page.screenshot(path=str(Path(target) / f"{name}.png"))


@pytest.mark.parametrize("action", ["Guardar texto", "Cancelar"], ids=["guardar", "cancelar"])
@pytest.mark.parametrize("width", [360, 375])
def test_the_first_tap_under_the_picture_counts(
    app_server: str, browser: Any, width: int, action: str
) -> None:
    context = browser.new_context(
        viewport={"width": width, "height": 740}, has_touch=True, is_mobile=True
    )
    try:
        page, tenant, user, _email = _business(app_server, context)
        page.set_viewport_size({"width": width, "height": 740})
        shop = Shop(tenant, user)
        bar = page.locator(".q-bottom-bar")
        for style in ("off", "on"):
            if style == "on":
                shop.use_style("Azul taller", _BLUE)
            _steer(switch=style, texts="ok")
            draft = shop.make()
            page.goto(f"{app_server}/drafts/{draft}")
            page.get_by_role("button", name=CHANGE, exact=True).tap()
            field = page.get_by_role("textbox", name="Título", exact=True)
            field.tap()
            field.fill(f"Texto nuevo {style}")
            button = page.get_by_role("button", name=action, exact=True)
            # where the bar comes back to when the field loses the focus
            button.evaluate("b => b.scrollIntoView({block: 'end'})")
            page.wait_for_timeout(700)
            expect(field).to_be_focused()
            _shot(page, f"{width}-{style}-{action.split()[0].lower()}-antes-del-toque")
            button.tap()
            page.wait_for_timeout(5_000)
            _shot(page, f"{width}-{style}-{action.split()[0].lower()}-tras-un-toque")
            expect(button).to_have_count(0, timeout=60_000)
            expect(bar).to_be_visible()
    finally:
        context.close()
