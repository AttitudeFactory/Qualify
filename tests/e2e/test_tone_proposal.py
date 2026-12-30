"""m-25446178: «Proponer desde mis publicaciones» in Voz y tono, in a browser, at desktop and
phone width (360 px). Without publications it says what to do and moves nothing; with them the
proposal is read first, «Descartar» leaves the four controls as they were, «Usar esta
propuesta» moves only the ones with a suggestion, and the brand changes only on «Guardar».
The model is `stubs/tone_proposal_fake.py`; the texts, the checks and the ledger are real.
"""

from __future__ import annotations

import os
import re
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from .conftest import _seed_instagram_connection, expect

_SHOTS = os.environ.get("QUALIFY_E2E_SHOTS", "")
_CAPTIONS = (
    "¡Épale vecino! Hoy hay empanadas calienticas, vente que se acaban",
    "Arepas recién hechas, pasa temprano por la tuya",
    "¡Qué fin de semana tan bonito! Gracias por venir a saludarnos",
)
_ASK = "Proponer desde mis publicaciones"


def _shot(page, name: str) -> None:  # noqa: ANN001 — a Playwright Page
    if _SHOTS:
        Path(_SHOTS).mkdir(parents=True, exist_ok=True)
        page.wait_for_timeout(1_000)  # painted after the scroll
        page.screenshot(path=str(Path(_SHOTS) / f"{name}.png"), full_page=False)


def _seed_publications(tenant_id: uuid.UUID, user_id: uuid.UUID) -> None:
    from qualify_api.connections.models import SocialConnection
    from qualify_api.inbox.models import MonitoredMedia
    from qualify_shared.db.session import tenant_session
    from sqlalchemy import select

    _seed_instagram_connection(tenant_id, user_id, [])
    with tenant_session(tenant_id) as session:
        connection_id = session.scalars(select(SocialConnection.id)).one()
        session.add_all(
            MonitoredMedia(
                tenant_id=tenant_id,
                connection_id=connection_id,
                external_media_id=uuid.uuid4().hex,
                is_monitored=True,
                caption=caption,
                media_posted_at=datetime.now(UTC) - timedelta(days=n),
            )
            for n, caption in enumerate(_CAPTIONS)
        )


def _saved_tone(page) -> dict[str, Any]:  # noqa: ANN001
    from qualify_api.creative.models import BrandKit
    from qualify_shared.db.session import tenant_session
    from sqlalchemy import select

    with tenant_session(page._qualify_e2e_tenant_id) as session:
        return dict(session.scalars(select(BrandKit.tone_axes)).one() or {})


@pytest.mark.parametrize("width", [1280, 360])
def test_the_owner_reads_the_proposal_and_decides(
    signed_up_page,  # noqa: ANN001
    app_server: str,
    width: int,
) -> None:
    page = signed_up_page
    page.set_viewport_size({"width": width, "height": 800})
    page.goto(f"{app_server}/brand/kit")
    section = page.locator("#seccion-voz")
    expect(section).to_be_visible(timeout=60_000)
    section.get_by_role("button", name=re.compile("^(Cambiar|Agregar)")).click()
    ask = section.get_by_role("button", name=_ASK)
    expect(ask).to_be_visible()
    sliders = section.get_by_role("slider")
    expect(sliders).to_have_count(4)

    def controls() -> list[int]:
        return [int(sliders.nth(n).get_attribute("aria-valuenow") or -1) for n in range(4)]

    before, saved = controls(), _saved_tone(page)
    ask.scroll_into_view_if_needed()
    _shot(page, f"1-pedir-{width}")

    # no publications: nothing is asked of the model, and the owner knows what to do
    ask.click()
    expect(section.get_by_text("Todavía no tenemos suficientes", exact=False)).to_be_visible(
        timeout=30_000
    )
    assert controls() == before
    _shot(page, f"2-sin-publicaciones-{width}")

    _seed_publications(page._qualify_e2e_tenant_id, page._qualify_e2e_user_id)
    ask.click()
    expect(section.get_by_text("Leyendo tus publicaciones", exact=False)).to_be_visible()
    _shot(page, f"3-leyendo-{width}")
    use = section.get_by_role("button", name="Usar esta propuesta")
    expect(use).to_be_visible(timeout=30_000)
    expect(section.get_by_text("«¡Épale vecino! Hoy hay empanadas calienticas,»")).to_be_visible()
    expect(section.get_by_text("Sin sugerencia", exact=False)).to_have_count(1)
    assert controls() == before and _saved_tone(page) == saved
    use.scroll_into_view_if_needed()
    _shot(page, f"4-propuesta-{width}")
    for button in (use, section.get_by_role("button", name="Descartar")):
        box = button.bounding_box()
        assert box is not None and round(box["height"]) >= 44 and box["x"] + box["width"] <= width
    assert page.evaluate("document.documentElement.scrollWidth") <= width + 1

    section.get_by_role("button", name="Descartar").click()
    expect(ask).to_be_visible()
    assert controls() == before

    ask.click()
    use.click()
    expect(section.get_by_text("Listo, movimos tus controles", exact=False)).to_be_visible()
    assert controls() == [90, 75, before[2], 10]
    assert _saved_tone(page) == saved  # still nothing until «Guardar»
    ask.scroll_into_view_if_needed()
    _shot(page, f"5-aceptada-{width}")

    section.get_by_role("button", name="Guardar", exact=True).click()
    expect(page.get_by_text("Sección guardada.")).to_be_visible(timeout=30_000)
    assert _saved_tone(page) == saved | {
        "formal_casual": 90,
        "sober_enthusiastic": 75,
        "brief_elaborate": 10,
    }
