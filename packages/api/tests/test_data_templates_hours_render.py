"""m-25042561: «Horarios» on the real render. Needs the render service:

    QUALIFY_RENDER_URL=http://localhost:3200 pytest -m integration <this file>

Every face of the library drawn as title and text face at once, in both cases, both formats,
the four styles, over a usual week, a broken one and the longest one. `-k` picks a sample.
"""

from __future__ import annotations

import hashlib
import json
import os
from datetime import time
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

import pytest
from qualify_creative.brand_system.render_gate import check_render
from qualify_creative.render.brand_still import (
    ASSET_PREFIX,
    BrandStillRequest,
    ComposedBrandStill,
    compose_brand_still,
)
from qualify_creative.render.client import RemotionRenderClient

from qualify_api.business_info.hours import Shift
from qualify_api.creative import data_templates as templates
from qualify_api.creative.data_templates import Template

from .test_data_templates_render import FACES, STYLES

pytestmark = pytest.mark.integration


def _week(days: range, *ranges: tuple[time, time]) -> list[Shift]:
    return [Shift(day, opens, closes) for day in days for opens, closes in ranges]


WEEKS = {
    "usual": _week(range(1, 6), (time(8), time(18))) + _week(range(6, 7), (time(9), time(13))),
    "nights": _week(range(2, 5), (time(18), time(23)))
    + _week(range(5, 7), (time(23), time(2)))
    + _week(range(7, 8), (time(12), time(0))),
    # seven different days with a break: a full week, short of the most that can be saved
    "broken": [
        Shift(day, time(start, 30), time(start + 4, 15 + day))
        for day in range(1, 8)
        for start in (7, 14)
    ],
    "longest": [
        Shift(day, time(start, 30), time(start + 2, 15 + day))
        for day in range(1, 8)
        for start in (6, 11, 17)
    ],
}


def _method(name: str, currency: str = "", later: bool = False) -> SimpleNamespace:
    return SimpleNamespace(name=name, currency=currency, pay_on_delivery=later)


