"""m-25434965: «¿Qué quieres cambiar?» by the map, in a real browser and with a made-up answer of
the AI (`stubs/edit_menu_fake.py`). Which draft wins, who is stored as the author and every other
answer are in `Qualify/test_menu_map_ask.py`."""

import json
import re
from collections.abc import Iterator

import pytest

pytest.importorskip("playwright")

from playwright.sync_api import Locator, Page  # noqa: E402

from .conftest import SWITCHES_DIR, expect  # noqa: E402
from .test_menu_map import _SHOTS, _errors, _menu, _save, _shot, _versions  # noqa: E402
from .test_menu_map_build import _real  # noqa: E402
from .test_menu_map_connect import (  # noqa: E402
    _ROOM,
    _edit_mode,  # noqa: F401
    _go,
    _step,
)
from .test_menu_map_connect import _open as _open_map
from .test_menu_map_move import _menu_as_stored, _publish, _rows  # noqa: E402
from .test_menu_order_form_upgrade import _seed  # noqa: E402

pytestmark = pytest.mark.e2e

FIELDS = ("step", "exit", "to", "kind", "name", "text")
WORDS = "Agrega un paso de domicilios al saludo"
_ANSWER = SWITCHES_DIR / "menu-map-ai-answer"
_ASKED = SWITCHES_DIR / "menu-map-ai-asked"


@pytest.fixture(autouse=True)
def _ai() -> Iterator[None]:
    switch = SWITCHES_DIR / "menu-map-ai"
    switch.write_text("on", encoding="utf-8")
    yield
    for path in (switch, _ANSWER, _ASKED):
        path.unlink(missing_ok=True)


def _do(do: str, **fields: str) -> dict[str, str]:
    return {"do": do, **dict.fromkeys(FIELDS, ""), **fields}


def _answers(*actions: dict[str, str], outcome: str = "done", seconds: float = 1) -> None:
    said = {"outcome": outcome, "actions": actions, "summary": "Cambié lo que pediste."}
    _ANSWER.write_text(json.dumps({**said, "seconds": seconds}), encoding="utf-8")


def _asked() -> int:
    return len(_ASKED.read_text().splitlines()) if _ASKED.exists() else 0


def _off_the_edge(page: Page) -> None:
    """A button rises under the pointer: left on its very edge, it goes up and down for ever."""
    page.mouse.move(2, 2)


def _panel_open(page: Page) -> None:
    """On a computer the card is in the panel of the map."""
    page.get_by_role("button", name="Pedir un cambio").click()
    expect(_field(page)).to_be_focused()


def _open(page: Page, *, width: int, height: int) -> None:
    _open_map(page, width=width, height=height)
    _panel_open(page)
    page.wait_for_timeout(500)


def _start(page: Page) -> tuple[object, list[str]]:
    """A menu with nothing left to fill in, and its first step's exits."""
    tenant = page._qualify_e2e_tenant_id
    _seed(tenant, two_buttons=False)
    menu = _menu(14)
    for node in menu["nodes"].values():
        for field, value in node.items():
            if isinstance(value, str):
                node[field] = re.sub(r"\[[^]]*\]", "listo", value)
    _save(tenant, menu)
    return tenant, [o["id"] for o in menu["nodes"]["inicio"]["options"]]


def _delivery(exit_: str, text: str) -> tuple[dict[str, str], ...]:
    return (
        _do("add_step", step="nuevo_1", kind="text", name="Zonas de entrega", text=text),
        _do("connect", step="inicio", exit=exit_, to="nuevo_1"),
    )


def _field(page: Page) -> Locator:
    return page.get_by_label("¿Qué quieres cambiar?")


def _button(page: Page, name: str) -> Locator:
    """The one of this card: the bar of the map has its own «Deshacer»."""
    return page.locator("#whatsapp-menu-ask-card").get_by_role("button", name=name, exact=True)


def _said(page: Page) -> Locator:
    return page.locator("#whatsapp-menu-ask-answer")


def _spoken(page: Page) -> Locator:
    """What a screen reader is told of it: the one live region of the card."""
    return page.locator("#whatsapp-menu-ask-card").get_by_role("status")


def _voices(page: Page) -> list[str]:
    """The live regions around the map that say something."""
    return page.evaluate(
        """() => [...document.querySelectorAll(
             '#whatsapp-menu-steps [role=status], #whatsapp-menu-ask-card [role=status], '
             + '.q-map-view [role=status], .q-map-step [role=status]')]
          .filter((e, i, all) => all.indexOf(e) === i && e.textContent.trim())
          .map(e => e.textContent.trim())"""
    )


