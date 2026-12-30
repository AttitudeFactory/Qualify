"""m-25362551: an existing WhatsApp menu starts using the order form, on a phone and on a
desktop. The number, its menu and its published form are rows of this run's own business;
nothing reaches Meta and nothing is published. Pictures when `QUALIFY_E2E_SHOTS` is set."""

from __future__ import annotations

import os
import re
import uuid
from pathlib import Path

import pytest

from .conftest import expect

_SHOTS = os.environ.get("QUALIFY_E2E_SHOTS", "")


def _shot(page, name: str) -> None:  # noqa: ANN001
    if _SHOTS:
        Path(_SHOTS).mkdir(parents=True, exist_ok=True)
        page.wait_for_timeout(500)
        page.screenshot(path=str(Path(_SHOTS) / f"{name}.png"))


def _seed(tenant_id: uuid.UUID, *, two_buttons: bool) -> uuid.UUID:
    from qualify_api.whatsapp.menus import PostgresMenuRepository
    from qualify_api.whatsapp.menus.schema import MenuDefinition
    from qualify_api.whatsapp.menus.starter import StarterFacts, build_starter_menu
    from qualify_api.whatsapp.models import WhatsAppFlow, WhatsAppPhoneNumber
    from qualify_shared.db.session import tenant_session
    from sqlalchemy import select

    with tenant_session(tenant_id) as session:
        phone_id, brand_id, waba_id = session.execute(
            select(
                WhatsAppPhoneNumber.id, WhatsAppPhoneNumber.brand_id, WhatsAppPhoneNumber.waba_id
            )
        ).one()
        session.add(
            WhatsAppFlow(
                id=uuid.uuid4(),
                tenant_id=tenant_id,
                phone_number_row_id=phone_id,
                waba_id=waba_id,
                meta_flow_id=f"e2e-{uuid.uuid4().hex}",
                name="Pedido",
                category="OTHER",
                status="PUBLISHED",
                flow_json={"version": "7.3", "screens": []},
                json_version="7.3",
                pipeline_version="e2e",
            )
        )
    data = build_starter_menu(StarterFacts(business_name="Arepera")).model_dump(mode="json")
    if two_buttons:
        data["nodes"]["inicio"]["options"][1] = {
            "id": "pedir",
            "label": "Pedir",
            "next": "productos",
        }
    repo = PostgresMenuRepository()
    menu = repo.create_menu(
        tenant_id=tenant_id, phone_number_row_id=phone_id, name="Principal", brand_id=brand_id
    )
    repo.save_version(
        tenant_id=tenant_id,
        menu_id=menu.id,
        definition=MenuDefinition.model_validate(data),
        expected_latest=None,
    )
    return menu.id


