"""m-25434924: «Interesados», the WhatsApp menu with its sections and «Configuración»
show at most one filled button at a time, at 360 and 1280 px, and in «Interesados» someone
already contacted does not look like someone still waiting.

A filled button is a visible, enabled `solid` one: a chosen chip (`aria-pressed`) is not,
and neither is a switched-off one, which is drawn grey. With a window open, only the
window's own buttons count.
With an app already running (QUALIFY_E2E_BASE_URL), the three tests that flip a switch of
the app need its QUALIFY_E2E_SWITCHES here and skip otherwise.
With QUALIFY_E2E_SHOTS set, every state writes a screenshot (light and dark) and its count.

Nothing is sent or generated, and nothing reaches Meta: seeded rows, the menu's text edited on
screen, and a publication against a stand-in that stays in the test database.
"""

from __future__ import annotations

import json
import os
import re
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from .chat_fixtures import (
    E2E_PLATFORM_APP,
    _platform_app,
    seed_cash_method,
    seed_products_and_offer,
)
from .conftest import SWITCHES_DIR, expect
from .test_menu_propose import _seed as _seed_menu
from .test_tu_numero_moved import _set_number

pytestmark = pytest.mark.e2e

_SHOTS = os.environ.get("QUALIFY_E2E_SHOTS", "")
_MENU = "/chats/ajustes/whatsapp"
_WAITING, _CONTACTED = "Ana Pendiente", "Luis Contactado"

_FILLED = """
() => {
  const shown = el => el.getClientRects().length
    && getComputedStyle(el).visibility !== 'hidden'
    && el.getBoundingClientRect().width > 1;
  const windows = [...document.querySelectorAll('[role=dialog], [role=alertdialog]')]
    .filter(shown);
  const root = windows.at(-1) || document.body;
  return [...root.querySelectorAll('.rt-BaseButton.rt-variant-solid')]
    .filter(el => shown(el) && !el.hasAttribute('aria-pressed')
      && !el.matches(':disabled, [data-disabled]'))
    .map(el => (el.innerText || el.getAttribute('aria-label') || '').trim());
}
"""


class _Count:
    """Counts the filled buttons of each state and keeps every excess for the end."""

    def __init__(self, page: Any, width: int) -> None:
        self.page, self.width = page, width
        self.found: dict[str, list[str]] = {}
        page.set_viewport_size({"width": width, "height": 800})

    def state(self, name: str, *, main: str | None = None) -> None:
        """``main`` is the button that has to be the only filled one; "" for none."""
        if main:
            button = self.page.locator(".rt-BaseButton.rt-variant-solid:visible", has_text=main)
            expect(button.first).to_be_visible(timeout=60_000)
        self.page.wait_for_timeout(700)
        found = self.found[name] = self.page.evaluate(_FILLED)
        if main is not None:
            assert found == ([main] if main else []), f"{name}: {found}"
        if not _SHOTS:
            return
        out = Path(_SHOTS)
        out.mkdir(parents=True, exist_ok=True)
        (out / f"{name}-{self.width}.json").write_text(json.dumps(found, ensure_ascii=False))
        # The shell scrolls inside: a tall window shows the whole screen.
        self.page.set_viewport_size({"width": self.width, "height": 1800})
        for theme in ("light", "dark"):
            # The app's own switch, tapped from the page: a window covers it for the mouse.
            self.page.evaluate(
                "t => document.documentElement.classList.contains(t) || document"
                ".querySelector('[aria-label=\"Cambiar entre tema claro y oscuro\"]').click()",
                theme,
            )
            self.page.wait_for_timeout(500)
            path = str(out / f"{name}-{self.width}-{theme}.png")
            self.page.screenshot(path=path, animations="disabled")
        self.page.set_viewport_size({"width": self.width, "height": 800})

    def done(self) -> None:
        extra = {name: found for name, found in self.found.items() if len(found) > 1}
        assert not extra, f"more than one filled button at {self.width} px: {extra}"


def _switch(page: Any, name: str) -> None:
    """Flips a switch of the booted app for this page's business."""
    if os.environ.get("QUALIFY_E2E_BASE_URL") and not os.environ.get("QUALIFY_E2E_SWITCHES"):
        pytest.skip("the running app's QUALIFY_E2E_SWITCHES is needed here")
    _flag(page, name).touch()


