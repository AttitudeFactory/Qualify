"""m-25042561: «Ubicación» on the real render. Needs the render service:

    QUALIFY_RENDER_URL=http://localhost:3200 pytest -m integration <this file>

The grid: every display face of the library in both cases, both formats, a hand-ported style
and the three library generations, with the tallest logo (the worst case: every other one ends
higher in the same box). The four logo shapes and long words run over the widest faces.
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
from qualify_creative.brand_system.library import load_fonts
from qualify_creative.brand_system.render_gate import check_render
from qualify_creative.render.brand_still import (
    ASSET_PREFIX,
    BrandStillRequest,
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
FACES = load_fonts().families
#: The faces that needed their title smaller, plus the widest ones.
EXTREMES = ("Pacifico", "Baloo 2", "Kalam", "Unbounded", "Comfortaa")
LOGOS = {"3:1": (360, 120), "1:1": (240, 240), "1:2": (150, 300), "1:3": (120, 360)}
ADDRESS = "Calle 10 # 5-20, Centro"


def _draw(
    style: str,
    logo: str,
    fmt: str,
    address: str,
    face: tuple[str, bool] | None,
    *,
    body: bool = False,
) -> str:
    """What the template's own fitting ends with: a problem's code, or «». `face` is the title's,
    and with `body` also the address's."""
    url = os.environ.get("QUALIFY_RENDER_URL")
    if not url:
        pytest.skip("QUALIFY_RENDER_URL is not set")
    width, height = LOGOS[logo]
    mark = (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}">'
        f'<rect width="{width}" height="{height}" fill="#e7b96a"/></svg>'
    ).encode()
    loaded = json.loads(STYLES[style].read_text(encoding="utf-8"))
    look: dict[str, Any] = loaded.get("document", loaded)
    if face:
        family, upper = face
        look["typography"]["display"].update(
            family=family, uppercase=upper, weight=max(FACES[family].weights)
        )
        if body:
            look["typography"]["body"].update(family=family, weight=min(FACES[family].weights))
    library = None if style == "ported" else int(style[-1])
    client = RemotionRenderClient(url, timeout_seconds=300)

    def attempt(fit: templates.Fit) -> tuple[Any, str | None, bool]:
        request = BrandStillRequest(
            tenant_id=str(uuid4()),
            draft_id=str(uuid4()),
            style_version_id=str(uuid4()),
            recipe=Template.LOCATION.value,
            document=templates.styled_document(look, Template.LOCATION, fmt, fit),
            content=templates.location_content(
                address,
                ASSET_PREFIX + hashlib.sha256(mark).hexdigest(),
                fit.name,
                glued=fit.glued,
                tied=fit.tied,
            ),
        )
        still = compose_brand_still(
            client, request, read_asset=lambda _: (mark, "image/svg+xml"), renew_failed=True
        )
        report = still.piece_report
        return report, templates.layout_problem(report, fmt), templates.name_wraps(report)

    _, report, problem = templates.fit_drawing(
        "Negocio de ejemplo", attempt, lambda fit: templates.ties(address, fit)
    )
    if problem:
        return problem
    return "; ".join(
        check_render([report], {Template.LOCATION.value: False}, library_version=library)
    )


@pytest.mark.parametrize("fmt", templates.FORMATS)
@pytest.mark.parametrize("upper", [False, True], ids=["mixed", "upper"])
@pytest.mark.parametrize("face", FACES)
@pytest.mark.parametrize("style", STYLES)
def test_a_short_address_is_never_refused(style: str, face: str, upper: bool, fmt: str) -> None:
    assert _draw(style, "1:3", fmt, ADDRESS, (face, upper)) == ""


@pytest.mark.parametrize("fmt", templates.FORMATS)
@pytest.mark.parametrize("logo", LOGOS)
@pytest.mark.parametrize("face", EXTREMES)
@pytest.mark.parametrize("style", STYLES)
def test_no_logo_covers_anything(style: str, face: str, logo: str, fmt: str) -> None:
    assert _draw(style, logo, fmt, ADDRESS, (face, True)) == ""


@pytest.mark.parametrize("fmt", templates.FORMATS)
@pytest.mark.parametrize("style", STYLES)
def test_a_word_longer_than_the_canvas_is_refused(style: str, fmt: str) -> None:
    assert _draw(style, "1:1", fmt, "A" * 65, None) == "too_long"


@pytest.mark.parametrize("fmt", templates.FORMATS)
@pytest.mark.parametrize("face", ["Syne", "Unbounded"])
@pytest.mark.parametrize("address", ["Apartamento 1203 - 1204", "Avenida Circunvalar # 100A - 205"])
def test_holding_a_number_together_never_refuses_it(address: str, face: str, fmt: str) -> None:
    assert _draw("library_v3", "1:1", fmt, address, (face, False), body=True) == ""


def test_a_long_word_that_fitted_still_does() -> None:
    address = "Urbanizaciónlosalmendrosdelnorte"
    assert _draw("library_v3", "1:1", "4:5", address, ("Sour Gummy", False), body=True) == ""