def _phone(page: Page, width: int, height: int) -> None:
    page.set_viewport_size({"width": width, "height": height})
    page.goto(re.match(r"https?://[^/]+", page.url)[0] + "/chats/ajustes/whatsapp")
    page.get_by_role("button", name="Más opciones (avanzado)").click(timeout=60_000)
    page.get_by_role("radio", name="Mapa", exact=True).click()
    expect(_field(page)).to_have_count(1)
    page.wait_for_timeout(1_000)


def _both_themes(page: Page, name: str) -> None:
    """The screen as it is, which `_shot` would scroll. The theme is only painted: on a phone
    its button is behind the map."""
    if not _SHOTS:
        return
    page.wait_for_timeout(700)
    swap = """() => { for (const e of document.querySelectorAll('html, .radix-themes')) {
      const dark = e.classList.contains('dark'), light = e.classList.contains('light');
      if (dark) e.classList.replace('dark', 'light');
      else if (light) e.classList.replace('light', 'dark'); } }"""
    page.screenshot(path=f"{_SHOTS}/{name}-a.png")
    page.evaluate(swap)
    page.wait_for_timeout(400)
    page.screenshot(path=f"{_SHOTS}/{name}-b.png")
    page.evaluate(swap)


def _ask(page: Page, words: str = WORDS) -> None:
    _field(page).fill(words)
    _button(page, "Hacer el cambio").click()


def _marked(page: Page) -> dict[str, str]:
    return page.evaluate(
        """() => Object.fromEntries([...document.querySelectorAll('.qm .qm-kind .qm-made')]
          .map(e => [e.closest('.react-flow__node').dataset.id, e.textContent.trim()]))"""
    )


def _publish_on_screen(page: Page, tenant: object) -> None:
    switch = SWITCHES_DIR / f"whatsapp-graph-{tenant}"
    switch.touch()
    try:
        page.get_by_role("button", name="Publicar en mi WhatsApp").first.click()
        window = page.get_by_role("alertdialog")
        window.get_by_role("button", name="Sí, publicar").click()
        expect(window).to_have_count(0)
        expect(page.get_by_text("ya está activo en WhatsApp").first).to_be_visible()
    finally:
        switch.unlink()


def test_asking_undoing_saving_and_publishing(chats_page: Page) -> None:
    page = chats_page
    tenant, exits = _start(page)
    errors = _errors(page)
    _open(page, width=1280, height=800)
    page.locator("#whatsapp-menu-steps").evaluate("e => e.scrollIntoView()")
    page.wait_for_timeout(500)
    room = page.evaluate(_ROOM)
    print("height of the drawing at 1280x800:", room)
    assert room >= 300
    expect(_field(page)).to_be_in_viewport(ratio=1)
    expect(_button(page, "Hacer el cambio")).to_be_in_viewport(ratio=1)
    _shot(page, "ia-quieto")

    # Nothing travels without the button, nor with an empty field.
    stored = _menu_as_stored(tenant)
    _button(page, "Hacer el cambio").click()
    expect(_said(page)).to_have_text("Escribe qué quieres cambiar.")
    _field(page).fill(WORDS)
    page.wait_for_timeout(800)
    assert _asked() == 0

    # A double click asks once; meanwhile the map can be read.
    _answers(*_delivery(exits[0], "Entregamos en [zonas]."), seconds=5)
    _button(page, "Hacer el cambio").dblclick()
    expect(_said(page)).to_contain_text("Haciendo el cambio")
    expect(_button(page, "Cancelar")).to_be_visible()
    if _SHOTS:
        page.screenshot(path=f"{_SHOTS}/ia-trabajando-1440.png")
    _go(page, "Horario")
    expect(_said(page)).to_contain_text("Hicimos el cambio, pero todavía no está guardado.")
    assert _asked() == 1
    [new] = [k for k, word in _marked(page).items() if word == "Nuevo"]
    assert _marked(page) == {"inicio": "Cambiado", new: "Nuevo"}
    expect(_step(page, new)).to_have_attribute("aria-label", re.compile(r"entrega\. Nuevo\."))
    for text in (
        "Completa lo que está entre [ ] para poder publicar.",
        "Te falta completar:",
        "«Zonas de entrega»: [zonas]",
        "Cambié lo que pediste.",
        "Nuevo: «Zonas de entrega»",
    ):
        expect(_said(page)).to_contain_text(text)
        expect(_spoken(page)).to_contain_text(text)
    assert len(_voices(page)) == 1, _voices(page)
    expect(_field(page)).to_have_value("")
    assert _menu_as_stored(tenant) == stored, "asking never saves"
    page.wait_for_timeout(700)
    _shot(page, "ia-hecho")

    # What is missing does not let it be published; undone, the draft is the one before.
    _button(page, "Deshacer").click()
    expect(_said(page)).to_contain_text("Deshicimos el cambio.")
    expect(_field(page)).to_have_value(WORDS)
    expect(_step(page, new)).to_have_count(0)
    assert _marked(page) == {}

    # Asked again, saved and published: the version says who wrote it.
    _answers(*_delivery(exits[0], "Entregamos en todo el barrio."))
    _button(page, "Hacer el cambio").click()
    expect(_said(page)).to_contain_text("Hicimos el cambio, pero todavía no está guardado.")
    assert _menu_as_stored(tenant) == stored
    _publish_on_screen(page, tenant)
    query = (
        "SELECT version, ai_model_id, ai_prompt_version FROM whatsapp_menu_versions "
        "ORDER BY version DESC LIMIT 1"
    )
    [(_version, model, prompt)] = _rows(tenant, query)
    assert model == "claude-sonnet-5-6" and prompt
    assert _marked(page) == {}
    assert not _real(errors), errors


