"""m-25414545: the owner tells how they sell and gets a menu nobody sees yet, on a phone
(another version of a menu, with a photo) and on a desktop (a new menu, with words alone).
Claude is `stubs/propose_menu_fake.py`; nothing reaches Meta and nothing is published.
Pictures when `QUALIFY_E2E_SHOTS` is set."""

from __future__ import annotations

import io
import re

import pytest

from .conftest import expect
from .test_menu_order_form_upgrade import _shot

WORDS = "Vendo ropa de mujer. Atiendo de lunes a sábado de 9 a 6. Mando a todo Medellín."


def _seed(tenant_id):  # noqa: ANN001, ANN202
    from qualify_api.whatsapp.menus import PostgresMenuRepository
    from qualify_api.whatsapp.menus.starter import StarterFacts, build_starter_menu
    from qualify_api.whatsapp.models import WhatsAppPhoneNumber
    from qualify_shared.db.session import tenant_session
    from sqlalchemy import select

    with tenant_session(tenant_id) as session:
        phone_id, brand_id = session.execute(
            select(WhatsAppPhoneNumber.id, WhatsAppPhoneNumber.brand_id)
        ).one()
    repo = PostgresMenuRepository()
    menu = repo.create_menu(
        tenant_id=tenant_id, phone_number_row_id=phone_id, name="Principal", brand_id=brand_id
    )
    repo.save_version(
        tenant_id=tenant_id,
        menu_id=menu.id,
        definition=build_starter_menu(StarterFacts(business_name="Trapos")),
    )
    return phone_id, menu.id


def _fits(dialog) -> None:  # noqa: ANN001
    assert dialog.evaluate("el => el.scrollWidth <= el.clientWidth")
    for button in dialog.get_by_role("button").all():
        box = button.bounding_box()
        assert box and box["height"] >= 43.5, button.inner_text()


def _versions(tenant_id, phone_id):  # noqa: ANN001, ANN202
    from qualify_api.whatsapp.menus import PostgresMenuRepository

    repo = PostgresMenuRepository()
    menus = repo.list_menus(tenant_id=tenant_id, phone_number_row_id=phone_id)
    return [repo.list_versions(tenant_id=tenant_id, menu_id=m.id) for m in menus]


@pytest.mark.parametrize("width", [360, 1280])
def test_the_owners_words_become_a_menu(chats_page, width: int) -> None:  # noqa: ANN001
    from PIL import Image

    page, phone = chats_page, width == 360
    tenant_id = page._qualify_e2e_tenant_id
    phone_id, _menu_id = _seed(tenant_id)
    base = re.match(r"https?://[^/]+", page.url)[0]
    page.set_viewport_size({"width": width, "height": 800})
    page.goto(f"{base}/chats/ajustes/whatsapp")
    dialog = page.get_by_role("dialog")
    more = page.get_by_role("button", name=re.compile("^Más opciones"))
    expect(page.get_by_role("button", name="Armar mi formulario").first).to_be_visible(
        timeout=60_000
    )
    _shot(page, f"propuesta-{width}-0-menu")

    if phone:
        more.first.click()
        _shot(page, f"propuesta-{width}-1-entrada")
        page.get_by_role("menuitem", name="Armar otra versión con mis palabras").click()
        expect(dialog.get_by_text("Esta versión empieza de cero")).to_be_visible()
    else:
        page.get_by_role("button", name="Nuevo menú").click()
        dialog.get_by_role("textbox").fill("Ropa")
        dialog.get_by_text("Cuéntanos cómo vendes").click()
        _shot(page, f"propuesta-{width}-1-entrada")
        dialog.get_by_role("button", name="Crear menú").click()
    expect(dialog.get_by_text("Paso 1 de 3")).to_be_visible(timeout=60_000)
    page.keyboard.press("Escape")
    page.mouse.click(2, 2)
    dialog.get_by_role("textbox", name="Cuéntanos cómo vendes").fill(WORDS)
    expect(dialog.get_by_text(re.compile(r"^\d+ de 3\.000 letras$"))).to_be_visible()
    _fits(dialog)
    _shot(page, f"propuesta-{width}-2-cuentanos")

    dialog.get_by_role("button", name="Siguiente").click()
    expect(dialog.get_by_role("heading", name="¿Tienes tu lista de precios?")).to_be_visible()
    _fits(dialog)
    _shot(page, f"propuesta-{width}-3-lista")
    if phone:
        dialog.get_by_text("Una foto o PDF").click()
        picture = io.BytesIO()
        Image.new("RGB", (400, 400), "white").save(picture, "PNG")
        dialog.locator("input[type=file]").set_input_files(
            {"name": "precios.png", "mimeType": "image/png", "buffer": picture.getvalue()}
        )
    else:
        without = dialog.get_by_role("button", name="Seguir sin la lista")
        without.click()
        expect(dialog.get_by_text("Estamos armando tu menú")).to_be_visible()
        dialog.get_by_role("button", name="Cancelar").click()
        expect(without).to_be_disabled()  # the call under way is not paid twice
        expect(without).to_be_enabled(timeout=30_000)
        without.dblclick()
    expect(dialog.get_by_text("Estamos armando tu menú")).to_be_visible()
    _shot(page, f"propuesta-{width}-4-armando")
    expect(dialog.get_by_role("heading", name="Así quedaría tu menú")).to_be_visible(timeout=60_000)
    expect(dialog.get_by_text("Atiendo de lunes a sábado de 9 a 6.")).to_be_visible()
    if phone:
        expect(dialog.get_by_text("De tu foto").first).to_be_visible()
    _fits(dialog)
    _shot(page, f"propuesta-{width}-5-revisar")
    before = sum(len(v) for v in _versions(tenant_id, phone_id))
    save = dialog.get_by_role("button", name="Guardar sin publicar")
    save.scroll_into_view_if_needed()
    _shot(page, f"propuesta-{width}-5b-revisar-final")
    save.dblclick()

    if phone:
        expect(dialog.get_by_role("heading", name="Encontramos productos")).to_be_visible(
            timeout=60_000
        )
        add = dialog.get_by_role("button", name="Agregar los marcados a la Galería").first
        expect(add).to_be_disabled()
        _fits(dialog)
        _shot(page, f"propuesta-{width}-6-productos")
        dialog.get_by_role("checkbox").first.click()
        add.click()
        dialog.get_by_role("button", name="Siguiente").click(timeout=60_000)
    expect(dialog.get_by_role("heading", name="También preparamos las preguntas")).to_be_visible(
        timeout=60_000
    )
    _fits(dialog)
    _shot(page, f"propuesta-{width}-7-formulario")
    saved = _versions(tenant_id, phone_id)
    assert sum(len(v) for v in saved) == before + 1
    assert all(v.published_at is None for versions in saved for v in versions)
    if phone:
        dialog.get_by_role("button", name="Revisar mi formulario").click()
        expect(page.get_by_text("Son las preguntas que preparamos")).to_be_visible(timeout=60_000)
        _shot(page, f"propuesta-{width}-8-editor-formulario")
        return
    dialog.get_by_role("button", name="Ahora no").click()
    _shot(page, f"propuesta-{width}-8-guardado")
    dialog.get_by_role("button", name="Completar lo que falta").click()
    expect(dialog).to_have_count(0)
    expect(page.get_by_text("Paso 2 de 4").first).to_be_visible()
    _shot(page, f"propuesta-{width}-9-paso2")
