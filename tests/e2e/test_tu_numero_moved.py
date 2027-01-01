"""m-25027373 (BU-A10): «Tu número» left `/whatsapp` — the WhatsApp module is empty.

Founder: «el otro módulo solo sería … para configuración». Where each sub-tab went:

    Estado          → the number's card in «Tus redes» (`/connections`)
    Actividad       → «Resultados › WhatsApp» (m-25143230), from that card; its old
                      address `/connections/whatsapp/actividad` only redirects there
    Perfil          → «Ajustes de chats» › `/chats/ajustes/whatsapp/perfil`
    Códigos QR      → «Ajustes de chats» › `/chats/ajustes/whatsapp/codigos-qr`
    Formas de pago  → «Ajustes de chats» › `/chats/ajustes/formas-de-pago`

Seeded by `chat_fixtures.seed_chats` (`chats_page`), plus a second number
(`seed_second_number`) where the number selector matters. Nothing reaches Meta: the
numbers have NO credential, so Perfil and Códigos QR show their read error, and no test
taps «Verificar ahora», «Guardar» or «Crear código».

`test_capture_tu_numero_moved` only takes screenshots (360 and 1280, light; dark for
«Tus redes» and «Ajustes de chats»); it runs when `QUALIFY_E2E_SHOTS` names a directory
(`QUALIFY_E2E_SHOTS_LABEL` prefixes the files: «antes» on `origin/main`, «despues» here).
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path

import pytest

from .conftest import expect

pytestmark = pytest.mark.e2e

PHONE = {"width": 360, "height": 780}
DESKTOP = {"width": 1280, "height": 800}


def _origin(page) -> str:  # noqa: ANN001
    return re.match(r"https?://[^/]+", page.url)[0]


def _menu(page):  # noqa: ANN001, ANN202
    return page.locator("nav, aside").first


def _lit(page):  # noqa: ANN001, ANN202
    return page.locator('nav [aria-current="page"]')


def _no_sideways_scroll(page) -> None:  # noqa: ANN001
    assert not page.evaluate("document.documentElement.scrollWidth > window.innerWidth")


def _number_card(page, title: str = r"^Arepera E2E"):  # noqa: ANN001, ANN202
    """The «Tus redes» card of the WhatsApp number whose title matches `title`."""
    heading = page.get_by_role("heading", level=2, name=re.compile(title))
    # the nearest box around the title that also holds the card's own «Más detalles»
    return heading.locator(
        "xpath=ancestor::div[.//button[contains(normalize-space(.), 'detalles')]][1]"
    )


# --- Estado: the number's card in «Tus redes» ---------------------------------------------


@pytest.mark.parametrize("size", [PHONE, DESKTOP], ids=["360", "1280"])
def test_tus_redes_shows_the_numbers_state(chats_page, size: dict[str, int]) -> None:  # noqa: ANN001
    page = chats_page
    ids = page._qualify_e2e_chats  # noqa: SLF001
    page.set_viewport_size(size)
    page.goto(_origin(page) + "/connections")
    card = _number_card(page)
    expect(card).to_be_visible(timeout=60_000)
    expect(card.get_by_text("Conectada", exact=True)).to_be_visible()
    # «Verificar ahora» and the number's facts sit behind the card's «Más detalles»
    # (the Instagram card's «Comprobar ahora» is not repeated on it).
    expect(card.get_by_role("button", name="Verificar ahora")).to_have_count(0)
    card.get_by_role("button", name="Más detalles").click()
    expect(card.get_by_role("button", name="Verificar ahora")).to_be_visible(timeout=30_000)
    assert card.get_by_role("button", name="Verificar ahora").bounding_box()["height"] >= 44
    for fact in ("Nombre verificado", "Calidad", "Límite de mensajes", "Último mensaje recibido"):
        expect(card.get_by_text(fact, exact=True)).to_be_visible()
    expect(card.get_by_role("button", name="Comprobar ahora")).to_have_count(0)
    _no_sideways_scroll(page)
    # m-25143230: «Actividad» opens «Resultados › WhatsApp» on the card's number.
    activity = card.get_by_role("link", name="Actividad")
    expect(activity).to_have_attribute(
        "href", f"/resultados?tab=whatsapp&cuenta={ids['whatsapp_connection']}#actividad-numero"
    )
    activity.click()
    expect(page).to_have_url(
        re.compile(
            rf"/resultados\?tab=whatsapp&cuenta={ids['whatsapp_connection']}#actividad-numero$"
        ),
        timeout=60_000,
    )
    expect(page.get_by_role("heading", level=1, name="Resultados", exact=True)).to_be_visible(
        timeout=60_000
    )
    block = page.locator('[data-activity="whatsapp"]')
    expect(block.get_by_text("Actividad del número")).to_be_visible(timeout=60_000)
    expect(block.get_by_text("Conversaciones nuevas").first).to_be_visible(timeout=60_000)
    # UX review U2: it lands ON the block — its heading on screen, below the header.
    page.wait_for_timeout(3_000)
    heading = block.get_by_role("heading", name="Actividad del número").bounding_box()
    header = page.locator(".q-page-header").first.bounding_box()
    whole = block.bounding_box()
    viewport = page.viewport_size
    assert heading and header and whole and viewport
    below_header = header["y"] + header["height"]
    # Not hidden by the sticky header; just under it — or, when the page is too short to
    # scroll that far (1280), with the whole block on screen.
    assert heading["y"] >= below_header - 1, (heading, header)
    assert (
        heading["y"] <= below_header + 100 or whole["y"] + whole["height"] <= viewport["height"]
    ), (heading, header, whole)
    # The week's figures stay above it.
    expect(page.get_by_text("Tu WhatsApp esta semana")).to_have_count(1)
    if size is DESKTOP:
        expect(_lit(page).first).to_contain_text("Resultados")
    _no_sideways_scroll(page)


def test_the_owners_scroll_is_never_pulled_back(chats_page) -> None:  # noqa: ANN001
    """Review N1: right after landing on the block, the owner scrolls up; the landing's
    later retries do not drag the page back to the block."""
    page = chats_page
    page.set_viewport_size(PHONE)
    page.goto(_origin(page) + "/connections")
    card = _number_card(page)
    expect(card).to_be_visible(timeout=60_000)
    card.get_by_role("link", name="Actividad").click()
    heading = page.locator('[data-activity="whatsapp"]').get_by_role(
        "heading", name="Actividad del número"
    )
    expect(heading).to_be_visible(timeout=60_000)
    page.mouse.move(180, 400)
    page.mouse.wheel(0, -2000)  # back to the week's figures
    page.wait_for_timeout(3_000)
    header = page.locator(".q-page-header").first.bounding_box()
    box = heading.bounding_box()
    assert header and box
    assert box["y"] > header["y"] + header["height"] + 100, (box, header)
    expect(page.get_by_text("Tu WhatsApp esta semana")).to_be_in_viewport()


def test_every_number_has_its_own_card(chats_page) -> None:  # noqa: ANN001
    from .chat_fixtures import seed_second_number

    page = chats_page
    second = seed_second_number(page._qualify_e2e_tenant_id, page._qualify_e2e_user_id)  # noqa: SLF001
    page.set_viewport_size(DESKTOP)
    page.goto(_origin(page) + "/connections")
    first_card, second_card = _number_card(page), _number_card(page, r"Sede Norte")
    expect(first_card).to_be_visible(timeout=60_000)
    expect(second_card).to_be_visible()
    expect(second_card.get_by_role("link", name="Actividad")).to_have_attribute(
        "href", f"/resultados?tab=whatsapp&cuenta={second['connection']}#actividad-numero"
    )


# --- Perfil, Códigos QR, Formas de pago, Actividad: their own addresses ------------------


@pytest.mark.parametrize(
    ("address", "title", "lit", "back"),
    [
        (
            "/chats/ajustes/whatsapp/perfil",
            "Perfil de tu WhatsApp",
            "Ajustes de chats",
            "Ajustes de chats",
        ),
        (
            "/chats/ajustes/whatsapp/codigos-qr",
            "Códigos QR",
            "Ajustes de chats",
            "Ajustes de chats",
        ),
        ("/chats/ajustes/formas-de-pago", "Formas de pago", "Ajustes de chats", "Ajustes de chats"),
    ],
)
@pytest.mark.parametrize("size", [PHONE, DESKTOP], ids=["360", "1280"])
def test_each_moved_section_opens_at_its_address(  # noqa: ANN001
    chats_page, address: str, title: str, lit: str, back: str, size: dict[str, int]
) -> None:
    from .chat_fixtures import seed_second_number

    page = chats_page
    seed_second_number(page._qualify_e2e_tenant_id, page._qualify_e2e_user_id)  # noqa: SLF001
    page.set_viewport_size(size)
    page.goto(_origin(page) + address)
    expect(page.get_by_role("heading", level=1, name=title, exact=True)).to_be_visible(
        timeout=60_000
    )
    # The way back to the place it hangs from, and (two numbers) the number selector.
    expect(page.locator(".q-page-header").get_by_role("link", name=back)).to_be_visible()
    selector = page.locator(".q-page-header [role=combobox]")
    if title == "Formas de pago":
        # UX review U4: the methods are the same for every number — no selector.
        page.wait_for_timeout(2_000)
        expect(selector).to_have_count(0)
    else:
        expect(selector.first).to_be_visible(timeout=60_000)
    # No «Tu número» strip, no WhatsApp screen around it.
    expect(page.get_by_role("group", name="Tu número")).to_have_count(0)
    expect(page.get_by_text("Tus chats de WhatsApp se responden en Por responder.")).to_have_count(
        0
    )
    page.wait_for_timeout(1_500)
    assert page.url.split("?")[0].endswith(address), page.url
    if size is DESKTOP:
        expect(_lit(page)).to_have_count(1)
        expect(_lit(page)).to_contain_text(lit)
    _no_sideways_scroll(page)


def test_the_hub_opens_the_moved_sections(chats_page) -> None:  # noqa: ANN001
    """«Ajustes de chats»: «Formas de pago» opens the editor itself (no longer a pointer to
    `/whatsapp`), «Cómo llegar» the profile, and the WhatsApp card has Perfil and QR."""
    page = chats_page
    page.set_viewport_size(PHONE)
    page.goto(_origin(page) + "/chats/ajustes")
    for key, href in (
        ("formas-de-pago", "/chats/ajustes/formas-de-pago"),
        ("como-llegar", "/chats/ajustes/whatsapp/perfil"),
        ("perfil", "/chats/ajustes/whatsapp/perfil"),
        ("codigos-qr", "/chats/ajustes/whatsapp/codigos-qr"),
        ("cerrado", "/chats/ajustes/whatsapp/cuando-estas-cerrado"),
        ("menu", "/chats/ajustes/whatsapp"),
    ):
        row = page.locator(f'[data-setting="{key}"]')
        expect(row).to_have_attribute("href", href, timeout=60_000)
        assert row.bounding_box()["height"] >= 44, key
    expect(page.locator('a[href^="/whatsapp"]').filter(has_not_text="Promociones")).to_have_count(0)
    page.locator('[data-setting="formas-de-pago"]').click()
    expect(page).to_have_url(re.compile(r"/chats/ajustes/formas-de-pago$"), timeout=60_000)
    expect(page.get_by_role("heading", level=1, name="Formas de pago")).to_be_visible()
    expect(page.get_by_role("button", name="Agregar forma de pago").first).to_be_visible(
        timeout=60_000
    )
    _no_sideways_scroll(page)


# --- every old `/whatsapp` address redirects --------------------------------------------


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("/whatsapp", r"/connections$"),
        ("/whatsapp?tab=numero", r"/connections$"),
        ("/whatsapp?tab=numero&sub=estado", r"/connections$"),
        ("/whatsapp?tab=conexion", r"/connections$"),
        (
            "/whatsapp?tab=numero&sub=perfil&cuenta={c}",
            r"/chats/ajustes/whatsapp/perfil\?cuenta={c}$",
        ),
        (
            "/whatsapp?tab=numero&sub=pagos&cuenta={c}",
            r"/chats/ajustes/formas-de-pago\?cuenta={c}$",
        ),
        (
            "/whatsapp?tab=numero&sub=qr&cuenta={c}",
            r"/chats/ajustes/whatsapp/codigos-qr\?cuenta={c}$",
        ),
        ("/whatsapp?tab=qr", r"/chats/ajustes/whatsapp/codigos-qr$"),
        # m-25143230: the number's activity is «Resultados › WhatsApp», both old addresses.
        (
            "/whatsapp?tab=numero&sub=actividad&cuenta={c}",
            r"/resultados\?tab=whatsapp&cuenta={c}#actividad-numero$",
        ),
        ("/whatsapp?tab=numero&sub=actividad", r"/resultados\?tab=whatsapp#actividad-numero$"),
        (
            "/connections/whatsapp/actividad?cuenta={c}&volver=/x&tab=y",
            r"/resultados\?tab=whatsapp&cuenta={c}#actividad-numero$",
        ),
        (
            "/connections/whatsapp/actividad",
            r"/resultados\?tab=whatsapp#actividad-numero$",
        ),
        ("/whatsapp?tab=x&sub=<b>&otro=1", r"/connections$"),
        # The redirects that already existed keep working.
        ("/whatsapp?tab=respuesta&cuenta={c}", r"/chats/ajustes/whatsapp\?cuenta={c}$"),
        ("/whatsapp?tab=plantillas", r"/whatsapp/promociones\?sub=aprobados$"),
        (
            "/whatsapp?tab=chats&filtro=cerrados",
            r"/responder\?tab=mensajes&filtro=cerrados&canal=whatsapp$",
        ),
    ],
)
def test_every_old_whatsapp_address_redirects_once(chats_page, old: str, new: str) -> None:  # noqa: ANN001
    page = chats_page
    c = page._qualify_e2e_chats["whatsapp_connection"]  # noqa: SLF001
    page.set_viewport_size(DESKTOP)
    page.goto(_origin(page) + "/chats/ajustes")
    expect(page.get_by_role("heading", level=1, name="Ajustes de chats")).to_be_visible(
        timeout=60_000
    )
    before = page.url
    page.goto(_origin(page) + old.format(c=c))
    expect(page).to_have_url(re.compile(new.format(c=c)), timeout=60_000)
    page.wait_for_timeout(1_500)
    expect(page).to_have_url(re.compile(new.format(c=c)))  # no second hop, no loop
    # Replaced, not pushed: «atrás» goes to the page before, never the old address.
    page.go_back()
    expect(page).to_have_url(before, timeout=30_000)


def test_the_chats_way_back_survives_the_redirect(chats_page) -> None:  # noqa: ANN001
    """An old «Cambiar estos datos» bookmark: the profile opens with «Volver al chat»."""
    from urllib.parse import quote

    page = chats_page
    ids = page._qualify_e2e_chats  # noqa: SLF001
    chat = (
        f"/responder?tab=mensajes&cuenta={ids['whatsapp_connection']}&chat={ids['whatsapp_open']}"
    )
    page.set_viewport_size(PHONE)
    page.goto(
        _origin(page)
        + f"/whatsapp?tab=numero&sub=perfil&cuenta={ids['whatsapp_connection']}"
        + f"&volver={quote(chat, safe='')}"
    )
    expect(page).to_have_url(re.compile(r"/chats/ajustes/whatsapp/perfil\?cuenta=.*&volver="))
    back = page.get_by_role("link", name="Volver al chat")
    expect(back).to_be_visible(timeout=60_000)
    expect(back).to_have_attribute("href", chat)
    # A link off Qualify never rides along.
    page.goto(
        _origin(page)
        + "/whatsapp?tab=numero&sub=pagos&volver="
        + quote("https://example.com/responder?tab=mensajes&chat=x", safe="")
    )
    expect(page).to_have_url(re.compile(r"/chats/ajustes/formas-de-pago$"), timeout=60_000)


# --- the menu ------------------------------------------------------------------------------


def test_the_menu_has_no_whatsapp_entry(chats_page) -> None:  # noqa: ANN001
    page = chats_page
    page.set_viewport_size(DESKTOP)
    page.goto(_origin(page) + "/connections")
    expect(page.get_by_role("heading", level=1, name="Tus redes")).to_be_visible(timeout=60_000)
    nav = page.locator("nav")
    expect(nav.locator('a[href="/whatsapp"]')).to_have_count(0)
    expect(nav.locator("a").filter(has_text=re.compile(r"^\s*WhatsApp\s*$"))).to_have_count(0)
    expect(nav.locator('a[href="/chats/ajustes"]').first).to_be_visible()
    expect(nav.locator('a[href="/whatsapp/promociones"]').first).to_be_visible()
    # The phone's «Más» drawer lists the same entries: no «WhatsApp» there either.
    page.set_viewport_size(PHONE)
    page.reload()
    more = page.get_by_role("button", name="Más")
    expect(more.first).to_be_visible(timeout=60_000)
    more.first.click()
    expect(page.locator('a[href="/chats/ajustes"]').first).to_be_visible(timeout=30_000)
    expect(page.locator('a[href="/whatsapp"]')).to_have_count(0)


# --- a foreign or junk number id opens nothing ---------------------------------------------


def test_a_foreign_number_opens_nothing(chats_page, app_server, context) -> None:  # noqa: ANN001
    """`?cuenta=` is only taken when it is one of the business's numbers: another
    business's number, or junk, leaves the page on the number it shows without one."""
    from .chat_fixtures import seed_chats, seed_second_number
    from .conftest import _open_business

    page = chats_page
    second = seed_second_number(page._qualify_e2e_tenant_id, page._qualify_e2e_user_id)  # noqa: SLF001
    other = _open_business(app_server, context, scopes=None)
    theirs = seed_chats(other._qualify_e2e_tenant_id, other._qualify_e2e_user_id)  # noqa: SLF001
    other.close()
    page.set_viewport_size(DESKTOP)
    selector = page.locator(".q-page-header [role=combobox]").first
    # m-25143230: the activity's selector sits in «Resultados › WhatsApp», not a header.
    selectors = {
        "/resultados?tab=whatsapp": page.locator('[data-activity="whatsapp"] [role=combobox]'),
        "/chats/ajustes/whatsapp/codigos-qr": selector,
    }

    def shown(route: str, number: str = "") -> str:
        joint = "&" if "?" in route else "?"
        page.goto(_origin(page) + route + (f"{joint}cuenta={number}" if number else ""))
        here = selectors[route].first
        expect(here).to_be_visible(timeout=60_000)
        page.wait_for_timeout(2_000)
        return here.inner_text()

    for route in selectors:
        default = shown(route)
        # positive control: my own second number is taken
        assert "+57 311" in shown(route, second["connection"]), route
        for junk in (theirs["whatsapp_connection"], "<script>", "not-a-uuid"):
            assert shown(route, junk) == default, (route, junk)
    # The old address with their number lands on the page, which ignores it the same way.
    page.goto(_origin(page) + f"/whatsapp?tab=numero&sub=qr&cuenta={theirs['whatsapp_connection']}")
    expect(page).to_have_url(re.compile(r"/chats/ajustes/whatsapp/codigos-qr\?cuenta="))
    expect(selector).to_be_visible(timeout=60_000)
    page.wait_for_timeout(2_000)
    assert "+57 311" not in selector.inner_text() or "+57 311" in default
    # On «Tus redes», only this business's cards.
    page.goto(_origin(page) + "/connections")
    expect(_number_card(page)).to_be_visible(timeout=60_000)
    expect(page.locator(f'a[href*="{theirs["whatsapp_connection"]}"]')).to_have_count(0)