def test_what_is_not_understood_and_a_draft_that_changed(chats_page: Page) -> None:
    page = chats_page
    tenant, exits = _start(page)
    before = _versions(tenant)
    _open(page, width=1440, height=900)
    cards = page.locator(".qm .react-flow__node:has(.qm-step)")
    count = cards.count()

    _answers(outcome="not_understood", seconds=0)
    _ask(page, "Ponlo mejor")
    expect(_said(page)).to_contain_text("No entendimos qué quieres cambiar.")
    expect(_field(page)).to_have_value("Ponlo mejor")
    _shot(page, "ia-no-entendido")

    _ANSWER.unlink()  # the network fails
    _ask(page)
    expect(_said(page)).to_contain_text("No pudimos hacer el cambio.")
    expect(_field(page)).to_have_value(WORDS)

    _answers(*_delivery(exits[0], "Entregamos."), seconds=6)
    _button(page, "Hacer el cambio").click()
    page.mouse.move(5, 5)  # on the edge of «Cancelar», which rises under the pointer, it trembles
    _button(page, "Cancelar").click()
    expect(_said(page)).to_contain_text("Cancelamos el cambio.")

    # The menu changes by hand while it works.
    _off_the_edge(page)
    _button(page, "Hacer el cambio").click()
    _step(page, "horario").focus()
    page.keyboard.press("Enter")
    title = page.locator("#whatsapp-menu-step-title")
    expect(title).to_be_focused()
    words = page.locator("#whatsapp-menu-step-panel textarea:not(#whatsapp-menu-ask)").first
    words.fill("Abrimos todos los días.")
    words.blur()
    expect(_said(page)).to_contain_text("Tu menú cambió mientras tanto", timeout=20_000)
    expect(words).to_have_value("Abrimos todos los días.")
    expect(_field(page)).to_have_value(WORDS)
    assert cards.count() == count and _marked(page) == {}
    _shot(page, "ia-editando")
    assert _versions(tenant) == before


def test_a_published_step_asks_before(chats_page: Page) -> None:
    page = chats_page
    tenant = page._qualify_e2e_tenant_id
    _seed(tenant, two_buttons=False)
    _publish(tenant)
    _open(page, width=1440, height=900)
    _answers(_do("remove_step", step="horario"))
    _ask(page, "Quita el horario")
    expect(_said(page)).to_have_text(
        "¿Quitamos «Horario»? Los botones de ese paso en mensajes viejos dejarán de funcionar."
    )
    expect(_button(page, "No quitar")).to_be_visible()
    expect(_step(page, "horario")).to_have_count(1)
    _shot(page, "ia-pregunta")
    _button(page, "No quitar").click()
    expect(_said(page)).to_contain_text("No quitamos nada.")
    expect(_step(page, "horario")).to_have_count(1)

    _off_the_edge(page)
    _button(page, "Hacer el cambio").click()
    _button(page, "Quitar").click()
    expect(_said(page)).to_contain_text("Quitado: ")
    expect(_said(page)).to_contain_text("Falta elegir a dónde lleva: ")
    expect(_said(page)).to_contain_text("Para guardarlo, completa lo que falta.")
    assert len(_voices(page)) == 1, _voices(page)
    expect(_step(page, "horario")).to_have_count(0)
    _shot(page, "ia-quitado")
    # In the list there is no card: the notice of the preview is heard again.
    notice = page.get_by_role("status").filter(has_text="Corrige lo marcado en el editor")
    expect(notice).to_have_count(0)
    page.get_by_role("radio", name="Lista", exact=True).click()
    expect(notice).to_have_count(1)
    page.get_by_role("radio", name="Mapa", exact=True).click()
    expect(notice).to_have_count(0)
    _panel_open(page)
    _button(page, "Deshacer").click()
    expect(_step(page, "horario")).to_have_count(1)