def _flag(page: Any, name: str) -> Path:
    return SWITCHES_DIR / f"{name}-{page._qualify_e2e_tenant_id}"


def _open(page: Any, path: str) -> None:
    page.goto(re.match(r"https?://[^/]+", page.url)[0] + path)


def _seed_leads(tenant_id: uuid.UUID, *, all_contacted: bool = False) -> None:
    from qualify_api.leads.models import Lead
    from qualify_shared.db.session import tenant_session

    now = datetime.now(UTC)
    with tenant_session(tenant_id) as session:
        for number, (name, contacted) in enumerate(
            [(_WAITING, None), ("Beto Pendiente", None), (_CONTACTED, now - timedelta(hours=2))]
        ):
            session.add(
                Lead(
                    tenant_id=tenant_id,
                    full_name=name,
                    whatsapp_phone=f"+57300555010{number}",
                    interest="Arepa con queso",
                    consent_at=now - timedelta(days=1),
                    consent_policy_version="e2e",
                    contacted_at=contacted or (now if all_contacted else None),
                )
            )


def _look(page: Any, person: str) -> list[str]:
    """How the button that writes to ``person`` is painted."""
    link = page.get_by_role("link", name=f"Escribirle a {person} por WhatsApp")
    expect(link).to_be_visible(timeout=60_000)
    page.wait_for_timeout(700)  # the list reads again after the page opens
    height, *look = link.evaluate(
        "el => { const s = getComputedStyle(el); return [el.getBoundingClientRect().height,"
        " s.backgroundColor, s.backgroundImage, s.color]; }"
    )
    assert height >= 43.5
    return look


@pytest.mark.parametrize("width", [360, 1280])
def test_interesados_shows_who_is_still_waiting(signed_up_page, width: int) -> None:  # noqa: ANN001
    page = signed_up_page
    count = _Count(page, width)
    _open(page, "/responder?tab=interesados")
    expect(page.get_by_text("Todavía no hay interesados").first).to_be_visible(timeout=60_000)
    count.state("interesados-vacio")

    _seed_leads(page._qualify_e2e_tenant_id)
    page.reload()
    waiting, contacted = _look(page, _WAITING), _look(page, _CONTACTED)
    count.state("interesados-lista")
    assert waiting != contacted
    # The words say it too: the difference never rests on the colour alone.
    expect(page.get_by_text("Pendiente", exact=True)).to_have_count(2)
    expect(page.get_by_text("Ya le escribiste", exact=True)).to_have_count(1)

    page.get_by_role("button", name="Marcar como pendiente").click()
    expect(page.get_by_text("Pendiente", exact=True)).to_have_count(3)
    page.mouse.move(0, 0)
    page.wait_for_timeout(500)
    assert _look(page, _CONTACTED) == waiting
    count.done()


def _seed_number(tenant_id: uuid.UUID, user_id: uuid.UUID) -> None:
    """A WhatsApp number with no chats: «Quién te espera» has nobody to show."""
    from qualify_api.connections.models import SocialConnection
    from qualify_api.tenancy.models import Brand
    from qualify_api.whatsapp.models import WhatsAppPhoneNumber
    from qualify_shared.db.session import tenant_session
    from sqlalchemy import select

    _platform_app()
    with tenant_session(tenant_id) as session:
        brand_id = session.scalar(select(Brand.id).order_by(Brand.created_at))
        connection = SocialConnection(
            id=uuid.uuid4(),
            tenant_id=tenant_id,
            brand_id=brand_id,
            platform_app_id=E2E_PLATFORM_APP,
            platform="whatsapp",
            account_type="business",
            external_account_id=f"e2e-wa-{uuid.uuid4().hex[:8]}",
            external_username="Arepera E2E",
            granted_scopes=["whatsapp_business_messaging"],
            status="active",
            access_posture="development",
            current_credential_version=1,
            connected_by_user_id=user_id,
        )
        session.add(connection)
        session.flush()
        session.add(
            WhatsAppPhoneNumber(
                id=uuid.uuid4(),
                tenant_id=tenant_id,
                brand_id=brand_id,
                connection_id=connection.id,
                waba_id="e2e-waba",
                phone_number_id=f"e2e-pn-{uuid.uuid4().hex[:8]}",
                display_phone_number="+57 300 000 0000",
                verified_name="Arepera E2E",
            )
        )


