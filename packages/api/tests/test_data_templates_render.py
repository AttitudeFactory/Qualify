"""m-25042561: «Ubicación» on the real render, with logos of every shape and the three
generations of library style plus a hand-ported one. Needs the render service:

    QUALIFY_RENDER_URL=http://localhost:3200 pytest -m integration <this file>
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
from qualify_creative.render.brand_still import (
    ASSET_PREFIX,
    BrandStillRequest,
    ComposedBrandStill,
    compose_brand_still,
)
from qualify_creative.render.client import RemotionRenderClient

from qualify_api.creative import data_templates as templates
from qualify_api.creative.data_templates import Template

pytestmark = pytest.mark.integration

PACKAGES = Path(__file__).parents[2]
FIXTURES = PACKAGES / "creative" / "tests" / "fixtures"
STYLES = {
    "ported": PACKAGES / "render" / "regression" / "brand_still" / "style.json",
    **{f"library_v{n}": FIXTURES / f"brand_style_compiled.library_v{n}.json" for n in (1, 2, 3)},
}
LOGOS = {"3:1": (360, 120), "1:1": (240, 240), "1:2": (150, 300), "1:3": (120, 360)}
ADDRESS = "Calle 10 # 5-20, Centro"


def _style(name: str) -> dict[str, Any]:
    loaded = json.loads(STYLES[name].read_text(encoding="utf-8"))
    return loaded.get("document", loaded)


def _draw(style: str, logo: str, fmt: str, address: str) -> ComposedBrandStill:
    url = os.environ.get("QUALIFY_RENDER_URL")
    if not url:
        pytest.skip("QUALIFY_RENDER_URL is not set")
    width, height = LOGOS[logo]
    mark = (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}">'
        f'<rect width="{width}" height="{height}" fill="#e7b96a"/></svg>'
    ).encode()
    document = templates.styled_document(_style(style), Template.LOCATION, fmt)
    content = templates.location_content(
        address, ASSET_PREFIX + hashlib.sha256(mark).hexdigest(), "Negocio de ejemplo"
    )
    request = BrandStillRequest(
        tenant_id=str(uuid4()),
        draft_id=str(uuid4()),
        style_version_id=str(uuid4()),
        recipe=Template.LOCATION.value,
        document=document,
        content=content,
    )
    return compose_brand_still(
        RemotionRenderClient(url, timeout_seconds=180),
        request,
        read_asset=lambda _: (mark, "image/svg+xml"),
        renew_failed=True,
    )


@pytest.mark.parametrize("fmt", templates.FORMATS)
@pytest.mark.parametrize("logo", LOGOS)
@pytest.mark.parametrize("style", STYLES)
def test_no_logo_covers_anything(style: str, logo: str, fmt: str) -> None:
    still = _draw(style, logo, fmt, ADDRESS)
    assert templates.layout_problem(still.piece_report, fmt) is None


@pytest.mark.parametrize("fmt", templates.FORMATS)
@pytest.mark.parametrize("style", STYLES)
def test_a_word_longer_than_the_canvas_is_refused(style: str, fmt: str) -> None:
    still = _draw(style, "1:1", fmt, "A" * 65)
    assert templates.layout_problem(still.piece_report, fmt) == "too_long"
