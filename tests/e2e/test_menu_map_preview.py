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
from .test_menu_map_connect import _open as _open_map  # noqa: E402
from .test_menu_map_connect import _step  # noqa: E402
from .test_menu_map_move import _rows  # noqa: E402
from .test_menu_map_phone import TITLE, _big_enough, _fingers, _inside, _open_editor  # noqa: E402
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


# The free point of the drawing nearest to its lower right corner.
_BLANK = """() => {
  const r = document.querySelector('.qm-canvas').getBoundingClientRect();
  for (let y = r.bottom - 34; y > r.top + 40; y -= 12)
    for (let x = r.right - 8; x > r.left + r.width / 2; x -= 12)
      if (document.elementFromPoint(x, y)?.matches('.react-flow__pane')) return [x, y];
}"""

# The name of a step from far: whole lines, inside its card.
_WHOLE = """e => {
  const h = e.getBoundingClientRect().height, line = parseFloat(getComputedStyle(e).lineHeight);
  const lines = h / (line * new DOMMatrix(
    document.querySelector('.react-flow__viewport').style.transform).a);
  return Math.abs(lines - Math.round(lines)) < .1 && lines < 2.1
    && e.getBoundingClientRect().bottom <= e.closest('.qm-step').getBoundingClientRect().bottom;
}"""


def _start(page: Page, steps: int = 14, title: str = "") -> Any:
    tenant = page._qualify_e2e_tenant_id
    _seed(tenant, two_buttons=False)
    menu = json.loads(
        re.sub(r"\[[^\W\d][^\]\"]*\]", "listo", json.dumps(_menu(steps), ensure_ascii=False))
    )
    menu["entry"]["keywords"]["horario"] = "horario"
    if title:
        menu["nodes"]["horario"]["title"] = title
    _save(tenant, menu)
    return tenant


def _outbox(tenant: Any) -> list[Any]:
    return [
        _rows(tenant, f"SELECT id, status FROM {table} ORDER BY id")
        for table in ("conversation_outbox", "whatsapp_outbox")
    ]


def _chat(page: Page) -> Locator:
    return page.get_by_placeholder("Escribe como el cliente…")


def _open(page: Page, *, width: int, height: int) -> None:
    """The map on a computer, with the conversation beside it."""
    _open_map(page, width=width, height=height)
    page.get_by_role("button", name="Vista previa", exact=True).click()
    expect(_chat(page)).to_be_visible()
    page.wait_for_timeout(500)


def _side(page: Page, view: str) -> None:
    page.get_by_role("radio", name=view, exact=True).click()


def _say(page: Page, words: str) -> None:
    _chat(page).fill(words)
    _chat(page).press("Enter")


def _tap(page: Page, name: str) -> None:
    talk = page.locator("#whatsapp-menu-preview-chat")
    talk.get_by_role("button", name=name).last.click()


def _last_seen(page: Page) -> None:
    """The box of the chat is at its end: the last answer is in sight."""
    page.wait_for_function(
        """() => { const e = document.getElementById('whatsapp-menu-preview-chat');
          return e.scrollTop + e.clientHeight >= e.scrollHeight - 2; }"""
    )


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


def _boxes(page: Page) -> dict[str, list[float]]:
    return page.evaluate(
        """() => Object.fromEntries([...document.querySelectorAll('.qm .react-flow__node')].map(
          e => [e.dataset.id, [e.offsetHeight, e.style.transform]]))"""
    )


def _new(page: Page, before: list[str]) -> list[str]:
    now = _voices(page)
    assert [v for v in before if v not in now] == []
    return [v for v in now if v not in before]


def _drag_away(page: Page) -> None:
    """The owner moves the map until the steps are out of it."""
    frame = page.locator(".qm-canvas").bounding_box()
    for _ in range(6):
        # From where there is no step: that would move the step instead.
        x, y = page.evaluate(_BLANK)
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

    # The order is still confirmed: asked again from a step whose card has no such note, the note
    # takes the place of its text, and no card changes.
    sizes = _boxes(page)
    _say(page, "hola")
    _at(page, "inicio")
    _say(page, "persona")
    note = _step(page, "inicio").locator(".qm-row.is-here")
    expect(note).to_have_text(ASKS)
    _at(page, "inicio")
    assert _inside(page, note)
    assert note.locator("span").evaluate("e => e.scrollHeight <= e.clientHeight")
    assert _boxes(page) == sizes
    _last_seen(page)
    _shot(page, "aqui-pago-otra-vez")
    _tap(page, "Efectivo")
    _at(page, "persona")
    [voice] = _new(page, quiet)
    assert voice.startswith(f"{HERE}: «Hablar con alguien». El menú quedó en pausa")

    # From far it is still said, in the simple card and in the group.
    seen = set()
    while (far := page.evaluate("document.querySelector('.qm').dataset.far")) != "groups":
        seen.add(far)
        if far == "simple":
            mark = _step(page, "persona").locator(".qm-far-start .is-here")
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