@pytest.mark.parametrize("width", [360, 1280])
def test_with_everyone_written_to_the_next_publication_is_filled(  # noqa: ANN201
    signed_up_page,  # noqa: ANN001
    width: int,
) -> None:
    page = signed_up_page
    count = _Count(page, width)
    _seed_number(page._qualify_e2e_tenant_id, page._qualify_e2e_user_id)
    _seed_leads(page._qualify_e2e_tenant_id, all_contacted=True)
    _open(page, "/responder?tab=interesados")
    expect(page.get_by_text("Ya le escribiste", exact=True)).to_have_count(3, timeout=60_000)
    if width < 640:  # on a phone «Quién te espera» stays out of the way of a chosen tab
        _open(page, "/responder")
        page.get_by_role("combobox").first.click()
        page.get_by_role("option", name=re.compile("^Interesados")).click()
    count.state("interesados-al-dia", main=None if width < 640 else "Crear publicación")
    count.done()


@pytest.mark.parametrize("width", [360, 1280])
def test_an_ended_session_adds_no_filled_button(chats_page, width: int) -> None:  # noqa: ANN001
    page = chats_page
    count = _Count(page, width)
    _open(page, "/whatsapp/promociones?tab=contactos")
    refresh = page.get_by_role("button", name="Actualizar").first
    expect(refresh).to_be_visible(timeout=60_000)
    page.wait_for_timeout(2_500)
    count.state("sesion-abierta", main="Enviar una promoción")
    _switch(page, "session-ended")
    refresh.click()
    expect(page.get_by_role("link", name="Iniciar sesión").first).to_be_visible(timeout=60_000)
    count.state("sesion-terminada", main="Enviar una promoción")
    count.done()


def _publishable_menu(tenant_id: uuid.UUID) -> tuple[uuid.UUID, Any]:
    """The starter menu with its «[…]» gaps filled in, so «Publicar» is on. Returns the
    menu and its definition."""
    from qualify_api.whatsapp.menus import PostgresMenuRepository

    _phone_id, menu_id = _seed_menu(tenant_id)
    repo = PostgresMenuRepository()
    starter = repo.list_versions(tenant_id=tenant_id, menu_id=menu_id)[0].definition
    whole = type(starter).model_validate_json(
        re.sub(r"\[[^\[\]\"{}]+\]", "mediodía", starter.model_dump_json())
    )
    repo.save_version(tenant_id=tenant_id, menu_id=menu_id, definition=whole, expected_latest=1)
    return menu_id, whole