def test_on_a_phone(chats_page: Page) -> None:
    page = chats_page
    _tenant, exits = _start(page)
    _phone(page, 390, 844)
    if _SHOTS:
        page.screenshot(path=f"{_SHOTS}/ia-celular-quieto.png")
    for name in ("Hacer el cambio",):
        assert _button(page, name).bounding_box()["height"] >= 44
    _answers(*_delivery(exits[0], "Entregamos en [zonas]."))
    _ask(page)
    expect(_said(page)).to_contain_text("«Zonas de entrega»: [zonas]")
    assert sorted(_marked(page).values()) == ["Cambiado", "Nuevo"]
    assert page.locator(".qm-exit").count() == 0, "the map of a phone is only read"
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.wait_for_timeout(700)
    if _SHOTS:
        page.screenshot(path=f"{_SHOTS}/ia-celular-hecho.png")
        _said(page).scroll_into_view_if_needed()
        page.wait_for_timeout(300)
        page.screenshot(path=f"{_SHOTS}/ia-celular-lista.png")
    _button(page, "Deshacer").click()
    expect(_said(page)).to_contain_text("Deshicimos el cambio.")
    assert _marked(page) == {}


def test_the_step_is_seen_under_the_answer(chats_page: Page) -> None:
    """At 1280x800 the panel has one scroll, and opening a step brings its text into view."""
    page = chats_page
    _tenant, exits = _start(page)
    _open(page, width=1280, height=800)
    page.locator("#whatsapp-menu-steps").evaluate("e => e.scrollIntoView()")
    _answers(*_delivery(exits[0], "Entregamos en [zonas] y cuesta [precio del envío]."))
    _ask(page)
    expect(_said(page)).to_contain_text("«Zonas de entrega»: [zonas] y [precio del envío]")
    _both_themes(page, "columna-hecho-1280")
    [new] = [k for k, word in _marked(page).items() if word == "Nuevo"]
    _step(page, new).focus()
    page.keyboard.press("Enter")
    expect(page.locator("#whatsapp-menu-step-title")).to_be_focused()
    expect(page.locator("#whatsapp-menu-step-title")).to_be_in_viewport(ratio=1)
    words = page.locator("#whatsapp-menu-step-panel textarea:not(#whatsapp-menu-ask)").first
    expect(words).to_be_in_viewport(ratio=1)
    scrolls = page.evaluate(
        """() => { const out = [];
          for (let e = document.querySelector(
                 '#whatsapp-menu-step-panel textarea:not(#whatsapp-menu-ask)').parentElement;
               e && e !== document.body; e = e.parentElement)
            if (/auto|scroll/.test(getComputedStyle(e).overflowY)
                && e.scrollHeight > e.clientHeight + 1) out.push(e.className);
          return out; }"""
    )
    assert len([c for c in scrolls if "q-map" in c]) == 1, scrolls
    assert _marked(page) == {"inicio": "Cambiado"}, "«Editando ahora» takes the place of the mark"
    expect(_step(page, new)).to_have_attribute("aria-label", re.compile(r"Nuevo\."))
    _both_themes(page, "columna-paso-1280")
    page.set_viewport_size({"width": 1440, "height": 900})
    _both_themes(page, "columna-paso-1440")
    page.set_viewport_size({"width": 1280, "height": 800})

    # Each thing done by hand: one short notice, and back again when it is undone.
    words.fill("Entregamos en el centro y cuesta [precio del envío].")
    words.blur()
    expect(_spoken(page)).to_have_text("Queda 1 cosa por completar.")
    expect(_said(page)).to_contain_text("«Zonas de entrega»: [precio del envío]")
    assert _voices(page) == ["Queda 1 cosa por completar."]
    page.locator(".q-map-view").get_by_role("button", name="Deshacer").first.click()
    expect(_said(page)).to_contain_text("[zonas] y [precio del envío]")
    expect(_button(page, "Deshacer")).to_be_visible()