def test_actividad_from_the_second_card_shows_that_number(chats_page) -> None:  # noqa: ANN001
    """Review C2 / m-25143230: «Actividad» on the SECOND number's card opens «Resultados ›
    WhatsApp» with that number selected (an in-app navigation, where the event's router
    data can lag behind the address)."""
    from .chat_fixtures import seed_second_number

    page = chats_page
    ids = page._qualify_e2e_chats  # noqa: SLF001
    second = seed_second_number(page._qualify_e2e_tenant_id, page._qualify_e2e_user_id)  # noqa: SLF001
    page.set_viewport_size(DESKTOP)
    page.goto(_origin(page) + "/connections")
    card = _number_card(page, r"Sede Norte")
    expect(card).to_be_visible(timeout=60_000)
    card.get_by_role("link", name="Actividad").click()
    expect(page).to_have_url(
        re.compile(rf"/resultados\?tab=whatsapp&cuenta={second['connection']}#actividad-numero$"),
        timeout=60_000,
    )
    block = page.locator('[data-activity="whatsapp"]')
    activity_selector = block.locator("[role=combobox]").first
    expect(activity_selector).to_contain_text("+57 311", timeout=60_000)
    expect(block.get_by_text("Conversaciones nuevas").first).to_be_visible(timeout=60_000)
    page.wait_for_timeout(2_000)  # a late load must not switch it back
    expect(activity_selector).to_contain_text("+57 311")
    # Switching number keeps Resultados' address, now on the other number.
    activity_selector.click()
    page.get_by_role("option").filter(has_not_text="+57 311").first.click()
    expect(page).to_have_url(
        re.compile(
            rf"/resultados\?tab=whatsapp&cuenta={ids['whatsapp_connection']}#actividad-numero$"
        ),
        timeout=30_000,
    )
    expect(activity_selector).not_to_contain_text("+57 311")
    selector = page.locator(".q-page-header [role=combobox]").first
    # The same for another page reached with `cuenta`.
    page.goto(_origin(page) + f"/chats/ajustes/whatsapp/perfil?cuenta={second['connection']}")
    expect(
        page.get_by_role("heading", level=1, name="Perfil de tu WhatsApp", exact=True)
    ).to_be_visible(timeout=60_000)
    expect(selector).to_contain_text("+57 311", timeout=60_000)


