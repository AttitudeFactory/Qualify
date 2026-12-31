"""m-25460500: «Cuando estás cerrado» in a real browser, at 360 px and on a computer — no
hours, off, on, the owner's own text, no orders, a refused save, two numbers and leaving with
unsaved changes. Only the settings: no worker runs and nothing reaches Meta.

With `QUALIFY_E2E_SHOTS=<dir>` every state is also saved as an image.
"""

from __future__ import annotations

import os
import re
import uuid
from datetime import time
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("playwright")

from .conftest import expect  # noqa: E402

pytestmark = pytest.mark.e2e

PHONE = {"width": 360, "height": 780}
DESKTOP = {"width": 1280, "height": 800}
ADDRESS = "/chats/ajustes/whatsapp/cuando-estas-cerrado"
SUGGESTED = re.compile(r"^Ahora estamos cerrados\. Abrimos (?!\{).+ Puedes dejar tu pedido")
OWN = "Hola vecino, ya cerramos. Volvemos {apertura}. ¡Buenas noches!"


def _origin(page: Any) -> str:
    return re.match(r"https?://[^/]+", page.url)[0]


def _set_hours(tenant: uuid.UUID, user: uuid.UUID, *, days: int) -> None:
    """8 a. m. to 6 p. m. on the first `days` days of the week (0 = no hours)."""
    from qualify_api.business_info import PostgresBusinessInfoRepository, Shift
    from qualify_api.tenancy.models import Brand
    from qualify_shared.db.session import tenant_session
    from sqlalchemy import select

    with tenant_session(tenant) as session:
        brand_id = session.scalar(select(Brand.id).order_by(Brand.created_at))
    PostgresBusinessInfoRepository().replace_hours(
        tenant_id=tenant,
        brand_id=brand_id,
        user_id=user,
        shifts=[Shift(weekday=d, opens_at=time(8), closes_at=time(18)) for d in range(1, days + 1)],
    )


def _publish_menu(tenant: uuid.UUID) -> None:
    from qualify_api.whatsapp.menus import PostgresMenuRepository
    from qualify_api.whatsapp.menus.starter import StarterFacts, build_starter_menu
    from qualify_api.whatsapp.models import WhatsAppPhoneNumber
    from qualify_shared.db.session import tenant_session
    from sqlalchemy import select

    with tenant_session(tenant) as session:
        phone_id, brand_id = session.execute(
            select(WhatsAppPhoneNumber.id, WhatsAppPhoneNumber.brand_id)
        ).one()
    repo = PostgresMenuRepository()
    menu = repo.create_menu(
        tenant_id=tenant, phone_number_row_id=phone_id, name="Principal", brand_id=brand_id
    )
    version = repo.save_version(
        tenant_id=tenant,
        menu_id=menu.id,
        definition=build_starter_menu(StarterFacts(business_name="Arepera")),
        expected_latest=None,
    )
    repo.publish_version(tenant_id=tenant, menu_id=menu.id, version_id=version.id, user_id=None)


def _stored(tenant: uuid.UUID, connection: str) -> Any:
    from qualify_api.whatsapp.closed_hours import production_closed_hours_service

    return production_closed_hours_service().get(
        tenant_id=tenant, connection_id=uuid.UUID(connection)
    )


def _open(page: Any) -> None:
    page.goto(_origin(page) + ADDRESS)
    expect(page.get_by_role("heading", level=1, name="Cuando estás cerrado")).to_be_visible(
        timeout=60_000
    )
    expect(_box(page)).to_be_visible(timeout=60_000)


def _box(page: Any) -> Any:
    return page.get_by_label("Tu mensaje", exact=True)


def _switch(page: Any) -> Any:
    return page.get_by_role("switch", name="Avisar que estoy cerrado")


def _preview(page: Any) -> Any:
    return page.locator("[data-closed-preview]")


def _save(page: Any) -> Any:
    return page.get_by_role("button", name="Guardar", exact=True)