def test_the_new_step_taken_out_by_hand_leaves_something_to_do(chats_page: Page) -> None:
    page = chats_page
    _tenant, exits = _start(page)
    _open(page, width=1280, height=800)
    _answers(*_delivery(exits[0], "Entregamos en todo el barrio."))
    _ask(page)
    expect(_said(page)).to_contain_text("Revísalo y toca «Listo, ir a publicar».")
    page.get_by_role("button", name="Quitar este paso", exact=True).click()
    expect(_said(page)).to_contain_text("En tu menú: «Saludo»")
    expect(_said(page)).to_contain_text("Para guardarlo, completa lo que falta.")
    assert "Queda 1 cosa por completar." in " ".join(_voices(page)), _voices(page)
    expect(page.get_by_text("Ya no falta nada por completar.")).to_have_count(0)
    _both_themes(page, "columna-a-mano-1280")


def test_a_long_answer_starts_with_what_is_left(chats_page: Page) -> None:
    page = chats_page
    _tenant, exits = _start(page)
    _open(page, width=1280, height=800)
    page.locator("#whatsapp-menu-steps").evaluate("e => e.scrollIntoView()")
    names = {
        "Zonas de entrega": "zonas",
        "Mayoristas": "mínimo",
        "Eventos": "fechas",
        "Empleo": "correo",
    }
    added = [
        _do("add_step", step=f"nuevo_{i}", kind="text", name=name, text=f"{name}: [{gap}].")
        for i, (name, gap) in enumerate(names.items())
    ]
    led = [_do("connect", step="inicio", exit=exits[0], to="nuevo_0")]
    led += [
        _do("connect", step=f"nuevo_{i}", exit="next", to=f"nuevo_{i + 1}")
        for i in range(len(names) - 1)
    ]
    _answers(*added, *led, _do("set_welcome", text="Hola, [nombre del negocio]."))
    _ask(page)
    expect(_said(page)).to_contain_text("«Empleo»: [correo]")
    expect(_said(page)).to_contain_text("Cambiado: la bienvenida y «Saludo»")
    last = _said(page).get_by_text("[correo]")
    expect(last).to_be_in_viewport(ratio=1)
    _both_themes(page, "columna-larga-1280")
    page.set_viewport_size({"width": 1280, "height": 640})
    more = page.evaluate(
        """() => { const e = document.querySelector('.q-map-step');
          return [e.scrollHeight > e.clientHeight, getComputedStyle(e, '::after').position]; }"""
    )
    assert more == [True, "sticky"], "its end fades while there is more"


@pytest.mark.parametrize(("width", "height"), [(360, 740), (390, 844)])
def test_waiting_and_going_back_on_a_phone(chats_page: Page, width: int, height: int) -> None:
    page = chats_page
    _tenant, exits = _start(page)
    _phone(page, width, height)
    text = "Entregamos en [zonas]."
    _answers(*_delivery(exits[0], text), seconds=5)
    _ask(page)
    expect(_button(page, "Cancelar")).to_be_in_viewport(ratio=1)
    _both_themes(page, f"celular-{width}-trabajando")
    expect(_said(page)).to_contain_text("Hicimos el cambio", timeout=20_000)
    page.wait_for_timeout(300)
    _both_themes(page, f"celular-{width}-hecho")
    publish = page.get_by_role("button", name="Listo, ir a publicar").last
    expect(publish).to_be_in_viewport(ratio=1)
    expect(_said(page).get_by_text("Hicimos el cambio")).to_be_in_viewport(ratio=1)

    # The step is completed in its sheet; its «Deshacer» is in the map.
    [new] = [k for k, word in _marked(page).items() if word == "Nuevo"]
    _step(page, new).focus()
    page.keyboard.press("Enter")
    expect(page.locator("#whatsapp-menu-step-title")).to_be_focused()
    words = page.locator("#whatsapp-menu-step-panel textarea:not(#whatsapp-menu-ask)").first
    words.fill("Entregamos en el centro.")
    words.blur()
    expect(_spoken(page)).to_have_text("Ya no falta nada por completar.")
    page.get_by_role("button", name="Volver al mapa").click()
    expect(_button(page, "Deshacer")).to_have_count(0)
    undo = page.get_by_role("button", name="Deshacer", exact=True)
    expect(undo).to_have_count(1)
    undo.scroll_into_view_if_needed()
    assert undo.bounding_box()["height"] >= 44
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    _both_themes(page, f"celular-{width}-a-mano")
    undo.click()
    expect(_said(page)).to_contain_text("«Zonas de entrega»: [zonas]")
    page.mouse.move(5, 5)  # the notice of «Deshacer», at the foot, stays under the pointer
    expect(page.locator("[data-sonner-toast]")).to_have_count(0, timeout=20_000)

    # Going to the list drops the request, and it is said on the way back.
    _button(page, "Deshacer").click()
    _button(page, "Hacer el cambio").click()
    expect(_button(page, "Cancelar")).to_be_visible()
    page.get_by_role("radio", name="Lista", exact=True).click()
    page.wait_for_timeout(6_000)
    page.get_by_role("radio", name="Mapa", exact=True).click()
    expect(_said(page)).to_contain_text("Saliste del mapa y no hicimos el cambio.")
    assert _marked(page) == {}
    _said(page).scroll_into_view_if_needed()
    _both_themes(page, f"celular-{width}-salio")