@pytest.mark.parametrize("width", [360, 1280])
def test_step_four_after_a_conflict_and_after_publishing(chats_page, width: int) -> None:  # noqa: ANN001
    from qualify_api.whatsapp.menus import PostgresMenuRepository

    page, tenant_id = chats_page, chats_page._qualify_e2e_tenant_id
    count = _Count(page, width)
    menu_id, definition = _publishable_menu(tenant_id)
    _open(page, _MENU)
    _step(page, 1)
    greeting = page.get_by_role("textbox", name="Tu saludo")
    greeting.fill("Hola, bienvenido a la arepera.")
    greeting.blur()
    for number in (2, 3, 4):
        _tap(page, "Siguiente")
        _step(page, number)
    count.state("menu-paso-4-sin-guardar", main="Publicar en mi WhatsApp")

    # Another device saves first.
    PostgresMenuRepository().save_version(
        tenant_id=tenant_id, menu_id=menu_id, definition=definition, expected_latest=2
    )
    _tap(page, "Más opciones (avanzado)")
    keep = page.get_by_role("button", name="Quedarme con lo mío")
    _save_from_the_map(page, width)
    expect(keep).to_be_visible()
    if width >= 1280:  # on a phone the map covers the page: it is saved in step 4
        count.state("menu-paso-4-dos-guardados-avanzado", main="Quedarme con lo mío")
        _tap(page, "Volver al paso 4")
    _step(page, 4)
    expect(page.locator(".q-step-primary")).to_be_disabled()
    count.state("menu-paso-4-dos-guardados", main="Quedarme con lo mío")

    keep.click()
    expect(keep).to_have_count(0)
    _switch(page, "whatsapp-graph")
    page.locator(".q-step-primary").click()
    window = page.get_by_role("alertdialog")
    window.get_by_role("button", name=re.compile("^(Sí|Publicar)")).click()
    expect(window).to_have_count(0)
    expect(page.get_by_role("button", name="Crear mi código QR")).to_be_visible(timeout=60_000)
    count.state("menu-publicado", main="Crear mi código QR")
    _tap(page, "Atrás")  # steps 1 to 3 draw nothing of what comes after publishing
    _step(page, 3)
    expect(page.get_by_role("button", name="Crear mi código QR")).to_have_count(0)
    count.state("menu-publicado-paso-3", main="Siguiente")
    _tap(page, "Siguiente")
    _step(page, 4)
    _tap(page, "Más opciones (avanzado)")
    expect(page.locator(".qm-canvas")).to_be_visible(timeout=60_000)
    count.state("menu-publicado-avanzado", main="Crear mi código QR" if width >= 1280 else "")
    count.done()


def _step(page: Any, number: int) -> None:
    expect(page.get_by_text(f"Paso {number} de 4").first).to_be_visible(timeout=60_000)
    page.wait_for_timeout(700)  # the step also lands in the address; a tap before that is lost


def _save_from_the_map(page: Any, width: int) -> None:
    expect(page.locator(".qm-canvas")).to_be_visible(timeout=60_000)
    if width < 1280:
        page.get_by_role("button", name="Listo, ir a publicar").filter(visible=True).click()
        _step(page, 4)
    _tap(page, "Guardar sin publicar")


def _tap(page: Any, name: str) -> None:
    page.get_by_role("button", name=name, exact=True).first.click()


@pytest.mark.parametrize("width", [360, 1280])
def test_the_four_steps_of_the_menu_fill_only_their_foot(chats_page, width: int) -> None:  # noqa: ANN001
    page = chats_page
    count = _Count(page, width)
    _publishable_menu(page._qualify_e2e_tenant_id)
    _open(page, _MENU)
    _step(page, 1)
    count.state("menu-paso-1", main="Siguiente")
    _tap(page, "Siguiente")
    _step(page, 2)
    count.state("menu-paso-2", main="Siguiente")
    page.get_by_role("button", name=re.compile("^Editar")).first.click()
    expect(page.get_by_role("dialog")).to_be_visible()
    count.state("menu-ventana-respuesta")
    page.keyboard.press("Escape")
    expect(page.get_by_role("dialog")).to_have_count(0)
    _tap(page, "Siguiente")
    _step(page, 3)
    count.state("menu-paso-3-sin-productos", main="Siguiente")
    _tap(page, "Siguiente")
    _step(page, 4)
    count.state("menu-paso-4", main="Publicar en mi WhatsApp")
    count.done()


