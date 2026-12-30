"""m-25434837: «Vas por aquí» on the map, answer by answer of the test conversation, in a real
browser. Which step each case gives is in `Qualify/test_menu_map_preview.py` and in
`packages/api/tests/test_whatsapp_menu_place.py`; here, that it is seen, kept in sight and heard
once, without taking the focus. Nothing is sent: the outboxes stay as they were."""

import json
import re
from collections.abc import Iterator
from typing import Any

import pytest

pytest.importorskip("playwright")

from playwright.sync_api import Locator, Page  # noqa: E402

from .chat_fixtures import (  # noqa: E402
    SHOP_PRODUCT,
    seed_cash_method,
    seed_products_and_offer,
)
from .conftest import SWITCHES_DIR, expect  # noqa: E402
from .test_menu_map import _AT, _CARD, _SHOTS, _errors, _menu, _save, _shot  # noqa: E402
from .test_menu_map_ai import (  # noqa: E402
    _ai,  # noqa: F401
    _answers,
    _ask,
    _both_themes,
    _button,
    _do,
    _said,
    _voices,
)
from .test_menu_map_build import _real  # noqa: E402
from .test_menu_map_connect import _open, _step  # noqa: E402
from .test_menu_map_move import _rows  # noqa: E402
from .test_menu_map_phone import TITLE, _big_enough, _fingers, _inside, _open_list  # noqa: E402
from .test_menu_order_form_upgrade import _seed  # noqa: E402

pytestmark = pytest.mark.e2e

HERE = "Vas por aquí"
STALE = "Cambiaste el menú. Reinicia para probar los cambios."
ASKS = "Antes de pasarte el chat, le preguntamos cómo quiere pagar."
_MODE = SWITCHES_DIR / "menu-map"
_ZOOM = "() => new DOMMatrix(document.querySelector('.react-flow__viewport').style.transform).a"
# The mark is read whole: over its card, or beside it in the air before the next one.
_FITS = """e => {
  const r = e.getBoundingClientRect(), y = (r.top + r.bottom) / 2;
  const card = e.closest('.qm-step').getBoundingClientRect();
  return r.bottom <= card.bottom && e.scrollWidth <= e.clientWidth + 1
    && [r.left + 2, r.right - 2].every(x => e.contains(document.elementFromPoint(x, y)));
}"""
_WATCH = """() => {
  const view = document.querySelector('.react-flow__viewport');
  window.places = new Set([view.style.transform]);
  new MutationObserver(() => window.places.add(view.style.transform))
    .observe(view, {attributes: true, attributeFilter: ['style']});
}"""


@pytest.fixture(autouse=True)
def _mode() -> Iterator[None]:
    _MODE.write_text("edit", encoding="utf-8")
    yield
    _MODE.unlink()


def _start(page: Page, steps: int = 14) -> Any:
    tenant = page._qualify_e2e_tenant_id
    _seed(tenant, two_buttons=False)
    menu = json.loads(
        re.sub(r"\[[^\W\d][^\]\"]*\]", "listo", json.dumps(_menu(steps), ensure_ascii=False))
    )
    menu["entry"]["keywords"]["horario"] = "horario"
    _save(tenant, menu)
    return tenant


def _outbox(tenant: Any) -> list[Any]:
    return [
        _rows(tenant, f"SELECT id, status FROM {table} ORDER BY id")
        for table in ("conversation_outbox", "whatsapp_outbox")
    ]


def _chat(page: Page) -> Locator:
    return page.get_by_placeholder("Escribe como el cliente…")


def _say(page: Page, words: str) -> None:
    _chat(page).fill(words)
    _chat(page).press("Enter")


def _tap(page: Page, name: str) -> None:
    talk = page.locator("#whatsapp-menu-preview-chat")
    talk.get_by_role("button", name=name).last.click()


def _marks(page: Page) -> list[str]:
    return page.evaluate(
        """() => [...document.querySelectorAll('.qm .qm-kind .is-here')]
          .map(e => e.closest('.react-flow__node').dataset.id)"""
    )


def _at(page: Page, step: str) -> None:
    """Its mark is on this step only, and it can be read."""
    card = _step(page, step)
    expect(card.locator(".qm-kind .is-here")).to_have_text(HERE)
    expect(card).to_have_attribute("aria-label", re.compile(rf"\. {HERE}"))
    page.wait_for_timeout(500)  # the view moves
    assert _marks(page) == [step]
    assert _inside(page, card), step


def _new(page: Page, before: list[str]) -> list[str]:
    now = _voices(page)
    assert [v for v in before if v not in now] == []
    return [v for v in now if v not in before]