def test_with_the_keyboard_alone(chats_page: Page) -> None:
    page = chats_page
    _tenant, exits = _start(page)
    _open(page, width=1440, height=900)
    _answers(*_delivery(exits[0], "Entregamos en todo el barrio."), seconds=3)
    _field(page).focus()
    page.keyboard.type(WORDS)
    page.keyboard.press("Tab")
    expect(_button(page, "Hacer el cambio")).to_be_focused()
    page.keyboard.press("Enter")
    expect(_button(page, "Cancelar")).to_be_focused()
    expect(_button(page, "Deshacer")).to_be_focused(timeout=20_000)
    page.keyboard.press("Enter")
    expect(_field(page)).to_be_focused()
    expect(_field(page)).to_have_value(WORDS)


def test_without_its_switch_there_is_no_field(chats_page: Page) -> None:
    (SWITCHES_DIR / "menu-map-ai").write_text("off", encoding="utf-8")
    page = chats_page
    _start(page)
    _open_map(page, width=1440, height=900)
    expect(page.get_by_role("button", name="Vista previa", exact=True)).to_be_visible()
    expect(page.get_by_role("button", name="Pedir un cambio")).to_have_count(0)
    expect(_field(page)).to_have_count(0)


def test_the_panel_left_while_it_works(chats_page: Page) -> None:
    """Closed or in the preview, the strip of the map tells it; a question opens the card."""
    page = chats_page
    tenant = page._qualify_e2e_tenant_id
    _seed(tenant, two_buttons=False)
    _publish(tenant)
    exits = [o["id"] for o in _menu(14)["nodes"]["inicio"]["options"]]
    _open(page, width=1280, height=800)
    strip = page.locator(".qm-strip [role=status]")
    opener = page.locator("#whatsapp-menu-open-ask")

    _answers(*_delivery(exits[0], "Entregamos en [zonas]."), seconds=5)
    _ask(page)
    expect(_button(page, "Cancelar")).to_be_visible()
    page.get_by_role("button", name="Cerrar panel").click()
    expect(opener).to_contain_text("Haciendo el cambio…")
    _both_themes(page, "panel-ia-trabajando-1280")
    expect(strip).to_contain_text("Hicimos el cambio, pero todavía no está guardado.")
    expect(opener).to_have_text("Pedir un cambio")
    assert len(_voices(page)) == 1, _voices(page)
    _both_themes(page, "panel-ia-hecho-1280")
    page.locator(".qm-strip").get_by_role("button", name="Deshacer").click()
    expect(strip).to_contain_text("Deshicimos")
    assert _marked(page) == {}

    # A question, with the preview in the place of the card.
    _panel_open(page)
    _answers(_do("remove_step", step="horario"), seconds=4)
    _ask(page, "Quita el horario")
    expect(_button(page, "Cancelar")).to_be_visible()
    page.get_by_role("radio", name="Vista previa", exact=True).click()
    expect(_said(page)).to_have_count(0)
    expect(_said(page)).to_contain_text("¿Quitamos «Horario»?", timeout=20_000)
    expect(_said(page)).to_be_focused()
    expect(_step(page, "horario")).to_have_count(1)
    _both_themes(page, "panel-ia-pregunta-1280")
    _off_the_edge(page)
    _button(page, "No quitar").click()
    expect(_said(page)).to_contain_text("No quitamos nada.")