def _shot(page: Any, name: str, show: Any = None) -> None:
    assert not page.evaluate("document.documentElement.scrollWidth > window.innerWidth"), name
    if folder := os.environ.get("QUALIFY_E2E_SHOTS"):
        out = Path(folder)
        out.mkdir(parents=True, exist_ok=True)
        size = page.viewport_size
        # The page scrolls inside its own frame: a tall window shows all of it.
        page.set_viewport_size({"width": size["width"], "height": 1500})
        if show is not None:
            show.evaluate("e => e.scrollIntoView({block: 'center'})")
        page.wait_for_timeout(700)
        page.screenshot(path=str(out / f"{name}.png"))
        page.set_viewport_size(size)


@pytest.mark.parametrize("size", [PHONE, DESKTOP], ids=["360", "1280"])
def test_from_no_hours_to_a_saved_message(chats_page: Any, size: dict[str, int]) -> None:
    page, width = chats_page, size["width"]
    tenant, user = page._qualify_e2e_tenant_id, page._qualify_e2e_user_id  # noqa: SLF001
    connection = page._qualify_e2e_chats["whatsapp_connection"]  # noqa: SLF001
    page.set_viewport_size(size)

    # Its row in «Ajustes de chats».
    page.evaluate("localStorage.setItem('theme', 'light')")
    page.goto(_origin(page) + "/chats/ajustes")
    row = page.locator('[data-setting="cerrado"]')
    expect(row).to_have_attribute("href", ADDRESS, timeout=60_000)
    _shot(page, f"ajustes-{width}")

    # No hours: it cannot be turned on, and the way out comes back here.
    _open(page)
    expect(_switch(page)).to_be_disabled()
    add = page.get_by_role("link", name="Agregar mi horario")
    expect(add).to_have_attribute("href", re.compile(r"^/brand/negocio\?dato=horario&volver="))
    expect(page.get_by_text("Primero guarda el horario de tu negocio")).to_be_visible()
    _shot(page, f"sin-horario-{width}")

    # Off, with hours and a published menu: its own texts are pointed at.
    expect(page.get_by_role("link", name="Ver mi menú")).to_have_count(0)
    _set_hours(tenant, user, days=6)
    _publish_menu(tenant)
    _open(page)
    expect(page.get_by_role("link", name="Ver mi menú")).to_be_visible()
    expect(_switch(page)).to_be_enabled()
    expect(_switch(page)).not_to_be_checked()
    expect(_preview(page)).to_have_text(SUGGESTED)
    expect(_save(page)).to_be_disabled()
    idle = page.get_by_text("Esto funciona solo con el aviso encendido")
    expect(idle).to_be_visible()
    _shot(page, f"apagado-{width}")

    # On.
    _switch(page).click()
    expect(idle).to_have_count(0)
    _save(page).click()
    expect(page.get_by_text("Tus clientes leerán este mensaje").first).to_be_visible(timeout=15_000)
    assert _stored(tenant, connection).enabled
    _shot(page, f"encendido-{width}")

    # No orders: the suggested text and what the customer reads follow.
    page.get_by_role("radio", name=re.compile("No, solo cuando esté abierto")).click()
    expect(_box(page)).to_have_value(re.compile("no estamos tomando pedidos"))
    expect(_preview(page)).to_contain_text("no estamos tomando pedidos", timeout=15_000)
    _shot(page, f"sin-pedidos-{width}")

    # The owner's own text: written without the opening, inserted by the button.
    _box(page).fill("Hola vecino, ya cerramos. Volvemos ")
    expect(page.get_by_text("Tu mensaje no dice cuándo abres.")).to_be_visible()
    _shot(page, f"sin-apertura-{width}")
    page.get_by_role("button", name="Agregar cuándo abres").click()
    expect(_box(page)).to_have_value("Hola vecino, ya cerramos. Volvemos {apertura}")
    expect(_box(page)).to_be_focused()
    _box(page).fill(OWN)
    expect(_preview(page)).to_contain_text("Hola vecino, ya cerramos. Volvemos", timeout=15_000)
    expect(_preview(page)).not_to_contain_text("{")
    page.get_by_role("radio", name=re.compile("Sí, y los confirmo")).click()
    expect(_box(page)).to_have_value(OWN)
    _shot(page, f"texto-propio-{width}")

    # A mistake in the text, told by the field.
    _box(page).fill("Hola {nombre}")
    expect(_box(page)).to_have_attribute("aria-invalid", "true")
    expect(page.get_by_text("Corrige tu mensaje para ver cómo queda.")).to_be_visible()
    _shot(page, f"error-texto-{width}")
    page.get_by_role("button", name="Volver al texto sugerido").click()
    expect(_box(page)).to_have_value(re.compile("Puedes dejar tu pedido"))
    expect(_box(page)).to_be_focused()

    # The hours disappear while the owner writes: the save is refused, the draft stays.
    _box(page).fill(OWN)
    _set_hours(tenant, user, days=0)
    _save(page).click()
    expect(page.get_by_text("Primero guarda el horario de tu negocio").first).to_be_visible(
        timeout=15_000
    )
    expect(_box(page)).to_have_value(OWN)
    expect(page.get_by_role("link", name="Agregar mi horario")).to_be_visible()
    _shot(page, f"error-guardar-{width}")

    # Still on, without hours: it says nobody gets it, and it can be turned off.
    page.on("dialog", lambda dialog: dialog.accept())
    _open(page)
    expect(page.get_by_text("Tus clientes no están recibiendo este mensaje.")).to_be_visible()
    _shot(page, f"encendido-sin-horario-{width}")
    _switch(page).click()
    _save(page).click()
    expect(page.get_by_text("El mensaje está apagado").first).to_be_visible(timeout=15_000)
    assert not _stored(tenant, connection).enabled