def _set_number(tenant_id, **fields: str) -> None:  # noqa: ANN001
    """Test-only: give the business's first number Meta's verdicts (no Meta call)."""
    from qualify_api.whatsapp.models import WhatsAppPhoneNumber
    from qualify_shared.db.session import tenant_session
    from sqlalchemy import select

    with tenant_session(tenant_id) as session:
        row = session.scalars(
            select(WhatsAppPhoneNumber).where(WhatsAppPhoneNumber.verified_name == "Arepera E2E")
        ).one()
        for key, value in fields.items():
            setattr(row, key, value)


@pytest.mark.parametrize(
    ("fields", "line", "asks_help"),
    [
        ({"quality_rating": "RED"}, "Varios clientes marcaron tus mensajes", False),
        ({"platform_status": "BANNED"}, "WhatsApp pausó tu número", True),
    ],
    ids=["calidad-baja", "pausado"],
)
@pytest.mark.parametrize("size", [PHONE, DESKTOP], ids=["360", "1280"])
def test_a_number_in_trouble_shows_verificar_ahora_up_front(  # noqa: ANN001
    chats_page, fields: dict[str, str], line: str, asks_help: bool, size: dict[str, int]
) -> None:
    """UX review U3: the number's line, «Verificar ahora» next to it (no need to open
    «Más detalles») and, when the owner cannot fix it, «Avisar al equipo de Qualify»;
    «Verificar ahora» is not repeated in the details. Nothing is tapped (no Meta call)."""
    page = chats_page
    _set_number(page._qualify_e2e_tenant_id, **fields)  # noqa: SLF001
    page.set_viewport_size(size)
    page.goto(_origin(page) + "/connections")
    card = _number_card(page)
    expect(card.get_by_text(re.compile(line))).to_be_visible(timeout=60_000)
    verify = card.get_by_role("button", name="Verificar ahora")
    expect(verify).to_have_count(1)
    expect(verify).to_be_visible()
    help_button = card.get_by_role("button", name="Avisar al equipo de Qualify")
    expect(help_button).to_have_count(1 if asks_help else 0)
    card.get_by_role("button", name="Más detalles").click()
    expect(card.get_by_text("Nombre verificado", exact=True)).to_be_visible(timeout=30_000)
    expect(verify).to_have_count(1)  # not repeated in the details
    _no_sideways_scroll(page)
    if os.environ.get("QUALIFY_E2E_SHOTS") and asks_help:
        out = Path(os.environ["QUALIFY_E2E_SHOTS"])
        label = os.environ.get("QUALIFY_E2E_SHOTS_LABEL", "shot")
        card.get_by_role("button", name="Menos detalles").click()
        card.scroll_into_view_if_needed()
        page.wait_for_timeout(500)
        name = f"{label}-numero-con-problema-{size['width']}-light.png"
        page.screenshot(path=str(out / name), full_page=True)