#: «Formas de pago»: one, a usual set, and the most that can be offered (10, 20 letters each).
PAYMENTS = {
    "one": [_method("Nequi", "COP")],
    "some": [
        _method("Nequi", "COP"),
        _method("Daviplata", "COP"),
        _method("Zelle", "USD"),
        _method("Efectivo", later=True),
    ],
    "ten": [_method(f"Transferencia banco{n}", ("COP", "USD", "VES")[n % 3]) for n in range(10)],
    "ten_alike": [_method(f"Transferencia banco{n}", "COP") for n in range(10)],
    "on_delivery": [_method("Efectivo al recibir", later=True), _method("Efectivo", later=True)],
}
#: «Contacto»: WhatsApp, Instagram and web, alone, all, and the longest that can be saved.
CONTACTS = {
    "phone": ("+57 300 123 4567", "", ""),
    "all": ("+57 300 123 4567", "negocio.de_ejemplo", "minegocio.com/menu"),
    "long": ("+598 99 123 456", "a" * 30, "minegocio.com/" + "carta" * 6),
}
#: «Menú»: a full page of short names, and one of long ones under their sections.
MENUS = {
    "menu_full": [templates.Dish("Otros", f"Plato número {n}", "$18.000") for n in range(12)],
    "menu_long": [
        templates.Dish(("Platos", "Bebidas")[n // 4], f"Ensalada con pollo asado {n}", "$32.000")
        for n in range(8)
    ],
}
MARK = (
    b'<svg xmlns="http://www.w3.org/2000/svg" width="120" height="360">'
    b'<rect width="120" height="360" fill="#e7b96a"/></svg>'
)


def _draw(style: str, week: str, fmt: str, face: str, upper: bool) -> str:
    """What the template's own fitting ends with: a problem's code, or «»."""
    url = os.environ.get("QUALIFY_RENDER_URL")
    if not url:
        pytest.skip("QUALIFY_RENDER_URL is not set")
    loaded = json.loads(STYLES[style].read_text(encoding="utf-8"))
    look: dict[str, Any] = loaded.get("document", loaded)
    for role in ("display", "body", "label"):
        weights = FACES[face].weights
        weight = max(weights) if role != "body" else min(weights, key=lambda w: abs(w - 600))
        look["typography"][role].update(family=face, weight=weight)
    look["typography"]["display"]["uppercase"] = upper
    library = None if style == "ported" else int(style[-1])
    client = RemotionRenderClient(url, timeout_seconds=300)
    if week in MENUS:
        template, rows = Template.MENU, templates.menu_pages(MENUS[week], 12)[0]
    elif week in PAYMENTS:
        template, rows = Template.PAYMENTS, templates.payment_rows(PAYMENTS[week])
    elif week in CONTACTS:
        template, rows = Template.CONTACT, templates.contact_rows(*CONTACTS[week])
    else:
        template, rows = Template.HOURS, templates.hours_rows(WEEKS[week])
    name = templates.recipe_name(template)
    ref = ASSET_PREFIX + hashlib.sha256(MARK).hexdigest()

    def attempt(fit: templates.Fit, tied: bool) -> tuple[Any, str | None, bool]:
        document = templates.styled_document(look, template, fmt, fit, rows)
        content = templates.rows_content(template, rows, ref, fit.name, tied=tied)

        def draw(drawn: dict[str, Any]) -> ComposedBrandStill:
            request = BrandStillRequest(
                tenant_id=str(uuid4()),
                draft_id=str(uuid4()),
                style_version_id=str(uuid4()),
                recipe=name,
                document=drawn,
                content=content,
            )
            return compose_brand_still(
                client, request, read_asset=lambda _: (MARK, "image/svg+xml"), renew_failed=True
            )

        still = draw(document)
        evened = templates.even_columns(document, still.piece_report, fmt)
        if evened:
            document, still = evened, draw(evened)
        problem = templates.layout_problem(still.piece_report, fmt, document["recipes"][name])
        return (still, document, draw), problem, templates.name_wraps(still.piece_report)

    if template is Template.MENU:  # its first page, at the least size, as a long one is drawn
        _, (still, document, draw), problem = templates.fit_drawing(
            "Negocio de ejemplo",
            lambda fit: attempt(fit, True),
            start=templates.Fit(grow_to=1, glued=False, size=templates.MENU_SIZES[0]),
            sizes=(1,),
        )
        return problem or "; ".join(
            check_render([still.piece_report], {name: False}, library_version=library)
        )
    if template is Template.CONTACT:
        _, (still, document, draw), problem = templates.fit_drawing(
            "Negocio de ejemplo",
            lambda fit: attempt(fit, True),
            start=templates.Fit(grow_to=templates.CONTACT_SIZES[0], glued=False),
            sizes=templates.CONTACT_SIZES,
            smaller_on=("too_wide", "too_long"),
        )
    else:
        _, (still, document, draw), problem = templates.fit_rows(
            "Negocio de ejemplo", attempt, rows
        )
    if problem:
        return problem
    if template is Template.CONTACT:
        if even := templates.even_gaps(document, still.piece_report, fmt):
            again = draw(even)
            recipe = even["recipes"][template.value]
            assert templates.layout_problem(again.piece_report, fmt, recipe) is None
            document, still = even, again
    moved = templates.centred(document, still.piece_report, fmt)
    for_air = templates.spread(document) if template is Template.PAYMENTS else None
    moved = moved or for_air
    if moved:
        again = draw(moved)
        recipe = moved["recipes"][name]
        if not templates.layout_problem(again.piece_report, fmt, recipe) and templates.keeps_sizes(
            still.piece_report, again.piece_report
        ):
            still = again
    return "; ".join(check_render([still.piece_report], {name: False}, library_version=library))


@pytest.mark.parametrize("fmt", templates.FORMATS)
@pytest.mark.parametrize("week", ["usual", "broken", "longest"])
@pytest.mark.parametrize("upper", [False, True], ids=["mixed", "upper"])
@pytest.mark.parametrize("face", FACES)
@pytest.mark.parametrize("style", STYLES)
def test_a_saved_week_is_never_refused(
    style: str, face: str, upper: bool, week: str, fmt: str
) -> None:
    # the most that can be saved does not fit the widest faces: it says so, never a cut
    accepted = ("", "too_long") if week == "longest" else ("",)
    assert _draw(style, week, fmt, face, upper) in accepted


@pytest.mark.parametrize("fmt", templates.FORMATS)
@pytest.mark.parametrize("style", STYLES)
def test_a_week_past_midnight_is_drawn(style: str, fmt: str) -> None:
    assert _draw(style, "nights", fmt, "Archivo", False) == ""


@pytest.mark.parametrize("fmt", templates.FORMATS)
@pytest.mark.parametrize("methods", PAYMENTS)
@pytest.mark.parametrize("face", ["Archivo", "Unbounded", "Pacifico", "Caveat"])
@pytest.mark.parametrize("style", STYLES)
def test_the_ways_of_paying_are_drawn(style: str, face: str, methods: str, fmt: str) -> None:
    assert _draw(style, methods, fmt, face, False) == ""


@pytest.mark.parametrize("fmt", templates.FORMATS)
@pytest.mark.parametrize("contact", CONTACTS)
@pytest.mark.parametrize("face", ["Archivo", "Unbounded", "Pacifico", "Caveat"])
@pytest.mark.parametrize("style", STYLES)
def test_the_ways_to_reach_the_business_are_drawn(
    style: str, face: str, contact: str, fmt: str
) -> None:
    # the longest address may not fit a wide face whole: it says so, never a cut
    accepted = ("", "too_long") if contact == "long" else ("",)
    assert _draw(style, contact, fmt, face, False) in accepted


@pytest.mark.parametrize("fmt", templates.FORMATS)
@pytest.mark.parametrize("menu", MENUS)
@pytest.mark.parametrize("face", ["Archivo", "Unbounded", "Pacifico", "Caveat"])
@pytest.mark.parametrize("style", STYLES)
def test_a_page_of_a_menu_is_drawn(style: str, face: str, menu: str, fmt: str) -> None:
    # a face that draws large asks for fewer lines a page: it says so, never a cut
    assert _draw(style, menu, fmt, face, False) in ("", "too_long")