@pytest.mark.parametrize("size", [PHONE, DESKTOP], ids=["360", "1280"])
def test_unsaved_changes_are_asked_about(chats_page: Any, size: dict[str, int]) -> None:
    from .chat_fixtures import seed_second_number

    page, width = chats_page, size["width"]
    tenant, user = page._qualify_e2e_tenant_id, page._qualify_e2e_user_id  # noqa: SLF001
    connection = page._qualify_e2e_chats["whatsapp_connection"]  # noqa: SLF001
    second = seed_second_number(tenant, user)["connection"]
    _set_hours(tenant, user, days=7)
    page.set_viewport_size(size)
    page.goto(_origin(page) + f"{ADDRESS}?cuenta={connection}")
    expect(_box(page)).to_be_visible(timeout=60_000)
    _box(page).fill(OWN)
    expect(_save(page)).to_be_enabled()

    # A link of the app.
    back = page.locator(".q-page-header").get_by_role("link", name="Ajustes de chats")
    back.click()
    dialog = page.get_by_role("alertdialog").or_(page.get_by_role("dialog"))
    expect(dialog).to_contain_text("¿Salir sin guardar?")
    _shot(page, f"salir-{width}")
    dialog.get_by_role("button", name="Seguir editando").click()
    expect(_box(page)).to_have_value(OWN)

    # The other number, saving first: each number keeps its own message.
    page.locator(".q-page-header [role=combobox]").click()
    page.get_by_role("option", name=re.compile("Sede Norte")).click()
    expect(dialog).to_be_visible()
    dialog.get_by_role("button", name="Guardar y salir").click()
    expect(_box(page)).to_have_value(re.compile("Puedes dejar tu pedido"), timeout=30_000)
    assert _stored(tenant, connection).message == OWN
    assert _stored(tenant, second).message is None
    _shot(page, f"dos-numeros-{width}")

    # Leaving without saving.
    _box(page).fill("Otro mensaje {apertura}")
    expect(_save(page)).to_be_enabled()
    back.click()
    dialog.get_by_role("button", name="Salir sin guardar").click()
    expect(page).to_have_url(re.compile(r"/chats/ajustes$"), timeout=30_000)
    assert _stored(tenant, second).message is None