@pytest.mark.parametrize("width", [360, 1280])
def test_the_owner_takes_a_menu_to_the_form(chats_page, width: int) -> None:  # noqa: ANN001
    from qualify_api.whatsapp.menus import PostgresMenuRepository

    page = chats_page
    tenant_id = page._qualify_e2e_tenant_id
    menu_id = _seed(tenant_id, two_buttons=width == 360)
    base = re.match(r"https?://[^/]+", page.url)[0]
    page.set_viewport_size({"width": width, "height": 800})
    page.goto(f"{base}/chats/ajustes/whatsapp")
    offer = page.get_by_role("button", name="Usar mi formulario de pedido")
    expect(offer).to_be_visible(timeout=60_000)
    offer.scroll_into_view_if_needed()
    _shot(page, f"{width}-0-oferta")

    dialog = page.get_by_role("dialog")
    offer.click()
    expect(dialog).to_be_visible()
    page.keyboard.press("Escape")
    expect(dialog).to_have_count(0)
    offer.click()
    following = dialog.get_by_role("button", name="Siguiente")
    if width == 360:
        expect(dialog.get_by_role("heading", name="¿Dónde piden tus clientes?")).to_be_focused()
        expect(following).to_be_disabled()
        dialog.get_by_role("checkbox", name=re.compile("«Pedir», en")).press("Space")
        dialog.get_by_role("checkbox", name=re.compile("«Ver menú y pedir», en")).click()
        expect(dialog.get_by_text("Las opciones marcadas en gris cambian")).to_be_visible()
        follows = dialog.get_by_role("checkbox", name=re.compile("escribe «menu»"))
        follows.press("Space")  # the keyboard reaches it, but it is not a choice
        expect(follows).to_be_focused()
        expect(follows).to_have_attribute("aria-checked", "true")
        _shot(page, f"{width}-1-donde")
        following.click()
    expect(dialog.get_by_role("heading", name="¿Cómo quieres que pidan?")).to_be_focused()
    both = dialog.get_by_role("radio", name=re.compile("Formulario y lista"))
    expect(both).to_have_attribute("aria-checked", "true")
    expect(both).to_contain_text("Recomendado")
    _shot(page, f"{width}-2-como")
    following.click()
    expect(dialog.get_by_role("heading", name="Así va a cambiar tu menú")).to_be_focused()
    dialog.get_by_role("checkbox").click()
    _shot(page, f"{width}-3-cambios")
    assert dialog.evaluate("el => el.scrollWidth <= el.clientWidth")
    for button in dialog.get_by_role("button").all():
        box = button.bounding_box()
        assert box and box["height"] >= 43.5, button.inner_text()

    dialog.get_by_role("button", name="Guardar sin publicar").dblclick()
    expect(dialog).to_have_count(0, timeout=60_000)
    expect(page.get_by_text("Guardamos la versión 2 con tu formulario")).to_be_visible()
    expect(offer).to_have_count(0)
    page.evaluate("window.scrollTo(0, 0)")
    _shot(page, f"{width}-4-guardado")

    versions = PostgresMenuRepository().list_versions(tenant_id=tenant_id, menu_id=menu_id)
    assert len(versions) == 2 and all(v.published_at is None for v in versions)


def test_a_loose_form_step_is_connected_from_the_list_on_a_phone(chats_page) -> None:  # noqa: ANN001
    """m-25434825: the list alone takes a new form step to being reached, and reuses it."""
    from qualify_api.whatsapp.menus import PostgresMenuRepository

    page = chats_page
    tenant_id = page._qualify_e2e_tenant_id
    menu_id = _seed(tenant_id, two_buttons=False)
    base = re.match(r"https?://[^/]+", page.url)[0]
    page.set_viewport_size({"width": 360, "height": 800})
    page.goto(f"{base}/chats/ajustes/whatsapp")
    page.get_by_role("button", name="Más opciones (avanzado)").click(timeout=60_000)
    page.get_by_role("button", name="Agregar paso").click()
    page.get_by_role("menuitem", name="Formulario de pedido").click()
    loose = page.get_by_text(
        "Tu formulario está listo, pero todavía no está conectado a tu menú."
    ).first  # its row; the open editor says it too
    expect(loose).to_be_visible()
    page.get_by_role("button", name="Guardar mis cambios").last.click()
    connect = page.get_by_role("button", name="Usar mi formulario de pedido")
    expect(connect).to_have_count(1, timeout=60_000)  # in the row, not at the top too
    expect(connect).to_be_enabled()
    assert connect.bounding_box()["height"] >= 43.5
    _shot(page, "360-suelto")
    connect.click()
    dialog = page.get_by_role("dialog")
    expect(dialog.get_by_role("heading", name="¿Cómo quieres que pidan?")).to_be_focused()
    dialog.get_by_role("button", name="Siguiente").click()
    expect(dialog.get_by_role("heading", name="Así va a cambiar tu menú")).to_be_focused()
    dialog.get_by_role("button", name="Guardar sin publicar").click()
    expect(dialog).to_have_count(0, timeout=60_000)
    expect(loose).to_have_count(0)

    last = PostgresMenuRepository().list_versions(tenant_id=tenant_id, menu_id=menu_id)[-1]
    assert sum(n.kind == "flow" for n in last.definition.nodes.values()) == 1