@pytest.mark.parametrize("size", [PHONE, DESKTOP], ids=["360", "1280"])
def test_without_a_number_tus_redes_offers_to_connect_it(  # noqa: ANN001
    signed_up_page, size: dict[str, int]
) -> None:
    """UX review U1: the WhatsApp invite card, with the no-number state's own texts and
    request (not tapped: it files a support request); the hub's «Ver cómo conectarlo»
    leads here."""
    page = signed_up_page
    page.set_viewport_size(size)
    page.goto(_origin(page) + "/chats/ajustes")
    link = page.get_by_role("link", name="Ver cómo conectarlo")
    expect(link).to_have_attribute("href", "/connections", timeout=60_000)
    link.click()
    expect(page).to_have_url(re.compile(r"/connections$"), timeout=60_000)
    invite = page.locator('[data-invite="whatsapp"]')
    expect(invite).to_be_visible(timeout=60_000)
    expect(invite.get_by_role("heading", level=2)).to_have_text(
        "Conecta tu WhatsApp para atender y vender desde aquí"
    )
    button = invite.get_by_role("button", name="Pedir que conecten mi WhatsApp")
    expect(button).to_be_visible()
    assert button.bounding_box()["height"] >= 44
    _no_sideways_scroll(page)
    if os.environ.get("QUALIFY_E2E_SHOTS"):
        out = Path(os.environ["QUALIFY_E2E_SHOTS"])
        label = os.environ.get("QUALIFY_E2E_SHOTS_LABEL", "shot")
        invite.scroll_into_view_if_needed()
        page.wait_for_timeout(500)
        page.screenshot(
            path=str(out / f"{label}-sin-numero-{size['width']}-light.png"), full_page=True
        )


