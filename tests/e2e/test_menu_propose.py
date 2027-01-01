"""m-25414545: the owner tells how they sell and gets a menu nobody sees yet, on a phone
(another version of a menu, with a photo) and on a desktop (a new menu, with words alone).
Claude is `stubs/propose_menu_fake.py`; nothing reaches Meta and nothing is published.
Pictures when `QUALIFY_E2E_SHOTS` is set."""

from __future__ import annotations

import io
import re
import uuid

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
        expected_latest=None,
    )
    return phone_id, menu.id


def _fits(dialog) -> None:  # noqa: ANN001
    # Radix opens it scaled (0.97): measure once it has settled.
    dialog.evaluate("el => Promise.allSettled(el.getAnimations().map(a => a.finished))")
    assert dialog.evaluate("el => el.scrollWidth <= el.clientWidth")
    for button in dialog.get_by_role("button").all():
        box = button.bounding_box()
        assert box and box["height"] >= 43.5, button.inner_text()


def _upload(dialog) -> None:  # noqa: ANN001
    from PIL import Image

    picture = io.BytesIO()
    Image.new("RGB", (400, 400), "white").save(picture, "PNG")
    dialog.locator("input[type=file]").set_input_files(
        {"name": "precios.png", "mimeType": "image/png", "buffer": picture.getvalue()}
    )


def _versions(tenant_id, phone_id):  # noqa: ANN001, ANN202
    from qualify_api.whatsapp.menus import PostgresMenuRepository

    repo = PostgresMenuRepository()
    menus = repo.list_menus(tenant_id=tenant_id, phone_number_row_id=phone_id)
    return [repo.list_versions(tenant_id=tenant_id, menu_id=m.id) for m in menus]


@pytest.mark.parametrize("width", [360, 1280])
def test_the_owners_words_become_a_menu(chats_page, width: int) -> None:  # noqa: ANN001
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
        _upload(dialog)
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


def _seed_form(tenant_id, phone_id):  # noqa: ANN001, ANN202
    """The form the owner already has; returns how to read what is stored of it."""
    from qualify_api.whatsapp.flow_builder import draft_from_spec, load_default_spec
    from qualify_api.whatsapp.models import WhatsAppFlowDraft
    from qualify_shared.db.session import tenant_session

    with tenant_session(tenant_id) as session:
        session.add(
            WhatsAppFlowDraft(
                phone_number_row_id=phone_id,
                tenant_id=tenant_id,
                draft=draft_from_spec(load_default_spec().to_dict()),
                revision=1,
            )
        )

    def stored() -> tuple[int, str]:
        with tenant_session(tenant_id) as session:
            row = session.get(WhatsAppFlowDraft, phone_id)
            return row.revision, str(row.draft)

    return stored


def _use_up_today(tenant_id) -> None:  # noqa: ANN001
    from qualify_api import consumption
    from qualify_api.menu_proposals import MAX_PROPOSALS_PER_DAY
    from qualify_api.whatsapp.menus.propose_ai import FEATURE
    from qualify_shared.db.session import tenant_session

    with tenant_session(tenant_id) as session:
        for _ in range(MAX_PROPOSALS_PER_DAY):
            consumption.reserve(
                session,
                tenant_id=tenant_id,
                brand_id=None,
                operation=FEATURE,
                provider=consumption.ANTHROPIC,
                model_id="e2e",
                idempotency_key=f"{FEATURE}:{uuid.uuid4()}",
                metadata={},
            )