def test_undoing_brings_the_mark_back_and_does_not_move_the_map(chats_page: Page) -> None:
    page = chats_page
    _start(page, title="Horario de atención en todas las sedes, también en festivos")
    _open_map(page, width=1440, height=900)
    _step(page, "inicio").focus()
    page.keyboard.press("Enter")
    expect(page.locator(TITLE)).to_be_focused()
    _side(page, "Vista previa")
    _say(page, "horario")
    _at(page, "horario")

    # From far, its long name keeps to whole lines under the mark.
    while page.evaluate("document.querySelector('.qm').dataset.far") != "groups":
        if page.evaluate("document.querySelector('.qm').dataset.far") == "simple":
            name = _step(page, "horario").locator(".qm-far-name")
            assert name.evaluate(_WHOLE), page.evaluate(_ZOOM)
            _shot(page, f"aqui-nombre-{page.evaluate(_ZOOM):.2f}")
        page.get_by_role("button", name="Alejar").click()
        page.wait_for_timeout(500)
    for _ in range(3):
        page.get_by_role("button", name="Acercar").click()
        page.wait_for_timeout(500)

    _side(page, "Editar")
    _drag_away(page)
    at = page.evaluate(_AT)
    words = page.locator("#whatsapp-menu-step-panel textarea:not(#whatsapp-menu-ask)").first
    words.fill("¿Qué necesitas hoy?")
    words.blur()
    mark = _step(page, "horario").locator(".qm-kind .is-here")
    expect(mark).to_have_count(0)
    page.get_by_role("button", name="Deshacer", exact=True).first.click()
    expect(mark).to_have_count(1)
    page.wait_for_timeout(900)
    assert page.evaluate(_AT) == at

    # A new test, though it says the same, does move it.
    _side(page, "Vista previa")
    page.get_by_role("button", name="Reiniciar", exact=True).click()
    expect(mark).to_have_count(0)
    _say(page, "horario")
    _at(page, "horario")


@pytest.mark.parametrize("ai", ["on", "off"])
def test_the_chat_and_the_map_fit_together(chats_page: Page, ai: str) -> None:
    page = chats_page
    (SWITCHES_DIR / "menu-map-ai").write_text(ai, encoding="utf-8")
    _start(page)
    _open(page, width=1280, height=800)
    expect(page.get_by_role("button", name="Pedir un cambio")).to_have_count(0)  # in «Editar»
    expect(page.get_by_text("¿Qué quieres cambiar?")).to_have_count(0)
    scrolled = page.evaluate("window.scrollY")
    canvas = page.locator(".qm-canvas")
    for words in ("hola", "horario", "hola"):
        _say(page, words)
        _at(page, "horario" if words == "horario" else "inicio")
        _last_seen(page)
        expect(_chat(page)).to_be_focused()
        expect(_chat(page)).to_be_in_viewport(ratio=1)
        expect(canvas).to_be_in_viewport(ratio=1)
        assert page.evaluate("window.scrollY") == scrolled
    _shot(page, f"aqui-cabe-ia-{ai}")


def test_a_changed_menu_the_ai_and_restarting(chats_page: Page) -> None:
    page = chats_page
    tenant = _start(page)
    before = _outbox(tenant)
    _open(page, width=1280, height=800)
    _say(page, "horario")
    _at(page, "horario")

    # Reading its editor changes nothing: it takes the place of the preview, and the mark stays.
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
    words = page.locator("#whatsapp-menu-step-panel textarea:not(#whatsapp-menu-ask)").first
    words.fill("Abrimos todos los días.")
    words.blur()
    expect(page.locator(".qm .is-here")).to_have_count(0)
    _side(page, "Vista previa")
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
    _side(page, "Editar")
    _ask(page, "Cambia el horario")
    expect(_said(page)).to_contain_text("Hicimos el cambio")
    expect(page.locator(".qm .is-here")).to_have_count(0)
    _side(page, "Vista previa")
    expect(page.get_by_text(STALE)).to_have_count(1)
    page.get_by_role("button", name="Reiniciar", exact=True).click()
    _say(page, "horario")
    _at(page, "horario")
    # Over «Cambiado», which stays in the name.
    expect(_step(page, "horario").locator(".qm-kind .qm-made")).to_have_count(1)
    expect(_step(page, "horario")).to_have_attribute("aria-label", re.compile("Cambiado"))
    assert [v for v in _voices(page) if HERE in v] == [f"{HERE}: «Horario»."]
    _shot(page, "aqui-ia")
    _side(page, "Editar")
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
        _last_seen(page)
        assert page.evaluate("() => !document.activeElement.closest('.qm')"), (
            "the map took the focus"
        )
    # Where it opened, and one more for each step that was not in sight.
    assert page.evaluate("window.places.size") <= 3, "it went there at once, without flying"