def test_with_a_number_there_is_no_invite(chats_page) -> None:  # noqa: ANN001
    page = chats_page
    page.set_viewport_size(DESKTOP)
    page.goto(_origin(page) + "/connections")
    expect(_number_card(page)).to_be_visible(timeout=60_000)
    page.wait_for_timeout(1_500)
    expect(page.locator('[data-invite="whatsapp"]')).to_have_count(0)


# --- screenshots ------------------------------------------------------------------------------


@pytest.mark.skipif(not os.environ.get("QUALIFY_E2E_SHOTS"), reason="QUALIFY_E2E_SHOTS not set")
def test_capture_tu_numero_moved(chats_page) -> None:  # noqa: ANN001
    from .chat_fixtures import seed_second_number

    page = chats_page
    seed_second_number(page._qualify_e2e_tenant_id, page._qualify_e2e_user_id)  # noqa: SLF001
    out = Path(os.environ["QUALIFY_E2E_SHOTS"])
    out.mkdir(parents=True, exist_ok=True)
    label = os.environ.get("QUALIFY_E2E_SHOTS_LABEL", "shot")
    views = [
        ("tus-redes", "/connections", True),
        ("ajustes-de-chats", "/chats/ajustes", True),
        ("whatsapp", "/whatsapp", False),
        ("perfil", "/whatsapp?tab=numero&sub=perfil", False),
        ("codigos-qr", "/whatsapp?tab=numero&sub=qr", False),
        ("formas-de-pago", "/whatsapp?tab=numero&sub=pagos", False),
        ("actividad", "/resultados?tab=whatsapp", False),
    ]
    report: dict[str, object] = {}
    for scheme in ("light", "dark"):
        page.emulate_media(color_scheme=scheme)
        page.evaluate(f"localStorage.setItem('theme', '{scheme}')")
        for size_name, size in (("360", PHONE), ("1280", DESKTOP)):
            page.set_viewport_size(size)
            for name, address, both in views:
                if scheme == "dark" and not both:
                    continue
                page.goto(_origin(page) + address)
                expect(page.locator("h1").first).to_be_visible(timeout=60_000)
                page.wait_for_timeout(2_500)
                if name == "tus-redes":
                    # open the number card's details once (the state keeps them open)
                    toggle = _number_card(page).get_by_role("button", name="Más detalles")
                    if toggle.count():
                        toggle.click()
                        page.wait_for_timeout(500)
                key = f"{label}-{name}-{size_name}-{scheme}"
                page.screenshot(path=str(out / f"{key}.png"), full_page=True)
                report[key] = {
                    "url": page.evaluate("location.pathname + location.search"),
                    "h1": page.locator("h1").first.inner_text(),
                    "overflow": page.evaluate(
                        "document.documentElement.scrollWidth > window.innerWidth"
                    ),
                }
    (out / f"{label}-where.json").write_text(
        json.dumps(report, indent=1, ensure_ascii=False), encoding="utf-8"
    )