def test_what_goes_wrong_says_what_to_do_on_a_phone(chats_page) -> None:  # noqa: ANN001
    page = chats_page
    tenant_id = page._qualify_e2e_tenant_id
    phone_id, _menu_id = _seed(tenant_id)
    stored = _seed_form(tenant_id, phone_id)
    before = stored()
    base = re.match(r"https?://[^/]+", page.url)[0]
    page.set_viewport_size({"width": 360, "height": 800})
    page.goto(f"{base}/chats/ajustes/whatsapp")
    dialog = page.get_by_role("dialog")
    more = page.get_by_role("button", name=re.compile("^Más opciones")).first
    another = page.get_by_role("menuitem", name="Armar otra versión con mis palabras")
    words = dialog.get_by_role("textbox", name="Cuéntanos cómo vendes")
    without = dialog.get_by_role("button", name="Seguir sin la lista")
    following = dialog.get_by_role("button", name="Siguiente")

    def focused(text: str) -> None:
        expect(dialog.get_by_role("heading", name=text)).to_be_focused(timeout=60_000)

    def fits(name: str) -> None:
        _fits(dialog)
        _shot(page, f"propuesta-360-{name}")

    # Nothing written, then a call that fails.
    more.click(timeout=60_000)
    expect(another).to_be_visible()
    page.wait_for_timeout(500)  # it grows to its size while it opens
    assert another.bounding_box()["height"] >= 43.5
    another.click()
    following.click()
    without.click()
    expect(dialog.get_by_text("Escribe al menos qué vendes y tu horario.")).to_be_visible()
    fits("e0-vacio")
    words.fill("Vendo ropa, pero esta falla.")
    following.click()
    without.click()
    focused("No pudimos armar tu menú")
    fits("e1-error-ia")
    dialog.get_by_role("button", name="Atrás").click()
    focused("¿Tienes tu lista de precios?")

    # A page nobody can read (a private address: refused before any request), then a photo.
    dialog.get_by_text("Mi página web").click()
    focused("Pega el enlace de tu página")
    dialog.get_by_role("textbox").fill("http://127.0.0.1/precios")
    dialog.get_by_role("button", name="Leer mi página").click()
    focused("No pudimos leer tu lista")
    fits("e2-pagina-ilegible")
    dialog.get_by_role("button", name="Subir una foto").click()
    focused("Sube una foto de tu menú o tu volante")
    dialog.get_by_role("button", name="Atrás").click()
    focused("¿Tienes tu lista de precios?")
    dialog.get_by_role("button", name="Atrás").click()
    words.fill(WORDS)
    following.click()
    dialog.get_by_text("Una foto o PDF").click()
    _upload(dialog)
    focused("Así quedaría tu menú")
    dialog.get_by_role("button", name="Guardar sin publicar").click()
    dialog.get_by_role("button", name="Seguir sin agregar").click(timeout=60_000)
    focused("También preparamos las preguntas de tu pedido")
    expect(dialog.get_by_text("Cambiamos o quitamos «Talla».")).to_be_visible()
    fits("e3-preguntas-con-aviso")

    # The owner's one form is never replaced without asking.
    dialog.get_by_role("button", name="Revisar mi formulario").click()
    expect(page.get_by_text("Ya tienes un formulario.")).to_be_visible(timeout=60_000)
    try_it = page.get_by_role("button", name="Siguiente: probarlo")
    asks = page.get_by_role("alertdialog")
    try_it.click()
    expect(asks.get_by_text("reemplaza el formulario que ya tienes")).to_be_visible(timeout=30_000)
    _fits(asks)
    _shot(page, "propuesta-360-e4-guardar-y-probar")
    asks.get_by_role("button", name="Cancelar").click()
    expect(asks).to_have_count(0)
    assert stored() == before
    try_it.click()
    asks.get_by_role("button", name="Guardar y probar").click()
    expect(asks).to_have_count(0)
    expect(try_it).to_have_count(0, timeout=60_000)
    assert stored()[0] == 2 and stored() != before
    page.keyboard.press("Escape")
    expect(page.get_by_role("dialog")).to_have_count(0, timeout=30_000)

    # What came from the photo is marked in step 2 until it is looked at.
    page.get_by_role("button", name="Siguiente").click()
    mark = page.get_by_text("Revisar", exact=True).first
    expect(mark).to_be_visible(timeout=30_000)
    mark.scroll_into_view_if_needed()
    _shot(page, "propuesta-360-e5-marcas-revisar")
    page.get_by_role("button", name="Atrás").first.click()

    # Unsaved changes are saved first; and today's proposals are used up.
    # By name: right after «Atrás» the first box is still the one of step 2, about to go.
    greeting = page.get_by_role("textbox", name="Tu saludo", exact=True)
    greeting.fill("Hola, somos Trapos. ¿En qué te ayudamos?")
    expect(greeting).to_have_value("Hola, somos Trapos. ¿En qué te ayudamos?")
    greeting.blur()
    more.click()
    another.click()
    expect(dialog.get_by_text("Tienes cambios sin guardar.")).to_be_visible(timeout=30_000)
    fits("e6-cambios-sin-guardar")
    dialog.get_by_role("button", name="Guardar mis cambios").click()
    words.fill(WORDS, timeout=60_000)
    _use_up_today(tenant_id)
    following.click()
    without.click()
    focused("Llegaste al máximo de hoy")
    expect(dialog.get_by_text("Hoy ya usaste tus 5 intentos")).to_be_visible()
    fits("e7-limite")