def _drag_away(page: Page) -> None:
    """The owner moves the map until the steps are out of it."""
    frame = page.locator(".qm-canvas").bounding_box()
    x, y = frame["x"] + frame["width"] - 8, frame["y"] + frame["height"] - 34
    for _ in range(6):
        page.mouse.move(x, y)
        page.mouse.down()
        page.mouse.move(frame["x"] + 6, frame["y"] + 6, steps=6)
        page.mouse.up()
    page.wait_for_timeout(300)


def test_answer_by_answer_on_a_computer(chats_page: Page) -> None:
    page = chats_page
    tenant = _start(page)
    seed_products_and_offer(tenant, page._qualify_e2e_user_id)
    seed_cash_method(tenant)
    before, errors = _outbox(tenant), _errors(page)
    _open(page, width=1440, height=900)
    chosen = page.locator(".qm .is-selected").count()
    assert _marks(page) == []
    quiet = _voices(page)  # what the map says of the menu; the answers do not change it
    expect(page.get_by_role("button", name="Ver en el mapa")).to_have_count(0)

    _say(page, "hola")
    _at(page, "inicio")
    expect(_chat(page)).to_be_focused()
    assert _new(page, quiet) == [f"{HERE}: «Saludo»."]
    _shot(page, "aqui-inicio")

    # In sight, the map stays where it is.
    at = page.evaluate(_AT)
    _say(page, "hola")
    page.wait_for_timeout(700)
    assert page.evaluate(_AT) == at

    _tap(page, "Horario")
    _at(page, "horario")  # a final step
    _say(page, "pedido")
    _at(page, "productos")  # a keyword jumps there
    assert _new(page, quiet) == [f"{HERE}: «Ver menú y pedir»."]

    # The owner moved the map: the next answer brings its step back, with the same zoom.
    _drag_away(page)
    assert not _inside(page, _step(page, "productos"))
    zoom = page.evaluate(_ZOOM)
    _tap(page, SHOP_PRODUCT)
    _at(page, "agregado")
    assert page.evaluate(_ZOOM) == zoom
    _tap(page, "Ver mi pedido")
    _at(page, "resumen")
    _tap(page, "Confirmar")
    _at(page, "direccion")
    assert page.locator(".qm .qm-row.is-here").count() == 0

    # While it asks how to pay, the note of that step.
    _say(page, "Calle 1 # 2-3")
    note = _step(page, "direccion").locator(".qm-row.is-here")
    expect(note).to_have_text(ASKS)
    _at(page, "direccion")
    assert _inside(page, note)
    expect(_step(page, "direccion")).to_have_attribute("aria-label", re.compile(f"{HERE}: {ASKS}"))
    assert _new(page, quiet) == [f"{HERE}: «Pedir la dirección». {ASKS}"]
    _shot(page, "aqui-pago")
    _tap(page, "Efectivo")
    _at(page, "pedido_confirmado")
    [voice] = _new(page, quiet)
    assert voice.startswith(f"{HERE}: «Pedido confirmado». El menú quedó en pausa")

    # From far it is still said, in the simple card and in the group.
    seen = set()
    while (far := page.evaluate("document.querySelector('.qm').dataset.far")) != "groups":
        seen.add(far)
        if far == "simple":
            mark = _step(page, "pedido_confirmado").locator(".qm-far-start .is-here")
            expect(mark).to_be_visible()
            assert mark.evaluate(_FITS), page.evaluate(_ZOOM)
            if len(seen) == 2:
                _shot(page, "aqui-simple")
                seen.add("shot")
        page.get_by_role("button", name="Alejar").click()
        page.wait_for_timeout(500)
    assert "simple" in seen
    expect(page.locator(".qm-group").filter(has_text=HERE)).to_have_count(1)
    page.get_by_role("button", name="Ver todo el menú").click()
    _shot(page, "aqui-lejos")
    assert page.locator(".qm .is-selected").count() == chosen
    assert _outbox(tenant) == before
    assert not _real(errors), errors