def test_the_phones_back_keeps_what_was_written(chats_page: Any) -> None:
    from qualify_api.whatsapp.closed_hours import production_closed_hours_service

    from .chat_fixtures import seed_second_number

    page = chats_page
    tenant, user = page._qualify_e2e_tenant_id, page._qualify_e2e_user_id  # noqa: SLF001
    connection = page._qualify_e2e_chats["whatsapp_connection"]  # noqa: SLF001
    page.set_viewport_size(PHONE)
    _set_hours(tenant, user, days=7)
    page.goto(_origin(page) + "/chats/ajustes")
    page.locator('[data-setting="cerrado"]').click(timeout=60_000)
    expect(_box(page)).to_be_visible(timeout=60_000)
    _box(page).fill(OWN)
    expect(_preview(page)).to_contain_text("Hola vecino", timeout=15_000)

    page.go_back()
    expect(page.locator('[data-setting="cerrado"]')).to_be_visible(timeout=30_000)
    page.locator('[data-setting="cerrado"]').click()
    expect(_box(page)).to_have_value(OWN, timeout=30_000)
    expect(_preview(page)).to_contain_text("Hola vecino", timeout=15_000)
    expect(_save(page)).to_be_enabled()
    _shot(page, "volver-360")
    assert _stored(tenant, connection).message is None
    unsaved = page.get_by_text("Tienes cambios sin guardar.", exact=True)
    expect(unsaved).to_be_visible()
    _shot(page, "sin-guardar-360", unsaved)

    # Another person saves meanwhile: told on return, and what they saved can be taken.
    page.go_back()
    expect(page.locator('[data-setting="cerrado"]')).to_be_visible(timeout=30_000)
    production_closed_hours_service().save(
        tenant_id=tenant,
        connection_id=uuid.UUID(connection),
        user_id=user,
        enabled=True,
        message="Otra persona {apertura}",
        takes_orders=True,
    )
    page.locator('[data-setting="cerrado"]').click()
    changed = page.get_by_text("Alguien cambió estos ajustes.")
    expect(changed).to_be_visible(timeout=30_000)
    expect(_box(page)).to_have_value(OWN)
    expect(unsaved).to_have_count(0)
    _shot(page, "cambio-ajeno-360", changed)
    page.get_by_role("button", name="Ver lo guardado").click()
    expect(_box(page)).to_have_value("Otra persona {apertura}")
    expect(changed).to_have_count(0)
    expect(_save(page)).to_be_disabled()
    height = _save(page).bounding_box()["y"]
    _box(page).fill("Otra persona más {apertura}")
    expect(unsaved).to_be_visible()
    assert _save(page).bounding_box()["y"] == height  # nothing moved
    _box(page).fill(OWN)

    # Two numbers: «atrás» goes to the other one, and each keeps what was written on it.
    second = seed_second_number(tenant, user)["connection"]
    page.goto(_origin(page) + f"{ADDRESS}?cuenta={connection}")
    expect(_box(page)).to_be_visible(timeout=60_000)
    page.locator(".q-page-header [role=combobox]").click()
    page.get_by_role("option", name=re.compile("Sede Norte")).click()
    # A reload keeps it as well, so this asks; discarded, it never comes back.
    page.get_by_role("alertdialog").get_by_role("button", name="Salir sin guardar").click()
    expect(page).to_have_url(re.compile(second), timeout=30_000)
    expect(_box(page)).to_have_value(re.compile("Puedes dejar tu pedido"), timeout=30_000)
    _box(page).fill(OWN)
    expect(_save(page)).to_be_enabled()
    page.go_back()
    expect(page).to_have_url(re.compile(connection), timeout=30_000)
    expect(_box(page)).to_have_value("Otra persona {apertura}", timeout=30_000)
    page.go_forward()
    expect(page).to_have_url(re.compile(second), timeout=30_000)
    expect(_box(page)).to_have_value(OWN, timeout=30_000)


@pytest.mark.skipif(not os.environ.get("QUALIFY_E2E_SHOTS"), reason="QUALIFY_E2E_SHOTS not set")
def test_capture_dark(chats_page: Any) -> None:
    page = chats_page
    _set_hours(page._qualify_e2e_tenant_id, page._qualify_e2e_user_id, days=6)  # noqa: SLF001
    page.emulate_media(color_scheme="dark")
    page.evaluate("localStorage.setItem('theme', 'dark')")
    for size in (PHONE, DESKTOP):
        page.set_viewport_size(size)
        _open(page)
        expect(_preview(page)).to_be_visible(timeout=30_000)
        _shot(page, f"oscuro-{size['width']}")