@pytest.mark.parametrize("size", [(390, 844), (360, 800)])
def test_see_it_on_the_map_on_a_phone_and_go_back(chats_page: Page, size: Any) -> None:
    page = chats_page
    tenant = _start(page, 24)
    before, errors = _outbox(tenant), _errors(page)
    page.set_viewport_size({"width": size[0], "height": size[1]})
    _fingers(page)
    page.goto(re.match(r"https?://[^/]+", page.url)[0] + "/chats/ajustes/whatsapp")
    for step in (2, 3, 4):  # the last one has the preview, and no map
        page.get_by_role("button", name="Siguiente", exact=True).click(timeout=60_000)
        expect(page.get_by_text(f"Paso {step} de 4")).to_be_visible()
    see = page.get_by_role("button", name="Ver en el mapa")
    expect(_chat(page)).to_have_count(1)
    expect(see).to_have_count(0)
    _say(page, "hola")
    _tap(page, "Más preguntas")
    _say(page, "horario")
    expect(see).to_be_visible()
    see.scroll_into_view_if_needed()
    _last_seen(page)
    _big_enough(see)
    _big_enough(page.get_by_role("button", name="Enviar", exact=True))
    field = page.locator(".rt-TextFieldRoot", has=_chat(page)).bounding_box()
    assert field["height"] >= 43.5 and _chat(page).bounding_box()["height"] >= 40, field
    boxes = [
        b.bounding_box()
        for b in page.locator("#whatsapp-menu-preview-chat").get_by_role("button").all()
    ]
    assert len(boxes) > 5 and all(b["height"] >= 43.5 for b in boxes), boxes
    tops = sorted((b["y"], b["y"] + b["height"]) for b in boxes)
    assert all(a[1] <= b[0] + 0.5 for a, b in zip(tops, tops[1:])), "one over another"
    if _SHOTS:
        _both_themes(page, f"aqui-celular-{size[0]}-vista")
    talk = page.locator("#whatsapp-menu-preview-chat").inner_text()
    # A phone has no pointer: left on the button's edge, hovering lifts it and it never rests.
    page.mouse.move(1, 1)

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

    # Changed there: back in the preview, «Reiniciar» is under the header, whole.
    _answers(_do("set_text", step="horario", text="Abrimos de martes a domingo."))
    _ask(page, "Cambia el horario")
    expect(_said(page)).to_contain_text("Hicimos el cambio")
    page.get_by_role("button", name="Volver a la vista previa").click()
    expect(page.locator(".qm")).to_have_count(0)
    expect(page.get_by_text(STALE)).to_be_visible()
    page.wait_for_timeout(500)
    again = page.get_by_role("button", name="Reiniciar", exact=True)
    assert again.evaluate(
        """e => { const r = e.getBoundingClientRect(), x = r.left + r.width / 2;
          return [r.top + 1, r.bottom - 1].every(y => e.contains(document.elementFromPoint(x, y)));
        }"""
    )
    _both_themes(page, f"aqui-celular-{size[0]}-cambiado")
    assert _outbox(tenant) == before
    assert not _real(errors), errors


@pytest.mark.parametrize("size", [(1280, 800), (390, 844)])
def test_without_the_map_the_preview_is_the_same_and_shows_the_answer(
    chats_page: Page, size: Any
) -> None:
    page = chats_page
    _MODE.write_text("off", encoding="utf-8")
    _start(page)
    page.set_viewport_size({"width": size[0], "height": size[1]})
    _open_editor(page, re.match(r"https?://[^/]+", page.url)[0])
    page.get_by_role("button", name="Vista previa", exact=True).click()
    for words in ("hola", "horario", "hola"):
        _say(page, words)
        _last_seen(page)
        expect(_chat(page)).to_be_focused()
    expect(page.get_by_text(HERE)).to_have_count(0)
    expect(page.get_by_role("button", name="Ver en el mapa")).to_have_count(0)
    talk = page.locator("#whatsapp-menu-preview-chat")
    height = talk.bounding_box()["height"]  # on a phone, what the sheet leaves
    assert height == 480 if size[0] >= 1280 else height >= 400, height
    tall = talk.get_by_role("button", name="Horario").last.bounding_box()["height"]
    assert tall >= 43.5 if size[0] < 640 else tall <= 28, tall
    _both_themes(page, f"aqui-sin-mapa-{size[0]}")