def test_a_changed_menu_the_ai_and_restarting(chats_page: Page) -> None:
    page = chats_page
    tenant = _start(page)
    before = _outbox(tenant)
    _open(page, width=1280, height=800)
    _say(page, "horario")
    _at(page, "horario")

    # Reading its editor changes nothing; it hides the preview, and the mark stays.
    _step(page, "horario").focus()
    page.keyboard.press("Enter")
    expect(page.locator(TITLE)).to_be_focused()
    page.wait_for_timeout(500)
    assert _marks(page) == ["horario"]
    expect(_step(page, "horario")).to_have_attribute(
        "aria-label", re.compile(rf"{HERE}\. Editando ahora")
    )
    _shot(page, "aqui-editando")

    # A change takes it off, and the notice of always says what to do.
    words = page.locator("#whatsapp-menu-step-panel textarea").first
    words.fill("Abrimos todos los días.")
    words.blur()
    expect(page.locator(".qm .is-here")).to_have_count(0)
    page.get_by_role("radio", name="Vista previa", exact=True).click()
    expect(page.get_by_text(STALE)).to_be_visible()
    _shot(page, "aqui-cambiado")
    page.get_by_role("button", name="Reiniciar", exact=True).click()
    expect(page.get_by_text(STALE)).to_have_count(0)
    assert _marks(page) == []
    _say(page, "horario")
    _at(page, "horario")
    page.get_by_role("button", name="Reiniciar", exact=True).click()
    expect(page.locator(".qm .is-here")).to_have_count(0)

    # A change of the AI is a change; with its answer on screen, each new answer is heard once.
    _say(page, "hola")
    _at(page, "inicio")
    _answers(_do("set_text", step="horario", text="Abrimos de martes a domingo."))
    _ask(page, "Cambia el horario")
    expect(_said(page)).to_contain_text("Hicimos el cambio")
    expect(page.locator(".qm .is-here")).to_have_count(0)
    expect(page.get_by_text(STALE)).to_have_count(1)
    page.get_by_role("button", name="Reiniciar", exact=True).click()
    _say(page, "horario")
    _at(page, "horario")
    # Over «Cambiado», which stays in the name.
    expect(_step(page, "horario").locator(".qm-kind .qm-made")).to_have_count(1)
    expect(_step(page, "horario")).to_have_attribute("aria-label", re.compile("Cambiado"))
    assert [v for v in _voices(page) if HERE in v] == [f"{HERE}: «Horario»."]
    _shot(page, "aqui-ia")
    _button(page, "Deshacer").click()
    expect(page.locator(".qm .is-here")).to_have_count(0)
    assert _outbox(tenant) == before


@pytest.mark.parametrize("mode", ["view", "edit"])
def test_with_the_keyboard_only_and_less_motion(chats_page: Page, mode: str) -> None:
    page = chats_page
    _MODE.write_text(mode, encoding="utf-8")
    _start(page, 24)
    page.emulate_media(reduced_motion="reduce")
    _open(page, width=1440, height=900)
    chat = _chat(page)
    chat.focus()
    page.evaluate(_WATCH)
    for words, step in (("hola", "inicio"), ("persona", "persona")):
        page.keyboard.type(words)
        page.keyboard.press("Enter")
        _at(page, step)
        assert page.evaluate("() => !document.activeElement.closest('.qm')"), (
            "the map took the focus"
        )
    assert page.evaluate("window.places.size") == 2, "it went there at once, without flying"


@pytest.mark.parametrize("size", [(390, 844), (360, 800)])
def test_see_it_on_the_map_on_a_phone_and_go_back(chats_page: Page, size: Any) -> None:
    page = chats_page
    tenant = _start(page, 24)
    before, errors = _outbox(tenant), _errors(page)
    page.set_viewport_size({"width": size[0], "height": size[1]})
    _fingers(page)
    _open_list(page, re.match(r"https?://[^/]+", page.url)[0])
    see = page.get_by_role("button", name="Ver en el mapa")
    expect(_chat(page)).to_have_count(1)
    expect(see).to_have_count(0)
    _say(page, "hola")
    _tap(page, "Más preguntas")
    _say(page, "horario")
    expect(see).to_be_visible()
    see.scroll_into_view_if_needed()
    _big_enough(see)
    if _SHOTS:
        _both_themes(page, f"aqui-celular-{size[0]}-vista")
    talk = page.locator("#whatsapp-menu-preview-chat").inner_text()

    for how in ("button", "atrás"):
        see.click()
        card = page.locator(_CARD.format("horario"))
        expect(card).to_be_focused(timeout=60_000)
        expect(card).to_have_attribute("aria-label", re.compile(rf"Horario\. {HERE}\."))
        _at(page, "horario")
        assert page.evaluate("document.querySelector('.q-map-view').scrollWidth") <= size[0]
        _both_themes(page, f"aqui-celular-{size[0]}-mapa")
        if how == "button":
            page.get_by_role("button", name="Volver a la vista previa").click()
        else:
            page.go_back()
        expect(page.locator(".qm")).to_have_count(0)
        expect(see).to_be_focused()
        expect(see).to_be_in_viewport(ratio=1)
        assert page.locator("#whatsapp-menu-preview-chat").inner_text() == talk

    # The conversation goes on, and the map follows it.
    _say(page, "hola")
    page.wait_for_timeout(700)
    see.click()
    expect(page.locator(_CARD.format("inicio"))).to_be_focused(timeout=60_000)
    _at(page, "inicio")
    assert _outbox(tenant) == before
    assert not _real(errors), errors