@pytest.mark.parametrize("width", [360, 1280])
def test_the_menu_notices_leave_one_filled_button(chats_page, width: int) -> None:  # noqa: ANN001
    from qualify_api.whatsapp.menus import PostgresMenuRepository

    page, tenant_id = chats_page, chats_page._qualify_e2e_tenant_id
    count = _Count(page, width)
    menu_id, definition = _publishable_menu(tenant_id)
    seed_products_and_offer(tenant_id, page._qualify_e2e_user_id)
    _open(page, _MENU)
    _step(page, 1)
    for number in (2, 3):
        _tap(page, "Siguiente")
        _step(page, number)
    expect(page.get_by_role("button", name="Agruparlos")).to_be_visible()
    count.state("menu-paso-3-por-agrupar", main="Siguiente")

    for number in (2, 1):
        _tap(page, "Atrás")
        _step(page, number)
    greeting = page.get_by_role("textbox", name="Tu saludo")
    greeting.fill("Hola, bienvenido a la arepera.")
    greeting.blur()  # on a phone the foot hides while a field has the focus
    count.state("menu-sin-guardar", main="Siguiente")

    _tap(page, "Más opciones (avanzado)")
    expect(page.locator(".qm-canvas")).to_be_visible(timeout=60_000)
    count.state("menu-avanzado", main="Publicar en mi WhatsApp" if width >= 1280 else "")

    # Another device saves first: the owner's own save then asks which one stays.
    PostgresMenuRepository().save_version(
        tenant_id=tenant_id,
        menu_id=menu_id,
        definition=definition,
        expected_latest=2,
    )
    _save_from_the_map(page, width)
    expect(page.get_by_role("button", name="Quedarme con lo mío")).to_be_visible()
    if width >= 1280:
        count.state("menu-dos-guardados-avanzado", main="Quedarme con lo mío")
        _tap(page, "Volver al paso 1")
    else:
        for number in (3, 2, 1):
            _tap(page, "Atrás")
            _step(page, number)
    _step(page, 1)
    count.state("menu-dos-guardados", main="Siguiente")
    count.done()


#: Each section's address and its filled button ("" where it has none).
_SECTIONS = {
    "ajustes": ("/chats/ajustes", ""),
    "sin-menu": (_MENU, ""),
    "perfil": (f"{_MENU}/perfil", "Guardar"),
    "codigos-qr": (f"{_MENU}/codigos-qr", "Crear código"),
    "cerrado": (f"{_MENU}/cuando-estas-cerrado", ""),  # «Guardar» waits for a change
    "formas-de-pago": ("/chats/ajustes/formas-de-pago", "Agregar forma de pago"),
    "promociones": ("/whatsapp/promociones", "Enviar una promoción"),
    "mensajes": ("/whatsapp/promociones?tab=plantillas", "Enviar una promoción"),
    "clientes": ("/whatsapp/promociones?tab=contactos", "Enviar una promoción"),
}


@pytest.mark.parametrize("width", [360, 1280])
def test_the_whatsapp_sections_have_one_filled_button(  # noqa: ANN201
    chats_page,  # noqa: ANN001
    width: int,
) -> None:
    page = chats_page
    count = _Count(page, width)
    seed_cash_method(page._qualify_e2e_tenant_id)
    for status in ("conectado", "pausado"):
        if status == "pausado":
            _set_number(page._qualify_e2e_tenant_id, platform_status="BANNED")
        for name, (path, main) in _SECTIONS.items():
            if name == "perfil":  # its form shows only with the number's profile read
                _switch(page, "whatsapp-graph")
            _open(page, path)
            expect(page.locator(".q-page-header h1")).to_be_visible(timeout=60_000)
            page.wait_for_timeout(2_500)
            count.state(f"whatsapp-{name}-{status}", main=main)
            if name == "perfil":
                _flag(page, "whatsapp-graph").unlink()
            if name == "formas-de-pago" and status == "conectado":
                _payment_window(page, count)
    count.done()


def _payment_window(page: Any, count: _Count) -> None:
    page.get_by_role("button", name=re.compile("^Agregar")).first.click()
    window = page.get_by_role("dialog")
    window.locator("#q-pay-name").fill("Nequi")
    for number in (2, 3):
        window.get_by_role("button", name="Siguiente").click()
        expect(window.get_by_text(re.compile(rf"Paso {number} de"))).to_be_visible()
        if number == 2:
            window.get_by_role("textbox").first.fill("Paga al número 300 555 0101")
    count.state("whatsapp-ventana-qr-de-pago", main="Siguiente")
    page.keyboard.press("Escape")
    expect(window).to_have_count(0)


@pytest.mark.parametrize("width", [360, 1280])
def test_configuracion_has_one_filled_button(signed_up_page, width: int) -> None:  # noqa: ANN001
    page = signed_up_page
    count = _Count(page, width)
    _open(page, "/settings")
    for name in ("Guardar país y moneda", "Cambiar contraseña"):
        expect(page.get_by_role("button", name=name)).to_be_visible(timeout=60_000)
    count.state("configuracion", main="Guardar país y moneda")
    count.done()