@pytest.mark.skipif(not os.environ.get("QUALIFY_E2E_SHOTS"), reason="QUALIFY_E2E_SHOTS not set")
def test_capture_actividad_en_resultados(chats_page) -> None:  # noqa: ANN001
    """m-25143230: «Resultados › WhatsApp» (with two numbers, so the selector shows) and
    the number's card in «Tus redes», at 360 and 1280, light."""
    from .chat_fixtures import seed_second_number

    page = chats_page
    seed_second_number(page._qualify_e2e_tenant_id, page._qualify_e2e_user_id)  # noqa: SLF001
    out = Path(os.environ["QUALIFY_E2E_SHOTS"])
    out.mkdir(parents=True, exist_ok=True)
    label = os.environ.get("QUALIFY_E2E_SHOTS_LABEL", "shot")
    for size_name, size in (("360", PHONE), ("1280", DESKTOP)):
        page.set_viewport_size(size)
        page.goto(_origin(page) + "/resultados?tab=whatsapp")
        expect(page.locator("h1").first).to_be_visible(timeout=60_000)
        page.wait_for_timeout(4_000)
        page.screenshot(
            path=str(out / f"{label}-resultados-whatsapp-{size_name}.png"), full_page=True
        )
        # The body scrolls inside the shell, so `full_page` stops at the screen: a tall
        # screen of the same width shows the whole tab, block included.
        page.set_viewport_size({**size, "height": 2400})
        page.wait_for_timeout(1_500)
        page.screenshot(path=str(out / f"{label}-resultados-whatsapp-{size_name}-entera.png"))
        page.set_viewport_size(size)
        page.goto(_origin(page) + "/connections")
        card = _number_card(page)
        expect(card).to_be_visible(timeout=60_000)
        page.wait_for_timeout(2_000)
        card.screenshot(path=str(out / f"{label}-tarjeta-tus-redes-{size_name}.png"))
        if size is PHONE:
            # What the owner sees right after tapping «Actividad» on the card.
            card.get_by_role("link", name="Actividad").click()
            expect(page).to_have_url(re.compile(r"/resultados\?tab=whatsapp"), timeout=60_000)
            page.wait_for_timeout(4_000)
            page.screenshot(path=str(out / f"{label}-resultados-desde-tarjeta-{size_name}.png"))
